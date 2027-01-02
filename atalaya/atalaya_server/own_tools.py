"""Each person's own corner of Casa › Tools: their links and the webs they made, seen by them alone.

Whose a thing is comes from the device that adds it, as the house recognises it (viewer.py) or as it was said to
be when it was let in from outside (access.py), never from what the request claims. Who sees everybody may also
add one for somebody else. A person may show one of theirs to the others, who can open it and not change it.

The webs are made on a computer by an agent (the atalaya-webs skill), and that computer may be nobody's for the
house. At home, such a device may say whose the web is and add it, and nothing else: it is shown no list, and it
cannot change or remove what is there.
"""

from __future__ import annotations

import json
import logging
import os
import re
import secrets
import time
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from .access import ACCESS, DEVICE, same_origin
from .catalog import fold
from .viewer import Viewer, normalize_address, own_tools_seen

log = logging.getLogger("atalaya")

MAX_ITEMS = 60  # each person's
MAX_URL = 600
FIELDS = {"title": 40, "note": 80, "emoji": 8}
_SCHEME = re.compile(r"^[a-z][a-z0-9+.-]*:(?!\d)", re.I)  # «casa.local:8123» is a name and a port


class OwnToolError(ValueError):
    """What was asked cannot be; the message is safe to show."""

    def __init__(self, message: str, status: int = 400) -> None:
        super().__init__(message)
        self.status = status


def clean_url(value: Any) -> str:
    """An address of the web as the page may open it: http or https, and no password in it."""
    url = str(value or "").strip()
    if url and not _SCHEME.match(url):
        url = f"https://{url}"
    try:
        parts = urlsplit(url)
        right = parts.scheme in ("http", "https") and parts.hostname and parts.username is None and parts.port != 0
    except ValueError:
        right = False
    if not right or len(url) > MAX_URL or re.search(r"[\s\x00-\x1f\\]", url):
        raise OwnToolError("Esa dirección no vale: tiene que ser una página web.")
    return url


def person_named(states: Mapping[str, Mapping[str, Any]], said: Any) -> str | None:
    """The person entity somebody means by «Gerard», «gerard» or «person.gerard»."""
    if str(said).startswith("person."):
        return said if said in states else None
    wanted = fold(str(said or "").strip())
    if not wanted:
        return None
    for entity_id, state in states.items():
        if not entity_id.startswith("person."):
            continue
        full = fold(str((state.get("a") or {}).get("friendly_name") or ""))
        if wanted in {fold(entity_id[7:]), full, full.split(" ")[0]}:
            return entity_id
    return None


class OwnTools:
    def __init__(self, path: Path | None, clock: Callable[[], float] = time.time) -> None:
        self.path, self.clock = path, clock
        self.items: list[dict[str, Any]] = []
        self.on_change: Callable[[], None] = lambda: None
        if path is None or not path.exists():
            return
        try:
            stored = json.loads(path.read_text())["items"]
            self.items = [item for item in stored if {"id", "person", "title", "url", "shared"} <= item.keys()]
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
            log.warning("own tools: could not read %s: %s", path, error)

    def _write(self, items: list[dict[str, Any]]) -> None:
        """Kept on disk first: what could not be written is not shown as done."""
        if self.path is not None:
            temporary = self.path.with_suffix(".tmp")
            try:
                temporary.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=1))
                os.replace(temporary, self.path)
            except OSError as error:
                log.warning("own tools: could not write %s: %s", self.path, error)
                raise OwnToolError("No se ha podido guardar.", 500) from None
        self.items = items
        self.on_change()

    def seen_by(self, viewer: Viewer) -> list[dict[str, Any]]:
        return own_tools_seen(self.items, viewer)

    def _mine(self, key: Any, person: str | None) -> dict[str, Any]:
        item = next((item for item in self.items if item["id"] == key and person and item["person"] == person), None)
        if item is None:
            raise OwnToolError("Eso ya no está entre tus cosas.", 404)
        return item

    def save(self, body: Mapping[str, Any], person: str, *, only_add: bool = False) -> dict[str, Any]:
        """Add one, or change it (`id`). The same address again is the same one, so publishing twice keeps one tile."""
        url = clean_url(body.get("url"))
        words = {name: " ".join(str(body.get(name) or "").split())[:most] for name, most in FIELDS.items()}
        words["title"] = words["title"] or (urlsplit(url).hostname or "").removeprefix("www.")[: FIELDS["title"]]
        if body.get("id"):
            old = self._mine(body["id"], person)
        else:
            old = next((item for item in self.items if item["person"] == person and item["url"] == url), None)
        if old is not None and only_add:
            return old
        if old is None and sum(item["person"] == person for item in self.items) >= MAX_ITEMS:
            raise OwnToolError(f"Ya hay {MAX_ITEMS}: quita alguna antes.")
        item = {
            "id": old["id"] if old else secrets.token_hex(5),
            "person": person,
            "url": url,
            **words,
            "shared": body.get("shared") is True,
            "at": old["at"] if old else int(self.clock()),
        }
        self._write([item if kept is old else kept for kept in self.items] if old else [*self.items, item])
        return item

    def drop(self, key: Any, person: str | None) -> None:
        item = self._mine(key, person)
        self._write([kept for kept in self.items if kept is not item])


