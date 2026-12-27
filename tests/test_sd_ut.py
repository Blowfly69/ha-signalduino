"""Tests for pysignalduino.clients.sd_ut (port of FHEM 14_SD_UT.pm)."""

from __future__ import annotations

import pytest

from pysignalduino.clients import DECODERS, DispatchContext, decode
from pysignalduino.clients.sd_ut import (
    MODELS,
    bin_to_tristate,
    build_hamulight_dim_command,
    build_send_commands,
    decode as decode_sd_ut,
    tristate_to_bin,
)


def _ctx(protocol_id: str) -> DispatchContext:
    return DispatchContext(protocol_id=protocol_id)


def test_registered_in_decoders() -> None:
    assert "SD_UT" in DECODERS
    assert DECODERS["SD_UT"] is decode_sd_ut


def test_tristate_helpers() -> None:
    assert bin_to_tristate("10111010111110") == "F1FF11F"
    assert tristate_to_bin("F1FF11F") == "10111010111110"
    assert bin_to_tristate("01") is None
    assert bin_to_tristate("000") is None
    assert tristate_to_bin("X") is None


# ---------------------------------------------------------------------------
# Receive tests (vectors from RFFHEM t/FHEM/14_SD_UT/testData.json)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("dmsg", "expected_model", "expected_id", "expected_state", "extra"),
    [
        # P14 Chilitec_22640
        ("P14#AA808", "Chilitec_22640", "Chilitec_22640_AA80", "power_on", {}),
        ("P14#AA80C", "Chilitec_22640", "Chilitec_22640_AA80", "brightness_plus", {}),
        ("P14#AA80A", "Chilitec_22640", "Chilitec_22640_AA80", "flickering_slowly", {}),
        # P20 RCnoName20 / 09 / 10 / 15 / DC_1961_TG / CREATE_6601L
        ("P20#17E911B0", "RCnoName20", "RCnoName20_17E9", "on", {}),
        ("P20#17E90508", "RCnoName20", "RCnoName20_17E9", "off", {}),
        ("P20#024F0201", "RCnoName20_09", "RCnoName20_09_024F", "fan_low", {"rolling_code": 0}),
        ("P20#024F0636", "RCnoName20_09", "RCnoName20_09_024F", "fan_stop", {"rolling_code": 3}),
        ("P20#3E001E3B", "RCnoName20_10", "RCnoName20_10_3E00", "light_on", {"rolling_code": 3}),
        ("P20#3E001644", "RCnoName20_10", "RCnoName20_10_3E00", "light_off", {"rolling_code": 4}),
        ("P20#1846A865", "DC_1961_TG", "DC_1961_TG_1846", "light_on_off", {"rolling_code": 6}),
        ("P20#1846A77B", "DC_1961_TG", "DC_1961_TG_1846", "fan_off", {"rolling_code": 7}),
        ("P20#1B9008BA", "CREATE_6601L", "CREATE_6601L_1B900", "fan_direction", {"rolling_code": 11}),
        ("P20#1B90047A", "CREATE_6601L", "CREATE_6601L_1B900", "beeper_on_off", {"rolling_code": 7}),
        ("P20#1B900485", "CREATE_6601L", "CREATE_6601L_1B900", "fan_5", {"rolling_code": 8}),
        ("P20#41267CBB", "RCnoName20_15", "RCnoName20_15_41267", "time_4h", {"rolling_code": 3}),
        # P22 Hamulight_AB
        ("P22#36055F47", "Hamulight_AB", "Hamulight_AB_3605", "on_off", {}),
        ("P22#3605553D", "Hamulight_AB", "Hamulight_AB_3605", "dim_1", {}),
        ("P22#36058C74", "Hamulight_AB", "Hamulight_AB_3605", "dim", {"dim_raw": 0x8C}),
        # P24 Visivo
        ("P24#9F7DF825029C10", "Visivo", "Visivo_7DF825", "up", {}),
        ("P24#9F7DF82508A210", "Visivo", "Visivo_7DF825", "stop", {}),
        # P26 xavax
        ("P26#DAAB255487", "xavax", "xavax_DAAB", "Ch1_on", {}),
        ("P26#DAAB255478", "xavax", "xavax_DAAB", "Ch1_off", {}),
        # P29 Westinghouse Buttons_five / Buttons_six
        ("P29#FBE", "Buttons_five", "Buttons_five_E", "fan_off", {"dip_switches": "1110 (off|off|off|on)"}),
        ("P29#DFE", "Buttons_six", "Buttons_six_E", "light_dimm", {"dip_switches": "1110 (off|off|off|on)"}),
        # P34 TR_502MSV / QUIGG_DMV
        ("P34#891EE", "TR_502MSV", "TR_502MSV_891", "Ch1_on", {}),
        ("P34#891FF", "TR_502MSV", "TR_502MSV_891", "Ch1_off", {}),
        ("P34#FFFEE", "TR_502MSV", "TR_502MSV_FFF", "Ch1_on", {}),
        # P46 Tedsen_SKX*
        ("P46#BAFB0", "Tedsen_SKX1xx", "Tedsen_SKX1xx_F1FF11F", "Button_1", {"tristate_code": "F1FF11F10"}),
        ("P46#ECF20", "Tedsen_SKX2xx", "Tedsen_SKX2xx_1F10110", "Button_1", {"tristate_code": "1F10110F0"}),
        ("P46#ECA2C", "Tedsen_SKX6xx", "Tedsen_SKX6xx_1F10FF0", "Button_6", {"tristate_code": "1F10FF0F1"}),
        # P56 AC114_01B
        ("P56#A300587B010043178", "AC114_01B", "AC114_01B_00587B", "down", {}),
        ("P56#A347969601000B7F8", "AC114_01B", "AC114_01B_479696", "up", {}),
        ("P56#A3479696010023978", "AC114_01B", "AC114_01B_479696", "stop", {}),
        # P68 Medion OR28V
        ("P68#618C0", "OR28V", "OR28V_1", "channel_minus", {}),
        ("P68#608B0", "OR28V", "OR28V_1", "channel_plus", {}),
        ("P68#57820", "OR28V", "OR28V_1", "power", {}),
        # P69 Hoermann HS1_868_BS / HSM4
        ("P69#00F62A9C01C", "HS1_868_BS", "HS1_868_BS_F62A9C01C", "receive", {}),
        ("P69#00E6BE9107C", "HSM4", "HSM4_E6BE910", "button_1", {}),
        # P76 LED_XM21_0
        ("P76#FFFFFFFFFFFFFFFF", "LED_XM21_0", "LED_XM21_0_FFFFFFFFFFFFFF", "on", {}),
        ("P76#FFFFFFFFFFFFFFC", "LED_XM21_0", "LED_XM21_0_FFFFFFFFFFFFFF", "off", {}),
        # P78 BeSmart_S4
        ("P78#53490", "BeSmart_S4", "BeSmart_S4_534", "light_toggle", {}),
        ("P78#53488", "BeSmart_S4", "BeSmart_S4_534", "level_up", {}),
        ("P78#53484", "BeSmart_S4", "BeSmart_S4_534", "level_down", {}),
        # P81 SA_434_1_mini
        ("P81#604", "SA_434_1_mini", "SA_434_1_mini_604", "receive", {}),
        # P83 RH787T / BeEasy_TX
        ("P83#077", "RH787T", "RH787T_0", "1_fan_minimum_speed", {"dip_switches": "0000 (on|on|on|on)"}),
        ("P83#4D5", "BeEasy_TX", "BeEasy_TX_4D4", "down", {}),
        ("P83#4D6", "BeEasy_TX", "BeEasy_TX_4D4", "up", {}),
        # P86 CAME / Novy / SF01
        ("P86#EEE", "CAME_TOP_432EV", "CAME_TOP_432EV_EE", "left_button", {}),
        ("P86#EED", "CAME_TOP_432EV", "CAME_TOP_432EV_EE", "right_button", {}),
        ("P86#555", "Novy_840029", "Novy_840029_55", "speed_plus", {}),
        ("P86#556", "Novy_840029", "Novy_840029_55", "speed_minus", {}),
        ("P86#5574C", "Novy_840029", "Novy_840029_55", "power_on_off", {}),
        ("P86#556F8", "Novy_840039", "Novy_840039_55", "ambient_light_on", {}),
        ("P86#A1530", "SF01_01319004", "SF01_01319004_A150", "plus", {}),
        ("P86#A1528", "SF01_01319004", "SF01_01319004_A150", "minus", {}),
        ("P86#A1538", "SF01_01319004", "SF01_01319004_A150", "light_on_off", {}),
        ("P86#A1524", "SF01_01319004", "SF01_01319004_A150", "delay", {}),
        ("P86#A1534", "SF01_01319004", "SF01_01319004_A150", "interval", {}),
        ("P86#26398", "SF01_01319004_Typ2", "SF01_01319004_Typ2_2638", "light_on_off", {}),
        ("P86#26384", "SF01_01319004_Typ2", "SF01_01319004_Typ2_2638", "delay", {}),
        # P90 RC_10
        ("P90#78690F250", "RC_10", "RC_10_7869_A", "on", {"channel": "A", "x_n4": "0000", "x_n5_8_on": "1111001001010"}),
        ("P90#78690E240", "RC_10", "RC_10_7869_A", "off", {"channel": "A", "x_n4": "0000", "x_n5_8_off": "1110001001000"}),
        ("P90#7869042B0", "RC_10", "RC_10_7869_all", "on", {"channel": "all"}),
        ("P90#786908230", "RC_10", "RC_10_7869_all", "off", {"channel": "all"}),
        # P92 Krinner_LUMIX
        ("P92#A06C3601", "Krinner_LUMIX", "Krinner_LUMIX_A06C360", "on", {}),
        ("P92#A06C3600", "Krinner_LUMIX", "Krinner_LUMIX_A06C360", "off", {}),
        # P93 KL_RF01
        ("P93#16F610EF0", "KL_RF01", "KL_RF01_16F6", "light_color_cold_white", {}),
        # P95 Techmar
        ("P95#7709F5DE09F60", "Techmar", "Techmar_7709F5DE", "Group_1_on", {}),
        ("P95#7709F5DE11EE0", "Techmar", "Techmar_7709F5DE", "Group_5_on", {}),
        ("P95#7709F5DE02FD0", "Techmar", "Techmar_7709F5DE", "Group_8_off", {}),
        # P97 Momento
        ("P97#0000064248", "Momento", "Momento_0000064", "play/pause", {}),
        ("P97#0000064147", "Momento", "Momento_0000064", "power", {}),
        ("P97#000006444A", "Momento", "Momento_0000064", "up", {}),
        # P99 Navaris
        ("P99#211073", "Navaris", "Navaris_211073", "receive", {}),
        # P104 TR60C1
        ("P104#0F80", "TR60C1", "TR60C1_0", "light_off_fan_off", {}),
        ("P104#9780", "TR60C1", "TR60C1_9", "light_off_fan_4", {}),
        ("P104#B38F", "TR60C1", "TR60C1_B", "light_on_fan_2", {}),
        # P105 BF_301
        ("P105#FAD08883A3", "BF_301", "BF_301_FAD0", "down", {}),
        ("P105#FAD08A83A1", "BF_301", "BF_301_FAD0", "stop", {}),
        ("P105#FAD08383A8", "BF_301", "BF_301_FAD0", "up", {}),
        # P114 TR401
        ("P114#B1F", "TR401", "TR401_0_2", "off", {"channel": 2}),
        ("P114#31F", "TR401", "TR401_0_2", "on", {"channel": 2}),
        # P118 Meikee
        ("P118#20D302", "Meikee_24", "Meikee_24_20D3", "on", {}),
        ("P118#20D301", "Meikee_24", "Meikee_24_20D3", "off", {}),
        ("P118#20D300", "Meikee_24", "Meikee_24_20D3", "learn", {}),
        # P121 TC6861
        ("P121#03DC7E", "TC6861", "TC6861_3DC_1", "off", {"channel": 1}),
        ("P121#33DC7E", "TC6861", "TC6861_3DC_1", "on", {"channel": 1}),
        # P127 RCnoName127
        ("P127#3603A370", "RCnoName127", "RCnoName127_3603A", "fan_off", {}),
        ("P127#3603AA50", "RCnoName127", "RCnoName127_3603A", "light_on_off", {}),
        # P128 RCnoName128
        ("P128#8A7FF4", "RCnoName128", "RCnoName128_8A7F", "fan_slower", {}),
        ("P128#8A7FF7", "RCnoName128", "RCnoName128_8A7F", "fan_on_off", {}),
        # P130 CREATE_6601TL / RCnoName130
        ("P130#F53AFE", "CREATE_6601TL", "CREATE_6601TL_F53A", "light_on_off", {}),
        ("P130#F53AFA", "CREATE_6601TL", "CREATE_6601TL_F53A", "fan_faster", {}),
        ("P130#3115F5", "RCnoName130", "RCnoName130_3115", "color_plus", {}),
        # P132 HA_HX2
        ("P132#01EFAC", "HA_HX2", "HA_HX2_01EF", "off", {}),
        ("P132#85EFAA", "HA_HX2", "HA_HX2_85EF", "on", {}),
    ],
)
def test_decode_remotes(
    dmsg: str,
    expected_model: str,
    expected_id: str,
    expected_state: str,
    extra: dict,
) -> None:
    proto = dmsg.split("#")[0][1:]
    devices = decode("SD_UT", dmsg, _ctx(proto))
    assert len(devices) == 1
    dev = devices[0]
    assert dev.module == "SD_UT"
    assert dev.model == expected_model
    assert dev.device_id == expected_id
    assert dev.readings["state"] == expected_state
    assert dev.readings["button"] == expected_state
    assert dev.event == expected_state
    for key, val in extra.items():
        assert dev.readings[key] == val
    if expected_model != "RC_10":
        assert dev.commands, f"Expected send commands for {expected_model}"


