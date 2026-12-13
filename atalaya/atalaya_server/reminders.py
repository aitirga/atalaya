"""Reminders: «avísame» on something that starts later (a match of the esports agenda).

A long press on a match to come (esports.js) offers them: on the phone of whoever asks (their
person's Home Assistant app; else the phones `esports_notify` names; else every phone), said out loud
by Alexa (the room's Echo first, with a chime, in the rooms where somebody is seen, in all of them
when nobody is), or both; when it starts, or 5 or 15 minutes before. Each is given once. One whose
moment passed while Atalaya was not running is not given late, and one is forgotten once its match
has ended. Life shows the next ones (life.js), each leading to its match.

Everything it touches is passed in, so tests need no house.
"""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, fields
from pathlib import Path
from typing import Any

from aiohttp import web

from .access import ACCESS
from .hub import log
from .viewer import normalize_address

CHECK_SECONDS = 15
LEADS = (0, 5, 15, 30)  # minutes before the start
LATE_SECONDS = 10 * 60  # given up to this long after its moment (Atalaya was restarting), not later
KEEP_SECONDS = 3 * 3600  # an event without an end is forgotten this long after it starts
MAX_REMINDERS = 60
VOICE_SOUND = "timbre"  # the chime before the words (announce.ECHO_SOUNDS)

WORDS = {
    "es": {
        "now": "Empieza ahora",
        "in": "Empieza en {n} minutos",
        "say_now": "Empieza {title}.",
        "say_in": "{title} empieza en {n} minutos.",
        "vs": " contra ",
    },
    "en": {
        "now": "Starting now",
        "in": "Starts in {n} minutes",
        "say_now": "{title} is starting.",
        "say_in": "{title} starts in {n} minutes.",
        "vs": " against ",
    },
}


@dataclass
class Reminder:
    key: str  # the event's own key (a match's id)
    title: str
    start: float  # seconds since the epoch
    end: float | None = None
    line: str | None = None  # the event's tournament, game…
    url: str | None = None  # where it is watched, when known
    kind: str = "match"
    lead: int = 5  # minutes before the start
    phone: bool = True
    voice: bool = False
    by: str | None = None  # the person who asked (person.…)
    done: bool = False

    @property
    def at(self) -> float:
        return self.start - self.lead * 60

    @property
    def over(self) -> float:
        return self.end if self.end and self.end > self.start else self.start + KEEP_SECONDS


class ReminderError(ValueError):
    """The reminder cannot be kept as asked; the message says why."""


def _text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = " ".join(str(value).split())
    return text[:limit] or None


class Reminders:
    def __init__(
        self,
        path: Path | None,
        *,
        tell: Callable[[str | None, str, str], Awaitable[None]] | None = None,
        say: Callable[[str], Awaitable[None]] | None = None,
        language: str | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.path = path
        self.tell = tell  # (person, title, message): to that person's phones
        self.say = say  # words said out loud in the house
        self.words = WORDS.get(language or "es", WORDS["es"])
        self.clock = clock
        self.on_change: Callable[[], None] | None = None
        self.items: dict[str, Reminder] = {}
        self._load()

    # --- keeping them ----------------------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            rows = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        known = {field.name for field in fields(Reminder)}
        for row in rows if isinstance(rows, list) else []:
            try:
                item = Reminder(**{key: value for key, value in row.items() if key in known})
            except (TypeError, AttributeError):
                continue
            self.items[item.key] = item

    def _save(self) -> None:
        if self.path is None:
            return
        rows = [asdict(item) for item in self.items.values()]
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(rows, ensure_ascii=False, indent=1), encoding="utf-8")
        temporary.replace(self.path)

    def _changed(self) -> None:
        self._save()
        if self.on_change is not None:
            self.on_change()

    def describe(self) -> dict[str, Any]:
        """The reminders to come and those given for events not over yet, the soonest first."""
        rows = sorted(self.items.values(), key=lambda item: (item.start, item.key))
        return {"items": [asdict(item) for item in rows], "leads": list(LEADS)}

    def set(self, body: dict[str, Any], by: str | None) -> Reminder:
        """Keep (or change) the reminder of one event."""
        key = _text(body.get("key"), 120)
        title = _text(body.get("title"), 160)
        if not key or not title:
            raise ReminderError("a reminder needs the event's key and title")
        try:
            start = float(body["start"])
            end = float(body["end"]) if body.get("end") is not None else None
            lead = int(body.get("lead", 5))
        except (KeyError, TypeError, ValueError):
            raise ReminderError("start (and end) are seconds since the epoch, lead whole minutes") from None
        if start > 1e11:  # milliseconds, as the page counts
            start, end = start / 1000, (end / 1000 if end else end)
        if lead not in LEADS:
            raise ReminderError(f"lead is one of {', '.join(map(str, LEADS))} minutes")
        phone, voice = bool(body.get("phone", True)), bool(body.get("voice", False))
        if not phone and not voice:
            raise ReminderError("choose the phone, Alexa or both")
        now = self.clock()
        if (end or start + KEEP_SECONDS) <= now:
            raise ReminderError("that has already happened")
        if key not in self.items and len(self.items) >= MAX_REMINDERS:
            raise ReminderError(f"there are already {MAX_REMINDERS} reminders")
        url = _text(body.get("url"), 500)
        item = Reminder(
            key=key,
            title=title,
            start=start,
            end=end,
            line=_text(body.get("line"), 160),
            url=url if url and url.startswith("https://") else None,
            kind=_text(body.get("kind"), 20) or "match",
            lead=lead,
            phone=phone,
            voice=voice,
            by=by,
        )
        # Its moment already past (asked late, or 15 minutes before with 10 left): given at once, unless
        # the event itself has started a while ago.
        item.done = item.start + LATE_SECONDS < now
        self.items[key] = item
        log.info("reminder for %s at %s (%s)", title, time.strftime("%H:%M", time.localtime(item.at)), by or "somebody")
        self._changed()
        return item

    def drop(self, key: str) -> bool:
        if self.items.pop(key, None) is None:
            return False
        self._changed()
        return True

    # --- giving them -----------------------------------------------------------------------------

    def message(self, item: Reminder, now: float) -> tuple[str, str, str]:
        """What it says: the phone's title and line, and the words Alexa says."""
        minutes = max(0, round((item.start - now) / 60))
        spoken_title = item.title.replace(" vs ", self.words["vs"]).replace(" vs. ", self.words["vs"])
        if minutes <= 1:
            line, said = self.words["now"], self.words["say_now"].format(title=spoken_title)
        else:
            line = self.words["in"].format(n=minutes)
            said = self.words["say_in"].format(title=spoken_title, n=minutes)
        return item.title, " · ".join(filter(None, [line, item.line])), said

    async def tick(self) -> None:
        """Give what is due, and forget what is over."""
        now = self.clock()
        changed = False
        for item in list(self.items.values()):
            if item.over <= now:
                del self.items[item.key]
                changed = True
                continue
            if item.done or now < item.at:
                continue
            item.done, changed = True, True
            if now > item.start + LATE_SECONDS:
                continue  # its moment passed while Atalaya was not running
            title, line, said = self.message(item, now)
            if item.phone and self.tell is not None:
                try:
                    await self.tell(item.by, title, line)
                except Exception as error:  # noqa: BLE001 - one phone failing does not stop the others
                    log.warning("reminder for %s: the phone was not told: %s", item.title, error)
            if item.voice and self.say is not None:
                try:
                    await self.say(said)
                except Exception as error:  # noqa: BLE001
                    log.warning("reminder for %s: Alexa did not say it: %s", item.title, error)
        if changed:
            self._changed()

    async def run(self) -> None:
        while True:
            try:
                await self.tick()
            except Exception:  # noqa: BLE001 - keep going
                log.exception("reminders")
            await asyncio.sleep(CHECK_SECONDS)


