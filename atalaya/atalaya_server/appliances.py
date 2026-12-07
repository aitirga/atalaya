"""Kitchen and laundry appliances, and the TV: what each one is doing, how to drive it, what it costs.

They come from Home Assistant integrations that Atalaya does not configure:
Home Connect (Bosch oven, hob, dishwasher), LG ThinQ (washer), LG webOS (TV)
and Cookidoo (Thermomix). An appliance is the entities of one device of those
integrations, sorted into roles by the suffix Home Assistant gives them, so a
new model with an extra sensor still works.

None of these appliances reports how much electricity it uses. The energy here
is an estimate: the time each one spent running, from Home Assistant's history,
times an average power for its kind. A real energy sensor on the device, when
there is one, takes precedence.
"""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

PLATFORMS = frozenset({"home_connect", "lg_thinq", "webostv", "cookidoo"})

# Average power while running, in kW. Rough figures from EU energy labels and
# typical cycles: an oven heats up hard then holds, a dishwasher mostly heats
# water at the start, a washer at 40 °C uses about 0.6 kWh in 1.5 h.
AVERAGE_KW: dict[str, float] = {
    "oven": 1.2,
    "hob": 1.4,
    "dishwasher": 0.4,
    "washer": 0.45,
    "dryer": 1.5,
    "tv": 0.09,
    "coffee": 1.0,
    "fridge": 0.05,
    "thermomix": 0.5,
    "appliance": 0.5,
}

TV_W_PER_SQUARE_INCH = 0.026  # what a TV draws watching, by its diagonal squared: 55" ~80 W, 77" ~155 W
_INCHES = re.compile(r"(?:^|[A-Z])(\d{2})(?=[A-Z])")


def typical_kw(appliance: Appliance) -> float:
    """Its average power while running: a TV's from the size its model gives (OLED77... is 77"), else its kind's."""
    if appliance.kind == "tv" and appliance.model:
        match = _INCHES.search(appliance.model.upper())
        if match and 24 <= int(match.group(1)) <= 100:
            return round(TV_W_PER_SQUARE_INCH * int(match.group(1)) ** 2 / 1000, 3)
    return AVERAGE_KW.get(appliance.kind, AVERAGE_KW["appliance"])


def progressing(value: Any) -> bool:
    """Whether a program's progress (0-100) says it is under way: the only sign some dishwashers give."""
    try:
        return 0 < float(value) < 100
    except (TypeError, ValueError):
        return False


_KIND_BY_NAME: list[tuple[str, re.Pattern[str]]] = [
    ("dishwasher", re.compile(r"lavavajillas|dishwasher|sp[uü]lmaschine", re.I)),
    ("dryer", re.compile(r"secadora|dryer|trockner", re.I)),
    ("washer", re.compile(r"lavadora|washer|washing|waschmaschine", re.I)),
    ("hob", re.compile(r"placa|inducci|vitro|hob|cooktop|kochfeld", re.I)),
    ("oven", re.compile(r"horno|oven|backofen", re.I)),
    ("coffee", re.compile(r"cafetera|coffee|kaffee", re.I)),
    ("fridge", re.compile(r"nevera|frigor|fridge|refrigerator|freezer|congelador", re.I)),
    ("thermomix", re.compile(r"thermomix|cookidoo|tm[567]\b", re.I)),
    ("tv", re.compile(r"\btv\b|tele|televis|webos|oled", re.I)),
]

# Home Connect names its programs after the appliance type.
_KIND_BY_PROGRAM = [
    ("cooking_oven", "oven"),
    ("dishcare_dishwasher", "dishwasher"),
    ("laundry_care_washer_dryer", "washer"),
    ("laundry_care_washer", "washer"),
    ("laundry_care_dryer", "dryer"),
    ("consumer_products_coffee_maker", "coffee"),
    ("cooking_hood", "appliance"),
]

