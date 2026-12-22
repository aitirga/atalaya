"""Lossless Scaling 3.3 on Windows. Capture the player's finished picture with WGC.

Used for videos (the player's window) and for games played on a Mac (mac_play.py), each with its own profile.

LS has one settings file per Windows user. Start a private instance with a single
frame-generation-only profile and put the original file back as soon as LS reads it.
Never toggle or close a copy the user already had running.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import os
import subprocess
import sys
from collections.abc import Awaitable, Callable
from pathlib import Path

from . import desktop, steam

log = logging.getLogger("atalaya-pc")
# Foreground player HWND and actual video frames per second (including playback speed).
Sample = Callable[[], Awaitable[tuple[int, float] | None]]


# What each mode scales with, besides generating frames up to the screen's rate: «smooth» leaves the game's
# picture alone; «retro» is for old games that only draw a small window, enlarged by LS1 to the whole screen.
GAME_MODES = {"smooth": "Off", "retro": "LS1"}


def profile(hz: int, mode: str = "smooth") -> bytes:
    # LS 3.3 retains the LSFG3 names for adaptive mode and target with LSFG 4.
    return f"""<Settings>
  <MinimizeToTray>true</MinimizeToTray>
  <Hotkey>F24</Hotkey><HotkeyModifierKeys>Alt Control</HotkeyModifierKeys>
  <GameProfiles><Profile>
    <Title>Default</Title><ScalingType>{GAME_MODES[mode]}</ScalingType>
    <FrameGeneration>LSFG4</FrameGeneration><LSFG3Mode1>ADAPTIVE</LSFG3Mode1>
    <LSFG3Target>{hz}</LSFG3Target><CaptureApi>WGC</CaptureApi>
    <HdrSupport>true</HdrSupport><DrawFps>false</DrawFps><ClipCursor>false</ClipCursor>
  </Profile></GameProfiles>
