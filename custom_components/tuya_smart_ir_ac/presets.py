"""Preset models and management for climate entities."""

from __future__ import annotations

import copy
from collections.abc import Callable
from typing import Any

from homeassistant.components.climate import HVACMode
from homeassistant.components.climate.const import PRESET_NONE
from homeassistant.config_entries import ConfigEntry

from .const import CONF_GLOBAL_PRESETS, DEFAULT_GLOBAL_PRESETS
from .models import (
    GlobalClimatePresetData,
    GlobalPresetSelectionData,
    GlobalPresets,
    HvacModePresetData,
)


class GlobalPresetManager:
    """Merge, parse, and query shared global climate presets."""

    def __init__(self, config_entry: ConfigEntry) -> None:
        """Initialize presets from saved options and built-in defaults."""
        self._presets: GlobalPresets = {}
        self.update_from_config_entry(config_entry)

    def update_from_config_entry(self, config_entry: ConfigEntry) -> None:
        """Reload presets from a config entry, applying built-in defaults."""
        saved_presets = config_entry.options.get(CONF_GLOBAL_PRESETS, {})
        merged_presets = copy.deepcopy(DEFAULT_GLOBAL_PRESETS)
        for preset_name, modes in saved_presets.items():
            if preset_name not in merged_presets:
                merged_presets[preset_name] = {}
            merged_presets[preset_name].update(modes)

        parsed_presets: GlobalPresets = {}
        for preset_name, mode_configs in merged_presets.items():
            parsed_modes: dict[HVACMode, GlobalClimatePresetData] = {}
            for raw_mode, config in mode_configs.items():
                hvac_mode = HVACMode(raw_mode)
                temperature = config.get("temp")
                fan_mode = config.get("fan")
                parsed_modes[hvac_mode] = GlobalClimatePresetData(
                    temperature=int(temperature),
                    fan_mode=fan_mode,
                )

            if parsed_modes:
                parsed_presets[preset_name] = parsed_modes

        self._presets = parsed_presets

    def get_preset_selection(
        self,
        preset_name: str,
        hvac_mode: HVACMode,
        current_hvac_mode: HVACMode,
        last_valid_hvac_mode: HVACMode | None,
        current_fan_mode: str,
        min_temperature: int,
        max_temperature: int,
        fan_modes: list[str],
    ) -> GlobalPresetSelectionData | None:
        """Return global preset settings adapted to the target climate."""
        if preset_name == PRESET_NONE:
            return None

        preset_hvac_mode = self._get_preset_hvac_mode(
            hvac_mode, current_hvac_mode, last_valid_hvac_mode
        )
        preset_settings = self._get_preset_settings(preset_name, preset_hvac_mode)
        if preset_settings is None:
            return None

        fan_mode = (
            preset_settings.fan_mode
            if preset_settings.fan_mode in fan_modes
            else current_fan_mode
        )
        return GlobalPresetSelectionData(
            hvac_mode=preset_hvac_mode,
            temperature=self._clamp_temperature(
                preset_settings.temperature, min_temperature, max_temperature
            ),
            fan_mode=fan_mode,
        )

    def get_available_presets(
        self,
        preset_names: list[str],
        hvac_mode: HVACMode,
        current_hvac_mode: HVACMode,
        last_valid_hvac_mode: HVACMode | None,
    ) -> list[str]:
        """Return configured presets available for the climate's current state."""
        mode = self._get_preset_hvac_mode(
            hvac_mode, current_hvac_mode, last_valid_hvac_mode
        )

        available_presets = [
            preset_name
            for preset_name in preset_names
            if self._get_preset_settings(preset_name, mode) is not None
        ]
        return [PRESET_NONE, *available_presets]

    def get_current_preset(
        self,
        preset_names: list[str],
        hvac_mode: HVACMode,
        current_hvac_mode: HVACMode,
        last_valid_hvac_mode: HVACMode | None,
        temperature: int,
        fan_mode: str,
        min_temperature: int,
        max_temperature: int,
        fan_modes: list[str],
    ) -> str:
        """Return the preset matching the climate's effective settings."""
        if current_hvac_mode is HVACMode.OFF:
            return PRESET_NONE

        for preset_name in preset_names:
            selection = self.get_preset_selection(
                preset_name=preset_name,
                hvac_mode=hvac_mode,
                current_hvac_mode=current_hvac_mode,
                last_valid_hvac_mode=last_valid_hvac_mode,
                min_temperature=min_temperature,
                max_temperature=max_temperature,
                fan_modes=fan_modes,
                current_fan_mode=fan_mode,
            )
            if (
                selection is not None
                and selection.temperature == temperature
                and selection.fan_mode == fan_mode
            ):
                return preset_name

        return PRESET_NONE

    @staticmethod
    def _get_preset_hvac_mode(
        hvac_mode: HVACMode,
        current_hvac_mode: HVACMode,
        last_valid_hvac_mode: HVACMode | None,
    ) -> HVACMode:
        """Return the HVAC mode used to resolve preset settings."""
        if current_hvac_mode is HVACMode.OFF and last_valid_hvac_mode is not None:
            return last_valid_hvac_mode
        return hvac_mode

    def _get_preset_settings(
        self, preset_name: str, hvac_mode: HVACMode
    ) -> GlobalClimatePresetData | None:
        """Return the settings for a preset and HVAC mode, if configured."""
        return self._presets.get(preset_name, {}).get(hvac_mode)

    @staticmethod
    def _clamp_temperature(
        temperature: int, min_temperature: int, max_temperature: int
    ) -> int:
        """Return a preset temperature within the climate's configured range."""
        return max(min_temperature, min(temperature, max_temperature))


