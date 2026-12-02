"""What a browser is allowed to ask Home Assistant to do.

Inside Home Assistant the server talks to Core with the Supervisor token, which
is an administrator credential. The browser never gets that token and never
gets a pass-through connection: every request is checked here first, so the
dashboard can switch a light but cannot, say, create a user or restart Core.
Locks and alarm panels are left out on purpose.
"""

from __future__ import annotations

import json
import re
import time
from typing import Any

from .appliances import PLATFORMS
from .vacuums import PLATFORMS as VACUUM_PLATFORMS

_ONOFF = frozenset({"turn_on", "turn_off", "toggle"})

ALLOWED_SERVICES: dict[str, frozenset[str]] = {
    "light": _ONOFF,
    "switch": _ONOFF,
    "input_boolean": _ONOFF,
    "fan": _ONOFF | {"set_percentage", "set_preset_mode"},
    "climate": frozenset(
        {
            "turn_on",
            "turn_off",
            "set_temperature",
            "set_hvac_mode",
            "set_fan_mode",
            "set_preset_mode",
            "set_swing_mode",
        }
    ),
    "cover": frozenset({"open_cover", "close_cover", "stop_cover", "set_cover_position"}),
    "script": frozenset({"turn_on"}),
    "scene": frozenset({"turn_on"}),
    "automation": _ONOFF | {"trigger"},
    "input_select": frozenset({"select_option"}),
    "input_number": frozenset({"set_value"}),
    "input_datetime": frozenset({"set_datetime"}),
    "media_player": frozenset(
        {
            "turn_on",
            "turn_off",
            "media_play_pause",
            "media_play",
            "media_pause",
            "media_stop",
            "media_next_track",
            "media_previous_track",
            "volume_set",
            "volume_mute",
            "volume_up",
            "volume_down",
            "select_source",
        }
    ),
    # Appliances only (see APPLIANCE_ONLY): start a program, press stop, set the oven.
    "select": frozenset({"select_option"}),
    "button": frozenset({"press"}),
    "number": frozenset({"set_value"}),
    "todo": frozenset({"add_item"}),
    # Robot vacuums: clean, pause, send home, find; and clean chosen rooms (see vacuums.py).
    "vacuum": frozenset({"start", "pause", "stop", "return_to_base", "locate", "set_fan_speed"}),
    "dreame_vacuum": frozenset({"vacuum_clean_segment"}),
}

# Integration services that act on another domain's entities: the domain their targets are in.
TARGET_DOMAIN: dict[str, str] = {"dreame_vacuum": "vacuum"}

# Domains whose entities are mostly a device's own settings (a Zigbee radio's
# restart button, a bulb's power-on behaviour). Atalaya only touches the ones
# that belong to an appliance integration or a robot vacuum: see appliances.py and vacuums.py.
APPLIANCE_ONLY = frozenset({"select", "button", "number"})
CONTROL_PLATFORMS = PLATFORMS | VACUUM_PLATFORMS

# Domains where "everything in this room" is a sensible thing to ask for.
AREA_TARGET_DOMAINS = frozenset({"light", "switch", "fan", "cover", "climate"})

MAX_TARGETS = 64
MAX_DATA_BYTES = 2048
MAX_HISTORY_ENTITIES = 16
MAX_HISTORY_HOURS = 24 * 7
MAX_HISTORY_AGE = 400 * 86400
# Sensors chart their state; climate devices and the weather chart the temperature they report.
HISTORY_DOMAINS = frozenset({"sensor", "climate", "weather"})
MAX_NOTIFICATION_ID = 255

_ENTITY_ID = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_AREA_ID = re.compile(r"^[a-z0-9_]+$")


class PolicyError(ValueError):
    """The request is outside what the dashboard may do."""


def _id_list(value: Any, pattern: re.Pattern[str], what: str) -> list[str]:
    if value is None:
        return []
    items = [value] if isinstance(value, str) else value
    if not isinstance(items, list) or len(items) > MAX_TARGETS:
        raise PolicyError(f"invalid {what} list")
    for item in items:
        if not isinstance(item, str) or not pattern.match(item):
            raise PolicyError(f"invalid {what}: {item!r}")
    return items


def _is_plain(value: Any) -> bool:
    if isinstance(value, (str, int, float, bool)) or value is None:
        return True
    if isinstance(value, list):
        return len(value) <= 16 and all(isinstance(v, (str, int, float, bool)) for v in value)
    return False


