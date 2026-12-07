"""What the devices that do not meter themselves use, worked out from what they do.

- **Lights.** A bulb draws its power at full brightness (LIGHT_WATTS, by model, from
  the makers' sheets), less as it dims, and a little while off (STANDBY_W: a Wi-Fi
  bulb stays on the network). One switched off at the wall (unavailable) draws nothing.
- **Small devices.** A speaker, a streaming box or the robot draws one figure while
  it plays or cleans and a smaller one otherwise (DEVICE_WATTS). Only models with a
  known figure count: the rest are left to the bill's "not measured".

Home Assistant's recorder here keeps whether a light was on, not how bright it was,
so Atalaya looks at every device each minute (SAMPLE_SECONDS) and keeps the kWh of
each day and the stretches it watched (data/estimates/days.json). What it did not
watch (before it started, while it was down) is worked out from the history of
on and off, a light at LIGHT_LEVEL.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime, tzinfo
from pathlib import Path
from typing import Any

from aiohttp import web

log = logging.getLogger("atalaya")

SAMPLE_SECONDS = 60
SAVE_SECONDS = 600
MAX_GAP_SECONDS = 3 * SAMPLE_SECONDS  # a longer pause between two looks was not watched
KEEP_DAYS = 70
STANDBY_W = 0.5
LIGHT_LEVEL = 0.6  # how bright a light is taken to have been when only its on and off are known
DIM_FLOOR = 0.1  # the share of its full power a LED draws at the lowest brightness
DEFAULT_LIGHT_W = 9.0

# Full power by model (first match, lower case): LIFX's sheets, then common bulbs.
LIGHT_WATTS: list[tuple[str, float]] = [
    ("ceiling 13x26", 30.0),
    ("ceiling", 22.0),
    ("beam", 30.0),
    ("strip", 20.0),
    ("neon", 18.0),
    ("tube", 13.0),
    ("downlight", 13.0),
    ("a21", 16.0),
    ("br30", 11.0),
    ("a19", 11.0),
    ("a60", 9.0),
    ("mini", 9.0),
    ("candle", 6.0),
    ("filament", 5.0),
    ("gu10", 5.0),
]

# (domain, model in lower case) -> W while playing or cleaning, W otherwise, W when off or asleep.
DEVICE_WATTS: list[tuple[str, str, tuple[float, float, float]]] = [
    ("media_player", "apple tv", (3.0, 1.6, 0.3)),
    ("media_player", "homepod mini", (3.0, 1.0, 1.0)),
    ("media_player", "homepod", (8.0, 3.5, 3.5)),
    ("media_player", "echo studio", (8.0, 3.5, 3.5)),
    ("media_player", "echo show", (6.0, 3.5, 3.5)),
    ("media_player", "echo", (3.0, 1.3, 1.3)),
    ("vacuum", "", (45.0, 3.0, 3.0)),  # cleaning is the charge it will take back; docked, the station
]
_ACTIVE = frozenset({"playing", "cleaning", "returning", "mopping"})
_ASLEEP = frozenset({"off", "standby"})
_GONE = frozenset({"unavailable", "unknown", ""})


@dataclass
class Device:
    id: str  # the entity it is read from
    name: str
    area: str | None
    group: str  # "lights" or "devices"
    full_w: float  # a light: at full brightness
    profile: tuple[float, float, float] | None = None  # a device: active, idle, asleep


def light_watts(model: str | None) -> float:
    text = (model or "").lower()
    return next((watts for key, watts in LIGHT_WATTS if key in text), DEFAULT_LIGHT_W)


def device_profile(entity_id: str, model: str | None) -> tuple[float, float, float] | None:
    domain = entity_id.split(".", 1)[0]
    text = (model or "").lower()
    return next((watts for kind, key, watts in DEVICE_WATTS if kind == domain and key in text), None)


def find_devices(
    entities: dict[str, dict[str, Any]], skip: set[str], skip_devices: set[str] | None = None
) -> list[Device]:
    """One per light (a ceiling's parts are one device) and per known speaker, box or robot.

    `skip` are entities counted elsewhere (an appliance's), `skip_devices` devices with a meter of their own.
    """
    skip_devices = skip_devices or set()
    found: dict[str, Device] = {}
    for entity_id in sorted(entities, key=lambda e: (len(e), e)):
        info = entities[entity_id]
        device = info.get("device")
        if entity_id in skip or not device or device in skip_devices or info.get("hidden"):
            continue
        domain = entity_id.split(".", 1)[0]
        key = f"{domain}:{device}"
        if key in found:
            continue
        if domain == "light" and info.get("platform") != "group":
            found[key] = Device(entity_id, device, info.get("area"), "lights", light_watts(info.get("model")))
        elif (profile := device_profile(entity_id, info.get("model"))) is not None:
            found[key] = Device(entity_id, device, info.get("area"), "devices", profile[0], profile)
    return sorted(found.values(), key=lambda d: (d.group, d.name.lower()))


def draw(device: Device, state: str | None, brightness: Any = None) -> float:
    """What it draws in W in this state; a light's brightness 0-255, or None for LIGHT_LEVEL when on."""
    state = (state or "").lower()
    if device.profile is None:
        if state in _GONE:
            return 0.0
        if state != "on":
            return STANDBY_W
        try:
            level = min(1.0, max(0.0, float(brightness) / 255))
        except (TypeError, ValueError):
            level = LIGHT_LEVEL
        return round(device.full_w * (DIM_FLOOR + (1 - DIM_FLOOR) * level), 2)
    active, idle, asleep = device.profile
    return active if state in _ACTIVE else asleep if state in _ASLEEP else idle


def draw_now(device: Device, states: dict[str, dict[str, Any]]) -> float:
    state = states.get(device.id) or {}
    return draw(device, state.get("s"), (state.get("a") or {}).get("brightness"))


def _uncovered(since: float, until: float, spans: list[list[float]]) -> list[tuple[float, float]]:
    """The parts of [since, until) outside the spans (sorted, not overlapping)."""
    pieces = []
    for start, end in spans:
        if end <= since:
            continue
        if start >= until:
            break
        if start > since:
            pieces.append((since, start))
        since = max(since, end)
        if since >= until:
            return pieces
    if since < until:
        pieces.append((since, until))
    return pieces


def history_kwh(
    device: Device, changes: list[tuple[float, str]], bounds: list[float], spans: list[list[float]] | None = None
) -> list[float]:
    """kWh per window [bounds[i], bounds[i+1]) from the history of its states, leaving out the spans watched."""
    totals = [0.0] * (len(bounds) - 1)
    for index, (when, state) in enumerate(changes):
        since = max(when, bounds[0])
        until = min(changes[index + 1][0] if index + 1 < len(changes) else bounds[-1], bounds[-1])
        watts = draw(device, state)
        if until <= since or watts <= 0:
            continue
        for start, end in _uncovered(since, until, spans or []):
            for i in range(len(totals)):
                overlap = min(end, bounds[i + 1]) - max(start, bounds[i])
                if overlap > 0:
                    totals[i] += watts * overlap / 3_600_000
    return totals


class Estimates:
    """Looks at the devices each minute and keeps what each used per day."""

    def __init__(
        self,
        hub: Any,
        devices: Callable[[], list[Device]],
        zone: Callable[[], tzinfo],
        path: Path | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.hub = hub
        self.devices = devices
        self.zone = zone
        self.path = path
        self.clock = clock
        self.days: dict[str, dict[str, float]] = {}  # "2026-12-07" -> {entity: kWh}
        self.spans: list[list[float]] = []  # the stretches watched, [from, to]
        self._last: tuple[float, dict[str, float]] | None = None  # the last look: when, and the W of each
        self._saved = 0.0
        self._load()

    def sample(self) -> None:
        now = self.clock()
        drawn = {device.id: draw_now(device, self.hub.states) for device in self.devices()}
        if self._last is not None and 0 < now - self._last[0] <= MAX_GAP_SECONDS:
            since, before = self._last
            day = datetime.fromtimestamp((since + now) / 2, self.zone()).date().isoformat()
            used = self.days.setdefault(day, {})
            for entity_id, watts in before.items():
                used[entity_id] = used.get(entity_id, 0.0) + watts * (now - since) / 3_600_000
            if self.spans and self.spans[-1][1] == since:
                self.spans[-1][1] = now
            else:
                self.spans.append([since, now])
        self._last = (now, drawn)
        if now - self._saved >= SAVE_SECONDS:
            self.save()

    def kwh(self, entity_id: str, days: list[date]) -> list[float]:
        return [self.days.get(day.isoformat(), {}).get(entity_id, 0.0) for day in days]

    def save(self) -> None:
        now = self.clock()
        self._saved = now
        cutoff = now - KEEP_DAYS * 86400
        oldest = datetime.fromtimestamp(cutoff, self.zone()).date().isoformat()
        self.days = {day: used for day, used in self.days.items() if day >= oldest}
        self.spans = [span for span in self.spans if span[1] >= cutoff]
        if self.path is None:
            return
        try:
            data = {"days": {d: {e: round(k, 5) for e, k in u.items()} for d, u in self.days.items()}}
            self.path.write_text(json.dumps({**data, "spans": self.spans}))
        except OSError as error:
            log.warning("could not keep the estimates: %s", error)

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
            self.days = {str(d): {str(e): float(k) for e, k in u.items()} for d, u in data.get("days", {}).items()}
            self.spans = sorted([float(a), float(b)] for a, b in data.get("spans", []))
        except (OSError, ValueError, TypeError, AttributeError) as error:
            log.warning("could not read the estimates: %s", error)

    async def run(self) -> None:
        while True:
            try:
                self.sample()
            except Exception:  # noqa: BLE001 - the next look tries again
                log.exception("estimates sample failed")
            await asyncio.sleep(SAMPLE_SECONDS)


def setup(app: web.Application, estimates: Estimates | None) -> None:
    """Look at the devices while the app runs, and keep what they used when it stops."""
    tasks: list[asyncio.Task[None]] = []

    async def start(_app: web.Application) -> None:
        if estimates is not None:
            tasks.append(asyncio.create_task(estimates.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()
        if estimates is not None:
            estimates.save()

    app.on_startup.append(start)
    app.on_cleanup.append(stop)
