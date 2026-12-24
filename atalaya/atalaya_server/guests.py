"""Party guests: one printed QR opens three things of Atalaya for a few hours.

Somebody of the house makes the QR in Settings › System for the hours of the party, bound to the
Spotify list that is chosen then. Whoever scans it during those hours gets a pass: a cookie holding
the event's token, which runs out when the event does. With it the page shows the house map with its
lights, the TV's remote and the shared Spotify list, and nothing else. The server sends a guest no
presence, notifications, shopping, expenses or settings, answers only the calls those three need,
and lets them switch only lights and drive only the TVs. Ending the event, or its end time, closes
every pass at once. The QR shows the guest page on any device, one that was let in too: its key
waits under the pass, and «Leave guest mode» gives it back its own page.
"""

from __future__ import annotations

import contextlib
import json
import re
import secrets
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any

import segno
from aiohttp import web

from .appliances import find_appliances
from .vacuums import find_vacuums
from .viewer import EXPORTED, PRESENCE_DOMAINS, Viewer

PASS = "__Host-atalaya-guest"  # noqa: S105 - the pass's cookie name on the public HTTPS name, not a secret
PASS_PLAIN = "atalaya-guest"  # noqa: S105 - the same in the demo, over plain HTTP on this machine
LAST_SECOND = 253402300799  # 9999-12-31

# What a guest may ask for, and nothing more: the page, its files, the live feed, the TV's remote and the music,
# and the songbook's page, which asks for the token of its own link (songs/).
_GET = re.compile(r"/(|sw\.js|evento|cancionero|api/ws|api/health|api/heating|api/tv/art/[\w.]+|static/[\w./-]+)")
_POST = re.compile(r"/api/(spotify|songbook(/live|/ask|/add)?|event/(join|leave)|tv/[\w-]+/(key|app|text|seek|sound))")
# What a guest may do through the live feed: lights, and the TVs' own players.
SERVICES = {
    "light": frozenset({"turn_on", "turn_off", "toggle"}),
    "media_player": frozenset(
        {
            "turn_on",
            "turn_off",
            "media_play_pause",
            "media_play",
            "media_pause",
            "media_next_track",
            "media_previous_track",
            "volume_set",
            "volume_mute",
            "volume_up",
            "volume_down",
            "select_source",
        }
    ),
}
# What the house map and its temperature charts read of every room, besides whatever the floor plan
# places (views/house.js, house3d/, model.js, climate.js). tests/test_access.py reads those files, so
# that what they come to read reaches guests too.
MAP_DOMAINS = ("light.", "climate.", "cover.", "sun.", "weather.")
MAP_CLASSES = {
    "sensor.": frozenset({"temperature", "humidity"}),
    "binary_sensor.": frozenset({"occupancy", "presence", "motion"}),
}


class GuestError(Exception):
    """Something about the event that cannot be done; the message is a code the page translates."""


