"""Sensors for ZenDogs hubs (Központ) and thermometers (hőmérő)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import ZenDogsHub, ZenDogsSensor
from .coordinator import ZenDogsConfigEntry, ZenDogsCoordinator
from .entity import ZenDogsHubEntity, ZenDogsThermometerEntity, async_track_devices

# Coordinator based, no polling per entity.
PARALLEL_UPDATES = 0

type SensorValue = float | datetime | None


@dataclass(frozen=True, kw_only=True)
class ZenDogsHubSensorDescription(SensorEntityDescription):
    """Describes a hub sensor."""

    value_fn: Callable[[ZenDogsHub], SensorValue]
    requires_online: bool = True


@dataclass(frozen=True, kw_only=True)
class ZenDogsThermometerSensorDescription(SensorEntityDescription):
    """Describes a thermometer sensor."""

    value_fn: Callable[[ZenDogsSensor], SensorValue]
    requires_online: bool = True


_TEMPERATURE = {
    "device_class": SensorDeviceClass.TEMPERATURE,
    "native_unit_of_measurement": UnitOfTemperature.CELSIUS,
    "state_class": SensorStateClass.MEASUREMENT,
    "suggested_display_precision": 1,
}
_HUMIDITY = {
    "device_class": SensorDeviceClass.HUMIDITY,
    "native_unit_of_measurement": PERCENTAGE,
    "state_class": SensorStateClass.MEASUREMENT,
    "suggested_display_precision": 0,
}
_BATTERY = {
    "device_class": SensorDeviceClass.BATTERY,
    "native_unit_of_measurement": PERCENTAGE,
    "state_class": SensorStateClass.MEASUREMENT,
    "suggested_display_precision": 0,
}
_LAST_SEEN = {
    "translation_key": "last_seen",
    "device_class": SensorDeviceClass.TIMESTAMP,
    "entity_category": EntityCategory.DIAGNOSTIC,
    # Most useful exactly when the device is offline.
    "requires_online": False,
}

HUB_SENSORS: tuple[ZenDogsHubSensorDescription, ...] = (
    ZenDogsHubSensorDescription(
        key="temperature", value_fn=lambda h: h.hub_temp, **_TEMPERATURE
    ),
    ZenDogsHubSensorDescription(
        key="humidity", value_fn=lambda h: h.hub_humidity, **_HUMIDITY
    ),
    ZenDogsHubSensorDescription(
        key="battery", value_fn=lambda h: h.battery, **_BATTERY
    ),
    ZenDogsHubSensorDescription(
        key="last_seen", value_fn=lambda h: h.last_seen_at, **_LAST_SEEN
    ),
)

THERMOMETER_SENSORS: tuple[ZenDogsThermometerSensorDescription, ...] = (
    ZenDogsThermometerSensorDescription(
        key="temperature", value_fn=lambda s: s.temp, **_TEMPERATURE
    ),
    ZenDogsThermometerSensorDescription(
        key="humidity", value_fn=lambda s: s.humidity, **_HUMIDITY
    ),
    ZenDogsThermometerSensorDescription(
        key="battery", value_fn=lambda s: s.battery, **_BATTERY
    ),
    ZenDogsThermometerSensorDescription(
        key="last_seen", value_fn=lambda s: s.last_seen_at, **_LAST_SEEN
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZenDogsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up ZenDogs sensors."""
    coordinator = entry.runtime_data.coordinator
    async_track_devices(
        coordinator,
        entry,
        async_add_entities,
        lambda hub_id: [ZenDogsHubSensor(coordinator, hub_id, d) for d in HUB_SENSORS],
        lambda sensor_id: [
            ZenDogsThermometerSensor(coordinator, sensor_id, d)
            for d in THERMOMETER_SENSORS
        ],
    )


class ZenDogsHubSensor(ZenDogsHubEntity, SensorEntity):
    """A sensor of a hub."""

    entity_description: ZenDogsHubSensorDescription

    def __init__(
        self,
        coordinator: ZenDogsCoordinator,
        hub_id: str,
        description: ZenDogsHubSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, hub_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> SensorValue:
        """Return the value; None when unknown."""
        hub = self.hub
        return None if hub is None else self.entity_description.value_fn(hub)

    @property
    def available(self) -> bool:
        """Unavailable when the hub is offline or the value is unknown."""
        return (
            self._device_available(self.entity_description.requires_online)
            and self.native_value is not None
        )


class ZenDogsThermometerSensor(ZenDogsThermometerEntity, SensorEntity):
    """A sensor of a thermometer."""

    entity_description: ZenDogsThermometerSensorDescription

    def __init__(
        self,
        coordinator: ZenDogsCoordinator,
        sensor_id: str,
        description: ZenDogsThermometerSensorDescription,
    ) -> None:
        """Initialize the sensor."""
        super().__init__(coordinator, sensor_id, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> SensorValue:
        """Return the value; None when unknown."""
        sensor = self.thermometer
        return None if sensor is None else self.entity_description.value_fn(sensor)

    @property
    def available(self) -> bool:
        """Unavailable when the thermometer is offline or the value is unknown."""
        return (
            self._device_available(self.entity_description.requires_online)
            and self.native_value is not None
        )
