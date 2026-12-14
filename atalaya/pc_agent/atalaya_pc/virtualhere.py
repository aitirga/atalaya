"""VirtualHere: the USB devices of a VirtualHere hub (the Steam Controller, a gamepad, a keyboard) used by this PC.

The VirtualHere client (vhui64.exe) is driven through its own command line, `vhui64.exe -t "<command>"`,
which talks to the client running and says how it went by its exit code (0 OK, 1 FAILED, 2 ERROR) and
in the file given with -r. `LIST` names each hub and its devices, and says which ones this PC uses
(«In-use by you») or somebody else does; `USE,<address>` takes one, as a click on it in the client does,
and `STOP USING,<address>` lets it go.

What is wanted is every device of the hubs except the ones the house left out (by name, since a device's
address changes with the port it is plugged into). Atalaya turns it on when something is opened on the PC
(a game first of all, before it starts, so it sees the controller), and from then on it is kept: every
little while the devices are looked at and any that dropped (the PC slept, the hub restarted) is taken
again. One somebody else uses is left to them, and said.

A client that is not running is started (through the shell, so it does not belong to this program's
task), and a hub it no longer sees but this PC used before is added back by hand. Its window is hidden
(it lives on in the tray): when the client is started, when it takes devices, the first time the agent
looks, and whenever it is left minimised (a window with no taskbar button minimises to a little bar in
a corner of the screen, on the TV). A window somebody opened from the tray is left alone.
"""

from __future__ import annotations

import contextlib
import logging
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger("atalaya-pc")

CLIENTS = ("vhui64.exe", "vhui32.exe", "vhuit64.exe")
KEEP_EVERY_SECONDS = 20.0  # how often the devices are looked at while they are kept
LOOK_EVERY_SECONDS = 60.0  # and while they are not: only to say how they are
START_SECONDS = 15.0  # a client just started gets this long to answer
OK, FAILED, ERROR = 0, 1, 2
_HUB = re.compile(r"^(\S.*?)\s*\(([^()\s]+:\d+)\)\s*$")
_DEVICE = re.compile(r"-->\s*(.*?)\s*\(([^()\s]+\.\d+)\)(.*)$")
_MINE = re.compile(r"in[- ]use by you", re.I)
_OTHER = re.compile(r"in[- ]use by:?\s*(.*?)\)?\s*$", re.I)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_PORT_PREFIX = re.compile(r"^\((?:COM|LPT)\d+\)\s*", re.I)  # «(COM3) Steam Controller Puck» once in use


@dataclass
class Device:
    address: str  # «hub.114»: the hub's name and the port
    name: str
    hub: str = ""  # the hub's «host:port»
    mine: bool = False  # this PC uses it
    other: str | None = None  # somebody else does (who, as the client says it)
    auto: bool = False  # marked Auto-Use in the client


def parse_list(text: str) -> tuple[list[dict[str, str]], list[Device]]:
    """The hubs ({name, address}) and devices of the client's LIST answer."""
    hubs: list[dict[str, str]] = []
    devices: list[Device] = []
    for line in text.splitlines():
        if "-->" in line:
            found = _DEVICE.search(line)
            if not found:
                continue
            name, address, rest = found.groups()
            other = None
            if not _MINE.search(rest):
                busy = _OTHER.search(rest)
                other = (busy.group(1).strip() or "?") if busy else None
            auto = "*" in line.split("-->", 1)[0] or rest.strip().startswith("*")
            hub = hubs[-1]["address"] if hubs else ""
            name = _PORT_PREFIX.sub("", name.strip())  # the same name in use or not: the house leaves out by name
            devices.append(Device(address, name, hub, bool(_MINE.search(rest)), other, auto))
            continue
        found = _HUB.match(line)
        if found and not line.startswith(("VirtualHere", "(Value")):
            hubs.append({"name": found.group(1).strip(), "address": found.group(2)})
    return hubs, devices


class System(Protocol):
    """What this module needs from Windows; a fake one in the tests."""

    def find_client(self) -> Path | None: ...  # vhui64.exe, running or where it is usually kept
    def running(self) -> bool: ...
    def start(self, exe: Path) -> None: ...
    def command(self, exe: Path, command: str) -> tuple[int, str]: ...  # exit code and answer
    def hide(self, minimized_only: bool = False) -> int: ...  # the client's windows hidden; how many


