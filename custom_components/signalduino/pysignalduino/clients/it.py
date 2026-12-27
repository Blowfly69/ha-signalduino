"""Intertechno / ELRO / PT2262 / EV1527 / HomeEasy / arctech decoder & encoder.

Python port of the SIGNALduino-relevant parts of FHEM's ``10_IT.pm`` module:

Receive (``IT_Parse``):
  - IT V1 (12-char tristate: Intertechno rotary A1-P16, FLS100 I1-IV4, ELRO,
    PT2262, SBC_FreeTec 8+4 tristate)
  - EV1527 (20-bit address + 4-bit action, incl. ``itswitch_CHN`` door/window
    contact codes ``open``/``closed``/``tamper`` and PIR sensors)
  - IT V3 (arctech self-learning 32-bit switch and 36-bit dimmer, incl. group)
  - HomeEasy HE800 (28-bit encrypted rolling-code switches & dimmers)
  - HomeEasy HE_EU (57-bit single and master/group commands)

Send (``IT_Set`` -> SIGNALduino ``sendMsg``):
  - Builds FHEM-style SIGNALduino ``sendMsg`` strings (``P3#is...#R6``,
    ``P17#...#R6``, ``P35#...#R6``, ``P65#...#R6``) with optional repeats,
    clock (``#C``), frequency (``#F``), and protocol ID override.
"""

from __future__ import annotations

import re
from typing import Any

from .base import DecodedDevice, DispatchContext, register

DEFAULT_REPEATS = 6

BIN_TO_TRISTATE: dict[str, str] = {
    "00": "0",
    "01": "F",
    "10": "D",
    "11": "1",
}
TRISTATE_TO_BIN: dict[str, str] = {v: k for k, v in BIN_TO_TRISTATE.items()}

BIN_TO_TRISTATE_V3: dict[str, str] = {
    "10": "1",
    "01": "0",
    "00": "D",
    "11": "2",
}

EV_ACTION: dict[str, str] = {
    "on": "0011",
    "off": "0000",
}

# China door/window contact (model itswitch_CHN in 10_IT.pm)
ITSWITCH_CHN_CODES: dict[str, str] = {
    "1010": "open",
    "1110": "closed",
    "0111": "tamper",
}

IT_ROTARY_1ST: dict[str, str] = {
    "A": "0000",
    "B": "F000",
    "C": "0F00",
    "D": "FF00",
    "E": "00F0",
    "F": "F0F0",
    "G": "0FF0",
    "H": "FFF0",
    "I": "000F",
    "J": "F00F",
    "K": "0F0F",
    "L": "FF0F",
    "M": "00FF",
    "N": "F0FF",
    "O": "0FFF",
    "P": "FFFF",
}
IT_ROTARY_2ND: dict[int, str] = {
    1: "0000",
    2: "F000",
    3: "0F00",
    4: "FF00",
    5: "00F0",
    6: "F0F0",
    7: "0FF0",
    8: "FFF0",
    9: "000F",
    10: "F00F",
    11: "0F0F",
    12: "FF0F",
    13: "00FF",
    14: "F0FF",
    15: "0FFF",
    16: "FFFF",
}
_IT_ROTARY_1ST_REV: dict[str, str] = {v: k for k, v in IT_ROTARY_1ST.items()}
_IT_ROTARY_2ND_REV: dict[str, int] = {v: k for k, v in IT_ROTARY_2ND.items()}

FLS_ROTARY_1ST: dict[str, str] = {
    "I": "0FFF",
    "II": "F0FF",
    "III": "FF0F",
    "IV": "FFF0",
}
FLS_ROTARY_2ND: dict[int, str] = {
    1: "0FFF",
    2: "F0FF",
    3: "FF0F",
    4: "FFF0",
}

V3_DIM_LEVELS: tuple[int, ...] = (
    0,
    6,
    12,
    18,
    25,
    31,
    37,
    43,
    50,
    56,
    62,
    68,
    75,
    81,
    87,
    93,
    100,
)

HE800_KEY: tuple[int, ...] = (9, 6, 3, 8, 10, 0, 2, 12, 4, 14, 7, 5, 1, 15, 11, 13, 9)
HE800_IKEY: tuple[int, ...] = (5, 12, 6, 2, 8, 11, 1, 10, 3, 0, 4, 14, 7, 5 + 10, 9, 13)

HE800_MODE_TO_DIM: dict[int, int] = {
    0: 0,
    2: 12,
    3: 25,
    4: 37,
    5: 50,
    6: 62,
    7: 75,
    8: 87,
    9: 100,
}
HE800_DIM_TO_MODE: dict[int, int] = {v: k for k, v in HE800_MODE_TO_DIM.items()}

