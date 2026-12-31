"""Data update coordinators for the Emby Library integration."""

from __future__ import annotations

import asyncio
import logging
from abc import abstractmethod
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed

from .api import EmbyAuthError, EmbyClient, EmbyError, ServerInfo
from .const import (
    CONF_MEDIA_BROWSING,
    DOMAIN,
    LIBRARY_SCAN_INTERVAL,
    PUSH_SCAN_INTERVAL,
    SERVER_SCAN_INTERVAL,
    SESSIONS_SCAN_INTERVAL,
)

_LOGGER = logging.getLogger(__name__)

LATEST_LIMIT = 10


@dataclass(frozen=True, slots=True)
class LibraryData:
    """Item counts, and the newest items first."""

    counts: dict[str, int]
    movies: list[dict[str, Any]]
    episodes: list[dict[str, Any]]
    albums: list[dict[str, Any]]


@dataclass(slots=True)
class EmbyData:
    """Runtime data for one Emby server."""

    server: ServerCoordinator
    library: LibraryCoordinator
    sessions: SessionsCoordinator


type EmbyConfigEntry = ConfigEntry[EmbyData]


def media_browsing_enabled(entry: ConfigEntry | None) -> bool:
    """Return whether an entry is a running Emby server that allows browsing.

    Off by default, because it opens every library to all Home Assistant users.
    """
    return (
        entry is not None
        and entry.domain == DOMAIN
        and entry.state is ConfigEntryState.LOADED
        and entry.options.get(CONF_MEDIA_BROWSING, False)
    )


def playing_sessions(sessions: list[Any]) -> list[dict[str, Any]]:
    """Return the sessions that are playing or paused."""
    return [
        session
        for session in sessions
        if isinstance(session, dict) and session.get("NowPlayingItem")
    ]


class EmbyCoordinator[DataT](DataUpdateCoordinator[DataT]):
    """Shared error handling for Emby coordinators."""

    config_entry: EmbyConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: EmbyConfigEntry,
        client: EmbyClient,
        name: str,
        interval: timedelta,
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(
            hass,
            _LOGGER,
            config_entry=entry,
            name=f"{DOMAIN} {name}",
            update_interval=interval,
        )
        self.client = client
        self._poll_interval = interval
        self.push_active = False

    def set_push(self, active: bool) -> None:
        """Poll slowly while live updates are connected. Applies from the next poll."""
        self.push_active = active
        self.update_interval = PUSH_SCAN_INTERVAL if active else self._poll_interval

    async def _async_update_data(self) -> DataT:
        try:
            return await self._fetch()
        except EmbyAuthError as err:
            raise ConfigEntryAuthFailed(str(err)) from err
        except EmbyError as err:
            raise UpdateFailed(str(err)) from err

    @abstractmethod
    async def _fetch(self) -> DataT:
        """Fetch the data from the server."""


class ServerCoordinator(EmbyCoordinator[ServerInfo]):
    """Poll the server's version and status."""

    def __init__(
        self, hass: HomeAssistant, entry: EmbyConfigEntry, client: EmbyClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(hass, entry, client, "server", SERVER_SCAN_INTERVAL)

    async def _fetch(self) -> ServerInfo:
        return await self.client.get_server_info()


class LibraryCoordinator(EmbyCoordinator[LibraryData]):
    """Poll library counts and recently added items."""

    def __init__(
        self, hass: HomeAssistant, entry: EmbyConfigEntry, client: EmbyClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(hass, entry, client, "library", LIBRARY_SCAN_INTERVAL)

    async def _fetch(self) -> LibraryData:
        return LibraryData(
            *await asyncio.gather(
                self.client.get_item_counts(),
                self.client.get_latest("Movie", LATEST_LIMIT),
                self.client.get_latest("Episode", LATEST_LIMIT),
                self.client.get_latest("MusicAlbum", LATEST_LIMIT),
            )
        )


class SessionsCoordinator(EmbyCoordinator[list[dict[str, Any]]]):
    """Poll the sessions that are playing or paused."""

    def __init__(
        self, hass: HomeAssistant, entry: EmbyConfigEntry, client: EmbyClient
    ) -> None:
        """Initialize the coordinator."""
        super().__init__(hass, entry, client, "sessions", SESSIONS_SCAN_INTERVAL)

    async def _fetch(self) -> list[dict[str, Any]]:
        return playing_sessions(await self.client.get_sessions())
