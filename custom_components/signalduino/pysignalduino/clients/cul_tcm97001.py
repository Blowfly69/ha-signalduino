"""Decoder for FHEM core module 14_CUL_TCM97001 (SIGNALduino ``s...`` messages).

Ported from FHEM core ``14_CUL_TCM97001.pm``.

Supported models (all branches reachable via SIGNALduino ``s<hex>``):
- Length 8  (24-bit + 2-char suffix): ``ABS700``, ``TCM97...``
- Length 10 (32-bit + 2-char suffix): ``Mebus``, ``AURIOL`` (and ``Auriol_Z31743B`` check)
- Length 12 (36/40-bit + 2-char suffix): ``W174``, ``W044``, ``W132`` (Ventus W155 /
  ``TCM21....``), ``GT_WT_02``, ``Type1``, ``Prologue``, ``NC_WS``, ``Rubicson``,
  ``PFR_130``, ``KW9010``, ``KW9015``, ``Auriol_IAN``, ``Mebus7312``, ``AURIOL``,
  ``TCM218943``
- Length 14 (48-bit + 2-char suffix): ``NX7674``
- Fallback for valid length 8/10/12/14 unmatched payloads: ``Unknown``
"""

from __future__ import annotations

import re
from typing import Any

from ..protocols import hex_str_to_bin_str
from .base import DecodedDevice, DispatchContext, register

_HEX_RE = re.compile(r"^[0-9A-Fa-f]+$")

_TREND_NAMES: tuple[str, ...] = ("consistent", "falling", "rising", "unknown")
_WINDDIR_W132: tuple[str, ...] = ("N", "NE", "E", "SE", "S", "SW", "W", "NW", "N")

# Precomputed 4-bit nibble reversal table (0x0..0xF)
_NIBBLE_REV: tuple[int, ...] = tuple(
    int(f"{n:04b}"[::-1], 2) for n in range(16)
)


# ---------------------------------------------------------------------------
# Checksum & plausibility helpers
# ---------------------------------------------------------------------------

def _nibbles(msg: str) -> list[int]:
    return [int(c, 16) for c in msg]


def _reversed_nibbles(nibbles: list[int]) -> list[int]:
    return [_NIBBLE_REV[n] for n in nibbles]


def checksum_w174(nibbles: list[int]) -> bool:
    """Checksum for Ventus W174 rain gauge: n8 = (7 + sum(rev[0..7])) & 0xF."""
    if len(nibbles) < 9:
        return False
    rev = _reversed_nibbles(nibbles[:9])
    crc = (7 + sum(rev[:8])) & 0xF
    return crc == rev[8]


def checksum_w155(nibbles: list[int]) -> bool:
    """Checksum for Ventus W155 (W044/W132/W174): n8 = (15 - sum(rev[0..7])) & 0xF."""
    if len(nibbles) < 9:
        return False
    rev = _reversed_nibbles(nibbles[:9])
    crc = (15 - sum(rev[:8])) & 0xF
    return crc == rev[8]


def check_crc4_pfr130(nibbles: list[int]) -> bool:
    """XOR of nibbles 0..7 compared to nibble 8 (Pollin PFR-130)."""
    if len(nibbles) < 9:
        return False
    crc = 0
    for n in nibbles[:8]:
        crc ^= n
    return crc == nibbles[8]


def is_rain_pfr130(nibbles: list[int]) -> bool:
    """Bit 0 of nibble 2 == 0 indicates rain data for PFR-130."""
    if len(nibbles) < 9:
        return False
    return (nibbles[2] & 1) == 0


def check_crc_kw9010(nibbles: list[int]) -> bool:
    """Checksum for KW9010 / KW9015: n8 = sum(rev[0..7]) & 0xF."""
    if len(nibbles) < 9:
        return False
    rev = _reversed_nibbles(nibbles[:9])
    crc = sum(rev[:8]) & 0xF
    return crc == rev[8]