OWN_TOOLS: web.AppKey[OwnTools] = web.AppKey("own_tools", OwnTools)


def setup(app: web.Application, own: OwnTools, hub: Any) -> None:
    """GET /api/own-tools, POST one (`url`, `title`, `emoji`, `note`, `shared`, `person`; `id` to change it), DELETE."""
    app[OWN_TOOLS] = own
    own.on_change = lambda: hub.broadcast({"type": "own_tools", "items": own.items})

    async def who(request: web.Request) -> Viewer:
        access = request.app.get(ACCESS)
        if access is not None:
            return await access.viewer(request)
        return await hub.identify(normalize_address(request.remote))

    def from_our_page(request: web.Request) -> None:
        if not same_origin(request):
            raise web.HTTPForbidden(text="cross-origin request refused")

    async def describe(request: web.Request) -> web.Response:
        return web.json_response({"ok": True, "items": own.seen_by(await who(request))})

    async def save(request: web.Request) -> web.Response:
        from_our_page(request)
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return web.json_response({"ok": False, "error": "expected an object"}, status=400)
        viewer = await who(request)
        named = person_named(hub.states, body.get("person"))
        try:
            if body.get("person") and named is None:
                raise OwnToolError("No conozco a esa persona.")
            stranger = viewer.person is None
            if stranger and (named is None or body.get("id") or viewer.guest or request.get(DEVICE) is not None):
                raise OwnToolError("Este dispositivo no es de nadie. Di para quién es, desde casa.", 403)
            if not stranger and named not in (None, viewer.person) and not viewer.everyone:
                raise OwnToolError("Solo puedes añadir cosas a tus Tools.", 403)
            person = named or viewer.person
            item = own.save(body, person, only_add=person != viewer.person)
        except OwnToolError as error:
            return web.json_response({"ok": False, "error": str(error)}, status=error.status)
        name = (hub.states[person].get("a") or {}).get("friendly_name") or person[7:]
        return web.json_response({"ok": True, "item": {"id": item["id"], "url": item["url"]}, "name": name})

    async def drop(request: web.Request) -> web.Response:
        from_our_page(request)
        try:
            own.drop(request.query.get("id"), (await who(request)).person)
        except OwnToolError as error:
            return web.json_response({"ok": False, "error": str(error)}, status=error.status)
        return web.json_response({"ok": True})

    app.router.add_get("/api/own-tools", describe)
    app.router.add_post("/api/own-tools", save)
    app.router.add_delete("/api/own-tools", drop)


def demo_own_tools() -> OwnTools:
    own = OwnTools(None)
    own.save(
        {"url": "https://example.org/recetas", "title": "Recetas", "emoji": "🍲"},
        "person.ana",
    )
    own.save({"url": "https://example.org/gimnasio", "title": "Gimnasio", "emoji": "🏋️", "shared": True}, "person.leo")
    own.save({"url": "https://example.org/regalo", "title": "Regalo", "emoji": "🎁"}, "person.leo")
    return own
