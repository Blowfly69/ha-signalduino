"""Unit tests for pysignalduino.methods (ported from RFFHEM SD_Protocols.pm)."""

from __future__ import annotations

import pytest

from pysignalduino import methods
from pysignalduino.protocol_data import PROTOCOLS
from pysignalduino.protocols import ProtocolStore, hex_str_to_bin_str


@pytest.fixture
def store() -> ProtocolStore:
    return ProtocolStore()


# ---------------------------------------------------------------------------
# Registry / protocol_data resolution
# ---------------------------------------------------------------------------


def test_all_protocol_data_methods_resolve() -> None:
    """Every __method__ entry in PROTOCOLS must exist in methods.METHODS."""
    found: set[str] = set()
    for proto in PROTOCOLS.values():
        for key in ("method", "postDemodulation"):
            val = proto.get(key)
            if isinstance(val, dict) and "__method__" in val:
                name = val["__method__"]
                found.add(name)
                fn = methods.get_method(name)
                assert callable(fn), f"Missing method in METHODS: {name}"
    assert len(found) >= 30
    assert methods.get_method("NonExistentMethod") is None


def test_methods_dict_contains_all_38_ported_helpers() -> None:
    expected = {
        "mc2dmc",
        "mcBit2Funkbus",
        "MCRAW",
        "mcBit2Sainlogic",
        "dec2binppari",
        "mcBit2AS",
        "mcBit2Grothe",
        "mcBit2Hideki",
        "mcBit2Maverick",
        "mcBit2OSV1",
        "mcBit2OSV2o3",
        "mcBit2OSPIR",
        "mcBit2SomfyRTS",
        "mcBit2TFA",
        "postDemo_EM",
        "postDemo_Revolt",
        "postDemo_FS20",
        "postDemo_FHT80",
        "postDemo_FHT80TF",
        "postDemo_WS2000",
        "postDemo_WS7035",
        "postDemo_WS7053",
        "postDemo_lengtnPrefix",
        "Convbit2Arctec",
        "Convbit2itv1",
        "ConvHE800",
        "ConvHE_EU",
        "ConvITV1_tristateToBit",
        "PreparingSend_FS20_FHT",
        "ConvBresser_5in1",
        "ConvBresser_6in1",
        "ConvBresser_7in1",
        "ConvBresser_lightning",
        "LFSR_digest16",
        "ConvPCA301",
        "ConvKoppFreeControl",
        "ConvLaCrosse",
        "PreparingSend_KOPP_FC",
    }
    assert expected.issubset(methods.METHODS.keys())


# ---------------------------------------------------------------------------
# General helpers
# ---------------------------------------------------------------------------


def test_mc2dmc(store: ProtocolStore) -> None:
    assert methods.mc2dmc(store, "1001") == "010"
    assert methods.mc2dmc(store, "110010") == "10100"
    assert methods.mc2dmc(store, "1010") == "000"


def test_dec2binppari(store: ProtocolStore) -> None:
    assert methods.dec2binppari(store, 0) == "000000000"
    assert methods.dec2binppari(store, 1) == "000000011"
    assert methods.dec2binppari(store, 3) == "000000110"
    assert methods.dec2binppari(store, 0xFF) == "111111110"


def test_conv_itv1_tristate_to_bit(store: ProtocolStore) -> None:
    assert methods.ConvITV1_tristateToBit(store, "01FD") == (1, "00110110")


def test_preparing_send_fs20_fht(store: ProtocolStore) -> None:
    assert (
        methods.PreparingSend_FS20_FHT(store, 73, 12, "202c4132")
        == "P73#00000000000010010000010010110010100000100011001011100101110P#R2"
    )
    assert (
        methods.PreparingSend_FS20_FHT(store, 73, 12, "202c4516")
        == "P73#00000000000010010000010010110010100010110001011011011001110P#R2"
    )
    # FS20 uses 3 repeats
    res_fs20 = methods.PreparingSend_FS20_FHT(store, 74, 6, "12340011")
    assert res_fs20 is not None
    assert res_fs20.startswith("P74#0000000000001")
    assert res_fs20.endswith("0P#R3")
    # Invalid protocol ID
    assert methods.PreparingSend_FS20_FHT(store, 72, 6, "1234") is None
    assert methods.PreparingSend_FS20_FHT(store, 75, 6, "1234") is None


