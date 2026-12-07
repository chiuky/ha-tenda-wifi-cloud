"""Configuration and reauthentication for an email-based Tenda WiFi account."""

from datetime import datetime
import re
from typing import Any
from uuid import uuid4

import voluptuous as vol

from homeassistant import config_entries
from homeassistant.const import CONF_ACCESS_TOKEN, CONF_EMAIL, CONF_PASSWORD
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from homeassistant.util import dt as dt_util

from .api import AuthError, CloudError, TendaCloudClient
from .calling_codes import CALLING_CODES
from .const import (
    CONF_COUNTRY_CODE,
    CONF_RESTART_DIGEST,
    CONF_SERVER,
    CONF_TERMINAL,
    CONF_UID,
    DOMAIN,
)

_PASSWORD = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))


class TendaCloudConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    """Ask for credentials, validate cloud access and store the device session."""

    VERSION = 1

    async def _async_connect(
        self, email: str, password: str, country: str, terminal: str
    ) -> dict[str, str]:
        client = TendaCloudClient(async_get_clientsession(self.hass), terminal)
        zone = datetime.now(dt_util.DEFAULT_TIME_ZONE).strftime("%z")
        timezone = f"GMT{zone[:3]}:{zone[3:]}"
        digest = await client.async_login(
            email, password, country, self.hass.config.language, timezone
        )
        devices = await client.async_devices()
        data = {
            CONF_EMAIL: email,
            CONF_COUNTRY_CODE: country,
            CONF_TERMINAL: terminal,
            CONF_SERVER: client.server,
            CONF_UID: client.uid,
            CONF_ACCESS_TOKEN: client.token,
        }
        if any(device.restart_target for device in devices.values()):
            data[CONF_RESTART_DIGEST] = digest
        return data

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Create an entry after confirming account and inventory access."""
        errors: dict[str, str] = {}
        country = self.hass.config.country or "IT"
        email = ""
        if user_input is not None:
            email = user_input[CONF_EMAIL].strip()
            country = user_input[CONF_COUNTRY_CODE].strip().upper()
            if not re.fullmatch(r"[^@\s]+@[^@\s]+", email):
                errors[CONF_EMAIL] = "invalid_email"
            if country not in CALLING_CODES:
                errors[CONF_COUNTRY_CODE] = "invalid_country"
            if not errors:
                # Avoid creating a second cloud session for an already configured email.
                self._async_abort_entries_match({CONF_EMAIL: email})
                try:
                    data = await self._async_connect(
                        email, user_input[CONF_PASSWORD], country, str(uuid4())
                    )
                except AuthError:
                    errors["base"] = "invalid_auth"
                except CloudError:
                    errors["base"] = "cannot_connect"
                else:
                    await self.async_set_unique_id(data[CONF_UID])
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title=email, data=data)

        schema = vol.Schema(
            {
                vol.Required(CONF_EMAIL, default=email): TextSelector(
                    TextSelectorConfig(type=TextSelectorType.EMAIL)
                ),
                vol.Required(CONF_PASSWORD): _PASSWORD,
                vol.Required(CONF_COUNTRY_CODE, default=country): str,
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_reauth(
        self, entry_data: dict[str, Any]
    ) -> config_entries.ConfigFlowResult:
        """Start reauthentication for the existing account."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Replace an expired session using the same account and terminal."""
        return await self._async_renew_entry(
            self._get_reauth_entry(), "reauth_confirm", user_input
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> config_entries.ConfigFlowResult:
        """Enable authenticated device commands for an existing account."""
        return await self._async_renew_entry(
            self._get_reconfigure_entry(), "reconfigure", user_input
        )

    async def _async_renew_entry(
        self,
        entry: config_entries.ConfigEntry,
        step_id: str,
        user_input: dict[str, Any] | None,
    ) -> config_entries.ConfigFlowResult:
        errors = {}
        if user_input is not None:
            try:
                data = await self._async_connect(
                    entry.data[CONF_EMAIL],
                    user_input[CONF_PASSWORD],
                    entry.data[CONF_COUNTRY_CODE],
                    entry.data[CONF_TERMINAL],
                )
            except AuthError:
                errors["base"] = "invalid_auth"
            except CloudError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(data[CONF_UID])
                self._abort_if_unique_id_mismatch()
                return self.async_update_reload_and_abort(entry, data_updates=data)
        return self.async_show_form(
            step_id=step_id,
            data_schema=vol.Schema({vol.Required(CONF_PASSWORD): _PASSWORD}),
            description_placeholders={"email": entry.data[CONF_EMAIL]},
            errors=errors,
        )
