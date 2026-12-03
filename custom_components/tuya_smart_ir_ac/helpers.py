from __future__ import annotations

import math
from typing import Any
from datetime import datetime, timezone

from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import State
from homeassistant.util.unit_conversion import TemperatureConverter

from .const import (
    BATTERY_LEVELS,
    TUYA_FAN_MODES,
    TUYA_HVAC_MODES,
    TUYA_TEMP_UNIT,
)


def get_val(new_val, old_val):
    """Return new value if valid, otherwise return the old one."""
    return old_val if new_val is None or new_val == "" else new_val


def clamp_to_boundaries(value: float, min_boundary: float, max_boundary: float) -> float:
    """Clamp a given numeric value strictly within the specified minimum and maximum configuration boundaries."""
    return max(min_boundary, min(value, max_boundary))


def convert_to_float(value: Any) -> float | None:
    """Safely convert a value to float, returning None on failure."""
    try:
        return float(value)
    except (ValueError, TypeError):
        return None


def tuya_temp(temp: int | float) -> str:
    """Serialize an integer temperature for the Tuya string protocol."""
    return str(round(temp))


def tuya_mode(hvac_mode: str) -> str | None:
    """Reverse map Home Assistant HVAC mode to Tuya protocol mode."""
    for mode, mode_name in TUYA_HVAC_MODES.items():
        if hvac_mode == mode_name:
            return mode
    return None


def tuya_wind(fan_mode: str) -> str | None:
    """Reverse map Home Assistant Fan mode to Tuya protocol mode."""
    for mode, mode_name in TUYA_FAN_MODES.items():
        if fan_mode == mode_name:
            return mode
    return None


def hass_hvac_mode(mode: str) -> str | None:
    """Map Tuya protocol mode to Home Assistant HVAC mode."""
    return TUYA_HVAC_MODES.get(mode)


def hass_fan_mode(wind: str) -> str | None:
    """Map Tuya protocol wind code to Home Assistant Fan mode."""
    return TUYA_FAN_MODES.get(wind)


def hass_battery_state(battery: str) -> int | None:
    """Map Tuya battery state code to Home Assistant battery level/percentage."""
    return BATTERY_LEVELS.get(battery)


def hass_climate_temperature(temperature: Any) -> int | None:
    """Parse an incoming climate setpoint as the nearest whole degree."""
    float_val = convert_to_float(temperature)
    if float_val is None or not math.isfinite(float_val):
        return None

    return round(float_val)


def hass_sensor_temperature(temperature: Any) -> float | None:
    """Convert a sensor temperature received in tenths of a degree."""
    float_val = convert_to_float(temperature)
    if float_val is None:
        return None

    return float_val / 10.0


def hass_temp_unit(temp_unit: str) -> str | None:
    """Map Tuya temperature unit string to Home Assistant constant unit."""
    return TUYA_TEMP_UNIT.get(temp_unit)


def valid_sensor_state(sensor_state: State | None) -> bool:
    """Check if an external tracking sensor state is initialized, online and valid."""
    return (
        sensor_state is not None 
        and sensor_state.state not in (STATE_UNKNOWN, STATE_UNAVAILABLE)
    )


def valid_number_data(number_data: Any) -> bool:
    """Validate that restored Home Assistant number memory data contains a legitimate value."""
    return number_data is not None and number_data.native_value is not None


def convert_temperature(value: float, from_unit: str, to_unit: str) -> float:
    """Convert temperature between units, validating input feasibility."""
    if (
        from_unit == to_unit
        or from_unit not in TemperatureConverter.VALID_UNITS
        or to_unit not in TemperatureConverter.VALID_UNITS
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
    ):
        return value

    return TemperatureConverter.convert(value, from_unit, to_unit)


def normalize_tuya_payload(raw_list: list[dict[str, Any]], mapping: dict[str, str]) -> dict[str, Any]:
    """Normalize Tuya Data Point codes from API properties or Pulsar status lists."""
    normalized_map = {}
    for item in raw_list:
        if "code" in item:
            raw_code = item["code"]
            normalized_code = mapping.get(raw_code, raw_code)
            normalized_map[normalized_code] = item.get("value")
    return normalized_map


def extract_max_timestamp(properties: list[dict[str, Any]]) -> datetime | None:
    """Extract the latest native DP timestamp from property arrays."""
    max_ts: datetime | None = None
    for prop in properties:
        dp_time_ms = prop.get("time")
        if dp_time_ms:
            dt = datetime.fromtimestamp(dp_time_ms / 1000.0, tz=timezone.utc)
            if max_ts is None or dt > max_ts:
                max_ts = dt
    return max_ts