class Guests:
    """One invitation at a time, kept on disk so a printed QR outlives a restart."""

    def __init__(self, path: Path | None, clock: Callable[[], float] = time.time) -> None:
        self.path, self.clock = path, clock
        self.sockets: set[web.WebSocketResponse] = set()
        try:
            self.event: dict[str, Any] | None = json.loads(path.read_text()) if path and path.exists() else None
        except (OSError, ValueError):
            self.event = None

    def _save(self, event: dict[str, Any] | None) -> None:
        if self.path:
            if event:
                temporary = self.path.with_suffix(".tmp")
                temporary.touch(mode=0o600)
                temporary.write_text(json.dumps(event))
                temporary.replace(self.path)
            else:
                self.path.unlink(missing_ok=True)
        self.event = event

    def present(self) -> dict[str, Any] | None:
        """The event that is scheduled or going on; one that has ended is forgotten."""
        if self.event and self.clock() >= self.event["end"]:
            self._save(None)
        return self.event

    def create(self, start: Any, end: Any, playlist: str, name: str) -> None:
        if self.present():
            raise GuestError("changed")
        if type(start) is not int or type(end) is not int or not 0 <= start < end <= LAST_SECOND or end <= self.clock():
            raise GuestError("dates")
        self._save({"token": secrets.token_urlsafe(32), "id": playlist, "name": name, "start": start, "end": end})

    async def revoke(self) -> None:
        self._save(None)
        await self.close_all()

    async def close_all(self) -> None:
        for socket in list(self.sockets):
            with contextlib.suppress(ConnectionError, RuntimeError):
                await socket.close(code=4401, message=b"the party is over")

    def link(self, base: str) -> str:
        event = self.present()
        return f"{base}/evento#{event['token']}" if event else ""

    def describe(self, base: str) -> dict[str, Any] | None:
        """The event as Settings shows it, with its link and its QR."""
        if not (event := self.present()):
            return None
        url = self.link(base)
        return {
            "id": event["id"],
            "name": event["name"],
            "start": event["start"],
            "end": event["end"],
            "active": self.clock() >= event["start"],
            "url": url,
            "qr": segno.make_qr(url, error="m").svg_data_uri(scale=8, light="white"),
        }

    def status(self, token: str) -> tuple[str, dict[str, Any] | None]:
        """("open" | "early" | "closed", the event) for whoever holds this token."""
        event = self.present()
        if not event or not token.isascii() or not secrets.compare_digest(event["token"], token):
            return "closed", None
        return ("early" if self.clock() < event["start"] else "open"), event

    # ---- the pass ---------------------------------------------------------------------------------

    @staticmethod
    def cookie_name(secure: bool) -> str:
        return PASS if secure else PASS_PLAIN

    def holder(self, request: web.Request, secure: bool) -> dict[str, Any] | None:
        """The event a request's pass is for, while the event goes on."""
        token = request.cookies.get(self.cookie_name(secure), "")
        state, event = self.status(token) if token else ("closed", None)
        return event if state == "open" else None

    def give(self, response: web.StreamResponse, secure: bool) -> None:
        if not (event := self.present()):
            return
        response.set_cookie(
            self.cookie_name(secure),
            event["token"],
            max_age=max(1, int(event["end"] - self.clock())),
            path="/",
            secure=secure,
            httponly=True,
            samesite="Lax",
        )

    def public(self) -> dict[str, Any] | None:
        """What a guest's page is told of the event."""
        event = self.present()
        return {"name": event["name"], "end": event["end"]} if event else None


GUESTS = web.AppKey("guests", Guests)
# Where the event behind a guest's request is kept on it (a typed key where aiohttp has them).
GUEST: Any = web.RequestKey("guest", dict) if hasattr(web, "RequestKey") else "atalaya_guest"


async def serve(request: web.Request, handler: Any, event: dict[str, Any]) -> web.StreamResponse:
    """Answer a guest: only what the three things they were given need."""
    if not allowed(request):
        return web.json_response({"ok": False, "error": "not for guests"}, status=403)
    request[GUEST] = event
    return await handler(request)


def allowed(request: web.Request) -> bool:
    """Whether a guest may make this request."""
    if request.method in ("GET", "HEAD"):
        return bool(_GET.fullmatch(request.path)) and ".." not in request.path
    return request.method == "POST" and bool(_POST.fullmatch(request.path))


def tvs(entities: Mapping[str, Any], states: Mapping[str, Any]) -> list[Any]:
    return [item for item in find_appliances(entities, states) if item.kind == "tv"]


def placed(plan: Any) -> set[str]:
    """Every entity the floor plan names, whatever it places (lamps, air conditioners, a TV, blinds, doors...)."""
    found: set[str] = set()
    if isinstance(plan, dict):
        for key, value in plan.items():
            if key == "entity" and isinstance(value, str):
                found.add(value)
            else:
                found |= placed(value)
    elif isinstance(plan, list):
        for value in plan:
            found |= placed(value)
    return found


