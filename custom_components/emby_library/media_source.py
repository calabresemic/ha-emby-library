"""Browse and play Emby libraries through Home Assistant's media browser."""

from __future__ import annotations

import mimetypes
import re
from typing import Any

from homeassistant.components.media_player import (
    BrowseError,
    MediaClass,
    MediaType,
    SearchMedia,
    SearchMediaQuery,
)
from homeassistant.components.media_source import (
    BrowseMediaSource,
    MediaSource,
    MediaSourceItem,
    PlayMedia,
    Unresolvable,
)
from homeassistant.core import HomeAssistant

from .api import EmbyClient, EmbyError, full_title
from .const import DOMAIN
from .coordinator import EmbyConfigEntry, media_browsing_enabled
from .http import media_path

ITEM_ID = re.compile(r"[A-Za-z0-9]+")

# Libraries with nothing this integration can play
SKIPPED_COLLECTIONS = {"books", "games", "livetv", "photos"}

# Emby item type: media class, content type
ITEM_TYPES: dict[str, tuple[MediaClass, str]] = {
    "Audio": (MediaClass.TRACK, MediaType.TRACK),
    "Episode": (MediaClass.EPISODE, MediaType.EPISODE),
    "Movie": (MediaClass.MOVIE, MediaType.MOVIE),
    "MusicAlbum": (MediaClass.ALBUM, MediaType.ALBUM),
    "MusicArtist": (MediaClass.ARTIST, MediaType.ARTIST),
    "Playlist": (MediaClass.PLAYLIST, MediaType.PLAYLIST),
    "Season": (MediaClass.SEASON, MediaType.SEASON),
    "Series": (MediaClass.TV_SHOW, MediaType.TVSHOW),
}
EXPANDABLE_TYPES = {
    "BoxSet",
    "MusicAlbum",
    "MusicArtist",
    "Playlist",
    "Season",
    "Series",
}
NUMBERED_TYPES = {"Audio", "Episode"}

SEARCH_LIMIT = 100
# Filters offered in the media browser, and the Emby types they match
SEARCH_CLASSES: dict[MediaClass, str] = {
    MediaClass.MOVIE: "Movie",
    MediaClass.TV_SHOW: "Series",
    MediaClass.EPISODE: "Episode",
    MediaClass.ARTIST: "MusicArtist",
    MediaClass.ALBUM: "MusicAlbum",
    MediaClass.TRACK: "Audio",
    MediaClass.PLAYLIST: "Playlist",
    MediaClass.VIDEO: "Video,MusicVideo",
}

# What common browsers can play without conversion
BROWSER_AUDIO_CONTAINERS = {"aac", "flac", "m4a", "mp3", "mp4", "ogg", "opus", "wav"}
BROWSER_AUDIO_CODECS = {"aac", "flac", "mp3", "opus", "vorbis"}
BROWSER_VIDEO_CONTAINERS = {"m4v", "mp4", "webm"}
BROWSER_VIDEO_CODECS = {"av1", "h264", "vp8", "vp9"}

EXTRA_MIME_TYPES = {
    "flac": "audio/flac",
    "m4a": "audio/mp4",
    "mkv": "video/x-matroska",
    "ts": "video/mp2t",
}


async def async_get_media_source(hass: HomeAssistant) -> MediaSource:
    """Set up the Emby media source."""
    return EmbyMediaSource(hass)


