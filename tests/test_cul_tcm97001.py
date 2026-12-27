"""Tests for pysignalduino.clients.cul_tcm97001 (FHEM 14_CUL_TCM97001)."""

import pytest

from pysignalduino.clients import cul_tcm97001
from pysignalduino.clients.base import DECODERS, DispatchContext


def _ctx(protocol_id: str = "0") -> DispatchContext:
    return DispatchContext(protocol_id=protocol_id)


def _rev4(n: int) -> int:
    return int(f"{n:04b}"[::-1], 2)


def test_registered() -> None:
    assert DECODERS["CUL_TCM97001"] is cul_tcm97001.decode


# ---------------------------------------------------------------------------
# Length 8: ABS700, TCM97...
# ---------------------------------------------------------------------------

def test_abs700_positive_and_negative() -> None:
    # id=0x12 (18), temp=+21.5 -> a[2..3]=0x15 (21), a[4]=0x0 (bat ok, normal), a[5]=5
    res = cul_tcm97001.decode("s12150500", _ctx())
    assert len(res) == 1
    assert res[0].model == "ABS700"
    assert res[0].device_id == "CUL_TCM97001_18"
    assert res[0].readings == {"temperature": 21.5, "battery": "ok", "transmission": "normal"}

    # Negative: a[2]&8 set -> 0x80 | 10 = 0x8A (-10.3), a[4]=0xC (bat low, forced)
    res_neg = cul_tcm97001.decode("s128AC300", _ctx())
    assert len(res_neg) == 1
    assert res_neg[0].model == "ABS700"
    assert res_neg[0].readings == {"temperature": -10.3, "battery": "low", "transmission": "forced"}


def test_tcm97_positive_and_negative() -> None:
    # Construct length 8 where ABS700 temp > 60 (e.g. a[2..3]=0x7F -> 127) so it falls through to TCM97...
    # TCM97: temp_raw = (hex(a[3..5]) >> 2). Pick 218 -> 218 << 2 = 872 = 0x368 -> a[3..5]="368", a[2]=0x4 (bat low)
    # Wait: ABS700 reads a[2..3] = 0x43 = 67 > 60! So ABS700 rejects and TCM97... matches!
    res = cul_tcm97001.decode("s8F436800", _ctx())
    assert len(res) == 1
    assert res[0].model == "TCM97..."
    assert res[0].device_id == "CUL_TCM97001_143"
    assert res[0].readings["temperature"] == 21.8
    assert res[0].readings["battery"] == "low"
    assert res[0].readings["transmission"] == "normal"

    # Negative TCM97: negative = a[2]&3 == 3, temp = -5.0 -> raw 10-bit = (~49 & 0x3FF) = 0x3CE -> <<2 = 0xF38 (forced bit0=1 -> 0xF39)
    # a[2..3] = 0x7F -> ABS700 temp = 127.9 > 60 (rejected). a[2] = 0x7 -> bit2=1 (low), bits0..1=3 (neg).
    # Let's use a[2]=0x3 (bat ok, neg), a[3..5]=0xF39 -> ABS700 a[2..3]=0x3F=63 > 60!
    res_neg = cul_tcm97001.decode("s103F3900", _ctx())
    assert len(res_neg) == 1
    assert res_neg[0].model == "TCM97..."
    assert res_neg[0].readings["temperature"] == -5.0
    assert res_neg[0].readings["battery"] == "ok"
    assert res_neg[0].readings["transmission"] == "forced"


# ---------------------------------------------------------------------------
# Length 10: Mebus, AURIOL, Auriol_Z31743B
# ---------------------------------------------------------------------------

