"""Binary sensors for ZenDogs hubs (Központ) and thermometers (hőmérő)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import ZenDogsHub, ZenDogsSensor
from .const import SCOPE_DOG_IN_CAR
from .coordinator import ZenDogsConfigEntry, ZenDogsCoordinator
from .entity import ZenDogsHubEntity, ZenDogsThermometerEntity, async_track_devices

# Coordinator based, no polling per entity.
PARALLEL_UPDATES = 0


@dataclass(frozen=True, kw_only=True)
class ZenDogsHubBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a hub binary sensor."""

    value_fn: Callable[[ZenDogsHub], bool | None]
    requires_online: bool = True
    attributes_fn: Callable[[ZenDogsHub], dict[str, Any]] | None = None


@dataclass(frozen=True, kw_only=True)
class ZenDogsThermometerBinarySensorDescription(BinarySensorEntityDescription):
    """Describes a thermometer binary sensor."""

    value_fn: Callable[[ZenDogsSensor], bool | None]
    requires_online: bool = True


def dog_in_car_attributes(hub: ZenDogsHub) -> dict[str, Any]:
    """Attributes of the dog-in-car entity (switch or binary sensor)."""
    return {"notification_type": hub.notification_type}


HUB_CHARGING = ZenDogsHubBinarySensorDescription(
    key="charging",
    device_class=BinarySensorDeviceClass.BATTERY_CHARGING,
    value_fn=lambda h: h.charging,
)
HUB_ONLINE = ZenDogsHubBinarySensorDescription(
    key="online",
    device_class=BinarySensorDeviceClass.CONNECTIVITY,
    value_fn=lambda h: h.is_online,
    requires_online=False,
)
# Read-only variant, used when the token has no dog_in_car scope.
HUB_DOG_IN_CAR = ZenDogsHubBinarySensorDescription(
    key="dog_in_car",
    translation_key="dog_in_car",
    value_fn=lambda h: h.dog_in_car,
    # Server-side flag: readable while the hub is offline.
    requires_online=False,
    attributes_fn=dog_in_car_attributes,
)
THERMOMETER_ONLINE = ZenDogsThermometerBinarySensorDescription(
    key="online",
    device_class=BinarySensorDeviceClass.CONNECTIVITY,
    value_fn=lambda s: s.is_online,
    requires_online=False,
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZenDogsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up ZenDogs binary sensors."""
    coordinator = entry.runtime_data.coordinator
    hub_descriptions = [HUB_CHARGING, HUB_ONLINE]
    if SCOPE_DOG_IN_CAR not in entry.runtime_data.token.scopes:
        hub_descriptions.append(HUB_DOG_IN_CAR)

    def hub_entities(hub_id: str) -> list[Entity]:
        return [
            ZenDogsHubBinarySensor(coordinator, hub_id, d) for d in hub_descriptions
        ]

    def thermometer_entities(sensor_id: str) -> list[Entity]:
        return [
            ZenDogsThermometerBinarySensor(coordinator, sensor_id, THERMOMETER_ONLINE)
        ]

    async_track_devices(
        coordinator, entry, async_add_entities, hub_entities, thermometer_entities
    )


class ZenDogsHubBinarySensor(ZenDogsHubEntity, BinarySensorEntity):
    """A binary sensor of a hub."""

    entity_description: ZenDogsHubBinarySensorDescription

    def __init__(
        self,
        coordinator: ZenDogsCoordinator,
        hub_id: str,
        description: ZenDogsHubBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, hub_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the state; None when unknown."""
        hub = self.hub
        return None if hub is None else self.entity_description.value_fn(hub)

    @property
    def available(self) -> bool:
        """Unavailable when the hub is offline (unless exempt) or the value is unknown."""
        return (
            self._device_available(self.entity_description.requires_online)
            and self.is_on is not None
        )

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return extra attributes, if any."""
        hub = self.hub
        if hub is None or self.entity_description.attributes_fn is None:
            return None
        return self.entity_description.attributes_fn(hub)


class ZenDogsThermometerBinarySensor(ZenDogsThermometerEntity, BinarySensorEntity):
    """A binary sensor of a thermometer."""

    entity_description: ZenDogsThermometerBinarySensorDescription

    def __init__(
        self,
        coordinator: ZenDogsCoordinator,
        sensor_id: str,
        description: ZenDogsThermometerBinarySensorDescription,
    ) -> None:
        """Initialize the binary sensor."""
        super().__init__(coordinator, sensor_id, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool | None:
        """Return the state; None when unknown."""
        sensor = self.thermometer
        return None if sensor is None else self.entity_description.value_fn(sensor)

    @property
    def available(self) -> bool:
        """Unavailable when the thermometer is offline (unless exempt) or unknown."""
        return (
            self._device_available(self.entity_description.requires_online)
            and self.is_on is not None
        )
