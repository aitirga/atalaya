"""The web server: static files and one WebSocket per browser."""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import ipaddress
import json
import time
from collections.abc import Collection
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from . import __version__, guests, music_routes, tv
from . import access as door
from .access import ACCESS, DEVICE, Access
from .assistant_routes import snapshot_extras
from .boost import BOOSTER, Booster, BoostError
from .cinema import CINEMA
from .creators import CREATORS
from .esports_brief import BRIEFING
from .export import Exporter
from .floorplan import FLOORPLAN
from .guests import GUEST, GUESTS, Guests
from .hub import Hub, HubError, log
from .own_tools import OWN_TOOLS
from .pc import PCS
from .policy import PolicyError, check_scope, validate_call, validate_dismiss, validate_history, validate_location
from .presence import distance_m
from .radar import RADARS, RadarError
from .reminders import REMINDERS
from .robot_keeper import KEEPER
from .vacuums import LAST_RUN_DAYS, find_vacuums, last_run, map_camera
from .viewer import Viewer, normalize_address, pc_seen
from .webapps import WebApps
from .zigbee import GUARD

HUB = web.AppKey("hub", Hub)
_LANGUAGE = web.AppKey("language", str)
_ROOM_GROUPS = web.AppKey("room_groups", list)
_LAST_RUNS = web.AppKey("last_runs", dict)  # robot -> (its state's last change, when asked, the answer)

_CONTENT_SECURITY_POLICY = (
    # Covers of songs and playlists come from Spotify's image servers (spotify_api.IMAGE).
    "default-src 'self'; style-src 'self' 'unsafe-inline'; "
    # Podcasts' covers come from Podimo; their audio from Podimo or the podcast's publisher (any https, podcasts.py).
    "img-src 'self' data: https://*.scdn.co https://*.spotifycdn.com https://*.podimo.com "
    "https://tile.openstreetmap.org; "
    # Bertso sessions play straight from bertsoa.eus's video host (bertso.py), never through Atalaya.
    "connect-src 'self' ws: wss:; media-src 'self' blob: https:; "
    # What Esports plays on this device instead of on the TV: YouTube's and Twitch's own players.
    # And the pages the assistant makes, each shut in by a policy of its own (made.py).
    "frame-src 'self' https://www.youtube-nocookie.com https://player.twitch.tv https://player.kick.com; "
    "frame-ancestors 'none'; base-uri 'none'; form-action 'none'"
)
MAX_BROWSER_MESSAGE = 16 * 1024
# How often a device nobody recognised is looked up again (its phone may have just joined the Wi-Fi).
IDENTIFY_RETRY_SECONDS = 60

# Names that only resolve inside the home network or the tailnet.
_PRIVATE_SUFFIXES = (".local", ".lan", ".home.arpa", ".internal", ".localhost", ".ts.net")


def is_private_name(hostname: str, extra_hosts: Collection[str] = ()) -> bool:
    """Whether a browser reached us by an address that only exists on the home network or the tailnet.

    Atalaya has no login, so the network is the boundary. Answering only to IP
    addresses, bare hostnames and private suffixes stops a website from pointing
    its own domain at this server and reading or driving it through a visitor's
    browser (DNS rebinding). Any other name has to be allowed explicitly.
    """
    hostname = hostname.lower().rstrip(".")
    if not hostname:
        return False
    if hostname in {name.lower().rstrip(".") for name in extra_hosts}:
        return True
    try:
        ipaddress.ip_address(hostname.strip("[]"))
    except ValueError:
        return "." not in hostname or hostname.endswith(_PRIVATE_SUFFIXES)
    return True


def page_files(static_dir: Path) -> tuple[str, list[str]]:
    """The page's files as its service worker keeps them, and a name for this exact set of them.

    The name changes when any file does, which is what makes a browser fetch them again (sw.js).
    """
    files = (static_dir / "static").rglob("*")
    paths = sorted(path for path in files if path.is_file() and not path.name.startswith("."))
    digest = hashlib.sha256(__version__.encode())
    for path in [static_dir / "index.html", static_dir / "sw.js", *paths]:
        digest.update(path.relative_to(static_dir).as_posix().encode())
        digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()[:16], ["./", *(path.relative_to(static_dir).as_posix() for path in paths)]


