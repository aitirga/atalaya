"""A Windows PC on the TV, driven from the page: open a match in Chrome, the remote, and back as it was.

The PC runs atalaya-pc (the pc_agent folder: its own README), which dials into /api/pc/agent with
the key it got when it paired and follows orders over that WebSocket (see Link). Pairing: the page
asks for a one-time code (ten minutes, one use) and shows the one line to paste in PowerShell, which
fetches /pc/install.ps1 with that code: it installs uv and the agent (served from here, so the PC
runs the version this Atalaya expects), swaps the code for a key and registers the task that keeps
it running. When an agent says hello with another version, it is told to update itself.

Watching something puts the TV on: wakes it, puts the PC's input (the one webOS names «PC», after
the device it saw on it, or else the only one named by its port, «HDMI 1»; learnt by its webOS app id
once seen, like tv.py does for the Apple TV) and, at the same time, the PC puts away what it had on
screen and opens the link in Chrome at full screen. What the TV showed before is remembered, and
«back as it was» puts it back (its input, or off) while the PC closes Chrome and brings its windows
back. A PC that is off or asleep is woken with Wake-on-LAN through Home Assistant, at the MAC
addresses its agent reported, when something is opened on it or its input is put on the TV; the page
can also wake it, and put it to sleep (Windows' own sleep: its agent answers, hangs up and sleeps).
Its agent says how it sleeps and whether its network cards can wake it, which the page explains.

On the page the PC is part of its TV (Casa › TV): the TV's remote drives it while the TV shows its
input, and the esports of the TV's «Esports» tab (esports.py, esports_brief.py) are opened on it.

Steam (atalaya-pc 0.10 on, its steam.py): the agent says which games are installed and which one runs.
The house picks, from all of them, the ones the TV's «Biblioteca» shows and the ones it is playing now
(kept here, per PC); a tap there puts the TV on the PC and starts the game, on a clear screen like a
stream. The remote then says what is being played and can close it, and opens or leaves Big Picture.
Covers come from the PC's own Steam (the pictures its client keeps) or else Steam's servers, and are
kept here.

Sleeping by itself (atalaya-pc 0.12 on, which says how long nobody touched its keyboard or mouse):
a PC nobody uses is put to sleep by Atalaya, after a while of nothing (30 minutes, the house's choice),
sooner once a game was closed and nobody touched it since, or once its TV was switched off. A game
running, Big Picture or a video playing is using it, and so is anything asked from here. Switching its
TV on wakes it.

VirtualHere (atalaya-pc 0.11 on, its virtualhere.py): the controllers and keyboard of a VirtualHere hub
are taken by the PC when anything is opened on it (a game before it starts) and kept from then on; the
page says whether they are all with the PC and can leave some out (by name), take them now or let go.

Played on a Mac (atalaya-pc 0.16 on, its mac_play.py): mac_play.py asks the PC for a game with its monitor
ready to be streamed, and the Mac (macs.py) for Moonlight. The TV is not touched, and meanwhile nothing else
is opened on the PC nor is it put to sleep.

None of this answers from outside the house (the public door): neither the pairing nor the agent.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import gzip
import hashlib
import io
import itertools
import json
import re
import secrets
import tarfile
import time
import tomllib
from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit, urlunsplit

import aiohttp
from aiohttp import WSMsgType, web

from . import bertso, kick
from . import tv as tv_mod
from .access import ACCESS, DEVICE
from .appliances import Appliance, is_streamer_input
from .assistant_routes import _body, _fail, _same_origin
from .hub import Hub, HubError, log
from .viewer import normalize_address, pc_seen
from .volume import percent

AGENT_DIR = Path(__file__).resolve().parent.parent / "pc_agent"
INSTALL_SCRIPT = Path(__file__).resolve().parent / "pc_install.ps1"
CODE_SECONDS = 600
CODE_TRIES = 10
ORDER_SECONDS = 45.0
SNAPSHOT_SECONDS = 15.0  # the PC hides the layer and takes the screen
WAKE_SECONDS = 90.0  # how long a PC woken by Wake-on-LAN may take to connect
WAKE_RETRY_DELAYS = (4.0, 12.0, 24.0)  # intervals between packets while still offline
INPUT_WAIT_SECONDS = 6.0
INPUT_TRIES = 2
NETWORK_WAKE_SECONDS = 10.0  # Wake-on-LAN alone first: it leaves the TV's input alone
LATE_SECONDS = 300.0  # a TV switched on by hand within this long still gets the PC's input
# A console woken over HDMI-CEC with the TV (a PlayStation) can take the TV to its input a second or two
# after it reached the PC's: for a while the PC's input is watched and put back when that happens.
HOLD_SECONDS = 25.0  # one fixed window, including all corrections
HOLD_TRIES = 4
HOLD_SETTLE_SECONDS = 0.4  # give a transient source change or an explicit choice time to settle
MAX_URL = 2048
BUSY = "El PC está ocupado con una partida"  # one played on a Mac, which only its person knows of
MAX_NAME = 60
MEDIA = frozenset({"play_pause", "play", "pause", "mute", "back10", "fwd10", "live", "fullscreen"})
KEYS = frozenset({"volume_up", "volume_down", "volume_mute", "media_play_pause", "media_next", "media_previous"})
# The remote's jumps and speeds, the only ones sent: a jump says how far it went, never how much is left.
JUMPS = frozenset({-600, -120, -30, -10, 10, 30, 120, 600})
RATES = (1.0, 1.25, 1.5, 2.0, 4.0)
MAX_AT = 24 * 3600  # a moment inside a video, for jumping to a match in a whole day's broadcast
AGENT_JUMP = 3600  # the most the agent moves a video in one go: farther, it is moved in several
MPV_SCALERS = ("performance", "balanced", "performance_sharp", "balanced_sharp", "detail", "temporal")
PLAYERS = frozenset({"chrome", "mpv"})  # what may play YouTube and Twitch on the PC
BOARDS = frozenset({"now", "table", "today", "hide"})  # what Atalaya's layer on the TV can show
PLAIN_INPUT = tv_mod._PLAIN_INPUT  # noqa: SLF001 - «HDMI 1»: an input named only by its port
# An HDMI input webOS names after the kind of device it saw on it: «PC», «PlayStation», «Switch2 Game Console».
DEVICE_INPUT = re.compile(r"^\s*(pc|computer|playstation|xbox)\b|console", re.I)
PC_INPUT = re.compile(r"^\s*(pc|computer)\s*$", re.I)
# Steam (atalaya-pc 0.10 on).
GAMES_VERSION = (0, 10)
LSFG_VERSION = (0, 14)
USB_VERSION = (0, 11)  # VirtualHere
USB_ACTIONS = frozenset({"connect", "release", "check"})
MAX_USB_SKIP = 20
MAC_VERSION = (0, 16)  # a game played on a Mac
AUTO_SLEEP_VERSION = (0, 12)  # the agent says how many minutes nobody touched the PC
IDLE_CHOICES = (15, 30, 60, 120)  # minutes of nothing before it is put to sleep
GAME_CLOSED_MINUTES = 5  # after a game closes, with nobody touching it since
TV_OFF_MINUTES = 3  # after its TV was switched off, with nobody touching it
DARK_SECONDS = 60.0  # tolerate display mode changes, HDMI renegotiation and brief dimming
KEEP_EVERY_SECONDS = 20.0  # how often the PCs and their TVs are looked at
# What Atalaya asks by itself (reading games, covers, the controllers, sleeping…): not somebody using the PC.
QUIET_OPS = frozenset(
    {"vision", "games", "game_cover", "usb", "sleep", "diagnose", "snapshot", "scout", "scout_recording"}
)
GAMES_FRESH_SECONDS = 120.0  # the games the agent said are asked again when the page wants them after this long
MAX_GAMES = 3000
STEAM_ACTIONS = frozenset({"bigpicture", "close_bigpicture", "quit_game", "start", "shutdown"})
COVER_URLS = (
    "https://shared.fastly.steamstatic.com/store_item_assets/steam/apps/{appid}/{name}",
    "https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/{name}",
)
STORE_DETAILS = "https://store.steampowered.com/api/appdetails?appids={appid}&filters=basic"
STEAM_IMAGES = re.compile(r"^https://[a-z0-9.-]+\.(steamstatic\.com|akamaihd\.net)/")
MAX_COVER = 2_000_000
COVER_RETRY_SECONDS = 86400.0  # a game with no cover anywhere is looked for again after a day
_IMAGE_MAGIC = (b"\xff\xd8\xff", b"\x89PNG")


class PcError(ValueError):
    """The PC cannot do what was asked (not paired, not connected, refused).

    `force`: something is in the way, and the same asked again with force takes its place (mac_play.py).
    """

    def __init__(self, message: str, force: bool = False) -> None:
        super().__init__(message)
        self.force = force


def in_use(state: dict[str, Any]) -> str | None:
    """What keeps the PC in use, as its agent says: a game, Big Picture, a video playing; None when nothing."""
    steam = state.get("steam") if isinstance(state.get("steam"), dict) else {}
    if steam.get("game") or steam.get("closing"):
        return "game"
    if steam.get("bigpicture"):
        return "bigpicture"
    page = state.get("page") if isinstance(state.get("page"), dict) else {}
    video = page.get("video") if isinstance(page.get("video"), dict) else None
    if video and not video.get("paused") and not video.get("ended"):
        return "video"
    if mac_session(state) or (state.get("mac") or {}).get("clients"):
        return "mac"
    return None


def mac_session(state: dict[str, Any]) -> dict[str, Any] | None:
    """The game of this PC being played on a Mac, as its agent says it: {id, appid, name, phase, left…}."""
    mac = state.get("mac")
    session = mac.get("session") if isinstance(mac, dict) else None
    return session if isinstance(session, dict) else None


def at_least(version: str | None, wanted: tuple[int, int]) -> bool:
    """Whether an agent's version is `wanted` (major, minor) or newer."""
    try:
        return tuple(int(part) for part in str(version or "").split(".")[:2]) >= wanted
    except ValueError:
        return False


def draws_blocks(version: str | None) -> bool:
    """Whether an agent of that version draws the AI's boards block by block (atalaya-pc 0.3 on)."""
    return at_least(version, (0, 3))


SNAPSHOT_CHARS = 260_000  # a snapshot's base64 at most (the agent keeps it under 200 000)
_BASE64 = re.compile(r"[A-Za-z0-9+/]+={0,2}")


def agent_version(folder: Path = AGENT_DIR) -> str:
    try:
        return str(tomllib.loads((folder / "pyproject.toml").read_text())["project"]["version"])
    except (OSError, KeyError, ValueError):
        return "0.0.0"


def agent_package(folder: Path = AGENT_DIR, name: str = "atalaya_pc") -> tuple[str, bytes]:
    """The agent as a source package (atalaya_pc-0.1.0.tar.gz) that uv installs on the PC."""
    version = agent_version(folder)
    root = f"{name}-{version}"
    buffer = io.BytesIO()
    # A fixed date, so that the same folder always gives the same bytes. The Mac's agent links to this one's
    # chrome.py: what goes in the package is the file.
    with (
        gzip.GzipFile(fileobj=buffer, mode="wb", mtime=0) as packed,
        tarfile.open(fileobj=packed, mode="w", dereference=True) as tar,
    ):
        for path in sorted(folder.rglob("*")):
            if path.is_dir() or "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            info = tar.gettarinfo(str(path), f"{root}/{path.relative_to(folder).as_posix()}")
            info.mtime, info.uid, info.gid, info.uname, info.gname = 0, 0, 0, "", ""
            with path.open("rb") as handle:
                tar.addfile(info, handle)
    return f"{root}.tar.gz", buffer.getvalue()


def jump_said(seconds: int) -> str:
    """+30 s, −2 min: what the TV says for a jump."""
    sign = "+" if seconds > 0 else "−"
    size = abs(seconds)
    return f"{sign}{size // 60} min" if size >= 60 and size % 60 == 0 else f"{sign}{size} s"


def clock_said(seconds: int) -> str:
    """1:02:30, 12:05: a moment inside a video."""
    hours, rest = divmod(int(seconds), 3600)
    return f"{hours}:{rest // 60:02d}:{rest % 60:02d}" if hours else f"{rest // 60}:{rest % 60:02d}"


def video_mark(url: str | None) -> str | None:
    """What names one video in its address, else None.

    YouTube's v=…, Twitch's videos/…, Kick's videos/<uuid>, a bertso session.
    """
    if slug := bertso.session_of(url):
        return "bz:" + slug
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    path = parts.path.strip("/").split("/")
    if host == "youtube.com" and path[0] == "watch":
        return "yt:" + (parse_qs(parts.query).get("v") or [""])[0] or None
    if host == "youtu.be" and path[0]:
        return "yt:" + path[0]
    if host == "twitch.tv" and len(path) > 1 and path[0] == "videos":
        return "tv:" + path[1]
    if uuid := kick.video_of(url):
        return "kv:" + uuid
    return None


def at_link(url: str, seconds: int) -> str:
    """A video's address that opens at a moment: YouTube's t=3723s, Twitch's t=1h2m3s."""
    parts = urlsplit(url)
    query = [(key, value) for key, value in parse_qsl(parts.query) if key != "t"]
    if seconds > 0:
        hours, rest = divmod(int(seconds), 3600)
        twitch = (parts.hostname or "").endswith("twitch.tv")
        query.append(("t", f"{hours}h{rest // 60}m{rest % 60}s" if twitch else f"{int(seconds)}s"))
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), ""))


def rate_said(rate: float) -> str:
    return f"{rate:g}×".replace(".", ",")


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _appid(value: Any) -> bool:
    """A Steam app id: a whole number, never a bool or a string."""
    return type(value) is int and 0 < value < 2**32


def _is_image(data: bytes | None) -> bool:
    return bool(data) and len(data) <= MAX_COVER and data.startswith(_IMAGE_MAGIC)


