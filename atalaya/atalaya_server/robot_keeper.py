"""The robot's keeper: the robot vacuum cleans every day, whatever gets in its way.

A robot's own timetable fails without a word: a task left paused keeps the next day's
from starting, an empty water tank pauses it six seconds after it leaves, and nobody
knows until the floor says so. The keeper looks at each robot every half minute and:

- at the time of the day (one for working days, a later one for weekends and holidays),
  when it has not cleaned yet, sends it out, to the rooms its own timetable cleans;
- when it complains about water (no clean water, the dirty tank full or missing), stops
  that task and sends it out to sweep only, and puts the mopping back once the tanks
  are fine again;
- when it has been paused for half an hour in the middle of a clean, tells it to go on,
  twice; after that, or after hours paused, sends it home so tomorrow's clean is free;
- never during the robot's own do-not-disturb hours, nor late in the evening.

What needs a person (water, an error, a robot that does not answer or did not leave) is
a notice: the page shows them and counts them on the Casa tab, and the phones in
`notify` are told. A robot that keeps its own timetable is left to it: the keeper waits
for that one to have had its chance, so the house is not cleaned twice.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta, tzinfo
from datetime import time as clock_time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp import web

from .vacuums import BUSY, Vacuum, find_vacuums

log = logging.getLogger("atalaya")

CHECK_SECONDS = 30
WORK_TIME = clock_time(8, 30)
FREE_TIME = clock_time(10, 30)
LAST_TIME = clock_time(21, 0)  # later than this, today's clean is given up
OWN_GRACE = timedelta(minutes=20)  # what the robot's own timetable gets before the keeper steps in
DONE_SECONDS = 600  # cleaning for this long today is the day's clean (less is a room after lunch, or a false start)
ATTEMPTS = 3  # to get it out, a day
RETRY_SECONDS = 600
VERIFY_SECONDS = 150  # for a robot told to clean to be cleaning...
SETTLE_SECONDS = 30  # ... and still at it: a dry tank pauses it some six seconds after it leaves
POLL_SECONDS = 5
STOP_SECONDS = 8  # for a stopped task to be over
MODE_SECONDS = 45  # for the cleaning mode to be there again: it is not while a task lasts
MIN_BATTERY = 20
COMPLAINT_SECONDS = 60  # a robot paused over water for this long is not being handled by anybody
ERROR_SECONDS = 300  # an error this old gets its warning cleared and one more go
PAUSE_SECONDS = 1800  # paused this long without a reason, it is told to go on
RESUMES = 2
STALE_SECONDS = 3 * 3600  # paused this long, the task is over: it goes home
OFFLINE_SECONDS = 1800  # silent this long, it is a notice
DND = (clock_time(22, 0), clock_time(8, 0))  # the keeper's own quiet hours, besides the robot's

SILENT = frozenset({"unavailable", "unknown"})
NO_ERROR = re.compile(r"^(no_?error|none|ok|0|)$", re.IGNORECASE)
# Errors that only matter to the mopping: the robot can still sweep.
WET_ERROR = re.compile(r"water|tank|mop|wash|detergent|drain", re.IGNORECASE)

TEXTS = {
    "es": {
        "dry_title": "{name} ha salido sin fregar",
        "no_water": "No tiene agua limpia: ha salido solo a aspirar. Rellena el depósito y volverá a fregar.",
        "dirty_tank": "El depósito de agua sucia está lleno o mal puesto: ha salido solo a aspirar.",
        "failed_title": "{name} no ha salido hoy",
        "failed": "Lo he intentado {n} veces y no arranca{why}. Míralo cuando puedas.",
        "why": " ({error})",
        "stuck_title": "{name} se quedó a medias",
        "stuck": "Llevaba demasiado tiempo en pausa: lo he mandado a la base para que mañana salga.",
        "offline_title": "{name} no responde",
        "offline": "Le tocaba limpiar y lleva un rato sin conexión. Comprueba que está encendido.",
    },
    "en": {
        "dry_title": "{name} went out without mopping",
        "no_water": "It has no clean water: it went out to sweep only. Fill the tank and it will mop again.",
        "dirty_tank": "The dirty water tank is full or out of place: it went out to sweep only.",
        "failed_title": "{name} did not go out today",
        "failed": "I tried {n} times and it does not start{why}. Have a look when you can.",
        "why": " ({error})",
        "stuck_title": "{name} stopped half way",
        "stuck": "It had been paused for too long: I sent it home so it goes out tomorrow.",
        "offline_title": "{name} does not answer",
        "offline": "It was time to clean and it has been offline for a while. Check that it is on.",
    },
}


# -- reading the robot ----------------------------------------------------------------


def parse_time(text: Any) -> clock_time | None:
    """ "8:30" or "08:30" → that time of the day."""
    match = re.fullmatch(r"\s*(\d{1,2}):(\d{2})\s*", str(text or ""))
    if not match or int(match[1]) > 23 or int(match[2]) > 59:
        return None
    return clock_time(int(match[1]), int(match[2]))


def _entries(schedule: Any) -> list[dict[str, Any]]:
    entries = schedule if isinstance(schedule, list) else []
    return [e for e in entries if isinstance(e, dict) and e.get("enabled", True) and not e.get("invalid")]


def _repeats_on(entry: dict[str, Any], weekday: int) -> bool:
    """Whether a timetable entry repeats on this weekday (Monday is 0).

    Dreame keeps the days as bits, Sunday the lowest; the integration shows them as seven
    digits without saying from which end. Either end counts: waiting twenty minutes for a
    clean that was not coming costs less than cleaning the house twice.
    """
    repeats = entry.get("repeats")
    day = (weekday + 1) % 7  # Sunday first
    if isinstance(repeats, int):
        return bool(repeats >> day & 1)
    digits = str(repeats or "")
    return len(digits) == 7 and "1" in (digits[day], digits[6 - day])


def own_times(schedule: Any, weekday: int) -> list[clock_time]:
    """The times the robot's own timetable starts a clean on this weekday."""
    times = [parse_time(e.get("time")) for e in _entries(schedule) if _repeats_on(e, weekday)]
    return sorted(t for t in times if t is not None)


