"""The Macs: where the PC's games can be played (mac_play.py) and where a video can be put, as on the TV's PC.

A Mac runs atalaya-mac (the mac_agent folder: its own README), which dials into /api/mac/agent with the key it
got when it paired. Pairing is the PC's (pc.py): a one-time code, one line to paste in Terminal, a key. It is
kept in a list of its own, so that a Mac is never offered as something to put on the TV.

They are one person's: only their page shows them, only they can put something on them, and the assistant offers
it to nobody else (`theirs`; viewer.py's pc_seen keeps them out of what the other pages are sent).

A video goes to the Mac's own Chrome, at full screen, whatever device it is asked from (`watch`), with the PC's
shield and jumps; what it shows comes back in the agent's state, under `video`. It is watched like the PC's:
where it was left is kept for who asked for it (episodes.py, through `on_open` and `on_page`).

Neither the pairing nor the agent answers from outside the house.
"""

from __future__ import annotations

import asyncio
import json
import secrets
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

from . import bertso
from .assistant_routes import _body, _fail, _same_origin
from .hub import log
from .pc import (
    AGENT_JUMP,
    CODE_SECONDS,
    CODE_TRIES,
    MAX_AT,
    MAX_NAME,
    MAX_URL,
    RATES,
    Link,
    PcError,
    _hash,
    _inside,
    _person,
    agent_package,
    agent_version,
    at_link,
    video_mark,
)
from .viewer import normalize_address

AGENT_DIR = Path(__file__).resolve().parent.parent / "mac_agent"
INSTALL_SCRIPT = Path(__file__).resolve().parent / "mac_install.sh"
PACKAGE = "atalaya_mac"
MAX_HOSTS = 8
CLIENTS = ("enhanced", "moonlight")  # the Moonlights a Mac may have; the other one opens when the first cannot
OPEN_SECONDS = 90.0  # Chrome's start, YouTube's notices and the wait for the video
VIDEO_SECONDS = 20.0
MEDIA = frozenset({"play_pause", "mute", "live", "fullscreen"})
PERSON = "person.geraitor"  # whose the Macs are
# What the link with an agent says, in the words of who asked for a video.
SAID = {
    "the PC did not answer": "El Mac no ha contestado",
    "the PC is not connected": "El Mac no está conectado",
    "the PC went away": "El Mac se ha desconectado",
}


@dataclass
class Mac:
    id: str
    name: str
    token: str  # its key's hash
    paired: float
    client: str = CLIENTS[0]  # the Moonlight that opens first


