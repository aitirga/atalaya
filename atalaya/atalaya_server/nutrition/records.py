"""Private journal. The authenticated person is always part of the key."""

import json
import math
import secrets
import sqlite3
import time
from datetime import date, datetime, timedelta
from statistics import median

AITOR = "person.geraitor"
GERARD = "person.gerard"
PEOPLE = {AITOR: "Aitor", GERARD: "Gerard"}
EVENTS = {
    "party": "Fiesta",
    "feast": "Comida abundante",
    "drinks": "Alcohol",
    "late": "Cena tardía",
    "other": "Otro exceso",
}
MEASURES = ("shoulder", "chest", "waist", "belly", "hip", "arm", "thigh")
NUTRIENTS = ("kcal", "protein", "carbs", "fat")
WIDTHS = tuple(f"{key}Width" for key in MEASURES)


def require(condition, message="Revisa los datos"):
    if not condition:
        raise ValueError(message)


def number(value, low, high):
    require(
        type(value) in (float, int) and low <= value <= high and math.isfinite(value),
        f"Valor fuera de rango ({low}–{high})",
    )
    return round(value, 3)


def text(value, size=150):
    require(isinstance(value, str) and 0 < len(value.strip()) <= size, "Falta un nombre o es demasiado largo")
    return value.strip()


def ingredient(row, energy):
    require(isinstance(row, dict))
    out = dict(
        name=text(row.get("name")),
        grams=number(row.get("grams"), 0.1, 10000),
        source=text(row.get("source") or "Manual", 80),
    )
    if energy:
        out["kcal"] = number(row.get("kcal"), 0, 1000)
        for k in NUTRIENTS[1:]:
            if row.get(k) is not None:
                out[k] = number(row[k], 0, 100)
    return out


def capture_key(value):
    return isinstance(value, str) and len(value) == 32 and all(c in "0123456789abcdef" for c in value)


def photo_lines(views, photos, paired):
    """Normalized endpoints in the original frame and the measured distance in cm."""
    require(isinstance(views, list) and len(views) == len(photos) and len(views) in ((2, 3) if paired else (1,)))
    require(len(set(photos)) == len(photos))
    cleaned = []
    for i, lines in enumerate(views):
        require(isinstance(lines, dict) and lines and lines.keys() <= set(MEASURES))
        require(not i or "shoulder" not in lines)
        view = {}
        for zone, line in lines.items():
            require(isinstance(line, list) and len(line) == 5)
            view[zone] = [number(v, 0, 1) for v in line[:4]] + [number(line[4], 1, 150)]
        cleaned.append(view)
    return cleaned


# The physique goal (canon.js): its targets, the starting values and the level given to them.
PHYSIQUE = {"vtaper": (1, 2.2), "chest": (0.9, 1.8), "belly": (-5, 8), "arm": (0.15, 0.6), "definition": (0, 10)}


def physique(value):
    require(isinstance(value, dict), "Revisa las metas")
    out = {"level": number(value.get("level", 4.5), 1, 9)}
    for part in ("goals", "base"):
        given = value.get(part) or {}
        require(isinstance(given, dict), "Revisa las metas")
        out[part] = {k: number(given[k], *PHYSIQUE[k]) for k in PHYSIQUE if given.get(k) is not None}
    if value.get("since"):
        out["since"] = date.fromisoformat(text(value["since"], 10)).isoformat()
    return out


def calibration(row):
    require(isinstance(row, dict))
    out = {}
    for key in ("plate", "plate2", "plate3"):
        if row.get(key) is not None:
            out[key] = number(row[key], 5, 80)
    for k in ("mirror1", "mirror2"):
        w, h = row.get(k + "W"), row.get(k + "H")
        require((w is None) == (h is None), "Indica ambas dimensiones del espejo")
        if w is not None:
            out[k + "W"] = number(w, 15, 500)
            out[k + "H"] = number(h, 20, 500)
    return out


