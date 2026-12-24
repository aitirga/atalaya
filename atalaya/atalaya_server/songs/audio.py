"""A recording of each song, to hear how it goes: a video of YouTube, of which only the sound matters, or the address
of an audio file somebody gives. YouTube's own player plays it, small (song-audio.js): nothing is downloaded.

It is looked for on YouTube's results page, as Esports does, and slowly: that page stops answering whoever asks a lot.
"""

from __future__ import annotations

import html
import re
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

import aiohttp

from ..esports import USER_AGENT, YOUTUBE_COOKIES, _plain, _renderers, clock_length, youtube_data
from .music import plain, words
from .sources import _named, _tokens

SECONDS = 15
MOST = 6
SHORT, LONG = 45, 600  # seconds a song lasts, more or less
_ID = re.compile(r"[\w-]{11}", re.ASCII)
_OTHER = re.compile(
    r"\b(karaoke\w*|tutorial|cover|reaction|reaccion|instrumental|playback|lesson|clase|cifra|partitura|"
    r"como tocar|how to play|remix|sped up|slowed|full album|disco completo|mix)\b"
)


_LABEL = re.compile(r"(?i)\b(?:musika|hitzak|letra|música|musica|egilea|autor|herrikoia|tradicional|trad)\b[.:]?")


def singer(author: str) -> str:
    """Who to look for, from what a sheet says: «Musika: X; Hitzak: Y» is X."""
    return next(
        (name for one in re.split(r"[;,/()&+]| eta | y ", author) if (name := _LABEL.sub(" ", one).strip(" .:"))), ""
    )


class AudioError(Exception):
    """YouTube did not answer, or what it answered is not a page of results."""


def results(data: Any) -> list[dict[str, Any]]:
    """The videos of a page of results: { kind, id, title, by, seconds }."""
    found: dict[str, dict[str, Any]] = {}
    for one in _renderers(data):
        ident, seconds = str(one.get("videoId") or ""), clock_length(_plain(one.get("lengthText")))
        if not _ID.fullmatch(ident) or not seconds:  # a live one has no length
            continue
        title, by = (html.unescape(_plain(one.get(name))) for name in ("title", "ownerText"))
        found.setdefault(
            ident, {"kind": "youtube", "id": ident, "title": words(title, 120), "by": words(by, 80), "seconds": seconds}
        )
    return list(found.values())


def rank(song: dict[str, Any], found: list[dict[str, Any]], asked: str = "") -> list[dict[str, Any]]:
    """The likeliest first, each with `sure`: whether its title says it is this song."""
    title = asked or song["title"]
    author = {one for one in _tokens(_LABEL.sub(" ", song["author"])) if len(one) > 2}
    names = [one for one in {title, re.sub(r"\(.*?\)", " ", title), *re.findall(r"\((.*?)\)", title)} if _tokens(one)]
    ranked = []
    for place, one in enumerate(found):
        told = _tokens(f"{one['title']} {one['by']}")
        inside = max((len(_tokens(name) & told) / len(_tokens(name)) for name in names), default=0.0)
        inside = max([inside, *(_named(title, part) for part in re.split(r"[-–—|:]", one["title"]))])
        points = inside + 0.3 * bool(author & told) - 0.04 * place
        points += 0.2 * bool(author & _tokens(one["by"])) + 0.1 * one["by"].endswith("- Topic")  # who sings it
        points -= 0.4 * bool(_OTHER.search(plain(f"{one['title']} {one['by']}")))
        points -= 0.5 * (not SHORT <= one["seconds"] <= LONG)
        ranked.append((points, {**one, "sure": inside >= 0.75 and points >= 0.5}))
    ranked.sort(key=lambda pair: -pair[0])
    return [one for _, one in ranked[:MOST]]


