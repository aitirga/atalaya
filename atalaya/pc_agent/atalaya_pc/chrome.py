"""Atalaya's Chrome: a profile of its own, driven through the DevTools protocol (CDP).

Chrome is started with its own user data folder (since Chrome 136 the debugging port is refused on
the everyday profile, and this way the PC's own Chrome, its tabs and its sessions are not touched)
and its debugging port on 127.0.0.1, which only this PC can reach. Sign in to YouTube or Twitch in
it once and it stays signed in.

A link opens in the window Chrome already has, or starts it at full screen. Once the page has a
video, the player is put at full screen (its own container, so the site's controls stay) and
playing. Play/pause, mute and jumps act on that video element, the same on YouTube and Twitch.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp

log = logging.getLogger("atalaya-pc")

PORT = 9229
START_SECONDS = 20.0
VIDEO_WAIT_SECONDS = 25.0
# A Chrome that has just started is still putting its own window at full screen and may turn the
# video's down, or drop it a moment later: it is asked again, and checked a while after it says yes.
FULLSCREEN_TRIES = 8
FULLSCREEN_SETTLE_SECONDS = 1.5
CALL_SECONDS = 10.0

# The element each site puts at full screen with its own button; else the video itself.
PLAYERS = (
    "#movie_player",  # YouTube
    "[data-a-target='video-player']",  # Twitch
    ".video-player__container",
)

# The video the page plays: the first with something loaded, else the first.
_VIDEO = "([...document.querySelectorAll('video')].find(v => v.readyState > 0) || document.querySelector('video'))"

# What each media action does on that video; every one answers with the video's state.
_STATE = "({paused: v.paused, muted: v.muted, time: v.currentTime, live: !isFinite(v.duration)})"
MEDIA = {
    "play_pause": "if (v.paused) { v.play(); } else { v.pause(); }",
    "play": "v.play();",
    "pause": "v.pause();",
    "mute": "v.muted = !v.muted;",
    "back10": "v.currentTime = Math.max(0, v.currentTime - 10);",
    "fwd10": "v.currentTime = v.currentTime + 10;",
    "live": "if (v.seekable.length) { v.currentTime = v.seekable.end(v.seekable.length - 1) - 2; } v.play();",
    "state": "",
}


def chrome_path() -> Path | None:
    """Where Chrome is installed: for everyone, or only for this user."""
    roots = [os.environ.get(name) for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")]
    for root in filter(None, roots):
        path = Path(root) / "Google" / "Chrome" / "Application" / "chrome.exe"
        if path.exists():
            return path
    return None


def media_script(action: str) -> str:
    if action not in MEDIA:
        raise ValueError(f"unknown media action {action!r}")
    return f"(() => {{ const v = {_VIDEO}; if (!v) return null; {MEDIA[action]} return {_STATE}; }})()"


def fullscreen_script() -> str:
    """Put the site's player (else the video) at full screen; answer whether something is."""
    players = json.dumps(list(PLAYERS))
    return (
        "(async () => { if (document.fullscreenElement) return true;"
        f" const v = {_VIDEO}; if (!v) return false;"
        f" const box = {players}.map(s => document.querySelector(s)).find(e => e && e.contains(v)) || v;"
        " try { await box.requestFullscreen(); } catch (e) { return false; }"
        " v.play(); return !!document.fullscreenElement; })()"
    )


class ChromeError(RuntimeError):
    pass


