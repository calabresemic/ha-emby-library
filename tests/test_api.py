"""Test the API client against a local HTTP server."""

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer

from custom_components.emby_library.api import (
    EmbyAuthError,
    EmbyClient,
    EmbyError,
    normalize_url,
)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://emby.test:8096", "http://emby.test:8096"),
        (" http://emby.test:8096/ ", "http://emby.test:8096"),
        ("https://emby.test/emby/", "https://emby.test"),
        ("https://example.test/media/emby?x=1#y", "https://example.test/media"),
    ],
)
def test_normalize_url(value: str, expected: str) -> None:
    assert normalize_url(value) == expected


@pytest.mark.parametrize("value", ["", "emby.test", "emby.test:8096", "ftp://emby"])
def test_normalize_url_rejects(value: str) -> None:
    with pytest.raises(ValueError):
        normalize_url(value)


async def test_client(socket_enabled: None) -> None:
    scans = 0
    restart_drops_connection = True

    def authorized(request: web.Request) -> None:
        if request.headers.get("X-Emby-Token") != "good":
            raise web.HTTPUnauthorized

    async def info(request: web.Request) -> web.Response:
        authorized(request)
        return web.json_response(
            {
                "Id": "abc",
                "ServerName": "Den",
                "HasUpdateAvailable": True,
                "HasPendingRestart": False,
            }
        )

    async def counts(request: web.Request) -> web.Response:
        return web.Response(text="not json")

    async def sessions(request: web.Request) -> web.Response:
        raise web.HTTPFound("/emby/System/Info")

    async def refresh(request: web.Request) -> web.Response:
        nonlocal scans
        authorized(request)
        scans += 1
        return web.Response(status=204)

    async def restart(request: web.Request) -> web.Response:
        authorized(request)
        if restart_drops_connection:
            request.transport.close()
            return web.Response()
        raise web.HTTPInternalServerError

    app = web.Application()
    app.router.add_post("/emby/System/Restart", restart)
    app.router.add_get("/emby/System/Info", info)
    app.router.add_get("/emby/Items/Counts", counts)
    app.router.add_get("/emby/Sessions", sessions)
    app.router.add_post("/emby/Library/Refresh", refresh)

    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        url = str(server.make_url("")).rstrip("/")
        client = EmbyClient(session, url, "good")

        info_result = await client.get_server_info()
        assert info_result.id == "abc"
        assert info_result.update_available is True
        assert info_result.restart_pending is False
        assert info_result.can_restart is None

        await client.restart()  # Losing the connection means it is restarting
        restart_drops_connection = False
        with pytest.raises(EmbyError, match="HTTP 500"):
            await client.restart()
        with pytest.raises(EmbyAuthError):
            await EmbyClient(session, url, "bad").restart()

        await client.scan_library()
        assert scans == 1
        with pytest.raises(EmbyError):
            await client.get_item_counts()
        with pytest.raises(EmbyError, match="HTTP 302"):
            await client.get_sessions()
        with pytest.raises(EmbyAuthError):
            await EmbyClient(session, url, "bad").get_server_info()


async def test_items_and_media(socket_enabled: None) -> None:
    requests: list[web.Request] = []

    async def items(request: web.Request) -> web.Response:
        requests.append(request)
        if request.query.get("Ids") == "gone":
            return web.json_response({"Items": []})
        return web.json_response({"Items": [{"Id": "1"}, {"Name": "no id"}]})

    async def media(request: web.Request) -> web.Response:
        requests.append(request)
        return web.Response(body=b"data", content_type="video/mp4")

    app = web.Application()
    for path in ("Items", "Library/MediaFolders", "Artists/AlbumArtists"):
        app.router.add_get(f"/emby/{path}", items)
    app.router.add_get("/emby/Videos/{id}/{name}", media)

    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        client = EmbyClient(session, str(server.make_url("")).rstrip("/"), "good")

        assert await client.get_libraries() == [{"Id": "1"}]
        assert await client.get_album_artists("7") == [{"Id": "1"}]
        assert requests[-1].query["ParentId"] == "7"
        assert await client.get_items(ParentId="8") == [{"Id": "1"}]
        assert requests[-1].query["SortBy"] == "SortName"
        assert await client.get_item("1") == {"Id": "1"}
        with pytest.raises(EmbyError, match="no longer exists"):
            await client.get_item("gone")

        headers = {"Range": "bytes=0-1"}
        async with client.open_media("GET", "video", "1", headers) as response:
            assert await response.read() == b"data"
        assert requests[-1].headers["Range"] == "bytes=0-1"
        assert requests[-1].headers["X-Emby-Token"] == "good"
        async with client.open_media("GET", "video-mp4", "1", headers) as response:
            assert response.status == 200
        assert requests[-1].path == "/emby/Videos/1/stream.mp4"
        assert "Range" not in requests[-1].headers


async def test_latest_and_websocket(socket_enabled: None) -> None:
    requests: list[web.Request] = []

    async def items(request: web.Request) -> web.Response:
        requests.append(request)
        return web.json_response(
            {"Items": [{"Id": "1"}, {"Id": "2", "LocationType": "Virtual"}]}
        )

    async def websocket(request: web.Request) -> web.WebSocketResponse:
        requests.append(request)
        socket = web.WebSocketResponse()
        await socket.prepare(request)
        await socket.send_json(await socket.receive_json())
        await socket.close()
        return socket

    app = web.Application()
    app.router.add_get("/emby/Items", items)
    app.router.add_get("/", websocket)

    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        client = EmbyClient(session, str(server.make_url("")).rstrip("/"), "good")

        assert await client.get_latest("Movie", 5) == [{"Id": "1"}]
        query = requests[-1].query
        assert query["SortBy"] == "DateCreated"
        assert query["SortOrder"] == "Descending"
        assert query["Limit"] == "5"

        await client.search("a & b", "Movie,Series", 9, "7")
        query = requests[-1].query
        assert query["SearchTerm"] == "a & b"
        assert query["IncludeItemTypes"] == "Movie,Series"
        assert query["ParentId"] == "7"
        await client.search("a", "Movie", 9, None)
        assert "ParentId" not in requests[-1].query

        async with client.connect_websocket("device") as socket:
            await socket.send_json({"echo": True})
            assert await socket.receive_json() == {"echo": True}
        assert dict(requests[-1].query) == {"deviceId": "device"}
        assert requests[-1].headers["X-Emby-Token"] == "good"


async def test_collection_count(socket_enabled: None) -> None:
    collections: dict[str, object] = {"Items": [{"Id": "1"}], "TotalRecordCount": 7}

    async def counts(request: web.Request) -> web.Response:
        return web.json_response({"MovieCount": 3, "BoxSetCount": 0})

    async def items(request: web.Request) -> web.Response:
        assert request.query["IncludeItemTypes"] == "BoxSet"
        return web.json_response(collections)

    app = web.Application()
    app.router.add_get("/emby/Items/Counts", counts)
    app.router.add_get("/emby/Items", items)

    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        client = EmbyClient(session, str(server.make_url("")).rstrip("/"), "good")
        assert await client.get_item_counts() == {"MovieCount": 3, "BoxSetCount": 7}
        del collections["TotalRecordCount"]
        assert await client.get_item_counts() == {"MovieCount": 3, "BoxSetCount": 0}
