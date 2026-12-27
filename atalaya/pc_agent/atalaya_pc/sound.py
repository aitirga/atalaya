"""What plays on the TV heard on the TV as well, while Moonlight takes it.

For whoever connects, Vibepollo makes its virtual speakers the PC's output: they hear the game and the TV, with
somebody in front of it, goes silent. While those speakers are the output, what they play is copied to the TV's own
(WASAPI: a loopback of the one, written to the other). Nothing is changed in Windows or in Vibepollo, so
Moonlight's sound is as it was. A game played on a Mac alone (mac_play.py) is not copied: the house stays quiet.
"""

from __future__ import annotations

import asyncio
import logging
import sys
import threading
from typing import Any, Protocol

log = logging.getLogger("atalaya-pc")

LOOK_SECONDS = 1.0
RETRY_SECONDS = 15.0
VIRTUAL = "Steam Streaming Speakers"  # what Vibepollo plays into
LEAD = 0.03  # seconds of silence ahead, against gaps
MOST = 0.12  # and the most it may lag: the two devices' clocks drift apart


def panel_name(edid: bytes) -> str | None:
    """What a screen calls itself, which is what Windows calls its sound: «LG TV SSCR2 (NVIDIA High…)»."""
    for at in (54, 72, 90, 108):
        block = edid[at : at + 18]
        if len(block) == 18 and block[:4] == b"\0\0\0\xfc":
            return block[5:].split(b"\n")[0].decode("ascii", "replace").strip() or None
    return None


def room(waiting: int, frames: int, rate: int, size: int) -> tuple[int, bool]:
    """(silence to put first, whether these frames go in) with `waiting` frames still to be heard."""
    lead = int(rate * LEAD) if waiting == 0 else 0
    return lead, waiting + lead + frames <= min(size, int(rate * MOST))


class Copier(Protocol):
    def wanted(self) -> bool: ...  # the virtual speakers are the output and the TV can sound
    def copy(self, stop: threading.Event) -> None: ...  # until told to stop, or the output changes


class Sound:
    """Copies while it is needed; one thread at a time."""

    def __init__(self, agent: Any, copier: Copier | None) -> None:
        self.agent = agent
        self.copier = copier
        self._stop = threading.Event()
        self._copying: asyncio.Task[None] | None = None
        self._rest = 0.0  # looks to let pass after a failure

    @property
    def on(self) -> bool:
        return self._copying is not None and not self._copying.done()

    async def step(self) -> None:
        if self.copier is None:
            return
        may = self.agent.awake.is_set() and not self.agent.mac.active
        if self.on:
            if not may:
                await self.stop()
            return
        if self._rest > 0:
            self._rest -= LOOK_SECONDS
            return
        if may and await asyncio.to_thread(self.copier.wanted):
            self._stop.clear()
            self._copying = asyncio.create_task(self._copy())

    async def _copy(self) -> None:
        log.info("the TV sounds too, besides Moonlight")
        try:
            await asyncio.to_thread(self.copier.copy, self._stop)
        except Exception as error:  # noqa: BLE001 - a device that went away: looked for again later
            self._rest = RETRY_SECONDS
            log.warning("the sound could not be copied to the TV: %s", error)
        else:
            log.info("the TV's sound is its own again")

    async def stop(self) -> None:
        self._stop.set()
        if self._copying is not None:
            await asyncio.gather(self._copying, return_exceptions=True)
            self._copying = None

    async def watch(self) -> None:
        try:
            while not self.agent.quit.is_set():
                await asyncio.sleep(LOOK_SECONDS)
                try:
                    await self.step()
                except Exception:  # noqa: BLE001 - it goes on looking
                    log.exception("looking after the TV's sound failed")
        finally:
            self._stop.set()