</Settings>""".encode()


@contextlib.contextmanager
def temporary_profile(path: Path, hz: int, mode: str = "smooth"):
    path.parent.mkdir(parents=True, exist_ok=True)
    backup = path.with_name("Settings.atalaya-backup")
    incoming = path.with_name("Settings.atalaya-new")
    # Keep a recoverable original even if Windows shuts down in the middle of startup.
    if backup.exists():
        backup.replace(path)
    incoming.write_bytes(profile(hz, mode))
    original = path.exists()
    if original:
        path.rename(backup)
    try:
        incoming.replace(path)
        yield
    finally:
        if original:
            backup.replace(path)
        else:
            path.unlink(missing_ok=True)
        incoming.unlink(missing_ok=True)


def installed(system: steam.System | None) -> Path | None:
    root = system.root() if system else None
    if root:
        for folder in steam.libraries(root):
            exe = folder / "steamapps/common/Lossless Scaling/LosslessScaling.exe"
            if exe.is_file():
                return exe
    return None


def refresh_rate() -> int:
    # The TV is the primary screen of the Atalaya desktop.
    user, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    user.GetDC.restype = ctypes.c_void_p
    dc = ctypes.c_void_p(user.GetDC(None))
    try:
        hz = gdi.GetDeviceCaps(dc, 116)  # VREFRESH
        return hz + 1 if hz in (59, 119, 239) else hz if 24 <= hz <= 480 else 60
    finally:
        user.ReleaseDC(None, dc)


def trigger() -> None:
    # A dedicated shortcut for the transient profile. Never press the user's toggle on exit.
    user = ctypes.windll.user32
    if any(user.GetAsyncKeyState(key) & 0x8000 for key in (16, 17, 18, 91, 92)):
        raise OSError("modifier held")
    for key in (17, 18, 135):  # Ctrl + Alt + F24
        user.keybd_event(key, 0, 0, 0)
    for key in (135, 18, 17):
        user.keybd_event(key, 0, 2, 0)


class Lossless:
    def __init__(self, system: steam.System | None, api: desktop.Api | None):
        self.system = system
        self.api = api
        self.process: subprocess.Popen | None = None
        self.status = "off"
        self.hz = 0
        self.mode = "smooth"  # one of GAME_MODES
        self.target: int | None = None

    def overlay(self) -> bool:
        if not self.process or self.process.poll() is not None or not self.api:
            return False
        # The render window has no title. The tray window alone is not evidence of capture.
        hwnd = ctypes.windll.user32.FindWindowW("LosslessScaling", None)
        return bool(hwnd and self.api.pid(hwnd) == self.process.pid and self.api.visible(hwnd))

    async def start(self, hwnd: int) -> None:
        exe = await asyncio.to_thread(installed, self.system)
        if not exe or not self.system or not self.api or sys.platform != "win32":
            self.status = "missing"
            return
        if await asyncio.to_thread(self.system.processes_in, str(exe.parent)):
            self.status = "busy"
            return
        if self.api.foreground() != hwnd:
            self.status = "waiting"
            return
        settings = Path(os.environ["LOCALAPPDATA"]) / "Lossless Scaling/Settings.xml"
        self.status = "starting"
        with temporary_profile(settings, self.hz, self.mode):
            try:
                self.process = subprocess.Popen([exe, "-StartMinimized"], cwd=exe.parent)  # noqa: S603
                # LS expands the minimal XML several times during WPF startup. Allow the
                # tray and shortcuts to initialise and verify LSFG 4 before pressing one.
                await asyncio.sleep(2)
                for _ in range(30):
                    if self.process.poll() is not None:
                        raise OSError("Lossless Scaling exited")
                    data = settings.read_bytes()
                    if b"</Settings>" in data and b"<SetupPhase>" in data:
                        break
                    await asyncio.sleep(0.1)
                else:
                    raise OSError("Lossless Scaling did not load the profile")
                if b"<FrameGeneration>LSFG4</FrameGeneration>" not in data:
                    self.status = "missing"
                    return
                if self.api.foreground() != hwnd:
                    self.status = "waiting"
                    return
                trigger()
                for _ in range(40):
                    await asyncio.sleep(0.1)
                    if self.api.foreground() != hwnd:
                        self.status = "waiting"
                        return
                    if self.overlay():
                        self.status = "active"
                        self.target = hwnd
                        return
                raise OSError("no Lossless Scaling output")
            finally:
                # A cancelled launch must stop writing before the settings are restored.
                if self.status != "active":
                    self.stop()

    def stop(self) -> None:
        self.target = None
        if self.process is not None:
            if self.process.poll() is None:
                self.process.terminate()
            self.process = None

    async def reconcile(self, video: tuple[int, float] | None) -> None:
        if not video:
            self.stop()
            self.status = "waiting"
            return
        hwnd, fps = video
        hz = refresh_rate()
        native = fps >= hz * 0.95
        if native or self.target != hwnd or self.hz != hz or not self.overlay():
            self.stop()
        self.hz = hz
        if native:
            self.status = "native"
        elif self.target is None:
            await self.start(hwnd)

    async def watch(self, sample: Sample, tries: int | None = None) -> None:
        """One owner for startup, monitoring and teardown, including a cancelled startup.

        With `tries`, it gives up after failing that many times: starting over again and again would take
        the focus from a game that cannot be captured."""
        self.status = "waiting"
        failed = 0
        try:
            while True:
                try:
                    async with asyncio.timeout(3):
                        video = await sample()
                    await self.reconcile(video)
                except (OSError, TimeoutError) as error:
                    log.info("LSFG: %s", error)
                    self.stop()
                    failed += 1
                    if tries is not None and failed >= tries:
                        return
                    # A game's window may have only just come up: it has not failed until the last try.
                    self.status = "failed" if tries is None else "waiting"
                    await asyncio.sleep(15)
                    continue
                await asyncio.sleep(15 if self.status in ("busy", "missing") else 1)
        finally:
            self.stop()
            self.status = "failed" if tries is not None and failed >= tries else "off"