class Session:
    """One CDP connection (to the browser or to a page); calls are answered by their id."""

    def __init__(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        self.ws = ws
        self._ids = itertools.count(1)

    async def call(self, method: str, params: dict[str, Any] | None = None) -> dict[str, Any]:
        number = next(self._ids)
        await self.ws.send_json({"id": number, "method": method, "params": params or {}})
        async with asyncio.timeout(CALL_SECONDS):
            async for message in self.ws:
                if message.type != aiohttp.WSMsgType.TEXT:
                    break
                data = json.loads(message.data)
                if data.get("id") == number:
                    if "error" in data:
                        raise ChromeError(f"{method}: {data['error'].get('message')}")
                    return data.get("result") or {}
        raise ChromeError(f"{method}: Chrome closed the connection")


class Chrome:
    def __init__(self, profile: Path, port: int = PORT) -> None:
        self.profile = profile
        self.port = port
        self.base = f"http://127.0.0.1:{port}"
        self._http: aiohttp.ClientSession | None = None

    async def http(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=5))
        return self._http

    async def close_session(self) -> None:
        if self._http is not None:
            await self._http.close()

    async def _json(self, path: str, method: str = "GET") -> Any:
        async with (await self.http()).request(method, f"{self.base}{path}") as response:
            response.raise_for_status()
            return await response.json(content_type=None)

    async def running(self) -> bool:
        try:
            await self._json("/json/version")
            return True
        except (TimeoutError, aiohttp.ClientError, ValueError):
            return False

    @contextlib.asynccontextmanager
    async def _session(self, ws_url: str):
        async with (await self.http()).ws_connect(ws_url, max_msg_size=0) as ws:
            yield Session(ws)

    async def _browser(self):
        version = await self._json("/json/version")
        return self._session(version["webSocketDebuggerUrl"])

    async def _page(self) -> dict[str, Any] | None:
        targets = await self._json("/json/list")
        return next(
            (t for t in targets if t.get("type") == "page" and not t.get("url", "").startswith("devtools")), None
        )

    def _start(self, url: str) -> None:
        exe = chrome_path()
        if exe is None:
            raise ChromeError("Chrome is not installed on this PC")
        self.profile.mkdir(parents=True, exist_ok=True)
        args = [
            str(exe),
            f"--user-data-dir={self.profile}",
            f"--remote-debugging-port={self.port}",
            "--no-first-run",
            "--no-default-browser-check",
            "--autoplay-policy=no-user-gesture-required",
            "--start-fullscreen",
            "--new-window",
            url,
        ]
        flags = 0
        if sys.platform == "win32":  # Chrome outlives this program, and has no console
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        subprocess.Popen(args, creationflags=flags, close_fds=True)  # noqa: S603 - Chrome, with fixed arguments

    async def pids(self) -> set[int]:
        """Chrome's own processes (the browser's owns its windows), to leave them out of a stash."""
        if not await self.running():
            return set()
        try:
            async with await self._browser() as browser:
                info = await browser.call("SystemInfo.getProcessInfo")
        except (TimeoutError, ChromeError, aiohttp.ClientError, KeyError):
            return set()
        return {int(p["id"]) for p in info.get("processInfo") or [] if p.get("type") == "browser"}

    async def open(self, url: str) -> dict[str, Any]:
        """Open `url` in Atalaya's Chrome at full screen, starting Chrome if needed; then its video."""
        started = False
        if not await self.running():
            self._start(url)
            started = True
            for _ in range(int(START_SECONDS / 0.5)):
                await asyncio.sleep(0.5)
                if await self.running() and await self._page():
                    break
            else:
                raise ChromeError("Chrome did not start")
        page = await self._page()
        if page is None:
            page = await self._json(f"/json/new?{quote(url, safe='')}", method="PUT")
        async with self._session(page["webSocketDebuggerUrl"]) as tab:
            if not started:
                await tab.call("Page.navigate", {"url": url})
            await tab.call("Page.bringToFront")
        await self._window_fullscreen(page["id"])
        playing = await self._play_fullscreen()
        return {"url": url, "started": started, "fullscreen": playing}

    async def _window_fullscreen(self, target: str) -> None:
        try:
            async with await self._browser() as browser:
                window = await browser.call("Browser.getWindowForTarget", {"targetId": target})
                bounds = {"windowState": "fullscreen"}
                await browser.call("Browser.setWindowBounds", {"windowId": window["windowId"], "bounds": bounds})
        except (TimeoutError, ChromeError, aiohttp.ClientError, KeyError) as error:
            log.info("could not put Chrome's window at full screen: %s", error)

    async def evaluate(self, script: str, gesture: bool = False) -> Any:
        page = await self._page()
        if page is None:
            raise ChromeError("Chrome has no page open")
        async with self._session(page["webSocketDebuggerUrl"]) as tab:
            params = {"expression": script, "returnByValue": True, "awaitPromise": True, "userGesture": gesture}
            answer = await tab.call("Runtime.evaluate", params)
        if answer.get("exceptionDetails"):
            raise ChromeError(str(answer["exceptionDetails"].get("text") or "the page refused"))
        return (answer.get("result") or {}).get("value")

    async def _keep_fullscreen(self) -> bool:
        """Put the player at full screen until it stays there (a Chrome just started may refuse or drop it)."""
        for _ in range(FULLSCREEN_TRIES):
            try:
                if await self.evaluate(fullscreen_script(), gesture=True):
                    await asyncio.sleep(FULLSCREEN_SETTLE_SECONDS)
                    if await self.evaluate("!!document.fullscreenElement"):
                        return True
            except (TimeoutError, ChromeError, aiohttp.ClientError):
                pass
            await asyncio.sleep(1.0)
        log.info("the video would not stay at full screen")
        return False

    async def _play_fullscreen(self) -> bool:
        """Wait for the page's video and put its player at full screen (a click's permission, from CDP)."""
        loop = asyncio.get_running_loop()
        end = loop.time() + VIDEO_WAIT_SECONDS
        while loop.time() < end:
            await asyncio.sleep(1.0)
            try:
                if await self.evaluate(f"!!{_VIDEO} && {_VIDEO}.readyState > 0"):
                    await asyncio.sleep(1.0)  # the site sets up its player around the video
                    return await self._keep_fullscreen()
            except (TimeoutError, ChromeError, aiohttp.ClientError):
                continue  # the page is still navigating
        log.info("no video showed up on the page")
        return False

    async def media(self, action: str) -> dict[str, Any] | None:
        if action == "fullscreen":
            on = await self.evaluate("!!document.fullscreenElement")
            if on:
                await self.evaluate("document.exitFullscreen().then(() => false)", gesture=True)
                return {"fullscreen": False}
            return {"fullscreen": bool(await self.evaluate(fullscreen_script(), gesture=True))}
        return await self.evaluate(media_script(action), gesture=action in ("play_pause", "play", "live"))

    async def state(self) -> dict[str, Any] | None:
        """What Atalaya's Chrome shows: the page's title and address, and its video's state; None when closed."""
        if not await self.running():
            return None
        page = await self._page()
        if page is None:
            return None
        video = None
        with contextlib.suppress(ChromeError, aiohttp.ClientError, asyncio.TimeoutError):
            video = await self.evaluate(media_script("state"))
        return {"title": page.get("title") or "", "url": page.get("url") or "", "video": video}

    async def quit(self) -> bool:
        if not await self.running():
            return False
        try:
            async with await self._browser() as browser:
                await browser.call("Browser.close")
        except (TimeoutError, ChromeError, aiohttp.ClientError):
            pass  # it closes before it answers
        return True
