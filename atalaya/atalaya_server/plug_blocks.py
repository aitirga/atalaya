"""Devices behind a smart plug: the plug measures the whole block, Atalaya shares it out.

A plug that feeds a TV corner (the TV, the consoles, a streaming box, the router's
little friends) measures them all together. Gasto shows that block as one measured
row, and inside it what each device most likely drew:

- **Each device's estimate** comes from its state and a figure for each state
  (on, idle, asleep): the TV from its size (appliances.typical_kw), a console from
  the TV being on with the console's input, an Apple TV from what it plays
  (estimates.DEVICE_WATTS), and a device with nothing to go by at its standby.
- **The measurement is the truth.** The estimates are scaled down when they add up
  to more than the plug reads. When they add up to less, what is left goes to the
  devices that are in use (a TV brighter than its average), or, when nothing is in
  use, to «Otros».
- **«Otros»** (network gear, chargers…) first takes the block's base: what the plug
  reads with the TV off (a low percentile of its five-minute means over the last
  days, BASE_PERCENTILE), less what the devices draw asleep. A console downloading
  in rest mode shows up there too, since nothing says it is awake.

The devices behind a plug are no longer counted on their own: the block replaces
them in the report (spending.py), so nothing is counted twice. Before the plug
measured anything, their own estimates still count, inside the block.

The plug's switch is always on (it is there to measure): Atalaya hides it and never
turns it off (Hub.always_on).

**The base of the house** («Basal estimado») is what is always on and nothing measures: the
fridge, the router and the network's little boxes, the home server. Each line is a mean W
the whole day, every day (BASAL_DEFAULT, editable). The smart speakers are not here: they
are worked out already, one by one, from what they play (estimates.DEVICE_WATTS). A line
under BASAL_MIN_W (about 1 kWh a month) is not worth a line and is left out.

The blocks and the base are kept in data/estimates/blocks.json. With none kept, one is offered for
a plug whose device is named like a TV corner («tele», «TV»): its TV, the Apple TVs of
its room, the consoles the TV has inputs for, and an NVIDIA Shield the router knows.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from aiohttp import web

from .appliances import typical_kw
from .estimates import device_profile

log = logging.getLogger("atalaya")

BASE_PERCENTILE = 0.2  # of the five-minute means with the TV off: the always-on part, without the swings
BASE_DAYS = 3
BASE_MIN_SAMPLES = 3
MAX_MEMBERS = 16
MAX_W = 3000.0
OTHERS = "otros"

TV_STANDBY_W = 0.5  # an OLED asleep, network standby off (LG's sheets: ≤ 0.5 W)
# Consoles by the name of the TV input they are on: name, W in use, W asleep (rest mode).
# PS5 Pro: ~220-230 W in games, ~60-70 W in menus and apps (Digital Foundry's and Tom's Hardware's
# measurements), rest mode 1.5-6 W with the internet and USB power on: 200 W in use is a mix.
# Switch 2 docked: ~15-20 W playing, dock idle 1-3 W. Xbox Series X: ~150-170 W, 1-2 W asleep.
CONSOLES: list[tuple[re.Pattern[str], str, float, float]] = [
    # a bare «PlayStation» is the PS5 (the input renamed so Alexa can say it: «pon la PlayStation en la tele»)
    (re.compile(r"ps5|playstation(?! ?[1-4])", re.I), "PS5", 200.0, 4.0),
    (re.compile(r"ps4|playstation ?4", re.I), "PS4", 120.0, 3.0),
    (re.compile(r"switch ?2", re.I), "Switch 2", 18.0, 1.5),
    (re.compile(r"switch", re.I), "Switch", 13.0, 1.0),
    (re.compile(r"xbox", re.I), "Xbox", 150.0, 1.5),
]
# NVIDIA Shield TV (2019): ~5-10 W playing, ~1-2 W asleep (NVIDIA's forums, owners' meters).
SHIELD = ("NVIDIA Shield", 8.0, 1.5)
# The house's always-on base, mean W over the day. Sources:
# - A modern combined fridge-freezer (A-E label, ~300 l): 250-350 kWh a year on its EU label, ~0.85 kWh a day.
# - ASUS RT-AX86U: 10-12 W with Wi-Fi 6 busy (SmallNetBuilder and owners' meters), plus the SLZB-06U
#   Zigbee coordinator (~1 W, PoE/USB) and the tado bridge (~1 W): 13 W for «Red y router».
# - The Beelink mini PC running Home Assistant (N100 class): 7-10 W idle with its SSD: 9 W.
BASAL_DEFAULT: list[tuple[str, str, float]] = [
    ("nevera", "Nevera", 36.0),
    ("red", "Red y router", 13.0),
    ("servidor", "Servidor de casa", 9.0),
]
BASAL_MIN_W = 1.4  # ~1 kWh a month: below it a line is left out
MAX_BASAL = 12
_TV_NAME = re.compile(r"\btv\b|\btele\b|televis", re.I)
_ASLEEP = frozenset({"off", "standby", "unavailable", "unknown", ""})
_PLAYING = frozenset({"playing"})


@dataclass
class Member:
    id: str
    name: str
    kind: str  # "tv", "media" (an entity's state), "input" (a TV's input), "fixed" (nothing to go by)
    on_w: float
    standby_w: float
    idle_w: float | None = None  # "media": on but not playing
    entity: str | None = None  # "tv", "media": its media_player; "input": the TV's
    source: str | None = None  # "input": the TV's input it is on

    def describe(self) -> dict[str, Any]:
        found = {"id": self.id, "name": self.name, "kind": self.kind, "on_w": self.on_w, "standby_w": self.standby_w}
        for key in ("idle_w", "entity", "source"):
            if getattr(self, key) is not None:
                found[key] = getattr(self, key)
        return found


@dataclass
class Block:
    id: str
    name: str
    power: str  # the plug's power sensor
    switch: str | None = None  # the plug's switch: always on
    members: list[Member] = field(default_factory=list)

    def describe(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "name": self.name,
            "power": self.power,
            "switch": self.switch,
            "members": [member.describe() for member in self.members],
        }


# -- what each device draws ------------------------------------------------------------


def console_of(source: str | None) -> str | None:
    """The console a TV input's name stands for, if any."""
    for pattern, name, _on, _standby in CONSOLES:
        if pattern.search(source or ""):
            return name
    return None


