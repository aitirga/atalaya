"""From outside the home: the devices that are let in.

On the home network and the tailnet Atalaya has no login, because there the
network is the boundary. Published on the internet (the `public_host` option) it
answers on a port of its own, and on that port only to devices the household has
let in. A device that arrives without a key shows a code; somebody the house
recognises types that code in Settings on a device already inside, and the new
device receives its key: a cookie only that browser holds, of which the server
keeps a hash.

What tells an outside visitor from one at home is the port the connection
arrived on (the router forwards the internet to the public port and nothing
else), never anything the request says about itself.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import ipaddress
import json
import re
import secrets
import time
from collections import deque
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from .hub import Hub, log
from .viewer import Viewer, normalize_address, person_id

COOKIE = "__Host-atalaya"  # the prefix makes browsers insist on HTTPS, this host only and the whole site
KEY_DAYS = 400  # as long as browsers keep a cookie; a device not seen for that long is forgotten
RENEW_SECONDS = 7 * 86400  # a device that keeps coming gets its cookie again, so it never has to ask twice
CODE_DIGITS = 6
PENDING_SECONDS = 600
COLLECT_SECONDS = 120  # after the code is typed, how long the new device has to come for its key
MAX_PENDING = 20  # per kind of address (home, internet), so the internet cannot crowd out a request made at home
MAX_DEVICES = 60
SEEN_EVERY_SECONDS = 3600  # how often a device's last visit is written down
HSTS = "max-age=15552000"

# Per address: requests for a code, and everything a device without a key may ask.
REQUESTS = (6, 600)
KNOCKS = (240, 60)

# What a device without a key may fetch: the page that asks to be let in, and nothing of the house.
OPEN_FILES = ("/static/gate/", "/static/icon.svg", "/static/icons/")
OPEN_CALLS = ("/api/access/request", "/api/access/wait")


_HOST = re.compile(r"^(?=.{4,253}$)([a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")
_SYSTEMS = (
    ("iPhone", "iPhone"),
    ("iPad", "iPad"),
    ("Android", "Android"),
    ("Macintosh", "Mac"),
    ("Windows", "Windows"),
)
_BROWSERS = (("Edg", "Edge"), ("Firefox", "Firefox"), ("FxiOS", "Firefox"), ("CriOS", "Chrome"), ("Chrome", "Chrome"))


def clean_host(value: Any) -> str:
    """A public host name as the option gives it, or "" when it is not one (an address, a URL, a typo)."""
    name = str(value or "").strip().lower().rstrip(".")
    return name if _HOST.match(name) else ""


def device_name(user_agent: str | None) -> str:
    """ "iPhone · Safari" from what the browser says it is."""
    text = user_agent or ""
    system = next((name for mark, name in _SYSTEMS if mark in text), "Linux" if "Linux" in text else "")
    browser = next((name for mark, name in _BROWSERS if mark in text), "Safari" if "Safari" in text else "")
    return " · ".join(part for part in (system, browser) if part) or "?"


def _is_home_address(address: str) -> bool:
    try:
        return ipaddress.ip_address(address).is_private
    except ValueError:
        return False


def _hash(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()


@dataclass
class Device:
    """A browser that was let in."""

    id: str
    name: str
    key: str  # the hash of its key
    created: float
    seen: float
    person: str | None = None  # whose it is, for what it may see of where people are
    address: str = ""  # where it last came from
    renewed: float = 0.0  # when its cookie was last sent, to send it again before the browser drops it

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "person": self.person, "created": self.created, "seen": self.seen}


@dataclass
class Pending:
    """A device waiting at the door with a code on its screen."""

    request: str  # what only that browser knows; it waits with it and collects its key with it
    code: str
    name: str
    address: str
    created: float
    cookie: str = ""  # its key, from the moment it is let in until it collects it
    device: str = ""


@dataclass
class Limiter:
    """No more than `limit` events per `window` seconds for each key."""

    events: dict[tuple[str, str], deque[float]] = field(default_factory=dict)

    def allow(self, kind: str, key: str, limit: int, window: float, now: float) -> bool:
        if len(self.events) > 5000:  # a flood from many addresses: forget those that went quiet
            self.events = {k: v for k, v in self.events.items() if v and now - v[-1] < window}
        events = self.events.setdefault((kind, key), deque())
        while events and now - events[0] >= window:
            events.popleft()
        if len(events) >= limit:
            return False
        events.append(now)
        return True


class AccessError(Exception):
    """Something asked of the door that cannot be done; the message is for the page."""


class Access:
    """The door to the internet: who has a key, and who is waiting for one."""

    def __init__(self, hub: Hub, path: Path | None, host: str, port: int, clock: Any = time.time) -> None:
        self.hub = hub
        self.path = path
        self.host = host
        self.port = port  # the public listener's; a request that arrived on it comes from outside
        self.clock = clock
        self.devices: dict[str, Device] = {}
        self.pending: dict[str, Pending] = {}
        self.limiter = Limiter()
        self.sockets: dict[str, set[web.WebSocketResponse]] = {}
        self.certificate: Any = None  # what tells the state of the HTTPS certificate (acme.py)
        self._saved_seen: dict[str, float] = {}
        self._load()

    # ---- kept on disk ----------------------------------------------------------------------

    def _load(self) -> None:
        try:
            stored = json.loads(self.path.read_text()) if self.path else {}
        except (OSError, ValueError):
            stored = {}
        for entry in stored.get("devices") or []:
            with contextlib.suppress(TypeError, KeyError):
                device = Device(**entry)
                self.devices[device.id] = device
                self._saved_seen[device.id] = device.seen

    def _save(self) -> None:
        if self.path is None:
            return
        text = json.dumps({"devices": [asdict(device) for device in self.devices.values()]}, indent=1)
        try:
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(text)
            temporary.chmod(0o600)
            temporary.replace(self.path)
        except OSError as error:
            log.warning("could not write the devices let in from outside (%s)", error)

    # ---- which requests come from outside ----------------------------------------------------

    def outside(self, request: web.Request) -> bool:
        """Whether a request arrived on the public port. One whose port cannot be told counts as outside."""
        transport = request.transport
        name = transport.get_extra_info("sockname") if transport is not None else None
        return not name or name[1] == self.port

    def is_open(self, request: web.Request) -> bool:
        """What a device without a key may ask for."""
        path = request.path
        if request.method == "GET":
            return path.startswith(OPEN_FILES) and ".." not in path
        return request.method == "POST" and path in OPEN_CALLS

    def device_of(self, request: web.Request) -> Device | None:
        """The device a request's cookie belongs to."""
        ident, _, key = request.cookies.get(COOKIE, "").partition(".")
        device = self.devices.get(ident)
        if device is None or not key or not hmac.compare_digest(device.key, _hash(key)):
            return None
        now = self.clock()
        device.seen, device.address = now, normalize_address(request.remote)
        if now - self._saved_seen.get(device.id, 0) > SEEN_EVERY_SECONDS:
            self._saved_seen[device.id] = now
            self._save()
        return device

    def renew(self, request: web.Request, response: web.StreamResponse, device: Device) -> None:
        """Send a device its cookie again now and then: being let in is done once, not every 400 days."""
        now = self.clock()
        if response.prepared or now - device.renewed < RENEW_SECONDS:
            return
        device.renewed = now
        _cookie(response, request.cookies[COOKIE])
        self._save()

    def knock(self, request: web.Request) -> None:
        """Count a request from a device without a key; too many from one address are turned away."""
        if not self.limiter.allow("knock", normalize_address(request.remote), *KNOCKS, self.clock()):
            raise web.HTTPTooManyRequests(text="too many requests")

    async def viewer(self, request: web.Request) -> Viewer:
        """Who is behind a request: the person of a device let in from outside, or of one recognised at home."""
        address = normalize_address(request.remote)
        device = request.get(DEVICE)
        if device is None:
            return await self.hub.identify(address)
        person = device.person if device.person in self.hub.states else None
        return Viewer(address=address, person=person, everyone=person in self.hub.sees_everyone)

    def people(self, viewer: Viewer) -> list[str]:
        """Whose a new device may be said to be: anybody's for who sees everybody, else only one's own."""
        if not viewer.everyone:
            return [viewer.person] if viewer.person else []
        return sorted(entity_id for entity_id in self.hub.states if entity_id.startswith("person."))

    # ---- asking to be let in -------------------------------------------------------------------

    def _expire(self) -> None:
        now = self.clock()
        for request, pending in list(self.pending.items()):
            if now - pending.created < (COLLECT_SECONDS if pending.cookie else PENDING_SECONDS):
                continue
            del self.pending[request]
            if pending.cookie:  # let in, but it never came for its key: nobody holds it
                self._forget(pending.device)

    def ask(self, address: str, user_agent: str | None) -> Pending:
        """A device asks to be let in: the code it must show."""
        now = self.clock()
        self._expire()
        if not self.limiter.allow("ask", address, *REQUESTS, now):
            raise AccessError("too many requests; wait a few minutes")
        home = _is_home_address(address)
        same = [pending for pending in self.pending.values() if _is_home_address(pending.address) == home]
        if len(same) >= MAX_PENDING:
            oldest = min((pending for pending in same if not pending.cookie), key=lambda p: p.created, default=None)
            if oldest is None:
                raise AccessError("too many requests; wait a few minutes")
            del self.pending[oldest.request]
        taken = {pending.code for pending in self.pending.values()}
        code = ""
        while not code or code in taken:
            code = f"{secrets.randbelow(10**CODE_DIGITS):0{CODE_DIGITS}d}"
        pending = Pending(secrets.token_urlsafe(24), code, device_name(user_agent), address, now)
        self.pending[pending.request] = pending
        return pending

    def approve(self, code: str, person: str | None, by: str) -> Device:
        """Somebody inside typed a code: the device showing it gets a key."""
        self._expire()
        digits = re.sub(r"\D", "", str(code or ""))
        pending = next((p for p in self.pending.values() if p.code == digits and not p.cookie), None)
        if pending is None:
            raise AccessError("no device is showing that code")
        if len(self.devices) >= MAX_DEVICES:
            raise AccessError("too many devices; remove one first")
        now, key = self.clock(), secrets.token_urlsafe(32)
        device = Device(secrets.token_hex(8), pending.name, _hash(key), now, now, person, pending.address, now)
        self.devices[device.id] = device
        # From now the wait is for the device to come for its key.
        pending.cookie, pending.device, pending.created = f"{device.id}.{key}", device.id, now
        self._save()
        log.info("%s let in %s from %s%s", by, device.name, device.address, f" as {person}" if person else "")
        return device

    def collect(self, request: str) -> tuple[str, str]:
        """What a waiting device finds: ("waiting" | "gone", ""), or ("approved", its cookie) once and only once."""
        self._expire()
        pending = self.pending.get(request)
        if pending is None:
            return "gone", ""
        if not pending.cookie:
            return "waiting", ""
        del self.pending[request]
        return "approved", pending.cookie

    # ---- taking a key back -----------------------------------------------------------------------

    def _forget(self, ident: str) -> Device | None:
        device = self.devices.pop(ident, None)
        if device is not None:
            self._saved_seen.pop(ident, None)
            self._save()
        return device

    async def revoke(self, ident: str, by: str) -> bool:
        device = self._forget(ident)
        if device is None:
            return False
        log.info("%s took back the key of %s", by, device.name)
        for socket in list(self.sockets.pop(ident, ())):
            with contextlib.suppress(ConnectionError, RuntimeError):
                await socket.close(code=4401, message=b"key taken back")
        return True

    def forget_unused(self) -> None:
        """Devices that have not come for as long as their cookie lasts no longer hold one."""
        limit = self.clock() - KEY_DAYS * 86400
        for ident in [ident for ident, device in self.devices.items() if device.seen < limit]:
            self._forget(ident)

    def watch(self, device: Device, socket: web.WebSocketResponse) -> None:
        self.sockets.setdefault(device.id, set()).add(socket)

    def unwatch(self, device: Device, socket: web.WebSocketResponse) -> None:
        self.sockets.get(device.id, set()).discard(socket)

    def describe(self, current: Device | None = None) -> dict[str, Any]:
        self.forget_unused()
        devices = sorted(self.devices.values(), key=lambda device: -device.seen)
        return {
            "enabled": True,
            "host": self.host,
            "certificate": self.certificate.describe() if self.certificate is not None else None,
            "devices": [{**device.describe(), "current": device is current} for device in devices],
        }