class HvacModePresetManager:
    """Manage default temperature and fan settings for each climate."""

    def __init__(self) -> None:
        """Initialize an empty HVAC mode preset collection."""
        self._presets: dict[str, HvacModePresetData] = {}

    def get_temperature(
        self, climate_id: str, hvac_mode: HVACMode
    ) -> int | None:
        """Return the configured temperature for a climate and HVAC mode."""
        preset_data = self._presets.get(climate_id)
        return preset_data.temperatures.get(hvac_mode) if preset_data else None

    def set_temperature(
        self, climate_id: str, hvac_mode: HVACMode, value: int
    ) -> None:
        """Store the configured temperature for a climate and HVAC mode."""
        if hvac_mode not in (HVACMode.AUTO, HVACMode.COOL, HVACMode.HEAT):
            raise ValueError(
                f"Unsupported HVAC mode for temperature preset: {hvac_mode}"
            )
        self._get_or_create_preset_data(climate_id).temperatures[hvac_mode] = value

    def get_fan_mode(self, climate_id: str) -> str | None:
        """Return the configured fallback fan mode for a climate."""
        preset_data = self._presets.get(climate_id)
        return preset_data.fan_mode if preset_data else None

    def set_fan_mode(self, climate_id: str, fan_mode: str) -> None:
        """Store the configured fallback fan mode for a climate."""
        self._get_or_create_preset_data(climate_id).fan_mode = fan_mode

    def _get_or_create_preset_data(self, climate_id: str) -> HvacModePresetData:
        """Return a climate's preset data, creating it if needed."""
        return self._presets.setdefault(climate_id, HvacModePresetData())


class LastPresetHvacModeManager:
    """Share the last preset-compatible HVAC mode for each climate."""

    _SUPPORTED_MODES = (HVACMode.COOL, HVACMode.HEAT)

    def __init__(self) -> None:
        """Initialize shared in-memory HVAC mode state."""
        self._last_valid_modes: dict[str, HVACMode] = {}
        self._listeners: dict[str, set[Callable[[], None]]] = {}

    def get_last_valid_hvac_mode(self, climate_id: str) -> HVACMode | None:
        """Return the last preset-compatible HVAC mode for a climate."""
        return self._last_valid_modes.get(climate_id)

    def add_listener(
        self, climate_id: str, listener: Callable[[], None]
    ) -> Callable[[], None]:
        """Register a callback for changes to a climate's preset HVAC mode."""
        listeners = self._listeners.setdefault(climate_id, set())
        listeners.add(listener)

        def remove_listener() -> None:
            listeners.discard(listener)
            if not listeners:
                self._listeners.pop(climate_id, None)

        return remove_listener

    def update_last_valid_hvac_mode(
        self, climate_id: str, mode: HVACMode
    ) -> None:
        """Record a newly observed preset-compatible HVAC mode."""
        if mode not in self._SUPPORTED_MODES:
            return
        if self._last_valid_modes.get(climate_id) is mode:
            return

        self._last_valid_modes[climate_id] = mode
        for listener in tuple(self._listeners.get(climate_id, ())):
            listener()
