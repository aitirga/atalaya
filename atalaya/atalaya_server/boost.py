"""A push: a room's climate at full power for an hour, then back to how it was.

In winter (or when the room is cold) every unit in the room that can heat goes
to heat at its highest set point with the fan at its strongest; in summer (or
when the room is warm) every unit that can cool goes to cool at its lowest. The
season follows the same rule as Home Assistant's "Clima · controlador": the
mode helper first (Invierno, Verano), then the month (November to March is
winter, June to September summer), and in April, May and October the room
itself decides.

When the hour is up each unit is put back as it was, unless somebody changed it
in the meantime (then it is left alone). The pushes are kept in a file, so a
restart of the app does not leave a unit running flat out.

The controller drives the boiler's thermostat and the living room's air
conditioner on its own, every ten minutes. While either is pushed it is kept
away with its pause (`input_datetime.clima_pausa_hasta`), and "Clima · pausa
por cambio manual" is told the push's set point first, so it does not take the
push for a change by hand. At the end the pause is lifted, unless somebody
changed something by hand during the push and renewed it, and the controller
takes over again at once: lifting the pause is one of its triggers.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiohttp import web

from .hub import Hub, HubError, log

DURATION = 3600
SETTLE_SECONDS = 3.0  # some air conditioners ignore a set point sent right after a change of mode
RETRY_SECONDS = 60
GIVE_UP_SECONDS = 24 * 3600  # a push that could not be undone for a day is forgotten
HEAT, COOL = "heat", "cool"
WINTER_MONTHS = frozenset({11, 12, 1, 2, 3})
SUMMER_MONTHS = frozenset({6, 7, 8, 9})
# The strongest fan first; "auto" is never the strongest.
STRONG_FANS = ("turbo", "boost", "powerful", "max", "highest", "strong", "very_high", "high")
DOWN = frozenset({"unavailable", "unknown"})

# The helpers of "Clima · controlador" and "Clima · pausa por cambio manual" in Home Assistant.
MODE = "input_select.clima_modo"
COMFORT_WINTER = "input_number.clima_confort_invierno"
COMFORT_SUMMER = "input_number.clima_confort_verano"
PAUSE = "input_datetime.clima_pausa_hasta"
CONTROLLED = frozenset({"climate.calefaccion", "climate.aire_salon"})  # what the controller drives
LAST_SET_POINT = {"climate.calefaccion": "input_number.clima_ultima_consigna_tado"}
SET_BY_SYSTEM = {"climate.aire_salon": "input_boolean.clima_aire_salon_puesto_por_el_sistema"}
PAUSE_RENEWAL = 2 * 3600  # how long "pausa por cambio manual" pauses for
PAUSE_SLACK = 300


class BoostError(ValueError):
    """The push cannot be done as asked; the message says why, in the house's language."""


@dataclass
class Boost:
    """One unit pushed: what it was doing before, what the push set, and until when."""

    mode: str
    target: float
    fan: str | None
    started: float
    until: float
    previous: dict[str, Any] = field(default_factory=dict)  # state, temperature, fan_mode
    set_by_system: bool = False  # the controller had switched it on (see SET_BY_SYSTEM)


def _number(state: dict[str, Any] | None) -> float | None:
    if not state or state.get("s") in DOWN:
        return None
    try:
        return float(state["s"])
    except (TypeError, ValueError):
        return None


def season(states: dict[str, dict[str, Any]], temperature: float | None, now: datetime) -> str:
    """Heat or cool, as the controller would see the season, with the room's temperature for the months between."""
    mode = (states.get(MODE) or {}).get("s")
    if mode == "Invierno":
        return HEAT
    if mode == "Verano":
        return COOL
    if now.month in WINTER_MONTHS:
        return HEAT
    if now.month in SUMMER_MONTHS:
        return COOL
    if temperature is None:
        return HEAT
    winter = _number(states.get(COMFORT_WINTER)) or 21.0
    summer = _number(states.get(COMFORT_SUMMER)) or 25.0
    return HEAT if temperature < (winter + summer) / 2 else COOL


def strongest_fan(fan_modes: list[str] | None) -> str | None:
    modes = [str(mode) for mode in fan_modes or []]
    for wanted in STRONG_FANS:
        for mode in modes:
            if mode.lower() == wanted:
                return mode
    return None


