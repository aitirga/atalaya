"""Health Auto Export JSON v2. Keep daily totals and workouts, never routes or device metadata."""

import hashlib
import hmac
import secrets
from datetime import datetime

from .records import AITOR, number, require, text

METRICS = {
    "active_energy": "active",
    "active_energy_burned": "active",
    "basal_energy_burned": "resting",
    "resting_energy": "resting",
    "basal_energy": "resting",
    "weight_body_mass": "weight",
    "body_mass": "weight",
    "weight": "weight",
    "body_weight": "weight",
}


def stamp(value):
    dt = datetime.fromisoformat(text(value, 50).replace(" +", "+").replace(" -", "-"))
    require(dt.tzinfo is not None and dt.year >= 2000, "Falta la zona horaria en Salud")
    return dt


def energy(row):
    unit = text(row.get("units", "kcal")).lower()
    require(unit in ("kcal", "kj", "calories"), "Elige kcal o kJ")
    return round(number(row.get("qty"), 0, 100000) / (4.184 if unit == "kj" else 1), 2)


def parse(payload, now):
    body = payload.get("data", payload)
    require(isinstance(body, dict))
    out = {}
    for item in body.get("workouts", []):
        require(isinstance(item, dict))
        start = stamp(item.get("start"))
        require(start <= now, "Hay entrenamientos futuros")
        key = "apple-w-" + hashlib.sha256(text(item.get("id"), 100).encode()).hexdigest()[:32]
        workout = dict(
            name=text(item.get("name")),
            minutes=number(item.get("duration"), 1, 86400) / 60,
            day=start.astimezone(now.tzinfo).date().isoformat(),
            source="Apple",
        )
        active = item.get("activeEnergyBurned")
        if isinstance(active, dict):
            workout["kcal"] = energy(active)
        out[key] = ("workout", workout)
    points = {}
    for metric in body.get("metrics", []):
        require(isinstance(metric, dict))
        field = METRICS.get(metric.get("name"))
        if not field:
            continue
        for item in metric.get("data", []):
            when = stamp(item.get("date"))
            # A daily aggregate is a calendar date in the export, including on trips.
            day = when.date().isoformat()
            require(when.date() <= now.date(), "Hay métricas futuras")
            key = f"apple-{field}-{day}"
            if field == "weight":
                unit = text(metric.get("units", "kg")).lower()
                require(unit in ("kg", "lb", "lbs"))
                if key in points and points[key] > when:
                    continue
                points[key] = when
                kg = number(item.get("qty"), 1, 1200) * (1 if unit == "kg" else 0.45359237)
                out[key] = ("measure", dict(day=day, source="Apple", weight=round(number(kg, 1, 500), 2)))
            else:
                value = energy({"qty": item.get("qty"), "units": metric.get("units", "kcal")})
                require(
                    key not in out or out[key][1][field] == value,
                    "Envía un total por día en Health Auto Export (agrupación Día)",
                )
                out[key] = ("energy", dict(day=day, source="Apple", **{field: value}))
    require(0 < len(out) <= 5000, "Envía hasta 5000 registros de entrenamientos, energía o peso en JSON v2")
    return out


def link(store):
    row = store.db.execute("SELECT digest,synced FROM link WHERE person=?", (AITOR,)).fetchone()
    return row or ("", None)


def rotate(store, enable):
    key = secrets.token_urlsafe(32) if enable else ""
    digest = hashlib.sha256(key.encode()).hexdigest() if key else ""
    with store.db:
        store.db.execute(
            "INSERT INTO link VALUES(?,?,NULL) ON CONFLICT(person) DO UPDATE SET digest=excluded.digest",
            (AITOR, digest),
        )
    return key


def authorized(store, header):
    expected = link(store)[0]
    return bool(
        expected
        and header.startswith("Bearer ")
        and hmac.compare_digest(expected, hashlib.sha256(header[7:].encode()).hexdigest())
    )


def sync(store, body, now):
    payload = parse(body, now)
    with store.db:
        for key, (kind, item) in payload.items():
            store.put(AITOR, key, kind, item)
        store.db.execute("UPDATE link SET synced=? WHERE person=?", (now.isoformat(), AITOR))
    return len(payload)
