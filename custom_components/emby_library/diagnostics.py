"""Diagnostics download for the Emby Library integration.

Only named fields are included, so that people can share the file in public. It
must not contain addresses, keys, IDs, or the names of people, devices or media.
"""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import CONF_URL, CONF_VERIFY_SSL
from homeassistant.core import HomeAssistant
from yarl import URL

from .const import CONF_MEDIA_BROWSING
from .coordinator import EmbyConfigEntry, EmbyCoordinator


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: EmbyConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a config entry."""
    url = URL(entry.data[CONF_URL])
    result: dict[str, Any] = {
        "config": {
            "scheme": url.scheme,
            "port": url.port,
            "has_path": url.path not in ("", "/"),
            "verify_ssl": entry.data[CONF_VERIFY_SSL],
            "media_browsing": entry.options.get(CONF_MEDIA_BROWSING, False),
        }
    }
    if entry.state is not ConfigEntryState.LOADED:
        return result

    data = entry.runtime_data
    server, library = data.server.data, data.library.data
    return result | {
        "live_updates": data.sessions.push_active,
        "polling": {
            "server": _polling(data.server),
            "library": _polling(data.library),
            "sessions": _polling(data.sessions),
        },
        "server": {
            "version": server.version,
            "update_available": server.update_available,
            "restart_pending": server.restart_pending,
            "can_restart": server.can_restart,
        },
        "library": {
            "counts": {
                key: value
                for key, value in library.counts.items()
                if isinstance(value, int)
            },
            "latest_movies": len(library.movies),
            "latest_episodes": len(library.episodes),
            "latest_albums": len(library.albums),
        },
        "sessions": [_session(session) for session in data.sessions.data],
    }


def _polling(coordinator: EmbyCoordinator[Any]) -> dict[str, Any]:
    """Describe a coordinator. Error messages can contain the server's address."""
    error = coordinator.last_exception
    cause = error.__cause__ if error else None
    # UpdateFailed wraps EmbyError, which wraps the original error
    while cause is not None and cause.__cause__ is not None:
        cause = cause.__cause__
    interval = coordinator.update_interval
    return {
        "last_update_success": coordinator.last_update_success,
        "error": type(cause or error).__name__ if error else None,
        "interval_seconds": interval.total_seconds() if interval else None,
    }


def _session(session: dict[str, Any]) -> dict[str, Any]:
    """Describe how something is playing, but not what, where or by whom."""
    play_state = session.get("PlayState") or {}
    item = session.get("NowPlayingItem") or {}
    transcoding = session.get("TranscodingInfo") or {}
    return {
        "client": session.get("Client"),
        "client_version": session.get("ApplicationVersion"),
        "item_type": item.get("Type"),
        "container": item.get("Container"),
        "paused": play_state.get("IsPaused"),
        "play_method": play_state.get("PlayMethod"),
        "transcoding_video_codec": transcoding.get("VideoCodec"),
        "transcoding_audio_codec": transcoding.get("AudioCodec"),
    }
