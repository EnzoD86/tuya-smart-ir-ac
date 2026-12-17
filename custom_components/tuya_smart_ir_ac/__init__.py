import logging
from pathlib import Path

import voluptuous as vol
import homeassistant.helpers.config_validation as cv
from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.components import persistent_notification
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.translation import async_get_translations

from .const import (
    DOMAIN,
    PLATFORMS,
    CONF_ACCESS_ID,
    CONF_ACCESS_SECRET,
    CONF_ENABLE_PULSAR,
    CONF_TUYA_COUNTRY,
    UPDATE_INTERVAL,
    GLOBAL_PRESETS_PANEL_URL,
    SUPPORTED_WEB_LOCALES,
    TUYA_API_ENDPOINTS,
    DEFAULT_ENABLE_PULSAR,
    DEVICE_TYPE_CLIMATES,
    DEVICE_TYPE_SENSORS,
    DEVICE_TYPE_GENERICS,
)
from .coordinator import TuyaClimateCoordinator, TuyaSensorCoordinator
from .manager import TuyaIRManager
from .models import HubConfigEntry, RuntimeData
from .connector import TuyaConnector
from .presets import (
    GlobalPresetManager,
    HvacModePresetManager,
    LastPresetHvacModeManager,
)
from .presets_editor import async_register_websocket_handlers

_LOGGER = logging.getLogger(__package__)

CONFIG_SCHEMA = vol.Schema({
    DOMAIN: vol.Schema({
        vol.Required("access_id"): cv.string,
        vol.Required("access_secret"): cv.string,
        vol.Required("country"): vol.All(vol.Coerce(str), str.lower, vol.In(TUYA_API_ENDPOINTS.keys())),
        vol.Optional("update_interval", default=UPDATE_INTERVAL): vol.All(vol.Coerce(int), vol.Range(min=10, max=3600))
    })
}, extra=vol.ALLOW_EXTRA)


async def async_setup(hass: HomeAssistant, config: dict) -> bool:
    """Set up the Tuya Smart IR Hub component from YAML configuration."""
    await _async_setup_web_panel(hass)

    if DOMAIN not in config:
        return True

    hass.async_create_task(
        hass.config_entries.flow.async_init(
            DOMAIN,
            context={"source": "import"},
            data=config[DOMAIN],
        )
    )

    return True


async def async_setup_entry(hass: HomeAssistant, entry: HubConfigEntry) -> bool:
    """Set up Tuya Smart IR Hub from a config entry."""
    _LOGGER.debug("[%s] Starting Hub initialization", entry.title)
    data = entry.data
    
    if CONF_ACCESS_ID not in data:
        _LOGGER.debug("Legacy standalone entry '%s' detected. Skipping.", entry.title)
        return False

    if not all(key in entry.options for key in [DEVICE_TYPE_CLIMATES, DEVICE_TYPE_GENERICS, DEVICE_TYPE_SENSORS]):
        await _async_migrate_old_entries(hass, entry)

    await _async_migrate_temperature_step_options(hass, entry)

    connector = TuyaConnector(hass, entry)
    await connector.async_setup_connections()

    try:
        climate_coordinator = TuyaClimateCoordinator(hass, entry, connector)
        sensor_coordinator = TuyaSensorCoordinator(hass, entry, connector)

        await climate_coordinator.async_config_entry_first_refresh()
        await sensor_coordinator.async_config_entry_first_refresh()

        climate_coordinator.sync_devices()
        sensor_coordinator.sync_devices()

        global_preset_manager = GlobalPresetManager(entry)
        hvac_mode_preset_manager = HvacModePresetManager()
        last_preset_hvac_mode_manager = LastPresetHvacModeManager()

        entry.runtime_data = RuntimeData(
            connector=connector,
            climate_coordinator=climate_coordinator,
            sensor_coordinator=sensor_coordinator,
            ir_manager=TuyaIRManager(hass, entry, connector),
            global_preset_manager=global_preset_manager,
            hvac_mode_preset_manager=hvac_mode_preset_manager,
            last_preset_hvac_mode_manager=last_preset_hvac_mode_manager,
        )

        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception as ex:
        _LOGGER.error("[%s] Error during Hub initialization, cleaning up sessions: %s", entry.title, ex)
        await connector.async_close_connections()
        raise

    _LOGGER.debug("[%s] Hub initialization completed", entry.title)
    entry.async_on_unload(entry.add_update_listener(async_update_entry))
    return True


