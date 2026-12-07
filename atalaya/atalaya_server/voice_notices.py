"""Spoken notices: the house says out loud, where somebody is, that something is about to end.

For now the washer: a few minutes before it ends ("La lavadora acaba en 5 minutos")
and once it has ended ("La lavadora ha terminado"). Each notice is said only in the
rooms where a presence sensor clearly sees somebody, through that room's speaker:
the HomePod (or any speaker the intercom uses, announce.py), or an Alexa through its
"speak" notify entity when the room has nothing else.

"Clearly" means a presence sensor, the mmWave kind that sees somebody sitting still
(an Aqara FP300/FP400, an FP2, an Everything Presence...): a binary sensor of class
occupancy or presence in an area, not a motion sensor, on for a few seconds. A
motion sensor only says somebody went by. With nobody seen anywhere a notice waits:
the one before the end until the end, the one at the end for a few hours, and it is
said when somebody comes into a room with a speaker ("La lavadora terminó hace 20
minutos"). Nothing is said at night: a notice still waiting is said in the morning
if it has not expired.

Everything it touches is passed in, so tests need no house.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field
from datetime import datetime, tzinfo
from datetime import time as clock_time
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp import web

from .appliances import Appliance, find_appliances, status
from .hub import log

CHECK_SECONDS = 10
KINDS = ("washer",)  # what is watched; the dishwasher, the oven... can join later
LEAD_MINUTES = 5  # the notice before the end comes this long before it
LONG_ENOUGH_MINUTES = 10  # a "cycle" shorter than this was somebody pressing buttons
DONE_KEEP_SECONDS = 3 * 3600  # how long the notice of the end waits for somebody
STEADY_SECONDS = 8  # somebody seen this long is somebody there, not a blip
QUIET_FROM, QUIET_UNTIL = clock_time(23, 0), clock_time(8, 0)
VOLUME = 0.45
LATE_MINUTES = 3  # a notice of the end said later than this says how long ago
# The states an appliance is in once its cycle has ended (LG ThinQ, Home Connect).
ENDED = frozenset({"end", "finished", "power_off", "off", "ready", "inactive", "initial", "sleep", "standby"})
# A sensor of somebody's presence, not of movement.
PRESENCE_CLASSES = frozenset({"occupancy", "presence"})
ALEXA = frozenset({"alexa_devices", "alexa_media"})
MOTION_MODEL = re.compile(r"motion|pir|door|contact", re.IGNORECASE)

TEXTS = {
    "es": {
        "soon": "{name} acaba en {n} minutos.",
        "soon_one": "{name} acaba en un minuto.",
        "done": "{name} ha terminado.",
        "done_late": "{name} terminó hace {n} minutos.",
        "names": {"washer": "La lavadora", "dishwasher": "El lavavajillas", "oven": "El horno", "dryer": "La secadora"},
    },
    "en": {
        "soon": "The {name} ends in {n} minutes.",
        "soon_one": "The {name} ends in a minute.",
        "done": "The {name} has finished.",
        "done_late": "The {name} finished {n} minutes ago.",
        "names": {"washer": "washer", "dishwasher": "dishwasher", "oven": "oven", "dryer": "dryer"},
    },
}


@dataclass
class Cycle:
    """What one appliance is up to, as far as its notices go."""

    running: bool = False
    since: float = 0.0  # when it started running
    ends_at: float = 0.0  # when it said it would end
    told_soon: bool = False
    saw_end: bool = False  # it said "end"/"finished" before it went quiet


@dataclass
class Notice:
    appliance: str
    kind: str  # "soon" or "done"
    at: float  # when it was made: for "done", when the cycle ended
    until: float  # it is not said after this
    ends_at: float = 0.0  # for "soon": when the cycle ends, so it says how long is left when said


@dataclass
class Memory:
    cycles: dict[str, Cycle] = field(default_factory=dict)
    waiting: list[Notice] = field(default_factory=list)


def is_presence_sensor(entity_id: str, entity: dict[str, Any], state: dict[str, Any]) -> bool:
    """A binary sensor that sees somebody being there (mmWave), not one that sees movement."""
    if not entity_id.startswith("binary_sensor.") or not entity.get("area"):
        return False
    if (state.get("a") or {}).get("device_class") not in PRESENCE_CLASSES:
        return False
    return not MOTION_MODEL.search(str(entity.get("model") or ""))


def occupied_areas(entities: dict[str, dict[str, Any]], states: dict[str, dict[str, Any]]) -> set[str]:
    """The areas where a presence sensor sees somebody now."""
    return {
        entity["area"]
        for entity_id, entity in entities.items()
        if is_presence_sensor(entity_id, entity, states.get(entity_id) or {})
        and (states.get(entity_id) or {}).get("s") == "on"
    }


def is_quiet(now: clock_time, start: clock_time = QUIET_FROM, end: clock_time = QUIET_UNTIL) -> bool:
    return now >= start or now < end if start > end else start <= now < end


class VoiceNotices:
    def __init__(
        self,
        appliances: Callable[[], list[Appliance]],
        states: Callable[[], dict[str, dict[str, Any]]],
        present: Callable[[], set[str]],
        rooms: Callable[[], set[str]],
        say: Callable[[set[str], str], Awaitable[None]],
        *,
        language: str | None = None,
        clock: Callable[[], float] = time.time,
        zone: Callable[[], tzinfo] = lambda: ZoneInfo("UTC"),
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        ready: Callable[[], bool] = lambda: True,
        path: Path | None = None,
    ) -> None:
        self.appliances = appliances
        self.states = states
        self.present = present  # the areas where somebody is seen now
        self.rooms = rooms  # the areas it can speak in
        self.say = say
        self.texts = TEXTS.get(language or "es", TEXTS["es"])
        self.clock = clock
        self.zone = zone
        self.sleep = sleep
        self.ready = ready
        self.path = path
        self.memory = Memory()
        self.seen_since: dict[str, float] = {}  # area -> since when somebody is seen there
        self.said: list[dict[str, Any]] = []  # the last notices said, for the status page
        self._saved = ""
        self._load()

    # -- the appliances -------------------------------------------------------------

    def watch(self) -> None:
        """Follow each appliance's cycle and make its notices."""
        now = self.clock()
        states = self.states()
        for appliance in self.appliances():
            if appliance.kind not in KINDS:
                continue
            info = status(appliance, states, datetime.fromtimestamp(now, self.zone()))
            cycle = self.memory.cycles.setdefault(appliance.id, Cycle())
            left = info.get("remaining_minutes")
            if info["running"]:
                if not cycle.running:
                    cycle.running, cycle.since, cycle.told_soon, cycle.saw_end = True, now, False, False
                    self._drop(appliance.id)  # a new wash: the last one's notice is old news
                if left is not None:
                    cycle.ends_at = now + left * 60
                if left is not None and 0 < left <= LEAD_MINUTES and not cycle.told_soon:
                    cycle.told_soon = True
                    self._wait(Notice(appliance.id, "soon", now, cycle.ends_at, cycle.ends_at))
                continue
            if info["state"] in ("end", "finished"):
                cycle.saw_end = True
            # Paused, an error, scheduled: still the same cycle. Ended: tell it, unless it was stopped.
            if cycle.running and info["state"] in ENDED:
                cycle.running = False
                near_end = bool(cycle.ends_at) and cycle.ends_at - now <= LONG_ENOUGH_MINUTES * 60
                long_enough = now - cycle.since >= LONG_ENOUGH_MINUTES * 60
                if cycle.saw_end or (near_end and long_enough):
                    ended = min(now, cycle.ends_at) if cycle.ends_at else now  # Atalaya may have been away
                    self._drop(appliance.id)
                    self._wait(Notice(appliance.id, "done", ended, ended + DONE_KEEP_SECONDS))

    def _wait(self, notice: Notice) -> None:
        log.info("Voice notices: %s %s, waiting for somebody to hear it", notice.appliance, notice.kind)
        self.memory.waiting.append(notice)

    def _drop(self, appliance: str) -> None:
        self.memory.waiting = [notice for notice in self.memory.waiting if notice.appliance != appliance]

    # -- the people ---------------------------------------------------------------

    def listeners(self) -> set[str]:
        """The rooms with a speaker where somebody has been seen for a few seconds."""
        now = self.clock()
        present = self.present()
        self.seen_since = {area: self.seen_since.get(area, now) for area in present}
        return {area for area, since in self.seen_since.items() if now - since >= STEADY_SECONDS} & self.rooms()

    def text(self, notice: Notice) -> str | None:
        appliance = next((item for item in self.appliances() if item.id == notice.appliance), None)
        if appliance is None:
            return None
        name = self.texts["names"].get(appliance.kind) or appliance.name
        now = self.clock()
        if notice.kind == "soon":
            left = max(1, round((notice.ends_at - now) / 60))
            return self.texts["soon_one" if left == 1 else "soon"].format(name=name, n=left)
        late = round((now - notice.at) / 60)
        if late >= LATE_MINUTES:
            return self.texts["done_late"].format(name=name, n=late)
        return self.texts["done"].format(name=name)

    async def tell(self) -> None:
        """Say what is waiting, where somebody can hear it; forget what expired."""
        now = self.clock()
        self.memory.waiting = [notice for notice in self.memory.waiting if notice.until > now]
        rooms = self.listeners()
        if not self.memory.waiting or not rooms:
            return
        if is_quiet(datetime.fromtimestamp(now, self.zone()).time()):
            return
        waiting, self.memory.waiting = self.memory.waiting, []
        for notice in waiting:
            text = self.text(notice)
            if not text:
                continue
            log.info("Voice notices: saying %r in %s", text, ", ".join(sorted(rooms)))
            try:
                await self.say(rooms, text)
            except Exception as error:  # noqa: BLE001 - a speaker that failed must not stop the notices
                log.warning("Voice notices: could not say %r: %s", text, error)
                continue
            self.said = [*self.said, {"at": round(now), "text": text, "rooms": sorted(rooms)}][-10:]

    async def check(self) -> None:
        if not self.ready():
            return
        self.watch()
        await self.tell()
        self._save()

    async def run(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001 - the notices outlive whatever they did not foresee
                log.exception("Voice notices: check failed")
            await self.sleep(CHECK_SECONDS)

    def describe(self) -> dict[str, Any]:
        return {
            "watching": [item.id for item in self.appliances() if item.kind in KINDS],
            "present": sorted(self.present()),
            "rooms": sorted(self.rooms()),
            "waiting": [asdict(notice) for notice in self.memory.waiting],
            "said": self.said,
        }

    # -- memory: a restart in the middle of a wash still tells its end ----------------

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text())
            self.memory = Memory(
                cycles={key: Cycle(**value) for key, value in (raw.get("cycles") or {}).items()},
                waiting=[Notice(**value) for value in raw.get("waiting") or []],
            )
        except (OSError, ValueError, TypeError) as error:
            log.warning("Could not read %s: %s", self.path, error)

    def _save(self) -> None:
        if self.path is None:
            return
        text = json.dumps(asdict(self.memory), ensure_ascii=False, indent=1)
        if text == self._saved:
            return
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(text)
        temporary.replace(self.path)
        self._saved = text


