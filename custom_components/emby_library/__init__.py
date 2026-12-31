"""The Emby Library integration."""

from __future__ import annotations

from homeassistant.const import CONF_API_KEY, CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.typing import ConfigType

from .api import EmbyClient
from .const import DOMAIN, PLATFORMS
from .coordinator import (
    EmbyConfigEntry,
    EmbyData,
    LibraryCoordinator,
    ServerCoordinator,
    SessionsCoordinator,
)
from .entity import server_device_info
from .http import EmbyMediaView
from .push import async_listen

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the view that serves images and streams."""
    hass.http.register_view(EmbyMediaView())
    return True


async def async_setup_entry(hass: HomeAssistant, entry: EmbyConfigEntry) -> bool:
    """Set up an Emby server from a config entry."""
    client = EmbyClient(
        async_get_clientsession(hass, verify_ssl=entry.data[CONF_VERIFY_SSL]),
        entry.data[CONF_URL],
        entry.data[CONF_API_KEY],
    )
    server = ServerCoordinator(hass, entry, client)
    library = LibraryCoordinator(hass, entry, client)
    sessions = SessionsCoordinator(hass, entry, client)
    await server.async_config_entry_first_refresh()
    await library.async_config_entry_first_refresh()
    await sessions.async_config_entry_first_refresh()

    entry.runtime_data = EmbyData(server, library, sessions)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)

    @callback
    def update_device() -> None:
        """Keep the device's name and version current, such as after an update."""
        dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id, **server_device_info(entry)
        )

    entry.async_on_unload(server.async_add_listener(update_device))
    # Cancelled by Home Assistant when the entry is unloaded
    entry.async_create_background_task(hass, async_listen(entry), "Emby live updates")
    return True


async def async_unload_entry(hass: HomeAssistant, entry: EmbyConfigEntry) -> bool:
    """Unload a config entry."""
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
