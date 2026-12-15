"""Putting the PC to sleep, and whether it can be woken from the network (Wake-on-LAN).

Sleep is Windows' own (S3, «Suspender»), never hibernation, with the devices allowed to wake it left
allowed: the network card's magic packet is one, which is how Atalaya switches it on again (through
Home Assistant's wake_on_lan, at the MAC addresses this PC reported).

Whether that can work is read here, for Atalaya to say what is missing: a card on a cable (a magic
packet almost never wakes a PC over Wi-Fi), Windows allowing that card to wake the PC (Device
Manager › the card › Power Management, which `powercfg /devicequery wake_armed` lists) and the card
waking on a magic packet (its advanced properties). Switched off altogether, the PC also needs
Wake-on-LAN in its BIOS, which nothing here can read.

Everything is Windows only and fails softly: an answer it cannot read is None, never an error that
would keep the agent from connecting.
"""

from __future__ import annotations

import ctypes
import json
import logging
import subprocess
import sys
from typing import Any
from uuid import UUID

log = logging.getLogger("atalaya-pc")

_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
REPORT_SECONDS = 30.0
MAX_CARDS = 6
# winnt.h's SYSTEM_POWER_CAPABILITIES, read by offset: SystemS3 and AoAc (Modern Standby) are BOOLEANs.
_S3, _AOAC = 5, 20
_ERROR_NOT_ALL_ASSIGNED = 1300

# The physical network cards, as JSON: whether each is up, on a cable, allowed to wake the PC and set
# to wake on a magic packet. Get-NetAdapterPowerManagement may need an administrator: «magic» is then read
# from the driver's own settings in the registry, which any user can read, as are the power savings that
# can drop the cable's link while the PC sleeps (and with it the magic packet).
REPORT_SCRIPT = r"""
$ErrorActionPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$armed = @(powercfg /devicequery wake_armed | ForEach-Object { $_.Trim() } | Where-Object { $_ })
$class = 'HKLM:\SYSTEM\CurrentControlSet\Control\Class\{4d36e972-e325-11ce-bfc1-08002be10318}'
$drivers = @(Get-ChildItem $class | ForEach-Object { Get-ItemProperty $_.PSPath })
$cards = @(Get-NetAdapter -Physical | ForEach-Object {
  $pm = Get-NetAdapterPowerManagement -Name $_.Name
  $guid = $_.InterfaceGuid
  $driver = $drivers | Where-Object { $_.NetCfgInstanceId -eq $guid } | Select-Object -First 1
  $wol = if ($driver) { $driver.'*WakeOnMagicPacket' } else { $null }
  $saving = @('*EEE', 'EEE', 'AdvancedEEE', 'EnableGreenEthernet', 'PowerSavingMode', 'GigaLite', 'EnableGigaLite' |
    Where-Object { $driver -and [string]$driver.$_ -eq '1' })
  $magic = if ($pm) { [string]$pm.WakeOnMagicPacket } elseif ($null -ne $wol) { "$wol" } else { $null }
  [pscustomobject]@{
    name = $_.InterfaceDescription
    mac = $_.MacAddress
    up = ($_.Status -eq 'Up')
    wired = ($_.PhysicalMediaType -eq '802.3')
    magic = $magic
    armed = ($armed -contains $_.InterfaceDescription)
    saving = $saving
  }
})
ConvertTo-Json -InputObject $cards -Compress
"""


# GUID_SESSION_DISPLAY_STATUS, sent to applications in the interactive user's session.
_DISPLAY = UUID("2b84c20e-ad23-4ddf-93db-05ffbd7efca5").bytes_le
_POWER_SETTING_CHANGE = 0x8013
_NOTIFY_CALLBACK = 2


class _DisplaySetting(ctypes.Structure):
    """POWERBROADCAST_SETTING carrying one MONITOR_DISPLAY_STATE DWORD."""

    _fields_ = [("guid", ctypes.c_ubyte * 16), ("size", ctypes.c_uint32), ("value", ctypes.c_uint32)]


