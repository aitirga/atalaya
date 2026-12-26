"""Videos on this Mac: a link Atalaya sends, in a Chrome of its own at full screen, and the remote's orders for it.

How the page is driven (the shield, the ads, the jumps) is the PC's own code: `chrome.py` here is the PC agent's
file. Only what is a Mac's is written here: where Chrome is and how it opens, the screen that may be off or
locked, and going to the front.

Chrome is opened by the system (`open -n`), as Moonlight is: it comes to the front and goes on playing if this
program is updated or stops. Its profile is its own, so the Chrome of every day, its tabs and its sessions are
not touched; sign in to YouTube or Twitch in it once and it stays signed in.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import plistlib
import re
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from . import macos
from .chrome import KEEP_DRAWING, Chrome, ChromeError, layer_script, media_script, seek_script

log = logging.getLogger("atalaya-mac")

PORT = 9241
APPS = (Path("/Applications/Google Chrome.app"), Path.home() / "Applications" / "Google Chrome.app")
LOOK_SECONDS = 1.0  # while something is open: Esc is noticed this soon
TELL_SECONDS = 5.0  # how often a video that just goes on says where it is
ENDED_SECONDS = 300.0  # a video that ended is left on screen this long, in case it is wanted again
NOTICE_TRIES = 10
SIGN_IN = "https://accounts.google.com/ServiceLogin?service=youtube&continue=https://www.youtube.com/"
MAX_URL = 2000
ACTIONS = frozenset({"play_pause", "play", "pause", "mute", "live", "fullscreen", "state"})
TROUBLE = (ChromeError, aiohttp.ClientError, TimeoutError)


# YouTube asks about cookies on a new profile, and nothing plays until it is answered: «Reject all», which is the
# first of its two buttons in every language (as Kick's is, in chrome.py's gates).
REJECT_JS = """
(() => {
  const button = document.querySelector('ytd-consent-bump-v2-lightbox .eom-button-row ytd-button-renderer button');
  button?.click();
  return !!button;
})()
"""


def keys_script() -> str:
    """The Mac's own keyboard on a video without the site's bar: space, the arrows, M, and Esc to close it.

    The keys are taken before the site sees them, and only under the shield: with the site's own player on
    screen, its own keys work. Each does what the remote's button does."""

    def said(text: str) -> str:
        return layer_script({"view": "toast", "text": text})

    jumps = {("ArrowLeft", False): -10, ("ArrowRight", False): 10, ("ArrowLeft", True): -30, ("ArrowRight", True): 30}
    acts = [f'"{" "}": () => {media_script("play_pause")}', f'"m": () => {media_script("mute")}']
    for (key, shift), seconds in jumps.items():
        name = json.dumps(("Shift+" if shift else "") + key)
        toast = said(f"{'−' if seconds < 0 else '+'}{abs(seconds)} s")
        acts.append(f"{name}: () => {{ {seek_script(seconds)}; {toast}; }}")
    return f"""(() => {{
  if (window.__atalayaKeys) return true;
  window.__atalayaKeys = true;
  const acts = {{{", ".join(acts)}}};
  window.addEventListener('keydown', (event) => {{
    if (!window.__atalayaShield?.video?.() || event.metaKey || event.ctrlKey || event.altKey) return;
    if (event.key === 'Escape') window.__atalayaLeave = true;
    const act = acts[(event.shiftKey ? 'Shift+' : '') + event.key] || acts[event.key.toLowerCase()];
    if (!act && event.key !== 'Escape') return;
    event.preventDefault();
    event.stopImmediatePropagation();
    if (act && !event.repeat) act();
  }}, true);
  return true;
}})()"""


class VideoError(ValueError):
    """What was asked cannot be done; said to whoever asked."""


def chrome_app() -> Path | None:
    return next((app for app in APPS if app.exists()), None)


def chrome_version() -> str | None:
    """The Chrome installed on this Mac; None without one: videos cannot be opened here."""
    app = chrome_app()
    try:
        info = plistlib.loads((app / "Contents" / "Info.plist").read_bytes()) if app else {}
    except (OSError, ValueError):
        return None
    return str(info.get("CFBundleShortVersionString") or "")[:20] or None


def _settings(profile: Path) -> dict[str, Any]:
    try:
        kept = json.loads((profile / "Default" / "Preferences").read_text())
    except (OSError, ValueError):
        return {}
    return kept if isinstance(kept, dict) else {}


def bar_hidden(profile: Path) -> bool:
    browser = _settings(profile).get("browser")
    return isinstance(browser, dict) and browser.get("show_fullscreen_toolbar") is False