async def _steam_cover(appid: int, name: str) -> bytes | None:
    """A game's picture from Steam's servers, None when they have none."""
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": "Atalaya"}) as http:
            for url in COVER_URLS:
                async with http.get(url.format(appid=appid, name=name)) as answer:
                    if answer.status == 200 and (answer.content_length or 0) <= MAX_COVER:
                        data = bytearray()
                        async for chunk in answer.content.iter_chunked(65536):
                            data += chunk
                            if len(data) > MAX_COVER:
                                break
                        if _is_image(bytes(data)):
                            return bytes(data)
    except (aiohttp.ClientError, TimeoutError) as error:
        log.info("could not get the cover of Steam's %d: %s", appid, error)
    return None


async def _store_header(appid: int) -> bytes | None:
    """A newer game's wide header, whose address has a hash in it: the Steam store says where it is."""
    timeout = aiohttp.ClientTimeout(total=10)
    try:
        async with aiohttp.ClientSession(timeout=timeout, headers={"User-Agent": "Atalaya"}) as http:
            async with http.get(STORE_DETAILS.format(appid=appid)) as answer:
                found = await answer.json(content_type=None) if answer.status == 200 else None
            data = ((found or {}).get(str(appid)) or {}).get("data") if isinstance(found, dict) else None
            url = data.get("header_image") if isinstance(data, dict) else None
            if not isinstance(url, str) or not STEAM_IMAGES.match(url):
                return None
            async with http.get(url) as answer:
                if answer.status != 200 or (answer.content_length or 0) > MAX_COVER:
                    return None
                image = await answer.read()
                return image if _is_image(image) else None
    except (aiohttp.ClientError, TimeoutError, ValueError) as error:
        log.info("could not ask the Steam store about %d: %s", appid, error)
    return None


def library(item: Any) -> list[dict[str, Any]]:
    """The games the TV's library shows: those being played first, then the rest, the ones played last first."""
    known = {game["appid"]: game for game in item.games}
    chosen = [appid for appid in dict.fromkeys([*item.playing, *item.shown]) if appid in known]
    games = [{**known[appid], "playing": appid in item.playing} for appid in chosen]
    games.sort(key=lambda game: (not game["playing"], -game.get("last_played", 0), game["name"].lower()))
    return games


def guess_input(tv: Appliance, states: dict[str, Any]) -> str | None:
    """The PC's input: the one the TV names «PC», or else the only one named after its port and not the Apple TV's."""
    sources = [str(s) for s in ((states.get(tv.roles.get("media", "")) or {}).get("a") or {}).get("source_list") or []]
    named = [s for s in sources if PC_INPUT.match(s)]
    if len(named) == 1:
        return named[0]
    plain = [s for s in sources if PLAIN_INPUT.match(s) and s != tv.streamer_input and not is_streamer_input(s)]
    return plain[0] if len(plain) == 1 else None


def inputs_of(tv: Appliance, states: dict[str, Any]) -> list[str]:
    """The TV's HDMI inputs, by the name it gives them now (port or device), for the page to choose the PC's."""
    sources = ((states.get(tv.roles.get("media", "")) or {}).get("a") or {}).get("source_list") or []
    return [str(s) for s in sources if PLAIN_INPUT.match(str(s)) or DEVICE_INPUT.search(str(s))]


@dataclass
class Paired:
    id: str
    name: str
    token: str  # its key's hash
    paired: float
    macs: list[str] = field(default_factory=list)
    tv: str | None = None  # the TV it is plugged into
    input: str | None = None  # that TV's input for it («HDMI 1»)
    input_app: str | None = None  # the webOS app of that input (com.webos.app.hdmi1), once seen
    before: dict[str, Any] | None = None  # what the TV showed before the PC was put on it
    skip_ads: bool = True  # YouTube's «Skip» pressed by itself on this PC
    upscale: bool = True  # Chrome may have NVIDIA's driver upscale its videos to the screen (RTX Video)
    lsfg: bool = False  # frame generation after the player scales the video
    scaler: str = "auto"  # remembered while upscale is off
    player: str = "chrome"  # what plays YouTube and Twitch: Chrome, or mpv with a neural upscaler (an experiment)
    slept: float | None = None  # when it was put to sleep from here, until it connects again
    power: dict[str, Any] | None = None  # how it sleeps and its network cards, as its agent last said
    games: list[dict[str, Any]] = field(default_factory=list)  # its Steam games, as its agent last said
    games_read: float | None = None  # when
    shown: list[int] = field(default_factory=list)  # the games the TV's library shows
    playing: list[int] = field(default_factory=list)  # the ones the house is playing now (shown first)
    usb_keep: bool = True  # VirtualHere's devices taken when something is opened, and kept
    sleep_tv: bool = True  # putting the PC to sleep switches off the TV showing it
    usb_skip: list[str] = field(default_factory=list)  # those left out, by name
    auto_sleep: bool = True  # put to sleep when nobody uses it
    idle_minutes: int = 30  # after this long
    vision_key: str | None = None
    wake_with_tv: bool = True  # woken when its TV is switched on


class Link:
    """One connected agent: its socket, the orders waiting for an answer and what it last showed."""

    def __init__(self, ws: web.WebSocketResponse, base: str = "") -> None:
        self.ws = ws
        self.base = base  # how the agent reached Atalaya («http://192.168.1.10:8099»): Atalaya's pages it opens
        self.version = ""
        self.state: dict[str, Any] = {}
        self.since = time.time()
        self.used = time.monotonic()  # when it was last seen in use, or asked something from here
        self.game: int | None = None  # the game running, as last looked at
        self.game_closed: float | None = None  # when the last one closed (monotonic)
        self.lsfg = False
        self.vision_key: str | None = None
        self.volume_revision = 0
        self._ids = itertools.count(1)
        self._waiting: dict[int, asyncio.Future[Any]] = {}
        self._progress: dict[int, Callable[[str], None]] = {}

    async def motion(self, on: bool) -> None:
        # The socket reader also calls this on TV input changes. It cannot await its own reply.
        await self.ws.send_json({"id": 0, "op": "lsfg", "on": on})
        self.lsfg = on

    async def ask(
        self, op: str, seconds: float = ORDER_SECONDS, *, on_progress: Callable[[str], None] | None = None, **args: Any
    ) -> Any:
        number = next(self._ids)
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._waiting[number] = future
        if on_progress:
            self._progress[number] = on_progress
        if op not in QUIET_OPS:  # somebody is using it: not put to sleep for a while
            self.used = time.monotonic()
        try:
            await self.ws.send_json({"id": number, "op": op, **args})
            return await asyncio.wait_for(future, seconds)
        except TimeoutError:
            raise PcError("the PC did not answer") from None
        except ConnectionError:
            raise PcError("the PC is not connected") from None
        finally:
            self._waiting.pop(number, None)
            self._progress.pop(number, None)

    def vision_progress(self, message):
        key, stage = message.get("id"), message.get("stage")
        if (
            type(key) is int
            and key in self._progress
            and isinstance(stage, str)
            and re.fullmatch(r"loading|sam2|sam31|giant|large|body3d|packing|(?:mask|mesh)-[1-8]-[1-8]", stage)
        ):
            self._progress[key](stage)

    def answered(self, message: dict[str, Any]) -> None:
        future = self._waiting.get(message.get("id"))  # type: ignore[arg-type]
        if future is None or future.done():
            return
        if message.get("ok"):
            future.set_result(message.get("result"))
        else:
            future.set_exception(PcError(str(message.get("error") or "the PC refused"), message.get("force") is True))

    def drop(self) -> None:
        for future in self._waiting.values():
            if not future.done():
                future.set_exception(PcError("the PC went away"))


