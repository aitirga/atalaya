"""Spotify in Casa and a time-limited, Spotify-only page at /evento.

The event token never becomes a device cookie. Even a household browser using
the event endpoint gets exactly the guest permissions.
"""

from __future__ import annotations

import json
import secrets
import time
from pathlib import Path

import segno
from aiohttp import web

from .access import Access, Limiter, same_origin
from .hub import Hub, HubError
from .spotify import Music
from .spotify_api import MusicError
from .viewer import normalize_address

GUEST_ACTIONS = ("state", "search", "add")
MUSIC = web.AppKey("spotify", Music)


def reply(status: int = 200, **values) -> web.Response:
    return web.json_response(values, status=status, headers={"Cache-Control": "no-store"})


class Events:
    """One printable invitation at a time, bound to the list picked by the host."""

    def __init__(self, path: Path | None, clock=time.time):
        self.path, self.clock = path, clock
        self.event = json.loads(path.read_text()) if path and path.exists() else None

    def save(self, event: dict | None) -> None:
        if self.path:
            if event:
                tmp = self.path.with_suffix(".tmp")
                tmp.touch(mode=0o600)
                tmp.write_text(json.dumps(event))
                tmp.replace(self.path)
            else:
                self.path.unlink(missing_ok=True)
        self.event = event

    def present(self) -> dict | None:
        if self.event and self.clock() >= self.event["end"]:
            self.save(None)
        return self.event

    def create(self, body: dict, music: Music) -> None:
        if self.present() or body.get("id") != music.active:
            raise MusicError("changed")
        start, end = body.get("start"), body.get("end")
        if (
            type(start) is not int
            or type(end) is not int
            or not 0 <= start < end <= 253402300799
            or end <= self.clock()
        ):
            raise MusicError("dates")
        self.save(
            {
                "token": secrets.token_urlsafe(32),
                "id": music.active,
                "name": music.playlist["name"],
                "start": start,
                "end": end,
            }
        )

    def describe(self, base: str) -> dict | None:
        if not (event := self.present()):
            return None
        url = f"{base}/evento#{event['token']}"
        qr = segno.make_qr(url, error="m").svg_data_uri(scale=8, light="white")
        return {
            "name": event["name"],
            "start": event["start"],
            "end": event["end"],
            "active": self.clock() >= event["start"],
            "url": url,
            "qr": qr,
        }

    def check(self, request: web.Request, music: Music) -> dict:
        token = request.headers.get("X-Atalaya-Event", "")
        event = self.present()
        if not event or not token.isascii() or not secrets.compare_digest(event["token"], token):
            raise MusicError("closed")
        if self.clock() < event["start"]:
            raise MusicError("early")
        if music.active != event["id"]:
            raise MusicError("inactive")
        return event


def setup(
    app: web.Application,
    hub: Hub,
    static_dir: Path,
    access: Access | None,
    folder: Path | None,
    player: str,
    moderators: tuple[str, ...],
) -> None:
    music = Music(hub, folder / "spotify.json" if folder else None, player)
    app[MUSIC] = music
    events = Events(folder / "event.json" if folder else None, lambda: access.clock() if access else time.time())
    limiter = Limiter()

    async def run(_app):
        async with music.running():
            yield

    async def event_page(request: web.Request):
        if not music.demo and (not access or not access.outside(request)):
            raise web.HTTPNotFound()
        return web.FileResponse(static_dir / "event.html", headers={"Cache-Control": "no-store"})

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
        except MusicError as exc:
            code = str(exc)
            return reply(410 if code in ("closed", "early", "inactive") else 400, error=code)
        except (HubError, OSError):
            return reply(502, error="playback")

    async def handle(request, body):
        action = str(body.get("action", "state"))
        address = normalize_address(request.remote)
        guest = request.path == "/api/event/spotify"
        if guest:
            if not limiter.allow("event", address, 1500, 60, time.time()):
                return reply(429, error="slow")
            if not music.demo and (not access or not access.outside(request)):
                return reply(403, error="denied")
            events.check(request, music)
            if action not in GUEST_ACTIONS:
                return reply(403, error="denied")
            moderator = False
        else:
            viewer = await access.viewer(request) if access else await hub.identify(address)
            # The owner is identified by Home Assistant, regardless of account name.
            moderator = (
                viewer.person in moderators if moderators else viewer.everyone or viewer.person == "person.gerard"
            )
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
                base = f"https://{access.host}" if access else str(request.url.origin())
                if action == "create":
                    events.create(body, music)
                elif action == "revoke":
                    events.save(None)
                elif action != "state":
                    return reply(400, error="invalid")
                return reply(
                    enabled=True,
                    demo=not access,
                    event=events.describe(base),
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
                events.check(request, music)
            return reply(results=results)
        async with music.lock:
            event = events.check(request, music) if guest else None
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
                state["remaining"] = event["end"] - events.clock()
            return reply(**state)

    app.cleanup_ctx.append(run)
    app.router.add_get("/spotify/callback", callback)
    app.router.add_post("/api/spotify/account", api)
    app.router.add_get("/evento", event_page)
    app.router.add_post("/api/event", api)
    app.router.add_post("/api/event/spotify", api)
    app.router.add_post("/api/spotify", api)
