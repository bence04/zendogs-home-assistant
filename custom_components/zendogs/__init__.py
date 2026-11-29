"""The ZenDogs integration."""

from __future__ import annotations

import logging

from homeassistant.const import CONF_API_TOKEN, Platform
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import (
    ZenDogsApiClient,
    ZenDogsApiError,
    ZenDogsAuthError,
    ZenDogsHibernatedError,
    ZenDogsScopeError,
)
from .const import CONF_BASE_URL, DEFAULT_BASE_URL, DOMAIN, SCOPE_DOG_IN_CAR
from .coordinator import (
    ZenDogsConfigEntry,
    ZenDogsCoordinator,
    ZenDogsRuntimeData,
    async_set_hibernated_issue,
)

_LOGGER = logging.getLogger(__name__)

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.SENSOR, Platform.SWITCH]


async def async_setup_entry(hass: HomeAssistant, entry: ZenDogsConfigEntry) -> bool:
    """Set up ZenDogs from a config entry."""
    client = ZenDogsApiClient(
        async_get_clientsession(hass),
        entry.data[CONF_API_TOKEN],
        entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL),
    )
    try:
        token = await client.async_get_token_info()
    except (ZenDogsAuthError, ZenDogsScopeError) as err:
        _LOGGER.warning("ZenDogs rejected the access token (%s)", err.code)
        raise ConfigEntryAuthFailed(
            translation_domain=DOMAIN, translation_key="auth_failed"
        ) from err
    except ZenDogsHibernatedError as err:
        async_set_hibernated_issue(hass, entry, True)
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN, translation_key="hibernated"
        ) from err
    except ZenDogsApiError as err:
        raise ConfigEntryNotReady(
            translation_domain=DOMAIN,
            translation_key="update_failed",
            translation_placeholders={"error": str(err)},
        ) from err

    coordinator = ZenDogsCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = ZenDogsRuntimeData(
        client=client, coordinator=coordinator, token=token
    )

    # The dog-in-car flag is a switch with the dog_in_car scope and a read-only
    # binary sensor without it. Drop the other one if the token's scopes changed.
    stale_platform = (
        Platform.BINARY_SENSOR if SCOPE_DOG_IN_CAR in token.scopes else Platform.SWITCH
    )
    ent_reg = er.async_get(hass)
    for hub_id in coordinator.data.hubs:
        if entity_id := ent_reg.async_get_entity_id(
            stale_platform, DOMAIN, f"{hub_id}_dog_in_car"
        ):
            ent_reg.async_remove(entity_id)

    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: ZenDogsConfigEntry) -> bool:
    """Unload a config entry."""
    async_set_hibernated_issue(hass, entry, False)
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