def test_decode_unitec_47031() -> None:
    devices = decode("SD_UT", "P30#955", _ctx("30"))
    assert len(devices) == 1
    dev = devices[0]
    assert dev.model == "Unitec_47031"
    assert dev.device_id == "Unitec_47031_95"
    assert dev.readings["state"] == "1"
    assert dev.readings["system_housecode"] == "10010101 (on|off|off|on|off|on|off|on)"
    assert dev.readings["zone"] == "010 (off|on|off) - Zone 3"
    assert dev.readings["usersystem"] == "Unitec 47121"
    assert dev.commands == {}
    assert dev.event is None


@pytest.mark.parametrize(
    ("dmsg", "proto", "model", "dev_id", "expected_readings"),
    [
        (
            "P91#80306644B",
            "91",
            "MD_2018R",
            "MD_2018R_803066",
            {
                "battery": "ok",
                "contact": "Alarm",
                "device_type": "vibration",
                "keepalive": "event",
                "state": "warning",
            },
        ),
        (
            "P91#91DF4F4EB",
            "91",
            "MD_210R",
            "MD_210R_91DF4F",
            {
                "battery": "ok",
                "contact": "open",
                "device_type": "switch",
                "keepalive": "event",
                "sabotage": "closed",
                "state": "warning",
            },
        ),
        (
            "P91.1#91DF4F4EB",
            "91.1",
            "MD_210R",
            "MD_210R_91DF4F",
            {
                "battery": "ok",
                "contact": "open",
                "device_type": "switch",
                "keepalive": "event",
                "sabotage": "closed",
                "state": "warning",
            },
        ),
        (
            "P91#FCC17E1CA",
            "91",
            "MD_2003R",
            "MD_2003R_FCC17E",
            {
                "battery": "ok",
                "contact": "no Alarm",
                "device_type": "gas",
                "keepalive": "periodically",
                "state": "normal",
            },
        ),
    ],
)
def test_decode_atlantic_security(
    dmsg: str, proto: str, model: str, dev_id: str, expected_readings: dict
) -> None:
    devices = decode("SD_UT", dmsg, _ctx(proto))
    assert len(devices) == 1
    dev = devices[0]
    assert dev.model == model
    assert dev.device_id == dev_id
    assert dev.readings == expected_readings
    assert dev.commands == {}
    assert dev.event is None


