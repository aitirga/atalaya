"""The windows on screen: put them away and back exactly as they were (Win32, through ctypes).

A stash is the list of the top-level windows a person would call «open» (visible, with a title,
not a tool window, not hidden by the shell), top first, each with its placement: where it is,
its size, and whether it is maximised or minimised. They are minimised without being activated,
and the stash is written to a file, so a restart of this program does not lose them.

Restoring goes from the bottom of the pile to the top: each window gets its placement back and is
raised, so the pile ends up in its old order, and the one that had the focus gets it again.
Windows only lets a program take the focus when it was the last to get input; tapping Alt first
(as if it had been pressed here) is the usual way in. A window closed meanwhile is skipped, and so
is one whose handle now belongs to another program.
"""

from __future__ import annotations

import ctypes
import json
import logging
import sys
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from typing import Any, Protocol

log = logging.getLogger("atalaya-pc")

# Windows of the shell itself, never put away: the desktop, the taskbars, the start menu.
SHELL_CLASSES = frozenset(
    {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "Windows.UI.Core.CoreWindow",
        "NotifyIconOverflowWindow",
        "TopLevelWindowForOverflowXamlIsland",
        "XamlExplorerHostIslandWindow",
    }
)
SW_SHOWNORMAL, SW_SHOWMINIMIZED, SW_SHOWMAXIMIZED, SW_SHOWNOACTIVATE, SW_SHOWMINNOACTIVE = 1, 2, 3, 4, 7
SETTLED = 2  # looks in a row on the primary display: a window still opening may yet go where it was last time
Rect = tuple[int, int, int, int]  # left, top, right, bottom


@dataclass
class Window:
    hwnd: int
    pid: int
    title: str
    cls: str
    show: int  # SW_SHOWNORMAL, SW_SHOWMINIMIZED or SW_SHOWMAXIMIZED, as GetWindowPlacement says
    flags: int = 0
    min_pos: tuple[int, int] = (0, 0)
    max_pos: tuple[int, int] = (0, 0)
    normal: tuple[int, int, int, int] = (0, 0, 0, 0)  # left, top, right, bottom when not maximised

    @property
    def minimized(self) -> bool:
        return self.show in (SW_SHOWMINIMIZED, SW_SHOWMINNOACTIVE)


@dataclass
class Stash:
    windows: list[Window] = field(default_factory=list)  # top of the pile first
    focus: int = 0  # the window that had the focus

    def to_json(self) -> dict[str, Any]:
        return {"windows": [asdict(window) for window in self.windows], "focus": self.focus}

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> Stash:
        windows = []
        for raw in data.get("windows") or []:
            raw = dict(raw)
            raw["min_pos"], raw["max_pos"] = tuple(raw.get("min_pos") or (0, 0)), tuple(raw.get("max_pos") or (0, 0))
            raw["normal"] = tuple(raw.get("normal") or (0, 0, 0, 0))
            windows.append(Window(**raw))
        return cls(windows, int(data.get("focus") or 0))


@dataclass
class Monitor:
    full: Rect
    work: Rect  # without the taskbar
    primary: bool


class Api(Protocol):
    """What this module needs from Windows; a fake one in the tests."""

    def windows(self) -> list[Window]: ...  # every top-level window, top of the pile first
    def visible(self, hwnd: int) -> bool: ...
    def eligible(self, hwnd: int) -> bool: ...  # not owned, not a tool window, not cloaked
    def exists(self, hwnd: int) -> bool: ...
    def pid(self, hwnd: int) -> int: ...
    def foreground(self) -> int: ...
    def minimize(self, hwnd: int) -> None: ...
    def place(self, window: Window) -> None: ...
    def raise_(self, hwnd: int) -> None: ...
    def focus(self, hwnd: int) -> None: ...
    def windows_of(self, pids: set[int]) -> list[int]: ...  # the visible windows of these processes, top first
    def monitor(self, rect: Rect | None) -> Monitor | None: ...  # where that is (None: the primary one), if anywhere


def on_screen(api: Api, skip_pids: set[int] = frozenset()) -> list[Window]:
    """The windows a person would call open, top first; those of `skip_pids` (Atalaya's Chrome) left out."""
    return [
        window
        for window in api.windows()
        if window.title.strip()
        and window.cls not in SHELL_CLASSES
        and window.pid not in skip_pids
        and api.visible(window.hwnd)
        and api.eligible(window.hwnd)
    ]


