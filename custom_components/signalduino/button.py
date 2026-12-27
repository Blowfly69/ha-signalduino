"""Button platform for SIGNALduino (hub diagnostics refresh + momentary RF buttons)."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_NEW_DEVICE
from .hub import SignalduinoHub, TrackedDevice


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    hub: SignalduinoHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([SignalduinoRefreshButton(hub)])

    created: set[tuple[str, str]] = set()

    @callback
    def _add_for_device(device: TrackedDevice) -> None:
        new_entities: list[ButtonEntity] = []
        is_switch = "on" in device.commands and "off" in device.commands
        for cmd_name in device.commands:
            if is_switch and cmd_name in ("on", "off"):
                continue
            if (device.device_id, cmd_name) in created:
                continue
            created.add((device.device_id, cmd_name))
            new_entities.append(SignalduinoCommandButton(hub, device, cmd_name))
        if new_entities:
            async_add_entities(new_entities)

    for dev in hub.devices.values():
        _add_for_device(dev)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_NEW_DEVICE.format(entry_id=entry.entry_id), _add_for_device
        )
    )


class SignalduinoRefreshButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Refresh Diagnostics"
    _attr_entity_category = EntityCategory.DIAGNOSTIC
    _attr_icon = "mdi:refresh"

    def __init__(self, hub: SignalduinoHub) -> None:
        self._hub = hub
        self._attr_unique_id = f"{hub.entry_id}_hub_refresh"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, hub.entry_id)},
            name=hub.entry.title,
            manufacturer="RFD-FHEM / SIGNALduino",
            model="SIGNALduino Transceiver",
        )

    async def async_press(self) -> None:
        await self._hub.async_refresh_diagnostics()


class SignalduinoCommandButton(ButtonEntity):
    _attr_has_entity_name = True

    def __init__(
        self, hub: SignalduinoHub, device: TrackedDevice, command_name: str
    ) -> None:
        self._hub = hub
        self._device_id = device.device_id
        self._command_name = command_name
        self._attr_name = command_name.replace("_", " ").title()
        self._attr_unique_id = f"{hub.entry_id}_{device.device_id}_btn_{command_name}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{hub.entry_id}_{device.device_id}")},
            via_device=(DOMAIN, hub.entry_id),
            name=device.device_id,
            manufacturer=device.module,
            model=f"{device.model} (P{device.protocol_id})",
        )

    async def async_press(self) -> None:
        dev = self._hub.devices.get(self._device_id)
        if dev and self._command_name in dev.commands:
            await self._hub.async_send_msg(dev.commands[self._command_name])
