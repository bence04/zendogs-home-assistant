"""Tests for setup, unload and the coordinator of ZenDogs."""

from __future__ import annotations

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.zendogs.const import DOMAIN
from custom_components.zendogs.coordinator import hibernated_issue_id, retry_delay

from .conftest import FakeZenDogsApi, advance, setup_entry, state


async def test_setup_and_unload(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """The entry loads, reads token + hubs once, and unloads."""
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert len(fake_api.calls("get", "/token")) == 1
    assert len(fake_api.calls("get", "/hubs")) == 1

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.NOT_LOADED


async def test_setup_auth_error_starts_reauth(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """A revoked token at startup asks the user for a new one."""
    fake_api.fail("token", 401, "tokenInvalid")
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]


@pytest.mark.parametrize(
    ("route", "status", "code"),
    [
        ("token", 503, "Service Unavailable"),
        ("hubs", 500, "boom"),
        ("hubs", 404, "off"),
    ],
)
async def test_setup_retry_on_server_errors(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    route: str,
    status: int,
    code: str,
) -> None:
    """Server problems (incl. the API switched off) retry later."""
    fake_api.fail(route, status, code)
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


async def test_hibernated_creates_repair_issue(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """A paused subscription shows a repair issue that clears on resume."""
    await setup_entry(hass, config_entry)
    issue_reg = ir.async_get(hass)
    issue_id = hibernated_issue_id(config_entry)

    fake_api.fail("hubs", 403, "integrationHibernated")
    await advance(hass, freezer, 60)
    assert issue_reg.async_get_issue(DOMAIN, issue_id) is not None
    assert state(hass, "sensor", "hub-test-1_battery").state == STATE_UNAVAILABLE

    fake_api.recover()
    await advance(hass, freezer, 60)
    assert issue_reg.async_get_issue(DOMAIN, issue_id) is None
    assert state(hass, "sensor", "hub-test-1_battery").state == "87"


async def test_hibernated_at_setup(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """A paused subscription at startup retries and shows the issue."""
    fake_api.fail("token", 403, "integrationHibernated")
    await setup_entry(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY
    issue = ir.async_get(hass).async_get_issue(
        DOMAIN, hibernated_issue_id(config_entry)
    )
    assert issue is not None
    assert issue.translation_key == "hibernated"


@pytest.mark.parametrize(
    "code", ["tokenInvalid", "accountBanned", "accountDeactivated"]
)
async def test_auth_error_during_polling_starts_reauth(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    code: str,
) -> None:
    """A rejected token while running triggers reauth and logs the code."""
    await setup_entry(hass, config_entry)
    fake_api.fail("hubs", 401, code)
    await advance(hass, freezer, 60)
    flows = hass.config_entries.flow.async_progress_by_handler(DOMAIN)
    assert [flow["context"]["source"] for flow in flows] == [SOURCE_REAUTH]
    assert f"ZenDogs rejected the access token ({code})" in caplog.text


async def test_polls_every_60_seconds(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
) -> None:
    """About every 60 s (Home Assistant adds up to 1 s of jitter)."""
    await setup_entry(hass, config_entry)
    await advance(hass, freezer, 58)
    assert len(fake_api.calls("get", "/hubs")) == 1
    await advance(hass, freezer, 4)
    assert len(fake_api.calls("get", "/hubs")) == 2


@pytest.mark.parametrize(
    ("headers", "framework", "wait"),
    [
        ({"Retry-After": "180"}, False, 180),
        ({"Retry-After": "0"}, True, 60),
        (None, True, 60),
    ],
)
async def test_rate_limit_honours_retry_after(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    config_entry: MockConfigEntry,
    freezer: FrozenDateTimeFactory,
    headers: dict[str, str] | None,
    framework: bool,
    wait: int,
) -> None:
    """After a 429 the next poll waits for Retry-After, never less than 60 s."""
    await setup_entry(hass, config_entry)
    code = "ThrottlerException: Too Many Requests" if framework else "rateLimited"
    fake_api.fail("hubs", 429, code, headers=headers, framework=framework)
    await advance(hass, freezer, 60)
    assert len(fake_api.calls("get", "/hubs")) == 2  # the 429

    fake_api.recover()
    await advance(hass, freezer, wait - 3)
    assert len(fake_api.calls("get", "/hubs")) == 2  # still waiting
    await advance(hass, freezer, 6)
    assert len(fake_api.calls("get", "/hubs")) == 3
    assert state(hass, "sensor", "hub-test-1_battery").state == "87"


def test_retry_delay_bounds() -> None:
    """Retry-After is honoured but never below 60 s nor above an hour."""
    assert retry_delay(None) == 60
    assert retry_delay(0) == 60
    assert retry_delay(5) == 60
    assert retry_delay(180) == 180
    assert retry_delay(10**6) == 3600
