"""Hub coordinator bridging pysignalduino with Home Assistant."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.dispatcher import async_dispatcher_send

from .const import (
    CONF_BAUDRATE,
    CONF_BLACKLIST_IDS,
    CONF_CONNECTION_TYPE,
    CONF_FIRE_RAW_EVENTS,
    CONF_HOST,
    CONF_INIT_COMMANDS,
    CONF_LONGIDS,
    CONF_MANUAL_SWITCHES,
    CONF_PORT,
    CONF_RFMODE,
    CONF_SERIAL_PORT,
    CONF_WHITELIST_IDS,
    CONN_SERIAL,
    DEFAULT_BAUDRATE,
    DEFAULT_RFMODE,
    DEFAULT_TCP_PORT,
    DOMAIN,
    EVENT_DEVICE,
    EVENT_DISPATCH,
    EVENT_RAW,
    SIGNAL_HUB_UPDATE,
    SIGNAL_NEW_DEVICE,
    SIGNAL_UPDATE_DEVICE,
)
from .pysignalduino import clients
from .pysignalduino.cc1101 import freq_commands, patable_commands, rfmode_commands
from .pysignalduino.clients.base import DecodedDevice, DispatchContext
from .pysignalduino.parser import SignalduinoParser
from .pysignalduino.transport import SignalduinoClient

_LOGGER = logging.getLogger(__name__)


@dataclass
class TrackedDevice:
    """State of a discovered or manually configured RF device."""

    device_id: str
    module: str
    model: str
    protocol_id: str
    readings: dict[str, Any] = field(default_factory=dict)
    commands: dict[str, str] = field(default_factory=dict)
    last_dmsg: str = ""
    last_event: str | None = None


def _parse_csv(value: str | list[str] | None) -> list[str]:
    if not value:
        return []
    if isinstance(value, list):
        return [str(x).strip() for x in value if str(x).strip()]
    return [x.strip() for x in str(value).split(",") if x.strip()]


class SignalduinoHub:
    """Manages one SIGNALduino transceiver and its discovered RF devices."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        data = entry.data
        opts = entry.options

        self.fire_raw_events: bool = bool(opts.get(CONF_FIRE_RAW_EVENTS, False))
        self.longids: bool = bool(opts.get(CONF_LONGIDS, False))
        self.rfmode: str = str(opts.get(CONF_RFMODE, DEFAULT_RFMODE))

        self.parser = SignalduinoParser(
            whitelist=_parse_csv(opts.get(CONF_WHITELIST_IDS)),
            blacklist=_parse_csv(opts.get(CONF_BLACKLIST_IDS)),
            dedup_window_s=2.0,
        )

        init_cmds = _parse_csv(opts.get(CONF_INIT_COMMANDS))
        if data.get(CONF_CONNECTION_TYPE) == CONN_SERIAL:
            self.client = SignalduinoClient(
                serial_port=data[CONF_SERIAL_PORT],
                baudrate=int(data.get(CONF_BAUDRATE, DEFAULT_BAUDRATE)),
                on_message=self._on_raw_message,
                on_state_change=self._on_state_change,
                init_commands=init_cmds,
            )
        else:
            self.client = SignalduinoClient(
                host=data[CONF_HOST],
                port=int(data.get(CONF_PORT, DEFAULT_TCP_PORT)),
                on_message=self._on_raw_message,
                on_state_change=self._on_state_change,
                init_commands=init_cmds,
            )

        self.devices: dict[str, TrackedDevice] = {}
        self._load_manual_switches(opts.get(CONF_MANUAL_SWITCHES, ""))

    def _load_manual_switches(self, spec: str) -> None:
        """Parse optional manual switch definitions (one per line: name|sendMsg_on|sendMsg_off)."""
        for line in (spec or "").splitlines():
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = [p.strip() for p in line.split("|")]
            if len(parts) < 3:
                continue
            name, cmd_on, cmd_off = parts[0], parts[1], parts[2]
            dev_id = f"manual_{name}"
            self.devices[dev_id] = TrackedDevice(
                device_id=dev_id,
                module="manual",
                model="Manual Switch",
                protocol_id="manual",
                readings={"state": "off"},
                commands={"on": cmd_on, "off": cmd_off},
            )

    @property
    def entry_id(self) -> str:
        return self.entry.entry_id

    @property
    def connected(self) -> bool:
        return self.client.connected

    async def async_start(self) -> None:
        await self.client.start()

    async def async_stop(self) -> None:
        await self.client.stop()

    async def _on_state_change(self, connected: bool) -> None:
        if connected and self.client.info.cc1101_available and self.rfmode != DEFAULT_RFMODE:
            try:
                await self.async_set_rfmode(self.rfmode)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not apply rfmode %s: %s", self.rfmode, err)
        async_dispatcher_send(self.hass, SIGNAL_HUB_UPDATE.format(entry_id=self.entry_id))

    async def _on_raw_message(self, raw_line: str) -> None:
        stripped = raw_line.strip("\x02\x03\r\n")
        if self.fire_raw_events:
            self.hass.bus.async_fire(
                EVENT_RAW,
                {"entry_id": self.entry_id, "raw": stripped},
            )

        dispatches = self.parser.parse(raw_line)
        for disp in dispatches:
            self.hass.bus.async_fire(
                EVENT_DISPATCH,
                {
                    "entry_id": self.entry_id,
                    "protocol_id": disp.protocol_id,
                    "protocol_name": disp.protocol_name,
                    "clientmodule": disp.clientmodule,
                    "dmsg": disp.dmsg,
                    "rssi": disp.rssi,
                    "raw": disp.rmsg,
                },
            )
            ctx = DispatchContext(
                protocol_id=disp.protocol_id,
                rmsg=disp.rmsg,
                rssi=disp.rssi,
                freq_afc=disp.freq_afc,
                longids=self.longids,
            )
            decoded_list = clients.decode(disp.clientmodule, disp.dmsg, ctx)
            for decoded in decoded_list:
                self._handle_decoded(decoded, disp.rssi)

    def _handle_decoded(self, decoded: DecodedDevice, rssi: float | None) -> None:
        readings = dict(decoded.readings)
        if rssi is not None:
            readings["rssi"] = rssi

        if decoded.event:
            self.hass.bus.async_fire(
                EVENT_DEVICE,
                {
                    "entry_id": self.entry_id,
                    "device_id": decoded.device_id,
                    "module": decoded.module,
                    "model": decoded.model,
                    "protocol_id": decoded.protocol_id,
                    "event": decoded.event,
                    "readings": readings,
                },
            )

        existing = self.devices.get(decoded.device_id)
        if existing is None:
            tracked = TrackedDevice(
                device_id=decoded.device_id,
                module=decoded.module,
                model=decoded.model,
                protocol_id=decoded.protocol_id,
                readings=readings,
                commands=dict(decoded.commands),
                last_dmsg=decoded.dmsg,
                last_event=decoded.event,
            )
            self.devices[decoded.device_id] = tracked
            async_dispatcher_send(
                self.hass, SIGNAL_NEW_DEVICE.format(entry_id=self.entry_id), tracked
            )
        else:
            new_keys = set(readings) - set(existing.readings)
            new_cmds = set(decoded.commands) - set(existing.commands)
            existing.readings.update(readings)
            existing.commands.update(decoded.commands)
            existing.last_dmsg = decoded.dmsg
            existing.last_event = decoded.event
            if new_keys or new_cmds:
                async_dispatcher_send(
                    self.hass, SIGNAL_NEW_DEVICE.format(entry_id=self.entry_id), existing
                )
            async_dispatcher_send(
                self.hass,
                SIGNAL_UPDATE_DEVICE.format(
                    entry_id=self.entry_id, device_id=decoded.device_id
                ),
            )

    # -- TX / control -------------------------------------------------------
    async def async_send_msg(self, spec: str) -> str | None:
        """Build firmware command from FHEM sendMsg spec (or raw SR;/SM;/SN;) and send."""
        raw_cmd = self.parser.build_send_msg(
            spec, cc1101_available=self.client.info.cc1101_available
        )
        return await self.client.send_raw(raw_cmd)

    async def async_send_raw(self, raw_cmd: str) -> str | None:
        return await self.client.send_raw(raw_cmd)

    async def async_set_rfmode(self, rfmode: str, *, volatile: bool = False) -> None:
        if not self.client.info.cc1101_available:
            raise ValueError("CC1101 transceiver not available")
        cmds = rfmode_commands(self.parser.store, rfmode, volatile=volatile)
        for cmd in cmds:
            await self.client.send_command(cmd)
        self.rfmode = rfmode
        await self.client._query_cc1101()
        async_dispatcher_send(self.hass, SIGNAL_HUB_UPDATE.format(entry_id=self.entry_id))

    async def async_set_frequency(self, freq_mhz: float) -> None:
        if not self.client.info.cc1101_available:
            raise ValueError("CC1101 transceiver not available")
        for cmd in freq_commands(freq_mhz):
            await self.client.send_command(cmd)
        await self.client._query_cc1101()
        async_dispatcher_send(self.hass, SIGNAL_HUB_UPDATE.format(entry_id=self.entry_id))

    async def async_set_patable(self, power_dbm: str) -> None:
        if not self.client.info.cc1101_available:
            raise ValueError("CC1101 transceiver not available")
        freq = (
            self.client.info.cc1101_config.frequency_mhz
            if self.client.info.cc1101_config
            else 433.92
        )
        for cmd in patable_commands(power_dbm, freq):
            await self.client.send_command(cmd)
        await self.client._query_cc1101()
        async_dispatcher_send(self.hass, SIGNAL_HUB_UPDATE.format(entry_id=self.entry_id))

    async def async_refresh_diagnostics(self) -> None:
        await self.client.query_diagnostics()
        async_dispatcher_send(self.hass, SIGNAL_HUB_UPDATE.format(entry_id=self.entry_id))
