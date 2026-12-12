"""Cinema mode: something on the TV and somebody on the sofa, so the room goes dark around the screen.

When the TV of a room shows something (its Apple TV plays, or the TV plays or is on another input)
and the presence radar sees somebody in its «Sofá» zone, both for a little while (not a zap, not
someone walking past), the sofa's light is brought down low and every other light of that room, and
of the areas next to it that light it (the open kitchen, the gallery), is turned off. The terrace,
the bedroom and the study are left alone.

It only dims and turns off: a light that is off stays off, so watching by day changes nothing. It
happens once each time the mode starts: lights turned up again by hand stay as they are. Paused for
a moment, the sofa's light comes up a little (to get up, to talk) and goes down again with the
play. It ends when the TV goes off or the sofa is empty for a while, and then it may start again.
It ends too when what was watched is stopped (nothing plays nor is paused for 10 seconds). Then the
lights go back to the house's base: those that Home Assistant's light-follows-people automation
leads are handed back to it (Atalaya's orders are taken out of its memory, and it is run: its usual
brightness for the hour, or off with nobody there), and the others, with somebody still in the
room, come back as they were before (those nobody touched meanwhile). From the page it can be undone
(the lights back) or put on by hand (POST /api/cinema {tv, on, level?}); undone, it waits for the TV
off or the sofa empty before it starts by itself again. `level` is the sofa's light chosen on the page
(holding the button and sliding): the sofa goes to it, on even if it was off, and a mode already on
just moves it there; the pause brings it up from that level.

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
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from aiohttp import web

from .appliances import Appliance, find_appliances
from .assistant_routes import _body
from .light_levels import intensity, scaled

log = logging.getLogger("atalaya")

CHECK_SECONDS = 5.0
STEADY_SECONDS = 20.0  # watching and sitting this long: not a zap, not somebody walking past
SOFA_PERCENT = 20  # the sofa's light in the mode (well below the 35-75 % of the room's lights)
PAUSE_PERCENT = 40  # the sofa's light while what plays is paused: enough to get up
PAUSE_SECONDS = 8.0  # paused this long (not a quick pause and play)
NEAR_PERCENT = 4  # a light within this of what the mode left is still as it left it (not changed by hand)
TRANSITION = 2
MIN_LEVEL, MAX_LEVEL = 1, 100  # the sofa's light chosen by hand, in %
PAUSE_ABOVE = 15  # paused, a sofa's light chosen by hand comes up this much
TV_OFF_SECONDS = 10.0  # the TV off this long ends the mode
ENDED_SECONDS = 10.0  # nothing playing nor paused this long (stopped, back to the menu): it has ended
FOLLOWER_SECONDS = 3600.0  # how long the automation that follows people with the light is remembered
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
        # TV id -> {since, sofa, before: {light: brightness 0-255 before the mode}, paused}
        self.active: dict[str, dict[str, Any]] = {}
        self.held: set[str] = (
            set()
        )  # TVs whose mode was undone by hand: not again until the TV is off or the sofa empty
        self.last: dict[str, Any] | None = None  # what was done the last time
        self.on_change: Callable[[], None] | None = None
        # Gives lights back to the automation that leads them, and says which it took (see create()).
        self.handback: Callable[[list[str]], Awaitable[list[str]]] | None = None
        self._watching: dict[str, float] = {}  # TV id -> watching since
        self._sofa: dict[str, float] = {}  # TV id -> somebody on its sofa since
        self._sofa_seen: dict[str, float] = {}  # TV id -> somebody last seen on its sofa
        self._tv_on: dict[str, float] = {}  # TV id -> the TV last seen on
        self._paused: dict[str, float] = {}  # TV id -> its box paused since
        self._busy: dict[str, float] = {}  # TV id -> something last seen playing or paused on it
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

    def room_occupied(self, area: str) -> bool:
        entities, states = self.hub.entities, self.hub.states
        return any(
            (states.get(entity_id) or {}).get("s") == "on"
            for entity_id, entry in entities.items()
            if entity_id.startswith("binary_sensor.")
            and entry.get("area") == area
            and ((states.get(entity_id) or {}).get("a") or {}).get("device_class") in OCCUPANCY
        )

    def _sofa_percent(self) -> int:
        """The sofa's light in the mode, at the automatic lights' intensity."""
        return scaled(SOFA_PERCENT, intensity(self.hub.states))

    def _pause_percent(self, level: int | None = None) -> int:
        """The sofa's light while paused: the house's, or a little above a level chosen by hand."""
        base = scaled(PAUSE_PERCENT, intensity(self.hub.states))
        return base if level is None else min(100, max(base, level + PAUSE_ABOVE))

    def _level(self, mode: dict[str, Any]) -> int:
        """The sofa's light in this mode: chosen by hand, or the house's."""
        chosen = mode.get("level")
        return int(chosen) if isinstance(chosen, int) else self._sofa_percent()

    def _percent(self, light: str | None) -> int | None:
        state = self.hub.states.get(light or "") or {}
        if state.get("s") != "on":
            return None
        return round(float((state.get("a") or {}).get("brightness") or 255) / 2.55)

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
            paused = (states.get(tv.roles.get("streamer") or "") or {}).get("s") == "paused"
            if seeing or paused:
                self._busy[tv.id] = now
            if (states.get(tv.roles["media"]) or {}).get("s") in TV_ON:
                self._tv_on[tv.id] = now
            if sitting:
                self._sofa_seen[tv.id] = now
            for since, now_true in ((self._watching, seeing), (self._sofa, sitting), (self._paused, paused)):
                if now_true:
                    since.setdefault(tv.id, now)
                else:
                    since.pop(tv.id, None)
            if tv.id in self.active or tv.id in self.held:
                self._tv_on.setdefault(tv.id, now)  # after a restart: counted from now
                self._sofa_seen.setdefault(tv.id, now)
                self._busy.setdefault(tv.id, now)
                tv_off = now - self._tv_on[tv.id] >= TV_OFF_SECONDS
                empty = now - self._sofa_seen[tv.id] >= SOFA_EMPTY_SECONDS
                ended = now - self._busy[tv.id] >= ENDED_SECONDS
                if tv_off or empty or (ended and tv.id in self.active):
                    self.held.discard(tv.id)
                    if tv.id in self.active:
                        why = "the TV is off" if tv_off else "nobody on the sofa" if empty else "what played ended"
                        log.info("cinema mode of %s ends: %s", tv.name, why)
                        await self.end(tv, restore=self.room_occupied(tv.area))
                        # Starting again takes watching and sitting for a while from now, not from before.
                        for since in (self._watching, self._sofa):
                            since.pop(tv.id, None)
                    continue
                if tv.id in self.active:
                    await self._follow_pause(tv, now)
                continue
            since_watching, since_sitting = self._watching.get(tv.id), self._sofa.get(tv.id)
            if since_watching is None or since_sitting is None:
                continue
            if now - since_watching >= STEADY_SECONDS and now - since_sitting >= STEADY_SECONDS:
                await self.start(tv, now)

    async def _follow_pause(self, tv: Appliance, now: float) -> None:
        """Paused a moment: the sofa's light up a little; playing again: down again. Only a light still
        as the mode left it (one changed by hand is somebody's)."""
        mode = self.active[tv.id]
        sofa = mode.get("sofa")
        at = self._percent(sofa)
        if at is None:
            return
        since = self._paused.get(tv.id)
        level, chosen = self._level(mode), mode.get("level")
        if not mode.get("paused") and since is not None and now - since >= PAUSE_SECONDS:
            if abs(at - level) <= NEAR_PERCENT:
                paused = self._pause_percent(chosen)
                await self._call("turn_on", [sofa], {"brightness_pct": paused, "transition": TRANSITION})
            mode["paused"] = True
            self._changed()
        elif mode.get("paused") and since is None:
            if abs(at - self._pause_percent(chosen)) <= NEAR_PERCENT and watching(tv, self.hub.states):
                await self._call("turn_on", [sofa], {"brightness_pct": level, "transition": TRANSITION})
            mode["paused"] = False
            self._changed()

    async def start(self, tv: Appliance, now: float | None = None, level: int | None = None) -> dict[str, Any]:
        """The sofa's light low and the others off, now. With a `level` chosen by hand, the sofa's light at it
        (on even if it was off); a mode already on only has its sofa moved there."""
        now = self.clock() if now is None else now
        self.held.discard(tv.id)
        states = self.hub.states
        sofa, others = self.lights(tv.area or "")
        if level is not None:
            return await self._choose(tv, sofa, others, level, now)
        before: dict[str, int] = {}
        dimmed, turned_off = None, []
        if sofa and (states.get(sofa) or {}).get("s") == "on":
            brightness = int(((states[sofa].get("a") or {}).get("brightness")) or 255)
            if round(brightness / 2.55) > self._sofa_percent() + 1:
                before[sofa] = brightness
                await self._call("turn_on", [sofa], {"brightness_pct": self._sofa_percent(), "transition": TRANSITION})
                dimmed = sofa
        lit = [light for light in others if (states.get(light) or {}).get("s") == "on"]
        for light in lit:
            before[light] = int(((states[light].get("a") or {}).get("brightness")) or 255)
        if lit:
            await self._call("turn_off", lit, {"transition": TRANSITION})
            turned_off = lit
        self.active[tv.id] = {"since": now, "sofa": sofa, "before": before, "paused": False}
        self.last = {"tv": tv.id, "at": now, "dimmed": dimmed, "off": turned_off}
        self._changed()
        log.info(
            "cinema mode on %s: sofa %s, off %s",
            tv.name,
            f"{dimmed} to {self._sofa_percent()} %" if dimmed else "left as it was",
            ", ".join(turned_off) or "nothing",
        )
        return self.last

    async def _choose(
        self, tv: Appliance, sofa: str | None, others: list[str], level: int, now: float
    ) -> dict[str, Any]:
        """The mode at a sofa's light chosen by hand: on now if it was not (the others off), the sofa at `level`.
        What each light was before the mode is kept from when it started; a sofa that was off is kept as 0."""
        states = self.hub.states
        mode = self.active.get(tv.id)
        if mode is None:
            lit = [light for light in others if (states.get(light) or {}).get("s") == "on"]
            before = {light: int(((states[light].get("a") or {}).get("brightness")) or 255) for light in lit}
            if lit:
                await self._call("turn_off", lit, {"transition": TRANSITION})
            mode = {"since": now, "sofa": sofa, "before": before, "paused": False}
            self.active[tv.id] = mode
            self.last = {"tv": tv.id, "at": now, "dimmed": sofa, "off": lit}
        if sofa:
            sofa_state = states.get(sofa) or {}
            if sofa not in mode["before"]:
                on = sofa_state.get("s") == "on"
                mode["before"][sofa] = int(((sofa_state.get("a") or {}).get("brightness")) or 255) if on else 0
            await self._call("turn_on", [sofa], {"brightness_pct": level, "transition": TRANSITION})
        mode["level"], mode["paused"] = level, False
        self._changed()
        log.info("cinema mode on %s by hand: sofa %s at %d %%", tv.name, sofa or "(none)", level)
        return self.last or {}

    async def end(self, tv: Appliance, *, restore: bool) -> list[str]:
        """The mode over: the lights back to the house's base. Those an automation leads go back to it;
        with `restore` (somebody still in the room), the others as they were, if nobody touched them."""
        mode = self.active.pop(tv.id, None) or {}
        before = mode.get("before") or {}
        handed: list[str] = []
        sofa, others = self.lights(tv.area or "")
        room = sorted({*before, *others, *([sofa] if sofa else [])})
        if self.handback is not None:
            try:
                # All the room's lights it leads, not only those the mode touched: the base is the whole room's.
                handed = await self.handback(room)
            except Exception as error:  # noqa: BLE001 - then they come back as they were
                log.warning("cinema mode could not hand the lights back: %s", error)
        restored: list[str] = []
        if restore:
            for light, brightness in before.items():
                if light in handed:
                    continue
                at = self._percent(light)
                if light == mode.get("sofa"):
                    levels = (self._level(mode), self._pause_percent(mode.get("level")))
                    left_alone = at is not None and min(abs(at - level) for level in levels) <= NEAR_PERCENT
                else:
                    left_alone = at is None
                if left_alone and brightness <= 0:  # the sofa was off and the mode put it on
                    await self._call("turn_off", [light], {"transition": TRANSITION})
                    restored.append(light)
                elif left_alone:
                    await self._call("turn_on", [light], {"brightness": int(brightness), "transition": TRANSITION})
                    restored.append(light)
        if handed or restored:
            log.info(
                "cinema mode of %s over: %s",
                tv.name,
                "; ".join(
                    part
                    for part in (
                        f"back to their automation: {', '.join(handed)}" if handed else "",
                        f"back as they were: {', '.join(restored)}" if restored else "",
                    )
                    if part
                ),
            )
        self._changed()
        return handed + restored

    async def set(self, tv_id: str, on: bool, level: Any = None) -> dict[str, Any]:
        """From the page: on puts the mode on now (at the sofa's `level`, when chosen); off undoes it (the
        lights back) and holds it off."""
        tv = next((item for item in self.appliances() if item.id == tv_id and item.kind == "tv"), None)
        if tv is None:
            raise ValueError("no such TV")
        if level is not None and (type(level) is not int or not MIN_LEVEL <= level <= MAX_LEVEL):
            raise ValueError(f"the sofa's light is a whole percent from {MIN_LEVEL} to {MAX_LEVEL}")
        if on:
            await self.start(tv, level=level)
        else:
            if tv.id in self.active:
                await self.end(tv, restore=True)
            self.held.add(tv.id)
            self._changed()
        return self.state()

    def release_holds(self) -> list[str]:
        """The TVs whose mode was undone by hand may start it by themselves again (automatic mode)."""
        released = sorted(self.held)
        if released:
            self.held.clear()
            self._changed()
        return released

    def state(self) -> dict[str, Any]:
        """What the page shows: the TVs in cinema mode (and those held off by hand)."""
        return {
            "active": {
                tv: {"since": mode.get("since"), "paused": bool(mode.get("paused")), "level": self._level(mode)}
                for tv, mode in self.active.items()
            },
            "held": sorted(self.held),
            "level": self._sofa_percent(),  # the sofa's light the mode puts by itself
        }

    def _changed(self) -> None:
        self._save()
        if self.on_change is not None:
            self.on_change()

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
                    "active": self.active.get(tv.id),
                    "held": tv.id in self.held,
                }
            )
        return {"rooms": rooms, "last": self.last}

    # -- kept across restarts (a restart while watching does not put the mode on again) ------------

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            kept = json.loads(self.path.read_text())
            active = kept.get("active") or {}
            # Before 0.9.51 only when it started was kept.
            self.active = {
                str(tv): mode if isinstance(mode, dict) else {"since": float(mode), "before": {}}
                for tv, mode in active.items()
            }
            self.held = set(kept.get("held") or [])
            self.last = kept.get("last")
        except (OSError, ValueError, AttributeError, TypeError) as error:
            log.warning("cinema mode: could not read %s: %s", self.path, error)

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"active": self.active, "held": sorted(self.held), "last": self.last}))
        temporary.replace(self.path)


