"""Logical decoder for FHEM ``14_SD_WS.pm`` (various weather sensors).

Ports the receive/parse side of FHEM's ``14_SD_WS.pm`` (all 35 protocols in
``SD_WS_DecodingSubs``, including Bresser 5-in-1/6-in-1/7-in-1/lightning/Temeo,
TFA, Auriol, Conrad, EuroChron, Fine Offset WH2/WH31/WH40/WH51/WH57, Inkbird,
Sainlogic, EMOS, ADE, Atech, TS-FT002, BBQ thermometers, etc.).

Messages arrive as ``W<protocol>[x]#<hex>`` (or ``P<protocol>[x]#<hex>``).
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from typing import Any, Callable

from ..protocols import hex_str_to_bin_str
from .base import DecodedDevice, DispatchContext, register

_DMSG_PREFIX_RE = re.compile(r"^[WP](\d+)(x?)$")
_HEX_RE = re.compile(r"^[0-9A-F]+$")
_DIGITS_RE = re.compile(r"^\d+$")

_WIND_DIR_TXT = (
    "N",
    "NNE",
    "NE",
    "ENE",
    "E",
    "ESE",
    "SE",
    "SSE",
    "S",
    "SSW",
    "SW",
    "WSW",
    "W",
    "WNW",
    "NW",
    "NNW",
    "N",
)

# Soil moisture lookup table for Bresser SM60020 (protocol 115, type 4)
_MOISTURE_MAP = (0, 7, 13, 20, 27, 33, 40, 47, 53, 60, 67, 73, 80, 87, 93, 99)

_TREND_NAMES = ("consistent", "rising", "falling", "unknown")

_HEX_INVERT_TABLE = str.maketrans("0123456789ABCDEF", "FEDCBA9876543210")

# Protocols exempt from the -30..70 C ambient temperature plausibility range
_BBQ_PROTOCOLS = frozenset({"106", "113", "122"})


# ---------------------------------------------------------------------------
# Bit / math / CRC helpers (direct ports of 14_SD_WS.pm helpers)
# ---------------------------------------------------------------------------


def _binary_to_number(bit_data: str, fbit: int, lbit: int | None = None) -> int:
    """Port of ``SD_WS_binaryToNumber($binstr, $fbit, $lbit)`` (inclusive)."""
    if lbit is None:
        lbit = fbit
    if fbit < 0 or lbit < fbit or lbit >= len(bit_data):
        raise IndexError(f"bit slice {fbit}..{lbit} out of range (len={len(bit_data)})")
    return int(bit_data[fbit : lbit + 1], 2)


def _bin2dec(bits: str) -> int:
    """Port of ``SD_WS_bin2dec``."""
    if not bits:
        raise ValueError("empty bit string")
    return int(bits, 2)


def _fhem_round(value: float, digits: int = 0) -> float:
    """Half-away-from-zero rounding matching ``FHEM::Core::Utils::Math::round``."""
    factor = 10**digits
    if value >= 0:
        res = math.floor(value * factor + 0.5 + 1e-12) / factor
    else:
        res = -math.floor(-value * factor + 0.5 + 1e-12) / factor
    return 0.0 if res == 0.0 else res


def _crc8(data: bytes, poly: int = 0x31, init: int = 0x00) -> int:
    """MSB-first CRC-8 matching ``Digest::CRC->new(width => 8, poly => ..., init => ...)``."""
    crc = init & 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            if crc & 0x80:
                crc = ((crc << 1) ^ poly) & 0xFF
            else:
                crc = (crc << 1) & 0xFF
    return crc


def _lfsr_digest8_reflect(n_bytes: int, gen: int, key: int, raw_data: str) -> int:
    """Port of ``SD_WS_LFSR_digest8_reflect`` (TFA Drop protocol 54)."""
    total = 0
    for k in range(n_bytes - 1, -1, -1):
        data = int(raw_data[k * 2 : k * 2 + 2], 16)
        for i in range(8):
            if (data >> i) & 0x01:
                total ^= key
            if key & 0x80:
                key = ((key << 1) ^ gen) & 0xFF
            else:
                key = (key << 1) & 0xFF
    return total & 0xFF


def _crc16_lsb(n_bytes: int, polynomial: int, init: int, raw_data: str) -> int:
    """Port of ``SD_WS_crc16lsb`` (Inkbird protocol 123)."""
    remainder = init
    for byte_idx in range(n_bytes):
        data = int(raw_data[byte_idx * 2 : byte_idx * 2 + 2], 16)
        remainder ^= data
        for _ in range(8):
            if remainder & 1:
                remainder = (remainder >> 1) ^ polynomial
            else:
                remainder >>= 1
    return remainder


def _wh2_shift(raw_data: str) -> str:
    """Port of ``SD_WS_WH2SHIFT``: shift bit string right by 1, prepending '1'."""
    bits = "1" + hex_str_to_bin_str(raw_data)
    shifted = bits[:-1]
    digits = len(shifted) // 4
    return format(int(shifted, 2), "X").zfill(digits)


def _wind_dir_text(deg: float) -> str:
    idx = int(_fhem_round(deg / 22.5, 0))
    if 0 <= idx < len(_WIND_DIR_TXT):
        return _WIND_DIR_TXT[idx]
    return _WIND_DIR_TXT[idx % 16]


def _check_nibble_sum_38_135(raw_data: str) -> bool:
    """Shared nibble checksum for protocols 38 (NC-3911) and 135 (TFA 30.3255.02)."""
    n = [int(c, 16) for c in raw_data[:8]]
    sum1 = n[0] + n[2] + n[4] + 6
    sum2 = n[1] + n[3] + n[5] + 6 + (sum1 >> 4)
    return (sum1 & 0x0F) == n[6] and (sum2 & 0x0F) == n[7]


@dataclass
class _RawDecoded:
    """Intermediate protocol-specific decode result before normalisation."""

    model: str
    sensor_type: str
    sensor_id: str | int
    channel: int | str | None = None
    temp: float | None = None
    temp2: float | None = None
    temp3: float | None = None
    temp4: float | None = None
    hum: float | None = None
    is_soil_moisture: bool = False
    bat: str | None = None
    bat_voltage: float | None = None
    battery_percent: int | None = None
    bat_change: int | None = None
    wind_speed: float | None = None
    wind_gust: float | None = None
    wind_dir: float | None = None
    wind_dir_text: str | None = None
    rain: float | None = None
    raw_rain_counter: int | None = None
    send_counter: int | None = None
    sendmode: str | None = None
    trend: str | None = None
    beep: str | None = None
    adc: int | None = None
    distance_cm: int | None = None
    lightning_distance: float | None = None
    lightning_count: int | None = None
    repeat_count: int | None = None
    identified: str | None = None
    uv: float | None = None
    brightness_lux: float | None = None
    transmitter: str | None = None
    dcf: str | None = None
    dcf_status: str | None = None
    pm_2_5: int | None = None
    pm_10: int | None = None
    model_detail: str | None = None


_ProtoFunc = Callable[[str, str, bool], _RawDecoded | None]


# ---------------------------------------------------------------------------
# Per-protocol decoders (all 35 protocols from SD_WS_DecodingSubs)
# ---------------------------------------------------------------------------


def _decode_27(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 27: EuroChron EFTH-800, EFS-3110A."""
    if not re.fullmatch(r"[0-9A-F]{7}[08][0-9]{2}[0-9A-F]{2}", raw):
        return None
    if _crc8(bytes.fromhex(raw[:10]), poly=0x31, init=0x00) != int(raw[-2:], 16):
        return None
    channel = _binary_to_number(bits, 1, 3) + 1
    sensor_id = raw[1:4]
    bat = "ok" if bits[16] == "0" else "low"
    raw_t = _binary_to_number(bits, 18, 27)
    temp = (raw_t - 1024) / 10.0 if bits[17] == "0" else raw_t / 10.0
    hum = _binary_to_number(bits, 32, 35) * 10 + _binary_to_number(bits, 36, 39)
    return _RawDecoded(
        model="SD_WS_27_TH",
        sensor_type="EFTH-800, EFS-3110A",
        sensor_id=sensor_id,
        channel=channel,
        bat=bat,
        temp=temp,
        hum=float(hum),
    )