def parse_room_groups(entries: Collection[str]) -> list[list[str]]:
    """ "Living room + Kitchen" → ["Living room", "Kitchen"]: areas, by name or id, shown as one block."""
    groups = []
    for entry in entries:
        names = [name.strip() for name in str(entry).split("+") if name.strip()]
        if len(names) > 1:
            groups.append(names[:6])
    return groups


def create_app(
    hub: Hub,
    *,
    static_dir: Path,
    extra_hosts: Collection[str] = (),
    language: str | None = None,
    room_groups: Collection[str] = (),
    access: Access | None = None,
    webapps: WebApps | None = None,
    music_dir: Path | None = None,
    spotify_player: str = "",
    spotify_moderators: tuple[str, ...] = music_routes.MODERATORS,
) -> web.Application:
    """Build the app. `extra_hosts` are further names it may be reached by; `access` opens it to the internet."""

    # A party's guests (guests.py); the clock is the door's, so both agree on when a party ends.
    invited = Guests(music_dir / "event.json" if music_dir else None, lambda: access.clock() if access else time.time())

    @web.middleware
    async def guard(request: web.Request, handler: Any) -> web.StreamResponse:
        hostname = urlsplit(f"//{request.host}").hostname or ""
        outside = access is not None and access.outside(request)
        if outside and access and hostname == access.host and webapps and webapps.matches(request):
            response = await webapps.serve(request)
        elif outside:
            # From the internet: only the public name, and only devices that were let in (access.py).
            response = await door.outside(access, request, handler, hostname, static_dir / "gate.html", invited)
        elif not is_private_name(hostname, extra_hosts):
            raise web.HTTPForbidden(
                text=f"Atalaya does not answer to {hostname!r}. Add it to the app's allowed_hosts option to use it."
            )
        elif (event := invited.holder(request, secure=False)) is not None:
            # Only the demo hands out a pass on this port (to try the QR on this machine): it is kept to as well.
            response = await guests.serve(request, handler, event)
        else:
            response = await handler(request)
        if not response.prepared:
            if outside:
                response.headers["Strict-Transport-Security"] = door.HSTS
            response.headers.setdefault("Cache-Control", "no-cache")
            response.headers["X-Content-Type-Options"] = "nosniff"
            response.headers["Referrer-Policy"] = "no-referrer"
            if response.content_type != "application/pdf":  # the browser's own PDF viewer shows the printed QR
                policy = response.headers.get("Content-Security-Policy", _CONTENT_SECURITY_POLICY)
                if request.path in (
                    "/static/js/nutrition/pose-worker.js",
                    f"{direct_assets}/js/nutrition/pose-worker.js",
                    "/static/js/nutrition/live-worker.js",
                    f"{direct_assets}/js/nutrition/live-worker.js",
                ):
                    policy += "; script-src 'self' 'wasm-unsafe-eval'"
                response.headers["Content-Security-Policy"] = policy
        return response

    build, files = page_files(static_dir)
    shell = (
        (static_dir / "index.html").read_text().replace("</head>", f'<meta name="app-build" content="{build}"></head>')
    )
    page_headers = {"Cache-Control": "no-store", "X-App-Build": build}

    async def index(_request: web.Request) -> web.Response:
        return web.Response(text=shell, content_type="text/html", headers=page_headers)

    # An installed app may still serve modules from a previous release. Use a fresh
    # module graph for the direct link, including relative imports, without clearing offline data.
    direct_assets = f"/assets-{__version__}"

    async def direct_page(_request: web.Request) -> web.Response:
        html = shell
        for directory in ("js", "vendor", "css"):
            html = html.replace(f"./static/{directory}/", f".{direct_assets}/{directory}/")
        return web.Response(text=html, content_type="text/html", headers=page_headers)

    async def service_worker(_request: web.Request) -> web.Response:
        script = (static_dir / "sw.js").read_text().replace("__BUILD__", build).replace("__FILES__", json.dumps(files))
        # Served from the root so it may look after the whole page; never kept by the browser.
        return web.Response(text=script, content_type="text/javascript", headers={"Cache-Control": "no-cache"})

    async def health(_request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "version": __version__, "mode": hub.mode, "connected": hub.connected})

    app = web.Application(middlewares=[guard])
    app[HUB] = hub
    app[GUESTS] = invited
    app[_LANGUAGE] = language or ""
    app[_ROOM_GROUPS] = parse_room_groups(room_groups)
    app[_LAST_RUNS] = {}
    app.router.add_get("/", index)
    app.router.add_get("/gastos", direct_page)
    app.router.add_get("/foto-comida", direct_page)
    app.router.add_static(direct_assets, static_dir / "static")
    app.router.add_get("/sw.js", service_worker)
    app.router.add_get("/api/health", health)
    app.router.add_get("/api/ws", _websocket)
    app.router.add_get("/api/vacuum/map/{entity_id}", _vacuum_map)
    app.router.add_get("/api/vacuum/last/{entity_id}", _vacuum_last)
    app.router.add_static("/static", static_dir / "static")
    door.setup(app, access)
    music_routes.setup(app, hub, static_dir, access, invited, music_dir, spotify_player, spotify_moderators)
    app.cleanup_ctx.append(_run_hub)
    return app


