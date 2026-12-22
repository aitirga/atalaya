"""Playable links for scheduled matches, including YouTube waiting rooms."""

from __future__ import annotations

import asyncio
import re
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from . import creators, esports_catalog
from .esports import YOUTUBE_COOKIES, DemoEsports, Esports, Game, channel_of, stream_link

ANNOUNCED_EACH, MAX_ANNOUNCED, ANNOUNCED_DAYS = 4, 12, 10  # streams scheduled: per channel, in all, days ahead


def broadcast_url(raw: Any) -> str | None:
    """Only channel and video identities. Never send a search, redirect or arbitrary query to the player."""
    url = stream_link(raw)
    if not url:
        return None
    parts = urlsplit(url)
    try:
        kind, value = creators.sources(url)[0]
    except creators.CreatorsError:
        return None
    if kind == "video":
        return f"https://www.youtube.com/watch?v={value}"
    if kind == "twitch":
        if parts.path.strip("/").lower() != value or value in {
            "subscriptions",
            "wallet",
            "inventory",
            "drops",
            "friends",
            "messages",
        }:
            return None
        return f"https://{parts.hostname}/{value}"
    handle = f"channel/{value}" if kind == "youtube_id" else value
    return f"https://www.youtube.com/{handle}"


def choices(row: dict[str, Any]) -> list[dict[str, Any]]:
    """Keep the supplied preference order, with one entry per channel or video."""
    if not isinstance(row, dict):
        return []
    found = {}
    streams = row.get("streams")
    for option in [*(streams if isinstance(streams, list) else []), {"url": row.get("channel")}]:
        if not isinstance(option, dict) or not (url := broadcast_url(option.get("url"))):
            continue
        language = str(option.get("language") or "").lower()
        found.setdefault(
            channel_of(url),
            {
                "url": url,
                "language": language if re.fullmatch("[a-z]{2}", language) else "",
                "official": option.get("official") is True,
            },
        )
    return list(found.values())[:13]  # up to ten from PandaScore and three from the web


async def announced(esports: Esports, game: Game, now: float) -> list[dict[str, Any]]:
    """The streams the game's own YouTube channels have scheduled, the soonest first: [{url, channel, title,
    start}]. Their waiting rooms are up days before the match, so they are given to the model as facts. A
    channel or a page that fails loses only its own."""
    if isinstance(esports, DemoEsports):
        return []
    slots = asyncio.Semaphore(4)

    async def hour(video: str) -> int | None:
        async with (
            slots,
            asyncio.timeout(6),
            esports.session().get(
                "https://www.youtube.com/watch", params={"v": video, "hl": "en"}, cookies=YOUTUBE_COOKIES
            ) as page,
        ):
            return creators.upcoming_start(await page.text(), video) if page.status == 200 else None

    async def of(handle: str) -> list[dict[str, Any]]:
        async with slots, asyncio.timeout(8):
            _, meta = await esports.youtube_streams(handle)
        rows = [row for row in meta.get("upcoming") or [] if game.about_it(row.get("title"))][:ANNOUNCED_EACH]
        ids = [str(row["id"]).removeprefix("yt:") for row in rows]
        starts = await asyncio.gather(*(hour(video) for video in ids), return_exceptions=True)
        return [
            {
                "url": f"https://www.youtube.com/watch?v={video}",
                "channel": meta.get("name") or handle,
                "title": str(row.get("title") or "")[:140],
                "start": start,
            }
            for row, video, start in zip(rows, ids, starts, strict=True)
            if isinstance(start, int) and now - 3600 <= start <= now + ANNOUNCED_DAYS * 86400
        ]

    found = await asyncio.gather(*(of(handle) for handle in game.youtube), return_exceptions=True)
    rows = [row for rows in found if isinstance(rows, list) for row in rows]
    return sorted(rows, key=lambda row: row["start"])[:MAX_ANNOUNCED]


async def _check(esports: Esports, identity: str) -> bool | int:
    """Confirm a new channel, or get the actual scheduled start of a video. Never accept a replay."""
    from .esports_tournaments import parse_youtube_video  # noqa: PLC0415

    if isinstance(esports, DemoEsports):
        return False
    if identity.startswith("video:"):
        video = identity.removeprefix("video:")
        async with esports.session().get(
            "https://www.youtube.com/watch",
            params={"v": video, "hl": "en"},
            cookies=YOUTUBE_COOKIES,
            allow_redirects=False,
        ) as response:
            if response.status != 200:
                return False
            page = await response.text()
        if start := creators.upcoming_start(page, video):
            return start
        return bool((parse_youtube_video(page, video) or {}).get("live"))
    if identity.startswith("channel/"):
        _, meta = await esports.youtube_streams(identity)
        return meta.get("channel_id") == identity.split("/")[1]
    return bool(await esports_catalog.verify(esports, identity))


async def verify(
    esports: Esports, game: Game, matches: list[dict[str, Any]], now: float, feed: list[dict[str, Any]]
) -> None:
    """Check each unfamiliar broadcast once per request. A failed check loses only that option."""
    known = {name.casefold() for name in (*game.channels, *game.youtube)}
    known.update(f"channel/{uid}" for _, uid in game.archives)
    known.update(channel_of(option["url"]) for row in feed for option in choices(row))
    slots = asyncio.Semaphore(4)

    async def check(identity: str) -> bool | int:
        try:
            async with slots, asyncio.timeout(6):
                return await _check(esports, identity)
        except (aiohttp.ClientError, OSError, ValueError, AttributeError, TypeError):
            return False

    wanted = dict.fromkeys(
        channel_of(option["url"])
        for match in matches
        for option in match["streams"]
        if channel_of(option["url"]) not in known
    )
    checked = dict(zip(wanted, await asyncio.gather(*(check(key) for key in wanted)), strict=True))
    for match in matches:
        kept = []
        for option in match["streams"]:
            key = channel_of(option["url"])
            valid = key in known or checked.get(key, False)
            if valid and key.startswith("video:") and key in checked:
                # A session may start hours before a series. A live video cannot be tomorrow's waiting room.
                valid = (
                    match["start"] <= now + 900
                    if valid is True
                    else match["start"] - 8 * 3600 <= valid <= match["start"] + 3600
                )
            if valid:
                kept.append(option)
        match["streams"] = kept
        match["channel"] = kept[0]["url"] if kept else None