def weekly_review(rows, today):
    """Compare completed seven-day blocks anchored to the saved goal, never the open week."""
    cfg = next((r for r in rows if r["kind"] == "config"), None)
    if not cfg or not cfg.get("paceSince"):
        return
    start = date.fromisoformat(cfg["paceSince"])
    completed = (today - start).days // 7
    if completed < 0:
        return
    # Match daysOf: one value per date, with manual entries taking priority over Apple.
    manual, apple = {}, {}
    for row in rows:
        if row["kind"] == "measure" and row.get("weight"):
            (apple if row.get("source") == "Apple" else manual)[row["day"]] = row["weight"]
    weeks = {}
    for day, weight in (apple | manual).items():
        week = (date.fromisoformat(day) - start).days // 7
        if -1 <= week < completed:
            weeks.setdefault(week, []).append(weight)
    weights = {k: median(v) for k, v in weeks.items() if len(v) >= 3}
    review = {
        "pace": cfg["pace"],
        "target": cfg["target"],
        "next": (start + timedelta(weeks=completed + 1)).isoformat(),
    }
    previous_met = False
    for week in range(completed):
        loss = round(weights[week - 1] - weights[week], 3) if week in weights and week - 1 in weights else None
        if week == completed - 1:
            review["loss"] = loss
        met = loss is not None and loss >= cfg["pace"]
        if met and previous_met and cfg["pace"] > 1 and "relaxedOn" not in review:
            review["relaxedOn"] = (start + timedelta(weeks=week + 1)).isoformat()
        previous_met = met
    cfg["review"] = review


def config(row, energy):
    # Keep the original household fields in place for existing profiles.
    out = calibration(row)
    other = calibration(row.get("alegia", {}))
    if other:
        out["alegia"] = other
    for k, low, high in [
        ("height", 100, 240),
        ("torsoCm", 25, 85),
        ("handCm", 8, 35),
        ("target", 30, 400),
        ("fastHours", 1, 24),
        ("minutes", 1, 10080),
        ("meals", 1, 30),
    ]:
        if row.get(k) is not None:
            out[k] = number(row[k], low, high)
    # Only for the resting-energy equations (energy.py), and only if the person wants them.
    if row.get("born") is not None:
        out["born"] = int(number(row["born"], 1900, 2020))
    if row.get("sex") is not None:
        require(row["sex"] in ("male", "female"), "Revisa el sexo para el cálculo")
        out["sex"] = row["sex"]
    if row.get("physique") is not None:
        out["physique"] = physique(row["physique"])
    automatic = row.get("adaptive") is True and row.get("autoBase") is True
    if energy and (automatic or row.get("base") is not None):
        if automatic:
            out["autoBase"] = True
            if row.get("basal") is not None:
                out["basal"] = number(row["basal"], 1000, 6500)
        else:
            out["base"] = number(row["base"], 1200, 6500)
        out["adaptive"] = row.get("adaptive") is True
        out["pace"] = number(row["pace"] if row.get("pace") is not None else 0, 0, 1.25)
        if out["adaptive"]:
            require(row.get("adult") is True, "Confirma que puedes usar el ajuste")
            out["adult"] = True
            if row.get("guided") is True:
                out["guided"] = True
                out["intakeFloor"] = number(row.get("intakeFloor"), 1200, out.get("base", 6500))
                out["deficitLimit"] = number(row.get("deficitLimit"), 0, out.get("base", 6500))
            if out["pace"]:
                require(
                    "target" in out and "height" in out and out["target"] >= 18.5 * (out["height"] / 100) ** 2,
                    "Revisa la altura y el peso objetivo antes de aplicar un déficit",
                )
    return out