async def async_update_entry(hass: HomeAssistant, entry: HubConfigEntry) -> None:
    """Handles updating options without destroying API sessions."""
    _LOGGER.debug("[%s] Updating entry in progress...", entry.title)
    
    current_data = entry.runtime_data
    connector = current_data.connector

    new_secret = entry.data.get(CONF_ACCESS_SECRET, "")
    expected_secret_bytes = new_secret.encode("utf-8")

    new_country = entry.data.get(CONF_TUYA_COUNTRY, "")
    expected_endpoint = TUYA_API_ENDPOINTS.get(new_country, "")

    expected_enable_pulsar = entry.data.get(CONF_ENABLE_PULSAR, DEFAULT_ENABLE_PULSAR)

    hub_changed = (
        expected_secret_bytes != connector.api_client.access_secret_bytes or
        expected_endpoint != connector.api_client.endpoint or
        expected_enable_pulsar != (connector.pulsar_client is not None)
    )
    
    if hub_changed:
        _LOGGER.debug("[%s] Tuya Hub modification detected. Force a full reboot.", entry.title)
        await hass.config_entries.async_reload(entry.entry_id)
        return

    if entry.disabled_by is None:
        device_registry = dr.async_get(hass)
        devices = dr.async_entries_for_config_entry(device_registry, entry.entry_id)
        for device_entry in devices:
            device_registry.async_remove_device(device_entry.id)

    await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    current_data.climate_coordinator.sync_devices()
    current_data.sensor_coordinator.sync_devices()

    global_preset_manager = GlobalPresetManager(entry)
    hvac_mode_preset_manager = HvacModePresetManager()

    entry.runtime_data = RuntimeData(
        connector=connector,
        climate_coordinator=current_data.climate_coordinator,
        sensor_coordinator=current_data.sensor_coordinator,
        ir_manager=current_data.ir_manager,
        global_preset_manager=global_preset_manager,
        hvac_mode_preset_manager=hvac_mode_preset_manager,
        last_preset_hvac_mode_manager=current_data.last_preset_hvac_mode_manager,
    )

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

