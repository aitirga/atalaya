"""The podcasts each person follows on Podimo, their newest episodes, and playing one here or on the speakers.

Podimo keeps no list of the podcasts one follows that Atalaya could read, so Atalaya keeps its own, as it does
with channels (creators.py): a podcast is followed by people (their person entities), by the house, or both,
and each browser is sent the house's and its own person's only: somebody else's never reach it. A device
nobody is recognised on follows for the house. A podcast is found with Podimo's own search (no account
needed) or from a pasted link to its page (podimo.com/es/shows/<slug>); only what Podimo answered can be
followed, never what a page says a podcast is. Kept in data/podimo/podcasts.json.

The feed is the newest episodes of the podcasts a person sees; each podcast's own list goes back page by page
(«capítulos anteriores»). Both need the house's Podimo account (podimo.py).

Playing: «aquí» hands the page a fresh address of the episode's audio (HLS: Safari and iPhones play it
themselves), and the page tells episodes.py where it was left. «En el salón» plays it on a Music Assistant
speaker through Home Assistant (the music's speaker, the `spotify_player` option, unless another is chosen),
goes to where it was left, and while it plays there the server reads the speaker's position every 15 seconds
and keeps it the same way.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from aiohttp import web

from .access import ACCESS
from .assistant_routes import _body, _fail, _same_origin
from .hub import HubError, HubTimeout, log
from .podimo import ID, MAX_QUERY, DemoPodimo, Podimo, PodimoError, link_of, podimo_url, public
from .spotify import living_room
from .viewer import Viewer, normalize_address, sees_channel

MAX_PODCASTS = 80  # kept in the house, everybody's together
MAX_FOLLOWED = 40  # followed by one person, or by the house
FEED_PER_PODCAST = 4
MAX_FEED = 40
KNOWN_SECONDS = 3600.0  # a podcast found by a search can be followed for this long
WATCH_SECONDS = 15.0
SEEK_PATIENCE = 20.0  # how long a speaker may take to start before going to where it was left
PODCAST = re.compile(r"pdp:([\w-]{1,40})", re.ASCII)
EPISODE = re.compile(r"pd:([\w-]{1,40})", re.ASCII)


def _people(value: Any) -> list[str]:
    return [p for p in value if isinstance(p, str) and p.startswith("person.")] if isinstance(value, list) else []


@dataclass
class Podcast:
    id: str  # «pdp:<Podimo's id>»
    podimo: str
    title: str
    slug: str | None = None
    author: str | None = None
    cover: str | None = None
    count: int | None = None  # its episodes, as the search said
    people: list[str] = field(default_factory=list)
    house: bool = False
    by: str | None = None
    added: float = 0.0

    @property
    def web(self) -> str | None:
        return f"https://podimo.com/es/shows/{self.slug}" if self.slug else None

    def describe(self) -> dict[str, Any]:
        return {**asdict(self), "web": self.web}


def record(found: Any) -> dict[str, Any] | None:
    """A podcast as kept or found, checked again: what the disk says is not trusted either."""
    if not isinstance(found, dict) or not isinstance(found.get("podimo"), str) or not ID.fullmatch(found["podimo"]):
        return None
    slug = found.get("slug")
    count = found.get("count")
    return {
        "podimo": found["podimo"],
        "title": str(found.get("title") or found["podimo"])[:120],
        "slug": slug if isinstance(slug, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,99}", slug) else None,
        "author": str(found["author"])[:80] if isinstance(found.get("author"), str) else None,
        "cover": podimo_url(found.get("cover")),
        "count": count if isinstance(count, int) and not isinstance(count, bool) else None,
    }


def podcasts_seen(described: dict[str, Any], viewer: Viewer) -> dict[str, Any]:
    """What one browser is sent: the house's podcasts and its own person's (as viewer.channels_seen)."""
    podcasts = [one for one in described.get("podcasts") or [] if sees_channel(one, viewer.person)]
    return {**described, "podcasts": podcasts, "me": viewer.person}


class Podcasts:
    def __init__(
        self,
        path: Path | None,
        podimo: Podimo,
        hub: Any = None,
        *,
        player: str = "",
        report: Callable[[str | None, dict[str, Any]], Any] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.path = path
        self.podimo = podimo
        self.hub = hub
        self.configured = player  # the music's speaker (spotify_player), the default
        # Where a speaker's position is kept: episodes.Episodes.report(person, body), when there is one.
        self.report = report
        self.clock = clock
        self.podcasts: dict[str, Podcast] = {}
        self._known: dict[str, tuple[float, dict[str, Any]]] = {}  # found by a search: id -> (until, record)
        self._where: dict[str, tuple[str, int]] = {}  # an episode -> (its podcast, the page it was on)
        self.playing: dict[str, Any] | None = None  # what plays on a speaker, started here
        self._watch: asyncio.Task[None] | None = None
        self._load()

    @property
    def demo(self) -> bool:
        return self.podimo.demo

    # -- kept -------------------------------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError) as error:
            log.warning("podcasts: could not read %s: %s", self.path, error)
            return
        for row in rows if isinstance(rows, list) else []:
            found = record(row)
            if found is None:
                continue
            people = list(dict.fromkeys(_people(row.get("people"))))
            house = row.get("house") is True
            if not people and not house:
                continue
            item = Podcast(
                id=f"pdp:{found['podimo']}",
                **found,
                people=people,
                house=house,
                by=row.get("by") if row.get("by") in people else None,
                added=float(row["added"]) if isinstance(row.get("added"), (int, float)) else 0.0,
            )
            self.podcasts[item.id] = item

    def _save(self) -> None:
        if self.path is None:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            rows = [asdict(item) for item in self.podcasts.values()]
            temporary.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
            temporary.replace(self.path)
        except OSError as error:
            log.warning("podcasts: could not keep %s: %s", self.path, error)
            raise PodimoError("save_failed") from error

    # -- what the page sees -----------------------------------------------------------------------

    def describe(self) -> dict[str, Any]:
        """Everybody's podcasts: what goes to each browser is cut by podcasts_seen."""
        rows = sorted(self.podcasts.values(), key=lambda item: item.added)
        return {
            "podcasts": [item.describe() for item in rows],
            "limits": {"followed": MAX_FOLLOWED},
            "account": self.podimo.account,
            "demo": self.demo,
        }

    def seen_by(self, viewer: Viewer) -> dict[str, Any]:
        return {**podcasts_seen(self.describe(), viewer), **self.speakers(), "playing": self.playing_now()}

    def visible(self, person: str | None) -> list[Podcast]:
        """The podcasts this person sees: theirs first (the newest first), then the house's."""
        mine = [p for p in self.podcasts.values() if person and person in p.people]
        house = [p for p in self.podcasts.values() if p.house and p not in mine]
        return sorted(mine, key=lambda p: -p.added) + sorted(house, key=lambda p: -p.added)

    def _seen(self, key: Any, person: str | None) -> Podcast:
        item = self.podcasts.get(key) if isinstance(key, str) else None
        if item is None or not sees_channel(asdict(item), person):
            raise PodimoError("not_found")
        return item

    def _found(self, key: Any) -> dict[str, Any] | None:
        kept = self._known.get(key) if isinstance(key, str) else None
        return kept[1] if kept and kept[0] > time.monotonic() else None

    def _podimo_id(self, key: Any, person: str | None) -> str:
        """Podimo's id of a podcast this person sees or has just found; anything else is not found."""
        if isinstance(key, str) and key in self.podcasts:
            return self._seen(key, person).podimo
        found = self._found(key)
        if found is None:
            raise PodimoError("not_found")
        return found["podimo"]

    # -- finding one ------------------------------------------------------------------------------

    def _remember(self, found: dict[str, Any]) -> None:
        now = time.monotonic()
        self._known = {k: v for k, v in self._known.items() if v[0] > now}
        while len(self._known) >= 200:
            self._known.pop(next(iter(self._known)))
        self._known[f"pdp:{found['podimo']}"] = (now + KNOWN_SECONDS, found)

    async def search(self, query: Any, person: str | None) -> dict[str, Any]:
        """Podcasts on Podimo that match what was typed, or the one a pasted link names."""
        if not isinstance(query, str) or not 2 <= len(query.strip()) <= MAX_QUERY + 200:
            raise PodimoError("invalid_query")
        link = link_of(query)
        if link is not None:
            if link[0] == "slug":
                one = await self.podimo.by_slug(link[1])
                found = [one] if one else []
            else:
                podcast, _ = await self.podimo.page(link[1])
                found = [{**podcast, "slug": None, "count": None}] if podcast.get("title") else []
        elif len(query.strip()) > MAX_QUERY:
            raise PodimoError("invalid_query")
        else:
            found = await self.podimo.search(query)
        items = []
        for raw in found:
            one = record(raw)
            if one is None:
                continue
            self._remember(one)
            key = f"pdp:{one['podimo']}"
            kept = self.podcasts.get(key)
            items.append(
                {
                    **one,
                    "id": key,
                    "following": bool(kept and sees_channel(asdict(kept), person)),
                    "mine": bool(kept and person and person in kept.people),
                    "house": bool(kept and kept.house),
                }
            )
        return {"podcasts": items[:20]}

    # -- following --------------------------------------------------------------------------------

    def follow(self, person: str | None, key: Any, *, house: bool = False) -> Podcast:
        """Follow a podcast just found (or one this person sees, the house's say), for them or for the house."""
        house = house or person is None  # a device nobody is recognised on follows for the house
        item = self.podcasts.get(key) if isinstance(key, str) else None
        if item is not None and not sees_channel(asdict(item), person) and self._found(key) is None:
            raise PodimoError("not_found")
        adding = item is None
        if adding:
            found = self._found(key)
            if found is None:
                raise PodimoError("not_found")
            if len(self.podcasts) >= MAX_PODCASTS:
                raise PodimoError("full")
            item = Podcast(id=f"pdp:{found['podimo']}", **found, by=person, added=self.clock())
        if house:
            if not item.house and sum(p.house for p in self.podcasts.values()) >= MAX_FOLLOWED:
                raise PodimoError("too_many")
            item.house = True
        elif person not in item.people:
            if sum(person in p.people for p in self.podcasts.values()) >= MAX_FOLLOWED:
                raise PodimoError("too_many")
            item.people.append(person)
        if adding:
            self.podcasts[item.id] = item
        self._save()
        return item

    def unfollow(self, key: Any, person: str | None, *, house: bool = False) -> Podcast | None:
        """Stop following it, for this person or for the house; a podcast nobody follows is forgotten."""
        item = self._seen(key, person)
        if house or person is None:
            item.house = False
        else:
            item.people = [p for p in item.people if p != person]
        gone = not item.people and not item.house
        if gone:
            del self.podcasts[item.id]
        self._save()
        return None if gone else item

    # -- episodes -----------------------------------------------------------------------------------

    def _placed(self, items: list[dict[str, Any]], podimo: str, offset: int) -> list[dict[str, Any]]:
        for item in items:
            self._where[item["id"]] = (podimo, offset)
        while len(self._where) > 5000:
            self._where.pop(next(iter(self._where)))
        return [public(item) for item in items]

    async def feed(self, person: str | None) -> dict[str, Any]:
        """The newest episodes of the podcasts this person sees, newest first."""
        podcasts = self.visible(person)
        if podcasts and not self.podimo.account:
            raise PodimoError("no_account")
        found = await asyncio.gather(*(self.podimo.page(p.podimo, 0) for p in podcasts), return_exceptions=True)
        items, failed = [], []
        for podcast, result in zip(podcasts, found, strict=True):
            if isinstance(result, PodimoError) and str(result) in ("login_failed", "no_account"):
                raise result
            if isinstance(result, BaseException):
                if not isinstance(result, PodimoError):
                    log.warning("podcasts: %s's episodes: %r", podcast.title, result)
                failed.append(podcast.id)
                continue
            items.extend(self._placed(result[1][:FEED_PER_PODCAST], podcast.podimo, 0))
        items.sort(key=lambda one: -(one.get("published") or 0))
        return {"items": items[:MAX_FEED], "failed": failed}

    async def episodes(self, key: Any, person: str | None, offset: Any = 0) -> dict[str, Any]:
        """A podcast's episodes from `offset`, newest first, and where the next page starts (None at the end)."""
        try:
            start = max(0, int(offset))
        except (TypeError, ValueError):
            raise PodimoError("invalid_offset") from None
        podimo = self._podimo_id(key, person)
        podcast, found, more = await self.podimo.episodes(podimo, start)
        kept = self.podcasts.get(f"pdp:{podimo}")
        about = kept.describe() if kept and sees_channel(asdict(kept), person) else {**(self._found(key) or {})}
        about = {**about, **{k: v for k, v in podcast.items() if v}, "id": f"pdp:{podimo}"}
        return {
            "podcast": about,
            "items": self._placed(found, podimo, start),
            "offset": start,
            "next": start + len(found) if more else None,
        }

    # -- playing ------------------------------------------------------------------------------------

    def speakers(self) -> dict[str, Any]:
        """The Music Assistant speakers an episode can play on, and the one it plays on unless told."""
        if self.demo:
            return {
                "speakers": [{"id": "media_player.homepods_salon", "name": "Salón"}],
                "speaker": "media_player.homepods_salon",
            }
        if self.hub is None:
            return {"speakers": [], "speaker": None}
        rooms = {a["id"]: a["name"] for a in getattr(self.hub, "areas", [])}
        found = []
        for key, info in self.hub.entities.items():
            if key.startswith("media_player.") and info.get("platform") == "music_assistant" and info.get("entry"):
                named = (self.hub.states.get(key) or {}).get("a", {}).get("friendly_name")
                name = info.get("name") or named or rooms.get(info.get("area")) or key
                found.append({"id": key, "name": name})
        default = living_room(self.hub, self.configured) or None
        if default:
            found.sort(key=lambda one: one["id"] != default)
        return {"speakers": found[:12], "speaker": default}

    def playing_now(self) -> dict[str, Any] | None:
        if self.playing is None:
            return None
        return {k: v for k, v in self.playing.items() if not k.startswith("_")}

    async def play(self, person: str | None, body: dict[str, Any]) -> dict[str, Any]:
        """Play an episode here (a fresh address for the page) or on a speaker (from `at`, when given)."""
        matched = EPISODE.fullmatch(body.get("id")) if isinstance(body.get("id"), str) else None
        if matched is None:
            raise PodimoError("invalid_episode")
        where = body.get("where")
        if where not in ("here", "speakers"):
            raise PodimoError("invalid_where")
        at = body.get("at")
        at = float(at) if isinstance(at, (int, float)) and not isinstance(at, bool) and 0 <= at < 86400 else 0.0
        episode = matched.group(1)
        podimo, offset = self._where.get(body["id"]) or (None, None)
        if podimo is None:  # not listed since the server started: the page says whose it is
            podimo, offset = self._podimo_id(body.get("podcast"), person), None
        if not self.podimo.account:
            raise PodimoError("no_account")
        item = await self.podimo.audio(podimo, episode, offset)
        url = podimo_url(item.get("_audio"))
        about = public(item)
        if where == "here":
            if url is None and not self.demo:
                raise PodimoError("premium")
            return {"url": url, "episode": about, "demo": self.demo}
        player = body.get("player") or self.speakers()["speaker"]
        names = {one["id"]: one["name"] for one in self.speakers()["speakers"]}
        if player not in names:
            raise PodimoError("no_speaker")
        if not self.demo:
            if url is None:
                raise PodimoError("premium")
            await self._start(player, url)
        if self._watch is not None:
            self._watch.cancel()
        self.playing = {
            "id": about["id"],
            "podcast": about["podcast"],
            "title": about["title"],
            "podcast_title": about.get("podcast_title"),
            "cover": about.get("cover"),
            "seconds": about.get("seconds"),
            "player": player,
            "name": names[player],
            "at": at,
            "_person": person,
            "_url": url,
            "_content": None,
            "_seen": False,
        }
        if not self.demo:
            self._watch = asyncio.create_task(self._follow(at))
        return {"playing": self.playing_now()}

    async def _start(self, player: str, url: str) -> None:
        """Music Assistant's own service first (it reads HLS through ffmpeg); a player's play_media after."""
        try:
            await self.hub.call_service(
                "music_assistant",
                "play_media",
                {"entity_id": [player]},
                {"media_id": url, "media_type": "track", "enqueue": "replace"},
            )
            return
        except HubTimeout:
            log.info("podcasts: no answer yet from Music Assistant: waiting for it to sound")
            return
        except HubError as error:
            log.info("podcasts: Music Assistant did not take it (%s): trying the player's own", error)
        try:
            await self.hub.call_service(
                "media_player",
                "play_media",
                {"entity_id": [player]},
                {"media_content_id": url, "media_content_type": "music"},
            )
        except HubTimeout:
            return
        except HubError as error:
            log.warning("podcasts: %s could not play it: %s", player, error)
            raise PodimoError("speaker_failed") from error

    def _position(self, state: dict[str, Any]) -> float | None:
        attrs = state.get("a") or {}
        at = attrs.get("media_position")
        if not isinstance(at, (int, float)) or isinstance(at, bool):
            return None
        if state.get("s") == "playing" and isinstance(attrs.get("media_position_updated_at"), str):
            with contextlib.suppress(ValueError):
                since = datetime.fromisoformat(attrs["media_position_updated_at"].replace("Z", "+00:00"))
                at += max(0.0, min(WATCH_SECONDS * 2, self.clock() - since.timestamp()))
        return float(at)

    async def _tell(self, at: float, ended: bool = False) -> None:
        playing = self.playing
        if playing is None or self.report is None:
            # TODO(lead): wire Podcasts.report to Episodes.report in __main__ when episodes.py is there.
            return
        kept = self.podcasts.get(playing["podcast"])
        body = {
            "id": playing["id"],
            "url": (kept.web if kept else None) or "https://podimo.com/es",
            "at": round(at, 1),
            "length": playing.get("seconds"),
            "ended": ended,
            "title": playing["title"],
            "source": playing["podcast"],
        }
        try:
            found = self.report(playing["_person"], body)
            if asyncio.iscoroutine(found):
                await found
        except Exception as error:  # noqa: BLE001 - where it was left is not worth stopping the music
            log.info("podcasts: where %s was left was not kept: %s", playing["id"], error)

    async def _follow(self, at: float) -> None:
        """Go to `at` once the speaker sounds, then keep where it is every 15 s until something else plays."""
        playing = self.playing
        if playing is None:
            return
        player = playing["player"]
        started = time.monotonic()
        try:
            while time.monotonic() - started < SEEK_PATIENCE:
                if (self.hub.states.get(player) or {}).get("s") == "playing":
                    break
                await asyncio.sleep(1.0)
            if at > 5:
                with contextlib.suppress(HubError):
                    await self.hub.call_service(
                        "media_player", "media_seek", {"entity_id": [player]}, {"seek_position": round(at)}
                    )
            last = at
            while self.playing is playing:
                await asyncio.sleep(WATCH_SECONDS)
                state = self.hub.states.get(player) or {}
                content = (state.get("a") or {}).get("media_content_id")
                if state.get("s") in ("playing", "paused"):
                    # What it plays as its own: the first one seen after starting; another one is somebody else's.
                    if playing["_content"] is None:
                        playing["_content"] = content
                    elif content != playing["_content"]:
                        break
                    playing["_seen"] = True
                    position = self._position(state)
                    if position is not None:
                        last = playing["at"] = position
                        await self._tell(position)
                elif playing["_seen"]:
                    length = playing.get("seconds") or 0
                    await self._tell(last, ended=bool(length) and last >= length - 60)
                    break
                elif time.monotonic() - started > 120:
                    break  # it never started
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - following the speaker outlives what it did not foresee
            log.exception("podcasts: following the speaker failed")
        if self.playing is playing:
            self.playing = None

    async def control(self, action: Any) -> dict[str, Any]:
        """Pause, go on or stop what plays on the speaker (stopping keeps where it was left)."""
        playing = self.playing
        if playing is None:
            raise PodimoError("not_playing")
        service = {"pause": "media_pause", "play": "media_play", "stop": "media_stop"}.get(action)
        if service is None:
            raise PodimoError("invalid_action")
        if not self.demo:
            state = self.hub.states.get(playing["player"]) or {}
            if action == "stop" and (position := self._position(state)) is not None:
                await self._tell(position)
            try:
                await self.hub.call_service("media_player", service, {"entity_id": [playing["player"]]}, {})
            except HubError as error:
                raise PodimoError("speaker_failed") from error
        if action == "stop":
            if self._watch is not None:
                self._watch.cancel()
            self.playing = None
        else:
            playing["paused"] = action == "pause"
        return {"playing": self.playing_now()}

    async def close(self) -> None:
        if self._watch is not None:
            self._watch.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._watch
        await self.podimo.close()