class Booster:
    def __init__(self, hub: Hub, path: Path | None = None) -> None:
        self.hub = hub
        self.path = path
        self.settle = SETTLE_SECONDS
        self.boosts: dict[str, Boost] = {}
        self._lock = asyncio.Lock()
        self._wake = asyncio.Event()
        self._tasks: set[asyncio.Task[None]] = set()
        self._load()

    # -- what there is ------------------------------------------------------

    def _area(self, entity_id: str) -> str | None:
        return (self.hub.entities.get(entity_id) or {}).get("area")

    def climates(self, areas: list[str]) -> list[str]:
        """The climate units in these areas that answer."""
        return [
            entity_id
            for entity_id, state in sorted(self.hub.states.items())
            if entity_id.startswith("climate.")
            and self._area(entity_id) in areas
            and state.get("s") not in DOWN
            and not (self.hub.entities.get(entity_id) or {}).get("hidden")
        ]

    def time_zone(self) -> tzinfo:
        try:
            return ZoneInfo(self.hub.home.get("time_zone") or "UTC")
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo("UTC")

    def describe(self) -> dict[str, Any]:
        """For the page: which units are pushed, how, and until when (unix seconds)."""
        return {
            entity_id: {"mode": boost.mode, "until": boost.until, "started": boost.started}
            for entity_id, boost in sorted(self.boosts.items())
        }

    def _areas(self, rooms: Any) -> list[str]:
        known = {area.get("id"): area for area in self.hub.areas if area.get("id")}
        names = {str(area.get("name") or "").casefold(): area_id for area_id, area in known.items()}
        items = [rooms] if isinstance(rooms, str) else rooms
        if not isinstance(items, list) or not items or len(items) > 16:
            raise BoostError("di en qué habitación")
        areas = []
        for item in items:
            area = str(item) if str(item) in known else names.get(str(item).casefold())
            if area is None:
                raise BoostError(f"no hay ninguna habitación llamada {item!r}")
            areas.append(area)
        return areas

    # -- starting and stopping ---------------------------------------------

    async def start(self, rooms: Any, mode: str | None = None, actor: str = "unknown") -> dict[str, Any]:
        """Push every unit of these rooms for an hour; pushing a pushed room starts its hour again."""
        if mode not in (None, HEAT, COOL):
            raise BoostError("el modo es heat o cool")
        areas = self._areas(rooms)
        units = self.climates(areas)
        temperatures = [
            float(t) for e in units if isinstance(t := self.hub.states[e]["a"].get("current_temperature"), (int, float))
        ]
        temperature = sum(temperatures) / len(temperatures) if temperatures else None
        mode = mode or season(self.hub.states, temperature, datetime.now(self.time_zone()))
        able = [e for e in units if mode in (self.hub.states[e]["a"].get("hvac_modes") or [])]
        if not able:
            raise BoostError("en esa habitación no hay nada que pueda " + ("dar calor" if mode == HEAT else "enfriar"))

        now = time.time()
        until = now + DURATION
        async with self._lock:
            for entity_id in able:
                attributes = self.hub.states[entity_id]["a"]
                high, low = attributes.get("max_temp"), attributes.get("min_temp")
                target = float(high if mode == HEAT else low) if (high if mode == HEAT else low) is not None else None
                if target is None:
                    continue
                before = self.boosts.get(entity_id)
                if before is not None:  # again: the same "before", a new hour
                    before.mode, before.target, before.until = mode, target, until
                    before.fan = strongest_fan(attributes.get("fan_modes"))
                    continue
                state = self.hub.states[entity_id]
                flag = SET_BY_SYSTEM.get(entity_id)
                self.boosts[entity_id] = Boost(
                    mode=mode,
                    target=target,
                    fan=strongest_fan(attributes.get("fan_modes")),
                    started=now,
                    until=until,
                    previous={
                        "state": state["s"],
                        "temperature": attributes.get("temperature"),
                        "fan_mode": attributes.get("fan_mode"),
                    },
                    set_by_system=bool(flag and (self.hub.states.get(flag) or {}).get("s") == "on"),
                )
            pushed = [e for e in able if e in self.boosts]
            if not pushed:
                raise BoostError("en esa habitación no hay nada que pueda ir al máximo")
            self._save()
        log.info("%s pushed %s (%s) until %s", actor, ", ".join(pushed), mode, self._clock(until))
        self._changed()
        self._spawn(self._apply(pushed))
        return {"mode": mode, "units": pushed, "until": until, "until_text": self._clock(until)}

    async def stop(self, rooms: Any, actor: str = "unknown") -> dict[str, Any]:
        """End the pushes of these rooms now."""
        areas = self._areas(rooms)
        units = [e for e in self.boosts if self._area(e) in areas]
        if not units:
            return {"stopped": []}
        log.info("%s stopped the push of %s", actor, ", ".join(units))
        await self._finish(units)
        return {"stopped": units}

    async def stop_all(self, actor: str = "unknown") -> list[str]:
        """End every push now (automatic mode)."""
        units = sorted(self.boosts)
        if units:
            log.info("%s stopped every push: %s", actor, ", ".join(units))
            await self._finish(units)
        return units

    # -- the hour ------------------------------------------------------------

    async def run(self) -> None:
        """Undo each push when its hour is up (started with the app, for as long as it runs)."""
        while True:
            now = time.time()
            due = [e for e, boost in self.boosts.items() if boost.until <= now]
            wait = min((boost.until for boost in self.boosts.values()), default=now + RETRY_SECONDS) - now
            if due and self.hub.connected:
                try:
                    await self._finish(due)
                    continue
                except HubError as error:
                    log.warning("could not undo the push of %s yet: %s", ", ".join(due), error)
                    wait = RETRY_SECONDS
            elif due:
                wait = RETRY_SECONDS
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), timeout=min(max(wait, 1), RETRY_SECONDS))

    async def _apply(self, units: list[str]) -> None:
        async with self._lock:
            boosts = {e: self.boosts[e] for e in units if e in self.boosts}
            if any(e in CONTROLLED for e in boosts):
                await self._hold_controller(max(boost.until for boost in boosts.values()))
            for entity_id, boost in boosts.items():
                try:
                    if entity_id in LAST_SET_POINT:
                        await self._tell_controller(LAST_SET_POINT[entity_id], boost.target)
                    await self._set(entity_id, boost.mode, boost.target, boost.fan)
                except HubError as error:
                    log.warning("could not push %s: %s", entity_id, error)

    async def _finish(self, units: list[str]) -> None:
        async with self._lock:
            ended = {e: self.boosts.pop(e) for e in units if e in self.boosts}
            if not ended:
                return
            failed: dict[str, Boost] = {}
            for entity_id, boost in ended.items():
                try:
                    await self._undo(entity_id, boost)
                except HubError:
                    if time.time() - boost.until < GIVE_UP_SECONDS:
                        failed[entity_id] = boost
                    else:
                        log.warning("gave up undoing the push of %s", entity_id)
            if any(e in CONTROLLED for e in ended) and not any(e in CONTROLLED for e in self.boosts):
                await self._release_controller(min(boost.started for boost in ended.values()))
            self.boosts.update(failed)
            self._save()
        self._changed()
        if failed:
            raise HubError(f"could not undo {', '.join(failed)}")

    async def _undo(self, entity_id: str, boost: Boost) -> None:
        state = self.hub.states.get(entity_id)
        if not state or state["s"] in DOWN:
            raise HubError(f"{entity_id} is not answering")
        target = state["a"].get("temperature")
        untouched = state["s"] == boost.mode and isinstance(target, (int, float)) and abs(target - boost.target) < 0.05
        if not untouched:
            log.info("the push of %s ends; it was changed by hand during it, so it stays as it is", entity_id)
            return
        previous = boost.previous
        was = previous.get("state")
        if entity_id in LAST_SET_POINT:
            before = previous.get("temperature") if was == HEAT else 0
            await self._tell_controller(LAST_SET_POINT[entity_id], before or 0)
        if was == "off" or was not in (state["a"].get("hvac_modes") or []):
            await self.hub.call_service("climate", "set_hvac_mode", {"entity_id": [entity_id]}, {"hvac_mode": "off"})
        else:
            await self._set(entity_id, was, previous.get("temperature"), previous.get("fan_mode"))
            flag = SET_BY_SYSTEM.get(entity_id)
            if boost.set_by_system and flag and flag in self.hub.states:
                await self.hub.call_service("input_boolean", "turn_on", {"entity_id": [flag]}, {})
        log.info("the push of %s ended: back to %s", entity_id, was)

    async def _set(self, entity_id: str, mode: str, temperature: Any, fan: str | None) -> None:
        target = {"entity_id": [entity_id]}
        if (self.hub.states.get(entity_id) or {}).get("s") != mode:
            await self.hub.call_service("climate", "set_hvac_mode", target, {"hvac_mode": mode})
            await asyncio.sleep(self.settle)
        if isinstance(temperature, (int, float)):
            await self.hub.call_service("climate", "set_temperature", target, {"temperature": temperature})
        fans = (self.hub.states.get(entity_id) or {}).get("a", {}).get("fan_modes") or []
        if fan and fan in fans:
            try:
                await self.hub.call_service("climate", "set_fan_mode", target, {"fan_mode": fan})
            except HubError as error:
                log.info("could not set the fan of %s: %s", entity_id, error)

    # -- the controller ------------------------------------------------------

    async def _hold_controller(self, until: float) -> None:
        if PAUSE not in self.hub.states:
            return
        if (self._pause_end() or 0) >= until:
            return
        await self._set_pause(until)

    async def _release_controller(self, started: float) -> None:
        """Lift the pause, unless a change by hand renewed it during the push (that pause is somebody's)."""
        end = self._pause_end()
        now = time.time()
        if end is None or end <= now or end > started + PAUSE_RENEWAL + PAUSE_SLACK:
            return
        try:
            await self._set_pause(now)
        except HubError as error:
            log.warning("could not lift the climate pause after a push: %s", error)

    async def _tell_controller(self, helper: str, value: float) -> None:
        if helper not in self.hub.states:
            return
        try:
            await self.hub.call_service("input_number", "set_value", {"entity_id": [helper]}, {"value": value})
        except HubError as error:
            log.info("could not write %s: %s", helper, error)

    def _pause_end(self) -> float | None:
        text = (self.hub.states.get(PAUSE) or {}).get("s") or ""
        try:
            moment = datetime.fromisoformat(text.replace(" ", "T"))
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=self.time_zone())
        return moment.timestamp()

    async def _set_pause(self, when: float) -> None:
        text = datetime.fromtimestamp(when, self.time_zone()).strftime("%Y-%m-%d %H:%M:%S")
        await self.hub.call_service("input_datetime", "set_datetime", {"entity_id": [PAUSE]}, {"datetime": text})

    # -- bookkeeping ---------------------------------------------------------

    def _clock(self, when: float) -> str:
        return datetime.fromtimestamp(when, self.time_zone()).strftime("%H:%M")

    def _changed(self) -> None:
        self._wake.set()
        self.hub.broadcast({"type": "boosts", "boosts": self.describe()})

    def _spawn(self, work: Any) -> None:
        task = asyncio.create_task(work)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
            self.boosts = {str(e): Boost(**value) for e, value in data.items()}
        except (OSError, ValueError, TypeError) as error:
            log.warning("could not read the pushes in %s: %s", self.path, error)

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({e: asdict(b) for e, b in self.boosts.items()}))
            os.chmod(temporary, 0o600)
            temporary.replace(self.path)
        except OSError as error:
            log.warning("could not keep the pushes in %s: %s", self.path, error)


# -- the app ----------------------------------------------------------------------

BOOSTER = web.AppKey("booster", Booster)


def setup(app: web.Application, booster: Booster) -> None:
    """Keep the booster where the page's socket finds it, and run its clock while the app runs."""
    app[BOOSTER] = booster

    clock: list[asyncio.Task[None]] = []

    async def start(_app: web.Application) -> None:
        clock.append(asyncio.create_task(booster.run()))

    async def stop(_app: web.Application) -> None:
        for task in [*clock, *booster._tasks]:
            task.cancel()

    app.on_startup.append(start)
    app.on_cleanup.append(stop)
