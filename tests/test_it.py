"""Tests for pysignalduino.clients.it (FHEM 10_IT.pm port)."""

from __future__ import annotations

import pytest

from pysignalduino.clients import DECODERS, DispatchContext, decode as dispatch_decode
from pysignalduino.clients.it import (
    V3_DIM_LEVELS,
    bits_to_tristate,
    build_send_commands,
    commands_for_code,
    decode,
    decrypt_he800,
    encrypt_he800,
    ev1527_housecode_to_tristate,
    housecode_to_rotary,
    rotary_to_housecode,
    tristate_to_bits,
)


def _v1_dmsg(tristate_12: str) -> str:
    """Helper: encode a 12-char quad/tristate string into an IT V1 dmsg ('i' + 6 hex)."""
    bits = tristate_to_bits(tristate_12)
    return "i" + format(int(bits, 2), "06X")


def _v3_dmsg(symbols: str) -> str:
    """Helper: encode a 32- or 36-char V3 symbol string (0/1/D/2) into a dmsg."""
    v3_to_bin = {"0": "01", "1": "10", "D": "00", "2": "11"}
    bits = "".join(v3_to_bin[c] for c in symbols)
    hex_len = len(bits) // 4
    return "i" + format(int(bits, 2), f"0{hex_len}X")


def _he_eu_dmsg(bits_57: str, pad_to_bits: int = 72) -> str:
    """Helper: encode a 57-bit HE_EU payload into a dmsg ('ih' + hex)."""
    padded = bits_57.ljust(pad_to_bits, "0")
    hex_len = pad_to_bits // 4
    return "ih" + format(int(padded, 2), f"0{hex_len}X")


# ---------------------------------------------------------------------------
# Registration & helpers
# ---------------------------------------------------------------------------


def test_registered_in_decoders():
    assert "IT" in DECODERS
    assert DECODERS["IT"] is decode


def test_rotary_conversion():
    assert rotary_to_housecode("A1") == ("000000000F", "FF", "F0", "0F", "00")
    assert rotary_to_housecode("J10") == ("F00FF00F0F", "FF", "F0", "0F", "00")
    assert rotary_to_housecode("P16") == ("FFFFFFFF0F", "FF", "F0", "0F", "00")
    assert rotary_to_housecode("IV1") == ("FFF00FFF0F", "FF", "F0", "0F", "00")
    assert rotary_to_housecode("II2") == ("F0FFF0FF0F", "FF", "F0", "0F", "00")
    assert rotary_to_housecode("Z99") is None

    assert housecode_to_rotary("000000000F") == "A1"
    assert housecode_to_rotary("F00FF00F0F") == "J10"
    assert housecode_to_rotary("FFFFFFFF0F") == "P16"
    assert housecode_to_rotary("00FF00F0FF") is None


def test_tristate_bit_roundtrip():
    ts = "01FD0F1D"
    bits = tristate_to_bits(ts)
    assert bits == "0011011000011110"
    assert bits_to_tristate(bits) == ts


# ---------------------------------------------------------------------------
# Receive: IT V1 & SBC_FreeTec
# ---------------------------------------------------------------------------


def test_decode_v1_intertechno_rotary_on_and_off():
    ctx = DispatchContext(protocol_id="3")
    # A1 on: 000000000F + FF -> bits 00000000 00000000 00010101 -> i000015
    dmsg_on = _v1_dmsg("000000000FFF")
    res = dispatch_decode("IT", dmsg_on, ctx)
    assert len(res) == 1
    dev = res[0]
    assert dev.module == "IT"
    assert dev.device_id == "IT_000000000F"
    assert dev.model == "itswitch"
    assert dev.event == "on"
    assert dev.readings["state"] == "on"
    assert dev.readings["button"] == "FF"
    assert dev.readings["protocol"] == "V1"
    assert dev.readings["rotary"] == "A1"
    assert dev.commands == {
        "on": "P3#is000000000FFF#R6",
        "off": "P3#is000000000FF0#R6",
    }

    # A1 off: 000000000F + F0
    dmsg_off = _v1_dmsg("000000000FF0")
    res_off = decode(dmsg_off, ctx)
    assert len(res_off) == 1
    assert res_off[0].device_id == "IT_000000000F"
    assert res_off[0].readings["state"] == "off"
    assert res_off[0].readings["button"] == "F0"
    assert res_off[0].event == "off"


