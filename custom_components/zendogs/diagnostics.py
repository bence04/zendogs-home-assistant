"""Diagnostics for ZenDogs (token, account, ids and names redacted)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_TOKEN
from homeassistant.core import HomeAssistant

from .coordinator import ZenDogsConfigEntry

TO_REDACT = {
    CONF_API_TOKEN,
    "account_id",
    "label",
    "prefix",
    "unique_id",
    "title",
    "hub_id",
    "sensor_id",
    "name",
}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: ZenDogsConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    runtime = entry.runtime_data
    coordinator = runtime.coordinator
    token = asdict(runtime.token)
    token["scopes"] = sorted(runtime.token.scopes)
    hubs: list[dict[str, Any]] = []
    for hub in coordinator.data.hubs.values():
        hub_dict = asdict(hub)
        hub_dict["sensors"] = [asdict(sensor) for sensor in hub.sensors]
        hubs.append(hub_dict)
    return {
        "entry": async_redact_data(entry.as_dict(), TO_REDACT),
        "token": async_redact_data(token, TO_REDACT),
        "last_update_success": coordinator.last_update_success,
        "hubs": async_redact_data(hubs, TO_REDACT),
    }