def viewer(address: str, entities: Mapping[str, Any], states: Mapping[str, Any], plan: Any = None) -> Viewer:
    """A guest: they see what the house map and its charts show and the TVs; they work lights and TVs only.

    What the map shows is whatever the floor plan places, and every room's lights, air conditioners,
    blinds, temperature, humidity and occupancy, the sun and the weather. Nobody's whereabouts, ever.
    """
    by_domain = {entity for entity in states if entity.startswith(MAP_DOMAINS)}
    by_class = {
        entity
        for entity, state in states.items()
        for prefix, classes in MAP_CLASSES.items()
        if entity.startswith(prefix)
        and (state.get("a") or {}).get("device_class") in classes
        and not (entities.get(entity) or {}).get("category")
    }
    players = {entity for tv in tvs(entities, states) for entity in tv.roles.values() if isinstance(entity, str)}
    robots = {
        entity
        for robot in find_vacuums(dict(entities), dict(states))
        for entity in (robot.entity, *robot.roles.values())
        if isinstance(entity, str)
    }
    seen = by_domain | by_class | players | robots | placed(plan)
    lights = {entity for entity in seen if entity.startswith("light.")}
    tv_players = {entity for entity in players if entity.startswith("media_player.")}
    return Viewer(
        address=address,
        guest=True,
        visible=frozenset(entity for entity in seen if not entity.startswith((*PRESENCE_DOMAINS, *EXPORTED))),
        operable=frozenset(lights | tv_players),
    )


def may_call(guest: Viewer, domain: str, service: str, target: Mapping[str, list[str]]) -> bool:
    """A light or a TV of the house, by its own entity, and only the services a guest needs."""
    entity_ids = target.get("entity_id") or []
    return (
        service in SERVICES.get(domain, ())
        and set(target) == {"entity_id"}
        and bool(entity_ids)
        and all(entity in guest.operable for entity in entity_ids)
    )


# The printed QR: an A4 page, «Atalaya» above the code and nothing else, the two in its middle.
_PAGE_WIDTH, _PAGE_HEIGHT = 595.28, 841.89  # A4 portrait, in points
_QR_SIDE = _PAGE_WIDTH / 4  # a quarter of the page's width: about 5 cm, scanned from a table
_TITLE = "Atalaya"
_TITLE_SIZE = 22
_TITLE_GAP = 16  # from the title's baseline to the code
# Helvetica-Bold's widths (thousandths of the type size) for the title's letters, to centre it.
_TITLE_WIDTHS = {"A": 722, "t": 333, "a": 556, "l": 278, "y": 556}


def qr_pdf(url: str) -> bytes:
    """The party QR as a one-page A4 PDF with «Atalaya» on top, drawn in vectors so it prints sharp at any size."""
    matrix = segno.make_qr(url, error="m").matrix
    size = len(matrix)
    side = _QR_SIDE
    module = side / size
    left = (_PAGE_WIDTH - side) / 2
    # The title's capitals and the code, as one block in the middle of the page.
    block = _TITLE_SIZE * 0.72 + _TITLE_GAP + side
    top = (_PAGE_HEIGHT + block) / 2 - _TITLE_SIZE * 0.72 - _TITLE_GAP
    squares = []
    for row, cells in enumerate(matrix):
        column = 0
        while column < size:
            if not cells[column]:
                column += 1
                continue
            run = column
            while run < size and cells[run]:
                run += 1
            y = top - (row + 1) * module
            squares.append(f"{left + column * module:.2f} {y:.2f} {(run - column) * module:.2f} {module:.2f} re")
            column = run
    title_width = sum(_TITLE_WIDTHS[letter] for letter in _TITLE) * _TITLE_SIZE / 1000
    content = "\n".join(
        [
            "0 g",
            f"BT /F1 {_TITLE_SIZE} Tf {(_PAGE_WIDTH - title_width) / 2:.2f} {top + _TITLE_GAP:.2f} Td ({_TITLE}) Tj ET",
            *squares,
            "f",
        ]
    ).encode()
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        (
            f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 {_PAGE_WIDTH} {_PAGE_HEIGHT}] "
            "/Resources << /Font << /F1 5 0 R >> >> /Contents 4 0 R >>"
        ).encode(),
        b"<< /Length %d >>\nstream\n" % len(content) + content + b"\nendstream",
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica-Bold >>",
        f"<< /Title ({_TITLE}) >>".encode(),
    ]
    pdf = bytearray(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(pdf))
        pdf += b"%d 0 obj\n" % number + body + b"\nendobj\n"
    xref = len(pdf)
    pdf += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    pdf += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    pdf += b"trailer\n<< /Size %d /Root 1 0 R /Info %d 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        len(objects),
        xref,
    )
    return bytes(pdf)