def demo_shelf(shelf: Podcasts) -> Podcasts:
    """The demo house's podcasts: Ana's, Leo's and the house's."""
    followed = {
        "demo-cienciaencasa": (["person.ana"], True),
        "demo-crimenesdelnorte": (["person.ana"], False),
        "demo-elultimodirecto": (["person.leo"], False),
        "demo-mesaparados": ([], True),
    }
    now = shelf.clock()
    for n, (pid, slug, title, author, count, _about) in enumerate(DemoPodimo._PODCASTS):  # noqa: SLF001
        if pid not in followed:
            continue
        people, house = followed[pid]
        shelf.podcasts[f"pdp:{pid}"] = Podcast(
            id=f"pdp:{pid}",
            podimo=pid,
            title=title,
            slug=slug,
            author=author,
            count=count,
            people=list(people),
            house=house,
            by=(people or [None])[0],
            added=now - (10 - n) * 86400,
        )
    return shelf


# -- wiring ----------------------------------------------------------------------------------------

PODCASTS: web.AppKey[Podcasts] = web.AppKey("podcasts")


def create(
    hub: Any,
    folder: Path | None,
    *,
    email: str = "",
    password: str = "",
    player: str = "",
    report: Callable[[str | None, dict[str, Any]], Any] | None = None,
) -> Podcasts:
    """This house's podcasts: its Podimo account (podimo_email, podimo_password) and the list in `folder`."""
    if hub.mode == "demo":
        return demo_shelf(Podcasts(None, DemoPodimo(), hub, player=player, report=report))
    podimo = Podimo(email, password, folder / "token.json" if folder else None)
    return Podcasts(folder / "podcasts.json" if folder else None, podimo, hub, player=player, report=report)


