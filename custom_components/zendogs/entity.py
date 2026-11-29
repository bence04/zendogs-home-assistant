"""Base entities for ZenDogs hubs (Központ) and thermometers (hőmérő)."""

from __future__ import annotations

from collections.abc import Callable, Iterable

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .api import ZenDogsHub, ZenDogsSensor
from .const import DOMAIN
from .coordinator import ZenDogsConfigEntry, ZenDogsCoordinator


class ZenDogsHubEntity(CoordinatorEntity[ZenDogsCoordinator]):
    """An entity that belongs to a hub device."""

    _attr_has_entity_name = True

    def __init__(self, coordinator: ZenDogsCoordinator, hub_id: str, key: str) -> None:
        """Initialize the entity for one hub."""
        super().__init__(coordinator)
        self.hub_id = hub_id
        self._attr_unique_id = f"{hub_id}_{key}"
        # The coordinator registers the device (name, model) before entities.
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, hub_id)})

    @property
    def hub(self) -> ZenDogsHub | None:
        """Return the latest data of this hub, None if it is gone."""
        return self.coordinator.data.hubs.get(self.hub_id)

    def _device_available(self, requires_online: bool) -> bool:
        hub = self.hub
        return (
            super().available
            and hub is not None
            and (hub.is_online or not requires_online)
        )


class ZenDogsThermometerEntity(CoordinatorEntity[ZenDogsCoordinator]):
    """An entity that belongs to a thermometer device."""

    _attr_has_entity_name = True

    def __init__(
        self, coordinator: ZenDogsCoordinator, sensor_id: str, key: str
    ) -> None:
        """Initialize the entity for one thermometer."""
        super().__init__(coordinator)
        self.sensor_id = sensor_id
        self._attr_unique_id = f"{sensor_id}_{key}"
        # The coordinator registers the device and its hub link before entities.
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, sensor_id)})

    @property
    def thermometer(self) -> ZenDogsSensor | None:
        """Return the latest data of this thermometer, None if it is gone."""
        return self.coordinator.data.sensors.get(self.sensor_id)

    def _device_available(self, requires_online: bool) -> bool:
        sensor = self.thermometer
        return (
            super().available
            and sensor is not None
            and (sensor.is_online or not requires_online)
        )


@callback
def async_track_devices(
    coordinator: ZenDogsCoordinator,
    entry: ZenDogsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
    hub_entities: Callable[[str], Iterable[Entity]],
    thermometer_entities: Callable[[str], Iterable[Entity]] | None = None,
) -> None:
    """Add entities for hubs and thermometers now and whenever new ones appear."""
    known_hubs: set[str] = set()
    known_sensors: set[str] = set()

    @callback
    def _async_check() -> None:
        data = coordinator.data
        if data is None:
            return
        new: list[Entity] = []
        for hub_id in data.hubs.keys() - known_hubs:
            new.extend(hub_entities(hub_id))
        if thermometer_entities is not None:
            for sensor_id in data.sensors.keys() - known_sensors:
                new.extend(thermometer_entities(sensor_id))
        # Forget what disappeared so it is added again if it comes back; the
        # coordinator removes the stale device (and its entities) meanwhile.
        known_hubs.clear()
        known_hubs.update(data.hubs)
        known_sensors.clear()
        known_sensors.update(data.sensors)
        if new:
            async_add_entities(new)

    _async_check()
    entry.async_on_unload(coordinator.async_add_listener(_async_check))