class Macs:
    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.paired: dict[str, Mac] = {}
        self.links: dict[str, Link] = {}
        self.moonlight: dict[str, dict[str, Any]] = {}  # Mac id -> its Moonlight: version and PCs it knows
        self.chrome: dict[str, str] = {}  # Mac id -> its Chrome's version: the ones that can show a video
        self.person = PERSON
        self.hub: Any = None  # who is asking, by their address (pc.py's _person)
        self.on_open: list[Callable[[str, str | None], None]] = []  # (address, who asked)
        self.on_page: list[Callable[[dict[str, Any] | None], None]] = []  # what a Mac shows, as it says it
        self.code: tuple[str, float, int] | None = None  # the one-time code, until when, tries left
        self.on_change: Callable[[], None] = lambda: None
        self.on_state: Callable[[str, dict[str, Any]], None] = lambda _mac_id, _state: None  # what each has open
        self._load()

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            raw = json.loads(self.path.read_text())
            self.paired = {item["id"]: Mac(**item) for item in raw.get("macs") or []}
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError) as error:
            log.warning("could not read the Macs in %s: %s", self.path, error)

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"macs": [asdict(item) for item in self.paired.values()]}, indent=1))
        except OSError as error:
            log.warning("could not keep the Macs: %s", error)

    def theirs(self, person: str | None) -> bool:
        """Whether the Macs are this person's. A device nobody recognises is nobody's."""
        return person is not None and person == self.person

    def describe(self) -> dict[str, Any]:
        code = self.code if self.code and self.code[1] > time.time() else None
        return {
            "macs": [
                {
                    "id": item.id,
                    "name": item.name,
                    "online": item.id in self.links,
                    "moonlight": self.moonlight.get(item.id),
                    "client": item.client,
                    "chrome": self.chrome.get(item.id),
                    "state": self.links[item.id].state if item.id in self.links else {},
                }
                for item in self.paired.values()
            ],
            "pairing": {"code": code[0], "until": code[1]} if code else None,
            "person": self.person,
        }

    # --- pairing ---------------------------------------------------------------------------------

    def new_code(self) -> dict[str, Any]:
        self.code = (f"{secrets.randbelow(1_000_000):06d}", time.time() + CODE_SECONDS, CODE_TRIES)
        self.on_change()
        return {"code": self.code[0], "until": self.code[1]}

    def cancel_code(self) -> None:
        self.code = None
        self.on_change()

    def code_valid(self, code: str) -> bool:
        return bool(self.code and self.code[1] > time.time() and secrets.compare_digest(self.code[0], code))

    def pair(self, code: str, name: str) -> tuple[Mac, str]:
        """Swap the one-time code for a key: a new Mac, or the one of the same name paired again."""
        if not self.code or self.code[1] <= time.time():
            raise PcError("no code is waiting: ask Atalaya for a new one")
        if not secrets.compare_digest(self.code[0].encode(), code.strip().encode()):
            left = self.code[2] - 1
            self.code = (self.code[0], self.code[1], left) if left > 0 else None
            self.on_change()
            raise PcError("wrong code")
        self.code = None
        name = " ".join(name.split())[:MAX_NAME] or "Mac"
        token = secrets.token_urlsafe(32)
        item = next((item for item in self.paired.values() if item.name == name), None)
        if item is None:
            item = Mac(secrets.token_hex(4), name, _hash(token), time.time())
            self.paired[item.id] = item
        else:
            item.token = _hash(token)
            self._hang_up(item.id)
        log.info("paired the Mac %s", name)
        self._save()
        self.on_change()
        return item, token

    def prefer(self, mac_id: str, client: Any) -> None:
        """Which of its two Moonlights opens first on this Mac."""
        if client not in CLIENTS or mac_id not in self.paired:
            raise PcError("no such Mac, or no such Moonlight")
        self.paired[mac_id].client = client
        self._save()
        self.on_change()

    def forget(self, mac_id: str) -> None:
        self.paired.pop(mac_id, None)
        self.moonlight.pop(mac_id, None)
        self.chrome.pop(mac_id, None)
        self._hang_up(mac_id)
        self._save()
        self.on_change()

    def _hang_up(self, mac_id: str) -> None:
        if (link := self.links.pop(mac_id, None)) is not None:
            asyncio.ensure_future(link.ws.close())

    def ready(self, mac_id: str | None = None) -> tuple[Mac, Link]:
        """A Mac that is connected now: the one asked for, or the first."""
        wanted = [mac_id] if mac_id else list(self.paired)
        found = next((key for key in wanted if key in self.links and key in self.paired), None)
        if found is None:
            raise PcError("El Mac no está conectado: ábrelo y prueba otra vez" if self.paired else "No hay ningún Mac")
        return self.paired[found], self.links[found]

    # --- a video on its screen -------------------------------------------------------------------

    async def video(self, mac_id: str, do: str, seconds: float = VIDEO_SECONDS, **args: Any) -> Any:
        """One of the orders for what the Mac's Chrome shows (its agent's video.py)."""
        item, link = self.ready(mac_id)
        if link.version and link.version != agent_version(AGENT_DIR):
            raise PcError(f"{item.name} se está actualizando: prueba en un minuto")
        if not self.chrome.get(item.id):
            raise PcError(f"Para ver vídeos en {item.name} hace falta Google Chrome")
        try:
            return await link.ask("video", seconds, do=do, **args)
        except PcError as error:
            raise PcError(SAID.get(str(error), str(error))) from None

    async def watch(
        self, mac_id: str, url: str, actor: str = "", shield: bool = False, person: str | None = None
    ) -> dict[str, Any]:
        """`url` at full screen on the Mac; with the shield, the video alone."""
        url = url.strip()
        if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname or len(url) > MAX_URL:
            raise PcError("only web links can be opened")
        item, link = self.ready(mac_id)
        if slug := bertso.session_of(url):  # many clips, which Atalaya's own page plays as one (pc.py's watch)
            moment = bertso.moment_of(url)
            url, shield = bertso.tv_link(link.base, slug, moment) if link.base else bertso.page_of(slug), False
        opened = await self.video(item.id, "open", OPEN_SECONDS, url=url, shield=shield)
        log.info("%s opened %s on the Mac %s", actor or "someone", url, item.name)
        for observer in self.on_open:
            try:
                observer(url, person)
            except Exception:  # noqa: BLE001 - an observer never stops what was opened
                log.exception("an observer of what the Mac opens failed")
        return {"ok": True, "opened": opened}

    async def seek_to(
        self, mac_id: str, url: str, at: Any, actor: str = "", shield: bool = True, person: str | None = None
    ) -> dict[str, Any]:
        """The video at `url` from the moment `at`: moved there when it is the one on, else opened there."""
        if type(at) is not int or not 0 <= at <= MAX_AT:
            raise PcError("the moment is a whole number of seconds")
        mark = video_mark(url)
        if mark is None:
            raise PcError("only a video has moments to jump to")
        item, link = self.ready(mac_id)
        page = link.state.get("video") or {}
        if video_mark(page.get("url")) == mark and not mark.startswith("bz:"):
            now = await self.video(item.id, "media", action="state")
            if isinstance(now, dict) and isinstance(now.get("time"), int | float) and not now.get("live"):
                by = left = round(at - now["time"])
                while left:
                    step = max(-AGENT_JUMP, min(AGENT_JUMP, left))
                    await self.video(item.id, "seek", by=step)
                    left -= step
                return {"ok": True, "moved": by, "opened": None}
        return await self.watch(item.id, at_link(url, at), actor, shield=shield, person=person)

    def _shown(self, page: Any) -> None:
        for observer in self.on_page:
            try:
                observer(page if isinstance(page, dict) else None)
            except Exception:  # noqa: BLE001 - an observer never stops the Mac's socket
                log.exception("an observer of what the Mac shows failed")

    # --- the agent's socket ----------------------------------------------------------------------

    async def serve(self, request: web.Request) -> web.WebSocketResponse:
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        hashed = _hash(token)
        item = next((item for item in self.paired.values() if secrets.compare_digest(item.token, hashed)), None)
        if not token or item is None:
            raise web.HTTPUnauthorized(text="unknown Mac")
        ws = web.WebSocketResponse(heartbeat=15, max_msg_size=64 * 1024)
        await ws.prepare(request)
        link = Link(ws, f"{request.scheme}://{request.host}")
        if (old := self.links.get(item.id)) is not None:
            old.drop()
            await old.ws.close()
        self.links[item.id] = link
        log.info("the Mac %s connected from %s", item.name, normalize_address(request.remote))
        try:
            async for message in ws:
                if message.type != WSMsgType.TEXT:
                    break
                try:
                    data = json.loads(message.data)
                except ValueError:
                    continue
                if not isinstance(data, dict):
                    continue
                if data.get("type") == "reply":
                    link.answered(data)
                    continue
                if isinstance(data.get("state"), dict):
                    link.state = data["state"]
                    self.on_state(item.id, link.state)
                    self._shown(link.state.get("video"))
                if isinstance(data.get("moonlight"), dict):
                    self.moonlight[item.id] = _moonlights(data["moonlight"])
                if data.get("type") == "hello":
                    chrome = data.get("chrome")
                    self.chrome[item.id] = chrome[:20] if isinstance(chrome, str) else ""
                    await self._hello(item, link, data)
                self.on_change()
        finally:
            link.drop()
            if self.links.get(item.id) is link:
                del self.links[item.id]
                log.info("the Mac %s went away", item.name)
                self.on_change()
        return ws

    async def _hello(self, item: Mac, link: Link, data: dict[str, Any]) -> None:
        link.version = str(data.get("version") or "")
        wanted = agent_version(AGENT_DIR)
        if link.version and link.version != wanted:
            package = f"{link.base}/mac/{agent_package(AGENT_DIR, PACKAGE)[0]}"
            log.info("the Mac %s runs atalaya-mac %s: asking it to update to %s", item.name, link.version, wanted)
            await link.ws.send_json({"id": 0, "op": "update", "package": package})


