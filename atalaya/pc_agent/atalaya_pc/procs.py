"""The programs running on this PC and where each one's file is (Win32, through ctypes)."""

from __future__ import annotations

import ctypes
import sys

if sys.platform == "win32":
    from ctypes import wintypes

    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _psapi = ctypes.WinDLL("psapi")
    _QUERY = 0x1000  # PROCESS_QUERY_LIMITED_INFORMATION
    _kernel32.OpenProcess.restype = wintypes.HANDLE

    def image(pid: int) -> str | None:
        """The file a process runs, None when it cannot be read (gone, or another user's)."""
        handle = _kernel32.OpenProcess(_QUERY, False, pid)
        if not handle:
            return None
        try:
            size = wintypes.DWORD(1024)
            buffer = ctypes.create_unicode_buffer(size.value)
            if _kernel32.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return buffer.value
            return None
        finally:
            _kernel32.CloseHandle(handle)

    def images() -> dict[int, str]:
        """pid -> the file it runs, for every process this user can look at."""
        pids = (wintypes.DWORD * 4096)()
        needed = wintypes.DWORD()
        if not _psapi.EnumProcesses(ctypes.byref(pids), ctypes.sizeof(pids), ctypes.byref(needed)):
            return {}
        found = {}
        for pid in list(pids)[: needed.value // ctypes.sizeof(wintypes.DWORD)]:
            path = image(pid) if pid else None
            if path:
                found[int(pid)] = path
        return found

else:

    def images() -> dict[int, str]:
        return {}