def hide_bar(profile: Path) -> None:
    """On a Mac, Chrome keeps its tabs and its address bar over a full-screen window («Always Show Toolbar in Full
    Screen»). Only its own settings say otherwise, and it reads them when it starts: not while it is open."""
    path, kept = profile / "Default" / "Preferences", _settings(profile)
    if bar_hidden(profile) or (path.exists() and not kept):  # a file that cannot be read is not written over
        return
    browser = kept.get("browser")
    kept["browser"] = {**(browser if isinstance(browser, dict) else {}), "show_fullscreen_toolbar": False}
    new = path.with_name("Preferences.atalaya")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new.write_text(json.dumps(kept, ensure_ascii=False))
        new.chmod(0o600)
        new.replace(path)
    except OSError as error:
        log.warning("Chrome's bar could not be hidden: %s", error)


def front_app() -> str | None:
    """The app in front now, by its folder, to go back to it afterwards."""
    try:
        said = subprocess.run(  # noqa: S603 - fixed arguments
            ["/usr/bin/lsappinfo", "info", "-only", "bundlepath", _front_id()],
            **{"capture_output": True, "text": True, "timeout": 3, "check": False},
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    found = re.search(r'="(/[^"]+\.app)"', said)
    return found[1] if found else None


def _front_id() -> str:
    asked = {"capture_output": True, "text": True, "timeout": 3, "check": False}
    return subprocess.run(["/usr/bin/lsappinfo", "front"], **asked).stdout.strip()  # noqa: S603 - fixed arguments


def to_front(app: str) -> None:
    with contextlib.suppress(OSError):
        subprocess.Popen(  # noqa: S603 - an app of this Mac, by its folder
            ["/usr/bin/open", "-a", app], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL
        )


class MacChrome(Chrome):
    def __init__(self, profile: Path, port: int = PORT) -> None:
        super().__init__(profile, port)
        self.windowed = False  # for signing in: an ordinary window

    def _start(self, url: str) -> None:
        app = chrome_app()
        if app is None:
            raise ChromeError("Chrome no está instalado en el Mac")
        self.profile.mkdir(parents=True, exist_ok=True)
        hide_bar(self.profile)
        switches = [
            f"--user-data-dir={self.profile}",
            f"--remote-debugging-port={self.port}",
            "--no-first-run",
            "--no-default-browser-check",
            "--autoplay-policy=no-user-gesture-required",
            "--new-window",
            *KEEP_DRAWING,
            *self.extra,
        ]
        subprocess.run(  # noqa: S603 - Chrome, with fixed arguments
            ["/usr/bin/open", "-n", "-a", str(app), "--args", *switches, url], check=True, timeout=15
        )

    async def _window_fullscreen(self, target: str) -> None:
        if not self.windowed:
            await super()._window_fullscreen(target)

    async def open(self, url: str, shield: bool = False) -> dict[str, Any]:
        if not bar_hidden(self.profile) and await self.running():  # started with its bar: it has to start again
            await self.quit()
            await self.gone()
        done = await super().open(url, shield)
        if not done["fullscreen"] and await self._answer_notice():
            done["fullscreen"] = await (self._play_shielded() if done["shield"] else self._play_fullscreen())
        return done

    async def _answer_notice(self) -> bool:
        """Answer YouTube's cookie notice, if that is what keeps the video from playing. Its buttons come after it."""
        for _ in range(NOTICE_TRIES):
            if (await self.state() or {}).get("blocked") != "consent":
                return False
            if await self.evaluate(REJECT_JS):
                log.info("answered YouTube's cookie notice: rejected")
                await asyncio.sleep(1.0)
                return True
            await asyncio.sleep(0.5)
        return False


class Video:
    """What Atalaya has open on this Mac's screen, one thing at a time."""

    def __init__(self, chrome: MacChrome, busy: Callable[[], bool] = lambda: False) -> None:
        self.chrome = chrome
        self.busy = busy  # a game is being streamed: nothing is opened over it
        self.page: dict[str, Any] | None = None  # what Chrome shows, as last looked at
        self._before: str | None = None  # the app that was in front
        self._told: tuple[Any, float] = (None, 0.0)
        self._ended: float | None = None
        self._sound: int | None = None  # the Mac's volume, None when it has none to set
        self._sound_at = 0.0
        self._lock = asyncio.Lock()

    def said(self) -> dict[str, Any] | None:
        return self.page

    async def handle(self, order: dict[str, Any]) -> dict[str, Any]:
        """One order: {do: open, url, shield} | {do: media, action} | {do: seek, by} | {do: speed, rate} |
        {do: shield, on} | {do: volume, level} | {do: signin} | {do: close}."""
        do = order.get("do")
        try:
            async with self._lock:
                done = await self._do(str(do), order)
                if do != "close":
                    await self._look()
                return done
        except TROUBLE as error:
            raise VideoError(str(error) or "Chrome no ha contestado en el Mac") from None
        except (OSError, subprocess.SubprocessError) as error:
            raise VideoError(f"Chrome no se ha podido abrir en el Mac: {error}") from None

    async def _do(self, do: str, order: dict[str, Any]) -> dict[str, Any]:
        if do == "open":
            url = order.get("url")
            if not isinstance(url, str) or len(url) > MAX_URL or urlsplit(url).scheme not in ("http", "https"):
                raise VideoError("only web links can be opened")
            return await self._open(url, order.get("shield") is True)
        if do == "signin":
            return await self._sign_in()
        if do == "close":
            return await self._close()
        if self.page is None and await self.chrome.state() is None:
            raise VideoError("no hay nada abierto en el Mac")
        if do == "media":
            if order.get("action") not in ACTIONS:
                raise VideoError(f"unknown action {order.get('action')!r}")
            return await self.chrome.media(order["action"]) or {}
        if do == "seek":  # checked there: a whole number, within an hour
            done = await self.chrome.seek(order.get("by"))
            return done or {}
        if do == "speed":
            return await self.chrome.speed(order.get("rate")) or {}
        if do == "volume":
            return await self._volume(order.get("level"))
        if do == "shield":
            if not isinstance(order.get("on"), bool):
                raise VideoError("on must be true or false")
            return {"shield": await self.chrome.set_shield(order["on"]) and order["on"]}
        raise VideoError(f"unknown order {do!r}")

    async def _open(self, url: str, shield: bool) -> dict[str, Any]:
        if self.busy():
            raise VideoError("el Mac está con una partida: ciérrala antes")
        if self.chrome.windowed and await self.chrome.running():  # signing in was left open
            await self.chrome.quit()
            await self.chrome.gone()
        self.chrome.windowed, self._ended = False, None
        if self.page is None:
            self._before = await asyncio.to_thread(front_app)
        await asyncio.to_thread(macos.wake_screen)
        done = await self.chrome.open(url, shield)
        return {**done, "locked": await asyncio.to_thread(macos.locked)}

    async def _volume(self, level: Any) -> dict[str, Any]:
        """The Mac's own volume; the video's when what the Mac sounds through has none (a monitor's cable)."""
        if type(level) is not int or not 0 <= level <= 100:
            raise VideoError("invalid volume")
        if await asyncio.to_thread(macos.volume) is None:
            return await self.chrome.volume(level) or {}
        await asyncio.to_thread(macos.set_volume, level)
        self._sound_at = 0.0
        return {"sound": level}

    async def _sign_in(self) -> dict[str, Any]:
        """An ordinary window of this Chrome on YouTube's sign-in: what is signed in there stays so."""
        if await self.chrome.running():
            await self.chrome.quit()
            await self.chrome.gone()
        self.page, self.chrome.windowed = None, True
        await asyncio.to_thread(self.chrome._start, SIGN_IN)
        return {"opened": True}

    async def _close(self) -> dict[str, Any]:
        closed = await self.chrome.quit()
        self.page, self._ended = None, None
        before, self._before = self._before, None
        if closed and before:
            await asyncio.to_thread(to_front, before)
        return {"closed": closed}

    async def look(self) -> bool:
        """Whether there is something new to say of what is on screen. Never raises for a Chrome that is going."""
        if self._lock.locked():
            return False
        async with self._lock:
            return await self._look()

    async def _look(self) -> bool:
        if self.chrome.windowed:
            return False
        page = None
        with contextlib.suppress(*TROUBLE):
            if self.page is None and not self.chrome.shield and await self.chrome.running():
                # Left on by this program before it was updated or started again: still without spoilers.
                self.chrome.shield = bool(await self.chrome.evaluate("!!window.__atalayaShield?.video?.()"))
            page = await self.chrome.state()
            if page is None and await self.chrome.running():  # its window was closed: on a Mac, Chrome stays open
                await self.chrome.quit()
            elif page is not None and page["shield"]:
                await self.chrome.evaluate(keys_script())
                if await self.chrome.evaluate("window.__atalayaLeave === true"):
                    log.info("closed with Esc")
                    await self._close()
                    return self._news()
        if page is not None:
            if not self._sound_at or time.monotonic() - self._sound_at > TELL_SECONDS:
                self._sound, self._sound_at = await asyncio.to_thread(macos.volume), time.monotonic()
            page["sound"] = self._sound
        self.page = page
        ended = bool(page and (page.get("video") or {}).get("ended"))
        self._ended = (self._ended or time.monotonic()) if ended else None
        if self._ended and time.monotonic() - self._ended > ENDED_SECONDS:
            await self._close()
        return self._news()

    def _news(self) -> bool:
        """What changed is said at once; that the video goes on, every few seconds."""
        video = (self.page or {}).get("video") or {}
        shape = self.page and (
            *(self.page.get(key) for key in ("url", "title", "shield", "blocked", "sound")),
            *(video.get(key) for key in ("paused", "muted", "live", "rate", "ended", "ad", "volume")),
        )
        before, when = self._told
        if shape == before and (shape is None or video.get("paused") or time.monotonic() - when < TELL_SECONDS):
            return False
        self._told = (shape, time.monotonic())
        return True
