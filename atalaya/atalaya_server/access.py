"""From outside the home: the devices that are let in.

On the home network and the tailnet Atalaya has no login, because there the
network is the boundary. Published on the internet (the `public_host` option) it
answers on a port of its own, and on that port only to devices the household has
let in. A device that arrives without a key shows a code; somebody the house
recognises types that code in Settings on a device already inside, and the new
device receives its key: a cookie only that browser holds, of which the server
keeps a hash. The other way round, somebody inside makes an invitation: a link
that lets in the first device that opens it and taps the button, once, within a
quarter of an hour. Keys can be renamed, given to a person, paused and taken
back from the same Settings section, where the people are listed with their
devices and can be called by a name of their own or added. A device that is
somebody's keeps its key however long it goes unseen; only nobody's devices are
forgotten.

What tells an outside visitor from one at home is the port the connection
arrived on (the router forwards the internet to the public port and nothing
else), never anything the request says about itself.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import ipaddress
import json
import logging
import re
import secrets
import time
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web
from aiohttp.http_exceptions import HttpProcessingError

from .guests import PASS, Guests
from .guests import serve as guest_serve
from .hub import Hub, HubError, log
from .viewer import Viewer, normalize_address, person_id

COOKIE = "__Host-atalaya"  # the prefix makes browsers insist on HTTPS, this host only and the whole site
KEY_DAYS = 400  # as long as browsers keep a cookie; a device of nobody's not seen for that long is forgotten
RENEW_SECONDS = 7 * 86400  # a device that keeps coming gets its cookie again, so it never has to ask twice
CODE_DIGITS = 6
PENDING_SECONDS = 600
COLLECT_SECONDS = 120  # after the code is typed, how long the new device has to come for its key
MAX_PENDING = 20  # per kind of address (home, internet), so the internet cannot crowd out a request made at home
MAX_DEVICES = 60
MAX_NAME = 40
INVITE_SECONDS = 900
MAX_INVITES = 8
SEEN_EVERY_SECONDS = 3600  # how often a device's last visit is written down
HSTS = "max-age=15552000"

# Per address: requests for a code, and everything a device without a key may ask.
REQUESTS = (6, 600)
JOINS = (10, 600)
KNOCKS = (240, 60)
# The songbook's page counts apart: a whole party opens it at once, from the one address of the house's Wi-Fi, and
# each phone asks for some ten files. Its token cannot be guessed by trying.
SINGERS = (2000, 60)
SONGBOOK = ("/cancionero", "/api/songbook", "/static/songbook/", "/static/vendor/preact-htm.js", "/cancionero/art/")

# What a device without a key may fetch: the page that asks to be let in, the one a party's QR opens
# (guests.py), the one of the songbook's QR (songs/, whose songs need the link's token), and nothing of the house.
OPEN_FILES = ("/static/gate/", "/static/icon.svg", "/static/icons/", *SONGBOOK[2:])
OPEN_PAGES = ("/evento", "/spotify/callback", "/cancionero")
OPEN_CALLS = (
    "/api/access/request",
    "/api/access/wait",
    "/api/access/join",
    "/api/event/join",
    "/api/songbook",
    "/api/songbook/live",
    "/api/songbook/ask",
    "/api/songbook/add",
    "/api/songbook/seek",
)
# Calls that are not a device's: they carry a secret of their own and are judged where they are answered
# (the house's Alexa skill, alexa_skill.py).
OWN_KEY_CALLS = ("/api/alexa-skill",)
# What the agents publish (reports.py): with a token instead of a device's key, and a report's files with a ticket.
PUBLISHING = "/api/informes"
TICKETED = "/informes/v/"


# What the phones of who sees everyone are told when a device gets a key: nobody comes in unnoticed.
NOTICE = {
    "es": {
        "title": "Nuevo dispositivo en Atalaya",
        "body": "{name} ya puede entrar desde fuera. {whose} Si no lo esperabas, quítale el acceso en Ajustes.",
        "owner": "Es de {person}.",
        "nobody": "No es de nadie.",
    },
    "en": {
        "title": "New device in Atalaya",
        "body": "{name} can now come in from outside. {whose} If you did not expect it, take its key back in Settings.",
        "owner": "It is {person}'s.",
        "nobody": "It is nobody's.",
    },
}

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


class QuietStrangers(logging.Filter):
    """The bots of the internet send requests that are not HTTP, and aiohttp logs each with its trace and what
    it asked for. Here each is a line that says who and what was wrong with it, and nothing of what it sent."""

    def filter(self, record: logging.LogRecord) -> bool:
        error = record.exc_info[1] if isinstance(record.exc_info, tuple) else None
        if isinstance(error, HttpProcessingError):
            address = record.args[0] if isinstance(record.args, tuple) and record.args else "?"
            record.msg, record.args = "turned away a malformed request from %s (%s)", (address, type(error).__name__)
            record.exc_info = record.exc_text = None
            record.levelno, record.levelname = logging.INFO, "INFO"
        return True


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
    paused: bool = False  # it keeps its key, but the door stays shut for it until somebody opens it again

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "person": self.person,
            "created": self.created,
            "seen": self.seen,
            "address": self.address,
            "paused": self.paused,
        }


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
class Invite:
    """A way in handed out from inside: whoever opens its link first, once, gets a key."""

    token: str
    person: str | None
    created: float
    by: str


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


class TooMany(AccessError):
    """Asked too often from one address: later, the same thing may be done."""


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
        self.invites: dict[str, Invite] = {}
        self.limiter = Limiter()
        self.sockets: dict[str, set[web.WebSocketResponse]] = {}
        self.certificate: Any = None  # what tells the state of the HTTPS certificate (acme.py)
        self.tell: Callable[[str, str], Awaitable[None]] | None = None  # a title and a message, to the phones
        self.words = NOTICE["es"]
        self._telling: set[asyncio.Task[None]] = set()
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
            return path in OPEN_PAGES or (path.startswith(OPEN_FILES) and ".." not in path)
        return request.method == "POST" and path in OPEN_CALLS

    def device_of(self, request: web.Request) -> Device | None:
        """The device a request's cookie belongs to."""
        ident, _, key = request.cookies.get(COOKIE, "").partition(".")
        device = self.devices.get(ident)
        if device is None or not key or not hmac.compare_digest(device.key, _hash(key)) or device.paused:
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
        kind, most = ("songbook", SINGERS) if request.path.startswith(SONGBOOK) else ("knock", KNOCKS)
        if not self.limiter.allow(kind, normalize_address(request.remote), *most, self.clock()):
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
        device, cookie = self._admit(pending.name, person, pending.address)
        # From now the wait is for the device to come for its key.
        pending.cookie, pending.device, pending.created = cookie, device.id, self.clock()
        log.info("%s let in %s from %s%s", by, device.name, device.address, f" as {person}" if person else "")
        return device

    def _admit(self, name: str, person: str | None, address: str) -> tuple[Device, str]:
        """A new device and its cookie."""
        if len(self.devices) >= MAX_DEVICES:
            raise AccessError("too many devices; remove one first")
        now, key = self.clock(), secrets.token_urlsafe(32)
        device = Device(secrets.token_hex(8), name, _hash(key), now, now, person, address, now)
        self.devices[device.id] = device
        self._save()
        return device, f"{device.id}.{key}"

    def announce(self, device: Device) -> None:
        """Tell the house that a device got a key, without making anybody wait for it."""
        if self.tell is None:
            return
        state = self.hub.states.get(device.person or "") or {}
        person = state.get("a", {}).get("friendly_name") or device.person
        whose = self.words["owner"].format(person=person) if person else self.words["nobody"]
        message = self.words["body"].format(name=device.name, whose=whose)
        task = asyncio.create_task(self._tell(self.words["title"], message))
        self._telling.add(task)
        task.add_done_callback(self._telling.discard)

    async def _tell(self, title: str, message: str) -> None:
        try:
            await self.tell(title, message)
        except (HubError, OSError, TimeoutError) as error:
            log.warning("the phones were not told of a new device: %s", error)

    def invite(self, person: str | None, by: str) -> Invite:
        """Somebody inside wants to let a device in without waiting for its code: a link for it."""
        now = self.clock()
        self.invites = {t: i for t, i in self.invites.items() if now - i.created < INVITE_SECONDS}
        while len(self.invites) >= MAX_INVITES:
            del self.invites[min(self.invites, key=lambda token: self.invites[token].created)]
        invite = Invite(secrets.token_urlsafe(24), person, now, by)
        self.invites[invite.token] = invite
        return invite

    def join(self, token: str, address: str, user_agent: str | None) -> str:
        """A device opens an invitation: its cookie, if the invitation is still good. It is good once."""
        now = self.clock()
        if not self.limiter.allow("join", address, *JOINS, now):
            raise TooMany("too many requests; wait a few minutes")
        invite = self.invites.get(str(token or ""))
        if invite is None or now - invite.created >= INVITE_SECONDS:
            self.invites.pop(str(token or ""), None)
            raise AccessError("this invitation is no longer good")
        if len(self.devices) >= MAX_DEVICES:
            raise AccessError("too many devices; remove one first")  # the invitation stays good meanwhile
        del self.invites[invite.token]
        device, cookie = self._admit(device_name(user_agent), invite.person, address)
        who = f" as {invite.person}" if invite.person else ""
        log.info("%s came in from %s with an invitation by %s%s", device.name, address, invite.by, who)
        return cookie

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

    async def _shut(self, ident: str) -> None:
        for socket in list(self.sockets.pop(ident, ())):
            with contextlib.suppress(ConnectionError, RuntimeError):
                await socket.close(code=4401, message=b"key taken back")

    async def revoke(self, ident: str, by: str) -> bool:
        device = self._forget(ident)
        if device is None:
            return False
        log.info("%s took back the key of %s", by, device.name)
        await self._shut(ident)
        return True

    async def change(self, ident: str, changes: dict[str, Any], by: str) -> Device | None:
        """Rename a device, say whose it is, or shut the door for it for a while (`paused`)."""
        device = self.devices.get(ident)
        if device is None:
            return None
        if "name" in changes:
            name = " ".join(str(changes["name"] or "").split())[:MAX_NAME]
            if not name:
                raise AccessError("a device needs a name")
            device.name = name
        if "person" in changes:
            device.person = changes["person"]
        if "paused" in changes:
            device.paused = bool(changes["paused"])
            log.info("%s %s the key of %s", by, "paused" if device.paused else "gave back", device.name)
        self._save()
        if device.paused or "person" in changes:
            await self._shut(ident)  # what it may see has changed: its page connects again, or finds the door shut
        return device

    def forget_unused(self) -> None:
        """Nobody's devices that have not come for as long as their cookie lasts are forgotten.

        A device of somebody's of the house is kept however long it is away: its key never runs out
        here, and every visit sends its cookie again for as long as the browser allows.
        """
        limit = self.clock() - KEY_DAYS * 86400
        for ident in [i for i, device in self.devices.items() if device.seen < limit and not device.person]:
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
            "devices": [
                {**device.describe(), "current": device is current, "online": bool(self.sockets.get(device.id))}
                for device in devices
            ],
        }


