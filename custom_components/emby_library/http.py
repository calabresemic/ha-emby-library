"""Proxy Emby images and streams, so clients never see the Emby API key."""

from __future__ import annotations

from http import HTTPStatus

import aiohttp
from aiohttp import web
from homeassistant.components.http import KEY_HASS, HomeAssistantView
from homeassistant.config_entries import ConfigEntryState

from .api import MEDIA_ENDPOINTS
from .const import DOMAIN

REQUEST_HEADERS = ("Range", "If-Range")
RESPONSE_HEADERS = (
    "Accept-Ranges",
    "Content-Length",
    "Content-Range",
    "ETag",
    "Last-Modified",
)
PASSED_STATUSES = (
    HTTPStatus.OK,
    HTTPStatus.PARTIAL_CONTENT,
    HTTPStatus.NOT_FOUND,
    HTTPStatus.REQUESTED_RANGE_NOT_SATISFIABLE,
)
CHUNK_SIZE = 64 * 1024


def media_path(entry_id: str, kind: str, item_id: str) -> str:
    """Return the path on Home Assistant that serves an item's image or stream."""
    return f"/api/{DOMAIN}/{entry_id}/{kind}/{item_id}"


class EmbyMediaView(HomeAssistantView):
    """Serve images and streams from Emby to authenticated users."""

    url = f"/api/{DOMAIN}/{{entry_id}}/{{kind}}/{{item_id:[A-Za-z0-9]+}}"
    name = f"api:{DOMAIN}:media"

    async def head(
        self, request: web.Request, entry_id: str, kind: str, item_id: str
    ) -> web.StreamResponse:
        """Answer players that check a stream before playing it."""
        return await self.get(request, entry_id, kind, item_id)

    async def get(
        self, request: web.Request, entry_id: str, kind: str, item_id: str
    ) -> web.StreamResponse:
        """Pass an image or stream through from Emby."""
        entry = request.app[KEY_HASS].config_entries.async_get_entry(entry_id)
        if (
            entry is None
            or entry.domain != DOMAIN
            or entry.state is not ConfigEntryState.LOADED
            or kind not in MEDIA_ENDPOINTS
        ):
            return web.Response(status=HTTPStatus.NOT_FOUND)

        headers = {
            name: request.headers[name]
            for name in REQUEST_HEADERS
            if name in request.headers
        }
        response: web.StreamResponse | None = None
        try:
            async with entry.runtime_data.server.client.open_media(
                request.method, kind, item_id, headers
            ) as upstream:
                if upstream.status not in PASSED_STATUSES:
                    return web.Response(status=HTTPStatus.BAD_GATEWAY)
                if upstream.status == HTTPStatus.NOT_FOUND:
                    return web.Response(status=HTTPStatus.NOT_FOUND)

                response = web.StreamResponse(status=upstream.status)
                for name in RESPONSE_HEADERS:
                    if name in upstream.headers:
                        response.headers[name] = upstream.headers[name]
                # Never let Emby serve a page or script from Home Assistant's origin
                content_type = upstream.content_type
                if not content_type.startswith(("audio/", "image/", "video/")):
                    content_type = "application/octet-stream"
                response.content_type = content_type
                response.headers["X-Content-Type-Options"] = "nosniff"
                if kind == "image":
                    response.headers["Cache-Control"] = "private, max-age=3600"

                await response.prepare(request)
                if request.method != "HEAD":
                    async for chunk in upstream.content.iter_chunked(CHUNK_SIZE):
                        await response.write(chunk)
                    await response.write_eof()
                return response
        except ConnectionResetError:
            # The player stopped or skipped to another position
            if response is not None:
                return response
            return web.Response(status=HTTPStatus.BAD_GATEWAY)
        except aiohttp.ClientError, TimeoutError:
            if response is None or not response.prepared:
                return web.Response(status=HTTPStatus.BAD_GATEWAY)
            # Part of the stream is already sent, so all we can do is cut it off
            if request.transport is not None:
                request.transport.close()
            return response