def test_mebus() -> None:
    # From 14_CUL_TCM97001.pm comment: 8250ED70 -> 10 chars with postamble: 8250ED7000
    # Wait: check CRC: (2+5+0+14+13+7 - 1) & 15 = 40 & 15 = 8 == a[0]!
    # Temp: 0x0ED = 237 -> 23.7 degC; a[6]=7 (0b0111) -> ch=1, bat=ok, mode=forced
    res = cul_tcm97001.decode("s8250ED7000", _ctx())
    assert len(res) == 1
    assert res[0].model == "Mebus"
    assert res[0].device_id == "CUL_TCM97001_37"  # hex("25") = 37
    assert res[0].readings == {
        "temperature": 23.7,
        "battery": "ok",
        "transmission": "forced",
        "channel": 1,
    }


def test_auriol_len10() -> None:
    # Non-Mebus CRC, 10 chars: id=0x55 (85), a[2]=0x8 (bat ok, normal), temp=0x10B (267 -> 26.7), a[6]=0xC, a[7]=0x2 (rising)
    # Check Mebus CRC: (5+8+1+0+11+12 - 1) & 15 = 36 & 15 = 4 != 5 -> not Mebus!
    res = cul_tcm97001.decode("s55810BC200", _ctx())
    assert len(res) == 1
    assert res[0].model == "AURIOL"
    assert res[0].device_id == "CUL_TCM97001_85"
    assert res[0].readings == {
        "temperature": 26.7,
        "battery": "ok",
        "transmission": "normal",
        "trend": "rising",
    }


def test_auriol_z31743b_parity() -> None:
    # Construct valid Auriol_Z31743B: a[2]=8 (bits 0..2 == 0), temp=20.0 (0x0C8), 31-bit XOR parity in bit 31
    # msg31 = 55 8 0C8 C 0 -> bits of 5580C8C0:
    # 5(2) + 5(2) + 8(1) + 0(0) + C(2) + 8(1) + C(2) = 10 ones -> parity bit 31 = 0 -> a[7]=0x0
    res = cul_tcm97001.decode_with_model("s5580C8C000", _ctx(), model_hint="Auriol_Z31743B")
    assert len(res) == 1
    assert res[0].model == "Auriol_Z31743B"
    assert res[0].readings["temperature"] == 20.0
    assert res[0].readings["battery"] == "ok"

    # Bad parity (flip bit 31 -> a[7]=0x1) falls back to Unknown
    bad = cul_tcm97001.decode_with_model("s5580C8C100", _ctx(), model_hint="Auriol_Z31743B")
    assert bad[0].model == "Unknown"


# ---------------------------------------------------------------------------
# Length 12: W174, W044, W132, GT_WT_02, Type1, Prologue, NC_WS, Rubicson,
#            PFR_130, KW9010, KW9015, Auriol_IAN, Mebus7312, AURIOL, TCM218943
# ---------------------------------------------------------------------------

def test_w174_rain() -> None:
    # rev[2] = 6 (0b0110 -> >>1==3, bat ok), rev[3] = 3 -> nib[2]=6, nib[3]=0xC
    # rain_ticks = 10 -> rev[4]=10, rev[5]=0, rev[6]=0, rev[7]=0
    rev = [1, 2, 6, 3, 10, 0, 0, 0]
    rev8 = (7 + sum(rev)) & 0xF
    nib = [_rev4(x) for x in rev + [rev8]] + [0, 0, 0]
    dmsg = "s" + "".join(f"{n:X}" for n in nib)
    res = cul_tcm97001.decode(dmsg, _ctx())
    assert len(res) == 1
    assert res[0].model == "W174"
    assert res[0].readings == {"rain": 2.5, "battery": "ok"}


