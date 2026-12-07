"""The oven, run through the house's own Home Assistant scripts: start it with a program, a temperature, a
duration and a delayed start, give it more time, change its temperature, pause, resume, stop, switch it off,
and set its kitchen timer.

Home Connect's service takes options the dashboard's flat service calls cannot carry (and a device id), so the
house keeps one script per action in Home Assistant (`script.horno_*`, made by atalaya-backups/horno.py) and
everybody uses them: this page, the assistant and Alexa. Without those scripts the oven keeps the plain
controls every appliance has (appliances.py).

Tested on a Bosch HRG7361B1: a program's duration (number.*_duration) is its total since it started, which is
why «more time» is the script's job (it adds to that total).
"""

from __future__ import annotations

import time
import unicodedata
from datetime import datetime
from typing import Any

from .appliances import Appliance, remaining_minutes
from .hub import Hub, log

# action -> the house's script (script.<name>)
SCRIPTS = {
    "start": "horno_encender",
    "temperature": "horno_temperatura",
    "more_time": "horno_mas_tiempo",
    "pause": "horno_pausar",
    "resume": "horno_reanudar",
    "stop": "horno_parar",
    "power_off": "horno_apagar",
    "timer": "horno_temporizador",
}
ACTIONS = tuple(SCRIPTS)

# The scripts' program names (their «programa» field) and Home Connect's.
PROGRAMS = {
    "aire caliente": "cooking_oven_program_heating_mode_hot_air",
    "convencional": "cooking_oven_program_heating_mode_top_bottom_heating",
    "convencional eco": "cooking_oven_program_heating_mode_top_bottom_heating_eco",
    "grill con aire": "cooking_oven_program_heating_mode_hot_air_grilling",
    "grill": "cooking_oven_program_heating_mode_grill_large_area",
    "grill pequeño": "cooking_oven_program_heating_mode_grill_small_area",
    "pizza": "cooking_oven_program_heating_mode_pizza_setting",
    "cocción lenta": "cooking_oven_program_heating_mode_slow_cook",
    "descongelar": "cooking_oven_program_heating_mode_defrost",
    "calor inferior": "cooking_oven_program_heating_mode_bottom_heating",
    "mantener caliente": "cooking_oven_program_heating_mode_keep_warm",
    "precalentar vajilla": "cooking_oven_program_heating_mode_preheat_ovenware",
    "precalentar": "cooking_oven_program_heating_mode_pre_heating",
}
DEFAULT_PROGRAM = "aire caliente"
DEFAULT_TEMPERATURE = 180
# Other ways of saying a program, as a person or a model may.
_ALIASES = {
    "aire": "aire caliente",
    "ventilador": "aire caliente",
    "hot air": "aire caliente",
    "3d": "aire caliente",
    "arriba y abajo": "convencional",
    "calor arriba y abajo": "convencional",
    "top bottom": "convencional",
    "conventional": "convencional",
    "eco": "convencional eco",
    "gratinar": "grill",
    "gratinador": "grill",
    "grill large": "grill",
    "grill small": "grill pequeño",
    "lenta": "cocción lenta",
    "coccion lenta": "cocción lenta",
    "slow cook": "cocción lenta",
    "defrost": "descongelar",
    "abajo": "calor inferior",
    "bottom": "calor inferior",
    "mantener": "mantener caliente",
    "keep warm": "mantener caliente",
    "preheat": "precalentar",
}

TEMPERATURE = (30, 275)
MINUTES = (0, 600)  # a program's length (0 = until stopped)
START_IN = (0, 1440)
MORE = (1, 240)
TIMER = (0, 1440)

ACTIVE = frozenset({"run", "pause", "delayedstart", "actionrequired"})


class OvenError(ValueError):
    """The oven cannot do that now; the message says why, for a person or a model."""


def _plain(text: str) -> str:
    text = unicodedata.normalize("NFKD", text.strip().lower())
    return "".join(c for c in text if not unicodedata.combining(c)).replace("_", " ")