ACCESS = web.AppKey("access", Access)
# Where the device behind an outside request is kept on it (a typed key where aiohttp has them).
DEVICE: Any = web.RequestKey("device", Device) if hasattr(web, "RequestKey") else "atalaya_device"


# ---- the middleware's part ---------------------------------------------------------------------------


def same_origin(request: web.Request) -> bool:
    origin = request.headers.get("Origin")
    return origin is not None and urlsplit(origin).netloc == request.host


async def outside(access: Access, request: web.Request, handler: Any, hostname: str, gate: Path) -> web.StreamResponse:
    """Answer a request that arrived on the public port: only to a device with a key, or about getting one."""
    if hostname != access.host:
        raise web.HTTPForbidden(text="Atalaya does not answer to that name here.")
    if request.method not in ("GET", "HEAD") and not same_origin(request):
        # A key travels with whatever the browser sends here; only our own page may make it change things.
        raise web.HTTPForbidden(text="cross-origin request refused")
    device = access.device_of(request)
    if device is not None:
        request[DEVICE] = device
        response = await handler(request)
        access.renew(request, response, device)
        return response
    access.knock(request)
    if access.is_open(request):
        return await handler(request)
    if request.method == "GET" and not request.path.startswith(("/api/", "/static/", "/mcp")):
        # Any page asked for by a device without a key is the one that asks to be let in.
        return web.Response(
            status=401, text=gate.read_text(), content_type="text/html", headers={"Cache-Control": "no-store"}
        )
    return web.json_response({"ok": False, "error": "this device has not been let in"}, status=401)