def _decode_33(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 33: E0001PA, s014, S522, TCM, TFA 30.3200, TX-EZ6."""
    if not re.fullmatch(r"[0-9A-F]{11}", raw):
        return None
    crc = 0
    for i in range(34):
        if int(bits[i]) == (crc & 1):
            crc >>= 1
        else:
            crc = (crc >> 1) ^ 12
    crc ^= _bin2dec(bits[34:38][::-1])
    if crc != _bin2dec(bits[38:42][::-1]):
        return None
    sensor_id = _binary_to_number(bits, 0, 9)
    raw_f = (
        _binary_to_number(bits, 22, 25) * 256
        + _binary_to_number(bits, 18, 21) * 16
        + _binary_to_number(bits, 14, 17)
    )
    temp = _fhem_round((raw_f - 1220) * 5 / 90.0, 1)
    hum = _binary_to_number(bits, 30, 33) * 16 + _binary_to_number(bits, 26, 29)
    channel = _binary_to_number(bits, 12, 13) + 1
    # Default ("other") battery bit position; FHEM per-device model attr overrides
    # (S522 / E0001PA / TX-EZ6) are not available in stateless decoding.
    bat = "ok" if bits[34] == "0" else "low"
    model = "SD_WS_33_TH" if hum != 0 else "SD_WS_33_T"
    return _RawDecoded(
        model=model,
        sensor_type="E0001PA, s014, S522, TCM, TFA 30.3200, TX-EZ6",
        sensor_id=sensor_id,
        channel=channel,
        temp=temp,
        hum=float(hum),
        bat=bat,
    )


def _decode_37(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 37: Bresser 7009994."""
    if not re.fullmatch(r"[0-9A-F]{2}[1235679ABDEF][0-9A-F]{3}[0-7][0-9A-F]{3,4}", raw):
        return None
    checksum = (
        _binary_to_number(bits, 0, 7)
        + _binary_to_number(bits, 8, 15)
        + _binary_to_number(bits, 16, 23)
        + _binary_to_number(bits, 24, 31)
    ) & 0xFF
    if checksum != _binary_to_number(bits, 32, 39):
        return None
    raw_temp = _binary_to_number(bits, 12, 23)
    temp_fh = raw_temp / 10.0 - 90.0
    temp_c = (temp_fh - 32.0) * 5.0 / 9.0
    # Match FHEM: sprintf("%.1f", $temp + 0.05)
    temp = float(f"{temp_c + 0.05:.1f}")
    hum = _binary_to_number(bits, 24, 31)
    channel = _binary_to_number(bits, 10, 11)
    sensor_id = raw[:2]
    bat = "ok" if bits[8] == "0" else "low"
    sendmode = "manual" if bits[9] == "1" else "auto"
    return _RawDecoded(
        model="SD_WS37_TH",
        sensor_type="Bresser 7009994",
        sensor_id=sensor_id,
        channel=channel,
        temp=temp,
        hum=float(hum),
        bat=bat,
        sendmode=sendmode,
    )


def _decode_38(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 38: Rosenstein & Soehne NC-3911 / NC-3912."""
    if not re.fullmatch(r"[0-9A-F]{9}", raw):
        return None
    if not _check_nibble_sum_38_135(raw):
        return None
    return _RawDecoded(
        model="SD_WS_38_T",
        sensor_type="NC-3911",
        sensor_id=raw[:2],
        bat="ok" if bits[8] == "1" else "low",
        beep="on" if bits[9] == "1" else "off",
        channel=_binary_to_number(bits, 10, 11),
        temp=(_binary_to_number(bits, 12, 23) - 500) / 10.0,
    )


def _decode_44(raw: str, bits: str, is_x: bool) -> _RawDecoded | None:
    """Protocol 44 / 44x: BresserTemeo."""
    if len(bits) != 72:
        return None
    bits = ("1" if is_x else "0") + bits
    # Each field's checksum is its inverted value 32 bits later
    for start, width in ((0, 8), (10, 2), (9, 1), (13, 7), (12, 1), (21, 11)):
        mask = (1 << width) - 1
        val = _binary_to_number(bits, start, start + width - 1)
        chk = _binary_to_number(bits, start + 32, start + width + 31) ^ mask
        if val != chk:
            return None
    sensor_id = _binary_to_number(bits, 13, 19)
    channel = _binary_to_number(bits, 10, 11)
    bat = "ok" if bits[9] == "0" else "low"

    t1 = _binary_to_number(bits, 21, 23)
    t2 = _binary_to_number(bits, 24, 27)
    t3 = _binary_to_number(bits, 28, 31)
    temp_val = float(f"{t1}{t2}.{t3}")
    temp: float | None
    if temp_val > 60:
        temp = None
    else:
        temp = -temp_val if bits[12] == "1" else temp_val

    h1 = _binary_to_number(bits, 0, 3)
    h2 = _binary_to_number(bits, 4, 7)
    hum_val = int(f"{h1}{h2}")
    hum: float | None = float(hum_val) if 1 <= hum_val <= 100 else None

    return _RawDecoded(
        model="BresserTemeo",
        sensor_type="BresserTemeo",
        sensor_id=sensor_id,
        channel=channel,
        bat=bat,
        temp=temp,
        hum=hum,
    )


def _decode_48(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 48: Funk-Thermometer JOKER TFA 30.3055, sender 30.3212."""
    if not re.match(r"^FF4[0-9A-F]{5}FF[0-9A-F]{2}", raw):
        return None
    if _crc8(bytes.fromhex(raw[:12]), poly=0x31, init=0xFF) != 0:
        return None
    temp = _binary_to_number(bits, 21, 31) / 10.0
    if bits[20] == "1":
        temp = -temp
    return _RawDecoded(
        model="SD_WS_48_T",
        sensor_type="Temperature transmitter",
        model_detail="TFA 30.3212",
        sensor_id=raw[3:5],
        temp=temp,
    )


def _decode_50(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 50: Opus XT300 soil moisture & temperature sensor."""
    if not re.match(r"^FF5[0-9A-F]{5}FF[0-9A-F]{2}", raw):
        return None
    chk = (
        int(raw[2:4], 16) + int(raw[4:6], 16) + int(raw[6:8], 16) + int(raw[8:10], 16)
    ) & 0xFF
    if chk != int(raw[10:12], 16):
        return None
    return _RawDecoded(
        model="SD_WS_50_SM",
        sensor_type="XT300",
        sensor_id=int(raw[2:4], 16) & 0x03,
        temp=float(int(raw[6:8], 16) - 40),
        hum=float(int(raw[4:6], 16)),
        is_soil_moisture=True,
        channel=_binary_to_number(bits, 12, 15) & 0x03,
    )


def _decode_51(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 51: Auriol IAN 275901, IAN 114324, IAN 60107."""
    if not re.fullmatch(r"[0-9A-F]{9}[1-3]", raw):
        return None
    return _RawDecoded(
        model="SD_WS_51_TH",
        sensor_type="Auriol IAN 275901, IAN 114324, IAN 60107",
        sensor_id=raw[:2],
        sendmode="manual" if bits[12] == "1" else "auto",
        bat="low" if bits[13] == "1" else "ok",
        trend=_TREND_NAMES[_binary_to_number(bits, 14, 15)],
        temp=_fhem_round((_binary_to_number(bits, 16, 27) - 1220) * 5 / 90.0, 1),
        hum=float(_binary_to_number(bits, 28, 31) * 10 + _binary_to_number(bits, 32, 35)),
        channel=_binary_to_number(bits, 38, 39),
    )


def _decode_53(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 53: Auriol AHFL 433 B2 IAN 314695."""
    if not re.fullmatch(r"[0-9A-F]{8}4[0-9A-F]{2}", raw):
        return None
    total = sum(_binary_to_number(bits, n, n + 3) for n in range(0, 36, 4)) & 0x3F
    if total != _binary_to_number(bits, 36, 41):
        return None
    raw_t = _binary_to_number(bits, 12, 23)
    temp = (raw_t - 4096) / 10.0 if bits[12] == "1" else raw_t / 10.0
    return _RawDecoded(
        model="SD_WS_53_TH",
        sensor_type="Auriol IAN 314695",
        sensor_id=raw[:2],
        bat="low" if bits[8] == "1" else "ok",
        channel=_binary_to_number(bits, 10, 11) + 1,
        temp=temp,
        hum=float(_binary_to_number(bits, 24, 30)),
    )


def _decode_54(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 54: TFA Drop Rainmeter 30.3233.01."""
    if not re.fullmatch(r"3[0-9A-F]{9}AA[0-9A-F]{4,5}", raw):
        return None
    checksum = _lfsr_digest8_reflect(7, 0x31, 0xF4, raw)
    if checksum != int(raw[14:16], 16):
        return None
    raw_msg = _binary_to_number(bits, 32, 39) + _binary_to_number(bits, 48, 55) * 256
    counter = raw_msg - 65526 if raw_msg > 65525 else raw_msg + 10
    return _RawDecoded(
        model="SD_WS_54_R",
        sensor_type="TFA 30.3233.01",
        sensor_id=raw[1:6],
        bat="ok" if bits[24] == "0" else "low",
        bat_change=int(bits[25]),
        send_counter=_binary_to_number(bits, 28, 30),
        raw_rain_counter=counter,
        rain=round(counter * 0.254, 6),
    )


def _decode_58(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 58: TFA 30.3208.02 / 30.3228.02 / FT007xx."""
    if not re.match(r"^4[56][0-9A-F]{11}", raw):
        return None
    mask = 0x7C
    checksum = 0x64
    for i in range(0, 10, 2):
        data = int(raw[i : i + 2], 16)
        for _ in range(8):
            bit = mask & 1
            mask = ((mask >> 1) | ((mask << 7) & 0xFF)) & 0xFF
            if bit:
                mask ^= 0x18
            if data & 0x80:
                checksum ^= mask
            data = (data << 1) & 0xFF
    if checksum != int(raw[10:12], 16):
        return None
    hum = _binary_to_number(bits, 32, 39) if raw[1] == "5" else 0
    model = "SD_WS_58_TH" if hum != 0 else "SD_WS_58_T"
    return _RawDecoded(
        model=model,
        sensor_type="TFA 30.3208.02, FT007xx",
        sensor_id=_binary_to_number(bits, 8, 15),
        bat="low" if bits[16] == "1" else "ok",
        channel=_binary_to_number(bits, 17, 19) + 1,
        temp=_fhem_round((_binary_to_number(bits, 20, 31) - 720) * 0.0556, 1),
        hum=float(hum),
    )


def _decode_64(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 64: Fine Offset WH2 / WH2A."""
    if len(bits) < 48:
        return None
    temptyp = bits[:8]
    if temptyp == "11111110":
        raw = _wh2_shift(raw)
        bits = hex_str_to_bin_str(raw)
        temptyp = bits[:8]
    elif temptyp == "11111101":
        raw = _wh2_shift(_wh2_shift(raw))
        bits = hex_str_to_bin_str(raw)
        temptyp = bits[:8]
    if temptyp != "11111111":
        return None

    if _crc8(bytes.fromhex(raw[2:12]), poly=0x31, init=0x00) != 0:
        return None
    if len(raw) == 14:
        checksum = (1 + sum(int(raw[i : i + 2], 16) for i in range(0, 12, 2))) & 0xFF
        if checksum != int(raw[12:14], 16):
            return None

    sensor_id = f"{_bin2dec(bits[12:18]):03X}"
    bat = "low" if bits[32] == "1" else "ok"
    sign = _bin2dec(bits[20:21])
    mag = _bin2dec(bits[21:32]) / 10.0
    temp = mag if sign == 0 else -mag
    hum = _bin2dec(bits[32:40])
    return _RawDecoded(
        model="SD_WS_WH2",
        sensor_type="WH2, WH2A",
        model_detail="WH2A" if len(raw) == 14 else "WH2",
        sensor_id=sensor_id,
        channel=0,
        bat=bat,
        temp=temp,
        hum=float(hum),
    )


def _decode_71(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 71: PV-8644 infactory Poolthermometer."""
    if not re.match(r"^5[A-F0-9]{6}F[A-F0-9]{2}", raw):
        return None
    return _RawDecoded(
        model="SD_WS71_T",
        sensor_type="PV-8644",
        sensor_id=_binary_to_number(bits, 4, 11),
        temp=(_binary_to_number(bits, 12, 23) - 2448) / 10.0,
        channel=_binary_to_number(bits, 26, 27),
    )


def _decode_84(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 84: Auriol IAN 283582, TECVANCE TV-4848."""
    if not re.fullmatch(r"[0-9A-F]{4}[01245689ACDE][0-9A-F]{5,6}", raw):
        return None
    temp_raw = _binary_to_number(bits, 20, 31)
    if temp_raw > 1023:
        temp_raw -= 4096
    return _RawDecoded(
        model="SD_WS_84_TH",
        sensor_type="Auriol IAN 283582, TV-4848",
        sensor_id=_binary_to_number(bits, 0, 7),
        hum=float(_binary_to_number(bits, 8, 15)),
        bat="ok" if bits[16] == "0" else "low",
        sendmode="manual" if bits[17] == "1" else "auto",
        channel=_binary_to_number(bits, 18, 19) + 1,
        temp=temp_raw / 10.0,
    )


def _decode_85(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 85: TFA 30.3222.02, TFA 30.3251.10, LaCrosse TX141W."""
    if not re.match(r"^[0-9A-F]{16}", raw):
        return None
    if _crc8(bytes.fromhex(raw[:14]), poly=0x31, init=0x00) != int(raw[14:16], 16):
        return None
    msg_type = bits[30:32]
    temp: float | None = None
    hum: float | None = None
    wind_speed: float | None = None
    wind_dir: float | None = None
    wind_dir_text: str | None = None

    if msg_type == "01":
        temp = (_binary_to_number(bits, 32, 43) - 500) / 10.0
        hum = float(_binary_to_number(bits, 48, 55))
    elif msg_type == "10":
        # Wind speed is already in m/s (1/10 m/s)
        wind_speed = _binary_to_number(bits, 32, 43) / 10.0
        wd = _binary_to_number(bits, 44, 55)
        if 0 <= wd <= 360:
            wind_dir = float(wd)
            wind_dir_text = _wind_dir_text(wind_dir)

    return _RawDecoded(
        model="SD_WS_85_THW",
        sensor_type="TFA 30.3222.02, TFA 30.3251.10, LaCrosse TX141W",
        sensor_id=raw[1:6],
        bat="ok" if bits[24] == "0" else "low",
        channel=_binary_to_number(bits, 26, 27) + 1,
        temp=temp,
        hum=hum,
        wind_speed=wind_speed,
        wind_dir=wind_dir,
        wind_dir_text=wind_dir_text,
    )


def _decode_89(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 89: TFA 30.3221.02."""
    if not re.fullmatch(r"[0-9A-F]{2}[01245689ACDE][0-9A-F]{7}", raw):
        return None
    return _RawDecoded(
        model="SD_WS_89_TH",
        sensor_type="TFA 30.3221.02",
        sensor_id=raw[:2],
        bat="ok" if bits[8] == "0" else "low",
        sendmode="manual" if bits[9] == "1" else "auto",
        channel=_binary_to_number(bits, 10, 11) + 1,
        temp=(_binary_to_number(bits, 12, 23) - 500) / 10.0,
        hum=float(_binary_to_number(bits, 24, 31)),
    )


def _decode_94(_raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 94: Atech wireless weather station (WS-308)."""
    converted = bits.replace("110", "1")
    if len(converted) < 24:
        return None
    sensor_id = f"{_bin2dec(converted[:8]):02X}"
    t100 = _binary_to_number(converted, 12, 15)
    t10 = _binary_to_number(converted, 16, 19)
    t1 = _binary_to_number(converted, 20, 23)
    if t100 > 9 or t10 > 9 or t1 > 9:
        return None
    sign = -1.0 if converted[10] == "1" else 1.0
    temp = round((t100 * 10 + t10 + t1 / 10.0) * sign, 1)
    return _RawDecoded(
        model="SD_WS_94_T",
        sensor_type="Atech",
        sensor_id=sensor_id,
        temp=temp,
    )


def _decode_106(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 106: BBQ Temperature Sensor GT-TMBBQ-01."""
    if len(bits) < 22:
        return None
    raw_temp = _binary_to_number(bits, 8, 21)
    temp_fh = raw_temp / 20.0 - 90.0
    temp = _fhem_round((temp_fh - 32.0) * 5.0 / 9.0, 1)
    return _RawDecoded(
        model="SD_WS_106_T",
        sensor_type="GT-TMBBQ-01",
        sensor_id=raw[:2],
        temp=temp,
    )


def _decode_107(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 107: Fine Offset / Ecowitt WH51, Froggit DP100, MISOL/1 soil moisture."""
    if not re.match(r"^51[0-9A-F]{26}", raw):
        return None
    if _crc8(bytes.fromhex(raw[:24]), poly=0x31, init=0x00) != int(raw[24:26], 16):
        return None
    checksum = sum(int(raw[i : i + 2], 16) for i in range(0, 26, 2)) & 0xFF
    if checksum != int(raw[26:28], 16):
        return None
    return _RawDecoded(
        model="SD_WS_107_H",
        sensor_type="WH51, DP100, MISOL/1",
        sensor_id=raw[2:8],
        bat_voltage=_fhem_round(_binary_to_number(bits, 35, 39) / 10.0, 1),
        adc=_binary_to_number(bits, 62, 71),
        hum=float(int(raw[12:14], 16)),
        is_soil_moisture=True,
    )


def _decode_108(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 108: Bresser 5-in-1, Bresser rain gauge, Fody E42/E43."""
    if not re.match(
        r"^[0-9A-F]{8}[0-9]{2}[0-9A-F][0-9]{3}[0-9A-F][0-9]{5}[0-9A-F][0-9]", raw
    ):
        return None
    typ = bits[10:12]
    model_detail_map = {
        "00": "Bresser 5-in-1, Fody E43 outdoor sensor",
        "01": "Fody E42 thermo-/hygro sensor",
        "11": "Bresser rain gauge",
    }
    model_detail = model_detail_map.get(typ, "SD_WS_108")

    wind_dir: float | None = None
    wind_dir_text: str | None = None
    wind_gust: float | None = None
    wind_speed: float | None = None
    if typ not in ("01", "11"):
        wd_raw = int(raw[6], 16)
        wind_dir = wd_raw * 22.5
        wind_dir_text = _WIND_DIR_TXT[wd_raw]
        wind_gust = (int(raw[7], 16) * 256 + int(raw[4:6], 16)) / 10.0
        wind_speed = int(raw[11] + raw[8:10]) / 10.0

    sgn = 1.0 if raw[23] == "0" else -1.0
    temp = sgn * float(f"{raw[15]}{raw[12]}.{raw[13]}")
    hum: float | None = None if typ == "11" else float(int(raw[16:18]))

    rain: float | None = None
    if typ != "01":
        rain = int(raw[20:22] + raw[18:20]) / 10.0
        if typ == "11":
            rain = round(rain * 2.5, 4)

    return _RawDecoded(
        model="SD_WS_108",
        sensor_type="Bresser_5in1, Bresser_rain_gauge, Fody_E42, Fody_E43",
        model_detail=model_detail,
        sensor_id=raw[:2],
        wind_dir=wind_dir,
        wind_dir_text=wind_dir_text,
        wind_gust=wind_gust,
        wind_speed=wind_speed,
        temp=temp,
        hum=hum,
        rain=rain,
        bat="ok" if raw[22] == "0" else "low",
        bat_change=int(bits[8]),
    )


def _decode_110(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 110: ADE WS1907 Weather station with rain gauge."""
    if len(bits) < 64:
        return None
    total = sum(_binary_to_number(bits, n, n + 7) for n in range(0, 56, 8)) & 0xFF
    if total != _binary_to_number(bits, 56, 63):
        return None
    raw_rain_msg = _binary_to_number(bits, 32, 39) * 256 + _binary_to_number(bits, 24, 31)
    counter = raw_rain_msg - 65526 if raw_rain_msg > 65525 else raw_rain_msg + 10
    raw_f = _binary_to_number(bits, 48, 55) * 256 + _binary_to_number(bits, 40, 47)
    temp = _fhem_round((raw_f - 1220) * 5 / 90.0, 1)
    return _RawDecoded(
        model="SD_WS_110_TR",
        sensor_type="ADE WS1907",
        sensor_id=raw[:4],
        bat="ok" if bits[16] == "0" else "low",
        bat_change=int(bits[17]),
        send_counter=_binary_to_number(bits, 20, 22),
        raw_rain_counter=counter,
        rain=round(counter * 0.1, 4),
        temp=temp,
    )


def _decode_111(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 111: TS-FT002 Water tank level monitor with temperature."""
    if not re.match(r"^5F[0-9A-F]{2}88[0-9A-F]{12}", raw):
        return None
    xor_val = _binary_to_number(bits, 0, 7)
    for n in range(8, 72, 8):
        xor_val ^= _binary_to_number(bits, n, n + 7)
    if xor_val != 0:
        return None
    distance_cm = (
        _bin2dec(bits[24:28][::-1]) * 16
        + _bin2dec(bits[28:32][::-1]) * 256
        + _bin2dec(bits[32:36][::-1])
    )
    temp = (
        _bin2dec(bits[48:52][::-1]) * 16
        + _bin2dec(bits[52:56][::-1]) * 256
        + _bin2dec(bits[40:44][::-1])
        - 400
    ) / 10.0
    return _RawDecoded(
        model="SD_WS_111_TL",
        sensor_type="TS-FT002",
        sensor_id=raw[2:4],
        distance_cm=distance_cm,
        temp=temp,
    )


def _decode_113(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 113: Wireless Grill Thermometer GFGT 433 B1."""
    if len(bits) < 32:
        return None
    raw_t1 = _binary_to_number(bits, 12, 13) * 256 + _binary_to_number(bits, 16, 23)
    raw_t2 = _binary_to_number(bits, 14, 15) * 256 + _binary_to_number(bits, 24, 31)
    t1 = _fhem_round(((raw_t1 - 90) - 32) * 5 / 9.0, 0)
    t2 = _fhem_round(((raw_t2 - 90) - 32) * 5 / 9.0, 0)
    return _RawDecoded(
        model="SD_WS_113_T",
        sensor_type="GFGT_433_B1",
        sensor_id=raw[:2],
        temp=t1,
        temp2=t2,
    )


def _decode_115(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 115: Bresser 6-in-1, new 5-in-1, 3-in-1, indoor, pool, SM60020."""
    if len(raw) < 34:
        return None
    sensor_kind = raw[12]
    msg_type = raw[33]
    model_detail_map = {
        "1": "Bresser 6-in-1, new 5-in-1, 3-in-1 outdoor sensor",
        "2": "Bresser Thermo-/hygro sensor",
        "3": "Bresser Pool thermometer",
        "4": "Bresser SM60020 Soil moisture/temperature sensor",
    }
    model_detail = model_detail_map.get(sensor_kind, "SD_WS_115")

    ch_prefix = "" if sensor_kind == "1" else sensor_kind
    channel = int(f"{ch_prefix}{_binary_to_number(bits, 53, 55)}")
    bat_change = int(bits[52])

    is_ws_rain = sensor_kind == "1" and msg_type == "1"
    bat: str | None = None if is_ws_rain else ("ok" if bits[110] == "1" else "low")

    wind_gust: float | None = None
    wind_speed: float | None = None
    wind_dir: float | None = None
    wind_dir_text: str | None = None
    if sensor_kind == "1":
        wg_str = raw[14:17].translate(_HEX_INVERT_TABLE)
        if _DIGITS_RE.fullmatch(wg_str):
            wind_gust = round(int(wg_str) * 0.1, 1)
        ws_str = (raw[18:20] + raw[17]).translate(_HEX_INVERT_TABLE)
        if _DIGITS_RE.fullmatch(ws_str):
            wind_speed = round(int(ws_str) * 0.1, 1)
        if _DIGITS_RE.fullmatch(raw[20:23]):
            wd = int(raw[20:23])
            wind_dir = float(wd)
            wind_dir_text = _wind_dir_text(wind_dir)

    temp: float | None = None
    if not is_ws_rain and _DIGITS_RE.fullmatch(raw[24:27]):
        raw_t = int(raw[24:27]) * 0.1
        if bits[108] == "1":
            raw_t = raw_t - 100.0 if raw_t > 60 else -raw_t
        temp = _fhem_round(raw_t, 1)

    hum: float | None = None
    is_soil = sensor_kind == "4"
    if not is_ws_rain and _DIGITS_RE.fullmatch(raw[28:30]):
        h_val = int(raw[28:30])
        if is_soil and 1 <= h_val <= 16:
            hum = float(_MOISTURE_MAP[h_val - 1])
        else:
            hum = float(h_val)

    rain: float | None = None
    if sensor_kind == "1" and msg_type == "1":
        rain_str = raw[24:30].translate(_HEX_INVERT_TABLE)
        if _DIGITS_RE.fullmatch(rain_str):
            rain = round(int(rain_str) * 0.1, 1)

    uv: float | None = None
    if sensor_kind == "1" and msg_type == "0":
        uv_str = raw[30:33].translate(_HEX_INVERT_TABLE)
        if _DIGITS_RE.fullmatch(uv_str):
            uv = round(int(uv_str) * 0.1, 1)

    return _RawDecoded(
        model="SD_WS_115",
        sensor_type="Bresser_6in1, new Bresser_5in1",
        model_detail=model_detail,
        sensor_id=raw[4:12],
        channel=channel,
        bat=bat,
        bat_change=bat_change,
        wind_gust=wind_gust,
        wind_speed=wind_speed,
        wind_dir=wind_dir,
        wind_dir_text=wind_dir_text,
        temp=temp,
        hum=hum,
        is_soil_moisture=is_soil,
        rain=rain,
        uv=uv,
    )


def _decode_116(raw: str, _bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 116: Fine Offset WH57 / Froggit DP60 / Ambient Weather WH31L lightning."""
    if not raw.startswith("57") or len(raw) < 18:
        return None
    if _crc8(bytes.fromhex(raw[:14]), poly=0x31, init=0x00) != int(raw[14:16], 16):
        return None
    checksum = sum(int(raw[i : i + 2], 16) for i in range(0, 16, 2)) & 0xFF
    if checksum != int(raw[16:18], 16):
        return None
    ident_map = {"0": "nothing", "1": "noise", "4": "disturbance", "8": "lightning"}
    ident = ident_map.get(raw[2], raw[2])
    return _RawDecoded(
        model="SD_WS_116",
        sensor_type="WH57, DP60, WH31L",
        sensor_id=raw[4:8],
        identified=ident,
        battery_percent=int(raw[9], 16) * 20,
        lightning_distance=float(int(raw[10:12], 16)),
        lightning_count=int(raw[12:14], 16),
    )


def _decode_117(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 117: Bresser 7-in-1 outdoor sensor & PM2.5/10 air quality meter."""
    if not re.match(
        r"^[0-9A-F]{8}[0-9]{3}[0-9A-F]{3}[0-9]{12}[0-9A-F]{2}[0-9]{3}[0-9A-F][0-9]{11}",
        raw,
    ):
        return None
    is_outdoor = raw[12] == "B"
    typ_num = int(raw[12], 16) ^ 0xA
    if typ_num == 1:
        model_detail = "Bresser 7-in-1 outdoor sensor"
    elif typ_num == 8:
        model_detail = "Bresser PM2.5/10 air quality meter"
    else:
        model_detail = "SD_WS_117"

    bat_change = 1 if bits[52] == "0" else 0
    channel: int | None = None if is_outdoor else ((int(raw[13], 16) ^ 0xA) & 0x07)

    if is_outdoor:
        wd = int(raw[8:11])
        raw_t = int(raw[28:31]) * 0.1
        if raw_t > 60:
            raw_t -= 100.0
        # Note: FHEM scales brightness by 0.001 (kLux); normalised base.py unit is lux.
        return _RawDecoded(
            model="SD_WS_117",
            sensor_type="Bresser_7in1",
            model_detail=model_detail,
            sensor_id=raw[4:8],
            bat_change=bat_change,
            wind_dir=float(wd),
            wind_dir_text=_wind_dir_text(float(wd)),
            wind_gust=round(int(raw[14:17]) * 0.1, 1),
            wind_speed=round(int(raw[17:20]) * 0.1, 1),
            rain=round(int(raw[20:26]) * 0.1, 1),
            temp=_fhem_round(raw_t, 1),
            bat="ok" if bits[125:127] == "00" else "low",
            hum=float(int(raw[32:34])),
            brightness_lux=float(int(raw[34:40])),
            uv=round(int(raw[40:43]) * 0.1, 1),
        )

    return _RawDecoded(
        model="SD_WS_117",
        sensor_type="Bresser_7in1",
        model_detail=model_detail,
        sensor_id=raw[4:8],
        channel=channel,
        bat_change=bat_change,
        pm_2_5=int(raw[22:25]),
        pm_10=int(raw[26:29]),
        bat_voltage=round(int(raw[42:45]) * 0.01, 2),
    )


def _decode_120(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 120: TFA 35.1077.54.S2 weather station."""
    if len(raw) < 20 or len(raw) % 2 != 0:
        return None
    if _crc8(bytes.fromhex(raw[2:]), poly=0x31, init=0x00) != 0:
        return None
    sensor_id = _binary_to_number(bits, 11, 18)
    bat = "ok" if bits[20] == "0" else "low"
    is_time = bits[19] == "1"

    if is_time:
        dcf = (
            f"20{_binary_to_number(bits, 47, 50)}{_binary_to_number(bits, 51, 54)}-"
            f"{bits[58]}{_binary_to_number(bits, 59, 62)}-"
            f"{_binary_to_number(bits, 65, 66)}{_binary_to_number(bits, 67, 70)} "
            f"{_binary_to_number(bits, 25, 26)}{_binary_to_number(bits, 27, 30)}:"
            f"{_binary_to_number(bits, 32, 34)}{_binary_to_number(bits, 35, 38)}:"
            f"{_binary_to_number(bits, 40, 42)}{_binary_to_number(bits, 43, 46)}"
        )
        return _RawDecoded(
            model="SD_WS_120",
            sensor_type="TFA_35.1077",
            sensor_id=sensor_id,
            bat=bat,
            dcf=dcf,
        )

    rain_cnt = _binary_to_number(bits, 55, 70)
    return _RawDecoded(
        model="SD_WS_120",
        sensor_type="TFA_35.1077",
        sensor_id=sensor_id,
        bat=bat,
        temp=round(_binary_to_number(bits, 21, 30) * 0.1 - 40.0, 1),
        hum=float(_binary_to_number(bits, 31, 38)),
        wind_speed=_fhem_round(_binary_to_number(bits, 39, 46) / 3.0, 1),
        wind_gust=_fhem_round(_binary_to_number(bits, 47, 54) / 3.0, 1),
        raw_rain_counter=rain_cnt,
        rain=round(rain_cnt * 0.3, 1),
    )


def _decode_122(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 122: TM40 4-probe wireless grill thermometer."""
    if len(bits) < 96:
        return None
    t4 = _binary_to_number(bits, 16, 31) / 10.0 if bits[81:84] == "000" else None
    t3 = _binary_to_number(bits, 32, 47) / 10.0 if bits[85:88] == "000" else None
    t2 = _binary_to_number(bits, 48, 63) / 10.0 if bits[89:92] == "000" else None
    t1 = _binary_to_number(bits, 64, 79) / 10.0 if bits[93:96] == "000" else None
    return _RawDecoded(
        model="SD_WS_122_T",
        sensor_type="TM40",
        sensor_id=raw[:4],
        temp=t1,
        temp2=t2,
        temp3=t3,
        temp4=t4,
        bat="ok" if bits[88] == "0" else "low",
        transmitter="on" if bits[92] == "0" else "off",
    )


def _decode_123(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 123: Inkbird IBS-P01R pool thermometer / ITH-20R."""
    if len(raw) < 36:
        return None
    calcsum = _crc16_lsb(16, 0xA001, 0x86F4, raw)
    checksum = int(raw[32:34], 16) + int(raw[34:36], 16) * 256
    if checksum != calcsum:
        return None

    def _s16_le(pos: int) -> float:
        val = int(raw[pos : pos + 2], 16) + int(raw[pos + 2 : pos + 4], 16) * 256
        return (((val ^ 0x8000) - 0x8000)) / 10.0

    temp2 = None if raw[24:28] == "1405" else _s16_le(24)
    hum = (
        None
        if raw[28:32] == "1405"
        else (int(raw[28:30], 16) + int(raw[30:32], 16) * 256) / 10.0
    )
    return _RawDecoded(
        model="SD_WS_123_T",
        sensor_type="IBS-P01R, ITH-20R",
        sensor_id=raw[16:20],
        bat_change=1 if bits[24] == "0" else 0,
        battery_percent=int(raw[14:16], 16),
        temp=_s16_le(20),
        temp2=temp2,
        hum=hum,
    )


def _decode_125(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 125: Fine Offset / Ecowitt WH31e, WH31b, DP50, DNT000005."""
    if not re.match(r"^(30|37|52)", raw):
        return None
    is_time = raw.startswith("52")
    crc_len = 20 if is_time else 12
    if len(raw) < crc_len + 2:
        return None
    if _crc8(bytes.fromhex(raw[:crc_len]), poly=0x31, init=0x00) != 0:
        return None
    checksum = sum(int(raw[i : i + 2], 16) for i in range(0, crc_len, 2))
    checksum = (checksum - int(raw[crc_len : crc_len + 2], 16)) & 0xFF
    if checksum != 0:
        return None

    if is_time:
        dcf = f"20{raw[6:8]}-{raw[8:10]}-{raw[10:12]} {raw[12:14]}:{raw[14:16]}:{raw[16:18]}"
        return _RawDecoded(
            model="SD_WS_125_TH",
            sensor_type="WH31e, WH31b, DP50, DNT000005",
            sensor_id=raw[2:4],
            dcf=dcf,
        )

    return _RawDecoded(
        model="SD_WS_125_TH",
        sensor_type="WH31e, WH31b, DP50, DNT000005",
        sensor_id=raw[2:4],
        channel=_binary_to_number(bits, 17, 19) + 1,
        bat="ok" if bits[20] == "0" else "low",
        temp=_fhem_round((_binary_to_number(bits, 22, 31) - 400) / 10.0, 1),
        hum=float(int(raw[8:10], 16)),
    )


def _decode_126(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 126: Fine Offset / Ecowitt WH40 rain gauge."""
    if not raw.startswith("40") or len(raw) < 18:
        return None
    if _crc8(bytes.fromhex(raw[:16]), poly=0x31, init=0x00) != 0:
        return None
    checksum = sum(int(raw[i : i + 2], 16) for i in range(0, 16, 2))
    checksum = (checksum - int(raw[16:18], 16)) & 0xFF
    if checksum != 0:
        return None
    raw_rain = int(raw[10:14], 16)
    v = int(bits[35:40], 2)
    bat = ("ok" if v > 11 else "low") if v != 0 else None
    bat_voltage = v / 10.0 if v != 0 else None
    return _RawDecoded(
        model="SD_WS_126_R",
        sensor_type="WH40",
        sensor_id=raw[2:8],
        raw_rain_counter=raw_rain,
        rain=round(raw_rain * 0.1, 1),
        bat=bat,
        bat_voltage=bat_voltage,
    )


def _decode_129(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 129: Sainlogic FT-0835, FT0300, FT-0310, FT020T, WS019T."""
    if not raw.startswith("FFD4") or len(raw) < 32:
        return None
    if _crc8(bytes.fromhex(raw[4:32]), poly=0x31, init=0xC0) != 0:
        return None
    ws = _fhem_round((int(bits[31]) * 256 + _binary_to_number(bits, 32, 39)) / 10.0, 1)
    wg = _fhem_round((int(bits[30]) * 256 + _binary_to_number(bits, 40, 47)) / 10.0, 1)
    wd = int(bits[29]) * 256 + _binary_to_number(bits, 48, 55)
    temp = _fhem_round((_binary_to_number(bits, 76, 87) - 320 - 400) * 5 / 90.0, 1)
    has_light = raw[28:30] != "FB"
    brightness = (
        float(int(bits[72]) * 65536 + _binary_to_number(bits, 96, 111))
        if has_light
        else None
    )
    uv = round(0.1 * int(raw[28:30], 16), 1) if has_light else None
    return _RawDecoded(
        model="SD_WS_129",
        sensor_type="FT-0835, FT0300, FT-0310, FT020T, WS019T",
        sensor_id=raw[5:7],
        bat="ok" if bits[28] == "0" else "low",
        wind_speed=ws,
        wind_gust=wg,
        wind_dir=float(wd),
        wind_dir_text=_wind_dir_text(float(wd)),
        rain=round(0.1 * int(raw[14:18], 16), 1),
        temp=temp,
        hum=float(_binary_to_number(bits, 88, 95)),
        brightness_lux=brightness,
        uv=uv,
    )


def _decode_131(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 131: Bresser lightning detector (Art.No. 7009976 / C3129A)."""
    if not re.match(r"^[0-9A-F]{9}[0-9]{2}[0-9A-F]{3}[0-9]{2}", raw):
        return None
    typ = int(raw[12], 16)
    model_detail = "Bresser lightning detector" if typ == 3 else "SD_WS_131"
    count = _binary_to_number(bits, 32, 35) * 100 + int(raw[9:11])
    return _RawDecoded(
        model="SD_WS_131",
        sensor_type="Bresser_lightning",
        model_detail=model_detail,
        sensor_id=raw[4:8],
        lightning_count=count,
        bat="low" if bits[44] == "0" else "ok",
        bat_change=1 if bits[52] == "0" else 0,
        lightning_distance=float(int(raw[14:16])),
    )


def _decode_135(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 135: TFA 30.3255.02 temperature sensor."""
    if not re.fullmatch(r"[0-9A-F]{8,9}", raw):
        return None
    if not _check_nibble_sum_38_135(raw):
        return None
    return _RawDecoded(
        model="SD_WS_135_T",
        sensor_type="TFA 30.3255.02",
        sensor_id=raw[:2],
        bat="ok" if bits[8] == "1" else "low",
        sendmode="manual" if bits[9] == "1" else "auto",
        channel=_binary_to_number(bits, 10, 11),
        temp=(_binary_to_number(bits, 12, 23) - 500) / 10.0,
    )


def _decode_136(raw: str, bits: str, _is_x: bool) -> _RawDecoded | None:
    """Protocol 136: EMOS E06016 wind, temperature, humidity sensor with DCF77."""
    if not re.fullmatch(r"[0-9A-F]{26}", raw):
        return None
    total = (170 + 165 + sum(_binary_to_number(bits, n, n + 7) for n in range(0, 88, 8))) & 0xFF
    if total != _binary_to_number(bits, 88, 95):
        return None
    dst = "CET" if bits[86] == "0" else "CEST"
    dcf = (
        f"{_binary_to_number(bits, 17, 23) + 2000}-"
        f"{_binary_to_number(bits, 24, 27):02d}-"
        f"{_binary_to_number(bits, 28, 32):02d} "
        f"{_binary_to_number(bits, 33, 37):02d}:"
        f"{_binary_to_number(bits, 38, 43):02d}:"
        f"{_binary_to_number(bits, 44, 49):02d} {dst}"
    )
    temp_raw = _binary_to_number(bits, 52, 63)
    if temp_raw > 1023:
        temp_raw -= 4096
    wd_raw = _binary_to_number(bits, 80, 83)
    return _RawDecoded(
        model="SD_WS_136_THW",
        sensor_type="EMOS E06016 wind",
        sensor_id=raw[2:4],
        dcf_status="ok" if bits[16] == "1" else "off",
        dcf=dcf,
        channel=_binary_to_number(bits, 50, 51) + 1,
        temp=temp_raw / 10.0,
        hum=float(_binary_to_number(bits, 65, 71)),
        wind_speed=_fhem_round(_binary_to_number(bits, 72, 79) * 0.295, 1),
        wind_dir=wd_raw * 22.5,
        wind_dir_text=_WIND_DIR_TXT[wd_raw],
        bat="ok" if bits[85] == "0" else "low",
        repeat_count=_binary_to_number(bits, 96, 103),
    )


PROTOCOL_DECODERS: dict[str, _ProtoFunc] = {
    "27": _decode_27,
    "33": _decode_33,
    "37": _decode_37,
    "38": _decode_38,
    "44": _decode_44,
    "48": _decode_48,
    "50": _decode_50,
    "51": _decode_51,
    "53": _decode_53,
    "54": _decode_54,
    "58": _decode_58,
    "64": _decode_64,
    "71": _decode_71,
    "84": _decode_84,
    "85": _decode_85,
    "89": _decode_89,
    "94": _decode_94,
    "106": _decode_106,
    "107": _decode_107,
    "108": _decode_108,
    "110": _decode_110,
    "111": _decode_111,
    "113": _decode_113,
    "115": _decode_115,
    "116": _decode_116,
    "117": _decode_117,
    "120": _decode_120,
    "122": _decode_122,
    "123": _decode_123,
    "125": _decode_125,
    "126": _decode_126,
    "129": _decode_129,
    "131": _decode_131,
    "135": _decode_135,
    "136": _decode_136,
}


def _build_readings(protocol: str, dec: _RawDecoded) -> dict[str, Any]:
    """Map decoded fields to normalised ``base.py`` reading keys."""
    readings: dict[str, Any] = {}
    is_bbq = protocol in _BBQ_PROTOCOLS

    if dec.temp is not None and (is_bbq or -60.0 < dec.temp < 70.0):
        readings["temperature"] = dec.temp
    if dec.temp2 is not None and (protocol in ("113", "122") or -60.0 < dec.temp2 < 70.0):
        readings["temperature_2"] = dec.temp2
    if dec.temp3 is not None and (protocol == "122" or -60.0 < dec.temp3 < 70.0):
        readings["temperature_3"] = dec.temp3
    if dec.temp4 is not None and (protocol == "122" or -60.0 < dec.temp4 < 70.0):
        readings["temperature_4"] = dec.temp4

    if dec.hum is not None:
        if dec.is_soil_moisture:
            if 0.0 <= dec.hum <= 100.0:
                readings["moisture"] = dec.hum
        elif 0.0 < dec.hum < 100.0:
            readings["humidity"] = dec.hum

    if dec.wind_speed is not None:
        readings["wind_speed"] = dec.wind_speed
    if dec.wind_gust is not None:
        readings["wind_gust"] = dec.wind_gust
    if dec.wind_dir is not None:
        readings["wind_direction"] = dec.wind_dir
    if dec.wind_dir_text is not None:
        readings["wind_direction_text"] = dec.wind_dir_text

    if dec.bat:
        readings["battery"] = dec.bat
    if dec.bat_voltage is not None:
        readings["battery_voltage"] = dec.bat_voltage
    if dec.battery_percent is not None:
        readings["battery_percent"] = dec.battery_percent
    if dec.bat_change is not None:
        readings["battery_changed"] = dec.bat_change

    if dec.channel is not None:
        readings["channel"] = int(dec.channel)

    if dec.rain is not None:
        readings["rain"] = dec.rain
    if dec.raw_rain_counter is not None:
        readings["raw_rain_counter"] = dec.raw_rain_counter
    if dec.send_counter is not None:
        readings["send_counter"] = dec.send_counter

    if dec.sendmode:
        readings["transmission"] = dec.sendmode
    if dec.trend:
        readings["trend"] = dec.trend
    if dec.beep is not None:
        readings["beep"] = dec.beep
    if dec.adc is not None:
        readings["adc"] = dec.adc
    if dec.distance_cm is not None:
        readings["distance"] = dec.distance_cm
    if dec.lightning_distance is not None:
        readings["lightning_distance"] = dec.lightning_distance
    if dec.lightning_count is not None:
        readings["lightning_count"] = dec.lightning_count
    if dec.repeat_count is not None:
        readings["repeat_count"] = dec.repeat_count
    if dec.identified is not None:
        readings["identified"] = dec.identified
    if dec.uv is not None:
        readings["uv"] = dec.uv
    if dec.brightness_lux is not None:
        readings["brightness"] = dec.brightness_lux
    if dec.transmitter is not None:
        readings["transmitter"] = dec.transmitter
    if dec.dcf is not None:
        readings["dcf"] = dec.dcf
    if dec.dcf_status is not None:
        readings["dcf_status"] = dec.dcf_status
    if dec.pm_2_5 is not None:
        readings["pm_2_5"] = dec.pm_2_5
    if dec.pm_10 is not None:
        readings["pm_10"] = dec.pm_10
    if dec.sensor_type:
        readings["sensor_type"] = dec.sensor_type
    if dec.model_detail:
        readings["model_detail"] = dec.model_detail

    return readings


@register("SD_WS")
def decode(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    """Decode an ``SD_WS`` dispatched message (``W<id>[x]#<hex>``)."""
    if not dmsg or "#" not in dmsg:
        return []
    prefix, raw_data = dmsg.split("#", 1)
    match = _DMSG_PREFIX_RE.fullmatch(prefix)
    if match is None:
        return []
    protocol = match.group(1)
    is_x = bool(match.group(2))

    raw_data = raw_data.strip().upper()
    if not raw_data or _HEX_RE.fullmatch(raw_data) is None:
        return []

    decoder = PROTOCOL_DECODERS.get(protocol)
    if decoder is None:
        return []

    try:
        bit_data = hex_str_to_bin_str(raw_data)
        dec = decoder(raw_data, bit_data, is_x)
    except (ValueError, IndexError, KeyError, ZeroDivisionError):
        return []

    if dec is None:
        return []

    # Plausibility checks (from SD_WS_Parse)
    if dec.temp is not None and protocol not in _BBQ_PROTOCOLS:
        if dec.temp < -30.0 or dec.temp > 70.0:
            return []
    if dec.hum is not None and dec.hum > 100.0:
        return []

    # Device ID naming (mirrors FHEM autocreate DEF)
    if protocol == "125" and dec.dcf is not None:
        device_id = "SD_WS_125_DCF"
    elif ctx.longids:
        device_id = f"{dec.model}_{dec.sensor_id}"
        if dec.channel is not None:
            device_id = f"{device_id}_{dec.channel}"
    else:
        device_id = dec.model
        if dec.channel is not None:
            device_id = f"{device_id}_{dec.channel}"

    readings = _build_readings(protocol, dec)
    return [
        DecodedDevice(
            module="SD_WS",
            device_id=device_id,
            model=dec.model,
            readings=readings,
            protocol_id=ctx.protocol_id or protocol,
            dmsg=dmsg,
        )
    ]
