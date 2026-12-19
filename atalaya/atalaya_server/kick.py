"""A channel on Kick: who it is, what it has live and its past broadcasts, from Kick's public API (no key).

Some shows stream there: «La Casa de los Gemelos» goes out on YouTube (@ZonaGemelosYT) and on Kick
(kick.com/zonagemelosoficial), and Kick leaves each night's broadcast behind to watch later. creators.py
follows a Kick channel like a Twitch one: live now, its past broadcasts («los días anteriores») and «Avísame».

Kick's API answers with JSON to an ordinary browser's request: /api/v2/channels/<slug> says who the channel
is and its live stream when it has one (its title, viewers, when it began, a picture of it), and
/api/v2/channels/<slug>/videos lists its past broadcasts, the newest first, each with the broadcast it
records (so the one still on is told once, as live). That list also names broadcasts Kick no longer keeps (on
2026-12-16 only the three newest of nineteen played; the others' pages answer 404), so each one's page is
asked for its head first, and only those that answer are offered: a broadcast that plays is not asked again for
half a day, one that is gone for a day. Kick writes its times in UTC without a zone. Nothing
is followed as typed: the slug is checked with Kick first, and only Kick's own addresses are fetched.

A broadcast plays at kick.com/<slug> (live) or kick.com/<slug>/videos/<uuid> (a past one): the PC opens it
in Chrome and puts its video at full screen; a phone plays the live one in Kick's own player
(player.kick.com/<slug>, embed.js) and opens a past one on Kick.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import UTC, datetime
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .esports import thumb_path

API = "https://kick.com/api/v2/channels/{slug}"
SLUG = re.compile(r"[a-z0-9][a-z0-9_-]{1,24}", re.ASCII)
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}", re.ASCII)
IMAGE_HOSTS = frozenset({"files.kick.com", "images.kick.com", "web.kick.com"})
# A word of kick.com's own pages, not a channel.
RESERVED = frozenset(
    {"api", "browse", "categories", "category", "following", "search", "settings", "dashboard", "video", "videos"}
)


SHORTEST_MS = 60_000  # a past broadcast shorter than this is left out
KEPT_SECONDS = 12 * 3600.0  # a past broadcast that plays is not asked again for this long
GONE_SECONDS = 24 * 3600.0  # nor one that is gone
_kept: dict[str, tuple[float, bool]] = {}  # uuid -> (until, whether its page answers)


class KickError(RuntimeError):
    """Kick did not answer as it should."""


def channel_url(slug: str) -> str:
    return f"https://kick.com/{slug}"


def video_url(slug: str, uuid: str) -> str:
    return f"https://kick.com/{slug}/videos/{uuid}"


def slug_of(url: str) -> str | None:
    """The channel a kick.com address names (kick.com/<slug>, or one of its videos), else None."""
    parts = urlsplit(url)
    host = (parts.hostname or "").lower().removeprefix("www.")
    if host not in ("kick.com", "player.kick.com"):
        return None
    path = [piece for piece in parts.path.split("/") if piece]
    if not path:
        return None
    slug = path[0].lower()
    return slug if SLUG.fullmatch(slug) and slug not in RESERVED else None


def video_of(url: str | None) -> str | None:
    """The past broadcast a kick.com address names (kick.com/<slug>/videos/<uuid>): its uuid, else None."""
    parts = urlsplit(url or "")
    if (parts.hostname or "").lower().removeprefix("www.") != "kick.com":
        return None
    path = [piece for piece in parts.path.split("/") if piece]
    if len(path) == 3 and path[1] == "videos" and UUID.fullmatch(path[2].lower()):
        return path[2].lower()
    return None


def _instant(value: Any) -> int | None:
    """«2026-12-12 21:32:33» (UTC, as Kick writes it) or an ISO instant, as epoch seconds."""
    text = str(value or "").strip().replace("Z", "+00:00")
    if not text:
        return None
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    return int((moment if moment.tzinfo else moment.replace(tzinfo=UTC)).timestamp())


def _image(value: Any) -> str | None:
    """An image on Kick's own hosts only (anything else is dropped)."""
    if isinstance(value, dict):
        value = value.get("url") or value.get("src")
    if not isinstance(value, str):
        return None
    parts = urlsplit(value)
    return value if parts.scheme == "https" and parts.hostname in IMAGE_HOSTS else None


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value or "").split())[:limit].strip()


def record_of(data: Any, slug: str) -> dict[str, Any] | None:
    """The channel as creators.py keeps it, from /api/v2/channels/<slug>; None when it is not that channel."""
    if not isinstance(data, dict) or str(data.get("slug") or "").lower() != slug or data.get("is_banned"):
        return None
    user = data.get("user") if isinstance(data.get("user"), dict) else {}
    return {
        "platform": "kick",
        "handle": slug,
        "channel_id": str(data["id"]) if str(data.get("id") or "").isdigit() else None,
        "name": _text(user.get("username"), 80) or slug,
        "avatar": _image(user.get("profile_pic")),
        "about": _text(user.get("bio"), 280) or None,
    }


