"""What is live now in the games the house follows (League of Legends, chess, StarCraft II).

Twitch: with a Twitch app's client id and secret (dev.twitch.tv, free; the twitch_client_id and
twitch_client_secret options) its Helix API lists the live streams of each game, the most watched
first, in Spanish and English, with the house's favourite channels on top. Without them, the
favourite channels are offered as they are, without knowing whether they are live.

YouTube: each favourite channel's /live address leads to its live video while there is one; that
page says so (no key needed). Its consent page is skipped with the cookie a «reject all» leaves.

Answers are kept for a minute and a half: the page asks each time it is opened. Thumbnails are
fetched by the server (thumb), from Twitch's and YouTube's image hosts only, so the page loads
nothing from outside.
"""

from __future__ import annotations

import asyncio
import html
import re
import time
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

from .hub import log

CACHE_SECONDS = 90.0
TOKEN_MARGIN_SECONDS = 300.0
MAX_STREAMS = 24
LANGUAGES = ("es", "en")
THUMB_HOSTS = frozenset({"static-cdn.jtvnw.net", "i.ytimg.com"})
MAX_THUMB = 600 * 1024
THUMBS_KEPT = 120
THUMB_SECONDS = 180.0
USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0 Safari/537.36"
)


@dataclass(frozen=True)
class Game:
    name: str
    twitch_id: str  # Twitch's id of the game (category)
    channels: tuple[str, ...]  # favourite Twitch channels, shown first
    youtube: tuple[str, ...] = ()  # favourite YouTube channels, by their @handle


GAMES: dict[str, Game] = {
    "lol": Game("League of Legends", "21779", ("lolesports", "lec", "lvpes", "caedrel"), ("@lolesports",)),
    "chess": Game("Ajedrez", "743", ("chess", "gmhikaru", "gothamchess", "botezlive"), ("@chess", "@GMHikaru")),
    "sc2": Game("StarCraft II", "490422", ("esl_sc2", "wardiii", "harstem", "starcraft")),
}


class EsportsError(ValueError):
    pass


def thumb_path(url: str) -> str:
    return f"api/pc/thumb?u={quote(url, safe='')}" if url else ""


def parse_youtube_live(page: str, handle: str) -> dict[str, Any] | None:
    """The live video a channel's /live page leads to, or None when the channel is not live."""
    canonical = re.search(r'<link rel="canonical" href="https://www\.youtube\.com/watch\?v=([\w-]{11})"', page)
    if not canonical or not re.search(r'"isLive(?:Now)?":true', page):
        return None
    video = canonical.group(1)
    title = re.search(r'<meta name="title" content="([^"]*)"', page)
    owner = re.search(r'"ownerChannelName":"((?:[^"\\]|\\.)*)"', page)
    viewers = re.search(r'"originalViewCount":"(\d+)"', page)
    return {
        "id": f"yt:{video}",
        "platform": "youtube",
        "channel": handle,
        "name": html.unescape(owner.group(1)) if owner else handle.lstrip("@"),
        "title": html.unescape(title.group(1)) if title else "",
        "viewers": int(viewers.group(1)) if viewers else None,
        "thumb": thumb_path(f"https://i.ytimg.com/vi/{video}/mqdefault_live.jpg"),
        "url": f"https://www.youtube.com/watch?v={video}",
        "live": True,
        "featured": True,
    }


def twitch_item(stream: dict[str, Any], featured: set[str]) -> dict[str, Any]:
    login = str(stream.get("user_login") or "")
    thumb = str(stream.get("thumbnail_url") or "").replace("{width}", "640").replace("{height}", "360")
    return {
        "id": f"tw:{login}",
        "platform": "twitch",
        "channel": login,
        "name": str(stream.get("user_name") or login),
        "title": str(stream.get("title") or ""),
        "viewers": stream.get("viewer_count"),
        "lang": stream.get("language"),
        "thumb": thumb_path(thumb),
        "url": f"https://www.twitch.tv/{login}",
        "live": True,
        "featured": login.lower() in featured,
    }


def channel_item(login: str) -> dict[str, Any]:
    """A favourite Twitch channel, without knowing whether it is live (no Twitch key)."""
    return {
        "id": f"tw:{login}",
        "platform": "twitch",
        "channel": login,
        "name": login,
        "title": "",
        "viewers": None,
        "thumb": "",
        "url": f"https://www.twitch.tv/{login}",
        "live": None,
        "featured": True,
    }