def test_decode_v1_rewe_elro_from_data_pm():
    # Demodulated from Data.pm protocol 3 REWE Model 0175926R:
    # bits: 0100 0101 0001 0101 0001 0001 -> hex 451511 -> tristate F0FF0FFF0F0F
    ctx = DispatchContext(protocol_id="3")
    res = decode("i451511", ctx)
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "IT_F0FF0FFF0F"
    assert dev.readings["state"] == "on"
    assert dev.readings["button"] == "0F"
    assert dev.readings["protocol"] == "V1"
    assert dev.event == "on"
    assert dev.commands == {
        "on": "P3#isF0FF0FFF0F0F#R6",
        "off": "P3#isF0FF0FFF0FF0#R6",
    }


def test_decode_v1_quadstate_action_code():
    # Non-original ITv1 with "1D" as action code (from 10_IT.pm docs)
    ctx = DispatchContext(protocol_id="3")
    dmsg = _v1_dmsg("001F0010001D")
    res = decode(dmsg, ctx)
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "IT_001F001000"
    assert dev.readings["protocol"] == "V1"
    assert dev.readings["button"] == "1D"
    assert dev.readings["state"] == "1D"
    assert dev.event == "1D"


def test_decode_sbc_freetec():
    # SBC_FreeTec: dmsg[6] == '0' and msgcode[8:10] != 'FF'
    ctx = DispatchContext(protocol_id="3")
    dmsg_on = _v1_dmsg("FFF00FFF0100")
    assert dmsg_on[6] == "0"
    res = decode(dmsg_on, ctx)
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "IT_FFF00FFF"
    assert dev.readings["protocol"] == "SBC_FreeTec"
    assert dev.readings["state"] == "on"
    assert dev.readings["button"] == "0100"
    assert dev.event == "on"
    assert dev.commands["on"] == "P3#isFFF00FFF0100#R6"
    assert dev.commands["off"] == "P3#isFFF00FFF1000#R6"

    dmsg_off = _v1_dmsg("FFF00FFF1000")
    res_off = decode(dmsg_off, ctx)
    assert res_off[0].readings["state"] == "off"
    assert res_off[0].event == "off"


# ---------------------------------------------------------------------------
# Receive: EV1527 & itswitch_CHN
# ---------------------------------------------------------------------------


def test_decode_ev1527_itswitch_chn_from_data_pm():
    # Real captures from Data.pm protocol 3 (itswitch_CHN door/window sensor):
    # open:  110110001110100000001010 -> iD8E80A
    # close: 110110001110100000001110 -> iD8E80E
    ctx = DispatchContext(protocol_id="3")

    res_open = decode("iD8E80A", ctx)
    assert len(res_open) == 1
    dev = res_open[0]
    assert dev.device_id == "IT_1527xd8e80"
    assert dev.model == "itswitch_CHN"
    assert dev.readings["protocol"] == "EV1527"
    assert dev.readings["state"] == "open"
    assert dev.readings["button"] == "1010"
    assert dev.event == "open"
    assert "open" in dev.commands and "closed" in dev.commands and "tamper" in dev.commands

    res_closed = decode("iD8E80E", ctx)
    assert len(res_closed) == 1
    assert res_closed[0].device_id == "IT_1527xd8e80"
    assert res_closed[0].readings["state"] == "closed"
    assert res_closed[0].event == "closed"

    # Tamper code 0111
    res_tamper = decode("iD8E807", ctx)
    assert len(res_tamper) == 1
    assert res_tamper[0].readings["state"] == "tamper"
    assert res_tamper[0].event == "tamper"


def test_decode_ev1527_on_off_and_custom_button():
    ctx = DispatchContext(protocol_id="3")
    # 0xE0FEC = 1110 0000 1111 1110 1100 (contains '10' pairs -> EV1527)
    res_on = decode("iE0FEC3", ctx)  # 0011 = on
    assert len(res_on) == 1
    assert res_on[0].device_id == "IT_1527xe0fec"
    assert res_on[0].model == "ev1527"
    assert res_on[0].readings["protocol"] == "EV1527"
    assert res_on[0].readings["state"] == "on"
    assert res_on[0].event == "on"

    res_off = decode("iE0FEC0", ctx)  # 0000 = off
    assert len(res_off) == 1
    assert res_off[0].readings["state"] == "off"
    assert res_off[0].event == "off"

    res_btn = decode("iE0FEC8", ctx)  # 1000 = button 1000
    assert len(res_btn) == 1
    assert res_btn[0].readings["state"] == "1000"
    assert res_btn[0].readings["button"] == "1000"
    assert res_btn[0].event == "1000"


# ---------------------------------------------------------------------------
# Receive: IT V3 (arctech self-learning 32-bit switch & 36-bit dimmer)
# ---------------------------------------------------------------------------