def check_crc_mebus(nibbles: list[int]) -> bool:
    """Checksum for Mebus: ((sum(n1..n6) - 1) & 0xF) == n0."""
    if len(nibbles) < 7:
        return False
    crc = (sum(nibbles[1:7]) - 1) & 0xF
    return crc == nibbles[0]


def check_crc_gtwt02(nibbles: list[int]) -> bool:
    """Checksum for GT_WT_02."""
    if len(nibbles) < 10:
        return False
    crc = sum(nibbles[:7]) + (nibbles[7] & 0xE)
    ref = (((nibbles[7] << 8) | (nibbles[8] << 4) | nibbles[9]) & 0x1F8) >> 3
    return (crc % 64) == ref


def check_crc_type1(nibbles: list[int]) -> bool:
    """Checksum for Type1."""
    if len(nibbles) < 10:
        return False
    crc = sum(nibbles[:8])
    ref = (((nibbles[7] << 8) | (nibbles[8] << 4) | nibbles[9]) & 0x1F8) >> 3
    return crc == ref


def check_crc_sduino_id33(bit_data: str) -> bool:
    """4-bit LFSR CRC for NX7674 (SIGNALduino protocol ID 33)."""
    if len(bit_data) < 42:
        return False
    crc = 0
    for i in range(34):
        if int(bit_data[i]) == (crc & 1):
            crc >>= 1
        else:
            crc = (crc >> 1) ^ 12
    crc ^= int(bit_data[34:38][::-1], 2)
    ref = int(bit_data[38:42][::-1], 2)
    return crc == ref


def check_auriol_z31743b(msg: str, nibbles: list[int]) -> bool:
    """Parity and nibble-2 check for Auriol_Z31743B (32-bit)."""
    bits = hex_str_to_bin_str(msg)
    if len(bits) < 32:
        return False
    parity = 0
    for ch in bits[:31]:
        parity ^= int(ch)
    if parity != int(bits[31]):
        return False
    if (nibbles[2] & 0x7) != 0:
        return False
    return True


def check_values(temp: float | None, humidity: float | None = None) -> bool:
    """Plausibility check matching ``checkValues`` in 14_CUL_TCM97001.pm."""
    if temp is None:
        return False
    if temp > 60 or temp < -30:
        return False
    if humidity is not None and (humidity < 0 or humidity > 100):
        return False
    return True


def _device_result(
    device_id: str,
    model: str,
    readings: dict[str, Any],
    ctx: DispatchContext,
    dmsg: str,
) -> list[DecodedDevice]:
    return [
        DecodedDevice(
            module="CUL_TCM97001",
            device_id=device_id,
            model=model,
            readings=readings,
            protocol_id=ctx.protocol_id,
            dmsg=dmsg,
        )
    ]


# ---------------------------------------------------------------------------
# Length-specific decoders
# ---------------------------------------------------------------------------

