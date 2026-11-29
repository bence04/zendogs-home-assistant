"""Thin async client for the ZenDogs integrations API (v1).

This module deliberately depends on aiohttp only (no Home Assistant imports),
so it can later move into a standalone PyPI package unchanged.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import json
import logging
from typing import Any
from urllib.parse import quote

import aiohttp

_LOGGER = logging.getLogger(__name__)

API_PREFIX = "/api/integrations/v1"
REQUEST_TIMEOUT = aiohttp.ClientTimeout(total=20)


class ZenDogsApiError(Exception):
    """Base error for the ZenDogs API."""

    def __init__(self, message: str = "", *, code: str | None = None) -> None:
        """Initialize the error with an optional backend error code."""
        super().__init__(message or code or self.__class__.__name__)
        self.code = code


class ZenDogsConnectionError(ZenDogsApiError):
    """Network problem, timeout or 5xx from the backend."""


class ZenDogsAuthError(ZenDogsApiError):
    """The token is missing, unknown or revoked (401)."""


class ZenDogsHibernatedError(ZenDogsApiError):
    """The owner's subscription is paused (403 integrationHibernated)."""


class ZenDogsScopeError(ZenDogsApiError):
    """The token lacks the scope needed for this call (403 scopeRequired)."""


class ZenDogsNotFoundError(ZenDogsApiError):
    """Hub not found, or the integrations API is switched off (404)."""


class ZenDogsRateLimitError(ZenDogsApiError):
    """Too many requests (429)."""

    def __init__(
        self, message: str = "", *, code: str | None = None, retry_after: float | None
    ) -> None:
        """Initialize with the parsed Retry-After value in seconds."""
        super().__init__(message, code=code)
        self.retry_after = retry_after


@dataclass(frozen=True, slots=True)
class TokenInfo:
    """What the backend says about the token in use."""

    account_id: str
    label: str
    prefix: str
    scopes: frozenset[str]


@dataclass(frozen=True, slots=True)
class ZenDogsSensor:
    """A thermometer paired with a hub."""

    sensor_id: str
    name: str | None
    is_online: bool
    last_seen_at: datetime | None
    offline_since: datetime | None
    temp: float | None
    humidity: float | None
    battery: float | None


@dataclass(frozen=True, slots=True)
class ZenDogsHub:
    """A ZenDogs hub (Központ) with its thermometers."""

    hub_id: str
    name: str | None
    is_online: bool
    last_seen_at: datetime | None
    offline_since: datetime | None
    temp: float | None
    humidity: float | None
    temp_source: str | None
    env_updated_at: datetime | None
    hub_temp: float | None
    hub_humidity: float | None
    battery: float | None
    charging: bool | None
    dog_in_car: bool
    notification_type: str | None
    schema_version: int | None
    sensors: tuple[ZenDogsSensor, ...] = field(default_factory=tuple)


@dataclass(frozen=True, slots=True)
class DogInCarResult:
    """Response of the dog-in-car PUT."""

    dog_in_car: bool
    changed: bool | None = None
    quiet_hours_active: bool | None = None
    quiet_hours_until: datetime | None = None