def test_preparing_send_kopp_fc(store: ProtocolStore) -> None:
    assert (
        methods.PreparingSend_KOPP_FC(store, "00", "00", "C2AD", "03")
        == "SN;R=13;N=4;D=07C2AD0000CC0F0302000000000000;"
    )


def test_lfsr_digest16(store: ProtocolStore) -> None:
    # Verified indirectly by Bresser 7in1 & lightning, plus short-input error
    res = methods.LFSR_digest16(store, 10, 0x8810, 0xBA95, "ABCD")
    assert isinstance(res, tuple) and res[0] == -1


# ---------------------------------------------------------------------------
# Manchester (MC) methods
# ---------------------------------------------------------------------------


def test_mcraw() -> None:
    s = ProtocolStore({"999": {"length_max": 16}})
    assert methods.MCRAW(s, "dev", "10101111", "999", 8) == (1, "AF")
    rcode, err = methods.MCRAW(s, "dev", "1" * 20, "999", 20)
    assert rcode == -1 and err == " message is to long"


def test_mcbit2funkbus() -> None:
    s = ProtocolStore({"119": {"length_min": 47, "length_max": 52}})
    good = "1001110101001111001111110111010101010101101000000000"
    assert methods.mcBit2Funkbus(s, "dev", good, "119", len(good)) == (
        1,
        "2C175F30008F",
    )

    bad_parity = "100111010100111100111111011101010101010110110000000"
    assert methods.mcBit2Funkbus(
        s, "dev", bad_parity, "119", len(bad_parity)
    ) == (-1, "parity error")

    bad_chk = "1001110101001111101111110111010101010101101000000000"
    assert methods.mcBit2Funkbus(s, "dev", bad_chk, "119", len(bad_chk)) == (
        -1,
        "checksum error",
    )


def test_mcbit2sainlogic(store: ProtocolStore) -> None:
    # Protocol 129: inverted polarity, 128 bits -> leading FF after inversion
    raw_hex = "002B3F1FFDFCE4FFFF7B3FDB000404F9"
    bits_128 = hex_str_to_bin_str(raw_hex).translate(str.maketrans("01", "10"))
    assert len(bits_128) == 128
    rcode, res = methods.mcBit2Sainlogic(store, "dev", bits_128, "129", 128)
    assert rcode == 1
    assert res == "FFD4C0E002031B000084C024FFFBFB06"

    # Slightly short (< 128) with '010100' within first 10 bits gets left-padded with '1'
    short_bits = bits_128[3:]
    rcode, res = methods.mcBit2Sainlogic(
        store, "dev", short_bits, "129", len(short_bits)
    )
    assert rcode == 1
    assert res == "FFD4C0E002031B000084C024FFFBFB06"

    # Too long
    rcode, err = methods.mcBit2Sainlogic(store, "dev", bits_128 + "0", "129", 129)
    assert rcode == -1 and "to long" in (err or "")


def test_mcbit2as() -> None:
    s = ProtocolStore({"5011": {"length_min": 52, "length_max": 56}})
    good = "000000000000000011001010101010100000101010101010101010100000101010101010"
    assert methods.mcBit2AS(s, "dev", good, "5011", len(good)) == (
        1,
        "CAAA0AAAAA0AAA",
    )

    no_pre = "000000000000101001010101010101010101010101010101000000000"
    assert methods.mcBit2AS(s, "dev", no_pre, "5011", len(no_pre)) == (-1, None)

    short = "000000000000000011001010101010101010101010101010"
    assert methods.mcBit2AS(s, "dev", short, "5011", len(short)) == (
        -1,
        " message is to short",
    )


