"""Suggest a calibration profile from the signed-in person's existing presence only."""

import time
from contextlib import suppress
from datetime import datetime

from ..presence import FRESH_FIX, distance_m, freshest_fix

# AEMET municipal reference, not a private address. This is only a suggestion.
# https://www.aemet.es/es/eltiempo/prediccion/municipios/alegia-id20005
ALEGIA = {"latitude": 43.10025, "longitude": -2.09931}


def suggest(hub, person):
    presence = getattr(hub, "presence", None)
    if not presence:
        return "away"
    reading = presence.current.get("people", {}).get(person, {})
    if reading.get("where") == "home" and reading.get("via") in ("wifi", "wifi+gps"):
        return "home"
    fix = recent_point(hub, person)
    if not fix:
        return "away"
    zone, point, accuracy, age, _ = fix
    if age > FRESH_FIX or accuracy is None or not 0 <= accuracy <= 150:
        return "away"
    if zone == "home" and reading.get("where") == "home":
        return "home"
    if str(zone).strip().casefold() == "alegia":
        return "alegia"
    distance = distance_m(point, ALEGIA)
    if distance is not None and distance + accuracy <= 1200:
        return "alegia"
    return "away"


def recent_point(hub, person):
    presence = getattr(hub, "presence", None)
    if not presence:
        return None
    states = hub.states
    trackers = (states.get(person, {}).get("a") or {}).get("device_trackers") or []
    return freshest_fix(
        [(key, states.get(key) or {}) for key in trackers], states, time.time(), presence.browser_fixes.get(person)
    )


def coordinates(data):
    lat, lon = data.get("latitude"), data.get("longitude")
    if type(lat) in (float, int) and type(lon) in (float, int) and -90 <= lat <= 90 and -180 <= lon <= 180:
        return {"latitude": round(lat, 6), "longitude": round(lon, 6)}
    return {}


def photo_information(hub, person, items, now):
    """Keep provenance separate from the journal date and the user's calibration choice."""
    result = []
    for item in items[:2] if isinstance(items, list) else []:
        item = item if isinstance(item, dict) else {}
        source = "camera" if item.get("source") == "camera" else "file"
        info = {"source": source, "registered": now.isoformat(timespec="seconds")}
        result.append(info)
        raw = item.get("taken")
        taken = None
        if isinstance(raw, str) and 19 <= len(raw) <= 35 and raw[10] == "T":
            with suppress(ValueError):
                taken = datetime.fromisoformat(raw)
        if source == "file":
            if taken:
                info["taken"] = taken.isoformat(timespec="seconds")
            if point := coordinates(item):
                info.update(**point, locationSource="exif")
            continue
        if not taken or not taken.tzinfo:
            continue
        info["taken"] = taken.astimezone(now.tzinfo).isoformat(timespec="seconds")
        # No retrospective attribution of the current location to older photos.
        elapsed = (now - taken).total_seconds()
        if not -30 <= elapsed <= 180:
            continue
        place = suggest(hub, person)
        if place != "away":
            info["place"] = place
        fix = recent_point(hub, person)
        if not fix:
            continue
        zone, point, accuracy, age, _ = fix
        if place == "home" and zone != "home":
            continue
        if (
            accuracy is not None
            and 0 <= accuracy <= 150
            and abs(age - elapsed) <= 180
            and (coords := coordinates(point))
        ):
            info.update(**coords, accuracy=round(accuracy, 1), locationSource="presence")
    return result