def _moonlights(about: dict[str, Any]) -> dict[str, Any]:
    """What a Mac says of its Moonlight, and of Moonlight Enhanced when it is one that can be opened from here."""

    def one(said: dict[str, Any]) -> dict[str, Any]:
        version, hosts = said.get("version"), said.get("hosts")
        return {
            "version": version[:20] if isinstance(version, str) else None,
            "hosts": [host[:MAX_NAME] for host in hosts if isinstance(host, str)][:MAX_HOSTS]
            if isinstance(hosts, list)
            else [],
        }

    known, enhanced = one(about), about.get("enhanced")
    if not isinstance(enhanced, dict):
        return known
    problem, building = enhanced.get("problem"), enhanced.get("building")
    tag = problem.get("tag") if isinstance(problem, dict) else None
    return known | {
        "enhanced": one(enhanced)
        | {
            "building": building[:30] if isinstance(building, str) else None,
            "problem": tag[:30] if isinstance(tag, str) else None,  # the release that did not work there
        }
    }


# --- HTTP ----------------------------------------------------------------------------------------

MACS = web.AppKey("macs", Macs)


def setup(app: web.Application, macs: Macs) -> None:
    app[MACS] = macs
    app.router.add_get("/mac/install.sh", _install)
    app.router.add_get("/mac/{file}", _package)
    app.router.add_post("/api/mac/pair", _pair)
    app.router.add_get("/api/mac/agent", _agent)
    app.router.add_post("/api/mac/pairing", _pairing)
    app.router.add_delete("/api/mac/pairing", _pairing_cancel)
    app.router.add_post("/api/mac/{id}", _prefer)
    app.router.add_post("/api/mac/{id}/watch", _watch)
    app.router.add_post("/api/mac/{id}/seek_to", _seek_to)
    app.router.add_post("/api/mac/{id}/video", _video)
    app.router.add_delete("/api/mac/{id}", _forget)

    async def close(_app: web.Application) -> None:
        for link in list(macs.links.values()):
            await link.ws.close()

    app.on_shutdown.append(close)


