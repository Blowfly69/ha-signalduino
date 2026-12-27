"""Tests for pysignalduino.clients.hideki (FHEM 14_Hideki)."""

import pytest

from pysignalduino.clients import hideki
from pysignalduino.clients.base import DECODERS, DispatchContext


def _ctx(longids: bool = False) -> DispatchContext:
    return DispatchContext(protocol_id="12", longids=longids)


def _encrypt_byte(plain: int) -> int:
    """Inverse of ``b ^ ((b << 1) & 0xFF)``."""
    b = 0
    for bit in range(8):
        prev = (b >> (bit - 1)) & 1 if bit > 0 else 0
        cur = ((plain >> bit) & 1) ^ prev
        b |= cur << bit
    return b


def _build_hideki_dmsg(plain_payload: list[int]) -> str:
    """Build a valid encrypted Hideki P12#75... dmsg from decrypted payload bytes.

    ``plain_payload`` starts at byte 1 (after 0x75) and must NOT include cs1 or cs2.
    Byte 2 (index 1 in ``plain_payload``) has its count field automatically set.
    """
    # count = len(plain_payload) (bytes 1..count are payload, byte count+1 is cs1, byte count+2 is cs2)
    count = len(plain_payload)
    payload = list(plain_payload)
    payload[1] = (payload[1] & 0xC1) | ((count & 0x1F) << 1)

    enc = [_encrypt_byte(b) for b in payload]
    # cs1 is XOR of encrypted bytes 1..count+1 == 0, so byte count+1 = XOR(enc)
    cs1_byte = 0
    for b in enc:
        cs1_byte ^= b
    enc.append(cs1_byte)

    # cs2 is computed over encrypted bytes 1..count+1
    cs2 = 0
    for b in enc:
        cs2 = hideki.second_check(b ^ cs2)
    enc.append(cs2)

    raw_bytes = [0x75] + enc
    return "P12#" + "".join(f"{b:02X}" for b in raw_bytes)


def test_registered() -> None:
    assert DECODERS["Hideki"] is hideki.decode


@pytest.mark.parametrize(
    "dmsg,expected_id,expected_model,expected_subset",
    [
        # Real vectors from RFFHEM t/FHEM/14_Hideki/testData.json
        (
            "P12#75EC4675F0406F6D",
            "Hideki_31_1",
            "Hideki_31",
            {"temperature": 1.0, "channel": 1},
        ),
        (
            "P12#75E806350F40942103",
            "Hideki_31_1",
            "Hideki_31",
            {"temperature": 1.1, "channel": 1},
        ),
        (
            "P12#75E80675F8402311",
            "Hideki_31_1",
            "Hideki_31",
            {"temperature": 0.8, "channel": 1},
        ),
        (
            "P12#75EFBA4A72BECC504F1801",
            "Hideki_30_1",
            "Hideki_30",
            {
                "temperature": 29.6,
                "humidity": 54,
                "battery": "ok",
                "channel": 1,
                "package_number": 3,
                "comfort_level": "Hum. OK. Temp. uncomfortable (>24.9 or <20)",
            },
        ),
        (
            "P12#7536BA8A82BFC151AB6401",
            "Hideki_30_2",
            "Hideki_30",
            {
                "temperature": 18.6,
                "humidity": 43,
                "battery": "ok",
                "channel": 2,
            },
        ),
        (
            "P12#75EABA4A17BE07A91D5801",
            "Hideki_30_1",
            "Hideki_30",
            {
                "temperature": 23.9,
                "humidity": 9,
                "battery": "ok",
                "channel": 1,
                "package_number": 3,
                "comfort_level": "Dry. Less than 40% RH",
            },
        ),
        (
            "P12#7585B2C471BF71BFFDF0029C605C03",
            "Hideki_12_4",
            "Hideki_12",
            {
                "temperature": 19.3,
                "wind_chill": 19.3,
                "wind_speed": 7.0,
                "wind_gust": 61.0,
                "wind_direction": 90.0,
                "wind_direction_index": 4,
                "wind_direction_text": "E",
                "battery": "ok",
                "channel": 4,
                "package_number": 1,
            },
        ),
        (
            "P12#7585B244FDBEFDBEF000FE403D6C01",
            "Hideki_12_4",
            "Hideki_12",
            {
                "temperature": 20.7,
                "wind_chill": 20.7,
                "wind_speed": 10.0,
                "wind_gust": 20.0,
                "wind_direction": 180.0,
                "wind_direction_index": 8,
                "wind_direction_text": "S",
                "battery": "ok",
                "channel": 4,
                "package_number": 3,
            },
        ),
    ],
)
def test_real_vectors(
    dmsg: str, expected_id: str, expected_model: str, expected_subset: dict
) -> None:
    res = hideki.decode(dmsg, _ctx())
    assert len(res) == 1
    dev = res[0]
    assert dev.module == "Hideki"
    assert dev.device_id == expected_id
    assert dev.model == expected_model
    for key, val in expected_subset.items():
        assert dev.readings[key] == val