# ---- routes ----------------------------------------------------------------------------------------


def _cookie(response: web.StreamResponse, value: str) -> None:
    response.set_cookie(COOKIE, value, max_age=KEY_DAYS * 86400, path="/", secure=True, httponly=True, samesite="Lax")


async def _json(request: web.Request) -> dict[str, Any]:
    try:
        body = await request.json()
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="a JSON object was expected")
    return body


async def _household(request: web.Request) -> Viewer:
    """Only somebody the house recognises hands out or takes back keys; a guest on the Wi-Fi does not."""
    if not same_origin(request):
        raise web.HTTPForbidden(text="cross-origin request refused")
    viewer = await request.app[ACCESS].viewer(request)
    if viewer.person is None:
        raise web.HTTPForbidden(text="this device does not belong to anybody")
    return viewer


async def _ask(request: web.Request) -> web.Response:
    access: Access = request.app[ACCESS]
    if not access.outside(request):
        raise web.HTTPNotFound()
    try:
        pending = access.ask(normalize_address(request.remote), request.headers.get("User-Agent"))
    except AccessError as error:
        return web.json_response({"ok": False, "error": str(error)}, status=429)
    return web.json_response({"ok": True, "request": pending.request, "code": pending.code, "seconds": PENDING_SECONDS})


