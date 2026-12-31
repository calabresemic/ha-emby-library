"""Test the proxy from a simulated Emby server through Home Assistant."""

from collections.abc import AsyncGenerator

import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.components.media_player import async_process_play_media_url
from homeassistant.const import CONF_URL
from homeassistant.core import HomeAssistant
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from .conftest import ENTRY_DATA, ENTRY_OPTIONS

BODY = b"0123456789"


@pytest.fixture
async def base_path(hass: HomeAssistant, socket_enabled: None) -> AsyncGenerator[str]:
    """Set up the integration against a simulated server."""

    def authorized(request: web.Request) -> None:
        if request.headers.get("X-Emby-Token") != "test-key":
            raise web.HTTPUnauthorized

    async def api(request: web.Request) -> web.Response:
        authorized(request)
        if request.path.endswith("/Sessions"):
            return web.json_response([])
        return web.json_response({"Id": "server-1", "ServerName": "Test Emby"})

    async def video(request: web.Request) -> web.Response:
        authorized(request)
        assert request.query["Static"] == "true"
        assert "api_key" not in request.query
        if request.headers.get("Range") == "bytes=2-4":
            return web.Response(
                status=206,
                body=BODY[2:5],
                content_type="video/mp4",
                headers={"Content-Range": "bytes 2-4/10", "Accept-Ranges": "bytes"},
            )
        return web.Response(body=BODY, content_type="video/mp4")

    async def image(request: web.Request) -> web.Response:
        authorized(request)
        if request.match_info["id"] == "bad":
            raise web.HTTPInternalServerError(text="secret detail")
        if request.match_info["id"] == "html":
            return web.Response(text="<script>", content_type="text/html")
        return web.Response(body=b"png", content_type="image/png")

    app = web.Application()
    for path in ("System/Info", "Items/Counts", "Items", "Sessions"):
        app.router.add_get(f"/emby/{path}", api)
    app.router.add_get("/emby/Videos/{id}/stream", video)
    app.router.add_get("/emby/Items/{id}/Images/Primary", image)

    async with TestServer(app) as server:
        entry = MockConfigEntry(
            domain="emby_library",
            unique_id="server-1",
            data={**ENTRY_DATA, CONF_URL: str(server.make_url("")).rstrip("/")},
            options=ENTRY_OPTIONS,
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        yield f"/api/emby_library/{entry.entry_id}"


async def test_proxy(base_path: str, hass_client: ClientSessionGenerator) -> None:
    client = await hass_client()

    response = await client.get(f"{base_path}/video/1")
    assert response.status == 200
    assert response.content_type == "video/mp4"
    assert await response.read() == BODY

    response = await client.get(f"{base_path}/video/1", headers={"Range": "bytes=2-4"})
    assert response.status == 206
    assert response.headers["Content-Range"] == "bytes 2-4/10"
    assert await response.read() == BODY[2:5]

    response = await client.head(f"{base_path}/video/1")
    assert response.status == 200
    assert response.headers["Content-Length"] == "10"

    response = await client.get(f"{base_path}/image/1")
    assert await response.read() == b"png"

    response = await client.get(f"{base_path}/image/html")
    assert response.content_type == "application/octet-stream"

    response = await client.get(f"{base_path}/image/bad")
    assert response.status == 502
    assert "secret" not in await response.text()

    for path in ("/api/emby_library/nope/video/1", f"{base_path}/other/1"):
        assert (await client.get(path)).status == 404


async def test_access(
    hass: HomeAssistant, base_path: str, hass_client_no_auth: ClientSessionGenerator
) -> None:
    client = await hass_client_no_auth()
    assert (await client.get(f"{base_path}/video/1")).status == 401

    signed = async_process_play_media_url(
        hass, f"{base_path}/video/1", allow_relative_url=True
    )
    assert (await client.get(signed)).status == 200
    # A link to one item must not open another
    other = signed.replace("/video/1?", "/video/2?")
    assert (await client.get(other)).status == 401


async def test_turned_off(
    hass: HomeAssistant, base_path: str, hass_client: ClientSessionGenerator
) -> None:
    entry = hass.config_entries.async_entries("emby_library")[0]
    hass.config_entries.async_update_entry(entry, options={})
    client = await hass_client()
    for kind in ("video", "image"):
        assert (await client.get(f"{base_path}/{kind}/1")).status == 404
