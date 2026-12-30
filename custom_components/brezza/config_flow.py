"""Config flow for Brezza integration."""

from __future__ import annotations

from collections.abc import Mapping
import logging
from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult
from homeassistant.const import CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers.aiohttp_client import async_create_clientsession

from .api import BrezzaAuthError, BrezzaClient, BrezzaError
from .const import CONF_REFRESH_TOKEN, DOMAIN

_LOGGER = logging.getLogger(__name__)

SCHEMA = vol.Schema({vol.Required(CONF_EMAIL): str, vol.Required(CONF_PASSWORD): str})


class BrezzaConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle the Brezza setup flow."""

    VERSION = 1

    async def _sign_in(
        self, user_input: dict[str, Any], errors: dict[str, str]
    ) -> tuple[str, str] | None:
        """Return the account email and refresh token."""
        client = BrezzaClient(async_create_clientsession(self.hass))
        try:
            account = await client.login(
                user_input[CONF_EMAIL], user_input[CONF_PASSWORD]
            )
        except BrezzaAuthError:
            errors["base"] = "invalid_auth"
        except BrezzaError:
            errors["base"] = "cannot_connect"
        except Exception:
            _LOGGER.exception("Unexpected error during Brezza setup")
            errors["base"] = "unknown"
        else:
            return account.get("email") or user_input[CONF_EMAIL], client.refresh_token
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the Baby Brezza account."""
        errors: dict[str, str] = {}
        if user_input and (account := await self._sign_in(user_input, errors)):
            email, token = account
            # Version 1.0 entries have no unique ID, only the email as title.
            if any(
                e.title.lower() == email.lower() for e in self._async_current_entries()
            ):
                return self.async_abort(reason="already_configured")
            await self.async_set_unique_id(email.lower())
            self._abort_if_unique_id_configured()
            return self.async_create_entry(
                title=email, data={CONF_REFRESH_TOKEN: token}
            )
        return self.async_show_form(step_id="user", data_schema=SCHEMA, errors=errors)

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Sign in again after the cloud rejected the saved token."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the account again."""
        errors: dict[str, str] = {}
        if user_input and (account := await self._sign_in(user_input, errors)):
            email, token = account
            entry = self._get_reauth_entry()
            if entry.unique_id and entry.unique_id != email.lower():
                return self.async_abort(reason="wrong_account")
            return self.async_update_reload_and_abort(
                entry, data_updates={CONF_REFRESH_TOKEN: token}
            )
        return self.async_show_form(
            step_id="reauth_confirm", data_schema=SCHEMA, errors=errors
        )
