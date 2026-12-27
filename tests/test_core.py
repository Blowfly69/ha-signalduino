"""Unit tests for the core SIGNALduino parser, CC1101 helpers and TCP transport."""

from __future__ import annotations

import asyncio
import pytest

from pysignalduino.cc1101 import (
    freq_commands,
    parse_ccconf,
    parse_patable,
    patable_commands,
    rfmode_commands,
)
from pysignalduino.parser import SignalduinoParser, calc_rssi, expand_reduced_message
from pysignalduino.protocols import ProtocolStore
from pysignalduino.transport import SignalduinoClient


def test_calc_rssi():
    assert calc_rssi(223) == -90.5
    assert calc_rssi(128) == -138.0
    assert calc_rssi(48) == -50.0


def test_parse_ms_weather_v1_mebus():
    parser = SignalduinoParser()
    raw = (
        "MS;P0=-9298;P1=495;P2=-1980;P3=-4239;"
        "D=1012121312131313121313121312121212121212131212131312131212;CP=1;SP=0;R=223;O;m2;"
    )
    dispatches = parser.parse(raw)
    ids = {d.protocol_id: d for d in dispatches}
    assert "0" in ids
    assert ids["0"].clientmodule == "CUL_TCM97001"
    assert ids["0"].dmsg.startswith("s")
    assert ids["0"].rssi == -90.5


def test_parse_ms_it_v1_rewe():
    parser = SignalduinoParser()
    raw = (
        "MS;P1=-905;P2=896;P3=-317;P4=303;P5=-9299;"
        "D=45412341414123412341414123412341234141412341414123;CP=4;SP=5;R=91;A;"
    )
    dispatches = parser.parse(raw)
    ids = {d.protocol_id: d for d in dispatches}
    assert "3" in ids
    assert ids["3"].clientmodule == "IT"
    assert ids["3"].dmsg == "i451511"


def test_parse_framed_message():
    parser = SignalduinoParser()
    raw = (
        "\x02MS;P0=-9298;P1=495;P2=-1980;P3=-4239;"
        "D=1012121312131313121313121312121212121212131212131312131212;CP=1;SP=0;R=223;\x03"
    )
    assert any(d.protocol_id == "0" for d in parser.parse(raw))


def test_parse_mu_protocol():
    parser = SignalduinoParser()
    # Protocol 33 (SD_WS, e.g. TFA/Auriol/etc.) or synthetic MU matching protocol 135 (TFA 30.3255.02)
    # start=[4,-4,4,-4,4,-4], one=[2,-1], zero=[1,-2], clockabs=244, length_min=32
    # P0=976 (4), P1=-976 (-4), P2=488 (2), P3=-244 (-1), P4=244 (1), P5=-488 (-2)
    bits = "1010" * 8  # 32 bits -> 0xAAAAAAAA
    data = "010101" + "".join("23" if b == "1" else "45" for b in bits)
    raw = f"MU;P0=976;P1=-976;P2=488;P3=-244;P4=244;P5=-488;D={data};CP=4;R=48;"
    dispatches = parser.parse(raw)
    ids = {d.protocol_id: d for d in dispatches}
    assert "135" in ids
    assert ids["135"].clientmodule == "SD_WS"
    assert ids["135"].dmsg == "W135#AAAAAAAA"


def test_build_send_msg_it_v1():
    parser = SignalduinoParser()
    cmd = parser.build_send_msg("P3#is0F0F0FFFF0FF#R6")
    assert cmd.startswith("SR;R=6;")
    assert "D=" in cmd
    assert cmd.endswith(";")


def test_build_send_msg_passthrough():
    parser = SignalduinoParser()
    raw = "SR;R=4;P0=300;P1=-900;D=0101;"
    assert parser.build_send_msg(raw) == raw


