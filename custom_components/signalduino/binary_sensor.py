"""Binary sensor platform for SIGNALduino (hub connectivity, battery low, contacts)."""

from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_HUB_UPDATE, SIGNAL_NEW_DEVICE, SIGNAL_UPDATE_DEVICE
from .hub import SignalduinoHub, TrackedDevice

_CONTACT_STATES = {"open", "closed"}
_MOTION_STATES = {"motion", "no_motion"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    hub: SignalduinoHub = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([SignalduinoConnectivitySensor(hub)])

    created: set[tuple[str, str]] = set()

    @callback
    def _add_for_device(device: TrackedDevice) -> None:
        new_entities: list[BinarySensorEntity] = []
        if "battery" in device.readings and (device.device_id, "battery") not in created:
            created.add((device.device_id, "battery"))
            new_entities.append(SignalduinoBatteryBinarySensor(hub, device))

        state_val = str(device.readings.get("state", "")).lower()
        if (
            state_val in (_CONTACT_STATES | _MOTION_STATES)
            and not device.commands
            and (device.device_id, "state") not in created
        ):
            created.add((device.device_id, "state"))
            dev_class = (
                BinarySensorDeviceClass.OPENING
                if state_val in _CONTACT_STATES
                else BinarySensorDeviceClass.MOTION
            )
            new_entities.append(SignalduinoStateBinarySensor(hub, device, dev_class))

        if new_entities:
            async_add_entities(new_entities)

    for dev in hub.devices.values():
        _add_for_device(dev)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_NEW_DEVICE.format(entry_id=entry.entry_id), _add_for_device
        )
    )


class SignalduinoConnectivitySensor(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Connected"
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub: SignalduinoHub) -> None:
        self._hub = hub
        self._attr_unique_id = f"{hub.entry_id}_hub_connected"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, hub.entry_id)},
            name=hub.entry.title,
            manufacturer="RFD-FHEM / SIGNALduino",
            model="SIGNALduino Transceiver",
        )

    @property
    def is_on(self) -> bool:
        return self._hub.connected

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_HUB_UPDATE.format(entry_id=self._hub.entry_id),
                self.async_write_ha_state,
            )
        )


class SignalduinoBatteryBinarySensor(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Battery Low"
    _attr_device_class = BinarySensorDeviceClass.BATTERY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, hub: SignalduinoHub, device: TrackedDevice) -> None:
        self._hub = hub
        self._device_id = device.device_id
        self._attr_unique_id = f"{hub.entry_id}_{device.device_id}_battery_low"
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
        if dev is None or "battery" not in dev.readings:
            return None
        return str(dev.readings["battery"]).lower() == "low"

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


class SignalduinoStateBinarySensor(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_name = "State"

    def __init__(
        self,
        hub: SignalduinoHub,
        device: TrackedDevice,
        device_class: BinarySensorDeviceClass,
    ) -> None:
        self._hub = hub
        self._device_id = device.device_id
        self._attr_device_class = device_class
        self._attr_unique_id = f"{hub.entry_id}_{device.device_id}_state"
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
        if dev is None or "state" not in dev.readings:
            return None
        return str(dev.readings["state"]).lower() in ("open", "motion", "on", "alarm")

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