def program_name(value: Any) -> str:
    """The scripts' name of a program, from that name, Home Connect's id, or a common way of saying it."""
    if value in (None, ""):
        return DEFAULT_PROGRAM
    wanted = _plain(str(value))
    by_plain = {_plain(name): name for name in PROGRAMS}
    if wanted in by_plain:
        return by_plain[wanted]
    for name, program in PROGRAMS.items():
        if wanted == program or wanted == _plain(program) or _plain(program).endswith(" " + wanted):
            return name
    if wanted in _ALIASES:
        return _ALIASES[wanted]
    raise OvenError(f"unknown oven program {value!r}; one of: {', '.join(PROGRAMS)}")


def name_of(program_id: str | None) -> str | None:
    """Home Connect's program id as the scripts name it («aire caliente»)."""
    return next((name for name, program in PROGRAMS.items() if program == program_id), None)


def _value(states: dict[str, dict[str, Any]], entity_id: str | None) -> str | None:
    state = states.get(entity_id or "")
    if not state or state.get("s") in (None, "unknown", "unavailable", ""):
        return None
    return str(state["s"])


def _number(states: dict[str, dict[str, Any]], entity_id: str | None) -> float | None:
    try:
        return float(_value(states, entity_id))  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def _since(states: dict[str, dict[str, Any]], entity_id: str | None, now: float) -> float:
    """Seconds since the entity's state last changed (0 when unknown)."""
    changed = (states.get(entity_id or "") or {}).get("lc")
    try:
        return max(0.0, now - datetime.fromisoformat(str(changed)).timestamp())
    except (TypeError, ValueError):
        return 0.0


def available(states: dict[str, dict[str, Any]]) -> list[str]:
    """The actions this house's scripts allow (script.horno_encender and the rest)."""
    return [action for action, script in SCRIPTS.items() if f"script.{script}" in states]


def oven_of(appliances: list[Appliance], appliance_id: str | None = None) -> Appliance:
    ovens = [item for item in appliances if item.kind == "oven"]
    if appliance_id:
        ovens = [item for item in ovens if item.id == appliance_id]
    if not ovens:
        raise OvenError("there is no such oven" if appliance_id else "this house has no oven")
    return ovens[0]


def describe(appliance: Appliance, states: dict[str, dict[str, Any]], now: float | None = None) -> dict[str, Any]:
    """What the oven is doing, and what can be asked of it now."""
    now = time.time() if now is None else now
    roles = appliance.roles
    state = (_value(states, roles.get("status")) or "").split(".")[-1].lower()
    power = _value(states, roles.get("power"))
    if not state:
        state = "inactive" if power == "off" else "unknown"
    program_id = _value(states, roles.get("active_program"))
    active = state in ACTIVE
    finish = _value(states, roles.get("finish"))
    timed = active and finish is not None and finish[:4].isdigit()
    left = remaining_minutes(states, roles, datetime.fromtimestamp(now).astimezone()) if timed else None
    duration = _number(states, roles.get("duration")) if timed else None
    alarm = _number(states, roles.get("alarm"))
    if alarm:
        alarm = max(0.0, alarm - _since(states, roles.get("alarm"), now))
    door = _value(states, roles.get("door_state")) or {"on": "open", "off": "closed"}.get(
        _value(states, roles.get("door")) or ""
    )
    remote = _value(states, roles.get("remote_start"))
    can = available(states)
    result = {
        "id": appliance.id,
        "name": appliance.name,
        "state": state,
        "power": power,
        "active": active,
        "running": state == "run",
        "paused": state == "pause",
        "delayed": state == "delayedstart",
        "program": name_of(program_id) if active else None,
        "program_id": program_id if active else None,
        "temperature": _number(states, roles.get("temperature")),
        "setpoint": _number(states, roles.get("setpoint")) if active else None,
        "remaining_minutes": round(left) if left is not None else None,
        "finish": finish if timed else None,
        "duration_minutes": round(duration / 60) if duration else None,
        "progress_pct": _number(states, roles.get("progress")) if active else None,
        "timer_seconds": round(alarm) if alarm else 0,
        "door": door,
        "remote_start": None if remote is None else remote == "on",
        "programs": list(PROGRAMS),
        "scripts": can,  # the actions the house has a script for
        "can": _allowed(can, state, power, remote == "on" if remote is not None else None),  # those allowed now
    }
    return result


