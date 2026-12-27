"""Demodulation and protocol helper methods for SIGNALduino.

Python port of the demodulation, conversion, checksum, and send-preparation
helpers from ``FHEM::Devices::SIGNALduino::SD_Protocols`` (RFFHEM).

All public function names mirror the Perl subroutine names verbatim so
``protocol_data.py`` entries of the form ``{"__method__": "Name"}`` resolve
directly via :data:`METHODS` and :func:`get_method`.
"""

from __future__ import annotations

import logging
import re
from typing import Any, Callable

from .protocols import ProtocolStore, bin_str_to_hex_str

_LOGGER = logging.getLogger(__name__)

_INVERT_BITS = str.maketrans("01", "10")
_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")


# ---------------------------------------------------------------------------
# Internal CRC helper (pure Python equivalent of Perl Digest::CRC MSB-first)
# ---------------------------------------------------------------------------


def _crc_msb(data: bytes, width: int, poly: int, init: int = 0) -> int:
    """Compute an unreflected MSB-first CRC (matching Digest::CRC defaults)."""
    mask = (1 << width) - 1
    top_bit = 1 << (width - 1)
    crc = init & mask
    for byte in data:
        crc ^= byte << (width - 8)
        for _ in range(8):
            if crc & top_bit:
                crc = ((crc << 1) ^ poly) & mask
            else:
                crc = (crc << 1) & mask
    return crc


def _length_bounds_check(
    store: ProtocolStore, pid: str, length: int
) -> tuple[int, str] | None:
    """Check length_min / length_max using ProtocolStore, matching Perl msgs."""
    length_min = store.num(pid, "length_min", -1)
    if length_min is not None and length < length_min:
        return (-1, " message is to short")
    length_max = store.get(pid, "length_max")
    if length_max not in (None, "") and length > float(length_max):
        return (-1, " message is to long")
    return None


# ---------------------------------------------------------------------------
# General bit / parity / LFSR helpers
# ---------------------------------------------------------------------------


def mc2dmc(store: ProtocolStore | None, bit_data: str) -> str:
    """Remodulate a Manchester bit string to differential Manchester (DMC)."""
    del store
    if "0" in bit_data or "1" in bit_data:
        expanded = bit_data.replace("1", "lh").replace("0", "hl")
    else:
        expanded = bit_data
    out: list[str] = []
    for i in range(1, len(expanded) - 1, 2):
        out.append("0" if expanded[i] == expanded[i + 1] else "1")
    return "".join(out)


def dec2binppari(store: ProtocolStore | None, num: int) -> str:
    """Convert an 8-bit integer to binary string with even parity bit appended."""
    del store
    nbin = f"{int(num) & 0xFF:08b}"
    parity = 0
    for ch in nbin:
        parity ^= int(ch)
    return f"{nbin}{parity}"


def LFSR_digest16(
    store: ProtocolStore | None,
    num_bytes: int,
    gen: int,
    key: int,
    raw_data: str,
) -> int | tuple[int, str]:
    """Calculate 16-bit LFSR digest over ``num_bytes`` bytes of hex ``raw_data``."""
    del store
    if len(raw_data) < num_bytes * 2:
        return (-1, "LFSR_digest16, rawData is to short")

    lfsr = 0
    cur_key = key
    for k in range(num_bytes):
        data = int(raw_data[k * 2 : k * 2 + 2], 16)
        for i in range(7, -1, -1):
            if (data >> i) & 0x01:
                lfsr ^= cur_key
            if cur_key & 0x01:
                cur_key = (cur_key >> 1) ^ gen
            else:
                cur_key = cur_key >> 1
    return lfsr


def ConvITV1_tristateToBit(
    store: ProtocolStore | None, msg: str
) -> tuple[int, str]:
    """Convert ITv1 tristate symbols (0->00, 1->11, F->01, D->10) to bits."""
    del store
    mapping = {"0": "00", "1": "11", "F": "01", "D": "10"}
    converted = "".join(mapping.get(ch, ch) for ch in msg)
    return (1, converted)


def PreparingSend_FS20_FHT(
    store: ProtocolStore | None,
    pid: int | str,
    checksum_init: int,
    msg: str,
) -> str | None:
    """Prepare a raw SIGNALduino send string for FS20 (id=74) or FHT (id=73)."""
    pid_int = int(pid)
    if pid_int > 74 or pid_int < 73:
        return None

    newmsg = f"P{pid_int}#0000000000001"  # 12 bit preamble + 1 start bit
    total = int(checksum_init)
    for i in range(0, len(msg), 2):
        chunk = msg[i : i + 2]
        if len(chunk) < 2:
            break
        temp = int(chunk, 16)
        total += temp
        newmsg += dec2binppari(store, temp)

    newmsg += dec2binppari(store, total & 0xFF)
    repeats = pid_int - 71  # FS20(74)=3, FHT(73)=2
    return f"{newmsg}0P#R{repeats}"


def PreparingSend_KOPP_FC(
    store: ProtocolStore | None,
    blkctr_internal: str,
    keycode: str,
    trans_code1: str,
    trans_code2: str,
) -> str:
    """Calculate checksum and prepare a raw SIGNALduino send string for KOPP FC."""
    del store
    _LOGGER.debug("lib/PreparingSend_KOPP_FC, called with all parameters")
    dmsg = f"07{trans_code1}{blkctr_internal}{keycode}CC0F{trans_code2}"
    blkck = 0xAA
    for i in range(8):
        blkck ^= int(dmsg[i * 2 : i * 2 + 2], 16)
    dmsg += f"{blkck:02x}000000000000;"
    return f"SN;R=13;N=4;D={dmsg}"


# ---------------------------------------------------------------------------
# Manchester (MC) demodulation methods
# Signature: (store, name, bit_data, pid, mcbitnum) -> (rcode, result | None)
# ---------------------------------------------------------------------------


