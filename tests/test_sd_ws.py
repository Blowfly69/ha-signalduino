"""Tests for the ``SD_WS`` logical weather-sensor decoder (FHEM 14_SD_WS.pm)."""

from __future__ import annotations

import pytest

from pysignalduino.clients import DECODERS, DispatchContext, decode
from pysignalduino.clients.sd_ws import PROTOCOL_DECODERS


def _run(dmsg: str, *, longids: bool = False, protocol_id: str = "") -> list:
    pid = protocol_id or dmsg.split("#", 1)[0].lstrip("WP").rstrip("x")
    return decode("SD_WS", dmsg, DispatchContext(protocol_id=pid, longids=longids))


def test_registered_in_decoders() -> None:
    assert "SD_WS" in DECODERS
    assert len(PROTOCOL_DECODERS) == 35


# ---------------------------------------------------------------------------
# Per-protocol happy-path tests (all 35 protocols + variants)
# ---------------------------------------------------------------------------


def test_protocol_27_eurochron() -> None:
    # EFTH-800 channel 2
    res = _run("W27#113C49B04806")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_27_TH_2"
    assert dev.model == "SD_WS_27_TH"
    assert dev.readings["temperature"] == pytest.approx(15.5)
    assert dev.readings["humidity"] == pytest.approx(48.0)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["channel"] == 2

    # EFS-3110A variant nibble 8, channel 4
    res2 = _run("W27#3F94519855C7")
    assert len(res2) == 1
    assert res2[0].device_id == "SD_WS_27_TH_4"
    assert res2[0].readings["temperature"] == pytest.approx(28.1)
    assert res2[0].readings["humidity"] == pytest.approx(55.0)


def test_protocol_33_conrad_tfa() -> None:
    # Temperature-only sensor (hum == 0 -> SD_WS_33_T)
    res_t = _run("W33#0501DD80038")
    assert len(res_t) == 1
    assert res_t[0].device_id == "SD_WS_33_T_1"
    assert res_t[0].model == "SD_WS_33_T"
    assert res_t[0].readings["temperature"] == pytest.approx(24.2)
    assert "humidity" not in res_t[0].readings

    # Temp + Humidity sensor (hum != 0 -> SD_WS_33_TH)
    res_th = _run("W33#14C1C594C0C")
    assert len(res_th) == 1
    assert res_th[0].device_id == "SD_WS_33_TH_1"
    assert res_th[0].model == "SD_WS_33_TH"
    assert res_th[0].readings["temperature"] == pytest.approx(18.8)
    assert res_th[0].readings["humidity"] == pytest.approx(53.0)
    assert res_th[0].readings["battery"] == "ok"


def test_protocol_37_bresser_7009994() -> None:
    res = _run("W37#D9165C307B")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS37_TH_1"
    assert dev.readings["temperature"] == pytest.approx(22.7)
    assert dev.readings["humidity"] == pytest.approx(48.0)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["channel"] == 1


def test_protocol_38_nc3911() -> None:
    res = _run("W38#12A2C5D0C")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_38_T_2"
    assert dev.readings["temperature"] == pytest.approx(20.9)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["beep"] == "off"
    assert dev.readings["channel"] == 2


def test_protocol_44_and_44x_bresser_temeo() -> None:
    res = _run("W44#D12160652EDE9F9B10")
    assert len(res) == 1
    assert res[0].device_id == "BresserTemeo_1"
    assert res[0].readings["battery"] == "ok"
    assert res[0].readings["channel"] == 1
    assert res[0].readings["humidity"] == pytest.approx(68.0)
    assert res[0].readings["temperature"] == pytest.approx(3.2)

    # W44x (humidity > 79)
    res_x = _run("W44x#11420504EEBDFAFB1C")
    assert len(res_x) == 1
    assert res_x[0].device_id == "BresserTemeo_2"
    assert res_x[0].readings["channel"] == 2
    assert res_x[0].readings["humidity"] == pytest.approx(88.0)
    assert res_x[0].readings["temperature"] == pytest.approx(28.2)


def test_protocol_48_tfa_30_3212() -> None:
    res = _run("W48#FF49C0F3FFD9")
    assert len(res) == 1
    assert res[0].device_id == "SD_WS_48_T"
    assert res[0].readings["temperature"] == pytest.approx(24.3)
    assert res[0].readings["model_detail"] == "TFA 30.3212"


