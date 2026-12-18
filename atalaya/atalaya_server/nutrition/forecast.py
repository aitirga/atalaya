"""Online next-day mass forecast. Prediction first, then update from the newly observed target.

Each day gets one target. Estimates for tomorrow can change up to midnight, but past
issued forecasts cannot be rewritten by backfills. Replays are kept separate.
"""

import json
from datetime import date, timedelta
from statistics import median

from .records import AITOR

DAY = timedelta(days=1)
VERSION = 1


def bounded(x, limit):
    return min(limit, max(-limit, x))


def dot(a, b):
    return sum(x * y for x, y in zip(a, b, strict=True))


class Regression:
    """Recursive least squares with ridge prior, exponential forgetting and bounded innovation."""

    def __init__(self, n):
        self.weights = [0.0] * n
        self.cov = [[float(i == j) / 8 for j in range(n)] for i in range(n)]
        self.count = 0

    def learn(self, x, y):
        forget = 0.986
        proj = [dot(row, x) for row in self.cov]
        gain = [p / (forget + dot(x, proj)) for p in proj]
        error = bounded(y - dot(x, self.weights), 0.9)
        for i, k in enumerate(gain):
            self.weights[i] += k * error
            self.cov[i] = [(a - k * b) / forget for a, b in zip(self.cov[i], proj, strict=True)]
        self.count += 1


def aggregate(rows, energy):
    daily = {}
    for r in rows:
        if not r.get("day"):
            continue
        d = daily.setdefault(date.fromisoformat(r["day"]), {})
        if r["kind"] == "measure" and r.get("weight") and (r.get("source") != "Apple" or "weight" not in d):
            d["weight"] = r["weight"]
        elif r["kind"] == "workout":
            d["minutes"] = d.get("minutes", 0) + r["minutes"]
        elif energy:
            if r["kind"] == "meal":
                d["intake"] = d.get("intake", 0) + sum(p["grams"] * p["kcal"] / 100 for p in r["parts"])
            elif r["kind"] == "closed":
                d["closed"] = True
            elif "active" in r:
                d["active"] = r["active"]
    return daily


def inputs(current, prior, energy):
    def diff(key, size):
        values = [p[key] for p in prior if key in p and (key != "intake" or p.get("closed"))]
        if len(values) < 3 or key not in current:
            return 0
        return bounded((current[key] - median(values)) / size, 2)

    recent = [p["weight"] for p in prior[-7:] if "weight" in p]
    x = {
        "Ajuste medio": 1,
        "Peso reciente": diff("weight", 0.7),
        "Cambio de ayer": bounded((current["weight"] - prior[-1]["weight"]) / 0.45, 2)
        if prior and "weight" in prior[-1]
        else 0,
        "Variación a 3 días": bounded((current["weight"] - prior[-3]["weight"]) / 0.6, 2)
        if len(prior) >= 3 and "weight" in prior[-3]
        else 0,
        "Tendencia": bounded((recent[-1] - recent[0]) / 0.6, 2) if len(recent) >= 3 else 0,
        "Entrenamiento": min(2, current.get("minutes", 0) / 60),
    }
    if energy:
        x["Ingesta"] = diff("intake", 500) if current.get("closed") else 0
        x["Actividad"] = diff("active", 350)
    return x


def replay(daily, today, energy):
    learner = Regression(8 if energy else 6)
    past = []
    result = []
    errors = []
    recent_errors = []
    # Consume observations in temporal order. Never fill gaps using later measurements.
    start = max(min(daily, default=today), today - 365 * DAY)
    pending = None
    for i in range((today - start).days + 1):
        day = start + DAY * i
        row = daily.get(day, {})
        if pending and "weight" in row:
            x, baseline, prediction, unshrunk = pending
            change = row["weight"] - baseline
            if abs(change) <= 3:
                if learner.count >= 7:
                    recent_errors.append(abs(change) - abs(change - unshrunk))
                learner.learn(x, change)
            errors.append(abs(row["weight"] - prediction))
        pending = None
        if "weight" in row:
            features = inputs(row, past[-21:], energy)
            x = list(features.values())
            weights = learner.weights if learner.count >= 7 else [0] * len(x)
            factors = {k: v * b for (k, v), b in zip(features.items(), weights, strict=True)}
            adjustment = sum(factors.values())
            shrink = 0.7 / max(0.7, abs(adjustment))
            unshrunk = adjustment * shrink
            # Shrink towards persistence when recent one-step forecast errors favour it.
            if len(recent_errors) >= 12:
                recent = recent_errors[-28:]
                advantage = sum(recent) / len(recent)
                shrink *= max(0.10, min(1, 0.65 + 12 * advantage))
            baseline = row["weight"]
            forecast = round(baseline + adjustment * shrink, 3)
            pending = x, baseline, forecast, unshrunk
            result.append(
                dict(
                    day=(day + DAY).isoformat(),
                    predicted=forecast,
                    baseline=baseline,
                    trained=learner.count,
                    version=VERSION,
                    factors={k: round(v * shrink, 3) for k, v in factors.items()},
                    band=round(sorted(errors[-42:])[(4 * min(len(errors), 42) - 1) // 5], 3)
                    if len(errors) >= 10
                    else None,
                )
            )
        past.append(row)
    return result


def record(journal, person, now, rows):
    today = now.date()
    daily = aggregate(rows, person == AITOR)
    simulated = replay(daily, today, person == AITOR)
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
