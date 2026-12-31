"""Test the diagnostics download."""

import json
from unittest.mock import AsyncMock

import aiohttp
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.emby_library.api import EmbyError
from custom_components.emby_library.diagnostics import (
    async_get_config_entry_diagnostics,
)


async def test_diagnostics(
    hass: HomeAssistant, client: AsyncMock, config_entry: MockConfigEntry
) -> None:
    client.get_sessions.return_value = [
        {
            "Id": "private-session",
            "UserName": "private-user",
            "DeviceName": "private-device",
            "DeviceId": "private-device-id",
            "RemoteEndPoint": "private-ip",
            "Client": "Emby Web",
            "ApplicationVersion": "4.9",
            "NowPlayingItem": {
                "Id": "private-item",
                "Name": "private-title",
                "Path": "/private/path",
                "Type": "Movie",
                "Container": "mkv",
            },
            "PlayState": {"PlayMethod": "Transcode", "IsPaused": False},
            "TranscodingInfo": {"VideoCodec": "h264", "AudioCodec": "aac"},
        }
    ]
    config_entry.add_to_hass(hass)
    before_setup = await async_get_config_entry_diagnostics(hass, config_entry)
    assert list(before_setup) == ["config"]

    assert await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    # Errors name the kind of failure, but not the address in its message
    cause = aiohttp.ClientConnectionError("private-host")
    error = EmbyError("private-host")
    error.__cause__ = cause
    client.get_item_counts.side_effect = error
    await config_entry.runtime_data.library.async_refresh()

    result = await async_get_config_entry_diagnostics(hass, config_entry)
    assert result["config"] == {
        "scheme": "http",
        "port": 8096,
        "has_path": False,
        "verify_ssl": True,
        "media_browsing": True,
    }
    assert result["live_updates"] is False
    assert result["server"]["version"] == "4.9.0.0"
    assert result["library"]["counts"] == {"MovieCount": 12, "SeriesCount": 3}
    assert result["polling"]["server"]["error"] is None
    assert result["polling"]["library"] == {
        "last_update_success": False,
        "error": "ClientConnectionError",
        "interval_seconds": 300,
    }
    assert result["sessions"] == [
        {
            "client": "Emby Web",
            "client_version": "4.9",
            "item_type": "Movie",
            "container": "mkv",
            "paused": False,
            "play_method": "Transcode",
            "transcoding_video_codec": "h264",
            "transcoding_audio_codec": "aac",
        }
    ]

    text = json.dumps(result)
    for private in ("private", "test-key", "emby.test", "server-1", "Test Emby"):
        assert private not in text
    for title in ("Newest", "Pilot"):
        assert title not in text