def chosen(raw: Any) -> dict[str, Any] | None:
    """What somebody picks for a song, or the address they paste; None if it is not a recording."""
    if isinstance(raw, str):
        raw = raw.strip()
        try:
            parts = urlsplit(raw if "://" in raw else f"https://{raw}")
        except ValueError:  # http://[
            return None
        host = (parts.hostname or "").removeprefix("www.").removeprefix("m.").removeprefix("music.")
        path = [one for one in parts.path.split("/") if one]
        ident = ""
        if host == "youtu.be" and path:
            ident = path[0]
        elif host in ("youtube.com", "youtube-nocookie.com"):
            ident = (parse_qs(parts.query).get("v") or [""])[0]
            if not ident and len(path) > 1 and path[0] in ("shorts", "embed", "live"):
                ident = path[1]
        if _ID.fullmatch(ident):
            return {"kind": "youtube", "id": ident, "title": "", "by": "", "seconds": 0}
        if parts.scheme == "https" and host and re.search(r"\.(mp3|m4a|ogg|opus|wav|aac)$", parts.path, re.I):
            name = path[-1].rsplit(".", 1)[0].replace("_", " ").replace("-", " ")
            return {"kind": "file", "url": parts.geturl()[:500], "title": words(name, 120), "by": host, "seconds": 0}
        return None
    if not isinstance(raw, dict):
        return None
    if raw.get("kind") == "youtube" and _ID.fullmatch(str(raw.get("id"))):
        seconds = raw.get("seconds")
        length = seconds if type(seconds) is int and 0 <= seconds < 100_000 else 0
        told = {"title": words(raw.get("title"), 120), "by": words(raw.get("by"), 80)}
        return {"kind": "youtube", "id": raw["id"], **told, "seconds": length}
    return chosen(str(raw.get("url") or "")) if raw.get("kind") == "file" else None


class Audio:
    """Looks for recordings; what was asked is kept a while."""

    def __init__(self) -> None:
        self._kept: dict[str, tuple[float, list[dict[str, Any]]]] = {}

    async def search(self, song: dict[str, Any], asked: str = "") -> list[dict[str, Any]]:
        title = asked or song["title"]
        query = " ".join(f"{title} {'' if asked else singer(song['author'])}".split())[:120]
        mark = plain(query)
        if (kept := self._kept.get(mark)) and kept[0] > time.monotonic():
            return rank(song, kept[1], asked)
        timeout = aiohttp.ClientTimeout(total=SECONDS)
        headers = {"User-Agent": USER_AGENT, "Accept-Language": "es-ES,es;q=0.9"}
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout, headers=headers) as session,
                session.get(
                    "https://www.youtube.com/results",
                    params={"search_query": query, "hl": "es"},
                    cookies=YOUTUBE_COOKIES,
                ) as answer,
            ):
                if answer.status != 200:
                    raise AudioError(f"YouTube answered {answer.status}")
                data = youtube_data(await answer.text())
        except (aiohttp.ClientError, TimeoutError) as error:
            raise AudioError(f"YouTube did not answer: {error}") from error
        if data is None:
            raise AudioError("YouTube's page has no data")
        found = results(data)[:15]
        self._kept = {name: one for name, one in self._kept.items() if one[0] > time.monotonic()}
        self._kept[mark] = (time.monotonic() + 1800, found)
        return rank(song, found, asked)

    async def about(self, one: dict[str, Any]) -> dict[str, Any] | None:
        """A video with its title and whose it is; None if it cannot be played in another page."""
        if one["kind"] != "youtube":
            return one
        timeout = aiohttp.ClientTimeout(total=SECONDS)
        address = f"https://www.youtube.com/watch?v={one['id']}"
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as session,
                session.get("https://www.youtube.com/oembed", params={"url": address, "format": "json"}) as answer,
            ):
                if answer.status in (400, 401, 403, 404):
                    return None
                told = await answer.json() if answer.status == 200 else {}
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            raise AudioError(f"YouTube did not answer: {error}") from error
        title, by = words(told.get("title"), 120), words(told.get("author_name"), 80)
        return {**one, "title": one["title"] or title, "by": one["by"] or by}

    async def pick(self, song: dict[str, Any]) -> dict[str, Any] | None:
        """The one for a song that has none, if one of the first is surely it."""
        found = [one for one in await self.search(song) if one["sure"]]
        if not found and song["author"]:  # what the sheet says of its author may be too much
            found = [one for one in await self.search(song, song["title"]) if one["sure"]]
        for one in found[:3]:
            if found := await self.about({name: value for name, value in one.items() if name != "sure"}):
                return found
        return None