def test_protocol_50_xt300_soil_moisture() -> None:
    res = _run("W50#FF550541FF9A")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_50_SM_1"
    assert dev.readings["temperature"] == pytest.approx(25.0)
    assert dev.readings["moisture"] == pytest.approx(5.0)
    assert dev.readings["channel"] == 1


def test_protocol_51_auriol() -> None:
    res = _run("W51#11225FB401")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_51_TH_1"
    assert dev.readings["temperature"] == pytest.approx(17.3)
    assert dev.readings["humidity"] == pytest.approx(40.0)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["transmission"] == "auto"
    assert dev.readings["trend"] == "falling"
    assert dev.readings["channel"] == 1


def test_protocol_53_auriol_ahfl() -> None:
    res = _run("W53#0700DF7A4E0")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_53_TH_1"
    assert dev.readings["temperature"] == pytest.approx(22.3)
    assert dev.readings["humidity"] == pytest.approx(61.0)
    assert dev.readings["battery"] == "ok"


def test_protocol_54_tfa_drop_rain() -> None:
    res = _run("W54#3D9C430618AA01340")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_54_R"
    assert dev.readings["battery"] == "ok"
    assert dev.readings["raw_rain_counter"] == 290
    assert dev.readings["rain"] == pytest.approx(73.66)
    assert dev.readings["send_counter"] == 3


def test_protocol_58_tfa_ft007() -> None:
    # Type 46 (temperature only)
    res_t = _run("W58#468714600AED0")
    assert len(res_t) == 1
    assert res_t[0].device_id == "SD_WS_58_T_2"
    assert res_t[0].readings["temperature"] == pytest.approx(22.2)
    assert "humidity" not in res_t[0].readings

    # Type 45 (temperature + humidity)
    res_th = _run("W58#45C8142445DB0")
    assert len(res_th) == 1
    assert res_th[0].device_id == "SD_WS_58_TH_2"
    assert res_th[0].readings["temperature"] == pytest.approx(18.9)
    assert res_th[0].readings["humidity"] == pytest.approx(69.0)


def test_protocol_64_wh2_shifted() -> None:
    res = _run("W64#FE97615C94381E")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_WH2_0"
    assert dev.readings["temperature"] == pytest.approx(17.4)
    assert dev.readings["humidity"] == pytest.approx(74.0)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["model_detail"] == "WH2A"


def test_protocol_71_pv8644() -> None:
    res = _run("W71#589A829FDFF4")
    assert len(res) == 1
    assert res[0].device_id == "SD_WS71_T_1"
    assert res[0].readings["temperature"] == pytest.approx(24.2)
    assert res[0].readings["channel"] == 1


def test_protocol_84_auriol_ian283582() -> None:
    res = _run("W84#033B1FC328")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_84_TH_2"
    assert dev.readings["humidity"] == pytest.approx(59.0)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["transmission"] == "auto"
    assert dev.readings["channel"] == 2
    assert dev.readings["temperature"] == pytest.approx(-6.1)


def test_protocol_85_tfa_30_3222_and_30_3251() -> None:
    # Message 1: thermo/hygro
    res_th = _run("W85#0C45C60124B0554F8")
    assert len(res_th) == 1
    assert res_th[0].device_id == "SD_WS_85_THW_1"
    assert res_th[0].readings["temperature"] == pytest.approx(8.7)
    assert res_th[0].readings["humidity"] == pytest.approx(85.0)

    # Message 2: wind speed + direction (TFA 30.3251.10)
    res_w = _run("W85#0BFF0F0203B03A980")
    assert len(res_w) == 1
    assert res_w[0].readings["wind_speed"] == pytest.approx(5.9)
    assert res_w[0].readings["wind_direction"] == pytest.approx(58.0)
    assert res_w[0].readings["wind_direction_text"] == "ENE"


def test_protocol_89_tfa_30_3221() -> None:
    res = _run("W89#F012333E01")
    assert len(res) == 1
    assert res[0].device_id == "SD_WS_89_TH_2"
    assert res[0].readings["temperature"] == pytest.approx(6.3)
    assert res[0].readings["humidity"] == pytest.approx(62.0)
    assert res[0].readings["channel"] == 2