# -- wiring --------------------------------------------------------------------------------------

CINEMA: web.AppKey[Cinema | None] = web.AppKey("cinema")


async def find_follower(hub: Any) -> tuple[str, str, dict[str, str]] | None:
    """The automation that leads lights after people («Salón · luz que sigue a las personas»): its id, the
    input_text it keeps its memory in, and its lights by key (its variables `memoria` and `luces`)."""
    for entity_id in sorted(hub.states):
        if not entity_id.startswith("automation."):
            continue
        try:
            config = await hub.get_config("automation", entity_id)
        except Exception as error:  # noqa: BLE001 - one that cannot be read is not it
            log.debug("cinema mode: could not read %s: %s", entity_id, error)
            continue
        variables = config.get("variables") or {}
        memory, lights = variables.get("memoria"), variables.get("luces")
        if isinstance(lights, dict) and isinstance(memory, str) and memory.startswith("input_text."):
            return entity_id, memory, {str(k): str(v) for k, v in lights.items()}
    return None


_triggers: set[asyncio.Task[None]] = set()


async def _trigger(hub: Any, automation: str) -> None:
    try:
        await hub.call_service("automation", "trigger", {"entity_id": [automation]}, {})
    except Exception as error:  # noqa: BLE001 - it runs all the same; only the answer is late
        log.debug("cinema mode: %s answered late: %s", automation, error)