# Operation states. Home Connect: inactive, ready, delayedstart, run, pause,
# actionrequired, finished, error, aborting. LG ThinQ washers report many
# phases (detecting, running, rinsing, spinning...); anything not idle is running.
_HC_RUNNING = frozenset({"run"})
_HC_ACTIVE = frozenset({"run", "pause", "delayedstart", "actionrequired", "finished", "aborting", "error"})
_LG_IDLE = frozenset(
    {
        "power_off",
        "initial",
        "end",
        "sleep",
        "standby",
        "pause",
        "reservation",
        "reserved",
        "error",
        "off",
        "unknown",
        "unavailable",
    }
)
_TV_ON = frozenset({"on", "playing", "paused", "idle", "buffering"})

# role: (domain, suffixes). The first suffix that matches wins.
_ROLES: dict[str, tuple[str, tuple[str, ...]]] = {
    "status": ("sensor", ("_operation_state", "_current_status", "_run_state", "_state")),
    "program": ("select", ("_selected_program", "_program")),
    "active_program": ("select", ("_active_program",)),
    "operation": ("select", ("_operation",)),
    "finish": ("sensor", ("_program_finish_time", "_finish_time")),
    # LG ThinQ calls its finish time "remaining time": a timestamp, not minutes (status() reads both).
    "remaining": ("sensor", ("_remaining_time", "_remain_time")),
    "total": ("sensor", ("_total_time",)),  # how long the whole cycle takes (LG ThinQ), for its progress
    "progress": ("sensor", ("_program_progress", "_progress")),
    "temperature": ("sensor", ("_current_oven_cavity_temperature", "_cavity_temperature", "_temperature")),
    "setpoint": ("number", ("_setpoint_temperature", "_target_temperature")),
    "duration": ("number", ("_duration",)),
    "alarm": ("number", ("_alarm_clock",)),  # an oven's kitchen timer, in seconds
    "power": ("switch", ("_power",)),
    "door": ("binary_sensor", ("_door",)),
    "door_state": ("sensor", ("_door",)),  # Home Connect's door as closed / open / locked
    "remote_start": ("binary_sensor", ("_remote_start", "_remote_start_allowance", "_remote_control_start_allowed")),
    "remote_control": ("binary_sensor", ("_remote_control",)),
    "stop": ("button", ("_stop_program", "_stop")),
    "pause": ("button", ("_pause_program", "_pause")),
    "resume": ("button", ("_resume_program", "_resume")),
    "start": ("button", ("_start_program", "_start")),
    "energy_forecast": ("sensor", ("_energy_forecast",)),
    # LG ThinQ meters some appliances: energy so far today and this month.
    "energy_today": ("sensor", ("_energy_today",)),
    "energy_month": ("sensor", ("_energy_this_month",)),
    "water_forecast": ("sensor", ("_water_forecast",)),
    "media": ("media_player", ("",)),
    "shopping": ("todo", ("_shopping_list", "_shopping")),
    "extra_items": ("todo", ("_additional_purchases", "_additional_items")),
}


@dataclass
class Appliance:
    id: str
    name: str
    kind: str
    platform: str
    area: str | None
    roles: dict[str, str] = field(default_factory=dict)
    energy_sensor: str | None = None
    entities: list[str] = field(default_factory=list)
    # A TV with a streaming box on one of its inputs (see attach_streamers): the input's name on the TV.
    streamer_input: str | None = None
    model: str | None = None

    def describe(self) -> dict[str, Any]:
        described = {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "platform": self.platform,
            "area": self.area,
            "roles": self.roles,
            "energy_sensor": self.energy_sensor,
        }
        if self.streamer_input:
            described["streamer_input"] = self.streamer_input
        return described


def _slug(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "_", plain.lower()).strip("_") or "appliance"


def _kind(name: str, platform: str, entity_ids: list[str], states: dict[str, dict[str, Any]]) -> str:
    if platform == "webostv":
        return "tv"
    if platform == "cookidoo":
        return "thermomix"
    for entity_id in entity_ids:
        if entity_id.startswith("select."):
            options = " ".join(str(o) for o in (states.get(entity_id, {}).get("a", {}).get("options") or []))
            for prefix, kind in _KIND_BY_PROGRAM:
                if prefix in options:
                    return kind
    for kind, pattern in _KIND_BY_NAME:
        if pattern.search(name):
            return kind
    return "washer" if platform == "lg_thinq" else "appliance"