async def _wait(request: web.Request) -> web.Response:
    access: Access = request.app[ACCESS]
    if not access.outside(request):
        raise web.HTTPNotFound()
    state, cookie = access.collect(str((await _json(request)).get("request") or ""))
    response = web.json_response({"ok": True, "state": state})
    if cookie:
        _cookie(response, cookie)
    return response


async def _list(request: web.Request) -> web.Response:
    access = request.app.get(ACCESS)
    if access is None:
        return web.json_response({"ok": True, "enabled": False})
    viewer = await access.viewer(request)
    if viewer.person is None:
        return web.json_response({"ok": True, "enabled": True, "host": access.host, "allowed": False})
    described = access.describe(request.get(DEVICE))
    return web.json_response({"ok": True, **described, "allowed": True, "people": access.people(viewer)})


async def _approve(request: web.Request) -> web.Response:
    access: Access = request.app[ACCESS]
    viewer = await _household(request)
    body = await _json(request)
    person = person_id(body.get("person")) if body.get("person") else None
    if person is not None and person not in access.people(viewer):
        raise web.HTTPForbidden(text="that person's presence is not yours to give")
    try:
        device = access.approve(str(body.get("code") or ""), person, normalize_address(request.remote))
    except AccessError as error:
        return web.json_response({"ok": False, "error": str(error)}, status=404)
    return web.json_response({"ok": True, "device": device.describe()})


async def _revoke(request: web.Request) -> web.Response:
    access: Access = request.app[ACCESS]
    await _household(request)
    done = await access.revoke(str((await _json(request)).get("id") or ""), normalize_address(request.remote))
    return web.json_response({"ok": done}, status=200 if done else 404)


def setup(app: web.Application, access: Access | None) -> None:
    """The door's routes. Without a public host only the one that says so exists."""
    app.router.add_get("/api/access", _list)
    if access is None:
        return
    app[ACCESS] = access
    app.router.add_post("/api/access/request", _ask)
    app.router.add_post("/api/access/wait", _wait)
    app.router.add_post("/api/access/approve", _approve)
    app.router.add_post("/api/access/revoke", _revoke)