class Pcs:
    def __init__(self, hub: Hub, appliances: Callable[[], list[Appliance]], path: Path | None) -> None:
        self.hub = hub
        self.appliances = appliances
        self.path = path
        self.paired: dict[str, Paired] = {}
        self.links: dict[str, Link] = {}
        self._agent_ready = asyncio.Event()
        self.code: tuple[str, float, int] | None = None  # the one-time code, until when, tries left
        self.on_change: Callable[[], None] = lambda: None
        self._choices: dict[str, tv_mod.SourceChoice] = {}
        self._holds: dict[str, asyncio.Task[None]] = {}  # PC id -> keeping the TV on its input a while
        self._late: dict[str, asyncio.Task[None]] = {}  # PC id -> waiting for a TV that did not switch on
        self._waking: dict[str, float] = {}  # PC id -> until when a PC just woken is waited for
        self._computing: set[str] = set()
        self._quiet_wake: set[str] = set()
        self._wake_retries: dict[str, asyncio.Task[None]] = {}
        self._missed: set[str] = set()  # PCs woken that did not connect in time: the page says so
        # What the layer's boards show ({view, game, tournament} -> {title, rows}), from the esports
        # briefing; built here, so the phone never sends text of its own to the TV.
        self.boards: Callable[[dict[str, Any]], Awaitable[dict[str, Any] | None]] | None = None
        # Who wants to know what the PCs play (episodes.py, where a video was left): each PC's page as it
        # reports it, and every address opened with the person who asked (None: not known).
        self.on_state: list[Callable[[dict[str, Any] | None], None]] = []
        self.on_open: list[Callable[[str, str | None], None]] = []
        self.on_link: list[Callable[[str, dict[str, Any]], None]] = []  # each PC's whole state, as it says it
        self.macs: Callable[[], dict[str, Any]] | None = None  # what the page sees of the Macs (mac_play.py)
        self._covers: dict[str, tuple[float, bytes]] = {}  # with nowhere to keep them (the demo house)
        self._started = time.time()  # a cover missing before a restart (a new version) is looked for again
        self._reading: dict[str, asyncio.Future[Any]] = {}  # PC id -> asking its agent for its games
        self._background: set[asyncio.Task[Any]] = set()
        self._tv_seen: dict[str, bool | None] = {}  # PC id -> whether its TV was on, last looked at
        self._tv_off_at: dict[str, float] = {}  # PC id -> since when its TV is off (monotonic)
        self._dark_since: dict[str, float] = {}
        self._load()

    # --- what is kept ----------------------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            raw = json.loads(self.path.read_text())
            self.paired = {item["id"]: Paired(**item) for item in raw.get("pcs") or []}
            for item in self.paired.values():
                if item.scaler == "gameup":  # retired, including a remembered choice while disabled
                    item.scaler = "auto"
        except FileNotFoundError:
            pass
        except (OSError, ValueError, TypeError, KeyError) as error:
            log.warning("could not read the PCs in %s: %s", self.path, error)

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps({"pcs": [asdict(item) for item in self.paired.values()]}, indent=1))
        except OSError as error:
            log.warning("could not keep the PCs: %s", error)

    def changed(self, save: bool = True) -> None:
        if save:
            self._save()
        self.on_change()

    # --- what the page sees ----------------------------------------------------------------------

    def describe(self) -> dict[str, Any]:
        code = self.code if self.code and self.code[1] > time.time() else None
        pcs = []
        for item in self.paired.values():
            link = self.links.get(item.id)
            tv = self._tv(item)
            pcs.append(
                {
                    "id": item.id,
                    "name": item.name,
                    "online": link is not None,
                    "version": link.version if link else None,
                    "state": link.state if link else {},
                    "tv": tv.id if tv else None,
                    "input": self._input(item, tv) if tv else None,
                    "inputs": inputs_of(tv, self.hub.states) if tv else [],
                    # The page reads it again from the TV's own state (media, input, input_app) as that
                    # changes: this one is sent only when the PC changes, and an asleep PC says nothing.
                    "on_tv": bool(tv and self._shows_pc(item, tv)),
                    "media": tv.roles["media"] if tv else None,
                    "input_app": item.input_app,
                    "before": bool(item.before),
                    "wakes": bool(item.macs),
                    "asleep": link is None and item.slept is not None,
                    "waking": link is None and self._waking.get(item.id, 0.0) > time.time(),
                    "missed": link is None and item.id in self._missed,
                    "power": item.power,
                    "skip_ads": item.skip_ads,
                    "upscale": item.upscale,
                    "lsfg": item.lsfg,
                    "scaler": item.scaler,
                    "player": item.player,
                    "usb_keep": item.usb_keep,
                    "sleep_tv": item.sleep_tv,
                    "auto_sleep": item.auto_sleep,
                    "idle_minutes": item.idle_minutes,
                    "wake_with_tv": item.wake_with_tv,
                    "usb_skip": item.usb_skip,
                    "games": library(item),
                    "steam": bool(item.games) or bool((link.state if link else {}).get("steam")),
                }
            )
        return {
            "pcs": pcs,
            "pairing": {"code": code[0], "until": code[1]} if code else None,
            "mac": self.macs() if self.macs is not None else None,
        }

    def not_on_mac(self, item: Paired) -> None:
        """Refuse what would take the PC's screen from a game played on a Mac, before the TV is touched."""
        link = self.links.get(item.id)
        session = mac_session(link.state) if link else None
        if session:
            raise PcError(BUSY)

    def kept_from(self, pc_id: str, person: str | None) -> None:
        """Refuse what would end a game played on a Mac to anybody else: they are not told that it is on."""
        link = self.links.get(pc_id)
        if link is None or self.macs is None or not mac_session(link.state):
            return
        if person is None or self.macs().get("person") != person:
            raise PcError(BUSY)

    # --- pairing ---------------------------------------------------------------------------------

    def new_code(self) -> dict[str, Any]:
        code = f"{secrets.randbelow(1_000_000):06d}"
        self.code = (code, time.time() + CODE_SECONDS, CODE_TRIES)
        self.changed(save=False)
        return {"code": code, "until": self.code[1]}

    def cancel_code(self) -> None:
        self.code = None
        self.changed(save=False)

    def code_valid(self, code: str) -> bool:
        return bool(self.code and self.code[1] > time.time() and secrets.compare_digest(self.code[0], code))

    def pair(self, code: str, name: str) -> tuple[Paired, str]:
        """Swap the one-time code for a key: a new PC, or the one of the same name paired again."""
        if not self.code or self.code[1] <= time.time():
            raise PcError("no code is waiting: ask Atalaya for a new one")
        if not secrets.compare_digest(self.code[0], code.strip()):
            left = self.code[2] - 1
            self.code = (self.code[0], self.code[1], left) if left > 0 else None
            self.changed(save=False)
            raise PcError("wrong code")
        self.code = None
        name = " ".join(name.split())[:MAX_NAME] or "PC"
        token = secrets.token_urlsafe(32)
        same = next((item for item in self.paired.values() if item.name == name), None)
        if same is not None:
            same.token = _hash(token)
            same.vision_key = None
            item = same
            if (link := self.links.pop(same.id, None)) is not None:
                asyncio.ensure_future(link.ws.close())
        else:
            item = Paired(secrets.token_hex(4), name, _hash(token), time.time())
            self.paired[item.id] = item
        tv = self._tv(item)
        if tv and not item.input:
            item.tv, item.input = tv.id, guess_input(tv, self.hub.states)
        log.info("paired the PC %s", name)
        self.changed()
        return item, token

    def by_token(self, token: str) -> Paired | None:
        hashed = _hash(token)
        return next((item for item in self.paired.values() if secrets.compare_digest(item.token, hashed)), None)

    def forget(self, pc_id: str) -> None:
        self._stop_wake(pc_id)
        self._cancel_input(pc_id)
        self.paired.pop(pc_id, None)
        if (link := self.links.pop(pc_id, None)) is not None:
            asyncio.ensure_future(link.ws.close())
        self.changed()

    def settle(self, pc_id: str, body: dict[str, Any]) -> Paired:
        """Change what the page may change: its name, its TV, that TV's input for it, skipping ads, upscaling."""
        item = self.get(pc_id)
        player = body.get("player", item.player)
        mode = body.get("scaler", item.scaler)
        if not isinstance(player, str) or player not in PLAYERS:
            raise PcError(f"the player is one of {sorted(PLAYERS)}")
        if mode not in ("auto", "vsr", *MPV_SCALERS):
            raise PcError("unknown scaler")
        if "usb_skip" in body:
            skip = body["usb_skip"]
            if not isinstance(skip, list) or len(skip) > MAX_USB_SKIP or not all(isinstance(n, str) for n in skip):
                raise PcError("usb_skip is a list of device names")
            item.usb_skip = [" ".join(name.split())[:80] for name in skip if name.strip()]
        minutes = body.get("idle_minutes", item.idle_minutes)
        if isinstance(minutes, bool) or minutes not in IDLE_CHOICES:
            raise PcError(f"idle_minutes is one of {list(IDLE_CHOICES)}")
        for key in ("skip_ads", "upscale", "lsfg", "usb_keep", "sleep_tv", "auto_sleep", "wake_with_tv"):
            if key in body and not isinstance(body[key], bool):
                raise PcError(f"{key} must be true or false")
        if "scaler" in body and mode in MPV_SCALERS:
            player = "mpv"
        elif player == "chrome" and mode in MPV_SCALERS:
            mode = "auto"
        item.player, item.scaler = player, mode
        item.skip_ads = body.get("skip_ads", item.skip_ads)
        item.usb_keep = body.get("usb_keep", item.usb_keep)
        item.sleep_tv = body.get("sleep_tv", item.sleep_tv)
        item.auto_sleep = body.get("auto_sleep", item.auto_sleep)
        item.idle_minutes = minutes
        item.wake_with_tv = body.get("wake_with_tv", item.wake_with_tv)
        item.lsfg = body.get("lsfg", item.lsfg)
        item.upscale = body.get("upscale", item.upscale)
        if isinstance(body.get("name"), str) and body["name"].strip():
            item.name = " ".join(body["name"].split())[:MAX_NAME]
        if "tv" in body:
            tv = tv_mod.tv_of(self.appliances(), str(body["tv"]))
            item.tv, item.input, item.input_app = tv.id, guess_input(tv, self.hub.states), None
        if "input" in body:
            tv = self._tv(item)
            if tv is None:
                raise PcError("the PC is on no TV")
            value = str(body["input"] or "")
            if value and value not in inputs_of(tv, self.hub.states):
                raise PcError(f"the TV has no input {value!r}")
            item.input, item.input_app = value or None, None
        if "tv" in body or "input" in body:
            self._cancel_input(pc_id)
            item.before = None
        if "sleep_tv" in body:
            self._dark_since.pop(pc_id, None)
        self.changed()
        return item

    # --- the TV ----------------------------------------------------------------------------------

    def get(self, pc_id: str) -> Paired:
        item = self.paired.get(pc_id)
        if item is None:
            raise PcError("no such PC")
        return item

    def _tv(self, item: Paired) -> Appliance | None:
        tvs = [a for a in self.appliances() if a.kind == "tv" and a.roles.get("media")]
        return next((a for a in tvs if a.id == item.tv), None) or (tvs[0] if len(tvs) == 1 else None)

    def _input(self, item: Paired, tv: Appliance) -> str | None:
        return item.input or guess_input(tv, self.hub.states)

    def _shows_pc(self, item: Paired, tv: Appliance) -> bool:
        state = self.hub.states.get(tv.roles["media"]) or {}
        if state.get("s") not in tv_mod.TV_ON_STATES:
            return False
        return self._matches(item, self._input(item, tv), state.get("a") or {})

    @staticmethod
    def _matches(item: Paired, label: str | None, attributes: dict[str, Any]) -> bool:
        if item.input_app and attributes.get("app_id"):
            return attributes["app_id"] == item.input_app
        return bool(label and attributes.get("source") == label)

    def release_input(self, media: str) -> None:
        """A deliberate source selection overrides the temporary HDMI-CEC guard."""
        for item in self.paired.values():
            tv = self._tv(item)
            if tv and tv.roles.get("media") == media:
                self._cancel_input(item.id)

    def _cancel_input(self, pc_id: str) -> None:
        self._dark_since.pop(pc_id, None)
        choice = self._choices.pop(pc_id, None)
        if choice and choice.current:
            tv_mod.cancel_choice(choice.media)
        for tasks in (self._holds, self._late):
            if task := tasks.pop(pc_id, None):
                task.cancel()

    def _choose(self, item: Paired) -> tv_mod.SourceChoice | None:
        tv = self._tv(item)
        if not tv:
            return None
        self._cancel_input(item.id)
        choice = tv_mod.SourceChoice(self.hub, tv)
        self._choices[item.id] = choice
        return choice

    async def _put_tv(
        self, item: Paired, choice: tv_mod.SourceChoice | None, *, refresh: bool = False
    ) -> dict[str, Any]:
        if choice is None:
            return {"tv_on": None, "input": None}
        return await choice.run(lambda: self._switch_tv(item, choice.tv, refresh))

    async def _switch_tv(self, item: Paired, tv: Appliance, refresh: bool) -> dict[str, Any]:
        """Turn the TV on and put the PC's input; remember what it showed, the first time."""
        media = tv.roles["media"]
        label = self._input(item, tv)
        state = self.hub.states.get(media) or {}
        already = self._shows_pc(item, tv)
        if not already:
            attributes = state.get("a") or {}
            item.before = {
                "on": state.get("s") in tv_mod.TV_ON_STATES,
                "source": attributes.get("source"),
                "app_id": attributes.get("app_id"),
            }
            self._save()
        if state.get("s") not in tv_mod.TV_ON_STATES and not await self._wake_tv(tv):
            log.warning("the TV did not switch on for the PC %s: its input goes on when it does", item.name)
            task = self._late[item.id] = asyncio.ensure_future(self._put_late(item, tv))
            task.add_done_callback(
                lambda done: self._late.pop(item.id, None) if self._late.get(item.id) is done else None
            )
            return {"tv_on": False, "input": label, "late": True}
        return await self._put_input(item, tv, refresh=refresh and already)

    async def _wake_tv(self, tv: Appliance) -> bool:
        """Switch the TV on. Wake-on-LAN first, which leaves its input alone; but an LG just switched off
        ignores it for a minute or two, so then the Apple TV of the same TV too: woken, it switches the TV
        on over HDMI-CEC (to its own input: the PC's is put right after, and held there)."""
        media = tv.roles["media"]
        try:
            await self.hub.call_service("media_player", "turn_on", {"entity_id": [media]}, {})
        except HubError as error:
            log.warning("could not wake %s by network: %s", tv.name, error)
        on = lambda state, _attributes: state in tv_mod.TV_ON_STATES  # noqa: E731
        if await tv_mod._wait(self.hub, media, on, NETWORK_WAKE_SECONDS):  # noqa: SLF001
            return True
        streamer, remote = tv.roles.get("streamer"), tv.roles.get("streamer_remote")
        if streamer:
            log.info("%s does not wake by the network: waking it through the Apple TV", tv.name)
            if remote and (self.hub.states.get(streamer) or {}).get("s") == "unavailable":
                await self.hub.call_service("remote", "turn_on", {"entity_id": [remote]}, {})  # reconnects
            await self.hub.call_service("media_player", "turn_on", {"entity_id": [streamer]}, {})
        return await tv_mod._tv_wakes(self.hub, media, remote if streamer else None)  # noqa: SLF001

    async def _put_late(self, item: Paired, tv: Appliance) -> None:
        """A TV that did not switch on in time: when somebody does switch it on, the PC's input goes on."""
        media = tv.roles["media"]
        on = lambda state, _attributes: state in tv_mod.TV_ON_STATES  # noqa: E731
        try:
            if await tv_mod._wait(self.hub, media, on, LATE_SECONDS):  # noqa: SLF001
                log.info("the TV switched on at last: putting the PC %s's input", item.name)
                await self._put_input(item, tv)
                self.changed()
        except HubError as error:
            log.warning("could not put the PC %s's input on the TV: %s", item.name, error)

    async def _select(self, item: Paired, tv: Appliance, *, refresh: bool = False) -> bool:
        """Check the live input after each command. A booting LG may initially reject or ignore it."""
        media = tv.roles["media"]
        target = {"entity_id": [media]}

        def there(state: Any, attributes: dict[str, Any]) -> bool:
            return state in tv_mod.TV_ON_STATES and self._matches(item, self._input(item, tv), attributes)

        for attempt in range(INPUT_TRIES):
            state = self.hub.states.get(media) or {}
            attributes = state.get("a") or {}
            if state.get("s") not in tv_mod.TV_ON_STATES:
                return False
            if there(state["s"], attributes) and not (refresh and attempt == 0):
                return True
            label = self._input(item, tv)
            listed = attributes.get("source_list") or []
            if not label and not item.input_app and listed:
                return False
            # Select by the stable port first. If that did not work, try its current name.
            try:
                if item.input_app and not (attempt and label and label in listed):
                    data = {"command": "system.launcher/launch", "payload": {"id": item.input_app}}
                    await self.hub.call_service("webostv", "command", target, data)
                elif label:
                    await self.hub.call_service("media_player", "select_source", target, {"source": label})
            except HubError as error:
                log.warning("could not select the input for %s (attempt %s): %s", item.name, attempt + 1, error)
            if await tv_mod._wait(self.hub, media, there, INPUT_WAIT_SECONDS):  # noqa: SLF001
                return True
        return self._shows_pc(item, tv)

    async def _put_input(self, item: Paired, tv: Appliance, *, refresh: bool = False) -> dict[str, Any]:
        """Resolve the source after wake, when the TV has its list of inputs again."""
        media = tv.roles["media"]
        shown = await self._select(item, tv, refresh=refresh)
        label = self._input(item, tv)
        state = self.hub.states.get(media) or {}
        attributes = state.get("a") or {}
        app_id = str(attributes.get("app_id") or "")
        if shown:
            if not item.input_app and tv_mod.HDMI_APP.match(app_id) and attributes.get("source") == label:
                item.input_app = app_id
                self._save()
            self._holds[item.id] = asyncio.create_task(self._hold(item, tv))
        else:
            log.warning("TV did not switch to %s (wanted %s, got %s)", item.name, item.input_app or label, app_id)
        return {"tv_on": state.get("s") in tv_mod.TV_ON_STATES, "input": label or item.input_app, "shown": shown}

    async def _hold(self, item: Paired, tv: Appliance) -> None:
        """Correct repeated HDMI-CEC takeovers during startup, never extending the original deadline."""
        media = tv.roles["media"]
        try:
            async with asyncio.timeout(HOLD_SECONDS):
                corrections = 0
                while corrections < HOLD_TRIES:
                    while self._shows_pc(item, tv):
                        await self.hub.wait_for_update(media, tv_mod.POLL_SECONDS)
                    await asyncio.sleep(HOLD_SETTLE_SECONDS)
                    state = self.hub.states.get(media) or {}
                    if state.get("s") not in tv_mod.TV_ON_STATES:
                        return
                    source = (state.get("a") or {}).get("source")
                    if not source or self._shows_pc(item, tv):
                        continue
                    corrections += 1
                    log.info("the TV left the PC %s's input for %s: putting it back", item.name, source)
                    if not await self._select(item, tv):
                        log.warning("the TV did not return to the PC %s", item.name)
                        return
        except TimeoutError:
            pass
        finally:
            if self._holds.get(item.id) is asyncio.current_task():
                del self._holds[item.id]

    async def _tv_back(self, item: Paired) -> dict[str, Any]:
        """Put the TV back as it was before the PC: its input, or off."""
        self._cancel_input(item.id)
        before, item.before = item.before, None
        self._save()
        tv = self._tv(item)
        if not before or tv is None or not self._shows_pc(item, tv):
            return {"tv": None}  # somebody changed the TV meanwhile: it is left as they left it
        media = tv.roles["media"]
        if not before.get("on"):
            await self.hub.call_service("media_player", "turn_off", {"entity_id": [media]}, {})
            return {"tv": "off"}
        app_id = str(before.get("app_id") or "")
        listed = ((self.hub.states.get(media) or {}).get("a") or {}).get("source_list") or []
        if tv_mod.HDMI_APP.match(app_id) or (app_id and before.get("source") not in listed):
            data = {"command": "system.launcher/launch", "payload": {"id": app_id}}
            await self.hub.call_service("webostv", "command", {"entity_id": [media]}, data)
        elif before.get("source") in listed:
            await self.hub.call_service(
                "media_player", "select_source", {"entity_id": [media]}, {"source": before["source"]}
            )
        return {"tv": before.get("source") or app_id}

    # --- the PC ----------------------------------------------------------------------------------

    def link(self, pc_id: str) -> Link:
        self.get(pc_id)
        link = self.links.get(pc_id)
        if link is None:
            raise PcError("the PC is off or not connected")
        return link

    async def _packets(self, item: Paired) -> None:
        sent = False
        for mac in dict.fromkeys(item.macs):
            try:
                await self.hub.call_service("wake_on_lan", "send_magic_packet", {}, {"mac": mac})
                sent = True
            except HubError as error:
                log.warning("could not send a wake packet for %s: %s", item.name, error)
        if not sent:
            raise HubError("could not send Wake-on-LAN to the PC")

    async def wake(self, pc_id: str, *, quiet: bool = False) -> bool:
        """One bounded wake per PC, even when the TV and the phone ask together."""
        item = self.get(pc_id)
        if not item.macs:
            return False
        if self._waking.get(pc_id, 0) > time.time():
            if not quiet:
                self._quiet_wake.discard(pc_id)
            return True
        self._stop_wake(pc_id)
        self._dark_since.pop(pc_id, None)
        if quiet:
            self._quiet_wake.add(pc_id)
        until = self._waking[pc_id] = time.time() + WAKE_SECONDS
        try:
            await self._packets(item)
        except (HubError, asyncio.CancelledError):
            if self._waking.get(pc_id) == until:
                self._stop_wake(pc_id)
            raise
        if self._waking.get(pc_id) != until:  # connected or cancelled during the first round
            return True
        log.info("sent Wake-on-LAN to the PC %s", item.name)
        self._missed.discard(pc_id)
        self._wake_retries[pc_id] = asyncio.create_task(self._retry_wake(item, until))
        asyncio.get_running_loop().call_later(WAKE_SECONDS + 1.0, self._wake_over, pc_id)
        self.changed(save=False)
        return True

    async def _retry_wake(self, item: Paired, until: float) -> None:
        for delay in WAKE_RETRY_DELAYS:
            await asyncio.sleep(delay)
            if time.time() >= until or self._waking.get(item.id) != until:
                return
            if item.id in self.links and item.slept is None:
                continue
            log.info("still waiting for the PC %s: retrying Wake-on-LAN", item.name)
            with contextlib.suppress(HubError):
                await self._packets(item)

    def _stop_wake(self, pc_id: str) -> None:
        self._quiet_wake.discard(pc_id)
        self._waking.pop(pc_id, None)
        if task := self._wake_retries.pop(pc_id, None):
            task.cancel()

    def _wake_over(self, pc_id: str) -> None:
        """The time a woken PC is given is over: if it did not connect, the page says it did not wake."""
        until = self._waking.get(pc_id)
        if until is None or until > time.time():
            # It connected or was put to sleep meanwhile, or was woken again (that wake's own timer decides).
            return
        self._stop_wake(pc_id)
        item = self.paired.get(pc_id)
        if item is not None and pc_id not in self.links:
            log.warning(
                "the agent on %s did not connect within %.0f s of Wake-on-LAN",
                item.name,
                WAKE_SECONDS,
            )
            self._missed.add(pc_id)
        self.changed(save=False)

    async def sleep(self, pc_id: str, actor: str = "") -> dict[str, Any]:
        """Put the PC to sleep: its agent answers, hangs up and sleeps; Wake-on-LAN wakes it again.

        The TV goes off with it (unless the house said not to), when it was showing the PC: a TV
        somebody turned to another input is left alone."""
        item = self.get(pc_id)
        await self.link(pc_id).ask("sleep")
        item.slept = time.time()
        self._cancel_input(pc_id)
        self._stop_wake(pc_id)
        self._missed.discard(pc_id)
        log.info("%s put the PC %s to sleep", actor or "someone", item.name)
        tv = await self._tv_off(item) if item.sleep_tv else None
        self.changed()
        return {"ok": True, "wakes": bool(item.macs), "tv": tv}

    # --- sleeping by itself, and waking with its TV -----------------------------------------------

    async def keep(self) -> None:
        """Look at the PCs and their TVs now and then, for as long as Atalaya runs."""
        while True:
            await asyncio.sleep(KEEP_EVERY_SECONDS)
            try:
                await self.look()
            except Exception:  # noqa: BLE001 - one bad look never stops the next
                log.exception("could not look at the PCs")

    def _tv_on(self, item: Paired) -> bool | None:
        tv = self._tv(item)
        if tv is None or (state := self.hub.states.get(tv.roles["media"])) is None:
            return None
        return state.get("s") in tv_mod.TV_ON_STATES

    def _dark(self, item: Paired, link: Link | None) -> str | None:
        """Only positive display evidence counts. Neither network loss nor an idle keyboard is enough."""
        if not item.sleep_tv or not self.hub.connected or item.id in self._waking:
            return None
        tv = self._tv(item)
        if not tv or not self._shows_pc(item, tv):
            return None
        attrs = self.hub.states[tv.roles["media"]].get("a") or {}
        source = str(attrs.get("source") or "")
        if not source or (item.input_app and attrs.get("app_id") != item.input_app):
            return None
        # The LG renames this specific port from PC to HDMI 1 when the signal disappears.
        # A TV that always calls its input HDMI 1 offers no such evidence.
        if item.input_app and PC_INPUT.match(item.input or "") and PLAIN_INPUT.match(source):
            return "lost HDMI signal"
        if link and link.state.get("display") in ("dim", "off") and (item.input_app or item.input):
            return "Windows display " + link.state["display"]
        return None

    def _motion_on(self, item: Paired) -> bool:
        """Leave the preference intact when the TV switches off or to another input."""
        tv = self._tv(item)
        if not item.lsfg or not tv or not self.hub.connected:
            return item.lsfg
        state = self.hub.states.get(tv.roles["media"]) or {}
        if state.get("s") in ("off", "standby"):
            return False
        attrs = state.get("a") or {}
        if self._input(item, tv) and attrs.get("source"):
            return self._shows_pc(item, tv)
        return True

    async def sync_motion(self, item: Paired, link: Link) -> None:
        if not at_least(link.version, LSFG_VERSION) or (not item.lsfg and not link.lsfg):
            return
        on = self._motion_on(item)
        if link.lsfg != on:
            await link.motion(on)

    async def _check_display(self, item: Paired, link: Link | None, now: float) -> None:
        reason = self._dark(item, link)
        if reason is None:
            self._dark_since.pop(item.id, None)
            return
        if now - self._dark_since.setdefault(item.id, now) < DARK_SECONDS:
            return
        self._dark_since.pop(item.id)
        log.info("the PC %s has had no picture for %.0f s (%s)", item.name, DARK_SECONDS, reason)
        if await self._tv_off(item):
            self.changed()

    async def look(self) -> None:
        """Wake a PC asleep whose TV was just switched on; put to sleep one nobody uses."""
        now = time.monotonic()
        for item in list(self.paired.values()):
            on, was = self._tv_on(item), self._tv_seen.get(item.id)
            self._tv_seen[item.id] = on
            if on is False and was is not False:
                self._tv_off_at[item.id] = now
            elif on is not False:
                self._tv_off_at.pop(item.id, None)
            link = self.links.get(item.id)
            if on and was is False:
                self._dark_since.pop(item.id, None)
                tv = self._tv(item)
                if link and tv and self._shows_pc(item, tv) and item.wake_with_tv:
                    link.used = now
                    if link.state.get("display") in ("dim", "off"):
                        with contextlib.suppress(PcError):
                            await link.ask("display", seconds=3)
            if link:
                with contextlib.suppress(ConnectionError):
                    await self.sync_motion(item, link)
            if item.id not in self._computing:
                await self._check_display(item, link, now)
            if link is None:
                if on and was is False and item.wake_with_tv and item.macs and item.id not in self._waking:
                    log.info("its TV was switched on: waking the PC %s", item.name)
                    try:
                        await self.wake(item.id)
                    except HubError as error:
                        log.warning("could not wake the PC %s with its TV: %s", item.name, error)
                continue
            why = self._sleep_due(item, link, now)
            if why is None:
                continue
            log.info("the PC %s is not in use (%s): putting it to sleep", item.name, why)
            link.used = now  # should it stay awake after all, asked again only after another while
            try:
                await self.sleep(item.id, actor=f"Atalaya ({why})")
            except PcError as error:
                log.warning("could not put the PC %s to sleep: %s", item.name, error)

    def _sleep_due(self, item: Paired, link: Link, now: float) -> str | None:
        """Why the PC should go to sleep now, None while it is in use (or Atalaya may not tell)."""
        state = link.state
        steam = state.get("steam") if isinstance(state.get("steam"), dict) else {}
        game = steam.get("game") or None
        if game:
            link.game = game
        elif link.game:
            link.game, link.game_closed = None, now
        if item.id in self._computing:
            return None
        if in_use(state):
            link.used = now
            return None
        idle = state.get("idle")
        if not item.auto_sleep or not at_least(link.version, AUTO_SLEEP_VERSION):
            return None
        if isinstance(idle, bool) or not isinstance(idle, int) or (item.power or {}).get("sleep") == "none":
            return None
        quiet = min(idle * 60, now - link.used)  # nobody touched it, nor asked it anything from here
        if quiet >= item.idle_minutes * 60:
            return f"{item.idle_minutes} min without use"
        closed = link.game_closed
        # Nobody touched it, nor asked it anything, since the game closed (the minutes are whole: one of leeway).
        since = now - closed if closed is not None else 0.0
        after_game = GAME_CLOSED_MINUTES * 60
        if since >= after_game and idle * 60 + 60 >= since and now - link.used >= after_game:
            return "game closed"
        off = self._tv_off_at.get(item.id)
        if off is not None and min(quiet, now - off) >= TV_OFF_MINUTES * 60:
            return "TV off"
        return None

    async def _tv_off(self, item: Paired) -> str | None:
        """Switch off the TV showing the PC, and forget what it showed before: "off", or None when left on."""
        self._cancel_input(item.id)
        tv = self._tv(item)
        if tv is None or not self._shows_pc(item, tv):
            return None
        try:
            await self.hub.call_service("media_player", "turn_off", {"entity_id": [tv.roles["media"]]}, {})
        except HubError as error:
            log.warning("could not switch off the TV with the PC %s: %s", item.name, error)
            return None
        item.before = None
        log.info("switched off the TV with the PC %s", item.name)
        return "off"

    def vision_target(self) -> Paired | None:
        targets = [
            item
            for item in self.paired.values()
            if item.name.casefold() == "aitor-pc"
            and item.vision_key
            and (item.id not in self.links or self.links[item.id].vision_key == item.vision_key)
        ]
        return targets[0] if len(targets) == 1 else None

    async def compute(self, item: Paired, payload: dict, progress: Callable[[str], None]) -> str:
        """Never select an input, turn on the display, or force sleep on a shared machine.

        An open game does not refuse the job: it takes under a minute, and the worker itself says when memory is short.
        """
        if self.vision_target() is not item or item.id in self._computing:
            raise PcError("worker unavailable")
        self._computing.add(item.id)
        try:
            if item.id not in self.links or item.slept is not None:
                progress("waking")
            link = await self._connected(item.id, quiet=True)
            if self.vision_target() is not item or not link.vision_key:
                raise PcError("worker changed")
            progress("gpu")
            return await link.ask("vision", seconds=175, payload=payload, on_progress=progress)
        finally:
            self._computing.discard(item.id)

    async def _connected(self, pc_id: str, *, quiet: bool = False) -> Link:
        """The PC's link once it has said hello (its version and state are known then), waking it if it is off.

        A PC that wakes connects a moment before its hello: taken then, it would look like an agent
        too old to hide spoilers, and an order would reach it before its settings do.
        """
        item = self.get(pc_id)
        link = self.links.get(pc_id)
        if link is not None and link.version and item.slept is None:
            return link
        if link is None or item.slept is not None:
            if not await self.wake(pc_id, quiet=quiet):
                raise PcError("the PC is not connected, and I do not know how to wake it")
            log.info("woke the PC %s: waiting for it to connect", self.get(pc_id).name)
        try:
            async with asyncio.timeout(WAKE_SECONDS):
                while True:
                    link = self.links.get(pc_id)
                    if link is not None and link.version and item.slept is None:
                        return link
                    await self._agent_ready.wait()
        except TimeoutError:
            raise PcError("the PC did not wake up") from None

    async def watch(
        self, pc_id: str, url: str, actor: str = "", shield: bool = False, person: str | None = None
    ) -> dict[str, Any]:
        """The TV on the PC's input and `url` in Chrome at full screen, what was on screen put away.

        With the shield, the TV shows the video alone: none of the site's bars, lengths or suggestions.
        """
        url = url.strip()
        if urlsplit(url).scheme not in ("http", "https") or not urlsplit(url).hostname or len(url) > MAX_URL:
            raise PcError("only web links can be opened")
        item = self.get(pc_id)
        self.not_on_mac(item)

        # Older agents ignore the flag. Check before switching inputs or showing their desktop.
        choice = self._choose(item)
        link = await self._connected(pc_id)
        if choice and not choice.current:
            return {"ok": True, "superseded": True}
        if slug := bertso.session_of(url):
            # A whole bertso session is many clips: Atalaya's own player page plays them as one, in the PC's
            # Chrome (the remote's jumps and pause work on its one video). Nothing to hide there, and the shield
            # would stop it at the end of each clip. Without Atalaya's address, bertsoa.eus's page of it.
            moment = bertso.moment_of(url)
            url = bertso.tv_link(link.base, slug, moment) if link.base else bertso.page_of(slug)
            shield = False
        if shield and (not link.version or link.version.startswith(("0.0.", "0.1."))):
            raise PcError("the PC needs to finish updating before it can hide spoilers")

        async def pc_side() -> Any:
            # A cold start can take 20 s before the 25 s wait for the video even begins.
            return await link.ask("open", seconds=90, url=url, stash=True, **({"shield": True} if shield else {}))

        tv_result, opened = await asyncio.gather(self._put_tv(item, choice), pc_side(), return_exceptions=True)
        if isinstance(opened, BaseException):
            raise opened if isinstance(opened, PcError | HubError) else PcError(str(opened))
        if isinstance(tv_result, BaseException):
            log.warning("could not put the PC on the TV: %s", tv_result)
            tv_result = {"tv_on": None, "error": str(tv_result)}
        log.info("%s opened %s on the PC %s", actor or "someone", url, item.name)
        for observer in self.on_open:
            try:
                observer(url, person)
            except Exception:  # noqa: BLE001 - an observer never stops what was opened
                log.exception("an observer of what the PC opens failed")
        self.changed()
        return {"ok": True, **tv_result, "opened": opened}

    async def show_page(self, pc_id: str, path: str, actor: str = "") -> dict[str, Any]:
        """One of Atalaya's own pages on the TV (the songbook's, songs/), by the address the PC knows us by."""
        link = await self._connected(pc_id)
        if not link.base:
            raise PcError("the PC has not said how it reaches Atalaya")
        return await self.watch(pc_id, link.base.rstrip("/") + path, actor)

    async def keep_page(self, pc_id: str, path: str) -> bool:
        """Whether that page is still what the PC shows, and if so its picture stays on: there is no video on it
        for Windows to see that somebody is looking."""
        link = self.links.get(pc_id)
        url = str(((link.state.get("page") if link else None) or {}).get("url") or "")
        if link is None or not url.startswith(link.base.rstrip("/") + path):
            return False
        link.used = time.monotonic()
        with contextlib.suppress(PcError):
            await link.ask("display", seconds=3)
        return True

    async def show(self, pc_id: str) -> dict[str, Any]:
        """The TV on the PC's input, as it is: nothing is opened or put away on the PC, which is woken when off."""
        item = self.get(pc_id)
        self.not_on_mac(item)
        choice = self._choose(item)

        async def wake_pc() -> tuple[bool, bool]:
            if (link := self.links.get(pc_id)) and item.slept is None:
                link.used = time.monotonic()  # choosing the PC also counts as use when no player opens
                if "display" in link.state:
                    try:
                        await link.ask("display", seconds=3)
                    except PcError as error:
                        log.warning("could not wake the display on %s: %s", item.name, error)
                return False, False
            try:
                return await self.wake(pc_id), False
            except HubError as error:  # the TV still goes to its input
                log.warning("could not wake the PC %s: %s", item.name, error)
                return False, True

        # Showing the PC is explicit. Wake Windows and select its input together.
        # watch() and play() still verify agent capabilities before revealing the desktop.
        (woke, wake_failed), result = await asyncio.gather(wake_pc(), self._put_tv(item, choice, refresh=True))
        self.changed()
        offline = pc_id not in self.links
        return {"ok": True, "woke": woke and offline, "wake_failed": wake_failed and offline, **result}

    def first(self) -> str | None:
        """The PC things are put on when nobody says which: the first paired."""
        return next(iter(self.paired), None)

    async def back(self, pc_id: str) -> dict[str, Any]:
        """Back as it was: Chrome closed, the windows where they were, the TV on what it showed."""
        item = self.get(pc_id)
        self._cancel_input(pc_id)
        restored = None
        if pc_id in self.links:
            restored = await self.links[pc_id].ask("restore", close_chrome=True)
        tv = await self._tv_back(item)
        self.changed()
        return {"ok": True, "pc": restored, **tv}

    async def order(self, pc_id: str, op: str, **args: Any) -> Any:
        return await self.link(pc_id).ask(op, **args)

    async def audio(self, pc_id: str, target: str, level: int) -> Any:
        if target not in ("windows", "player") or type(level) is not int or not 0 <= level <= 100:
            raise PcError("invalid audio target or volume")
        item = self.get(pc_id)
        tv = self._tv(item)
        if not tv or not self._shows_pc(item, tv):
            raise PcError("El PC no está en la pantalla de la tele")
        link = self.link(pc_id)
        if not at_least(link.version, (0, 13)):
            raise PcError("El agente del PC se está actualizando")
        link.volume_revision += 1
        return await link.ask("audio", target=target, level=level)

    async def volume(self, pc_id: str, level: int) -> Any:
        if type(level) is not int or not 0 <= level <= 100:
            raise PcError("expected a TV volume from 0 to 100")
        item = self.get(pc_id)
        tv = self._tv(item)
        if not tv or not self._shows_pc(item, tv):
            return {"linked": False}
        link = self.link(pc_id)
        link.volume_revision += 1
        revision = link.volume_revision
        # A soundbar can take several seconds to step down. Don't lift a quiet PC to
        # 80% while the TV is still loud, or apply a superseded slider position.
        deadline = time.monotonic() + 20
        while link.volume_revision == revision and self.links.get(pc_id) is link and self._shows_pc(item, tv):
            current = percent(self.hub.states.get(tv.roles["media"]))
            if current is not None and current <= level:
                return await link.ask("volume", level=level)
            if time.monotonic() >= deadline:
                raise PcError("La tele no ha confirmado la bajada de volumen. El PC sigue igual.")
            await self.hub.wait_for_update(tv.roles["media"], tv_mod.POLL_SECONDS)
        return {"linked": False}

    async def _toast(self, pc_id: str, text: str) -> None:
        """Say on the TV what was just done; a TV that cannot show it changes nothing."""
        with contextlib.suppress(PcError):
            await self.order(pc_id, "layer", seconds=5.0, data={"view": "toast", "text": text})

    async def seek(self, pc_id: str, seconds: int) -> Any:
        if type(seconds) is not int or seconds not in JUMPS:
            raise PcError(f"the jumps are {sorted(JUMPS)} seconds")
        moved = await self.order(pc_id, "seek", by=seconds)  # not `seconds`: that is how long ask() waits
        await self._toast(pc_id, jump_said(seconds))
        return moved

    async def seek_to(self, pc_id: str, url: str, at: Any, actor: str = "") -> dict[str, Any]:
        """The video at `url` from the moment `at` (seconds): moved there when it is the one on, else opened there.

        A whole day's broadcast with its matches inside: a jump to the next match keeps the page (and the
        shield) as it is, without loading it again, however far it is (more than an hour, in several
        jumps of an hour). Loading it again at a moment hours in is slow, and in mpv it starts yt-dlp
        and the upscaler again.
        """
        if type(at) is not int or not 0 <= at <= MAX_AT:
            raise PcError("the moment is a whole number of seconds")
        mark = video_mark(url)
        if mark is None:
            raise PcError("only a video has moments to jump to")
        self.get(pc_id)
        link = self.links.get(pc_id)  # off or asleep: nothing is on it, so watch() below wakes it and opens there
        page = (link.state.get("page") if link else None) or {}
        # A bertso session is moved by its own page (a new moment in its address), not by jumps inside a clip.
        if video_mark(page.get("url")) == mark and not mark.startswith("bz:"):
            state = await self.order(pc_id, "media", action="state")
            now = state.get("time") if isinstance(state, dict) else None
            if isinstance(now, int | float) and not isinstance(now, bool) and not state.get("live"):
                by = round(at - now)
                left = by
                while left:
                    step = max(-AGENT_JUMP, min(AGENT_JUMP, left))
                    await self.order(pc_id, "seek", by=step)
                    left -= step
                await self._toast(pc_id, f"→ {clock_said(at)}")
                return {"ok": True, "moved": by, "opened": None}
        shield = page.get("shield") is not False if video_mark(page.get("url")) == mark else True
        return await self.watch(pc_id, at_link(url, at), actor, shield=shield)

    async def speed(self, pc_id: str, rate: float) -> Any:
        if isinstance(rate, bool) or rate not in RATES:
            raise PcError(f"the speeds are {list(RATES)}")
        done = await self.order(pc_id, "speed", rate=rate)
        await self._toast(pc_id, rate_said(rate))
        return done

    async def shield(self, pc_id: str, on: bool) -> Any:
        return await self.order(pc_id, "shield", on=on)

    async def board(self, pc_id: str, body: dict[str, Any], address: str = "pc") -> Any:
        """Show a board on the TV's layer or take it away. «now» (the standings, «Tabla») and «today» (what is on,
        summed up, and the day's matches: «Hoy», now_brief.py) are of what the PC shows: the server says what that
        is (never the phone), the AI looks it up, and the phone gets the board too. «now» goes on the TV at once;
        «today» when asked (show)."""
        view = body.get("view")
        if not isinstance(view, str) or view not in BOARDS:
            raise PcError(f"unknown board {view!r}")
        if view == "hide":
            return await self.order(pc_id, "layer", data={"view": "hide"})
        show = view == "now" or body.get("show") is True
        if view in ("now", "today"):
            link = await self._connected(pc_id)
            page = link.state.get("page") or {}
            if view == "now" and not page.get("url"):
                raise PcError("nothing_playing")

            async def snapshot() -> str | None:
                """The screen as the PC shows it (atalaya-pc 0.4 on), for the AI to read; taken only when asked."""
                if not at_least(link.version, (0, 4)):
                    log.info(
                        "the PC's agent %s takes no snapshot (0.4 does): the board is asked without it", link.version
                    )
                    return None
                taken = await link.ask("snapshot", seconds=SNAPSHOT_SECONDS)
                jpeg = taken.get("jpeg") if isinstance(taken, dict) else None
                ok = isinstance(jpeg, str) and len(jpeg) <= SNAPSHOT_CHARS and _BASE64.fullmatch(jpeg)
                return jpeg if ok else None

            watching = {"url": str(page.get("url") or ""), "title": str(page.get("title") or "")}
            if view == "today":  # what the video is at and whether the shield hides spoilers, for its summary
                watching |= {"video": page.get("video"), "shield": page.get("shield") is True}
            fresh = body.get("fresh") is True
            body = {"view": view, "page": watching, "address": address, "fresh": fresh, "snapshot": snapshot}
        found = await self.boards(body) if self.boards is not None else None
        if view == "today" and found:
            shown = False
            if show and found.get("blocks"):
                try:
                    shown = bool(await self._show_board(pc_id, found, view))
                except PcError as error:
                    log.info("«Hoy» did not reach the TV: %s", error)
            return {"ok": True, "board": found["board"], "error": found.get("error"), "shown": shown}
        if found and found.get("error"):
            raise PcError(found["error"])
        if not found or not (found.get("rows") or found.get("blocks") or found.get("board")):
            raise PcError("there is nothing to show on that board")
        if view == "now":
            try:
                shown = await self._show_board(pc_id, found, view)
            except PcError as error:  # the phone still gets the board
                log.info("the board did not reach the TV: %s", error)
                shown = False
            return {"ok": True, "board": found["board"], "shown": bool(shown)}
        return await self._show_board(pc_id, found, view)

    async def _show_board(self, pc_id: str, found: dict[str, Any], view: str) -> Any:
        """Put a board on the TV's layer, named for the remote's tile it belongs to («now»: «Tabla», «today»: «Hoy»):
        the agent says which one the TV shows while it is there (its page's `layer`, from atalaya-pc 0.9.2)."""
        data = {"view": "table", "title": found["title"], "rows": found.get("rows") or []}
        if found.get("blocks"):
            # The AI's board (esports_board.py): drawn block by block from atalaya-pc 0.3, else as its plain table.
            link = await self._connected(pc_id)
            if draws_blocks(link.version):
                data = {"view": "board", "title": found["title"], "blocks": found["blocks"]}
            elif not data["rows"]:
                raise PcError("the PC needs to finish updating before it can show this board")
        data["board"] = "today" if view == "today" else "now"
        return await self.order(pc_id, "layer", data=data)

    # --- Steam ---------------------------------------------------------------------------------------

    def _games_link(self, pc_id: str) -> Link | None:
        link = self.links.get(pc_id)
        return link if link is not None and at_least(link.version, GAMES_VERSION) else None

    async def read_games(self, pc_id: str, fresh: bool = False) -> dict[str, Any]:
        """All the PC's Steam games, each saying whether the library shows it and whether it is being played.

        They are asked of its agent when it is on and what it said is old (or `fresh`); otherwise what it
        said last.
        """
        item = self.get(pc_id)
        link = self._games_link(pc_id)
        old = item.games_read is None or time.time() - item.games_read > GAMES_FRESH_SECONDS
        if link is not None and (fresh or old):
            running = self._reading.get(pc_id)
            if running is None or running.done():
                running = self._reading[pc_id] = asyncio.ensure_future(link.ask("games", seconds=30))
            answer = await asyncio.shield(running)
            self._keep_games(item, answer.get("games") if isinstance(answer, dict) else None)
            self.changed()
        chosen = set(item.shown) | set(item.playing)
        games = [
            {**game, "shown": game["appid"] in chosen, "playing": game["appid"] in item.playing} for game in item.games
        ]
        return {
            "ok": True,
            "games": games,
            "read": item.games_read,
            "online": pc_id in self.links,
            "can": link is not None,  # an agent that knows Steam (0.10 on)
        }

    @staticmethod
    def _keep_games(item: Paired, said: Any) -> None:
        """What the agent said of its games, checked; one the house picked and is gone stays, as not installed."""
        games: list[dict[str, Any]] = []
        for raw in said if isinstance(said, list) else []:
            if not isinstance(raw, dict) or not _appid(raw.get("appid")):
                continue
            name = " ".join(str(raw.get("name") or "").split())[:120]
            if not name:
                continue
            numbers = {key: raw[key] if type(raw.get(key)) is int else 0 for key in ("size", "last_played", "playtime")}
            installed = raw.get("installed") is not False
            game = {"appid": raw["appid"], "name": name, **numbers, "installed": installed}
            if type(raw.get("seen")) is int:
                game["seen"] = raw["seen"]
            if not installed and raw.get("installable") is True and raw["appid"] < 2**31:
                game["installable"] = True
                game["downloading"] = raw.get("downloading") is True
            base = raw.get("base_appid")
            if _appid(base) and base < 2**31 and raw["appid"] == (base | (1 << 31)):
                game["base_appid"] = base
            games.append(game)
            if len(games) >= MAX_GAMES:
                break
        seen = {game["appid"] for game in games}
        chosen = set(item.shown) | set(item.playing)
        gone = [{**game, "installed": False} for game in item.games if game["appid"] in chosen - seen]
        for game in gone:
            game.pop("installable", None)
            game.pop("downloading", None)
        item.games = games + gone
        item.games_read = time.time()

    async def _read_games_quietly(self, pc_id: str) -> None:
        try:
            await self.read_games(pc_id, fresh=True)
        except PcError as error:
            log.info("could not read the PC's Steam games: %s", error)

    def choose_game(self, pc_id: str, appid: Any, body: dict[str, Any]) -> dict[str, Any]:
        """{shown, playing}: whether the library shows a game, and whether it is being played (which shows it)."""
        item = self.get(pc_id)
        if not _appid(appid) or not any(game["appid"] == appid for game in item.games):
            raise PcError("no such game on this PC")
        for key in ("shown", "playing"):
            if key in body and not isinstance(body[key], bool):
                raise PcError(f"{key} must be true or false")
        shown = body.get("shown", appid in item.shown or appid in item.playing)
        playing = body.get("playing", appid in item.playing)
        if body.get("shown") is False:
            playing = False
        elif playing:
            shown = True
        item.shown = [a for a in item.shown if a != appid] + ([appid] if shown else [])
        item.playing = [a for a in item.playing if a != appid] + ([appid] if playing else [])
        self.changed()
        return {"ok": True, "shown": shown, "playing": playing}

    async def install_game(self, pc_id: str, appid: int) -> dict[str, Any]:
        """Wake only the selected PC. No TV, streaming or controller changes while downloading."""
        game = next((g for g in self.get(pc_id).games if g["appid"] == appid), None)
        if not game or appid >= 2**31 or not (game.get("installed") or game.get("installable")):
            raise PcError("No encuentro ese juego en la biblioteca de Steam del PC")
        link = await self._connected(pc_id, quiet=True)
        if not at_least(link.version, (0, 20)):
            raise PcError("El PC necesita actualizarse para instalar juegos")
        answer = await link.ask("install_game", seconds=25, appid=appid)
        return {"ok": True, "installed": answer.get("installed") is True}

    async def play(self, pc_id: str, appid: Any, actor: str = "", away: bool = False) -> dict[str, Any]:
        """The TV on the PC's input and the game started by Steam, what was on screen put away. Asked for from
        outside (`away`), it is also seen through Moonlight: without HDR, which would arrive washed out."""
        item = self.get(pc_id)
        game = next((game for game in item.games if game["appid"] == appid), None) if _appid(appid) else None
        if game is None:
            raise PcError("no such game on this PC")
        if game.get("installed") is False:
            raise PcError("Espera a que Steam termine de instalar el juego en el PC")
        self.not_on_mac(item)
        choice = self._choose(item)
        link = await self._connected(pc_id)
        if choice and not choice.current:
            return {"ok": True, "superseded": True}
        if not at_least(link.version, GAMES_VERSION):
            raise PcError("the PC needs to finish updating before it can start games")

        async def pc_side() -> Any:
            return await link.ask("steam", seconds=75, action="launch", appid=appid, **({"sdr": True} if away else {}))

        tv_result, started = await asyncio.gather(self._put_tv(item, choice), pc_side(), return_exceptions=True)
        if isinstance(started, BaseException):
            raise started if isinstance(started, PcError | HubError) else PcError(str(started))
        if isinstance(tv_result, BaseException):
            log.warning("could not put the PC on the TV: %s", tv_result)
            tv_result = {"tv_on": None, "error": str(tv_result)}
        game["last_played"] = int(time.time())
        log.info("%s started %s on the PC %s", actor or "someone", game["name"], item.name)
        self.changed()
        return {"ok": True, **tv_result, "started": started}

    async def steam(self, pc_id: str, action: Any) -> dict[str, Any]:
        """Steam's own buttons: Big Picture on (on the TV) or off, the game closed, Steam started or quit."""
        if not isinstance(action, str) or action not in STEAM_ACTIONS:
            raise PcError(f"the Steam actions are {sorted(STEAM_ACTIONS)}")
        item = self.get(pc_id)
        self.not_on_mac(item)
        choice = self._choose(item) if action == "bigpicture" else None
        link = await self._connected(pc_id) if action == "bigpicture" else self.link(pc_id)
        if choice and not choice.current:
            return {"ok": True, "superseded": True}
        if not at_least(link.version, GAMES_VERSION):
            raise PcError("the PC needs to finish updating before it can drive Steam")
        if action != "bigpicture":
            return {"ok": True, "result": await link.ask("steam", seconds=30, action=action)}
        tv_result, done = await asyncio.gather(
            self._put_tv(item, choice), link.ask("steam", seconds=60, action=action), return_exceptions=True
        )
        if isinstance(done, BaseException):
            raise done if isinstance(done, PcError | HubError) else PcError(str(done))
        if isinstance(tv_result, BaseException):
            tv_result = {"tv_on": None, "error": str(tv_result)}
        self.changed()
        return {"ok": True, **tv_result, "result": done}

    async def cover(self, pc_id: str, appid: Any, wide: bool = False) -> bytes | None:
        """A game's cover (tall, or its wide header): kept here, or from the PC's Steam, or from Steam's servers."""
        item = self.get(pc_id)
        game = next((g for g in item.games if g["appid"] == appid), None) if _appid(appid) else None
        if game is None:
            raise PcError("no such game on this PC")
        appid = game.get("base_appid", appid)
        name = f"{appid}{'-wide' if wide else ''}.jpg"
        folder = self.path.parent / "steam-covers" if self.path is not None else None
        kept = self._kept_cover(folder, name)
        if kept is not None:
            return kept or None
        data = None
        link = self._games_link(pc_id)
        if link is not None:
            with contextlib.suppress(PcError, ValueError):
                said = await link.ask("game_cover", seconds=15, appid=appid, wide=wide)
                jpeg = said.get("jpeg") if isinstance(said, dict) else None
                data = base64.b64decode(jpeg, validate=True) if isinstance(jpeg, str) else None
        if not _is_image(data):
            data = await _steam_cover(appid, "header.jpg" if wide else "library_600x900.jpg")
        if not _is_image(data) and wide:
            data = await _store_header(appid)
        data = data if _is_image(data) else b""
        if not data and link is None:
            return None  # the PC may have it once it is on: not kept as missing
        if folder is not None:
            try:
                folder.mkdir(parents=True, exist_ok=True)
                (folder / name).write_bytes(data)
            except OSError as error:
                log.warning("could not keep a game's cover: %s", error)
        else:
            self._covers[name] = (time.time(), data)
        return data or None

    def _kept_cover(self, folder: Path | None, name: str) -> bytes | None:
        """A cover kept here; b"" when there was none anywhere lately; None when it has to be looked for."""
        if folder is None:
            when, data = self._covers.get(name, (0.0, None))
        else:
            path = folder / name
            try:
                when, data = path.stat().st_mtime, path.read_bytes()
            except OSError:
                return None
        if data is None or (not data and (time.time() - when > COVER_RETRY_SECONDS or when < self._started)):
            return None
        return data

    def _game_running(self, item: Paired, before: dict[str, Any], state: dict[str, Any]) -> None:
        """A game that starts on the PC (from here or by hand) is the one played last from now."""
        now = (state.get("steam") or {}).get("game") if isinstance(state.get("steam"), dict) else None
        was = (before.get("steam") or {}).get("game") if isinstance(before.get("steam"), dict) else None
        if now and now != was:
            for game in item.games:
                if game["appid"] == now:
                    game["last_played"] = int(time.time())
                    self._save()

    # --- the agent's socket ----------------------------------------------------------------------

    async def serve(self, request: web.Request) -> web.WebSocketResponse:
        token = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
        item = self.by_token(token) if token else None
        if item is None:
            raise web.HTTPUnauthorized(text="unknown PC")
        ws = web.WebSocketResponse(heartbeat=30, max_msg_size=1024 * 1024)  # a game's cover fits
        await ws.prepare(request)
        link = Link(ws, f"{request.scheme}://{request.host}")
        if (old := self.links.get(item.id)) is not None:
            old.drop()
            await old.ws.close()
        self.links[item.id] = link
        log.info("the PC %s connected from %s", item.name, normalize_address(request.remote))
        try:
            async for message in ws:
                if message.type != WSMsgType.TEXT:
                    break
                try:
                    data = json.loads(message.data)
                except ValueError:
                    continue
                if not isinstance(data, dict):
                    continue
                kind = data.get("type")
                if kind == "reply":
                    link.answered(data)
                elif kind == "vision_progress":
                    link.vision_progress(data)
                elif kind == "hello":
                    await self._hello(item, link, data, request)
                elif kind == "state" and isinstance(data.get("state"), dict):
                    self._game_running(item, link.state, data["state"])
                    link.state = data["state"]
                    self._linked(item, link)
                    await self.sync_motion(item, link)
                    if item.id in self._dark_since and not self._dark(item, link):
                        self._dark_since.pop(item.id, None)
                    self._observe(link)
                    self.changed(save=self._keep_power(item, link.state))
        finally:
            link.drop()
            if self.links.get(item.id) is link:
                del self.links[item.id]
                log.info("the PC %s went away", item.name)
                self.changed(save=False)
        return ws

    def _linked(self, item: Paired, link: Link) -> None:
        for observer in self.on_link:
            try:
                observer(item.id, link.state)
            except Exception:  # noqa: BLE001 - an observer never stops the PC's socket
                log.exception("an observer of the PC failed")

    def _observe(self, link: Link) -> None:
        for observer in self.on_state:
            try:
                observer(link.state.get("page"))
            except Exception:  # noqa: BLE001 - an observer never stops the PC's socket
                log.exception("an observer of the PC's state failed")

    @staticmethod
    def _keep_power(item: Paired, state: dict[str, Any]) -> bool:
        """Keep what the agent says about sleeping and waking, to explain it while the PC is off; True if new."""
        power = state.get("power")
        if not isinstance(power, dict) or power == item.power:
            return False
        item.power = power
        return True

    async def _hello(self, item: Paired, link: Link, data: dict[str, Any], request: web.Request) -> None:
        link.version = str(data.get("version") or "")
        if isinstance(data.get("state"), dict):
            link.state = data["state"]
            self._observe(link)
            self._linked(item, link)
        macs = [str(mac) for mac in data.get("macs") or [] if isinstance(mac, str)][:8]
        if macs and macs != item.macs:
            item.macs = macs
        key = data.get("vision")
        if isinstance(key, str) and re.fullmatch("[a-f0-9]{64}", key) and item.name.casefold() == "aitor-pc":
            # Remember the first key for this pairing so a sleeping worker remains discoverable.
            if not item.vision_key:
                item.vision_key = key
            if key == item.vision_key:
                link.vision_key = key
        waking = item.id in self._waking and item.id not in self._quiet_wake
        item.slept = None
        self._dark_since.pop(item.id, None)
        self._stop_wake(item.id)
        self._missed.discard(item.id)
        self._keep_power(item, link.state)
        self.changed()
        self._agent_ready.set()
        self._agent_ready.clear()  # wake all current readers, each checks the link it asked for
        wanted = agent_version()
        if link.version == wanted:  # an agent about to update is told once it comes back new
            with contextlib.suppress(ConnectionError):
                if waking and "display" in link.state:
                    await link.ws.send_json({"id": 0, "op": "display"})
                await link.ws.send_json({"id": 0, "op": "ads", "skip": item.skip_ads})
                # For the next Chrome it starts: the one on screen is left as it is.
                await link.ws.send_json({"id": 0, "op": "upscale", "on": item.upscale, "mode": item.scaler})
                await link.ws.send_json({"id": 0, "op": "player", "name": item.player})
                await self.sync_motion(item, link)
            if at_least(link.version, USB_VERSION):
                await link.ws.send_json({"id": 0, "op": "usb", "keep": item.usb_keep, "skip": item.usb_skip})
            if at_least(link.version, GAMES_VERSION):  # its games, read again each time it connects
                task = asyncio.ensure_future(self._read_games_quietly(item.id))
                self._background.add(task)
                task.add_done_callback(self._background.discard)
        elif link.version:
            package = f"{request.scheme}://{request.host}/pc/{agent_package()[0]}"
            log.info("the PC %s runs atalaya-pc %s: asking it to update to %s", item.name, link.version, wanted)
            with contextlib.suppress(ConnectionError):
                await link.ws.send_json({"id": 0, "op": "update", "package": package})


