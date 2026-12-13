"""Spotify in Casa, and the party QR that also gives guests the list (guests.py).

A guest's pass is not a device key: with it the list can be seen, searched and added
to while the party goes on and its list is the one chosen, and nothing else of it.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from aiohttp import web

from .access import Access, Limiter, same_origin
from .guests import GUEST, PASS, PASS_PLAIN, GuestError, Guests, qr_pdf
from .hub import Hub, HubError
from .spotify import Music
from .spotify_api import MusicError
from .viewer import normalize_address

MODERATORS = ("person.geraitor", "person.gerard")
GUEST_ACTIONS = ("state", "search", "add")
MUSIC = web.AppKey("spotify", Music)


def reply(status: int = 200, **values) -> web.Response:
    return web.json_response(values, status=status, headers={"Cache-Control": "no-store"})


def setup(
    app: web.Application,
    hub: Hub,
    static_dir: Path,
    access: Access | None,
    guests: Guests,
    folder: Path | None,
    player: str,
    moderators: tuple[str, ...],
) -> None:
    music = Music(hub, folder / "spotify.json" if folder else None, player)
    app[MUSIC] = music
    limiter = Limiter()

    async def run(_app):
        async with music.running():
            yield

    def public(request: web.Request) -> bool:
        """Whether this is where a party's QR leads: the public name, or this machine in the demo."""
        return music.demo or (access is not None and access.outside(request))

    def base(request: web.Request) -> str:
        return f"https://{access.host}" if access else str(request.url.origin())

    async def event_page(request: web.Request):
        if not public(request):
            raise web.HTTPNotFound()
        return web.FileResponse(static_dir / "event.html", headers={"Cache-Control": "no-store"})

    async def print_page(request: web.Request) -> web.Response:
        """The QR as a small PDF to print, «Atalaya» above it. For somebody of the house: it holds the way in."""
        if request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
            raise web.HTTPForbidden(text="cross-origin request refused")
        viewer = await access.viewer(request) if access else await hub.identify(normalize_address(request.remote))
        if not viewer.person:
            raise web.HTTPForbidden(text="this device does not belong to anybody")
        if not (access or music.demo) or not guests.present():
            raise web.HTTPNotFound(text="there is no party QR now")
        return web.Response(
            body=qr_pdf(guests.link(base(request))),
            content_type="application/pdf",
            headers={"Cache-Control": "no-store", "Content-Disposition": 'inline; filename="Atalaya-QR.pdf"'},
        )

    def guest_event(request: web.Request) -> dict[str, Any]:
        """The party a guest's request is for, as it is now: still on, and its list still the one chosen."""
        state, event = guests.status(request[GUEST]["token"])
        if event is None or state != "open":
            raise MusicError("closed")
        if music.active != event["id"]:
            raise MusicError("inactive")
        return event

    async def callback(request):
        try:
            await music.api.finish(request.query.get("state", ""), request.query.get("code", ""))
            text = "Spotify conectado. Ya puedes cerrar esta pestaña y volver a Atalaya."
        except (MusicError, OSError):
            text = "No se pudo conectar Spotify. Vuelve a Configuración e inténtalo de nuevo."
        return web.Response(text=text, headers={"Cache-Control": "no-store"})

    async def api(request: web.Request) -> web.Response:
        if not same_origin(request):
            return reply(403, error="denied")
        if request.content_type != "application/json" or len(await request.read()) > 2048:
            return reply(400, error="invalid")
        try:
            body = await request.json()
        except ValueError:
            return reply(400, error="invalid")
        if not isinstance(body, dict):
            return reply(400, error="invalid")
        try:
            return await handle(request, body)
        except (MusicError, GuestError) as exc:
            code = str(exc)
            return reply(410 if code in ("closed", "early", "inactive") else 400, error=code)
        except (HubError, OSError):
            return reply(502, error="playback")

    async def handle(request, body):
        action = str(body.get("action", "state"))
        address = normalize_address(request.remote)
        if request.path == "/api/event/join":
            # The QR's page hands in the token from its link and gets the pass for the party's hours.
            if not public(request):
                return reply(404, error="closed")
            state, event = guests.status(str(body.get("token") or ""))
            response = reply(state=state, start=event["start"] if event else None)
            if state == "open":
                guests.give(response, secure=access is not None and access.outside(request))
            return response
        if request.path == "/api/event/leave":
            response = reply(state="closed")
            response.del_cookie(PASS_PLAIN, path="/")
            response.del_cookie(PASS, path="/", secure=True, httponly=True, samesite="Lax")
            return response
        guest = request.get(GUEST) is not None
        if guest:
            if request.path != "/api/spotify":
                return reply(403, error="denied")
            if not limiter.allow("event", address, 1500, 60, time.time()):
                return reply(429, error="slow")
            guest_event(request)
            if action not in GUEST_ACTIONS:
                return reply(403, error="denied")
            moderator = False
        else:
            viewer = await access.viewer(request) if access else await hub.identify(address)
            moderator = viewer.person in moderators or (music.demo and viewer.person == "person.ana")
            if request.path == "/api/spotify/account":
                if not viewer.everyone:
                    return reply(403, error="denied")
                origin = str(request.url.origin()) if request.secure or request.url.host in ("127.0.0.1", "::1") else ""
                if access:
                    origin = f"https://{access.host}"
                redirect = origin + "/spotify/callback" if origin else ""
                if action == "connect":
                    return reply(url=music.api.begin(str(body.get("client") or "").strip(), redirect))
                if action == "disconnect":
                    await music.api.disconnect()
                elif action != "state":
                    return reply(400, error="invalid")
                return reply(
                    redirect=redirect, connected=bool(music.api.auth), client=music.api.auth.get("client_id", "")
                )
            if request.path == "/api/event":
                if not viewer.person:
                    return reply(403, error="denied")
                if not access and not music.demo:
                    return reply(enabled=False)
                if action == "create":
                    if body.get("id") != music.active:
                        raise MusicError("changed")
                    guests.create(body.get("start"), body.get("end"), music.active, music.playlist["name"])
                elif action == "revoke":
                    await guests.revoke()
                elif action != "state":
                    return reply(400, error="invalid")
                return reply(
                    enabled=True,
                    demo=not access,
                    event=guests.describe(base(request)),
                    id=music.active,
                    name=music.playlist["name"],
                )
            if action not in GUEST_ACTIONS and not moderator:
                return reply(403, error="denied")

        if action in ("search", "add") and not limiter.allow(action, address, 60, 60, time.time()):
            return reply(429, error="slow")
        if action == "search":
            results = await music.search(str(body.get("query") or "").strip())
            if guest:
                guest_event(request)
            return reply(results=results)
        async with music.lock:
            event = guest_event(request) if guest else None
            if action != "state":
                if body.get("id") != music.active:
                    raise MusicError("changed")
                if action == "export":
                    if music.demo:
                        return reply(403, error="denied")
                    return reply(url=await music.api.export(music.playlist))
                if action == "stop":
                    await music.stop()
                elif action == "play" and not music.player:
                    await music.advance()
                elif action == "skip" and music.player:
                    await music.skip()
                else:
                    music.edit(action, body)
            state = music.snapshot(moderator, guest)
            if event:
                state["remaining"] = event["end"] - guests.clock()
            return reply(**state)

    app.cleanup_ctx.append(run)
    app.router.add_get("/spotify/callback", callback)
    app.router.add_post("/api/spotify/account", api)
    app.router.add_get("/evento", event_page)
    app.router.add_get("/evento/qr", print_page)
    app.router.add_post("/api/event", api)
    app.router.add_post("/api/event/join", api)
    app.router.add_post("/api/event/leave", api)
    app.router.add_post("/api/spotify", api)