ACCESS = web.AppKey("access", Access)
# Where the device behind an outside request is kept on it (a typed key where aiohttp has them).
DEVICE: Any = web.RequestKey("device", Device) if hasattr(web, "RequestKey") else "atalaya_device"


# ---- the middleware's part ---------------------------------------------------------------------------


def same_origin(request: web.Request) -> bool:
    origin = request.headers.get("Origin")
    return origin is not None and urlsplit(origin).netloc == request.host


async def outside(
    access: Access, request: web.Request, handler: Any, hostname: str, gate: Path, guests: Guests | None = None
) -> web.StreamResponse:
    """Answer a request that arrived on the public port: to a device with a key, to a party guest with a pass
    for what they were given (guests.py), or about getting in."""
    if hostname != access.host:
        raise web.HTTPForbidden(text="Atalaya does not answer to that name here.")
    if request.method == "POST" and request.path in OWN_KEY_CALLS:
        return await handler(request)
    if "Authorization" in request.headers and f"{request.path}/".startswith(f"{PUBLISHING}/"):
        return await handler(request)  # no cookie counts there: the token is judged where it is answered
    if request.method not in ("GET", "HEAD") and not same_origin(request):
        # A key travels with whatever the browser sends here; only our own page may make it change things.
        raise web.HTTPForbidden(text="cross-origin request refused")
    # A party's QR opens its guest page on whatever device follows it, one of the house's too: the pass
    # comes before the device's own key until the device leaves the party or the party ends (guests.py).
    event = guests.holder(request, secure=True) if guests is not None else None
    if event is not None:
        return await guest_serve(request, handler, event)
    device = access.device_of(request)
    if device is not None:
        request[DEVICE] = device
        response = await handler(request)
        access.renew(request, response, device)
        return response
    if request.method in ("GET", "HEAD") and request.path.startswith(TICKETED):
        return await handler(request)
    access.knock(request)
    if access.is_open(request):
        return await handler(request)
    page = request.method == "GET" and not request.path.startswith(("/api/", "/static/", "/mcp"))
    if page and PASS in request.cookies:
        # A guest whose party is over: the page that says so, and the pass goes.
        moved = web.Response(status=302, headers={"Location": "/evento", "Cache-Control": "no-store"})
        moved.del_cookie(PASS, path="/", secure=True, httponly=True, samesite="Lax")
        return moved
    if page:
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
    people = access.people(viewer)
    return web.json_response(
        {"ok": True, **described, "allowed": True, "people": people, "everyone": viewer.everyone, "me": viewer.person}
    )