def same_input(source: str | None, kept: str | None) -> bool:
    """Whether the TV is on a member's input: by name, or the same console under another name (a renamed input)."""
    if (source or "") == (kept or ""):
        return True
    console = console_of(source)
    return console is not None and console == console_of(kept)


def member_draw(member: Member, state: str | None, source: str | None = None) -> tuple[float, bool]:
    """W it draws and whether it is in use, from its entity's state (the TV's, and its input, for "input")."""
    state = (state or "").lower()
    if member.kind == "fixed":
        return member.standby_w, False
    if member.kind == "input":
        on = state not in _ASLEEP and same_input(source, member.source)
        return (member.on_w, True) if on else (member.standby_w, False)
    if member.kind == "media":
        if state in _PLAYING:
            return member.on_w, True
        if state in _ASLEEP:
            return member.standby_w, False
        return (member.idle_w if member.idle_w is not None else member.on_w), False
    return (member.on_w, True) if state not in _ASLEEP else (member.standby_w, False)


def draws_now(block: Block, states: dict[str, dict[str, Any]]) -> list[tuple[str, float, bool]]:
    found = []
    for member in block.members:
        current = states.get(member.entity or "") or {}
        source = (current.get("a") or {}).get("source")
        watts, active = member_draw(member, current.get("s"), source)
        found.append((member.id, watts, active))
    return found


