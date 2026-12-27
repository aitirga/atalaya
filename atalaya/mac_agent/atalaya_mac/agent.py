"""The link with Atalaya: one WebSocket, opened from here, that brings orders and takes answers.

It says hello (its version, its name, Moonlight's), answers each order {id, op, ...} with {id, ok, result |
error}, and says what Moonlight and the video do when that changes. A dropped connection is dialled again; meanwhile
Moonlight goes on, and is looked after just the same.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import platform
import re
import shutil
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from . import __version__
from .config import Config
from .enhanced import Enhanced
from .moonlight import LOOK_SECONDS, MoonlightError, Player
from .video import LOOK_SECONDS as VIDEO_SECONDS
from .video import Video, VideoError, chrome_version

log = logging.getLogger("atalaya-mac")

RETRY_MIN_SECONDS, RETRY_MAX_SECONDS = 2.0, 15.0
HEARTBEAT_SECONDS = 15.0  # a Mac that went to sleep is known to be gone soon
PROBES = 6
UPDATE_SECONDS = 180.0
UPDATING_EXIT = 3  # not 0: launchd starts it again, with the new version


def to_ws(server: str) -> str:
    return re.sub(r"^http", "ws", server.rstrip("/")) + "/api/mac/agent"


async def distance(server: str, times: int = PROBES) -> float | None:
    """The quickest of a few connections to Atalaya, in milliseconds: a few at home, more from outside."""
    parts = urlsplit(server)
    port = parts.port or (443 if parts.scheme == "https" else 80)
    best = None
    for _ in range(times):
        started = time.perf_counter()
        try:
            async with asyncio.timeout(1.5):
                _reader, writer = await asyncio.open_connection(parts.hostname, port)
        except (OSError, TimeoutError):
            continue
        took = (time.perf_counter() - started) * 1000
        best = took if best is None else min(best, took)
        writer.close()
        with contextlib.suppress(OSError):
            await writer.wait_closed()
    return None if best is None else round(best, 1)


class Agent:
    def __init__(
        self, config: Config, player: Player, enhanced: Enhanced | None = None, video: Video | None = None
    ) -> None:
        self.config = config
        self.player = player
        self.video = video
        self.enhanced = enhanced
        if enhanced is not None:
            enhanced.on_change = self._changed
        self.quit = asyncio.Event()
        self.updating = False
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._telling: set[asyncio.Task[None]] = set()

    def about(self) -> dict[str, Any]:
        """The Moonlights there are: their versions, the PCs they know, and how the update of Enhanced goes."""
        about = self.player.about()
        if self.enhanced is not None and "enhanced" in about:
            about["enhanced"] |= self.enhanced.said()
        # Moonlight's own at the top too: what versions of Atalaya before Enhanced read
        return {**about.get("moonlight", {}), **about}

    def _changed(self) -> None:
        task = asyncio.get_running_loop().create_task(self.tell(about=True))
        self._telling.add(task)
        task.add_done_callback(self._telling.discard)

    async def handle(self, order: dict[str, Any]) -> Any:
        op = order.get("op")
        if op == "ping":
            return {}
        if op == "probe":
            return {"ms": await distance(self.config.server)}
        if op == "open":
            return await self.player.open(order)
        if op == "close":
            return await self.player.close()
        if op == "free":
            return await self.player.free(order)
        if op == "video":
            if self.video is None:
                raise VideoError("this Mac opens no videos")
            return await self.video.handle(order)
        if op == "update":
            await self.update(str(order.get("package") or ""))
            return {}
        raise ValueError(f"unknown order {op!r}")

    async def update(self, package: str) -> None:
        """Install the version Atalaya serves; launchd starts it when this one leaves. Moonlight is not touched."""
        # Only from the Atalaya this Mac was paired with, whoever sends the order.
        if not package.startswith(f"{self.config.server}/mac/") or re.search(r"\s", package):
            raise ValueError("bad package link")
        uv = shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv")
        done = await asyncio.create_subprocess_exec(
            uv,
            *("tool", "install", "--force", package),
            stdout=asyncio.subprocess.DEVNULL,
            stderr=asyncio.subprocess.PIPE,
        )
        try:
            _out, said = await asyncio.wait_for(done.communicate(), UPDATE_SECONDS)
        except TimeoutError:
            done.kill()
            raise OSError("the update took too long") from None
        if done.returncode:
            raise OSError(f"uv could not install the update: {said.decode(errors='replace').strip()[-300:]}")
        log.info("updated from %s", package)
        self.updating = True
        self.quit.set()

    async def _answer(self, ws: aiohttp.ClientWebSocketResponse, order: dict[str, Any]) -> None:
        reply = {"type": "reply", "id": order.get("id"), "ok": True}
        try:
            reply["result"] = await self.handle(order)
        except (ValueError, OSError, TimeoutError) as error:  # MoonlightError is a ValueError
            log.warning("%s failed: %s", order.get("op"), error)
            reply |= {"ok": False, "error": str(error) or type(error).__name__}
            reply |= {"force": True} if getattr(error, "force", False) else {}
        with contextlib.suppress(ConnectionError, aiohttp.ClientError):
            await ws.send_json({"type": "state", "state": self.state()})
            await ws.send_json(reply)
        if self.quit.is_set():
            await ws.close()

    def state(self) -> dict[str, Any]:
        """The game's, and under `video` what Chrome shows (None: nothing)."""
        return {**self.player.said(), "video": self.video.said() if self.video else None}

    async def tell(self, about: bool = False) -> None:
        said = {"type": "state", "state": self.state()}
        if about:
            said["moonlight"] = await asyncio.to_thread(self.about)
        if self._ws is not None and not self._ws.closed:
            with contextlib.suppress(ConnectionError, aiohttp.ClientError):
                await self._ws.send_json(said)

    async def session(self, http: aiohttp.ClientSession) -> None:
        headers = {"Authorization": f"Bearer {self.config.token}"}
        async with http.ws_connect(to_ws(self.config.server), headers=headers, heartbeat=HEARTBEAT_SECONDS) as ws:
            await ws.send_json(
                {
                    "type": "hello",
                    "version": __version__,
                    "name": self.config.name or platform.node(),
                    "moonlight": await asyncio.to_thread(self.about),
                    "chrome": await asyncio.to_thread(chrome_version) if self.video else None,
                    "state": self.state(),
                }
            )
            log.info("connected to %s", self.config.server)
            self._ws = ws
            running: set[asyncio.Task[None]] = set()
            try:
                async for message in ws:
                    if message.type != aiohttp.WSMsgType.TEXT:
                        break
                    order = message.json()
                    if isinstance(order, dict) and order.get("op"):
                        task = asyncio.create_task(self._answer(ws, order))
                        running.add(task)
                        task.add_done_callback(running.discard)
            finally:
                self._ws = None

    async def watch(self) -> None:
        while not self.quit.is_set():
            try:
                if await self.player.look():
                    await self.tell()
            except Exception:  # noqa: BLE001 - the one looking after Moonlight never stops
                log.exception("looking after Moonlight failed")
            await asyncio.sleep(LOOK_SECONDS)

    async def watch_video(self) -> None:
        """What Chrome shows, looked at often only while it shows something."""
        while not self.quit.is_set():
            try:
                if await self.video.look():
                    await self.tell()
            except Exception:  # noqa: BLE001 - the one looking after the video never stops
                log.exception("looking after the video failed")
            await asyncio.sleep(VIDEO_SECONDS if self.video.said() else LOOK_SECONDS)

    async def run(self) -> None:
        tasks = [asyncio.create_task(self.watch())]
        if self.video is not None:
            tasks.append(asyncio.create_task(self.watch_video()))
        if self.enhanced is not None:
            tasks.append(asyncio.create_task(self.enhanced.keep()))
        try:
            await self._connect()
        finally:
            for task in tasks:
                task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)  # a build under way is stopped
            if self.video is not None:
                await self.video.chrome.close_session()  # Chrome itself goes on

    async def _connect(self) -> None:
        wait = RETRY_MIN_SECONDS
        timeout = aiohttp.ClientTimeout(total=12, connect=8)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            while not self.quit.is_set():
                try:
                    await self.session(http)
                    wait = RETRY_MIN_SECONDS
                except aiohttp.WSServerHandshakeError as error:
                    if error.status in (401, 403):
                        log.error("Atalaya does not know this Mac any more (%s): pair it again", error.status)
                        wait = RETRY_MAX_SECONDS
                    else:
                        log.info("Atalaya refused the connection: %s", error)
                except (TimeoutError, aiohttp.ClientError, OSError) as error:
                    log.info("no connection with Atalaya: %s", error)
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self.quit.wait(), wait)
                wait = min(wait * 2, RETRY_MAX_SECONDS)


__all__ = ["UPDATING_EXIT", "Agent", "MoonlightError", "distance", "to_ws"]
