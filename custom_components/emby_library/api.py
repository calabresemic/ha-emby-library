"""Minimal async client for the Emby Server REST API.

Reference: https://dev.emby.media/reference/index.html
This module does not depend on Home Assistant.
"""

from __future__ import annotations

from collections.abc import Mapping
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any

import aiohttp
from yarl import URL

TIMEOUT = aiohttp.ClientTimeout(total=15)
# Listing a large library can take Emby a while
BROWSE_TIMEOUT = aiohttp.ClientTimeout(total=60)
# A film can stream for hours, so only limit connecting and stalls
STREAM_TIMEOUT = aiohttp.ClientTimeout(total=None, sock_connect=15, sock_read=60)

# Kind of media: path and query. The converted streams cannot be seeked.
MEDIA_ENDPOINTS: dict[str, tuple[str, dict[str, str]]] = {
    "image": ("/Items/{id}/Images/Primary", {"MaxWidth": "400", "Quality": "90"}),
    "audio": ("/Audio/{id}/stream", {"Static": "true"}),
    "audio-mp3": ("/Audio/{id}/stream.mp3", {"AudioCodec": "mp3"}),
    "video": ("/Videos/{id}/stream", {"Static": "true"}),
    "video-mp4": (
        "/Videos/{id}/stream.mp4",
        {"VideoCodec": "h264", "AudioCodec": "aac", "MaxAudioChannels": "2"},
    ),
}
SEEKABLE_KINDS = {"audio", "video"}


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


def full_title(item: dict[str, Any]) -> str:
    """Return a title that identifies an item on its own."""
    title = item.get("Name") or "Unknown"
    match item.get("Type"):
        case "Movie" if year := item.get("ProductionYear"):
            return f"{title} ({year})"
        case "Episode" if series := item.get("SeriesName"):
            season, episode = item.get("ParentIndexNumber"), item.get("IndexNumber")
            if season is None or episode is None:
                return f"{series}: {title}"
            return f"{series} S{season:02}E{episode:02}: {title}"
        case "MusicAlbum" if artist := item.get("AlbumArtist"):
            return f"{artist}: {title}"
    return title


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
        counts = await self._get("/Items/Counts", dict)
        # Emby 4.10 always reports 0 collections here, so count them separately
        collections = await self._get(
            "/Items",
            dict,
            {"IncludeItemTypes": "BoxSet", "Recursive": "true", "Limit": "1"},
        )
        if isinstance(total := collections.get("TotalRecordCount"), int):
            counts["BoxSetCount"] = total
        return counts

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

    async def get_libraries(self) -> list[dict[str, Any]]:
        """Return the top-level libraries."""
        return await self._get_items("/Library/MediaFolders", {})

    async def get_item(self, item_id: str) -> dict[str, Any]:
        """Return one item, including its media files and codecs."""
        items = await self._get_items(
            "/Items", {"Ids": item_id, "Fields": "MediaSources"}
        )
        if not items:
            raise EmbyError("The item no longer exists")
        return items[0]

    async def get_items(self, **query: str) -> list[dict[str, Any]]:
        """Return the items that match a query, by default sorted by name."""
        return await self._get_items(
            "/Items", {"SortBy": "SortName", "EnableUserData": "false", **query}
        )

    async def get_album_artists(self, library_id: str) -> list[dict[str, Any]]:
        """Return the album artists in a music library."""
        return await self._get_items(
            "/Artists/AlbumArtists",
            {"ParentId": library_id, "SortBy": "SortName", "EnableUserData": "false"},
        )

    async def search(
        self, term: str, item_types: str, limit: int, parent_id: str | None
    ) -> list[dict[str, Any]]:
        """Search one library, or all of them, keeping the server's ranking."""
        query = {"ParentId": parent_id} if parent_id else {}
        return await self.get_items(
            SearchTerm=term,
            IncludeItemTypes=item_types,
            Recursive="true",
            Limit=str(limit),
            SortBy="",
            **query,
        )

    async def get_latest(self, item_type: str, limit: int) -> list[dict[str, Any]]:
        """Return the most recently added items of a type, newest first."""
        items = await self.get_items(
            IncludeItemTypes=item_type,
            Recursive="true",
            SortBy="DateCreated",
            SortOrder="Descending",
            Limit=str(limit),
            Fields="DateCreated,ProductionYear",
        )
        # Virtual items are placeholders for media that is not in the library
        return [item for item in items if item.get("LocationType") != "Virtual"]

    def connect_websocket(
        self, device_id: str
    ) -> AbstractAsyncContextManager[aiohttp.ClientWebSocketResponse]:
        """Connect to the server's WebSocket. The caller handles any errors."""
        # Emby's docs put the API key in the URL, but a header keeps it out of logs
        return self._session.ws_connect(
            self._base_url,
            params={"deviceId": device_id},
            headers={
                "X-Emby-Token": self._headers["X-Emby-Token"],
                "X-Emby-Authorization": (
                    'MediaBrowser Client="Emby Library", Device="Home Assistant", '
                    f'DeviceId="{device_id}", Version="1"'
                ),
            },
            heartbeat=60,
        )

    def open_media(
        self, method: str, kind: str, item_id: str, headers: Mapping[str, str]
    ) -> AbstractAsyncContextManager[aiohttp.ClientResponse]:
        """Open an image or stream. The caller handles the status and any errors."""
        path, params = MEDIA_ENDPOINTS[kind]
        return self._session.request(
            method,
            f"{self._base_url}/emby{path.format(id=item_id)}",
            params=params,
            headers={
                **(headers if kind in SEEKABLE_KINDS else {}),
                "Accept-Encoding": "identity",
                "X-Emby-Token": self._headers["X-Emby-Token"],
            },
            timeout=STREAM_TIMEOUT,
            allow_redirects=False,
        )

    async def _get_items(
        self, path: str, params: dict[str, str]
    ) -> list[dict[str, Any]]:
        data = await self._get(path, dict, params, BROWSE_TIMEOUT)
        return [item for item in data.get("Items") or [] if item.get("Id")]

    async def _get(
        self,
        path: str,
        expected: type,
        params: dict[str, str] | None = None,
        limit: aiohttp.ClientTimeout = TIMEOUT,
    ) -> Any:
        data = await self._request("GET", path, params, limit)
        if not isinstance(data, expected):
            raise EmbyError(f"Unexpected response from {path}")
        return data

    async def _request(
        self,
        method: str,
        path: str,
        params: dict[str, str] | None = None,
        limit: aiohttp.ClientTimeout = TIMEOUT,
    ) -> Any:
        try:
            async with self._session.request(
                method,
                f"{self._base_url}/emby{path}",
                params=params,
                headers=self._headers,
                timeout=limit,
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