async def _install(request: web.Request) -> web.Response:
    """The script that installs and pairs the agent, with this Atalaya's address and the code."""
    _inside(request)
    code = request.query.get("code", "")
    if not code.isdigit() or not request.app[MACS].code_valid(code):
        script = "echo 'Ese código ya no vale: pide otro en Atalaya.' >&2\nexit 1\n"
    else:
        server = f"{request.scheme}://{request.host}"
        script = (
            INSTALL_SCRIPT.read_text(encoding="utf-8")
            .replace("__SERVER__", server)
            .replace("__CODE__", code)
            .replace("__PACKAGE__", f"{server}/mac/{agent_package(AGENT_DIR, PACKAGE)[0]}")
        )
    return web.Response(text=script, content_type="text/plain", charset="utf-8", headers={"Cache-Control": "no-store"})


async def _package(request: web.Request) -> web.Response:
    _inside(request)
    name, body = agent_package(AGENT_DIR, PACKAGE)
    if request.match_info["file"] != name:
        raise web.HTTPNotFound(text=f"the agent here is {name}")
    return web.Response(body=body, content_type="application/gzip", headers={"Cache-Control": "no-store"})


async def _pair(request: web.Request) -> web.Response:
    """The agent swaps the one-time code for its key ({code, name} -> {token, id})."""
    _inside(request)
    try:
        body = json.loads(await request.text())
        item, token = request.app[MACS].pair(str(body.get("code") or ""), str(body.get("name") or ""))
    except (ValueError, AttributeError) as error:
        return _fail(str(error), 403 if isinstance(error, PcError) else 400)
    return web.json_response({"ok": True, "id": item.id, "token": token})