def test_rain_sensor() -> None:
    # Sensor type 14 (0x0E), channel 2 (2 << 5 = 0x40), bat ok (0xC0), pkg 1 (0x40 | 0x0E)
    # data[4] = 10, data[5] = 1 -> (10 + 255) * 0.7 = 185.5
    dmsg = _build_hideki_dmsg([0x4A, 0xC0, 0x4E, 0x0A, 0x01])
    res = hideki.decode(dmsg, _ctx())
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "Hideki_14_2"
    assert dev.model == "Hideki_14"
    assert dev.readings["rain"] == pytest.approx(185.5)
    assert dev.readings["battery"] == "ok"
    assert dev.readings["channel"] == 2
    assert dev.readings["package_number"] == 1


def test_uv_sensor_and_negative_temp_low_bat_ch5() -> None:
    # Sensor type 13 (0x0D), raw ch 6 (>= 5 -> ch 5: 6 << 5 = 0xC0), bat low (0x40),
    # temp = -12.3 (BCD 1, 2, 3 -> data[4]=0x23, data[5]=0x01 without 0x80 sign bit)
    dmsg = _build_hideki_dmsg([0xC5, 0x40, 0x8D, 0x23, 0x01])
    res = hideki.decode(dmsg, _ctx())
    assert len(res) == 1
    dev = res[0]
    assert dev.device_id == "Hideki_13_5"
    assert dev.model == "Hideki_13"
    assert dev.readings["temperature"] == -12.3
    assert dev.readings["battery"] == "low"
    assert dev.readings["channel"] == 5
    assert dev.readings["package_number"] == 2


def test_longids() -> None:
    # BRESSER 70-09993: decrypted byte 1 is 0xEF ^ (0xEF<<1 & 0xFF) = 0xEF ^ 0xDE = 0x31
    res = hideki.decode("P12#75EFBA4A72BECC504F1801", _ctx(longids=True))
    assert len(res) == 1
    assert res[0].device_id == "Hideki_30_31.1"


@pytest.mark.parametrize(
    "bad_dmsg",
    [
        "",
        "P12#75A3",  # too short (from testData.json)
        "P11#75EFBA4A72BECC504F1801",  # wrong prefix
        "P12#74EFBA4A72BECC504F1801",  # does not start with 0x75
        "P12#75EFBA4A72BECC504F1901",  # corrupted cs2
        "P12#75FFBA4A72BECC504F1801",  # corrupted data -> cs1/cs2 fail
        "P12#75ZZZZZZZZZZZZZZ",  # non-hex
    ],
)
def test_invalid_messages_return_empty(bad_dmsg: str) -> None:
    assert hideki.decode(bad_dmsg, _ctx()) == []


def test_unknown_sensor_type_returns_empty() -> None:
    # Sensor type 0x05 is not in supported sensor types
    dmsg = _build_hideki_dmsg([0x21, 0xC0, 0x05, 0x10, 0x80])
    assert hideki.decode(dmsg, _ctx()) == []