class Display:
    """The last Windows display power notification, including the initial value on registration."""

    def __init__(self) -> None:
        self.state: str | None = None
        self._handle = ctypes.c_void_p()

    def _changed(self, _context, event, setting) -> int:
        if event == _POWER_SETTING_CHANGE and setting:
            info = setting.contents
            if bytes(info.guid) == _DISPLAY and info.size == 4:
                self.state = {0: "off", 1: "on", 2: "dim"}.get(info.value)
        return 0

    def start(self) -> None:
        if sys.platform != "win32":
            return
        try:
            callback = ctypes.WINFUNCTYPE(
                ctypes.c_uint32, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_DisplaySetting)
            )

            class Subscription(ctypes.Structure):
                _fields_ = [("callback", callback), ("context", ctypes.c_void_p)]

            self._subscription = Subscription(callback(self._changed), None)  # keep the native callback alive
            self._power = ctypes.WinDLL("powrprof")
            register = self._power.PowerSettingRegisterNotification
            register.argtypes = [ctypes.c_void_p, ctypes.c_uint32, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)]
            register.restype = ctypes.c_uint32
            guid = (ctypes.c_ubyte * 16).from_buffer_copy(_DISPLAY)
            result = register(guid, _NOTIFY_CALLBACK, ctypes.byref(self._subscription), ctypes.byref(self._handle))
            if result:
                log.warning("could not watch the Windows display: %s", result)
        except (AttributeError, OSError, ctypes.ArgumentError) as error:
            log.warning("could not watch the Windows display: %s", error)

    def close(self) -> None:
        if self._handle.value:
            self._power.PowerSettingUnregisterNotification(self._handle)
            self._handle.value = None


def wake_display() -> bool:
    """Reset the Windows display timer once, without changing the power plan or moving the mouse."""
    if sys.platform != "win32":
        return False
    try:
        return bool(ctypes.windll.kernel32.SetThreadExecutionState(0x00000002))  # ES_DISPLAY_REQUIRED
    except OSError:
        return False


def sleep_kind() -> str | None:
    """«s3» when the PC can sleep, «modern» with Modern Standby alone, «none» without either; None unread."""
    if sys.platform != "win32":
        return None
    try:
        powrprof = ctypes.WinDLL("powrprof")
        powrprof.GetPwrCapabilities.argtypes = [ctypes.c_void_p]
        powrprof.GetPwrCapabilities.restype = ctypes.c_ubyte
        caps = (ctypes.c_ubyte * 256)()  # the structure is smaller: room to spare
        if not powrprof.GetPwrCapabilities(ctypes.byref(caps)):
            return None
    except Exception as error:  # noqa: BLE001 - an answer it cannot read is None
        log.info("could not read how this PC sleeps: %s", error)
        return None
    if caps[_S3]:
        return "s3"
    return "modern" if caps[_AOAC] else "none"


def idle_minutes() -> int | None:
    """Whole minutes since the last key or mouse movement on this PC (GetLastInputInfo); None off Windows.

    A gamepad does not count (XInput is not input to Windows): a game running says it is in use instead.
    Windows' tick count goes on while it sleeps, so just after waking this is the time since before it slept:
    Atalaya counts from when the agent connected, too."""
    if sys.platform != "win32":
        return None
    from ctypes import wintypes  # noqa: PLC0415

    class LastInput(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]

    info = LastInput(ctypes.sizeof(LastInput), 0)
    try:
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(info)):
            return None
        now = ctypes.windll.kernel32.GetTickCount() & 0xFFFFFFFF
    except OSError:
        return None
    return ((now - info.dwTime) & 0xFFFFFFFF) // 60_000


def can_sleep() -> None:
    """Raise OSError when this PC cannot be put to sleep from here."""
    if sys.platform != "win32":
        raise OSError("only a Windows PC can be put to sleep")
    if sleep_kind() == "none":
        raise OSError("Windows says this PC cannot sleep")


