"""Minimal async client for the Emby Server REST API.

Reference: https://dev.emby.media/reference/index.html
This module does not depend on Home Assistant.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import aiohttp
from yarl import URL

TIMEOUT = aiohttp.ClientTimeout(total=15)


class EmbyError(Exception):
    """The server could not be reached or gave an unexpected answer."""


class EmbyAuthError(EmbyError):
    """The server rejected the API key."""


@dataclass(frozen=True, slots=True)
class ServerInfo:
    """Identity and status of an Emby server.

    A status is None if the server does not report it.
    """

    id: str
    name: str
    version: str | None
    update_available: bool | None = None
    restart_pending: bool | None = None
    can_restart: bool | None = None


def normalize_url(value: str) -> str:
    """Return the server's root URL, or raise ValueError if it is not usable."""
    url = URL(value.strip())
    if url.scheme not in ("http", "https") or not url.host:
        raise ValueError("Expected an http:// or https:// URL")
    path = url.path.rstrip("/").removesuffix("/emby")
    # with_path also drops any query string and fragment
    return str(url.with_user(None).with_path(path)).rstrip("/")


class EmbyClient:
    """Talk to one Emby server using an API key."""

    def __init__(
        self, session: aiohttp.ClientSession, base_url: str, api_key: str
    ) -> None:
        """Initialize the client."""
        self._session = session
        self._base_url = base_url
        self._headers = {"Accept": "application/json", "X-Emby-Token": api_key}

    async def get_server_info(self) -> ServerInfo:
        """Return the server's identity and status. Requires a valid API key."""
        data = await self._get("/System/Info", dict)
        if not (server_id := data.get("Id")):
            raise EmbyError("The server did not report an ID")
        return ServerInfo(
            id=server_id,
            name=data.get("ServerName") or "Emby",
            version=data.get("Version"),
            update_available=data.get("HasUpdateAvailable"),
            restart_pending=data.get("HasPendingRestart"),
            can_restart=data.get("CanSelfRestart"),
        )

    async def get_item_counts(self) -> dict[str, int]:
        """Return the number of library items by type, such as MovieCount."""
        return await self._get("/Items/Counts", dict)

    async def get_sessions(self) -> list[dict[str, Any]]:
        """Return all current client sessions, playing or not."""
        return await self._get("/Sessions", list)

    async def scan_library(self) -> None:
        """Start a scan of all libraries."""
        await self._request("POST", "/Library/Refresh")

    async def restart(self) -> None:
        """Restart the server, which interrupts all playback."""
        try:
            await self._request("POST", "/System/Restart")
        except EmbyError as err:
            # The server may go down before it answers
            if not isinstance(err.__cause__, aiohttp.ServerDisconnectedError):
                raise

    async def _get(self, path: str, expected: type) -> Any:
        data = await self._request("GET", path)
        if not isinstance(data, expected):
            raise EmbyError(f"Unexpected response from {path}")
        return data

    async def _request(self, method: str, path: str) -> Any:
        try:
            async with self._session.request(
                method,
                f"{self._base_url}/emby{path}",
                headers=self._headers,
                timeout=TIMEOUT,
                # aiohttp would forward the API key header to another host
                allow_redirects=False,
            ) as response:
                if response.status in (401, 403):
                    raise EmbyAuthError("The server rejected the API key")
                if response.status >= 300:
                    raise EmbyError(f"HTTP {response.status} from {path}")
                if method != "GET":
                    return None
                return await response.json(content_type=None)
        except (aiohttp.ClientError, TimeoutError, ValueError) as err:
            raise EmbyError(f"Error requesting {path}: {err!r}") from err