class EmbyMediaSource(MediaSource):
    """Browse every configured Emby server.

    Identifiers are "entry_id" for a server and "entry_id/item_id" for an item.
    """

    name = "Emby"

    def __init__(self, hass: HomeAssistant) -> None:
        """Initialize the media source."""
        super().__init__(DOMAIN)
        self.hass = hass

    def _parse(self, identifier: str) -> tuple[EmbyConfigEntry, str]:
        """Split an identifier into a loaded config entry and an item ID."""
        entry_id, _, item_id = identifier.partition("/")
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if entry is None or not media_browsing_enabled(entry):
            raise BrowseError(
                "This Emby server is not available, or media browsing is off"
            )
        if item_id and not ITEM_ID.fullmatch(item_id):
            raise BrowseError("Invalid Emby item")
        return entry, item_id

    def _enabled_entries(self) -> list[EmbyConfigEntry]:
        """Return the servers that can be browsed, of which there is at least one."""
        entries = [
            entry
            for entry in self.hass.config_entries.async_entries(DOMAIN)
            if media_browsing_enabled(entry)
        ]
        if not entries:
            raise BrowseError(
                "Media browsing is off. Turn it on in the Emby Library options."
            )
        return entries

    async def async_browse_media(self, item: MediaSourceItem) -> BrowseMediaSource:
        """Return a server, library or item with its children."""
        if item.identifier:
            entry, item_id = self._parse(item.identifier)
        else:
            entries = self._enabled_entries()
            if len(entries) != 1:
                root = _folder(None, self.name)
                root.children = [_folder(e.entry_id, e.title) for e in entries]
                return root
            # Skip the list of servers if there is only one
            entry, item_id = entries[0], ""

        client = entry.runtime_data.server.client
        try:
            if not item_id:
                node = _folder(entry.entry_id, entry.title)
                children = [
                    library
                    for library in await client.get_libraries()
                    if library.get("CollectionType") not in SKIPPED_COLLECTIONS
                ]
            else:
                parent = await client.get_item(item_id)
                if (parent_node := _node(entry, parent)) is None:
                    raise BrowseError("This Emby item cannot be browsed")
                node = parent_node
                children = await _get_children(client, parent)
        except EmbyError as err:
            raise BrowseError(f"Could not browse Emby: {err}") from err

        nodes = [_node(entry, child) for child in children]
        node.children = [child for child in nodes if child is not None]
        node.not_shown = len(nodes) - len(node.children)
        return node

    async def async_search_media(
        self, item: MediaSourceItem, query: SearchMediaQuery
    ) -> SearchMedia:
        """Search a library, a server, or every server."""
        if item.identifier:
            entry, item_id = self._parse(item.identifier)
            entries = [entry]
        else:
            entries, item_id = self._enabled_entries(), ""

        classes = query.media_filter_classes or list(SEARCH_CLASSES)
        types = ",".join(SEARCH_CLASSES[c] for c in classes if c in SEARCH_CLASSES)
        term = query.search_query.strip()
        if not types or not term:
            return SearchMedia(result=[])

        result: list[BrowseMediaSource] = []
        for entry in entries:
            client = entry.runtime_data.server.client
            try:
                found = await client.search(term, types, SEARCH_LIMIT, item_id or None)
            except EmbyError as err:
                raise BrowseError(f"Could not search Emby: {err}") from err
            for match in found:
                if (node := _node(entry, match)) is not None:
                    # Results are out of context, so name the show or artist too
                    node.title = full_title(match)
                    result.append(node)
        return SearchMedia(result=result)

    async def async_resolve_media(self, item: MediaSourceItem) -> PlayMedia:
        """Return a URL that plays an item."""
        try:
            entry, item_id = self._parse(item.identifier)
            if not item_id:
                raise Unresolvable("Choose something to play")
            media = await entry.runtime_data.server.client.get_item(item_id)
        except (BrowseError, EmbyError) as err:
            raise Unresolvable(f"Could not play from Emby: {err}") from err

        # Only browsers resolve media without naming a media player
        kind, mime_type = _stream(media, for_browser=item.target_media_player is None)
        return PlayMedia(media_path(entry.entry_id, kind, item_id), mime_type)


async def _get_children(
    client: EmbyClient, parent: dict[str, Any]
) -> list[dict[str, Any]]:
    """Return what to show inside a library or item."""
    parent_id = parent["Id"]
    match parent.get("Type"), parent.get("CollectionType"):
        case _, "movies":
            return await client.get_items(
                ParentId=parent_id, Recursive="true", IncludeItemTypes="Movie"
            )
        case _, "tvshows":
            return await client.get_items(
                ParentId=parent_id, Recursive="true", IncludeItemTypes="Series"
            )
        case _, "music":
            return await client.get_album_artists(parent_id)
        case "MusicArtist", _:
            return await client.get_items(
                ArtistIds=parent_id, Recursive="true", IncludeItemTypes="MusicAlbum"
            )
        case (("MusicAlbum" | "Season"), _):
            return await client.get_items(
                ParentId=parent_id, SortBy="ParentIndexNumber,IndexNumber,SortName"
            )
        case "Playlist", _:
            # Keep the playlist's own order
            return await client.get_items(ParentId=parent_id, SortBy="")
    return await client.get_items(ParentId=parent_id)