# -- wiring ---------------------------------------------------------------------------------------

REMINDERS: web.AppKey[Reminders] = web.AppKey("reminders")


def person_phones(person: str | None, states: dict[str, dict[str, Any]], services: list[str]) -> list[str]:
    """The notify services of a person's phones: the Home Assistant app of each of their trackers."""
    if not person:
        return []
    trackers = (states.get(person) or {}).get("a", {}).get("device_trackers") or []
    names = [f"mobile_app_{str(tracker).removeprefix('device_tracker.')}" for tracker in trackers]
    return [name for name in names if f"notify.{name}" in services]


def create(
    hub: Any,
    announcer: Any,
    path: Path | None,
    *,
    phones: list[str],
    occupied: Callable[[], set[str]],
    language: str | None = None,
) -> Reminders:
    """This house's reminders: who asked gets them on their phone, the house's Echos say them."""

    async def tell(person: str | None, title: str, message: str) -> None:
        services = await hub.notify_services()
        to = person_phones(person, hub.states, services) or phones
        if not to:
            to = [name.removeprefix("notify.") for name in services if name.startswith("notify.mobile_app_")]
        data = {"title": title, "message": message, "data": {"push": {"interruption-level": "time-sensitive"}}}
        for service in to:
            await hub.call_service("notify", service, {}, data)

    async def say(words: str) -> None:
        heard = set(announcer.speakers()) | set(announcer.echos())
        rooms = sorted((occupied() & heard) or heard)
        if not rooms:
            return
        try:
            plan = await announcer.plan(rooms, words, VOICE_SOUND, None, echo_first=True)
        except ValueError:  # no chime in /media/avisos for a HomePod: the words alone
            plan = await announcer.plan(rooms, words, None, None, echo_first=True)
        announcer.start(plan, "reminders")

    reminders = Reminders(path, tell=tell, say=say, language=language)
    reminders.on_change = lambda: hub.broadcast({"type": "reminders", "reminders": reminders.describe()})
    return reminders


def setup(app: web.Application, reminders: Reminders, hub: Any) -> None:
    """GET /api/reminders, POST one (`key`, `title`, `start`… `lead`, `phone`, `voice`), DELETE ?key=."""
    app[REMINDERS] = reminders
    tasks: list[asyncio.Task[None]] = []

    async def describe(_request: web.Request) -> web.Response:
        return web.json_response(reminders.describe())

    async def keep(request: web.Request) -> web.Response:
        try:
            body = await request.json()
        except ValueError:
            body = None
        if not isinstance(body, dict):
            return web.json_response({"error": "expected an object"}, status=400)
        # Whose the device is: what it was said to be when let in from outside, else what the house recognises.
        access = request.app.get(ACCESS)
        if access is not None:
            who = await access.viewer(request)
        else:
            who = await hub.identify(normalize_address(request.remote))
        try:
            reminders.set(body, who.person)
        except ReminderError as error:
            return web.json_response({"error": str(error)}, status=400)
        return web.json_response(reminders.describe())

    async def drop(request: web.Request) -> web.Response:
        reminders.drop(request.query.get("key", ""))
        return web.json_response(reminders.describe())

    async def start(_app: web.Application) -> None:
        tasks.append(asyncio.create_task(reminders.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()

    app.router.add_get("/api/reminders", describe)
    app.router.add_post("/api/reminders", keep)
    app.router.add_delete("/api/reminders", drop)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