def own_rooms(schedule: Any, weekday: int) -> list[int]:
    """The rooms the robot's own timetable cleans, in its order: today's entry, or any other.

    Dreame packs each room and how to clean it in one number; the room is its lowest byte.
    """
    entries = _entries(schedule)
    entries.sort(key=lambda e: not _repeats_on(e, weekday))
    for entry in entries:
        rooms: list[int] = []
        for option in entry.get("options") or []:
            with contextlib.suppress(TypeError, ValueError):
                room = int(option) & 0xFF
                if room and room not in rooms:
                    rooms.append(room)
        if rooms:
            return rooms
    return []


def quiet_hours(dnd: Any) -> list[tuple[clock_time, clock_time]]:
    """The robot's do-not-disturb hours, as (start, end) pairs, and the night whatever it says."""
    spans = [DND]
    for entry in dnd if isinstance(dnd, list) else []:
        if isinstance(entry, dict) and entry.get("enabled", True):
            start, end = parse_time(entry.get("start")), parse_time(entry.get("end"))
            if start is not None and end is not None:
                spans.append((start, end))
    return spans


def is_quiet(spans: list[tuple[clock_time, clock_time]], moment: clock_time) -> bool:
    return any(start <= moment < end if start <= end else moment >= start or moment < end for start, end in spans)


def cleaned_seconds(changes: list[tuple[float, str]], since: float, until: float) -> float:
    """How long the robot was cleaning between two moments, from its state changes."""
    total = 0.0
    cleaning_since: float | None = None
    for when, state in changes:
        when = min(max(when, since), until)
        if cleaning_since is not None:
            total += when - cleaning_since
            cleaning_since = None
        if state == "cleaning":
            cleaning_since = when
    if cleaning_since is not None:
        total += until - cleaning_since
    return total


def _timestamp(text: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(text)).timestamp()
    except ValueError:
        return None


# -- what the keeper remembers ----------------------------------------------------------


@dataclass
class Day:
    date: str = ""
    done: bool = False  # it cleaned, or the keeper got it out
    dry: bool = False  # it went out to sweep only
    attempts: int = 0
    last_attempt: float = 0.0
    failed: str = ""  # why it could not be sent out
    told: list[str] = field(default_factory=list)  # what the phones were already told today