class VirtualHere:
    def __init__(self, system: System | None) -> None:
        self.system = system
        self.keep = True  # Atalaya's setting: take them when something is opened, and keep them
        self.skip: set[str] = set()  # devices left out, by name
        self.active = False  # something was opened since the agent started (or they were asked for)
        self.hubs: list[str] = []  # hubs this PC used, to add back when the client forgets them
        self.state: dict[str, Any] | None = None  # how they were last time they were looked at
        self.looked = float("-inf")  # when (monotonic)
        self._hidden = False  # its window was hidden once since the agent started

    def _hide(self, everything: bool) -> None:
        hide = getattr(self.system, "hide", None)
        if hide is None:
            return
        try:
            hidden = hide(minimized_only=not everything)
        except OSError as error:
            log.debug("could not hide VirtualHere's window: %s", error)
            return
        self._hidden = True
        if hidden:
            log.info("hid %d VirtualHere window(s)", hidden)

    def due(self) -> bool:
        every = KEEP_EVERY_SECONDS if self.keep and self.active else LOOK_EVERY_SECONDS
        return self.system is not None and time.monotonic() - self.looked >= every

    def _list(self, exe: Path) -> tuple[list[dict[str, str]], list[Device]] | None:
        code, text = self.system.command(exe, "LIST")  # type: ignore[union-attr]
        return parse_list(text) if code == OK else None

    def check(self, connect: bool) -> dict[str, Any] | None:
        """Look at the devices; with `connect`, start the client if it is not running and take the ones missing."""
        if self.system is None:
            return None
        self.looked = time.monotonic()
        exe = self.system.find_client()
        state: dict[str, Any] = {"client": bool(exe), "running": False, "hubs": [], "devices": [], "error": None}
        if exe is None:
            self.state = state
            return state
        started = False
        if not self.system.running():
            if not connect:
                self.state = state
                return state
            log.info("starting the VirtualHere client")
            started = True
            self.system.start(exe)
            end = time.monotonic() + START_SECONDS
            while time.monotonic() < end and not self.system.running():
                time.sleep(0.5)
        listed = None
        end = time.monotonic() + (START_SECONDS if connect else 0)
        while True:
            listed = self._list(exe)
            if listed is not None or time.monotonic() >= end:
                break
            time.sleep(1.0)
        if listed is None:
            state["error"] = "the VirtualHere client does not answer"
            self.state = state
            return state
        state["running"] = True
        hubs, devices = listed
        if connect and self.hubs and not hubs:
            for hub in self.hubs:
                log.info("adding the VirtualHere hub %s back", hub)
                self.system.command(exe, f"MANUAL HUB ADD,{hub}")
            time.sleep(2.0)
            hubs, devices = self._list(exe) or (hubs, devices)
        for hub in hubs:
            if hub["address"] not in self.hubs:
                self.hubs.append(hub["address"])
        wanted = [device for device in devices if device.name not in self.skip]
        taken: list[str] = []
        if connect:
            for device in wanted:
                if device.mine or device.other:
                    continue
                code, answer = self.system.command(exe, f"USE,{device.address}")
                if code == OK:
                    taken.append(device.name)
                else:
                    log.info("VirtualHere would not give %s: %s", device.name, answer.strip()[:120])
            if taken:
                log.info("VirtualHere: using %s", ", ".join(taken))
                hubs, devices = self._list(exe) or (hubs, devices)
                wanted = [device for device in devices if device.name not in self.skip]
        self._hide(everything=started or bool(taken) or not self._hidden)
        state |= {
            "hubs": hubs,
            "devices": [asdict(device) | {"skipped": device.name in self.skip} for device in devices],
            "wanted": len(wanted),
            "mine": sum(device.mine for device in wanted),
            "synced": bool(wanted) and all(device.mine for device in wanted),
        }
        self.state = state
        return state

    def release(self) -> dict[str, Any] | None:
        """Let go of the devices this PC uses, and stop keeping them until something is opened again."""
        self.active = False
        if self.system is None:
            return None
        exe = self.system.find_client()
        listed = self._list(exe) if exe and self.system.running() else None
        for device in listed[1] if listed else []:
            if device.mine:
                self.system.command(exe, f"STOP USING,{device.address}")  # type: ignore[arg-type]
        return self.check(connect=False)


