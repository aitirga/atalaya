"""What Atalaya knows about who is home, told to Home Assistant as entities its automations can use.

Home Assistant's own person trusts whichever tracker spoke last (see presence.py),
and knows nothing about anybody coming home. Atalaya writes, through Home
Assistant's REST API, a few entities of its own:

- `binary_sensor.atalaya_alguien_en_casa`: on while somebody is home by Atalaya's
  reading (Wi-Fi first, then the freshest location); `personas` lists them.
- `sensor.atalaya_llegada`: in how many minutes the first person coming home
  arrives; unknown when nobody is on their way. `persona` and `km` say who and
  how far. A long trip (one that began 15 km or more from home, from out of
  town) counts from the start, so the house can be ready; any trip within the
  city only in the last kilometre, or the heating would be on all day.
- `sensor.atalaya_distancia_<person>`: each person's distance from home in km
  (0 at home, unknown when it is not known), with `tendencia`
  (acercandose | alejandose | quieto), `llegada_min`, `donde` and `via`.

Entities written this way live until Home Assistant restarts, so they are written
again whenever they change and every few minutes anyway. Nothing is written before
presence has its first real reading: when Atalaya starts it knows nobody yet, and a
moment's «off» would make «Casa · salir (nadie en casa)» turn the whole house off.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable, Mapping
from typing import Any

log = logging.getLogger(__name__)

REWRITE_EVERY = 10 * 60.0  # written again this often, in case Home Assistant restarted
READY_WAIT = 5.0  # before presence's first reading, whether it is there is looked at this often
LONG_TRIP_KM = 15.0  # a trip home that began this far (from out of town) counts from the start
NEAR_KM = 1.0  # a shorter one only this close
TRENDS = {"approaching": "acercandose", "leaving": "alejandose", "still": "quieto"}

Write = Callable[[str, str, dict[str, Any]], Awaitable[None]]


def entities(
    presence: Mapping[str, Any], states: Mapping[str, Mapping[str, Any]]
) -> dict[str, tuple[str, dict[str, Any]]]:
    """The entities for one presence reading: {entity_id: (state, attributes)}."""
    people: Mapping[str, Mapping[str, Any]] = presence.get("people") or {}

    def name(person_id: str) -> str:
        return str(((states.get(person_id) or {}).get("a") or {}).get("friendly_name") or person_id[7:])

    home = [name(p) for p, reading in people.items() if reading.get("where") == "home"]
    result: dict[str, tuple[str, dict[str, Any]]] = {
        "binary_sensor.atalaya_alguien_en_casa": (
            "on" if home else "off",
            {"friendly_name": "Atalaya · alguien en casa", "device_class": "occupancy", "personas": home},
        )
    }

    coming = sorted((reading["eta_minutes"], p) for p, reading in people.items() if is_coming(reading))
    arrival: dict[str, Any] = {
        "friendly_name": "Atalaya · llegada a casa",
        "unit_of_measurement": "min",
        "icon": "mdi:home-import-outline",
    }
    if coming:
        minutes, person_id = coming[0]
        arrival.update(persona=name(person_id), km=people[person_id].get("km"))
        result["sensor.atalaya_llegada"] = (str(minutes), arrival)
    else:
        result["sensor.atalaya_llegada"] = ("unknown", arrival)

    for person_id, reading in people.items():
        where = reading.get("where")
        km = 0 if where == "home" else reading.get("km")
        result[f"sensor.atalaya_distancia_{person_id[7:]}"] = (
            "unknown" if km is None else str(km),
            {
                "friendly_name": f"Atalaya · distancia de {name(person_id)}",
                "unit_of_measurement": "km",
                "icon": "mdi:map-marker-distance",
                "tendencia": TRENDS.get(reading.get("trend") or ""),
                "llegada_min": reading.get("eta_minutes"),
                "viaje_desde_km": reading.get("trip_km"),
                "donde": where,
                "via": reading.get("via"),
                "ubicacion_de_hace_min": reading.get("fix_minutes"),
            },
        )
    return result


def is_coming(reading: Mapping[str, Any]) -> bool:
    """Whether somebody on their way counts as arriving: a long trip from the start, a short one near home."""
    if reading.get("eta_minutes") is None:
        return False
    km, trip = reading.get("km"), reading.get("trip_km")
    return (trip is not None and trip >= LONG_TRIP_KM) or (km is not None and km <= NEAR_KM)


class Exporter:
    """Writes the entities when presence changes, and every few minutes anyway."""

    def __init__(
        self,
        current: Callable[[], Mapping[str, Any]],
        states: Callable[[], Mapping[str, Mapping[str, Any]]],
        write: Write,
        changed: asyncio.Event,
        ready: Callable[[], bool] = lambda: True,
    ) -> None:
        self._current, self._states, self._write, self._changed = current, states, write, changed
        self._ready = ready
        self.written: dict[str, tuple[str, dict[str, Any]]] = {}

    async def once(self, everything: bool = False) -> list[str]:
        """Write what changed since last time (everything when asked); the entity ids written."""
        if not self._ready():
            return []  # nothing read yet: Home Assistant keeps what it was told last
        wanted = entities(self._current(), self._states())
        done: list[str] = []
        for entity_id, value in wanted.items():
            if not everything and self.written.get(entity_id) == value:
                continue
            await self._write(entity_id, *value)
            self.written[entity_id] = value
            done.append(entity_id)
        return done

    async def run(self) -> None:
        """For as long as the app runs: everything at once, then what changes, and everything again every so often."""
        last_full = -REWRITE_EVERY
        loop = asyncio.get_running_loop()
        while True:
            if not self._ready():
                # Presence says when its first reading is there (it sets `changed`); looked at now and then anyway.
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._changed.wait(), READY_WAIT)
                self._changed.clear()
                continue
            waited = loop.time() - last_full
            if waited < REWRITE_EVERY:
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(self._changed.wait(), REWRITE_EVERY - waited)
            self._changed.clear()
            everything = loop.time() - last_full >= REWRITE_EVERY
            try:
                await self.once(everything)
                if everything:
                    last_full = loop.time()
            except Exception as error:  # noqa: BLE001 - Home Assistant away: try again later
                log.warning("could not tell Home Assistant who is home: %s", error)
                self.written.clear()
                await asyncio.sleep(30)
