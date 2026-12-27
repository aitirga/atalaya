"""Settings › Assistant and AI: the plans, what each task uses and signing in. Only for who sees everyone."""

from __future__ import annotations

import json
from collections.abc import Awaitable, Callable
from typing import Any

from aiohttp import web

from ..viewer import Viewer
from .accounts import Agents, asking

AGENTS = web.AppKey("agents", Agents)
MAX_BODY = 8 * 1024
MAX_CODE = 2048
Identify = Callable[[web.Request], Awaitable[Viewer]]


def setup(app: web.Application, agents: Agents, identify: Identify, same_origin: Callable[[web.Request], None]) -> None:
    """`identify` says who a request is from; `same_origin` refuses what another site's page sends."""
    app[AGENTS] = agents

    @web.middleware
    async def whose(request: web.Request, handler: Any) -> web.StreamResponse:
        async def person() -> str | None:
            return (await identify(request)).person

        mark = asking.set(person)
        try:
            return await handler(request)
        finally:
            asking.reset(mark)

    async def owner(request: web.Request) -> Viewer:
        same_origin(request)
        viewer = await identify(request)
        if not viewer.everyone or viewer.guest:
            raise web.HTTPForbidden(text="only the owner of the house")
        return viewer

    def said() -> web.Response:
        return web.json_response({"ok": True, **agents.describe()}, headers={"Cache-Control": "no-store"})

    def client(request: web.Request) -> str:
        name = request.match_info["client"]
        if name not in agents.clients:
            raise web.HTTPNotFound()
        return name

    async def body(request: web.Request) -> dict[str, Any]:
        if (request.content_length or 0) > MAX_BODY:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_BODY, actual_size=request.content_length or 0)
        try:
            asked = json.loads(await request.text())
        except ValueError:
            raise web.HTTPBadRequest(text="invalid JSON") from None
        if not isinstance(asked, dict):
            raise web.HTTPBadRequest(text="expected an object")
        return asked

    async def get(request: web.Request) -> web.Response:
        await owner(request)
        return said()

    async def check(request: web.Request) -> web.Response:
        await owner(request)
        await agents.check()
        return said()

    async def choose(request: web.Request) -> web.Response:
        await owner(request)
        try:
            agents.choose(await body(request))
        except (ValueError, TypeError, AttributeError):
            return web.json_response({"ok": False, "error": "invalid choice"}, status=400)
        return said()

    async def login(request: web.Request) -> web.Response:
        viewer = await owner(request)
        name = client(request)
        if viewer.person is None:
            return web.json_response({"ok": False, "error": "unknown_person"}, status=409)
        agents.login(name, viewer.person)
        return said()

    async def code(request: web.Request) -> web.Response:
        await owner(request)
        name = client(request)
        given = str((await body(request)).get("code") or "").strip()
        if not given or len(given) > MAX_CODE or any(ch.isspace() for ch in given):
            return web.json_response({"ok": False, "error": "invalid code"}, status=400)
        if not agents.code(name, given):
            return web.json_response({"ok": False, "error": "no sign-in is waiting"}, status=409)
        return said()

    async def cancel(request: web.Request) -> web.Response:
        await owner(request)
        await agents.cancel(client(request))
        return said()

    async def logout(request: web.Request) -> web.Response:
        await owner(request)
        await agents.logout(client(request))
        return said()

    app.middlewares.append(whose)
    app.router.add_get("/api/agents", get)
    app.router.add_put("/api/agents", choose)
    app.router.add_post("/api/agents/check", check)
    app.router.add_post("/api/agents/{client}/login", login)
    app.router.add_post("/api/agents/{client}/code", code)
    app.router.add_post("/api/agents/{client}/cancel", cancel)
    app.router.add_delete("/api/agents/{client}", logout)

    async def start(_app: web.Application) -> None:
        await agents.start()

    async def stop(_app: web.Application) -> None:
        await agents.close()

    app.on_startup.append(start)
    app.on_cleanup.append(stop)