def find_appliances(entities: dict[str, dict[str, Any]], states: dict[str, dict[str, Any]]) -> list[Appliance]:
    """Group the entities of the appliance integrations into one Appliance per device."""
    devices: dict[tuple[str, str], list[str]] = {}
    for entity_id, entry in entities.items():
        platform = entry.get("platform")
        if platform not in PLATFORMS or entity_id not in states:
            continue
        device = entry.get("device") or entry.get("name") or entity_id
        devices.setdefault((platform, device), []).append(entity_id)

    found: list[Appliance] = []
    taken: set[str] = set()
    for (platform, device), entity_ids in sorted(devices.items(), key=lambda item: item[0][1].lower()):
        entity_ids.sort()
        kind = _kind(device, platform, entity_ids, states)
        slug = _slug(device)
        while slug in taken:
            slug += "_2"
        taken.add(slug)
        areas = [entities[e].get("area") for e in entity_ids if entities[e].get("area")]
        appliance = Appliance(
            id=slug,
            name=device,
            kind=kind,
            platform=platform,
            area=areas[0] if areas else None,
            entities=entity_ids,
            model=next((entities[e]["model"] for e in entity_ids if entities[e].get("model")), None),
        )
        for role, (domain, suffixes) in _ROLES.items():
            for suffix in suffixes:
                match = next((e for e in entity_ids if e.startswith(f"{domain}.") and e.endswith(suffix)), None)
                if match and match not in appliance.roles.values():
                    appliance.roles[role] = match
                    break
        # A meter that only goes up (or resets at midnight) can be read as deltas; "last month" cannot.
        appliance.energy_sensor = appliance.roles.get("energy_today") or next(
            (
                e
                for e in entity_ids
                if e.startswith("sensor.")
                and states[e]["a"].get("device_class") == "energy"
                and states[e]["a"].get("state_class") == "total_increasing"
                and states[e]["a"].get("unit_of_measurement") in ("kWh", "Wh")
            ),
            None,
        )
        if kind == "thermomix" and platform == "cookidoo":
            appliance.name = "Thermomix"  # the integration names its device after the service
        found.append(appliance)
    order = list(AVERAGE_KW)
    found.sort(key=lambda item: (order.index(item.kind) if item.kind in order else len(order), item.name.lower()))
    attach_streamers(found, entities, states)
    return found


# ---- the box on the TV ---------------------------------------------------------------------

# Home Assistant's apple_tv integration also brings the HomePods: only an Apple TV plays on a TV.
_STREAMER_MODEL = re.compile(r"apple\s*tv", re.I)
# The TV's input the box is on, as webOS names it: an Apple TV over HDMI-CEC reads «Apple OTT»
# (com.webos.app.hdmi2 here), but only while it is the TV's input: otherwise the list says «HDMI 2».
# «Apple TV» on its own is LG's app of Apple TV+, not the box: it never counts as the box's input.
_STREAMER_INPUTS = (
    re.compile(r"^apple\s*ott$", re.I),
    re.compile(r"hdmi.*apple|apple.*hdmi", re.I),
    re.compile(r"^apple\s*tv\s*(4k|hd)$", re.I),
)


def is_streamer_input(source: Any) -> bool:
    """Whether a TV's source is the HDMI input of an Apple TV (not LG's Apple TV+ app)."""
    return isinstance(source, str) and any(pattern.search(source) for pattern in _STREAMER_INPUTS)


def is_streamer(entry: dict[str, Any]) -> bool:
    """An Apple TV (a box that plays on a TV), not a HomePod, from its entity registry entry."""
    return entry.get("platform") == "apple_tv" and bool(_STREAMER_MODEL.search(str(entry.get("model") or "")))