if sys.platform == "win32":
    import ctypes
    import time
    import winreg
    from ctypes import POINTER, byref, c_uint32, c_uint64, c_void_p

    import comtypes
    from comtypes import COMMETHOD, GUID, HRESULT, IUnknown
    from pycaw.pycaw import AudioUtilities, IAudioClient

    _SHARED = 0
    _LOOPBACK = 0x00020000
    _CONVERT = 0x80000000 | 0x08000000  # AUTOCONVERTPCM and SRC_DEFAULT_QUALITY: whatever the TV wants
    _SILENT = 2
    _BUFFER = 2_000_000  # 200 ms, in units of 100 ns

    class _Capture(IUnknown):
        _iid_ = GUID("{C8ADBD64-E71E-48a0-A4DE-185C395CD317}")
        _methods_ = (
            COMMETHOD(
                [],
                HRESULT,
                "GetBuffer",
                (["out"], POINTER(c_void_p), "data"),
                (["out"], POINTER(c_uint32), "frames"),
                (["out"], POINTER(c_uint32), "flags"),
                (["out"], POINTER(c_uint64), "position"),
                (["out"], POINTER(c_uint64), "counter"),
            ),
            COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "frames")),
            COMMETHOD([], HRESULT, "GetNextPacketSize", (["out"], POINTER(c_uint32), "frames")),
        )

    class _Render(IUnknown):
        _iid_ = GUID("{F294ACFC-3146-4483-A7BF-ADDCA7C260E2}")
        _methods_ = (
            COMMETHOD([], HRESULT, "GetBuffer", (["in"], c_uint32, "frames"), (["out"], POINTER(c_void_p), "data")),
            COMMETHOD([], HRESULT, "ReleaseBuffer", (["in"], c_uint32, "frames"), (["in"], c_uint32, "flags")),
        )

    def _panel(model: str) -> str | None:
        """The screen's own name, from what it told Windows."""
        root = rf"SYSTEM\CurrentControlSet\Enum\DISPLAY\{model}"
        try:
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, root) as key:
                for i in range(winreg.QueryInfoKey(key)[0]):
                    try:
                        with winreg.OpenKey(key, winreg.EnumKey(key, i) + r"\Device Parameters") as one:
                            if name := panel_name(winreg.QueryValueEx(one, "EDID")[0]):
                                return name
                    except OSError:
                        continue
        except OSError:
            pass
        return None

    class WinCopier:
        def __init__(self, model: str) -> None:
            self.name = _panel(model)

        def _devices(self) -> tuple[Any, Any] | None:
            """(the virtual speakers, the TV's) when the first are the output and the second is there."""
            enumerator = AudioUtilities.GetDeviceEnumerator()
            output = enumerator.GetDefaultAudioEndpoint(0, 0)
            if VIRTUAL not in (AudioUtilities.CreateDevice(output).FriendlyName or ""):
                return None
            found = enumerator.EnumAudioEndpoints(0, 1)  # what plays, and is plugged in
            for i in range(found.GetCount()):
                device = found.Item(i)
                if (AudioUtilities.CreateDevice(device).FriendlyName or "").startswith(f"{self.name} ("):
                    return output, device
            return None

        def wanted(self) -> bool:
            if not self.name:
                return False
            comtypes.CoInitialize()
            try:
                return self._devices() is not None
            except (OSError, comtypes.COMError):
                return False

        def copy(self, stop: threading.Event) -> None:
            comtypes.CoInitialize()
            devices = self._devices()
            if devices is None:
                return
            output, tv = devices
            source, sink = (
                one.Activate(IAudioClient._iid_, comtypes.CLSCTX_ALL, None).QueryInterface(IAudioClient)
                for one in (output, tv)
            )
            shape = source.GetMixFormat()
            rate, width = shape.contents.nSamplesPerSec, shape.contents.nBlockAlign
            source.Initialize(_SHARED, _LOOPBACK, _BUFFER, 0, shape, None)
            sink.Initialize(_SHARED, _CONVERT, _BUFFER, 0, shape, None)
            size = sink.GetBufferSize()
            capture = source.GetService(byref(_Capture._iid_)).QueryInterface(_Capture)
            render = sink.GetService(byref(_Render._iid_)).QueryInterface(_Render)
            sink.Start()
            source.Start()
            looked = time.monotonic()
            try:
                while not stop.is_set():
                    while capture.GetNextPacketSize():
                        data, frames, flags, _, _ = capture.GetBuffer()
                        try:
                            lead, fits = room(sink.GetCurrentPadding(), frames, rate, size)
                            if lead:
                                render.GetBuffer(lead)
                                render.ReleaseBuffer(lead, _SILENT)
                            if fits:
                                to = render.GetBuffer(frames)
                                if not flags & _SILENT:
                                    ctypes.memmove(to, data, frames * width)
                                render.ReleaseBuffer(frames, flags & _SILENT)
                        finally:
                            capture.ReleaseBuffer(frames)
                    time.sleep(0.004)
                    if time.monotonic() - looked > LOOK_SECONDS:
                        looked = time.monotonic()
                        now = AudioUtilities.GetDeviceEnumerator().GetDefaultAudioEndpoint(0, 0)
                        if now.GetId() != output.GetId():
                            return
            finally:
                source.Stop()
                sink.Stop()


def create(agent: Any, model: str | None) -> Sound:
    if sys.platform != "win32" or not model:
        return Sound(agent, None)
    return Sound(agent, WinCopier(model))
