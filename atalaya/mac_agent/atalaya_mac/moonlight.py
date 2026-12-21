"""Moonlight on this Mac: opened on the PC, watched while it streams, closed.

It is opened by the system (`open -n`), not as a child of this program: it comes to the front, it asks for the
network by itself, and it goes on playing if this program is updated or stops. It is found again by the
arguments it was opened with, so another Moonlight, opened by hand, is never touched.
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
import subprocess
import time
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger("atalaya-mac")

APP = Path("/Applications/Moonlight.app")
PREFERENCES = "com.moonlight-stream.Moonlight"
HOST_APP = "Desktop"  # Vibepollo's plain desktop: the game itself is started by the PC's agent
LOOK_SECONDS = 2.0
LOG = Path.home() / "Library" / "Logs" / "atalaya-moonlight.log"
OPEN_SECONDS = 20.0  # for its process to be there
CLOSE_SECONDS = 6.0  # asked to close, before it is ended
AWDL_EVERY = 5.0  # macOS switches it on again by itself
SIZES = {(1280, 720), (1920, 1080), (1920, 1200), (2560, 1440), (2560, 1600), (3840, 2160)}
RATES = frozenset({60, 120})
KBPS = (5_000, 150_000)
_ID = re.compile(r"[0-9a-f]{8,32}")


class MoonlightError(ValueError):
    """What was asked cannot be done; said to whoever asked."""


class System(Protocol):
    """What this module needs from macOS; a fake one in the tests."""

    def version(self) -> str | None: ...  # None: Moonlight is not installed
    def hosts(self) -> list[str]: ...  # the PCs it is paired with
    def processes(self) -> dict[int, str]: ...  # pid -> command, of every Moonlight
    def streaming(self) -> set[int]: ...  # the ones keeping the screen awake
    def open(self, args: list[str]) -> None: ...
    def end(self, pid: int, force: bool) -> None: ...
    def awdl(self) -> bool | None: ...  # whether it is on; None when it is none of our business
    def set_awdl(self, on: bool) -> bool: ...


def picture(order: dict[str, Any]) -> list[str]:
    """Moonlight's arguments for one of the known pictures."""
    size, hz, kbps = (order.get("width"), order.get("height")), order.get("hz"), order.get("kbps")
    if size not in SIZES or type(hz) is not int or hz not in RATES:
        raise MoonlightError("that picture is not one of the known ones")
    if type(kbps) is not int or not KBPS[0] <= kbps <= KBPS[1]:
        raise MoonlightError("that bitrate is not one of the known ones")
    return [
        *("--resolution", f"{size[0]}x{size[1]}"),
        *("--fps", str(hz)),
        *("--bitrate", str(kbps)),
        *("--video-codec", "HEVC"),
        "--no-hdr",
        "--keep-awake",
        "--no-quit-after",
    ]


