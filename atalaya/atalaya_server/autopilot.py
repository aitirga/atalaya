"""Automatic mode: what somebody took over by hand, and one button that hands the whole house back.

The house's automations step aside when a person does something by hand, each in its own way:

- Climate. «Clima · pausa por cambio manual» keeps «Clima · controlador» away for 2 h after a change
  to the Tado or the living room's air conditioner (`input_datetime.clima_pausa_hasta`); the mode
  helper can be left on «Manual»; and an air conditioner turned on by hand is not the controller's
  to turn off (its «puesto por el sistema» flag is off).
- Pushes (boost.py): a room's climate at full power for an hour, asked for from the page.
- Living-room lights. «Salón · luz que sigue a las personas» keeps a person's order 2 h (a light turned
  off with people in the room, only while anybody is there: «Alexa, apaga las luces» before bed does
  not leave the room dark for whoever comes in later), and a light it turned off with somebody's
  settings is lit again as it was if they come back soon (its memory).
- Living-room blind. «Persiana salón · protección solar SO» leaves a blind moved by hand alone for
  its pause: it tells by the blind being away from the last position it set.
- Cinema mode undone from the page: held off until the TV goes off or the sofa is empty (cinema.py).

`describe()` says which of these hold right now; `resume()` gives each back: the pushes end, the air
conditioner is the controller's, the mode goes back to «Auto» and the pause is lifted (the
controller runs at once: the pause is one of its triggers); the lights are handed back to their
automation (a light in a colour first goes to the hour's warm white, or the automation would take it
for a person's choice again) and it runs; the blind's position becomes the automation's own and it
runs; and the cinema mode may start again by itself.

The automations are found by what they work with (their helpers and variables), not by their names.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from datetime import datetime, tzinfo
from typing import Any
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from aiohttp import web

from .assistant_routes import _body
from .hub import HubError, log
from .light_levels import warmth, white_for, whites
from .viewer import normalize_address

# «Clima · controlador» and «Clima · pausa por cambio manual» (as in boost.py).
MODE = "input_select.clima_modo"
MANUAL, AUTO = "Manual", "Auto"
PAUSE = "input_datetime.clima_pausa_hasta"
AIRCON_FLAGS = {"climate.aire_salon": "input_boolean.clima_aire_salon_puesto_por_el_sistema"}
# «Persiana salón · protección solar SO»: the last position it set, and its pause after a move by hand.
BLIND_TARGET = "input_number.persiana_salon_ultimo_objetivo"
BLIND_PAUSE = "input_number.persiana_salon_pausa_manual"
BLIND_PAUSE_MINUTES = 120.0
BLIND_NEAR = 5  # within this of its last position, the blind is where the automation left it
# «Salón · luz que sigue a las personas»: a person's order holds this long (its `aguante`).
LIGHT_HOLD_SECONDS = 2 * 3600
# The automation's whites by the hour (light_levels, as «Luces · tono cálido según la hora»): another is somebody's.
WHITE_SLACK = 150
COLOUR_MODES = frozenset({"hs", "xy", "rgb", "rgbw", "rgbww"})
COLOUR_SETTLE = 2.0  # seconds for a light to report its new white before its automation looks at it
FIND_SECONDS = 600  # how long what was found among the automations is trusted
DOWN = frozenset({"unavailable", "unknown"})
_COVER = re.compile(r"\b(cover\.[a-z0-9_]+)")


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _stamp(text: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


class Autopilot:
    def __init__(
        self,
        hub: Any,
        *,
        booster: Any = None,
        cinema: Any = None,
        handback: Callable[[list[str]], Awaitable[list[str]]] | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.hub = hub
        self.booster = booster
        self.cinema = cinema
        self.handback = handback
        self.clock = clock
        self.sleep = sleep
        self._found: dict[str, Any] = {}
        self._found_at = -FIND_SECONDS

    # -- what there is ------------------------------------------------------------------------------

    def time_zone(self) -> tzinfo:
        try:
            return ZoneInfo(self.hub.home.get("time_zone") or "UTC")
        except (ZoneInfoNotFoundError, ValueError):
            return ZoneInfo("UTC")

    def _state(self, entity_id: str) -> dict[str, Any]:
        return self.hub.states.get(entity_id) or {}

    def _name(self, entity_id: str) -> str:
        return str((self._state(entity_id).get("a") or {}).get("friendly_name") or entity_id)

    async def find(self) -> dict[str, Any]:
        """The light automation (id, memory, lights by key) and the blind's (id, cover), by what they use."""
        if self.clock() - self._found_at < FIND_SECONDS:
            return self._found
        found: dict[str, Any] = {}
        for entity_id in sorted(self.hub.states):
            if not entity_id.startswith("automation.") or ("lights" in found and "blind" in found):
                continue
            try:
                config = await self.hub.get_config("automation", entity_id)
            except Exception as error:  # noqa: BLE001 - one that cannot be read is not one of them
                log.debug("automatic mode: could not read %s: %s", entity_id, error)
                continue
            variables = config.get("variables") or {}
            memory, lights = variables.get("memoria"), variables.get("luces")
            if isinstance(lights, dict) and isinstance(memory, str) and memory.startswith("input_text."):
                found.setdefault("lights", (entity_id, memory, {str(k): str(v) for k, v in lights.items()}))
                continue
            text = json.dumps(config, ensure_ascii=False)
            if BLIND_TARGET in text and "set_cover_position" in text and (cover := _COVER.search(text)):
                found.setdefault("blind", (entity_id, cover.group(1)))
        self._found, self._found_at = found, self.clock()
        return found

    # -- what is held by hand -----------------------------------------------------------------------

    def _pause_end(self) -> float | None:
        text = str(self._state(PAUSE).get("s") or "")
        try:
            moment = datetime.fromisoformat(text.replace(" ", "T"))
        except ValueError:
            return None
        if moment.tzinfo is None:
            moment = moment.replace(tzinfo=self.time_zone())
        return moment.timestamp()

    def _boosted(self) -> dict[str, Any]:
        return dict(self.booster.boosts) if self.booster is not None else {}

    def _climate(self) -> list[dict[str, Any]]:
        items: list[dict[str, Any]] = []
        if self._state(MODE).get("s") == MANUAL:
            items.append({"kind": "climate_manual"})
        end = self._pause_end()
        if end is not None and end > self.clock():
            items.append({"kind": "climate_pause", "until": round(end)})
        for unit, flag in AIRCON_FLAGS.items():
            state, mark = self._state(unit).get("s"), self._state(flag).get("s")
            if state and state not in DOWN and state != "off" and mark == "off" and unit not in self._boosted():
                items.append({"kind": "aircon", "entity": unit, "name": self._name(unit)})
        return items

    def _boosts(self) -> list[dict[str, Any]]:
        return [
            {"kind": "boost", "entity": unit, "name": self._name(unit), "until": round(boost.until)}
            for unit, boost in sorted(self._boosted().items())
        ]

    def _light_memory(self, memory: str) -> dict[str, Any]:
        try:
            kept = json.loads(str(self._state(memory).get("s") or ""))
        except ValueError:
            return {}
        held = kept.get("m") if isinstance(kept, dict) else None
        return held if isinstance(held, dict) else {}

    def _lights(self, found: dict[str, Any]) -> list[dict[str, Any]]:
        if "lights" not in found:
            return []
        _automation, memory, led = found["lights"]
        items = []
        for key, value in sorted(self._light_memory(memory).items()):
            light = led.get(key)
            if light is None:
                continue
            # A person's order is the time it was given; one turned off with a person's settings to light again
            # as it was is [when, was on, by room, a person's]. 0 is another automation's order: not by hand.
            if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
                items.append({"kind": "light", "entity": light, "name": self._name(light), "since": round(value)})
            elif isinstance(value, list) and len(value) > 3 and value[3] == 1 and value[1] == 1:
                items.append({"kind": "light_kept", "entity": light, "name": self._name(light), "since": value[0]})
        return items

    def _blind_moved(self, cover: str) -> tuple[float, float, float] | None:
        """A blind away from where its automation left it: (where it is, where it was left, moved at)."""
        state = self._state(cover)
        if state.get("s") in DOWN or not state:
            return None
        where = _number((state.get("a") or {}).get("current_position"))
        left = _number(self._state(BLIND_TARGET).get("s"))
        if where is None or left is None or left < 0 or abs(where - left) <= BLIND_NEAR:
            return None
        moved = _stamp(state.get("lu") or state.get("lc")) or self.clock()
        return where, left, moved

    def _blind(self, found: dict[str, Any]) -> list[dict[str, Any]]:
        if "blind" not in found:
            return []
        _automation, cover = found["blind"]
        moved = self._blind_moved(cover)
        if moved is None:
            return []
        minutes = _number(self._state(BLIND_PAUSE).get("s")) or BLIND_PAUSE_MINUTES
        until = moved[2] + minutes * 60
        if until <= self.clock():
            return []  # the pause is over: it takes the blind back at its next look
        return [{"kind": "blind", "entity": cover, "name": self._name(cover), "until": round(until)}]

    def _cinema(self) -> list[dict[str, Any]]:
        if self.cinema is None:
            return []
        names = {tv.id: tv.name for tv in self.cinema.appliances() if tv.kind == "tv"}
        return [{"kind": "cinema", "entity": tv, "name": names.get(tv, tv)} for tv in sorted(self.cinema.held)]

    async def describe(self) -> dict[str, Any]:
        found = await self.find()
        items = [*self._climate(), *self._boosts(), *self._lights(found), *self._blind(found), *self._cinema()]
        return {"auto": not items, "items": items}

    # -- giving it back ------------------------------------------------------------------------------

    async def _call(self, domain: str, service: str, entity_id: str, data: dict[str, Any] | None = None) -> bool:
        try:
            await self.hub.call_service(domain, service, {"entity_id": [entity_id]}, data or {})
        except HubError as error:
            log.warning("automatic mode: %s.%s on %s failed: %s", domain, service, entity_id, error)
            return False
        return True

    async def _resume_climate(self, done: list[str], pushed: list[str]) -> None:
        touched = False
        for unit, flag in AIRCON_FLAGS.items():
            state = self._state(unit).get("s")
            # A unit whose push just ended is being put back as it was: what it ends up as is not adopted.
            adopt = state and state not in DOWN and state != "off" and unit not in pushed
            if adopt and self._state(flag).get("s") == "off" and await self._call("input_boolean", "turn_on", flag):
                done.append("aircon")
                touched = True
        if self._state(MODE).get("s") == MANUAL and await self._call(
            "input_select", "select_option", MODE, {"option": AUTO}
        ):
            done.append("climate_manual")
            touched = True
        end = self._pause_end()
        paused = end is not None and end > self.clock()
        if (paused or touched) and PAUSE in self.hub.states:
            # Now, not a date long gone: the change is what wakes the controller, even when it was not paused.
            text = datetime.fromtimestamp(self.clock(), self.time_zone()).strftime("%Y-%m-%d %H:%M:%S")
            if await self._call("input_datetime", "set_datetime", PAUSE, {"datetime": text}) and paused:
                done.append("climate_pause")

    async def _resume_lights(self, found: dict[str, Any], done: list[str]) -> None:
        if "lights" not in found or self.handback is None:
            return
        _automation, memory, led = found["lights"]
        held = self._light_memory(memory)
        shift = warmth(self.hub.states)
        kelvin = white_for(datetime.fromtimestamp(self.clock(), self.time_zone()).hour, shift)
        kelvins = whites(shift)
        recoloured = False
        for light in led.values():
            state = self._state(light)
            attributes = state.get("a") or {}
            if state.get("s") != "on":
                continue
            mode, white = attributes.get("color_mode"), _number(attributes.get("color_temp_kelvin"))
            coloured = mode in COLOUR_MODES
            odd_white = (
                mode == "color_temp" and white is not None and min(abs(white - k) for k in kelvins) > WHITE_SLACK
            )
            if not (coloured or odd_white):
                continue
            if await self._call("light", "turn_on", light, {"color_temp_kelvin": kelvin, "transition": 1}):
                recoloured = True
        if not held and not recoloured:
            return  # nothing of anybody's: the automation already leads them all
        if recoloured:
            await self.sleep(COLOUR_SETTLE)
        try:
            await self.handback(sorted(led.values()))
        except Exception as error:  # noqa: BLE001 - the rest is given back all the same
            log.warning("automatic mode: could not hand the lights back: %s", error)
            return
        done.append("lights")

    async def _resume_blind(self, found: dict[str, Any], done: list[str]) -> None:
        if "blind" not in found:
            return
        automation, cover = found["blind"]
        moved = self._blind_moved(cover)
        if moved is None:
            return
        attributes = self._state(BLIND_TARGET).get("a") or {}
        low, high = _number(attributes.get("min")) or 0.0, _number(attributes.get("max")) or 100.0
        where = min(max(round(moved[0]), low), high)
        # Where it is becomes where the automation left it: no longer a move by hand, so it looks again now.
        if await self._call("input_number", "set_value", BLIND_TARGET, {"value": where}):
            done.append("blind")
            await self._call("automation", "trigger", automation, {"skip_condition": False})

    async def resume(self, actor: str = "unknown") -> dict[str, Any]:
        """Give everything held by hand back to the house's automations."""
        found = await self.find()
        done: list[str] = []
        pushed: list[str] = []
        if self.booster is not None and self.booster.boosts:
            pushed = await self.booster.stop_all(actor)
            if pushed:
                done.append("boost")
        await self._resume_climate(done, pushed)
        await self._resume_lights(found, done)
        await self._resume_blind(found, done)
        if self.cinema is not None and self.cinema.release_holds():
            done.append("cinema")
        log.info("%s put the house back in automatic mode: %s", actor, ", ".join(done) or "nothing was held")
        return {"resumed": done, **(await self.describe())}


# -- the app -----------------------------------------------------------------------------------------

AUTOPILOT: web.AppKey[Autopilot] = web.AppKey("autopilot")


def create(hub: Any, *, booster: Any = None, cinema: Any = None) -> Autopilot:
    from .cinema import follower_handback  # noqa: PLC0415 - cinema imports the routes this module does

    return Autopilot(hub, booster=booster, cinema=cinema, handback=follower_handback(hub))


def setup(app: web.Application, autopilot: Autopilot) -> None:
    """GET /api/autopilot says what is held by hand; POST /api/autopilot gives it all back."""
    app[AUTOPILOT] = autopilot

    async def describe(_request: web.Request) -> web.Response:
        return web.json_response(await autopilot.describe())

    async def resume(request: web.Request) -> web.Response:
        await _body(request)
        try:
            return web.json_response(await autopilot.resume(normalize_address(request.remote)))
        except HubError as error:
            return web.json_response({"error": str(error)}, status=502)

    app.router.add_get("/api/autopilot", describe)
    app.router.add_post("/api/autopilot", resume)