def test_mcbit2grothe() -> None:
    s = ProtocolStore({"9986": {"length_min": 40, "length_max": 48}})
    good = "00100011110000010010100111011001111001111"
    assert methods.mcBit2Grothe(s, "dev", good, "9986", len(good)) == (
        1,
        "478253B3CF",
    )

    no_pre = "00101011110000010010100111011001111001111"
    assert methods.mcBit2Grothe(s, "dev", no_pre, "9986", len(no_pre)) == (
        -1,
        "Start pattern (01000111) not found",
    )

    short = "001000111100000100101001110110011110011"
    assert methods.mcBit2Grothe(s, "dev", short, "9986", len(short)) == (
        -1,
        "message is to short",
    )


def test_mcbit2hideki() -> None:
    s = ProtocolStore({"5012": {"length_min": 71, "length_max": 128}})
    good = "101010001100001000110011101101010011101000111110000010100000011110000011"
    assert methods.mcBit2Hideki(s, "dev", good, "5012", len(good)) == (
        1,
        "75EF46351DBE3F3E",
    )

    inverted = "10101000111001001111010001011010111011011111010000001010111110010111010110010101011101100110"
    assert methods.mcBit2Hideki(s, "dev", inverted, "5012", len(inverted)) == (
        1,
        "7536BA8A82BFC151AB6401",
    )

    len89 = "01010001100100100110100010110101110100110111110000010101110111101101010110000000110111001000"
    assert methods.mcBit2Hideki(s, "dev", len89, "5012", 89) == (
        1,
        "75DBBA8A13BE11A9FE6203",
    )

    no_pre = "010001100001000110011101101010011101000111110000010100000011110000011"
    assert methods.mcBit2Hideki(s, "dev", no_pre, "5012", len(no_pre)) == (
        -1,
        None,
    )


def test_mcbit2maverick() -> None:
    s = ProtocolStore({"5047": {"length_min": 100, "length_max": 100}})
    good = "10101010100110011001010101011001100101011001100110101001010110011001100101100110100110011010100101101001"
    assert methods.mcBit2Maverick(s, "dev", good, "5047", len(good)) == (
        1,
        "599599A959996699A969",
    )

    bad = "11111110100110011001010101011001100101011001100110101001010110011001100101100110100110011010100101101001"
    assert methods.mcBit2Maverick(s, "dev", bad, "5047", len(bad)) == (-1, None)


def test_mcbit2osv1() -> None:
    s = ProtocolStore({"5018": {"length_min": 32, "length_max": 32}})
    good = "11100101101011100000000010111000"
    assert methods.mcBit2OSV1(s, "dev", good, "5018", len(good)) == (
        1,
        "500A4D3007500700002700",
    )

    bad_chk = "11100101101000000000000010111000"
    assert methods.mcBit2OSV1(s, "dev", bad_chk, "5018", len(bad_chk)) == (
        -1,
        "OSV1 - ERROR checksum not equal: 172 != 29",
    )

    short = "111001011010111000000000101110"
    assert methods.mcBit2OSV1(s, "dev", short, "5018", len(short)) == (
        -1,
        " message is to short",
    )


