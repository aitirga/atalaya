"""What the house spends: the power it draws now, the energy of each day, and the heating.

Home Assistant here has no meter of the whole house, so the spending is the sum of
what can be read or worked out, device by device:

- **Meters.** A device with its own energy sensor (the air conditioners, a smart
  plug) is measured: its kWh per day are what its counter went up by, from its
  history. A counter that falls has been reset, and one that jumps faster than
  MAX_KW could fill it is wrong: both are skipped rather than counted. One that
  falls to a thousandth changed its unit (an integration that gave Wh as kWh
  until it was fixed), so nothing before that counts. Its power sensor, when it has one, is what it
  draws now. A utility meter is a copy of another sensor and is left out. A counter that never
  rises (some Zigbee plugs only report their power) gives way to its power sensor: the recorder's
  mean of each hour, and of each five minutes of the hour under way, times the time.
- **Appliances.** The oven, hob, dishwasher, washer and TV (appliances.py) are
  measured when they meter themselves and estimated otherwise: the time they ran
  times an average power (a TV's from its size). While one runs, that power is what it draws now.
- **Lights and small devices.** The bulbs, speakers, streaming box and robot are
  approximate, from what they did and the makers' figures (estimates.py).
- **Plugs with devices behind them.** A plug that feeds a TV corner is measured, and
  shared out among what is behind it (plug_blocks.py): the block replaces those
  devices, so they are not counted twice.
- **The base of the house.** The fridge, the router, the home server: always on and
  not measured, a mean W each (plug_blocks.BASAL_DEFAULT, editable), as «Basal estimado».
- **Heating.** In three strengths, as tado's app shows it (low, medium, high).
  With the owner's tado account linked (tado.py), it is what tado says. Otherwise
  a thermostat that reports hvac_action is believed, and one that does not (a
  tado X over Matter) is worked out from what it wants: nothing while the room is
  at its set point, high once it is HEAT_BAND degrees below it, and low or medium
  in between. Its gas is not metered, so the heating counts in hours, not money.

The page does the sums (today so far, the month, what is to come) and keeps them
going live from the power sensors between two reports.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

from .appliances import Appliance, is_running, progressing, status
from .energy_ledger import Ledger
from .energy_model import HouseModel
from .estimates import Device, Estimates, draw_now, find_devices, history_kwh
from .gas import Gas
from .plug_blocks import BASE_DAYS, OTHERS, Block, Blocks, draws_now, learn_base, on_spans, shared_kwh, split, timeline
from .tado import HIGH, LOW, MEDIUM, Tado, match_rooms, merge

log = logging.getLogger("atalaya")

MAX_KW = 10.0  # no single device in a home draws more: a counter that rises faster is wrong
HEAT_BAND = 1.0  # °C below the set point at which a boiler is taken to run flat out (high)
REPORT_CACHE_SECONDS = 300
ENERGY_UNITS = {"kWh": 1.0, "Wh": 0.001, "MWh": 1000.0}
POWER_UNITS = {"W": 1.0, "kW": 1000.0}

Row = tuple[float, str, float | None, float | None, str | None]  # (when, state, temperature, set point, action)


# -- heating ------------------------------------------------------------------------


def heaters(states: dict[str, dict[str, Any]]) -> list[str]:
    """The climates that only heat (a boiler's thermostat, radiators): air conditioners also cool."""
    found = []
    for entity_id, state in states.items():
        modes = set((state.get("a") or {}).get("hvac_modes") or [])
        if entity_id.startswith("climate.") and "heat" in modes and modes <= {"off", "heat", "auto"}:
            found.append(entity_id)
    return sorted(found)


def heating_level(state: str, current: float | None, target: float | None, action: str | None = None) -> float:
    """How hard a heater works: 0, or low, medium or high (0.33, 0.67, 1).

    On or off when it says so (hvac_action), else worked out from how far below its set point the room is.
    """
    if action is not None:
        return HIGH if action == "heating" else 0.0
    if state not in ("heat", "auto") or current is None or target is None:
        return 0.0
    short = (target - current) / HEAT_BAND
    if short <= 0:
        return 0.0
    return LOW if short < 0.3 else MEDIUM if short < 0.7 else HIGH


def heating_segments(rows: list[Row], start: float, end: float) -> list[list[float]]:
    """[[from, to, level]] over [start, end], one per change of level, without the idle ones.

    The first row holds the state at `start` (Home Assistant's history starts that way).
    """
    segments: list[list[float]] = []
    for index, (when, state, current, target, action) in enumerate(rows):
        since = max(when, start)
        until = min(rows[index + 1][0] if index + 1 < len(rows) else end, end)
        level = round(heating_level(state, current, target, action), 2)
        if until <= since or level <= 0:
            continue
        if segments and segments[-1][1] == since and segments[-1][2] == level:
            segments[-1][1] = until
        else:
            segments.append([since, until, level])
    return segments


def set_points(rows: list[Row], start: float, end: float) -> list[list[Any]]:
    """[[when, state, set point]] at each change over [start, end], the first at `start`: what it was asked for."""
    points: list[list[Any]] = []
    for when, state, _current, target, _action in rows:
        if when > end:
            break
        point = [max(when, start), state, target]
        if points and points[-1][1:] == point[1:]:
            continue
        if points and points[-1][0] == point[0]:
            points[-1] = point
        else:
            points.append(point)
    return points


def heating_hours(segments: list[list[float]], bounds: list[float]) -> tuple[list[float], list[float]]:
    """Per window [bounds[i], bounds[i+1]): the hours it heated at all, and the hours at full power they add up to."""
    on = [0.0] * (len(bounds) - 1)
    full = [0.0] * (len(bounds) - 1)
    for since, until, level in segments:
        for i in range(len(on)):
            overlap = min(until, bounds[i + 1]) - max(since, bounds[i])
            if overlap > 0:
                on[i] += overlap / 3600
                full[i] += overlap / 3600 * level
    return [round(h, 2) for h in on], [round(h, 2) for h in full]


def _method(rows: list[Row]) -> str:
    return "measured" if any(row[4] is not None for row in rows) else "estimated"


def _running(appliance: Appliance, states: dict[str, dict[str, Any]]) -> bool:
    now = status(appliance, states)
    if "status" not in appliance.roles and "media" not in appliance.roles and "progress" in appliance.roles:
        return progressing(now.get("progress_pct"))
    return is_running(appliance, now.get("state") or "")


# -- meters -------------------------------------------------------------------------


@dataclass
class Meter:
    id: str
    name: str
    area: str | None
    energy: str | None  # a cumulative kWh sensor
    power: str | None  # what it draws now, in W or kW


def _unit(states: dict[str, dict[str, Any]], entity_id: str) -> str | None:
    return ((states.get(entity_id) or {}).get("a") or {}).get("unit_of_measurement")


def find_meters(
    entities: dict[str, dict[str, Any]], states: dict[str, dict[str, Any]], skip: set[str] | None = None
) -> list[Meter]:
    """One meter per device with an energy or a power sensor, leaving out the entities in `skip` (appliances)."""
    skip = skip or set()
    devices: dict[str, dict[str, Any]] = {}
    for entity_id, info in entities.items():
        if not entity_id.startswith("sensor.") or entity_id in skip or info.get("platform") == "utility_meter":
            continue
        attributes = (states.get(entity_id) or {}).get("a") or {}
        unit = attributes.get("unit_of_measurement")
        kind = attributes.get("device_class")
        device = info.get("device") or attributes.get("friendly_name") or entity_id
        if kind == "energy" and unit in ENERGY_UNITS and attributes.get("state_class") == "total_increasing":
            role = "energy"
        elif kind == "power" and unit in POWER_UNITS:
            role = "power"
        else:
            continue
        found = devices.setdefault(device, {"area": info.get("area"), "energy": [], "power": []})
        found[role].append(entity_id)
    meters = []
    for device, found in devices.items():
        # Of several energy sensors, the one that says "total" (a lifetime counter), then the first.
        energy = sorted(found["energy"], key=lambda e: ("total" not in e, e))
        power = sorted(found["power"])
        slug = (energy or power)[0].split(".", 1)[1]
        meters.append(Meter(slug, device, found["area"], energy[0] if energy else None, power[0] if power else None))
    return sorted(meters, key=lambda meter: meter.name.lower())


def watts(states: dict[str, dict[str, Any]], entity_id: str | None) -> float | None:
    """A power sensor's reading in W, or None when it has none."""
    state = states.get(entity_id or "")
    if not state:
        return None
    try:
        return float(state["s"]) * POWER_UNITS.get(_unit(states, entity_id or "") or "W", 1.0)
    except (TypeError, ValueError):
        return None


def meter_deltas(changes: list[tuple[float, str]], bounds: list[float], unit: str | None) -> list[float]:
    """kWh per window [bounds[i], bounds[i+1]) from a cumulative meter's history.

    A fall is a reset, and a rise faster than MAX_KW is a wrong reading: neither counts.
    """
    scale = ENERGY_UNITS.get(unit or "kWh", 1.0)
    totals = [0.0] * (len(bounds) - 1)
    readings: list[tuple[float, float]] = []
    for when, raw in changes:
        try:
            readings.append((when, float(raw) * scale))
        except ValueError:
            continue
    # Only what the counter said since it last changed its unit (a fall to a thousandth).
    for index in range(len(readings) - 1, 0, -1):
        before, after = readings[index - 1][1], readings[index][1]
        if before > 0 and 0.0008 < after / before < 0.0012:
            readings = readings[index:]
            break
    previous: tuple[float, float] | None = None
    for when, value in readings:
        if previous is not None and value > previous[1]:
            rise, hours = value - previous[1], (when - previous[0]) / 3600
            if rise <= MAX_KW * max(hours, 1 / 60):
                for i in range(len(totals)):
                    if bounds[i] <= when < bounds[i + 1]:
                        totals[i] += rise
        previous = (when, value)
    return totals


def power_kwh(rows: list[tuple[float, float, float]], bounds: list[float]) -> list[float]:
    """kWh per window [bounds[i], bounds[i+1]) from the mean W of each period [(from, to, mean)]."""
    totals = [0.0] * (len(bounds) - 1)
    for since, until, mean in rows:
        if mean <= 0:
            continue
        for i in range(len(totals)):
            if bounds[i] <= since < bounds[i + 1]:
                totals[i] += mean * (until - since) / 3_600_000
                break
    return totals


async def power_history(hub: Any, entity_ids: list[str], start: float, now: float) -> dict[str, list[tuple]]:
    """The recorder's mean power of each hour since `start`, then of each five minutes of the hour under way."""
    if not entity_ids:
        return {}
    hour = now - now % 3600
    hours = await hub.statistics(entity_ids, start, hour, "hour")
    minutes = await hub.statistics(entity_ids, hour, now, "5minute")
    return {e: [*(hours.get(e) or []), *(minutes.get(e) or [])] for e in entity_ids}


# -- the report ---------------------------------------------------------------------


def window(now: datetime) -> tuple[list[date], list[float]]:
    """The days the report covers, from the first of last month to today, and their bounds (the last is now)."""
    first = (now.replace(day=1) - timedelta(days=1)).replace(day=1)
    days = [first + timedelta(days=i) for i in range((now.date() - first.date()).days + 1)]
    zone = now.tzinfo
    bounds = [datetime(d.year, d.month, d.day, tzinfo=zone).timestamp() for d in days] + [now.timestamp()]
    return [d.date() for d in days], bounds


class Spending:
    """Builds the report of /api/spending, cached for a few minutes."""

    def __init__(self, toolbox: Any, tado: Tado | None = None, gas: Gas | None = None) -> None:
        self.toolbox = toolbox
        self.tado = tado
        self.gas = gas
        self.bills: Any = None  # the bills (bills.py): the latest electricity bill sets the price
        self.estimates: Estimates | None = None  # what the lights and small devices used, looked at each minute
        self.ledger: Ledger | None = None  # what was counted each day, kept for good (energy_ledger.py)
        self.model: HouseModel | None = None  # and what explains the bills with it (energy_model.py)
        self._devices: dict[str, Device] = {}
        self._cache: tuple[float, dict[str, Any]] | None = None
        self.blocks = Blocks()  # the plugs with devices behind them and the house's base (plug_blocks.py)
        self._bases: dict[str, float | None] = {}  # what each block's «otros» starts from
        self._live_blocks: dict[str, Block] = {}

    async def report(self, now: datetime | None = None) -> dict[str, Any]:
        if now is None and self._cache and time.time() - self._cache[0] < REPORT_CACHE_SECONDS:
            return self._refreshed(self._cache[1])
        zone: tzinfo = self.toolbox.time_zone()
        now = now or datetime.now(zone)
        hub = self.toolbox.hub
        days, bounds = window(now)
        settings = self.toolbox.settings
        appliances: list[Appliance] = [a for a in self.toolbox.appliances() if a.kind != "thermomix"]
        consumers: list[dict[str, Any]] = []

        meters = find_meters(hub.entities, hub.states, {e for a in appliances for e in a.entities})
        energy_ids = [m.energy for m in meters if m.energy]
        hours_back = (now.timestamp() - bounds[0]) / 3600 + 0.01
        history = await hub.state_changes(energy_ids, hours_back) if energy_ids else {}
        try:
            powers = await power_history(hub, [m.power for m in meters if m.power], bounds[0], bounds[-1])
        except Exception as error:  # noqa: BLE001 - without the recorder's means a counter is all there is
            log.warning("no power statistics: %s", error)
            powers = {}
        for meter in meters:
            kwh = [0.0] * len(days)
            method = "measured" if meter.energy else "live"
            if meter.energy:
                kwh = meter_deltas(history.get(meter.energy) or [], bounds, _unit(hub.states, meter.energy))
            from_power = power_kwh(powers.get(meter.power or "") or [], bounds)
            if sum(kwh) < 0.001 and sum(from_power) > 0:
                kwh, method = from_power, "power"
            consumers.append(
                {
                    "id": meter.id,
                    "name": meter.name,
                    "area": meter.area,
                    "kind": "meter",
                    "method": method,
                    "power_entity": meter.power,
                    "running_kw": None,
                    "kwh": [round(v, 3) for v in kwh],
                }
            )

        for appliance in appliances:
            try:
                report = await self.toolbox.energy(appliance, len(days))
            except Exception as error:  # noqa: BLE001 - an appliance with nothing to go by is left out
                log.debug("no energy for %s: %s", appliance.id, error)
                continue
            running = _running(appliance, hub.states)
            consumers.append(
                {
                    "id": appliance.id,
                    "name": appliance.name,
                    "area": appliance.area,
                    "kind": appliance.kind,
                    "method": report["method"],
                    "power_entity": None,
                    "running_kw": settings.kw_for(appliance) if running and report["method"] != "measured" else 0.0,
                    "kwh": [day["kwh"] for day in report["days"]],
                }
            )

        devices = self.devices()
        self._devices = {device.id: device for device in devices}
        spans = self.estimates.spans if self.estimates is not None else []
        try:
            changes = await hub.state_changes([d.id for d in devices], hours_back) if devices else {}
        except Exception as error:  # noqa: BLE001 - then only what was looked at counts
            log.warning("no history of the lights and devices: %s", error)
            changes = {}
        for device in devices:
            kwh = history_kwh(device, changes.get(device.id) or [], bounds, spans)
            if self.estimates is not None:
                kwh = [a + b for a, b in zip(kwh, self.estimates.kwh(device.id, days), strict=True)]
            consumers.append(
                {
                    "id": device.id,
                    "name": device.name,
                    "area": device.area,
                    "kind": "light" if device.group == "lights" else "device",
                    "group": device.group,
                    "method": "approx",
                    "power_entity": None,
                    "running_kw": round(draw_now(device, hub.states) / 1000, 4),
                    "kwh": [round(v, 3) for v in kwh],
                }
            )

        try:
            consumers = await self._apply_blocks(consumers, appliances, bounds, powers, hours_back, now.timestamp())
        except Exception as error:  # noqa: BLE001 - then the plug and its devices go as they are
            log.warning("could not share out the plug blocks: %s", error)
        consumers += self._basal(bounds)

        heating = []
        for heater in await self.heating(bounds[0], bounds[-1]):
            heater.pop("targets", None)
            on, full = heating_hours(heater.pop("segments"), bounds)
            heating.append({**heater, "hours_on": on, "hours_full": full})
        # The model first: it teaches the gas how much of it is hot water.
        counted = {"days": [d.isoformat() for d in days], "consumers": consumers, "heating": heating}
        house = self._explain(counted)
        gas, tado_energy = await self._gas(days, bounds, heating)

        # The latest electricity bill knows the price better than the app's option: taxes and all.
        terms = self.bills.terms("power") if self.bills is not None else None
        price = terms["price"] if terms and terms.get("price") else settings.price_per_kwh
        result = {
            "generated_at": now.timestamp(),
            "days": counted["days"],
            "price_per_kwh": price,
            "price_source": "bill" if terms and terms.get("price") else "option",
            "power_terms": terms,
            "currency": settings.currency,
            "consumers": consumers,
            "heating": heating,
            "gas": gas,
            "tado_energy": tado_energy,
            "house": house,
        }
        self._cache = (time.time(), result)
        return result

    def _told(self, day: date) -> bool:
        """Whether tado itself reported that day's heating, whatever the recorder has forgotten."""
        rooms = set(self.rooms().values())
        return bool(rooms) and self.tado is not None and all(f"{r}|{day.isoformat()}" in self.tado.days for r in rooms)

    def _explain(self, counted: dict[str, Any]) -> dict[str, Any] | None:
        """Write the days down and put the model to them; the report goes on without it if it fails."""
        if self.ledger is None or self.model is None:
            return None
        try:
            self.ledger.ingest(counted, self._told)
            return self.model.describe(counted)
        except Exception:  # noqa: BLE001 - what the house spends is worth showing without a model
            log.exception("the model of the house failed")
            return None

    def protect(self) -> list[Block]:
        """The blocks now, with their plugs' switches kept on (hidden, never turned off)."""
        hub = self.toolbox.hub
        blocks = self.blocks.current(hub, list(self.toolbox.appliances()))
        hub.keep_on({block.switch for block in blocks if block.switch})
        return blocks

    async def _apply_blocks(
        self,
        consumers: list[dict[str, Any]],
        appliances: list[Appliance],
        bounds: list[float],
        powers: dict[str, list[tuple]],
        hours_back: float,
        now: float,
    ) -> list[dict[str, Any]]:
        """Each plug block as one measured row with its devices inside, in place of the plug and those devices."""
        hub = self.toolbox.hub
        blocks = self.protect()
        self._live_blocks = {}
        owner = {a.id: set(a.entities) for a in appliances}
        for block in blocks:
            meter = next((c for c in consumers if c.get("power_entity") == block.power), None)
            if meter is None:
                continue
            rows = powers.get(block.power) or []
            start = min((row[0] for row in rows), default=now)
            entities = sorted({m.entity for m in block.members if m.entity})
            # The devices' own rows: folded in, and counted inside the block for the time before the plug.
            own: dict[str, dict[str, Any]] = {}
            for member in block.members:
                if member.kind == "input" or not member.entity:
                    continue
                for consumer in consumers:
                    if consumer is not meter and (
                        consumer["id"] == member.entity or member.entity in owner.get(consumer["id"], ())
                    ):
                        own[member.id] = consumer
            back = max(BASE_DAYS * 24, min(hours_back, (now - start) / 3600 + 0.1))
            changes = await hub.state_changes(entities, back) if entities else {}
            sources: dict[str, list[tuple[float, str, Any]]] = {}
            for member in block.members:
                if member.kind == "input" and member.entity and member.entity not in sources:
                    sources[member.entity] = await hub.attribute_changes(
                        member.entity, "source", now - back * 3600, now
                    )
            timelines = {
                m.id: timeline(m, changes.get(m.entity or "") or [], sources.get(m.entity or "") or [], bounds[0])
                for m in block.members
            }
            tv = next((m.entity for m in block.members if m.kind == "tv"), None)
            recent = await hub.statistics([block.power], now - BASE_DAYS * 86400, now, "5minute")
            base = learn_base(block, recent.get(block.power) or [], on_spans(changes.get(tv or "") or [], now))
            self._bases[block.id] = base
            self._live_blocks[block.id] = block
            shared = shared_kwh(block, rows, timelines, base, bounds)
            before = [
                min(1.0, max(0.0, (start - bounds[i]) / (bounds[i + 1] - bounds[i])))
                if bounds[i + 1] > bounds[i]
                else 0.0
                for i in range(len(bounds) - 1)
            ]
            parts = []
            earlier = [0.0] * (len(bounds) - 1)
            live = self._shared_now(block)
            for member in block.members:
                old = own.get(member.id)
                kwh = list(shared[member.id])
                if old is not None:
                    for i, share in enumerate(before):
                        extra = (old["kwh"][i] or 0.0) * share
                        kwh[i] += extra
                        earlier[i] += extra
                parts.append(
                    {
                        "id": member.id,
                        "name": member.name,
                        "method": "estimated",
                        "running_w": live.get(member.id),
                        "kwh": [round(v, 3) for v in kwh],
                    }
                )
            parts.append(
                {
                    "id": OTHERS,
                    "name": "",
                    "method": "remainder",
                    "running_w": live.get(OTHERS),
                    "kwh": [round(v, 3) for v in shared[OTHERS]],
                }
            )
            meter.update(
                {
                    "id": block.id,
                    "name": block.name,
                    "kind": "block",
                    "base_w": base,
                    "parts": parts,
                    "kwh": [round(m + e, 3) for m, e in zip(meter["kwh"], earlier, strict=True)],
                }
            )
            folded = {id(c) for c in own.values()}
            consumers = [c for c in consumers if id(c) not in folded]
        return consumers

    def _shared_now(self, block: Block) -> dict[str, float]:
        """What each device of a block draws now: the plug's reading shared out."""
        hub = self.toolbox.hub
        measured = watts(hub.states, block.power)
        if measured is None:
            return {}
        return {
            k: round(v, 1) for k, v in split(measured, draws_now(block, hub.states), self._bases.get(block.id)).items()
        }

    def _basal(self, bounds: list[float]) -> list[dict[str, Any]]:
        """The house's base: each line its W the whole time, as estimates in the «basal» group."""
        found = []
        for line in self.blocks.counted_basal():
            kwh = [line.watts * (bounds[i + 1] - bounds[i]) / 3_600_000 for i in range(len(bounds) - 1)]
            found.append(
                {
                    "id": f"basal:{line.id}",
                    "name": line.name,
                    "area": None,
                    "kind": "basal",
                    "group": "basal",
                    "method": "estimated",
                    "power_entity": None,
                    "running_kw": round(line.watts / 1000, 4),
                    "kwh": [round(v, 3) for v in kwh],
                }
            )
        return found

    async def _gas(
        self, days: list[date], bounds: list[float], heating: list[dict[str, Any]]
    ) -> tuple[dict[str, Any] | None, dict[str, Any] | None]:
        """The gas per day from the meter's readings, and tado's own estimate of it, when there are."""
        tado_energy = None
        if self.tado is not None and self.tado.linked:
            tariff = await self.tado.tariff()
            if tariff and self.gas is not None:
                per_unit = tariff["cents"] / 100
                self.gas.tariff(per_unit / self.gas.factor if tariff["unit"].lower().startswith("m") else per_unit)
            this, last = days[-1].strftime("%Y-%m"), days[0].strftime("%Y-%m")
            month, last_month = await self.tado.energy(this), await self.tado.energy(last)
            if month or last_month:
                tado_energy = {"month": month, "last_month": last_month}
        if self.gas is None:
            return None, tado_energy
        work = [sum(heater["hours_full"][i] for heater in heating) for i in range(len(days))]
        kwh, measured, rate = self.gas.per_day(bounds, work)
        return {**self.gas.describe(), "kwh": kwh, "measured": measured, "rate": rate}, tado_energy

    def devices(self) -> list[Device]:
        """The lights and small devices to work out, leaving out the appliances and what meters itself."""
        hub = self.toolbox.hub
        appliances = {e for a in self.toolbox.appliances() for e in a.entities}
        metered = {m.name for m in find_meters(hub.entities, hub.states, appliances)}
        return find_devices(hub.entities, appliances, metered)

    def forget(self) -> None:
        """Drop the cached report, so the next one is made anew (the heating's source changed)."""
        self._cache = None

    def _refreshed(self, report: dict[str, Any]) -> dict[str, Any]:
        """A cached report with what the appliances draw now brought up to date (it changes every minute)."""
        hub = self.toolbox.hub
        appliances = {a.id: a for a in self.toolbox.appliances()}
        consumers = []
        for consumer in report["consumers"]:
            block = self._live_blocks.get(consumer["id"]) if consumer.get("kind") == "block" else None
            if block is not None:
                live = self._shared_now(block)
                consumer = {
                    **consumer,
                    "parts": [{**part, "running_w": live.get(part["id"])} for part in consumer["parts"]],
                }
                consumers.append(consumer)
                continue
            appliance = appliances.get(consumer["id"])
            device = self._devices.get(consumer["id"])
            if appliance is not None and consumer["method"] == "estimated":
                running = _running(appliance, hub.states)
                consumer = {**consumer, "running_kw": self.toolbox.settings.kw_for(appliance) if running else 0.0}
            elif device is not None:
                consumer = {**consumer, "running_kw": round(draw_now(device, hub.states) / 1000, 4)}
            consumers.append(consumer)
        return {**report, "consumers": consumers}

    def rooms(self) -> dict[str, str]:
        """Which tado room each heater is, when the owner's tado account is linked."""
        if self.tado is None or not self.tado.linked or not self.tado.rooms:
            return {}
        hub = self.toolbox.hub
        labels = {}
        for entity_id in heaters(hub.states):
            info = hub.entities.get(entity_id) or {}
            name = (hub.states[entity_id].get("a") or {}).get("friendly_name")
            labels[entity_id] = [str(x) for x in (info.get("area"), info.get("device"), name) if x]
        return match_rooms(labels, self.tado.rooms)

    async def heating(self, start: float, end: float) -> list[dict[str, Any]]:
        """Each heater's work over [start, end] (end no later than now), as segments [[from, to, level]].

        A day tado has a report of is tado's; the others are worked out from the thermostat.
        """
        hub = self.toolbox.hub
        end = min(end, time.time())
        zone: tzinfo = self.toolbox.time_zone()
        rooms = self.rooms()
        found = []
        for entity_id in heaters(hub.states):
            rows = await hub.climate_history(entity_id, start, end)
            estimated = heating_segments(rows, start, end)
            method = _method(rows)
            room = rooms.get(entity_id)
            if room is not None and self.tado is not None:
                segments: list[list[float]] = []
                day = datetime.fromtimestamp(start, zone).date()
                told = False
                while (since := datetime(day.year, day.month, day.day, tzinfo=zone).timestamp()) < end:
                    until = (datetime(day.year, day.month, day.day, tzinfo=zone) + timedelta(days=1)).timestamp()
                    lo, hi = max(since, start), min(until, end)
                    reported = await self.tado.day(room, day)
                    source = estimated if reported is None else reported
                    told = told or reported is not None
                    segments += [[max(a, lo), min(b, hi), level] for a, b, level in source if b > lo and a < hi]
                    day += timedelta(days=1)
                estimated = merge(segments)
                method = "tado" if told else method
            found.append(
                {
                    "entity": entity_id,
                    "name": (hub.states[entity_id].get("a") or {}).get("friendly_name") or entity_id,
                    "method": method,
                    "segments": estimated,
                    "targets": set_points(rows, start, end),
                }
            )
        return found
