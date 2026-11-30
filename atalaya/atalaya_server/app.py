"""The web server: static files and one WebSocket per browser."""

from __future__ import annotations

import asyncio
import contextlib
import json
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from . import __version__
from .hub import Hub, HubError, log
from .policy import PolicyError, validate_call, validate_history

HUB = web.AppKey("hub", Hub)
_SAME_ORIGIN = web.AppKey("same_origin", bool)

_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    "connect-src 'self' ws: wss:; frame-ancestors 'self'; base-uri 'none'; form-action 'none'"
)
MAX_BROWSER_MESSAGE = 16 * 1024


def create_app(
    hub: Hub,
    *,
    static_dir: Path,
    trusted_ip: str | None = None,
    require_same_origin: bool = True,
) -> web.Application:
    """Build the app.

    `trusted_ip` restricts every request to one peer: inside Home Assistant that
    is the ingress gateway, which has already authenticated the user.
    `require_same_origin` rejects WebSockets opened by other websites, which
    matters when the server runs unauthenticated on a developer's machine.
    """

    @web.middleware
    async def guard(request: web.Request, handler: Any) -> web.StreamResponse:
        if trusted_ip is not None and request.remote != trusted_ip:
            raise web.HTTPForbidden(text="Open Atalaya from the Home Assistant sidebar.")
        response = await handler(request)
        if not response.prepared:
            response.headers.setdefault("Cache-Control", "no-cache")
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            response.headers["Content-Security-Policy"] = _CONTENT_SECURITY_POLICY
        return response

    async def index(_request: web.Request) -> web.FileResponse:
        return web.FileResponse(static_dir / "index.html")

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "version": __version__, "mode": hub.mode, "connected": hub.connected})

    app = web.Application(middlewares=[guard])
    app[HUB] = hub
    app[_SAME_ORIGIN] = require_same_origin
    app.router.add_get("/", index)
    app.router.add_get("/api/health", health)
    app.router.add_get("/api/ws", _websocket)
    app.router.add_static("/static", static_dir / "static")
    app.cleanup_ctx.append(_run_hub)
    return app


async def _run_hub(app: web.Application):
    task = asyncio.create_task(app[HUB].run())
    yield
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


def _is_same_origin(request: web.Request) -> bool:
    origin = request.headers.get("Origin")
    return origin is not None and urlsplit(origin).netloc == request.host


async def _websocket(request: web.Request) -> web.WebSocketResponse:
    hub = request.app[HUB]
    if request.app[_SAME_ORIGIN] and not _is_same_origin(request):
        raise web.HTTPForbidden(text="cross-origin WebSocket refused")

    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=MAX_BROWSER_MESSAGE)
    await ws.prepare(request)
    user = request.headers.get("X-Remote-User-Display-Name") or request.headers.get("X-Remote-User-Name")
    queue = hub.attach()
    await ws.send_json({**hub.snapshot(), "user": user, "app_version": __version__})

    async def pump() -> None:
        while True:
            message = await queue.get()
            if message.get("type") == "bye":
                await ws.close()
                return
            await ws.send_json(message)

    sender = asyncio.create_task(pump())
    try:
        async for message in ws:
            if message.type is WSMsgType.TEXT:
                await ws.send_json(await _answer(hub, message.data, user))
    except ConnectionError:
        pass
    finally:
        hub.detach(queue)
        sender.cancel()
    return ws


async def _answer(hub: Hub, raw: str, user: str | None) -> dict[str, Any]:
    try:
        request = json.loads(raw)
        if not isinstance(request, dict):
            raise ValueError
    except ValueError:
        return {"type": "result", "id": None, "ok": False, "error": "invalid message"}

    ident, kind = request.get("id"), request.get("type")
    try:
        if kind == "call":
            domain, service, target, data = validate_call(request)
            await hub.call_service(domain, service, target, data)
            log.info("%s called %s.%s on %s", user or "someone", domain, service, target)
            result: Any = None
        elif kind == "history":
            result = await hub.history(*validate_history(request))
        elif kind == "integrations":
            result = await hub.integrations()
        else:
            raise PolicyError("unknown request")
    except (PolicyError, HubError) as error:
        return {"type": "result", "id": ident, "ok": False, "error": str(error)}
    return {"type": "result", "id": ident, "ok": True, "data": result}