def attach_streamers(found: list[Appliance], entities: dict[str, dict[str, Any]], states: dict[str, Any]) -> None:
    """Join each Apple TV to the TV of its room (or the only TV), so both are one block.

    The TV gets the roles `streamer` (the Apple TV's media player: apps, what is on) and
    `streamer_remote` (its remote: wake it, press keys), and the input it is on.
    """
    tvs = [item for item in found if item.kind == "tv" and "media" in item.roles]
    for entity_id, entry in sorted(entities.items()):
        if not entity_id.startswith("media_player.") or entity_id not in states or not is_streamer(entry):
            continue
        free = [tv for tv in tvs if "streamer" not in tv.roles]
        tv = next((item for item in free if item.area and item.area == entry.get("area")), None)
        if tv is None and len(tvs) == 1 and free:
            tv = free[0]
        if tv is None:
            continue
        tv.roles["streamer"] = entity_id
        remote = next(
            (
                other
                for other, info in sorted(entities.items())
                if other.startswith("remote.")
                and info.get("platform") == "apple_tv"
                and info.get("device") == entry.get("device")
                and other in states
            ),
            None,
        )
        if remote:
            tv.roles["streamer_remote"] = remote
        sources = [str(s) for s in (states[tv.roles["media"]]["a"].get("source_list") or [])]
        tv.streamer_input = next((s for pattern in _STREAMER_INPUTS for s in sources if pattern.search(s)), None)


def now_playing(states: dict[str, dict[str, Any]], entity_id: str | None) -> dict[str, Any] | None:
    """What a media player shows: the app, and the series, season and episode when the app says them."""
    state = states.get(entity_id or "")
    if not state or state["s"] in ("off", "standby", "unavailable", "unknown"):
        return None
    attributes = state["a"]
    playing = {
        "state": state["s"],
        "app": attributes.get("app_name"),
        "title": attributes.get("media_title"),
        "series": attributes.get("media_series_title"),
        "season": attributes.get("media_season"),
        "episode": attributes.get("media_episode"),
        "artist": attributes.get("media_artist"),
        "duration_s": attributes.get("media_duration"),
        "position_s": attributes.get("media_position"),
    }
    return {key: value for key, value in playing.items() if value not in (None, "")}


def normalize_state(value: Any) -> str:
    """Home Connect used to report "BSH.Common.EnumType.OperationState.Run"; newer releases say "run"."""
    text = str(value or "").strip()
    return text.rsplit(".", 1)[-1].lower() if text else ""


def is_running(appliance: Appliance, state: str) -> bool:
    state = normalize_state(state)
    if appliance.kind == "tv":
        return state in _TV_ON
    if appliance.platform == "lg_thinq":
        return bool(state) and state not in _LG_IDLE
    return state in _HC_RUNNING


def _value(states: dict[str, dict[str, Any]], entity_id: str | None) -> Any:
    if not entity_id or entity_id not in states:
        return None
    value = states[entity_id]["s"]
    return None if value in ("unknown", "unavailable", None) else value


def program_label(program: str | None) -> str | None:
    """'dishcare_dishwasher_program_eco_50' reads as 'Eco 50'."""
    if not program:
        return None
    text = str(program)
    for marker in ("_program_", "_programme_"):
        if marker in text:
            text = text.split(marker, 1)[1]
            break
    for prefix in ("heating_mode_", "auto_", "pre_"):
        if text.startswith(prefix) and len(text) > len(prefix):
            text = text[len(prefix) :]
            break
    text = text.replace("_", " ").strip()
    return text[:1].upper() + text[1:]


