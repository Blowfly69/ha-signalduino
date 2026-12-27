"""Sensor platform for SIGNALduino (hub diagnostics + decoded RF sensors)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    DEGREE,
    LIGHT_LUX,
    PERCENTAGE,
    SIGNAL_STRENGTH_DECIBELS_MILLIWATT,
    UnitOfElectricPotential,
    UnitOfLength,
    UnitOfPrecipitationDepth,
    UnitOfPressure,
    UnitOfSpeed,
    UnitOfTemperature,
    UnitOfTime,
    UnitOfVolumetricFlux,
)
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.entity_platform import AddEntitiesCallback

from .const import DOMAIN, SIGNAL_HUB_UPDATE, SIGNAL_NEW_DEVICE, SIGNAL_UPDATE_DEVICE
from .hub import SignalduinoHub, TrackedDevice


@dataclass(frozen=True)
class ReadingMeta:
    name: str
    device_class: SensorDeviceClass | None = None
    state_class: SensorStateClass | None = SensorStateClass.MEASUREMENT
    unit: str | None = None
    entity_category: EntityCategory | None = None
    icon: str | None = None


READING_SPECS: dict[str, ReadingMeta] = {
    "temperature": ReadingMeta("Temperature", SensorDeviceClass.TEMPERATURE, SensorStateClass.MEASUREMENT, UnitOfTemperature.CELSIUS),
    "temperature_2": ReadingMeta("Temperature 2", SensorDeviceClass.TEMPERATURE, SensorStateClass.MEASUREMENT, UnitOfTemperature.CELSIUS),
    "dewpoint": ReadingMeta("Dewpoint", SensorDeviceClass.TEMPERATURE, SensorStateClass.MEASUREMENT, UnitOfTemperature.CELSIUS),
    "humidity": ReadingMeta("Humidity", SensorDeviceClass.HUMIDITY, SensorStateClass.MEASUREMENT, PERCENTAGE),
    "moisture": ReadingMeta("Moisture", SensorDeviceClass.MOISTURE, SensorStateClass.MEASUREMENT, PERCENTAGE),
    "pressure": ReadingMeta("Pressure", SensorDeviceClass.PRESSURE, SensorStateClass.MEASUREMENT, UnitOfPressure.HPA),
    "rain": ReadingMeta("Rain", SensorDeviceClass.PRECIPITATION, SensorStateClass.TOTAL_INCREASING, UnitOfPrecipitationDepth.MILLIMETERS),
    "rain_rate": ReadingMeta("Rain Rate", SensorDeviceClass.PRECIPITATION_INTENSITY, SensorStateClass.MEASUREMENT, UnitOfVolumetricFlux.MILLIMETERS_PER_HOUR),
    "wind_speed": ReadingMeta("Wind Speed", SensorDeviceClass.WIND_SPEED, SensorStateClass.MEASUREMENT, UnitOfSpeed.METERS_PER_SECOND),
    "wind_gust": ReadingMeta("Wind Gust", SensorDeviceClass.WIND_SPEED, SensorStateClass.MEASUREMENT, UnitOfSpeed.METERS_PER_SECOND),
    "wind_direction": ReadingMeta("Wind Direction", None, SensorStateClass.MEASUREMENT, DEGREE, icon="mdi:compass"),
    "uv": ReadingMeta("UV Index", None, SensorStateClass.MEASUREMENT, "UV", icon="mdi:weather-sunny-alert"),
    "brightness": ReadingMeta("Brightness", SensorDeviceClass.ILLUMINANCE, SensorStateClass.MEASUREMENT, LIGHT_LUX),
    "battery_voltage": ReadingMeta("Battery Voltage", SensorDeviceClass.VOLTAGE, SensorStateClass.MEASUREMENT, UnitOfElectricPotential.VOLT, EntityCategory.DIAGNOSTIC),
    "lightning_distance": ReadingMeta("Lightning Distance", SensorDeviceClass.DISTANCE, SensorStateClass.MEASUREMENT, UnitOfLength.KILOMETERS, icon="mdi:weather-lightning"),
    "lightning_count": ReadingMeta("Lightning Count", None, SensorStateClass.TOTAL_INCREASING, None, icon="mdi:flash"),
    "rssi": ReadingMeta("RSSI", SensorDeviceClass.SIGNAL_STRENGTH, SensorStateClass.MEASUREMENT, SIGNAL_STRENGTH_DECIBELS_MILLIWATT, EntityCategory.DIAGNOSTIC),
}

# Keys handled by binary_sensor / switch or purely metadata
_SKIP_SENSOR_KEYS = {"battery", "state", "protocol", "channel", "transmission"}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    hub: SignalduinoHub = hass.data[DOMAIN][entry.entry_id]

    async_add_entities(
        [
            SignalduinoHubSensor(hub, "firmware", "Firmware", icon="mdi:chip"),
            SignalduinoHubSensor(hub, "cc1101_config", "CC1101 Config", icon="mdi:radio-tower"),
            SignalduinoHubSensor(hub, "free_ram", "Free RAM", unit="B", icon="mdi:memory"),
            SignalduinoHubSensor(
                hub, "uptime_s", "Uptime", unit=UnitOfTime.SECONDS, device_class=SensorDeviceClass.DURATION
            ),
        ]
    )

    created: set[tuple[str, str]] = set()

    @callback
    def _add_for_device(device: TrackedDevice) -> None:
        new_entities: list[SensorEntity] = []
        for key in device.readings:
            if key in _SKIP_SENSOR_KEYS:
                continue
            if (device.device_id, key) in created:
                continue
            if key in READING_SPECS or isinstance(device.readings[key], (int, float)):
                created.add((device.device_id, key))
                new_entities.append(SignalduinoDeviceSensor(hub, device, key))
        if new_entities:
            async_add_entities(new_entities)

    for dev in hub.devices.values():
        _add_for_device(dev)

    entry.async_on_unload(
        async_dispatcher_connect(
            hass, SIGNAL_NEW_DEVICE.format(entry_id=entry.entry_id), _add_for_device
        )
    )


class SignalduinoHubSensor(SensorEntity):
    """Diagnostic sensor for the SIGNALduino transceiver itself."""

    _attr_has_entity_name = True
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(
        self,
        hub: SignalduinoHub,
        key: str,
        name: str,
        *,
        unit: str | None = None,
        icon: str | None = None,
        device_class: SensorDeviceClass | None = None,
    ) -> None:
        self._hub = hub
        self._key = key
        self._attr_name = name
        self._attr_unique_id = f"{hub.entry_id}_hub_{key}"
        self._attr_native_unit_of_measurement = unit
        self._attr_icon = icon
        self._attr_device_class = device_class
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, hub.entry_id)},
            name=hub.entry.title,
            manufacturer="RFD-FHEM / SIGNALduino",
            model="SIGNALduino Transceiver",
        )

    @property
    def native_value(self) -> Any:
        info = self._hub.client.info
        if self._key == "firmware":
            return info.version or None
        if self._key == "cc1101_config":
            return info.cc1101_config.summary() if info.cc1101_config else ("N/A" if not info.cc1101_available else None)
        if self._key == "free_ram":
            return info.free_ram
        if self._key == "uptime_s":
            return info.uptime_s
        return None

    async def async_added_to_hass(self) -> None:
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass,
                SIGNAL_HUB_UPDATE.format(entry_id=self._hub.entry_id),
                self.async_write_ha_state,
            )
        )


class SignalduinoDeviceSensor(SensorEntity):
    """Sensor entity for one reading of a decoded RF device."""

    _attr_has_entity_name = True

    def __init__(self, hub: SignalduinoHub, device: TrackedDevice, key: str) -> None:
        self._hub = hub
        self._device_id = device.device_id
        self._key = key
        meta = READING_SPECS.get(key)
        self._attr_name = meta.name if meta else key.replace("_", " ").title()
        self._attr_unique_id = f"{hub.entry_id}_{device.device_id}_{key}"
        if meta:
            self._attr_device_class = meta.device_class
            self._attr_state_class = meta.state_class
            self._attr_native_unit_of_measurement = meta.unit
            self._attr_entity_category = meta.entity_category
            self._attr_icon = meta.icon
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, f"{hub.entry_id}_{device.device_id}")},
            via_device=(DOMAIN, hub.entry_id),
            name=device.device_id,
            manufacturer=device.module,
            model=f"{device.model} (P{device.protocol_id})",
        )

    @property
    def native_value(self) -> Any:
        dev = self._hub.devices.get(self._device_id)
        if dev is None:
            return None
        return dev.readings.get(self._key)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        dev = self._hub.devices.get(self._device_id)
        if dev is None:
            return {}
        attrs: dict[str, Any] = {"protocol_id": dev.protocol_id, "module": dev.module}
        if "channel" in dev.readings:
            attrs["channel"] = dev.readings["channel"]
        return attrs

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
