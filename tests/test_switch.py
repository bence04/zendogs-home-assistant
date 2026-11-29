"""Tests for the dog-in-car switch and its read-only fallback."""

from __future__ import annotations

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.components.switch import DOMAIN as SWITCH_DOMAIN
from homeassistant.const import (
    ATTR_ENTITY_ID,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_OFF,
    STATE_ON,
)
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError

from custom_components.zendogs.const import DOMAIN

from .conftest import TOKEN, FakeZenDogsApi, entity_id, setup_entry, state

IN_CAR_PATH = "/api/integrations/v1/hubs/hub-test-1/in-car"


async def _call(hass: HomeAssistant, service: str, unique_id: str) -> None:
    await hass.services.async_call(
        SWITCH_DOMAIN,
        service,
        {ATTR_ENTITY_ID: entity_id(hass, "switch", unique_id)},
        blocking=True,
    )


async def test_switch_turn_off_and_on(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """turn_off/turn_on send the exact PUT body and update the state."""
    await setup_entry(hass, config_entry)
    switch = state(hass, "switch", "hub-test-1_dog_in_car")
    assert switch.state == STATE_ON
    assert switch.attributes["notification_type"] == "in_car_only"
    # Without the dog_in_car scope this would be a binary sensor instead.
    assert entity_id(hass, "binary_sensor", "hub-test-1_dog_in_car") is None

    await _call(hass, SERVICE_TURN_OFF, "hub-test-1_dog_in_car")
    puts = fake_api.calls("put", IN_CAR_PATH)
    assert len(puts) == 1
    _method, _url, data, headers = puts[0]
    assert data == {"dogInCar": False}
    assert headers["Authorization"] == f"Bearer {TOKEN}"
    assert state(hass, "switch", "hub-test-1_dog_in_car").state == STATE_OFF

    await _call(hass, SERVICE_TURN_ON, "hub-test-1_dog_in_car")
    puts = fake_api.calls("put", IN_CAR_PATH)
    assert [call[2] for call in puts] == [{"dogInCar": False}, {"dogInCar": True}]
    assert state(hass, "switch", "hub-test-1_dog_in_car").state == STATE_ON


async def test_switch_state_from_put_response(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """The state follows what the server confirmed, even before the refresh."""
    await setup_entry(hass, config_entry)
    coordinator = config_entry.runtime_data.coordinator
    coordinator.async_set_dog_in_car("hub-test-2", True)
    assert state(hass, "switch", "hub-test-2_dog_in_car").state == STATE_ON
    # Unknown hubs are ignored.
    coordinator.async_set_dog_in_car("hub-missing", True)


@pytest.mark.parametrize(
    ("status", "code", "translation_key"),
    [
        (403, "scopeRequired", "scope_required"),
        (403, "integrationHibernated", "hibernated"),
        (404, "hubNotFound", "hub_not_found"),
        (404, "hubNoState", "hub_no_state"),
        (429, "rateLimited", "rate_limited"),
        (500, "boom", "update_failed"),
    ],
)
async def test_switch_errors(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    status: int,
    code: str,
    translation_key: str,
) -> None:
    """Errors surface as translated HomeAssistantError, the state stays."""
    await setup_entry(hass, config_entry)
    fake_api.fail("in_car", status, code)
    with pytest.raises(HomeAssistantError) as exc_info:
        await _call(hass, SERVICE_TURN_OFF, "hub-test-1_dog_in_car")
    assert exc_info.value.translation_domain == DOMAIN
    assert exc_info.value.translation_key == translation_key
    assert state(hass, "switch", "hub-test-1_dog_in_car").state == STATE_ON


async def test_switch_auth_error_starts_reauth(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """A rejected token on write asks for a new token."""
    await setup_entry(hass, config_entry)
    fake_api.fail("in_car", 401, "tokenInvalid")
    with pytest.raises(HomeAssistantError):
        await _call(hass, SERVICE_TURN_ON, "hub-test-1_dog_in_car")
    await hass.async_block_till_done()
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == ["reauth"]


async def test_read_only_token_gets_binary_sensor(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """Without the dog_in_car scope the flag is a read-only binary sensor."""
    fake_api.token["scopes"] = ["read"]
    await setup_entry(hass, config_entry)

    assert entity_id(hass, "switch", "hub-test-1_dog_in_car") is None
    flag = state(hass, "binary_sensor", "hub-test-1_dog_in_car")
    assert flag.state == STATE_ON
    assert flag.attributes["notification_type"] == "in_car_only"
    assert state(hass, "binary_sensor", "hub-test-2_dog_in_car").state == STATE_OFF


async def test_scope_change_removes_stale_entity(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """After a token change the old switch/binary sensor is cleaned up."""
    fake_api.token["scopes"] = ["read"]
    await setup_entry(hass, config_entry)
    assert entity_id(hass, "binary_sensor", "hub-test-1_dog_in_car") is not None

    fake_api.token["scopes"] = ["read", "dog_in_car"]
    assert await hass.config_entries.async_reload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert entity_id(hass, "binary_sensor", "hub-test-1_dog_in_car") is None
    assert state(hass, "switch", "hub-test-1_dog_in_car").state == STATE_ON