async def _approve(request: web.Request) -> web.Response:
    access: Access = request.app[ACCESS]
    viewer = await _household(request)
    body = await _json(request)
    person = _person(access, viewer, body.get("person"))
    try:
        device = access.approve(str(body.get("code") or ""), person, normalize_address(request.remote))
    except AccessError as error:
        return web.json_response({"ok": False, "error": str(error)}, status=404)
    access.announce(device)
    return web.json_response({"ok": True, "device": device.describe()})


def _person(access: Access, viewer: Viewer, value: Any) -> str | None:
    """Whose a device is said to be: nobody's, or somebody whose presence the one asking may give."""
    if not value:
        return None
    person = person_id(value)
    if person is None or person not in access.people(viewer):
        raise web.HTTPForbidden(text="that person's presence is not yours to give")
    return person


async def _invite(request: web.Request) -> web.Response:
    access: Access = request.app[ACCESS]
    viewer = await _household(request)
    person = _person(access, viewer, (await _json(request)).get("person"))
    invite = access.invite(person, normalize_address(request.remote))
    # The invitation travels after the #, which browsers keep to themselves: a chat that previews
    # the link asks for the page and learns nothing, and the page uses it only when its button is tapped.
    return web.json_response(
        {"ok": True, "url": f"https://{access.host}/#entrar={invite.token}", "seconds": INVITE_SECONDS}
    )


