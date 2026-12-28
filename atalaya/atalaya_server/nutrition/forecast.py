"""Tomorrow's weigh-in, issued today. Prediction first, then learning from what the scale says.

The filter (body.py) and its trained correction (net.py) each give their forecast, next to simply
repeating the last weight. How much each one counts is learned from this person's own weigh-ins,
so a correction that does not hold for them fades away. The margin is tracked the same way.

Each day gets one target. Estimates for tomorrow can change up to midnight, but past
issued forecasts cannot be rewritten by backfills. Replays are kept separate.
"""

import json
import math
from datetime import date, timedelta
from statistics import median

from . import body, course, net
from .records import AITOR, WIDTHS

DAY = timedelta(days=1)
VERSION = 6
SILENCE = 14  # days without a weigh-in after which tomorrow is not forecast
LEARNED = net.load()
FILTER = {**body.NOISE, **LEARNED.get("filter", {})}
# Nobody starts ahead: on invented people the network wins, on real ones repeating the last weight is
# hard to beat, so each person's own weigh-ins decide, and soon.
EXPERTS = {"last": 1 / 3, "filter": 1 / 3, "net": 1 / 3}
HASTE = 0.5
OUTSIDE = 0.2  # the margin is meant to miss one weigh-in in five
LABELS = {
    "diary": "Comidas",
    "activity": "Actividad",
    "trend": "Tendencia",
    "water": "Agua de paso",
    "rhythm": "Ritmo semanal",
    "scale": "Vuelta a tu nivel",
    "net": "Corrección aprendida",
    **{k: label for k, (label, *_) in body.DRIVERS.items()},
}


def aggregate(rows, energy):
    daily = {}
    for r in rows:
        if not r.get("day"):
            continue
        d = daily.setdefault(date.fromisoformat(r["day"]), {})
        if r["kind"] == "measure":
            if r.get("weight") and (r.get("source") != "Apple" or "weight" not in d):
                d["weight"] = r["weight"]
            if r.get("waist") and not any(k in r for k in WIDTHS):
                # A tape around the waist, not the outline of a photo.
                d["waist"] = r["waist"]
        elif r["kind"] == "event":
            d["events"] = r["tags"]
        elif r["kind"] == "workout":
            d["minutes"] = d.get("minutes", 0) + r["minutes"]
            if energy and r.get("kcal") is not None:
                d["logged"] = d.get("logged", 0) + r["kcal"]
        elif energy:
            if r["kind"] == "meal":
                kcal = sum(p["grams"] * p["kcal"] / 100 for p in r["parts"])
                d["intake"] = d.get("intake", 0) + kcal
                # Where a food says nothing of its carbs, the usual share of the energy.
                d["carbs"] = d.get("carbs", 0) + sum(
                    p["grams"] / 100 * p.get("carbs", 0.45 * p["kcal"] / 4) for p in r["parts"]
                )
                d["supper"] = d.get("supper", 0) + (kcal if r.get("slot") == "Cena" else 0)
            elif r["kind"] == "closed":
                d["closed"] = True
            elif r["kind"] == "energy":
                for key in ("active", "exercise", "fat", "lean"):
                    if key in r:
                        d[key] = r[key]
                if r.get("workoutCut"):
                    d["cut"] = r["workoutKcal"]
                if "resting" in r:
                    d["burnt"] = r["resting"], r.get("restingHour", 23)
                if "sleep" in r:
                    d["sleep"] = r["sleep"] / 60
                # A midday sync is not a full day of rest. Old entries have no hour.
                if 1000 <= r.get("resting", 0) <= 6500 and r.get("restingHour", 23) >= 22:
                    d["resting"] = r["resting"]
    usual = median([d["weight"] for d in daily.values() if "weight" in d] or [1])
    for day in daily.values():
        if "weight" in day and not 0.7 < day["weight"] / usual < 1.4:
            del day["weight"]
        # A phone that stopped sending halfway has not seen a quiet day, only a part of one.
        resting, hour = day.pop("burnt", (1000, 23))
        if resting < 1000 or hour < 20:
            day.pop("active", None)
        # Nor has one that stopped in the middle of a workout, until its kcal are written by hand.
        cut, logged = day.pop("cut", None), day.pop("logged", None)
        if cut is not None and "active" in day:
            if logged is None:
                del day["active"]
            else:
                day["active"] += max(0, logged - cut)
        if "exercise" in day:
            day["minutes"] = max(day.get("minutes", 0), day.pop("exercise"))
        if not day.get("intake"):
            day.pop("closed", None)
    return daily


def profile(cfg):
    """The person as the equations need them, on any date. Unknown sex or age stay out."""

    def on(day):
        known = {k: cfg[k] for k in ("height", "basal") if cfg.get(k)}
        if cfg.get("born"):
            known["age"] = day.year - cfg["born"]
        if cfg.get("sex"):
            known["male"] = cfg["sex"] == "male"
        return known

    return on


