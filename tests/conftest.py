"""Fixtures for the Emby Library tests."""

from collections.abc import Generator
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from homeassistant.const import CONF_API_KEY, CONF_URL, CONF_VERIFY_SSL
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.emby_library.api import EmbyClient, ServerInfo
from custom_components.emby_library.const import CONF_MEDIA_BROWSING, DOMAIN

ENTRY_DATA = {
    CONF_URL: "http://emby.test:8096",
    CONF_API_KEY: "test-key",
    CONF_VERIFY_SSL: True,
}
LATEST = {
    "Movie": [
        {
            "Id": "1",
            "Type": "Movie",
            "Name": "Newest",
            "ProductionYear": 2026,
            "DateCreated": "2026-12-31T10:00:00Z",
        },
        {"Id": "2", "Type": "Movie", "Name": "Older"},
    ],
    "Episode": [
        {
            "Id": "3",
            "Type": "Episode",
            "Name": "Pilot",
            "SeriesName": "Show",
            "ParentIndexNumber": 1,
            "IndexNumber": 2,
        }
    ],
    "MusicAlbum": [],
}
ENTRY_OPTIONS = {CONF_MEDIA_BROWSING: True}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Let Home Assistant load the integration from this repository."""


@pytest.fixture
def config_entry() -> MockConfigEntry:
    """Return a config entry for the test server."""
    return MockConfigEntry(
        domain=DOMAIN,
        title="Test Emby",
        unique_id="server-1",
        data=ENTRY_DATA,
        options=ENTRY_OPTIONS,
    )


@pytest.fixture
def client() -> Generator[AsyncMock]:
    """Replace the Emby client everywhere it is created."""
    mock = AsyncMock(spec=EmbyClient)
    mock.get_server_info.return_value = ServerInfo(
        "server-1",
        "Test Emby",
        "4.9.0.0",
        update_available=True,
        restart_pending=False,
        can_restart=True,
    )
    mock.get_item_counts.return_value = {"MovieCount": 12, "SeriesCount": 3}
    mock.connect_websocket.side_effect = aiohttp.ClientConnectionError
    mock.get_latest.side_effect = lambda item_type, limit: LATEST[item_type]
    mock.get_sessions.return_value = [
        {"Id": "idle"},
        {
            "Id": "direct",
            "NowPlayingItem": {"Name": "A"},
            "PlayState": {"PlayMethod": "DirectPlay"},
        },
        {
            "Id": "transcode",
            "NowPlayingItem": {"Name": "B"},
            "PlayState": {"PlayMethod": "Transcode"},
        },
    ]
    with (
        patch("custom_components.emby_library.EmbyClient", return_value=mock),
        patch(
            "custom_components.emby_library.config_flow.EmbyClient", return_value=mock
        ),
    ):
        yield mock
