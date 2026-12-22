"""Public search results. Only provider ids, never model-supplied URLs, become playback links."""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta
from typing import Any
from weakref import WeakValueDictionary

from .esports import (
    YOUTUBE_COOKIES,
    YOUTUBE_LIVE_FILTER,
    Esports,
    EsportsError,
    thumb_path,
    twitch_item,
    words,
    youtube_data,
)

# Words of a request that name nothing.
SKIPPED = frozenset(("en", "el", "de", "la", "los", "las", "del", "al", "un", "una", "y", "ver", "pon", "busca"))
SKIPPED |= {"quiero", "the", "of", "on", "a", "an", "and", "watch"}


def gemelos(query: str) -> bool:
    return bool(re.search(r"\b(?:la ?)?(?:casa(?: ?de ?los)?|zona) ?gemelos(?:vip\d*|oficial|yt)?\b", words(query)))


def youtube_items(page: str) -> list[dict[str, Any]]:
    """Only primary video results, excluding ads, suggestions and scheduled broadcasts."""
    data = youtube_data(page)
    if not data:
        raise EsportsError("missing YouTube search data")
    primary = data.get("contents", {}).get("twoColumnSearchResultsRenderer", {}).get("primaryContents", {})
    sections = primary.get("sectionListRenderer", {}).get("contents")
    if not isinstance(sections, list):
        raise EsportsError("unknown YouTube search layout")

    def label(field: Any) -> str:
        if not isinstance(field, dict):
            return ""
        return field.get("simpleText") or "".join(run.get("text", "") for run in field.get("runs", []))

    found = {}
    for section in sections:
        for card in section.get("itemSectionRenderer", {}).get("contents", []):
            row = card.get("videoRenderer") or {}
            video = row.get("videoId")
            if not isinstance(video, str) or not re.fullmatch(r"[a-zA-Z0-9_-]{11}", video) or video in found:
                continue
            live = any(
                badge.get("metadataBadgeRenderer", {}).get("style") == "BADGE_STYLE_TYPE_LIVE_NOW"
                for badge in row.get("badges", [])
            )
            duration = label(row.get("lengthText"))
            name, title = label(row.get("ownerText")), label(row.get("title"))
            if row.get("upcomingEventData") or not (live or duration) or not name or not title:
                continue
            found[video] = {
                "id": f"yt:{video}",
                "platform": "youtube",
                "name": name[:90],
                "title": title[:200],
                "live": live,
                "kind": "live" if live else "video",
                "duration": duration[:12],
                "published": label(row.get("publishedTimeText"))[:50],
                "audience": label(row.get("shortViewCountText"))[:50],
                "url": f"https://www.youtube.com/watch?v={video}",
                "thumb": thumb_path(f"https://i.ytimg.com/vi/{video}/hqdefault.jpg"),
            }
    return list(found.values())[:12]


async def youtube(esports: Esports, query: str, language: str, *, live: bool = False) -> list[dict[str, Any]]:
    """What YouTube's search gives for `query`; with `live`, only what is on now."""
    params = {"search_query": query, "hl": language, **({"sp": YOUTUBE_LIVE_FILTER} if live else {})}
    async with esports.session().get(
        "https://www.youtube.com/results", params=params, cookies=YOUTUBE_COOKIES
    ) as response:
        if response.status != 200:
            raise EsportsError(f"YouTube answered {response.status}")
        return youtube_items(await response.text())


async def twitch_live(esports: Esports, query: str) -> list[dict[str, Any]]:
    """The channels on now that Twitch finds for `query` (by name, title or category), the most watched first."""
    params = [("query", query), ("live_only", "true"), ("first", "8")]
    rows = await esports._helix(params, "search/channels")  # noqa: SLF001
    logins = [str(row["broadcaster_login"]) for row in rows if row.get("broadcaster_login")]
    if not logins:
        return []
    streams = await esports._helix([("user_login", login) for login in logins])  # noqa: SLF001
    found = [{**twitch_item(stream, set()), "kind": "live"} for stream in streams]
    return sorted(found, key=lambda one: -(one.get("viewers") or 0))


async def twitch_top(esports: Esports, category: str, language: str) -> list[dict[str, Any]]:
    """What is on now on Twitch in a category (a game, «Just Chatting»; "" for any) and a language ("" for any),
    the most watched first. A category Twitch does not have gives nothing: never another one's streams."""
    params = [("first", "14"), *([("language", language)] if language else [])]
    if category:
        said = words(category)
        game = next((g.twitch_id for g in esports.catalog.values() if g.twitch_id and words(g.name) == said), None)
        if game is None:
            rows = await esports._helix([("query", category), ("first", "10")], "search/categories")  # noqa: SLF001
            game = next((str(row["id"]) for row in rows if words(str(row.get("name") or "")) == said), None)
        if game is None:
            return []
        params.append(("game_id", game))
    return [{**twitch_item(one, set()), "kind": "live"} for one in await esports._helix(params)]  # noqa: SLF001


