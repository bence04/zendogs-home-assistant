"""Dog-in-car switch for ZenDogs hubs (needs a token with the dog_in_car scope)."""

from __future__ import annotations

import logging
from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .api import (
    ZenDogsApiError,
    ZenDogsAuthError,
    ZenDogsHibernatedError,
    ZenDogsNotFoundError,
    ZenDogsRateLimitError,
    ZenDogsScopeError,
)
from .binary_sensor import dog_in_car_attributes
from .const import DOMAIN, SCOPE_DOG_IN_CAR
from .coordinator import ZenDogsConfigEntry, ZenDogsCoordinator
from .entity import ZenDogsHubEntity, async_track_devices

_LOGGER = logging.getLogger(__name__)

# One write at a time; the API allows 10 writes per minute per token.
PARALLEL_UPDATES = 1


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ZenDogsConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the dog-in-car switches when the token may change the flag."""
    if SCOPE_DOG_IN_CAR not in entry.runtime_data.token.scopes:
        return
    coordinator = entry.runtime_data.coordinator
    async_track_devices(
        coordinator,
        entry,
        async_add_entities,
        lambda hub_id: [ZenDogsDogInCarSwitch(coordinator, hub_id)],
    )


class ZenDogsDogInCarSwitch(ZenDogsHubEntity, SwitchEntity):
    """Tells ZenDogs whether the dog is in the car.

    The flag only changes alerting when the owner chose the
    "only when the dog is in the car" (in_car_only) notification mode.
    """

    _attr_translation_key = "dog_in_car"

    def __init__(self, coordinator: ZenDogsCoordinator, hub_id: str) -> None:
        """Initialize the switch."""
        super().__init__(coordinator, hub_id, "dog_in_car")

    @property
    def is_on(self) -> bool | None:
        """Return whether the dog is in the car."""
        hub = self.hub
        return None if hub is None else hub.dog_in_car

    @property
    def available(self) -> bool:
        """Server-side flag: stays available while the hub is offline."""
        return self._device_available(requires_online=False)

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Return the owner's notification mode."""
        hub = self.hub
        return None if hub is None else dog_in_car_attributes(hub)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Mark the dog as in the car."""
        await self._async_set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Mark the dog as out of the car."""
        await self._async_set(False)

    async def _async_set(self, dog_in_car: bool) -> None:
        try:
            result = await self.coordinator.client.async_set_dog_in_car(
                self.hub_id, dog_in_car
            )
        except ZenDogsScopeError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="scope_required"
            ) from err
        except ZenDogsAuthError as err:
            _LOGGER.warning("ZenDogs rejected the access token (%s)", err.code)
            self.coordinator.config_entry.async_start_reauth(self.hass)
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="auth_failed"
            ) from err
        except ZenDogsHibernatedError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="hibernated"
            ) from err
        except ZenDogsRateLimitError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN, translation_key="rate_limited"
            ) from err
        except ZenDogsNotFoundError as err:
            # hubNoState: the hub never reported, so there is nothing to switch yet.
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="hub_no_state"
                if err.code == "hubNoState"
                else "hub_not_found",
            ) from err
        except ZenDogsApiError as err:
            raise HomeAssistantError(
                translation_domain=DOMAIN,
                translation_key="update_failed",
                translation_placeholders={"error": str(err)},
            ) from err

        self.coordinator.async_set_dog_in_car(self.hub_id, result.dog_in_car)
        await self.coordinator.async_request_refresh()
