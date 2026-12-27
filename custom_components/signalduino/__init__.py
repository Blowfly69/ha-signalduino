"""The SIGNALduino integration for Home Assistant."""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import config_validation as cv

from .const import (
    DOMAIN,
    PLATFORMS,
    SERVICE_SEND_IT,
    SERVICE_SEND_MSG,
    SERVICE_SEND_RAW,
    SERVICE_SEND_SD_UT,
    SERVICE_SET_CC1101,
)
from .hub import SignalduinoHub

_LOGGER = logging.getLogger(__name__)


def _get_target_hub(hass: HomeAssistant, entry_id: str | None) -> SignalduinoHub:
    hubs: dict[str, SignalduinoHub] = hass.data.get(DOMAIN, {})
    if not hubs:
        raise ValueError("No SIGNALduino hub configured")
    if entry_id:
        if entry_id not in hubs:
            raise ValueError(f"Unknown SIGNALduino entry_id: {entry_id}")
        return hubs[entry_id]
    return next(iter(hubs.values()))


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Set up SIGNALduino from a config entry."""
    hub = SignalduinoHub(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = hub

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await hub.async_start()

    entry.async_on_unload(entry.add_update_listener(_async_reload_entry))
    _register_services(hass)
    return True


async def _async_reload_entry(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Unload a config entry."""
    unload_ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    hub: SignalduinoHub | None = hass.data.get(DOMAIN, {}).pop(entry.entry_id, None)
    if hub is not None:
        await hub.async_stop()
    if not hass.data.get(DOMAIN):
        for svc in (
            SERVICE_SEND_MSG,
            SERVICE_SEND_RAW,
            SERVICE_SEND_IT,
            SERVICE_SEND_SD_UT,
            SERVICE_SET_CC1101,
        ):
            hass.services.async_remove(DOMAIN, svc)
    return unload_ok


def _register_services(hass: HomeAssistant) -> None:
    if hass.services.has_service(DOMAIN, SERVICE_SEND_MSG):
        return

    async def handle_send_msg(call: ServiceCall) -> None:
        hub = _get_target_hub(hass, call.data.get("entry_id"))
        await hub.async_send_msg(call.data["msg"])

    async def handle_send_raw(call: ServiceCall) -> None:
        hub = _get_target_hub(hass, call.data.get("entry_id"))
        await hub.async_send_raw(call.data["command"])

    async def handle_send_it(call: ServiceCall) -> None:
        from .pysignalduino.clients import it as it_mod

        hub = _get_target_hub(hass, call.data.get("entry_id"))
        code = call.data["code"]
        protocol = call.data.get("protocol", "V1")
        command = call.data.get("command", "on")
        cmds = it_mod.commands_for_code(code, protocol=protocol)
        if command not in cmds:
            raise ValueError(
                f"Command {command!r} not available for IT code {code!r} (available: {sorted(cmds)})"
            )
        await hub.async_send_msg(cmds[command])

    async def handle_send_sd_ut(call: ServiceCall) -> None:
        from .pysignalduino.clients import sd_ut as sd_ut_mod

        hub = _get_target_hub(hass, call.data.get("entry_id"))
        model = call.data["model"]
        device_code = call.data["device_code"]
        button = call.data["button"]
        cmds = sd_ut_mod.build_send_commands(model, device_code)
        if button not in cmds:
            raise ValueError(
                f"Button {button!r} not available for {model!r} (available: {sorted(cmds)})"
            )
        await hub.async_send_msg(cmds[button])

    async def handle_set_cc1101(call: ServiceCall) -> None:
        hub = _get_target_hub(hass, call.data.get("entry_id"))
        if "rfmode" in call.data:
            await hub.async_set_rfmode(
                call.data["rfmode"], volatile=bool(call.data.get("volatile", False))
            )
        if "frequency" in call.data:
            await hub.async_set_frequency(float(call.data["frequency"]))
        if "patable" in call.data:
            await hub.async_set_patable(str(call.data["patable"]))

    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_MSG,
        handle_send_msg,
        schema=vol.Schema(
            {
                vol.Required("msg"): cv.string,
                vol.Optional("entry_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_RAW,
        handle_send_raw,
        schema=vol.Schema(
            {
                vol.Required("command"): cv.string,
                vol.Optional("entry_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_IT,
        handle_send_it,
        schema=vol.Schema(
            {
                vol.Required("code"): cv.string,
                vol.Optional("protocol", default="V1"): cv.string,
                vol.Optional("command", default="on"): cv.string,
                vol.Optional("entry_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SEND_SD_UT,
        handle_send_sd_ut,
        schema=vol.Schema(
            {
                vol.Required("model"): cv.string,
                vol.Required("device_code"): cv.string,
                vol.Required("button"): cv.string,
                vol.Optional("entry_id"): cv.string,
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        SERVICE_SET_CC1101,
        handle_set_cc1101,
        schema=vol.Schema(
            {
                vol.Optional("rfmode"): cv.string,
                vol.Optional("volatile", default=False): cv.boolean,
                vol.Optional("frequency"): vol.Coerce(float),
                vol.Optional("patable"): cv.string,
                vol.Optional("entry_id"): cv.string,
            }
        ),
    )