def follower_handback(hub: Any) -> Callable[[list[str]], Awaitable[list[str]]]:
    """Gives lights back to the automation that follows people: Atalaya's orders out of its memory (it
    keeps a person's orders 2 h), and the automation run, so it puts its usual brightness."""
    found: list[Any] = [None, 0.0]  # (automation, memory, lights), when it was looked for

    async def handback(lights: list[str]) -> list[str]:
        if time.time() - found[1] >= FOLLOWER_SECONDS:
            found[0], found[1] = await find_follower(hub), time.time()
        if found[0] is None:
            return []
        automation, memory, led = found[0]
        keys = {key: light for key, light in led.items() if light in lights}
        if not keys:
            return []
        try:
            kept = json.loads(str((hub.states.get(memory) or {}).get("s") or ""))
        except ValueError:
            kept = None
        if isinstance(kept, dict) and isinstance(kept.get("m"), dict):
            # Its memory: `m` the orders of people it keeps, `a` the lights it leads at the level it gave, `t`
            # when it last gave orders. A light on that it does not lead counts as somebody's order, and so
            # does one changed after `t`: they are written as its own, at their level now, as of now.
            led_now = dict(kept.get("a") or {}) if isinstance(kept.get("a"), dict) else {}
            for key, light in keys.items():
                state = hub.states.get(light) or {}
                if state.get("s") == "on":
                    led_now[key] = round(float((state.get("a") or {}).get("brightness") or 255) / 2.55)
                else:
                    led_now.pop(key, None)
            kept["m"] = {key: value for key, value in kept["m"].items() if key not in keys}
            kept["a"] = led_now
            kept["t"], kept["f"] = round(time.time(), 2), 0
            value = json.dumps(kept, separators=(",", ":"), ensure_ascii=False)
            await hub.call_service("input_text", "set_value", {"entity_id": [memory]}, {"value": value})
        # Not waited for: Home Assistant answers a trigger when the run ends, and this one waits for people.
        task = asyncio.create_task(_trigger(hub, automation))
        _triggers.add(task)
        task.add_done_callback(_triggers.discard)
        return sorted(keys.values())

    return handback