DEFAULT_PROTOCOL_ID: dict[str, str] = {
    "V1": "3",
    "EV1527": "3",
    "SBC_FreeTec": "3",
    "V3": "17",
    "HE800": "35",
    "HE_EU": "65",
}

_RE_IT_ROTARY = re.compile(r"^([A-P])(0?[1-9]|1[0-6])$", re.IGNORECASE)
_RE_FLS_ROTARY = re.compile(r"^(IV|III|II|I)([1-4])$", re.IGNORECASE)
_RE_HEX = re.compile(r"^[0-9a-fA-F]+$")
_RE_BITS = re.compile(r"^[01]+$")
_RE_TRISTATE = re.compile(r"^[01Ff]+$")
_RE_QUADSTATE = re.compile(r"^[01FfDd]+$")


# ---------------------------------------------------------------------------
# Conversion & crypto helpers
# ---------------------------------------------------------------------------


def rotary_to_housecode(rotary: str) -> tuple[str, str, str, str, str] | None:
    """Convert an Intertechno (A1..P16) or FLS100 (I1..IV4) rotary code.

    Returns ``(housecode, on_code, off_code, dimup_code, dimdown_code)`` or
    ``None`` if ``rotary`` is not a rotary switch specification.
    """
    code = rotary.strip().upper()
    m = _RE_IT_ROTARY.fullmatch(code)
    if m:
        letter, num = m.group(1), int(m.group(2))
        return (IT_ROTARY_1ST[letter] + IT_ROTARY_2ND[num] + "0F", "FF", "F0", "0F", "00")
    m = _RE_FLS_ROTARY.fullmatch(code)
    if m:
        roman, num = m.group(1), int(m.group(2))
        return (FLS_ROTARY_1ST[roman] + FLS_ROTARY_2ND[num] + "0F", "FF", "F0", "0F", "00")
    return None


def housecode_to_rotary(housecode: str) -> str | None:
    """Reverse-map a 10-char IT V1 housecode to an Intertechno A1..P16 label."""
    hc = housecode.upper()
    if len(hc) != 10 or hc[8:10] != "0F":
        return None
    letter = _IT_ROTARY_1ST_REV.get(hc[0:4])
    num = _IT_ROTARY_2ND_REV.get(hc[4:8])
    if letter is not None and num is not None:
        return f"{letter}{num}"
    return None


def bits_to_tristate(bits: str) -> str:
    """Convert an even-length bit string to quad/tristate (00->0, 01->F, 10->D, 11->1)."""
    if len(bits) % 2 != 0 or not _RE_BITS.fullmatch(bits):
        raise ValueError(f"Expected even-length binary string, got {bits!r}")
    return "".join(BIN_TO_TRISTATE[bits[i : i + 2]] for i in range(0, len(bits), 2))


def tristate_to_bits(tristate: str) -> str:
    """Convert quad/tristate string to binary (0->00, 1->11, F->01, D->10)."""
    ts = tristate.upper()
    if not ts or not _RE_QUADSTATE.fullmatch(ts):
        raise ValueError(f"Invalid tristate string: {tristate!r}")
    return "".join(TRISTATE_TO_BIN[ch] for ch in ts)


def ev1527_housecode_to_tristate(housecode: str) -> str:
    """Convert an EV1527 housecode (``1527xabcde``) to 10-char quadstate."""
    hc = housecode.strip()
    if len(hc) == 10 and hc[:5].lower() == "1527x":
        hex_part = hc[5:]
        if not _RE_HEX.fullmatch(hex_part):
            raise ValueError(f"Invalid EV1527 hex housecode: {housecode!r}")
        bits = format(int(hex_part, 16), "020b")
        return bits_to_tristate(bits)
    if len(hc) == 10 and _RE_QUADSTATE.fullmatch(hc):
        return hc.upper()
    raise ValueError(f"Invalid EV1527 housecode: {housecode!r}")


