"""The mouse pointer, kept off the video while Atalaya's player is on the TV (Win32, through ctypes).

Chrome's shield says `cursor: none` and mpv is told to hide it always, but a program only redraws the pointer
when the pointer moves over it: one left still in the middle of the screen when the video comes up can stay
drawn over it. So the agent looks every couple of seconds while the player is on screen: a pointer that shows
and has not moved for a while (nobody is using the mouse) is put in the bottom-right corner of its screen.
That move is what makes the player under it hide it; and in that corner, should something there still draw
it, only its tip is on screen. Already there and still showing, it is nudged a pixel and back, once. A
pointer that moves is someone's: it is left alone until it rests again.
"""

from __future__ import annotations

import ctypes
import logging
import sys
import time
from dataclasses import dataclass
from typing import Protocol

log = logging.getLogger("atalaya-pc")

STILL_SECONDS = 3.0  # a pointer that has not moved this long is nobody's

Point = tuple[int, int]


@dataclass
class Look:
    at: Point  # where the pointer is
    shown: bool  # whether anything draws it now
    corner: Point  # the bottom-right corner of the screen it is on


class Api(Protocol):
    """What this module needs from Windows; a fake one in the tests."""

    def look(self) -> Look | None: ...  # None when Windows does not say (the screen locked, a UAC prompt)

    def put(self, at: Point) -> None: ...


class Keeper:
    """Decides, look after look, where the pointer has to go (nowhere, mostly)."""

    def __init__(self, still_seconds: float = STILL_SECONDS) -> None:
        self.still_seconds = still_seconds
        self._last: Point | None = None
        self._since = 0.0
        self._nudged = False

    def steps(self, now: float, look: Look) -> list[Point]:
        """The places to put the pointer through now, in order: none to leave it where it is."""
        if look.at != self._last:  # it moved: someone is using the mouse, or it just arrived
            self._last, self._since, self._nudged = look.at, now, False
        if not look.shown:
            return []
        if look.at != look.corner:
            if now - self._since < self.still_seconds:
                return []
            self._last, self._since, self._nudged = look.corner, now, False  # its own move is nobody's
            return [look.corner]
        if self._nudged:
            return []
        self._nudged = True
        x, y = look.corner
        return [(x - 1, y), look.corner]


def keep(keeper: Keeper, api: Api) -> bool:
    """Look at the pointer once and put it away if it shows over the player; True when it was moved."""
    look = api.look()
    if look is None:
        return False
    steps = keeper.steps(time.monotonic(), look)
    for at in steps:
        api.put(at)
    if steps:
        log.info("the pointer showed over the player at %s: put in the corner", look.at)
    return bool(steps)


# --- Windows itself -------------------------------------------------------------------------------

if sys.platform == "win32":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _CURSOR_SHOWING = 0x00000001
    _MONITOR_DEFAULTTONEAREST = 2

    class _CURSORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("flags", wintypes.DWORD),
            ("hCursor", wintypes.HANDLE),
            ("ptScreenPos", wintypes.POINT),
        ]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [
            ("cbSize", wintypes.DWORD),
            ("rcMonitor", wintypes.RECT),
            ("rcWork", wintypes.RECT),
            ("dwFlags", wintypes.DWORD),
        ]

    _user32.GetCursorInfo.argtypes = [ctypes.POINTER(_CURSORINFO)]
    _user32.GetCursorInfo.restype = wintypes.BOOL
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = wintypes.BOOL
    _user32.SetCursorPos.argtypes = [ctypes.c_int, ctypes.c_int]
    _user32.SetCursorPos.restype = wintypes.BOOL
    _user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
    _user32.MonitorFromPoint.restype = wintypes.HANDLE
    _user32.GetMonitorInfoW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_MONITORINFO)]
    _user32.GetMonitorInfoW.restype = wintypes.BOOL

    class WinApi:
        def look(self) -> Look | None:
            info = _CURSORINFO()
            info.cbSize = ctypes.sizeof(_CURSORINFO)
            at = wintypes.POINT()
            # The position from GetCursorPos: in the same pixels as SetCursorPos and the monitor's corners.
            if not _user32.GetCursorInfo(ctypes.byref(info)) or not _user32.GetCursorPos(ctypes.byref(at)):
                return None
            monitor = _user32.MonitorFromPoint(at, _MONITOR_DEFAULTTONEAREST)
            screen = _MONITORINFO()
            screen.cbSize = ctypes.sizeof(_MONITORINFO)
            if not monitor or not _user32.GetMonitorInfoW(monitor, ctypes.byref(screen)):
                return None
            # Hidden by the program under it (Chrome's `cursor: none`, mpv) it shows with no picture at all.
            shown = bool(info.flags & _CURSOR_SHOWING) and bool(info.hCursor)
            corner = (screen.rcMonitor.right - 1, screen.rcMonitor.bottom - 1)
            return Look((at.x, at.y), shown, corner)

        def put(self, at: Point) -> None:
            _user32.SetCursorPos(*at)

    def api() -> Api | None:
        return WinApi()

else:

    def api() -> Api | None:
        return None  # only Windows' pointer is looked after