async def _run_hub(app: web.Application):
    hub = app[HUB]
    exporter = Exporter(
        lambda: hub.presence.current,
        lambda: hub.states,
        hub.write_state,
        hub.presence.changed,
        ready=lambda: hub.presence.ready,
    )
    tasks = [
        asyncio.create_task(hub.run()),
        asyncio.create_task(hub.presence.run()),
        asyncio.create_task(exporter.run()),
        asyncio.create_task(hub.presence.run_routes()),
    ]
    yield
    for task in tasks:
        task.cancel()
    for task in tasks:
        with contextlib.suppress(asyncio.CancelledError):
            await task


def _is_same_origin(request: web.Request) -> bool:
    origin = request.headers.get("Origin")
    return origin is not None and urlsplit(origin).netloc == request.host


async def _websocket(request: web.Request) -> web.WebSocketResponse:
    hub = request.app[HUB]
    # The Origin is what tells our own page apart from any other website open
    # in the same browser, which could otherwise open this socket too.
    if not _is_same_origin(request):
        raise web.HTTPForbidden(text="cross-origin WebSocket refused")

    ws = web.WebSocketResponse(heartbeat=25, max_msg_size=MAX_BROWSER_MESSAGE)
    await ws.prepare(request)
    address = normalize_address(request.remote)
    # From outside, a device is whose it was said to be when it was let in; at home, whose the house recognises.
    # A party guest is nobody's, and sees and works only what guests.py gives them.
    access, device, guest = request.app.get(ACCESS), request.get(DEVICE), request.get(GUEST)
    invited: Guests = request.app[GUESTS]

    async def identify() -> Viewer:
        if guest is not None:
            plan = request.app[FLOORPLAN].describe().get("plan") if FLOORPLAN in request.app else None
            return guests.viewer(address, hub.entities, hub.states, plan)
        return await access.viewer(request) if access is not None else await hub.identify(address)

    def party() -> dict[str, Any] | None:
        public = invited.public()
        # A device of the house that followed the QR may go back to its own page: its key is still there.
        if public and access is not None and access.device_of(request) is not None:
            public["leave"] = True
        return public

    def extras() -> dict[str, Any]:
        if guest is not None:
            return {
                "app_version": __version__,
                "language": request.app[_LANGUAGE] or None,
                "room_groups": request.app[_ROOM_GROUPS],
                "floorplan": request.app[FLOORPLAN].describe() if FLOORPLAN in request.app else None,
                "vacuums": [robot.describe() for robot in find_vacuums(hub.entities, hub.states)],
                "appliances": [tv.describe() for tv in guests.tvs(hub.entities, hub.states)],
                "guest": party(),
            }
        return {
            "app_version": __version__,
            "language": request.app[_LANGUAGE] or None,
            "room_groups": request.app[_ROOM_GROUPS],
            "vacuums": [robot.describe() for robot in find_vacuums(hub.entities, hub.states)],
            "floorplan": request.app[FLOORPLAN].describe() if FLOORPLAN in request.app else None,
            "boosts": request.app[BOOSTER].describe() if BOOSTER in request.app else {},
            "radars": request.app[RADARS].describe() if RADARS in request.app else [],
            "robot_keeper": request.app[KEEPER].describe() if request.app.get(KEEPER) else {},
            "zigbee": request.app[GUARD].describe() if request.app.get(GUARD) else None,
            "pc": pc_seen(request.app[PCS].describe(), viewer.person) if PCS in request.app else None,
            "esports": request.app[BRIEFING].describe() if BRIEFING in request.app else None,
            "creators": request.app[CREATORS].seen_by(viewer) if CREATORS in request.app else None,
            "cinema": request.app[CINEMA].state() if request.app.get(CINEMA) else None,
            "reminders": request.app[REMINDERS].describe() if REMINDERS in request.app else None,
            "own_tools": request.app[OWN_TOOLS].seen_by(viewer) if OWN_TOOLS in request.app else [],
            **snapshot_extras(request.app, viewer),
        }

    viewer = await identify()
    queue = hub.attach()
    identified_at = time.monotonic()
    if access is not None and device is not None:
        access.watch(device, ws)  # so taking its key back closes this socket too
    ending = None
    if guest is not None:
        # Ending the party closes this socket (guests.py), and so does its end time.
        invited.sockets.add(ws)
        left = max(0.0, guest["end"] - invited.clock())
        ending = asyncio.get_running_loop().call_later(
            left, lambda: asyncio.ensure_future(ws.close(code=4401, message=b"the party is over"))
        )

    async def pump() -> None:
        nonlocal viewer, identified_at
        while True:
            message = await queue.get()
            if message.get("type") == "bye":
                await ws.close()
                return
            stale = viewer.person is None and time.monotonic() - identified_at > IDENTIFY_RETRY_SECONDS
            # A guest sees what the floor plan places: a new plan is a new view of the house for them.
            replanned = viewer.guest and message.get("type") == "floorplan"
            if message.get("type") == "snapshot" or stale or replanned:
                # The people and their devices may have changed: recognise the visitor again.
                before, viewer, identified_at = viewer, await identify(), time.monotonic()
                if message.get("type") == "snapshot" or replanned or viewer != before:
                    await ws.send_json({**hub.snapshot(viewer), **extras()})
                    continue
            visible = hub.view(message, viewer)
            if visible is not None:
                await ws.send_json(visible)

    sender = None
    try:
        await ws.send_json({**hub.snapshot(viewer), **extras()})
        sender = asyncio.create_task(pump())
        async for message in ws:
            if message.type is WSMsgType.TEXT:
                await ws.send_json(
                    await _answer(
                        hub, message.data, request.remote, viewer, request.app.get(BOOSTER), request.app.get(RADARS)
                    )
                )
    except ConnectionError:
        pass
    finally:
        hub.detach(queue)
        if access is not None and device is not None:
            access.unwatch(device, ws)
        if ending is not None:
            ending.cancel()
        invited.sockets.discard(ws)
        if sender is not None:
            sender.cancel()
            await asyncio.gather(sender, return_exceptions=True)
    return ws


