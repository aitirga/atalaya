"""Cinema mode: something on the TV and somebody on the sofa, so the room goes dark around the screen.

When the TV of a room shows something (its Apple TV plays, or the TV plays or is on another input)
and the presence radar sees somebody in its «Sofá» zone, both for a little while (not a zap, not
someone walking past), the sofa's light is brought down low and every other light of that room, and
of the areas next to it that light it (the open kitchen, the gallery), is turned off. The terrace,
the bedroom and the study are left alone.

It only dims and turns off: a light that is off stays off, so watching by day changes nothing. It
happens once each time the mode starts: lights turned up again by hand stay as they are. It ends
when the TV goes off or the sofa is empty for a while, and then it may start again.

Home Assistant's «Salón · luz que sigue a las personas» takes Atalaya's orders as a person's: it
keeps these lights as left while somebody is in their zone, and its own cinema mode still lights the
kitchen for a quick trip there. What is going on is at GET /api/cinema.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aiohttp import web

from .appliances import Appliance, find_appliances

log = logging.getLogger("atalaya")

CHECK_SECONDS = 5.0
STEADY_SECONDS = 20.0  # watching and sitting this long: not a zap, not somebody walking past
SOFA_PERCENT = 10  # the sofa's light in the mode («bastante» lower than the 35-75 % of the room's lights)
TRANSITION = 3
TV_OFF_SECONDS = 60.0  # the TV off this long ends the mode (a restart of the TV does not)
SOFA_EMPTY_SECONDS = 600.0  # the sofa empty this long ends it (a trip to the kitchen does not)
NEARBY_AREAS = ("kitchen", "galeria")  # lit together with the TV's room: their lights go off too
TV_ON = frozenset({"on", "playing", "paused", "idle", "buffering"})
SOFA = re.compile(r"\bsofa\b")
OCCUPANCY = frozenset({"occupancy", "presence"})


def fold(text: Any) -> str:
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", plain.lower()).strip()


def _name(entity_id: str, entities: dict[str, Any], states: dict[str, Any]) -> str:
    entry = entities.get(entity_id) or {}
    attributes = (states.get(entity_id) or {}).get("a") or {}
    return fold(f"{entry.get('name') or ''} {attributes.get('friendly_name') or ''}")


def watching(tv: Appliance, states: dict[str, Any]) -> bool:
    """Whether the TV shows something: its box plays, the TV plays, or it is on another input than the box."""
    media = states.get(tv.roles.get("media") or "") or {}
    if media.get("s") not in TV_ON:
        return False
    if media.get("s") == "playing":
        return True
    source = (media.get("a") or {}).get("source")
    box = states.get(tv.roles.get("streamer") or "") or {}
    if tv.streamer_input and source == tv.streamer_input:
        return box.get("s") == "playing"
    if box.get("s") == "playing" and not tv.streamer_input:
        return True
    return bool(source) and fold(source) not in ("live tv", "home dashboard", "home hub")


class Cinema:
    """Watches the TVs and the sofas, and puts the cinema mode on once each time it starts."""

    def __init__(
        self,
        hub: Any,
        appliances: Callable[[], list[Appliance]],
        *,
        nearby: tuple[str, ...] = NEARBY_AREAS,
        path: Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.hub = hub
        self.appliances = appliances
        self.nearby = nearby
        self.path = path
        self.clock = clock
        self.active: dict[str, float] = {}  # TV id -> when its cinema mode started
        self.last: dict[str, Any] | None = None  # what was done the last time
        self._watching: dict[str, float] = {}  # TV id -> watching since
        self._sofa: dict[str, float] = {}  # TV id -> somebody on its sofa since
        self._sofa_seen: dict[str, float] = {}  # TV id -> somebody last seen on its sofa
        self._tv_on: dict[str, float] = {}  # TV id -> the TV last seen on
        self._load()

    # -- the house -------------------------------------------------------------------------------

    def sofa_sensors(self, area: str) -> list[str]:
        """The radar's zones of this room named «Sofá»."""
        entities, states = self.hub.entities, self.hub.states
        return sorted(
            entity_id
            for entity_id, entry in entities.items()
            if entity_id.startswith("binary_sensor.")
            and entry.get("area") == area
            and ((states.get(entity_id) or {}).get("a") or {}).get("device_class") in OCCUPANCY
            and SOFA.search(_name(entity_id, entities, states))
        )

    def lights(self, area: str) -> tuple[str | None, list[str]]:
        """The sofa's light of this room, and the other lights of the room and the areas next to it."""
        entities, states = self.hub.entities, self.hub.states
        sofa, others = None, []
        for entity_id, entry in sorted(entities.items()):
            if not entity_id.startswith("light.") or entity_id not in states or entry.get("hidden"):
                continue
            if ((states[entity_id].get("a") or {}).get("entity_id")) is not None:
                continue  # a group: it holds the sofa's light too
            if entry.get("area") == area and sofa is None and SOFA.search(_name(entity_id, entities, states)):
                sofa = entity_id
            elif entry.get("area") == area or entry.get("area") in self.nearby:
                others.append(entity_id)
        return sofa, others

    # -- the check --------------------------------------------------------------------------------

    async def check(self) -> None:
        if not getattr(self.hub, "connected", True):
            return
        now = self.clock()
        states = self.hub.states
        for tv in self.appliances():
            if tv.kind != "tv" or not tv.roles.get("media") or not tv.area:
                continue
            sensors = self.sofa_sensors(tv.area)
            if not sensors:
                continue
            seeing = watching(tv, states)
            sitting = any((states.get(s) or {}).get("s") == "on" for s in sensors)
            if (states.get(tv.roles["media"]) or {}).get("s") in TV_ON:
                self._tv_on[tv.id] = now
            if sitting:
                self._sofa_seen[tv.id] = now
            for since, now_true in ((self._watching, seeing), (self._sofa, sitting)):
                if now_true:
                    since.setdefault(tv.id, now)
                else:
                    since.pop(tv.id, None)
            if tv.id in self.active:
                self._tv_on.setdefault(tv.id, now)  # after a restart: counted from now
                self._sofa_seen.setdefault(tv.id, now)
                tv_off = now - self._tv_on.get(tv.id, now) >= TV_OFF_SECONDS
                empty = now - self._sofa_seen.get(tv.id, now) >= SOFA_EMPTY_SECONDS
                if tv_off or empty:
                    del self.active[tv.id]
                    self._save()
                    log.info("cinema mode of %s ends: %s", tv.name, "the TV is off" if tv_off else "nobody on the sofa")
                continue
            since_watching, since_sitting = self._watching.get(tv.id), self._sofa.get(tv.id)
            if since_watching is None or since_sitting is None:
                continue
            if now - since_watching >= STEADY_SECONDS and now - since_sitting >= STEADY_SECONDS:
                await self.start(tv, now)

    async def start(self, tv: Appliance, now: float) -> dict[str, Any]:
        """The sofa's light low and the others off, now."""
        self.active[tv.id] = now
        self._save()
        states = self.hub.states
        sofa, others = self.lights(tv.area or "")
        dimmed, turned_off = None, []
        if sofa and (states.get(sofa) or {}).get("s") == "on":
            brightness = ((states[sofa].get("a") or {}).get("brightness")) or 255
            if round(float(brightness) / 2.55) > SOFA_PERCENT + 1:
                await self._call("turn_on", [sofa], {"brightness_pct": SOFA_PERCENT, "transition": TRANSITION})
                dimmed = sofa
        lit = [light for light in others if (states.get(light) or {}).get("s") == "on"]
        if lit:
            await self._call("turn_off", lit, {"transition": TRANSITION})
            turned_off = lit
        self.last = {"tv": tv.id, "at": now, "dimmed": dimmed, "off": turned_off}
        log.info(
            "cinema mode on %s: sofa %s, off %s",
            tv.name,
            f"{dimmed} to {SOFA_PERCENT} %" if dimmed else "left as it was",
            ", ".join(turned_off) or "nothing",
        )
        return self.last

    async def _call(self, service: str, lights: list[str], data: dict[str, Any]) -> None:
        try:
            await self.hub.call_service("light", service, {"entity_id": lights}, data)
        except Exception as error:  # noqa: BLE001 - a light that does not answer must not stop the others
            log.warning("cinema mode could not %s %s: %s", service, ", ".join(lights), error)

    async def run(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001 - the next check tries again
                log.exception("cinema mode check failed")
            await asyncio.sleep(CHECK_SECONDS)

    def describe(self) -> dict[str, Any]:
        states = self.hub.states
        rooms = []
        for tv in self.appliances():
            if tv.kind != "tv" or not tv.area:
                continue
            sensors = self.sofa_sensors(tv.area)
            sofa, others = self.lights(tv.area)
            rooms.append(
                {
                    "tv": tv.id,
                    "area": tv.area,
                    "watching": watching(tv, states),
                    "sofa_sensors": sensors,
                    "sitting": any((states.get(s) or {}).get("s") == "on" for s in sensors),
                    "sofa_light": sofa,
                    "lights_off": others,
                    "active_since": self.active.get(tv.id),
                }
            )
        return {"rooms": rooms, "last": self.last}

    # -- kept across restarts (a restart while watching does not put the mode on again) ------------

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            kept = json.loads(self.path.read_text())
            self.active = {str(k): float(v) for k, v in (kept.get("active") or {}).items()}
            self.last = kept.get("last")
        except (OSError, ValueError, AttributeError) as error:
            log.warning("cinema mode: could not read %s: %s", self.path, error)

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"active": self.active, "last": self.last}))
        temporary.replace(self.path)


# -- wiring --------------------------------------------------------------------------------------

CINEMA: web.AppKey[Cinema | None] = web.AppKey("cinema")


def create(hub: Any, path: Path | None, nearby: tuple[str, ...] = NEARBY_AREAS) -> Cinema:
    return Cinema(hub, lambda: find_appliances(hub.entities, hub.states), nearby=nearby, path=path)


def setup(app: web.Application, cinema: Cinema | None) -> None:
    """Run the cinema mode while the app runs, and let GET /api/cinema say what it sees."""
    app[CINEMA] = cinema
    tasks: list[asyncio.Task[None]] = []

    async def describe(_request: web.Request) -> web.Response:
        if cinema is None:
            return web.json_response({"enabled": False})
        return web.json_response({"enabled": True, **cinema.describe()})

    async def start(_app: web.Application) -> None:
        if cinema is not None:
            tasks.append(asyncio.create_task(cinema.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()

    app.router.add_get("/api/cinema", describe)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
