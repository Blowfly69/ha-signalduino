"""Decoder for FHEM module 14_Hideki (Hideki / TFA / Cresta / Bresser / Hama weather sensors).

Ported from RFFHEM ``FHEM/14_Hideki.pm``.

Supported sensor types (``data[3] & 0x1F``):
- ``30`` (0x1E): Thermo / Hygro sensor
- ``31`` (0x1F): Thermo-only sensor
- ``14`` (0x0E): Rain level meter
- ``12`` (0x0C): Anemometer (temperature, wind chill, wind speed, gust, direction)
- ``13`` (0x0D): UV sensor (temperature, channel, battery, package_number as in FHEM)
"""

from __future__ import annotations

import re
from typing import Any

from .base import DecodedDevice, DispatchContext, register

_MATCH_RE = re.compile(r"^P12#(75[A-Fa-f0-9]{14,30})")

COMFORT_LEVELS: dict[int, str] = {
    0: "Hum. OK. Temp. uncomfortable (>24.9 or <20)",
    1: "Wet. More than 69% RH",
    2: "Dry. Less than 40% RH",
    3: "Temp. and Hum. comfortable",
}

WIND_DIR_NAMES: tuple[str, ...] = (
    "N", "NNE", "NE", "ENE",
    "E", "ESE", "SE", "SSE",
    "S", "SSW", "SW", "WSW",
    "W", "WNW", "NW", "NNW",
)

_WIND_DIR_MAP: tuple[int, ...] = (
    0, 15, 13, 14, 9, 10, 12, 11,
    1, 2, 4, 3, 8, 7, 5, 6,
)


def second_check(byte_val: int) -> int:
    """Hideki second checksum step (LFSR / CRC-like byte transform)."""
    b = byte_val & 0xFF
    if (b & 0x80) == 0x80:
        b ^= 0x95
    c = b ^ (b >> 1)
    if (b & 1) == 1:
        c ^= 0x5F
    if (c & 1) == 1:
        b ^= 0x5F
    return (b ^ (c >> 1)) & 0xFF


def decrypt_and_check(raw_data: str) -> tuple[bool, list[int]]:
    """Verify both Hideki checksums and decrypt bytes ``1..count+1`` in place.

    Returns ``(ok, decrypted_bytes)``.
    """
    try:
        # Pair hex digits just like Perl's ``$rawData =~ /(..)/gx``
        n_bytes = len(raw_data) // 2
        data = [int(raw_data[i * 2 : i * 2 + 2], 16) for i in range(n_bytes)]
    except ValueError:
        return False, []

    if len(data) < 3:
        return False, data

    if data[0] != 0x75:
        return False, data

    # Decrypt byte 2 to obtain payload byte count
    count = ((data[2] ^ ((data[2] << 1) & 0xFF)) >> 1) & 0x1F
    if len(data) <= count + 2:
        return False, data

    cs1 = 0
    cs2 = 0
    for i in range(1, count + 2):
        raw_byte = data[i]
        cs1 ^= raw_byte
        cs2 = second_check(raw_byte ^ cs2)
        data[i] = raw_byte ^ ((raw_byte << 1) & 0xFF)

    check_idx = count + 2
    if cs1 != 0 or cs2 != data[check_idx]:
        return False, data

    return True, data


def _get_temperature(data: list[int]) -> float:
    temp = 100 * (data[5] & 0x0F) + 10 * (data[4] >> 4) + (data[4] & 0x0F)
    if not (data[5] & 0x80):
        temp = -temp
    return temp / 10.0


def _get_channel(data: list[int]) -> int:
    channel = data[1] >> 5
    if channel >= 5:
        channel -= 1
    return channel


def _get_humidity(data: list[int]) -> int:
    return 10 * (data[6] >> 4) + (data[6] & 0x0F)


def _get_battery(data: list[int]) -> str:
    return "ok" if (data[2] >> 6) == 3 else "low"


def _get_count(data: list[int]) -> int:
    return data[3] >> 6


def _get_comfort(data: list[int]) -> str | int:
    val = (data[7] >> 2) & 0x03
    return COMFORT_LEVELS.get(val, val)


def _get_rain(data: list[int]) -> float:
    # Matches 14_Hideki.pm verbatim: ($decodedData->[4] + $decodedData->[5]*0xff)*0.7
    return round((data[4] + data[5] * 0xFF) * 0.7, 4)


def _get_windchill(data: list[int]) -> float:
    wc = 100 * (data[7] & 0x0F) + 10 * (data[6] >> 4) + (data[6] & 0x0F)
    if not (data[7] & 0x80):
        wc = -wc
    return wc / 10.0


def _get_windspeed(data: list[int]) -> float:
    ws = (data[9] & 0x0F) * 100 + (data[8] >> 4) * 10 + (data[8] & 0x0F)
    return float(ws)


def _get_windgust(data: list[int]) -> float:
    wg = (data[10] >> 4) * 100 + (data[10] & 0x0F) * 10 + (data[9] >> 4)
    return float(wg)


def _get_winddir_index(data: list[int]) -> int:
    return _WIND_DIR_MAP[data[11] >> 4]


@register("Hideki")
def decode(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    """Decode a SIGNALduino ``P12#75...`` message for Hideki weather sensors."""
    match = _MATCH_RE.match(dmsg)
    if not match:
        return []

    raw_data = match.group(1)
    ok, data = decrypt_and_check(raw_data)
    if not ok or len(data) < 4:
        return []

    sensor_type = data[3] & 0x1F
    model = f"Hideki_{sensor_type}"
    sensor_id = f"{data[1]:02x}"

    try:
        channel = _get_channel(data)
        battery = _get_battery(data)
        package_number = _get_count(data)

        readings: dict[str, Any] = {
            "channel": channel,
            "battery": battery,
            "package_number": package_number,
        }

        if sensor_type == 30:  # Thermo / Hygro
            readings["temperature"] = _get_temperature(data)
            readings["humidity"] = _get_humidity(data)
            readings["comfort_level"] = _get_comfort(data)
        elif sensor_type == 31:  # Thermo only
            readings["temperature"] = _get_temperature(data)
        elif sensor_type == 14:  # Rain level meter
            readings["rain"] = _get_rain(data)
        elif sensor_type == 12:  # Anemometer
            wind_dir_idx = _get_winddir_index(data)
            readings["temperature"] = _get_temperature(data)
            readings["wind_chill"] = _get_windchill(data)
            readings["wind_speed"] = _get_windspeed(data)
            readings["wind_gust"] = _get_windgust(data)
            readings["wind_direction"] = wind_dir_idx * 22.5
            readings["wind_direction_index"] = wind_dir_idx
            readings["wind_direction_text"] = WIND_DIR_NAMES[wind_dir_idx]
        elif sensor_type == 13:  # UV sensor (partial support matching FHEM)
            readings["temperature"] = _get_temperature(data)
        else:
            return []
    except (IndexError, ValueError):
        return []

    if ctx.longids:
        device_id = f"{model}_{sensor_id}.{channel}"
    else:
        device_id = f"{model}_{channel}"

    return [
        DecodedDevice(
            module="Hideki",
            device_id=device_id,
            model=model,
            readings=readings,
            protocol_id=ctx.protocol_id,
            dmsg=dmsg,
        )
    ]