def test_w044_temp_hum_and_w132_wind() -> None:
    # W044: msgt != "11" (nib[2]=0x0 -> bit8=0 bat ok, msgt="00", mode=0 normal)
    # temp = 21.5 = 215 = 0x0D7 -> rev[3]=7, rev[4]=0xD, rev[5]=0
    # hum = 54 -> rev[7]=5, rev[6]=4
    rev = [2, 4, 0, 7, 0xD, 0, 4, 5]
    rev8 = (15 - sum(rev)) & 0xF
    nib = [_rev4(x) for x in rev + [rev8]] + [0, 0, 0]
    dmsg = "s" + "".join(f"{n:X}" for n in nib)
    res = cul_tcm97001.decode(dmsg, _ctx())
    assert len(res) == 1
    assert res[0].model == "W044"
    assert res[0].readings["temperature"] == 21.5
    assert res[0].readings["humidity"] == 54
    assert res[0].readings["battery"] == "ok"

    # W132 Windspeed: msgt == "11" -> nib[2]=0x6 (0110 -> bat ok, msgt="11"), nib[3]=8, nib[4]=0, nib[5]=0
    # windSpeed = (rev[6] + rev[7]*16) * 0.2 -> rev[6]=5, rev[7]=1 -> 21 * 0.2 = 4.2 m/s
    nib_ws = [0x1, 0x2, 0x6, 0x8, 0x0, 0x0, _rev4(5), _rev4(1)]
    rev_ws = [_rev4(x) for x in nib_ws]
    nib_ws.append(_rev4((15 - sum(rev_ws)) & 0xF))
    dmsg_ws = "s" + "".join(f"{n:X}" for n in nib_ws) + "000"
    res_ws = cul_tcm97001.decode(dmsg_ws, _ctx())
    assert len(res_ws) == 1
    assert res_ws[0].model == "W132"
    assert res_ws[0].readings["wind_speed"] == 4.2

    # W132 Windgust & direction: nib[3]=0xE, rev[4]=0xD (13), rev[5]=0x2 (2) -> dir = 0 + 26 + 64 = 90 deg (E)
    # gust = (rev[6]=10, rev[7]=2) -> 42 * 0.2 = 8.4 m/s
    nib_wg = [0x1, 0x2, 0x6, 0xE, _rev4(13), _rev4(2), _rev4(10), _rev4(2)]
    rev_wg = [_rev4(x) for x in nib_wg]
    nib_wg.append(_rev4((15 - sum(rev_wg)) & 0xF))
    dmsg_wg = "s" + "".join(f"{n:X}" for n in nib_wg) + "000"
    res_wg = cul_tcm97001.decode(dmsg_wg, _ctx())
    assert len(res_wg) == 1
    assert res_wg[0].model == "W132"
    assert res_wg[0].readings["wind_gust"] == 8.4
    assert res_wg[0].readings["wind_direction"] == 90.0
    assert res_wg[0].readings["wind_direction_text"] == "E"


def test_gt_wt_02() -> None:
    # Build valid GT_WT_02: id=0x3A, a[2]=0x1 (bat ok, normal, ch 2), temp=22.5 (0x0E1), hum=55 (<<1 = 110 = 0x6E)
    nib = [0x3, 0xA, 0x1, 0x0, 0xE, 0x1, 0x6, 0xE]
    crc = (sum(nib[:7]) + (nib[7] & 0xE)) % 64
    # ref = ((nib[7]<<8 | nib[8]<<4 | nib[9]) & 0x1F8) >> 3 == crc
    val12 = ((nib[7] & 0xE) << 8) | (crc << 3)
    nib[7] = (val12 >> 8) & 0xF
    nib.append((val12 >> 4) & 0xF)
    nib.append(val12 & 0xF)
    dmsg = "s" + "".join(f"{n:X}" for n in nib) + "00"
    res = cul_tcm97001.decode(dmsg, _ctx())
    assert len(res) == 1
    assert res[0].model == "GT_WT_02"
    assert res[0].readings == {
        "temperature": 22.5,
        "humidity": 55,
        "battery": "ok",
        "channel": 2,
        "transmission": "normal",
    }


def test_prologue() -> None:
    # From 14_CUL_TCM97001.pm comment: 91080F614C -> 12 chars: s91080F614C00
    # a[0]=9, a[1..2]=10 (16), a[3]=8 (bat low, ch 1), a[4..6]=0F6 (246 -> 24.6), a[7..8]=14 (20%)
    res = cul_tcm97001.decode("s91080F614C00", _ctx())
    assert len(res) == 1
    assert res[0].model == "Prologue"
    assert res[0].device_id == "CUL_TCM97001_9_16"
    assert res[0].readings == {
        "temperature": 24.6,
        "humidity": 20,
        "battery": "low",
        "channel": 1,
        "transmission": "normal",
    }


