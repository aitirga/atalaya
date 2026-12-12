"""What NVIDIA's driver says about RTX Video Super Resolution, read only (it is changed in the NVIDIA app).

The driver upscales a video with its neural network only when two things agree: the driver has it on
(NVIDIA app › System › Video › Super Resolution, for every program) and the player asks for it on
each video. Chrome asks unless it was started with `--disable_vp_super_resolution`, which is how
Atalaya turns it on and off (chrome.py); the driver's own setting is only read here, to say so when
it is off and nothing will be upscaled.

The setting lives with the display adapter's driver, in HKLM: readable by anyone, writable only by
an administrator, and taken by the driver on its next start, so it is no switch for here. Its names
are not documented by NVIDIA: they are those the NVIDIA app writes, as people found them.
"""

from __future__ import annotations

import contextlib
import sys

# The display adapters' class: one numbered key per adapter (0000, 0001…).
ADAPTERS = r"SYSTEM\CurrentControlSet\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
LEVEL = "_User_Global_VAL_SuperResolution"  # 0 off, 1-4 its quality, 5 automatic
OFF, AUTO = 0, 5


def adapters() -> list[dict[str, object]]:
    """This PC's NVIDIA display adapters, from the registry: their name and Super Resolution setting."""
    if sys.platform != "win32":
        return []
    import winreg  # noqa: PLC0415 - Windows only

    found: list[dict[str, object]] = []
    with contextlib.suppress(OSError), winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, ADAPTERS) as keys:
        for index in range(64):
            try:
                name = winreg.EnumKey(keys, index)
            except OSError:
                break
            if not name.isdigit():
                continue
            with contextlib.suppress(OSError), winreg.OpenKey(keys, name) as adapter:
                provider = str(_value(winreg, adapter, "ProviderName") or "")
                if "nvidia" not in provider.lower():
                    continue
                level = _value(winreg, adapter, LEVEL)
                found.append(
                    {
                        "name": str(_value(winreg, adapter, "DriverDesc") or "NVIDIA")[:80],
                        "level": level if isinstance(level, int) and OFF <= level <= AUTO else None,
                    }
                )
    return found


def card() -> str | None:
    """The name of this PC's NVIDIA card (the first one), None without one: known without Chrome open."""
    found = adapters()
    return str(found[0]["name"]) if found else None


def driver_level() -> int | None:
    """The driver's Super Resolution: 0 off, 1-4 a quality, 5 automatic; None when unknown (not set, no NVIDIA)."""
    levels = [item["level"] for item in adapters() if isinstance(item["level"], int)]
    return max(levels) if levels else None  # with two NVIDIA cards, the one that has it on


def _value(winreg, key, name: str):
    try:
        return winreg.QueryValueEx(key, name)[0]
    except OSError:
        return None
