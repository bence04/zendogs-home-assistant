"""Constants for the ZenDogs integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Final

DOMAIN: Final = "zendogs"

# Public repository of this integration. Keep it in sync with manifest.json
# ("documentation", "issue_tracker") and README.md; a test checks the manifest.
REPOSITORY_URL: Final = "https://github.com/bence04/zendogs-home-assistant"

MANUFACTURER: Final = "ZenDogs"
MODEL_HUB: Final = "Központ"
MODEL_THERMOMETER: Final = "Hőmérő"

CONF_BASE_URL: Final = "base_url"

DEFAULT_BASE_URL: Final = "https://api.zendogs.app"
STAGING_BASE_URL: Final = "https://staging.api.zendogs.app"

# Same freshness as the ZenDogs app; the API allows 30 reads per minute per
# token. Never poll faster than this.
UPDATE_INTERVAL: Final = timedelta(seconds=60)
# Upper bound for a server-provided Retry-After, so a bogus value cannot stop
# polling for hours.
MAX_RETRY_AFTER: Final = 3600

SCOPE_READ: Final = "read"
SCOPE_DOG_IN_CAR: Final = "dog_in_car"

NOTIFICATION_TYPES: Final = ("always", "in_car_only", "none")