async def async_unload_entry(hass: HomeAssistant, entry: HubConfigEntry) -> bool:
    """Unload a config entry and clean up active cloud sessions."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)

    if unload_ok and entry.runtime_data and entry.runtime_data.connector:
        await entry.runtime_data.connector.async_close_connections()

    return unload_ok


async def _async_migrate_temperature_step_options(
    hass: HomeAssistant, entry: HubConfigEntry
) -> None:
    """Remove obsolete per-climate temperature step values from saved options."""
    climates = entry.options.get(DEVICE_TYPE_CLIMATES, [])
    migrated_climates = []
    removed_step = False

    for climate in climates:
        migrated_climate = dict(climate)
        if "temp_step" in migrated_climate:
            migrated_climate.pop("temp_step")
            removed_step = True
        migrated_climates.append(migrated_climate)

    if not removed_step:
        return

    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            DEVICE_TYPE_CLIMATES: migrated_climates,
        },
    )
    _LOGGER.info(
        "[%s] Removed obsolete temperature step settings from climate options",
        entry.title,
    )


async def _async_migrate_old_entries(hass: HomeAssistant, hub_entry: HubConfigEntry) -> None:
    """Migrate legacy independent device config entries into centralized Hub options dictionary."""
    _LOGGER.info("Checking for legacy devices to migrate under the centralized Hub architecture...")

    current_climates = list(hub_entry.options.get("climates", []))
    current_generics = list(hub_entry.options.get("generics", []))
    current_sensors = list(hub_entry.options.get("sensors", []))
    
    migrated_something = False
    entries_to_remove = []

    for old_entry in hass.config_entries.async_entries(DOMAIN):
        if CONF_ACCESS_ID in old_entry.data or old_entry.entry_id == hub_entry.entry_id:
            continue
            
        if "device_type" not in old_entry.data:
            continue

        old_type = old_entry.data.get("device_type")
        _LOGGER.info("Found legacy entity entry '%s' [%s]. Migrating preferences...", old_entry.title, old_type)

        device_payload = {
            "entry_id": old_entry.entry_id,
            "name": old_entry.title,
            "device_id": old_entry.data.get("device_id"),
        }

        if old_type == "climate":
            device_payload.update({
                "infrared_id": old_entry.data.get("infrared_id"),
                "temperature_sensor": old_entry.data.get("temperature_sensor"),
                "humidity_sensor": old_entry.data.get("humidity_sensor"),
                "min_temp": old_entry.data.get("min_temp"),
                "max_temp": old_entry.data.get("max_temp"),
                "hvac_modes": old_entry.data.get("hvac_modes"),
                "fan_modes": old_entry.data.get("fan_modes"),
                "temp_hvac_mode": old_entry.data.get("temp_hvac_mode"),
                "fan_hvac_mode": old_entry.data.get("fan_hvac_mode"),
                "optional_entities": old_entry.data.get("extra_sensors"),
                "compatibility_options": old_entry.data.get("compatibility_options", {}),
            })
            
            hvac_presets = []
            if old_entry.data.get("temp_hvac_mode", False):
                hvac_presets.append("temp_hvac_mode")
            if old_entry.data.get("fan_hvac_mode", False):
                hvac_presets.append("fan_hvac_mode")
            
            optional_entities = []
            if old_entry.data.get("extra_sensors", False):
                optional_entities.extend(["current_temperature", "current_humidity"])
                
            device_payload.update({
                "hvac_presets": hvac_presets,
                "optional_entities": optional_entities
            })
            
            if not any(d["device_id"] == device_payload["device_id"] for d in current_climates):
                current_climates.append(device_payload)
                migrated_something = True

        elif old_type == "generic":
            device_payload.update({
                "infrared_id": old_entry.data.get("infrared_id"),
            })
            if not any(d["device_id"] == device_payload["device_id"] for d in current_generics):
                current_generics.append(device_payload)
                migrated_something = True

        elif old_type == "sensor":
            device_payload.update({
                "temp_unit": old_entry.data.get("temp_unit"),
                "sensor_types": old_entry.data.get("sensor_types", []),
            })
            if not any(d["device_id"] == device_payload["device_id"] for d in current_sensors):
                current_sensors.append(device_payload)
                migrated_something = True

        entries_to_remove.append(old_entry)

    _LOGGER.info("Committing updated and structured device arrays into Hub options dictionary.")
    hass.config_entries.async_update_entry(
        hub_entry, 
        options={
            **hub_entry.options, 
            "climates": current_climates,
            "generics": current_generics,
            "sensors": current_sensors
        }
    )

    for old_entry in entries_to_remove:
        hass.async_create_task(hass.config_entries.async_remove(old_entry.entry_id))
        _LOGGER.info("Legacy individual device entry '%s' permanently purged.", old_entry.title)
        
    if migrated_something:
        persistent_notification.async_create(
            hass,
            title="Tuya Smart IR AC: Migration Completed",
            message=(
                "Your legacy devices have been successfully migrated under the new centralized Hub.\n\n"
                "**Action Required:** Please remove the old `tuya_smart_ir_ac:` YAML configuration from your "
                "`configuration.yaml` file and restart Home Assistant to complete the cleanup process."
            ),
            notification_id="tuya_smart_ir_migration_warning",
        )


async def _async_setup_web_panel(hass: HomeAssistant) -> None:
    """Register the global presets web panel and its supporting resources."""
    panel_language = hass.config.language.split("-", maxsplit=1)[0].lower()
    translations = await async_get_translations(
        hass, panel_language, "config_panel", {DOMAIN}
    )
    panel_title = translations[
        f"component.{DOMAIN}.config_panel.global_presets.title"
    ]

    async_register_websocket_handlers(hass)
    web_root = Path(__file__).parent / "www"
    static_paths = [
        StaticPathConfig(
            url_path=f"/{DOMAIN}/panel.js",
            path=str(web_root / "panel.js"),
            cache_headers=False,
        )
    ]
    for locale in SUPPORTED_WEB_LOCALES:
        static_paths.append(
            StaticPathConfig(
                url_path=f"/{DOMAIN}/translations/{locale}.json",
                path=str(web_root / "translations" / f"{locale}.json"),
                cache_headers=False,
            )
        )
    await hass.http.async_register_static_paths(static_paths)
    frontend.async_register_built_in_panel(
        hass,
        component_name="custom",
        sidebar_title=panel_title,
        sidebar_icon="mdi:home-thermometer",
        sidebar_default_visible=False,
        frontend_url_path=GLOBAL_PRESETS_PANEL_URL,
        config={
            "_panel_custom": {
                "name": GLOBAL_PRESETS_PANEL_URL,
                "module_url": f"/{DOMAIN}/panel.js",
                "embed_iframe": False,
                "trust_external": False,
            }
        },
        require_admin=True,
    )