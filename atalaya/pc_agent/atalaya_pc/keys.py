"""Windows' own keys: volume, mute and the media keys, pressed as if on a keyboard.

Only these names are accepted: Atalaya never sends a free key or text to type.
"""

from __future__ import annotations

import sys

# Name -> virtual-key code.
KEYS = {
    "volume_up": 0xAF,
    "volume_down": 0xAE,
    "volume_mute": 0xAD,
    "media_play_pause": 0xB3,
    "media_next": 0xB0,
    "media_previous": 0xB1,
    "media_stop": 0xB2,
}
_KEYEVENTF_EXTENDEDKEY, _KEYEVENTF_KEYUP = 0x0001, 0x0002


def press(name: str, times: int = 1) -> None:
    code = KEYS.get(name)
    if code is None:
        raise ValueError(f"unknown key {name!r}")
    if sys.platform != "win32":
        raise OSError("keys can only be pressed on Windows")
    import ctypes

    user32 = ctypes.WinDLL("user32")
    for _ in range(max(1, min(int(times), 10))):
        user32.keybd_event(code, 0, _KEYEVENTF_EXTENDEDKEY, 0)
        user32.keybd_event(code, 0, _KEYEVENTF_EXTENDEDKEY | _KEYEVENTF_KEYUP, 0)


def display_volume(percent: float | None = None, *, manual: bool = False) -> dict[str, float | bool]:
    """Read the multimedia endpoint. Only link TV changes to display audio (HDMI/DP)."""
    if sys.platform != "win32":
        raise OSError("requires Windows audio")
    try:
        from pycaw.utils import AudioUtilities

        device = AudioUtilities.GetSpeakers()
        # PKEY_AudioEndpoint_FormFactor, DigitalAudioDisplayDevice. Never raise headphones to 80%.
        form_factor = "{1DA5D803-D492-4EDD-8C23-E0C0FFEE7F0E} 0"
        if not device:
            raise ValueError("PC: no hay salida de audio en Windows")
        display = device.properties.get(form_factor) == 9
        if percent is not None and not display and not manual:
            raise ValueError("PC: la salida de audio de Windows no es una pantalla HDMI o DisplayPort")
        endpoint = device.EndpointVolume
        if percent is not None:
            endpoint.SetMasterVolumeLevelScalar(percent / 100, None)
        return {
            "display": display,
            "windows": round(endpoint.GetMasterVolumeLevelScalar() * 100, 1),
            "muted": bool(endpoint.GetMute()),
        }
    except Exception as error:
        raise OSError(str(error)) from error