def entry(row, energy, now):
    require(isinstance(row, dict))
    kind = row.get("kind")
    if kind == "config":
        return config(row, energy)
    if kind == "weightPrivacy":
        require(type(row.get("hidden")) is bool)
        return {"hidden": row["hidden"]}
    if kind == "occasion":
        start = date.fromisoformat(text(row.get("from"), 10))
        end = date.fromisoformat(text(row.get("to"), 10))
        require(date(2000, 1, 1) <= start <= end and start <= now.date(), "Revisa las fechas")
        return {"from": start.isoformat(), "to": end.isoformat(), "name": text(row.get("name"), 60)}
    if kind == "recipe":
        result = {}
    elif kind == "fast":
        start = number(row.get("start"), 1, now.timestamp() * 1000)
        result = {"start": start, "day": datetime.fromtimestamp(start / 1000, now.tzinfo).date().isoformat()}
        if row.get("end") is not None:
            result["end"] = number(row["end"], start + 1, now.timestamp() * 1000)
            result["endDay"] = datetime.fromtimestamp(result["end"] / 1000, now.tzinfo).date().isoformat()
        return result
    else:
        d = date.fromisoformat(text(row.get("day"), 10))
        require(date(2000, 1, 1) <= d <= now.date(), "Revisa la fecha")
        result = {"day": d.isoformat()}
    if kind in ("meal", "recipe"):
        parts = row.get("parts")
        require(isinstance(parts, list) and 1 <= len(parts) <= 40, "Añade entre 1 y 40 ingredientes")
        result.update(name=text(row.get("name")), parts=[ingredient(i, energy) for i in parts])
        if kind == "meal":
            result["slot"] = text(row.get("slot"), 30)
            if energy and row.get("mealPhotos"):
                keys = row["mealPhotos"]
                require(isinstance(keys, list) and len(keys) <= 40 and all(map(capture_key, keys)))
                result["mealPhotos"] = list(dict.fromkeys(keys))
        if row.get("steps"):
            result["steps"] = text(row["steps"], 4000)
        if row.get("cookidoo"):
            import re

            link = text(row["cookidoo"], 300)
            require(
                re.fullmatch(r"https://cookidoo\.es/(?:recipes|created-recipes)/[a-zA-Z0-9/_-]+", link),
                "Usa el enlace de receta de cookidoo.es sin parámetros",
            )
            result["cookidoo"] = link
    elif kind == "event":
        tags = row.get("tags")
        require(isinstance(tags, list) and 1 <= len(tags) <= len(EVENTS))
        require(all(isinstance(tag, str) and tag in EVENTS for tag in tags))
        result["tags"] = list(dict.fromkeys(tags))
        if row.get("note"):
            result["note"] = text(row["note"], 250)
    elif kind == "workout":
        result.update(name=text(row.get("name")), minutes=number(row.get("minutes"), 0.01, 1440))
        if energy and row.get("kcal") is not None:
            result["kcal"] = number(row["kcal"], 0, 15000)
    elif kind == "measure":
        for k in (*MEASURES, *WIDTHS, "weight", "volume"):
            if row.get(k) is not None:
                result[k] = number(row[k], 1, 500)
        if row.get("scene") in (1, 2) and row.get("shoulderSpan") is not None:
            result["shoulderSpan"] = number(row["shoulderSpan"], 1, 100)
        require(len(result) > 1, "Añade una medida")
        if "weight" in result and row.get("source") == "Foto de báscula":
            result["source"] = "Foto de báscula"
        if row.get("scene") in (1, 2):
            if row.get("scanV") == 2:
                result.update(scanV=2, samples=number(row.get("samples"), 1, 8))
            if row.get("definition") is not None:
                result["definition"] = number(row["definition"], 0, 10)
                if row.get("definitionV") == 2:
                    result["definitionV"] = 2
            if row.get("photos"):
                photos = row["photos"]
                require(
                    isinstance(photos, list)
                    and len(photos) <= (3 if "photoLines" in row else 2)
                    and all(map(capture_key, photos))
                )
                result["photos"] = photos
                if "photoLines" in row:
                    result["photoLines"] = photo_lines(row["photoLines"], photos, row.get("paired") is True)
            result.update(scene=row["scene"], paired=row.get("paired") is True)
            if "place" in row:
                require(row["place"] in ("home", "alegia", "away"))
                result["place"] = row["place"]
            if row.get("sections"):
                sections = row["sections"]
                require(isinstance(sections, list) and len(sections) == 25)
                result["sections"] = [number(v, 1, 150) if v is not None else None for v in sections]
                if row.get("torsoCm") is not None:
                    result["torsoCm"] = number(row["torsoCm"], 25, 85)
                    result["manualScale"] = row.get("manualScale") is True
                else:
                    result["stature"] = number(row.get("stature"), 100, 240)
                result["rectified"] = row.get("rectified") is True
                if row.get("depths") is not None:
                    depths = row["depths"]
                    require(result["paired"] and isinstance(depths, list) and len(depths) == 25)
                    result["depths"] = [number(v, 1, 150) if v is not None else None for v in depths]
                    result["length"] = number(row.get("length"), 5, 95)
            if row.get("fingerprint"):
                fp = row["fingerprint"]
                require(isinstance(fp, list) and len(fp) == 48)
                result["fingerprint"] = [number(v, 0, 255) for v in fp]
    else:
        require(kind == "closed" and energy)
    return result