def live_of(data: Any, slug: str) -> dict[str, Any] | None:
    """What the channel has live, as a live item, or None when it is not live."""
    stream = data.get("livestream") if isinstance(data, dict) else None
    if not isinstance(stream, dict) or stream.get("is_live") is not True:
        return None
    user = data.get("user") if isinstance(data.get("user"), dict) else {}
    categories = stream.get("categories") if isinstance(stream.get("categories"), list) else []
    category = next((c.get("name") for c in categories if isinstance(c, dict) and c.get("name")), None)
    return {
        "id": f"kk:{slug}",
        "platform": "kick",
        "channel": slug,
        "name": _text(user.get("username"), 80) or slug,
        "title": _text(stream.get("session_title"), 200),
        "started": _instant(stream.get("start_time") or stream.get("created_at")),
        "category": _text(category, 60) or None,
        "viewers": stream.get("viewer_count") if isinstance(stream.get("viewer_count"), int) else None,
        "lang": stream.get("language") if isinstance(stream.get("language"), str) else None,
        "stream_id": str(stream.get("id") or "") or None,
        "thumb": thumb_path(_image(stream.get("thumbnail")) or ""),
        "url": channel_url(slug),
        "live": True,
    }


def videos_of(data: Any, slug: str, name: str) -> list[dict[str, Any]]:
    """Its past broadcasts from /api/v2/channels/<slug>/videos, the newest first (none still recording)."""
    found = []
    for row in data if isinstance(data, list) else []:
        if not isinstance(row, dict) or row.get("is_live"):
            continue
        video = row.get("video") if isinstance(row.get("video"), dict) else {}
        uuid = str(video.get("uuid") or "").lower()
        start = _instant(row.get("start_time") or row.get("created_at"))
        if not UUID.fullmatch(uuid) or start is None or video.get("is_private") or video.get("deleted_at"):
            continue
        duration = row.get("duration")  # milliseconds
        if isinstance(duration, int) and 0 <= duration < SHORTEST_MS:
            continue  # a broadcast that never really began
        found.append(
            {
                "id": f"kv:{uuid}",
                "platform": "kick",
                "channel": slug,
                "name": name,
                "title": _text(row.get("session_title"), 200),
                "start": start,
                "seconds": round(duration / 1000) if isinstance(duration, int) and duration > 0 else None,
                "views": row.get("views") if isinstance(row.get("views"), int) else None,
                "stream_id": str(row.get("id") or "") or None,  # the broadcast it records
                "thumb": thumb_path(_image(row.get("thumbnail")) or ""),
                "url": video_url(slug, uuid),
            }
        )
    return sorted(found, key=lambda one: -one["start"])


async def _get(session: aiohttp.ClientSession, url: str) -> Any:
    async with session.get(url, headers={"Accept": "application/json"}) as answer:
        if answer.status == 404:
            return None
        if answer.status != 200:
            raise KickError(f"Kick answered {answer.status}")
        try:
            return await answer.json(content_type=None)
        except ValueError as error:
            raise KickError("Kick did not answer with JSON") from error


async def channel(session: aiohttp.ClientSession, slug: str) -> tuple[dict[str, Any], dict[str, Any] | None] | None:
    """The channel `slug` names and what it has live (or None); None when Kick has no such channel."""
    if not SLUG.fullmatch(slug) or slug in RESERVED:
        return None
    data = await _get(session, API.format(slug=slug))
    record = record_of(data, slug)
    return (record, live_of(data, slug)) if record else None


async def _plays(session: aiohttp.ClientSession, url: str, uuid: str, slots: asyncio.Semaphore) -> bool:
    """Whether Kick still keeps a past broadcast: its page answers (kept), 404 when it is gone."""
    kept = _kept.get(uuid)
    now = time.monotonic()
    if kept and kept[0] > now:
        return kept[1]
    async with slots, session.head(url, allow_redirects=False) as answer:
        if answer.status not in (200, 404):
            return kept[1] if kept else True  # Kick unsure: offered, as the list says
        plays = answer.status == 200
    _kept[uuid] = (now + (KEPT_SECONDS if plays else GONE_SECONDS), plays)
    while len(_kept) > 2000:
        _kept.pop(next(iter(_kept)))
    return plays


async def videos(session: aiohttp.ClientSession, slug: str, name: str) -> list[dict[str, Any]]:
    """Its past broadcasts that still play, the newest first (Kick gives them all at once)."""
    if not SLUG.fullmatch(slug):
        return []
    found = videos_of(await _get(session, API.format(slug=slug) + "/videos"), slug, name)
    slots = asyncio.Semaphore(4)
    plays = await asyncio.gather(
        *(_plays(session, one["url"], one["id"].removeprefix("kv:"), slots) for one in found), return_exceptions=True
    )
    return [one for one, ok in zip(found, plays, strict=True) if ok is True or isinstance(ok, BaseException)]


async def search(session: aiohttp.ClientSession, query: str) -> list[str]:
    """Candidate channel slugs only. The channel endpoint decides whether they are live."""
    async with session.get("https://kick.com/api/search", params={"searched_word": query}) as response:
        if response.status != 200:
            raise KickError(f"Kick answered {response.status}")
        data = await response.json(content_type=None)
    return [
        slug
        for row in data["channels"]
        if isinstance(row, dict)
        and not row.get("is_banned")
        and SLUG.fullmatch(slug := str(row.get("slug") or "").lower())
        and slug not in RESERVED
    ][:2]