def _folder(identifier: str | None, title: str) -> BrowseMediaSource:
    """Return the node for a server or the list of servers."""
    return BrowseMediaSource(
        domain=DOMAIN,
        identifier=identifier,
        media_class=MediaClass.DIRECTORY,
        media_content_type="",
        title=title,
        can_play=False,
        can_expand=True,
        can_search=True,
        search_media_classes=list(SEARCH_CLASSES),
    )


def _node(entry: EmbyConfigEntry, item: dict[str, Any]) -> BrowseMediaSource | None:
    """Convert an Emby item, or return None if it cannot be opened or played."""
    item_type = item.get("Type", "")
    can_expand = bool(item.get("IsFolder")) or item_type in EXPANDABLE_TYPES
    media_type = item.get("MediaType")
    can_play = (
        not can_expand
        and media_type in ("Audio", "Video")
        # Virtual items are placeholders, such as episodes missing from the library
        and item.get("LocationType") != "Virtual"
    )
    if not (can_expand or can_play):
        return None

    if can_expand:
        default = (MediaClass.DIRECTORY, "")
    elif media_type == "Audio":
        default = (MediaClass.MUSIC, MediaType.MUSIC)
    else:
        default = (MediaClass.VIDEO, MediaType.VIDEO)
    media_class, content_type = ITEM_TYPES.get(item_type, default)

    title = item.get("Name") or "Unknown"
    if item_type in NUMBERED_TYPES and (number := item.get("IndexNumber")) is not None:
        title = f"{number}. {title}"
    elif item_type == "Movie" and (year := item.get("ProductionYear")):
        title = f"{title} ({year})"

    item_id = item["Id"]
    return BrowseMediaSource(
        domain=DOMAIN,
        identifier=f"{entry.entry_id}/{item_id}",
        media_class=media_class,
        media_content_type=content_type,
        title=title,
        can_play=can_play,
        can_expand=can_expand,
        can_search=item_type == "CollectionFolder",
        thumbnail=media_path(entry.entry_id, "image", item_id)
        if "Primary" in (item.get("ImageTags") or {})
        else None,
    )


def _stream(item: dict[str, Any], for_browser: bool) -> tuple[str, str]:
    """Return which stream to use for an item, and its MIME type."""
    source = (item.get("MediaSources") or [{}])[0]
    # Emby can report several names for one container, such as "mov,mp4,m4a"
    containers = (source.get("Container") or item.get("Container") or "").lower()
    names = containers.split(",")
    codecs: dict[str, str | None] = {}
    for stream in source.get("MediaStreams") or []:
        codecs.setdefault(stream.get("Type"), (stream.get("Codec") or "").lower())
    audio_ok = codecs.get("Audio") in {None, *BROWSER_AUDIO_CODECS}

    match item.get("MediaType"):
        case "Audio":
            playable = BROWSER_AUDIO_CONTAINERS.intersection(names)
            if for_browser and not (playable and (audio_ok or "wav" in playable)):
                return "audio-mp3", "audio/mpeg"
            kind = "audio"
        case "Video":
            playable = BROWSER_VIDEO_CONTAINERS.intersection(names)
            video_ok = codecs.get("Video") in BROWSER_VIDEO_CODECS
            if for_browser and not (playable and video_ok and audio_ok):
                return "video-mp4", "video/mp4"
            kind = "video"
        case _:
            raise Unresolvable("Emby cannot stream this item")

    name = min(playable, default=names[0])
    mime_type = EXTRA_MIME_TYPES.get(name) or mimetypes.guess_type(f"file.{name}")[0]
    if mime_type is None or not mime_type.startswith(("audio/", "video/")):
        mime_type = "audio/mpeg" if kind == "audio" else "video/mp4"
    # Containers such as MP4 and Ogg can hold either
    return kind, f"{kind}/{mime_type.partition('/')[2]}"
