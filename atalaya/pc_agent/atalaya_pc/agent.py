"""The link with Atalaya: one WebSocket, opened from here, that brings orders and takes answers.

The PC dials out, so nothing has to be opened in its firewall, and Atalaya knows it is there while
the socket is up. It first says hello (its version, its name, its network cards' MAC addresses so
Atalaya can wake it with Wake-on-LAN, and what it shows); then each order {id, op, ...} gets one
answer {id, ok, result | error}, and every few seconds what it shows is sent when it changed.

A dropped connection is dialled again, waiting longer each time, up to a minute.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import aiohttp

from . import __version__, desktop, keys, nvidia
from .chrome import Chrome, ChromeError, resume_script
from .config import Config

log = logging.getLogger("atalaya-pc")

STATE_EVERY_SECONDS = 4.0
RETRY_MIN_SECONDS, RETRY_MAX_SECONDS = 2.0, 60.0
MAX_URL = 2048
TASK_NAME = "Atalaya PC"
DRIVER_EVERY_SECONDS = 60.0  # the driver's upscaling setting changes only in the NVIDIA app: read it now and then
UPDATING_EXIT = 3  # the code it leaves with to update: not 0, so the task starts it again even if the update failed
_MAC = re.compile(r"^([0-9A-F]{2}-){5}[0-9A-F]{2}$", re.I)
_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def mac_addresses() -> list[str]:
    """The MAC addresses of this PC's network cards (getmac), to be woken by Wake-on-LAN."""
    if sys.platform != "win32":
        return []
    try:
        command = ["getmac", "/fo", "csv", "/nh"]  # Windows' own tool
        out = subprocess.run(command, capture_output=True, text=True, timeout=10, creationflags=_NO_WINDOW).stdout  # noqa: S603
    except (OSError, subprocess.SubprocessError):
        return []
    found = []
    for line in out.splitlines():
        mac = line.split(",")[0].strip().strip('"')
        if _MAC.match(mac) and mac.upper() not in found:
            found.append(mac.upper().replace("-", ":"))
    return found