def _number(value: Any) -> float | None:
    """Return a number, or None for anything else (never 0 for unknown)."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return value


def _bool_or_none(value: Any) -> bool | None:
    return value if isinstance(value, bool) else None


def _str_or_none(value: Any) -> str | None:
    """Return a non-blank string, else None."""
    return value if isinstance(value, str) and value.strip() else None


def _datetime(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=UTC)
    return parsed


def _parse_sensor(data: dict[str, Any]) -> ZenDogsSensor | None:
    sensor_id = _str_or_none(data.get("sensorId"))
    if sensor_id is None:
        return None
    return ZenDogsSensor(
        sensor_id=sensor_id,
        name=_str_or_none(data.get("name")),
        is_online=data.get("isOnline") is True,
        last_seen_at=_datetime(data.get("lastSeenAt")),
        offline_since=_datetime(data.get("offlineSince")),
        temp=_number(data.get("temp")),
        humidity=_number(data.get("humidity")),
        battery=_number(data.get("battery")),
    )


def parse_hub(data: Any) -> ZenDogsHub | None:
    """Parse one IntegrationHub object; None if it has no usable hubId."""
    if not isinstance(data, dict):
        return None
    hub_id = _str_or_none(data.get("hubId"))
    if hub_id is None:
        return None
    raw_sensors = data.get("sensors")
    sensors: list[ZenDogsSensor] = []
    if isinstance(raw_sensors, list):
        sensors = [
            sensor
            for item in raw_sensors
            if isinstance(item, dict) and (sensor := _parse_sensor(item)) is not None
        ]
    schema_version = data.get("schemaVersion")
    return ZenDogsHub(
        hub_id=hub_id,
        name=_str_or_none(data.get("name")),
        is_online=data.get("isOnline") is True,
        last_seen_at=_datetime(data.get("lastSeenAt")),
        offline_since=_datetime(data.get("offlineSince")),
        temp=_number(data.get("temp")),
        humidity=_number(data.get("humidity")),
        temp_source=_str_or_none(data.get("tempSource")),
        env_updated_at=_datetime(data.get("envUpdatedAt")),
        hub_temp=_number(data.get("hubTemp")),
        hub_humidity=_number(data.get("hubHumidity")),
        battery=_number(data.get("battery")),
        charging=_bool_or_none(data.get("charging")),
        dog_in_car=data.get("dogInCar") is True,
        notification_type=_str_or_none(data.get("notificationType")),
        schema_version=schema_version if isinstance(schema_version, int) else None,
        sensors=tuple(sensors),
    )


def _parse_retry_after(value: str | None) -> float | None:
    """Parse a Retry-After header (seconds or HTTP date); at least 1 s."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return max(1.0, float(value))
    try:
        when = parsedate_to_datetime(value)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    return max(1.0, (when - datetime.now(UTC)).total_seconds())


# Error codes the integrations API sends in its error body.
KNOWN_ERROR_CODES = frozenset(
    {
        "tokenInvalid",
        "accountBanned",
        "accountDeactivated",
        "integrationHibernated",
        "scopeRequired",
        "hubNotFound",
        "hubNoState",
        "rateLimited",
    }
)


def _error_code(body: Any) -> str | None:
    """Extract the error code from an error body.

    The integrations API answers {"error": "<code>", "status": N}; framework
    errors (e.g. the per-IP throttler) use {"statusCode", "message", "error"}.
    """
    if not isinstance(body, dict):
        return None
    message = body.get("message")
    if isinstance(message, list):
        message = message[0] if message else None
    error = body.get("error")
    candidates = [c for c in (error, message) if isinstance(c, str) and c]
    for candidate in candidates:
        if candidate in KNOWN_ERROR_CODES:
            return candidate
    # Framework shape: the detail is in "message", "error" is the HTTP reason.
    if "statusCode" in body and isinstance(message, str) and message:
        return message
    return candidates[0] if candidates else None