_STATUS = {
    "not_found": 404,
    "not_playing": 409,
    "no_account": 409,
    "premium": 403,
    "no_speaker": 409,
    "too_many": 429,
    "full": 429,
    "login_failed": 502,
    "speaker_failed": 502,
    "unavailable": 503,
    "save_failed": 503,
}


def setup(app: web.Application, podcasts: Podcasts, hub: Any) -> None:
    """The podcasts at /api/podcasts: the followed ones, the feed, the search, following, episodes, playing."""
    app[PODCASTS] = podcasts

    async def viewer(request: web.Request) -> Viewer:
        access = request.app.get(ACCESS)  # from outside, whose the device was said to be when it was let in
        if access is not None:
            return await access.viewer(request)
        return await hub.identify(normalize_address(request.remote))

    def failed(error: PodimoError) -> web.Response:
        return _fail(str(error), _STATUS.get(str(error), 400))

    def answer(who: Viewer, **extra: Any) -> web.Response:
        return web.json_response({"ok": True, **podcasts.seen_by(who), **extra}, headers={"Cache-Control": "no-store"})

    def found(value: dict[str, Any]) -> web.Response:
        return web.json_response({"ok": True, **value}, headers={"Cache-Control": "no-store"})

    async def describe(request: web.Request) -> web.Response:
        _same_origin(request)
        return answer(await viewer(request))

    async def feed(request: web.Request) -> web.Response:
        _same_origin(request)
        try:
            return found(await podcasts.feed((await viewer(request)).person))
        except PodimoError as error:
            return failed(error)

    async def search(request: web.Request) -> web.Response:
        _same_origin(request)
        try:
            return found(await podcasts.search(request.query.get("q", ""), (await viewer(request)).person))
        except PodimoError as error:
            return failed(error)

    async def follow(request: web.Request) -> web.Response:
        body = await _body(request)
        who = await viewer(request)
        try:
            item = podcasts.follow(who.person, body.get("id"), house=body.get("house") is True)
        except PodimoError as error:
            return failed(error)
        return answer(who, id=item.id)

    async def drop(request: web.Request) -> web.Response:
        _same_origin(request)
        who = await viewer(request)
        try:
            podcasts.unfollow(request.match_info["id"], who.person, house=request.query.get("from") == "house")
        except PodimoError as error:
            return failed(error)
        return answer(who)

    async def episodes(request: web.Request) -> web.Response:
        _same_origin(request)
        who = await viewer(request)
        try:
            return found(await podcasts.episodes(request.match_info["id"], who.person, request.query.get("offset", 0)))
        except PodimoError as error:
            return failed(error)

    async def play(request: web.Request) -> web.Response:
        body = await _body(request)
        who = await viewer(request)
        try:
            return found(await podcasts.play(who.person, body))
        except PodimoError as error:
            return failed(error)

    async def speaker(request: web.Request) -> web.Response:
        body = await _body(request)
        try:
            return found(await podcasts.control(body.get("action")))
        except PodimoError as error:
            return failed(error)

    app.router.add_get("/api/podcasts", describe)
    app.router.add_get("/api/podcasts/feed", feed)
    app.router.add_get("/api/podcasts/search", search)
    app.router.add_post("/api/podcasts/follow", follow)
    app.router.add_post("/api/podcasts/play", play)
    app.router.add_post("/api/podcasts/speaker", speaker)
    app.router.add_get("/api/podcasts/{id}/episodes", episodes)
    app.router.add_delete("/api/podcasts/{id}", drop)

    async def stop(_app: web.Application) -> None:
        await podcasts.close()

    app.on_cleanup.append(stop)