def test_decode_v3_switch_and_group():
    ctx = DispatchContext(protocol_id="17")
    addr = "00111100110101010110011111"
    unit = "0001"

    # Single switch ON
    dmsg_on = _v3_dmsg(addr + "0" + "1" + unit)
    assert len(dmsg_on) == 17
    res = decode(dmsg_on, ctx)
    assert len(res) == 1
    dev = res[0]
    expected_hex = f"{int(addr + '0' + unit, 2):x}"
    assert dev.device_id == f"IT_V3_{expected_hex}"
    assert dev.model == "itswitch"
    assert dev.readings["protocol"] == "V3"
    assert dev.readings["state"] == "on"
    assert dev.readings["group"] == 0
    assert dev.readings["unit"] == unit
    assert dev.event == "on"
    assert dev.commands == {
        "on": f"P17#{addr}01{unit}#R6",
        "off": f"P17#{addr}00{unit}#R6",
    }

    # Group OFF
    dmsg_grp_off = _v3_dmsg(addr + "1" + "0" + "0000")
    res_grp = decode(dmsg_grp_off, ctx)
    assert len(res_grp) == 1
    assert res_grp[0].readings["group"] == 1
    assert res_grp[0].readings["state"] == "off"
    assert res_grp[0].event == "off"
    assert res_grp[0].commands["off"] == f"P17#{addr}100000#R6"


def test_decode_v3_dimmer_36bit():
    ctx = DispatchContext(protocol_id="17")
    addr = "10101010101010101010101010"
    unit = "0010"

    # dim_code = 0111 (7) -> int((8 * 100) / 16) = 50 -> dim50%
    dmsg_50 = _v3_dmsg(addr + "0" + "D" + unit + "0111")
    assert len(dmsg_50) == 19
    res = decode(dmsg_50, ctx)
    assert len(res) == 1
    dev = res[0]
    assert dev.model == "itdimmer"
    assert dev.readings["protocol"] == "V3"
    assert dev.readings["state"] == "dim50%"
    assert dev.readings["dim"] == 50
    assert dev.event == "dim50%"
    assert dev.commands["dim50%"] == f"P17#{addr}0D{unit}0111#R6"
    assert dev.commands["dim00%"] == f"P17#{addr}00{unit}#R6"

    # dim_code = 1111 (15) -> int((16 * 100) / 16) = 100 -> state "on", dim 100
    dmsg_100 = _v3_dmsg(addr + "0" + "D" + unit + "1111")
    res_100 = decode(dmsg_100, ctx)
    assert res_100[0].readings["state"] == "on"
    assert res_100[0].readings["dim"] == 100
    assert res_100[0].event == "on"

    # dim_code = 0000 (0) -> int((1 * 100) / 16) = 6 -> dim06%
    dmsg_06 = _v3_dmsg(addr + "0" + "D" + unit + "0000")
    res_06 = decode(dmsg_06, ctx)
    assert res_06[0].readings["state"] == "dim06%"
    assert res_06[0].readings["dim"] == 6


def test_decode_v3_rejects_invalid_symbols():
    ctx = DispatchContext(protocol_id="17")
    # 'D' in 17-char frame (missing 4-bit dim suffix)
    assert decode(_v3_dmsg("0" * 26 + "0" + "D" + "0000"), ctx) == []
    # '2' in address
    assert decode(_v3_dmsg("2" + "0" * 25 + "0" + "1" + "0000"), ctx) == []
    # '2' as onoffcode
    assert decode(_v3_dmsg("0" * 26 + "0" + "2" + "0000"), ctx) == []


# ---------------------------------------------------------------------------
# Receive & Crypto: HomeEasy HE800
# ---------------------------------------------------------------------------


def test_he800_encrypt_decrypt_roundtrip():
    for tx in (1, 1234, 65535):
        for rx in (0, 1, 4, 15):
            for mode in (0, 1, 2, 5, 9):
                for rc in range(4):
                    bits28 = encrypt_he800(tx, rx, mode, rc)
                    assert len(bits28) == 28
                    msg_val = int(bits28, 2) << 4
                    assert decrypt_he800(msg_val) == (tx, rx, mode, rc)


def test_decode_he800_from_data_pm():
    # Demodulated from Data.pm protocol 35 (HomeEasy HE800, comment: "off | vHE800")
    ctx = DispatchContext(protocol_id="35")
    res = decode("ih1AE282A000", ctx)
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id.startswith("IT_HE800_")
    assert dev.readings["protocol"] == "HE800"
    assert dev.readings["state"] == "off"
    assert dev.event == "off"
    assert dev.commands["on"].startswith("P35#")
    assert dev.commands["off"].startswith("P35#")


