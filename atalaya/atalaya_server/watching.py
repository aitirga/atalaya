"""What the household watches on the Apple TV, remembered: the series, the episode, the app, the cover.

Every few seconds the Apple TV of each TV is looked at. When it plays something
with a title for a while (WATCH_SECONDS), that is one show, kept by app and
series (or by title, for a film): the latest season and episode, where it was
left, when. Home Assistant only serves the cover of what plays now, so a copy is
kept next to the list. The list lives in watched.json, the newest first, and is
what the TV block's «Seguir viendo» row and the assistant read.

Some apps (Crunchyroll) only say the episode's title. The guide (guide.py) then
looks for the series that has an episode with that title; once found, the show is
kept by its series like any other, with its season, episode and poster. Until
then, and when nothing is found, such an app has one card: the last thing seen.

Where an episode was left is the last position the Apple TV reported plus the
time played since: it only reports on play, pause and seek.

Opening a show again (tv.open_link) starts its episode by itself where its app
allows it (direct.py): Disney+ and the Apple TV app by the episode's id, and
Crunchyroll by the id of the series' page, which is looked up once per series
(refer) and kept. Any other app just opens (Netflix cannot be told: direct.py).

Disney+ names the series as the title and puts the episode in the artist
("S1:E8 Part Eight: ..."): that is read as a series too.

A series the catalog knows also says where the household is in it (guide.news):
how many episodes are out after theirs, whether one came out since they last
watched, and which comes next. It is looked at again every few hours.

Next to the list goes «Mi lista»: the series somebody saved to watch one day
(want, unwant). One leaves it by itself the day it starts being watched.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, fields
from datetime import datetime
from pathlib import Path
from typing import Any

from . import direct
from .appliances import Appliance
from .catalog import demo_episodes, fold, where
from .hub import Hub, HubError, log

POLL_SECONDS = 5.0
WATCH_SECONDS = 30.0  # playing this long counts as watching, not zapping
SAVE_SECONDS = 60.0  # how often the position of what plays is written down
MAX_SHOWS = 40
MAX_IDENTIFIED = 300
IDENTIFY_PER_DAY = 40  # how many episode titles a day may be looked up (each may ask the model once)
IDENTIFY_AGAIN_SECONDS = 86400.0  # a title nobody could place is tried again the next day
NEWS_SECONDS = 6 * 3600.0  # how often a series is asked for what is new
NEWS_CHECK_SECONDS = 60.0
NEWS_PER_CHECK = 3  # a few at a time: the catalog is somebody else's server
FINISHED = 0.92  # this far into an episode, the credits: it counts as seen
MAX_WANTED = 60
MAX_ART_BYTES = 2 * 1024 * 1024
ART_TYPES = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
REFER_SECONDS = 30.0  # how long a tap waits for the id of a series' page
REFER_AGAIN_SECONDS = 600.0  # a lookup that failed (not one that found nothing) is tried again this soon
_SEASON_EPISODE = re.compile(r"S(\d+)\s*:\s*E(\d+)\s+(.+)", re.IGNORECASE)  # Disney+: "S1:E8 Part Eight: ..."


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
    catalog: int | None = None  # the series in the catalog (catalog.py), once known: its poster and facts
    news: dict[str, Any] | None = None  # where they are in it (catalog.where): {seen, total, left, fresh, next}
    news_at: float = 0.0

    def link(self) -> str | None:
        """A link the Apple TV opens straight on this episode, when the app takes one by what it reports."""
        found = direct.way(self)
        return found.link if found else None

    def finished(self) -> bool:
        """The episode was watched to its credits: what follows is the next one."""
        return bool(self.position and self.duration and self.position / self.duration >= FINISHED)

    def describe(self) -> dict[str, Any]:
        news = self.news or {}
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
            "catalog": self.catalog,
            "poster": f"api/tv/poster/{self.catalog}" if self.catalog else None,
            "resumes": "episode" if self.link() else "app",
            "finished": self.finished(),
            "left": news.get("left"),  # episodes out after this one
            "fresh": news.get("fresh") or 0,  # of those, the ones that came out since it was last watched
            "next": news.get("next"),  # {season, number, name, aired, out}
        }


def show_key(app: str | None, name: str | None) -> str:
    """One per series and app; one per app for apps that do not name the series («crunchyroll--»)."""
    return f"{_slug(app or 'tv')}--{_slug(name) if name else ''}"


def _position(attributes: dict[str, Any], now: float) -> float | None:
    """Where it is now: what the Apple TV last reported, plus the time played since."""
    position, duration = _number(attributes.get("media_position")), _number(attributes.get("media_duration"))
    if position is None:
        return None
    try:
        reported = datetime.fromisoformat(str(attributes.get("media_position_updated_at"))).timestamp()
        position += max(0.0, now - reported)
    except (TypeError, ValueError):
        pass
    return round(min(position, duration) if duration else position, 1)


def playing_now(state: dict[str, Any] | None, now: float | None = None) -> dict[str, Any] | None:
    """What an Apple TV plays, when it plays something with a name; None otherwise."""
    if not state or state.get("s") != "playing":
        return None
    attributes = state.get("a") or {}
    series = attributes.get("media_series_title")
    title = attributes.get("media_title")
    season, episode = _number(attributes.get("media_season")), _number(attributes.get("media_episode"))
    told = None if series else _SEASON_EPISODE.fullmatch(str(attributes.get("media_artist") or "").strip())
    if told and title:  # Disney+: the title is the series, the artist its episode
        series, title = title, told[3]
        season, episode = float(told[1]), float(told[2])
    name = str(series or title or "").strip()
    if not name or str(attributes.get("media_content_type") or "") == "music":
        return None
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
        "position": _position(attributes, time.time() if now is None else now),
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
        # Which series an episode's title belongs to (guide.identify): (app, title, catalog ids seen in that app).
        self.identify: Callable[[str | None, str, list[int]], Awaitable[dict[str, Any] | None]] | None = None
        # Which series of the catalog a name on screen is (guide.locate), for its poster in the library.
        self.locate: Callable[[str], Awaitable[int | None]] | None = None
        self._located: dict[str, float] = {}  # show id -> when its series was last looked for
        # Where they are in a series (guide.news): (catalog id, season, episode, last watched).
        self.news: Callable[[int, int | None, int | None, float], Awaitable[dict[str, Any] | None]] | None = None
        self._news_checked = 0.0
        # The id of a title's page in its app (guide.page_of), to start it by itself: (kind, name) -> id.
        self.refer: Callable[[str, str], Awaitable[str | None]] | None = None
        self.refs: dict[str, dict[str, Any]] = {}  # "kind|folded name" -> {ref, at}; ref None: not found
        self._referring: dict[str, asyncio.Task[str | None]] = {}
        self.wanted: dict[
            str, dict[str, Any]
        ] = {}  # «Mi lista»: key -> {key, title, name, catalog, year, kind, app, added}
        self._identified: dict[str, dict[str, Any]] = {}  # "app|title" -> {series, catalog, season, episode, at}
        self._identifying: set[str] = set()
        self._tasks: set[asyncio.Task[None]] = set()
        self._asked: tuple[str, int] = ("", 0)  # the day and how many titles were looked up on it
        self._since: dict[str, tuple[str, float]] = {}  # streamer -> (show key, playing since)
        self._saved_at = 0.0
        self._task: asyncio.Task[None] | None = None
        self._load()

    # -- the list ------------------------------------------------------------

    def recent(self, limit: int = 12) -> list[Show]:
        return sorted(self.shows.values(), key=lambda show: show.last_seen, reverse=True)[:limit]

    def describe(self, limit: int = 12) -> list[dict[str, Any]]:
        return [{**show.describe(), "resumes": self.resumes(show)} for show in self.recent(limit)]

    # -- starting one by itself (direct.py) -------------------------------------

    def _ref(self, kind: str | None, name: str) -> str | None:
        return (self.refs.get(f"{kind}|{fold(name)}") or {}).get("ref")

    def way(self, show: Show) -> direct.Way | None:
        """How this show starts by itself with what is known now; None when its app can only be opened."""
        return direct.way(show, self._ref(direct.kind_of(show.app, show.app_id, show.series), show.name))

    def resumes(self, show: Show) -> str:
        """What a tap does: "episode" starts its episode by itself, "app" only opens its app."""
        if self.way(show):
            return "episode"
        kind = direct.kind_of(show.app, show.app_id, show.series)
        waiting = kind is not None and self.refer is not None and self._may_refer(kind, show.name, time.time())
        return "episode" if waiting else "app"

    def _may_refer(self, kind: str, name: str, now: float) -> bool:
        known = self.refs.get(f"{kind}|{fold(name)}")
        return known is None or (not known.get("ref") and now - known.get("at", 0) >= IDENTIFY_AGAIN_SECONDS)

    async def way_for(self, show: Show, now: float | None = None) -> direct.Way | None:
        """way(), looking up first what the show's app needs and is not known yet."""
        if kind := direct.kind_of(show.app, show.app_id, show.series):
            return direct.page_way(kind, await self.ref_for(kind, show.name, now))
        return self.way(show)

    async def way_named(
        self, app: str | None, name: str, series: bool = True, now: float | None = None
    ) -> direct.Way | None:
        """How a title nobody has watched yet starts in `app`, when that app can be told."""
        kind = direct.kind_of(app, None, series)
        return direct.page_way(kind, await self.ref_for(kind, name, now)) if kind and name else None

    async def ref_for(self, kind: str, name: str, now: float | None = None) -> str | None:
        """The id of the page of a title, asked for once (and again the next day when nobody found it)."""
        now = time.time() if now is None else now
        key = f"{kind}|{fold(name)}"
        if not fold(name) or self.refer is None or not self._may_refer(kind, name, now):
            return self._ref(kind, name)
        task = self._referring.get(key)
        if task is None:
            task = self._referring[key] = asyncio.create_task(self._look_up(key, kind, name, now))
            task.add_done_callback(lambda _done: self._referring.pop(key, None))
        try:
            return await asyncio.wait_for(asyncio.shield(task), REFER_SECONDS)
        except TimeoutError:
            return None  # it goes on in the background: the next tap has it

    async def _look_up(self, key: str, kind: str, name: str, now: float) -> str | None:
        try:
            found = await self.refer(kind, name) if self.refer else None
        except Exception as error:  # a source that fails must not stop a show from opening
            log.warning("watching: could not find the %s page of %r: %s", kind, name, error)
            self.refs[key] = {"ref": None, "at": now - IDENTIFY_AGAIN_SECONDS + REFER_AGAIN_SECONDS}
            return None
        self.refs[key] = {"ref": found, "at": now}
        log.info("watching: the %s page of %r is %s", kind, name, found or "not found")
        self._save()
        if found:
            self._changed()
        return found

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

    # -- «Mi lista» ------------------------------------------------------------

    def describe_wanted(self) -> list[dict[str, Any]]:
        """The series saved to watch one day, the newest first."""
        saved = sorted(self.wanted.values(), key=lambda item: item.get("added") or 0, reverse=True)
        return [
            {**item, "poster": f"api/tv/poster/{item['catalog']}" if item.get("catalog") else None} for item in saved
        ]

    def want(self, item: dict[str, Any], now: float | None = None) -> dict[str, Any] | None:
        """Save a title to «Mi lista» (a search result or a card, as the page has it)."""
        title = str(item.get("title") or item.get("name") or "").strip()[:120]
        if not title:
            return None
        catalog = item.get("catalog") if isinstance(item.get("catalog"), int) else None
        key = f"c{catalog}" if catalog else f"n-{fold(title)}"
        self.wanted[key] = {
            "key": key,
            "title": title,
            "name": str(item.get("name") or title)[:120],
            "catalog": catalog,
            "year": item.get("year") if isinstance(item.get("year"), int) else None,
            "kind": "film" if item.get("kind") == "film" else "series",
            "app": str(item["app"])[:60] if item.get("app") else None,
            "added": time.time() if now is None else now,
        }
        for old in sorted(self.wanted.values(), key=lambda saved: saved["added"])[:-MAX_WANTED]:
            self.wanted.pop(old["key"], None)
        self._save()
        self._changed()
        return self.wanted[key]

    def unwant(self, key: str) -> bool:
        if self.wanted.pop(key, None) is None:
            return False
        self._save()
        self._changed()
        return True

    def _started(self, show: Show) -> None:
        """A series that starts being watched leaves «Mi lista»."""
        names = {fold(show.name)}
        for key, saved in list(self.wanted.items()):
            same = show.catalog is not None and saved.get("catalog") == show.catalog
            if same or (show.series and {fold(saved["title"]), fold(saved["name"])} & names):
                self.wanted.pop(key, None)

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
        for task in (self._task, *self._tasks, *self._referring.values()):
            if task is not None:
                task.cancel()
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
            playing = playing_now(self.hub.states.get(streamer), now)
            if playing is None:
                self._since.pop(streamer, None)
                continue
            said = playing["key"]  # what the app says; the series may be worked out below
            started = self._since.get(streamer)
            if started is None or started[0] != said:
                self._since[streamer] = (said, now)
                continue
            if now - started[1] < WATCH_SECONDS:
                continue
            if not playing["series"]:
                playing = self._placed(playing, now)
                if playing is None:
                    continue  # its series is being looked up: a moment, rather than a card that changes its name
            changed |= await self._record(playing["key"], playing, tv, streamer, now)
        if now - self._news_checked >= NEWS_CHECK_SECONDS:
            self._news_checked = now
            stale = [show for show in self.recent(MAX_SHOWS) if now - show.news_at >= NEWS_SECONDS]
            for show in stale[:NEWS_PER_CHECK]:
                self._refresh(show, now)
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
            show.catalog = playing.get("catalog")
            self.shows[key] = show
            self._started(show)
            if show.series:
                self._drop_card(playing["app"], playing["name"])
            log.info("watching: %s on %s", playing["name"], playing["app"] or "the Apple TV")
        elif new_episode:
            show.episodes += 1
        show.name = playing["name"]
        show.app_id = playing["app_id"] or show.app_id
        show.episode_title = playing["episode_title"]
        show.season, show.episode = playing["season"], playing["episode"]
        show.content_id = playing["content_id"] or show.content_id
        show.catalog = playing.get("catalog") or show.catalog
        if show.series and show.catalog is None:
            self._look_for(show, now)
        kind = direct.kind_of(show.app, show.app_id, show.series) if self.refer is not None else None
        if kind and self._may_refer(kind, show.name, now) and f"{kind}|{fold(show.name)}" not in self._referring:
            self._background(self.ref_for(kind, show.name, now))  # ready by the time somebody taps it
        show.position, show.duration = playing["position"], playing["duration"]
        show.tv = tv.id
        moved = now - show.last_seen > SAVE_SECONDS
        show.last_seen = now
        if new_episode:
            show.news = None  # of the episode before
            self._refresh(show, now)
        if playing["picture"] and playing["picture"] != show.art_version:
            await self._keep_art(show, streamer, playing["picture"])
            new_episode = True
        self._trim()
        return new_episode or moved

    # -- which series an episode belongs to -----------------------------------------

    def _placed(self, playing: dict[str, Any], now: float) -> dict[str, Any] | None:
        """What plays with its series, when the episode's title has been placed; else as the app says it.

        None while the title is being looked up."""
        title = playing["name"]
        mark = f"{playing['app'] or ''}|{title}"
        known = self._identified.get(mark)
        if known and known.get("series"):
            return {
                **playing,
                "key": show_key(playing["app"], known["series"]),
                "series": True,
                "name": known["series"],
                "episode_title": title,
                "season": known.get("season"),
                "episode": known.get("episode"),
                "catalog": known.get("catalog"),
            }
        if mark in self._identifying:
            return None
        tried = known is not None and now - known.get("at", 0) < IDENTIFY_AGAIN_SECONDS
        if self.identify is not None and not tried and self._may_ask(now):
            self._identifying.add(mark)
            task = asyncio.create_task(self._identify(mark, playing["app"], title, now))
            self._tasks.add(task)
            task.add_done_callback(self._tasks.discard)
            return None
        return playing

    def _may_ask(self, now: float) -> bool:
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        asked = self._asked[1] if self._asked[0] == day else 0
        if asked >= IDENTIFY_PER_DAY:
            return False
        self._asked = (day, asked + 1)
        return True

    async def _identify(self, mark: str, app: str | None, title: str, now: float) -> None:
        seen_there = [show.catalog for show in self.recent(MAX_SHOWS) if show.app == app and show.catalog]
        try:
            found = await self.identify(app, title, seen_there) if self.identify else None
        except Exception as error:  # a source that fails must not stop the watching
            log.warning("watching: could not place %r: %s", title, error)
            found = None
        finally:
            self._identifying.discard(mark)
        self._identified[mark] = {**(found or {}), "at": now}
        for old in sorted(self._identified, key=lambda m: self._identified[m]["at"])[:-MAX_IDENTIFIED]:
            self._identified.pop(old, None)
        if found:
            log.info("watching: %r is %s S%sE%s", title, found["series"], found.get("season"), found.get("episode"))
            if self._drop_card(app, title):  # the app's card showed this episode: its series takes over
                self._changed()
        self._save()

    def _drop_card(self, app: str | None, name: str) -> bool:
        """Forget the one card of an app that does not name its series, when it showed `name`."""
        card = self.shows.get(show_key(app, None))
        if card is None or card.name != name:
            return False
        self.shows.pop(card.id, None)
        if card.art and self.folder:
            (self.folder / card.art).unlink(missing_ok=True)
        return True

    def _background(self, work: Awaitable[Any]) -> None:
        task = asyncio.ensure_future(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _look_for(self, show: Show, now: float) -> None:
        """Ask once a day, in the background, which series of the catalog this show is."""
        if self.locate is None or now - self._located.get(show.id, -IDENTIFY_AGAIN_SECONDS) < IDENTIFY_AGAIN_SECONDS:
            return
        if not self._may_ask(now):
            return
        self._located[show.id] = now

        async def look() -> None:
            try:
                found = await self.locate(show.name) if self.locate else None
            except Exception as error:  # a source that fails must not stop the watching
                log.warning("watching: could not look %r up: %s", show.name, error)
                return
            if found is not None:
                self.place(show.id, found)

        task = asyncio.create_task(look())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def place(self, show_id: str, catalog_id: int) -> None:
        """Remember which series of the catalog a show is (its info card found it)."""
        show = self.shows.get(show_id)
        if show is not None and show.series and show.catalog != catalog_id:
            show.catalog = catalog_id
            self._started(show)
            self._refresh(show, time.time())
            self._save()
            self._changed()

    def _refresh(self, show: Show, now: float) -> None:
        """Ask the catalog, in the background, where they are in this series and what is new in it."""
        show.news_at = now
        if self.news is None or show.catalog is None or show.season is None or show.episode is None:
            return
        asked = (show.catalog, show.season, show.episode)

        async def look() -> None:
            try:
                found = await self.news(*asked, show.last_seen) if self.news else None
            except Exception as error:  # a source that fails must not stop the watching
                log.warning("watching: could not see what is new in %r: %s", show.name, error)
                return
            if asked == (show.catalog, show.season, show.episode) and found != show.news:
                show.news = found
                self._save()
                self._changed()

        task = asyncio.create_task(look())
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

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
            self._identified = {str(mark): dict(found) for mark, found in (data.get("identified") or {}).items()}
            self.wanted = {str(key): dict(saved) for key, saved in (data.get("wanted") or {}).items()}
            refs = {str(key): dict(found) for key, found in (data.get("refs") or {}).items()}
            # 0.9.33 kept Crunchyroll's by the name alone; 0.9.34 also kept Netflix's, which led nowhere.
            refs = {key if "|" in key else f"crunchyroll|{key}": found for key, found in refs.items()}
            self.refs = {key: found for key, found in refs.items() if key.split("|")[0] in direct.KINDS}
        except (OSError, ValueError, KeyError, TypeError) as error:
            log.warning("could not read what was watched in %s: %s", path, error)

    def _save(self) -> None:
        if self.folder is None:
            return
        path = self.folder / "watched.json"
        temporary = path.with_suffix(".tmp")
        try:
            shows = [asdict(show) for show in self.recent(MAX_SHOWS)]
            saved = {"shows": shows, "identified": self._identified, "wanted": self.wanted, "refs": self.refs}
            temporary.write_text(json.dumps(saved))
            temporary.replace(path)
        except OSError as error:
            log.warning("could not keep what was watched in %s: %s", path, error)


def demo_watching(hub: Hub, appliances: Callable[[], list[Appliance]]) -> Watching:
    """The demo house's list: a few series in different apps, with no file behind them."""
    watching = Watching(hub, appliances, None)
    now = time.time()
    for hours, app, name, season, episode, title, position, duration, catalog in (
        (2, "TV", "Separación", 2, 5, "Hacia la luz", 1415, 3120, 1),
        (26, "Crunchyroll", "Frieren", 1, 18, "Un primer examen de mago de primera clase", 610, 1440, 2),
        (50, "Netflix", "Arcane", 2, 3, None, None, None, 3),
        (75, "Disney+", "Andor", 2, 7, "Ya no está", 2600, 2900, 4),
        (120, "Prime Video", "Fallout", 1, 4, "La Gran Cancillería", 900, 3600, 5),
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
            catalog=catalog,
            news=where(demo_episodes(catalog, now), season, episode, now - hours * 3600, now),
            news_at=now,
        )
    for days, title, catalog, year, app in ((1, "Silo", 6, 2023, "TV"), (4, "Dark", 7, 2017, "Netflix")):
        key = f"c{catalog}"
        watching.wanted[key] = {
            "key": key,
            "title": title,
            "name": title,
            "catalog": catalog,
            "year": year,
            "kind": "series",
            "app": app,
            "added": now - days * 86400,
        }
    return watching
