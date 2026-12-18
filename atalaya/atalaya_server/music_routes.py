"""Spotify in Casa, and the party QR that also gives guests the list (guests.py).

A guest's pass is not a device key: with it the list can be seen, searched and added
to while the party goes on and its list is the one chosen, and nothing else of it.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any

from aiohttp import web

from . import spotify_ai
from .access import Access, Limiter, same_origin
from .ai import AssistantError, BudgetError
from .assistant_routes import ASSISTANT
from .guests import GUEST, PASS, PASS_PLAIN, GuestError, Guests, qr_pdf
from .hub import Hub, HubError
from .spotify import KINDS, Music
from .spotify_api import MusicError
from .viewer import normalize_address

MODERATORS = ("person.geraitor", "person.gerard")
GUEST_ACTIONS = ("state", "search", "add")
# What the house (its moderators) may do besides: browse Spotify, bring its lists, compose with the
# assistant, keep lists of its own and play them, at the volume it likes.
MUSIC = web.AppKey("spotify", Music)


def _lang(request: web.Request) -> str:
    return "en" if request.headers.get("Accept-Language", "es").lower().startswith("en") else "es"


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
        if request.content_type != "application/json" or len(await request.read()) > 24_576:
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
        except BudgetError:
            return reply(429, error="slow")
        except AssistantError:
            return reply(502, error="ai")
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
                    redirect=redirect,
                    connected=bool(music.api.auth),
                    reads=music.api.reads,
                    client=music.api.auth.get("client_id", ""),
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

        # A guest, or somebody of the house who is not a moderator, only adds to the list in use.
        limited = guest or not moderator
        lang = body.get("lang") if body.get("lang") in ("es", "en") else _lang(request)
        budgets = {"search": 60, "add": 60, "browse": 60, "library": 20, "import": 10, "compose": 8}
        if action in budgets and not limiter.allow(action, address, budgets[action], 60, time.time()):
            return reply(429, error="slow")
        if action == "search":
            kinds = body.get("kinds") if isinstance(body.get("kinds"), list) and not limited else ["track"]
            found = await music.search(str(body.get("query") or "").strip(), tuple(k for k in kinds if k in KINDS))
            if guest:
                guest_event(request)
            return reply(results=found.pop("tracks", []), **({} if limited else found))
        # Reading Spotify and asking the assistant take seconds: never while holding the list.
        if action == "browse":
            return reply(**await music.browse(str(body.get("uri") or "")))
        if action == "library":
            return reply(playlists=await music.library())
        if action == "open":
            return reply(list=music.detail(str(body.get("list") or "")))
        if action == "compose":
            return reply(draft=await compose(request, address, body, lang))
        if action == "import":
            found = await music.browse(str(body.get("uri") or ""))
            liked = "Canciones que te gustan" if lang != "en" else "Liked Songs"
            async with music.lock:
                key = music.adopt(found, found.get("name") or liked)
                return reply(created=key, **household(request, music.snapshot(moderator, guest)))
        if action == "export":
            # A copy of the list as it is now goes to Spotify, a hundred songs a call: not while holding it either.
            if music.demo:
                return reply(403, error="denied")
            playlist = music.lists[music._key(body, limited)]
            return reply(url=await music.api.export({**playlist, "tracks": list(playlist["tracks"])}))
        if action == "state":
            # Only read: it does not wait for a song that is being started (an Endless Mix takes its time).
            state = music.snapshot(moderator, guest)
            if guest:
                state["remaining"] = guest_event(request)["end"] - guests.clock()
            return reply(**(state if guest else household(request, state)))
        async with music.lock:
            event = guest_event(request) if guest else None
            extra: dict = {}
            if action != "state":
                # The house names the list it changes; the list in use is checked as the page saw it.
                named = not limited and ("list" in body or action == "create")
                if not named and body.get("id") != music.active:
                    raise MusicError("changed")
                if action == "stop":
                    await music.stop()
                elif action == "play":
                    await music.play(str(body.get("list") or "") if named else "", str(body.get("track") or ""))
                elif action == "skip":
                    # Pressed as the music went off (its last song failed, somebody stopped it): nothing to skip.
                    if music.player:
                        await music.skip()
                elif action == "output":
                    music.select_output(body.get("trio"))
                elif action == "volume":
                    await music.set_volume(body.get("level"), str(body.get("speaker") or ""))
                else:
                    extra = music.edit(action, body, limited)
            state = music.snapshot(moderator, guest)
            if event:
                state["remaining"] = event["end"] - guests.clock()
            return reply(**(state if guest else household(request, state)), **extra)

    def household(request: web.Request, state: dict) -> dict:
        """What the house's own page also shows: whether the assistant can compose."""
        assistant = request.app.get(ASSISTANT)
        return {**state, "ai": music.demo or bool(assistant is not None and assistant.enabled)}

    async def compose(request: web.Request, address: str, body: dict, lang: str) -> dict:
        mode = str(body.get("mode") or "new")
        base = None
        if mode == "more":
            base = music.detail(music._key(body, False))
        elif mode == "refine":
            uris = body.get("tracks") if isinstance(body.get("tracks"), list) else []
            songs = [music.catalog[u] for u in uris[:80] if isinstance(u, str) and u in music.catalog]
            base = {
                "name": str(body.get("name") or "")[:48],
                "prompt": str(body.get("original") or "")[:400],
                "tracks": songs,
            }
        assistant = request.app.get(ASSISTANT)
        if assistant is not None and assistant.enabled:
            assistant.budget.take("quick", address)
        return await spotify_ai.compose(
            music,
            assistant,
            prompt=str(body.get("prompt") or ""),
            count=body.get("count"),
            lang=lang,
            mode=mode,
            base=base,
        )

    app.cleanup_ctx.append(run)
    app.router.add_get("/spotify/callback", callback)
    app.router.add_post("/api/spotify/account", api)
    app.router.add_get("/evento", event_page)
    app.router.add_get("/evento/qr", print_page)
    app.router.add_post("/api/event", api)
    app.router.add_post("/api/event/join", api)
    app.router.add_post("/api/event/leave", api)
    app.router.add_post("/api/spotify", api)
