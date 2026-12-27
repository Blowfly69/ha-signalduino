"""End-to-end tests: raw firmware frame -> SignalduinoParser -> client decoder -> TX."""

from __future__ import annotations

import json
import py_compile
from pathlib import Path

from pysignalduino import clients
from pysignalduino.clients.base import DispatchContext
from pysignalduino.parser import SignalduinoParser


def _decode_raw(raw: str, *, longids: bool = False):
    parser = SignalduinoParser()
    devices = []
    for disp in parser.parse(raw):
        ctx = DispatchContext(
            protocol_id=disp.protocol_id,
            rmsg=disp.rmsg,
            rssi=disp.rssi,
            freq_afc=disp.freq_afc,
            longids=longids,
        )
        devices.extend(clients.decode(disp.clientmodule, disp.dmsg, ctx))
    return devices


def test_e2e_mebus_ms_weather():
    # Mebus | Id:237 Ch:1 T: 1.9 Bat:low (from Data.pm protocol 0)
    raw = (
        "\x02MS;P0=-9298;P1=495;P2=-1980;P3=-4239;"
        "D=1012121312131313121313121312121212121212131212131312131212;CP=1;SP=0;R=223;O;m2;\x03"
    )
    devs = _decode_raw(raw)
    assert any(
        d.module == "CUL_TCM97001"
        and d.readings.get("temperature") == 1.9
        and d.readings.get("battery") == "low"
        for d in devs
    ), devs


def test_e2e_gt_wt_02_ms_weather():
    # GT_WT_02 | Id:163 Ch:1 T: 2.9 H: 86 Bat:ok (from Data.pm protocol 0)
    raw = (
        "MS;P0=531;P1=-9027;P3=-4126;P4=-2078;"
        "D=0103040304040403030404040404040404040404030303040303040304030304030304040403;CP=0;SP=1;R=249;O;m2;"
    )
    devs = _decode_raw(raw)
    assert any(
        d.module == "CUL_TCM97001"
        and d.readings.get("temperature") == 2.9
        and d.readings.get("humidity") == 86
        and d.readings.get("battery") == "ok"
        for d in devs
    ), devs


def test_e2e_it_v1_rewe_rx_and_tx():
    # REWE Model: 0175926R -> on | v1 (from Data.pm protocol 3)
    raw = (
        "MS;P1=-905;P2=896;P3=-317;P4=303;P5=-9299;"
        "D=45412341414123412341414123412341234141412341414123;CP=4;SP=5;R=91;A;"
    )
    devs = _decode_raw(raw)
    it_devs = [d for d in devs if d.module == "IT"]
    assert it_devs, devs
    dev = it_devs[0]
    assert dev.readings["state"] == "on"
    assert "on" in dev.commands and "off" in dev.commands

    parser = SignalduinoParser()
    tx_on = parser.build_send_msg(dev.commands["on"])
    tx_off = parser.build_send_msg(dev.commands["off"])
    assert tx_on.startswith("SR;") and tx_off.startswith("SR;")
    assert tx_on != tx_off


def test_e2e_all_decoders_registered():
    for mod in ("SD_WS", "SD_WS07", "Hideki", "CUL_TCM97001", "IT", "SD_UT"):
        assert mod in clients.DECODERS


def test_ha_component_syntax_and_json():
    root = Path(__file__).resolve().parents[1]
    comp = root / "custom_components" / "signalduino"

    for py_file in comp.rglob("*.py"):
        py_compile.compile(str(py_file), doraise=True)

    for json_file in [
        root / "hacs.json",
        comp / "manifest.json",
        comp / "strings.json",
        comp / "translations" / "de.json",
        comp / "translations" / "en.json",
    ]:
        data = json.loads(json_file.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