def encrypt_he800(
    transmitter_id: int,
    receiver_id: int,
    mode: int,
    rolling_code: int = 0,
) -> str:
    """Encrypt an HE800 command into its 28-bit binary payload (10_IT.pm)."""
    if not (0 <= transmitter_id <= 0xFFFF):
        raise ValueError(f"HE800 transmitter_id out of range: {transmitter_id}")
    if not (0 <= receiver_id <= 15):
        raise ValueError(f"HE800 receiver_id out of range: {receiver_id}")
    if not (0 <= rolling_code <= 3):
        raise ValueError(f"HE800 rolling_code out of range: {rolling_code}")

    mn = [0] * 7
    mn[0] = receiver_id & 0xF
    mn[1] = (rolling_code << 2) & 0xF
    if mode > 0:
        mn[1] |= 2
    mn[2] = transmitter_id & 0xF
    mn[3] = (transmitter_id >> 4) & 0xF
    mn[4] = (transmitter_id >> 8) & 0xF
    mn[5] = (transmitter_id >> 12) & 0xF
    if 2 <= mode <= 9:
        mn[6] = (mode - 2) | 8
    else:
        mn[6] = 0

    for r in range(2):
        mn[0] = HE800_KEY[mn[0] - r + 1]
        for i in range(1, 6):
            mn[i] = HE800_KEY[(mn[i] ^ mn[i - 1]) - r + 1]

    mn[6] ^= 9

    msg = (
        (mn[6] << 0x18)
        | (mn[5] << 0x14)
        | (mn[4] << 0x10)
        | (mn[3] << 0x0C)
        | (mn[2] << 0x08)
        | (mn[1] << 0x04)
        | mn[0]
    )
    msg = (msg >> 2) | ((msg & 3) << 0x1A)
    msg = (~msg) & 0xFFFFFFF
    return format(msg, "028b")


def decrypt_he800(msg_val: int) -> tuple[int, int, int, int]:
    """Decrypt a 32-bit HE800 hex value into ``(transmitter_id, receiver_id, mode, rolling_code)``."""
    val = (~(msg_val >> 4)) & 0xFFFFFFF
    val = ((val << 2) & 0x0FFFFFFF) | ((val & 0xC000000) >> 0x1A)

    mn = [(val >> (4 * i)) & 0xF for i in range(7)]
    mn[6] ^= 9

    for r in range(2):
        for i in range(5, 0, -1):
            mn[i] = ((HE800_IKEY[mn[i]] - r) & 0xF) ^ mn[i - 1]
        mn[0] = (HE800_IKEY[mn[0]] - r) & 0xF

    receiver_id = mn[0]
    mode = ((mn[1] >> 1) & 1) + (mn[6] & 0x7) + ((mn[6] & 0x8) >> 3)
    rolling_code = mn[1] >> 2
    transmitter_id = (mn[5] << 12) + (mn[4] << 8) + (mn[3] << 4) + mn[2]
    return transmitter_id, receiver_id, mode, rolling_code


# ---------------------------------------------------------------------------
# Send command builders (IT_Set -> SIGNALduino sendMsg)
# ---------------------------------------------------------------------------


def _format_send_msg(
    protocol_id: str,
    payload: str,
    repeats: int = DEFAULT_REPEATS,
    clock: int | None = None,
    frequency: float | None = None,
) -> str:
    """Format a SIGNALduino ``sendMsg`` command string."""
    parts = [f"P{protocol_id}", payload, f"R{repeats}"]
    if clock is not None:
        parts.append(f"C{int(clock)}")
    if frequency is not None:
        f_reg = int(frequency / 26.0 * 65536)
        f2 = (f_reg >> 16) & 0xFF
        f1 = (f_reg >> 8) & 0xFF
        f0 = f_reg & 0xFF
        parts.append(f"F{f2:02x}{f1:02x}{f0:02x}")
    return "#".join(parts)


def _normalize_protocol(protocol: str) -> str:
    p = protocol.strip().upper()
    if p in ("V1", "ITV1", "IT_V1"):
        return "V1"
    if p in ("V3", "ITV3", "IT_V3", "ARCTECH"):
        return "V3"
    if p == "EV1527":
        return "EV1527"
    if p in ("SBC_FREETEC", "SBC"):
        return "SBC_FreeTec"
    if p == "HE800":
        return "HE800"
    if p in ("HE_EU", "HEEU"):
        return "HE_EU"
    raise ValueError(f"Unsupported IT protocol: {protocol!r}")