# --- HTTP ----------------------------------------------------------------------------------------

PCS = web.AppKey("pcs", Pcs)


def _inside(request: web.Request) -> None:
    """Pairing and the agent only at home: the public door (access.py) never leads here."""
    if request.get(DEVICE) is not None:
        raise web.HTTPForbidden(text="only from the home network")


def setup(app: web.Application, pcs: Pcs) -> None:
    app[PCS] = pcs
    hub = pcs.hub
    hub.on_source_choice = pcs.release_input
    pcs.on_change = lambda: hub.broadcast({"type": "pc", "pc": pcs.describe()})

    async def keeper(_app: web.Application) -> AsyncIterator[None]:
        task = asyncio.create_task(pcs.keep())
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    app.cleanup_ctx.append(keeper)
    app.router.add_get("/pc/install.ps1", _install)
    app.router.add_get("/pc/{file}", _package)
    app.router.add_post("/api/pc/pair", _pair)
    app.router.add_get("/api/pc/agent", _agent)
    app.router.add_post("/api/pc/pairing", _pairing)
    app.router.add_delete("/api/pc/pairing", _pairing_cancel)
    app.router.add_put("/api/pc/{id}", _settle)
    app.router.add_delete("/api/pc/{id}", _forget)
    app.router.add_post("/api/pc/{id}/watch", _watch)
    app.router.add_post("/api/pc/{id}/show", _show)
    app.router.add_post("/api/pc/{id}/back", _back)
    app.router.add_post("/api/pc/{id}/media", _media)
    app.router.add_post("/api/pc/{id}/volume", _volume)
    app.router.add_post("/api/pc/{id}/key", _key)
    app.router.add_post("/api/pc/{id}/seek", _seek)
    app.router.add_post("/api/pc/{id}/seek_to", _seek_to)
    app.router.add_post("/api/pc/{id}/speed", _speed)
    app.router.add_post("/api/pc/{id}/shield", _shield)
    app.router.add_post("/api/pc/{id}/board", _board)
    app.router.add_post("/api/pc/{id}/stash", _stash)
    app.router.add_post("/api/pc/{id}/close", _close)
    app.router.add_post("/api/pc/{id}/wake", _wake)
    app.router.add_post("/api/pc/{id}/sleep", _sleep)
    app.router.add_post("/api/pc/{id}/diagnose", _diagnose)
    app.router.add_get("/api/pc/{id}/games", _games)
    app.router.add_put("/api/pc/{id}/games/{appid}", _choose_game)
    app.router.add_post("/api/pc/{id}/games/{appid}/install", _install_game)
    app.router.add_get("/api/pc/{id}/games/{appid}/cover", _cover)
    app.router.add_post("/api/pc/{id}/play", _play)
    app.router.add_post("/api/pc/{id}/steam", _steam)
    app.router.add_post("/api/pc/{id}/usb", _usb)

    async def close(_app: web.Application) -> None:
        for pc_id in pcs.paired:
            pcs._cancel_input(pc_id)  # noqa: SLF001
            pcs._stop_wake(pc_id)  # noqa: SLF001
        for link in list(pcs.links.values()):
            await link.ws.close()

    app.on_shutdown.append(close)


