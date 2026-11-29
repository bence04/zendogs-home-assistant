"""Fixtures for ZenDogs tests. All data here is synthetic."""

from __future__ import annotations

from collections.abc import Generator
from datetime import timedelta
import json
from pathlib import Path
import re
from typing import Any

from freezegun.api import FrozenDateTimeFactory
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import (
    AiohttpClientMocker,
    AiohttpClientMockResponse,
)

from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr, entity_registry as er

from custom_components.zendogs.const import CONF_BASE_URL, DEFAULT_BASE_URL, DOMAIN

TOKEN = "zdpat_test_0000000000000000000000000000000000000"
OTHER_TOKEN = "zdpat_test_1111111111111111111111111111111111111"
ACCOUNT_ID = "account-test-1"
API = f"{DEFAULT_BASE_URL}/api/integrations/v1"

FIXTURES = Path(__file__).parent / "fixtures"


def load_fixture(name: str) -> Any:
    """Load a JSON fixture (fresh copy every time)."""
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


class FakeZenDogsApi:
    """A tiny stateful stand-in for /api/integrations/v1 on top of aioclient_mock."""

    def __init__(self, mocker: AiohttpClientMocker, base: str = API) -> None:
        """Register the routes."""
        self.mocker = mocker
        self.base = base
        self.token: dict[str, Any] = load_fixture("token.json")
        self.hubs: dict[str, Any] = load_fixture("hubs.json")
        # route -> (status, body, headers) or an exception instance
        self.failures: dict[str, Any] = {}
        mocker.get(f"{base}/token", side_effect=self._handler("token"))
        mocker.get(f"{base}/hubs", side_effect=self._handler("hubs"))
        mocker.put(
            re.compile(rf"^{re.escape(base)}/hubs/[^/]+/in-car$"),
            side_effect=self._handler("in_car"),
        )

    def fail(
        self,
        route: str,
        status: int,
        code: str | None = None,
        headers: dict[str, str] | None = None,
        *,
        framework: bool = False,
    ) -> None:
        """Make a route answer with an error.

        Default is the integrations API shape {"error", "status"}; framework=True
        uses the framework shape {"statusCode", "message", "error"} (e.g. the
        per-IP throttler).
        """
        body: dict[str, Any] = (
            {"statusCode": status, "message": code or "error", "error": "Error"}
            if framework
            else {"error": code or "error", "status": status}
        )
        self.failures[route] = (status, body, headers)

    def raise_exc(self, route: str, exc: Exception) -> None:
        """Make a route raise a client exception."""
        self.failures[route] = exc

    def recover(self, route: str | None = None) -> None:
        """Clear failures (one route or all)."""
        if route is None:
            self.failures.clear()
        else:
            self.failures.pop(route, None)

    def hub(self, hub_id: str) -> dict[str, Any]:
        """Return the mutable fixture dict of a hub."""
        return next(h for h in self.hubs["hubs"] if h["hubId"] == hub_id)

    def calls(self, method: str, path: str) -> list[tuple[Any, ...]]:
        """Return recorded calls for a method and path suffix."""
        return [
            call
            for call in self.mocker.mock_calls
            if call[0].lower() == method.lower() and str(call[1]).endswith(path)
        ]

    def _handler(self, route: str):
        async def handle(method: str, url: Any, data: Any) -> AiohttpClientMockResponse:
            failure = self.failures.get(route)
            if isinstance(failure, Exception):
                return AiohttpClientMockResponse(method, url, exc=failure)
            if failure is not None:
                status, body, headers = failure
                return AiohttpClientMockResponse(
                    method, url, status=status, json=body, headers=headers
                )
            if route == "token":
                return AiohttpClientMockResponse(method, url, json=self.token)
            if route == "hubs":
                return AiohttpClientMockResponse(method, url, json=self.hubs)
            hub_id = str(url).rsplit("/", 2)[-2]
            hub = self.hub(hub_id)
            changed = hub["dogInCar"] != data["dogInCar"]
            hub["dogInCar"] = data["dogInCar"]
            return AiohttpClientMockResponse(
                method,
                url,
                json={
                    "dogInCar": hub["dogInCar"],
                    "changed": changed,
                    "quietHoursActive": False,
                    "quietHoursUntil": None,
                },
            )

        return handle


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(
    enable_custom_integrations: None,
) -> Generator[None]:
    """Enable custom integrations in every test."""
    yield


@pytest.fixture
def fake_api(aioclient_mock: AiohttpClientMocker) -> FakeZenDogsApi:
    """Return the fake ZenDogs API."""
    return FakeZenDogsApi(aioclient_mock)


@pytest.fixture
def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """Return a ZenDogs config entry added to hass."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="ZenDogs",
        unique_id=ACCOUNT_ID,
        data={CONF_API_TOKEN: TOKEN, CONF_BASE_URL: DEFAULT_BASE_URL},
    )
    entry.add_to_hass(hass)
    return entry


async def setup_entry(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    """Set up the integration."""
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


async def advance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float
) -> None:
    """Move time forward and let scheduled refreshes run."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def entity_id(hass: HomeAssistant, platform: str, unique_id: str) -> str | None:
    """Look up an entity id by unique id."""
    return er.async_get(hass).async_get_entity_id(platform, DOMAIN, unique_id)


def state(hass: HomeAssistant, platform: str, unique_id: str):
    """Return the state object of an entity by unique id."""
    eid = entity_id(hass, platform, unique_id)
    assert eid is not None, f"{platform} {unique_id} not registered"
    return hass.states.get(eid)


def get_device(
    hass: HomeAssistant, entry: MockConfigEntry, ident: str
) -> dr.DeviceEntry | None:
    """Return this entry's device for a hub or thermometer id (any HA version)."""
    dev_reg = dr.async_get(hass)
    if hasattr(dev_reg, "async_get_device_by_identifier"):
        return dev_reg.async_get_device_by_identifier((DOMAIN, ident), entry.entry_id)
    return dev_reg.async_get_device(identifiers={(DOMAIN, ident)})