def test_mcbit2osv2o3() -> None:
    s = ProtocolStore({"5010": {"length_min": 64, "length_max": 220}})

    # OSV2 single
    v2 = "1010101010101010101010101010101011001100101011001101001010110010101011010011001100101101001101010101001101001011001101001011010101010101010100110101001100101011001101010111"
    assert methods.mcBit2OSV2o3(s, "dev", v2, "5010", len(v2)) == (
        1,
        "44BADC5313641940741",
    )

    # OSV3 single
    v3 = "11111111111111010111110001010000101000100000100000110000000100000001000010000001110100100011001"
    assert methods.mcBit2OSV2o3(s, "dev", v3, "5010", len(v3)) == (
        1,
        "50FA281441302020042E31",
    )

    # OSV3 with trailing second transmission
    v3_two = "11111111111111010111110001010000101000100000100000110000000100000001000010000001110100100011001111111111111111111111110101111100010100001010001000001000"
    assert methods.mcBit2OSV2o3(s, "dev", v3_two, "5010", len(v3_two)) == (
        1,
        "50FA281441302020042E31",
    )

    # OSV3 first preamble too short, second message too short
    v3_bad = "11111111111010111110001010000101000100000100000110000000100000001000010000001110100100011001111111111111111111111110101111100010100001010001000001000"
    rcode, res = methods.mcBit2OSV2o3(s, "dev", v3_bad, "5010", len(v3_bad))
    assert rcode == -1 and res != "50FA281441302020042E31"


def test_mcbit2ospir() -> None:
    s = ProtocolStore({"5052": {"length_min": 30, "length_max": 30}})
    b0 = "00000000000000010010101011100111"
    assert methods.mcBit2OSPIR(s, "dev", b0, "5052", len(b0)) == (1, "00012AE7")
    b1 = "11111111111111110010101011100111"
    assert methods.mcBit2OSPIR(s, "dev", b1, "5052", len(b1)) == (1, "FFFF2AE7")
    bad = "11000000000000010010101011100111"
    assert methods.mcBit2OSPIR(s, "dev", bad, "5052", len(bad)) == (-1, None)


def test_mcbit2somfyrts() -> None:
    s = ProtocolStore({"5043": {"length_min": 56, "length_max": 57}})
    b56 = "10011000110110111101000101010011110101100011000110111011"
    assert methods.mcBit2SomfyRTS(s, "dev", b56, "5043", 56) == (
        1,
        "98DBD153D631BB",
    )
    b57 = "1" + b56
    assert methods.mcBit2SomfyRTS(s, "dev", b57, "5043", 57) == (
        1,
        "98DBD153D631BB",
    )


def test_mcbit2tfa() -> None:
    s = ProtocolStore({"5058": {"length_min": 51, "length_max": 52}})
    single = "1111111111010100010111001000000101000100001101001110110010010000"
    assert methods.mcBit2TFA(s, "dev", single, "5058", len(single)) == (
        -1,
        " no duplicate found",
    )

    double = "111111111101010001011100100000010100010000110100111011001001000011111111111010100010111001000000101000100001101001110110010010000"
    assert methods.mcBit2TFA(s, "dev", double, "5058", len(double)) == (
        1,
        "45C814434EC90",
    )

    short = "1111111111010100010111001000010000000011111111111010100010111001000010000000"
    rcode, err = methods.mcBit2TFA(s, "dev", short, "5058", len(short))
    assert rcode == -1 and "message is to short" in (err or "")


# ---------------------------------------------------------------------------
# postDemodulation methods
# ---------------------------------------------------------------------------


def test_postdemo_em(store: ProtocolStore) -> None:
    good = list(
        "00000000000000000110000000110000000111011010100010001100010000111000000100000000111000001110100000101111010"
    )
    rcode, out = methods.postDemo_EM(store, "dev", good)
    assert rcode == 1
    assert (
        "".join(out)
        == "000000010000000101011011100010000000100000000011000000001000001100000101"
    )

    bad_crc = list(
        "00000000000000000110000000110000000111011010100010001100010000111000000100000000111000001110110001101111010"
    )
    assert methods.postDemo_EM(store, "dev", bad_crc)[0] == 0


def test_postdemo_revolt(store: ProtocolStore) -> None:
    good = list(
        "01110011010110101110010000000000000000000011001000000000000000000000000001010001000011010100000101011001"
    )
    rcode, out = methods.postDemo_Revolt(store, "dev", good)
    assert rcode == 1
    assert (
        "".join(out)
        == "0111001101011010111001000000000000000000001100100000000000000000000000000101000100001101"
    )

    bad = list("0" * 95 + "1")
    assert methods.postDemo_Revolt(store, "dev", bad)[0] == 0