class Player:
    """The one Moonlight Atalaya opens."""

    def __init__(self, system: System, path: Path) -> None:
        self.system = system
        self.path = path
        self.session: str | None = None
        self.phase = "off"  # opening, open (streaming or about to), off
        self.error: str | None = None
        self._host = ""
        self._awdl_off = False  # switched off here: to be switched on again
        self._opened = 0.0
        self._awdl_at = float("-inf")
        self._lock = asyncio.Lock()
        self._load()

    # --- what is kept: a Moonlight outlives this program, and so does AWDL switched off -------------

    def _load(self) -> None:
        with contextlib.suppress(OSError, ValueError, AttributeError):
            kept = json.loads(self.path.read_text())
            self.session, self._host = kept.get("session"), str(kept.get("host") or "")
            self._awdl_off = kept.get("awdl_off") is True
            self.phase = "open" if self.session else "off"

    def _save(self) -> None:
        kept = {"session": self.session, "host": self._host, "awdl_off": self._awdl_off}
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(kept))
        except OSError as error:
            log.warning("could not keep what is open: %s", error)

    def said(self) -> dict[str, Any]:
        return {"phase": self.phase, "session": self.session, "error": self.error}

    def about(self) -> dict[str, Any]:
        return {"version": self.system.version(), "hosts": self.system.hosts()}

    def _mine(self) -> list[int]:
        if not self._host:
            return []
        mark = f" stream {self._host} {HOST_APP} "
        return [pid for pid, command in self.system.processes().items() if mark in f"{command} "]

    # --- orders ----------------------------------------------------------------------------------

    async def open(self, order: dict[str, Any]) -> dict[str, Any]:
        session, wanted = order.get("session"), str(order.get("host") or "")
        if not isinstance(session, str) or not _ID.fullmatch(session):
            raise MoonlightError("that is not a session")
        args = picture(order)
        async with self._lock:
            about = await asyncio.to_thread(self.about)
            if not about["version"]:
                raise MoonlightError("Moonlight no está instalado en el Mac")
            hosts = about["hosts"]
            host = next((name for name in hosts if name.casefold() == wanted.casefold()), None)
            if host is None and len(hosts) == 1:  # the PC may have another name in Atalaya
                host = hosts[0]
            if host is None:
                raise MoonlightError(f"Moonlight no está emparejado con {wanted or 'el PC'}")
            if self.session == session and await asyncio.to_thread(self._mine):
                return {"open": True}
            if await asyncio.to_thread(self.system.streaming):
                raise MoonlightError("Ya hay un Moonlight jugando en el Mac. Ciérralo y vuelve a probar.")
            self.session, self._host, self.phase, self.error = session, host, "opening", None
            self._save()
            await self._keep_awdl_off()
            try:
                await asyncio.to_thread(self.system.open, ["stream", host, HOST_APP, *args])
                self._opened = time.monotonic()
                while not await asyncio.to_thread(self._mine):
                    if time.monotonic() - self._opened > OPEN_SECONDS:
                        raise MoonlightError("Moonlight no se ha abierto")
                    await asyncio.sleep(0.25)
            except (OSError, subprocess.SubprocessError, MoonlightError) as error:
                await self._over(str(error))
                raise MoonlightError(str(error)) from error
            self.phase = "open"
            log.info("Moonlight opened on %s: %s", host, " ".join(args))
        return {"open": True}

    async def close(self) -> dict[str, Any]:
        async with self._lock:
            pids = await asyncio.to_thread(self._mine)
            for force in (False, True):
                for pid in pids:
                    with contextlib.suppress(OSError):
                        self.system.end(pid, force)
                end = time.monotonic() + CLOSE_SECONDS
                while pids and time.monotonic() < end:
                    await asyncio.sleep(0.2)
                    pids = await asyncio.to_thread(self._mine)
                if not pids:
                    break
            closed = self.session is not None
            await self._over()
        return {"closed": closed}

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
            if not await asyncio.to_thread(self._mine):
                log.info("Moonlight closed")
                await self._over()
                return True
            await self._keep_awdl_off()
        return False

    async def _over(self, error: str | None = None) -> None:
        self.session, self._host, self.phase, self.error = None, "", "off", error
        if self._awdl_off and await asyncio.to_thread(self.system.set_awdl, True):
            self._awdl_off = False
        self._save()

    async def _keep_awdl_off(self) -> None:
        now = time.monotonic()
        if now - self._awdl_at < AWDL_EVERY:
            return
        self._awdl_at = now
        if await asyncio.to_thread(self.system.awdl) and not self._awdl_off:
            self._awdl_off = True
            self._save()  # before it is off: a crash in between still switches it on again
        if self._awdl_off and not await asyncio.to_thread(self.system.set_awdl, False):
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


class MacSystem:
    def __init__(self, app: Path = APP) -> None:
        self.app = app
        self.program = str(app / "Contents" / "MacOS" / "Moonlight")

    def version(self) -> str | None:
        try:
            with (self.app / "Contents" / "Info.plist").open("rb") as handle:
                return str(plistlib.load(handle).get("CFBundleShortVersionString") or "") or None
        except (OSError, plistlib.InvalidFileException):
            return None

    def hosts(self) -> list[str]:
        said = _said("/usr/bin/defaults", "export", PREFERENCES, "-")
        try:
            kept = plistlib.loads(said.encode())
        except (plistlib.InvalidFileException, ValueError):
            return []
        return [str(name) for key, name in kept.items() if re.fullmatch(r"hosts\.\d+\.hostname", key) and name]

    def processes(self) -> dict[int, str]:
        found = {}
        for line in _said("/bin/ps", "-axww", "-o", "pid=,command=").splitlines():
            pid, _, command = line.strip().partition(" ")
            if pid.isdigit() and command.strip().startswith(self.program):
                found[int(pid)] = command.strip()
        return found

    def streaming(self) -> set[int]:
        # SDL keeps the screen awake while it plays, and only then.
        said = _said("/usr/bin/pmset", "-g", "assertions")
        return {int(pid) for pid in re.findall(r"pid (\d+)\(Moonlight\).*DisplaySleep", said)}

    def open(self, args: list[str]) -> None:
        # What Moonlight says of the last game: how it connected and how many frames it lost.
        with contextlib.suppress(OSError):
            LOG.unlink(missing_ok=True)
        subprocess.run(  # noqa: S603 - Moonlight, with checked arguments
            ["/usr/bin/open", "-n", "--stderr", str(LOG), "-a", str(self.app), "--args", *args],
            check=True,
            capture_output=True,
            timeout=15,
        )

    def end(self, pid: int, force: bool) -> None:
        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)

    def awdl(self) -> bool | None:
        if re.search(r"^\S*/moonlight_awdl_disabler\.app/Contents", _said("/bin/ps", "-axww", "-o", "command="), re.M):
            return None
        first = _said("/sbin/ifconfig", "awdl0").partition("\n")[0]
        return "UP" in re.split(r"[<>,]", first) if first else None

    def set_awdl(self, on: bool) -> bool:
        try:
            done = subprocess.run(  # noqa: S603 - fixed arguments; -n: it never asks for a password
                ["/usr/bin/sudo", "-n", "/sbin/ifconfig", "awdl0", "up" if on else "down"],
                capture_output=True,
                timeout=5,
                check=False,
            )
        except (OSError, subprocess.SubprocessError):
            return False
        if done.returncode:
            log.info("AWDL is left as it is: sudo would ask for a password")
        return done.returncode == 0
