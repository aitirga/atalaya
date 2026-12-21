"""Keep a locally configured pair of Windows monitors extended, with the TV primary.

Optional on each PC. The monitor model codes come from the Windows device paths,
which survive changes of display number and of Sunshine's device UUID.
"""

from __future__ import annotations

import asyncio
import ctypes
import json
import logging
import os
import re
import subprocess
import sys
from pathlib import Path

from .config import data_dir

log = logging.getLogger("atalaya-pc")
CHECK_SECONDS = 5
RETRY_SECONDS = 60
_MODEL = re.compile(r"[A-Z0-9]{7}")
# A locally installed DisplayConfig module. Re-read all IDs after applying each topology change.
# Never disable the stream's virtual output until both physical monitors are active and the TV is primary.
_RESTORE = r"""
$ErrorActionPreference = 'Stop'
Import-Module "$env:LOCALAPPDATA\atalaya-pc\displays\DisplayConfig\DisplayConfig.dll"
$ids = $env:ATALAYA_MONITORS.Split(',')
function Find-Panel($model) {
    $rows = @(Get-DisplayInfo | Where-Object { $_.DevicePath -like "*DISPLAY#$model#*" })
    if ($rows.Count -eq 1) { return $rows[0] }
}
$tv = Find-Panel $ids[0]
$second = Find-Panel $ids[1]
if (!$tv -or !$second) { exit 0 }
$missing = @(@($tv, $second) | Where-Object { !$_.Active } | Select-Object -ExpandProperty DisplayId)
if ($missing.Count) { Enable-Display -DisplayId $missing }
$tv = Find-Panel $ids[0]
$second = Find-Panel $ids[1]
if (!$tv.Active -or !$second.Active) { exit 0 }
if (!$tv.Primary) { Set-DisplayPrimary -DisplayId $tv.DisplayId }
$extra = Find-Panel $ids[2]
if ($extra.Active -and !$extra.Primary -and (Find-Panel $ids[0]).Primary -and (Find-Panel $ids[1]).Active) {
    Disable-Display -DisplayId $extra.DisplayId
}
"""


def profile(path: Path) -> tuple[str, str, str] | None:
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        models = tuple(raw[key].upper() for key in ("primary", "secondary", "virtual"))
        if len(set(models)) == 3 and all(_MODEL.fullmatch(code) for code in models):
            return models
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass
    return None


class _Device(ctypes.Structure):
    _fields_ = [
        ("size", ctypes.c_uint32),
        ("name", ctypes.c_wchar * 32),
        ("description", ctypes.c_wchar * 128),
        ("flags", ctypes.c_uint32),
        ("identifier", ctypes.c_wchar * 128),
        ("key", ctypes.c_wchar * 128),
    ]


def active() -> tuple[str, ...]:
    """Active outputs, primary first. Avoid starting PowerShell when the layout is already right."""
    enum = ctypes.windll.user32.EnumDisplayDevicesW
    adapter, monitor = _Device(ctypes.sizeof(_Device)), _Device(ctypes.sizeof(_Device))
    result = []
    i = 0
    while enum(None, i, ctypes.byref(adapter), 0):
        i += 1
        if not adapter.flags & 1:  # DISPLAY_DEVICE_ATTACHED_TO_DESKTOP
            continue
        model = ""
        if enum(adapter.name, 0, ctypes.byref(monitor), 1):  # EDD_GET_DEVICE_INTERFACE_NAME
            parts = monitor.identifier.split("#")
            if len(parts) > 1:
                model = parts[1].upper()
        result.insert(0 if adapter.flags & 4 else len(result), model)
    return tuple(result)


def restore(models: tuple[str, str, str]) -> None:
    subprocess.run(  # noqa: S603 - fixed script, validated local monitor IDs passed as data
        [
            os.path.join(os.environ["SYSTEMROOT"], "System32", "WindowsPowerShell", "v1.0", "powershell.exe"),
            "-NoProfile",
            "-NonInteractive",
            "-Command",
            _RESTORE,
        ],
        env={**os.environ, "ATALAYA_MONITORS": ",".join(models)},
        capture_output=True,
        creationflags=subprocess.CREATE_NO_WINDOW,
        timeout=30,
        check=True,
    )


async def keep(agent) -> None:
    if sys.platform != "win32":
        return
    folder = data_dir() / "displays"
    models = profile(folder / "layout.json")
    if not models or not (folder / "DisplayConfig" / "DisplayConfig.dll").is_file():
        return
    log.info("watching display layout %s", models[:2])
    while not agent.quit.is_set():
        await asyncio.sleep(CHECK_SECONDS)
        if not agent.awake.is_set() or agent.display.state in ("dim", "off"):
            continue
        if agent.mac.active:  # a game on the Mac has the monitor alone, and puts this back itself
            continue
        try:
            current = await asyncio.to_thread(active)
            if not current or current == models[:2]:
                continue
            await asyncio.to_thread(restore, models)
            if await asyncio.to_thread(active) == models[:2]:
                log.info("restored the two physical displays, TV primary")
                continue
        except (OSError, subprocess.SubprocessError) as error:
            log.warning("could not restore the display layout: %s", error)
        await asyncio.sleep(RETRY_SECONDS)  # absent panel or locked desktop