def test_postdemo_fs20(store: ProtocolStore) -> None:
    good = list(
        "0000000000001000110000010010000000000000000100001011101101"
    )
    rcode, out = methods.postDemo_FS20(store, "dev", good)
    assert rcode == 1
    assert "".join(out) == "0001100001001000000000000000000000010000"

    # All zeros
    assert methods.postDemo_FS20(store, "dev", ["0"] * 58)[0] == 0

    # FHT80 checksum aborted
    fht_like = list(
        "000000000001001000001001011001000000001010011000000000000111111101"
    )
    assert methods.postDemo_FS20(store, "dev", fht_like)[0] == 0


def test_postdemo_fht80(store: ProtocolStore) -> None:
    good = list(
        "000000000001000101101000101110011111100011101110000100100010000001"
    )
    rcode, out = methods.postDemo_FHT80(store, "dev", good)
    assert rcode == 1
    assert (
        "".join(out) == "000101100001011101111110000000000111011100010010"
    )
    assert methods.postDemo_FHT80(store, "dev", ["0"] * 66)[0] == 0


def test_postdemo_fht80tf(store: ProtocolStore) -> None:
    good = list(
        "000000000001111011111100101010001111101000000011110011110"
    )
    rcode, out = methods.postDemo_FHT80TF(store, "dev", good)
    assert rcode == 1
    assert "".join(out) == "11101111100101010011111000000001"
    assert methods.postDemo_FHT80TF(store, "dev", ["0"] * 57)[0] == 0


def test_postdemo_ws2000(store: ProtocolStore) -> None:
    good = list(
        "00000000011000110001110011000101001000010000100001000011011"
    )
    rcode, out = methods.postDemo_WS2000(store, "dev", good)
    assert rcode == 1
    assert "".join(out) == "00010001000100110000001000000000"

    assert methods.postDemo_WS2000(store, "dev", ["0"] * 59)[0] == 0
    # Preamble too long (> 10)
    assert methods.postDemo_WS2000(store, "dev", ["0", "0"] + good)[0] == 0


def test_postdemo_ws7035(store: ProtocolStore) -> None:
    good = list("10100000100001000111001100100000011100111100")
    rcode, out = methods.postDemo_WS7035(store, "dev", good)
    assert rcode == 1
    assert "".join(out) == "1010000010000100011100110010011100111100"

    bad_ident = list("11100000100001000111001100100000011100111100")
    assert methods.postDemo_WS7035(store, "dev", bad_ident)[0] == 0

    bad_parity = list("10100000100001000011001100100000011100111100")
    assert methods.postDemo_WS7035(store, "dev", bad_parity)[0] == 0

    bad_chk = list("10100000100001000111001100100000011100111110")
    assert methods.postDemo_WS7035(store, "dev", bad_chk)[0] == 0


def test_postdemo_ws7053(store: ProtocolStore) -> None:
    good = list("10100000100100000111010000110000")
    rcode, out = methods.postDemo_WS7053(store, "dev", good)
    assert rcode == 1
    assert "".join(out) == "1010000010010000011101000011011101000000"

    bad_ident = list("10100100100100010111011000000000")
    assert methods.postDemo_WS7053(store, "dev", bad_ident)[0] == 0

    bad_len = list("1010000010010001011101100000000")
    assert methods.postDemo_WS7053(store, "dev", bad_len)[0] == 0

    bad_parity = list("10100000000000000111011000000000")
    assert methods.postDemo_WS7053(store, "dev", bad_parity)[0] == 0


def test_postdemo_lengtn_prefix(store: ProtocolStore) -> None:
    rcode, out = methods.postDemo_lengtnPrefix(store, "dev", list("1010"))
    assert rcode == 1
    assert "".join(out) == "000001001010"


