"""Tests for pysignalduino.clients.sd_ws07 (FHEM 14_SD_WS07)."""

import pytest

from pysignalduino.clients import sd_ws07
from pysignalduino.clients.base import DECODERS, DispatchContext


def _ctx(longids: bool = False, protocol_id: str = "7") -> DispatchContext:
    return DispatchContext(protocol_id=protocol_id, longids=longids)


def test_registered() -> None:
    assert DECODERS["SD_WS07"] is sd_ws07.decode


@pytest.mark.parametrize(
    "dmsg,expected_id,expected_model,expected_readings",
    [
        # Real vectors from RFFHEM t/FHEM/14_SD_WS07/testData.json
        (
            "P7#B1811AA2C",
            "SD_WS07_TH_1",
            "SD_WS07_TH",
            {
                "temperature": 28.2,
                "humidity": 44,
                "battery": "ok",
                "channel": 1,
                "transmission": "auto",
            },
        ),
        (
            "P7#B180F4A38",
            "SD_WS07_TH_1",
            "SD_WS07_TH",
            {
                "temperature": 24.4,
                "humidity": 56,
                "battery": "ok",
                "channel": 1,
                "transmission": "auto",
            },
        ),
        (
            "P7#B1C0FAA49",
            "SD_WS07_TH_1",
            "SD_WS07_TH",
            {
                "temperature": 25.0,
                "humidity": 73,
                "battery": "ok",
                "channel": 1,
                "transmission": "manual",
            },
        ),
        (
            "P7#6300C6F0B",
            "SD_WS07_TH_1",
            "SD_WS07_TH",
            {
                "temperature": 19.8,
                "humidity": 11,
                "battery": "low",
                "channel": 1,
            },
        ),
        (
            "P7#8210A1F24",
            "SD_WS07_TH_2",
            "SD_WS07_TH",
            {
                "temperature": 16.1,
                "humidity": 36,
                "battery": "low",
                "channel": 2,
            },
        ),
        (
            "P7#6190D8F3D",
            "SD_WS07_TH_2",
            "SD_WS07_TH",
            {
                "temperature": 21.6,
                "humidity": 61,
                "battery": "ok",
                "channel": 2,
            },
        ),
        (
            "P7#4180E2F3B",
            "SD_WS07_TH_1",
            "SD_WS07_TH",
            {
                "temperature": 22.6,
                "humidity": 59,
                "battery": "ok",
                "channel": 1,
            },
        ),
        (
            "P7#4DA0F5F0A",
            "SD_WS07_TH_3",
            "SD_WS07_TH",
            {
                "temperature": 24.5,
                "humidity": 10,
                "battery": "ok",
                "channel": 3,
            },
        ),
        # Temperature-only sensor (humidity == 0) from 14_SD_WS07.pm comments
        (
            "P7#EB80B8F00",
            "SD_WS07_T_1",
            "SD_WS07_T",
            {
                "temperature": 18.4,
                "battery": "ok",
                "channel": 1,
            },
        ),
        # 10-nibble message (40-bit with trailing padding)
        (
            "P7#36A102F380",
            "SD_WS07_TH_3",
            "SD_WS07_TH",
            {
                "temperature": 25.8,
                "humidity": 56,
                "battery": "ok",
                "channel": 3,
            },
        ),
    ],
)
def test_real_vectors(
    dmsg: str, expected_id: str, expected_model: str, expected_readings: dict
) -> None:
    res = sd_ws07.decode(dmsg, _ctx())
    assert len(res) == 1
    dev = res[0]
    assert dev.module == "SD_WS07"
    assert dev.device_id == expected_id
    assert dev.model == expected_model
    assert dev.readings == expected_readings
    assert dev.dmsg == dmsg


def test_negative_temperature() -> None:
    # temp_raw = 0xF9C = 3996 -> 3996 - 4096 = -100 -> -10.0 degC
    res = sd_ws07.decode("P7#418F9CF32", _ctx())
    assert len(res) == 1
    assert res[0].readings["temperature"] == -10.0
    assert res[0].readings["humidity"] == 50

    # Lower bound: 0xF00 = 3840 -> -25.6 degC
    res_min = sd_ws07.decode("P7#418F00F00", _ctx())
    assert len(res_min) == 1
    assert res_min[0].model == "SD_WS07_T"
    assert res_min[0].readings["temperature"] == -25.6


def test_longids() -> None:
    res_th = sd_ws07.decode("P7#6380EAF0A", _ctx(longids=True))
    assert len(res_th) == 1
    assert res_th[0].device_id == "SD_WS07_TH_631"

    res_t = sd_ws07.decode("P7#EB80B8F00", _ctx(longids=True))
    assert len(res_t) == 1
    assert res_t[0].device_id == "SD_WS07_T_EB1"


@pytest.mark.parametrize(
    "bad_dmsg",
    [
        "",
        "P8#4180E2F3B",  # wrong protocol prefix
        "P7#4180E2",  # too short
        "P7#4180E253B",  # const nibble is 5 (not F or A)
        "P7#4180E2F65",  # humidity 0x65 = 101 > 100
        "P7#4182BDf32",  # temp_raw 0x2BD = 701 (in invalid range 701..3839)
        "P7#418EFFF32",  # temp_raw 0xEFF = 3839 (in invalid range)
        "P7#ZZZZZZZZZ",  # non-hex
    ],
)
def test_invalid_messages_return_empty(bad_dmsg: str) -> None:
    assert sd_ws07.decode(bad_dmsg, _ctx()) == []