def _allowed(scripts: list[str], state: str, power: str | None, remote: bool | None) -> list[str]:
    active = state in ACTIVE
    allowed = {
        "start": remote is not False,
        "temperature": active and state != "delayedstart",
        "more_time": active and state != "delayedstart",
        "pause": state == "run",
        "resume": state == "pause",
        "stop": active,
        "power_off": power == "on" or active,
        "timer": True,
    }
    return [action for action in scripts if allowed.get(action)]


def _int(value: Any, bounds: tuple[int, int], what: str, default: int | None = None) -> int:
    if value is None or value == "":
        if default is None:
            raise OvenError(f"say the {what}")
        value = default
    if isinstance(value, bool):
        raise OvenError(f"{what} must be a number")
    try:
        number = round(float(value))
    except (TypeError, ValueError):
        raise OvenError(f"{what} must be a number") from None
    low, high = bounds
    if not low <= number <= high:
        raise OvenError(f"{what} must be between {low} and {high}")
    return number


def plan(action: str, args: dict[str, Any], status: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    """The script to run and its fields, once it is clear the oven can do it now."""
    if action not in SCRIPTS:
        raise OvenError(f"unknown oven action {action!r}; one of: {', '.join(ACTIONS)}")
    if not status["scripts"]:
        raise OvenError("this house has no oven scripts in Home Assistant (script.horno_encender and the rest)")
    if action not in status["scripts"]:
        raise OvenError(f"this house has no script for that (script.{SCRIPTS[action]})")
    if action not in status["can"]:
        raise OvenError(_why_not(action, status))
    if action == "start":
        if status.get("door") == "open":
            raise OvenError("the oven's door is open: close it first")
        data = {
            "programa": program_name(args.get("program")),
            "temperatura": _int(args.get("temperature"), TEMPERATURE, "temperature", DEFAULT_TEMPERATURE),
            "minutos": _int(args.get("minutes"), MINUTES, "minutes", 0),
            "empezar_en": _int(args.get("start_in"), START_IN, "start_in", 0),
            "precalentar_rapido": args.get("fast_preheat") is True,
        }
        return SCRIPTS[action], data
    if action == "temperature":
        return SCRIPTS[action], {"temperatura": _int(args.get("temperature"), TEMPERATURE, "temperature")}
    if action == "more_time":
        return SCRIPTS[action], {"minutos": _int(args.get("minutes"), MORE, "minutes", 5)}
    if action == "timer":
        return SCRIPTS[action], {"minutos": _int(args.get("minutes"), TIMER, "minutes")}
    return SCRIPTS[action], {}


def _why_not(action: str, status: dict[str, Any]) -> str:
    if action == "start":
        return "remote start is off on the oven: switch it on at the oven first"
    if action in ("temperature", "more_time", "stop"):
        return "the oven has no program running"
    if action == "pause":
        return "the oven is not running"
    if action == "resume":
        return "the oven is not paused"
    if action == "power_off":
        return "the oven is already off"
    return "the oven cannot do that now"


async def act(hub: Hub, appliance: Appliance, action: str, args: dict[str, Any], actor: str = "") -> dict[str, Any]:
    """Run one action through the house's script; Home Connect's own refusals come back as errors."""
    status = describe(appliance, hub.states)
    script, data = plan(action, args, status)
    await hub.call_service("script", script, {}, data)
    log.info("%s: oven %s via script.%s %s", actor or "someone", action, script, data)
    return {"ok": True, "action": action, "script": script, "data": data}
