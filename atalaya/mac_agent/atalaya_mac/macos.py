"""What this program asks macOS, without starting other programs to know it.

In Game Mode (a stream filling the screen) macOS leaves everything else with very little: a `ps` or a `pmset` may take
a minute to answer. These are the calls those tools make, and they answer at once.
"""

from __future__ import annotations

import ctypes
import fcntl
import plistlib
import socket
import struct
import subprocess
from ctypes import byref, c_int, c_int64, c_long, c_size_t, c_uint32, c_void_p
from functools import cache

_KERN_PROCARGS2 = (1, 49)  # CTL_KERN, KERN_PROCARGS2
_SIOCGIFFLAGS = 0xC0206911
_IFF_UP = 0x1
_CF_SINT64 = 4
_CF_XML = 100


@cache
def _system() -> ctypes.CDLL:
    lib = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
    lib.proc_listallpids.argtypes = [c_void_p, c_int]
    lib.proc_pidpath.argtypes = [c_int, c_void_p, c_uint32]
    lib.sysctl.argtypes = [c_void_p, c_uint32, c_void_p, c_void_p, c_void_p, c_size_t]
    return lib


@cache
def _frameworks() -> tuple[ctypes.CDLL, ctypes.CDLL]:
    base = "/System/Library/Frameworks/{0}.framework/{0}"
    core, power = ctypes.CDLL(base.format("CoreFoundation")), ctypes.CDLL(base.format("IOKit"))
    power.IOPMCopyAssertionsByProcess.argtypes = [c_void_p]
    core.CFNumberCreate.argtypes, core.CFNumberCreate.restype = [c_void_p, c_int, c_void_p], c_void_p
    core.CFDictionaryGetValue.argtypes, core.CFDictionaryGetValue.restype = [c_void_p, c_void_p], c_void_p
    core.CFPropertyListCreateData.argtypes = [c_void_p, c_void_p, c_int, c_long, c_void_p]
    core.CFPropertyListCreateData.restype = c_void_p
    core.CFDataGetLength.argtypes, core.CFDataGetLength.restype = [c_void_p], c_long
    core.CFDataGetBytePtr.argtypes, core.CFDataGetBytePtr.restype = [c_void_p], c_void_p
    core.CFRelease.argtypes, core.CFRelease.restype = [c_void_p], None
    return core, power


def programs() -> dict[int, str]:
    """pid -> the program's file, of every process that can be looked at."""
    lib = _system()
    pids = (c_int * (lib.proc_listallpids(None, 0) + 256))()
    count = lib.proc_listallpids(pids, ctypes.sizeof(pids))
    if count <= 0:
        raise OSError(ctypes.get_errno(), "the processes cannot be listed")
    path, found = ctypes.create_string_buffer(4096), {}
    for pid in pids[:count]:
        if pid > 0 and lib.proc_pidpath(pid, path, len(path)) > 0:
            found[pid] = path.value.decode(errors="replace")
    return found


def arguments(pid: int) -> list[str]:
    """What a process of this user was started with, its own name first; nothing when it is gone."""
    lib, name = _system(), (c_int * 3)(*_KERN_PROCARGS2, pid)
    said = ctypes.create_string_buffer(1 << 20)
    size = c_size_t(len(said))
    if lib.sysctl(name, 3, said, byref(size), None, 0) != 0 or size.value < 4:
        return []
    raw = said.raw[: size.value]
    (count,) = struct.unpack_from("i", raw)
    rest = raw[4:].partition(b"\0")[2].lstrip(b"\0")  # after the file's own name, and what fills up to the arguments
    return [part.decode(errors="replace") for part in rest.split(b"\0")[:count]]


def keeps_screen_on(pid: int) -> bool:
    """Whether this process has asked for the screen not to go off."""
    core, power = _frameworks()
    kept, key, data = c_void_p(), None, None
    if power.IOPMCopyAssertionsByProcess(byref(kept)) != 0 or not kept:
        return False
    try:
        key = core.CFNumberCreate(None, _CF_SINT64, byref(c_int64(pid)))
        held = core.CFDictionaryGetValue(kept, key)
        data = core.CFPropertyListCreateData(None, held, _CF_XML, 0, None) if held else None
        if not data:
            return False
        said = plistlib.loads(ctypes.string_at(core.CFDataGetBytePtr(data), core.CFDataGetLength(data)))
        return any("DisplaySleep" in str(one.get("AssertType")) for one in said)
    finally:
        for one in (data, key, kept):
            if one:
                core.CFRelease(one)


def is_up(interface: str) -> bool | None:
    """Whether a network interface is on; None when there is no such one."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as any_socket:
        try:
            said = fcntl.ioctl(any_socket, _SIOCGIFFLAGS, struct.pack("16sh14x", interface.encode(), 0))
        except OSError:
            return None
    return bool(struct.unpack_from("16sH", said)[1] & _IFF_UP)


@cache
def _session() -> ctypes.CDLL:
    lib = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    lib.CGSessionCopyCurrentDictionary.argtypes, lib.CGSessionCopyCurrentDictionary.restype = [], c_void_p
    return lib


def locked() -> bool:
    """Whether the screen is locked: what is opened then plays behind the password."""
    core, _power = _frameworks()
    said = _session().CGSessionCopyCurrentDictionary()
    data = None
    if not said:
        return True  # no session on screen: another user's, or the sign-in window
    try:
        data = core.CFPropertyListCreateData(None, said, _CF_XML, 0, None)
        if not data:
            return False
        session = plistlib.loads(ctypes.string_at(core.CFDataGetBytePtr(data), core.CFDataGetLength(data)))
        return bool(session.get("CGSSessionScreenIsLocked")) or session.get("kCGSSessionOnConsoleKey") is False
    finally:
        for one in (data, said):
            if one:
                core.CFRelease(one)


def wake_screen() -> None:
    """Switch the screen on, as a key would; it goes off again by itself unless something keeps it on."""
    subprocess.Popen(  # noqa: S603 - fixed arguments
        ["/usr/bin/caffeinate", "-u", "-t", "5"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
    )


def _osascript(line: str) -> str:
    done = subprocess.run(  # noqa: S603 - fixed lines
        ["/usr/bin/osascript", "-e", line], capture_output=True, text=True, timeout=5, check=False
    )
    return done.stdout.strip()


def volume() -> int | None:
    """The Mac's volume (0 when muted); None when what it sounds through has none of its own, as many monitors."""
    try:
        said = _osascript("set s to get volume settings\nreturn (output volume of s) & (output muted of s)")
    except (OSError, subprocess.SubprocessError):
        return None
    level, _, muted = (part.strip() for part in said.partition(","))
    if not level.isdecimal():
        return None
    return 0 if muted == "true" else min(100, int(level))


def set_volume(level: int) -> None:
    _osascript(f"set volume output volume {int(level)} output muted {'false' if level else 'true'}")