def status(appliance: Appliance, states: dict[str, dict[str, Any]], now: datetime | None = None) -> dict[str, Any]:
    """What the appliance is doing now, as plain values for a person or a model to read."""
    roles = appliance.roles
    raw = _value(states, roles.get("status")) or _value(states, roles.get("media"))
    power = _value(states, roles.get("power"))
    state = normalize_state(raw) or ("off" if power == "off" else "on" if power == "on" else "")
    source = roles.get("status") or roles.get("media")
    if not state and source in states and states[source]["s"] == "unavailable":
        # Switched off at the wall, or off the Wi-Fi: the cloud cannot reach it. An LG washer leaves
        # the cloud whenever it is switched off, so for it that is simply off.
        state = "power_off" if appliance.platform == "lg_thinq" else "offline"
    program = _value(states, roles.get("active_program")) or _value(states, roles.get("program"))
    remaining_min = remaining_minutes(states, roles, now)
    progress = _value(states, roles.get("progress"))
    if progress is None and remaining_min is not None and is_running(appliance, state):
        progress = progress_from(_float(_value(states, roles.get("total"))), remaining_min)
    result: dict[str, Any] = {
        "id": appliance.id,
        "name": appliance.name,
        "kind": appliance.kind,
        "state": state or "unknown",
        "running": is_running(appliance, state),
        "active": appliance.kind != "tv" and (state in _HC_ACTIVE or is_running(appliance, state)),
        "program": program,
        "program_label": program_label(program),
        "remaining_minutes": round(remaining_min) if remaining_min is not None else None,
        "progress_pct": _float(progress),
        "door": _value(states, roles.get("door")),
        "remote_start": _value(states, roles.get("remote_start")),
        "temperature": _float(_value(states, roles.get("temperature"))),
        "setpoint": _float(_value(states, roles.get("setpoint"))),
        "power": power,
        "programs": (
            states[roles["program"]]["a"].get("options")
            if roles.get("program") in states
            else states[roles["active_program"]]["a"].get("options")
            if roles.get("active_program") in states
            else None
        ),
    }
    if appliance.kind == "tv":
        attributes = states.get(roles.get("media", ""), {}).get("a", {})
        result.update(
            source=attributes.get("source"),
            sources=attributes.get("source_list"),
            volume=attributes.get("volume_level"),
            title=attributes.get("media_title"),
        )
        if "streamer" in roles:
            on_box = bool(appliance.streamer_input) and attributes.get("source") == appliance.streamer_input
            result.update(
                streamer=roles["streamer"],
                streamer_input=appliance.streamer_input,
                streamer_on_screen=on_box,
                streamer_apps=states.get(roles["streamer"], {}).get("a", {}).get("source_list"),
                streamer_playing=now_playing(states, roles["streamer"]),
            )
    if appliance.kind == "thermomix":
        result["shopping_items"] = _float(_value(states, roles.get("shopping")))
    return result


def _minutes_until(text: Any, now: datetime | None) -> float | None:
    """Minutes from now to a time written as ISO, None when it is not one."""
    try:
        end = datetime.fromisoformat(str(text))
    except ValueError:
        return None
    if end.tzinfo is None:
        end = end.astimezone()  # a time without its zone is the house's
    return max(0.0, (end - (now or datetime.now(end.tzinfo))).total_seconds() / 60)


def remaining_minutes(
    states: dict[str, dict[str, Any]], roles: dict[str, str], now: datetime | None = None
) -> float | None:
    """The minutes left: from the finish time, or from the time left, which LG ThinQ gives as the finish time too."""
    finish = _value(states, roles.get("finish"))
    if finish:
        left = _minutes_until(finish, now)
        if left is not None:
            return left
    remaining = _value(states, roles.get("remaining"))
    if remaining is None:
        return None
    left = _minutes_until(remaining, now)
    if left is not None:
        return left
    try:
        unit = states[roles["remaining"]]["a"].get("unit_of_measurement") or "min"
        return float(remaining) * {"h": 60, "s": 1 / 60}.get(unit, 1)
    except (TypeError, ValueError):
        return None


def progress_from(total_min: float | None, remaining_min: float) -> float | None:
    """How far along a cycle is, in percent, from how long it takes and how long is left."""
    if not total_min or total_min <= 0:
        return None
    return round(max(0.0, min(100.0, (total_min - remaining_min) / total_min * 100)), 1)