def test_protocol_94_atech() -> None:
    res = _run("W94#0D830661B366C")
    assert len(res) == 1
    assert res[0].device_id == "SD_WS_94_T"
    assert res[0].readings["temperature"] == pytest.approx(-14.6)


def test_protocol_106_bbq() -> None:
    res = _run("W106#2632DC")
    assert len(res) == 1
    assert res[0].device_id == "SD_WS_106_T"
    # BBQ temperatures can exceed 70 C
    assert res[0].readings["temperature"] == pytest.approx(22.6)


def test_protocol_107_wh51_soil_moisture() -> None:
    res = _run("W107#5100C6BF107F1FF8BBFFFFFFEE22")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_107_H"
    assert dev.readings["moisture"] == pytest.approx(31.0)
    assert dev.readings["battery_voltage"] == pytest.approx(1.6)
    assert dev.readings["adc"] == 187


def test_protocol_108_bresser_5in1() -> None:
    res = _run("W108#AD8008700810070228443500")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_108"
    assert dev.readings["temperature"] == pytest.approx(20.7)
    assert dev.readings["humidity"] == pytest.approx(28.0)
    assert dev.readings["wind_speed"] == pytest.approx(0.8)
    assert dev.readings["wind_gust"] == pytest.approx(0.8)
    assert dev.readings["wind_direction"] == pytest.approx(157.5)
    assert dev.readings["wind_direction_text"] == "SSE"
    assert dev.readings["rain"] == pytest.approx(354.4)
    assert dev.readings["battery"] == "ok"


def test_protocol_110_ade_ws1907() -> None:
    res = _run("W110#9C1B060001EA05AD4")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_110_TR"
    assert dev.readings["battery"] == "ok"
    assert dev.readings["raw_rain_counter"] == 266
    assert dev.readings["rain"] == pytest.approx(26.6)
    assert dev.readings["temperature"] == pytest.approx(16.3)


def test_protocol_111_ts_ft002_tank() -> None:
    res = _run("W111#5F5B8860F110C400C9")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_111_TL"
    assert dev.readings["distance"] == 111
    assert dev.readings["temperature"] == pytest.approx(16.8)


def test_protocol_113_gfgt_grill() -> None:
    res = _run("W113#2F06E896D14E")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_113_T"
    assert dev.readings["temperature"] == pytest.approx(203.0)
    assert dev.readings["temperature_2"] == pytest.approx(300.0)


def test_protocol_115_bresser_6in1_variants() -> None:
    # Outdoor weather (temp/hum/wind/uv)
    res1 = _run("W115#9104143025BE18FFFFFF2928925A97FFF0000000000000000003")
    assert len(res1) == 1
    assert res1[0].device_id == "SD_WS_115_0"
    assert res1[0].readings["temperature"] == pytest.approx(-7.5)
    assert res1[0].readings["humidity"] == pytest.approx(97.0)
    assert res1[0].readings["wind_direction"] == pytest.approx(292.0)
    assert res1[0].readings["wind_direction_text"] == "WNW"
    assert res1[0].readings["uv"] == pytest.approx(0.0)

    # Outdoor rain message
    res2 = _run("W115#1E6C20B00C1618FF99FF0458FFFFA9FF015B0000")
    assert len(res2) == 1
    assert res2[0].readings["rain"] == pytest.approx(5.6)
    assert res2[0].readings["wind_speed"] == pytest.approx(0.6)

    # Soil moisture probe (type 4 -> moisture reading)
    res_soil = _run("W115#F16E187000E347FFFFFF0000252216FFF004000")
    assert len(res_soil) == 1
    assert res_soil[0].device_id == "SD_WS_115_47"
    assert res_soil[0].readings["temperature"] == pytest.approx(25.2)
    assert res_soil[0].readings["moisture"] == pytest.approx(99.0)


def test_protocol_116_wh57_lightning() -> None:
    res = _run("W116#5780C655051401C4D0")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_116"
    assert dev.readings["identified"] == "lightning"
    assert dev.readings["lightning_distance"] == pytest.approx(20.0)
    assert dev.readings["lightning_count"] == 1
    assert dev.readings["battery_percent"] == 100