@pytest.mark.parametrize(
    "bad_dmsg",
    [
        "",
        "garbage",
        "P999#1234",
        "P14#ZZZ",
        "P24#9F7DF82508C210",      # Visivo bad checksum
        "P24#9F7DF825019B10",      # Visivo Command 2 ignored
        "P26#DABB255478",          # xavax bad addr invert
        "P26#DAAB255468",          # xavax bad cmd invert
        "P29#F0E",                 # Buttons_five/six bad fixed bits
        "P56#A300587B810043178",   # AC114_01B bad checksum
        "P68#57823",               # OR28V bad checksum
        "P90#AC2E43C61",           # RC_10 invalid button
        "P91#91DF4F4EA",           # Atlantic Security bad XOR
        "P93#16F610FF0",           # KL_RF01 bad nibble invert
        "P95#7709F5DE09160",       # Techmar bad byte invert
        "P97#000006443A",          # Momento bad checksum
        "P105#FAD08384A8",         # BF_301 wrong model byte
        "P22#36055F48",            # Hamulight_AB bad checksum
        "P114#B10",                # TR401 missing 11111 trailer
    ],
)
def test_decode_invalid_returns_empty(bad_dmsg: str) -> None:
    assert decode("SD_UT", bad_dmsg, _ctx("0")) == []