async def _vacuum_map(request: web.Request) -> web.Response:
    """A robot's map, fetched from Home Assistant so the page never holds its camera token."""
    if request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        raise web.HTTPForbidden(text="cross-origin request refused")
    hub = request.app[HUB]
    entity_id = request.match_info["entity_id"]
    if not map_camera(find_vacuums(hub.entities, hub.states), entity_id):
        raise web.HTTPNotFound(text="no such map")
    try:
        body, kind = await hub.camera_image(entity_id)
    except HubError as error:
        raise web.HTTPBadGateway(text=str(error)) from None
    return web.Response(body=body, content_type=kind, headers={"Cache-Control": "no-store"})


LAST_RUN_CACHE_SECONDS = 1800


async def _vacuum_last(request: web.Request) -> web.Response:
    """When a robot last cleaned, from its history in Home Assistant: {last: {start, end, minutes} | null, days}."""
    if request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        raise web.HTTPForbidden(text="cross-origin request refused")
    hub = request.app[HUB]
    entity_id = request.match_info["entity_id"]
    if not any(robot.entity == entity_id for robot in find_vacuums(hub.entities, hub.states)):
        raise web.HTTPNotFound(text="no such robot")
    # The answer only changes when the robot does: it is kept until its state changes.
    seen = (hub.states.get(entity_id) or {}).get("lc")
    cache = request.app[_LAST_RUNS]
    cached = cache.get(entity_id)
    if cached and cached[0] == seen and time.time() - cached[1] < LAST_RUN_CACHE_SECONDS:
        return web.json_response(cached[2])
    try:
        changes = (await hub.state_changes([entity_id], LAST_RUN_DAYS * 24)).get(entity_id, [])
    except HubError as error:
        raise web.HTTPBadGateway(text=str(error)) from None
    answer = {"last": last_run(changes), "days": LAST_RUN_DAYS}
    cache[entity_id] = (seen, time.time(), answer)
    return web.json_response(answer)