def test_convbit2arctec(store: ProtocolStore) -> None:
    rcode, out = methods.Convbit2Arctec(store, "dev", list("0101"))
    assert rcode == 1
    assert "".join(out) == "01100110"


def test_convbit2itv1(store: ProtocolStore) -> None:
    rcode, out = methods.Convbit2itv1(store, "dev", list("000F11"))
    assert rcode == 1
    assert "".join(out) == "000111"

    rcode_bad, _ = methods.Convbit2itv1(store, "dev", list("1F00"))
    assert rcode_bad == 0


def test_conv_he800_and_he_eu(store: ProtocolStore) -> None:
    rcode, out = methods.ConvHE800(store, "dev", ["1"] * 32)
    assert rcode == 1 and len(out) == 40 and out[-8:] == ["0"] * 8

    rcode, out = methods.ConvHE_EU(store, "dev", ["1"] * 60)
    assert rcode == 1 and len(out) == 72 and out[-12:] == ["0"] * 12


# ---------------------------------------------------------------------------
# MN / xFSK methods
# ---------------------------------------------------------------------------


def test_conv_bresser_5in1(store: ProtocolStore) -> None:
    good = "E7527FF78FF7EFF8FDD7BBCAFF18AD80087008100702284435000002"
    assert methods.ConvBresser_5in1(store, good) == (
        "AD8008700810070228443500",
    )

    bad_inv = "E7527FF78FF7EFF7FDD7BBCAFF18AD80087008100702284435000002"
    res = methods.ConvBresser_5in1(store, bad_inv)
    assert len(res) == 2 and res[0] == -1 and "inverted data at pos" in res[1]

    bad_chk = "E8837FFF1FFFEFEAFF6989FF07177C8000E000101500967600F80001"
    res = methods.ConvBresser_5in1(store, bad_chk)
    assert len(res) == 2 and res[0] == -1 and "!= checksum" in res[1]

    short = "E7527FF78FF7EFF8FDD7BBCAFF18AD800870081007022844350"
    res = methods.ConvBresser_5in1(store, short)
    assert len(res) == 2 and res[0] == -1 and "to short" in res[1]


def test_conv_bresser_6in1(store: ProtocolStore) -> None:
    good = "3BF120B00C1618FF77FF0458152293FFF06B0000"
    assert methods.ConvBresser_6in1(store, good) == (good,)

    bad_crc = "3AF120B00C1618FF77FF0458152293FFF06B0000"
    res = methods.ConvBresser_6in1(store, bad_crc)
    assert len(res) == 2 and res[0] == -1 and "!= checksum" in res[1]

    bad_sum = "FD0620A00C1618FF77FF0458152293FFF06B0000"
    res = methods.ConvBresser_6in1(store, bad_sum)
    assert len(res) == 2 and res[0] == -1 and "!= 255" in res[1]

    short = "E7527FF78FF7EFF8FDD7"
    res = methods.ConvBresser_6in1(store, short)
    assert len(res) == 2 and res[0] == -1 and "to short" in res[1]


def test_conv_bresser_7in1(store: ProtocolStore) -> None:
    # Real messages from Data.pm comments for protocol 117
    good1 = "FC28A6F58DCA18AAAAAAAAAA2EAAB8DA2DAACCDCAAAAAAAAAA000000"
    res1 = methods.ConvBresser_7in1(store, good1)
    assert len(res1) == 1
    assert res1[0].startswith("56820C5F2760B20000000000")

    good2 = "ACF66068BDCA89BD2AF22AC83AC9CA33333333333393CAAAAA00"
    res2 = methods.ConvBresser_7in1(store, good2)
    assert len(res2) == 1

    # Corrupt checksum
    bad = "FD28A6F58DCA18AAAAAAAAAA2EAAB8DA2DAACCDCAAAAAAAAAA000000"
    res_bad = methods.ConvBresser_7in1(store, bad)
    assert len(res_bad) == 2 and res_bad[0] == -1 and "!= checksum" in res_bad[1]

    # Byte 21 == 00
    bad_b21 = good1[:42] + "00" + good1[44:]
    res_b21 = methods.ConvBresser_7in1(store, bad_b21)
    assert len(res_b21) == 2 and res_b21[0] == -1


