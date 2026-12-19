"""Public search results. Only provider ids, never model-supplied URLs, become playback links."""

from __future__ import annotations

import asyncio
import re
import time
from collections.abc import Awaitable, Callable
from typing import Any
from weakref import WeakValueDictionary

from .esports import YOUTUBE_COOKIES, Esports, EsportsError, thumb_path, words, youtube_data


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


async def youtube(esports: Esports, query: str, language: str) -> list[dict[str, Any]]:
    async with esports.session().get(
        "https://www.youtube.com/results", params={"search_query": query, "hl": language}, cookies=YOUTUBE_COOKIES
    ) as response:
        if response.status != 200:
            raise EsportsError(f"YouTube answered {response.status}")
        return youtube_items(await response.text())


def intent(query: str) -> tuple[str, str | None]:
    """The same type filter in both local indexes. Preserve names such as League of Legends."""
    tokens = words(query).split()
    live = {"directo", "directos", "live", "ahora", "streaming"}
    past = {"video", "videos", "replay", "repeticion", "repeticiones", "vod"}
    now, replay = bool(live.intersection(tokens)), bool(past.intersection(tokens))
    if not now and not replay:
        return " ".join(tokens), None
    ignored = live | past | {"en", "el", "de", "la", "los", "ver", "pon", "busca"}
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
            if isinstance(result, dict) and (result.get("name") or result.get("channels") or result.get("video_query")):
                if len(self.kept) >= 32:
                    self.kept.pop(next(iter(self.kept)))
                self.kept[key] = (time.monotonic() + 600, result)
            return result
