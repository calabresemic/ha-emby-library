"""Test browsing and resolving media."""

from typing import Any
from unittest.mock import AsyncMock

import pytest
from homeassistant.components import media_source
from homeassistant.components.media_player import (
    BrowseError,
    MediaClass,
    SearchMediaQuery,
)
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.emby_library.api import EmbyError

from .conftest import ENTRY_DATA, ENTRY_OPTIONS

ROOT = "media-source://emby_library"


@pytest.fixture(autouse=True)
async def setup(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    """Set up one server."""
    assert await async_setup_component(hass, "media_source", {})
    config_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()


async def test_browse_libraries(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    client.get_libraries.return_value = [
        {
            "Id": "1",
            "Name": "Films",
            "Type": "CollectionFolder",
            "IsFolder": True,
            "CollectionType": "movies",
            "ImageTags": {"Primary": "x"},
        },
        {"Id": "2", "Name": "TV", "IsFolder": True, "CollectionType": "livetv"},
    ]
    root = await media_source.async_browse_media(hass, ROOT)
    assert [child.title for child in root.children] == ["Films"]
    assert root.can_search
    films = root.children[0]
    assert films.can_search
    assert films.media_content_id == f"{ROOT}/{config_entry.entry_id}/1"
    assert films.can_expand and not films.can_play
    assert films.thumbnail == f"/api/emby_library/{config_entry.entry_id}/image/1"


async def test_browse_several_servers(hass: HomeAssistant, client: AsyncMock) -> None:
    second = MockConfigEntry(
        domain="emby_library",
        title="Second",
        unique_id="server-2",
        data=ENTRY_DATA,
        options=ENTRY_OPTIONS,
    )
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    root = await media_source.async_browse_media(hass, ROOT)
    assert [child.title for child in root.children] == ["Test Emby", "Second"]

    # A server that is turned off is not listed, which leaves one to open directly
    hass.config_entries.async_update_entry(second, options={})
    root = await media_source.async_browse_media(hass, ROOT)
    assert root.title == "Test Emby"


async def test_turned_off(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    hass.config_entries.async_update_entry(config_entry, options={})
    server = f"{ROOT}/{config_entry.entry_id}"
    for uri in (ROOT, server, f"{server}/1"):
        with pytest.raises(BrowseError, match="off"):
            await media_source.async_browse_media(hass, uri)
    with pytest.raises(media_source.Unresolvable):
        await media_source.async_resolve_media(hass, f"{server}/1", None)
    client.get_item.assert_not_awaited()


@pytest.mark.parametrize(
    ("parent", "child", "query", "title"),
    [
        (
            {"Type": "CollectionFolder", "CollectionType": "movies", "IsFolder": True},
            {
                "Type": "Movie",
                "MediaType": "Video",
                "Name": "A",
                "ProductionYear": 1999,
            },
            {"ParentId": "9", "Recursive": "true", "IncludeItemTypes": "Movie"},
            "A (1999)",
        ),
        (
            {"Type": "CollectionFolder", "CollectionType": "tvshows", "IsFolder": True},
            {"Type": "Series", "Name": "Show"},
            {"ParentId": "9", "Recursive": "true", "IncludeItemTypes": "Series"},
            "Show",
        ),
        (
            {"Type": "Season", "IsFolder": True},
            {
                "Type": "Episode",
                "MediaType": "Video",
                "Name": "Pilot",
                "IndexNumber": 1,
            },
            {"ParentId": "9", "SortBy": "ParentIndexNumber,IndexNumber,SortName"},
            "1. Pilot",
        ),
        (
            {"Type": "MusicArtist"},
            {"Type": "MusicAlbum", "Name": "Album"},
            {"ArtistIds": "9", "Recursive": "true", "IncludeItemTypes": "MusicAlbum"},
            "Album",
        ),
        (
            {"Type": "Folder", "IsFolder": True},
            {"Type": "Video", "MediaType": "Video", "Name": "Clip"},
            {"ParentId": "9"},
            "Clip",
        ),
    ],
)
async def test_browse_item(
    hass: HomeAssistant,
    client: AsyncMock,
    config_entry: MockConfigEntry,
    parent: dict[str, Any],
    child: dict[str, Any],
    query: dict[str, str],
    title: str,
) -> None:
    client.get_item.return_value = {"Id": "9", "Name": "Parent", **parent}
    client.get_items.return_value = [
        {"Id": "10", **child},
        {"Id": "11", "Name": "Photo", "MediaType": "Photo"},
        {"Id": "12", "Name": "Gone", "MediaType": "Video", "LocationType": "Virtual"},
    ]
    result = await media_source.async_browse_media(
        hass, f"{ROOT}/{config_entry.entry_id}/9"
    )
    client.get_items.assert_awaited_once_with(**query)
    assert [node.title for node in result.children] == [title]
    assert result.children[0].can_play is ("MediaType" in child)
    assert result.children[0].can_expand is ("MediaType" not in child)
    assert result.not_shown == 2


async def test_browse_music(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    client.get_item.return_value = {
        "Id": "9",
        "Type": "CollectionFolder",
        "CollectionType": "music",
        "IsFolder": True,
    }
    client.get_album_artists.return_value = [
        {"Id": "10", "Type": "MusicArtist", "Name": "Band"}
    ]
    result = await media_source.async_browse_media(
        hass, f"{ROOT}/{config_entry.entry_id}/9"
    )
    client.get_album_artists.assert_awaited_once_with("9")
    assert [node.title for node in result.children] == ["Band"]


async def test_errors(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    server = f"{ROOT}/{config_entry.entry_id}"
    for bad in (f"{ROOT}/nope/1", f"{server}/..", f"{server}/1/2"):
        with pytest.raises(BrowseError):
            await media_source.async_browse_media(hass, bad)
        with pytest.raises(media_source.Unresolvable):
            await media_source.async_resolve_media(hass, bad, None)

    client.get_item.side_effect = EmbyError("offline")
    with pytest.raises(BrowseError):
        await media_source.async_browse_media(hass, f"{server}/1")
    with pytest.raises(media_source.Unresolvable):
        await media_source.async_resolve_media(hass, f"{server}/1", None)

    assert await hass.config_entries.async_unload(config_entry.entry_id)
    with pytest.raises(BrowseError):
        await media_source.async_browse_media(hass, server)


@pytest.mark.parametrize(
    ("media_type", "container", "codecs", "browser", "player"),
    [
        (
            "Video",
            "mov,mp4,m4a",
            {"Video": "h264", "Audio": "aac"},
            ("video", "video/mp4"),
            ("video", "video/mp4"),
        ),
        (
            "Video",
            "mkv",
            {"Video": "h264", "Audio": "aac"},
            ("video-mp4", "video/mp4"),
            ("video", "video/x-matroska"),
        ),
        (
            "Video",
            "mp4",
            {"Video": "hevc", "Audio": "aac"},
            ("video-mp4", "video/mp4"),
            ("video", "video/mp4"),
        ),
        (
            "Video",
            "mp4",
            {"Video": "h264", "Audio": "ac3"},
            ("video-mp4", "video/mp4"),
            ("video", "video/mp4"),
        ),
        (
            "Audio",
            "flac",
            {"Audio": "flac"},
            ("audio", "audio/flac"),
            ("audio", "audio/flac"),
        ),
        (
            "Audio",
            "m4a",
            {"Audio": "alac"},
            ("audio-mp3", "audio/mpeg"),
            ("audio", "audio/mp4"),
        ),
    ],
)
async def test_resolve(
    hass: HomeAssistant,
    client: AsyncMock,
    config_entry: MockConfigEntry,
    media_type: str,
    container: str,
    codecs: dict[str, str],
    browser: tuple[str, str],
    player: tuple[str, str],
) -> None:
    client.get_item.return_value = {
        "Id": "5",
        "MediaType": media_type,
        "MediaSources": [
            {
                "Container": container,
                "MediaStreams": [{"Type": k, "Codec": v} for k, v in codecs.items()],
            }
        ],
    }
    uri = f"{ROOT}/{config_entry.entry_id}/5"
    for target, (kind, mime_type) in ((None, browser), ("media_player.tv", player)):
        media = await media_source.async_resolve_media(hass, uri, target)
        assert media.url == f"/api/emby_library/{config_entry.entry_id}/{kind}/5"
        assert media.mime_type == mime_type


async def test_search(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    client.search.return_value = [
        {
            "Id": "3",
            "Type": "Episode",
            "MediaType": "Video",
            "Name": "Pilot",
            "SeriesName": "Show",
            "ParentIndexNumber": 1,
            "IndexNumber": 1,
        },
        {"Id": "4", "Type": "Book", "Name": "Pilot"},
    ]
    server = f"{ROOT}/{config_entry.entry_id}"

    found = await media_source.async_search_media(
        hass, ROOT, SearchMediaQuery(search_query=" pilot ")
    )
    assert [node.title for node in found.result] == ["Show S01E01: Pilot"]
    assert found.result[0].media_content_id == f"{server}/3"
    term, types, _, parent = client.search.await_args.args
    assert (term, parent) == ("pilot", None)
    assert {"Movie", "Episode", "Audio"} <= set(types.split(","))

    await media_source.async_search_media(
        hass,
        f"{server}/9",
        SearchMediaQuery(
            search_query="pilot",
            media_filter_classes=[MediaClass.MOVIE, MediaClass.TV_SHOW],
        ),
    )
    _, types, _, parent = client.search.await_args.args
    assert (types, parent) == ("Movie,Series", "9")

    client.search.reset_mock()
    for query in (
        SearchMediaQuery(search_query="  "),
        SearchMediaQuery(search_query="a", media_filter_classes=[MediaClass.GAME]),
    ):
        assert not (await media_source.async_search_media(hass, ROOT, query)).result
    client.search.assert_not_awaited()

    query = SearchMediaQuery(search_query="a")
    client.search.side_effect = EmbyError("offline")
    with pytest.raises(BrowseError):
        await media_source.async_search_media(hass, ROOT, query)

    client.search.reset_mock()
    hass.config_entries.async_update_entry(config_entry, options={})
    for uri in (ROOT, server):
        with pytest.raises(BrowseError, match="off"):
            await media_source.async_search_media(hass, uri, query)
    client.search.assert_not_awaited()