def update_command(package: str, uv: str | None = None) -> list[str]:
    """PowerShell that has Windows (WMI) start the updater, so it is not a child of this program.

    The scheduled task runs this program in a job that Windows closes with it, taking its children
    along: an updater started as a child died with it, and nothing started the task again. A process
    created through WMI belongs to no such job. The updater waits for this program to be gone, installs
    the new version and starts the task. The link was checked (no quotes, no spaces); the updater's
    script travels encoded, so nothing in it needs quoting twice.
    """
    uv = uv or shutil.which("uv") or str(Path.home() / ".local" / "bin" / "uv.exe")
    uv = uv.replace("'", "''")
    script = (
        "Start-Sleep -Seconds 5; "
        f"& '{uv}' tool install --force '{package}'; "
        f"Start-ScheduledTask -TaskName '{TASK_NAME}'"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    updater = f"powershell -NoProfile -WindowStyle Hidden -EncodedCommand {encoded}"
    start = f"Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='{updater}'}}"
    check = f"$ErrorActionPreference='Stop'; $p = {start}; if ($p.ReturnValue -ne 0 -or !$p.ProcessId) {{ exit 1 }}"
    return ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", check]


def http_to_ws(server: str) -> str:
    return re.sub(r"^http", "ws", server.rstrip("/")) + "/api/pc/agent"


class Agent:
    def __init__(self, config: Config, chrome: Chrome, api: desktop.Api | None, stash_file: desktop.StashFile) -> None:
        self.config = config
        self.chrome = chrome
        self.api = api
        self.stash_file = stash_file
        self.stash = stash_file.load()
        self.quit = asyncio.Event()
        self.updating = False  # it quits to be updated: run() says so with its exit code
        self._last_state: dict[str, Any] | None = None
        self._restarting: asyncio.Task[None] | None = None  # Chrome started again to change upscaling
        self._driver: tuple[float, int | None] | None = None  # when the driver's setting was read, and it

    # --- what it shows ---------------------------------------------------------------------------

    async def state(self) -> dict[str, Any]:
        page = None
        with contextlib.suppress(ChromeError, aiohttp.ClientError, asyncio.TimeoutError):
            page = await self.chrome.state()
        stashed = len(self.stash.windows) if self.stash else 0
        return {"page": page, "stashed": stashed, "upscale": await self.upscaling()}

    async def upscaling(self) -> dict[str, Any]:
        """Upscaling as asked, as the Chrome running does it (None when closed), its card and the driver's setting."""
        gpu = await self.chrome.gpu()
        return {
            "wanted": self.chrome.upscale,
            "chrome": gpu["upscaling"] if gpu else None,
            "gpu": gpu["name"] if gpu else None,
            "nvidia": gpu["nvidia"] if gpu else None,
            "driver": await self._driver_level(),
            "restarting": bool(self._restarting and not self._restarting.done()),  # nothing shows meanwhile
        }

    # --- orders ----------------------------------------------------------------------------------

    def _desktop(self) -> desktop.Api:
        if self.api is None:
            raise OSError("this PC's windows cannot be driven here")
        return self.api

    async def put_away(self) -> int:
        """Minimise what is on screen, remembering it; Atalaya's Chrome is left alone."""
        skip = await self.chrome.pids()
        kept = desktop.stash(self._desktop(), skip)
        self.stash = desktop.merge(self.stash, kept)
        self.stash_file.save(self.stash)
        return len(self.stash.windows)

    async def put_back(self, close_chrome: bool = True) -> dict[str, Any]:
        closed = await self.chrome.quit() if close_chrome else False
        if closed:
            await asyncio.sleep(0.8)  # Chrome's window goes away before the others come back over it
        back = desktop.restore(self._desktop(), self.stash) if self.stash else 0
        self.stash = None
        self.stash_file.save(None)
        return {"restored": back, "closed": closed}

    async def open(self, url: str, stash: bool = True, shield: bool = False) -> dict[str, Any]:
        if not re.match(r"^https?://", url) or len(url) > MAX_URL:
            raise ValueError("only web links can be opened")
        stashed = await self.put_away() if stash and self.api is not None else 0
        opened = await self.chrome.open(url, shield=shield)
        if self.api is not None:  # bring Chrome's window to the front, over anything that appeared
            pids = await self.chrome.pids()
            windows = self.api.windows_of(pids) if hasattr(self.api, "windows_of") else []
            if windows:
                self.api.focus(windows[0])
        return {**opened, "stashed": stashed}

    async def _driver_level(self) -> int | None:
        now = time.monotonic()
        if self._driver is None or now - self._driver[0] > DRIVER_EVERY_SECONDS:
            self._driver = (now, await asyncio.to_thread(nvidia.driver_level))
        return self._driver[1]

    async def set_upscale(self, on: bool, now: bool) -> dict[str, Any]:
        """Let Chrome upscale with NVIDIA's driver or not; `now` starts again a Chrome that does otherwise.

        It answers at once and starts Chrome again behind (that takes a while): the state says when.
        """
        self.chrome.upscale = on
        gpu = await self.chrome.gpu()
        busy = bool(self._restarting and not self._restarting.done())
        restart = bool(now and gpu and gpu["upscaling"] != on and not busy)
        if restart:
            self._restarting = asyncio.create_task(self._restart_chrome())
        return {"upscale": on, "restarting": restart}

    async def _restart_chrome(self) -> None:
        """Close Atalaya's Chrome and open what it showed again, where it was, with the switches now wanted."""
        try:
            page = await self.chrome.state()
            if page is None:
                return
            video = page.get("video") or {}
            at = video.get("time") if not video.get("live") and not video.get("ended") else None
            for _ in range(2):  # a Chrome still letting go of its profile takes the link instead: once more
                await self.chrome.quit()
                if not await self.chrome.gone():
                    raise ChromeError("Chrome would not close")
                await self.open(page["url"], stash=False, shield=bool(page.get("shield")))
                gpu = await self.chrome.gpu()
                if gpu is None or gpu["upscaling"] == self.chrome.upscale:
                    break
            if isinstance(at, int | float) and at > 5:
                await self.chrome.evaluate(resume_script(at))
            log.info("Chrome started again, upscaling %s", "on" if self.chrome.upscale else "off")
        except (TimeoutError, ValueError, OSError, ChromeError, aiohttp.ClientError) as error:
            log.warning("could not start Chrome again: %s", error)

    async def update(self, package: str) -> None:
        """Install the newer version Atalaya serves and start again, from a process that outlives this one."""
        # Only quit once Windows has actually created the independent updater.
        try:
            await asyncio.to_thread(
                subprocess.run, update_command(package), creationflags=_NO_WINDOW, check=True, timeout=20
            )
        except subprocess.SubprocessError as error:
            raise OSError("Windows could not start the updater") from error
        log.info("updating from %s", package)
        self.updating = True
        self.quit.set()

    async def handle(self, order: dict[str, Any]) -> Any:
        op = order.get("op")
        if op == "ping":
            return {}
        if op == "status":
            return await self.state()
        if op == "open":
            url = str(order.get("url") or "")
            return await self.open(url, stash=bool(order.get("stash", True)), shield=order.get("shield") is True)
        if op == "media":
            return await self.chrome.media(str(order.get("action") or ""))
        if op == "seek":
            return await self.chrome.seek(order.get("by"))  # checked there: a whole number, within an hour
        if op == "speed":
            return await self.chrome.speed(order.get("rate"))
        if op == "shield":
            on = order.get("on")
            if not isinstance(on, bool):
                raise ValueError("on must be true or false")
            await self.chrome.set_shield(on)
            return {"shield": on}
        if op == "ads":
            return await self.chrome.ads(order.get("skip"))  # checked there: true or false
        if op == "upscale":
            on = order.get("on")
            if not isinstance(on, bool):
                raise ValueError("on must be true or false")
            return await self.set_upscale(on, now=order.get("now") is True)
        if op == "layer":
            return {"shown": await self.chrome.layer(order.get("data") or {})}
        if op == "snapshot":
            return {"jpeg": await self.chrome.snapshot()}
        if op == "keys":
            keys.press(str(order.get("key") or ""), int(order.get("times") or 1))
            return {}
        if op == "stash":
            return {"stashed": await self.put_away()}
        if op == "restore":
            return await self.put_back(bool(order.get("close_chrome", True)))
        if op == "close":
            return {"closed": await self.chrome.quit()}
        if op == "update":
            package = str(order.get("package") or "")
            if not re.match(r"^https?://[^'\s]+$", package):
                raise ValueError("bad package link")
            await self.update(package)
            return {}
        raise ValueError(f"unknown order {op!r}")

    # --- the connection --------------------------------------------------------------------------

    async def _answer(self, ws: aiohttp.ClientWebSocketResponse, order: dict[str, Any]) -> None:
        try:
            result = await self.handle(order)
            reply = {"type": "reply", "id": order.get("id"), "ok": True, "result": result}
        except (TimeoutError, ValueError, OSError, ChromeError, aiohttp.ClientError) as error:
            log.warning("%s failed: %s", order.get("op"), error)
            reply = {"type": "reply", "id": order.get("id"), "ok": False, "error": str(error) or type(error).__name__}
        if not ws.closed:
            await ws.send_json(reply)
        if self.quit.is_set():  # updating: the new version connects in a moment
            await ws.close()
            return
        await self._send_state(ws, force=True)

    async def _send_state(self, ws: aiohttp.ClientWebSocketResponse, force: bool = False) -> None:
        state = await self.state()
        if (force or state != self._last_state) and not ws.closed:
            self._last_state = state
            await ws.send_json({"type": "state", "state": state})

    async def _report(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        while not ws.closed:
            await asyncio.sleep(STATE_EVERY_SECONDS)
            with contextlib.suppress(ConnectionError, aiohttp.ClientError):
                await self._send_state(ws)

    async def session(self, http: aiohttp.ClientSession) -> None:
        headers = {"Authorization": f"Bearer {self.config.token}"}
        async with http.ws_connect(http_to_ws(self.config.server), headers=headers, heartbeat=30) as ws:
            hello = {
                "type": "hello",
                "version": __version__,
                "name": self.config.name or platform.node(),
                "macs": mac_addresses(),
                "state": await self.state(),
            }
            await ws.send_json(hello)
            log.info("connected to %s", self.config.server)
            reporter = asyncio.create_task(self._report(ws))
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
                    if self.quit.is_set():
                        break
            finally:
                reporter.cancel()

    async def run(self) -> None:
        wait = RETRY_MIN_SECONDS
        async with aiohttp.ClientSession() as http:
            while not self.quit.is_set():
                try:
                    await self.session(http)
                    wait = RETRY_MIN_SECONDS
                except aiohttp.WSServerHandshakeError as error:
                    if error.status in (401, 403):
                        log.error("Atalaya does not know this PC any more (%s): pair it again", error.status)
                        wait = RETRY_MAX_SECONDS
                    else:
                        log.info("Atalaya refused the connection: %s", error)
                except (TimeoutError, aiohttp.ClientError, OSError) as error:
                    log.info("no connection with Atalaya: %s", error)
                if self.quit.is_set():
                    break
                with contextlib.suppress(asyncio.TimeoutError):
                    await asyncio.wait_for(self.quit.wait(), wait)
                wait = min(wait * 2, RETRY_MAX_SECONDS)
        await self.chrome.close_session()