def stash(api: Api, skip_pids: set[int] = frozenset()) -> Stash:
    """Remember what is on screen and minimise it, without activating anything."""
    kept = Stash(on_screen(api, skip_pids), api.foreground())
    for window in kept.windows:
        if not window.minimized:
            api.minimize(window.hwnd)
    log.info("put away %d windows", sum(not window.minimized for window in kept.windows))
    return kept


def gather(api: Api, settled: dict[int, int], skip_pids: set[int], only: set[int] | None = None) -> int:
    """Bring to the primary display the windows on another one, as they are and without the focus. Each of them
    once (`settled` keeps which), so one that somebody takes back stays there. Returns how many."""
    main, moved = api.monitor(None), 0
    if main is None:
        return 0
    for window in on_screen(api, skip_pids):
        if settled.get(window.hwnd, 0) >= SETTLED or (only is not None and window.pid not in only):
            continue
        there = api.monitor(window.normal)
        if there is None:  # kept out of every screen on purpose
            continue
        if there.primary:
            settled[window.hwnd] = settled.get(window.hwnd, 0) + 1
            continue
        settled[window.hwnd] = SETTLED
        left, top, right, bottom = main.full if window.normal == there.full else main.work
        width = min(window.normal[2] - window.normal[0], right - left)
        height = min(window.normal[3] - window.normal[1], bottom - top)
        x, y = left + (right - left - width) // 2, top + (bottom - top - height) // 2
        placed = replace(window, normal=(x, y, x + width, y + height))
        if not window.minimized:
            api.place(replace(placed, show=SW_SHOWNOACTIVATE))
        if window.show != SW_SHOWNORMAL:  # minimised stays so; maximised, again but on this display
            api.place(placed)
        moved += 1
    return moved


def to_front(api: Api, ours: set[int]) -> str | None:
    """Put the player's window (of `ours`) in front again when something else is; say what that was.

    A game or Steam that takes the screen back after the video opened left its picture hidden while
    its sound played. What covers it is minimised like the windows put away on opening (taskbar and
    desktop excepted), so «back as it was» does not bring it over the video by surprise.
    """
    mine = api.windows_of(ours)
    if not mine:
        return None
    front = api.foreground()
    if front and api.pid(front) in ours:
        return None
    covering = next((w for w in api.windows() if w.hwnd == front), None) if front else None
    if covering is not None and covering.cls not in SHELL_CLASSES and covering.title.strip() and api.eligible(front):
        api.minimize(front)
    api.focus(mine[0])
    return f"«{covering.title}» ({covering.cls})" if covering is not None else "no window"


def pile(api: Api) -> list[dict[str, Any]]:
    """The windows on screen, top first, and which has the focus: what covered the video, for diagnose."""
    front = api.foreground()
    return [
        {"title": w.title[:80], "cls": w.cls, "pid": w.pid, "minimized": w.minimized, "focus": w.hwnd == front}
        for w in on_screen(api)
    ][:20]


def merge(older: Stash | None, newer: Stash) -> Stash:
    """Put away again while something is already put away: the first stash is what goes back.

    Windows opened in between (and put away now) go back too, above the old ones."""
    if older is None or not older.windows:
        return newer
    known = {window.hwnd for window in older.windows}
    fresh = [window for window in newer.windows if window.hwnd not in known]
    return Stash(fresh + older.windows, older.focus)


def restore(api: Api, kept: Stash) -> int:
    """Put the windows back where they were, in their order, and give the focus back. Returns how many."""
    back = 0
    for window in reversed(kept.windows):  # bottom of the pile first: each one goes over the ones before
        if not api.exists(window.hwnd) or api.pid(window.hwnd) != window.pid:
            continue
        api.place(window)
        if not window.minimized:
            api.raise_(window.hwnd)
        back += 1
    focus = next((w for w in kept.windows if w.hwnd == kept.focus and not w.minimized), None)
    focus = focus or next((w for w in kept.windows if not w.minimized and api.exists(w.hwnd)), None)
    if focus is not None and api.exists(focus.hwnd):
        api.focus(focus.hwnd)
    log.info("put back %d windows", back)
    return back