if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    from .procs import images

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _user32.EnumWindows.argtypes = [_ENUM, wintypes.LPARAM]
    _user32.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    _user32.IsWindowVisible.argtypes = [wintypes.HWND]
    _user32.IsIconic.argtypes = [wintypes.HWND]
    _user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    _SW_HIDE = 0

    def _hidden_start() -> subprocess.STARTUPINFO:
        info = subprocess.STARTUPINFO()
        info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
        info.wShowWindow = _SW_HIDE
        return info

    def _known_places() -> list[Path]:
        places = []
        for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA", "APPDATA"):
            root = os.environ.get(variable)
            if root:
                places += [Path(root) / "VirtualHere", Path(root) / "VirtualHere Client", Path(root)]
        home = Path.home()
        places += [home / "Desktop", home / "Downloads", home / "Documents", home / "VirtualHere"]
        return places

    class WinSystem:
        def __init__(self, remember: Path | None = None) -> None:
            self.remember = remember  # where the client was last seen running

        def _running_exe(self) -> Path | None:
            for path in images().values():
                if Path(path).name.lower() in CLIENTS:
                    return Path(path)
            return None

        def find_client(self) -> Path | None:
            exe = self._running_exe()
            if exe is not None:
                if self.remember is not None:
                    with contextlib.suppress(OSError):
                        self.remember.write_text(str(exe), encoding="utf-8")
                return exe
            if self.remember is not None:
                with contextlib.suppress(OSError):
                    kept = Path(self.remember.read_text(encoding="utf-8").strip())
                    if kept.is_file():
                        return kept
            for place in _known_places():
                for name in CLIENTS:
                    if (place / name).is_file():
                        return place / name
            return None

        def running(self) -> bool:
            return self._running_exe() is not None

        def start(self, exe: Path) -> None:
            # Through the shell: what starts belongs to it, not to this program's job.
            subprocess.Popen(["explorer.exe", str(exe)], creationflags=_NO_WINDOW, close_fds=True)  # noqa: S603, S607

        def hide(self, minimized_only: bool = False) -> int:
            pids = {pid for pid, path in images().items() if Path(path).name.lower() in CLIENTS}
            if not pids:
                return 0
            found: list[int] = []

            def collect(hwnd: int, _lparam: int) -> bool:
                found.append(hwnd)
                return True

            _user32.EnumWindows(_ENUM(collect), 0)
            hidden = 0
            for hwnd in found:
                pid = wintypes.DWORD()
                _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value not in pids or not _user32.IsWindowVisible(hwnd):
                    continue
                if minimized_only and not _user32.IsIconic(hwnd):
                    continue
                _user32.ShowWindow(hwnd, _SW_HIDE)
                hidden += 1
            return hidden

        def command(self, exe: Path, command: str) -> tuple[int, str]:
            handle, name = tempfile.mkstemp(prefix="vh-", suffix=".txt")
            os.close(handle)
            out = Path(name)
            try:
                done = subprocess.run(  # noqa: S603 - the VirtualHere client, a command of this module's
                    [str(exe), "-t", command, f"-r={out}"],
                    capture_output=True,
                    timeout=20,
                    creationflags=_NO_WINDOW,
                    startupinfo=_hidden_start(),  # vhui64 is a windowed program: this one never shows
                    check=False,
                )
                raw = out.read_bytes() if out.exists() else b""
            except (OSError, subprocess.SubprocessError) as error:
                return ERROR, str(error)
            finally:
                with contextlib.suppress(OSError):
                    out.unlink()
            wide = raw.startswith((b"\xff\xfe", b"\xfe\xff"))
            text = raw.decode("utf-16") if wide else raw.decode("utf-8", "replace")
            return done.returncode, text

    def system(remember: Path | None = None) -> System | None:
        return WinSystem(remember)

else:

    def system(remember: Path | None = None) -> System | None:  # noqa: ARG001 - the same call as on Windows
        return None
