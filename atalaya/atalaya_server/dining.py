"""The light a presence sensor leads: the dining table's lamp, or a room's light.

The sensor is a SONOFF SNZB-06P24 (radar.py): one occupied or clear for the distance bands switched
on, which are the table, or the whole room with every band on. Each such sensor may lead one light
of its room, chosen on its tab (by default the one called «Mesa», or the room's only light), and the
page switches it on or off. The lamp called «Mesa» follows the table, as below; any other light follows the room
(since 2026-12-12, the study's): see «A room's light» further down.

- Off by default. Somebody at the table: the lamp on at 70 %, at once, in the hour's warm white.
- Off after two checks in a row without anybody, longer the longer the stay (since 2026-12-12; 30 s
  whatever the stay felt short): a check every 20 s at first, 40 s after the sensor last saw
  somebody; every 30 s once somebody has been there 3 minutes on end, 1 minute. The sensor says
  nobody only after its own delay (pir_o_to_u_delay, at least 15 s) without seeing anyone, and that
  wait counts: Atalaya waits only the rest. With a 15 s delay the sensor may say nobody while
  somebody sits very still; if it sees them again before the second check, nothing goes off.
- Seen again while the lamp is still fading out (its 4 s and a few more for it to report): it comes
  back on as it was (on, or dining mode) at once, whatever the light. The fading lamp still says it
  is on, and it was once taken for somebody else's and left to go out (2026-12-12).
- Seated 10 minutes or more: dining mode, the lamp at 100 %, until nobody is seen for 90 s.
- Only when it is dark, when somebody sits: the sun below 3° or the sensor below 20 lx (the lamp
  itself lights the sensor, so the light is not looked at again while it is on). Never in holiday
  mode (`input_boolean.casa_modo_vacaciones`).
- By hand: a lamp somebody changes (another brightness, off, on), or that was already on when
  somebody sat down, is theirs while anybody is at the table. When the table empties it goes off
  like any other time. A lamp turned on with nobody at the table is left alone.

A room's light (any light but the «Mesa»), with the house's usual rules for switching off:

- Somebody comes in and it is dark: on at once at the living room's level for the hour (75 % from
  7 to 2 h, 35 % from 2 to 7 h, 12 % in the house's night mode), in the hour's warm white. When the
  night mode, the hour or the intensity setting changes the level, a light it lit follows in 3 s.
- Off by how long they stayed (from when the sensor first saw them to when it said nobody), as the
  living room does: passing through (1 min or less), off as soon as the sensor says nobody, with no
  wait of Atalaya's own; settled (5 min or more), once nobody is seen for 3 min; in between, in
  proportion. In the night mode, 1 min 30 s at most. The sensor's delay (15 s is best) counts.
- The room's own mode (`input_boolean.modo_<area>`, such as «Modo estudio») holds the light on:
  that mode has its own ends, and switching the light off would end it. Once it is over, an empty
  room goes dark as usual.
- By hand, before the sun is down, in holiday mode and while it fades out: as for the table.

Home Assistant's «Salón · luz que sigue a las personas» must not lead the same lamp: on 2026-12-11
the Mesa lamp was taken out of its lights. What goes on is in each sensor's description
(`light` in radar.py), and the page shows it under the sensor.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
import unicodedata
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .light_levels import intensity, scaled, warmth, white_for

log = logging.getLogger("atalaya")

CHECK_SECONDS = 2.0
ON_PERCENT = 70
DINING_PERCENT = 100
DINING_KELVIN = 2400
DINING_AFTER = 600.0  # seated this long: dining mode
CHECK_EVERY = 20.0  # at first, the table is checked this often
CHECK_SETTLED = 30.0  # and this often once somebody is taken to stay
SETTLED_AFTER = 180.0  # somebody there this long on end stays
CHECKS_EMPTY = 2  # off after this many checks in a row without anybody
EMPTY_DINING = 90.0  # after dining mode, off once nobody is seen this long
DARK_ELEVATION = 3.0  # the sun below this many degrees: dark
DARK_LUX = 20  # or the sensor below this many lux
SETTLE_SECONDS = 6.0  # a light reports its new state within this long after an order
NEAR_PERCENT = 6  # a light within this of what was ordered is still as it was left
TRANSITION_ON = 1
TRANSITION_DINING = 3
TRANSITION_OFF = 4
FADE_SECONDS = TRANSITION_OFF + SETTLE_SECONDS  # after an order off, the lamp may still say it is on this long
HOLIDAY = "input_boolean.casa_modo_vacaciones"
DEFAULT_LIGHT_NAME = "mesa"

# A room's light (any light but the «Mesa»).
ROOM_DAY_PERCENT = 75  # the living room's level: from 7 to 2 h
ROOM_SMALL_HOURS_PERCENT = 35  # from 2 to 7 h
ROOM_NIGHT_PERCENT = 12  # in the house's night mode
SMALL_HOURS = (2, 7)
NIGHT = "input_boolean.clima_modo_noche"
PASSING = 60.0  # a stay this short is passing through: off as soon as the sensor says nobody
ROOM_SETTLED = 300.0  # a stay this long is settled
ROOM_UNSEEN = 180.0  # settled: off once nobody is seen this long
ROOM_UNSEEN_NIGHT = 90.0  # in the night mode, at most this
TRANSITION_LEVEL = 3
ROOM_MODE = "input_boolean.modo_{}"  # a room's own mode, which holds its light on


def _fold(text: Any) -> str:
    plain = unicodedata.normalize("NFKD", str(text or "")).encode("ascii", "ignore").decode()
    return " ".join(plain.lower().split())


def warm_kelvin(hour: int, shift: int = 0) -> int:
    """The hour's warm white, as the living room's lights have it."""
    return white_for(hour, shift)


class Table:
    """What one sensor's lamp is doing."""

    def __init__(self) -> None:
        self.mode = "off"  # off | on | dining
        self.manual = False  # somebody changed the lamp: theirs while anybody is at the table
        self.seated_since: float | None = None  # this visit to the table began
        self.empty_since: float | None = None  # the sensor said nobody (during a visit)
        self.ordered: dict[str, Any] | None = None  # the last order: {on, percent, at, was (off: the mode it had)}
        self.last: str | None = None  # what happened last, for the page
        self.kind = "table"  # table (the «Mesa» lamp) | room (any other light), from the light it leads

    def keep(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "manual": self.manual,
            "seated_since": self.seated_since,
            "empty_since": self.empty_since,
            "ordered": self.ordered,
        }

    def load(self, kept: dict[str, Any]) -> None:
        self.mode = kept.get("mode") if kept.get("mode") in ("off", "on", "dining") else "off"
        self.manual = bool(kept.get("manual"))
        for key in ("seated_since", "empty_since"):
            value = kept.get(key)
            setattr(self, key, float(value) if isinstance(value, (int, float)) else None)
        ordered = kept.get("ordered")
        self.ordered = ordered if isinstance(ordered, dict) else None