def interleaved(lists: list[list[dict[str, Any]]], limit: int) -> list[dict[str, Any]]:
    """The first of each list, then the second of each…, once per address: no search hides the others."""
    found: dict[str, dict[str, Any]] = {}
    for place in range(max((len(rows) for rows in lists), default=0)):
        for rows in lists:
            if place < len(rows):
                found.setdefault(rows[place]["url"], rows[place])
    return list(found.values())[:limit]


def fitted(said: dict[str, Any], fields: tuple[str, ...], limit: int) -> str:
    """`said` as the JSON the model reads, its lists in `fields` cut from the end until it fits in `limit`."""

    def encode() -> str:
        return json.dumps(said, ensure_ascii=False, separators=(",", ":"))

    for name in fields:
        while said.get(name) and len(encode()) > limit:
            said[name] = said[name][:-1]
    return encode()


def near(said: str, word: str) -> bool:
    """`said` as part of `word`, or one slip of the finger away from it («carlsem», «worlsd»)."""
    if said in word:
        return True
    if len(said) < 5 or abs(len(said) - len(word)) > 1:
        return False
    same = next((n for n, (a, b) in enumerate(zip(said, word, strict=False)) if a != b), min(len(said), len(word)))
    a, b = said[same:], word[same:]
    swapped = len(a) > 1 and len(b) > 1 and a[0] == b[1] and a[1] == b[0] and a[2:] == b[2:]
    return a[1:] == b[1:] or a[1:] == b or a == b[1:] or swapped


def matcher(term: str, *, loose: bool = False) -> Callable[..., bool]:
    """Whether every word of `term` is in what it is given; `loose` forgives one slip in each longer word."""
    wanted = term.split()

    def matches(*values: Any) -> bool:
        haystack = words(" ".join(str(v) for v in values if v))
        if not loose:
            return all(word in haystack for word in wanted)
        every = haystack.split()
        return all(any(near(word, one) for one in every) for word in wanted)

    return matches


def day_of(query: str, now: datetime) -> tuple[str, tuple[float, float] | None]:
    """`query` without the day it names, and that day as (from, to): «ajedrez hoy», «LoL este finde»."""
    text = f" {words(query)} "
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)

    def span(first: int, days: int = 1, hour: int = 0) -> tuple[float, float]:
        begin = midnight + timedelta(days=first)
        until = midnight + timedelta(days=first + days, hours=6 if hour else 0)
        return begin.replace(hour=hour).timestamp(), until.timestamp()

    saturday = (5 - now.weekday()) % 7 if now.weekday() != 6 else -1
    for said, when in (
        ("esta noche|tonight", span(0, hour=19)),
        ("(?:este |el )?(?:fin de semana|finde)|(?:this )?weekend", span(saturday, 2)),
        ("hoy|today", span(0)),
        ("manana|tomorrow", span(1)),
    ):
        if re.search(rf" (?:{said}) ", text):
            return " ".join(re.sub(rf" (?:{said}) ", " ", text).split()), when
    return query, None


def intent(query: str) -> tuple[str, str | None]:
    """The same type filter in both local indexes. Preserve names such as League of Legends."""
    every = words(query).split()
    tokens = [word for word in every if word not in SKIPPED] or every
    live = {"directo", "directos", "live", "ahora", "streaming"}
    past = {"video", "videos", "replay", "repeticion", "repeticiones", "vod"}
    now, replay = bool(live.intersection(tokens)), bool(past.intersection(tokens))
    if not now and not replay:
        return " ".join(tokens), None
    ignored = live | past | SKIPPED
    return " ".join(w for w in tokens if w not in ignored), None if now == replay else "live" if now else "past"


class SearchCache:
    """Reuse only model suggestions, never the channel status, viewer state or confirmation tokens.

    Callers bound concurrency with their own semaphores. Waiting tasks keep their lock alive
    until the last reader leaves.
    """

    def __init__(self) -> None:
        self.kept: dict[tuple[Any, ...], tuple[float, dict[str, Any]]] = {}
        self.locks: WeakValueDictionary[tuple[Any, ...], asyncio.Lock] = WeakValueDictionary()

    async def suggestions(self, key: tuple[Any, ...], ask: Callable[[], Awaitable[dict[str, Any]]]) -> dict[str, Any]:
        async with self.locks.setdefault(key, asyncio.Lock()):
            now = time.monotonic()
            self.kept = {k: v for k, v in self.kept.items() if v[0] > now}
            if key in self.kept:
                return self.kept[key][1]
            result = await ask()
            if isinstance(result, dict) and any(
                result.get(key) for key in ("name", "channels", "searches", "streams", "creator", "answer", "picks")
            ):
                if len(self.kept) >= 32:
                    self.kept.pop(next(iter(self.kept)))
                self.kept[key] = (time.monotonic() + 600, result)
            return result
