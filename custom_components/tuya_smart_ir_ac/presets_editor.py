"""WebSocket API for managing global climate presets."""

from __future__ import annotations

import copy
from typing import Any

import voluptuous as vol

from homeassistant.components import websocket_api
from homeassistant.components.websocket_api import ActiveConnection
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from .const import (
    CONF_GLOBAL_PRESETS,
    DEFAULT_GLOBAL_PRESETS,
    DEFAULT_MAX_TEMP,
    DEFAULT_MIN_TEMP,
    DOMAIN,
    SUPPORTED_FAN_MODES,
)

_PRESET_FORM_SCHEMA = vol.Schema(
    {
        vol.Required(preset_name): vol.Schema(
            {
                vol.Required(str(hvac_mode)): vol.Schema(
                    {
                        vol.Required("temp"): vol.All(
                            int,
                            vol.Range(min=DEFAULT_MIN_TEMP, max=DEFAULT_MAX_TEMP),
                        ),
                        vol.Required("fan"): vol.In(SUPPORTED_FAN_MODES),
                    }
                )
                for hvac_mode in mode_configs
            }
        )
        for preset_name, mode_configs in DEFAULT_GLOBAL_PRESETS.items()
    }
)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/get_global_presets"}
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_get_global_presets(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the presets for all configured hubs, including their defaults."""
    defaults: dict[str, dict[str, dict[str, Any]]] = {}
    for preset_name, mode_configs in DEFAULT_GLOBAL_PRESETS.items():
        defaults[preset_name] = {}
        for hvac_mode, default_config in mode_configs.items():
            defaults[preset_name][str(hvac_mode)] = {
                "temp": default_config["temp"],
                "fan": default_config["fan"],
            }

    entries = []
    for entry in hass.config_entries.async_entries(DOMAIN):
        saved_presets = entry.options.get(CONF_GLOBAL_PRESETS, {})
        presets: dict[str, dict[str, dict[str, Any]]] = {}
        for preset_name, mode_configs in DEFAULT_GLOBAL_PRESETS.items():
            presets[preset_name] = {}
            for hvac_mode, default_config in mode_configs.items():
                mode_name = str(hvac_mode)
                config = saved_presets.get(preset_name, {}).get(mode_name, {})
                presets[preset_name][mode_name] = {
                    "temp": int(config.get("temp", default_config["temp"])),
                    "fan": config.get("fan", default_config["fan"]),
                }

        entries.append(
            {
                "entry_id": entry.entry_id,
                "title": entry.title,
                "presets": presets,
            }
        )

    connection.send_result(
        msg["id"], {"entries": entries, "defaults": defaults}
    )


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/save_global_presets",
        vol.Required("entry_id"): str,
        vol.Required("presets"): _PRESET_FORM_SCHEMA,
        vol.Optional("reset_to_defaults", default=False): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def websocket_save_global_presets(
    hass: HomeAssistant, connection: ActiveConnection, msg: dict[str, Any]
) -> None:
    """Validate and atomically save the editable global preset values."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN:
        raise HomeAssistantError("The selected Tuya Smart IR AC hub no longer exists.")

    saved_presets = (
        {}
        if msg["reset_to_defaults"]
        else copy.deepcopy(entry.options.get(CONF_GLOBAL_PRESETS, {}))
    )
    for preset_name, mode_configs in msg["presets"].items():
        saved_modes = saved_presets.setdefault(preset_name, {})
        for mode_name, config in mode_configs.items():
            saved_modes[mode_name] = {
                "temp": config["temp"],
                "fan": config["fan"],
            }

    hass.config_entries.async_update_entry(
        entry,
        options={
            **entry.options,
            CONF_GLOBAL_PRESETS: saved_presets,
        },
    )

    if entry.runtime_data:
        entry.runtime_data.global_preset_manager.update_from_config_entry(entry)

    connection.send_result(msg["id"], {"saved": True})


def async_register_websocket_handlers(hass: HomeAssistant) -> None:
    """Register the admin-only preset editor WebSocket commands."""
    websocket_api.async_register_command(hass, websocket_get_global_presets)
    websocket_api.async_register_command(hass, websocket_save_global_presets)