def split(measured: float, parts: list[tuple[str, float, bool]], base: float | None) -> dict[str, float]:
    """The measured W shared out: {member id: W, OTHERS: W}, adding up to `measured` (never below 0)."""
    measured = max(0.0, measured)
    others = min(max(0.0, base or 0.0), measured)
    rest = measured - others
    total = sum(watts for _, watts, _ in parts)
    shared = {member: watts for member, watts, _ in parts}
    if total > rest:
        scale = rest / total if total > 0 else 0.0
        shared = {member: watts * scale for member, watts in shared.items()}
    else:
        extra = rest - total
        active = [(member, watts) for member, watts, on in parts if on and watts > 0]
        weight = sum(watts for _, watts in active)
        if active and weight > 0:
            for member, watts in active:
                shared[member] += extra * watts / weight
        else:
            others += extra
    shared[OTHERS] = others
    return shared


# -- the base, learnt from the plug's own history ----------------------------------------


def percentile(values: list[float], share: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(share * len(ordered)))]


def on_spans(changes: list[tuple[float, str]], until: float) -> list[tuple[float, float]]:
    """When an entity was on (not asleep), from its (when, state) changes."""
    spans = []
    for index, (when, state) in enumerate(changes):
        end = changes[index + 1][0] if index + 1 < len(changes) else until
        if state.lower() not in _ASLEEP and end > when:
            spans.append((when, end))
    return spans


def learn_base(block: Block, rows: list[tuple[float, float, float]], tv_on: list[tuple[float, float]]) -> float | None:
    """The always-on part: a low percentile of the plug's means with the TV off, less the devices asleep."""
    off = [mean for since, until, mean in rows if not any(a < until and b > since for a, b in tv_on)]
    if len(off) < BASE_MIN_SAMPLES:
        off = off or []
        low = min(off) if off else None
    else:
        low = percentile(off, BASE_PERCENTILE)
    if low is None:
        return None
    asleep = sum(member_draw(member, "off")[0] for member in block.members)
    return round(max(0.0, low - asleep), 2)


# -- the history: each period's mean shared out -------------------------------------------


Timeline = list[tuple[float, float, bool]]  # (from, W, in use), each until the next


def timeline(
    member: Member, changes: list[tuple[float, str]], rows: list[tuple[float, str, Any]], start: float
) -> Timeline:
    """What a member drew over time: from its entity's changes, or for an input from the TV's (state, source)."""
    if member.kind == "fixed":
        return [(start, member.standby_w, False)]
    if member.kind == "input":
        steps = [(when, *member_draw(member, state, source)) for when, state, source in rows]
    else:
        steps = [(when, *member_draw(member, state)) for when, state in changes]
    return steps or [(start, *member_draw(member, None))]


def mean_over(steps: Timeline, since: float, until: float) -> tuple[float, bool]:
    """Mean W over [since, until) and whether it was in use at all then."""
    total, used = 0.0, False
    for index, (when, watts, active) in enumerate(steps):
        end = steps[index + 1][0] if index + 1 < len(steps) else until
        lo, hi = max(when, since), min(end, until)
        if hi > lo:
            total += watts * (hi - lo)
            used = used or active
    if since < steps[0][0]:  # before the first change: as the first one
        total += steps[0][1] * (min(steps[0][0], until) - since)
    return total / (until - since) if until > since else 0.0, used


def shared_kwh(
    block: Block,
    rows: list[tuple[float, float, float]],
    timelines: dict[str, Timeline],
    base: float | None,
    bounds: list[float],
) -> dict[str, list[float]]:
    """kWh per member (and OTHERS) per window [bounds[i], bounds[i+1]), from the plug's mean of each period."""
    totals = {member.id: [0.0] * (len(bounds) - 1) for member in block.members}
    totals[OTHERS] = [0.0] * (len(bounds) - 1)
    for since, until, mean in rows:
        index = next((i for i in range(len(bounds) - 1) if bounds[i] <= since < bounds[i + 1]), None)
        if index is None or until <= since:
            continue
        parts = [(member.id, *mean_over(timelines[member.id], since, until)) for member in block.members]
        for member, watts in split(mean, parts, base).items():
            totals[member][index] += watts * (until - since) / 3_600_000
    return totals


