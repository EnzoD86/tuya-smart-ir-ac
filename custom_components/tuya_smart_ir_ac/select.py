import logging
from typing import Any

from homeassistant.components.select import SelectEntity
from homeassistant.components.climate.const import PRESET_NONE
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from homeassistant.components.climate import HVACMode

from .const import (
    DEVICE_TYPE_CLIMATES,
    CONF_HVAC_PRESETS,
    CONF_OPTIONAL_ENTITIES,
    CONF_PRESET_MODES,
    ENTITY_HVAC_MODE,
    ENTITY_FAN_MODE,
    ENTITY_PRESET_MODE,
    PRESET_FAN_HVAC_MODE,
    TRANSLATION_KEY_HVAC_MODE,
    TRANSLATION_KEY_FAN_MODE,
)
from .helpers import valid_sensor_state
from .entity import TuyaClimateEntity
from .models import HubConfigEntry, RuntimeData

_LOGGER = logging.getLogger(__package__)


async def async_setup_entry(
    hass: HomeAssistant, 
    config_entry: HubConfigEntry, 
    async_add_entities
) -> None:
    """Set up Tuya select entities from a config entry."""
    active_entities = []
    climates_data = config_entry.options.get(DEVICE_TYPE_CLIMATES, [])
    runtime_data = config_entry.runtime_data

    for data in climates_data:
        hvac_presets = data.get(CONF_HVAC_PRESETS, [])
        if PRESET_FAN_HVAC_MODE in hvac_presets:
            entity = TuyaPresetFanSelect(data, runtime_data)
            active_entities.append(entity)

        optional_entities = data.get(CONF_OPTIONAL_ENTITIES, [])
        if optional_entities:
            if ENTITY_HVAC_MODE in optional_entities:
                entity = TuyaHvacModeSelect(data, runtime_data)
                active_entities.append(entity)

            if ENTITY_FAN_MODE in optional_entities:   
                entity = TuyaFanModeSelect(data, runtime_data)
                active_entities.append(entity)

            configured_presets = data.get(CONF_PRESET_MODES, [])
            if (
                ENTITY_PRESET_MODE in optional_entities
                and any(preset != PRESET_NONE for preset in configured_presets)
            ):
                entity = TuyaPresetSelect(data, runtime_data)
                active_entities.append(entity)

    if active_entities:
        _LOGGER.debug(
            "[%s] Initialized %d select platform entities", 
            config_entry.title, 
            len(active_entities)
        )
        async_add_entities(active_entities)


class TuyaPresetFanSelect(SelectEntity, RestoreEntity, TuyaClimateEntity):
    """Representation of a Tuya preset fan configuration entity."""

    def __init__(self, config_data: dict[str, Any], runtime_data: RuntimeData) -> None:
        """Initialize the preset fan select entity."""
        TuyaClimateEntity.__init__(self, config_data, runtime_data, PRESET_FAN_HVAC_MODE)

        self._attr_has_entity_name = True
        self._attr_translation_key = f"{TRANSLATION_KEY_FAN_MODE}"
        self._attr_entity_category = EntityCategory.CONFIG
        self._attr_icon = "mdi:fan"
        self._attr_options = self._config.fan_modes

    async def async_added_to_hass(self) -> None:
        """Handle entity registry and restore previous state."""
        last_state = await self.async_get_last_state()
        
        if valid_sensor_state(last_state):
            self._attr_current_option = last_state.state
        else:
            self._attr_current_option = self._attr_options[0] if self._attr_options else None

        if self._attr_current_option:
            self._runtime_data.hvac_mode_preset_manager.set_fan_mode(
                self._config.climate_id, self._attr_current_option
            )

    async def async_select_option(self, option: str) -> None:
        """Change the selected preset option."""
        self._attr_current_option = option
        self._runtime_data.hvac_mode_preset_manager.set_fan_mode(
            self._config.climate_id, option
        )
        self.async_write_ha_state()


class TuyaHvacModeSelect(SelectEntity, TuyaClimateEntity, CoordinatorEntity):
    """Representation of a select entity linked dynamically to the climate hvac state."""

    def __init__(self, config_data: dict[str, Any], runtime_data: RuntimeData) -> None:
        """Initialize the hvac mode select entity."""
        TuyaClimateEntity.__init__(self, config_data, runtime_data, ENTITY_HVAC_MODE)
        CoordinatorEntity.__init__(self, runtime_data.climate_coordinator)

        self._attr_has_entity_name = True
        self._attr_translation_key = f"{TRANSLATION_KEY_HVAC_MODE}"
        self._attr_icon = "mdi:hvac"
        self._attr_options = self._config.hvac_modes

    @property
    def current_option(self) -> str | None:
        """Return the current HVAC mode option directly from coordinator cache."""
        return self._get_climate_data().current_hvac_mode.value

    async def async_select_option(self, option: str) -> None:
        """Forward the selected option to the central execution logic."""
        await self._command_handler.async_handle_set_hvac_mode(HVACMode(option))


class TuyaFanModeSelect(SelectEntity, TuyaClimateEntity, CoordinatorEntity):
    """Representation of a select entity linked dynamically to the climate fan state."""

    def __init__(self, config_data: dict[str, Any], runtime_data: RuntimeData) -> None:
        """Initialize the fan mode select entity."""
        TuyaClimateEntity.__init__(self, config_data, runtime_data, ENTITY_FAN_MODE)
        CoordinatorEntity.__init__(self, runtime_data.climate_coordinator)

        self._attr_has_entity_name = True
        self._attr_translation_key = f"{TRANSLATION_KEY_FAN_MODE}"
        self._attr_icon = "mdi:fan"
        self._attr_options = self._config.fan_modes

    @property
    def current_option(self) -> str | None:
        """Return the current fan mode option directly from the coordinator cache data."""
        return self._get_climate_data().fan_mode

    async def async_select_option(self, option: str) -> None:
        """Forward the selected option to the central execution logic."""
        await self._command_handler.async_handle_set_fan_mode(option)


class TuyaPresetSelect(SelectEntity, TuyaClimateEntity, CoordinatorEntity):
    """Representation of a select entity linked to the climate presets."""

    def __init__(self, config_data: dict[str, Any], runtime_data: RuntimeData) -> None:
        """Initialize the preset select entity."""
        TuyaClimateEntity.__init__(
            self, config_data, runtime_data, ENTITY_PRESET_MODE
        )
        CoordinatorEntity.__init__(self, runtime_data.climate_coordinator)

        self._attr_has_entity_name = True
        self._attr_translation_key = ENTITY_PRESET_MODE
        self._attr_icon = "mdi:home-thermometer"

    async def async_added_to_hass(self) -> None:
        """Initialize preset history from the current climate state."""
        await super().async_added_to_hass()
        self.async_track_preset_hvac_mode()
        self.update_preset_history()

    @callback
    def _handle_coordinator_update(self) -> None:
        """Refresh shared preset history and the available options."""
        self.update_preset_history()
        self.async_write_ha_state()

    @property
    def options(self) -> list[str]:
        """Return the presets available for the climate's current state."""
        return self.get_preset_modes()

    @property
    def current_option(self) -> str | None:
        """Return the preset matching the climate's current settings."""
        return self.get_preset_mode()

    async def async_select_option(self, option: str) -> None:
        """Apply the selected preset through the climate command handler."""
        await self._command_handler.async_handle_set_preset_mode(option)
        self.async_write_ha_state()
