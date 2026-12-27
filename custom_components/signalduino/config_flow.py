"""Config flow and options flow for SIGNALduino."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.data_entry_flow import FlowResult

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
    CONN_TCP,
    DEFAULT_BAUDRATE,
    DEFAULT_RFMODE,
    DEFAULT_TCP_PORT,
    DOMAIN,
)
from .pysignalduino.protocols import ProtocolStore
from .pysignalduino.transport import SignalduinoClient

_LOGGER = logging.getLogger(__name__)


def _list_serial_ports() -> dict[str, str]:
    """Return discovered serial ports as {device: label}."""
    try:
        from serial.tools import list_ports
    except ImportError:  # pragma: no cover
        return {}
    ports: dict[str, str] = {}
    for p in list_ports.comports():
        label = f"{p.device} - {p.description}" if p.description else p.device
        ports[p.device] = label
    return ports


class SignalduinoConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Handle a config flow for SIGNALduino."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            if user_input[CONF_CONNECTION_TYPE] == CONN_SERIAL:
                return await self.async_step_serial()
            return await self.async_step_tcp()

        schema = vol.Schema(
            {
                vol.Required(CONF_CONNECTION_TYPE, default=CONN_SERIAL): vol.In(
                    {
                        CONN_SERIAL: "USB / Seriell (Arduino Nano, Pro Mini, MapleMini)",
                        CONN_TCP: "Netzwerk / TCP (SIGNALESP, ESP8266, ESP32, ser2net)",
                    }
                )
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)

    async def async_step_serial(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            port = user_input[CONF_SERIAL_PORT].strip()
            baud = int(user_input.get(CONF_BAUDRATE, DEFAULT_BAUDRATE))
            await self.async_set_unique_id(f"serial:{port}")
            self._abort_if_unique_id_configured()

            client = SignalduinoClient(serial_port=port, baudrate=baud)
            try:
                info = await client.probe(timeout=12.0)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("SIGNALduino serial probe failed on %s: %s", port, err)
                errors["base"] = "cannot_connect"
            else:
                title = f"SIGNALduino ({port})"
                if info.cc1101_available:
                    title += " CC1101"
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_CONNECTION_TYPE: CONN_SERIAL,
                        CONF_SERIAL_PORT: port,
                        CONF_BAUDRATE: baud,
                    },
                )

        ports = await self.hass.async_add_executor_job(_list_serial_ports)
        default_port = next(iter(ports), "/dev/ttyUSB0")
        port_field = (
            vol.Required(CONF_SERIAL_PORT, default=default_port)
            if not ports
            else vol.Required(CONF_SERIAL_PORT, default=default_port)
        )
        schema = vol.Schema(
            {
                port_field: str,
                vol.Required(CONF_BAUDRATE, default=DEFAULT_BAUDRATE): vol.In(
                    [57600, 115200, 38400, 9600]
                ),
            }
        )
        return self.async_show_form(
            step_id="serial",
            data_schema=schema,
            errors=errors,
            description_placeholders={"detected_ports": ", ".join(ports.values()) or "-"},
        )

    async def async_step_tcp(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            host = user_input[CONF_HOST].strip()
            port = int(user_input.get(CONF_PORT, DEFAULT_TCP_PORT))
            await self.async_set_unique_id(f"tcp:{host}:{port}")
            self._abort_if_unique_id_configured()

            client = SignalduinoClient(host=host, port=port)
            try:
                info = await client.probe(timeout=10.0)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("SIGNALduino TCP probe failed on %s:%s: %s", host, port, err)
                errors["base"] = "cannot_connect"
            else:
                title = f"SIGNALduino ({host}:{port})"
                if info.cc1101_available:
                    title += " CC1101"
                return self.async_create_entry(
                    title=title,
                    data={
                        CONF_CONNECTION_TYPE: CONN_TCP,
                        CONF_HOST: host,
                        CONF_PORT: port,
                    },
                )

        schema = vol.Schema(
            {
                vol.Required(CONF_HOST): str,
                vol.Required(CONF_PORT, default=DEFAULT_TCP_PORT): int,
            }
        )
        return self.async_show_form(step_id="tcp", data_schema=schema, errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(
        config_entry: config_entries.ConfigEntry,
    ) -> SignalduinoOptionsFlow:
        return SignalduinoOptionsFlow(config_entry)


class SignalduinoOptionsFlow(config_entries.OptionsFlow):
    """Options for protocol filtering, raw events, CC1101 rfmode and manual switches."""

    def __init__(self, config_entry: config_entries.ConfigEntry) -> None:
        self._entry = config_entry

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> FlowResult:
        if user_input is not None:
            return self.async_create_entry(title="", data=user_input)

        opts = self._entry.options
        rfmodes = ProtocolStore().rfmodes()
        schema = vol.Schema(
            {
                vol.Optional(
                    CONF_RFMODE, default=opts.get(CONF_RFMODE, DEFAULT_RFMODE)
                ): vol.In(rfmodes),
                vol.Optional(
                    CONF_WHITELIST_IDS, default=opts.get(CONF_WHITELIST_IDS, "")
                ): str,
                vol.Optional(
                    CONF_BLACKLIST_IDS, default=opts.get(CONF_BLACKLIST_IDS, "")
                ): str,
                vol.Optional(
                    CONF_LONGIDS, default=opts.get(CONF_LONGIDS, False)
                ): bool,
                vol.Optional(
                    CONF_FIRE_RAW_EVENTS, default=opts.get(CONF_FIRE_RAW_EVENTS, False)
                ): bool,
                vol.Optional(
                    CONF_INIT_COMMANDS, default=opts.get(CONF_INIT_COMMANDS, "")
                ): str,
                vol.Optional(
                    CONF_MANUAL_SWITCHES, default=opts.get(CONF_MANUAL_SWITCHES, "")
                ): str,
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