class DiningLight:
    """Leads each table sensor's lamp."""

    def __init__(
        self,
        hub: Any,
        sensors: Callable[[], list[Any]],
        *,
        path: Path | None = None,
        clock: Callable[[], float] = time.time,
        hour: Callable[[], int] = lambda: time.localtime().tm_hour,
    ) -> None:
        self.hub = hub
        self.sensors = sensors  # the bands sensors (radar.Radar), with their area
        self.path = path
        self.clock = clock
        self.hour = hour
        self.settings: dict[str, dict[str, Any]] = {}  # IEEE -> {light, enabled}
        self.tables: dict[str, Table] = {}
        self.on_change: Callable[[str], None] | None = None  # IEEE of a sensor whose lamp changed
        self._load()

    # -- the house -------------------------------------------------------------------------------

    def lights_in(self, area: str | None) -> list[dict[str, str]]:
        """The lights of the sensor's room the page may choose from."""
        return sorted(
            (
                {"id": entity_id, "name": self._name(entity_id, entry)}
                for entity_id, entry in self.hub.entities.items()
                if entity_id.startswith("light.") and area and entry.get("area") == area and not entry.get("hidden")
            ),
            key=lambda light: light["name"],
        )

    def _name(self, entity_id: str, entry: dict[str, Any]) -> str:
        """A light's name as Home Assistant shows it: its own, or its device's (a Zigbee bulb has no own)."""
        shown = ((self.hub.states.get(entity_id) or {}).get("a") or {}).get("friendly_name")
        return str(entry.get("name") or shown or entry.get("device") or entity_id)

    def light_of(self, ieee: str, area: str | None) -> str | None:
        """The lamp a sensor leads: the chosen one, or the one of its room called «Mesa», or its only light."""
        chosen = self.settings.get(ieee, {}).get("light")
        if isinstance(chosen, str):
            return chosen or None
        lights = self.lights_in(area)
        table = next((light["id"] for light in lights if _fold(light["name"]) == DEFAULT_LIGHT_NAME), None)
        return table or (lights[0]["id"] if len(lights) == 1 else None)

    def kind_of(self, ieee: str, area: str | None) -> str:
        """How the light follows people: a table for the room's «Mesa» lamp, a room for any other."""
        light = self.light_of(ieee, area)
        name = next((choice["name"] for choice in self.lights_in(area) if choice["id"] == light), "")
        return "table" if _fold(name) == DEFAULT_LIGHT_NAME else "room"

    def enabled(self, ieee: str) -> bool:
        return bool(self.settings.get(ieee, {}).get("enabled", False))

    def _percent(self, light: str) -> int | None:
        """The lamp's brightness now: None when off."""
        state = self.hub.states.get(light) or {}
        if state.get("s") != "on":
            return None
        return round(float((state.get("a") or {}).get("brightness") or 255) / 2.55)

    def dark(self, sensor: Any) -> bool:
        elevation = ((self.hub.states.get("sun.sun") or {}).get("a") or {}).get("elevation")
        if isinstance(elevation, (int, float)) and elevation < DARK_ELEVATION:
            return True
        lux = sensor.state.get("illuminance")
        return isinstance(lux, (int, float)) and lux < DARK_LUX

    def holiday(self) -> bool:
        return (self.hub.states.get(HOLIDAY) or {}).get("s") == "on"

    def night(self) -> bool:
        return (self.hub.states.get(NIGHT) or {}).get("s") == "on"

    def held(self, area: str | None) -> bool:
        """Whether the room's own mode («Modo estudio») is on: its light is not switched off."""
        return bool(area) and (self.hub.states.get(ROOM_MODE.format(area)) or {}).get("s") == "on"

    def room_percent(self) -> int:
        """A room's light now: the living room's level for the hour, at the intensity setting."""
        if self.night():
            percent = ROOM_NIGHT_PERCENT
        elif SMALL_HOURS[0] <= self.hour() < SMALL_HOURS[1]:
            percent = ROOM_SMALL_HOURS_PERCENT
        else:
            percent = ROOM_DAY_PERCENT
        return scaled(percent, intensity(self.hub.states))

    # -- leading the lamp --------------------------------------------------------------------------

    async def check(self) -> None:
        for sensor in self.sensors():
            area = self._area(sensor)
            light = self.light_of(sensor.ieee, area)
            table = self.tables.setdefault(sensor.ieee, Table())
            if not light or not self.enabled(sensor.ieee):
                continue
            table.kind = self.kind_of(sensor.ieee, area)
            before = (table.mode, table.manual, table.seated_since is None, table.empty_since is None)
            await self._step(sensor, table, light, area)
            if before != (table.mode, table.manual, table.seated_since is None, table.empty_since is None):
                self._changed(sensor.ieee)

    async def _step(self, sensor: Any, table: Table, light: str, area: str | None = None) -> None:
        now = self.clock()
        state = (self.hub.states.get(light) or {}).get("s")
        if state not in ("on", "off") or sensor.occupied is None or self.holiday():
            return  # a lamp or a sensor that does not answer, or nobody home for days: nothing to do
        percent = self._percent(light)
        # Somebody changed the lamp since the last order: it is theirs while anybody is at the table.
        ordered = table.ordered
        fading = self._fading(table, now)
        if (
            not table.manual
            and ordered
            and not fading
            and now - ordered["at"] > SETTLE_SECONDS
            and self._moved(percent, ordered)
        ):
            table.manual = True
            table.last = "manual"
            log.info("dining light: %s changed by hand, left as it is while the table is busy", light)

        if sensor.occupied:
            table.empty_since = None
            if table.seated_since is None:
                table.seated_since = now
                if table.mode == "off" and percent is not None and not table.manual and not fading:
                    # Already on when somebody sat down: somebody else's light (not the lamp still fading out).
                    table.manual = True
                    table.last = "manual"
            if table.manual:
                return
            if table.mode == "off" and fading and ordered:
                # Back while it fades out: as it was, now (the lamp itself lights the sensor: no look at the light).
                await self._order(table, light, ordered.get("was") or "on")
                log.info("dining light: somebody back while %s faded out, on again", light)
            elif table.mode == "off" and self.dark(sensor):
                await self._order(table, light, "on")
            elif table.kind == "room":
                if table.mode == "on" and ordered and ordered.get("percent") != self.room_percent():
                    # The night mode, the hour or the intensity moved the level: follow it, gently.
                    await self._order(table, light, "on", TRANSITION_LEVEL)
            elif table.mode == "on" and now - table.seated_since >= DINING_AFTER:
                await self._order(table, light, "dining")
            return

        # Nobody at the table.
        if table.seated_since is None:
            return
        if table.empty_since is None:
            table.empty_since = now
        if now - table.empty_since < self.grace(table, sensor):
            return
        if table.kind == "room" and self.held(area):
            return  # the room's own mode keeps it on; once that ends, off at the next check
        if table.mode != "off" or table.manual:
            if percent is not None:
                await self._order(table, light, "off")
            table.last = "off"
        table.mode, table.manual, table.seated_since, table.empty_since = "off", False, None, None

    @staticmethod
    def _fading(table: Table, now: float) -> bool:
        """Whether the lamp may still be fading out after its last order, to off."""
        ordered = table.ordered
        return bool(ordered) and not ordered["on"] and now - ordered["at"] <= FADE_SECONDS

    @staticmethod
    def _moved(percent: int | None, ordered: dict[str, Any]) -> bool:
        """Whether the lamp is no longer as the last order left it."""
        if (percent is not None) != ordered["on"]:
            return True
        wanted = ordered.get("percent")
        return percent is not None and bool(wanted) and abs(percent - wanted) > NEAR_PERCENT

    def settled(self, table: Table) -> bool:
        """Whether whoever is there is taken to stay: SETTLED_AFTER on end at the table, ROOM_SETTLED in a room."""
        if table.seated_since is None:
            return False
        return self.stay(table) >= (ROOM_SETTLED if table.kind == "room" else SETTLED_AFTER)

    def stay(self, table: Table) -> float:
        """How long they were there: from when the sensor first saw them to when it said nobody."""
        if table.seated_since is None:
            return 0.0
        return max(0.0, (table.empty_since or self.clock()) - table.seated_since)

    def unseen(self, table: Table) -> float:
        """How long nobody must be seen before the lamp goes off: two checks, or the dining mode's wait.

        A room's light: by how long they stayed, nothing of its own when passing through."""
        if table.kind == "room":
            share = (self.stay(table) - PASSING) / (ROOM_SETTLED - PASSING)
            unseen = ROOM_UNSEEN * min(1.0, max(0.0, share))
            return min(unseen, ROOM_UNSEEN_NIGHT) if self.night() else unseen
        if table.mode == "dining":
            return EMPTY_DINING
        return CHECKS_EMPTY * (CHECK_SETTLED if self.settled(table) else CHECK_EVERY)

    @staticmethod
    def delay(sensor: Any) -> float:
        """How long the sensor waits without seeing anyone before it says nobody."""
        value = sensor.state.get("pir_o_to_u_delay")
        return float(value) if isinstance(value, (int, float)) and value > 0 else 0.0

    def grace(self, table: Table, sensor: Any) -> float:
        """How long after the sensor says nobody the lamp goes off: what is left once its delay is counted."""
        return max(0.0, self.unseen(table) - self.delay(sensor))

    async def _order(self, table: Table, light: str, mode: str, transition: int = TRANSITION_ON) -> None:
        state = self.hub.states.get(light) or {}
        temperature = "color_temp" in ((state.get("a") or {}).get("supported_color_modes") or [])
        factor, shift = intensity(self.hub.states), warmth(self.hub.states)
        if mode == "off":
            service, data, percent = "turn_off", {"transition": TRANSITION_OFF}, None
        elif mode == "dining":
            percent = scaled(DINING_PERCENT, factor)
            data = {"brightness_pct": percent, "transition": TRANSITION_DINING}
            if temperature:
                data["color_temp_kelvin"] = DINING_KELVIN + shift
            service = "turn_on"
        else:
            percent = self.room_percent() if table.kind == "room" else scaled(ON_PERCENT, factor)
            data = {"brightness_pct": percent, "transition": transition}
            if temperature:
                data["color_temp_kelvin"] = warm_kelvin(self.hour(), shift)
            service = "turn_on"
        try:
            await self.hub.call_service("light", service, {"entity_id": [light]}, data)
        except Exception as error:  # noqa: BLE001 - tried again on the next check
            log.warning("dining light could not %s %s: %s", service, light, error)
            return
        table.ordered = {"on": mode != "off", "percent": percent, "at": self.clock()}
        if mode == "off":
            table.ordered["was"] = table.mode if table.mode != "off" else "on"
        if mode != "off":
            table.mode = mode
        table.last = mode
        done = {"on": f"on at {percent} %", "dining": "dining mode"}.get(mode, "off")
        log.info("dining light: %s %s", light, done)

    # -- what the page sees and changes ------------------------------------------------------------

    def _area(self, sensor: Any) -> str | None:
        for entity in self.hub.entities.values():
            if entity.get("device") == sensor.name and entity.get("area"):
                return entity["area"]
        return None

    def describe(self, sensor: Any, area: str | None) -> dict[str, Any]:
        """The lamp of one sensor: which, whether Atalaya leads it, and what it does now."""
        table = self.tables.get(sensor.ieee) or Table()
        light = self.light_of(sensor.ieee, area)
        table.kind = self.kind_of(sensor.ieee, area)
        room = table.kind == "room"
        now = self.clock()
        off_at = unseen_since = None
        if table.empty_since is not None and table.seated_since is not None:
            off_at = table.empty_since + self.grace(table, sensor)
            unseen_since = table.empty_since - self.delay(sensor)  # when the sensor last saw somebody
        dining_at = None
        if table.mode == "on" and table.seated_since is not None and not table.manual and not room:
            dining_at = table.seated_since + DINING_AFTER
        return {
            "light": light,
            "kind": table.kind,
            "held": room and self.held(area),
            "choices": self.lights_in(area),
            "enabled": self.enabled(sensor.ieee),
            "mode": table.mode,
            "manual": table.manual,
            "seated_since": table.seated_since,
            "settled": self.settled(table),
            "check_every": CHECK_SETTLED if self.settled(table) else CHECK_EVERY,
            "unseen": self.unseen(table),
            "unseen_since": unseen_since,
            "delay": self.delay(sensor),
            "off_at": off_at,
            "dining_at": dining_at,
            "dark": self.dark(sensor),
            "holiday": self.holiday(),
            "now": round(now, 1),
            "levels": {
                "on": self.room_percent() if room else scaled(ON_PERCENT, intensity(self.hub.states)),
                "dining": scaled(DINING_PERCENT, intensity(self.hub.states)),
                "dining_after": DINING_AFTER,
            },
        }

    def configure(self, sensor: Any, light: Any = None, enabled: Any = None) -> None:
        """Choose the lamp ("" for none) and whether Atalaya leads it."""
        current = self.settings.setdefault(sensor.ieee, {})
        if light is not None:
            choices = {choice["id"] for choice in self.lights_in(self._area(sensor))}
            if not isinstance(light, str) or (light and light not in choices):
                raise ValueError("that light is not in the sensor's room")
            current["light"] = light
            self.tables[sensor.ieee] = Table()  # a new lamp starts afresh
        if enabled is not None:
            if not isinstance(enabled, bool):
                raise ValueError("enabled is true or false")
            current["enabled"] = enabled
            if not enabled:
                self.tables[sensor.ieee] = Table()
        self._changed(sensor.ieee)

    def _changed(self, ieee: str) -> None:
        self._save()
        if self.on_change is not None:
            self.on_change(ieee)

    async def run(self) -> None:
        while True:
            try:
                await self.check()
            except Exception:  # noqa: BLE001 - the next check tries again
                log.exception("dining light check failed")
            await asyncio.sleep(CHECK_SECONDS)

    # -- kept across restarts ----------------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        with contextlib.suppress(OSError, ValueError, AttributeError, TypeError):
            kept = json.loads(self.path.read_text())
            self.settings = {str(k): dict(v) for k, v in (kept.get("settings") or {}).items() if isinstance(v, dict)}
            for ieee, raw in (kept.get("tables") or {}).items():
                table = Table()
                table.load(raw if isinstance(raw, dict) else {})
                self.tables[str(ieee)] = table

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        data = {"settings": self.settings, "tables": {ieee: table.keep() for ieee, table in self.tables.items()}}
        temporary.write_text(json.dumps(data))
        temporary.replace(self.path)