def _float(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def capabilities(appliance: Appliance) -> list[str]:
    """The actions this appliance accepts, and the catches, in words a model can follow."""
    roles = appliance.roles
    notes: list[str] = []
    if "active_program" in roles or "program" in roles:
        notes.append(
            "start a program (Home Connect needs 'remote start' switched on at the appliance itself, "
            "and the door closed)"
        )
    if "operation" in roles:
        notes.append(
            "start/stop the cycle chosen on the machine's own panel; the course cannot be chosen remotely, "
            "and remote start must be enabled on the machine after loading it"
        )
    for role, words in (("pause", "pause"), ("resume", "resume"), ("stop", "stop the program"), ("power", "power")):
        if role in roles:
            notes.append(words)
    if "setpoint" in roles:
        notes.append("set the target temperature")
    if appliance.kind == "hob":
        notes.append("hobs are read-only for safety: they cannot be switched on remotely")
    if appliance.kind == "tv":
        notes.append("power, volume, mute, play/pause and input source")
        if "streamer" in roles:
            notes.append(
                "an Apple TV on the TV: open one of its apps (streamer_apps) with tv_open_app, which also turns "
                "the TV on and puts the Apple TV's input"
            )
    if appliance.kind == "thermomix":
        notes.append("Cookidoo has no live machine state: shopping list only (add items)")
    return notes


@dataclass
class Control:
    """One service call, already checked against what the appliance has."""

    domain: str
    service: str
    entity_id: str
    data: dict[str, Any]


class ApplianceError(ValueError):
    pass


ACTIONS = ("start", "stop", "pause", "resume", "power_on", "power_off", "select_program", "set_temperature")


def control(
    appliance: Appliance,
    action: str,
    program: str | None = None,
    value: float | None = None,
    selected: str | None = None,
) -> Control:
    """Turn an action on an appliance into the service call that does it.

    `selected` is the program already chosen on the appliance, which "start"
    runs when no program is named.
    """
    roles = appliance.roles
    if appliance.kind == "hob" and action in ("start", "power_on", "select_program", "set_temperature"):
        raise ApplianceError("a hob cannot be switched on remotely")
    if action == "start":
        if "operation" in roles:
            return Control("select", "select_option", roles["operation"], {"option": "start"})
        target = roles.get("active_program")
        if target is None:
            if "start" in roles:
                return Control("button", "press", roles["start"], {})
            raise ApplianceError(f"{appliance.name} cannot start a program remotely")
        chosen = program or selected
        if not chosen:
            raise ApplianceError("say which program to start")
        return Control("select", "select_option", target, {"option": chosen})
    if action == "select_program":
        target = roles.get("program") or roles.get("active_program")
        if target is None or not program:
            raise ApplianceError("this appliance has no program to choose")
        return Control("select", "select_option", target, {"option": program})
    if action in ("stop", "pause", "resume"):
        if action in roles:
            return Control("button", "press", roles[action], {})
        if "operation" in roles and action in ("stop", "pause"):
            return Control("select", "select_option", roles["operation"], {"option": "stop"})
        if appliance.kind == "tv" and "media" in roles:
            service = {"stop": "media_stop", "pause": "media_pause", "resume": "media_play"}[action]
            return Control("media_player", service, roles["media"], {})
        raise ApplianceError(f"{appliance.name} cannot {action}")
    if action in ("power_on", "power_off"):
        turn = "turn_on" if action == "power_on" else "turn_off"
        if "power" in roles:
            return Control("switch", turn, roles["power"], {})
        if "media" in roles:
            return Control("media_player", turn, roles["media"], {})
        if action == "power_off" and "operation" in roles:
            return Control("select", "select_option", roles["operation"], {"option": "power_off"})
        raise ApplianceError(f"{appliance.name} has no power control")
    if action == "set_temperature":
        if "setpoint" not in roles or value is None:
            raise ApplianceError("this appliance has no temperature to set")
        return Control("number", "set_value", roles["setpoint"], {"value": value})
    raise ApplianceError(f"unknown action {action!r}; one of {', '.join(ACTIONS)}")


def running_hours(
    appliance: Appliance,
    changes: list[tuple[float, str]],
    start: float,
    end: float,
    buckets: list[float],
    running: Callable[[str], bool] | None = None,
) -> list[float]:
    """Hours spent running inside each window [buckets[i], buckets[i+1]), from a state history.

    `changes` are (timestamp, state) in time order; the first one holds the
    state at `start`. `running` tells a running state from the others (by default, is_running).
    """
    hours = [0.0] * (len(buckets) - 1)
    for index, (when, value) in enumerate(changes):
        if not (running(value) if running is not None else is_running(appliance, value)):
            continue
        since = max(when, start)
        until = min(changes[index + 1][0] if index + 1 < len(changes) else end, end)
        for i in range(len(hours)):
            overlap = min(until, buckets[i + 1]) - max(since, buckets[i])
            if overlap > 0:
                hours[i] += overlap / 3600
    return hours
