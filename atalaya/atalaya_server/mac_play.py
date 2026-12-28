"""A Steam game of the PC played on a Mac: one tap, from any device, and everything back afterwards.

The PC is woken if it sleeps (never the TV) while the Mac says how far home is, which chooses the picture. The
PC's agent then clears its screen, prepares its monitor and starts the game (its mac_play.py), and the Mac's
opens Moonlight on it. From there on the PC looks after the session by itself: it knows from Vibepollo who is
connected, waits two minutes for somebody who left, closes the game and puts everything back. Atalaya follows
what it says: it closes the Mac's Moonlight when the game is over, and puts to sleep again a PC it had woken
for this. What was being played is kept, so that a restart of Atalaya in the middle changes nothing.

Something else may have the PC's picture: a Moonlight on another device, one opened by hand, another game on the
Mac. Nobody is put out without asking: the refusal says `force`, the page offers it, and asked again with it the Mac
makes room (its agent's `free`) and this game takes its place. A game that already runs is not started again.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aiohttp import web

from .hub import HubError, log
from .macs import AGENT_DIR, Mac, Macs
from .pc import (
    MAC_VERSION,
    Link,
    PcError,
    Pcs,
    _appid,
    _hash,
    _NoSocket,
    _person,
    _run,
    agent_version,
    at_least,
    in_use,
    mac_session,
    video_mark,
)

# The picture for each network. The PC's monitor and the Mac agent know only these sizes and rates.
PICTURES: dict[str, dict[str, int]] = {
    "home": {"width": 2560, "height": 1440, "hz": 120, "kbps": 70_000},
    "away": {"width": 2560, "height": 1440, "hz": 60, "kbps": 30_000},
    "light": {"width": 1920, "height": 1080, "hz": 60, "kbps": 20_000},
}
HOME_MS, AWAY_MS = 12.0, 60.0  # a connection to Atalaya: at home up to the first, a poor network past the second
SCREEN = {"width": 2560, "height": 1440}  # the PC's monitor, whatever is sent of it
# What Lossless Scaling does with each game: the house's choice, or «auto». Never on by itself: a game that
# reaches the picture's rate on its own would only get lag, and nothing says beforehand which one does.
FRAMES = frozenset({"auto", "native", "smooth", "retro"})
PC_SECONDS = 90.0  # closing another game, the displays, Steam starting
MAC_SECONDS = 45.0
SLEEP_AFTER_SECONDS = 120.0  # a PC woken for a game: Steam has this long to save it to the cloud
FORCE_VERSION = (0, 17)  # the PC's agent that takes the place of who is connected, and the Mac's that makes room
FREE_VERSION = (0, 4)
LET_GO_SECONDS = 20.0  # after a game: Vibepollo takes some 10 s to see that its Moonlight is gone
MISSING_SECONDS = 15.0  # a PC that no longer speaks of the session, nor of how it ended (its agent started again)


def network(ms: float | None) -> str:
    """Which of the PICTURES suits a Mac this far from home."""
    if ms is None or ms > AWAY_MS:
        return "light"
    return "home" if ms <= HOME_MS else "away"


class MacPlay:
    def __init__(self, pcs: Pcs, macs: Macs, path: Path | None) -> None:
        self.pcs = pcs
        self.macs = macs
        self.path = path
        self.frames: dict[str, str] = {}  # appid -> one of FRAMES, when not auto
        self.session: dict[str, Any] | None = None  # {id, pc, mac, appid, picture, woke}
        self.starting: dict[str, Any] | None = None  # {pc, appid, name, step}: what the page shows meanwhile
        self._lock = asyncio.Lock()
        self._jobs: set[asyncio.Task[Any]] = set()
        self._missing: set[str] = set()
        self._closing: set[str] = set()  # sessions whose Moonlight is being closed late
        self._ended = float("-inf")  # when the last game was over
        self._load()
        pcs.macs = self.describe
        macs.hub = pcs.hub
        pcs.on_link.append(self.seen)
        macs.on_change = lambda: pcs.changed(save=False)
        macs.on_state = self.mac_said

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            raw = json.loads(self.path.read_text())
            self.frames = {str(k): v for k, v in (raw.get("frames") or {}).items() if v in FRAMES}
            session = raw.get("session")
            if isinstance(session, dict) and {"id", "pc", "mac", "appid", "picture", "woke"} <= set(session):
                self.session = session
        except FileNotFoundError:
            pass
        except (OSError, ValueError, AttributeError) as error:
            log.warning("could not read %s: %s", self.path, error)

    def _changed(self, save: bool = True) -> None:
        if save and self.path is not None:
            try:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps({"frames": self.frames, "session": self.session}, indent=1))
            except OSError as error:
                log.warning("could not keep the Mac's game: %s", error)
        self.pcs.changed(save=False)

    def describe(self) -> dict[str, Any]:
        """What the page sees, besides what each PC says of its own session (its state's «mac»)."""
        session = self.session
        shown = {key: session[key] for key in ("id", "pc", "mac", "appid", "picture")} if session else None
        if shown and (link := self.macs.links.get(session["mac"])) and link.state.get("session") == session["id"]:
            # The Moonlight wanted showed no picture, and this other one was opened in its place.
            shown["instead"] = link.state.get("client") if link.state.get("instead") is True else None
        return {**self.macs.describe(), "session": shown, "starting": self.starting, "frames": self.frames}

    def _later(self, job: Any) -> None:
        task = asyncio.ensure_future(job)
        self._jobs.add(task)
        task.add_done_callback(self._jobs.discard)

    # --- what is asked ---------------------------------------------------------------------------

    async def play(
        self,
        pc_id: str,
        appid: Any,
        actor: str = "",
        mac_id: str | None = None,
        replace: bool = False,
        force: bool = False,
    ) -> dict[str, Any]:
        """The game on the Mac. The one already being played there is just opened again. `replace` closes another game
        on the PC; `force`, the one on the Mac and whatever Moonlight is connected."""
        item = self.pcs.get(pc_id)
        game = next((game for game in item.games if game["appid"] == appid), None) if _appid(appid) else None
        if game is None:
            raise PcError("no such game on this PC")
        if game.get("installed") is False:
            raise PcError("Espera a que Steam termine de instalar el juego en el PC")
        if self._lock.locked():
            raise PcError("Ya se está abriendo un juego en el Mac")
        async with self._lock:
            mac, mac_link = self.macs.ready(mac_id)
            if force and (self._waiting(pc_id) or {}).get("appid") == appid:
                return await self._take_back(pc_id, mac, mac_link, force)
            if self._alive(pc_id) and self.session["appid"] == appid:
                return await self._open(mac_link, item.name)
            link, before, mine = self.pcs.links.get(pc_id), self.session, False
            woke = link is None or item.slept is not None
            if link is not None and not woke:
                self._refuse_busy(link, appid, replace, force)
            step = self._step(pc_id, game, "waking" if woke else "preparing")
            try:
                probe, link = await asyncio.gather(
                    self._distance(mac_link),
                    self.pcs._connected(pc_id, quiet=True),  # noqa: SLF001 - quiet: the TV stays as it is
                )
                if not at_least(link.version, MAC_VERSION):
                    raise PcError("El PC está terminando de actualizarse: prueba en un momento")
                step("preparing")
                if not force:
                    link = await self._let_go(pc_id, link)
                self._refuse_busy(link, appid, replace, force)
                if force:
                    if before and before["pc"] == pc_id and mac_session(link.state):
                        woke = woke or before["woke"]
                    link = await self._clear(pc_id, link, mac_link)
                picture, mine = network(probe), True
                self.session = {
                    **{"id": secrets.token_hex(4), "pc": pc_id, "mac": mac.id, "appid": appid},
                    **{"picture": picture, "woke": woke},
                }
                self._changed()  # kept before the PC changes: a restart here still follows it
                started = await self._start_pc(link, replace, force)
                step("opening")
                try:
                    await self._open(mac_link, item.name)
                except PcError:
                    with contextlib.suppress(PcError):
                        await link.ask("mac", seconds=PC_SECONDS, action="close")
                    raise
            except BaseException:
                if mine:
                    self.session = None
                elif before is not None:  # it may have been closed to make room
                    self._later(self._check_missing(before))
                raise
            finally:
                self.starting = None
                self._changed()
        game["last_played"] = int(time.time())
        self.seen(pc_id, link.state)  # it may have ended while Moonlight opened
        log.info("%s started %s on the Mac %s (%s, %s ms)", actor or "someone", game["name"], mac.name, picture, probe)
        self.pcs.changed()
        return {"ok": True, "picture": picture, "running": started.get("running") is True}

    def _step(self, pc_id: str, game: dict[str, Any], first: str) -> Callable[[str], None]:
        def say(step: str) -> None:
            self.starting = {"pc": pc_id, "appid": game["appid"], "name": game["name"], "step": step}
            self._changed(save=False)

        say(first)
        return say

    def _leaving(self) -> bool:
        return time.monotonic() - self._ended < LET_GO_SECONDS

    async def _let_go(self, pc_id: str, link: Link) -> Link:
        """Wait for the Moonlight of the game that was just closed to leave the PC, instead of refusing."""
        while (link.state.get("mac") or {}).get("clients") and self._leaving():
            await asyncio.sleep(0.25)
            link = self.pcs.links.get(pc_id, link)
        return link

    def _refuse_busy(self, link: Link, appid: int, replace: bool, force: bool = False) -> None:
        """What the page asks about first, said before anything is woken or closed."""
        state = link.state
        session = mac_session(state)
        if session and not force:
            name = session.get("name") or "Otro juego"
            raise PcError(f"{name} sigue abierto en el Mac. Forzar lo cierra sin guardar.", force=True)
        steam = state.get("steam") if isinstance(state.get("steam"), dict) else {}
        there = steam.get("game")
        if there and there not in (appid, (session or {}).get("appid")) and not replace:
            raise PcError(f"El PC está con {steam.get('name') or 'otro juego'}. Forzar lo cierra sin guardar.", True)
        if "mac" in state and state["mac"] is None:
            raise PcError("El PC no tiene Vibepollo, que es lo que envía el juego al Mac")
        if (state.get("mac") or {}).get("clients") and not self._leaving() and not force:
            raise PcError("Ya hay otro Moonlight conectado al PC. Forzar lo desconecta y abre el tuyo.", force=True)

    async def _clear(self, pc_id: str, link: Link, mac_link: Link) -> Link:
        """Everything out of the way of a new game: the one on the Mac closed, and nobody connected."""
        if not at_least(link.version, FORCE_VERSION):
            raise PcError("El PC está terminando de actualizarse: prueba en un momento")
        if mac_session(link.state):
            await link.ask("mac", seconds=PC_SECONDS, action="close")
        await self._free(pc_id, mac_link)
        return self.pcs.links.get(pc_id, link)

    async def _free(self, pc_id: str, mac_link: Link) -> None:
        """Whoever is connected to the PC, from this Mac or from any other device, put out of it."""
        if not at_least(mac_link.version, FREE_VERSION):
            raise PcError("El Mac está terminando de actualizarse: prueba en un momento")
        said = await mac_link.ask("free", seconds=MAC_SECONDS, host=self.pcs.get(pc_id).name)
        if isinstance(said, dict) and said.get("free") is True:
            return
        end = time.monotonic() + LET_GO_SECONDS  # it could not ask the PC, but it closed its own
        while (link := self.pcs.links.get(pc_id)) and (link.state.get("mac") or {}).get("clients"):
            if time.monotonic() > end:
                raise PcError("No he podido desconectar al otro Moonlight: ciérralo en su aparato", force=True)
            await asyncio.sleep(0.25)

    async def _take_back(self, pc_id: str, mac: Mac, mac_link: Link, force: bool) -> dict[str, Any]:
        """The game that already runs for a Mac, on this one, also when it is not the one kept here. `force` puts out
        first whoever has its picture."""
        now, kept = self._waiting(pc_id), self.session
        if now is None:
            raise PcError("Ya no hay ningún juego esperando")
        if kept is None or kept["id"] != now["id"]:
            kept = {"id": now["id"], "pc": pc_id, "mac": None, "appid": now["appid"], "picture": None, "woke": False}
        if kept["mac"] != mac.id:
            kept = {**kept, "mac": mac.id, "picture": network(await self._distance(mac_link))}
        self.session = kept
        self._changed()
        if force:
            await self._free(pc_id, mac_link)
        return await self._open(mac_link, self.pcs.get(pc_id).name)

    @staticmethod
    async def _distance(mac_link: Link) -> float | None:
        with contextlib.suppress(PcError):
            said = await mac_link.ask("probe", seconds=12)
            ms = said.get("ms") if isinstance(said, dict) else None
            return float(ms) if isinstance(ms, int | float) and not isinstance(ms, bool) else None
        return None

    async def _start_pc(self, link: Link, replace: bool, force: bool) -> dict[str, Any]:
        session = self.session
        done = await link.ask(
            "mac",
            seconds=PC_SECONDS,
            action="start",
            session=session["id"],
            appid=session["appid"],
            **self._motion(session),
            replace=replace,
            force=force,
            **SCREEN,
        )
        return done if isinstance(done, dict) else {}

    def _motion(self, session: dict[str, Any]) -> dict[str, Any]:
        """How the game's frames are made, and the rate of the PC's monitor for it."""
        frames = self.frames.get(str(session["appid"]), "auto")
        if frames == "auto":
            frames = "native"
        # The monitor always runs at 120: at 60 a finished frame could wait a whole one more to be captured.
        # Not with generated frames, made up to the monitor's rate: those past the stream's would be thrown away.
        return {"frames": frames, "hz": 120 if frames == "native" else PICTURES[session["picture"]]["hz"]}

    async def _move(self, pc_id: str) -> None:
        """The game being played, with its frames made as chosen now."""
        session = self.session
        await self.pcs.link(pc_id).ask(
            "mac", seconds=PC_SECONDS, action="frames", session=session["id"], **self._motion(session)
        )

    async def _open(self, mac_link: Link, host: str) -> dict[str, Any]:
        session = self.session
        mac = self.macs.paired.get(session["mac"])
        await mac_link.ask(
            "open",
            seconds=MAC_SECONDS,
            session=session["id"],
            host=host,
            client=mac.client if mac else None,
            **PICTURES[session["picture"]],
        )
        return {"ok": True, "picture": session["picture"], "running": True}

    def _alive(self, pc_id: str) -> bool:
        """Whether the PC still has the session kept here, and it is not being closed."""
        link = self.pcs.links.get(pc_id)
        now = mac_session(link.state) if link else None
        kept = self.session
        if now is None or kept is None or kept["pc"] != pc_id:
            return False
        return now.get("id") == kept["id"] and now.get("phase") != "ending"

    def _waiting(self, pc_id: str) -> dict[str, Any] | None:
        """The game the PC has for a Mac, whether it is the one kept here or not."""
        link = self.pcs.links.get(pc_id)
        now = mac_session(link.state) if link else None
        return now if now and now.get("phase") != "ending" else None

    async def resume(self, pc_id: str, light: bool = False, force: bool = False) -> dict[str, Any]:
        """Back to the game that waits, on the Mac it was on; `light` opens it again with a smaller picture and
        `force` from nothing, whatever has its place."""
        async with self._lock:
            alive = self._alive(pc_id)
            mac, mac_link = self.macs.ready(self.session["mac"] if alive else None)
            if force or not alive:
                return await self._take_back(pc_id, mac, mac_link, force)
            if light and self.session["picture"] != "light":
                self.session["picture"] = "light"
                self._changed()
                await mac_link.ask("close", seconds=MAC_SECONDS)
                if self._motion(self.session)["frames"] != "native":  # made up to a rate that has just changed
                    await self._move(pc_id)
            return await self._open(mac_link, self.pcs.get(pc_id).name)

    async def close(self, pc_id: str) -> dict[str, Any]:
        """The game closed and everything back. The PC does it; its Moonlight goes when it says it is over."""
        self.pcs.get(pc_id)
        done = await self.pcs.link(pc_id).ask("mac", seconds=PC_SECONDS, action="close")
        return {"ok": True, "result": done}

    async def choose_frames(self, pc_id: str, appid: Any, frames: Any) -> dict[str, Any]:
        """Remembered for the game, and done at once if it is the one being played."""
        if not _appid(appid) or not isinstance(frames, str) or frames not in FRAMES:
            raise PcError(f"frames is one of {sorted(FRAMES)}")
        if frames == "auto":
            self.frames.pop(str(appid), None)
        else:
            self.frames[str(appid)] = frames
        self._changed()
        if self._alive(pc_id) and self.session["appid"] == appid and not self._lock.locked():
            await self._move(pc_id)
        return {"ok": True, "frames": self.frames}

    # --- what the PC says ------------------------------------------------------------------------

    def seen(self, pc_id: str, state: dict[str, Any]) -> None:
        """The PC's state: once its session is over, the Mac's Moonlight and the PC's sleep are seen to."""
        session = self.session
        if session is None or session["pc"] != pc_id or self._lock.locked() or "mac" not in state:
            return
        now = mac_session(state)
        if now is not None and now.get("id") == session["id"]:
            return
        last = (state["mac"] or {}).get("last") or {}
        if last.get("id") == session["id"]:
            self._end(session)
        elif session["id"] not in self._missing:  # a state from just before it started may arrive late
            self._missing.add(session["id"])
            self._later(self._check_missing(session))

    async def _check_missing(self, session: dict[str, Any]) -> None:
        await asyncio.sleep(MISSING_SECONDS)
        self._missing.discard(session["id"])
        link = self.pcs.links.get(session["pc"])
        if link is not None and self.session is session and not self._lock.locked():
            now = mac_session(link.state)
            if now is None or now.get("id") != session["id"]:
                self._end(session)

    def _end(self, session: dict[str, Any]) -> None:
        self.session = None
        self._ended = time.monotonic()
        self._changed()
        self._later(self._over(session))

    def mac_said(self, mac_id: str, state: dict[str, Any]) -> None:
        """A Mac with the Moonlight of a game that is over (it had no network when it was told) closes it now."""
        left = state.get("session")
        if not isinstance(left, str) or left in self._closing or self._lock.locked():
            return
        known = [mac_session(link.state) for link in self.pcs.links.values()]
        if (self.session and self.session["id"] == left) or any(now and now.get("id") == left for now in known):
            return
        self._closing.add(left)
        self._later(self._close_left(mac_id, left))

    async def _close_left(self, mac_id: str, session_id: str) -> None:
        log.info("closing the Moonlight left open on the Mac")
        try:
            if (link := self.macs.links.get(mac_id)) is not None:
                with contextlib.suppress(PcError):
                    await link.ask("close", seconds=MAC_SECONDS)
        finally:
            self._closing.discard(session_id)

    async def _over(self, session: dict[str, Any]) -> None:
        log.info("the game on the Mac is over")
        if (mac_link := self.macs.links.get(session["mac"])) is not None:
            with contextlib.suppress(PcError):
                await mac_link.ask("close", seconds=MAC_SECONDS)
        if session["woke"]:
            await asyncio.sleep(SLEEP_AFTER_SECONDS)
            link = self.pcs.links.get(session["pc"])
            if link is None or self.session is not None or in_use(link.state) or self._touched(link):
                return
            with contextlib.suppress(PcError, HubError):
                await self.pcs.sleep(session["pc"], actor="Atalaya (woken for a game on the Mac)")

    @staticmethod
    def _touched(link: Link) -> bool:
        """Whether somebody asked the PC anything since the game ended, or used its keyboard in the last minute
        (its agent counts whole minutes; the game's own last keys are older than that by now)."""
        idle = link.state.get("idle")
        return time.monotonic() - link.used < SLEEP_AFTER_SECONDS - 5 or idle == 0


# --- HTTP ----------------------------------------------------------------------------------------

MAC_PLAY = web.AppKey("mac_play", MacPlay)


def setup(app: web.Application, play: MacPlay) -> None:
    app[MAC_PLAY] = play
    app.router.add_post("/api/pc/{id}/mac", _mac)


async def _mac(request: web.Request) -> web.Response:
    """{action: play, appid, replace?, force?} | {action: resume, force?} |
    {action: lighter|close} | {action: frames, appid, frames}."""
    play, pc_id = request.app[MAC_PLAY], request.match_info["id"]

    async def job(pcs: Pcs, body: dict[str, Any]) -> Any:
        if not play.macs.theirs(await _person(request, pcs)):
            raise web.HTTPForbidden(text="not yours")
        action = body.get("action")
        if action == "play":
            mac = body.get("mac")
            return await play.play(
                pc_id,
                body.get("appid"),
                request.remote or "",
                mac_id=mac if isinstance(mac, str) else None,
                replace=body.get("replace") is True,
                force=body.get("force") is True,
            )
        if action in ("resume", "lighter"):
            return await play.resume(pc_id, light=action == "lighter", force=body.get("force") is True)
        if action == "close":
            return await play.close(pc_id)
        if action == "frames":
            return await play.choose_frames(pc_id, body.get("appid"), body.get("frames"))
        raise PcError("unknown action")

    return await _run(request, job)


def create(pcs: Pcs, folder: Path | None) -> MacPlay:
    return MacPlay(pcs, Macs(folder / "macs.json" if folder else None), folder / "mac-play.json" if folder else None)


class DemoMac(Link):
    """The demo house's MacBook: at home, and Moonlight and Chrome open at once."""

    def __init__(self) -> None:
        super().__init__(_NoSocket())  # type: ignore[arg-type]
        self.version = agent_version(AGENT_DIR)
        self.state = {"phase": "off", "session": None, "error": None, "video": None}
        self.said: Callable[[], None] = lambda: None

    def _video(self, args: dict[str, Any]) -> Any:
        """What the agent's video.py would answer, of a video that is not there."""
        page, do = self.state.get("video"), args.get("do")
        if do == "open":
            url = str(args.get("url"))
            live = video_mark(url) is None and "youtu" not in url
            video = {"paused": False, "muted": False, "live": live, "rate": 1, "ended": False, "time": 0, "volume": 100}
            page = {
                "title": url.rstrip("/").rsplit("/", 1)[-1],
                "url": url,
                "shield": args.get("shield") is True,
                "video": video,
                "sound": 45,
            }
        elif do == "close" or page is None:
            page = None
        elif do == "volume":
            page = {**page, "sound": args["level"]}
        elif do == "shield":
            page = {**page, "shield": args["on"]}
        else:
            video = dict(page["video"])
            if do == "seek":
                video["time"] = max(0, video["time"] + args["by"])
            elif do == "speed":
                video["rate"] = args["rate"]
            elif args.get("action") == "play_pause":
                video["paused"] = not video["paused"]
            elif args.get("action") == "mute":
                video["muted"] = not video["muted"]
            page = {**page, "video": video}
        self.state = {**self.state, "video": page}
        self.said()
        return dict(page["video"]) if page else {"closed": True}

    async def ask(self, op: str, seconds: float = 0, *, on_progress: Any = None, **args: Any) -> Any:
        if op == "probe":
            await asyncio.sleep(0.6)
            return {"ms": 4.0}
        if op == "video":
            await asyncio.sleep(0.6 if args.get("do") == "open" else 0.1)
            return self._video(args)
        if op == "open":
            await asyncio.sleep(0.6)
            self.state = {
                "video": self.state.get("video"),
                **{"phase": "open", "session": args.get("session"), "error": None},
                **{"client": args.get("client") or "enhanced", "instead": False},
            }
        elif op in ("close", "free"):
            self.state = {**self.state, "phase": "off", "session": None, "error": None}
        return {"ok": True, "free": True}


def demo(pcs: Pcs) -> MacPlay:
    play = create(pcs, None)
    item = Mac("demo-mac", "MacBook Pro", _hash(secrets.token_urlsafe(8)), time.time())
    play.macs.person = "person.ana"  # who visits the demo house
    link = DemoMac()
    link.said = lambda: pcs.changed(save=False)
    play.macs.paired[item.id], play.macs.links[item.id] = item, link
    play.macs.chrome[item.id] = "143.0"
    play.macs.moonlight[item.id] = {
        **{"version": "6.2.0", "hosts": ["PC del salón"]},
        "enhanced": {"version": "2026.1214.74432", "hosts": ["PC del salón"], "building": None, "problem": None},
    }
    original = pcs.changed

    def changed(save: bool = True) -> None:
        original(save)
        for pc_id, link in list(pcs.links.items()):  # the demo PC has no socket to say its state on
            play.seen(pc_id, link.state)

    pcs.changed = changed  # type: ignore[method-assign]
    return play