# -- wiring -----------------------------------------------------------------------------

NOTICES: web.AppKey[VoiceNotices | None] = web.AppKey("voice_notices")


def alexa_voices(hub: Any) -> dict[str, str]:
    """The Alexas that can speak, by area: area id -> its notify entity that speaks."""
    found: dict[str, str] = {}
    for entity_id, entity in sorted(hub.entities.items()):
        speaks = entity_id.startswith("notify.") and entity_id.endswith("_speak") and entity_id in hub.states
        if speaks and entity.get("area") and entity.get("platform") in ALEXA:
            found.setdefault(entity["area"], entity_id)
    return found


def create(hub: Any, announcer: Any, path: Path | None, *, language: str | None = None) -> VoiceNotices:
    """The notices of this house: its appliances, its presence sensors, its speakers."""

    def speakers() -> dict[str, str]:
        """Area -> the intercom's speaker, leaving out an Alexa (it does not play what it is sent)."""
        return {
            area: entity_id
            for area, entity_id in announcer.speakers().items()
            if (hub.entities.get(entity_id) or {}).get("platform") not in ALEXA
        }

    def rooms() -> set[str]:
        return set(speakers()) | set(alexa_voices(hub))

    async def say(areas: set[str], text: str) -> None:
        players = speakers()
        through_speaker = sorted(area for area in areas if area in players)
        if through_speaker:
            plan = await announcer.plan(through_speaker, text, None, VOLUME)
            announcer.start(plan, "voice notices")
        alexas = alexa_voices(hub)
        for area in sorted(areas - set(through_speaker)):
            if area in alexas:
                await hub.call_service("notify", "send_message", {"entity_id": [alexas[area]]}, {"message": text})

    def appliances() -> list[Appliance]:
        return find_appliances(hub.entities, hub.states)

    return VoiceNotices(
        appliances,
        lambda: hub.states,
        lambda: occupied_areas(hub.entities, hub.states),
        rooms,
        say,
        language=language,
        zone=lambda: ZoneInfo(hub.home.get("time_zone") or "UTC"),
        ready=lambda: bool(hub.connected),
        path=path,
    )


def setup(app: web.Application, notices: VoiceNotices | None) -> None:
    """Run the notices while the app runs, and let `/api/voice-notices` say what they see."""
    app[NOTICES] = notices
    tasks: list[asyncio.Task[None]] = []

    async def describe(_request: web.Request) -> web.Response:
        if notices is None:
            return web.json_response({"enabled": False})
        return web.json_response({"enabled": True, **notices.describe()})

    async def start(_app: web.Application) -> None:
        if notices is not None:
            tasks.append(asyncio.create_task(notices.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()

    app.router.add_get("/api/voice-notices", describe)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
