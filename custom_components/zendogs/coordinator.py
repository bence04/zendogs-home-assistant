"""Data update coordinator for ZenDogs."""

from __future__ import annotations

from dataclasses import dataclass, field, replace
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import device_registry as dr, issue_registry as ir
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import (
    TokenInfo,
    ZenDogsApiClient,
    ZenDogsApiError,
    ZenDogsAuthError,
    ZenDogsHibernatedError,
    ZenDogsHub,
    ZenDogsNotFoundError,
    ZenDogsRateLimitError,
    ZenDogsScopeError,
    ZenDogsSensor,
)
from .const import (
    DOMAIN,
    MANUFACTURER,
    MAX_RETRY_AFTER,
    MODEL_HUB,
    MODEL_THERMOMETER,
    UPDATE_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

# Home Assistant 2026.8 links devices by device id (via_device_id) and
# deprecates the identifier tuple (via_device); older releases only know the
# tuple. Keep both until the minimum supported version is 2026.8.
_VIA_DEVICE_ID = hasattr(dr.DeviceRegistry, "async_get_device_by_identifier")

type ZenDogsConfigEntry = ConfigEntry[ZenDogsRuntimeData]


@dataclass(slots=True)
class ZenDogsRuntimeData:
    """Objects that live as long as the config entry is loaded."""

    client: ZenDogsApiClient
    coordinator: ZenDogsCoordinator
    token: TokenInfo


@dataclass(slots=True)
class ZenDogsData:
    """One snapshot of the account, indexed for entity lookups."""

    hubs: dict[str, ZenDogsHub] = field(default_factory=dict)
    sensors: dict[str, ZenDogsSensor] = field(default_factory=dict)
    sensor_hub: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_hubs(cls, hubs: list[ZenDogsHub]) -> ZenDogsData:
        """Build the snapshot from the /hubs response."""
        data = cls()
        for hub in hubs:
            data.hubs[hub.hub_id] = hub
            for sensor in hub.sensors:
                data.sensors[sensor.sensor_id] = sensor
                data.sensor_hub[sensor.sensor_id] = hub.hub_id
        return data


def hibernated_issue_id(entry: ConfigEntry) -> str:
    """Return the repair issue id for a paused subscription."""
    return f"hibernated_{entry.entry_id}"


@callback
def async_set_hibernated_issue(
    hass: HomeAssistant, entry: ConfigEntry, active: bool
) -> None:
    """Create or delete the 'subscription paused' repair issue."""
    issue_id = hibernated_issue_id(entry)
    if not active:
        ir.async_delete_issue(hass, DOMAIN, issue_id)
        return
    ir.async_create_issue(
        hass,
        DOMAIN,
        issue_id,
        is_fixable=False,
        severity=ir.IssueSeverity.WARNING,
        translation_key="hibernated",
        translation_placeholders={"entry_title": entry.title},
    )


def retry_delay(retry_after: float | None) -> float:
    """Seconds to wait after a 429: honour Retry-After, never below the poll interval."""
    interval = UPDATE_INTERVAL.total_seconds()
    if retry_after is None:
        return interval
    return min(max(retry_after, interval), MAX_RETRY_AFTER)


class ZenDogsCoordinator(DataUpdateCoordinator[ZenDogsData]):
    """Polls GET /hubs every 60 seconds."""

    config_entry: ZenDogsConfigEntry

    def __init__(
        self, hass: HomeAssistant, entry: ZenDogsConfigEntry, client: ZenDogsApiClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
        )
        self.client = client

    async def _async_update_data(self) -> ZenDogsData:
        try:
            hubs = await self.client.async_get_hubs()
        except (ZenDogsAuthError, ZenDogsScopeError) as err:
            _LOGGER.warning("ZenDogs rejected the access token (%s)", err.code)
            raise ConfigEntryAuthFailed(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except ZenDogsHibernatedError as err:
            async_set_hibernated_issue(self.hass, self.config_entry, True)
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="hibernated"
            ) from err
        except ZenDogsRateLimitError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="rate_limited",
                retry_after=retry_delay(err.retry_after),
            ) from err
        except ZenDogsNotFoundError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN, translation_key="api_unavailable"
            ) from err
        except ZenDogsApiError as err:
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err

        async_set_hibernated_issue(self.hass, self.config_entry, False)
        data = ZenDogsData.from_hubs(hubs)
        self._async_sync_devices(data)
        return data

    @callback
    def _async_sync_devices(self, data: ZenDogsData) -> None:
        """Create/refresh one device per hub and thermometer; remove the gone ones.

        Runs before entities are added, so a thermometer's hub device always
        exists when the thermometer links to it.
        """
        dev_reg = dr.async_get(self.hass)
        entry_id = self.config_entry.entry_id
        hub_device_ids: dict[str, str] = {}
        for hub in data.hubs.values():
            device = dev_reg.async_get_or_create(
                config_entry_id=entry_id,
                identifiers={(DOMAIN, hub.hub_id)},
                manufacturer=MANUFACTURER,
                model=MODEL_HUB,
                name=hub.name or MODEL_HUB,
            )
            hub_device_ids[hub.hub_id] = device.id
        for sensor in data.sensors.values():
            hub_id = data.sensor_hub[sensor.sensor_id]
            via: dict[str, Any] = (
                {"via_device_id": hub_device_ids[hub_id]}
                if _VIA_DEVICE_ID
                else {"via_device": (DOMAIN, hub_id)}
            )
            dev_reg.async_get_or_create(
                config_entry_id=entry_id,
                identifiers={(DOMAIN, sensor.sensor_id)},
                manufacturer=MANUFACTURER,
                model=MODEL_THERMOMETER,
                name=sensor.name or MODEL_THERMOMETER,
                **via,
            )

        current = {(DOMAIN, ident) for ident in (*data.hubs, *data.sensors)}
        for device in dr.async_entries_for_config_entry(dev_reg, entry_id):
            if not device.identifiers & current:
                _LOGGER.debug(
                    "Removing ZenDogs device %s, no longer reported", device.id
                )
                dev_reg.async_update_device(device.id, remove_config_entry_id=entry_id)

    @callback
    def async_set_dog_in_car(self, hub_id: str, dog_in_car: bool) -> None:
        """Apply a confirmed dog-in-car value before the next poll arrives."""
        if self.data is None or (hub := self.data.hubs.get(hub_id)) is None:
            return
        self.data.hubs[hub_id] = replace(hub, dog_in_car=dog_in_car)
        self.async_update_listeners()