@dataclass
class Watch:
    day: Day = field(default_factory=Day)
    rooms: list[int] = field(default_factory=list)  # the rooms of the daily clean, learnt from the robot's timetable
    sweep: str = ""  # its cleaning mode that only sweeps (the robot hides its modes while a task lasts)
    restore: str = ""  # the cleaning mode to put back when there is water again
    # What kept it from mopping, and since when. The robot forgets its complaint when its warning
    # is cleared; the tank is as empty as it was until somebody touches it.
    thirsty: str = ""
    thirsty_since: float = 0.0
    rescued: bool = False  # this run was already restarted without mopping
    cleared: bool = False  # this run's error was already cleared once
    resumes: int = 0  # times this run was told to go on
    last_resume: float = 0.0
    stuck: bool = False  # the last run was sent home half way
    offline_since: float = 0.0
    stale_warning: str = ""  # when the water warning it was told to forget was raised (its last change)


def _watch(raw: Any) -> Watch:
    watch = Watch()
    if not isinstance(raw, dict):
        return watch
    day = raw.get("day") if isinstance(raw.get("day"), dict) else {}
    watch.day = Day(
        date=str(day.get("date") or ""),
        done=bool(day.get("done")),
        dry=bool(day.get("dry")),
        attempts=int(day.get("attempts") or 0),
        last_attempt=float(day.get("last_attempt") or 0),
        failed=str(day.get("failed") or ""),
        told=[str(item) for item in day.get("told") or []],
    )
    watch.rooms = [int(room) for room in raw.get("rooms") or [] if isinstance(room, int)]
    watch.sweep = str(raw.get("sweep") or "")
    watch.restore = str(raw.get("restore") or "")
    watch.thirsty = str(raw.get("thirsty") or "")
    watch.thirsty_since = float(raw.get("thirsty_since") or 0)
    watch.rescued = bool(raw.get("rescued"))
    watch.cleared = bool(raw.get("cleared"))
    watch.resumes = int(raw.get("resumes") or 0)
    watch.last_resume = float(raw.get("last_resume") or 0)
    watch.stuck = bool(raw.get("stuck"))
    watch.stale_warning = str(raw.get("stale_warning") or "")
    return watch


# -- the keeper -------------------------------------------------------------------------


