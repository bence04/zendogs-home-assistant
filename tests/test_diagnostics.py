"""Tests for ZenDogs diagnostics."""

from __future__ import annotations

import json

from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.components.diagnostics import (
    get_diagnostics_for_config_entry,
)

from homeassistant.core import HomeAssistant

from custom_components.zendogs.const import DEFAULT_BASE_URL

from .conftest import ACCOUNT_ID, TOKEN, FakeZenDogsApi, setup_entry

REDACTED = "**REDACTED**"


async def test_diagnostics_redacts_secrets(
    hass: HomeAssistant,
    hass_client,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
) -> None:
    """The token, account and identifying names never leave Home Assistant."""
    await setup_entry(hass, config_entry)
    result = await get_diagnostics_for_config_entry(hass, hass_client, config_entry)
    dumped = json.dumps(result)

    assert TOKEN not in dumped
    assert "zdpat_" not in dumped
    assert ACCOUNT_ID not in dumped
    assert "hub-test-1" not in dumped
    assert "sensor-test-1" not in dumped
    assert "Teszt" not in dumped

    assert result["entry"]["data"]["api_token"] == REDACTED
    assert result["entry"]["data"]["base_url"] == DEFAULT_BASE_URL
    assert result["token"]["scopes"] == ["dog_in_car", "read"]
    assert result["last_update_success"] is True
    hub = result["hubs"][0]
    assert hub["hub_id"] == REDACTED
    assert hub["hub_temp"] == 24.5
    assert hub["sensors"][0]["sensor_id"] == REDACTED
    assert hub["sensors"][0]["temp"] == 23.1