def build_send_commands(
    code: str,
    protocol: str = "V1",
    *,
    on_code: str | None = None,
    off_code: str | None = None,
    dimup_code: str | None = None,
    dimdown_code: str | None = None,
    group: str | int = "0",
    unit: str | int | None = None,
    dimmer: bool = False,
    repeats: int = DEFAULT_REPEATS,
    clock: int | None = None,
    frequency: float | None = None,
    protocol_id: str | None = None,
    rolling_code: int = 0,
    user_set_codes: dict[str, str] | None = None,
) -> dict[str, str]:
    """Build FHEM-style SIGNALduino ``sendMsg`` commands for an IT device.

    Ports the SIGNALduino branch of ``IT_Set`` in ``10_IT.pm``:
      - V1 / EV1527 / SBC_FreeTec -> ``P3#is<12-tristate>#R<repeats>...``
      - V3                        -> ``P17#<32-or-36-bits>#R<repeats>...``
      - HE800                     -> ``P35#<28-bits>#R<repeats>...``
      - HE_EU                     -> ``P65#<57-bits>#R<repeats>...``
    """
    proto = _normalize_protocol(protocol)
    pid = protocol_id if protocol_id is not None else DEFAULT_PROTOCOL_ID[proto]
    raw_code = code.strip()
    cmds: dict[str, str] = {}

    if proto == "V1":
        rotary = rotary_to_housecode(raw_code)
        if rotary is not None:
            housecode, def_on, def_off, def_du, def_dd = rotary
            on_c = (on_code or def_on).upper()
            off_c = (off_code or def_off).upper()
            du_c = (dimup_code if dimup_code is not None else (def_du if dimmer else None))
            dd_c = (dimdown_code if dimdown_code is not None else (def_dd if dimmer else None))
        else:
            hc = raw_code.upper()
            if len(hc) == 12 and _RE_QUADSTATE.fullmatch(hc):
                # Full 12-char V1 code: derive 10-char housecode + default on/off
                inferred_action = hc[10:12]
                hc = hc[:10]
                if on_code is None:
                    on_code = "0F" if inferred_action == "0F" else ("11" if inferred_action in ("11", "00") else "FF")
                if off_code is None:
                    off_code = "00" if on_code == "11" else "F0"
            if len(hc) != 10 or not _RE_TRISTATE.fullmatch(hc):
                raise ValueError(f"Invalid IT V1 housecode: {code!r}")
            housecode = hc
            on_c = (on_code or "FF").upper()
            off_c = (off_code or "F0").upper()
            du_c = dimup_code.upper() if dimup_code is not None else None
            dd_c = dimdown_code.upper() if dimdown_code is not None else None

        for label, suffix in (("on", on_c), ("off", off_c)):
            if len(suffix) != 2 or not _RE_QUADSTATE.fullmatch(suffix):
                raise ValueError(f"Invalid IT V1 {label} code: {suffix!r}")
            cmds[label] = _format_send_msg(pid, f"is{housecode}{suffix}", repeats, clock, frequency)

        if du_c is not None:
            du_c = du_c.upper()
            if len(du_c) != 2 or not _RE_QUADSTATE.fullmatch(du_c):
                raise ValueError(f"Invalid IT V1 dimup code: {du_c!r}")
            cmds["dimup"] = _format_send_msg(pid, f"is{housecode}{du_c}", repeats, clock, frequency)
        if dd_c is not None:
            dd_c = dd_c.upper()
            if len(dd_c) != 2 or not _RE_QUADSTATE.fullmatch(dd_c):
                raise ValueError(f"Invalid IT V1 dimdown code: {dd_c!r}")
            cmds["dimdown"] = _format_send_msg(pid, f"is{housecode}{dd_c}", repeats, clock, frequency)

        if user_set_codes:
            for name, ucode in user_set_codes.items():
                uc = ucode.upper()
                if len(uc) == 4 and _RE_BITS.fullmatch(uc):
                    uc = bits_to_tristate(uc)
                elif len(uc) != 2 or not _RE_QUADSTATE.fullmatch(uc):
                    raise ValueError(f"Invalid userV1setCode for {name!r}: {ucode!r}")
                cmds[name] = _format_send_msg(pid, f"is{housecode}{uc}", repeats, clock, frequency)
        return cmds

    if proto == "EV1527":
        xmit = ev1527_housecode_to_tristate(raw_code)
        on_b = on_code if on_code is not None else EV_ACTION["on"]
        off_b = off_code if off_code is not None else EV_ACTION["off"]
        for label, bcode in (("on", on_b), ("off", off_b)):
            if len(bcode) == 4 and _RE_BITS.fullmatch(bcode):
                ts = bits_to_tristate(bcode)
            elif len(bcode) == 2 and _RE_QUADSTATE.fullmatch(bcode):
                ts = bcode.upper()
            else:
                raise ValueError(f"Invalid EV1527 {label} code: {bcode!r}")
            cmds[label] = _format_send_msg(pid, f"is{xmit}{ts}", repeats, clock, frequency)
        for label, bcode in (("dimup", dimup_code), ("dimdown", dimdown_code)):
            if bcode is not None:
                ts = bits_to_tristate(bcode) if (len(bcode) == 4 and _RE_BITS.fullmatch(bcode)) else bcode.upper()
                cmds[label] = _format_send_msg(pid, f"is{xmit}{ts}", repeats, clock, frequency)
        if user_set_codes:
            for name, ucode in user_set_codes.items():
                ts = bits_to_tristate(ucode) if (len(ucode) == 4 and _RE_BITS.fullmatch(ucode)) else ucode.upper()
                cmds[name] = _format_send_msg(pid, f"is{xmit}{ts}", repeats, clock, frequency)
        return cmds

    if proto == "SBC_FreeTec":
        hc = raw_code.upper()
        if len(hc) != 8 or not _RE_TRISTATE.fullmatch(hc):
            raise ValueError(f"Invalid SBC_FreeTec housecode: {code!r}")
        on_c = (on_code or "0100").upper()
        off_c = (off_code or "1000").upper()
        for label, suffix in (("on", on_c), ("off", off_c)):
            if len(suffix) != 4 or not _RE_TRISTATE.fullmatch(suffix):
                raise ValueError(f"Invalid SBC_FreeTec {label} code: {suffix!r}")
            cmds[label] = _format_send_msg(pid, f"is{hc}{suffix}", repeats, clock, frequency)
        return cmds

    if proto == "V3":
        # Accept:
        #   - "<26bit> <group> <4bit>"
        #   - 31-bit "<26bit><group><4bit>"
        #   - 26-bit address (with group and unit kwargs)
        tokens = raw_code.split()
        if len(tokens) == 3:
            addr, grp_s, unit_s = tokens
        elif len(raw_code) == 31 and _RE_BITS.fullmatch(raw_code):
            addr, grp_s, unit_s = raw_code[:26], raw_code[26:27], raw_code[27:31]
        elif len(raw_code) == 26 and _RE_BITS.fullmatch(raw_code):
            addr = raw_code
            grp_s = str(int(group)) if isinstance(group, int) else str(group)
            if unit is None:
                unit_s = "0000"
            elif isinstance(unit, int):
                if not (0 <= unit <= 15):
                    raise ValueError(f"IT V3 unit out of range: {unit}")
                unit_s = format(unit, "04b")
            else:
                unit_s = str(unit)
        else:
            raise ValueError(f"Invalid IT V3 code: {code!r}")

        if len(addr) != 26 or not _RE_BITS.fullmatch(addr):
            raise ValueError(f"Invalid IT V3 26-bit address: {addr!r}")
        if grp_s not in ("0", "1"):
            raise ValueError(f"Invalid IT V3 group bit: {grp_s!r}")
        if len(unit_s) != 4 or not _RE_BITS.fullmatch(unit_s):
            raise ValueError(f"Invalid IT V3 4-bit unit: {unit_s!r}")

        cmds["on"] = _format_send_msg(pid, f"{addr}{grp_s}1{unit_s}", repeats, clock, frequency)
        cmds["off"] = _format_send_msg(pid, f"{addr}{grp_s}0{unit_s}", repeats, clock, frequency)
        if dimmer:
            cmds["dimup"] = _format_send_msg(pid, f"{addr}{grp_s}D{unit_s}1111", repeats, clock, frequency)
            cmds["dimdown"] = _format_send_msg(pid, f"{addr}{grp_s}D{unit_s}0000", repeats, clock, frequency)
            for pct in V3_DIM_LEVELS:
                key = f"dim{pct:02d}%"
                if pct == 0:
                    payload = f"{addr}{grp_s}0{unit_s}"
                else:
                    dec = int((15 * pct) / 100)
                    payload = f"{addr}{grp_s}D{unit_s}{dec:04b}"
                cmds[key] = _format_send_msg(pid, payload, repeats, clock, frequency)
        return cmds

    if proto == "HE800":
        # Accept "<tx>_<rx>", "<tx> <rx>", or tx with unit kwarg
        if "_" in raw_code:
            tx_s, rx_s = raw_code.split("_", 1)
            tx_id, rx_id = int(tx_s), int(rx_s)
        elif " " in raw_code:
            tx_s, rx_s = raw_code.split(None, 1)
            tx_id, rx_id = int(tx_s), int(rx_s)
        elif unit is not None:
            tx_id, rx_id = int(raw_code), int(unit)
        else:
            raise ValueError(f"Invalid HE800 code (expected '<tx>_<rx>'): {code!r}")

        cmds["on"] = _format_send_msg(pid, encrypt_he800(tx_id, rx_id, 1, rolling_code), repeats, clock, frequency)
        cmds["off"] = _format_send_msg(pid, encrypt_he800(tx_id, rx_id, 0, rolling_code), repeats, clock, frequency)
        if dimmer:
            cmds["dimup"] = _format_send_msg(
                pid, encrypt_he800(tx_id, rx_id, 9, rolling_code), repeats, clock, frequency
            )
            cmds["dimdown"] = _format_send_msg(
                pid, encrypt_he800(tx_id, rx_id, 2, rolling_code), repeats, clock, frequency
            )
            for pct, mode in HE800_DIM_TO_MODE.items():
                key = f"dim{pct:02d}%"
                cmds[key] = _format_send_msg(
                    pid, encrypt_he800(tx_id, rx_id, mode, rolling_code), repeats, clock, frequency
                )
        return cmds

    # HE_EU
    tokens = raw_code.split()
    if len(tokens) == 3:
        addr46, grp_s, unit7 = tokens
    elif len(raw_code) == 53 and _RE_BITS.fullmatch(raw_code):
        addr46, unit7 = raw_code[:46], raw_code[46:53]
        grp_s = str(int(group)) if isinstance(group, int) else str(group)
    elif len(raw_code) == 46 and _RE_BITS.fullmatch(raw_code):
        addr46 = raw_code
        grp_s = str(int(group)) if isinstance(group, int) else str(group)
        if unit is None:
            raise ValueError("HE_EU requires a 7-bit unit code")
        unit7 = format(unit, "07b") if isinstance(unit, int) else str(unit)
    else:
        raise ValueError(f"Invalid HE_EU code: {code!r}")

    if len(addr46) != 46 or not _RE_BITS.fullmatch(addr46):
        raise ValueError(f"Invalid HE_EU 46-bit address: {addr46!r}")
    if grp_s not in ("0", "1"):
        raise ValueError(f"Invalid HE_EU group bit: {grp_s!r}")
    if len(unit7) != 7 or not _RE_BITS.fullmatch(unit7):
        raise ValueError(f"Invalid HE_EU 7-bit unit: {unit7!r}")

    if grp_s == "1":
        # master / group mode
        cmds["on"] = _format_send_msg(pid, f"{addr46}0101{unit7}", repeats, clock, frequency)
        cmds["off"] = _format_send_msg(pid, f"{addr46}0011{unit7}", repeats, clock, frequency)
    else:
        # single mode
        cmds["on"] = _format_send_msg(pid, f"{addr46}1011{unit7}", repeats, clock, frequency)
        cmds["off"] = _format_send_msg(pid, f"{addr46}0111{unit7}", repeats, clock, frequency)
    return cmds