class ZenDogsApiClient:
    """Client for /api/integrations/v1 using a personal access token."""

    def __init__(
        self, session: aiohttp.ClientSession, token: str, base_url: str
    ) -> None:
        """Initialize the client on a shared aiohttp session."""
        self._session = session
        self._token = token
        self._base_url = base_url.rstrip("/")

    @property
    def base_url(self) -> str:
        """Return the API base URL in use."""
        return self._base_url

    async def _request(
        self, method: str, path: str, payload: dict[str, Any] | None = None
    ) -> Any:
        url = f"{self._base_url}{API_PREFIX}{path}"
        headers = {
            "Authorization": f"Bearer {self._token}",
            "Accept": "application/json",
        }
        try:
            async with self._session.request(
                method,
                url,
                headers=headers,
                json=payload,
                timeout=REQUEST_TIMEOUT,
            ) as resp:
                status = resp.status
                text = await resp.text()
                retry_after = resp.headers.get("Retry-After")
        except TimeoutError as err:
            raise ZenDogsConnectionError("Timeout talking to ZenDogs") from err
        except aiohttp.ClientError as err:
            raise ZenDogsConnectionError(f"Cannot reach ZenDogs: {err}") from err

        body: Any = None
        if text:
            try:
                body = json.loads(text)
            except ValueError:
                body = None

        if 200 <= status < 300:
            if body is None:
                raise ZenDogsApiError(f"Invalid response from ZenDogs ({status})")
            return body

        code = _error_code(body)
        _LOGGER.debug("ZenDogs %s %s -> %s %s", method, path, status, code)
        if status == 401:
            raise ZenDogsAuthError("Token rejected", code=code)
        if status == 403 and code == "integrationHibernated":
            raise ZenDogsHibernatedError("Subscription paused", code=code)
        if status == 403 and code == "scopeRequired":
            raise ZenDogsScopeError("Token lacks the required scope", code=code)
        if status == 404:
            raise ZenDogsNotFoundError("Not found", code=code)
        if status == 429:
            raise ZenDogsRateLimitError(
                "Rate limited", code=code, retry_after=_parse_retry_after(retry_after)
            )
        if status >= 500:
            raise ZenDogsConnectionError(f"ZenDogs server error ({status})", code=code)
        raise ZenDogsApiError(f"Unexpected response from ZenDogs ({status})", code=code)

    async def async_get_token_info(self) -> TokenInfo:
        """GET /token: who the token belongs to and what it may do."""
        body = await self._request("GET", "/token")
        account_id = body.get("accountId") if isinstance(body, dict) else None
        if not isinstance(account_id, str) or not account_id:
            raise ZenDogsApiError("Token response without accountId")
        scopes = body.get("scopes")
        return TokenInfo(
            account_id=account_id,
            label=body.get("label") if isinstance(body.get("label"), str) else "",
            prefix=body.get("prefix") if isinstance(body.get("prefix"), str) else "",
            scopes=frozenset(
                s
                for s in (scopes if isinstance(scopes, list) else [])
                if isinstance(s, str)
            ),
        )

    async def async_get_hubs(self) -> list[ZenDogsHub]:
        """GET /hubs: the owner's hubs with their thermometers."""
        body = await self._request("GET", "/hubs")
        raw = body.get("hubs") if isinstance(body, dict) else None
        if not isinstance(raw, list):
            raise ZenDogsApiError("Hubs response without a hubs list")
        hubs = [hub for item in raw if (hub := parse_hub(item)) is not None]
        if len(hubs) != len(raw):
            _LOGGER.debug("Skipped %s hub entries without hubId", len(raw) - len(hubs))
        return hubs

    async def async_get_hub(self, hub_id: str) -> ZenDogsHub:
        """GET /hubs/:hubId."""
        body = await self._request("GET", f"/hubs/{quote(hub_id, safe='')}")
        hub = parse_hub(body)
        if hub is None:
            raise ZenDogsApiError("Hub response without hubId")
        return hub

    async def async_get_dog_in_car(self, hub_id: str) -> bool:
        """GET /hubs/:hubId/in-car."""
        body = await self._request("GET", f"/hubs/{quote(hub_id, safe='')}/in-car")
        value = body.get("dogInCar") if isinstance(body, dict) else None
        if not isinstance(value, bool):
            raise ZenDogsApiError("In-car response without dogInCar")
        return value

    async def async_set_dog_in_car(
        self, hub_id: str, dog_in_car: bool
    ) -> DogInCarResult:
        """PUT /hubs/:hubId/in-car (idempotent set; needs scope dog_in_car)."""
        body = await self._request(
            "PUT",
            f"/hubs/{quote(hub_id, safe='')}/in-car",
            {"dogInCar": dog_in_car},
        )
        value = body.get("dogInCar") if isinstance(body, dict) else None
        if not isinstance(value, bool):
            raise ZenDogsApiError("In-car response without dogInCar")
        return DogInCarResult(
            dog_in_car=value,
            changed=_bool_or_none(body.get("changed")),
            quiet_hours_active=_bool_or_none(body.get("quietHoursActive")),
            quiet_hours_until=_datetime(body.get("quietHoursUntil")),
        )