class Journal:
    def __init__(self, path):
        self.db = sqlite3.connect(path)
        self.pending_photos = {}
        self.db.executescript("""
          CREATE TABLE IF NOT EXISTS records (
            person TEXT, id TEXT, kind TEXT, value TEXT, PRIMARY KEY(person,id));
          CREATE TABLE IF NOT EXISTS meal_photos (
            person TEXT, photo TEXT, meal TEXT, jpeg BLOB NOT NULL, PRIMARY KEY(person,photo));
          CREATE INDEX IF NOT EXISTS meal_photo_parent ON meal_photos(person, meal);
          CREATE TABLE IF NOT EXISTS forecasts (
                person TEXT, day TEXT, prediction TEXT, issued TEXT, PRIMARY KEY(person,day));
          CREATE TABLE IF NOT EXISTS companion (person TEXT PRIMARY KEY, phone TEXT, seen TEXT);
          -- Retire legacy upload credentials and delivery metadata only.
          DROP TABLE IF EXISTS link;
          DROP TABLE IF EXISTS receipts;
        """)

        columns = {r[1] for r in self.db.execute("PRAGMA table_info(meal_photos)")}
        if "info" not in columns:
            self.db.execute("ALTER TABLE meal_photos ADD COLUMN info TEXT")

    def stage_photo(self, jpeg, key=None, info=None):
        # Only valid saved meals enter the album. Allow a short undo after deletion.
        now = time.monotonic()
        while self.pending_photos:
            oldest = next(iter(self.pending_photos))
            if len(self.pending_photos) < 64 and self.pending_photos[oldest][0] > now:
                break
            self.pending_photos.pop(oldest)
        key = key or secrets.token_hex(16)
        self.pending_photos.pop(key, None)
        self.pending_photos[key] = (now + 600, jpeg, info)
        return key

    def meal_photo(self, person, key):
        row = self.db.execute("SELECT jpeg FROM meal_photos WHERE person=? AND photo=?", (person, key)).fetchone()
        return row[0] if row else None

    def meal_info(self, person, key):
        row = self.db.execute("SELECT info FROM meal_photos WHERE person=? AND photo=?", (person, key)).fetchone()
        return json.loads(row[0]) if row and row[0] else None

    def link_photos(self, person, meal, data):
        # Preserve links even when an older editor sends just the ingredients.
        keys = [
            k
            for (k,) in self.db.execute(
                "SELECT photo FROM meal_photos WHERE person=? AND meal=? ORDER BY rowid", (person, meal)
            )
        ]
        for key in data.get("mealPhotos", []):
            if key in keys:
                continue
            expires, jpeg, info = self.pending_photos.get(key, (0, None, None))
            require(expires > time.monotonic(), "La foto ha caducado. Vuelve a analizar el plato.")
            require(
                not self.db.execute("SELECT 1 FROM meal_photos WHERE person=? AND photo=?", (person, key)).fetchone()
            )
            self.db.execute(
                "INSERT INTO meal_photos(person,photo,meal,jpeg,info) VALUES (?,?,?,?,?)",
                (person, key, meal, jpeg, json.dumps(info)),
            )
            keys.append(key)
        if keys:
            require(len(keys) <= 40)
            data["mealPhotos"] = keys

    def plates(self, person):
        row = self.db.execute("SELECT value FROM records WHERE person=? AND id='config'", (person,)).fetchone()
        cfg = json.loads(row[0]) if row else {}

        def diameters(profile):
            others = [profile[k] for k in ("plate2", "plate3") if profile.get(k)]
            return {"plate": profile.get("plate"), **({"plates": others} if others else {})}

        result = diameters(cfg)
        if cfg.get("alegia"):
            result["alegia"] = diameters(cfg["alegia"])
        if cfg.get("handCm"):
            result["handCm"] = cfg["handCm"]
        return result

    def rows(self, person):
        return [
            dict(id=key, kind=kind, **json.loads(raw))
            for key, kind, raw in self.db.execute(
                "SELECT id,kind,value FROM records WHERE person=? ORDER BY rowid", (person,)
            )
        ]

    def put(self, person, key, kind, value):
        self.db.execute(
            "INSERT INTO records VALUES (?,?,?,?) ON CONFLICT(person,id) DO UPDATE SET value=excluded.value",
            (person, key, kind, json.dumps(value, ensure_ascii=False, allow_nan=False)),
        )

    def import_workouts(self, person, workouts, now):
        """Accept only the selected summaries, atomically and once per session."""
        require(person == AITOR and isinstance(workouts, list) and 1 <= len(workouts) <= 5000)
        added = 0
        with self.db:
            for row in workouts:
                require(isinstance(row, dict))
                start = int(number(row["start"], 946684800000, now.timestamp() * 1000))
                day = datetime.fromtimestamp(start / 1000, now.tzinfo).date().isoformat()
                data = entry({**row, "day": day, "kind": "workout"}, True, now)
                data.update(source="Apple", start=start)
                added += self.db.execute(
                    "INSERT OR IGNORE INTO records VALUES (?,?,?,?)",
                    (person, f"apple-workout-{start}", "workout", json.dumps(data, ensure_ascii=False)),
                ).rowcount
        return added

    def capture(self, person, key, row, now):
        """One record per capture, including after a dropped response and a retry."""
        require(isinstance(key, str) and len(key) == 32 and all(c in "0123456789abcdef" for c in key))
        require(isinstance(row, dict) and row.get("kind") == "meal" and "id" not in row)
        data = entry(row, person == AITOR, now)
        key = "photo-" + key
        with self.db:
            old = self.db.execute("SELECT value FROM records WHERE person=? AND id=?", (person, key)).fetchone()
            if old:
                require(json.loads(old[0]) == data, "Esta foto ya está guardada. Edita la comida en el diario.")
                return
            self.reopen(person, data["day"])
            self.link_photos(person, key, data)
            self.put(person, key, "meal", data)

    def change(self, person, row, now, *, draft=None, meal_only=False):
        with self.db:
            key = row.get("id")
            kind = row.get("kind")
            if draft is not None:
                require(isinstance(draft, str) and len(draft) == 32 and all(c in "0123456789abcdef" for c in draft))
                require(kind in ("meal", "recipe", "measure", "workout", "fast", "config"))
            if key is not None:
                key = text(key, 100)
                found = self.db.execute(
                    "SELECT kind,value FROM records WHERE person=? AND id=?", (person, key)
                ).fetchone()
                require(
                    found and (kind == "delete" or (found[0] == kind and not key.startswith("apple-"))),
                    "Registro no disponible",
                )
                require(not meal_only or found[0] == "meal")
                if found[0] == "meal":
                    self.reopen(person, json.loads(found[1])["day"])
            if kind == "delete":
                require(key)
                if found[0] == "meal":
                    for photo, jpeg, info in self.db.execute(
                        "SELECT photo,jpeg,info FROM meal_photos WHERE person=? AND meal=?", (person, key)
                    ):
                        self.stage_photo(jpeg, photo, json.loads(info) if info else None)
                    self.db.execute("DELETE FROM meal_photos WHERE person=? AND meal=?", (person, key))
                self.db.execute("DELETE FROM records WHERE person=? AND id=?", (person, key))
                return
            data = entry(row, person == AITOR, now)
            if draft is not None and key is None and kind != "config":
                # A dropped create response must not duplicate a meal on retry.
                key = "draft-" + draft
                old = self.db.execute(
                    "SELECT kind,value FROM records WHERE person=? AND id=?", (person, key)
                ).fetchone()
                if old:
                    require(old[0] == kind)
                    if json.loads(old[1]) == data:
                        return key
                    if kind == "meal":
                        self.reopen(person, json.loads(old[1])["day"])
            if kind == "config":
                key = "config"
                if data.get("adaptive") and data.get("pace"):
                    old = self.db.execute(
                        "SELECT value FROM records WHERE person=? AND id='config'", (person,)
                    ).fetchone()
                    prior = json.loads(old[0]) if old else {}
                    same_goal = all(data[k] == prior.get(k) for k in ("pace", "target"))
                    data["paceSince"] = (same_goal and prior.get("paceSince")) or now.date().isoformat()
            if kind == "weightPrivacy":
                key = "weightPrivacy"
            if kind == "event":
                event_key = "event-" + data["day"]
                require(key is None or key == event_key)
                key = event_key
            if kind == "closed":
                key = "closed-" + data["day"]
            if kind == "fast":
                for old_id, raw in self.db.execute(
                    "SELECT id,value FROM records WHERE person=? AND kind='fast'", (person,)
                ):
                    old = json.loads(raw)
                    require(
                        key == old_id
                        or data.get("end", math.inf) <= old["start"]
                        or old.get("end", math.inf) <= data["start"],
                        "Ya hay un ayuno en ese intervalo",
                    )
            if kind == "meal":
                self.reopen(person, data["day"])
            key = key or secrets.token_hex(10)
            if kind == "meal":
                self.link_photos(person, key, data)
            self.put(person, key, kind, data)
            return key

    def reopen(self, person, day):
        self.db.execute("DELETE FROM records WHERE person=? AND id=?", (person, "closed-" + day))
