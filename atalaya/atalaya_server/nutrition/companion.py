"""Private, per-phone Apple Health readings from the HA Companion integration."""

import json
from datetime import datetime

from .records import AITOR, number, require

FIELDS = {
    "active_energy_burned": ("active", "kcal", 100000),
    "basal_energy_burned": ("resting", "kcal", 100000),
    "apple_exercise_time": ("exercise", "min", 1500),
    "steps": ("steps", "steps", 500000),
    "distance_walking_running": ("distanceKm", "km", 1000),
    "flights_climbed": ("floors", "floors", 5000),
    "apple_stand_hours": ("standHours", "hours", 25),
    "body_mass": ("weight", "kg", 500),
    "sleep_duration": ("sleep", "min", 1500),
    "body_fat_percentage": ("fat", "%", 100),
    "lean_body_mass": ("lean", "kg", 500),
}
DAILY = {"active", "resting", "exercise", "steps", "distanceKm", "floors", "standHours"}


def devices(hub):
    """Only phones assigned to this person, never another household member's sensors."""
    entities = getattr(hub, "entities", {})
    states = getattr(hub, "states", {})
    trackers = states.get(AITOR, {}).get("a", {}).get("device_trackers") or []
    phones = {}
    for tracker in trackers:
        info = entities.get(tracker, {})
        if info.get("platform") == "mobile_app" and (key := info.get("entry")):
            phones[key] = {"id": key, "name": info.get("device") or info.get("name") or tracker, "sensors": {}}
    for entity, (key, metric) in getattr(hub, "health_sensors", {}).items():
        if key in phones and metric in FIELDS:
            phones[key]["sensors"][metric] = entity
    return {k: v for k, v in phones.items() if v["sensors"]}


def reading(metric, state, now):
    field, unit, limit = FIELDS[metric]
    changed = datetime.fromisoformat(state["lc"])
    require(changed.tzinfo is not None and changed.year >= 2000)
    when = changed.astimezone(now.tzinfo)
    require(when <= now)
    raw = float(state["s"])
    actual = state["a"].get("unit_of_measurement")
    if unit == "kcal":
        actual = str(actual).lower()
        require(actual in ("kcal", "kj", "calories"))
        value = number(raw, 0, limit) / (4.184 if actual == "kj" else 1)
    else:
        if unit == "km" and actual in ("mi", "m"):
            raw, actual = raw * (1.609344 if actual == "mi" else 0.001), "km"
        if unit == "kg" and actual in ("lb", "lbs"):
            raw, actual = raw * 0.45359237, "kg"
        require(actual == unit)
        value = number(raw, 1 if unit == "kg" else 0, limit)
    return field, dict(value=round(value, 2), changed=when.isoformat(), day=when.date().isoformat())


def sync(store, hub, now, selection=...):
    phones = devices(hub)
    row = store.db.execute("SELECT phone,seen FROM companion WHERE person=?", (AITOR,)).fetchone()
    key, seen = (row[0], json.loads(row[1])) if row else (None, {})
    if selection is not ...:
        require(selection is None or selection in phones, "Selecciona un móvil vinculado a tu perfil")
        if key != selection:
            key, seen = selection, {}
    elif not row and len(phones) == 1:
        key = next(iter(phones))
    result = dict(phones=[dict(id=k, name=p["name"]) for k, p in phones.items()], phone=key, readings={}, stale={})
    today = now.date().isoformat()
    connected = getattr(hub, "connected", False)
    updates = {}
    if key in phones and connected:
        for metric, entity in phones[key]["sensors"].items():
            try:
                field, item = reading(metric, hub.health_states[entity], now)
            except (KeyError, ValueError, TypeError, OverflowError):
                continue
            if field in DAILY and item["day"] != today:
                result["stale"][field] = item["day"]
                continue
            result["readings"][field] = item
            if field not in DAILY and field != "weight":
                continue
            previous = seen.get(field)
            if previous == item or (
                previous and datetime.fromisoformat(previous["changed"]) > datetime.fromisoformat(item["changed"])
            ):
                continue
            seen[field] = item
            # The weight sensor can repeat a reading up to a year old after restarts.
            if field == "weight" and (not previous or previous["value"] == item["value"] or item["day"] != today):
                continue
            updates[field] = item["value"]
    result["available"] = connected and key in phones
    if row or key or selection is not ...:
        raw = json.dumps(seen, sort_keys=True)
        if row != (key, raw):
            with store.db:
                store.db.execute("INSERT OR REPLACE INTO companion VALUES (?,?,?)", (AITOR, key, raw))
                for field, value in updates.items():
                    kind = "measure" if field == "weight" else "energy"
                    data = dict(day=today, source="Apple", **{field: value})
                    if field == "resting":
                        data["restingHour"] = datetime.fromisoformat(seen[field]["changed"]).hour
                    store.put(AITOR, f"apple-{field}-{today}", kind, data)
    return result, bool(updates)