def validate_call(msg: dict[str, Any]) -> tuple[str, str, dict[str, list[str]], dict[str, Any]]:
    """Check a service call and return it as (domain, service, target, data)."""
    domain, service = msg.get("domain"), msg.get("service")
    if not isinstance(domain, str) or not isinstance(service, str):
        raise PolicyError("domain and service are required")
    if service not in ALLOWED_SERVICES.get(domain, ()):
        raise PolicyError(f"{domain}.{service} is not allowed")

    raw_target = msg.get("target") or {}
    if not isinstance(raw_target, dict) or set(raw_target) - {"entity_id", "area_id"}:
        raise PolicyError("target accepts entity_id and area_id only")
    entity_ids = _id_list(raw_target.get("entity_id"), _ENTITY_ID, "entity_id")
    area_ids = _id_list(raw_target.get("area_id"), _AREA_ID, "area_id")
    if not entity_ids and not area_ids:
        raise PolicyError("a target is required")
    if any(e.split(".", 1)[0] != TARGET_DOMAIN.get(domain, domain) for e in entity_ids):
        raise PolicyError("every entity must belong to the service's domain")
    if area_ids and domain not in AREA_TARGET_DOMAINS:
        raise PolicyError(f"{domain} cannot be targeted by area")

    data = msg.get("data") or {}
    if not isinstance(data, dict) or not all(isinstance(k, str) and _is_plain(v) for k, v in data.items()):
        raise PolicyError("data must be a flat object")
    if set(data) & {"entity_id", "area_id", "device_id", "label_id", "floor_id"}:
        raise PolicyError("targets go in target, not data")
    if len(json.dumps(data)) > MAX_DATA_BYTES:
        raise PolicyError("data is too large")

    target: dict[str, list[str]] = {}
    if entity_ids:
        target["entity_id"] = entity_ids
    if area_ids:
        target["area_id"] = area_ids
    return domain, service, target, data


def check_scope(domain: str, target: dict[str, list[str]], entities: dict[str, dict[str, Any]]) -> None:
    """Refuse select/button/number calls on anything that is not an appliance's or a robot's,
    and an integration's service on another integration's entities."""
    if domain in TARGET_DOMAIN:
        for entity_id in target.get("entity_id", []):
            if (entities.get(entity_id) or {}).get("platform") != domain:
                raise PolicyError(f"{entity_id} does not belong to {domain}")
        return
    if domain not in APPLIANCE_ONLY:
        return
    for entity_id in target.get("entity_id", []):
        if (entities.get(entity_id) or {}).get("platform") not in CONTROL_PLATFORMS:
            raise PolicyError(f"{entity_id} is not an appliance's control")


def validate_history(msg: dict[str, Any], now: float | None = None) -> tuple[list[str], float, float]:
    """Check a history request and return (entity_ids, start, end), end being no later than now.

    The window is either the last `hours`, or from `start` to `end` (unix times, such as a day or a week).
    """
    entity_ids = _id_list(msg.get("entity_ids"), _ENTITY_ID, "entity_id")
    if not entity_ids or len(entity_ids) > MAX_HISTORY_ENTITIES:
        raise PolicyError(f"between 1 and {MAX_HISTORY_ENTITIES} entities")
    if any(e.split(".", 1)[0] not in HISTORY_DOMAINS for e in entity_ids):
        raise PolicyError("history is available for sensors, climate devices and the weather only")
    now = time.time() if now is None else now
    if "start" in msg or "end" in msg:
        start, end = time_window(msg.get("start"), msg.get("end"), now)
        return entity_ids, start, end
    hours = msg.get("hours", 24)
    if not isinstance(hours, int) or isinstance(hours, bool) or not 1 <= hours <= MAX_HISTORY_HOURS:
        raise PolicyError(f"hours must be between 1 and {MAX_HISTORY_HOURS}")
    return entity_ids, now - hours * 3600, now


def time_window(start: Any, end: Any, now: float) -> tuple[float, float]:
    """A window [start, end] of at most a week (and a DST hour), within the last year, cut at now."""
    start = _number(start, now - MAX_HISTORY_AGE, now, "start")
    end = _number(end, start + 60, start + MAX_HISTORY_HOURS * 3600 + 3600, "end")
    return start, min(end, now)


def validate_dismiss(msg: dict[str, Any]) -> str:
    """Check a request to dismiss a Home Assistant notification and return its id."""
    notification_id = msg.get("notification_id")
    if not isinstance(notification_id, str) or not 0 < len(notification_id) <= MAX_NOTIFICATION_ID:
        raise PolicyError("a notification_id is required")
    return notification_id


def _number(value: Any, low: float, high: float, what: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise PolicyError(f"{what} must be a number between {low:g} and {high:g}")
    return float(value)


def validate_location(msg: dict[str, Any]) -> tuple[float, float, float | None, float]:
    """Check where a browser says its device is: (latitude, longitude, accuracy in metres, age in seconds)."""
    latitude = _number(msg.get("latitude"), -90, 90, "latitude")
    longitude = _number(msg.get("longitude"), -180, 180, "longitude")
    accuracy = None if msg.get("accuracy") is None else _number(msg.get("accuracy"), 0, 1_000_000, "accuracy")
    age = _number(msg.get("age", 0), 0, 3600, "age")
    return latitude, longitude, accuracy, age
