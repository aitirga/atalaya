"""Atalaya's layer over mpv: what Chrome's layer shows (a toast, the day, a table), drawn by a Chrome with no
window and laid over mpv's picture.

mpv draws no web page, but it lays raw pictures over its video (`overlay-add`: BGRA with its alpha
premultiplied, from a file). The painter keeps a Chrome with no window open on an empty page and runs the
very same layer script in it (chrome.layer_script), so the layer looks as it does in Chrome: laid out on
a page as wide as Chrome's on the TV (1920 CSS pixels) and drawn at the screen's own pixels, with nothing
behind it. The shot is cut to what the layer shows (and its shadow) and turned into mpv's format in the
page itself (a PNG decoded in Python would take seconds), then handed to mpv. A toast goes away by itself:
the painter draws the layer again once it has.

The same Chrome makes the snapshot the AI reads for «Tabla» and «Hoy» (Chrome's is of its page, closed
while mpv plays): mpv's own screenshot of the video, without the layer, shrunk to Chrome's snapshot size.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import logging
import tempfile
from pathlib import Path
from typing import Any

import aiohttp

from .chrome import (
    LAYER_BOARDS,
    MAX_SNAPSHOT,
    SHOWN_JS,
    SNAPSHOT_QUALITIES,
    SNAPSHOT_WIDTH,
    Chrome,
    ChromeError,
    layer_script,
)
from .mpv import Mpv, MpvError

log = logging.getLogger("atalaya-pc")

PAINTER_PORT = 9233
CSS_WIDTH = 1920  # the layer is laid out as on Chrome's page on the TV
SCREEN = (3840, 2160)  # when mpv does not say its own
FADE_SECONDS = 0.35  # the layer's fade-in (.25 s), finished
TOAST_SECONDS = 2.2  # a toast goes after 1.8 s, and its fade-out
OVERLAY = 7  # the id of Atalaya's picture among mpv's overlays (0–63)
SHOT_SECONDS = 10.0  # mpv writing a frame (4K once upscaled) while its GPU is busy; Atalaya waits 15 s in all
# An empty page in standards mode, as the sites are (about:blank's quirks keep tables from taking the text's colour).
PAGE = "data:text/html,<!doctype html><meta charset=utf-8><title>Atalaya</title>"

# The layer's shadow root, open in the painter's page only: to find the boxes it shows.
OPEN_SHADOW_JS = """(() => {
  if (!window.__atalayaOpen) {
    const own = Element.prototype.attachShadow;
    Element.prototype.attachShadow = function (options) { return own.call(this, {...options, mode: 'open'}); };
    window.__atalayaOpen = true;
  }
  return true;
})()"""
# Where the layer shows something: the boxes on, with room for their shadow; null when nothing shows.
BOX_JS = """(() => {
  const root = document.querySelector('[data-atalaya-layer]')?.shadowRoot;
  if (!root) return null;
  let l = Infinity, t = Infinity, r = -Infinity, b = -Infinity;
  for (const box of root.querySelectorAll('.box.on')) {
    const q = box.getBoundingClientRect();
    if (!q.width || !q.height) continue;
    l = Math.min(l, q.left); t = Math.min(t, q.top); r = Math.max(r, q.right); b = Math.max(b, q.bottom);
  }
  if (r < l) return null;
  const x = Math.max(0, Math.floor(l - 64)), y = Math.max(0, Math.floor(t - 64));
  const width = Math.min(innerWidth, Math.ceil(r + 64)) - x, height = Math.min(innerHeight, Math.ceil(b + 64)) - y;
  return {x, y, width, height};
})()"""
# A PNG (base64) as mpv's BGRA, alpha premultiplied, in base64.
BGRA_JS = """async (png) => {
  const blob = await (await fetch('data:image/png;base64,' + png)).blob();
  const bitmap = await createImageBitmap(blob, {premultiplyAlpha: 'none', colorSpaceConversion: 'none'});
  const canvas = new OffscreenCanvas(bitmap.width, bitmap.height);
  const g = canvas.getContext('2d');
  g.drawImage(bitmap, 0, 0);
  const d = g.getImageData(0, 0, bitmap.width, bitmap.height).data;
  const out = new Uint8Array(d.length);
  for (let i = 0; i < d.length; i += 4) {
    const a = d[i + 3];
    out[i] = d[i + 2] * a / 255; out[i + 1] = d[i + 1] * a / 255; out[i + 2] = d[i] * a / 255; out[i + 3] = a;
  }
  let s = '';
  for (let i = 0; i < out.length; i += 0x8000) s += String.fromCharCode.apply(null, out.subarray(i, i + 0x8000));
  return {width: bitmap.width, height: bitmap.height, data: btoa(s)};
}"""
# mpv's frame (a JPEG, base64) as the snapshot Chrome's is: at most `widest` pixels wide and `most` characters
# of base64, a lower quality and a smaller size each time it does not fit; null when none does.
SHRINK_JS = """async (jpeg, widest, most, qualities) => {
  const bitmap = await createImageBitmap(await (await fetch('data:image/jpeg;base64,' + jpeg)).blob());
  let scale = Math.min(1, widest / bitmap.width);
  for (const quality of qualities) {
    const width = Math.max(1, Math.round(bitmap.width * scale));
    const height = Math.max(1, Math.round(bitmap.height * scale));
    const canvas = new OffscreenCanvas(width, height);
    canvas.getContext('2d').drawImage(bitmap, 0, 0, width, height);
    const blob = await canvas.convertToBlob({type: 'image/jpeg', quality: quality / 100});
    const out = new Uint8Array(await blob.arrayBuffer());
    let s = '';
    for (let i = 0; i < out.length; i += 0x8000) s += String.fromCharCode.apply(null, out.subarray(i, i + 0x8000));
    const data = btoa(s);
    if (data.length <= most) return data;
    scale *= 0.75;
  }
  return null;
}"""


async def _evaluate(tab: Any, script: str) -> Any:
    answer = await tab.call("Runtime.evaluate", {"expression": script, "returnByValue": True, "awaitPromise": True})
    if details := answer.get("exceptionDetails"):
        message = (details.get("exception") or {}).get("description") or details.get("text") or "the page refused"
        raise ChromeError(str(message).splitlines()[0][:200])
    return (answer.get("result") or {}).get("value")


class Painter:
    """Atalaya's layer, drawn by a Chrome with no window and laid over what mpv shows."""

    def __init__(self, profile: Path, mpv: Mpv, port: int = PAINTER_PORT) -> None:
        self.chrome = Chrome(profile, port)
        self.chrome.headless = True
        self.mpv = mpv
        self.folder = Path(tempfile.gettempdir())
        self._screen: tuple[int, int] | None = None  # what the Chrome running was started for
        self._lock = asyncio.Lock()
        self._later: asyncio.Task[None] | None = None  # the drawing again once a toast has gone
        self._turn = 0  # two files in turn: mpv may still be reading the last one
        self.board: str | None = None  # the remote's board laid over mpv now («now»: «Tabla», «today»: «Hoy»)

    async def _ready(self, screen: tuple[int, int]) -> None:
        if self._screen == screen and await self.chrome.running():
            return
        if await self.chrome.running():
            await self.chrome.quit()
            await asyncio.sleep(1.0)
        scale = screen[0] / CSS_WIDTH
        self.chrome.extra = (
            f"--window-size={CSS_WIDTH},{round(screen[1] / scale)}",
            f"--force-device-scale-factor={scale:g}",
        )
        self.chrome._start(PAGE)  # noqa: SLF001 - the painter is a Chrome of this agent
        await self.chrome._started()  # noqa: SLF001
        self._screen = screen

    async def _screen_size(self) -> tuple[int, int]:
        width, height = await self.mpv.get("osd-width"), await self.mpv.get("osd-height")
        if isinstance(width, int) and isinstance(height, int) and width >= 640 and height >= 360:  # noqa: PLR2004
            return width, height
        return SCREEN

    async def warm(self) -> None:
        """Start its Chrome now, so the first toast is not late."""
        with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError, OSError):
            async with self._lock:
                await self._ready(await self._screen_size())

    async def show(self, data: dict[str, Any] | None) -> bool:
        """Draw `data` on the layer (None: the layer as it is now) and put it over mpv's picture; True when shown."""
        later, self._later = self._later, None
        if later is not None and not later.done() and data is not None:
            later.cancel()
        try:
            async with self._lock:
                screen = await self._screen_size()
                await self._ready(screen)
                picture = await self._draw(data, screen[0] / CSS_WIDTH)
                await self._lay(picture)
                self.board = picture["board"] if picture else None
        except (ChromeError, aiohttp.ClientError, TimeoutError, OSError, MpvError, KeyError) as error:
            log.info("the layer could not be drawn over mpv: %s", error)
            return False
        if data is not None and data.get("view") == "toast":
            self._later = asyncio.create_task(self._again())
        return picture is not None

    async def _again(self) -> None:
        await asyncio.sleep(TOAST_SECONDS)
        self._later = None
        await self.show(None)

    async def _draw(self, data: dict[str, Any] | None, scale: float) -> dict[str, Any] | None:
        page = await self.chrome._page()  # noqa: SLF001
        if page is None:
            raise ChromeError("the painter has no page")
        async with self.chrome._session(page["webSocketDebuggerUrl"]) as tab:  # noqa: SLF001
            if data is not None:
                await _evaluate(tab, OPEN_SHADOW_JS)
                await _evaluate(tab, layer_script(data))
                await asyncio.sleep(FADE_SECONDS)
            box = await _evaluate(tab, BOX_JS)
            if not box or box["width"] <= 0 or box["height"] <= 0:
                return None
            board = await _evaluate(tab, SHOWN_JS)
            await tab.call("Emulation.setDefaultBackgroundColorOverride", {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
            shot = await tab.call("Page.captureScreenshot", {"format": "png", "clip": {**box, "scale": 1}})
            pixels = await _evaluate(tab, f"({BGRA_JS})({json.dumps(shot['data'])})")
        return {
            "x": round(box["x"] * scale),
            "y": round(box["y"] * scale),
            "width": int(pixels["width"]),
            "height": int(pixels["height"]),
            "bgra": base64.b64decode(pixels["data"]),
            "board": board if board in LAYER_BOARDS else None,
        }

    async def _lay(self, picture: dict[str, Any] | None) -> None:
        if picture is None:
            with contextlib.suppress(MpvError):
                await self.mpv.call("overlay-remove", OVERLAY)
            return
        self._turn ^= 1
        path = self.folder / f"atalaya-layer-{self._turn}.bgra"
        await asyncio.to_thread(path.write_bytes, picture["bgra"])
        width, height = picture["width"], picture["height"]
        await self.mpv.call(
            "overlay-add", OVERLAY, picture["x"], picture["y"], str(path), 0, "bgra", width, height, width * 4
        )

    async def snapshot(self) -> str | None:
        """What mpv shows, as the small JPEG in base64 Chrome's snapshot is, for the AI to read the broadcast's own
        graphics: mpv's screenshot of the video alone (never the layer laid over it), shrunk by this Chrome.
        None when there is no picture (nothing playing yet) or it cannot be made."""
        path = self.folder / "atalaya-snapshot.jpg"
        try:
            await self.mpv.call("screenshot-to-file", str(path), "video", seconds=SHOT_SECONDS)
            frame = base64.b64encode(await asyncio.to_thread(path.read_bytes)).decode()
            async with self._lock:
                await self._ready(await self._screen_size())
                page = await self.chrome._page()  # noqa: SLF001
                if page is None:
                    raise ChromeError("the painter has no page")
                async with self.chrome._session(page["webSocketDebuggerUrl"]) as tab:  # noqa: SLF001
                    asked = [frame, SNAPSHOT_WIDTH, MAX_SNAPSHOT, list(SNAPSHOT_QUALITIES)]
                    jpeg = await _evaluate(tab, f"({SHRINK_JS})(...{json.dumps(asked)})")
        except (ChromeError, aiohttp.ClientError, TimeoutError, OSError, MpvError, KeyError) as error:
            log.info("no snapshot of mpv's picture: %s", error)
            return None
        finally:
            with contextlib.suppress(OSError):
                path.unlink()
        return jpeg if isinstance(jpeg, str) and jpeg else None

    async def close(self) -> None:
        """mpv is gone (or going): its Chrome is closed too."""
        self.board = None
        later, self._later = self._later, None
        if later is not None and not later.done():
            later.cancel()
        with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
            await self.chrome.quit()
        self._screen = None
