"""What the household watches on the Apple TV, remembered: the series, the episode, the app, the cover.

Every few seconds the Apple TV of each TV is looked at. When it plays something
with a title for a while (WATCH_SECONDS), that is one show, kept by app and
series (or by title, for a film): the latest season and episode, where it was
left, when. Home Assistant only serves the cover of what plays now, so a copy is
kept next to the list. The list lives in watched.json, the newest first, and is
what the TV block's «Seguir viendo» row and the assistant read.

Opening a show again (tv.open_link) uses the best link its app allows: an
Apple TV app episode by its canonical id (umc.cmc...); any other app just opens.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from collections.abc import Callable
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from .appliances import Appliance
from .hub import Hub, HubError, log

POLL_SECONDS = 5.0
WATCH_SECONDS = 30.0  # playing this long counts as watching, not zapping
SAVE_SECONDS = 60.0  # how often the position of what plays is written down
MAX_SHOWS = 40
MAX_ART_BYTES = 2 * 1024 * 1024
ART_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_APPLE_TV_APP = "com.apple.TVWatchList"


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", plain.lower()).strip("-")[:60] or "show"


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class Show:
    id: str
    app: str | None
    name: str  # the series; or, when the app does not say it, the last title seen in that app
    episode_title: str | None = None
    season: int | None = None
    episode: int | None = None
    content_id: str | None = None
    position: float | None = None
    duration: float | None = None
    first_seen: float = 0.0
    last_seen: float = 0.0
    app_id: str | None = None
    art: str | None = None  # the cover's file name next to watched.json
    art_version: str | None = None
    tv: str | None = None  # the TV it was watched on
    episodes: int = 1  # how many different episodes were seen
    series: bool = True  # False: the app only names what plays (Crunchyroll), so one card per app

    def link(self) -> str | None:
        """A link the Apple TV opens straight on this episode, when the app allows one."""
        if self.app_id == _APPLE_TV_APP and self.content_id and self.content_id.startswith("umc.cmc."):
            return f"https://tv.apple.com/es/episode/{_slug(self.episode_title or self.name)}/{self.content_id}"
        return None

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "app": self.app,
            "name": self.name,
            "series": self.series,
            "episode_title": self.episode_title,
            "season": self.season,
            "episode": self.episode,
            "position": self.position,
            "duration": self.duration,
            "last_seen": self.last_seen,
            "tv": self.tv,
            "art": f"api/tv/watched/{self.id}/art?v={self.art_version}" if self.art else None,
            "resumes": "episode" if self.link() else "app",
        }


def show_key(app: str | None, name: str | None) -> str:
    """One per series and app; one per app for apps that do not name the series («crunchyroll--»)."""
    return f"{_slug(app or 'tv')}--{_slug(name) if name else ''}"


def playing_now(state: dict[str, Any] | None) -> dict[str, Any] | None:
    """What an Apple TV plays, when it plays something with a name; None otherwise."""
    if not state or state.get("s") != "playing":
        return None
    attributes = state.get("a") or {}
    series = attributes.get("media_series_title")
    title = attributes.get("media_title")
    name = str(series or title or "").strip()
    if not name or str(attributes.get("media_content_type") or "") == "music":
        return None
    season, episode = _number(attributes.get("media_season")), _number(attributes.get("media_episode"))
    return {
        "key": show_key(attributes.get("app_name"), series and name),
        "series": bool(series),
        "app": attributes.get("app_name"),
        "app_id": attributes.get("app_id"),
        "name": name,
        "episode_title": str(title).strip() if series and title else None,
        "season": int(season) if season is not None else None,
        "episode": int(episode) if episode is not None else None,
        "content_id": attributes.get("media_content_id"),
        "position": _number(attributes.get("media_position")),
        "duration": _number(attributes.get("media_duration")),
        "picture": attributes.get("picture"),
    }


class Watching:
    """Keeps watched.json up to date from what the TVs' Apple TVs play."""

    def __init__(self, hub: Hub, appliances: Callable[[], list[Appliance]], folder: Path | None) -> None:
        self.hub = hub
        self.appliances = appliances
        self.folder = folder
        self.shows: dict[str, Show] = {}
        self.on_change: Callable[[], None] | None = None
        self._since: dict[str, tuple[str, float]] = {}  # streamer -> (show key, playing since)
        self._saved_at = 0.0
        self._task: asyncio.Task[None] | None = None
        self._load()

    # -- the list ------------------------------------------------------------

    def recent(self, limit: int = 12) -> list[Show]:
        return sorted(self.shows.values(), key=lambda show: show.last_seen, reverse=True)[:limit]

    def describe(self, limit: int = 12) -> list[dict[str, Any]]:
        return [show.describe() for show in self.recent(limit)]

    def find(self, wanted: str) -> Show | None:
        if wanted in self.shows:
            return self.shows[wanted]
        folded = wanted.casefold().strip()
        return next(
            (
                s
                for s in self.recent(MAX_SHOWS)
                if folded and (folded in s.name.casefold() or folded == (s.app or "").casefold())
            ),
            None,
        )

    def forget(self, show_id: str) -> bool:
        show = self.shows.pop(show_id, None)
        if show is None:
            return False
        if show.art and self.folder:
            (self.folder / show.art).unlink(missing_ok=True)
        self._save()
        self._changed()
        return True

    def art_file(self, show_id: str) -> tuple[Path, str] | None:
        show = self.shows.get(show_id)
        if not show or not show.art or not self.folder:
            return None
        path = self.folder / show.art
        kind = next((k for k, suffix in ART_TYPES.items() if path.suffix == f".{suffix}"), "image/jpeg")
        return (path, kind) if path.exists() else None

    # -- watching ---------------------------------------------------------------

    def start(self) -> None:
        if self._task is None:
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            self._task = None

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception as error:  # a bad state must not stop the watching
                log.warning("watching: %s", error)
            await asyncio.sleep(POLL_SECONDS)

    async def tick(self, now: float | None = None) -> None:
        now = time.time() if now is None else now
        changed = False
        for tv in self.appliances():
            streamer = tv.roles.get("streamer")
            if not streamer:
                continue
            playing = playing_now(self.hub.states.get(streamer))
            if playing is None:
                self._since.pop(streamer, None)
                continue
            key = playing["key"]
            started = self._since.get(streamer)
            if started is None or started[0] != key:
                self._since[streamer] = (key, now)
                continue
            if now - started[1] < WATCH_SECONDS:
                continue
            changed |= await self._record(key, playing, tv, streamer, now)
        if changed:
            self._changed()
        if changed or (self._since and now - self._saved_at >= SAVE_SECONDS):
            self._save()
            self._saved_at = now

    async def _record(self, key: str, playing: dict[str, Any], tv: Appliance, streamer: str, now: float) -> bool:
        show = self.shows.get(key)
        seen = (playing["name"], playing["season"], playing["episode"], playing["episode_title"])
        new_episode = show is None or seen != (show.name, show.season, show.episode, show.episode_title)
        if show is None:
            show = Show(id=key, app=playing["app"], name=playing["name"], first_seen=now, series=playing["series"])
            self.shows[key] = show
            log.info("watching: %s on %s", playing["name"], playing["app"] or "the Apple TV")
        elif new_episode:
            show.episodes += 1
        show.name = playing["name"]
        show.app_id = playing["app_id"] or show.app_id
        show.episode_title = playing["episode_title"]
        show.season, show.episode = playing["season"], playing["episode"]
        show.content_id = playing["content_id"] or show.content_id
        show.position, show.duration = playing["position"], playing["duration"]
        show.tv = tv.id
        moved = now - show.last_seen > SAVE_SECONDS
        show.last_seen = now
        if playing["picture"] and playing["picture"] != show.art_version:
            await self._keep_art(show, streamer, playing["picture"])
            new_episode = True
        self._trim()
        return new_episode or moved

    async def _keep_art(self, show: Show, streamer: str, version: str) -> None:
        if self.folder is None:
            return
        try:
            body, kind = await self.hub.media_image(streamer)
        except HubError:
            return
        if kind not in ART_TYPES or len(body) > MAX_ART_BYTES:
            return
        name = f"{show.id}.{ART_TYPES[kind]}"
        try:
            (self.folder / name).write_bytes(body)
        except OSError as error:
            log.warning("watching: could not keep the cover of %s: %s", show.name, error)
            return
        if show.art and show.art != name:
            (self.folder / show.art).unlink(missing_ok=True)
        show.art, show.art_version = name, version

    def _trim(self) -> None:
        for show in sorted(self.shows.values(), key=lambda s: s.last_seen)[: max(0, len(self.shows) - MAX_SHOWS)]:
            self.shows.pop(show.id, None)
            if show.art and self.folder:
                (self.folder / show.art).unlink(missing_ok=True)

    def _changed(self) -> None:
        if self.on_change is not None:
            self.on_change()

    # -- the file -----------------------------------------------------------------

    def _load(self) -> None:
        path = self.folder / "watched.json" if self.folder else None
        if path is None or not path.exists():
            return
        try:
            data = json.loads(path.read_text())
            known = {f.name for f in fields(Show)}
            self.shows = {item["id"]: Show(**{k: v for k, v in item.items() if k in known}) for item in data["shows"]}
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.warning("could not read what was watched in %s: %s", path, error)

    def _save(self) -> None:
        if self.folder is None:
            return
        path = self.folder / "watched.json"
        temporary = path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({"shows": [asdict(show) for show in self.recent(MAX_SHOWS)]}))
            temporary.replace(path)
        except OSError as error:
            log.warning("could not keep what was watched in %s: %s", path, error)


def demo_watching(hub: Hub, appliances: Callable[[], list[Appliance]]) -> Watching:
    """The demo house's list: a few series in different apps, with no file behind them."""
    watching = Watching(hub, appliances, None)
    now = time.time()
    for hours, app, name, season, episode, title, position, duration in (
        (2, "TV", "Separación", 2, 5, "Hacia la luz", 1415, 3120),
        (26, "Crunchyroll", "Frieren", 1, 18, "Un primer examen de mago de primera clase", 610, 1440),
        (50, "Netflix", "Arcane", 2, 3, None, None, None),
        (75, "Disney+", "Andor", 2, 7, "Ya no está", 2600, 2900),
        (120, "Prime Video", "Fallout", 1, 4, "La Gran Cancillería", 900, 3600),
    ):
        key = show_key(app, name)
        watching.shows[key] = Show(
            id=key,
            app=app,
            name=name,
            season=season,
            episode=episode,
            episode_title=title,
            position=position,
            duration=duration,
            first_seen=now - hours * 3600 - 86400,
            last_seen=now - hours * 3600,
            tv="tv_salon",
        )
    return watching