def install_line(request: web.Request, code: str) -> str:
    return f"irm http://{request.host}/pc/install.ps1?code={code} | iex"


async def _install(request: web.Request) -> web.Response:
    """The PowerShell script that installs and pairs the agent, with this Atalaya's address and the code."""
    _inside(request)
    pcs = request.app[PCS]
    code = request.query.get("code", "")
    if not code.isdigit() or not pcs.code_valid(code):
        script = "Write-Host 'Ese codigo ya no vale: pide otro en Atalaya (Casa > TV).' -ForegroundColor Red\n"
        return web.Response(text=script, content_type="text/plain", charset="utf-8")
    server = f"http://{request.host}"
    package = f"{server}/pc/{agent_package()[0]}"
    script = (
        INSTALL_SCRIPT.read_text(encoding="utf-8")
        .replace("__SERVER__", server)
        .replace("__CODE__", code)
        .replace("__PACKAGE__", package)
    )
    return web.Response(text=script, content_type="text/plain", charset="utf-8", headers={"Cache-Control": "no-store"})


async def _package(request: web.Request) -> web.Response:
    _inside(request)
    name, body = agent_package()
    if request.match_info["file"] != name:
        raise web.HTTPNotFound(text=f"the agent here is {name}")
    return web.Response(body=body, content_type="application/gzip", headers={"Cache-Control": "no-store"})


