"""Switch platform for SIGNALduino (Intertechno / SD_UT / manual RF switches)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_NEW_DEVICE, SIGNAL_UPDATE_DEVICE
from .hub import SignalduinoHub, TrackedDevice


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    hub: SignalduinoHub = hass.data[DOMAIN][entry.entry_id]
    created: set[str] = set()

    @callback
    def _add_for_device(device: TrackedDevice) -> None:
        if device.device_id in created:
            return
        if "on" in device.commands and "off" in device.commands:
            created.add(device.device_id)
            async_add_entities([SignalduinoSwitch(hub, device)])

    for dev in hub.devices.values():
        _add_for_device(dev)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_NEW_DEVICE.format(entry_id=entry.entry_id), _add_for_device
        )
    )


class SignalduinoSwitch(SwitchEntity):
    """RF switch backed by SIGNALduino sendMsg commands."""

    _attr_has_entity_name = True
    _attr_name = None
    _attr_assumed_state = True

    def __init__(self, hub: SignalduinoHub, device: TrackedDevice) -> None:
        self._hub = hub
        self._device_id = device.device_id
        self._attr_unique_id = f"{hub.entry_id}_{device.device_id}_switch"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{hub.entry_id}_{device.device_id}")},
            via_device=(DOMAIN, hub.entry_id),
            name=device.device_id,
            manufacturer=device.module,
            model=f"{device.model} (P{device.protocol_id})",
        )

    @property
    def is_on(self) -> bool | None:
        dev = self._hub.devices.get(self._device_id)
        if dev is None:
            return None
        state = str(dev.readings.get("state", "")).lower()
        if state in ("on", "1", "true") or state.startswith("dim"):
            return True
        if state in ("off", "0", "false"):
            return False
        return None

    async def async_turn_on(self, **kwargs: Any) -> None:
        dev = self._hub.devices.get(self._device_id)
        if dev and "on" in dev.commands:
            await self._hub.async_send_msg(dev.commands["on"])
            dev.readings["state"] = "on"
            self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        dev = self._hub.devices.get(self._device_id)
        if dev and "off" in dev.commands:
            await self._hub.async_send_msg(dev.commands["off"])
            dev.readings["state"] = "off"
            self.async_write_ha_state()

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_UPDATE_DEVICE.format(
                    entry_id=self._hub.entry_id, device_id=self._device_id
                ),
                self.async_write_ha_state,
            )
        )