def test_decode_he800_on_dim_group_and_sduino_9char():
    ctx = DispatchContext(protocol_id="35")

    # On command, rolling code 2
    bits28 = encrypt_he800(4321, 3, 1, rolling_code=2)
    dmsg = "ih" + format(int(bits28, 2) << 4, "08X")
    res = decode(dmsg, ctx)
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "IT_HE800_4321_3"
    assert dev.readings["state"] == "on"
    assert dev.readings["transmitter_id"] == 4321
    assert dev.readings["unit"] == 3
    assert dev.readings["group"] == 0
    assert dev.readings["rolling_code"] == 2
    assert dev.event == "on"

    # Dim 50% (mode=5), broadcast (receiver_id=0)
    bits28_dim = encrypt_he800(100, 0, 5, rolling_code=1)
    dmsg_dim = "ih" + format(int(bits28_dim, 2) << 4, "08X")
    res_dim = decode(dmsg_dim, ctx)
    assert len(res_dim) == 1
    assert res_dim[0].device_id == "IT_HE800_100_0"
    assert res_dim[0].model == "itdimmer"
    assert res_dim[0].readings["state"] == "dim50%"
    assert res_dim[0].readings["dim"] == 50
    assert res_dim[0].readings["group"] == 1

    # 9-char sduino message (trailing 0 appended automatically)
    assert dmsg[-1] == "0"
    res_9 = decode(dmsg[:-1], ctx)
    assert len(res_9) == 1
    assert res_9[0].device_id == "IT_HE800_4321_3"


# ---------------------------------------------------------------------------
# Receive: HomeEasy HE_EU
# ---------------------------------------------------------------------------


def test_decode_he_eu_from_data_pm_and_master():
    ctx = DispatchContext(protocol_id="65")
    # Real 57-bit capture from Data.pm protocol 65 (comment: "on | vHE_EU")
    bits57 = "110001111000111100110110011011011100100011110010111001011"
    addr46 = bits57[:46]
    unit7 = bits57[50:57]
    dmsg = _he_eu_dmsg(bits57, pad_to_bits=72)
    assert len(dmsg) == 20

    res = decode(dmsg, ctx)
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == f"IT_{addr46}{unit7}"
    assert dev.readings["protocol"] == "HE_EU"
    assert dev.readings["state"] == "on"
    assert dev.readings["mode"] == "single"
    assert dev.readings["group"] == 0
    assert dev.readings["unit"] == unit7
    assert dev.event == "on"
    assert dev.commands == {
        "on": f"P65#{addr46}1011{unit7}#R6",
        "off": f"P65#{addr46}0111{unit7}#R6",
    }

    # Single OFF (onoff=01, group=11)
    dmsg_off = _he_eu_dmsg(addr46 + "01" + "11" + unit7, pad_to_bits=64)
    assert len(dmsg_off) == 18
    res_off = decode(dmsg_off, ctx)
    assert res_off[0].readings["state"] == "off"
    assert res_off[0].readings["mode"] == "single"

    # Master/group ON (onoff=01, group=01) & OFF (onoff=00, group=11)
    dmsg_m_on = _he_eu_dmsg(addr46 + "01" + "01" + unit7, pad_to_bits=64)
    res_m_on = decode(dmsg_m_on, ctx)
    assert res_m_on[0].readings["state"] == "on"
    assert res_m_on[0].readings["mode"] == "master"
    assert res_m_on[0].readings["group"] == 1
    assert res_m_on[0].commands == {
        "on": f"P65#{addr46}0101{unit7}#R6",
        "off": f"P65#{addr46}0011{unit7}#R6",
    }

    dmsg_m_off = _he_eu_dmsg(addr46 + "00" + "11" + unit7, pad_to_bits=64)
    res_m_off = decode(dmsg_m_off, ctx)
    assert res_m_off[0].readings["state"] == "off"
    assert res_m_off[0].readings["mode"] == "master"
    assert res_m_off[0].readings["group"] == 1


# ---------------------------------------------------------------------------
# Send: build_send_commands & commands_for_code
# ---------------------------------------------------------------------------


