"""Config flow for ZenDogs (personal access token)."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol
from yarl import URL

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_API_TOKEN
from homeassistant.data_entry_flow import section
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import (
    TokenInfo,
    ZenDogsApiClient,
    ZenDogsApiError,
    ZenDogsAuthError,
    ZenDogsConnectionError,
    ZenDogsHibernatedError,
    ZenDogsNotFoundError,
    ZenDogsRateLimitError,
    ZenDogsScopeError,
)
from .const import CONF_BASE_URL, DEFAULT_BASE_URL, DOMAIN

_LOGGER = logging.getLogger(__name__)

TOKEN_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
URL_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.URL))
# Collapsed form section holding the API URL (only support ever changes it).
SECTION_ADVANCED = "advanced"


def _schema(*, base_url: str | None) -> vol.Schema:
    """Token field, plus the collapsed API URL section unless base_url is None."""
    fields: dict[Any, Any] = {vol.Required(CONF_API_TOKEN): TOKEN_SELECTOR}
    if base_url is not None:
        fields[vol.Required(SECTION_ADVANCED)] = section(
            vol.Schema({vol.Optional(CONF_BASE_URL, default=base_url): URL_SELECTOR}),
            {"collapsed": True},
        )
    return vol.Schema(fields)


def _base_url_input(user_input: dict[str, Any], default: str) -> str | None:
    """Return the normalized API URL from the form, None if invalid."""
    advanced = user_input.get(SECTION_ADVANCED) or {}
    return _normalize_base_url(advanced.get(CONF_BASE_URL, default))


def _normalize_base_url(value: str | None) -> str | None:
    """Return the base URL without trailing slash, or None if it is not https."""
    value = (value or DEFAULT_BASE_URL).strip().rstrip("/")
    try:
        url = URL(value)
    except ValueError:
        return None
    if url.scheme != "https" or not url.host or url.query_string or url.fragment:
        return None
    return value


class ZenDogsConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle a config flow for ZenDogs."""

    VERSION = 1
    MINOR_VERSION = 1

    async def _async_validate(
        self, token: str, base_url: str
    ) -> tuple[TokenInfo | None, dict[str, str]]:
        """Check the token with GET /token and GET /hubs."""
        client = ZenDogsApiClient(async_get_clientsession(self.hass), token, base_url)
        try:
            info = await client.async_get_token_info()
            await client.async_get_hubs()
        except (ZenDogsAuthError, ZenDogsScopeError):
            return None, {"base": "invalid_auth"}
        except ZenDogsHibernatedError:
            return None, {"base": "hibernated"}
        except (ZenDogsConnectionError, ZenDogsNotFoundError, ZenDogsRateLimitError):
            return None, {"base": "cannot_connect"}
        except ZenDogsApiError:
            _LOGGER.debug("Unexpected ZenDogs API response", exc_info=True)
            return None, {"base": "unknown"}
        except Exception:
            _LOGGER.exception("Unexpected error while validating the ZenDogs token")
            return None, {"base": "unknown"}
        return info, {}

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the personal access token (and, collapsed, the API URL)."""
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_API_TOKEN].strip()
            base_url = _base_url_input(user_input, DEFAULT_BASE_URL)
            if base_url is None:
                errors["base"] = "invalid_url"
            else:
                info, errors = await self._async_validate(token, base_url)
                if info is not None:
                    await self.async_set_unique_id(info.account_id)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(
                        title="ZenDogs",
                        data={CONF_API_TOKEN: token, CONF_BASE_URL: base_url},
                    )

        return self.async_show_form(
            step_id="user",
            data_schema=_schema(base_url=DEFAULT_BASE_URL),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication after the token was rejected."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new token for the same ZenDogs account."""
        entry = self._get_reauth_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_API_TOKEN].strip()
            info, errors = await self._async_validate(
                token, entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL)
            )
            if info is not None:
                await self.async_set_unique_id(info.account_id)
                self._abort_if_unique_id_mismatch(reason="wrong_account")
                return self.async_update_reload_and_abort(
                    entry, data_updates={CONF_API_TOKEN: token}
                )

        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=_schema(base_url=None),
            errors=errors,
            description_placeholders={"name": entry.title},
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Replace the token (and, collapsed, the API URL)."""
        entry = self._get_reconfigure_entry()
        current_url = entry.data.get(CONF_BASE_URL, DEFAULT_BASE_URL)
        errors: dict[str, str] = {}
        if user_input is not None:
            token = user_input[CONF_API_TOKEN].strip()
            base_url = _base_url_input(user_input, current_url)
            if base_url is None:
                errors["base"] = "invalid_url"
            else:
                info, errors = await self._async_validate(token, base_url)
                if info is not None:
                    await self.async_set_unique_id(info.account_id)
                    self._abort_if_unique_id_mismatch(reason="wrong_account")
                    return self.async_update_reload_and_abort(
                        entry,
                        data_updates={CONF_API_TOKEN: token, CONF_BASE_URL: base_url},
                    )

        return self.async_show_form(
            step_id="reconfigure",
            data_schema=_schema(base_url=current_url),
            errors=errors,
        )
