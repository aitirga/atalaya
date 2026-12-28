"""The link with Atalaya: one WebSocket, opened from here, that brings orders and takes answers.

The PC dials out, so nothing has to be opened in its firewall, and Atalaya knows it is there while
the socket is up. It first says hello (its version, its name, its network cards' MAC addresses so
Atalaya can wake it with Wake-on-LAN, and what it shows); then each order {id, op, ...} gets one
answer {id, ok, result | error}, and every few seconds what it shows is sent when it changed, with
how it sleeps and whether its network cards can wake it (power.py, read once per connection).

A dropped connection is dialled again, waiting longer each time, up to a minute. Put to sleep, it
answers, hangs up (so Atalaya sees it go at once) and dials again only once it is awake.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from . import (
    __version__,
    desktop,
    displays,
    keys,
    lossless,
    mac_play,
    nvidia,
    pointer,
    power,
    scalers,
    sound,
    steam,
    stream,
    virtualhere,
    vision,
)
from .chrome import CUED_JS, MOTION_JS, WHERE_JS, Chrome, ChromeError, Scout, cue_script, layer_script, resume_script
from .config import Config, data_dir
from .mpv import Mpv, MpvError
from .painter import Painter

log = logging.getLogger("atalaya-pc")

STATE_EVERY_SECONDS = 4.0
POINTER_EVERY_SECONDS = 2.0  # how often the pointer is looked at while the player is on the TV
RETRY_MIN_SECONDS, RETRY_MAX_SECONDS = 2.0, 12.0
SLEEP_AFTER_SECONDS = 1.0  # put to sleep: the answer goes first
RESUME_SECONDS = 5.0  # awake again: the network comes back before Atalaya is dialled
POWER_EVERY_SECONDS = 600.0  # how it sleeps and wakes is read again on a new connection after this long
MAX_URL = 2048
TASK_NAME = "Atalaya PC"
DRIVER_EVERY_SECONDS = 60.0  # the driver's upscaling setting changes only in the NVIDIA app: read it now and then
# Changing upscaling: the Chrome that takes over gets ready behind the one on screen.
TAKEOVER_SECONDS = 90.0  # for its video to play (past YouTube's ads); then it is shown as it is
LEAD_SECONDS = 4.0  # how far ahead of the video on screen it waits, paused, for that one to get there
CUE_SECONDS = 15.0  # for the video to load at that moment
CUE_TRIES = 3  # the video on screen jumped or paused meanwhile: it is cued again
PAGE_SECONDS = 3.0  # a page without a video: how long it is given to draw
POLL_SECONDS = 0.5
SCOUT_IDLE_SECONDS = 120.0  # the scout closes when nobody asked it for a frame this long
UPDATING_EXIT = 3  # the code it leaves with to update: not 0, so the task starts it again even if the update failed
# AnimeJaNai 3.13: the benchmark slots use the bundled HD models without the 31 fps preset cap.
MPV_HOMES = ("Programs/mpv-AnimeJaNai", "atalaya-pc/mpv-AnimeJaNai")
MPV_FORMAT = "--ytdl-format=bv*[height<=1080]+ba/b[height<=1080]"
MPV_SITES = ("youtube.com", "youtu.be", "twitch.tv")
STEP_DOWN = {
    "detail": "performance_sharp",
    "temporal": "performance_sharp",
    "balanced_sharp": "performance_sharp",
    "performance_sharp": "performance",
    "balanced": "performance",
}
# RTX requires a D3D11 context. Keep the CUDA filter and the portable profile's Lua scripts out of it.
D3D_ARGS = ("--no-config", "--load-scripts=no", "--vo=gpu-next", "--gpu-api=d3d11", "--hwdec=d3d11va")
GUARD_SETTLE_SECONDS = 6.0
GUARD_SECONDS = 4.0
GUARD_LOST = 0.05
GUARD_STRIKES = 2
MPV_LOAD_SECONDS = 45.0  # yt-dlp and the stream may take a while before the video is there
PLAYERS = ("chrome", "mpv")
# Refused while a game is played on the Mac: they would take its screen, or close it without undoing anything.
ON_SCREEN_OPS = frozenset({"open", "stash", "restore", "steam", "sleep"})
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


# Windows does not start a task again when its program dies, only when it could not start it. So, besides at
# sign-in, the task is started every minute: while it runs, that does nothing (MultipleInstances IgnoreNew).
_KEEP_ALIVE = f"""
$ErrorActionPreference = 'Stop'
$task = Get-ScheduledTask -TaskName '{TASK_NAME}'
if (!($task.Triggers | Where-Object {{ $_.Repetition.Interval }})) {{
    $every = New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 1)
    Set-ScheduledTask -TaskName '{TASK_NAME}' -Trigger (@($task.Triggers) + $every) | Out-Null
}}
"""
# Not while its files are being replaced. If the updater dies halfway, starting at sign-in is still there.
_SIGN_IN_ONLY = (
    f"$t = @((Get-ScheduledTask -TaskName '{TASK_NAME}').Triggers | Where-Object {{ !$_.Repetition.Interval }}); "
    f"if ($t.Count) {{ Set-ScheduledTask -TaskName '{TASK_NAME}' -Trigger $t | Out-Null }}; "
)


def keep_alive() -> None:
    """Have Windows bring this program back within a minute if it dies."""
    if sys.platform != "win32":
        return
    command = ["powershell", "-NoProfile", "-NonInteractive", "-Command", _KEEP_ALIVE]
    try:
        subprocess.run(command, creationflags=_NO_WINDOW, capture_output=True, check=True, timeout=30)  # noqa: S603
    except (OSError, subprocess.SubprocessError) as error:
        log.warning("Windows will not start this program again if it dies: %s", error)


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
        f"{_SIGN_IN_ONLY}Start-Sleep -Seconds 5; "
        f"& '{uv}' tool install --force '{package}'; "
        f"Start-ScheduledTask -TaskName '{TASK_NAME}'"
    )
    encoded = base64.b64encode(script.encode("utf-16-le")).decode()
    updater = f"powershell -NoProfile -WindowStyle Hidden -EncodedCommand {encoded}"
    start = f"Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{{CommandLine='{updater}'}}"
    check = f"$ErrorActionPreference='Stop'; $p = {start}; if ($p.ReturnValue -ne 0 -or !$p.ProcessId) {{ exit 1 }}"
    return ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", check]


def mpv_exe() -> Path | None:
    """mpv-AnimeJaNai's mpv.exe, if installed where its installer (or the instructions) put it."""
    root = os.environ.get("LOCALAPPDATA")
    if not root:
        return None
    for home in MPV_HOMES:
        exe = Path(root) / home / "mpv.exe"
        if exe.exists():
            return exe
    return None


