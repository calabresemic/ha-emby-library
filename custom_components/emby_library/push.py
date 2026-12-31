"""Live updates over Emby's WebSocket, with polling as the fallback."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from typing import Any

import aiohttp

from .coordinator import EmbyConfigEntry, EmbyData, playing_sessions

_LOGGER = logging.getLogger(__name__)

MIN_RETRY_DELAY = 5
MAX_RETRY_DELAY = 60


async def async_listen(entry: EmbyConfigEntry) -> None:
    """Stay connected to the server until cancelled."""
    data = entry.runtime_data
    delay = MIN_RETRY_DELAY
    while True:
        connected = False
        try:
            async with data.server.client.connect_websocket(entry.entry_id) as socket:
                # Ask for the sessions whenever they change, at most every 1.5 seconds
                await socket.send_json(
                    {"MessageType": "SessionsStart", "Data": "0,1500"}
                )
                connected = True
                _LOGGER.debug("Connected to Emby's WebSocket")
                await _async_set_push(data, True)
                async for message in socket:
                    if message.type is aiohttp.WSMsgType.TEXT:
                        delay = MIN_RETRY_DELAY
                        await _async_handle(data, message)
            _LOGGER.debug("Emby closed the WebSocket")
        except (aiohttp.ClientError, OSError) as err:
            _LOGGER.debug("Emby WebSocket unavailable: %r", err)

        if connected:
            await _async_set_push(data, False)
        await asyncio.sleep(delay)
        delay = min(delay * 2, MAX_RETRY_DELAY)


async def _async_set_push(data: EmbyData, active: bool) -> None:
    """Switch between live updates and polling, catching up on what was missed."""
    for coordinator in (data.server, data.sessions):
        coordinator.set_push(active)
        await coordinator.async_request_refresh()


async def _async_handle(data: EmbyData, message: aiohttp.WSMessage) -> None:
    """Apply one message from the server."""
    try:
        content: Any = message.json()
    except ValueError:
        return
    if not isinstance(content, dict):
        return

    match content.get("MessageType"):
        case "Sessions" if isinstance(sessions := content.get("Data"), list):
            data.sessions.async_set_updated_data(playing_sessions(sessions))
        case "RestartRequired":
            data.server.async_set_updated_data(
                replace(data.server.data, restart_pending=True)
            )
        case "LibraryChanged":
            # Emby may send this only to signed-in users, so polling continues too
            await data.library.async_request_refresh()