class Keeper:
    """Looks after every robot of the house. Everything it touches is passed in, so tests need no house."""

    def __init__(
        self,
        states: Callable[[], dict[str, dict[str, Any]]],
        entities: Callable[[], dict[str, dict[str, Any]]],
        call_service: Callable[[str, str, dict[str, list[str]], dict[str, Any]], Awaitable[None]],
        history: Callable[[list[str], float], Awaitable[dict[str, list[tuple[float, str]]]]],
        notify: Callable[[str, str], Awaitable[None]],
        *,
        broadcast: Callable[[dict[str, Any]], None] = lambda _message: None,
        ready: Callable[[], bool] = lambda: True,
        zone: Callable[[], tzinfo] = lambda: ZoneInfo("UTC"),
        work_time: clock_time = WORK_TIME,
        free_time: clock_time = FREE_TIME,
        path: Path | None = None,
        language: str = "es",
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.states = states
        self.entities = entities
        self.call_service = call_service
        self.history = history
        self.notify = notify
        self.broadcast = broadcast
        self.ready = ready  # whether Home Assistant is there: what it last said is no ground to act on
        self.zone = zone
        self.work_time = work_time
        self.free_time = free_time
        self.path = path
        self.texts = TEXTS.get(language[:2], TEXTS["en"])
        self.clock = clock
        self.sleep = sleep
        self.watches: dict[str, Watch] = {}
        self._described: dict[str, Any] | None = None
        self._saved = ""
        self._load()

    # -- what the robot says ------------------------------------------------------

    def _now(self) -> datetime:
        return datetime.fromtimestamp(self.clock(), self.zone())

    def _state(self, entity_id: str | None) -> str | None:
        state = self.states().get(entity_id or "")
        raw = state.get("s") if state else None
        return None if raw is None or raw in SILENT else str(raw)

    def _robots(self) -> list[Vacuum]:
        return find_vacuums(self.entities(), self.states())

    def _error(self, robot: Vacuum) -> str | None:
        """The robot's error, None when it has none."""
        error = self._state(robot.roles.get("error"))
        return None if error is None or NO_ERROR.match(error) else error

    def problems(self, robot: Vacuum) -> set[str]:
        """What is wrong with its water: "no_water", "dirty_tank" (neither lets it mop), "low_water"."""
        found: set[str] = set()
        error = self._error(robot) or ""
        if WET_ERROR.search(error):
            found.add("dirty_tank" if "dirty" in error else "no_water")
        warning = "" if self._stale_warning(robot) else self._state(self._warning(robot)) or ""
        if "no_water" in warning or "not_installed" in warning:
            found.add("no_water")
        elif "low" in warning:
            found.add("low_water")
        for entity_id in robot.station:
            status = self._state(entity_id) or ""
            if entity_id.endswith("_dirty_water_tank_status"):
                if status and status != "installed":
                    found.add("dirty_tank")
            elif entity_id.endswith("_clean_water_tank_status"):
                if "not_installed" in status:
                    found.add("no_water")
                elif "low" in status:
                    found.add("low_water")
        if "no_water" in found:
            found.discard("low_water")
        return found

    @staticmethod
    def _warning(robot: Vacuum) -> str:
        return f"sensor.{robot.id}_low_water_warning"

    def _stale_warning(self, robot: Vacuum) -> str | None:
        """When its water warning was raised, if the clean tank was put back in place since.

        The robot keeps "no water left" until somebody clears it, filled tank or not; a tank taken
        out and put back after the warning is the person who filled it. None when the warning holds.
        """
        warning = self.states().get(self._warning(robot)) or {}
        raised = _timestamp(warning.get("lc"))
        if raised is None or warning.get("s") in SILENT or not re.search(r"water|install", str(warning.get("s"))):
            return None
        for entity_id in robot.station:
            if not entity_id.endswith("_clean_water_tank_status"):
                continue
            tank = self.states().get(entity_id) or {}
            touched = _timestamp(tank.get("lc"))
            if tank.get("s") == "installed" and touched is not None and touched > raised:
                return str(warning.get("lc"))
        return None

    async def _forget_stale_warning(self, robot: Vacuum, watch: Watch) -> None:
        """Clear a water warning the refilled tank made stale, once, so the robot itself forgets it too."""
        raised = self._stale_warning(robot)
        if raised and raised != watch.stale_warning:
            watch.stale_warning = raised
            log.info("Robot keeper: %s's tank was filled after it warned about water: clearing the warning", robot.name)
            await self._clear_warning(robot)

    @staticmethod
    def _blocked(problems: set[str]) -> bool:
        return bool(problems & {"no_water", "dirty_tank"})

    def _sweep_option(self, robot: Vacuum) -> str | None:
        """The cleaning mode that only sweeps, when the robot has one: as it says now, or as it last said."""
        watch = self.watches.setdefault(robot.id, Watch())
        select = self.states().get(robot.roles.get("mode") or "")
        options = [str(option) for option in ((select or {}).get("a") or {}).get("options") or []]
        dry = [o for o in options if re.search(r"sweep|vacuum", o, re.I) and not re.search(r"mop", o, re.I)]
        if dry:
            watch.sweep = "sweeping" if "sweeping" in dry else dry[0]
        return watch.sweep or None

    def _free_day(self, now: datetime) -> bool:
        """A weekend or a holiday. Holidays come from Home Assistant's Workday sensor, when the house has one."""
        entities = self.entities()
        for entity_id in sorted(entities):
            if entity_id.startswith("binary_sensor.") and entities[entity_id].get("platform") == "workday":
                state = self._state(entity_id)
                if state in ("on", "off"):
                    return state == "off"
        return now.weekday() >= 5

    def due(self, attributes: dict[str, Any], now: datetime) -> datetime:
        """When today's clean is the keeper's to start: its time, or after the robot's own had its chance."""
        moment = datetime.combine(now.date(), self.free_time if self._free_day(now) else self.work_time, now.tzinfo)
        own = own_times(attributes.get("schedule"), now.weekday())
        waited = [datetime.combine(now.date(), start, now.tzinfo) + OWN_GRACE for start in own]
        later = [w for w in waited if w > moment]
        return min(later) if later else moment

    # -- the round ----------------------------------------------------------------

    async def run(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001 - the keeper outlives whatever it did not foresee
                log.exception("Robot keeper: check failed")
            await self.sleep(CHECK_SECONDS)

    async def check(self) -> None:
        if not self.ready():
            return
        for robot in self._robots():
            try:
                await self._check(robot)
            except Exception:  # noqa: BLE001 - one robot's trouble is not the others'
                log.exception("Robot keeper: could not look after %s", robot.name)
        self._publish()

    async def _check(self, robot: Vacuum) -> None:
        now = self._now()
        watch = self.watches.setdefault(robot.id, Watch())
        if watch.day.date != now.date().isoformat():
            watch.day = Day(date=now.date().isoformat())
        vacuum = self.states().get(robot.entity) or {}
        raw = str(vacuum.get("s") or "unavailable")
        attributes = vacuum.get("a") or {}
        if raw in SILENT:
            watch.offline_since = watch.offline_since or self.clock()
            await self._tell_offline(robot, watch, now)
            return
        watch.offline_since = 0.0
        rooms = own_rooms(attributes.get("schedule"), now.weekday())
        if rooms:
            watch.rooms = rooms
        self._sweep_option(robot)  # remembered while it can be read
        started = bool(attributes.get("started") or attributes.get("paused"))  # a task under way, wherever the robot is

        if raw in ("cleaning", "returning"):
            watch.stuck = False
        elif raw not in BUSY and raw != "error" and not started:
            # At home with nothing pending: the run is over.
            watch.rescued = watch.cleared = False
            watch.resumes = 0
            await self._forget_stale_warning(robot, watch)
            await self._refilled(robot, watch, now)

        quiet = is_quiet(quiet_hours(attributes.get("dnd")), now.time())
        if raw in ("paused", "error") and not quiet and await self._unstick(robot, watch, vacuum):
            return
        if not started and not quiet:  # between two stretches of a clean the robot sits at its base for a moment
            await self._duty(robot, watch, now, raw, attributes)

    async def _duty(self, robot: Vacuum, watch: Watch, now: datetime, raw: str, attributes: dict[str, Any]) -> None:
        """Today's clean: send the robot out when its time has passed and it has not cleaned."""
        day = watch.day
        if day.done or now < self.due(attributes, now) or now.time() >= LAST_TIME:
            return
        if raw in BUSY:  # out, or paused and being looked at by _unstick
            return
        if day.attempts >= ATTEMPTS or self.clock() - day.last_attempt < RETRY_SECONDS:
            return
        cleaned = await self._cleaned_today(robot, now)
        if cleaned is None:
            return
        if cleaned >= DONE_SECONDS:
            day.done = True
            return
        battery = self._state(robot.roles.get("battery"))
        with contextlib.suppress(ValueError):
            if battery is not None and float(battery) < MIN_BATTERY:
                return  # charging: it goes out when it has enough
        await self._launch(robot, watch)

    async def _cleaned_today(self, robot: Vacuum, now: datetime) -> float | None:
        """Seconds cleaning since midnight; None when Home Assistant cannot say."""
        midnight = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
        try:
            hours = (self.clock() - midnight) / 3600 + 0.05
            changes = (await self.history([robot.entity], hours)).get(robot.entity, [])
        except Exception as error:  # noqa: BLE001 - without history, only a robot still since yesterday is known
            log.warning("Robot keeper: no history for %s: %s", robot.name, error)
            changed = _timestamp((self.states().get(robot.entity) or {}).get("lc"))
            return 0.0 if changed is not None and changed < midnight else None
        return cleaned_seconds(changes, midnight, self.clock())

    # -- sending it out -----------------------------------------------------------

    async def _launch(self, robot: Vacuum, watch: Watch) -> None:
        day = watch.day
        day.attempts += 1
        day.last_attempt = self.clock()
        can_sweep = self._sweep_option(robot) is not None
        problems = self.problems(robot)
        dry = can_sweep and self._blocked(problems)
        log.info("Robot keeper: %s has not cleaned today: sending it out%s", robot.name, " (sweeping)" if dry else "")
        started = await self._go(robot, watch, dry, watch.rooms)
        if not started and not dry and can_sweep and self._blocked(self.problems(robot)):
            problems = self.problems(robot)
            dry = True
            log.info("Robot keeper: %s complains about water: sending it out to sweep only", robot.name)
            started = await self._go(robot, watch, True, watch.rooms)
        if started:
            # A mode still waiting for water to be put back means this clean swept only, too.
            day.done, day.dry, day.failed = True, dry or bool(watch.restore), ""
            watch.rescued = dry
            if dry:
                await self._went_dry(robot, watch, problems)
            return
        day.failed = self._error(robot) or "no_start"
        log.warning("Robot keeper: %s did not start (%s), attempt %d", robot.name, day.failed, day.attempts)
        if day.attempts >= ATTEMPTS:
            why = "" if day.failed == "no_start" else self.texts["why"].format(error=day.failed.replace("_", " "))
            await self._tell(robot, watch, "failed", self.texts["failed"].format(n=day.attempts, why=why))

    async def _go(self, robot: Vacuum, watch: Watch, dry: bool, rooms: list[int]) -> bool:
        """Start a clean from whatever state the robot is in; True when it is cleaning and stays at it."""
        target = {"entity_id": [robot.entity]}
        vacuum = self.states().get(robot.entity) or {}
        if self._error(robot) or vacuum.get("s") == "error":
            await self._clear_warning(robot)
        vacuum = self.states().get(robot.entity) or {}
        if vacuum.get("s") in ("paused", "error") or (vacuum.get("a") or {}).get("paused"):
            # A task left half way: a new one does not start over it.
            await self._call("vacuum", "stop", target, {})
            await self.sleep(STOP_SECONDS)
        if dry and not await self._sweep_only(robot, watch):
            return False
        service = robot.rooms_service
        if rooms and service:
            await self._call(service[0], service[1], target, {"segments": rooms})
        else:
            await self._call("vacuum", "start", target, {})
        return await self._cleaning(robot)

    async def _clear_warning(self, robot: Vacuum) -> None:
        """Press the robot's "clear warning", there only while it has one (a button never pressed is "unknown")."""
        button = f"button.{robot.id}_clear_warning"
        if (self.states().get(button) or {}).get("s") not in (None, "unavailable"):
            await self._call("button", "press", {"entity_id": [button]}, {})
            await self.sleep(POLL_SECONDS)

    async def _cleaning(self, robot: Vacuum) -> bool:
        deadline = self.clock() + VERIFY_SECONDS
        since: float | None = None
        while self.clock() < deadline:
            await self.sleep(POLL_SECONDS)
            raw = (self.states().get(robot.entity) or {}).get("s")
            if raw == "cleaning":
                since = since or self.clock()
                if self.clock() - since >= SETTLE_SECONDS:
                    return True
                continue
            since = None
            if raw in ("paused", "error") and self._blocked(self.problems(robot)):
                return False
        return False

    async def _sweep_only(self, robot: Vacuum, watch: Watch) -> bool:
        """Set the cleaning mode to sweeping, remembering the one to put back."""
        select, option = robot.roles.get("mode"), self._sweep_option(robot)
        if not select or not option:
            return False
        deadline = self.clock() + MODE_SECONDS
        while self._state(select) is None and self.clock() < deadline:
            await self.sleep(POLL_SECONDS)
        current = self._state(select)
        if current is None:
            log.warning("Robot keeper: %s does not let its cleaning mode be changed", robot.name)
            return False
        if current != option:
            watch.restore = watch.restore or current
            if not await self._call("select", "select_option", {"entity_id": [select]}, {"option": option}):
                return False
            await self.sleep(POLL_SECONDS)
        return True

    async def _refilled(self, robot: Vacuum, watch: Watch, now: datetime) -> None:
        """Back to mopping once the tanks are fine. A mode somebody chose meanwhile is theirs.

        Fine means nothing to complain about and a tank that changed since (taken out and put
        back, or no longer low). A robot whose tanks say nothing gets its mopping back the next
        day: if it is still dry it will complain again, and sweep again.
        """
        if not watch.thirsty and not watch.restore:
            return
        if self.problems(robot):
            return
        if watch.thirsty:
            touched = [_timestamp((self.states().get(tank) or {}).get("lc")) or 0.0 for tank in robot.station]
            next_day = datetime.fromtimestamp(watch.thirsty_since, now.tzinfo).date() != now.date()
            if not next_day and max(touched, default=0.0) <= watch.thirsty_since:
                return
        select = robot.roles.get("mode")
        current = self._state(select)
        if watch.restore and current is None:
            return  # hidden for now: when it shows
        watch.thirsty, watch.thirsty_since = "", 0.0
        if not watch.restore:
            return
        if current != self._sweep_option(robot):
            watch.restore = ""
            return
        log.info("Robot keeper: %s can mop again: back to %s", robot.name, watch.restore)
        if await self._call("select", "select_option", {"entity_id": [select or ""]}, {"option": watch.restore}):
            watch.restore = ""

    # -- a run that stopped half way ----------------------------------------------

    async def _unstick(self, robot: Vacuum, watch: Watch, vacuum: dict[str, Any]) -> bool:
        """A robot paused or in error: do what gets it going again. True when something was done."""
        target = {"entity_id": [robot.entity]}
        attributes = vacuum.get("a") or {}
        changed = _timestamp(vacuum.get("lc"))
        stopped_for = self.clock() - changed if changed is not None else 0.0
        problems = self.problems(robot)

        complaining = self._blocked(problems) and stopped_for >= COMPLAINT_SECONDS
        if complaining and not watch.rescued and self._sweep_option(robot):
            # It left and stopped over its water: the same rooms, without mopping.
            watch.rescued = True
            done = set(attributes.get("completed_segments") or [])
            queued = attributes.get("active_segments") or []
            rooms = [room for room in queued if isinstance(room, int) and room not in done]
            log.info("Robot keeper: %s stopped over its water: sending it out to sweep only", robot.name)
            if await self._go(robot, watch, True, rooms or watch.rooms):
                watch.day.dry = True
                await self._went_dry(robot, watch, problems)
            return True

        # Paused long enough to be told to go on, and not told a moment ago.
        waited = stopped_for >= PAUSE_SECONDS and self.clock() - watch.last_resume >= PAUSE_SECONDS
        if stopped_for >= STALE_SECONDS or (waited and watch.resumes >= RESUMES):
            # Nothing got it going: the task is over, so the next clean can start.
            log.info("Robot keeper: %s was left half way for too long: sending it home", robot.name)
            await self._call("vacuum", "stop", target, {})
            await self.sleep(STOP_SECONDS)
            await self._call("vacuum", "return_to_base", target, {})
            watch.stuck = True
            watch.resumes = 0
            await self._tell(robot, watch, "stuck", self.texts["stuck"])
            return True

        failing = vacuum.get("s") == "error" or (self._error(robot) is not None and not self._blocked(problems))
        if failing:
            if stopped_for >= ERROR_SECONDS and not watch.cleared:
                watch.cleared = True
                await self._clear_warning(robot)
                await self._call("vacuum", "start", target, {})
                return True
            return False

        if waited and watch.resumes < RESUMES:
            watch.resumes += 1
            watch.last_resume = self.clock()
            log.info("Robot keeper: %s has been paused for %d min: telling it to go on", robot.name, stopped_for // 60)
            await self._call("vacuum", "start", target, {})
            return True
        return False

    # -- telling ------------------------------------------------------------------

    async def _call(self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]) -> bool:
        try:
            await self.call_service(domain, service, target, data)
        except Exception as error:  # noqa: BLE001 - a refused call is a failed step, not a dead keeper
            log.warning("Robot keeper: %s.%s failed: %s", domain, service, error)
            return False
        return True

    async def _tell(self, robot: Vacuum, watch: Watch, kind: str, message: str) -> None:
        """Tell the phones, once a day for each kind of news."""
        if kind in watch.day.told:
            return
        watch.day.told.append(kind)
        try:
            await self.notify(self.texts[f"{kind}_title"].format(name=robot.name), message)
        except Exception as error:  # noqa: BLE001 - a notification must not stop the keeper
            log.warning("Robot keeper: could not notify: %s", error)

    async def _went_dry(self, robot: Vacuum, watch: Watch, problems: set[str]) -> None:
        """It went out to sweep only: remember why, and tell the phones."""
        kind = "no_water" if "no_water" in problems or "dirty_tank" not in problems else "dirty_tank"
        watch.thirsty, watch.thirsty_since = kind, self.clock()
        await self._tell(robot, watch, "dry", self.texts[kind])

    async def _tell_offline(self, robot: Vacuum, watch: Watch, now: datetime) -> None:
        late = not watch.day.done and now >= self.due({}, now) and now.time() < LAST_TIME
        if late and self.clock() - watch.offline_since >= OFFLINE_SECONDS:
            await self._tell(robot, watch, "offline", self.texts["offline"])

    def notices(self, robot: Vacuum, watch: Watch, now: datetime) -> list[dict[str, Any]]:
        """What needs somebody, most pressing first: each one counts on the Casa tab."""
        found: list[dict[str, Any]] = []
        if watch.offline_since:
            if self.clock() - watch.offline_since >= OFFLINE_SECONDS:
                found.append({"kind": "offline"})
            return found
        vacuum = self.states().get(robot.entity) or {}
        problems = self.problems(robot)
        error = self._error(robot)
        if vacuum.get("s") == "error" or (error and not self._blocked(problems)):
            found.append({"kind": "error", "detail": error or "error"})
        if watch.thirsty:
            problems = (problems | {watch.thirsty}) - ({"low_water"} if watch.thirsty == "no_water" else set())
        for kind in ("no_water", "dirty_tank", "low_water"):
            if kind in problems:
                found.append({"kind": kind, "dry": watch.day.dry})
        if watch.stuck:
            found.append({"kind": "stuck"})
        day = watch.day
        late = now >= self.due(vacuum.get("a") or {}, now)
        if not day.done and late and (day.attempts >= ATTEMPTS or (day.attempts and now.time() >= LAST_TIME)):
            found.append({"kind": "not_started"})
        return found

    def describe(self) -> dict[str, Any]:
        """For the page, by robot: when today's clean is due while it is pending, and the notices."""
        now = self._now()
        described: dict[str, Any] = {}
        for robot in self._robots():
            watch = self.watches.get(robot.id) or Watch()
            attributes = (self.states().get(robot.entity) or {}).get("a") or {}
            today = watch.day if watch.day.date == now.date().isoformat() else Day()
            due = self.due(attributes, now)
            pending = not today.done and now.time() < LAST_TIME and today.attempts < ATTEMPTS
            described[robot.id] = {
                "due": round(due.timestamp()) if pending else None,
                "done": today.done,
                "dry": today.dry,
                "notices": self.notices(robot, watch, now),
            }
        return described

    def _publish(self) -> None:
        described = self.describe()
        if described != self._described:
            self._described = described
            self.broadcast({"type": "robot_keeper", "robot_keeper": described})
        self._save()

    # -- memory -------------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.warning("Could not read %s: %s", self.path, error)
            return
        if isinstance(raw, dict):
            self.watches = {str(robot): _watch(entry) for robot, entry in raw.items()}

    def _save(self) -> None:
        if self.path is None:
            return
        text = json.dumps({robot: asdict(watch) for robot, watch in self.watches.items()}, ensure_ascii=False, indent=1)
        if text == self._saved:
            return
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(text)
        temporary.replace(self.path)
        self._saved = text


# -- wiring -----------------------------------------------------------------------------

KEEPER: web.AppKey[Keeper | None] = web.AppKey("robot_keeper")


def create(
    hub: Any,
    path: Path | None,
    *,
    notify: list[str],
    language: str | None = None,
    work_time: str | None = None,
    free_time: str | None = None,
) -> Keeper:
    """The keeper of this house's robots."""

    async def tell(title: str, message: str) -> None:
        for name in notify:
            data = {"title": title, "message": message, "data": {"push": {"interruption-level": "time-sensitive"}}}
            await hub.call_service("notify", name.removeprefix("notify."), {}, data)

    return Keeper(
        lambda: hub.states,
        lambda: hub.entities,
        hub.call_service,
        hub.state_changes,
        tell,
        broadcast=hub.broadcast,
        ready=lambda: bool(hub.connected),
        zone=lambda: ZoneInfo(hub.home.get("time_zone") or "UTC"),
        work_time=parse_time(work_time) or WORK_TIME,
        free_time=parse_time(free_time) or FREE_TIME,
        path=path,
        language=language or str(hub.home.get("language") or "es"),
    )


def setup(app: web.Application, keeper: Keeper | None) -> None:
    """Run the keeper while the app runs, and let `/api/robot/keeper` say what it sees and remembers."""
    app[KEEPER] = keeper
    tasks: list[asyncio.Task[None]] = []

    async def status(_request: web.Request) -> web.Response:
        if keeper is None:
            return web.json_response({"enabled": False})
        return web.json_response(
            {
                "enabled": True,
                "work_time": keeper.work_time.strftime("%H:%M"),
                "free_time": keeper.free_time.strftime("%H:%M"),
                "free_day": keeper._free_day(keeper._now()),  # noqa: SLF001
                "robots": keeper.describe(),
                "memory": {robot: asdict(watch) for robot, watch in keeper.watches.items()},
            }
        )

    async def start(_app: web.Application) -> None:
        if keeper is not None:
            tasks.append(asyncio.create_task(keeper.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()

    app.router.add_get("/api/robot/keeper", status)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