# -- what is kept, and what is offered -----------------------------------------------------


def _number(value: Any, what: str, low: float = 0.0, high: float = MAX_W) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise ValueError(f"{what} must be a number") from error
    if not low <= number <= high:
        raise ValueError(f"{what} must be between {low:g} and {high:g}")
    return round(number, 2)


def _text(value: Any, what: str, limit: int = 60) -> str:
    text = str(value or "").strip()
    if not text or len(text) > limit:
        raise ValueError(f"{what} must have 1 to {limit} characters")
    return text


_ID = re.compile(r"^[a-z0-9_]{1,40}$")
_ENTITY = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")


def parse_block(raw: Any) -> Block:
    """A block as the browser sends it, checked."""
    if not isinstance(raw, dict):
        raise ValueError("a block must be an object")
    power = str(raw.get("power") or "")
    switch = raw.get("switch")
    if not _ENTITY.match(power) or not power.startswith("sensor."):
        raise ValueError("power must be a sensor")
    if switch is not None and (
        not isinstance(switch, str) or not _ENTITY.match(switch) or not switch.startswith("switch.")
    ):
        raise ValueError("switch must be a switch")
    members_raw = raw.get("members") or []
    if not isinstance(members_raw, list) or len(members_raw) > MAX_MEMBERS:
        raise ValueError(f"a block has at most {MAX_MEMBERS} devices")
    members, seen = [], set()
    for item in members_raw:
        if not isinstance(item, dict):
            raise ValueError("a device must be an object")
        member_id = str(item.get("id") or "")
        kind = str(item.get("kind") or "fixed")
        if not _ID.match(member_id) or member_id in seen or member_id == OTHERS:
            raise ValueError(f"bad device id {member_id!r}")
        if kind not in ("tv", "media", "input", "fixed"):
            raise ValueError(f"bad kind {kind!r}")
        entity = item.get("entity")
        if kind != "fixed" and (not isinstance(entity, str) or not _ENTITY.match(entity)):
            raise ValueError(f"{member_id} needs its entity")
        seen.add(member_id)
        members.append(
            Member(
                id=member_id,
                name=_text(item.get("name"), "name"),
                kind=kind,
                on_w=_number(item.get("on_w"), "on_w"),
                standby_w=_number(item.get("standby_w"), "standby_w"),
                idle_w=None if item.get("idle_w") is None else _number(item.get("idle_w"), "idle_w"),
                entity=entity if kind != "fixed" else None,
                source=_text(item.get("source"), "source", 80) if kind == "input" else None,
            )
        )
    block_id = str(raw.get("id") or "")
    if not _ID.match(block_id):
        raise ValueError("bad block id")
    return Block(block_id, _text(raw.get("name"), "name"), power, switch, members)


def _slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", text.lower()).strip("_")[:40] or "aparato"


def suggest(hub: Any, appliances: list[Any]) -> list[Block]:
    """A block for each plug named like a TV corner, with what is likely behind it."""
    blocks = []
    for power, info in sorted(hub.entities.items()):
        attributes = (hub.states.get(power) or {}).get("a") or {}
        device = info.get("device") or ""
        if not power.startswith("sensor.") or attributes.get("device_class") != "power" or not _TV_NAME.search(device):
            continue
        area = info.get("area")
        switch = next(
            (
                e
                for e, i in hub.entities.items()
                if e.startswith("switch.") and i.get("device") == device and not i.get("category")
            ),
            None,
        )
        members: list[Member] = []
        tvs = [a for a in appliances if a.kind == "tv" and a.area == area and a.roles.get("media")]
        for tv in tvs[:1]:
            entity = tv.roles["media"]
            members.append(Member("tele", tv.name, "tv", round(typical_kw(tv) * 1000, 1), TV_STANDBY_W, entity=entity))
            for source in ((hub.states.get(entity) or {}).get("a") or {}).get("source_list") or []:
                for pattern, name, on_w, standby_w in CONSOLES:
                    if pattern.search(source):
                        if not any(m.name == name for m in members):
                            members.append(
                                Member(_slug(name), name, "input", on_w, standby_w, entity=entity, source=source)
                            )
                        break
        for entity, entity_info in sorted(hub.entities.items()):
            if not entity.startswith("media_player.") or entity_info.get("area") != area:
                continue
            profile = device_profile(entity, entity_info.get("model"))
            if profile and "apple tv" in str(entity_info.get("model") or "").lower():
                active, idle, asleep = profile
                name = entity_info.get("device") or "Apple TV"
                members.append(Member(_slug(name), name, "media", active, asleep, idle_w=idle, entity=entity))
        if any("shield" in str(name).lower() for name in (getattr(hub, "lan_names", {}) or {}).values()):
            members.append(Member("shield", SHIELD[0], "fixed", SHIELD[1], SHIELD[2]))
        blocks.append(Block(_slug(device), device, power, switch, members))
    return blocks