def _allow_shutdown() -> None:
    """Enable the shutdown privilege in this program's token: a user holds it, disabled, and sleeping needs it."""
    from ctypes import wintypes  # noqa: PLC0415

    class Luid(ctypes.Structure):
        _fields_ = (("low", wintypes.DWORD), ("high", wintypes.LONG))

    class LuidAndAttributes(ctypes.Structure):
        _fields_ = (("luid", Luid), ("attributes", wintypes.DWORD))

    class TokenPrivileges(ctypes.Structure):
        _fields_ = (("count", wintypes.DWORD), ("privileges", LuidAndAttributes * 1))

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    advapi32.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, ctypes.POINTER(Luid)]
    advapi32.AdjustTokenPrivileges.argtypes = [
        wintypes.HANDLE,
        wintypes.BOOL,
        ctypes.POINTER(TokenPrivileges),
        wintypes.DWORD,
        ctypes.c_void_p,
        ctypes.c_void_p,
    ]
    token_adjust_privileges, token_query, se_privilege_enabled = 0x20, 0x8, 0x2
    token = wintypes.HANDLE()
    access = token_adjust_privileges | token_query
    if not advapi32.OpenProcessToken(kernel32.GetCurrentProcess(), access, ctypes.byref(token)):
        raise OSError(f"no token ({ctypes.get_last_error()})")
    try:
        luid = Luid()
        if not advapi32.LookupPrivilegeValueW(None, "SeShutdownPrivilege", ctypes.byref(luid)):
            raise OSError(f"no shutdown privilege ({ctypes.get_last_error()})")
        wanted = TokenPrivileges(1, (LuidAndAttributes * 1)(LuidAndAttributes(luid, se_privilege_enabled)))
        if not advapi32.AdjustTokenPrivileges(token, False, ctypes.byref(wanted), 0, None, None):
            raise OSError(f"the shutdown privilege was refused ({ctypes.get_last_error()})")
        if ctypes.get_last_error() == _ERROR_NOT_ALL_ASSIGNED:
            raise OSError("this user may not shut the PC down")
    finally:
        kernel32.CloseHandle(token)


def sleep() -> None:
    """Sleep now (not hibernate), wake events allowed. Windows returns from here once the PC is awake again."""
    can_sleep()
    from ctypes import wintypes  # noqa: PLC0415

    try:
        _allow_shutdown()
    except OSError as error:  # sleeping may still be allowed: Windows says so below
        log.info("the shutdown privilege: %s", error)
    powrprof = ctypes.WinDLL("powrprof", use_last_error=True)
    powrprof.SetSuspendState.argtypes = [wintypes.BOOLEAN, wintypes.BOOLEAN, wintypes.BOOLEAN]
    powrprof.SetSuspendState.restype = wintypes.BOOLEAN
    if not powrprof.SetSuspendState(False, False, False):  # hibernate, force (ignored), wake events disabled
        raise OSError(f"Windows did not go to sleep ({ctypes.get_last_error()})")


def _magic(value: Any) -> bool | None:
    """Get-NetAdapterPowerManagement's «Enabled»/«Disabled», or the driver's registry value «1»/«0»."""
    if not isinstance(value, str) or not value.strip():
        return None
    return value.strip().lower() in ("enabled", "1")


def parse_cards(out: str) -> list[dict[str, Any]]:
    """REPORT_SCRIPT's JSON as the cards Atalaya is told about; anything else is no card."""
    try:
        raw = json.loads(out.strip().lstrip("﻿") or "[]")
    except ValueError:
        return []
    if isinstance(raw, dict):
        raw = [raw]
    cards = []
    for card in raw if isinstance(raw, list) else []:
        if not isinstance(card, dict):
            continue
        mac = str(card.get("mac") or "").upper().replace("-", ":")
        saving = card.get("saving")
        if isinstance(saving, str):  # PowerShell's JSON makes a list of one a lone string
            saving = [saving]
        cards.append(
            {
                "name": str(card.get("name") or "")[:80],
                "mac": mac[:17],
                "up": card.get("up") is True,
                "wired": card.get("wired") is True,
                "armed": card.get("armed") is True,
                "magic": _magic(card.get("magic")),
                "saving": [str(name).lstrip("*")[:24] for name in saving][:8] if isinstance(saving, list) else [],
            }
        )
    # The cards on a cable that are up first: those are the ones that can wake it.
    cards.sort(key=lambda card: (not (card["wired"] and card["up"]), not card["up"]))
    return cards[:MAX_CARDS]


def report() -> dict[str, Any] | None:
    """How this PC sleeps and its network cards (parse_cards), or None where it cannot be read."""
    if sys.platform != "win32":
        return None
    try:
        done = subprocess.run(  # noqa: S603 - Windows' own PowerShell, a fixed script
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", REPORT_SCRIPT],  # noqa: S607
            capture_output=True,
            timeout=REPORT_SECONDS,
            creationflags=_NO_WINDOW,
        )
        cards = parse_cards(done.stdout.decode("utf-8", errors="replace"))
    except Exception as error:  # noqa: BLE001 - an answer it cannot read is None
        log.info("could not read the network cards: %s", error)
        cards = None
    return {"sleep": sleep_kind(), "cards": cards}