def test_protocol_117_bresser_7in1_and_air_quality() -> None:
    # 7-in-1 outdoor sensor (brightness normalised to lux)
    res = _run("W117#56820C5F2760B2000000000084001270870066760000000000AAAAAA")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_117"
    assert dev.readings["temperature"] == pytest.approx(12.7)
    assert dev.readings["humidity"] == pytest.approx(87.0)
    assert dev.readings["rain"] == pytest.approx(8.4)
    assert dev.readings["wind_direction"] == pytest.approx(276.0)
    assert dev.readings["wind_direction_text"] == "W"
    assert dev.readings["brightness"] == pytest.approx(6676.0)
    assert dev.readings["uv"] == pytest.approx(0.0)
    assert dev.readings["battery"] == "ok"

    # Air quality PM2.5 / PM10 sensor
    res_aq = _run("W117#065CCAC2176023178058806290636099999999999939600000AA")
    assert len(res_aq) == 1
    assert res_aq[0].device_id == "SD_WS_117_1"
    assert res_aq[0].readings["pm_2_5"] == 629
    assert res_aq[0].readings["pm_10"] == 636
    assert res_aq[0].readings["battery_voltage"] == pytest.approx(3.96)


def test_protocol_120_tfa_35_1077() -> None:
    res = _run("W120#FEAB049EA804080C53AC")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_120"
    assert dev.readings["temperature"] == pytest.approx(19.1)
    assert dev.readings["humidity"] == pytest.approx(84.0)
    assert dev.readings["wind_speed"] == pytest.approx(0.7)
    assert dev.readings["wind_gust"] == pytest.approx(1.3)
    assert dev.readings["rain"] == pytest.approx(473.1)
    assert dev.readings["battery"] == "ok"


def test_protocol_122_tm40_4probe() -> None:
    res = _run("W122#926301360136014001680000B88")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_122_T"
    assert dev.readings["temperature"] == pytest.approx(36.0)
    assert dev.readings["temperature_2"] == pytest.approx(32.0)
    assert dev.readings["temperature_3"] == pytest.approx(31.0)
    assert dev.readings["temperature_4"] == pytest.approx(31.0)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["transmitter"] == "on"


def test_protocol_123_inkbird() -> None:
    res = _run("W123#D3910F800301005A0655FA001405140535F6")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_123_T"
    assert dev.readings["temperature"] == pytest.approx(25.0)
    assert dev.readings["battery_percent"] == 90
    assert "temperature_2" not in dev.readings
    assert "humidity" not in dev.readings


def test_protocol_125_wh31_and_dcf() -> None:
    res = _run("W125#300282623704516C000200")
    assert len(res) == 1
    assert res[0].device_id == "SD_WS_125_TH_1"
    assert res[0].readings["temperature"] == pytest.approx(21.0)
    assert res[0].readings["humidity"] == pytest.approx(55.0)
    assert res[0].readings["battery"] == "ok"
    assert res[0].readings["channel"] == 1

    # DCF time message uses SD_WS_125_DCF even with longids=True
    res_dcf = _run("W125#52971025010910492909B3", longids=True)
    assert len(res_dcf) == 1
    assert res_dcf[0].device_id == "SD_WS_125_DCF"
    assert res_dcf[0].readings["dcf"] == "2025-01-09 10:49:29"


def test_protocol_126_wh40_rain() -> None:
    res = _run("W126#40013E3C90005AB55AA0A0800408")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_126_R"
    assert dev.readings["rain"] == pytest.approx(9.0)
    assert dev.readings["raw_rain_counter"] == 90
    assert dev.readings["battery"] == "ok"
    assert dev.readings["battery_voltage"] == pytest.approx(1.6)


def test_protocol_129_sainlogic() -> None:
    res = _run("W129#FFD4CBD80D11A73C06841B5AC1A14864")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_129"
    assert dev.readings["temperature"] == pytest.approx(18.4)
    assert dev.readings["humidity"] == pytest.approx(90.0)
    assert dev.readings["wind_speed"] == pytest.approx(1.3)
    assert dev.readings["wind_gust"] == pytest.approx(1.7)
    assert dev.readings["wind_direction"] == pytest.approx(167.0)
    assert dev.readings["wind_direction_text"] == "SSE"
    assert dev.readings["rain"] == pytest.approx(1536.6)
    assert dev.readings["brightness"] == pytest.approx(115105.0)
    assert dev.readings["uv"] == pytest.approx(7.2)
    assert dev.readings["battery"] == "low"