async def _pair(request: web.Request) -> web.Response:
    """The agent swaps the one-time code for its key ({code, name} -> {token, id})."""
    _inside(request)
    try:
        body = json.loads(await request.text())
        item, token = request.app[PCS].pair(str(body.get("code") or ""), str(body.get("name") or ""))
    except (ValueError, AttributeError) as error:
        return _fail(str(error), 403 if isinstance(error, PcError) else 400)
    return web.json_response({"ok": True, "id": item.id, "token": token})


async def _agent(request: web.Request) -> web.StreamResponse:
    _inside(request)
    return await request.app[PCS].serve(request)


async def _pairing(request: web.Request) -> web.Response:
    """A one-time code for a new PC, and the line to paste in its PowerShell."""
    await _body(request)
    _inside(request)
    answer = request.app[PCS].new_code()
    return web.json_response({"ok": True, **answer, "command": install_line(request, answer["code"])})


async def _pairing_cancel(request: web.Request) -> web.Response:
    _same_origin(request)
    request.app[PCS].cancel_code()
    return web.json_response({"ok": True})


async def _run(request: web.Request, job: Callable[[Pcs, dict[str, Any]], Any]) -> web.Response:
    body = await _body(request)
    try:
        result = await job(request.app[PCS], body)
    except (PcError, tv_mod.TvError) as error:
        return _fail(str(error), **({"force": True} if getattr(error, "force", False) else {}))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response(result if isinstance(result, dict) and "ok" in result else {"ok": True, "result": result})


