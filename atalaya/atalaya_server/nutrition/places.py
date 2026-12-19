"""Suggest a calibration profile from the signed-in person's existing presence only."""

import time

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
    states = hub.states
    trackers = (states.get(person, {}).get("a") or {}).get("device_trackers") or []
    fix = freshest_fix(
        [(key, states.get(key) or {}) for key in trackers], states, time.time(), presence.browser_fixes.get(person)
    )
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