# What mpv says of how the video goes, read twice a few seconds apart to know the frames it drops.
MPV_PROPERTIES = (
    "video-params",
    "video-out-params",
    "container-fps",
    "estimated-vf-fps",
    "glsl-shaders",
    "display-fps",
    "frame-drop-count",
    "decoder-frame-drop-count",
    "mistimed-frame-count",
    "vo-delayed-frame-count",
    "hwdec-current",
    "vf",
    "speed",
    "paused-for-cache",
    "demuxer-cache-duration",
)
DIAGNOSE_SECONDS = 5.0
LOG_LINES = 150
# After opening, the player's window is checked this long to still be the one in front.
FRONT_SECONDS = 25.0
FRONT_EVERY = 1.0
# A game Steam was told to start: how long it is followed, and how long a question stands to count as one.
ASKS_WITHIN = 12.0
ASKS_FOR = 2.0
ASKS_EVERY = 0.5


def _tail(path: Path, lines: int) -> list[str] | None:
    try:
        text = path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return None
    return text.splitlines()[-lines:]


def _nvidia_smi(*query: str) -> list[str] | None:
    try:
        done = subprocess.run(  # noqa: S603 - NVIDIA's own tool, fixed arguments
            ["nvidia-smi", *query, "--format=csv,noheader"],  # noqa: S607
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=_NO_WINDOW,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip().splitlines()


def for_mpv(url: str) -> bool:
    """A YouTube or Twitch link: what mpv (through yt-dlp) plays; anything else stays in Chrome."""
    host = (urlsplit(url).hostname or "").lower()
    if host == "youtube.com" or host.endswith(".youtube.com"):
        # A channel can expand into a playlist of unrelated uploads in yt-dlp.
        return urlsplit(url).path.lstrip("/").split("/")[0] in ("watch", "live", "shorts", "embed")
    return any(host == site or host.endswith("." + site) for site in MPV_SITES)


def valid_appid(appid: Any) -> bool:
    return type(appid) is int and 0 < appid < 2**32


def http_to_ws(server: str) -> str:
    return re.sub(r"^http", "ws", server.rstrip("/")) + "/api/pc/agent"


class Agent:
    def __init__(
        self,
        config: Config,
        chrome: Chrome,
        api: desktop.Api | None,
        stash_file: desktop.StashFile,
        pointer_api: pointer.Api | None = None,
        steam_system: steam.System | None = None,
        usb_system: virtualhere.System | None = None,
    ) -> None:
        self.config = config
        self.steam = steam.Steam(steam_system)  # its games, the one running, Big Picture (steam.py)
        self.usb = virtualhere.VirtualHere(usb_system)  # the controllers and keyboard of a VirtualHere hub
        self._usb_lock = asyncio.Lock()
        self._install_lock = asyncio.Lock()
        self._usb_tasks: set[asyncio.Task[Any]] = set()
        self.pointer_api = pointer_api  # the mouse pointer, kept off the video (pointer.py); None: left as it is
        self.chrome = chrome
        self.api = api
        self.stash_file = stash_file
        self.stash = stash_file.load()
        self.quit = asyncio.Event()
        self.updating = False  # it quits to be updated: run() says so with its exit code
        self._last_state: dict[str, Any] | None = None
        self._restarting: asyncio.Task[None] | None = None  # a twin Chrome taking over to change upscaling
        self._incoming: Chrome | None = None  # that twin, while it gets ready behind
        self._driver_read: tuple[float, tuple[int | None, str | None]] | None = None  # when read, and what
        self.motion = lossless.Lossless(steam_system, api)
        self._motion_task: asyncio.Task[None] | None = None
        self._motion_enabled = False
        self.mpv = Mpv()
        self.player = "chrome"  # what opens YouTube and Twitch (Atalaya says): Chrome, or mpv when installed
        self.scaler = "auto"
        self._d3d = False
        self._drops: int | None = None
        self._applied: str | None = None
        self._limited = False
        self._slot: asyncio.Task[None] | None = None  # putting mpv's upscaler as asked once the video is there
        self._mpv_shield = False  # what mpv shows was asked with the shield: Chrome gets it back with it
        self._moving: asyncio.Task[None] | None = None  # what is on screen going to the player now wanted
        self.painter = Painter(chrome.profile.with_name("chrome-layer"), self.mpv)  # Atalaya's layer over mpv
        self._guard: asyncio.Task[None] | None = None  # watching whether mpv's upscaler keeps up
        self._warming: asyncio.Task[None] | None = None  # the painter's Chrome starting with mpv
        self._front: asyncio.Task[None] | None = None  # keeping the video's window in front after opening
        self._too_much: float | None = None  # the pixels a second mpv's upscaler could not keep up with
        self.scout = Scout(chrome.profile.with_name("chrome-scout"))  # other moments of the video, unseen
        self._scout_lock = asyncio.Lock()
        self._scout_closer: asyncio.Task[None] | None = None
        self.display = power.Display()
        self.power: dict[str, Any] | None = None  # how it sleeps and its network cards (power.report)
        self._power_read: asyncio.Task[None] | None = None
        self._power_at = float("-inf")  # when it was last read (monotonic)
        self.awake = asyncio.Event()  # cleared while it goes to sleep and sleeps: nothing is dialled
        self.awake.set()
        self._sleeping: asyncio.Task[None] | None = None
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self.mac = mac_play.create(self, stash_file.path.parent)  # a game played on a Mac, looked after here
        self.stream = stream.Stream(self)  # the TV seen through Moonlight too
        layout = displays.profile(stash_file.path.parent / "displays" / "layout.json")
        self.sound = sound.create(self, layout[0] if layout else None)  # and heard on the TV as well

    # --- what it shows ---------------------------------------------------------------------------

    async def state(self) -> dict[str, Any]:
        page = None
        with contextlib.suppress(MpvError):
            page = await self.mpv.state()
        if page is not None:
            # mpv shows the video alone, but what was opened without spoilers stays so: the phone hides its title
            # and «Hoy» keeps quiet about what comes after, as with Chrome's shield.
            page["shield"] = self._mpv_shield
            page["layer"] = self.painter.board  # the board laid over mpv, as Chrome's page says its own
        else:
            with contextlib.suppress(ChromeError, aiohttp.ClientError, asyncio.TimeoutError):
                page = await self.chrome.state()
        stashed = len(self.stash.windows) if self.stash else 0
        player = {"wanted": self.player, "mpv": mpv_exe() is not None}
        upscale = await self.upscaling()
        state = {"page": page, "stashed": stashed, "upscale": upscale, "player": player, "power": self.power}
        with contextlib.suppress(OSError):
            state["audio"] = keys.display_volume()
        state["lsfg"] = {"status": self.motion.status, "hz": self.motion.hz}
        state["display"] = self.display.state
        state["idle"] = power.idle_minutes()  # minutes without a key or the mouse: Atalaya puts it to sleep
        state["mac"] = self.mac.said()
        return state | {"steam": await asyncio.to_thread(self._steam_status), "usb": self.usb.state}

    async def tell(self) -> None:
        """Say now what changed, without waiting for the next look."""
        if self._ws is not None:
            with contextlib.suppress(ConnectionError, aiohttp.ClientError):
                await self._send_state(self._ws)

    def _steam_status(self) -> dict[str, Any] | None:
        titles: list[str] = []
        if self.api is not None:
            with contextlib.suppress(OSError):
                titles = [window.title for window in self.api.windows()]
        try:
            return self.steam.status(titles)
        except OSError as error:
            log.debug("could not read Steam: %s", error)
            return None

    async def upscaling(self) -> dict[str, Any]:
        """Upscaling as asked, as the Chrome running does it (None when closed), its card and the driver's setting."""
        gpu = await self.chrome.gpu()
        level, card = await self._driver()
        return {
            "wanted": self.chrome.upscale,
            "mode": self.scaler,
            "applied": self._applied,
            "recent_drops": self._drops,
            "models": scalers.available(mpv_exe()),
            "limited": self._limited,
            "moving": bool(self._moving and not self._moving.done()),
            "chrome": gpu["upscaling"] if gpu else None,
            "gpu": gpu["name"] if gpu else card,
            "nvidia": gpu["nvidia"] if gpu else card is not None,  # with Chrome closed, from the registry
            "driver": level,
            "restarting": bool(self._restarting and not self._restarting.done()),  # nothing shows meanwhile
        }

    async def _motion_video(self) -> tuple[int, float] | None:
        """Wait for spatial scaling to settle, then capture only our actual player."""
        if not self.api or not self.awake.is_set() or self.display.state in ("dim", "off"):
            return None
        if any(task and not task.done() for task in (self._moving, self._restarting, self._slot)):
            return None
        hwnd = self.api.foreground()
        if not hwnd:
            return None
        pid = self.api.pid(hwnd)
        if await self.mpv.running():
            if pid != await self.mpv.get("pid") or not self._applied or not await self.mpv.get("fullscreen"):
                return None
            if await self.mpv.get("pause") or await self.mpv.get("eof-reached"):
                return None
            fps = await self.mpv.get("container-fps")
            if fps:
                fps *= await self.mpv.get("speed") or 1
        else:
            try:
                if pid not in await self.chrome.pids():
                    return None
                fps = await self.chrome.evaluate(MOTION_JS)
            except (ChromeError, aiohttp.ClientError):
                return None
        return (hwnd, fps) if isinstance(fps, int | float) and fps > 0 else None

    async def _stop_motion(self) -> None:
        task, self._motion_task = self._motion_task, None
        if task:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    def _start_motion(self) -> None:
        if self._motion_enabled and (self._motion_task is None or self._motion_task.done()):
            self._motion_task = asyncio.create_task(self.motion.watch(self._motion_video))

    # --- orders ----------------------------------------------------------------------------------

    def _desktop(self) -> desktop.Api:
        if self.api is None:
            raise OSError("this PC's windows cannot be driven here")
        return self.api

    async def clear_screen(self, keep: set[int] = frozenset()) -> int:
        """Nothing of Atalaya's nor of anybody on screen, for a game; `keep` are the programs left as they are."""
        await self._quit_mpv()
        await self.chrome.quit()
        return await self.put_away(keep) if self.api is not None else 0

    async def players(self) -> set[int]:
        """Atalaya's own Chrome, its twin and mpv: they know where they go."""
        ours = set(await self.chrome.pids())
        if self._incoming is not None:
            ours |= await self._incoming.pids()
        if self.mpv.process is not None and self.mpv.process.poll() is None:
            ours |= {self.mpv.process.pid}
        return ours

    async def steam_asks(self, appid: int, mark: int) -> str | None:
        """What Steam waits to be told before it starts the game, brought to the TV; None when it just starts."""
        asked, since, end = None, 0.0, time.monotonic() + ASKS_WITHIN
        while time.monotonic() < end:
            step, what = await asyncio.to_thread(self.steam.launch_step, appid, mark)
            if step == "done":
                return None
            if what is None or what != asked:
                asked, since = what, time.monotonic()
            elif time.monotonic() - since >= ASKS_FOR:
                log.info("Steam asks something before it starts %d: %s", appid, asked)
                await self.stream.gather(await asyncio.to_thread(self.steam.own_pids))
                return asked
            await asyncio.sleep(ASKS_EVERY)
        return None

    async def put_away(self, keep: set[int] = frozenset()) -> int:
        """Minimise what is on screen, remembering it; Atalaya's Chrome (and a twin getting ready) is left alone."""
        kept = desktop.stash(self._desktop(), await self.players() | keep)
        self.stash = desktop.merge(self.stash, kept)
        self.stash_file.save(self.stash)
        return len(self.stash.windows)

    async def put_back(self, close_chrome: bool = True) -> dict[str, Any]:
        closed = False
        if close_chrome:
            closed = await self._quit_mpv()
            closed = await self.chrome.quit() or closed
        if closed:
            await asyncio.sleep(0.8)  # Chrome's window goes away before the others come back over it
        back = desktop.restore(self._desktop(), self.stash) if self.stash else 0
        self.stash = None
        self.stash_file.save(None)
        self.stream.forget()
        return {"restored": back, "closed": closed}

    async def open(
        self, url: str, stash: bool = True, shield: bool = False, start: float | None = None
    ) -> dict[str, Any]:
        """Open `url` in the player wanted for it; `start` (seconds) is where a recorded video starts in mpv."""
        if not re.match(r"^https?://", url) or len(url) > MAX_URL:
            raise ValueError("only web links can be opened")
        stashed = await self.put_away() if stash and self.api is not None else 0
        self._usb_later()  # the controllers too, kept from now on (not waited for: the video goes first)
        exe = mpv_exe() if self.player == "mpv" and for_mpv(url) else None
        if exe is not None:
            self._mpv_shield = shield
            try:
                opened = await self._open_mpv(exe, url, start)
                async with asyncio.timeout(16):
                    while await self.mpv.get("video-params/h") is None:
                        if not await self.mpv.running():
                            raise MpvError("mpv exited before playback")
                        await asyncio.sleep(0.5)
                return {**opened, "stashed": stashed}
            except (MpvError, OSError, TimeoutError) as error:
                log.info("mpv could not load the video, trying Chrome: %s", error)
        await self._quit_mpv()
        opened = await self.chrome.open(url, shield=shield)
        if self.api is not None:  # bring Chrome's window to the front, over anything that appeared
            self._focus(await self.chrome.pids())
            self._keep_in_front(self.chrome.pids)
        self._start_motion()
        return {**opened, "stashed": stashed}

    async def _mpv_pids(self) -> set[int]:
        process = self.mpv.process
        return {process.pid} if process is not None and process.poll() is None else set()

    def _keep_in_front(self, pids: Any) -> None:
        """Watch for a while that the video's window stays in front (see desktop.to_front)."""
        if self.api is None or not hasattr(self.api, "windows_of"):
            return
        if self._front and not self._front.done():
            self._front.cancel()
        self._front = asyncio.create_task(self._front_watch(pids))

    async def _front_watch(self, pids: Any) -> None:
        loop = asyncio.get_running_loop()
        end = loop.time() + FRONT_SECONDS
        while loop.time() < end:
            await asyncio.sleep(FRONT_EVERY)
            ours = await pids()
            if not ours:
                return  # the player closed, or another one took over
            try:
                covering = desktop.to_front(self.api, ours)
            except OSError as error:
                log.info("could not check what is in front: %s", error)
                return
            if covering:
                log.warning("the video was behind %s: brought it to the front", covering)

    async def steam_order(self, order: dict[str, Any]) -> dict[str, Any]:
        """Steam as Atalaya asks: a game or Big Picture started on a clear screen (Chrome and mpv closed, the
        windows put away to come back with «back as it was»), Big Picture left, the game closed, Steam itself."""
        action = order.get("action")
        if action not in steam.ACTIONS:
            raise ValueError(f"unknown Steam action {action!r}")
        appid = order.get("appid")
        if action == "launch" and not valid_appid(appid):
            raise ValueError("a game is a Steam app id")
        if action == "quit_game":
            return await self.steam.quit_game()
        if action in ("launch", "bigpicture"):
            self.steam.require()  # refused before anything on screen changes
            if action == "launch":
                await asyncio.to_thread(self.steam.games)
                if appid not in self.steam.names:
                    raise ValueError("that game is not installed on this PC")
            await self.usb_connect()  # before the game starts, so it sees the controller
            await self._quit_mpv()
            await self.chrome.quit()
            stashed = await self.put_away() if self.api is not None and order.get("stash", True) else 0
            if order.get("sdr") is True:  # asked for from outside: seen through Moonlight (stream.py)
                await self.stream.flat()  # before the game starts, which looks at the display only then
            if action == "launch":
                mark = self.steam.mark()
                done = await asyncio.to_thread(self.steam.launch, appid)
                if asks := await self.steam_asks(appid, mark):
                    done["asks"] = asks
            else:
                done = self.steam.big_picture(True)
            return {**done, "stashed": stashed}
        if action == "close_bigpicture":
            return self.steam.big_picture(False)
        if action == "start":
            return self.steam.start()
        return self.steam.shutdown()

    async def usb_connect(self, wait: float = 25.0) -> dict[str, Any] | None:
        """Take the VirtualHere devices wanted (when the house keeps them) and keep them from now on."""
        if self.usb.system is None or not self.usb.keep:
            return self.usb.state
        self.usb.active = True
        try:
            async with self._usb_lock:
                state = await asyncio.wait_for(asyncio.to_thread(self.usb.check, True), wait)
        except TimeoutError:
            log.warning("VirtualHere took too long")
            return self.usb.state
        return state

    def _usb_later(self) -> None:
        if self.usb.system is not None and self.usb.keep:
            task = asyncio.create_task(self.usb_connect())
            self._usb_tasks.add(task)
            task.add_done_callback(self._usb_tasks.discard)

    async def keep_usb(self) -> None:
        """Look at the VirtualHere devices now and then; while they are kept, take back any that dropped."""
        while not self.quit.is_set():
            await asyncio.sleep(5.0)
            if not self.awake.is_set() or not self.usb.due() or self._usb_lock.locked():
                continue
            connect = self.usb.keep and self.usb.active
            try:
                async with self._usb_lock:
                    await asyncio.to_thread(self.usb.check, connect)
            except Exception as error:  # noqa: BLE001 - whatever the client does, the agent goes on
                log.info("could not look at VirtualHere: %s", error)

    async def usb_order(self, order: dict[str, Any]) -> Any:
        """{keep, skip}: the house's setting; {action}: connect now, let go, or just look."""
        if "keep" in order or "skip" in order:
            keep, skip = order.get("keep", self.usb.keep), order.get("skip", sorted(self.usb.skip))
            if not isinstance(keep, bool) or not isinstance(skip, list) or not all(isinstance(n, str) for n in skip):
                raise ValueError("keep is true or false, skip a list of names")
            self.usb.keep, self.usb.skip = keep, set(skip[:20])
            if not keep:
                self.usb.active = False
            self.usb.looked = float("-inf")  # looked at again soon
            return {"keep": keep, "skip": sorted(self.usb.skip)}
        action = order.get("action")
        if action == "connect":
            self.usb.keep = True
            return await self.usb_connect()
        if action == "release":
            async with self._usb_lock:
                return await asyncio.to_thread(self.usb.release)
        if action == "check":
            async with self._usb_lock:
                return await asyncio.to_thread(self.usb.check, False)
        raise ValueError(f"unknown VirtualHere action {action!r}")

    async def scout_frame(self, url: str, at: Any, reload: bool = False) -> dict[str, Any]:
        """A frame of `url` at `at` from the scout (chrome.Scout), signed in with the cookies of the Chrome on the TV.
        One at a time; the scout closes once nobody has asked for SCOUT_IDLE_SECONDS."""
        if not re.match(r"^https?://", url) or len(url) > MAX_URL:
            raise ValueError("only web links can be looked at")
        if isinstance(at, bool) or not isinstance(at, int | float) or not 0 <= at <= 48 * 3600:
            raise ValueError("a moment inside a video, in seconds")
        async with self._scout_lock:
            found = await self.scout.frame(url, float(at), await self._scout_cookies(), reload=reload)
        self._close_scout_later()
        return found

    async def scout_recording(self, channel: str) -> str | None:
        """The address of the recording of a Twitch channel's live stream, found by the scout."""
        if not re.fullmatch(r"[A-Za-z0-9_]{2,40}", channel):
            raise ValueError("a Twitch channel's name")
        async with self._scout_lock:
            found = await self.scout.recording(channel, await self._scout_cookies())
        self._close_scout_later()
        return found

    async def _scout_cookies(self) -> list[dict[str, Any]] | None:
        """The TV's Chrome's cookies, for a scout about to start (signed in like it, without its ads)."""
        if await self.scout.chrome.running() or not await self.chrome.running():
            return None
        with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
            return await self.chrome.cookies()
        return None

    def _close_scout_later(self) -> None:
        if self._scout_closer is None or self._scout_closer.done():
            self._scout_closer = asyncio.create_task(self._close_scout())

    async def _close_scout(self) -> None:
        loop = asyncio.get_running_loop()
        while loop.time() - self.scout.used < SCOUT_IDLE_SECONDS:
            await asyncio.sleep(10)
        async with self._scout_lock:
            with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
                await self.scout.close()
        log.info("the scout closed")

    async def move_to_player(self) -> bool:
        """Put what is on screen in the player now wanted, at the same moment: mpv's video back in Chrome
        (with the shield it was opened with), or Chrome's YouTube or Twitch in mpv. Answers whether it moves;
        the move goes on behind (opening takes a while)."""
        if self._moving and not self._moving.done():
            return False
        in_mpv = await self.mpv.running()
        change_backend = in_mpv and self.player == "mpv" and (self.scaler == "vsr") != self._d3d
        if not change_backend and in_mpv == (self.player == "mpv"):
            return False
        page = None
        with contextlib.suppress(MpvError, ChromeError, aiohttp.ClientError, asyncio.TimeoutError):
            page = await (self.mpv.state() if in_mpv else self.chrome.state())
        url = str((page or {}).get("url") or "")
        if not url:
            return False
        if self.player == "mpv" and (mpv_exe() is None or not for_mpv(url)):
            return False
        video = (page or {}).get("video") or {}
        at = video.get("time") if not video.get("live") and not video.get("ended") else None
        shield = self._mpv_shield if in_mpv else bool((page or {}).get("shield"))
        await self._stop_motion()
        self._moving = asyncio.create_task(self._move(url, shield, at, video))
        return True

    async def _move(self, url: str, shield: bool, at: float | None, video: dict[str, Any]) -> None:
        try:
            exe = mpv_exe() if self.player == "mpv" else None
            if exe is not None:
                self._mpv_shield = shield
                await self._open_mpv(exe, url, at, video)
            else:
                await self.open(url, stash=False, shield=shield, start=at)
            if self.player != "mpv" and isinstance(at, int | float) and at > 5:
                await self.chrome.evaluate(resume_script(at))
            log.info("moved what was on screen to %s", self.player)
        except (TimeoutError, ValueError, OSError, MpvError, ChromeError, aiohttp.ClientError) as error:
            log.warning("could not move what was on screen to %s: %s", self.player, error)

    async def _driver(self) -> tuple[int | None, str | None]:
        """The driver's upscaling setting and the NVIDIA card's name, read now and then."""
        now = time.monotonic()
        if self._driver_read is None or now - self._driver_read[0] > DRIVER_EVERY_SECONDS:
            found = await asyncio.to_thread(nvidia.adapters)
            levels = [item["level"] for item in found if isinstance(item["level"], int)]
            card = str(found[0]["name"]) if found else None
            self._driver_read = (now, (max(levels) if levels else None, card))
        return self._driver_read[1]

    async def _open_mpv(
        self, exe: Path, url: str, start: float | None = None, video: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Play `url` in mpv at full screen instead of Chrome, which is closed; its upscaler as asked."""
        await self.chrome.quit()
        if await self._quit_mpv():
            await asyncio.sleep(1.0)  # its pipe goes away with it
        at = [f"--start={start:.1f}"] if isinstance(start, int | float) and start > 0 else []
        self._d3d = self.scaler == "vsr"
        args = list(D3D_ARGS) if self._d3d else ["--script-opts=animejanai_engine_monitor-auto_pause=no"]
        if video:
            if video.get("paused"):
                args.append("--pause")
            if video.get("muted"):
                args.append("--mute=yes")
            if video.get("rate") in (1.25, 1.5, 2.0, 4.0):
                args.append(f"--speed={video['rate']}")
        self.mpv.start(exe, [MPV_FORMAT, *args, *at], url)
        ready = await self.mpv.wait_ready()
        if not ready:
            raise MpvError("mpv did not start")
        if self.api is not None and self.mpv.process is not None and hasattr(self.api, "windows_of"):
            windows = self.api.windows_of({self.mpv.process.pid})
            if windows:
                self.api.focus(windows[0])
        self._keep_in_front(self._mpv_pids)  # its window may appear late, or a game take the screen back
        self._slot = asyncio.create_task(self._mpv_slot())
        self._start_motion()
        self._warming = asyncio.create_task(self.painter.warm())  # the layer's Chrome, ready for the first toast
        return {"url": url, "started": True, "fullscreen": True, "shield": False, "player": "mpv"}

    async def _quit_mpv(self) -> bool:
        """Close mpv, and what was drawn for it."""
        await self._stop_motion()
        self._applied = None
        self._drops = None
        self._limited = False
        if self._slot and not self._slot.done():
            self._slot.cancel()
        if self._guard and not self._guard.done():
            self._guard.cancel()
        closed = await self.mpv.quit()
        await self.painter.close()
        return closed

    async def _mpv_quality(self) -> str:
        """What mpv plays, as the boards say it of Chrome's player: «1080p60»."""
        height, fps = await self.mpv.get("video-params/h"), await self.mpv.get("container-fps")
        if not isinstance(height, int):
            return ""
        return f"{height}p{round(fps) if isinstance(fps, int | float) and fps > 31 else ''}"  # noqa: PLR2004

    async def _mpv_rate(self) -> float | None:
        """The pixels a second mpv's upscaler has to draw for what it plays now."""
        width, height = await self.mpv.get("video-params/w"), await self.mpv.get("video-params/h")
        fps = await self.mpv.get("container-fps")
        numbers = (width, height, fps)
        if not all(isinstance(n, int | float) and not isinstance(n, bool) and n > 0 for n in numbers):
            return None
        return float(width) * float(height) * float(fps)

    async def _filter(self, mode: str) -> None:
        """Switch one filter only. D3D11 and CUDA live in separate mpv launches."""
        if self._d3d:
            filters = []
            if mode == "vsr":
                height, screen = await self.mpv.get("video-params/h"), await self.mpv.get("display-height")
                if isinstance(height, int) and isinstance(screen, int) and 360 <= height < screen:
                    filters.append(f"@vsr:d3d11vpp=scale={screen / height:.6f}:scaling-mode=nvidia")
                else:
                    mode = "natural"
            await self.mpv.call("vf", "set", ",".join(filters))
        else:
            await scalers.select(self.mpv, mpv_exe(), mode)
        self._applied = mode
        self._drops = None

    async def _mpv_upscale(self, on: bool, by_hand: bool = False) -> None:
        """Use the best available Sharp profile in Auto, with the original presets on older installs."""
        if self._guard and not self._guard.done():
            self._guard.cancel()
        if by_hand:
            self._too_much = None
        rate = await self._mpv_rate() if on else None
        self._limited = bool(on and rate and self._too_much and rate >= self._too_much)
        mode = "natural"
        if on and not self._limited:
            height, screen = await self.mpv.get("video-params/h"), await self.mpv.get("display-height")
            if isinstance(height, int) and isinstance(screen, int) and height < screen:
                fps = await self.mpv.get("container-fps")
                if self._d3d:
                    mode = "vsr"
                elif self.scaler != "auto":
                    mode = self.scaler
                elif "balanced_sharp" in scalers.available(mpv_exe()):
                    mode = "balanced_sharp"
                elif isinstance(fps, int | float) and 0 < fps <= 30:
                    mode = "balanced"
                else:
                    mode = "performance"
        await self._try_filter(mode)
        if self._applied and self._applied != "natural":
            self._guard = asyncio.create_task(self._watch_upscaler(self.mpv.url))

    async def _try_filter(self, mode: str) -> None:
        while True:
            try:
                await self._filter(mode)
                return
            except (MpvError, OSError) as error:
                log.warning("mpv: cannot enable %s: %s", mode, error)
                self._limited = True
                self._applied = None
                if mode == "natural":
                    return
                mode = STEP_DOWN.get(mode, "natural")

    async def _watch_upscaler(self, url: str | None) -> None:
        """A stalled filter or repeated drops step down to Performance, then to natural playback."""
        loop = asyncio.get_running_loop()
        await asyncio.sleep(GUARD_SETTLE_SECONDS)
        strikes, last = 0, None
        while self.mpv.url == url and self.chrome.upscale:
            drops, fps = await self.mpv.get("frame-drop-count"), await self.mpv.get("container-fps")
            paused = await self.mpv.get("pause")
            now = loop.time()
            if isinstance(drops, int) and isinstance(fps, int | float) and fps > 0 and not paused:
                if last is not None:
                    self._drops = max(0, drops - last[0])
                    share = self._drops / max(1.0, fps * (now - last[1]))
                    height = await self.mpv.get("video-params/h")
                    out = await self.mpv.get("video-out-params/h")
                    bypassed = isinstance(height, int) and isinstance(out, int) and out <= height
                    strikes = strikes + 1 if bypassed or share > GUARD_LOST else 0
                    if strikes >= GUARD_STRIKES:
                        self._limited = True
                        if self._applied in STEP_DOWN:
                            await self._try_filter(STEP_DOWN[self._applied])
                            if self._applied in (None, "natural"):
                                return
                            strikes, last = 0, None
                            await asyncio.sleep(GUARD_SETTLE_SECONDS)
                            continue
                        self._too_much = await self._mpv_rate()
                        log.warning("mpv: %s bypassed or too slow (%.0f%% lost)", self._applied, share * 100)
                        await self._filter("natural")
                        await self.painter.show({"view": "toast", "text": "Escalado apagado: la tarjeta no llega"})
                        return
                last = (drops, now)
            else:
                self._drops = None
                strikes, last = 0, None
            await asyncio.sleep(GUARD_SECONDS)

    async def _mpv_slot(self) -> None:
        """Once the video is there (mpv-AnimeJaNai sets its default slot as it loads), put the upscaler as asked."""
        loop = asyncio.get_running_loop()
        end = loop.time() + MPV_LOAD_SECONDS
        while loop.time() < end:
            if await self.mpv.get("video-params/h") is not None:
                await asyncio.sleep(1.0)
                await self._mpv_upscale(self.chrome.upscale)
                return
            await asyncio.sleep(1.0)

    async def diagnose(self) -> dict[str, Any]:
        """How the upscaler goes: mpv's counters a few seconds apart, mpv-AnimeJaNai's log and settings, the GPU."""
        exe = mpv_exe()
        found: dict[str, Any] = {"mpv": str(exe) if exe else None, "scout": self.scout.url}
        # What is on screen and what the agent said lately: why a video may be heard and not seen.
        if self.api is not None:
            with contextlib.suppress(OSError):
                found["windows"] = desktop.pile(self.api)
        found["agent_log"] = _tail(data_dir() / "agent.log", LOG_LINES)
        try:
            found["audio"] = keys.display_volume()
        except OSError as error:
            found["audio_error"] = str(error)
        if exe is not None:
            home = exe.parent / "animejanai"
            found["conf"] = _tail(home / "animejanai.conf", 80)
            found["log"] = _tail(home / "currentanimejanai.log", LOG_LINES)
            with contextlib.suppress(OSError):
                found["files"] = sorted(item.name for item in exe.parent.iterdir())
                found["animejanai"] = sorted(item.name for item in home.iterdir())
                models = home / "onnx"
                found["onnx"] = sorted(item.name for item in models.iterdir())
        if await self.mpv.running():
            before = {name: await self.mpv.get(name) for name in MPV_PROPERTIES}
            await asyncio.sleep(DIAGNOSE_SECONDS)
            after = {name: await self.mpv.get(name) for name in MPV_PROPERTIES}
            found["mpv_before"], found["mpv_after"] = before, after
        gpu = "name,driver_version,utilization.gpu,memory.used,memory.total,clocks.gr,power.draw,temperature.gpu,pstate"
        found["gpu"] = await asyncio.to_thread(_nvidia_smi, f"--query-gpu={gpu}")
        found["gpu_apps"] = await asyncio.to_thread(_nvidia_smi, "--query-compute-apps=pid,process_name,used_memory")
        return found

    async def set_upscale(self, on: bool, now: bool) -> dict[str, Any]:
        """Let Chrome upscale with NVIDIA's driver or not; `now` has a Chrome that does otherwise replaced.

        It answers at once and the twin takes over behind (that takes a while): the state says when.
        """
        self.chrome.upscale = on
        if not now and self.mpv.process is None and await self.mpv.running():
            # A running player can outlive an agent update. Recover its URL and rendering context.
            path = await self.mpv.get("path")
            if isinstance(path, str) and path.startswith(("https://", "http://")) and for_mpv(path):
                self.mpv.url = path
            self._d3d = await self.mpv.get("options/gpu-api") == "d3d11"
        if now and await self.move_to_player():
            return {"upscale": on, "restarting": True}
        if await self.mpv.running():  # mpv's upscaler changes at once, nothing is started again
            if now or self._applied is None:
                await self._mpv_upscale(on, by_hand=now)
            return {"upscale": on, "restarting": False}
        gpu = await self.chrome.gpu()
        busy = bool(self._restarting and not self._restarting.done())
        restart = bool(now and gpu and gpu["upscaling"] != on and not busy)
        if restart:
            await self._stop_motion()
            self._restarting = asyncio.create_task(self._take_over())
            self._start_motion()
        return {"upscale": on, "restarting": restart}

    async def _take_over(self) -> None:
        """Have the twin Chrome, started with the switches now wanted, take over without a cut.

        It starts behind the Chrome on screen (held on top meanwhile), signed in with its cookies and
        silent, on the same page; it lines its video up with the one on screen, and then it gets the
        sound and the old one closes over it. If its page never gets a video, the old one stays.
        """
        old = self.chrome
        new = old.twin()
        pinned: list[int] = []
        try:
            page = await old.state()
            if page is None:  # nothing to carry over: the next Chrome starts with the switches wanted
                await old.quit()
                return
            self._incoming = new
            cookies = await old.cookies()
            pinned = self._pin(await old.pids())
            await new.start_hushed(page["url"], bool(page.get("shield")), cookies)
            play = await self._line_up(old, new, bool(page.get("video")))
            await new.go(bool((page.get("video") or {}).get("muted")), play)
            self.chrome = new
            await old.quit()
            if old.rate != 1.0:
                with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError, ValueError):
                    await new.speed(old.rate)
            self._focus(await new.pids())
            log.info("Chrome changed over without a cut, upscaling %s", "on" if new.upscale else "off")
        except (TimeoutError, ValueError, OSError, ChromeError, aiohttp.ClientError) as error:
            log.warning("could not change Chrome over: %s", error)
        finally:
            self._unpin(pinned)
            self._incoming = None
            loser = new if self.chrome is old else old
            if loser is new:
                with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
                    await new.quit()
            await loser.close_session()

    async def _line_up(self, old: Chrome, new: Chrome, video: bool) -> bool:
        """Wait for the new Chrome's video and put it where the old one's is; True when it waits paused to start.

        A live stream is at its live edge in both. A recorded one waits paused a few seconds ahead
        until the old one gets there (paused at the same moment, if the old one is paused).
        """
        loop = asyncio.get_running_loop()
        if not video:
            await asyncio.sleep(PAGE_SECONDS)
            return False
        end = loop.time() + TAKEOVER_SECONDS
        seen = False
        while loop.time() < end:
            shown = await new.state()  # also presses YouTube's «Skip»
            mine = (shown or {}).get("video")
            seen = seen or bool(mine)
            if mine and not mine.get("ad") and not mine.get("paused"):
                break
            await asyncio.sleep(POLL_SECONDS)
        else:
            if not seen:
                raise ChromeError("the new Chrome's page has no video")
            log.info("the new Chrome is shown before its video is ready")
            return False
        for _ in range(CUE_TRIES):
            theirs = (await old.state() or {}).get("video") or {}
            if theirs.get("live") or theirs.get("ended") or not isinstance(theirs.get("time"), int | float):
                return False
            paused = bool(theirs.get("paused"))
            rate = old.rate if old.rate > 0 else 1.0
            at = theirs["time"] + (0 if paused else LEAD_SECONDS * rate)
            await new.evaluate(cue_script(at))
            cued_by = loop.time() + CUE_SECONDS
            while loop.time() < cued_by and not await new.evaluate(CUED_JS):
                await asyncio.sleep(0.2)
            if paused:
                return True
            if await self._reached(old, at, rate):
                return True
        log.info("the video on screen kept moving: the new Chrome starts where it is")
        return False

    async def _reached(self, old: Chrome, at: float, rate: float) -> bool:
        """Wait for the old Chrome's video to get to `at`; False if it jumped or paused instead."""
        while True:
            where = await self._where(old)
            if not where or where["paused"]:
                return False
            left = at - where["time"]
            if left <= 0.02:
                return left > -0.5  # passed by far: it jumped
            if left > LEAD_SECONDS * rate + 1:  # jumped back
                return False
            await asyncio.sleep(min(0.25, max(0.0, left / rate - 0.08)) or 0.01)

    @staticmethod
    async def _where(chrome: Chrome) -> dict[str, Any] | None:
        with contextlib.suppress(ChromeError, aiohttp.ClientError, TimeoutError):
            where = await chrome.evaluate(WHERE_JS)
            if isinstance(where, dict) and isinstance(where.get("time"), int | float):
                return where
        return None

    def _pin(self, pids: set[int]) -> list[int]:
        """Hold these windows (the Chrome on screen) over any other, so its twin gets ready unseen behind."""
        if self.api is None or not hasattr(self.api, "topmost"):
            return []
        windows = self.api.windows_of(pids)
        for hwnd in windows:
            self.api.topmost(hwnd, True)
        return windows

    def _unpin(self, windows: list[int]) -> None:
        for hwnd in windows:
            if self.api is not None and self.api.exists(hwnd):
                self.api.topmost(hwnd, False)

    def _focus(self, pids: set[int]) -> None:
        if self.api is not None and hasattr(self.api, "windows_of"):
            windows = self.api.windows_of(pids)
            if windows:
                self.api.focus(windows[0])

    async def go_to_sleep(self) -> dict[str, Any]:
        """Sleep in a moment: the answer goes now, then the connection is closed and Windows sleeps."""
        power.can_sleep()
        if self._sleeping is None or self._sleeping.done():
            self._sleeping = asyncio.create_task(self._sleep())
        return {"sleeping": True}

    async def _sleep(self) -> None:
        await asyncio.sleep(SLEEP_AFTER_SECONDS)
        self.awake.clear()
        try:
            await self._stop_motion()
            if self._ws is not None and not self._ws.closed:
                with contextlib.suppress(ConnectionError, aiohttp.ClientError, asyncio.TimeoutError):
                    await asyncio.wait_for(self._ws.close(), 5.0)
            started = time.time()
            try:
                await asyncio.to_thread(power.sleep)
            except Exception as error:  # noqa: BLE001 - whatever Windows says, it dials Atalaya again
                log.warning("could not sleep: %s", error)
            else:
                log.info("awake again after %.0f s", time.time() - started)
            await asyncio.sleep(RESUME_SECONDS)
        finally:
            self.awake.set()

    async def _read_power(self) -> None:
        try:
            self.power = await asyncio.wait_for(asyncio.to_thread(power.report), power.REPORT_SECONDS + 5.0)
        except Exception as error:  # noqa: BLE001 - what it cannot read must never keep it from connecting
            log.info("could not read how this PC sleeps and wakes: %s", error)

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

    async def _update_late(self, package: str) -> None:
        """The update that waited for a game to end: nobody is answering an order, so it hangs up itself."""
        await self.update(package)
        if self._ws is not None:
            await self._ws.close()

    async def handle(self, order: dict[str, Any]) -> Any:
        op = order.get("op")
        if op == "ping":
            return {}
        if op == "display":
            return {"requested": power.wake_display()}
        if op == "mac":
            return await self.mac.order(order)
        if op in ON_SCREEN_OPS and self.mac.active:
            raise ValueError(f"El PC está con {self.mac.session.name} en el Mac")
        if op == "open" or (op == "steam" and order.get("action") in ("launch", "bigpicture")):
            power.wake_display()
        if op == "status":
            return await self.state()
        if op == "open":
            url = str(order.get("url") or "")
            return await self.open(url, stash=bool(order.get("stash", True)), shield=order.get("shield") is True)
        mpv = await self.mpv.running() if op in ("media", "seek", "speed", "shield", "layer", "snapshot") else False
        if op == "media":
            action = str(order.get("action") or "")
            result = await (self.mpv.media(action) if mpv else self.chrome.media(action))
            if action != "state" and result and (result.get("paused") or result.get("fullscreen") is False):
                await self._stop_motion()
                self._start_motion()
            return result
        if op == "seek":  # checked there: a whole number, within an hour
            return await (self.mpv.seek(order.get("by")) if mpv else self.chrome.seek(order.get("by")))
        if op == "speed":
            return await (self.mpv.speed(order.get("rate")) if mpv else self.chrome.speed(order.get("rate")))
        if op == "shield":
            on = order.get("on")
            if not isinstance(on, bool):
                raise ValueError("on must be true or false")
            if mpv:  # mpv shows the video alone already: there is nothing of the site's to hide
                return {"shield": False}
            await self.chrome.set_shield(on)
            return {"shield": on}
        if op in ("upscale", "player"):
            name = order.get("name") if op == "player" else order.get("player", self.player)
            mode = order.get("mode", self.scaler)
            if mode not in ("auto", "vsr", *scalers.SLOTS) or mode == "natural":
                raise ValueError("unknown scaler")
            if op == "upscale" and not isinstance(order.get("on"), bool):
                raise ValueError("on must be true or false")
            if name not in PLAYERS:
                raise ValueError(f"the player is one of {PLAYERS}")
            if self.scaler != mode:
                self._too_much = None
            self.scaler, self.player = mode, name
            if op == "upscale":
                return await self.set_upscale(order["on"], now=order.get("now") is True)
            moving = order.get("now") is True and await self.move_to_player()
            return {"player": name, "mpv": mpv_exe() is not None, "moving": moving}
        if op == "lsfg":
            if not isinstance(order.get("on"), bool):
                raise ValueError("on must be true or false")
            self._motion_enabled = order["on"]
            if self._motion_enabled:
                self._start_motion()
            else:
                await self._stop_motion()
            return {"lsfg": self._motion_enabled}
        if op == "ads":
            return await self.chrome.ads(order.get("skip"))  # checked there: true or false
        if op == "layer":  # drawn over Chrome's page, or painted and laid over mpv's picture
            data = order.get("data") or {}
            if not mpv:
                return {"shown": await self.chrome.layer(data)}
            layer_script(data)  # an order Chrome would refuse is refused here too
            if isinstance(data, dict) and data.get("view") in ("table", "board"):
                data = {**data, "quality": await self._mpv_quality()}
            return {"shown": await self.painter.show(data)}
        if op == "snapshot":  # for «Tabla» and «Hoy»: mpv's picture (Chrome is closed then), or Chrome's page
            return {"jpeg": await (self.painter.snapshot() if mpv else self.chrome.snapshot())}
        if op == "scout":
            url, reload = str(order.get("url") or ""), order.get("reload") is True
            return await self.scout_frame(url, order.get("at"), reload=reload)
        if op == "scout_recording":
            return {"url": await self.scout_recording(str(order.get("channel") or ""))}
        if op == "diagnose":
            return await self.diagnose()
        if op == "games":
            games = await asyncio.to_thread(self.steam.games)
            return {"steam": self.steam.root is not None, "games": [game.said() for game in games]}
        if op == "install_game":
            if not valid_appid(order.get("appid")):
                raise ValueError("a game is a Steam app id")
            if self._install_lock.locked():
                raise ValueError("Steam ya está preparando una instalación")
            async with self._install_lock:
                return await asyncio.to_thread(self.steam.install, order["appid"])
        if op == "game_cover":
            if not valid_appid(order.get("appid")):
                raise ValueError("a game is a Steam app id")
            return {"jpeg": await asyncio.to_thread(self.steam.cover, order["appid"], order.get("wide") is True)}
        if op == "steam":
            return await self.steam_order(order)
        if op == "usb":
            return await self.usb_order(order)
        if op == "audio":
            level = order.get("level")
            if type(level) is not int or not 0 <= level <= 100:
                raise ValueError("invalid volume")
            if order.get("target") == "windows":
                return keys.display_volume(level, manual=True)
            if order.get("target") == "player":
                if await self.mpv.running():
                    await self.mpv.call("set_property", "volume", level)
                    return {"volume": level}
                if await self.chrome.running() and (video := await self.chrome.volume(level)):
                    return video
                raise ValueError("No hay vídeo activo en el PC")
            raise ValueError("invalid audio target")
        if op == "volume":
            level = order.get("level")
            if type(level) is not int or not 0 <= level <= 100:
                raise ValueError("expected a TV volume from 0 to 100")
            # Leave most of the dynamic range to the TV. Never toggle an explicit mute.
            percent = 80 + level / 5
            audio = keys.display_volume(percent)
            if await self.mpv.running():
                await self.mpv.media("full_volume")
            elif await self.chrome.running():
                await self.chrome.media("full_volume")
            return audio
        if op == "keys":
            keys.press(str(order.get("key") or ""), int(order.get("times") or 1))
            return {}
        if op == "stash":
            return {"stashed": await self.put_away()}
        if op == "restore":
            return await self.put_back(bool(order.get("close_chrome", True)))
        if op == "close":
            closed = await self._quit_mpv()
            return {"closed": await self.chrome.quit() or closed}
        if op == "sleep":
            return await self.go_to_sleep()
        if op == "update":
            package = str(order.get("package") or "")
            if not re.match(r"^https?://[^'\s]+$", package):
                raise ValueError("bad package link")
            if self.mac.active:  # nothing is replaced under a game: it waits for it to end
                self.mac.after = lambda: self._update_late(package)
                return {"waiting": True}
            await self.update(package)
            return {}
        raise ValueError(f"unknown order {op!r}")

    # --- the connection --------------------------------------------------------------------------

    async def _answer(self, ws: aiohttp.ClientWebSocketResponse, order: dict[str, Any]) -> None:
        try:
            if order.get("op") == "vision":

                async def report(stage):
                    if not ws.closed:
                        await ws.send_json({"type": "vision_progress", "id": order.get("id"), "stage": stage})

                result = await vision.compute(order.get("payload"), report)
            else:
                result = await self.handle(order)
            reply = {"type": "reply", "id": order.get("id"), "ok": True, "result": result}
        except (TimeoutError, ValueError, OSError, ChromeError, MpvError, aiohttp.ClientError) as error:
            log.warning("%s failed: %s", order.get("op"), error)
            reply = {"type": "reply", "id": order.get("id"), "ok": False, "error": str(error) or type(error).__name__}
            reply |= {"force": True} if getattr(error, "force", False) else {}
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
        async with http.ws_connect(
            http_to_ws(self.config.server), headers=headers, heartbeat=30, max_msg_size=12_000_000
        ) as ws:
            hello = {
                "type": "hello",
                "version": __version__,
                "vision": vision.public_key(),
                "name": self.config.name or platform.node(),
                "macs": await asyncio.to_thread(mac_addresses),
                "state": await self.state(),
            }
            await ws.send_json(hello)
            log.info("connected to %s", self.config.server)
            self._ws = ws
            idle = self._power_read is None or self._power_read.done()
            if idle and time.monotonic() - self._power_at > POWER_EVERY_SECONDS:
                self._power_at = time.monotonic()
                self._power_read = asyncio.create_task(self._read_power())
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
                self._ws = None
                self._motion_enabled = False
                await self._stop_motion()

    async def _on_tv(self) -> bool:
        """Whether Atalaya's player is on screen: mpv, or its Chrome (always at full screen)."""
        if self.mpv.process is not None and self.mpv.process.poll() is None:
            return True
        return await self.chrome.running()

    async def keep_pointer(self, every: float = POINTER_EVERY_SECONDS, still: float = pointer.STILL_SECONDS) -> None:
        """While the player is on the TV, look at the pointer now and then and put it away when it shows."""
        if self.pointer_api is None:
            return
        keeper = pointer.Keeper(still)
        while not self.quit.is_set():
            await asyncio.sleep(every)
            try:
                if self.awake.is_set() and await self._on_tv():
                    pointer.keep(keeper, self.pointer_api)
            except (TimeoutError, OSError, ChromeError, aiohttp.ClientError) as error:
                log.debug("could not look at the pointer: %s", error)

    async def run(self) -> None:
        await asyncio.to_thread(scalers.retire_gameup, mpv_exe())
        self.chrome = await self.chrome.current()  # the twin, if it took over last time
        alive = asyncio.create_task(asyncio.to_thread(keep_alive))
        pointer_keeper = asyncio.create_task(self.keep_pointer())
        usb_keeper = asyncio.create_task(self.keep_usb())
        self.display.start()
        layout = asyncio.create_task(displays.keep(self))
        mac_keeper = asyncio.create_task(self.mac.watch())
        stream_keeper = asyncio.create_task(self.stream.watch())
        sound_keeper = asyncio.create_task(self.sound.watch())
        try:
            await self._connect()
        finally:
            alive.cancel()
            layout.cancel()
            mac_keeper.cancel()
            stream_keeper.cancel()
            sound_keeper.cancel()
            self.display.close()
            usb_keeper.cancel()
            pointer_keeper.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await pointer_keeper

    async def _connect(self) -> None:
        """Stay connected to Atalaya until told to quit, dialling again ever more slowly when it cannot."""
        wait = RETRY_MIN_SECONDS
        # On resume the route may exist before the network is usable. Bound the handshake
        # so a single half-open connection cannot consume the whole server wake window.
        timeout = aiohttp.ClientTimeout(total=12, connect=8)
        async with aiohttp.ClientSession(timeout=timeout) as http:
            while not self.quit.is_set():
                while not self.awake.is_set() and not self.quit.is_set():  # asleep, or about to be
                    await asyncio.sleep(1.0)
                if self.quit.is_set():
                    break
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