def MCRAW(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Default Manchester output helper: check length_max and return hex."""
    del name
    if mcbitnum is None:
        mcbitnum = len(bit_data)
    length_max = store.num(pid, "length_max", 0)
    if length_max is not None and mcbitnum > length_max:
        return (-1, " message is to long")
    return (1, bin_str_to_hex_str(bit_data))


def mcBit2Funkbus(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Demodulate Funkbus differential Manchester signals."""
    if mcbitnum is None:
        mcbitnum = len(bit_data)

    err = _length_bounds_check(store, pid, mcbitnum)
    if err is not None:
        return err

    _LOGGER.debug("lib/mcBitFunkbus, %s Funkbus: raw=%s", name, bit_data)
    s_bitmsg = mc2dmc(store, bit_data)

    if str(pid) == "119":
        pos = s_bitmsg.find("01100")
        if 0 <= pos < 5:
            s_bitmsg = "001" + s_bitmsg[pos:]
            if len(s_bitmsg) < 48:
                return (-1, "wrong bits at begin")
        else:
            return (-1, "wrong bits at begin")
    else:
        s_bitmsg = "0" + s_bitmsg
        if len(s_bitmsg) < 48:
            return (-1, "wrong bits at begin")

    xor_val = 0
    chk = 0
    parity = 0
    hex_parts: list[str] = []

    for i in range(6):
        data = int(s_bitmsg[i * 8 : i * 8 + 8], 2)
        hex_parts.append(f"{data:02X}")
        if i < 5:
            xor_val ^= data
        else:
            chk = data & 0x0F
            xor_val ^= data & 0xE0
            data &= 0xF0
        while data:
            parity ^= data & 1
            data >>= 1

    if parity == 1:
        return (-1, "parity error")

    xor_nibble = ((xor_val & 0xF0) >> 4) ^ (xor_val & 0x0F)
    result = 0
    if xor_nibble & 0x8:
        result ^= 0xC
    if xor_nibble & 0x4:
        result ^= 0x2
    if xor_nibble & 0x2:
        result ^= 0x8
    if xor_nibble & 0x1:
        result ^= 0x3

    if result != chk:
        return (-1, "checksum error")

    hex_out = "".join(hex_parts)
    bit49 = s_bitmsg[48:49]
    _LOGGER.debug(
        "lib/mcBitFunkbus, %s Funkbus: len=%d bit49=%s parity=%d res=%d chk=%d msg=%s hex=%s",
        name,
        len(s_bitmsg),
        bit49,
        parity,
        result,
        chk,
        s_bitmsg,
        hex_out,
    )
    return (1, hex_out)


def mcBit2Sainlogic(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Check and align Manchester signals from a Sainlogic weather sensor."""
    if mcbitnum is None:
        mcbitnum = len(bit_data)

    _LOGGER.debug(
        "%s: lib/mcBit2Sainlogic, protocol %s, lenght %d", name, pid, mcbitnum
    )
    _LOGGER.debug("%s: lib/mcBit2Sainlogic, %s", name, bit_data)

    length_max = store.num(pid, "length_max", 0)
    if length_max is not None and mcbitnum > length_max:
        return (-1, " message is to long")

    if mcbitnum < 128:
        start = bit_data.find("010100")
        _LOGGER.debug(
            "%s: lib/mcBit2Sainlogic, protocol %s, start found at pos %d",
            name,
            pid,
            start,
        )
        if start < 0 or start > 10:
            _LOGGER.debug(
                "%s: lib/mcBit2Sainlogic, protocol %s, start 010100 not found",
                name,
                pid,
            )
            return (-1, f"{name}: lib/mcBit2Sainlogic, start 010100 not found")
        while start < 10:
            bit_data = "1" + bit_data
            start = bit_data.find("010100")
        bit_data = bit_data[:128]
        mcbitnum = len(bit_data)

    _LOGGER.debug("%s: lib/mcBit2Sainlogic, %s", name, bit_data)
    length_min = store.num(pid, "length_min", 0)
    if length_min is not None and mcbitnum < length_min:
        return (-1, " message is to short")
    return (1, bin_str_to_hex_str(bit_data))


def mcBit2AS(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Extract AS (ArduinoSensor) message from Manchester bit data."""
    del mcbitnum
    message_start = bit_data.find("1100", 16)
    if message_start >= 0:
        _LOGGER.debug("lib/mcBit2AS, AS protocol detected")
        message_end = bit_data.find("1100", message_start + 16)
        if message_end == -1:
            message_end = len(bit_data)
        message_length = message_end - message_start

        err = _length_bounds_check(store, pid, message_length)
        if err is not None:
            return err

        msgbits = bit_data[message_start:]
        ashex = bin_str_to_hex_str(msgbits)
        _LOGGER.debug(
            "%s: AS, protocol converted to hex: (%s) with length (%d) bits",
            name,
            ashex,
            message_length,
        )
        return (1, ashex)
    return (-1, None)


def mcBit2Grothe(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Extract Grothe doorbell message from Manchester bit data."""
    del name
    if mcbitnum is None:
        mcbitnum = len(bit_data)

    bit_data = bit_data[:mcbitnum]
    preamble = "01000111"
    pos = bit_data.find(preamble)
    if pos < 0 or pos > 5:
        _LOGGER.debug(
            "lib/mcBit2Grothe, protocol id %s, start pattern (%s) not found",
            pid,
            preamble,
        )
        return (-1, f"Start pattern ({preamble}) not found")

    if pos == 1 and bit_data.startswith("0"):
        bit_data = bit_data[1:]

    bit_length = len(bit_data)
    ok, rtxt = store.length_in_range(pid, bit_length)
    if not ok:
        _LOGGER.debug("lib/mcBit2Grothe, protocol id %s, %s", pid, rtxt)
        return (-1, rtxt)

    hex_out = bin_str_to_hex_str(bit_data)
    _LOGGER.debug(
        "lib/mcBit2Grothe, protocol id %s detected, %s (%d)",
        pid,
        bit_data,
        bit_length,
    )
    return (1, hex_out)


def mcBit2Hideki(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Extract Hideki weather sensor message from Manchester bit data."""
    del name
    if mcbitnum is None:
        mcbitnum = len(bit_data)

    if mcbitnum == 89 and bit_data:
        bit0 = str(int(bit_data[0]) ^ 1)
        bit_data = bit0 + bit_data
        _LOGGER.debug(
            "lib/mcBit2Hideki, L=%d add bit %s at begin %s",
            mcbitnum,
            bit0,
            bit_data,
        )

    message_start = bit_data.find("10101110")
    invert = 0
    message_start_invert = bit_data.find("01010001")

    if message_start < 0 or (
        message_start_invert != -1
        and message_start > 0
        and message_start_invert < message_start
    ):
        bit_data = bit_data.translate(_INVERT_BITS)
        message_start = bit_data.find("10101110")
        invert = 1

    if message_start >= 0:
        _LOGGER.debug(
            "lib/mcBit2Hideki, Hideki protocol (invert=%d) detected", invert
        )
        message_end = bit_data.find("10101110", message_start + 71)
        if message_end == -1:
            message_end = len(bit_data)
        message_length = message_end - message_start

        err = _length_bounds_check(store, pid, message_length)
        if err is not None:
            return err

        hex_parts: list[str] = []
        for idx in range(message_start, message_end, 9):
            byte_bits = bit_data[idx : idx + 8]
            byte_rev = byte_bits[::-1]
            hex_parts.append(f"{int(byte_rev, 2):02X}")

        hidekihex = "".join(hex_parts)
        _LOGGER.debug(
            "lib/mcBit2Hideki, protocol converted to hex: %s with %d bits, messagestart %d",
            hidekihex,
            message_length,
            message_start,
        )
        return (1, hidekihex)

    _LOGGER.debug("lib/mcBit2Hideki, start pattern (10101110) not found")
    return (-1, None)


def mcBit2Maverick(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Extract Maverick BBQ thermometer message from Manchester bit data."""
    del store, name, pid, mcbitnum
    match = re.search(r"(101010101001100110010101)", bit_data)
    if match:
        header_pos = match.end(1)
        _LOGGER.debug(
            "lib/mcBit2Maverick, protocol detected: header_pos = %d", header_pos
        )
        hex_out = bin_str_to_hex_str(bit_data[header_pos : header_pos + 26 * 4])
        return (1, hex_out)
    return (-1, None)


def mcBit2OSV1(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Decode Oregon Scientific v1 Manchester bits and translate to RFXSensor format."""
    if mcbitnum is None:
        mcbitnum = len(bit_data)

    err = _length_bounds_check(store, pid, mcbitnum)
    if err is not None:
        return err

    if len(bit_data) < 32:
        return (-1, " message is to short")

    if bit_data[20] != "0":
        bit_data = bit_data.translate(_INVERT_BITS)

    calcsum = (
        int(bit_data[0:8][::-1], 2)
        + int(bit_data[8:16][::-1], 2)
        + int(bit_data[16:24][::-1], 2)
    )
    calcsum = (calcsum & 0xFF) + (calcsum >> 8)
    checksum = int(bit_data[24:32][::-1], 2)

    if calcsum != checksum:
        return (
            -1,
            f"OSV1 - ERROR checksum not equal: {calcsum} != {checksum}",
        )

    _LOGGER.debug("lib/mcBit2OSV1, input data: %s", bit_data)

    channel = bit_data[6:8]
    channel_map = {"00": "0001", "10": "0010", "01": "0011"}
    if channel not in channel_map:
        return (-1, f"{name}: OSV1 - ERROR channel not valid: {channel}")

    new_bits = (
        "00001010"  # Byte 0: Id1 = 0x0A
        "01001101"  # Byte 1: Id2 = 0x4D
        + channel_map[channel]  # Byte 2 h: Channel
        + "0000"  # Byte 2 l
        + "0000"  # Byte 3 h: address
        + bit_data[0:4][::-1]  # Byte 3 l: rolling code
        + bit_data[8:12][::-1]  # Byte 4 h: T 0.1
        + "0"
        + bit_data[23:24]
        + "00"  # Byte 4 l: battery
        + bit_data[16:20][::-1]  # Byte 5 h: T 10
        + bit_data[12:16][::-1]  # Byte 5 l: T 1
        + "0000"  # Byte 6 h
        + bit_data[21:22]
        + "000"  # Byte 6 l: temperature sign
        + "00000000"  # Byte 7
    )

    new_checksum = 0
    for i in range(0, 64, 4):
        new_checksum += int(new_bits[i : i + 4], 2)
    new_checksum = (new_checksum - 0xA) & 0xFF
    new_bits += f"{new_checksum:08b}00000000"

    osv1hex = "50" + (bin_str_to_hex_str(new_bits) or "")
    _LOGGER.debug(
        "lib/mcBit2OSV1, protocol id %s translated to RFXSensor format: %s",
        pid,
        osv1hex,
    )
    return (1, osv1hex)


def mcBit2OSV2o3(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Extract Oregon Scientific v2.1 or v3 message from Manchester bit data."""
    del name
    if mcbitnum is None:
        mcbitnum = len(bit_data)

    # Try OSV2 first
    m_v2 = re.search(r"^.?((?:01){12,17}).?10011001", bit_data)
    if m_v2:
        preamble_pos = m_v2.end(1)
        _LOGGER.debug(
            "lib/mcBit2OSV2, mesprotocol detected: preamble_pos = %d",
            preamble_pos,
        )
        if preamble_pos < 24:
            return (-1, " sync not found")

        message_end: int | None = None
        m_end = re.search(r"^.{44,}(01){16,17}.?10011001", bit_data)
        if m_end:
            message_end = m_end.start(1)
        if message_end is None or message_end < preamble_pos:
            message_end = len(bit_data)
        else:
            message_end += 16
            _LOGGER.debug(
                "lib/mcBit2OSV2, message end pattern found at pos %d lengthBitData=%d",
                message_end,
                len(bit_data),
            )

        message_length = (message_end - preamble_pos) / 2
        length_min = store.num(pid, "length_min", -1)
        if length_min is not None and message_length < length_min:
            return (-1, " message is to short")
        length_max = store.get(pid, "length_max")
        if length_max not in (None, "") and message_length > float(length_max):
            return (-1, " message is to long")

        hex_parts: list[str] = []
        for idx in range(preamble_pos, message_end, 16):
            if message_end - idx < 8:
                break
            osv2byte = bit_data[idx : idx + 16]
            rv_chars = [osv2byte[p] for p in range(0, len(osv2byte), 2)]
            rvosv2byte = "".join(reversed(rv_chars)).translate(_INVERT_BITS)
            val = int(rvosv2byte, 2)
            if len(rvosv2byte) == 8:
                hex_parts.append(f"{val:02X}")
            else:
                hex_parts.append(f"{val:X}")

        osv2hex_body = "".join(hex_parts)
        osv2len = len(osv2hex_body) * 4
        osv2hex = f"{osv2len:02X}{osv2hex_body}"
        _LOGGER.debug(
            "lib/mcBit2OSV2, protocol converted to hex: (%s) with length %d bits",
            osv2hex,
            osv2len,
        )
        return (1, osv2hex)

    # Try OSV3
    m_v3 = re.search(r"1{12,24}(0101)", bit_data)
    if m_v3:
        preamble_pos = m_v3.start(1)
        msg_start = preamble_pos + 4
        m_v3_end = re.compile(r".+?(1{24})0101", re.DOTALL).match(
            bit_data, m_v3.end()
        )
        if m_v3_end:
            message_end = m_v3_end.start(1)
            _LOGGER.debug(
                "lib/mcBit2OSV2, protocol OSV3 with two messages detected: length of second message = %d",
                mcbitnum - message_end - 28,
            )
        else:
            message_end = mcbitnum

        message_length_i = message_end - msg_start
        _LOGGER.debug(
            "lib/mcBit2OSV2, protocol OSV3 detected: msg_start = %d, message_length = %d",
            msg_start,
            message_length_i,
        )
        length_min = store.num(pid, "length_min", -1)
        if length_min is not None and message_length_i < length_min:
            return (
                -1,
                f" message with length ({message_length_i}) is to short",
            )

        nibble_parts: list[str] = []
        for idx in range(msg_start, message_end, 4):
            if len(bit_data) - idx < 4:
                break
            nibble = bit_data[idx : idx + 4][::-1]
            nibble_parts.append(f"{int(nibble, 2):X}")

        osv3hex = "".join(nibble_parts)
        _LOGGER.debug("lib/mcBit2OSV2, protocol OSV3 = %s", osv3hex)

        korr = 10
        if len(osv3hex) > 3 and osv3hex[1] != "A":
            n1 = osv3hex[1]
            korr = int(osv3hex[3], 16)
            osv3hex = osv3hex[0] + "A" + osv3hex[2] + n1 + osv3hex[4:]

        ins_korr = f"{korr:X}"
        if osv3hex.endswith("00"):
            osv3hex = osv3hex[:-2]

        osv3len = len(osv3hex)
        osv3hex += "0"
        turn0 = osv3hex[5 : 5 + osv3len - 4]
        turn_parts: list[str] = []
        for idx in range(0, osv3len - 5, 2):
            turn_parts.append(turn0[idx + 1 : idx + 2] + turn0[idx : idx + 1])
        turn = "".join(turn_parts)

        osv3hex = (osv3hex[:5] + ins_korr + turn)[: osv3len + 1]
        osv3hex = f"{len(osv3hex) * 4:02X}{osv3hex}"
        _LOGGER.debug(
            "lib/mcBit2OSV2, protocol OSV3 converted to hex: (%s) with length (%d) bits",
            osv3hex,
            (len(osv3hex) - 2) * 4,
        )
        return (1, osv3hex)

    return (-1, None)


def mcBit2OSPIR(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Extract Oregon Scientific PIR message from Manchester bit data."""
    del store, name, pid, mcbitnum
    match = re.search(r"(1{14}|0{14})", bit_data)
    if match:
        _LOGGER.debug(
            "lib/mcBit2OSPIR, protocol detected: header_pos = %d", match.end(1)
        )
        return (1, bin_str_to_hex_str(bit_data))
    return (-1, None)


def mcBit2SomfyRTS(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Extract Somfy RTS message from Manchester bit data."""
    del store, name, pid
    if mcbitnum is None:
        mcbitnum = len(bit_data)

    _LOGGER.debug("lib/mcBit2SomfyRTS, bitdata: %s (%d)", bit_data, mcbitnum)
    if mcbitnum == 57:
        bit_data = bit_data[1:57]
        _LOGGER.debug(
            "lib/mcBit2SomfyRTS, bitdata: %s, truncated to length: %d",
            bit_data,
            len(bit_data),
        )
    return (1, bin_str_to_hex_str(bit_data))


def mcBit2TFA(
    store: ProtocolStore,
    name: str,
    bit_data: str,
    pid: str,
    mcbitnum: int | None = None,
) -> tuple[int, str | None]:
    """Extract TFA 30.3208.0 message requiring at least two identical repeats."""
    del name
    if mcbitnum is None:
        mcbitnum = len(bit_data)

    match = re.search(r"(1{9}101)", bit_data)
    if not match:
        return (-1, None)

    preamble_pos = match.end(1)
    _LOGGER.debug("lib/mcBit2TFA, 30.3208.0 preamble_pos = %d", preamble_pos)
    if preamble_pos <= 0:
        return (-1, " sync not found")

    messages: list[str] = []
    i = 1
    retmsg = ""
    while True:
        message_end = bit_data.find("1111111111101", preamble_pos)
        if message_end < preamble_pos:
            message_end = mcbitnum
        message_length = message_end - preamble_pos

        part_str = bit_data[preamble_pos : preamble_pos + message_length]
        _LOGGER.debug(
            "lib/mcBit2TFA, message start(%d)=%d end=%d with length=%d",
            i,
            preamble_pos,
            message_end,
            message_length,
        )

        ok, rtxt = store.length_in_range(pid, message_length)
        if ok:
            hex_part = bin_str_to_hex_str(part_str)
            if hex_part is not None:
                messages.append(hex_part)
                _LOGGER.debug("lib/mcBit2TFA, message part(%d)=%s", i, hex_part)
        else:
            retmsg = ", " + rtxt

        next_pos = bit_data.find("1101", message_end)
        preamble_pos = next_pos + 4
        i += 1
        if message_end >= mcbitnum or i >= 10:
            break

    if i == 10:
        return (i, f"loop error, please report this data {bit_data}")

    seen: dict[str, int] = {}
    dupmessages: list[str] = []
    for msg in messages:
        cnt = seen.get(msg, 0)
        if cnt == 1:
            dupmessages.append(msg)
        seen[msg] = cnt + 1

    if dupmessages:
        _LOGGER.debug(
            "lib/mcBit2TFA, repeated hex %s found %d times",
            dupmessages[0],
            seen[dupmessages[0]],
        )
        return (1, dupmessages[0])
    return (-1, f" no duplicate found{retmsg}")


# ---------------------------------------------------------------------------
# postDemodulation methods
# Signature: (store, name, bits: list[str]) -> tuple[int, list[str]]
# ---------------------------------------------------------------------------


def postDemo_EM(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Post-demodulation check and bit reordering for ELV EM1000."""
    del store, name
    bit_list = [str(b) for b in bits]
    msg = "".join(bit_list)
    msg_start = msg.find("0000000001")
    sub_msg = msg[msg_start + 10 :] if msg_start >= 0 else msg
    msg_length = len(sub_msg)

    if msg_start > 0 and msg_length == 89:
        new_msg_parts: list[str] = []
        crcbyte = ""
        msgcrc = 0
        for count in range(0, msg_length + 1, 9):
            crcbyte = sub_msg[count : count + 8]
            if count < msg_length - 10:
                start_idx = msg_start + 10 + count
                new_msg_parts.extend(
                    reversed(bit_list[start_idx : start_idx + 8])
                )
                msgcrc ^= int(crcbyte, 2)
        if crcbyte and msgcrc == int(crcbyte, 2):
            return (1, new_msg_parts)

        _LOGGER.debug("lib/postDemo_EM, protocol - CRC ERROR")
        return (0, [])

    _LOGGER.debug(
        "lib/postDemo_EM, protocol - Start not found or length msg (%d) not correct",
        msg_length,
    )
    return (0, [])


def postDemo_Revolt(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Post-demodulation checksum verification for Revolt NC-5462."""
    del store, name
    bit_list = [str(b) for b in bits]
    protolength = len(bit_list)
    _LOGGER.debug("lib/postDemo_Revolt, length=%d", protolength)
    if protolength < 96:
        return (0, [])

    checksum = int("".join(bit_list[88:96]), 2)
    total = 0
    for b in range(0, 88, 8):
        total += int("".join(bit_list[b : b + 8]), 2)
    total &= 0xFF

    if total != checksum:
        dmsg = bin_str_to_hex_str("".join(bit_list[:96]))
        _LOGGER.debug(
            "lib/postDemo_Revolt, ERROR checksum mismatch, %d != %d in msg %s",
            total,
            checksum,
            dmsg,
        )
        return (0, [])
    return (1, bit_list[:88])


def postDemo_FS20(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Post-demodulation parity and checksum check for FS20."""
    del store, name
    bit_msg = [str(b) for b in bits]
    protolength = len(bit_msg)
    total = 6

    datastart = 0
    while datastart < protolength and bit_msg[datastart] != "1":
        datastart += 1
    if datastart == protolength:
        _LOGGER.debug("lib/postDemo_FS20, ERROR message all bits are zeros")
        return (0, [])

    bit_msg = bit_msg[datastart + 1 :]
    protolength = len(bit_msg)
    _LOGGER.debug(
        "lib/postDemo_FS20, pos=%d length=%d", datastart, protolength
    )
    if protolength in (46, 55):
        bit_msg.pop()
        protolength -= 1

    if protolength in (45, 54):
        for b in range(0, protolength - 9, 9):
            total += int("".join(bit_msg[b : b + 8]), 2)
        checksum = int("".join(bit_msg[protolength - 9 : protolength - 1]), 2)
        if ((total + 6) & 0xFF) == checksum:
            _LOGGER.debug(
                "lib/postDemo_FS20, FS20, Detection aborted, checksum matches FHT code"
            )
            return (0, [])
        if (total & 0xFF) == checksum:
            for b in range(0, protolength, 9):
                parity = sum(int(x) for x in bit_msg[b : b + 9])
                if parity % 2 != 0:
                    _LOGGER.debug(
                        "lib/postDemo_FS20, FS20, ERROR - Parity not even"
                    )
                    return (0, [])
            for b in range(protolength - 1, 0, -9):
                del bit_msg[b]
            if protolength == 45:
                del bit_msg[32:40]
                bit_msg[24:24] = ["0"] * 8
            else:
                del bit_msg[40:48]
            dmsg = bin_str_to_hex_str("".join(bit_msg))
            _LOGGER.debug(
                "lib/postDemo_FS20, remote control post demodulation %s length %d",
                dmsg,
                protolength,
            )
            return (1, bit_msg)
        _LOGGER.debug("lib/postDemo_FS20, ERROR - wrong checksum")
    else:
        _LOGGER.debug(
            "lib/postDemo_FS20, ERROR - wrong length=%d (must be 45 or 54)",
            protolength,
        )
    return (0, [])


def postDemo_FHT80(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Post-demodulation parity and checksum check for FHT80."""
    del store, name
    bit_msg = [str(b) for b in bits]
    protolength = len(bit_msg)
    total = 12

    datastart = 0
    while datastart < protolength and bit_msg[datastart] != "1":
        datastart += 1
    if datastart == protolength:
        _LOGGER.debug("lib/postDemo_FHT80, ERROR message all bit are zeros")
        return (0, [])

    bit_msg = bit_msg[datastart + 1 :]
    protolength = len(bit_msg)
    _LOGGER.debug(
        "lib/postDemo_FHT80, pos=%d length=%d", datastart, protolength
    )
    if protolength == 55:
        bit_msg.pop()
        protolength -= 1

    if protolength == 54:
        for b in range(0, 45, 9):
            total += int("".join(bit_msg[b : b + 8]), 2)
        checksum = int("".join(bit_msg[45:53]), 2)
        if ((total - 6) & 0xFF) == checksum:
            _LOGGER.debug(
                "lib/postDemo_FHT80, Detection aborted, checksum matches FS20 code"
            )
            return (0, [])
        if (total & 0xFF) == checksum:
            for b in range(0, 54, 9):
                parity = sum(int(x) for x in bit_msg[b : b + 9])
                if parity % 2 != 0:
                    _LOGGER.debug(
                        "lib/postDemo_FHT80, ERROR - Parity not even"
                    )
                    return (0, [])
            for b in range(53, 0, -9):
                del bit_msg[b]
            if bit_msg[26] != "1":
                _LOGGER.debug(
                    "lib/postDemo_FHT80, ERROR - byte 3 bit 5 not 1"
                )
                return (0, [])
            del bit_msg[40:48]
            bit_msg[24:24] = ["0"] * 8
            dmsg = bin_str_to_hex_str("".join(bit_msg))
            _LOGGER.debug(
                "lib/postDemo_FHT80, roomthermostat post demodulation %s", dmsg
            )
            return (1, bit_msg)
        _LOGGER.debug("lib/postDemo_FHT80, ERROR - wrong checksum")
    else:
        _LOGGER.debug(
            "lib/postDemo_FHT80, ERROR - wrong length=%d (must be 54)",
            protolength,
        )
    return (0, [])


def postDemo_FHT80TF(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Post-demodulation parity and checksum check for FHT80TF door/window sensor."""
    del store, name
    bit_msg = [str(b) for b in bits]
    protolength = len(bit_msg)
    total = 12

    if protolength < 46:
        _LOGGER.debug(
            "lib/postDemo_FHT80TF, ERROR lenght of message < 46"
        )
        return (0, [])

    datastart = 0
    while datastart < protolength and bit_msg[datastart] != "1":
        datastart += 1
    if datastart == protolength:
        _LOGGER.debug("lib/postDemo_FHT80TF, ERROR message all bit are zeros")
        return (0, [])

    bit_msg = bit_msg[datastart + 1 :]
    protolength = len(bit_msg)
    if protolength == 45:
        for b in range(0, 36, 9):
            total += int("".join(bit_msg[b : b + 8]), 2)
        checksum = int("".join(bit_msg[36:44]), 2)
        if (total & 0xFF) == checksum:
            for b in range(0, 45, 9):
                parity = sum(int(x) for x in bit_msg[b : b + 9])
                if parity % 2 != 0:
                    _LOGGER.debug(
                        "lib/postDemo_FHT80TF, ERROR Parity not even"
                    )
                    return (0, [])
            for b in range(44, 0, -9):
                del bit_msg[b]
            if bit_msg[26] != "0":
                _LOGGER.debug(
                    "lib/postDemo_FHT80TF, ERROR - byte 3 bit 5 not 0"
                )
                return (0, [])
            del bit_msg[32:40]
            dmsg = bin_str_to_hex_str("".join(bit_msg))
            _LOGGER.debug(
                "lib/postDemo_FHT80TF, door/window switch post demodulation %s",
                dmsg,
            )
            return (1, bit_msg)
    return (0, [])


def postDemo_WS2000(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Post-demodulation XOR/sum check and nibble reordering for WS2000 sensors."""
    del store, name
    bit_msg = [str(b) for b in bits]
    protolength = len(bit_msg)
    datalength_ws = (35, 50, 35, 50, 70, 40, 40, 85)
    sensors = (
        "Thermo",
        "Thermo/Hygro",
        "Rain",
        "Wind",
        "Thermo/Hygro/Baro",
        "Brightness",
        "Pyrano",
        "Kombi",
    )

    datastart = 0
    while datastart < protolength and bit_msg[datastart] != "1":
        datastart += 1
    if datastart == protolength:
        _LOGGER.debug("lib/postDemo_WS2000, ERROR message all bit are zeros")
        return (0, [])

    datalength = protolength - datastart
    datalength1 = datalength - (datalength % 5)
    _LOGGER.debug(
        "lib/postDemo_WS2000, protolength: %d, datastart: %d, datalength %d",
        protolength,
        datastart,
        datalength,
    )
    if datastart + 5 > protolength:
        return (0, [])

    typ = int("".join(reversed(bit_msg[datastart + 1 : datastart + 5])), 2)
    if typ > 7:
        _LOGGER.debug(
            "lib/postDemo_WS2000, Sensortyp %d - ERROR typ to big (0-7)", typ
        )
        return (0, [])

    if typ == 1 and datalength in (45, 46):
        datalength1 += 5

    if datalength_ws[typ] != datalength1:
        _LOGGER.debug(
            "lib/postDemo_WS2000, Sensortyp %d - ERROR lenght of message %d (%d)",
            typ,
            datalength1,
            datalength_ws[typ],
        )
        return (0, [])
    if datastart > 10:
        _LOGGER.debug(
            "lib/postDemo_WS2000, ERROR preamble > 10 (%d)", datastart
        )
        return (0, [])

    index = 0
    dataindex = 0
    check = 0
    total = 5
    adr = 0

    while True:
        if bit_msg[index + datastart] != "1":
            _LOGGER.debug(
                "lib/postDemo_WS2000, Sensortyp %d - ERROR checking bit %d",
                typ,
                index,
            )
            return (0, [])
        dataindex = index + datastart + 1
        rest = protolength - dataindex
        if rest < 4:
            _LOGGER.debug(
                "lib/postDemo_WS2000, Sensortyp %d - ERROR rest of message < 4 (%d)",
                typ,
                rest,
            )
            return (0, [])
        data = int(
            "".join(reversed(bit_msg[dataindex : dataindex + 4])), 2
        )
        if index == 5:
            adr = data & 0x07
        if datalength in (45, 46):
            if index <= datalength - 5:
                check ^= data
        else:
            if index <= datalength - 10:
                check ^= data
                total += data
        index += 5
        if index >= datalength - 1:
            break

    if check != 0:
        _LOGGER.debug(
            "lib/postDemo_WS2000, Sensortyp %d Adr %d - ERROR check XOR",
            typ,
            adr,
        )
        return (0, [])

    if datalength < 45 or datalength > 46:
        data = int(
            "".join(reversed(bit_msg[dataindex : dataindex + 4])), 2
        )
        if data != (total & 0x0F):
            _LOGGER.debug(
                "lib/postDemo_WS2000, Sensortyp %d Adr %d - ERROR sum",
                typ,
                adr,
            )
            return (0, [])

    _LOGGER.debug(
        "lib/postDemo_WS2000, Sensortyp %d Adr %d - %s",
        typ,
        adr,
        sensors[typ],
    )

    out_len = 20
    if typ in (5, 6):
        out_len = 24
    elif typ in (1, 3, 7):
        out_len = 32
    elif typ == 4:
        out_len = 48

    new_bit_msg = ["0"] * out_len
    ds = datastart + 1
    new_bit_msg[4:8] = list(reversed(bit_msg[ds : ds + 4]))
    new_bit_msg[0:4] = list(reversed(bit_msg[ds + 5 : ds + 9]))
    new_bit_msg[12:16] = list(reversed(bit_msg[ds + 10 : ds + 14]))
    new_bit_msg[8:12] = list(reversed(bit_msg[ds + 15 : ds + 19]))
    if typ in (0, 2):
        new_bit_msg[16:20] = list(reversed(bit_msg[ds + 20 : ds + 24]))
    else:
        new_bit_msg[20:24] = list(reversed(bit_msg[ds + 20 : ds + 24]))
        new_bit_msg[16:20] = list(reversed(bit_msg[ds + 25 : ds + 29]))
        if typ in (1, 3, 4, 7):
            new_bit_msg[28:32] = list(reversed(bit_msg[ds + 30 : ds + 34]))
            new_bit_msg[24:28] = list(reversed(bit_msg[ds + 35 : ds + 39]))
            if typ == 4:
                new_bit_msg[36:40] = list(
                    reversed(bit_msg[ds + 40 : ds + 44])
                )
                new_bit_msg[32:36] = list(
                    reversed(bit_msg[ds + 45 : ds + 49])
                )
                new_bit_msg[44:48] = list(
                    reversed(bit_msg[ds + 50 : ds + 54])
                )
                new_bit_msg[40:44] = list(
                    reversed(bit_msg[ds + 55 : ds + 59])
                )
    return (1, new_bit_msg)


def postDemo_WS7035(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Post-demodulation ident, parity, and checksum check for WS7035."""
    del store, name
    msg = "".join(str(b) for b in bits)
    _LOGGER.debug("lib/postDemo_WS7035, %s", msg)
    if len(msg) < 44 or msg[:8] != "10100000":
        _LOGGER.debug("lib/postDemo_WS7035, ERROR - Ident not 1010 0000")
        return (0, [])

    parity = sum(int(msg[i]) for i in range(15, 28))
    if parity % 2 != 0:
        _LOGGER.debug("lib/postDemo_WS7035, ERROR - Parity not even")
        return (0, [])

    total = sum(int(msg[i : i + 4], 2) for i in range(0, 39, 4))
    if (total & 0x0F) != int(msg[40:44], 2):
        _LOGGER.debug("lib/postDemo_WS7035, ERROR - wrong checksum")
        return (0, [])

    msg = msg[:27] + msg[31:]
    return (1, list(msg))


def postDemo_WS7053(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Post-demodulation ident and parity check for WS7053 (formatted for CUL_TX)."""
    del store, name
    msg = "".join(str(b) for b in bits)
    _LOGGER.debug("lib/postDemo_WS7053, MSG = %s", msg)
    msg_start = msg.find("10100000")
    if msg_start > 0:
        msg = msg[msg_start:] + "0"
        _LOGGER.debug(
            "lib/postDemo_WS7053, cut %d char(s) at begin", msg_start
        )
    if msg_start < 0:
        _LOGGER.debug("lib/postDemo_WS7053, ERROR - Ident 10100000 not found")
        return (0, [])
    if len(msg) < 32:
        _LOGGER.debug(
            "lib/postDemo_WS7053, ERROR - msg too short, length %d", len(msg)
        )
        return (0, [])

    parity = sum(int(msg[i]) for i in range(15, 28))
    if parity % 2 != 0:
        _LOGGER.debug(
            "lib/postDemo_WS7053, ERROR - Parity not even %d", len(msg)
        )
        return (0, [])

    new_msg = msg[:28] + msg[16:24] + msg[28:32]
    return (1, list(new_msg))


def postDemo_lengtnPrefix(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Prepend 8-bit binary length of the message (note Perl typo in name)."""
    del store, name
    msg = "".join(str(b) for b in bits)
    prefixed = f"{len(msg):08b}{msg}"
    return (1, list(prefixed))


def Convbit2Arctec(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Convert 0 -> 01 and 1 -> 10 for InterTechno/Arctec compatibility."""
    del store, name
    mapping = {"0": "01", "1": "10"}
    conv = "".join(mapping.get(str(b), str(b)) for b in bits)
    return (1, list(conv))


def Convbit2itv1(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Convert 0F -> 01 for CUL ITv1 compatibility; reject if stray F remains."""
    del store, name
    msg = "".join(str(b) for b in bits).replace("0F", "01")
    if "F" not in msg:
        return (1, list(msg))
    return (0, [])


def ConvHE800(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Right-pad HomeEasy HE800 bit list with '0' to at least 40 bits."""
    del store, name
    out = [str(b) for b in bits]
    if len(out) < 40:
        out.extend(["0"] * (40 - len(out)))
    return (1, out)


def ConvHE_EU(
    store: ProtocolStore | None, name: str, bits: list[str]
) -> tuple[int, list[str]]:
    """Right-pad HomeEasy EU bit list with '0' to at least 72 bits."""
    del store, name
    out = [str(b) for b in bits]
    if len(out) < 72:
        out.extend(["0"] * (72 - len(out)))
    return (1, out)


# ---------------------------------------------------------------------------
# MN / xFSK demodulation methods
# Signature: (store, raw_hex: str) -> (dmsg,) on success | (-1, error) on fail
# ---------------------------------------------------------------------------


def ConvBresser_5in1(
    store: ProtocolStore | None, raw_hex: str
) -> tuple[str] | tuple[int, str]:
    """Verify inverted half and set-bit count for Bresser 5-in-1 weather center."""
    del store
    if len(raw_hex) < 52:
        return (-1, "ConvBresser_5in1, hexData is to short")
    if not _HEX_RE.match(raw_hex):
        return (-1, "ConvBresser_5in1, hexData is not valid HEX")

    bitsum_ref = 0
    bitadd = 0
    for i in range(13):
        d1 = int(raw_hex[i * 2 : i * 2 + 2], 16)
        d2 = int(raw_hex[(i + 13) * 2 : (i + 13) * 2 + 2], 16)
        if (d1 ^ d2) != 0xFF:
            return (-1, f"ConvBresser_5in1, inverted data at pos {i}")
        if i == 0:
            bitsum_ref = d2
        else:
            bitadd += d2.bit_count()

    if bitadd != bitsum_ref:
        return (
            -1,
            f"ConvBresser_5in1, checksumCalc:{bitadd} != checksum:{bitsum_ref} ",
        )
    return (raw_hex[28:52],)


def ConvBresser_6in1(
    store: ProtocolStore | None, raw_hex: str
) -> tuple[str] | tuple[int, str]:
    """Verify CRC-16/XMODEM and byte sum == 255 for Bresser 6-in-1."""
    del store
    if len(raw_hex) < 36:
        return (-1, "ConvBresser_6in1, hexData is to short")
    if not _HEX_RE.match(raw_hex[:36]):
        return (-1, "ConvBresser_6in1, hexData is not valid HEX")

    crc_hex = raw_hex[0:4].upper()
    calc_crc = f"{_crc_msb(bytes.fromhex(raw_hex[4:34]), 16, 0x1021):04X}"
    _LOGGER.debug(
        "ConvBresser_6in1, calcCRC16 = 0x%s, CRC16 = 0x%s", calc_crc, crc_hex
    )
    if calc_crc != crc_hex:
        return (
            -1,
            f"ConvBresser_6in1, checksumCalc:0x{calc_crc} != checksum:0x{crc_hex}",
        )

    total = sum(int(raw_hex[i * 2 : i * 2 + 2], 16) for i in range(2, 18)) & 0xFF
    _LOGGER.debug("ConvBresser_6in1, sum = %d", total)
    if total != 255:
        return (-1, f"ConvBresser_6in1, sum {total} != 255")

    return (raw_hex,)


def ConvBresser_7in1(
    store: ProtocolStore | None, raw_hex: str
) -> tuple[str] | tuple[int, str]:
    """De-whiten (XOR 0xA per nibble) and verify LFSR-16 for Bresser 7-in-1."""
    if len(raw_hex) < 46:
        return (-1, "ConvBresser_7in1, hexData is to short")
    if raw_hex[42:44] == "00":
        return (-1, "ConvBresser_7in1, byte 21 is 0x00")
    if not _HEX_RE.match(raw_hex):
        return (-1, "ConvBresser_7in1, hexData is not valid HEX")

    hex_xor_a = "".join(f"{int(ch, 16) ^ 0xA:X}" for ch in raw_hex)
    _LOGGER.debug("ConvBresser_7in1, msg=%s", raw_hex)
    _LOGGER.debug("ConvBresser_7in1, xor=%s", hex_xor_a)

    checksum = LFSR_digest16(store, 21, 0x8810, 0xBA95, hex_xor_a[4:46])
    if not isinstance(checksum, int):
        return (-1, checksum[1])
    checksum_calc = f"{checksum ^ int(hex_xor_a[0:4], 16):04X}"
    _LOGGER.debug(
        "ConvBresser_7in1, checksumCalc:0x%s, must be 0x6DF1", checksum_calc
    )
    if checksum_calc != "6DF1":
        return (
            -1,
            f"ConvBresser_7in1, checksumCalc:0x{checksum_calc} != checksum:0x6DF1",
        )
    return (hex_xor_a,)


def ConvBresser_lightning(
    store: ProtocolStore | None, raw_hex: str
) -> tuple[str] | tuple[int, str]:
    """De-whiten (XOR 0xA per nibble) and verify LFSR-16 for Bresser lightning."""
    if len(raw_hex) < 20:
        return (-1, "ConvBresser_lightning, hexData is to short")
    if not _HEX_RE.match(raw_hex):
        return (-1, "ConvBresser_lightning, hexData is not valid HEX")

    hex_xor_a = "".join(f"{int(ch, 16) ^ 0xA:X}" for ch in raw_hex)
    _LOGGER.debug("ConvBresser_lightning, msg=%s", raw_hex)
    _LOGGER.debug("ConvBresser_lightning, xor=%s", hex_xor_a)

    checksum = LFSR_digest16(store, 8, 0x8810, 0xABF9, hex_xor_a[4:20])
    if not isinstance(checksum, int):
        return (-1, checksum[1])
    checksum_calc = f"{checksum ^ int(hex_xor_a[0:4], 16):04X}"
    _LOGGER.debug(
        "ConvBresser_lightning, checksumCalc:0x%s, must be 0x899E",
        checksum_calc,
    )
    if checksum_calc != "899E":
        return (
            -1,
            f"ConvBresser_lightning, checksumCalc:0x{checksum_calc} != checksum:0x899E",
        )
    return (hex_xor_a[:20],)


def ConvPCA301(
    store: ProtocolStore | None, raw_hex: str
) -> tuple[str] | tuple[int, str]:
    """Verify CRC-16/BUYPASS (poly 0x8005) and format PCA301 message."""
    del store
    if len(raw_hex) < 24:
        return (
            -1,
            "ConvPCA301, Usage: Input #1, $hexData needs to be at least 24 chars long",
        )

    checksum = raw_hex[20:24]
    if not _HEX_RE.match(raw_hex[:24]):
        return (-1, f"ConvPCA301, checksumCalc:invalid != checksum:{checksum}")

    calc_crc = f"{_crc_msb(bytes.fromhex(raw_hex[:20]), 16, 0x8005):04X}"
    if calc_crc != checksum.upper():
        return (
            -1,
            f"ConvPCA301, checksumCalc:{calc_crc} != checksum:{checksum}",
        )

    channel = int(raw_hex[0:2], 16)
    command = int(raw_hex[2:4], 16)
    addr1 = int(raw_hex[4:6], 16)
    addr2 = int(raw_hex[6:8], 16)
    addr3 = int(raw_hex[8:10], 16)
    plugstate = raw_hex[11:12]
    power1 = int(raw_hex[12:14], 16)
    power2 = int(raw_hex[14:16], 16)
    consumption1 = int(raw_hex[16:18], 16)
    consumption2 = int(raw_hex[18:20], 16)

    return (
        f"OK 24 {channel} {command} {addr1} {addr2} {addr3} "
        f"{plugstate} {power1} {power2} {consumption1} {consumption2} {checksum}",
    )


def ConvKoppFreeControl(
    store: ProtocolStore | None, raw_hex: str
) -> tuple[str] | tuple[int, str]:
    """Verify XOR checksum (init 0xAA) and format Kopp FreeControl message."""
    del store
    if len(raw_hex) < 4:
        return (
            -1,
            "ConvKoppFreeControl, Usage: Input #1, $hexData needs to be at least 4 chars long",
        )
    if not _HEX_RE.match(raw_hex[:2]):
        return (-1, "ConvKoppFreeControl, hexData is not valid HEX")

    anz = int(raw_hex[0:2], 16) + 1
    if len(raw_hex) < anz * 2 + 2:
        return (-1, "ConvKoppFreeControl, hexData is to short")
    if not _HEX_RE.match(raw_hex[: anz * 2 + 2]):
        return (-1, "ConvKoppFreeControl, hexData is not valid HEX")

    blkck = 0xAA
    for i in range(anz):
        blkck ^= int(raw_hex[i * 2 : i * 2 + 2], 16)

    checksum = int(raw_hex[anz * 2 : anz * 2 + 2], 16)
    if blkck != checksum:
        return (
            -1,
            f"ConvKoppFreeControl, checksumCalc:{blkck} != checksum:{checksum}",
        )
    return ("kr" + raw_hex[: anz * 2],)


def ConvLaCrosse(
    store: ProtocolStore | None, raw_hex: str
) -> tuple[str] | tuple[int, str]:
    """Verify CRC-8 (poly 0x31) and format LaCrosse TX29/TX35 message."""
    del store
    if not raw_hex or not _HEX_RE.match(raw_hex):
        return (
            -1,
            f"ConvLaCrosse, Usage: Input #1, {raw_hex} is not valid HEX",
        )
    if len(raw_hex) < 8:
        return (
            -1,
            "ConvLaCrosse, Usage: Input #1, $hexData needs to be at least 8 chars long",
        )
    if len(raw_hex) < 10:
        return (-1, "ConvLaCrosse, checksum missing")

    calc_crc = _crc_msb(bytes.fromhex(raw_hex[0:8]), 8, 0x31)
    checksum = int(raw_hex[8:10], 16)
    if calc_crc != checksum:
        return (
            -1,
            f"ConvLaCrosse, checksumCalc:{calc_crc} != checksum:{checksum}",
        )

    b0 = int(raw_hex[0:2], 16)
    b1 = int(raw_hex[2:4], 16)
    b2 = int(raw_hex[4:6], 16)
    b3 = int(raw_hex[6:8], 16)

    addr = ((b0 & 0x0F) << 2) | ((b1 & 0xC0) >> 6)
    temp_tenths = (
        ((b1 & 0x0F) * 100) + (((b2 & 0xF0) >> 4) * 10) + (b2 & 0x0F)
    )
    temperature = temp_tenths / 10.0 - 40.0
    if temperature >= 60 or temperature <= -40:
        return (-1, f"ConvLaCrosse, temp:{temperature:g} (out of Range)")

    humidity = b3
    bat_inserted = (b1 & 0x20) << 2
    sensor_type = 2 if (humidity & 0x7F) == 125 else 1

    temp_encoded = (temp_tenths + 600) & 0xFFFF
    t1 = (temp_encoded >> 8) & 0xFF
    t2 = temp_encoded & 0xFF
    sens_type_bat = sensor_type | bat_inserted

    return (f"OK 9 {addr} {sens_type_bat} {t1} {t2} {humidity}",)


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

METHODS: dict[str, Callable[..., Any]] = {
    "mc2dmc": mc2dmc,
    "mcBit2Funkbus": mcBit2Funkbus,
    "MCRAW": MCRAW,
    "mcBit2Sainlogic": mcBit2Sainlogic,
    "dec2binppari": dec2binppari,
    "mcBit2AS": mcBit2AS,
    "mcBit2Grothe": mcBit2Grothe,
    "mcBit2Hideki": mcBit2Hideki,
    "mcBit2Maverick": mcBit2Maverick,
    "mcBit2OSV1": mcBit2OSV1,
    "mcBit2OSV2o3": mcBit2OSV2o3,
    "mcBit2OSPIR": mcBit2OSPIR,
    "mcBit2SomfyRTS": mcBit2SomfyRTS,
    "mcBit2TFA": mcBit2TFA,
    "postDemo_EM": postDemo_EM,
    "postDemo_Revolt": postDemo_Revolt,
    "postDemo_FS20": postDemo_FS20,
    "postDemo_FHT80": postDemo_FHT80,
    "postDemo_FHT80TF": postDemo_FHT80TF,
    "postDemo_WS2000": postDemo_WS2000,
    "postDemo_WS7035": postDemo_WS7035,
    "postDemo_WS7053": postDemo_WS7053,
    "postDemo_lengtnPrefix": postDemo_lengtnPrefix,
    "Convbit2Arctec": Convbit2Arctec,
    "Convbit2itv1": Convbit2itv1,
    "ConvHE800": ConvHE800,
    "ConvHE_EU": ConvHE_EU,
    "ConvITV1_tristateToBit": ConvITV1_tristateToBit,
    "PreparingSend_FS20_FHT": PreparingSend_FS20_FHT,
    "ConvBresser_5in1": ConvBresser_5in1,
    "ConvBresser_6in1": ConvBresser_6in1,
    "ConvBresser_7in1": ConvBresser_7in1,
    "ConvBresser_lightning": ConvBresser_lightning,
    "LFSR_digest16": LFSR_digest16,
    "ConvPCA301": ConvPCA301,
    "ConvKoppFreeControl": ConvKoppFreeControl,
    "ConvLaCrosse": ConvLaCrosse,
    "PreparingSend_KOPP_FC": PreparingSend_KOPP_FC,
}


def get_method(name: str) -> Callable[..., Any] | None:
    """Return the demodulation helper function for ``name``, or None."""
    return METHODS.get(name)