@dataclass
class Basal:
    id: str
    name: str
    watts: float

    def describe(self) -> dict[str, Any]:
        return {"id": self.id, "name": self.name, "watts": self.watts}


def parse_basal(raw: Any) -> list[Basal]:
    if not isinstance(raw, list) or len(raw) > MAX_BASAL:
        raise ValueError(f"the base has at most {MAX_BASAL} lines")
    lines, seen = [], set()
    for item in raw:
        if not isinstance(item, dict):
            raise ValueError("a line must be an object")
        name = _text(item.get("name"), "name")
        line_id = str(item.get("id") or _slug(name))
        if not _ID.match(line_id) or line_id in seen:
            raise ValueError(f"bad line id {line_id!r}")
        seen.add(line_id)
        lines.append(Basal(line_id, name, _number(item.get("watts"), "watts", 0.0, 500.0)))
    return lines


class Blocks:
    """The blocks kept (or suggested while none are), and the house's base."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self.kept: list[Block] | None = None
        self.basal: list[Basal] = [Basal(*line) for line in BASAL_DEFAULT]
        self._load()

    def current(self, hub: Any, appliances: list[Any]) -> list[Block]:
        return self.kept if self.kept is not None else suggest(hub, appliances)

    def counted_basal(self) -> list[Basal]:
        """The base's lines worth a line (BASAL_MIN_W or more)."""
        return [line for line in self.basal if line.watts >= BASAL_MIN_W]

    def save(self, blocks: list[Block] | None = None, basal: list[Basal] | None = None) -> None:
        if blocks is not None:
            self.kept = blocks
        if basal is not None:
            self.basal = basal
        if self.path is None:
            return
        data: dict[str, Any] = {"basal": [line.describe() for line in self.basal]}
        if self.kept is not None:
            data["blocks"] = [block.describe() for block in self.kept]
        try:
            self.path.write_text(json.dumps(data, ensure_ascii=False))
        except OSError as error:
            log.warning("could not keep the plug blocks: %s", error)

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
            if "blocks" in data:
                self.kept = [parse_block(raw) for raw in data.get("blocks") or []]
            if "basal" in data:
                self.basal = parse_basal(data["basal"])
        except (OSError, ValueError, TypeError) as error:
            log.warning("could not read the plug blocks: %s", error)


PROTECT_SECONDS = 300


def setup(app: web.Application, protect: Callable[[], Any]) -> None:
    """Keep the plugs' switches on from the start, and again every few minutes (a new plug, a new block)."""
    tasks: list[asyncio.Task[None]] = []

    async def keep() -> None:
        await asyncio.sleep(20)  # Home Assistant's registries come first
        while True:
            try:
                protect()
            except Exception:  # noqa: BLE001 - the next round tries again
                log.exception("could not keep the plugs on")
            await asyncio.sleep(PROTECT_SECONDS)

    async def start(_app: web.Application) -> None:
        tasks.append(asyncio.create_task(keep()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app.on_startup.append(start)
    app.on_cleanup.append(stop)