async def _join(request: web.Request) -> web.Response:
    access: Access = request.app[ACCESS]
    if not access.outside(request):
        raise web.HTTPNotFound()
    token = (await _json(request)).get("invite")
    try:
        cookie = access.join(str(token or ""), normalize_address(request.remote), request.headers.get("User-Agent"))
    except AccessError as error:
        return web.json_response({"ok": False, "error": str(error)}, status=429 if isinstance(error, TooMany) else 410)
    access.announce(access.devices[cookie.partition(".")[0]])
    response = web.json_response({"ok": True})
    _cookie(response, cookie)
    return response


async def _change(request: web.Request) -> web.Response:
    access: Access = request.app[ACCESS]
    viewer = await _household(request)
    body = await _json(request)
    changes: dict[str, Any] = {key: body[key] for key in ("name", "paused") if key in body}
    if "person" in body:
        changes["person"] = _person(access, viewer, body["person"])
    try:
        device = await access.change(str(body.get("id") or ""), changes, normalize_address(request.remote))
    except AccessError as error:
        return web.json_response({"ok": False, "error": str(error)}, status=400)
    if device is None:
        return web.json_response({"ok": False, "error": "no such device"}, status=404)
    return web.json_response({"ok": True, "device": device.describe()})


async def _rename_person(request: web.Request) -> web.Response:
    """Call a person by a name of their own, or by Home Assistant's again with an empty one.

    Oneself, or anybody for who sees everybody.
    """
    access: Access = request.app[ACCESS]
    viewer = await _household(request)
    body = await _json(request)
    person = person_id(body.get("person"))
    if person is None or person not in access.hub.states or not (viewer.everyone or person == viewer.person):
        raise web.HTTPForbidden(text="that person's name is not yours to change")
    name = " ".join(str(body.get("name") or "").split())[:MAX_NAME] or None
    try:
        await access.hub.rename_person(person, name)
    except HubError as error:
        return web.json_response({"ok": False, "error": str(error)}, status=502)
    log.info("%s calls %s %s", normalize_address(request.remote), person, repr(name) if name else "by their own name")
    return web.json_response({"ok": True})


async def _add_person(request: web.Request) -> web.Response:
    """Somebody new to give devices to: a person in Home Assistant without an account. Only who sees everybody."""
    access: Access = request.app[ACCESS]
    viewer = await _household(request)
    if not viewer.everyone:
        raise web.HTTPForbidden(text="only who sees everybody adds people")
    name = " ".join(str((await _json(request)).get("name") or "").split())[:MAX_NAME]
    if not name:
        return web.json_response({"ok": False, "error": "a person needs a name"}, status=400)
    try:
        person = await access.hub.add_person(name)
    except HubError as error:
        return web.json_response({"ok": False, "error": str(error)}, status=502)
    log.info("%s added %s (%s)", normalize_address(request.remote), person, name)
    return web.json_response({"ok": True, "person": person})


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
    app.router.add_post("/api/access/invite", _invite)
    app.router.add_post("/api/access/join", _join)
    app.router.add_post("/api/access/device", _change)
    app.router.add_post("/api/access/person", _rename_person)
    app.router.add_post("/api/access/people", _add_person)