async def _settle(request: web.Request) -> web.Response:
    async def job(pcs: Pcs, body: dict[str, Any]) -> Any:
        item = pcs.settle(request.match_info["id"], body)
        if "skip_ads" in body and item.id in pcs.links:  # a PC that is off is told when it connects
            with contextlib.suppress(PcError):
                await pcs.order(item.id, "ads", skip=item.skip_ads)
        if item.id in pcs.links:
            if "upscale" in body or "scaler" in body:
                # A switch from Chrome to a model is a single order. Do not start a twin Chrome too.
                await pcs.order(item.id, "upscale", on=item.upscale, mode=item.scaler, player=item.player, now=True)
            elif "player" in body:
                await pcs.order(item.id, "player", name=item.player, mode=item.scaler, now=True)
            link = pcs.links[item.id]
            if "lsfg" in body:
                await pcs.sync_motion(item, link)
            if ("usb_keep" in body or "usb_skip" in body) and at_least(link.version, USB_VERSION):
                await pcs.order(item.id, "usb", keep=item.usb_keep, skip=item.usb_skip)
        return {"ok": True, "pc": pc_seen(pcs.describe(), await _person(request, pcs))}

    return await _run(request, job)


async def _forget(request: web.Request) -> web.Response:
    _same_origin(request)
    request.app[PCS].forget(request.match_info["id"])
    return web.json_response({"ok": True})


async def _watch(request: web.Request) -> web.Response:
    """Put {url} on the TV through the PC (a stream, a video); {shield: true} shows the video alone."""
    actor = normalize_address(request.remote)

    async def job(pcs: Pcs, body: dict[str, Any]) -> Any:
        url = str(body.get("url") or "")
        person = await _person(request, pcs)
        return await pcs.watch(request.match_info["id"], url, actor, shield=body.get("shield") is True, person=person)

    return await _run(request, job)


async def _person(request: web.Request, pcs: Pcs) -> str | None:
    """Who asked, as creators.py tells: what they watch is theirs (episodes.py). Not known: None."""
    try:
        access = request.app.get(ACCESS)
        if access is not None:
            return (await access.viewer(request)).person
        return (await pcs.hub.identify(normalize_address(request.remote))).person
    except Exception:  # noqa: BLE001 - not knowing who asked never stops what they asked for
        return None


async def _away(request: web.Request, pcs: Pcs) -> bool:
    """Whether who asks is out of the house: where they are, when it is known; else, which door they came by."""
    person = await _person(request, pcs)
    where = ((pcs.hub.states.get(person) or {}).get("s") if person else None) or "unknown"
    if where not in ("unknown", "unavailable"):
        return where != "home"
    access = request.app.get(ACCESS)
    return access is not None and access.outside(request)


def _number(body: dict[str, Any], key: str) -> float:
    value = body.get(key)
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise PcError(f"{key} is a number")
    return value


async def _seek(request: web.Request) -> web.Response:
    """{seconds}: one of the remote's jumps."""
    return await _run(request, lambda pcs, body: pcs.seek(request.match_info["id"], body.get("seconds")))


async def _seek_to(request: web.Request) -> web.Response:
    """{url, at}: the video from that moment (a match inside a whole broadcast)."""
    actor = normalize_address(request.remote)
    return await _run(
        request,
        lambda pcs, body: pcs.seek_to(request.match_info["id"], str(body.get("url") or ""), body.get("at"), actor),
    )


async def _speed(request: web.Request) -> web.Response:
    """{rate}: 1, 1.25, 1.5, 2 or 4."""
    return await _run(request, lambda pcs, body: pcs.speed(request.match_info["id"], _number(body, "rate")))


async def _shield(request: web.Request) -> web.Response:
    """{on}: the video alone on the TV, or the site as it is."""

    def job(pcs: Pcs, body: dict[str, Any]) -> Any:
        if not isinstance(body.get("on"), bool):
            raise PcError("on must be true or false")
        return pcs.shield(request.match_info["id"], body["on"])

    return await _run(request, job)


async def _board(request: web.Request) -> web.Response:
    """{view: now|today|hide, fresh?, show?} or {view: table, game, tournament}: a board of Atalaya's on the TV."""
    address = normalize_address(request.remote)
    return await _run(request, lambda pcs, body: pcs.board(request.match_info["id"], body, address))


async def _show(request: web.Request) -> web.Response:
    """Put the TV on the PC's input (the remote's «Poner el PC»)."""
    return await _run(request, lambda pcs, _body: pcs.show(request.match_info["id"]))


async def _back(request: web.Request) -> web.Response:
    async def job(pcs: Pcs, _body: dict[str, Any]) -> Any:
        pcs.kept_from(request.match_info["id"], await _person(request, pcs))
        return await pcs.back(request.match_info["id"])

    return await _run(request, job)


async def _media(request: web.Request) -> web.Response:
    """{action}: play_pause, mute, back10, fwd10, live or fullscreen, on the video Chrome shows."""

    async def job(pcs: Pcs, body: dict[str, Any]) -> Any:
        action = str(body.get("action") or "")
        if action not in MEDIA:
            raise PcError(f"unknown action {action!r}")
        return await pcs.order(request.match_info["id"], "media", action=action)

    return await _run(request, job)


async def _volume(request: web.Request) -> web.Response:
    """Follow the TV slider only while this PC is the visible input."""

    async def job(pcs: Pcs, body: dict[str, Any]) -> Any:
        pc_id = request.match_info["id"]
        if "target" in body:
            return await pcs.audio(pc_id, body["target"], body.get("level"))
        return await pcs.volume(pc_id, body.get("level"))

    return await _run(request, job)


async def _key(request: web.Request) -> web.Response:
    """{key}: Windows' volume and media keys."""

    async def job(pcs: Pcs, body: dict[str, Any]) -> Any:
        key = str(body.get("key") or "")
        if key not in KEYS:
            raise PcError(f"unknown key {key!r}")
        return await pcs.order(request.match_info["id"], "keys", key=key)

    return await _run(request, job)


async def _diagnose(request: web.Request) -> web.Response:
    """How the PC's player and upscaler go (mpv's counters, mpv-AnimeJaNai's log, the GPU): to find what is slow."""
    return await _run(request, lambda pcs, _body: pcs.order(request.match_info["id"], "diagnose", seconds=30))


async def _stash(request: web.Request) -> web.Response:
    async def job(pcs: Pcs, _body: dict[str, Any]) -> Any:
        pcs.kept_from(request.match_info["id"], await _person(request, pcs))
        return await pcs.order(request.match_info["id"], "stash")

    return await _run(request, job)


async def _close(request: web.Request) -> web.Response:
    return await _run(request, lambda pcs, _body: pcs.order(request.match_info["id"], "close"))


async def _wake(request: web.Request) -> web.Response:
    async def job(pcs: Pcs, _body: dict[str, Any]) -> Any:
        if not await pcs.wake(request.match_info["id"]):
            raise PcError("I do not know how to wake this PC yet: it says its address once it connects")
        return {"ok": True}

    return await _run(request, job)


async def _sleep(request: web.Request) -> web.Response:
    """Put the PC to sleep (the remote's «Suspender»)."""
    actor = normalize_address(request.remote)

    async def job(pcs: Pcs, _body: dict[str, Any]) -> Any:
        pcs.kept_from(request.match_info["id"], await _person(request, pcs))
        return await pcs.sleep(request.match_info["id"], actor)

    return await _run(request, job)


def _appid_in(request: web.Request) -> int:
    value = request.match_info["appid"]
    if not value.isdigit() or len(value) > 10:
        raise web.HTTPNotFound(text="no such game")
    return int(value)


async def _games(request: web.Request) -> web.Response:
    """All the PC's Steam games, each saying whether the library shows it ({?fresh=1}: asked of the PC now)."""
    _same_origin(request)
    try:
        answer = await request.app[PCS].read_games(request.match_info["id"], fresh=request.query.get("fresh") == "1")
    except PcError as error:
        return _fail(str(error))
    return web.json_response(answer)


async def _install_game(request: web.Request) -> web.Response:
    appid = _appid_in(request)
    return await _run(request, lambda pcs, body: pcs.install_game(request.match_info["id"], appid))


async def _choose_game(request: web.Request) -> web.Response:
    """{shown?, playing?}: the game in the TV's library or not, being played or not."""
    appid = _appid_in(request)
    return await _run(request, lambda pcs, body: _now(pcs.choose_game(request.match_info["id"], appid, body)))


async def _now(value: Any) -> Any:
    return value


async def _cover(request: web.Request) -> web.Response:
    """A game's cover ({?wide=1}: its wide header), kept for a week by the browser."""
    _same_origin(request)
    appid = _appid_in(request)
    try:
        data = await request.app[PCS].cover(request.match_info["id"], appid, wide=request.query.get("wide") == "1")
    except PcError as error:
        raise web.HTTPNotFound(text=str(error)) from None
    if not data:
        raise web.HTTPNotFound(text="this game has no cover")
    kind = "image/png" if data.startswith(b"\x89PNG") else "image/jpeg"
    return web.Response(body=data, content_type=kind, headers={"Cache-Control": "private, max-age=604800"})