class Judge:
    """Weights for the experts (exponential, with a fixed share) and a margin that learns its misses.

    The margin follows Gibbs & Candès (DtACI, JMLR 2024): several step sizes at once, each moving
    its quantile after every miss or hit, weighted by how well each one has been doing.
    """

    STEPS = (0.01, 0.03, 0.09)

    def __init__(self):
        self.weights = dict(EXPERTS)
        self.radii = [1.4] * len(self.STEPS)  # a little wide until this person's own misses are known
        self.trust = [1.0] * len(self.STEPS)
        self.count = 0

    @property
    def radius(self):
        total = sum(self.trust)
        return max(0.5, sum(r * t for r, t in zip(self.radii, self.trust, strict=True)) / total)

    def learn(self, actual, given, predicted, sd):
        self.count += 1
        scored = {k: w * math.exp(-HASTE * min(4, abs(actual - given[k]) / sd)) for k, w in self.weights.items()}
        total = sum(scored.values())
        self.weights = {k: 0.99 * w / total + 0.01 * EXPERTS[k] for k, w in scored.items()}
        score = abs(actual - predicted) / sd
        for i, step in enumerate(self.STEPS):
            missed = score > self.radii[i]
            pinball = (score - self.radii[i]) * ((1 - OUTSIDE) if missed else -OUTSIDE)
            self.trust[i] *= math.exp(-0.5 * min(3, pinball))
            self.radii[i] += step * (missed - OUTSIDE)
        total = sum(self.trust)
        self.trust = [0.98 * t / total + 0.02 / len(self.trust) for t in self.trust]


def replay(daily, today, who=None):
    """Every day as it would have been forecast. Returns the forecasts and what the filter knows."""
    start = today - 730 * DAY
    recent = {d: row for d, row in daily.items() if start <= d <= today}
    state, steps = body.run(recent, today, who or profile({}), noise=FILTER, watch=course.watcher(FILTER))
    answers = net.read(steps, LEARNED.get("net"))
    judge, result, pending = Judge(), [], None
    last = since = None
    for step, answer in zip(steps, answers, strict=True):
        weight = None if step.get("odd") else recent.get(step["day"], {}).get("weight")
        if pending and weight is not None:
            judge.learn(weight, *pending)
        pending = None
        shift, widen = answer.get("next", (0.0, 1.0))
        if weight is not None:
            last, since = weight, step["day"]
        # A morning without the scale does not leave tomorrow without a forecast, only with a wider one.
        if last is None or (step["day"] - since).days > SILENCE:
            continue
        given = {"last": last, "filter": step["next"], "net": step["next"] + shift * step["error"]}
        sd = step["error"] * widen
        mix = judge.weights
        predicted = round(sum(mix[k] * v for k, v in given.items()), 3)
        # From the last weigh-in to tomorrow's, one reason at a time.
        moved = {**step["moved"], "scale": step["level"] - last}
        moved = {k: v * (1 - mix["last"]) for k, v in moved.items()}
        moved["net"] = mix["net"] * shift * step["error"]
        factors = dict.fromkeys(LABELS.values(), 0.0)
        for key, value in moved.items():
            factors[LABELS[key]] += value
        result.append(
            dict(
                day=(step["day"] + DAY).isoformat(),
                predicted=predicted,
                baseline=last,
                since=since.isoformat(),
                trained=judge.count,
                version=VERSION,
                adjustmentShare=round(1 - mix["last"], 3),
                learnedShare=round(mix["net"], 3),
                factors={k: round(v, 3) for k, v in factors.items()},
                band=round(judge.radius * sd, 3),
            )
        )
        pending = (given, predicted, sd)
    return result, state, steps, answers


def record(journal, person, now, rows, simulated=None):
    """Keep tomorrow's forecast as issued. `simulated` spares a replay already done."""
    today = now.date()
    if simulated is None:
        cfg = next((r for r in rows if r["kind"] == "config"), {})
        simulated = replay(aggregate(rows, person == AITOR), today, profile(cfg))[0]
    simulated = [r for r in simulated if r["day"] > (today - 365 * DAY).isoformat()]
    tomorrow = (today + DAY).isoformat()
    future = simulated[-1] if simulated and simulated[-1]["day"] == tomorrow else None
    with journal.db:
        if future:
            raw = json.dumps(future, ensure_ascii=False)
            journal.db.execute(
                """INSERT INTO forecasts VALUES (?,?,?,?)
                 ON CONFLICT(person,day) DO UPDATE SET prediction=excluded.prediction, issued=excluded.issued
                 WHERE forecasts.prediction != excluded.prediction""",
                (person, tomorrow, raw, now.isoformat()),
            )
        else:
            journal.db.execute("DELETE FROM forecasts WHERE person=? AND day=?", (person, tomorrow))
    live = [
        {**json.loads(raw), "issued": issued}
        for raw, issued in journal.db.execute(
            "SELECT prediction,issued FROM forecasts WHERE person=? ORDER BY day", (person,)
        )
    ]
    return {"live": live, "replay": simulated}