def test_nc_ws() -> None:
    # From 14_CUL_TCM97001.pm comment: 0101 0010 1001 0000 0010 0011 0000 1101 1101 -> 5290230DD000
    # Wait: 0x230 = 560 -> 56.0 degC, hum = 0xDD & 0x7F = 93%
    res = cul_tcm97001.decode("s5290230DD000", _ctx())
    assert len(res) == 1
    assert res[0].model == "NC_WS"
    assert res[0].device_id == "CUL_TCM97001_5_41"  # hex("29") = 41
    assert res[0].readings == {
        "temperature": 56.0,
        "humidity": 93,
        "battery": "low",
        "channel": 1,
        "transmission": "normal",
    }


def test_rubicson() -> None:
    # Rubicson: a[2] == 0x8, temp = 0x06B = 107 -> 10.7 degC (avoiding GT_WT_02 CRC collision)
    res = cul_tcm97001.decode("sF4806B8E2400", _ctx())
    assert len(res) == 1
    assert res[0].model == "Rubicson"
    assert res[0].device_id == "CUL_TCM97001_244"
    assert res[0].readings == {"temperature": 10.7}


def test_pfr_130() -> None:
    # id=0x22, a[2]=0x2 (bat ok, normal, bit0=0 -> isRain), temp=18.5 (0x0B9), rain_ticks=0x219=537
    # Wait: a[2] & 1 == 0, a[6]=1, a[7]=9 -> rainticks = 0x219 = 537 -> 537/25*0.5 = 10.74
    nib = [0x2, 0x2, 0x2, 0x0, 0xB, 0x9, 0x1, 0x9]
    crc = 0
    for n in nib:
        crc ^= n
    nib.append(crc)
    dmsg = "s" + "".join(f"{n:X}" for n in nib) + "000"
    res = cul_tcm97001.decode(dmsg, _ctx())
    assert len(res) == 1
    assert res[0].model == "PFR_130"
    assert res[0].readings["temperature"] == 18.5
    assert res[0].readings["rain_ticks"] == 0x219
    assert res[0].readings["rain"] == pytest.approx(10.74)
    assert res[0].readings["battery"] == "ok"


def test_kw9010_and_kw9015() -> None:
    # Real vector from 14_CUL_TCM97001.pm comment: 5922B07BC0 -> T=21.2, H=66
    res = cul_tcm97001.decode("s5922B07BC000", _ctx())
    assert len(res) == 1
    assert res[0].model == "KW9010"
    assert res[0].readings["temperature"] == 21.2
    assert res[0].readings["humidity"] == 66
    assert res[0].readings["channel"] == 2
    assert res[0].readings["battery"] == "ok"

    # KW9015: channel == 0 (nib[1] & 0xC == 0), rain = rain_hum * 0.45
    # Choose nib[0]=0x2 (avoid Prologue/NC_WS), nib[1]=0x1 (ch 0), nib[2]=0x1 (bat ok, forced, consistent),
    # temp=15.0 (150=0x096 -> rev[3]=6, rev[4]=9, rev[5]=0), rain_hum=10 (0x0A -> rev[6]=0xA, rev[7]=0)
    nib = [0x2, 0x1, 0x1, _rev4(6), _rev4(9), _rev4(0), _rev4(0xA), _rev4(0)]
    rev = [_rev4(x) for x in nib]
    nib.append(_rev4(sum(rev) & 0xF))
    dmsg = "s" + "".join(f"{n:X}" for n in nib) + "000"
    res_rain = cul_tcm97001.decode(dmsg, _ctx())
    assert len(res_rain) == 1
    assert res_rain[0].model == "KW9015"
    assert res_rain[0].readings["temperature"] == 15.0
    assert res_rain[0].readings["rain"] == pytest.approx(4.5)
    assert "channel" not in res_rain[0].readings


