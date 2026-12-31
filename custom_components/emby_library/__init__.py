"""The Emby Library integration."""

from __future__ import annotations

from homeassistant.const import CONF_API_KEY, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed, ConfigEntryNotReady
from homeassistant.helpers.aiohttp_client import async_get_clientsession

from .api import EmbyAuthError, EmbyClient, EmbyError
from .const import PLATFORMS
from .coordinator import (
    EmbyConfigEntry,
    EmbyData,
    LibraryCoordinator,
    SessionsCoordinator,
)


async def async_setup_entry(hass: HomeAssistant, entry: EmbyConfigEntry) -> bool:
    """Set up an Emby server from a config entry."""
    client = EmbyClient(
        async_get_clientsession(hass, verify_ssl=entry.data[CONF_VERIFY_SSL]),
        entry.data[CONF_URL],
        entry.data[CONF_API_KEY],
    )
    try:
        server = await client.get_server_info()
    except EmbyAuthError as err:
        raise ConfigEntryAuthFailed(str(err)) from err
    except EmbyError as err:
        raise ConfigEntryNotReady(str(err)) from err

    library = LibraryCoordinator(hass, entry, client)
    sessions = SessionsCoordinator(hass, entry, client)
    await library.async_config_entry_first_refresh()
    await sessions.async_config_entry_first_refresh()

    entry.runtime_data = EmbyData(client, server, library, sessions)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EmbyConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