def create(hub: Any, path: Path | None, nearby: tuple[str, ...] = NEARBY_AREAS) -> Cinema:
    cinema = Cinema(hub, lambda: find_appliances(hub.entities, hub.states), nearby=nearby, path=path)
    cinema.on_change = lambda: hub.broadcast({"type": "cinema", "cinema": cinema.state()})
    cinema.handback = follower_handback(hub)
    return cinema


def setup(app: web.Application, cinema: Cinema | None) -> None:
    """Run the cinema mode while the app runs, and let GET /api/cinema say what it sees."""
    app[CINEMA] = cinema
    tasks: list[asyncio.Task[None]] = []

    async def describe(_request: web.Request) -> web.Response:
        if cinema is None:
            return web.json_response({"enabled": False})
        return web.json_response({"enabled": True, **cinema.describe()})

    async def change(request: web.Request) -> web.Response:
        if cinema is None:
            return web.json_response({"error": "the cinema mode is off"}, status=404)
        body = await _body(request)
        try:
            return web.json_response(
                await cinema.set(str(body.get("tv") or ""), bool(body.get("on")), body.get("level"))
            )
        except (ValueError, AttributeError) as error:
            return web.json_response({"error": str(error)}, status=400)

    async def start(_app: web.Application) -> None:
        if cinema is not None:
            tasks.append(asyncio.create_task(cinema.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()

    app.router.add_get("/api/cinema", describe)
    app.router.add_post("/api/cinema", change)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