def test_auriol_ian() -> None:
    # Real vector from 14_CUL_TCM97001.pm comment: BF9A61B491
    # (0x61B - 1220) * 5 / 90.0 = 19.0555... -> round(..., 1) == 19.1
    res = cul_tcm97001.decode("sBF9A61B49100", _ctx())
    assert len(res) == 1
    assert res[0].model == "Auriol_IAN"
    assert res[0].readings["temperature"] == 19.1
    assert res[0].readings["humidity"] == 49
    assert res[0].readings["channel"] == 1
    assert res[0].readings["battery"] == "ok"
    assert res[0].readings["transmission"] == "forced"


def test_mebus7312() -> None:
    # nib[6]=0xF, temp=23.4 (0x0EA), hum=55 (0x37), a[2]=0x9 (bat ok, ch 2), a[9]=0x0 (not Auriol_IAN)
    res = cul_tcm97001.decode("s4A90EAF37000", _ctx())
    assert len(res) == 1
    assert res[0].model == "Mebus7312"
    assert res[0].readings == {
        "temperature": 23.4,
        "humidity": 55,
        "battery": "ok",
        "channel": 2,
    }


def test_tcm218943() -> None:
    # Use decode_with_model for TCM218943 with inverted bits:
    # temp = 20.0 (200 = 0x0C8 -> inverted 10-bit = 0x337 -> a[6..8]=0xF37)
    # hum = 50 (0x32 -> inverted = 0xCD -> a[4..5]=0xCD)
    # a[2] = 0x8 (bat ok, mode bit0=0 -> inverted=1 forced)
    res = cul_tcm97001.decode_with_model("s878FCDE37000", _ctx(), model_hint="TCM218943")
    # Wait: a[4..5]=CD, a[6..8]=E37 -> (~0xE37 & 0x3FF) = 0x1C8 = 456 (45.6 degC), (~0xCD & 0xFF) = 0x32 = 50%
    assert len(res) == 1
    assert res[0].model == "TCM218943"
    assert res[0].readings["temperature"] == 45.6
    assert res[0].readings["humidity"] == 50
    assert res[0].readings["battery"] == "ok"


# ---------------------------------------------------------------------------
# Length 14: NX7674
# ---------------------------------------------------------------------------

def test_nx7674() -> None:
    # Real vector from 14_CUL_TCM97001.pm line 1894: s114735400540E3 -> T: 15.6, Bat: ok, CH: 1
    res = cul_tcm97001.decode("s114735400540E3", _ctx())
    assert len(res) == 1
    assert res[0].model == "NX7674"
    assert res[0].device_id == "CUL_TCM97001_17"
    assert res[0].readings["temperature"] == 15.6
    assert res[0].readings["battery"] == "ok"
    assert res[0].readings["channel"] == 1

    # Corrupt CRC (bit 40 within 38..41) -> falls back to Unknown
    bad = cul_tcm97001.decode("s1147354005C0E3", _ctx())
    assert len(bad) == 1
    assert bad[0].model == "Unknown"
    assert bad[0].device_id == "CUL_TCM97001_Unknown"


# ---------------------------------------------------------------------------
# Edge cases: sync suffix, Unknown fallback, invalid messages
# ---------------------------------------------------------------------------

def test_sync_suffix_stripped() -> None:
    res = cul_tcm97001.decode("s114735400540E3;0:4000", _ctx())
    assert len(res) == 1
    assert res[0].model == "NX7674"
    assert res[0].readings["temperature"] == 15.6


def test_invalid_messages_return_empty() -> None:
    assert cul_tcm97001.decode("", _ctx()) == []
    assert cul_tcm97001.decode("P7#123456F12", _ctx()) == []
    assert cul_tcm97001.decode("s1234", _ctx()) == []
    assert cul_tcm97001.decode("s1234567", _ctx()) == []  # odd length 7
    assert cul_tcm97001.decode("sGGGGGGGG", _ctx()) == []  # non-hex
