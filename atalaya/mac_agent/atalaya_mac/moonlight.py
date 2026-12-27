"""Moonlight on this Mac: opened on the PC, watched while it streams, closed.

There are two: Moonlight Enhanced, built here with options to open straight into a stream (enhanced.py), and
Moonlight itself. The one asked for opens first; when it is not there, or shows no picture, the other one does.

They are opened by the system (`open -n`), not as a child of this program: they come to the front, they ask for
the network by themselves, and they go on playing if this program is updated or stops. They are found again by the
arguments they were opened with, so another Moonlight, opened by hand, is never touched.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import plistlib
import re
import signal
import sqlite3
import subprocess
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

from . import macos, vibepollo

log = logging.getLogger("atalaya-mac")

APP = Path("/Applications/Moonlight.app")
PREFERENCES = "com.moonlight-stream.Moonlight"
ENHANCED_APP = Path("/Applications/MoonlightEnhanced.app")
ENHANCED_HOSTS = Path("Library/Application Support/Moonlight/Moonlight_macOS.sqlite")  # in the home folder
ENHANCED_MARK = "AtalayaLaunch"  # in the Info.plist of the ones built here: the official one takes no options
HOST_APP = "Desktop"  # Vibepollo's plain desktop: the game itself is started by the PC's agent
LOOK_SECONDS = 2.0
OPEN_SECONDS = 20.0  # for its process to be there
PICTURE_SECONDS = 25.0  # for the picture to come: past them, the other Moonlight is tried
CLOSE_SECONDS = 6.0  # asked to close, before it is ended
AWDL_EVERY = 5.0  # macOS switches it on again by itself
AWDL_WAIT_SECONDS = 2.0  # for it to be off before going on; in Game Mode it may take longer, on its own
SIZES = {(1280, 720), (1920, 1080), (1920, 1200), (2560, 1440), (2560, 1600), (3840, 2160)}
RATES = frozenset({60, 120})
KBPS = (5_000, 150_000)
_ID = re.compile(r"[0-9a-f]{8,32}")


class MoonlightError(ValueError):
    """What was asked cannot be done; said to whoever asked."""

    force = False  # whether making room first (`free`) may help: Atalaya offers it


class Taken(MoonlightError):
    """Another Moonlight is in the way, or this one did not open."""

    force = True


class System(Protocol):
    """One Moonlight, and what this module needs from macOS; a fake one in the tests."""

    name: str  # "enhanced" or "moonlight"

    def version(self) -> str | None: ...  # None: it is not installed, or cannot be opened from here
    def hosts(self) -> list[str]: ...  # the PCs it is paired with
    def doors(self) -> list[vibepollo.Door]: ...  # and how each lets it in
    def args(self, host: str, picture: Picture) -> list[str]: ...
    def mark(self, host: str) -> str: ...  # what tells the one opened from here by its command
    def processes(self) -> dict[int, str]: ...  # pid -> command, of every one of these
    def streaming(self) -> set[int]: ...  # the ones showing a picture
    def open(self, args: list[str]) -> None: ...
    def end(self, pid: int, force: bool) -> None: ...
    def awdl(self) -> bool | None: ...  # whether it is on; None when it is none of our business
    def set_awdl(self, on: bool) -> bool | None: ...  # False: not allowed to; None: not this time


@dataclass(frozen=True)
class Picture:
    width: int
    height: int
    hz: int
    kbps: int


def picture(order: dict[str, Any]) -> Picture:
    """One of the known pictures."""
    size, hz, kbps = (order.get("width"), order.get("height")), order.get("hz"), order.get("kbps")
    if size not in SIZES or type(hz) is not int or hz not in RATES:
        raise MoonlightError("that picture is not one of the known ones")
    if type(kbps) is not int or not KBPS[0] <= kbps <= KBPS[1]:
        raise MoonlightError("that bitrate is not one of the known ones")
    return Picture(*size, hz, kbps)


class Player:
    """The one Moonlight Atalaya opens, out of the ones there are."""

    def __init__(self, systems: list[System], path: Path) -> None:
        self.systems = {system.name: system for system in systems}
        self.mac = systems[0]  # for what is the Mac's own
        self.path = path
        self.session: str | None = None
        self.phase = "off"  # opening, open (streaming or about to), off
        self.error: str | None = None
        self.client: str | None = None  # which one is open
        self.instead = False  # opened because the one wanted could not
        self.on_result: Callable[[str, bool], None] = lambda _client, _worked: None  # whether its picture came
        self._host = ""
        self._picture: Picture | None = None
        self._shown = True  # its picture has been seen
        self._awdl_off = False  # switched off here: to be switched on again
        self._opened = 0.0
        self._awdl_at = float("-inf")
        self._awdl_job: asyncio.Task[None] | None = None
        self._lock = asyncio.Lock()
        self._load()

    # --- what is kept: a Moonlight outlives this program, and so does AWDL switched off -------------

    def _load(self) -> None:
        with contextlib.suppress(OSError, ValueError, AttributeError):
            kept = json.loads(self.path.read_text())
            self.session, self._host = kept.get("session"), str(kept.get("host") or "")
            self._awdl_off = kept.get("awdl_off") is True
            self.phase = "open" if self.session else "off"
            client = kept.get("client", "moonlight")  # older versions had only one, and did not say
            self.client = client if self.session and client in self.systems else None

    def _save(self) -> None:
        kept = {"session": self.session, "host": self._host, "awdl_off": self._awdl_off, "client": self.client}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(kept))
        except OSError as error:
            log.warning("could not keep what is open: %s", error)

    def said(self) -> dict[str, Any]:
        state = {"phase": self.phase, "session": self.session, "error": self.error}
        return state | {"client": self.client, "instead": self.instead} if self.session else state

    def about(self) -> dict[str, Any]:
        return {name: {"version": one.version(), "hosts": one.hosts()} for name, one in self.systems.items()}

    def busy(self) -> bool:
        """Whether something is being played, or about to."""
        return self.session is not None or self._lock.locked() or self._playing()

    def _playing(self) -> bool:
        return any(system.streaming() for system in self.systems.values())

    def _mine(self) -> list[int]:
        system = self.systems.get(self.client or "")
        if system is None or not self._host:
            return []
        mark = system.mark(self._host)
        return [pid for pid, command in system.processes().items() if mark in f"{command} "]

    # --- orders ----------------------------------------------------------------------------------

    def _able(self, wanted: str, first: str) -> list[tuple[str, str]]:
        """The Moonlights that can be opened on this PC, the one asked for first, each with its name for it."""
        about, able = self.about(), []
        for name in sorted(about, key=lambda name: name != first):
            hosts = about[name]["hosts"] if about[name]["version"] else []
            host = next((known for known in hosts if known.casefold() == wanted.casefold()), None)
            if host is None and len(hosts) == 1:  # the PC may have another name in Atalaya
                host = hosts[0]
            if host is not None:
                able.append((name, host))
        if not able:
            if not any(one["version"] for one in about.values()):
                raise MoonlightError("Moonlight no está instalado en el Mac")
            raise MoonlightError(f"Moonlight no está emparejado con {wanted or 'el PC'}")
        return able

    async def open(self, order: dict[str, Any]) -> dict[str, Any]:
        session, wanted = order.get("session"), str(order.get("host") or "")
        if not isinstance(session, str) or not _ID.fullmatch(session):
            raise MoonlightError("that is not a session")
        shown = picture(order)
        first = "moonlight" if order.get("client") == "moonlight" else "enhanced"
        async with self._lock:
            if self.session == session and await asyncio.to_thread(self._mine):
                return {"open": True}
            able = await asyncio.to_thread(self._able, wanted, first)
            if await asyncio.to_thread(self._playing):
                raise Taken("Ya hay otro Moonlight abierto en el Mac. Forzar lo cierra y abre el tuyo.")
            self.session, self.phase, self.error, self.instead = session, "opening", None, False
            self._picture = shown
            await self._keep_awdl_off()
            for number, (client, host) in enumerate(able):
                try:
                    await self._start(client, host)
                    self.instead = number > 0  # the one wanted is there, and did not open
                    self._save()
                    return {"open": True, "client": client}
                except (OSError, subprocess.SubprocessError, MoonlightError) as error:
                    log.warning("%s did not open: %s", client, error)
                    if number == len(able) - 1:
                        await self._over(str(error))
                        raise Taken(str(error)) from error
        raise Taken("Moonlight no se ha abierto")

    async def _start(self, client: str, host: str) -> None:
        system = self.systems[client]
        self.client, self._host, self._shown = client, host, False
        self._save()
        args = system.args(host, self._picture)
        await asyncio.to_thread(system.open, args)
        self._opened = time.monotonic()
        while not await asyncio.to_thread(self._mine):
            if time.monotonic() - self._opened > OPEN_SECONDS:
                raise Taken("Moonlight no se ha abierto")
            await asyncio.sleep(0.25)
        self.phase = "open"
        log.info("%s opened: %s", client, " ".join(args))

    async def _end(self) -> None:
        if pids := await asyncio.to_thread(self._mine):
            await self._stop(self.systems[self.client], set(pids))

    @staticmethod
    async def _stop(system: System, pids: set[int]) -> None:
        for force in (False, True):
            for pid in pids:
                with contextlib.suppress(OSError):
                    system.end(pid, force)
            end = time.monotonic() + CLOSE_SECONDS
            while pids and time.monotonic() < end:
                await asyncio.sleep(0.2)
                pids &= set(await asyncio.to_thread(system.processes))
            if not pids:
                break

    async def close(self) -> dict[str, Any]:
        async with self._lock:
            await self._end()
            closed = self.session is not None
            await self._over()
        return {"closed": closed}

    async def free(self, order: dict[str, Any]) -> dict[str, Any]:
        """Room for one: the Moonlights that play on this Mac are closed, opened from here or by hand, and whoever is
        connected to the PC from any other device is put out of it. A Moonlight that only has its window open stays."""
        wanted = str(order.get("host") or "")
        async with self._lock:
            await self._end()
            for system in self.systems.values():
                await self._stop(system, await asyncio.to_thread(self._in_the_way, system))
            if self.session is not None:
                await self._over()
            free = await asyncio.to_thread(self._let_go, wanted)
        log.info("made room on %s: %s", wanted or "the PC", "everybody is out" if free else "it could not be asked")
        return {"free": free}

    @staticmethod
    def _in_the_way(system: System) -> set[int]:
        """The ones that play, and the ones opened from here that were lost sight of."""
        marks = [system.mark(host) for host in system.hosts()]
        ours = {pid for pid, command in system.processes().items() if any(mark in f"{command} " for mark in marks)}
        return ours | system.streaming()

    def _let_go(self, wanted: str) -> bool:
        doors = []
        for system in self.systems.values():
            known = system.doors()
            named = [door for door in known if door.name.casefold() == wanted.casefold()]
            doors += named or (known if len(known) == 1 else [])  # the PC may have another name in Atalaya
        return vibepollo.let_go(doors)

    # --- looking after it ------------------------------------------------------------------------

    async def look(self) -> bool:
        """One look; True when something changed."""
        if self._lock.locked():
            return False
        async with self._lock:
            if self.session is None:
                if self._awdl_off and time.monotonic() - self._awdl_at >= AWDL_EVERY:
                    self._awdl_at = time.monotonic()  # left off by a program that stopped
                    await self._over(self.error)
                return False
            # Before looking: in Game Mode this program runs when macOS lets it.
            late = time.monotonic() - self._opened > PICTURE_SECONDS
            mine = await asyncio.to_thread(self._mine)
            if not self._shown:
                if mine and set(mine) & await asyncio.to_thread(self.systems[self.client].streaming):
                    self._shown = True
                    self.on_result(self.client, True)
                elif late or not mine:
                    self._shown, failed = True, self.client
                    moved = await self._other()
                    self.on_result(failed, False)  # once it is closed: it may be replaced
                    if moved:
                        return True
                    mine = await asyncio.to_thread(self._mine)
            if not mine:
                log.info("Moonlight closed")
                await self._over()
                return True
            await self._keep_awdl_off()
        return False

    async def _other(self) -> bool:
        """The Moonlight that showed nothing gives way to the other one, once."""
        failed = self.client
        if self.instead or self._picture is None:
            return False
        try:
            able = await asyncio.to_thread(self._able, self._host, failed)
            client, host = next((client, host) for client, host in able if client != failed)
        except (MoonlightError, StopIteration):
            return False
        log.warning("%s showed no picture: opening %s instead", failed, client)
        await self._end()
        self.instead = True
        try:
            await self._start(client, host)
        except (OSError, subprocess.SubprocessError, MoonlightError) as error:
            log.warning("%s did not open either: %s", client, error)
            await self._over(str(error))
        return True

    async def _over(self, error: str | None = None) -> None:
        self.session, self._host, self.phase, self.error = None, "", "off", error
        self.client, self.instead, self._shown = None, False, True
        if self._awdl_job is not None:
            await asyncio.wait({self._awdl_job})  # or it would switch it off after this
        if self._awdl_off and await asyncio.to_thread(self.mac.set_awdl, True):
            self._awdl_off = False
        self._save()

    async def _keep_awdl_off(self) -> None:
        now = time.monotonic()
        if now - self._awdl_at < AWDL_EVERY or (self._awdl_job is not None and not self._awdl_job.done()):
            return
        self._awdl_at = now
        self._awdl_job = asyncio.create_task(self._switch_awdl_off())
        await asyncio.wait({self._awdl_job}, timeout=AWDL_WAIT_SECONDS)

    async def _switch_awdl_off(self) -> None:
        if not await asyncio.to_thread(self.mac.awdl):
            return
        if not self._awdl_off:
            self._awdl_off = True
            self._save()  # before it is off: a crash in between still switches it on again
        if await asyncio.to_thread(self.mac.set_awdl, False) is False:
            self._awdl_off = False  # it cannot be changed here: nothing to switch on again either
            self._save()


# --- macOS -------------------------------------------------------------------------------------------


def _said(*command: str, seconds: float = 5.0) -> str:
    try:
        done = subprocess.run(  # noqa: S603 - the system's own tools, fixed arguments
            command, capture_output=True, text=True, timeout=seconds, check=False
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout if done.returncode == 0 else ""


def app_info(app: Path) -> dict[str, Any]:
    try:
        with (app / "Contents" / "Info.plist").open("rb") as handle:
            return plistlib.load(handle)
    except (OSError, plistlib.InvalidFileException, ValueError):
        return {}


class MacSystem:
    """Moonlight itself, with the options of its own command line."""

    name = "moonlight"

    def __init__(self, app: Path = APP) -> None:
        self.app = app
        self.program = str(app / "Contents" / "MacOS" / app.stem)

    def version(self) -> str | None:
        return str(app_info(self.app).get("CFBundleShortVersionString") or "") or None

    def args(self, host: str, picture: Picture) -> list[str]:
        return [
            *("stream", host, HOST_APP),
            *("--resolution", f"{picture.width}x{picture.height}"),
            *("--fps", str(picture.hz)),
            *("--bitrate", str(picture.kbps)),
            *("--video-codec", "HEVC"),
            "--no-hdr",
            # Without these two every frame is shown the moment it comes, and the picture goes in jerks.
            *("--vsync", "--frame-pacing"),
            "--keep-awake",
            "--no-quit-after",
        ]

    def mark(self, host: str) -> str:
        return f" stream {host} {HOST_APP} "

    def hosts(self) -> list[str]:
        said = _said("/usr/bin/defaults", "export", PREFERENCES, "-")
        try:
            kept = plistlib.loads(said.encode())
        except (plistlib.InvalidFileException, ValueError):
            return []
        return [str(name) for key, name in kept.items() if re.fullmatch(r"hosts\.\d+\.hostname", key) and name]

    def doors(self) -> list[vibepollo.Door]:
        return vibepollo.moonlight_doors(_said("/usr/bin/defaults", "export", PREFERENCES, "-").encode())

    def processes(self) -> dict[int, str]:
        mine = [pid for pid, path in macos.programs().items() if path == self.program]
        return {pid: " ".join([self.program, *macos.arguments(pid)[1:]]) for pid in mine}

    def streaming(self) -> set[int]:
        # They keep the screen on while they play, and only then.
        return {pid for pid in self.processes() if macos.keeps_screen_on(pid)}

    def open(self, args: list[str]) -> None:
        subprocess.run(  # noqa: S603 - Moonlight, with checked arguments
            ["/usr/bin/open", "-n", "-a", str(self.app), "--args", *args], check=True, capture_output=True, timeout=15
        )

    def end(self, pid: int, force: bool) -> None:
        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)

    def awdl(self) -> bool | None:
        if any("/moonlight_awdl_disabler.app/Contents" in path for path in macos.programs().values()):
            return None
        return macos.is_up("awdl0")

    def set_awdl(self, on: bool) -> bool | None:
        try:
            done = subprocess.run(  # noqa: S603 - fixed arguments; -n: it never asks for a password
                ["/usr/bin/sudo", "-n", "/sbin/ifconfig", "awdl0", "up" if on else "down"],
                capture_output=True,
                timeout=20,
                check=False,
            )
        except subprocess.TimeoutExpired:
            return None
        except (OSError, subprocess.SubprocessError):
            return False
        if done.returncode:
            log.info("AWDL is left as it is: sudo would ask for a password")
        return done.returncode == 0


class EnhancedSystem(MacSystem):
    """Moonlight Enhanced as it is built here (enhanced.py), with options to open straight into a stream."""

    name = "enhanced"

    def __init__(self, app: Path = ENHANCED_APP, hosts: Path | None = None) -> None:
        super().__init__(app)
        self.kept = hosts or Path.home() / ENHANCED_HOSTS

    def version(self) -> str | None:
        return super().version() if app_info(self.app).get(ENHANCED_MARK) else None

    def hosts(self) -> list[str]:
        paired = 2
        try:
            with contextlib.closing(sqlite3.connect(f"{self.kept.as_uri()}?mode=ro", uri=True, timeout=2)) as kept:
                rows = kept.execute("select ZNAME from ZHOST where ZPAIRSTATE = ?", (paired,)).fetchall()
        except (sqlite3.Error, OSError):
            return []
        return [str(name) for (name,) in rows if name]

    def doors(self) -> list[vibepollo.Door]:
        return vibepollo.enhanced_doors(self.kept.parent)

    def args(self, host: str, picture: Picture) -> list[str]:
        asked = {
            **{"launchHost": host, "launchApp": HOST_APP},
            **{"launchWidth": picture.width, "launchHeight": picture.height},
            **{"launchFps": picture.hz, "launchKbps": picture.kbps},
        }
        return [part for name, value in asked.items() for part in (f"-{name}", str(value))]

    def mark(self, host: str) -> str:
        return f" -launchHost {host} -launchApp "