def test_conv_bresser_lightning(store: ProtocolStore) -> None:
    # Real messages from Data.pm comments for protocol 131
    for msg in (
        "DA5A2866AAA290AAAAAA",
        "5B192866AAB290BDAAAA",
        "AA362866BE2298A2AAAA",
    ):
        res = methods.ConvBresser_lightning(store, msg)
        assert len(res) == 1 and len(res[0]) == 20

    bad = "DB5A2866AAA290AAAAAA"
    res_bad = methods.ConvBresser_lightning(store, bad)
    assert len(res_bad) == 2 and res_bad[0] == -1 and "!= checksum" in res_bad[1]


def test_conv_pca301(store: ProtocolStore) -> None:
    msg1 = "010503B7A101AAAAAAAA7492AA9885E53246E91113F897A4F80D30C8DE602BDF"
    assert methods.ConvPCA301(store, msg1) == (
        "OK 24 1 5 3 183 161 1 170 170 170 170 7492",
    )

    msg2 = "0405019E8700AAAAAAAA0F13AA16ACC0540AAA49C814473A2774D208AC0B0167"
    assert methods.ConvPCA301(store, msg2) == (
        "OK 24 4 5 1 158 135 0 170 170 170 170 0F13",
    )

    bad_crc = "010503B7A101AAAAAAAA74000A9885E53246E91113F897A4F80D30C8DE602BDF"
    res = methods.ConvPCA301(store, bad_crc)
    assert len(res) == 2 and res[0] == -1 and "!= checksum" in res[1]

    short = "010503B7A101AAAAAAAA"
    res = methods.ConvPCA301(store, short)
    assert len(res) == 2 and res[0] == -1 and "at least" in res[1]

    non_hex = "010503B7PA1041AAAAAAAAPF"
    res = methods.ConvPCA301(store, non_hex)
    assert len(res) == 2 and res[0] == -1 and "!= checksum" in res[1]


def test_conv_kopp_freecontrol(store: ProtocolStore) -> None:
    good = "07FA5E1721CC0F02FE000000000000"
    assert methods.ConvKoppFreeControl(store, good) == ("kr07FA5E1721CC0F02",)

    bad_chk = "07FF5E1721CC0F02FE000000000000"
    res = methods.ConvKoppFreeControl(store, bad_chk)
    assert len(res) == 2 and res[0] == -1 and "!= checksum" in res[1]

    short = "0A018200CA043A90"
    res = methods.ConvKoppFreeControl(store, short)
    assert len(res) == 2 and res[0] == -1 and "to short" in res[1]


def test_conv_lacrosse(store: ProtocolStore) -> None:
    assert methods.ConvLaCrosse(store, "9AA6362CC8AAAA000012F8F4") == (
        "OK 9 42 129 4 212 44",
    )
    assert methods.ConvLaCrosse(store, "9A05922F8180046818480800") == (
        "OK 9 40 1 4 168 47",
    )

    res_bad = methods.ConvLaCrosse(store, "9BA6362CC8AAAA000012F8F4")
    assert len(res_bad) == 2 and res_bad[0] == -1 and "!= checksum" in res_bad[1]

    res_short = methods.ConvLaCrosse(store, "0105A")
    assert len(res_short) == 2 and res_short[0] == -1 and "at least 8 chars" in res_short[1]

    res_nonhex = methods.ConvLaCrosse(store, "010503B7PA1041AAAAAAAAPF")
    assert len(res_nonhex) == 2 and res_nonhex[0] == -1 and "not valid HEX" in res_nonhex[1]