class StashFile:
    """The stash on disk, so that a restart does not forget what was put away."""

    def __init__(self, path: Path) -> None:
        self.path = path

    def load(self) -> Stash | None:
        try:
            return Stash.from_json(json.loads(self.path.read_text()))
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError) as error:
            log.warning("could not read %s: %s", self.path, error)
            return None

    def save(self, kept: Stash | None) -> None:
        try:
            if kept is None or not kept.windows:
                self.path.unlink(missing_ok=True)
            else:
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self.path.write_text(json.dumps(kept.to_json()))
        except OSError as error:
            log.warning("could not write %s: %s", self.path, error)


# --- Windows itself -------------------------------------------------------------------------------

if sys.platform == "win32":
    from ctypes import wintypes

    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _dwmapi = ctypes.WinDLL("dwmapi")
    _kernel32 = ctypes.WinDLL("kernel32")

    class _POINT(ctypes.Structure):
        _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]

    class _RECT(ctypes.Structure):
        _fields_ = [
            ("left", wintypes.LONG),
            ("top", wintypes.LONG),
            ("right", wintypes.LONG),
            ("bottom", wintypes.LONG),
        ]

    class _WINDOWPLACEMENT(ctypes.Structure):
        _fields_ = [
            ("length", wintypes.UINT),
            ("flags", wintypes.UINT),
            ("showCmd", wintypes.UINT),
            ("ptMinPosition", _POINT),
            ("ptMaxPosition", _POINT),
            ("rcNormalPosition", _RECT),
        ]

    class _MONITORINFO(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("full", _RECT), ("work", _RECT), ("flags", wintypes.DWORD)]

    _user32.MonitorFromRect.restype = wintypes.HMONITOR
    _user32.MonitorFromRect.argtypes = [ctypes.POINTER(_RECT), wintypes.DWORD]
    _user32.MonitorFromPoint.restype = wintypes.HMONITOR
    _user32.MonitorFromPoint.argtypes = [_POINT, wintypes.DWORD]
    _user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MONITORINFO)]

    _ENUM = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    _GW_OWNER = 4
    _GWL_EXSTYLE = -20
    _WS_EX_TOOLWINDOW = 0x00000080
    _WS_EX_APPWINDOW = 0x00040000
    _DWMWA_CLOAKED = 14
    _HWND_TOP, _HWND_TOPMOST, _HWND_NOTOPMOST = 0, -1, -2
    _SWP_NOMOVE, _SWP_NOSIZE, _SWP_NOACTIVATE = 0x0002, 0x0001, 0x0010
    _VK_MENU, _KEYEVENTF_KEYUP = 0x12, 0x0002
    _SW_RESTORE = 9

    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.GetWindow.restype = wintypes.HWND
    _user32.GetForegroundWindow.restype = wintypes.HWND
    # HWND_TOPMOST is -1: it has to reach Windows as a whole handle, not a 32-bit int.
    _user32.SetWindowPos.argtypes = [
        wintypes.HWND,
        wintypes.HWND,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.c_int,
        wintypes.UINT,
    ]

    class WinApi:
        def windows(self) -> list[Window]:
            found: list[int] = []

            def collect(hwnd: int, _lparam: int) -> bool:
                found.append(hwnd)
                return True

            _user32.EnumWindows(_ENUM(collect), 0)  # in z-order, top first
            windows = []
            for hwnd in found:
                if not _user32.IsWindowVisible(hwnd):
                    continue
                length = _user32.GetWindowTextLengthW(hwnd)
                if length <= 0:
                    continue
                title = ctypes.create_unicode_buffer(length + 1)
                _user32.GetWindowTextW(hwnd, title, length + 1)
                cls = ctypes.create_unicode_buffer(256)
                _user32.GetClassNameW(hwnd, cls, 256)
                placement = _WINDOWPLACEMENT()
                placement.length = ctypes.sizeof(_WINDOWPLACEMENT)
                _user32.GetWindowPlacement(hwnd, ctypes.byref(placement))
                rect = placement.rcNormalPosition
                windows.append(
                    Window(
                        hwnd=int(hwnd),
                        pid=self.pid(hwnd),
                        title=title.value,
                        cls=cls.value,
                        show=int(placement.showCmd),
                        flags=int(placement.flags),
                        min_pos=(placement.ptMinPosition.x, placement.ptMinPosition.y),
                        max_pos=(placement.ptMaxPosition.x, placement.ptMaxPosition.y),
                        normal=(rect.left, rect.top, rect.right, rect.bottom),
                    )
                )
            return windows

        def visible(self, hwnd: int) -> bool:
            return bool(_user32.IsWindowVisible(hwnd))

        def eligible(self, hwnd: int) -> bool:
            style = _user32.GetWindowLongW(hwnd, _GWL_EXSTYLE)
            if style & _WS_EX_TOOLWINDOW:
                return False
            if _user32.GetWindow(hwnd, _GW_OWNER) and not style & _WS_EX_APPWINDOW:
                return False
            cloaked = wintypes.DWORD()
            _dwmapi.DwmGetWindowAttribute(hwnd, _DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
            return not cloaked.value  # a window of another virtual desktop, or a suspended Store app

        def exists(self, hwnd: int) -> bool:
            return bool(_user32.IsWindow(hwnd))

        def pid(self, hwnd: int) -> int:
            pid = wintypes.DWORD()
            _user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            return int(pid.value)

        def foreground(self) -> int:
            return int(_user32.GetForegroundWindow() or 0)

        def minimize(self, hwnd: int) -> None:
            _user32.ShowWindow(hwnd, SW_SHOWMINNOACTIVE)

        def place(self, window: Window) -> None:
            placement = _WINDOWPLACEMENT()
            placement.length = ctypes.sizeof(_WINDOWPLACEMENT)
            placement.flags = window.flags
            # A window that was minimised stays so, without taking the focus.
            placement.showCmd = SW_SHOWMINNOACTIVE if window.minimized else window.show
            placement.ptMinPosition = _POINT(*window.min_pos)
            placement.ptMaxPosition = _POINT(*window.max_pos)
            placement.rcNormalPosition = _RECT(*window.normal)
            _user32.SetWindowPlacement(window.hwnd, ctypes.byref(placement))

        def monitor(self, rect: Rect | None) -> Monitor | None:
            if rect is None:
                handle = _user32.MonitorFromPoint(_POINT(0, 0), 1)  # MONITOR_DEFAULTTOPRIMARY
            else:
                handle = _user32.MonitorFromRect(ctypes.byref(_RECT(*rect)), 0)  # MONITOR_DEFAULTTONULL
            info = _MONITORINFO()
            info.size = ctypes.sizeof(_MONITORINFO)
            if not handle or not _user32.GetMonitorInfoW(handle, ctypes.byref(info)):
                return None
            full, work = ((r.left, r.top, r.right, r.bottom) for r in (info.full, info.work))
            return Monitor(full, work, bool(info.flags & 1))

        def raise_(self, hwnd: int) -> None:
            _user32.SetWindowPos(hwnd, _HWND_TOP, 0, 0, 0, 0, _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)

        def topmost(self, hwnd: int, on: bool) -> None:
            """Keep the window over every other (Chrome's, while its twin gets ready behind it), or stop."""
            after = _HWND_TOPMOST if on else _HWND_NOTOPMOST
            _user32.SetWindowPos(hwnd, after, 0, 0, 0, 0, _SWP_NOMOVE | _SWP_NOSIZE | _SWP_NOACTIVATE)

        def focus(self, hwnd: int) -> None:
            if _user32.IsIconic(hwnd):
                _user32.ShowWindow(hwnd, _SW_RESTORE)
            # Windows gives the focus only to the program that got the last input: an Alt tap first.
            _user32.keybd_event(_VK_MENU, 0, 0, 0)
            _user32.keybd_event(_VK_MENU, 0, _KEYEVENTF_KEYUP, 0)
            _user32.SetForegroundWindow(hwnd)

        def windows_of(self, pids: set[int]) -> list[int]:
            """The visible top-level windows of these processes (Chrome's), top first."""
            return [w.hwnd for w in self.windows() if w.pid in pids and self.eligible(w.hwnd)]

    def api() -> Api:
        return WinApi()

else:

    def api() -> Api:
        raise OSError("the windows on screen can only be driven on Windows")