def _decode_len8(
    msg: str, nib: list[int], ctx: DispatchContext, dmsg: str, model_hint: str
) -> list[DecodedDevice] | None:
    tcm97_id = (nib[0] << 4) | nib[1]
    device_id = f"CUL_TCM97001_{tcm97_id}"

    # 1. ABS700
    if model_hint in ("Unknown", "ABS700"):
        temp = (((nib[2] << 4) | nib[3]) & 0x7F) + (nib[5] / 10.0)
        if (nib[2] & 0x8) == 0x8:
            temp = -temp
        temp = round(temp, 1)
        if check_values(temp):
            bat = "ok" if (nib[4] & 0x8) != 0x8 else "low"
            mode = "forced" if ((nib[4] & 0x4) >> 2) else "normal"
            return _device_result(
                device_id,
                "ABS700",
                {"temperature": temp, "battery": bat, "transmission": mode},
                ctx,
                dmsg,
            )

    # 2. TCM97...
    if model_hint in ("Unknown", "TCM97..."):
        temp_raw = (((nib[3] << 8) | (nib[4] << 4) | nib[5]) >> 2) & 0xFFFF
        negative = nib[2] & 0x3
        if negative == 0x3:
            temp_raw = -(((~temp_raw) & 0x03FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        if check_values(temp):
            bat = "low" if (nib[2] & 0x4) else "ok"
            mode = "forced" if (nib[5] & 0x1) else "normal"
            return _device_result(
                device_id,
                "TCM97...",
                {"temperature": temp, "battery": bat, "transmission": mode},
                ctx,
                dmsg,
            )

    return None


def _decode_len10(
    msg: str, nib: list[int], ctx: DispatchContext, dmsg: str, model_hint: str
) -> list[DecodedDevice] | None:
    # 1. Mebus
    if check_crc_mebus(nib) and model_hint in ("Unknown", "Mebus"):
        temp_raw = ((nib[3] << 8) | (nib[4] << 4) | nib[5]) & 0x3FF
        if (nib[3] & 0xC) == 0xC:
            temp_raw = -(((~temp_raw) & 0x03FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        if check_values(temp):
            id_type2 = (nib[1] << 4) | nib[2]
            bat = "ok" if ((nib[6] & 0x2) >> 1) else "low"
            mode = "forced" if (nib[6] & 0x1) else "normal"
            channel = (nib[6] & 0xC) >> 2
            return _device_result(
                f"CUL_TCM97001_{id_type2}",
                "Mebus",
                {
                    "temperature": temp,
                    "battery": bat,
                    "transmission": mode,
                    "channel": channel,
                },
                ctx,
                dmsg,
            )

    # 2. AURIOL / Auriol_Z31743B
    if model_hint in ("Unknown", "AURIOL", "Auriol_Z31743B"):
        if model_hint == "Auriol_Z31743B" and not check_auriol_z31743b(msg, nib):
            return None
        temp_raw = ((nib[3] << 8) | (nib[4] << 4) | nib[5]) & 0x7FF
        if (nib[3] & 0x8) == 0x8:
            temp_raw = -(((~temp_raw) & 0x07FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        if check_values(temp):
            id_type1 = (nib[0] << 4) | nib[1]
            bat = "ok" if ((nib[2] & 0x8) >> 3) else "low"
            mode = "forced" if ((nib[2] & 0x4) >> 2) else "normal"
            trend = _TREND_NAMES[nib[7] & 0x3]
            model = "AURIOL" if model_hint == "Unknown" else model_hint
            readings: dict[str, Any] = {"temperature": temp, "battery": bat}
            if model == "AURIOL":
                readings["trend"] = trend
                readings["transmission"] = mode
            return _device_result(
                f"CUL_TCM97001_{id_type1}", model, readings, ctx, dmsg
            )

    return None


def _decode_len12(
    msg: str, nib: list[int], ctx: DispatchContext, dmsg: str, model_hint: str
) -> list[DecodedDevice] | None:
    bit_data = hex_str_to_bin_str(msg)
    id_type1 = (nib[0] << 4) | nib[1]
    device_id = f"CUL_TCM97001_{id_type1}"

    # Note: Eurochron is skipped for SIGNALduino ($hash->{TYPE} !~ /^SIGNALduino/)
    # because SIGNALduino dispatches protocol 7 directly to SD_WS07.

    # 1. Ventus W174 rain gauge
    if checksum_w174(nib) and model_hint in ("Unknown", "W174"):
        rev = _reversed_nibbles(nib)
        if (rev[2] >> 1) == 3 and rev[3] == 0x03:
            bat = "low" if (rev[2] & 0x1) else "ok"
            rain_ticks = rev[4] + rev[5] * 16 + rev[6] * 256 + rev[7] * 4096
            rain = rain_ticks * 0.25
            return _device_result(
                device_id,
                "W174",
                {"rain": rain, "battery": bat},
                ctx,
                dmsg,
            )

    # 2. Ventus W155: W044 (temp/hum), W132 (wind), W174 (rain), TCM21....
    if checksum_w155(nib) and model_hint in ("Unknown", "TCM21....", "W044", "W132"):
        rev = _reversed_nibbles(nib)
        channel = int(bit_data[4:6], 2)
        bat = "low" if bit_data[8] == "1" else "ok"
        msgt = bit_data[9:11]
        readings: dict[str, Any] = {"channel": channel, "battery": bat}

        if msgt != "11":
            mode = "forced" if bit_data[11] == "1" else "normal"
            raw_t = rev[3] + rev[4] * 16 + rev[5] * 256
            if rev[5] > 3:
                temp = round(-(((~raw_t) & 0x03FF) + 1) / 10.0, 1)
            else:
                temp = round(raw_t / 10.0, 1)
            if rev[7] <= 9 and rev[6] <= 9:
                humidity = rev[7] * 10 + rev[6]
            else:
                humidity = int(f"{rev[7]}{rev[6]}")
            if check_values(temp, humidity):
                model = "W044" if model_hint == "Unknown" else model_hint
                readings["temperature"] = temp
                readings["humidity"] = humidity
                readings["transmission"] = mode
                return _device_result(device_id, model, readings, ctx, dmsg)
        else:
            if nib[3] == 0x8 and nib[4] == 0x0 and nib[5] == 0x0:
                wind_speed = round((rev[6] + rev[7] * 16) * 0.2, 2)
                readings["wind_speed"] = wind_speed
                return _device_result(device_id, "W132", readings, ctx, dmsg)
            if nib[3] in (0xE, 0xF):
                wind_gust = round((rev[6] + rev[7] * 16) * 0.2, 2)
                wind_dir_deg = (nib[3] & 0x1) + (rev[4] * 2) + (rev[5] * 32)
                wind_dir_idx = min(max(int(wind_dir_deg / 45), 0), len(_WINDDIR_W132) - 1)
                readings["wind_gust"] = wind_gust
                readings["wind_direction"] = float(wind_dir_deg)
                readings["wind_direction_index"] = wind_dir_idx
                readings["wind_direction_text"] = _WINDDIR_W132[wind_dir_idx]
                return _device_result(device_id, "W132", readings, ctx, dmsg)
            if nib[3] == 0xC:
                rain = (nib[4] + nib[5] + nib[6] + nib[7]) * 0.25
                readings["rain"] = rain
                return _device_result(device_id, "W174", readings, ctx, dmsg)

    # 3. GT_WT_02 / Type1
    is_gtwt02 = check_crc_gtwt02(nib)
    is_type1 = check_crc_type1(nib)
    if (is_gtwt02 or is_type1) and model_hint in ("Unknown", "GT_WT_02", "Type1"):
        temp_raw = ((nib[3] << 8) | (nib[4] << 4) | nib[5]) & 0x3FF
        if (nib[3] & 0xC) == 0xC:
            temp_raw = -(((~temp_raw) & 0x03FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        humidity = (((nib[6] << 4) | nib[7]) & 0x0FE) >> 1
        if humidity > 100:
            humidity = 100
        elif humidity < 20:
            humidity = 20

        if check_values(temp, humidity):
            channel = (nib[2] & 0x3) + 1
            bat = "ok" if (nib[2] & 0x8) != 0x8 else "low"
            mode = "forced" if ((nib[2] & 0x4) >> 2) else "normal"
            model = "GT_WT_02" if is_gtwt02 else "Type1"
            return _device_result(
                device_id,
                model,
                {
                    "temperature": temp,
                    "humidity": humidity,
                    "battery": bat,
                    "channel": channel,
                    "transmission": mode,
                },
                ctx,
                dmsg,
            )

    # 4. Prologue
    if model_hint == "Prologue" or (nib[0] == 0x9 and model_hint == "Unknown"):
        temp_raw = ((nib[4] << 8) | (nib[5] << 4) | nib[6]) & 0x3FFF
        if (nib[4] & 0xC) == 0xC:
            temp_raw = -(((~temp_raw) & 0x03FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        humidity: int | None = None
        if not (nib[7] == 0xC and nib[8] == 0xC):
            humidity = (nib[7] << 4) | nib[8]

        if check_values(temp, humidity):
            channel = (nib[3] & 0x3) + 1
            bat = "low" if ((nib[3] & 0x8) >> 3) else "ok"
            mode = "forced" if ((nib[3] & 0x4) >> 2) else "normal"
            readings = {
                "temperature": temp,
                "battery": bat,
                "channel": channel,
                "transmission": mode,
            }
            if humidity is not None and humidity >= 20:
                readings["humidity"] = humidity
            prologue_id = f"CUL_TCM97001_9_{(nib[1] << 4) | nib[2]}"
            return _device_result(prologue_id, "Prologue", readings, ctx, dmsg)

    # 5. NC_WS (PEARL NC7159, LogiLink WS0002)
    if model_hint == "NC_WS" or (nib[0] == 0x5 and model_hint == "Unknown"):
        temp_raw = ((nib[4] << 8) | (nib[5] << 4) | nib[6]) & 0x7FFF
        if (nib[4] & 0x8) == 0x8:
            temp_raw = -(((~temp_raw) & 0x07FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        humidity = ((nib[7] << 4) | nib[8]) & 0x7F

        if check_values(temp, humidity):
            channel = (nib[3] & 0x3) + 1
            bat = "ok" if ((nib[3] & 0x8) >> 3) else "low"
            mode = "forced" if ((nib[3] & 0x4) >> 2) else "normal"
            ncws_id = f"CUL_TCM97001_5_{(nib[1] << 4) | nib[2]}"
            return _device_result(
                ncws_id,
                "NC_WS",
                {
                    "temperature": temp,
                    "humidity": humidity,
                    "battery": bat,
                    "channel": channel,
                    "transmission": mode,
                },
                ctx,
                dmsg,
            )

    # 6. Rubicson
    if model_hint == "Rubicson" or (nib[2] == 0x8 and model_hint == "Unknown"):
        temp_raw = ((nib[3] << 8) | (nib[4] << 4) | nib[5]) & 0x3FF
        if (nib[3] & 0xC) == 0xC:
            temp_raw = -(((~temp_raw) & 0x03FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        if check_values(temp):
            return _device_result(
                device_id, "Rubicson", {"temperature": temp}, ctx, dmsg
            )

    # 7. Pollin PFR_130
    if (
        check_crc4_pfr130(nib)
        and is_rain_pfr130(nib)
        and model_hint in ("Unknown", "PFR_130")
    ):
        temp_raw = ((nib[3] << 8) | (nib[4] << 4) | nib[5]) & 0x7FF
        if (nib[3] & 0x8) == 0x8:
            temp_raw = -(((~temp_raw) & 0x07FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        rain_ticks = ((nib[2] << 8) | (nib[6] << 4) | nib[7]) & 0x3FF
        rain_mm = round(rain_ticks / 25.0 * 0.5, 4)

        if check_values(temp):
            bat = "low" if ((nib[2] & 0x8) >> 3) else "ok"
            mode = "forced" if ((nib[2] & 0x4) >> 2) else "normal"
            return _device_result(
                device_id,
                "PFR_130",
                {
                    "temperature": temp,
                    "rain": rain_mm,
                    "rain_ticks": rain_ticks,
                    "battery": bat,
                    "transmission": mode,
                },
                ctx,
                dmsg,
            )

    # 8. KW9010 / KW9015 (TFA 30.3161)
    if check_crc_kw9010(nib) and model_hint in ("Unknown", "KW9010", "KW9015"):
        rev = _reversed_nibbles(nib)
        raw_t = rev[3] + rev[4] * 16 + rev[5] * 256
        if rev[5] > 3:
            temp = round(-(((~raw_t) & 0x03FF) + 1) / 10.0, 1)
        else:
            temp = round(raw_t / 10.0, 1)
        rain_hum = (rev[7] << 4) | rev[6]
        channel = (nib[1] & 0xC) >> 2

        if model_hint == "Unknown":
            model = "KW9010" if channel > 0 else "KW9015"
        else:
            model = model_hint

        readings = {"temperature": temp}
        if model == "KW9010":
            hum_val = rain_hum - 156
            if not check_values(temp, hum_val):
                hum_val = None
            else:
                readings["humidity"] = hum_val
            valid = hum_val is not None
        else:
            valid = check_values(temp)
            if valid:
                readings["rain"] = round(rain_hum * 0.45, 4)

        if valid:
            bat = "low" if ((nib[2] & 0x8) >> 3) else "ok"
            mode = "forced" if (nib[2] & 0x1) else "normal"
            trend_raw = (nib[2] & 0x6) >> 1
            if trend_raw in (1, 2):
                trend_raw ^= 3
            readings["battery"] = bat
            readings["transmission"] = mode
            readings["trend"] = _TREND_NAMES[trend_raw]
            if channel > 0:
                readings["channel"] = channel
            return _device_result(device_id, model, readings, ctx, dmsg)

    # 9. Auriol_IAN
    if model_hint == "Auriol_IAN" or (
        nib[7] < 10 and nib[8] < 10 and 1 <= nib[9] <= 3 and model_hint == "Unknown"
    ):
        temp_raw = (nib[4] << 8) | (nib[5] << 4) | nib[6]
        temp = round((temp_raw - 1220) * 5 / 90.0, 1)
        humidity = nib[7] * 10 + nib[8] if (nib[7] < 10 and nib[8] < 10) else 101

        if check_values(temp, humidity):
            bat = "low" if ((nib[3] & 0x4) >> 2) else "ok"
            mode = "forced" if ((nib[3] & 0x8) >> 3) else "normal"
            trend = _TREND_NAMES[nib[3] & 0x3]
            channel = nib[9] & 0x3
            return _device_result(
                device_id,
                "Auriol_IAN",
                {
                    "temperature": temp,
                    "humidity": humidity,
                    "battery": bat,
                    "channel": channel,
                    "transmission": mode,
                    "trend": trend,
                },
                ctx,
                dmsg,
            )

    # 10. Mebus7312
    if model_hint == "Mebus7312" or (nib[6] == 0xF and model_hint == "Unknown"):
        temp_raw = (nib[3] << 8) | (nib[4] << 4) | nib[5]
        if temp_raw >= 3840:
            temp_raw -= 4096
        temp = round(temp_raw / 10.0, 1)
        humidity = (nib[7] << 4) | nib[8]

        if check_values(temp, humidity):
            channel = (nib[2] & 0x3) + 1
            bat = "ok" if ((nib[2] & 0x8) >> 3) else "low"
            readings = {
                "temperature": temp,
                "battery": bat,
                "channel": channel,
            }
            if humidity > 0:
                readings["humidity"] = humidity
            return _device_result(device_id, "Mebus7312", readings, ctx, dmsg)

    # 11. AURIOL (12-char fallback)
    if model_hint in ("Unknown", "AURIOL"):
        temp_raw = ((nib[3] << 8) | (nib[4] << 4) | nib[5]) & 0x7FF
        if (nib[3] & 0x8) == 0x8:
            temp_raw = -(((~temp_raw) & 0x07FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        if check_values(temp):
            bat = "ok" if ((nib[2] & 0x8) >> 3) else "low"
            mode = "forced" if ((nib[2] & 0x4) >> 2) else "normal"
            trend = _TREND_NAMES[nib[7] & 0x3]
            return _device_result(
                device_id,
                "AURIOL",
                {
                    "temperature": temp,
                    "battery": bat,
                    "transmission": mode,
                    "trend": trend,
                },
                ctx,
                dmsg,
            )

    # 12. TCM218943 (inverted bits)
    if model_hint in ("Unknown", "TCM218943"):
        temp_raw = (~(((nib[6] << 8) | (nib[7] << 4) | nib[8]) & 0x3FF)) & 0x03FF
        if ((~nib[6]) & 0xC) == 0xC:
            temp_raw = -(((~temp_raw) & 0x03FF) + 1)
        temp = round(temp_raw / 10.0, 1)
        humidity = (~((nib[4] << 4) | nib[5])) & 0xFF

        if check_values(temp, humidity):
            bat = "ok" if ((nib[2] & 0x8) >> 3) else "low"
            mode = "forced" if ((~(nib[2] & 0x1)) & 0x1) else "normal"
            readings = {
                "temperature": temp,
                "battery": bat,
                "transmission": mode,
            }
            if humidity >= 20:
                readings["humidity"] = humidity
            return _device_result(device_id, "TCM218943", readings, ctx, dmsg)

    return None


def _decode_len14(
    msg: str, nib: list[int], ctx: DispatchContext, dmsg: str, model_hint: str
) -> list[DecodedDevice] | None:
    bit_data = hex_str_to_bin_str(msg)
    id_type1 = (nib[0] << 4) | nib[1]
    device_id = f"CUL_TCM97001_{id_type1}"

    if check_crc_sduino_id33(bit_data) and model_hint in ("Unknown", "NX7674"):
        raw_t = int(bit_data[22:26] + bit_data[18:22] + bit_data[14:18], 2)
        temp = round((raw_t - 1220) * 5 / 90.0, 1)
        bat = "ok" if bit_data[35] == "0" else "low"
        channel = 1 if bit_data[2] == "0" else 2
        trend_raw = int(bit_data[36:38], 2)
        if trend_raw in (1, 2):
            trend_raw ^= 3
        trend = _TREND_NAMES[trend_raw]
        return _device_result(
            device_id,
            "NX7674",
            {
                "temperature": temp,
                "battery": bat,
                "channel": channel,
                "trend": trend,
            },
            ctx,
            dmsg,
        )

    return None


# ---------------------------------------------------------------------------
# Public decoder entry point
# ---------------------------------------------------------------------------

def decode_with_model(
    dmsg: str, ctx: DispatchContext, model_hint: str = "Unknown"
) -> list[DecodedDevice]:
    """Decode a ``s...`` message, optionally constraining to a known FHEM model."""
    if not dmsg or not dmsg.startswith("s") or len(dmsg) < 6:
        return []

    msg = dmsg[1:]
    # Strip optional ";sync0:sync1" suffix
    semi = msg.rfind(";")
    if semi != -1:
        msg = msg[:semi]

    if len(msg) not in (8, 10, 12, 14) or _HEX_RE.fullmatch(msg) is None:
        return []

    try:
        nib = _nibbles(msg)
        if len(msg) == 8:
            result = _decode_len8(msg, nib, ctx, dmsg, model_hint)
        elif len(msg) == 10:
            result = _decode_len10(msg, nib, ctx, dmsg, model_hint)
        elif len(msg) == 12:
            result = _decode_len12(msg, nib, ctx, dmsg, model_hint)
        else:  # len == 14
            result = _decode_len14(msg, nib, ctx, dmsg, model_hint)
    except (ValueError, IndexError):
        return []

    if result is not None:
        return result

    # Fallback: CUL_TCM97001_Unknown (matches FHEM behaviour for valid lengths 8/10/12/14)
    return _device_result(
        "CUL_TCM97001_Unknown",
        "Unknown",
        {"raw": msg[:-2]},
        ctx,
        dmsg,
    )


@register("CUL_TCM97001")
def decode(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    """Decode a SIGNALduino ``s...`` message for CUL_TCM97001 weather sensors."""
    return decode_with_model(dmsg, ctx, model_hint="Unknown")