# ---------------------------------------------------------------------------
# Send tests (exact vectors from RFFHEM t/FHEM/14_SD_UT/03_set.t)
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("model", "device_code", "cmd", "kwargs", "expected_send"),
    [
        ("Buttons_six", "E", "fan_off", {}, "P29#111110111110#R5"),
        ("Buttons_six", "E", "1_fan_low_speed", {"repeats": 4}, "P29#011111111110#R4"),
        ("Buttons_five", "E", "fan_off", {}, "P29#111110111110#R5"),
        ("RCnoName20_10", "3E00", "light_on", {}, "P20#00111110000000000001111000011001#R5"),
        ("RCnoName20_10", "3E00", "fan_high", {"rolling_code": 15}, "P20#00111110000000000001010000000010#R5"),
        ("CREATE_6601L", "1B900", "beeper_on_off", {"rolling_code": 3}, "P20#00011011100100000000010001001001#R5"),
        ("CREATE_6601L", "1B900", "fan_5", {"rolling_code": 4}, "P20#00011011100100000000010011010000#R5"),
        ("OR28V", "1", "volume_minus", {}, "P68#01011101100010000000#R5"),
        ("OR28V", "2", "volume_minus", {}, "P68#01101101100010000001#R5"),
        ("Chilitec_22640", "AA80", "power_on", {}, "P14#10101010100000001000#R5"),
        ("DC_1961_TG", "1846", "light_on_off", {}, "P20#00011000010001101010100000010010#R5"),
        ("Visivo", "7DF825", "up", {}, "P24#10011111011111011111100000100101000000101001110000010000#R5"),
        ("xavax", "DAAB", "Ch1_on", {}, "P26#11011010101010110010010101010100100001110P#R5"),
        ("QUIGG_DMV", "891", "Ch1_on", {}, "P34#10001001000111101110P#R5"),
        ("TR_502MSV", "FFF", "Ch1_on", {}, "P34#11111111111111101110P#R5"),
        ("Tedsen_SKX1xx", "F1FF11F", "Button_1", {}, "P46#101110101111101100#R5"),
        ("Tedsen_SKX2xx", "1F10110", "Button_1", {}, "P46#111011001111001000#R5"),
        ("Tedsen_SKX6xx", "1F10FF0", "Button_6", {}, "P46#111011001010001011#R5"),
        (
            "AC114_01B",
            "00587B",
            "down",
            {},
            "P56#10100011000000000101100001111011000000010000000001000011000101111P#R5",
        ),
        ("HS1_868_BS", "F62A9C01C", "send", {}, "P69#00000000111101100010101010011100000000011100#R5"),
        ("HSM4", "E6BE910", "button_1", {}, "P69#00000000111001101011111010010001000001111100#R5"),
        ("LED_XM21_0", "FFFFFFFFFFFFFF", "on", {}, "P76#" + "1" * 64 + "#R5"),
        ("BeSmart_S4", "534", "light_toggle", {}, "P78#01010011010010010000#R5"),
        ("SA_434_1_mini", "604", "send", {}, "P81#011000000100#R5"),
        ("RH787T", "0", "1_fan_minimum_speed", {}, "P83#000001110111#R5"),
        ("CAME_TOP_432EV", "EE", "right_button", {}, "P86#111011101101#R5"),
        ("Novy_840029", "55", "speed_plus", {}, "P86#010101010101#R5"),
        ("Novy_840039", "55", "ambient_light_on", {}, "P86#010101010110111110#R5#C375"),
        ("SF01_01319004", "A150", "plus", {}, "P86#101000010101001100#R5"),
        ("SF01_01319004_Typ2", "2638", "delay", {}, "P86#001001100011100001#R5"),
        (
            "RC_10",
            "7869_A",
            "on",
            {"rc10_n4": "0000", "rc10_n5_8_on": "1111001001010", "rc10_n5_8_off": "1110001001000"},
            "P90#0111100001101001000011110010010101#R5",
        ),
        ("Krinner_LUMIX", "A06C360", "on", {}, "P92#10100000011011000011011000000001#R5"),
        (
            "Krinner_LUMIX",
            "A06C360",
            "on",
            {"ut_frequency": 868.0},
            "P92#10100000011011000011011000000001#R5#F216276",
        ),
        ("KL_RF01", "16F6", "light_color_cold_white", {}, "P93#000101101111011000010000111011110#R5"),
        (
            "Techmar",
            "7709F5DE",
            "Group_5_on",
            {},
            "P95#01110111000010011111010111011110000100011110111000#R5",
        ),
        ("Momento", "0000064", "play/pause", {}, "P97#0000000000000000000001100100001001001000#R5"),
        ("Navaris", "211073", "send", {}, "P99#001000010001000001110011#R5"),
        ("TR60C1", "0", "light_off_fan_off", {}, "P104#0000111110000000#R5"),
        ("BF_301", "FAD0", "down", {}, "P105#1111101011010000100010001000001110100011#R5"),
        ("TR401", "0_2", "off", {}, "P114#101100011111#R5"),
        ("Meikee_24", "20D3", "on", {}, "P118#001000001101001100000010#R5"),
        ("TC6861", "3DC_1", "on", {}, "P121#P001100111101110001111110#R5"),
        ("RCnoName127", "3603A", "fan_1", {}, "P127#001101100000001110100000101111#R5"),
        ("RCnoName128", "8A7F", "button_left", {}, "P128#100010100111111111111110#R5"),
        ("HA_HX2", "85EF", "on", {}, "P132#100001011110111110101010#R5"),
        ("BeEasy_TX", "4D4", "down", {}, "P83#010011010101#R5"),
        ("Hamulight_AB", "3605", "dim_1", {}, "P22#00110110000001010101010100111101#R10"),
        ("RCnoName20_15", "41267", "all_off", {"rolling_code": 5}, "P20#01000001001001100111001101101001#R5"),
    ],
)
def test_build_send_commands(
    model: str,
    device_code: str,
    cmd: str,
    kwargs: dict,
    expected_send: str,
) -> None:
    cmds = build_send_commands(model, device_code, **kwargs)
    assert cmd in cmds
    assert cmds[cmd] == expected_send


def test_build_hamulight_dim_command() -> None:
    assert (
        build_hamulight_dim_command("3605", 5)
        == "P22#00110110000001011011000010011000#R10"
    )
    with pytest.raises(ValueError):
        build_hamulight_dim_command("3605", 4)
    with pytest.raises(ValueError):
        build_hamulight_dim_command("3605", 101)


def test_non_sendable_models_return_empty_commands() -> None:
    for model in ("Unitec_47031", "MD_210R", "MD_2018R", "MD_2003R", "unknown_model"):
        assert build_send_commands(model, "123456") == {}
    # RC_10 without learned readings cannot send
    assert build_send_commands("RC_10", "7869_A") == {}


def test_all_models_catalog_size() -> None:
    # 54 concrete models ported from %models in 14_SD_UT.pm (excluding 'unknown')
    assert len(MODELS) == 54