async def _agent(request: web.Request) -> web.StreamResponse:
    _inside(request)
    return await request.app[MACS].serve(request)


async def only_theirs(request: web.Request) -> str:
    """The person asking, when the Macs are theirs; anybody else gets nowhere."""
    macs = request.app[MACS]
    person = await _person(request, macs)
    if not macs.theirs(person):
        raise web.HTTPForbidden(text="not yours")
    return person


async def _pairing(request: web.Request) -> web.Response:
    """A one-time code for a new Mac, and the line to paste in its Terminal."""
    await _body(request)
    _inside(request)
    await only_theirs(request)
    answer = request.app[MACS].new_code()
    command = f"curl -fsSL '{request.scheme}://{request.host}/mac/install.sh?code={answer['code']}' | sh"
    return web.json_response({"ok": True, **answer, "command": command})


async def _pairing_cancel(request: web.Request) -> web.Response:
    _same_origin(request)
    await only_theirs(request)
    request.app[MACS].cancel_code()
    return web.json_response({"ok": True})


async def _prefer(request: web.Request) -> web.Response:
    """The Moonlight that opens first on a Mac ({client})."""
    body = await _body(request)
    await only_theirs(request)
    try:
        request.app[MACS].prefer(request.match_info["id"], body.get("client"))
    except PcError as error:
        return _fail(str(error), 400)
    return web.json_response({"ok": True})


async def _answer(job: Awaitable[Any]) -> web.Response:
    try:
        result = await job
    except PcError as error:
        return _fail(str(error), 400)
    return web.json_response(result if isinstance(result, dict) and "ok" in result else {"ok": True, "result": result})


async def _watch(request: web.Request) -> web.Response:
    """Put {url} on the Mac's screen; {shield: true} shows the video alone."""
    body = await _body(request)
    person = await only_theirs(request)
    url, shield = str(body.get("url") or ""), body.get("shield") is True
    actor = normalize_address(request.remote)
    return await _answer(request.app[MACS].watch(request.match_info["id"], url, actor, shield, person))


async def _seek_to(request: web.Request) -> web.Response:
    """{url, at, shield?}: that video from a moment (seconds)."""
    body = await _body(request)
    person = await only_theirs(request)
    url, shield = str(body.get("url") or ""), body.get("shield") is not False
    actor = normalize_address(request.remote)
    return await _answer(
        request.app[MACS].seek_to(request.match_info["id"], url, body.get("at"), actor, shield, person)
    )


async def _video(request: web.Request) -> web.Response:
    """The Mac's remote: {do: media, action} | {do: seek, by} | {do: speed, rate} | {do: shield, on} |
    {do: volume, level} | {do: close} | {do: signin}."""
    body = await _body(request)
    await only_theirs(request)
    do, args = body.get("do"), {}
    if do == "media" and body.get("action") in MEDIA:
        args = {"action": body["action"]}
    elif do == "seek" and type(body.get("by")) is int and abs(body["by"]) <= AGENT_JUMP:
        args = {"by": body["by"]}
    elif do == "speed" and not isinstance(body.get("rate"), bool) and body.get("rate") in RATES:
        args = {"rate": body["rate"]}
    elif do == "shield" and isinstance(body.get("on"), bool):
        args = {"on": body["on"]}
    elif do == "volume" and type(body.get("level")) is int and 0 <= body["level"] <= 100:
        args = {"level": body["level"]}
    elif do not in ("close", "signin"):
        return _fail("unknown order", 400)
    return await _answer(request.app[MACS].video(request.match_info["id"], do, **args))


async def _forget(request: web.Request) -> web.Response:
    _same_origin(request)
    await only_theirs(request)
    request.app[MACS].forget(request.match_info["id"])
    return web.json_response({"ok": True})