def test_protocol_131_bresser_lightning() -> None:
    res = _run("W131#009C82CC148832080000")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_131"
    assert dev.readings["lightning_count"] == 148
    assert dev.readings["lightning_distance"] == pytest.approx(8.0)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["battery_changed"] == 1


def test_protocol_135_tfa_30_3255() -> None:
    res = _run("W135#8D92E55C0")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_135_T_1"
    assert dev.readings["temperature"] == pytest.approx(24.1)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["channel"] == 1


def test_protocol_136_emos_e06016() -> None:
    res = _run("W136#83B59A1BC54A00CD3A0080D200")
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "SD_WS_136_THW_1"
    assert dev.readings["temperature"] == pytest.approx(20.5)
    assert dev.readings["humidity"] == pytest.approx(58.0)
    assert dev.readings["wind_speed"] == pytest.approx(0.0)
    assert dev.readings["wind_direction"] == pytest.approx(180.0)
    assert dev.readings["wind_direction_text"] == "S"
    assert dev.readings["battery"] == "ok"
    assert dev.readings["dcf_status"] == "ok"
    assert dev.readings["repeat_count"] == 0


# ---------------------------------------------------------------------------
# longids naming
# ---------------------------------------------------------------------------


def test_longids_naming() -> None:
    # With channel
    res_ch = _run("W27#113C49B04806", longids=True)
    assert res_ch[0].device_id == "SD_WS_27_TH_13C_2"

    # Without channel
    res_no_ch = _run("W54#3D9C430618AA01340", longids=True)
    assert res_no_ch[0].device_id == "SD_WS_54_R_D9C43"


# ---------------------------------------------------------------------------
# Checksum / CRC rejection & robustness
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "bad_dmsg",
    [
        "W27#21D4435075DF",  # bad CRC8
        "W33#0501DD8003F",  # bad LFSR CRC
        "W37#D9165C307C",  # bad byte sum
        "W38#12A2C5D1C",  # bad nibble sum
        "W44#D12160653EDE9F9B10",  # bad inverted humidity check
        "W48#FF49C0F3FFD8",  # bad CRC-8/NRSC-5
        "W50#FF550541FF9B",  # bad byte sum
        "W53#0700DF7A4F0",  # bad 6-bit nibble sum
        "W54#3896E1066AAA0077",  # bad LFSR_digest8_reflect
        "W58#45C8142445DC0",  # bad LFSR checksum
        "W64#FE9041CC812C44",  # bad WH2 CRC8/checksum
        "W85#0C45C60124B0554E8",  # bad CRC8
        "W107#510D48E6107F1B00AA00000010F1",  # bad sum
        "W107#510D48E6107F1B00AA00000011F0",  # bad CRC8
        "W110#9C1B060001EA05AE4",  # bad byte sum
        "W111#5F5B8860F110C400C8",  # bad XOR
        "W116#5740C655053F0A7273",  # bad sum
        "W116#5740C655053F0A7372",  # bad CRC8
        "W120#FEAB049EA804080C53AD",  # bad CRC8
        "W123#D3910F800301005A0655FA001405140535F7",  # bad CRC16
        "W125#300282623704526C000200",  # bad sum
        "W126#40013E3C900000105CA02A",  # bad sum
        "W129#FFD4CBD80D11A73C06841B5AC1A14865",  # bad CRC8
        "W135#8D92E55D0",  # bad nibble sum
        "W136#83B59A1BC54A00CD3A0080D300",  # bad sum
    ],
)
def test_bad_checksum_rejected(bad_dmsg: str) -> None:
    assert _run(bad_dmsg) == []


@pytest.mark.parametrize(
    "malformed",
    [
        "",
        "W27",
        "X27#113C49B04806",
        "W999#AABBCC",
        "W27#ZZZZZZ",
        "W27#11",
        "W44#1234",
        "W64#000000000000",
        "W115#1234",
        "W123#1234",
    ],
)
def test_malformed_inputs_never_raise(malformed: str) -> None:
    assert decode("SD_WS", malformed, DispatchContext(protocol_id="27")) == []