def test_expand_reduced_message():
    # Pattern P1=500 -> header byte 0x80 | 1 (positive, bit7 of low=1 since 500 = 1*256 + 244, 244 >= 128)
    # 500 = 1*256 + 244 -> mH=1, mL=244 -> bit7 set (0x10), low7=244-128=116
    p1 = bytes([0x80 | 0x10 | 1, 116, 1])
    # Pattern P0=-9000 -> 9000 = 35*256 + 40 -> sign bit 0x20, mL=40, mH=35
    p0 = bytes([0x80 | 0x20 | 0, 40, 35])
    # Data: D + byte(0x10) -> "10"
    frame = b"\x02Ms;" + p0 + b";" + p1 + b";D" + bytes([0x10]) + b";C1;S0;R20;\x03"
    expanded = expand_reduced_message(frame)
    assert expanded == "\x02MS;P0=-9000;P1=500;D=10;CP=1;SP=0;R=32;\x03"


def test_cc1101_helpers():
    cfg = parse_ccconf("C0Dn11=10B07157C43023B900070018146C070091")
    assert cfg is not None
    assert abs(cfg.frequency_mhz - 433.92) < 0.02
    assert cfg.modulation == "ASK/OOK"
    assert cfg.bandwidth_khz == 325
    assert cfg.rampl_db == 42
    assert cfg.sens_db == 8

    assert "5_dBm" in (parse_patable("C3E = 00 84 00 00 00 00 00 00", 433.92) or "")
    assert freq_commands(433.92)[:3] == ["W0F10", "W10b0", "W1171"]
    assert patable_commands("5_dBm", 433.92)[0] == "x84"

    store = ProtocolStore()
    assert rfmode_commands(store, "SlowRF") == ["CDW", "e"]
    lacrosse = rfmode_commands(store, "Lacrosse_mode1")
    assert "WS36" in lacrosse and "WS34" in lacrosse


@pytest.mark.asyncio
async def test_tcp_client_handshake_and_receive():
    received: list[str] = []
    server_cmds: list[str] = []

    async def handle_client(reader: asyncio.StreamReader, writer: asyncio.StreamWriter):
        while True:
            line = await reader.readline()
            if not line:
                break
            cmd = line.decode("ascii").strip()
            server_cmds.append(cmd)
            if cmd == "V":
                writer.write(b"V 3.5.0-dev SIGNALESP cc1101 - compiled at Dec 10 2025 12:00:00\n")
            elif cmd == "C0DnF":
                writer.write(b"C0Dn11=10B07157C43023B900070018146C070091\n")
            elif cmd == "C3E":
                writer.write(b"C3E = 00 84 00 00 00 00 00 00\n")
            elif cmd == "?":
                writer.write(b"Use one of V R t XQ XE w C W P\n")
            elif cmd == "CG":
                writer.write(b"MS=1;MU=1;MC=1;Mred=0\n")
            elif cmd == "XE":
                writer.write(
                    b"\x02MS;P0=-9298;P1=495;P2=-1980;P3=-4239;"
                    b"D=1012121312131313121313121312121212121212131212131312131212;CP=1;SP=0;R=223;\x03\n"
                )
            elif cmd.startswith("SR;"):
                writer.write((cmd + "\n").encode("ascii"))
            elif cmd == "P":
                writer.write(b"OK\n")
            await writer.drain()
        writer.close()

    server = await asyncio.start_server(handle_client, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    msg_evt = asyncio.Event()
    ready_evt = asyncio.Event()

    def on_msg(line: str):
        received.append(line)
        msg_evt.set()

    def on_state(connected: bool):
        if connected:
            ready_evt.set()

    client = SignalduinoClient(
        host="127.0.0.1", port=port, on_message=on_msg, on_state_change=on_state
    )
    try:
        await client.start()
        await asyncio.wait_for(ready_evt.wait(), timeout=5.0)
        await asyncio.wait_for(msg_evt.wait(), timeout=5.0)
        assert client.connected
        assert client.info.cc1101_available is True
        assert client.info.cc1101_volatile is True
        assert client.info.cc1101_config is not None
        assert len(received) == 1
        echo = await client.send_raw("SR;R=2;P0=300;P1=-900;D=0101;")
        assert echo == "SR;R=2;P0=300;P1=-900;D=0101;"
    finally:
        await client.stop()
        server.close()
        await server.wait_closed()
    assert "XQ" in server_cmds and "V" in server_cmds and "XE" in server_cmds