def commands_for_code(code: str, protocol: str = "V1") -> dict[str, str]:
    """Return FHEM-style SIGNALduino ``sendMsg`` commands for ``code`` and ``protocol``."""
    return build_send_commands(code, protocol=protocol)


# ---------------------------------------------------------------------------
# Receive decoders (IT_Parse)
# ---------------------------------------------------------------------------


def _decode_v1_or_ev1527(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    hex_payload = dmsg[1:7]
    if not _RE_HEX.fullmatch(hex_payload):
        return []

    bin_org = format(int(hex_payload, 16), "024b")

    # Convert 24 bits -> 12 tristate chars following 10_IT.pm IT_Parse rules:
    # "10" in the first 10 pairs (housecode) marks the frame as EV1527;
    # "10" in pairs 10..11 (on/off suffix) is allowed as quadstate "D".
    msgcode = ""
    for i in range(0, 24, 2):
        pair = bin_org[i : i + 2]
        if pair != "10":
            msgcode += BIN_TO_TRISTATE[pair]
        else:
            if len(msgcode) >= 10:
                msgcode = (
                    msgcode[:10]
                    + BIN_TO_TRISTATE[bin_org[20:22]]
                    + BIN_TO_TRISTATE[bin_org[22:24]]
                )
            else:
                msgcode = ""
            break

    # -- EV1527 -------------------------------------------------------------
    if not msgcode:
        addr_20 = int(bin_org[:20], 2)
        housecode = f"1527x{addr_20:05x}"
        onoffcode = bin_org[20:24]
        device_id = f"IT_{housecode}"

        if onoffcode in ITSWITCH_CHN_CODES:
            state = ITSWITCH_CHN_CODES[onoffcode]
            model = "itswitch_CHN"
            commands = build_send_commands(
                housecode,
                protocol="EV1527",
                on_code="1010",
                off_code="1110",
                user_set_codes={"open": "1010", "closed": "1110", "tamper": "0111"},
            )
        elif onoffcode == EV_ACTION["on"]:
            state = "on"
            model = "ev1527"
            commands = build_send_commands(housecode, protocol="EV1527", on_code="0011", off_code="0000")
        elif onoffcode == EV_ACTION["off"]:
            state = "off"
            model = "ev1527"
            commands = build_send_commands(housecode, protocol="EV1527", on_code="0011", off_code="0000")
        else:
            state = onoffcode
            model = "ev1527"
            commands = build_send_commands(
                housecode,
                protocol="EV1527",
                on_code=onoffcode,
                off_code=EV_ACTION["off"],
            )

        readings: dict[str, Any] = {
            "state": state,
            "button": onoffcode,
            "protocol": "EV1527",
            "housecode": housecode,
        }
        return [
            DecodedDevice(
                module="IT",
                device_id=device_id,
                model=model,
                readings=readings,
                protocol_id=ctx.protocol_id,
                dmsg=dmsg,
                commands=commands,
                event=state,
            )
        ]

    # -- SBC_FreeTec (8-char housecode + 4-char on/off) ---------------------
    if dmsg[6] == "0" and msgcode[8:10] != "FF":
        housecode = msgcode[:8]
        onoffcode = msgcode[8:12]
        device_id = f"IT_{housecode}"
        if onoffcode in ("0100", "000F"):
            state = "on"
        elif onoffcode in ("1000", "0000"):
            state = "off"
        else:
            state = onoffcode
        on_c = onoffcode if state == "on" else "0100"
        off_c = onoffcode if state == "off" else "1000"
        commands = build_send_commands(housecode, protocol="SBC_FreeTec", on_code=on_c, off_code=off_c)
        readings = {
            "state": state,
            "button": onoffcode,
            "protocol": "SBC_FreeTec",
            "housecode": housecode,
            "code": msgcode,
        }
        return [
            DecodedDevice(
                module="IT",
                device_id=device_id,
                model="itswitch",
                readings=readings,
                protocol_id=ctx.protocol_id,
                dmsg=dmsg,
                commands=commands,
                event=state,
            )
        ]

    # -- Standard IT V1 (10-char housecode + 2-char action) -----------------
    housecode = msgcode[:10]
    onoffcode = msgcode[10:12]
    device_id = f"IT_{housecode}"

    if onoffcode in ("FF", "0F", "11"):
        state = "on"
    elif onoffcode in ("F0", "00"):
        state = "off"
    else:
        state = onoffcode

    if onoffcode == "FF":
        on_c, off_c = "FF", "F0"
    elif onoffcode == "0F":
        on_c, off_c = "0F", "F0"
    elif onoffcode == "F0":
        on_c, off_c = "FF", "F0"
    elif onoffcode in ("11", "00"):
        on_c, off_c = "11", "00"
    else:
        on_c, off_c = "FF", "F0"

    commands = build_send_commands(housecode, protocol="V1", on_code=on_c, off_code=off_c)
    readings = {
        "state": state,
        "button": onoffcode,
        "protocol": "V1",
        "housecode": housecode,
        "code": msgcode,
    }
    rotary = housecode_to_rotary(housecode)
    if rotary is not None:
        readings["rotary"] = rotary

    return [
        DecodedDevice(
            module="IT",
            device_id=device_id,
            model="itswitch",
            readings=readings,
            protocol_id=ctx.protocol_id,
            dmsg=dmsg,
            commands=commands,
            event=state,
        )
    ]


def _decode_v3(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    hex_payload = dmsg[1:]
    if not _RE_HEX.fullmatch(hex_payload):
        return []

    if len(dmsg) == 17:
        bin_str = format(int(hex_payload[:8], 16), "032b") + format(int(hex_payload[8:16], 16), "032b")
    elif len(dmsg) == 19:
        bin_str = (
            format(int(hex_payload[:2], 16), "08b")
            + format(int(hex_payload[2:10], 16), "032b")
            + format(int(hex_payload[10:18], 16), "032b")
        )
    else:
        return []

    msgcode = "".join(BIN_TO_TRISTATE_V3[bin_str[i : i + 2]] for i in range(0, len(bin_str), 2))

    address = msgcode[:26]
    group_bit = msgcode[26:27]
    onoffcode = msgcode[27:28]
    unit_code = msgcode[28:32]
    housecode = address + group_bit + unit_code

    if not _RE_BITS.fullmatch(housecode):
        return []

    dim_pct: int | None = None
    is_dimmer = False
    if onoffcode == "1":
        state = "on"
    elif onoffcode == "0":
        state = "off"
    elif onoffcode == "D":
        if len(msgcode) < 36:
            return []
        dim_code = msgcode[32:36]
        if not _RE_BITS.fullmatch(dim_code):
            return []
        dim_pct = int(((int(dim_code, 2) + 1) * 100) / 16)
        is_dimmer = True
        if dim_pct == 100:
            state = "on"
        elif dim_pct == 0:
            state = "off"
        else:
            state = f"dim{dim_pct:02d}%"
    else:
        return []

    hex_code = f"{int(housecode, 2):x}"
    device_id = f"IT_V3_{hex_code}"

    readings: dict[str, Any] = {
        "state": state,
        "button": state,
        "protocol": "V3",
        "address": address,
        "group": int(group_bit),
        "unit": unit_code,
    }
    if dim_pct is not None:
        readings["dim"] = dim_pct

    commands = build_send_commands(
        address,
        protocol="V3",
        group=group_bit,
        unit=unit_code,
        dimmer=is_dimmer,
    )

    return [
        DecodedDevice(
            module="IT",
            device_id=device_id,
            model="itdimmer" if is_dimmer else "itswitch",
            readings=readings,
            protocol_id=ctx.protocol_id,
            dmsg=dmsg,
            commands=commands,
            event=state,
        )
    ]


def _decode_he800(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    msg = dmsg + "0" if len(dmsg) == 9 else dmsg
    hex_part = msg[2:10]
    if len(hex_part) != 8 or not _RE_HEX.fullmatch(hex_part):
        return []

    msg_val = int(hex_part, 16)
    transmitter_id, receiver_id, mode, rolling_code = decrypt_he800(msg_val)

    is_dimmer = False
    dim_pct: int | None = None
    if mode == 0:
        state = "off"
    elif mode == 1:
        state = "on"
    elif mode in HE800_MODE_TO_DIM:
        dim_pct = HE800_MODE_TO_DIM[mode]
        is_dimmer = True
        if dim_pct == 0:
            state = "off"
        elif dim_pct == 100:
            state = "on"
        else:
            state = f"dim{dim_pct:02d}%"
    else:
        return []

    housecode = f"{transmitter_id}_{receiver_id}"
    device_id = f"IT_HE800_{housecode}"

    readings: dict[str, Any] = {
        "state": state,
        "button": state,
        "protocol": "HE800",
        "transmitter_id": transmitter_id,
        "unit": receiver_id,
        "group": 1 if receiver_id == 0 else 0,
        "rolling_code": rolling_code,
    }
    if dim_pct is not None:
        readings["dim"] = dim_pct

    commands = build_send_commands(
        housecode,
        protocol="HE800",
        dimmer=is_dimmer,
        rolling_code=(rolling_code + 1) & 3,
    )

    return [
        DecodedDevice(
            module="IT",
            device_id=device_id,
            model="itdimmer" if is_dimmer else "itswitch",
            readings=readings,
            protocol_id=ctx.protocol_id,
            dmsg=dmsg,
            commands=commands,
            event=state,
        )
    ]


def _decode_he_eu(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    msg = dmsg + "0" if len(dmsg) == 17 else dmsg
    hex1 = msg[2:10]
    hex2 = msg[10:17]
    if len(hex1) != 8 or len(hex2) != 7 or not _RE_HEX.fullmatch(hex1) or not _RE_HEX.fullmatch(hex2):
        return []

    bin_str = format(int(hex1, 16), "032b") + format(int(hex2, 16), "028b")
    msgcode = bin_str[:57]

    address = msgcode[:46]
    onoffcode = msgcode[46:48]
    group_bit = msgcode[48:50]
    unit_code = msgcode[50:57]
    housecode = address + unit_code

    is_group = (onoffcode == "01" and group_bit == "01") or (onoffcode == "00" and group_bit == "11")
    if is_group:
        mode = "master"
        state = "on" if onoffcode == "01" else "off"
    else:
        mode = "single"
        if onoffcode == "10":
            state = "on"
        elif onoffcode == "01":
            state = "off"
        else:
            return []

    device_id = f"IT_{housecode}"
    readings: dict[str, Any] = {
        "state": state,
        "button": state,
        "protocol": "HE_EU",
        "address": address,
        "unit": unit_code,
        "mode": mode,
        "group": 1 if is_group else 0,
    }
    commands = build_send_commands(
        address,
        protocol="HE_EU",
        group="1" if is_group else "0",
        unit=unit_code,
    )

    return [
        DecodedDevice(
            module="IT",
            device_id=device_id,
            model="itswitch",
            readings=readings,
            protocol_id=ctx.protocol_id,
            dmsg=dmsg,
            commands=commands,
            event=state,
        )
    ]


@register("IT")
def decode(dmsg: str, ctx: DispatchContext) -> list[DecodedDevice]:
    """Decode an IT / EV1527 / HomeEasy ``dmsg`` from SIGNALduino."""
    if not isinstance(dmsg, str) or len(dmsg) < 7 or not dmsg.startswith("i"):
        return []

    try:
        if dmsg.startswith("ih"):
            if len(dmsg) in (17, 18, 20):
                return _decode_he_eu(dmsg, ctx)
            if len(dmsg) in (9, 10, 12):
                return _decode_he800(dmsg, ctx)
            return []

        if len(dmsg) == 7:
            return _decode_v1_or_ev1527(dmsg, ctx)
        if len(dmsg) in (17, 19):
            return _decode_v3(dmsg, ctx)
        return []
    except (ValueError, IndexError):
        return []
