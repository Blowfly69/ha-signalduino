"""Async serial & TCP client for unmodified SIGNALduino / SIGNALESP firmware.

Implements the exact handshake and command protocol from ``FHEM/00_SIGNALduino.pm``
and ``lib/FHEM/Devices/SIGNALduino/SD_IO.pm``:
- Serial (USB, default 57600 baud) and TCP (e.g. ESP8266/ESP32 port 23)
- Init sequence: wait 1.5s -> ``XQ`` (disable RX) -> wait 0.5s -> ``V`` (version)
  -> verify ``SIGNALduino`` / ``SIGNALESP`` / ``SIGNALSTM`` -> ``XE`` (enable RX)
- Automatic CC1101 detection from version string -> queries ``C0DnF``, ``C3E``, ``?``, ``CG``
- Keepalive every 60s via ``P`` -> ``OK`` (resets/reconnects after 3 failures)
- Serialised send queue for ``SR;`` / ``SM;`` / ``SC;`` / ``SN;`` and raw commands
- Automatic reconnect with exponential backoff
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from dataclasses import dataclass, field
from typing import Awaitable, Callable

from .cc1101 import CC1101Config, parse_ccconf, parse_patable
from .parser import expand_reduced_message

_LOGGER = logging.getLogger(__name__)

VERSION_RE = re.compile(r"V\s.*SIGNAL(?:duino|ESP|STM).*(?:\s\d\d:\d\d:\d\d)?")
SENDRAW_RE = re.compile(r"^S[RCMN];")

INIT_WAIT_XQ = 1.5
INIT_WAIT_V = 0.5
INIT_MAX_RETRY = 3
CMD_TIMEOUT = 10.0
KEEPALIVE_INTERVAL = 60.0
KEEPALIVE_MAX_RETRY = 3
WRITE_DELAY = 0.05


@dataclass
class FirmwareInfo:
    version: str = ""
    cc1101_available: bool = False
    cc1101_volatile: bool = False
    cc1101_config: CC1101Config | None = None
    cc1101_patable: str = ""
    config: str = ""
    cmds: str = ""
    uptime_s: int | None = None
    free_ram: int | None = None
    connected: bool = False


LineCallback = Callable[[str], Awaitable[None] | None]
StateCallback = Callable[[bool], Awaitable[None] | None]


class SignalduinoClient:
    """Async client for a SIGNALduino serial or TCP endpoint."""

    def __init__(
        self,
        *,
        serial_port: str | None = None,
        baudrate: int = 57600,
        host: str | None = None,
        port: int = 23,
        on_message: LineCallback | None = None,
        on_state_change: StateCallback | None = None,
        init_commands: list[str] | None = None,
    ) -> None:
        if not serial_port and not host:
            raise ValueError("Either serial_port or host must be provided")
        self.serial_port = serial_port
        self.baudrate = baudrate
        self.host = host
        self.port = port
        self.on_message = on_message
        self.on_state_change = on_state_change
        self.init_commands = list(init_commands or [])

        self.info = FirmwareInfo()
        self._reader: asyncio.StreamReader | None = None
        self._writer: asyncio.StreamWriter | None = None
        self._runner_task: asyncio.Task[None] | None = None
        self._keepalive_task: asyncio.Task[None] | None = None
        self._stop_event = asyncio.Event()
        self._cmd_lock = asyncio.Lock()
        self._pending_regex: re.Pattern[str] | None = None
        self._pending_future: asyncio.Future[str] | None = None
        self._last_rx_time: float = 0.0

    @property
    def connected(self) -> bool:
        return self.info.connected

    @property
    def endpoint(self) -> str:
        if self.serial_port:
            return f"{self.serial_port}@{self.baudrate}"
        return f"{self.host}:{self.port}"

    async def start(self) -> None:
        """Start background connection + reader loop."""
        self._stop_event.clear()
        if self._runner_task is None or self._runner_task.done():
            self._runner_task = asyncio.create_task(self._run_loop(), name="signalduino_run")

    async def stop(self) -> None:
        """Cleanly shut down (sends XQ like FHEM SIGNALduino_Shutdown)."""
        self._stop_event.set()
        if self._keepalive_task and not self._keepalive_task.done():
            self._keepalive_task.cancel()
        try:
            if self._writer and not self._writer.is_closing():
                await self._write_line("XQ")
        except Exception:  # noqa: BLE001
            pass
        await self._close_stream()
        if self._runner_task and not self._runner_task.done():
            self._runner_task.cancel()
            try:
                await self._runner_task
            except asyncio.CancelledError:
                pass
        self._runner_task = None

    async def probe(self, timeout: float = 12.0) -> FirmwareInfo:
        """One-shot connect + version handshake (used by HA config_flow)."""
        await self._open_stream()
        try:
            reader_task = asyncio.create_task(self._read_loop())
            try:
                await asyncio.wait_for(self._handshake(), timeout=timeout)
                return self.info
            finally:
                reader_task.cancel()
                try:
                    await reader_task
                except asyncio.CancelledError:
                    pass
        finally:
            try:
                await self._write_line("XQ")
            except Exception:  # noqa: BLE001
                pass
            await self._close_stream()

    # -- low-level stream ---------------------------------------------------
    async def _open_stream(self) -> None:
        if self.serial_port:
            try:
                import serial_asyncio_fast as serial_asyncio
            except ImportError:  # pragma: no cover
                import serial_asyncio  # type: ignore[no-redef]

            self._reader, self._writer = await serial_asyncio.open_serial_connection(
                url=self.serial_port,
                baudrate=self.baudrate,
            )
        else:
            assert self.host is not None
            self._reader, self._writer = await asyncio.open_connection(self.host, self.port)

    async def _close_stream(self) -> None:
        was_connected = self.info.connected
        self.info.connected = False
        if self._pending_future and not self._pending_future.done():
            self._pending_future.cancel()
        self._pending_future = None
        self._pending_regex = None
        writer = self._writer
        self._writer = None
        self._reader = None
        if writer is not None:
            try:
                writer.close()
                await writer.wait_closed()
            except Exception:  # noqa: BLE001
                pass
        if was_connected and self.on_state_change:
            res = self.on_state_change(False)
            if asyncio.iscoroutine(res):
                await res

    async def _write_line(self, cmd: str) -> None:
        if self._writer is None:
            raise ConnectionError("SIGNALduino is not connected")
        _LOGGER.debug("TX -> %s", cmd)
        self._writer.write((cmd.rstrip("\r\n") + "\n").encode("ascii", errors="ignore"))
        await self._writer.drain()
        await asyncio.sleep(WRITE_DELAY)

    # -- commands -----------------------------------------------------------
    async def send_command(
        self,
        cmd: str,
        expect_regex: str | None = None,
        timeout: float = CMD_TIMEOUT,
    ) -> str | None:
        """Send a command to the firmware and optionally await a matching reply."""
        async with self._cmd_lock:
            if expect_regex is None:
                await self._write_line(cmd)
                return None

            loop = asyncio.get_running_loop()
            fut: asyncio.Future[str] = loop.create_future()
            self._pending_regex = re.compile(expect_regex)
            self._pending_future = fut
            try:
                await self._write_line(cmd)
                return await asyncio.wait_for(fut, timeout=timeout)
            finally:
                self._pending_regex = None
                self._pending_future = None

    async def send_raw(self, raw_cmd: str, timeout: float = 5.0) -> str | None:
        """Send a radio transmit command (``SR;...`` / ``SM;...`` / ``SC;...`` / ``SN;...``)."""
        if SENDRAW_RE.match(raw_cmd):
            try:
                return await self.send_command(raw_cmd, r"^S[RCMN];", timeout=timeout)
            except asyncio.TimeoutError:
                _LOGGER.debug("No echo for sendraw %s (older firmware?)", raw_cmd)
                return None
        await self.send_command(raw_cmd)
        return None

    async def query_diagnostics(self) -> None:
        """Refresh uptime, free RAM, config and CC1101 info."""
        if not self.connected:
            return
        try:
            ram = await self.send_command("R", r"^[0-9]+", timeout=3.0)
            if ram:
                self.info.free_ram = int(ram.strip().split()[0])
        except (asyncio.TimeoutError, ValueError):
            pass
        try:
            up = await self.send_command("t", r"^[0-9]+", timeout=3.0)
            if up:
                self.info.uptime_s = int(up.strip().split()[0])
        except (asyncio.TimeoutError, ValueError):
            pass
        try:
            cfg = await self.send_command("CG", r"^M[S|N]=.*", timeout=3.0)
            if cfg:
                self.info.config = cfg.strip()
        except asyncio.TimeoutError:
            pass

    # -- handshake & loops --------------------------------------------------
    async def _handshake(self) -> None:
        # Arduino Nano resets on DTR when serial opens -> wait 1.5s then XQ
        if self.serial_port:
            await asyncio.sleep(INIT_WAIT_XQ)
        await self._write_line("XQ")
        await asyncio.sleep(INIT_WAIT_V)

        version: str | None = None
        for attempt in range(1, INIT_MAX_RETRY + 1):
            try:
                resp = await self.send_command("V", VERSION_RE.pattern, timeout=3.5)
                if resp:
                    version = resp.strip()
                    break
            except asyncio.TimeoutError:
                _LOGGER.warning("SIGNALduino version timeout (attempt %d/%d)", attempt, INIT_MAX_RETRY)

        if not version:
            raise ConnectionError("No SIGNALduino firmware version response to 'V'")
        if version.startswith("V 3.1."):
            raise ConnectionError(f"Unsupported SIGNALduino firmware {version} (needs >= 3.2)")

        self.info.version = version
        self.info.cc1101_available = "cc1101" in version.lower()
        self.info.connected = True
        self._last_rx_time = time.monotonic()

        await self.send_command("XE")
        _LOGGER.info("SIGNALduino initialized: %s (cc1101=%s)", version, self.info.cc1101_available)

        if self.info.cc1101_available:
            await self._query_cc1101()

        try:
            cfg = await self.send_command("CG", r"^M[S|N]=.*", timeout=3.0)
            if cfg:
                self.info.config = cfg.strip()
        except asyncio.TimeoutError:
            pass

        for cmd in self.init_commands:
            if cmd.strip():
                await self.send_command(cmd.strip())

        if self.on_state_change:
            res = self.on_state_change(True)
            if asyncio.iscoroutine(res):
                await res

    async def _query_cc1101(self) -> None:
        try:
            cc = await self.send_command("C0DnF", r"C0Dn11=[A-Fa-f0-9]+", timeout=3.0)
            if cc:
                self.info.cc1101_config = parse_ccconf(cc)
        except asyncio.TimeoutError:
            pass
        try:
            pa = await self.send_command("C3E", r"^C3E\s*=", timeout=3.0)
            if pa:
                freq = (
                    self.info.cc1101_config.frequency_mhz
                    if self.info.cc1101_config
                    else 433.92
                )
                self.info.cc1101_patable = parse_patable(pa, freq) or pa.strip()
        except asyncio.TimeoutError:
            pass
        try:
            cmds = await self.send_command("?", r".+", timeout=3.0)
            if cmds:
                self.info.cmds = cmds.strip()
                self.info.cc1101_volatile = " w " in f" {cmds} "
        except asyncio.TimeoutError:
            pass

    async def _run_loop(self) -> None:
        backoff = 2.0
        while not self._stop_event.is_set():
            try:
                _LOGGER.debug("Connecting to SIGNALduino at %s", self.endpoint)
                await self._open_stream()
                reader_task = asyncio.create_task(self._read_loop(), name="signalduino_read")
                try:
                    await self._handshake()
                    backoff = 2.0
                    self._keepalive_task = asyncio.create_task(
                        self._keepalive_loop(), name="signalduino_keepalive"
                    )
                    await reader_task
                finally:
                    if self._keepalive_task and not self._keepalive_task.done():
                        self._keepalive_task.cancel()
                    if not reader_task.done():
                        reader_task.cancel()
                    try:
                        await reader_task
                    except (asyncio.CancelledError, ConnectionError):
                        pass
            except asyncio.CancelledError:
                raise
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("SIGNALduino connection error (%s): %s", self.endpoint, err)
            finally:
                await self._close_stream()

            if self._stop_event.is_set():
                break
            _LOGGER.debug("Reconnecting to SIGNALduino in %.1fs", backoff)
            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=backoff)
            except asyncio.TimeoutError:
                pass
            backoff = min(backoff * 2.0, 60.0)

    async def _read_loop(self) -> None:
        assert self._reader is not None
        while not self._stop_event.is_set():
            raw = await self._reader.readline()
            if not raw:
                raise ConnectionError("EOF from SIGNALduino")
            self._last_rx_time = time.monotonic()
            line = expand_reduced_message(raw).strip("\r\n")
            if not line:
                continue
            _LOGGER.debug("RX <- %r", line)

            # Framed radio message: \x02M...;\x03
            if line.startswith("\x02") and line.endswith("\x03"):
                if self.on_message:
                    try:
                        res = self.on_message(line)
                        if asyncio.iscoroutine(res):
                            await res
                    except Exception:  # noqa: BLE001
                        _LOGGER.exception("Error handling SIGNALduino message %s", line)
                continue

            # Command response
            if (
                self._pending_future
                and not self._pending_future.done()
                and self._pending_regex is not None
                and self._pending_regex.search(line)
            ):
                self._pending_future.set_result(line)

    async def _keepalive_loop(self) -> None:
        failures = 0
        while not self._stop_event.is_set() and self.connected:
            await asyncio.sleep(KEEPALIVE_INTERVAL)
            if time.monotonic() - self._last_rx_time < KEEPALIVE_INTERVAL:
                failures = 0
                continue
            try:
                resp = await self.send_command("P", r"^OK$", timeout=5.0)
                if resp:
                    failures = 0
                    continue
            except asyncio.TimeoutError:
                pass
            failures += 1
            _LOGGER.warning("SIGNALduino keepalive failed (%d/%d)", failures, KEEPALIVE_MAX_RETRY)
            if failures >= KEEPALIVE_MAX_RETRY:
                _LOGGER.error("SIGNALduino keepalive lost, reconnecting")
                await self._close_stream()
                return
