"""Tests for the ZenDogs config flow."""

from __future__ import annotations

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.zendogs.const import (
    CONF_BASE_URL,
    DEFAULT_BASE_URL,
    DOMAIN,
    STAGING_BASE_URL,
)

from .conftest import ACCOUNT_ID, OTHER_TOKEN, TOKEN, FakeZenDogsApi


@pytest.fixture(autouse=True)
def mock_setup_entry() -> Generator[AsyncMock]:
    """Do not set up the integration after the flow creates the entry."""
    with patch(
        "custom_components.zendogs.async_setup_entry", return_value=True
    ) as mock:
        yield mock


async def _start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )


async def test_user_flow_success(hass: HomeAssistant, fake_api: FakeZenDogsApi) -> None:
    """A valid token creates an entry keyed by the account id."""
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    # The API URL sits in a collapsed "advanced" section.
    assert "advanced" in result["data_schema"].schema

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: f"  {TOKEN}  ", "advanced": {}}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "ZenDogs"
    assert result["data"] == {CONF_API_TOKEN: TOKEN, CONF_BASE_URL: DEFAULT_BASE_URL}
    assert result["result"].unique_id == ACCOUNT_ID
    # Token checked, then the hubs list read.
    assert len(fake_api.calls("get", "/api/integrations/v1/token")) == 1
    assert len(fake_api.calls("get", "/api/integrations/v1/hubs")) == 1
    headers = fake_api.calls("get", "/token")[0][3]
    assert headers["Authorization"] == f"Bearer {TOKEN}"


async def test_user_flow_staging_url(hass: HomeAssistant, aioclient_mock) -> None:
    """The advanced section can point the API URL at staging."""
    fake = FakeZenDogsApi(
        aioclient_mock, base=f"{STAGING_BASE_URL}/api/integrations/v1"
    )
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_API_TOKEN: TOKEN, "advanced": {CONF_BASE_URL: f"{STAGING_BASE_URL}/"}},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["data"][CONF_BASE_URL] == STAGING_BASE_URL
    assert len(fake.calls("get", "/token")) == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://api.zendogs.app",
        "https://",
        "not a url",
        "https://[::1",
        "https://a.b/?x=1",
    ],
)
async def test_user_flow_rejects_bad_url(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, url: str
) -> None:
    """Only https URLs are accepted; the token is never sent elsewhere."""
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_API_TOKEN: TOKEN, "advanced": {CONF_BASE_URL: url}},
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": "invalid_url"}
    assert fake_api.mocker.call_count == 0


@pytest.mark.parametrize(
    ("route", "status", "code", "error"),
    [
        ("token", 401, "tokenInvalid", "invalid_auth"),
        ("hubs", 403, "scopeRequired", "invalid_auth"),
        ("hubs", 403, "integrationHibernated", "hibernated"),
        ("token", 403, "integrationHibernated", "hibernated"),
        ("token", 404, "Cannot GET /api/integrations/v1/token", "cannot_connect"),
        ("token", 429, "rateLimited", "cannot_connect"),
        ("hubs", 500, "Internal server error", "cannot_connect"),
        ("token", 418, "teapot", "unknown"),
    ],
)
async def test_user_flow_errors(
    hass: HomeAssistant,
    fake_api: FakeZenDogsApi,
    route: str,
    status: int,
    code: str,
    error: str,
) -> None:
    """API errors map to form errors and the flow can recover."""
    fake_api.fail(route, status, code)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: TOKEN, "advanced": {}}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}

    fake_api.recover()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: TOKEN, "advanced": {}}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_user_flow_network_error(hass: HomeAssistant, fake_api) -> None:
    """A network error is cannot_connect."""
    fake_api.raise_exc("token", aiohttp.ClientConnectionError())
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: TOKEN, "advanced": {}}
    )
    assert result["errors"] == {"base": "cannot_connect"}


async def test_user_flow_unexpected_exception(hass: HomeAssistant) -> None:
    """Anything unexpected is unknown."""
    with patch(
        "custom_components.zendogs.config_flow.ZenDogsApiClient.async_get_token_info",
        side_effect=RuntimeError("boom"),
    ):
        result = await _start(hass)
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_TOKEN: TOKEN, "advanced": {}}
        )
    assert result["errors"] == {"base": "unknown"}


async def test_user_flow_already_configured(
    hass: HomeAssistant, fake_api, config_entry: MockConfigEntry
) -> None:
    """The same account cannot be added twice."""
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: OTHER_TOKEN, "advanced": {}}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth_flow(
    hass: HomeAssistant, fake_api, config_entry: MockConfigEntry
) -> None:
    """A new token for the same account replaces the old one."""
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    assert list(result["data_schema"].schema) == [CONF_API_TOKEN]

    fake_api.fail("token", 401, "tokenInvalid")
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: OTHER_TOKEN}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    fake_api.recover()
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: OTHER_TOKEN}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_API_TOKEN] == OTHER_TOKEN
    assert config_entry.data[CONF_BASE_URL] == DEFAULT_BASE_URL


async def test_reauth_flow_wrong_account(
    hass: HomeAssistant, fake_api, config_entry: MockConfigEntry
) -> None:
    """A token of another account is refused and the old token kept."""
    fake_api.token["accountId"] = "account-test-2"
    result = await config_entry.start_reauth_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_TOKEN: OTHER_TOKEN}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert config_entry.data[CONF_API_TOKEN] == TOKEN


async def test_reconfigure_flow(
    hass: HomeAssistant, aioclient_mock, config_entry: MockConfigEntry
) -> None:
    """Reconfigure can switch token and API URL for the same account."""
    FakeZenDogsApi(aioclient_mock, base=f"{STAGING_BASE_URL}/api/integrations/v1")
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_API_TOKEN: OTHER_TOKEN, "advanced": {CONF_BASE_URL: STAGING_BASE_URL}},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data == {
        CONF_API_TOKEN: OTHER_TOKEN,
        CONF_BASE_URL: STAGING_BASE_URL,
    }


async def test_reconfigure_flow_errors(
    hass: HomeAssistant, fake_api: FakeZenDogsApi, config_entry: MockConfigEntry
) -> None:
    """Reconfigure validates the URL and refuses another account."""
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_API_TOKEN: OTHER_TOKEN, "advanced": {CONF_BASE_URL: "http://x"}},
    )
    assert result["errors"] == {"base": "invalid_url"}

    fake_api.token["accountId"] = "account-test-2"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_API_TOKEN: OTHER_TOKEN, "advanced": {CONF_BASE_URL: DEFAULT_BASE_URL}},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "wrong_account"
    assert config_entry.data[CONF_API_TOKEN] == TOKEN
