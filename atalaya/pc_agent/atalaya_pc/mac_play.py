"""A Steam game of this PC played on a Mac, through Vibepollo (Sunshine) and Moonlight.

Atalaya asks for the game; from then on this program looks after the session by itself, so that losing
Atalaya, the Mac or the network never leaves the PC half changed, nor closes a game being played:

- before anything changes, the displays are written to a file (the windows are too, by desktop.py);
- the monitor becomes the only display, at the size and rate the stream wants, and the game starts;
- Vibepollo's own log says when somebody connects and leaves (HostLog). Left alone, the game
  waits AWAY_SECONDS for somebody to come back, and is then closed as a person would;
- however it ends (the game closed, nobody came back, asked from Atalaya, or found half done after a
  restart) the same steps undo it: the game, the displays, the windows. Doing them twice does no harm.

Vibepollo itself is only read: its configuration belongs to administrators, and this program is not one.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import subprocess
import sys
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from . import displays, lossless, power

log = logging.getLogger("atalaya-pc")

LOOK_SECONDS = 1.0
AWAY_SECONDS = 120.0  # Moonlight closed or cut off: the game waits this long for it to come back
JOIN_SECONDS = 180.0  # the first time, Moonlight has to open and connect
GONE_SECONDS = 6.0  # a launcher hands over to its game: Steam says «nothing running» for a moment
RESTORE_TRIES = 3
RESTORE_WAIT = 2.0
FRAME_TRIES = 2  # Lossless Scaling that cannot capture a game is left alone after this many
FRAMES = frozenset({"native", *lossless.GAME_MODES})  # what Lossless Scaling does with the game
SIZES = {(1280, 720), (1920, 1080), (1920, 1200), (2560, 1440), (2560, 1600), (3840, 2160)}
RATES = frozenset({60, 120})
_ID = re.compile(r"[0-9a-f]{8,32}")
_CONNECTED, _LEFT = "CLIENT CONNECTED", "CLIENT DISCONNECTED"
_SESSION = re.compile(r"session_history: (begin|end)_session uuid=([0-9A-Fa-f-]+)")
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


class Taken(ValueError):
    """The PC is with something else; asked again with `force`, that is closed (Atalaya offers it)."""

    force = True


class HostLog:
    """How many Moonlights are connected to Vibepollo, from the log it writes (one file per start).

    Each session is followed by its name, from its beginning to its end. Counting CLIENT CONNECTED and DISCONNECTED
    is only for a Vibepollo that does not name them: it writes no DISCONNECTED for a session it closes itself (left
    with Moonlight's «Quit»), and that one would be counted as connected for ever.
    """

    def __init__(self, folder: Path | None) -> None:
        self.folder = folder
        self._path: Path | None = None
        self._at = 0
        self._rest = b""
        self._clients = 0
        self._sessions: set[str] | None = None  # None: this log has not named any

    def clients(self) -> int | None:
        """Connected now; None when there is no Vibepollo here to ask."""
        if self.folder is None:
            return None
        try:
            newest = max(self.folder.glob("sunshine-*.log"), key=lambda path: path.name, default=None)
            if newest is None:
                return None
            if newest != self._path or newest.stat().st_size < self._at:  # it started again: nobody is connected
                self._path, self._at, self._rest, self._clients, self._sessions = newest, 0, b"", 0, None
            with newest.open("rb") as handle:
                handle.seek(self._at)
                data = handle.read()
        except OSError as error:
            log.debug("could not read Vibepollo's log: %s", error)
            return self._count() if self._path else None
        self._at += len(data)
        *lines, self._rest = (self._rest + data).split(b"\n")
        for raw in lines:
            line = raw.decode("utf-8", "replace").rstrip()
            if found := _SESSION.search(line):
                self._sessions = self._sessions or set()
                (self._sessions.add if found[1] == "begin" else self._sessions.discard)(found[2])
            elif line.endswith(_CONNECTED):
                self._clients += 1
            elif line.endswith(_LEFT):
                self._clients = max(0, self._clients - 1)
        return self._count()

    def _count(self) -> int:
        return self._clients if self._sessions is None else len(self._sessions)

    def forget(self) -> None:
        """Nobody is connected, whatever was read: Vibepollo has just been told to put everybody out."""
        self._clients = 0
        if self._sessions is not None:
            self._sessions = set()


def host_logs() -> Path | None:
    root = os.environ.get("PROGRAMFILES")
    folder = Path(root) / "Sunshine" / "config" / "logs" if root else None
    return folder if folder and folder.is_dir() else None


class Screen(Protocol):
    """The PC's displays; a fake one in the tests."""

    def prepare(self, width: int, height: int, hz: int) -> bool: ...  # False: this PC's displays are left alone
    def restore(self) -> None: ...

    @property
    def flattened(self) -> bool: ...  # the TV was taken out of HDR and is still to go back

    def flat(self) -> bool: ...  # the TV out of HDR; False when it was not in it
    def vivid(self) -> None: ...  # and back


# The monitor alone, so whatever starts opens on it and Vibepollo captures it. The layout before is
# written once: a second preparation (after a restart) must not take the changed one for the original. Nothing
# changes until that copy is known to be good for going back.
_PREPARE = r"""
$ErrorActionPreference = 'Stop'
Import-Module $env:ATALAYA_DISPLAYCONFIG
$model = "*DISPLAY#$($env:ATALAYA_MONITOR)#*"
function Find-Panel { @(Get-DisplayInfo | Where-Object { $_.DevicePath -like $model })[0] }
if (!(Test-Path $env:ATALAYA_BEFORE)) {
    Get-DisplayConfig | Export-Clixml "$env:ATALAYA_BEFORE.new"
    $kept = Import-Clixml "$env:ATALAYA_BEFORE.new"
    if ($kept -isnot [MartinGC94.DisplayConfig.API.DisplayConfig]) { throw 'its copy could not be put back' }
    Move-Item "$env:ATALAYA_BEFORE.new" $env:ATALAYA_BEFORE
}
$panel = Find-Panel
if (!$panel) { Write-Output 'missing'; exit 3 }
if (!$panel.Active) { Enable-Display -DisplayId $panel.DisplayId; $panel = Find-Panel }
if (!$panel.Primary) { Set-DisplayPrimary -DisplayId $panel.DisplayId }
$others = @(Get-DisplayInfo | Where-Object { $_.Active -and $_.DevicePath -ne $panel.DevicePath })
if ($others.Count) { Disable-Display -DisplayId $others.DisplayId }
$how = @{ DisplayId = (Find-Panel).DisplayId; DontSave = $true; AllowChanges = $true }
Set-DisplayResolution @how -Width $env:ATALAYA_WIDTH -Height $env:ATALAYA_HEIGHT
Set-DisplayRefreshRate @how -RefreshRate $env:ATALAYA_HZ
Write-Output (Find-Panel).Mode
"""
_RESTORE = r"""
$ErrorActionPreference = 'Stop'
Import-Module $env:ATALAYA_DISPLAYCONFIG
Import-Clixml $env:ATALAYA_BEFORE | Use-DisplayConfig -UpdateAdapterIds -AllowChanges
"""


# The TV out of HDR for a stream (stream.py). That it was in it is written first, with how bright it had SDR.
_FLAT = r"""
$ErrorActionPreference = 'Stop'
Import-Module $env:ATALAYA_DISPLAYCONFIG
$tv = @(Get-DisplayInfo | Where-Object { $_.Active -and $_.DevicePath -like "*DISPLAY#$($env:ATALAYA_MONITOR)#*" })[0]
if (!$tv) { Write-Output 'missing'; exit 0 }
$now = Get-DisplayHDR -DisplayId $tv.DisplayId
if (!$now.HDREnabled) { Write-Output 'already'; exit 0 }
Set-Content -Path $env:ATALAYA_HDR -Value $now.SdrWhiteLevel
Set-DisplayHDR -DisplayId $tv.DisplayId -EnableHDR:$false
Write-Output 'done'
"""
_VIVID = r"""
$ErrorActionPreference = 'Stop'
Import-Module $env:ATALAYA_DISPLAYCONFIG
$tv = @(Get-DisplayInfo | Where-Object { $_.Active -and $_.DevicePath -like "*DISPLAY#$($env:ATALAYA_MONITOR)#*" })[0]
if (!$tv) { throw 'the TV is not there' }
$white = [uint32](Get-Content $env:ATALAYA_HDR -First 1)
Set-DisplayHDR -DisplayId $tv.DisplayId -EnableHDR
if ((Get-DisplayHDR -DisplayId $tv.DisplayId).SdrWhiteLevel -ne $white) {
    Set-DisplayHDR -DisplayId $tv.DisplayId -EnableHDR -SdrWhiteLevel $white
}
"""


class WinScreen:
    """The displays through the DisplayConfig module that displays.py uses, when this PC has it set up."""

    def __init__(self, folder: Path) -> None:
        # The manifest, not the DLL alone: with it come the types that let a saved layout be read back.
        self.module = folder / "displays" / "DisplayConfig" / "DisplayConfig.psd1"
        self.before = folder / "mac-displays.xml"
        self.layout = folder / "displays" / "layout.json"
        self.hdr = folder / "tv-hdr.txt"  # there while the TV is out of HDR for a stream

    def _run(self, script: str, **values: Any) -> str:
        shell = Path(os.environ["SYSTEMROOT"]) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
        env = {f"ATALAYA_{key.upper()}": str(value) for key, value in values.items()}
        env |= {
            "ATALAYA_DISPLAYCONFIG": str(self.module),
            "ATALAYA_BEFORE": str(self.before),
            "ATALAYA_HDR": str(self.hdr),
        }
        done = subprocess.run(  # noqa: S603 - fixed script, checked values passed as data
            # Bypass, for this process alone: Windows' usual policy does not load the module's types.
            [str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
            env={**os.environ, **env},
            capture_output=True,
            text=True,
            creationflags=_NO_WINDOW,
            timeout=30,
            check=False,
        )
        if done.returncode:
            said = (done.stderr or done.stdout or "").strip().splitlines()
            raise OSError(f"the displays could not be changed: {said[0] if said else done.returncode}")
        return done.stdout.strip()

    def prepare(self, width: int, height: int, hz: int) -> bool:
        models = displays.profile(self.layout)
        if not models or not self.module.is_file():
            log.info("this PC's displays are not set up here: left as they are")
            return False
        mode = self._run(_PREPARE, monitor=models[1], width=width, height=height, hz=hz)
        log.info("the monitor is ready for the Mac: %s", mode)
        return True

    def restore(self) -> None:
        if not self.before.exists():
            return
        self._run(_RESTORE)
        self.before.unlink(missing_ok=True)
        log.info("the displays are as they were")

    @property
    def flattened(self) -> bool:
        return self.hdr.exists()

    def flat(self) -> bool:
        models = displays.profile(self.layout)
        if not models or not self.module.is_file():
            return False
        return self._run(_FLAT, monitor=models[0]) == "done"

    def vivid(self) -> None:
        models = displays.profile(self.layout)
        if models and self.module.is_file():
            self._run(_VIVID, monitor=models[0])
        self.hdr.unlink(missing_ok=True)


@dataclass
class Session:
    id: str
    appid: int
    name: str
    width: int
    height: int
    hz: int
    frames: str = "native"
    phase: str = "starting"  # then playing, away (nobody connected) and ending
    started: float = 0.0  # wall clock, all of them: they outlive this program
    joined: bool = False  # Moonlight connected at least once
    seen: bool = False  # the game was seen running
    away: float | None = None  # since when nobody is connected
    reason: str | None = None  # why it ends: closed, left, asked, failed, never


def load(path: Path) -> Session | None:
    try:
        return Session(**json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, TypeError) as error:
        log.warning("could not read %s: %s", path, error)
        return None


class MacPlay:
    """The one session there may be, from its start until everything is back as it was."""

    def __init__(
        self,
        agent: Any,
        folder: Path,
        host: HostLog,
        screen: Screen,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.agent = agent
        self.path = folder / "mac-play.json"
        self.host = host
        self.screen = screen
        self.clock = clock
        self.session = load(self.path)
        self.last: dict[str, Any] | None = None  # how the last one ended
        self.clients: int | None = None
        self._lock = asyncio.Lock()
        self._gone: float | None = None  # since when Steam says the game is not running
        self.motion = lossless.Lossless(agent.steam.system, agent.api)
        self._frames: asyncio.Task[None] | None = None
        self.after: Callable[[], Awaitable[None]] | None = None  # what waited for the session to end
        if self.session is not None:
            log.info("%s was being played on the Mac: carrying on", self.session.name)

    @property
    def active(self) -> bool:
        return self.session is not None

    def said(self) -> dict[str, Any] | None:
        """What Atalaya is told; None on a PC without Vibepollo."""
        if self.clients is None and self.session is None:
            return None
        session = None
        if self.session is not None:
            keep = ("id", "appid", "name", "phase", "width", "height", "hz", "frames", "reason")
            session = {key: getattr(self.session, key) for key in keep}
            session["left"] = self._left()
            session["lsfg"] = self.motion.status
        return {"clients": self.clients or 0, "session": session, "last": self.last}

    def _left(self) -> int | None:
        """Seconds until the game is closed for want of anybody playing it."""
        found = self.session
        if found is None or found.away is None or found.phase == "ending" or not found.joined:
            return None
        return max(0, round(found.away + AWAY_SECONDS - self.clock()))

    def _save(self) -> None:
        if self.session is None:
            self.path.unlink(missing_ok=True)
            return
        incoming = self.path.with_suffix(".new")
        incoming.parent.mkdir(parents=True, exist_ok=True)
        incoming.write_text(json.dumps(asdict(self.session)), encoding="utf-8")
        incoming.replace(self.path)

    def running(self) -> int:
        """The game Steam runs now. A Steam that is gone leaves its last game written in the registry."""
        system = self.agent.steam.system
        if system is None:
            return 0
        pid = system.steam_pid()
        return self.agent.steam.running_app() if pid and system.alive(pid) else 0

    def _game_pids(self, appid: int) -> set[int]:
        folder = self.agent.steam.folders.get(appid)
        return set(self.agent.steam.system.processes_in(folder)) if folder else set()

    async def look(self) -> None:
        with contextlib.suppress(OSError):
            self.clients = await asyncio.to_thread(self.host.clients)

    # --- orders ----------------------------------------------------------------------------------

    async def order(self, order: dict[str, Any]) -> dict[str, Any]:
        action = order.get("action")
        if action == "start":
            return await self.start(order)
        if action == "close":
            async with self._lock:
                if self.session is None:
                    return {"closed": False}
                await self._finish("asked")
            await self._afterwards()
            return {"closed": True}
        if action == "frames":
            return await self.choose_frames(order)
        raise ValueError(f"unknown Mac action {action!r}")

    async def choose_frames(self, order: dict[str, Any]) -> dict[str, Any]:
        """Lossless Scaling on, off or another way, without leaving the game."""
        frames, hz = order.get("frames"), order.get("hz")
        if frames not in FRAMES or type(hz) is not int or hz not in RATES:
            raise ValueError("unknown frames")
        async with self._lock:
            session = self.session
            if session is None or session.id != order.get("session") or session.phase == "ending":
                raise ValueError("Ese juego ya no está en el Mac")
            if (session.frames, session.hz) != (frames, hz):
                await self._stop_frames()
                if session.hz != hz:
                    await asyncio.to_thread(self.screen.prepare, session.width, session.height, hz)
                session.frames, session.hz = frames, hz
                self._save()
                self._start_frames()
        await self.agent.tell()
        return {"frames": frames}

    @staticmethod
    def _wanted(order: dict[str, Any]) -> Session:
        appid, size, hz = order.get("appid"), (order.get("width"), order.get("height")), order.get("hz")
        frames, name = order.get("frames", "native"), order.get("session")
        if type(appid) is not int or not 0 < appid < 2**32:
            raise ValueError("a game is a Steam app id")
        if size not in SIZES or hz not in RATES or type(hz) is not int:
            raise ValueError("that picture is not one of the known ones")
        if frames not in FRAMES or not isinstance(name, str) or not _ID.fullmatch(name):
            raise ValueError("that is not a session")
        return Session(name, appid, "", size[0], size[1], hz, frames)

    async def start(self, order: dict[str, Any]) -> dict[str, Any]:
        """Get the PC ready and start the game; Moonlight may open as soon as this answers."""
        wanted = self._wanted(order)
        async with self._lock:
            if self.session is not None:
                if self.session.appid == wanted.appid and self.session.phase != "ending":
                    return {"ready": True, "running": True, "session": self.session.id}
                raise Taken(f"{self.session.name} sigue abierto en el Mac. Forzar lo cierra sin guardar.")
            await self.look()
            if self.clients is None:
                raise OSError("No encuentro Vibepollo en este PC")
            if self.clients and order.get("force") is True:  # Atalaya has made room (the Mac's `free`)
                self.host.forget()
                self.clients = 0
            if self.clients:
                raise Taken("Ya hay otro Moonlight conectado al PC. Forzar lo desconecta y abre el tuyo.")
            steam = self.agent.steam
            steam.require()
            await asyncio.to_thread(steam.games)
            if wanted.appid not in steam.names:
                raise ValueError("Ese juego no está instalado en el PC")
            wanted.name = steam.names[wanted.appid]
            running = await asyncio.to_thread(self.running)
            if running and running != wanted.appid:
                if order.get("replace") is not True:
                    other = steam.names.get(running, "otro juego")
                    raise Taken(f"El PC está con {other}. Forzar lo cierra sin guardar.")
                await steam.quit_game()
            wanted.started = wanted.away = self.clock()
            self.session, self.last, self._gone = wanted, None, None
            self._save()  # from here on, whatever happens is undone
            try:
                await self._get_ready(running == wanted.appid)
            except Exception:
                log.exception("could not start %s for the Mac", wanted.name)
                await self._finish("failed")
                raise
        return {"ready": True, "running": running == wanted.appid, "session": wanted.id}

    async def _get_ready(self, running: bool) -> None:
        session = self.session
        power.wake_display()
        await self.agent.clear_screen(keep=self._game_pids(session.appid) if running else set())
        await asyncio.to_thread(self.screen.prepare, session.width, session.height, session.hz)
        if running:
            self._to_front()
        else:
            await asyncio.to_thread(self.agent.steam.launch, session.appid)
        self._start_frames()

    def _to_front(self) -> None:
        api = self.agent.api
        if api is not None and hasattr(api, "windows_of"):
            for hwnd in api.windows_of(self._game_pids(self.session.appid))[:1]:
                api.focus(hwnd)

    # --- frame generation ------------------------------------------------------------------------

    def _start_frames(self) -> None:
        if self.session is None or self.session.frames == "native" or self.agent.api is None:
            return
        if self._frames is None:  # one per session: given up on a game, it is not tried again
            self.motion.mode, self.motion.status = self.session.frames, "waiting"
            self._frames = asyncio.create_task(self.motion.watch(self._game_window, FRAME_TRIES))

    async def _stop_frames(self) -> None:
        task, self._frames = self._frames, None
        self.motion.mode, self.motion.status = "smooth", "off"
        if task is not None:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    async def _game_window(self) -> tuple[int, float] | None:
        """The game's window while it is in front and somebody is watching. Its own frame rate is not known."""
        session, api = self.session, self.agent.api
        if session is None or api is None or session.phase != "playing":
            return None
        hwnd = api.foreground()
        if not hwnd or api.pid(hwnd) not in await asyncio.to_thread(self._game_pids, session.appid):
            return None
        return hwnd, 0.0

    # --- looking after it ------------------------------------------------------------------------

    async def watch(self) -> None:
        """Until the agent quits. It says nothing while there is no session, beyond who is connected."""
        quit_ = self.agent.quit
        while not quit_.is_set():
            await asyncio.sleep(LOOK_SECONDS)
            if not self.agent.awake.is_set():
                continue
            try:
                await self.look()
                if self.session is not None and not self._lock.locked():
                    before = self.session.phase
                    async with self._lock:
                        await self.step()
                    if self.session is None:
                        await self._afterwards()
                    if self.session is None or self.session.phase != before:
                        await self.agent.tell()
            except Exception:  # noqa: BLE001 - the one looking after the game never stops
                log.exception("looking after the game on the Mac failed")

    async def step(self) -> None:
        """One look at the session (the lock is held)."""
        session = self.session
        if session is None:
            return
        if session.phase == "ending":  # found half undone, or a try that failed
            await self._finish(session.reason or "failed")
            return
        now = self.clock()
        if session.appid not in self.agent.steam.folders:  # started by the program before this one
            await asyncio.to_thread(self.agent.steam.games)
        if await asyncio.to_thread(self.running) == session.appid:
            session.seen, self._gone = True, None
        elif session.seen:
            self._gone = now if self._gone is None else self._gone
            if now - self._gone >= GONE_SECONDS:
                await self._finish("closed")
                return
        phase, away = session.phase, session.away
        if self.clients:
            session.phase, session.away, session.joined = "playing", None, True
            self._start_frames()
        else:
            session.away = now if session.away is None else session.away
            if session.joined:
                session.phase = "away"
            if now - session.away >= (AWAY_SECONDS if session.joined else JOIN_SECONDS):
                await self._finish("left" if session.joined else "never")
                return
        if (session.phase, session.away) != (phase, away):
            self._save()

    async def _finish(self, reason: str) -> None:
        """Everything back as it was (the lock is held). What cannot be undone is said and left behind."""
        session = self.session
        if session is None:
            return
        session.phase, session.reason = "ending", reason
        self._save()
        await self.agent.tell()
        await self._stop_frames()
        with contextlib.suppress(OSError):
            if await asyncio.to_thread(self.running) == session.appid:
                await self.agent.steam.quit_game()
        for attempt in range(RESTORE_TRIES):
            try:
                await asyncio.to_thread(self.screen.restore)
                break
            except (OSError, subprocess.SubprocessError) as error:
                log.warning("the displays are not back yet (%d): %s", attempt + 1, error)
                await asyncio.sleep(RESTORE_WAIT)
        if self.agent.api is not None:
            try:
                await self.agent.put_back(close_chrome=False)
            except OSError as error:
                log.warning("could not put the windows back: %s", error)
        self.last = {"id": session.id, "appid": session.appid, "name": session.name, "reason": reason}
        log.info("%s on the Mac is over: %s", session.name, reason)
        self.session, self._gone = None, None
        self._save()

    async def _afterwards(self) -> None:
        job, self.after = self.after, None
        if job is not None:
            await job()


def create(agent: Any, folder: Path) -> MacPlay:
    screen: Screen = WinScreen(folder) if sys.platform == "win32" else _NoScreen()
    return MacPlay(agent, folder, HostLog(host_logs()), screen)


class _NoScreen:
    def prepare(self, width: int, height: int, hz: int) -> bool:
        return False

    def restore(self) -> None:
        return None

    @property
    def flattened(self) -> bool:
        return False

    def flat(self) -> bool:
        return False

    def vivid(self) -> None:
        return None