async def _answer(
    hub: Hub,
    raw: str,
    remote: str | None,
    viewer: Viewer | None = None,
    booster: Booster | None = None,
    radars: Any = None,
) -> dict[str, Any]:
    try:
        request = json.loads(raw)
        if not isinstance(request, dict):
            raise ValueError
    except ValueError:
        return {"type": "result", "id": None, "ok": False, "error": "invalid message"}

    ident, kind = request.get("id"), request.get("type")
    try:
        # A party guest (guests.py) works lights and TVs and reads the charts of what they see; nothing else.
        guest = viewer is not None and viewer.guest
        if guest and kind not in ("call", "history"):
            raise PolicyError("not for guests")
        if kind == "call":
            domain, service, target, data = validate_call(request)
            if guest and not guests.may_call(viewer, domain, service, target):
                raise PolicyError("not for guests")
            check_scope(domain, target, hub.entities)
            if domain == "media_player" and service in ("select_source", "turn_off"):
                for entity_id in target.get("entity_id", []):
                    tv.release_source(hub, entity_id)
            await hub.call_service(domain, service, target, data)
            # There is no login, so the device's address is the only record of who did it.
            log.info("%s called %s.%s on %s", remote or "unknown", domain, service, target)
            result: Any = None
        elif kind == "history":
            entity_ids, start, end = validate_history(request)
            if guest and not set(entity_ids) <= viewer.visible:
                raise PolicyError("not for guests")
            result = await hub.history(entity_ids, start, end)
        elif kind == "integrations":
            result = await hub.integrations()
        elif kind == "dismiss":
            notification_id = validate_dismiss(request)
            await hub.dismiss(notification_id)
            log.info("%s dismissed the notification %s", remote or "unknown", notification_id)
            result = None
        elif kind == "location":
            # Only where the visitor's own device is: a device nobody recognises locates no one.
            if viewer is None or viewer.person is None:
                raise PolicyError("this device does not belong to anybody")
            latitude, longitude, accuracy, age = validate_location(request)
            kept = hub.presence.report_location(viewer.person, latitude, longitude, accuracy, age)
            home = (hub.states.get("zone.home") or {}).get("a") or {}
            metres = distance_m({"latitude": latitude, "longitude": longitude}, home)
            # Where from and how good, never the coordinates: enough to tell a phone's GPS from a guess by IP.
            log.info(
                "%s shared %s's location: %s km from home, ±%s m, %s",
                remote or "unknown",
                viewer.person,
                "?" if metres is None else f"{metres / 1000:.1f}",
                "?" if accuracy is None else f"{accuracy:.0f}",
                "kept" if kept else "ignored",
            )
            result = {"kept": kept}
        elif kind == "boost" and booster is not None:
            # A room's climate at full power for an hour, or that push ended now (boost.py).
            if request.get("action") == "stop":
                result = await booster.stop(request.get("rooms"), remote or "unknown")
            else:
                result = await booster.start(request.get("rooms"), request.get("mode"), remote or "unknown")
        elif kind == "radar" and radars is not None:
            # A presence radar: watch it live, or change its zones (radar.py).
            result = await radars.handle(request)
            if request.get("action") != "watch":
                log.info("%s changed radar %s: %s", remote or "unknown", request.get("radar"), request.get("action"))
        else:
            raise PolicyError("unknown request")
    except (PolicyError, HubError, BoostError, RadarError) as error:
        return {"type": "result", "id": ident, "ok": False, "error": str(error)}
    return {"type": "result", "id": ident, "ok": True, "data": result}