def test_commands_for_code_v1_and_options():
    cmds = commands_for_code("00FF00F0FF", "V1")
    assert cmds == {
        "on": "P3#is00FF00F0FFFF#R6",
        "off": "P3#is00FF00F0FFF0#R6",
    }

    # Rotary code A1
    assert commands_for_code("A1", "V1") == {
        "on": "P3#is000000000FFF#R6",
        "off": "P3#is000000000FF0#R6",
    }

    # 12-char ELRO code
    assert commands_for_code("F0FF0FFF0F0F", "V1") == {
        "on": "P3#isF0FF0FFF0F0F#R6",
        "off": "P3#isF0FF0FFF0FF0#R6",
    }

    # Repeats, clock, frequency, protocol_id, userV1setCodes
    cmds_ext = build_send_commands(
        "A1",
        protocol="V1",
        dimmer=True,
        repeats=4,
        clock=350,
        frequency=433.92,
        protocol_id="3.1",
        user_set_codes={"red": "FD", "up": "1001"},
    )
    assert cmds_ext["on"] == "P3.1#is000000000FFF#R4#C350#F10b071"
    assert cmds_ext["dimup"] == "P3.1#is000000000F0F#R4#C350#F10b071"
    assert cmds_ext["dimdown"] == "P3.1#is000000000F00#R4#C350#F10b071"
    assert cmds_ext["red"] == "P3.1#is000000000FFD#R4#C350#F10b071"
    assert cmds_ext["up"] == "P3.1#is000000000FDF#R4#C350#F10b071"


def test_commands_for_code_ev1527():
    # 0xE0FEC -> 11 10 00 00 11 11 11 10 11 00 -> 1 D 0 0 1 1 1 D 1 0
    assert ev1527_housecode_to_tristate("1527xe0fec") == "1D00111D10"
    cmds = commands_for_code("1527xe0fec", "EV1527")
    # on=0011 -> 01, off=0000 -> 00
    assert cmds == {
        "on": "P3#is1D00111D1001#R6",
        "off": "P3#is1D00111D1000#R6",
    }


def test_commands_for_code_v3_and_dimmer_roundtrip():
    addr = "00111100110101010110011111"
    cmds = build_send_commands(addr, protocol="V3", group="0", unit="0011", dimmer=True)
    assert cmds["on"] == f"P17#{addr}010011#R6"
    assert cmds["off"] == f"P17#{addr}000011#R6"
    assert cmds["dimup"] == f"P17#{addr}0D00111111#R6"
    assert cmds["dimdown"] == f"P17#{addr}0D00110000#R6"

    ctx = DispatchContext(protocol_id="17")
    for pct in V3_DIM_LEVELS:
        send_str = cmds[f"dim{pct:02d}%"]
        payload = send_str.split("#")[1]
        decoded = decode(_v3_dmsg(payload), ctx)
        assert len(decoded) == 1
        if pct == 0:
            assert decoded[0].readings["state"] == "off"
        elif pct == 100:
            assert decoded[0].readings["state"] == "on"
            assert decoded[0].readings["dim"] == 100
        elif pct == 93:
            # 10_IT.pm: int(15 * 93 / 100) == 13 (0b1101) -> decodes back to 87%
            assert payload.endswith("1101")
            assert decoded[0].readings["state"] == "dim87%"
        else:
            assert decoded[0].readings["state"] == f"dim{pct:02d}%"
            assert decoded[0].readings["dim"] == pct


def test_commands_for_code_he800_and_he_eu():
    he800_cmds = commands_for_code("1234_2", "HE800")
    assert he800_cmds["on"].startswith("P35#")
    assert len(he800_cmds["on"].split("#")[1]) == 28
    assert he800_cmds["off"].startswith("P35#")

    addr46 = "10" * 23
    he_eu_cmds = commands_for_code(f"{addr46} 0 1001011", "HE_EU")
    assert he_eu_cmds == {
        "on": f"P65#{addr46}10111001011#R6",
        "off": f"P65#{addr46}01111001011#R6",
    }


def test_build_send_commands_validation_errors():
    with pytest.raises(ValueError):
        commands_for_code("INVALID", "V1")
    with pytest.raises(ValueError):
        commands_for_code("000000000F", "UNKNOWN_PROTO")
    with pytest.raises(ValueError):
        commands_for_code("1234", "V3")
    with pytest.raises(ValueError):
        commands_for_code("bad_he800", "HE800")


# ---------------------------------------------------------------------------
# Bad radio input safety
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_dmsg",
    [
        "",
        "i",
        "s123456",
        "i12345",
        "i1234567",
        "iZZZZZZ",
        "ih1234",
        "ihGGGGGGGG",
        "i" + "0" * 15,
        "i" + "0" * 20,
        "ih" + "0" * 15,
    ],
)
def test_decode_invalid_messages_return_empty(bad_dmsg: str):
    ctx = DispatchContext(protocol_id="3")
    assert decode(bad_dmsg, ctx) == []