async def _play(request: web.Request) -> web.Response:
    """{appid}: the TV on the PC and that Steam game started."""
    actor = normalize_address(request.remote)

    async def job(pcs: Pcs, body: dict[str, Any]) -> Any:
        away = await _away(request, pcs)
        return await pcs.play(request.match_info["id"], body.get("appid"), actor, away)

    return await _run(request, job)


async def _steam(request: web.Request) -> web.Response:
    """{action}: bigpicture, close_bigpicture, quit_game, start or shutdown."""
    return await _run(request, lambda pcs, body: pcs.steam(request.match_info["id"], body.get("action")))


async def _usb(request: web.Request) -> web.Response:
    """{action}: connect (take VirtualHere's devices now, and keep them), release (let go) or check."""

    async def job(pcs: Pcs, body: dict[str, Any]) -> Any:
        action = body.get("action")
        if not isinstance(action, str) or action not in USB_ACTIONS:
            raise PcError(f"the VirtualHere actions are {sorted(USB_ACTIONS)}")
        link = pcs.link(request.match_info["id"])
        if not at_least(link.version, USB_VERSION):
            raise PcError("the PC needs to finish updating before it can drive VirtualHere")
        return {"ok": True, "usb": await link.ask("usb", seconds=40, action=action)}

    return await _run(request, job)


def create(hub: Hub, toolbox: Any, folder: Path) -> Pcs:
    return Pcs(hub, toolbox.appliances, folder / "pcs.json")


# --- the demo house ------------------------------------------------------------------------------


# The demo PC's card: an NVIDIA one, upscaling as asked.
DEMO_UPSCALE = {
    "models": list(MPV_SCALERS),
    "wanted": True,
    "chrome": True,
    "gpu": "NVIDIA GeForce RTX 4080",
    "nvidia": True,
    "driver": 5,
}
# It sleeps, and its network card, on a cable, can wake it.
DEMO_CARD = {"name": "Realtek PCIe 2.5GbE Family Controller", "mac": "00:11:22:33:44:55", "up": True, "wired": True}
DEMO_POWER = {"sleep": "s3", "cards": [{**DEMO_CARD, "armed": True, "magic": True}]}
DEMO_WAKE_SECONDS = 4.0
# Its Steam games (real ids, so their covers come from Steam's servers): name, GB, hours, days since played.
DEMO_GAMES = [
    (1426210, "It Takes Two", 45, 31, 2),
    (1086940, "Baldur's Gate 3", 122, 148, 5),
    (413150, "Stardew Valley", 1, 64, 12),
    (1145360, "Hades", 15, 41, 40),
    (620, "Portal 2", 13, 22, 90),
    (504230, "Celeste", 1, 9, 200),
    (268910, "Cuphead", 4, 12, 260),
    (1245620, "ELDEN RING", 60, 87, 300),
    (367520, "Hollow Knight", 9, 30, 400),
    (730, "Counter-Strike 2", 35, 210, 15),
]


DEMO_USB_DEVICES = ("Steam Controller", "Xbox Wireless Controller", "Logitech K400 Plus")


def demo_usb(mine: bool, skip: list[str] = ()) -> dict[str, Any]:
    """The demo house's VirtualHere hub by the sofa, with its three devices."""
    hub = {"name": "Hub del salón", "address": "salon-hub:7575"}
    devices = [
        {"address": f"salon-hub.{111 + n}", "name": name, "hub": hub["address"], "mine": mine and name not in skip}
        | {"other": None, "auto": False, "skipped": name in skip}
        for n, name in enumerate(DEMO_USB_DEVICES)
    ]
    wanted = [device for device in devices if not device["skipped"]]
    mine_n = sum(device["mine"] for device in wanted)
    return {"client": True, "running": True, "hubs": [hub], "devices": devices, "error": None} | {
        "wanted": len(wanted),
        "mine": mine_n,
        "synced": bool(wanted) and mine_n == len(wanted),
    }


def demo_games() -> list[dict[str, Any]]:
    now = int(time.time())
    return [
        {"appid": appid, "name": name, "size": gb << 30, "last_played": now - days * 86400, "playtime": hours * 60}
        | {"installed": True}
        for appid, name, gb, hours, days in DEMO_GAMES
    ]


class _NoSocket:
    async def close(self) -> None:
        return None


class DemoLink(Link):
    """The demo house's PC: nothing is there, so it says it did what it was asked and shows it."""

    def __init__(self, changed: Callable[[], None], gone: Callable[[], None] | None = None) -> None:
        super().__init__(_NoSocket())  # type: ignore[arg-type]
        self.version = agent_version()
        self.changed = changed
        self.gone = gone  # put to sleep: it goes away a moment after answering
        self.skip_usb: list[str] = []

    async def motion(self, on: bool) -> None:
        await self.ask("lsfg", on=on)

    async def ask(
        self, op: str, seconds: float = ORDER_SECONDS, *, on_progress: Callable[[str], None] | None = None, **args: Any
    ) -> Any:
        page = self.state.get("page")
        video = (page or {}).get("video") or {}
        if op == "open":
            url = str(args.get("url") or "")
            name = url.rstrip("/").rsplit("/", 1)[-1].lstrip("@") or "directo"
            site = "YouTube" if "youtu" in url else "Twitch"
            moment = (parse_qs(urlsplit(url).query).get("t") or ["0"])[0]
            found = re.fullmatch(r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s?)?", moment)
            at = sum(int(n or 0) * k for n, k in zip(found.groups(), (3600, 60, 1), strict=True)) if found else 0
            live = video_mark(url) is None and "youtu" not in url
            video = {"paused": False, "muted": False, "live": live, "rate": 1, "ended": False, "time": at}
            video |= {"height": 1080, "screen": 2160, "volume": 75}
            page = {"title": f"{name} - {site}", "url": url, "video": video, "shield": args.get("shield") is True}
            if (self.state.get("player") or {}).get("wanted") == "mpv":
                page |= {"player": "mpv"}  # the shield it was opened with stays, as the agent says it
            self.state = {**self.state, "page": page, "stashed": 3}
        elif op == "audio":
            if args["target"] == "windows":
                self.state["audio"]["windows"] = args["level"]
            elif video:
                video["volume"] = args["level"]
        elif op == "media" and args.get("action") == "state":
            return dict(video) if page else None
        elif op == "media" and page:
            action = args.get("action")
            if action in ("play_pause", "play", "pause"):
                video["paused"] = action == "pause" or (action == "play_pause" and not video.get("paused"))
            elif action == "mute":
                video["muted"] = not video.get("muted")
            self.state = {**self.state, "page": {**page, "video": dict(video)}}
        elif op == "speed" and page:
            self.state = {**self.state, "page": {**page, "video": {**video, "rate": args.get("rate")}}}
        elif op == "seek" and page and isinstance(args.get("by"), int):
            moved = {**video, "time": max(0, (video.get("time") or 0) + args["by"])}
            self.state = {**self.state, "page": {**page, "video": moved}}
            self.changed()
            return dict(moved)
        elif op == "shield" and page:
            self.state = {**self.state, "page": {**page, "shield": args.get("on") is True}}
        elif op == "layer" and page and (args.get("data") or {}).get("view") in ("table", "board", "hide", "end"):
            data = args["data"]  # the board on the TV, as the agent says it: «Tabla» («now») or «Hoy» («today»)
            shown = data.get("board") if data["view"] in ("table", "board") else None
            self.state = {**self.state, "page": {**page, "layer": shown}}
        elif op == "lsfg":
            self.lsfg = args["on"]
        elif op in ("upscale", "player"):
            if op == "upscale":
                on = args.get("on") is True
                self.state["upscale"] = {**DEMO_UPSCALE, "wanted": on, "chrome": on}
            name = args.get("player") or args.get("name")
            self.state["player"] = {"wanted": name, "mpv": True}
            if page:
                self.state["page"] = {**page, "player": name}
            mode = args.get("mode")
            self.state["upscale"]["mode"] = mode
            self.state["upscale"]["applied"] = "balanced_sharp" if mode == "auto" else mode
        elif op in ("restore", "close"):
            stashed = 0 if op == "restore" else self.state.get("stashed", 0)
            self.state = {**self.state, "page": None, "stashed": stashed}
        elif op == "stash":
            self.state = {**self.state, "stashed": 3}
        elif op == "games":
            return {"steam": True, "games": demo_games()}
        elif op == "game_cover":
            return {"jpeg": None}
        elif op == "steam":
            steam = dict(self.state.get("steam") or {"running": True, "game": None, "name": None, "bigpicture": False})
            action = args.get("action")
            if action == "launch":
                name = next((name for appid, name, *_ in DEMO_GAMES if appid == args.get("appid")), None)
                steam |= {"running": True, "game": args.get("appid"), "name": name}
                self.state = {**self.state, "page": None, "stashed": 3}
            elif action == "quit_game":
                steam |= {"game": None, "name": None}
            elif action in ("bigpicture", "close_bigpicture"):
                steam |= {"running": True, "bigpicture": action == "bigpicture"}
                if action == "bigpicture":
                    self.state = {**self.state, "page": None}
            elif action == "shutdown":
                steam = {"running": False, "game": None, "name": None, "bigpicture": False}
            self.state = {**self.state, "steam": steam}
        elif op == "mac":
            steam = dict(self.state.get("steam") or {})
            if args.get("action") == "start":
                name = next((name for appid, name, *_ in DEMO_GAMES if appid == args.get("appid")), None)
                keep = ("appid", "width", "height", "hz", "frames")
                session = {key: args.get(key) for key in keep} | {"id": args.get("session"), "name": name}
                session |= {"phase": "playing", "left": None, "lsfg": "off", "reason": None}
                steam |= {"running": True, "game": args.get("appid"), "name": name}
                self.state = {**self.state, "page": None, "mac": {"clients": 1, "session": session, "last": None}}
            elif (now := mac_session(self.state)) and args.get("action") == "frames":
                now = now | {"frames": args["frames"], "lsfg": "off" if args["frames"] == "native" else "active"}
                self.state = {**self.state, "mac": {**self.state["mac"], "session": now}}
            elif now:
                last = {key: now[key] for key in ("id", "appid", "name")} | {"reason": "asked"}
                steam |= {"game": None, "name": None}
                self.state = {**self.state, "mac": {"clients": 0, "session": None, "last": last}}
            self.state = {**self.state, "steam": steam}
        elif op == "usb":
            skip = args.get("skip", self.skip_usb)
            self.skip_usb = skip if isinstance(skip, list) else []
            usb = self.state.get("usb") or demo_usb(True)
            mine = args.get("action") != "release" and (args.get("action") == "connect" or usb["mine"] > 0)
            self.state = {**self.state, "usb": demo_usb(mine, self.skip_usb)}
            self.changed()
            return self.state["usb"]
        elif op == "sleep":
            if self.gone is not None:
                asyncio.get_running_loop().call_later(1.0, self.gone)
            return {"sleeping": True}
        video = (self.state.get("page") or {}).get("video") or {}
        active = video and not video.get("paused") and not video.get("ended")
        self.state["lsfg"] = {"status": ("active" if active else "waiting") if self.lsfg else "off", "hz": 60}
        self.changed()
        return {"ok": True}


class DemoPcs(Pcs):
    """The demo house's PCs: one put to sleep goes away, and comes back a few seconds after it is woken."""

    def __init__(self, hub: Hub, appliances: Callable[[], list[Appliance]]) -> None:
        super().__init__(hub, appliances, None)
        self.asleep: dict[str, Link] = {}

    def gone(self, pc_id: str) -> None:
        link = self.links.pop(pc_id, None)
        if link is not None:
            self.asleep[pc_id] = link
            self.changed(save=False)

    async def wake(self, pc_id: str, *, quiet: bool = False) -> bool:
        item = self.get(pc_id)
        link = self.asleep.get(pc_id)
        if link is None or pc_id in self.links:
            return False
        self._waking[pc_id] = time.time() + WAKE_SECONDS
        self.changed(save=False)

        def back() -> None:
            if self.asleep.pop(pc_id, None) is not None:
                self.links[pc_id] = link
                item.slept = None
                self._quiet_wake.discard(pc_id)
                self._waking.pop(pc_id, None)
                self.changed(save=False)

        asyncio.get_running_loop().call_later(DEMO_WAKE_SECONDS, back)
        return True


def demo_pcs(hub: Hub, appliances: Callable[[], list[Appliance]]) -> Pcs:
    """A PC already paired and on, for the demo house: the TV's «Esports» and its remote have something to drive."""
    pcs = DemoPcs(hub, appliances)
    item = Paired("demo", "PC del salón", _hash(secrets.token_urlsafe(8)), time.time(), macs=["00:11:22:33:44:55"])
    item.power = DEMO_POWER
    item.games, item.games_read = demo_games(), time.time()
    item.shown, item.playing = [1086940, 413150, 1145360, 620, 504230], [1426210, 1086940]
    pcs.paired[item.id] = item
    link = DemoLink(lambda: pcs.changed(save=False), gone=lambda: pcs.gone(item.id))
    link.base = "http://127.0.0.1:8099"  # the demo's own address, for Atalaya's pages (a bertso session)
    link.state = {
        "page": None,
        "stashed": 0,
        "upscale": dict(DEMO_UPSCALE),
        "lsfg": {"status": "off", "hz": 60},
        "player": {"wanted": "chrome", "mpv": True},
    }
    link.state["audio"] = {"windows": 65, "muted": False, "display": True}
    link.state["power"] = DEMO_POWER
    link.state["steam"] = {"running": True, "game": None, "name": None, "bigpicture": False, "closing": False}
    link.state["usb"] = demo_usb(True)
    link.state["mac"] = {"clients": 0, "session": None, "last": None}
    pcs.links[item.id] = link
    return pcs