def arrange(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The favourites that are live first, then the rest of the live streams, the most watched first."""
    seen: set[str] = set()
    unique = [item for item in items if not (item["id"] in seen or seen.add(item["id"]))]
    return sorted(unique, key=lambda item: (not item["live"], not item["featured"], -(item["viewers"] or 0)))


class Esports:
    def __init__(self, client_id: str = "", client_secret: str = "") -> None:
        self.client_id = client_id.strip()
        self.client_secret = client_secret.strip()
        self._session: aiohttp.ClientSession | None = None
        self._token: tuple[str, float] | None = None
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._thumbs: OrderedDict[str, tuple[float, bytes, str]] = OrderedDict()
        self._locks: dict[str, asyncio.Lock] = {}

    @property
    def twitch(self) -> bool:
        return bool(self.client_id and self.client_secret)

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=12), headers={"User-Agent": USER_AGENT}
            )
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def _twitch_token(self) -> str:
        if self._token and self._token[1] > time.time():
            return self._token[0]
        params = {"client_id": self.client_id, "client_secret": self.client_secret, "grant_type": "client_credentials"}
        async with self.session().post("https://id.twitch.tv/oauth2/token", params=params) as response:
            if response.status != 200:
                raise EsportsError(f"Twitch refused the app's key ({response.status})")
            data = await response.json()
        self._token = (
            str(data["access_token"]),
            time.time() + float(data.get("expires_in", 3600)) - TOKEN_MARGIN_SECONDS,
        )
        return self._token[0]

    async def _helix(self, params: list[tuple[str, str]]) -> list[dict[str, Any]]:
        headers = {"Client-Id": self.client_id, "Authorization": f"Bearer {await self._twitch_token()}"}
        async with self.session().get("https://api.twitch.tv/helix/streams", params=params, headers=headers) as answer:
            if answer.status == 401:
                self._token = None
            if answer.status != 200:
                raise EsportsError(f"Twitch answered {answer.status}")
            return list((await answer.json()).get("data") or [])

    async def _twitch_live(self, game: Game) -> list[dict[str, Any]]:
        featured = {login.lower() for login in game.channels}
        top = [("game_id", game.twitch_id), ("first", str(MAX_STREAMS)), *(("language", lang) for lang in LANGUAGES)]
        mine = [("user_login", login) for login in game.channels]
        found = await asyncio.gather(self._helix(top), self._helix(mine))
        # A favourite channel counts here only while it streams this game.
        streams = [s for s in found[1] if str(s.get("game_id")) == game.twitch_id] + found[0]
        return [twitch_item(stream, featured) for stream in streams]

    async def _youtube_live(self, handle: str) -> dict[str, Any] | None:
        cookies = {"SOCS": "CAI", "CONSENT": "PENDING+999"}
        headers = {"Accept-Language": "es-ES,es;q=0.9,en;q=0.8"}
        url = f"https://www.youtube.com/{handle}/live"
        async with self.session().get(url, cookies=cookies, headers=headers) as response:
            if response.status != 200:
                return None
            page = await response.text()
        return parse_youtube_live(page, handle)

    async def live(self, key: str) -> dict[str, Any]:
        """{game, name, items, twitch: whether Twitch is asked, errors}: what is live now in that game."""
        game = GAMES.get(key)
        if game is None:
            raise EsportsError(f"unknown game {key!r}")
        async with self._locks.setdefault(key, asyncio.Lock()):
            kept = self._cache.get(key)
            if kept and kept[0] > time.monotonic():
                return kept[1]
            jobs: list[Any] = [self._youtube_live(handle) for handle in game.youtube]
            if self.twitch:
                jobs.append(self._twitch_live(game))
            results = await asyncio.gather(*jobs, return_exceptions=True)
            items: list[dict[str, Any]] = []
            errors = []
            for result in results:
                if isinstance(result, BaseException):
                    log.info("esports %s: %s", key, result)
                    errors.append(str(result))
                elif isinstance(result, list):
                    items.extend(result)
                elif result:
                    items.append(result)
            if not self.twitch:
                items.extend(channel_item(login) for login in game.channels)
            answer = {"game": key, "name": game.name, "items": arrange(items), "twitch": self.twitch, "errors": errors}
            self._cache[key] = (time.monotonic() + CACHE_SECONDS, answer)
            return answer

    async def thumb(self, url: str) -> tuple[bytes, str]:
        """A stream's thumbnail, from Twitch's or YouTube's image host only, kept a few minutes."""
        if urlsplit(url).scheme != "https" or urlsplit(url).hostname not in THUMB_HOSTS:
            raise EsportsError("not a thumbnail")
        kept = self._thumbs.get(url)
        if kept and kept[0] > time.monotonic():
            self._thumbs.move_to_end(url)
            return kept[1], kept[2]
        async with self.session().get(url) as response:
            kind = response.headers.get("Content-Type", "").split(";")[0]
            if response.status != 200 or not kind.startswith("image/"):
                raise EsportsError("no thumbnail")
            body = await response.content.read(MAX_THUMB + 1)
        if len(body) > MAX_THUMB:
            raise EsportsError("thumbnail too big")
        self._thumbs[url] = (time.monotonic() + THUMB_SECONDS, body, kind)
        while len(self._thumbs) > THUMBS_KEPT:
            self._thumbs.popitem(last=False)
        return body, kind
