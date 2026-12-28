"""Private, per-phone Apple Health readings from the HA Companion integration."""

import json
from datetime import datetime, timedelta

from ..reminders import person_phones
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
# Readings without a daily total: the phone can repeat an old one after a restart.
SPARSE = {"weight", "fat", "lean", "sleep"}
SYNC = 120  # seconds: the phone sends its Health totals together
SESSION = 15  # exercise minutes that make a workout, not a brisk walk
DENSE = 0.5  # of the minutes between two syncs with exercise: one went on while the phone sent its totals
QUIET = 240  # minutes: a longer stretch without exercise is mostly sleep
LIGHT = 0.4  # kcal/min of light movement when the day gives no rate of its own
REMIND = (23, 40)  # the phone only ever sends the day in course: what is missing by midnight never comes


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
            previous = seen.get(field)
            if previous == item or (
                previous and datetime.fromisoformat(previous["changed"]) > datetime.fromisoformat(item["changed"])
            ):
                continue
            seen[field] = item
            # These sensors can repeat a reading up to a year old after restarts.
            if field in SPARSE and (not previous or previous["value"] == item["value"] or item["day"] != today):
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


def _dense(minutes, moved):
    return moved > 0 and moved >= DENSE * minutes


def _whole(stretches):
    """Which of the (minutes, kcal, exercise) stretches belong to a workout, by position."""
    kept = set()
    core = [moved >= SESSION or _dense(minutes, moved) for minutes, _, moved in stretches]
    n = 0
    while n < len(stretches):
        first = n
        while n < len(stretches) and core[n]:
            n += 1
        if n == first:
            n += 1
            continue
        # With what it had begun before the first sync, and what was left of it after the last.
        run = [i for i in range(max(0, first - 1), min(len(stretches), n + 1)) if stretches[i][2] > 0]
        if sum(stretches[i][2] for i in run) >= SESSION:
            kept.update(run)
    return sorted(kept)


def _stretches(active, exercise, midnight):
    """The (minutes, kcal, exercise) between each two syncs of a day, and when the last sync was."""
    syncs = []
    for t in sorted({t for t, _ in (*active, *exercise)}):
        if syncs and t - syncs[-1] <= SYNC:
            syncs[-1] = t
        else:
            syncs.append(t)

    def at(series, t):
        return next((v for when, v in reversed(series) if when <= t), 0.0)

    points = [(midnight, 0.0, 0.0)] + [(t, at(active, t), at(exercise, t)) for t in syncs]
    stretches = []
    for (t0, a0, e0), (t1, a1, e1) in zip(points, points[1:], strict=False):
        kcal, moved = a1 - a0, e1 - e0
        # Less than before is a reset or a correction: no exercise, nor a quiet stretch either.
        stretches.append(((t1 - t0) / 60, kcal, None if kcal < 0 or moved < 0 else moved))
    return stretches, points[-1][0]


def sessions(active, exercise, midnight):
    """Kcal and minutes of the day's workouts, from the syncs where Apple's exercise minutes jumped.

    `active` and `exercise` are the day's (timestamp, value) changes of the two daily totals.
    Home Assistant gets no workouts, only these totals. A stretch between two syncs is a
    workout when it added SESSION exercise minutes or more. A sync halfway cuts a workout in
    two, so the stretches with exercise right before and after one belong to it, and dense
    ones in a row add up. Its non-exercise minutes pay the day's own quiet rate, at most
    QUIET minutes of it, and the rest is the workout.
    """
    found, _ = _stretches(active, exercise, midnight)
    quiet = [(m, k) for m, k, moved in found if moved == 0 and m <= QUIET]
    quiet_minutes, quiet_kcal = sum(m for m, _ in quiet), sum(k for _, k in quiet)
    stretches = [(m, k, moved or 0) for m, k, moved in found]
    kept = [stretches[i] for i in _whole(stretches)]
    rate = min(quiet_kcal / quiet_minutes, 1.5) if quiet_minutes >= 60 else LIGHT
    kcal = sum(max(0.0, k - rate * min(QUIET, max(0.0, m - e))) for m, k, e in kept)
    return round(kcal), round(sum(e for *_, e in kept))


