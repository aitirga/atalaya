"""What Atalaya used until 0.10: the yardstick for the new models. Not used by the app."""

import math
from datetime import timedelta
from statistics import median

from atalaya_server.nutrition.records import EVENTS

DAY = timedelta(days=1)
VERSION = 3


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
    for tag, label in EVENTS.items():
        x[label] = int(tag in current.get("events", ()))
    return x


def contribution(learner, inputs):
    """Explain a bounded change in kg as the sum of its signed terms."""
    keys = list(inputs)
    if learner.count < 7:
        return dict.fromkeys(keys, 0.0)
    parts = {k: inputs[k] * w for k, w in zip(keys, learner.weights, strict=True)}
    scale = 0.7 / max(0.7, abs(sum(parts.values())))
    return {k: v * scale for k, v in parts.items()}


def support(gains, default, minimum, margin):
    """Shrink when past improvements are small compared with their variability."""
    if len(gains) < minimum:
        return default
    recent = gains[-56:]
    norm = math.sqrt(sum(x * x for x in recent))
    evidence = sum(recent) / norm if norm else 0
    return max(0.0, min(1.0, (evidence - margin) / 1.5))


def replay(daily, today, energy):
    size = (8 if energy else 6) + len(EVENTS)
    learner = Regression(size)
    weekly = Regression(size + 2)
    past, result, errors = [], [], []
    adjustments, seasonality = [], []
    # Consume observations in temporal order. Never fill gaps using later measurements.
    start = max(min(daily, default=today), today - 365 * DAY)
    pending = None
    for i in range((today - start).days + 1):
        day = start + DAY * i
        row = daily.get(day, {})
        if pending and "weight" in row:
            x, baseline, prediction, plain, periodic, mixed = pending
            change = row["weight"] - baseline
            if abs(change) <= 3:
                if learner.count >= 7:
                    # Each competitor issued its own prediction before seeing this observation.
                    adjustments.append(abs(change) - abs(change - mixed))
                    seasonality.append(abs(change - plain) - abs(change - periodic))
                learner.learn(x[:-2], change)
                weekly.learn(x, change)
            errors.append(abs(row["weight"] - prediction))
        pending = None
        if "weight" in row:
            features = inputs(row, past[-21:], energy)
            angle = day.weekday() * math.tau / 7
            extended = {**features, "sin": math.sin(angle), "cos": math.cos(angle)}
            simple = contribution(learner, features)
            season = contribution(weekly, extended)
            harmonic = season.pop("sin") + season.pop("cos")
            blend = support(seasonality, default=0, minimum=28, margin=0.65)
            factors = {k: (1 - blend) * v + blend * season[k] for k, v in simple.items()}
            if blend:
                factors["Ritmo semanal"] = harmonic * blend
            raw = sum(factors.values())
            shrink = support(adjustments, default=0.7, minimum=12, margin=-0.55)
            baseline = row["weight"]
            forecast = round(baseline + raw * shrink, 3)
            pending = (
                list(extended.values()),
                baseline,
                forecast,
                sum(simple.values()),
                sum(season.values()) + harmonic,
                raw,
            )
            result.append(
                dict(
                    day=(day + DAY).isoformat(),
                    predicted=forecast,
                    baseline=baseline,
                    trained=learner.count,
                    version=VERSION,
                    adjustmentShare=round(shrink, 3) if learner.count >= 7 else 0,
                    weeklyShare=round(blend, 3),
                    factors={k: round(v * shrink, 3) for k, v in factors.items()},
                    band=round(sorted(errors[-42:])[(4 * min(len(errors), 42) - 1) // 5], 3)
                    if len(errors) >= 10
                    else None,
                )
            )
        past.append(row)
    return result


def slope(points):
    """Theil-Sen over (day number, kg), as the page's `trend`: slope and today's level."""
    slopes = [(b[1] - a[1]) / (b[0] - a[0]) for i, a in enumerate(points) for b in points[i + 1 :] if b[0] - a[0] >= 5]
    if not slopes or len(points) < 4 or points[-1][0] - points[0][0] < 7:
        return None, points[-1][1] if points else None
    rate = median(slopes)
    return rate, median(w + rate * (points[-1][0] - t) for t, w in points)


def maintenance(daily, day):
    """The page's old sum: the watch's medians, nudged by 7,700 kcal/kg when 28 tidy days allow it."""
    past = [(i, daily.get(day - i * DAY, {})) for i in range(42, 0, -1)]
    watch = [r for i, r in past if i <= 14 and "active" in r and r.get("resting", 0) >= 1000]
    base = None
    if len(watch) >= 7:
        base = median(r["resting"] for r in watch) + median(r["active"] for r in watch)
    points = [(-i, r["weight"]) for i, r in past if "weight" in r]
    observed = None
    if len(points) >= 20 and points[-1][0] - points[0][0] >= 28 and points[-1][0] >= -7:
        window = [r for i, r in past if points[0][0] <= -i < points[-1][0]]
        closed = [r["intake"] for r in window if r.get("closed")]
        rate, _ = slope(points)
        if len(closed) >= 0.9 * len(window) and rate is not None and abs(rate) < 0.2:
            observed = sum(closed) / len(closed) - rate * 7700
            observed = observed if 1200 <= observed <= 6500 else None
    base = base if base is not None else observed
    if base is None:
        return None
    return base + (bounded((observed - base) * 0.5, 250) if observed is not None else 0)
