"""Tests for the thin ZenDogs API client."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from email.utils import format_datetime

import pytest

from homeassistant.helpers.aiohttp_client import async_get_clientsession

from custom_components.zendogs.api import (
    ZenDogsApiClient,
    ZenDogsApiError,
    ZenDogsConnectionError,
    ZenDogsNotFoundError,
    ZenDogsRateLimitError,
    _error_code,
    _parse_retry_after,
    parse_hub,
)

from .conftest import API, TOKEN


def test_parse_hub_keeps_unknown_as_none() -> None:
    """null, missing and wrongly typed values become None, never 0."""
    hub = parse_hub(
        {
            "hubId": "hub-test-9",
            "isOnline": True,
            "hubTemp": None,
            "battery": True,
            "charging": "yes",
            "lastSeenAt": "not a date",
            "sensors": [{"name": "no id"}, {"sensorId": "sensor-test-9", "temp": 0}],
            "futureField": 1,
        }
    )
    assert hub is not None
    assert hub.hub_temp is None
    assert hub.hub_humidity is None
    assert hub.battery is None
    assert hub.charging is None
    assert hub.last_seen_at is None
    assert hub.dog_in_car is False
    assert [s.sensor_id for s in hub.sensors] == ["sensor-test-9"]
    assert hub.sensors[0].temp == 0
    assert hub.sensors[0].is_online is False
    assert parse_hub({"name": "no id"}) is None


def test_parse_hub_dates_are_utc() -> None:
    """ISO 8601 strings with Z parse to aware datetimes."""
    hub = parse_hub({"hubId": "hub-test-9", "lastSeenAt": "2026-01-15T10:00:00.000Z"})
    assert hub.last_seen_at == datetime(2026, 1, 15, 10, 0, tzinfo=UTC)


def test_parse_retry_after() -> None:
    """Seconds and HTTP dates are both understood."""
    assert _parse_retry_after("120") == 120
    assert _parse_retry_after("0") == 1
    assert _parse_retry_after(None) is None
    assert _parse_retry_after("soon") is None
    later = format_datetime(datetime.now(UTC) + timedelta(seconds=300), usegmt=True)
    assert 290 <= _parse_retry_after(later) <= 300


async def test_client_errors(aioclient_mock, hass) -> None:
    """Status codes and bodies map to client errors."""
    client = ZenDogsApiClient(
        async_get_clientsession(hass), TOKEN, "https://api.zendogs.app/"
    )

    aioclient_mock.get(
        f"{API}/hubs", status=429, headers={"Retry-After": "30"}, json={}
    )
    with pytest.raises(ZenDogsRateLimitError) as err:
        await client.async_get_hubs()
    assert err.value.retry_after == 30

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/hubs", status=200, text="<html>")
    with pytest.raises(ZenDogsApiError):
        await client.async_get_hubs()

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/hubs", status=503, text="")
    with pytest.raises(ZenDogsConnectionError):
        await client.async_get_hubs()

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API}/hubs/hub%2Ftest/in-car", json={"dogInCar": True})
    assert await client.async_get_dog_in_car("hub/test") is True

    aioclient_mock.clear_requests()
    aioclient_mock.get(
        f"{API}/hubs/hub-test-1", json={"hubId": "hub-test-1", "isOnline": True}
    )
    hub = await client.async_get_hub("hub-test-1")
    assert hub.is_online is True


def test_error_code_shapes() -> None:
    """Both the integrations API shape and the framework shape are understood."""
    assert _error_code({"error": "integrationHibernated", "status": 403}) == (
        "integrationHibernated"
    )
    assert _error_code({"error": "hubNoState", "status": 404}) == "hubNoState"
    assert _error_code(
        {"statusCode": 401, "message": "accountBanned", "error": "Unauthorized"}
    ) == ("accountBanned")
    assert _error_code(
        {"statusCode": 429, "message": "ThrottlerException: Too Many Requests"}
    ) == ("ThrottlerException: Too Many Requests")
    assert _error_code({"statusCode": 400, "message": ["bad"], "error": "Bad"}) == "bad"
    assert _error_code("nope") is None
    assert _error_code({}) is None


async def test_put_error_code(aioclient_mock, hass) -> None:
    """The code of an error body reaches the raised exception."""
    client = ZenDogsApiClient(
        async_get_clientsession(hass), TOKEN, "https://api.zendogs.app"
    )
    aioclient_mock.put(
        f"{API}/hubs/hub-test-1/in-car",
        status=404,
        json={"error": "hubNoState", "status": 404},
    )
    with pytest.raises(ZenDogsNotFoundError) as err:
        await client.async_set_dog_in_car("hub-test-1", True)
    assert err.value.code == "hubNoState"
