"""Config flow for the Emby Library integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

import probatio
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlowWithReload,
)
from homeassistant.const import CONF_API_KEY, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)

from .api import EmbyAuthError, EmbyClient, EmbyError, ServerInfo, normalize_url
from .const import CONF_MEDIA_BROWSING, DOMAIN

API_KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))

USER_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_URL): TextSelector(
            TextSelectorConfig(type=TextSelectorType.URL)
        ),
        probatio.Required(probatio.Secret(CONF_API_KEY)): API_KEY_SELECTOR,
        probatio.Required(CONF_VERIFY_SSL, default=True): bool,
    }
)
REAUTH_SCHEMA = probatio.Schema(
    {probatio.Required(probatio.Secret(CONF_API_KEY)): API_KEY_SELECTOR}
)
OPTIONS_SCHEMA = probatio.Schema(
    {probatio.Required(CONF_MEDIA_BROWSING, default=False): bool}
)


class EmbyLibraryConfigFlow(ConfigFlow, domain=DOMAIN):
    """Handle setup and reauthentication."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> EmbyLibraryOptionsFlow:
        """Return the options flow."""
        return EmbyLibraryOptionsFlow()

    async def _async_validate(
        self, data: Mapping[str, Any], errors: dict[str, str]
    ) -> ServerInfo | None:
        """Connect with the given settings, filling in errors on failure."""
        session = async_get_clientsession(self.hass, verify_ssl=data[CONF_VERIFY_SSL])
        client = EmbyClient(session, data[CONF_URL], data[CONF_API_KEY])
        try:
            return await client.get_server_info()
        except EmbyAuthError:
            errors["base"] = "invalid_auth"
        except EmbyError:
            errors["base"] = "cannot_connect"
        return None

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for the server's address and API key."""
        errors: dict[str, str] = {}
        if user_input is not None:
            try:
                data = {**user_input, CONF_URL: normalize_url(user_input[CONF_URL])}
            except ValueError:
                errors[CONF_URL] = "invalid_url"
            else:
                if server := await self._async_validate(data, errors):
                    await self.async_set_unique_id(server.id)
                    self._abort_if_unique_id_configured()
                    return self.async_create_entry(title=server.name, data=data)

        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(USER_SCHEMA, user_input),
            errors=errors,
        )

    async def async_step_reauth(
        self, entry_data: Mapping[str, Any]
    ) -> ConfigFlowResult:
        """Start reauthentication after the server rejected the API key."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new API key."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            data = {**entry.data, **user_input}
            if server := await self._async_validate(data, errors):
                await self.async_set_unique_id(server.id)
                self._abort_if_unique_id_mismatch(reason="wrong_server")
                return self.async_update_reload_and_abort(
                    entry, data_updates=user_input
                )

        return self.async_show_form(
            step_id="reauth_confirm", data_schema=REAUTH_SCHEMA, errors=errors
        )


class EmbyLibraryOptionsFlow(OptionsFlowWithReload):
    """Change options for a configured server."""

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(
                OPTIONS_SCHEMA, self.config_entry.options
            ),
        )