def unfinished(active, exercise, midnight):
    """When the last sync was, if a workout was still going on in it: its rest has not come. Or None."""
    found, last = _stretches(active, exercise, midnight)
    stretches = [(m, k, moved or 0) for m, k, moved in found]
    kept = _whole(stretches)
    if kept and kept[-1] == len(stretches) - 1 and _dense(stretches[-1][0], stretches[-1][2]):
        return last
    return None


async def workouts(store, hub, now, back=0):
    """Keep a day's Apple workout estimate beside its totals: today's, or `back` days ago. True when it changed."""
    row = store.db.execute("SELECT phone FROM companion WHERE person=?", (AITOR,)).fetchone()
    phones = devices(hub)
    if not row or row[0] not in phones or not getattr(hub, "connected", False):
        return False
    sensors = phones[row[0]]["sensors"]
    active, exercise = sensors.get("active_energy_burned"), sensors.get("apple_exercise_time")
    if not active or not exercise:
        return False
    today = now.replace(hour=0, minute=0, second=0, microsecond=0)
    midnight, end = today - timedelta(days=back), today + timedelta(days=1 - back)
    changes = await hub.state_changes([active, exercise], (now.timestamp() - midnight.timestamp()) / 3600)
    if back and not (changes.get(active) and changes.get(exercise)):
        return False  # nothing kept of that day: its estimate stays
    unit = str((hub.health_states.get(active) or {}).get("a", {}).get("unit_of_measurement")).lower()

    def series(entity, scale=1.0):
        found, yesterday = [], None
        state = hub.health_states.get(entity)
        latest = [(datetime.fromisoformat(state["lc"]).timestamp(), state["s"])] if state else []
        # The first row is the state at midnight, still the day before's total. A restart repeats
        # it with a new time until the phone sends the new day's. The live state may be newer than
        # what the recorder has written.
        for when, value in [*changes.get(entity, []), *latest]:
            try:
                value = float(value) * scale
            except (TypeError, ValueError):
                continue
            if when >= end.timestamp():
                break
            if when <= midnight.timestamp() + 1:
                yesterday = value
            elif when > found[-1][0] if found else value != yesterday:
                found.append((when, value))
        return found

    totals = series(active, 1 / 4.184 if unit == "kj" else 1), series(exercise), midnight.timestamp()
    kcal, minutes = sessions(*totals)
    day = midnight.date().isoformat()
    data = dict(day=day, source="Apple", workoutKcal=kcal, workoutMinutes=minutes)
    if cut := unfinished(*totals):
        data["workoutCut"] = datetime.fromtimestamp(cut, now.tzinfo).strftime("%H:%M")
    old = _estimate(store, day)
    # A past day only gains: Home Assistant may have lost part of its history since.
    if (not old and not minutes) or old == data or (back and old and minutes < old["workoutMinutes"]):
        return False
    with store.db:
        store.put(AITOR, f"apple-workouts-{day}", "energy", data)
    return True


def _estimate(store, day):
    key = f"apple-workouts-{day}"
    row = store.db.execute("SELECT value FROM records WHERE person=? AND id=?", (AITOR, key)).fetchone()
    return json.loads(row[0]) if row else None


async def remind(store, hub, now):
    """Late in the day, ask for the rest of a workout the phone sent only in part. True once it asked.

    iOS lets no app read Health while the phone is locked, so asking silently is no use:
    opening the notice unlocks it and the Home Assistant app sends the day's totals.
    """
    if (now.hour, now.minute) < REMIND:
        return False
    found = _estimate(store, now.date().isoformat())
    if not found or not found.get("workoutCut"):
        return False
    phones = person_phones(AITOR, hub.states, await hub.notify_services())
    data = {
        "title": "Tu entreno está a medias",
        "message": f"El iPhone no envía datos desde las {found['workoutCut']}. "
        "Abre este aviso antes de medianoche para que cuente entero.",
        "data": {"tag": "nutrition-workout", "push": {"interruption-level": "time-sensitive"}},
    }
    for phone in phones:
        await hub.call_service("notify", phone, {}, data)
    return bool(phones)
