"""Test live updates from a simulated Emby server."""

import asyncio
from collections.abc import AsyncGenerator, Callable
from typing import Any
from unittest.mock import patch

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.emby_library.const import (
    PUSH_SCAN_INTERVAL,
    SESSIONS_SCAN_INTERVAL,
)

from .conftest import ENTRY_DATA

STREAMS = "sensor.mock_title_active_streams"
PLAYING = {"Id": "a", "NowPlayingItem": {"Name": "A"}}


class FakeEmby:
    """Server state that tests can change."""

    def __init__(self) -> None:
        self.sockets: asyncio.Queue[web.WebSocketResponse] = asyncio.Queue()
        self.movies: list[dict[str, Any]] = [
            {"Id": "0", "Type": "Movie", "Name": "Old"}
        ]
        self.refuse_sockets = False

    async def api(self, request: web.Request) -> web.Response:
        if request.path.endswith("/Sessions"):
            return web.json_response([])
        if request.path.endswith("/Items"):
            is_movies = request.query["IncludeItemTypes"] == "Movie"
            return web.json_response({"Items": self.movies if is_movies else []})
        return web.json_response(
            {"Id": "server-1", "ServerName": "Mock Title", "HasPendingRestart": False}
        )

    async def websocket(self, request: web.Request) -> web.WebSocketResponse:
        if self.refuse_sockets:
            raise web.HTTPForbidden
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        assert (await socket.receive_json())["MessageType"] == "SessionsStart"
        await self.sockets.put(socket)
        async for _ in socket:
            pass
        return socket


async def wait_for(check: Callable[[], bool]) -> None:
    """Wait for a change that arrives over the network."""
    async with asyncio.timeout(5):
        while not check():  # noqa: ASYNC110
            await asyncio.sleep(0.01)


@pytest.fixture
async def emby(socket_enabled: None) -> AsyncGenerator[tuple[FakeEmby, str]]:
    """Run a simulated server."""
    fake = FakeEmby()
    app = web.Application()
    app.router.add_get("/", fake.websocket)
    app.router.add_get("/emby/{path:.*}", fake.api)
    async with TestServer(app) as server:
        yield fake, str(server.make_url("")).rstrip("/")


async def test_push(hass: HomeAssistant, emby: tuple[FakeEmby, str]) -> None:
    fake, url = emby
    entry = MockConfigEntry(
        domain="emby_library", unique_id="server-1", data={**ENTRY_DATA, CONF_URL: url}
    )
    entry.add_to_hass(hass)

    def state(entity_id: str) -> str:
        return hass.states.get(entity_id).state

    with patch("custom_components.emby_library.push.MIN_RETRY_DELAY", 0.01):
        assert await hass.config_entries.async_setup(entry.entry_id)
        sessions = entry.runtime_data.sessions
        socket = await asyncio.wait_for(fake.sockets.get(), 5)
        await wait_for(lambda: sessions.update_interval == PUSH_SCAN_INTERVAL)
        await hass.async_block_till_done()
        assert state(STREAMS) == "0"
        assert state("sensor.mock_title_latest_movie") == "Old"

        # Unusable messages must not break the connection
        await socket.send_str("not json")
        await socket.send_json(["unexpected"])
        await socket.send_json({"MessageType": "Sessions", "Data": "unexpected"})
        await socket.send_json({"MessageType": "Sessions", "Data": [PLAYING, {}, None]})
        await wait_for(lambda: state(STREAMS) == "1")

        await socket.send_json({"MessageType": "RestartRequired", "Data": ""})
        await wait_for(
            lambda: state("binary_sensor.mock_title_restart_pending") == "on"
        )

        fake.movies = [{"Id": "1", "Type": "Movie", "Name": "New"}]
        await socket.send_json({"MessageType": "LibraryChanged", "Data": {}})
        await wait_for(lambda: state("sensor.mock_title_latest_movie") == "New")

        # Reconnects after the server closes the connection
        await socket.close()
        socket = await asyncio.wait_for(fake.sockets.get(), 5)
        await wait_for(lambda: sessions.update_interval == PUSH_SCAN_INTERVAL)

    # Falls back to polling while there is no connection
    fake.refuse_sockets = True
    await socket.close()
    await wait_for(lambda: sessions.update_interval == SESSIONS_SCAN_INTERVAL)

    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
