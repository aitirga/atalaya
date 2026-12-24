"""What the scale, the diary and the watch say together about one body.

A Kalman filter over an energy-balance model (energy.py). Each morning the weight is tissue, plus
water and gut contents that come and go within days, plus the weekly rhythm, plus the scale's
noise. Tissue follows the energy balance: a closed diary day moves it by what was eaten minus the
maintenance, which is learned in the diary's own kcal, so a diary that always forgets the oil
still gives the right target. Days without a closed diary follow the recent imbalance instead.

The filter only looks back: `run` gives for each day what was known then. `smooth` goes over it
backwards to explain the past. Plain Python, 17 numbers of state, a year in well under a second.
"""

import math
from datetime import timedelta

from . import energy
from .records import EVENTS

DAY = timedelta(days=1)
# Tissue (kg), maintenance (Mcal/day), recent imbalance (Mcal/day), water (kg), and how much of the
# watch's activity turns into expenditure. Then the week's two harmonics and what moves the water.
B, M, V, G, K, WEEK = 0, 1, 2, 3, 4, 5
DRIVERS = {
    "carbs": ("Hidratos", 0.55, 0.35),
    "minutes": ("Entrenamiento", 0.0, 0.15),
    "supper": ("Cena", 0.08, 0.1),
    "sleep": ("Sueño", 0.0, 0.06),
    "party": (EVENTS["party"], 0.1, 0.35),
    "feast": (EVENTS["feast"], 0.25, 0.35),
    "drinks": (EVENTS["drinks"], 0.0, 0.35),
    "late": (EVENTS["late"], 0.15, 0.3),
    "other": (EVENTS["other"], 0.15, 0.35),
}
FIRST = WEEK + 4
SIZE = FIRST + len(DRIVERS)
# The weekly rhythm of 1,421 people with a connected scale, in parts of the weight: highest on
# Monday, lowest on Friday (Turicchi et al., PLoS ONE 2020;15:e0232152, table 2).
RHYTHM = (0.00167, 0.00013, 0.00053, -0.00021)
# Fitted by tools/nutrition_lab/tune.py. The trained file (net.py) brings the latest ones.
NOISE = dict(
    scale=0.0027,  # of the weight: the scale, the clothes, the moment
    water=0.0038,  # of the weight: a day's change in water nobody recorded
    stay=0.41,  # share of the water left the next day
    closed=0.58,  # Mcal: a closed day still has guesses in it
    open=0.56,  # Mcal: a day without a diary
    drift=0.016,  # Mcal: how much the maintenance wanders in a day
    swing=0.085,  # Mcal: how much the imbalance changes in a day without a diary
    memory=25.0,  # days: an imbalance does not last for ever
    follow=0.17,  # how fast the recent imbalance follows the diary
    noted=0.79,  # share of the food that a diary usually holds
    moves=0.77,  # how much carbs, dinners and parties move the water, against DRIVERS
)


def dot(a, b):
    return sum(map(float.__mul__, a, b))


class Usual:
    """A running mean that starts as a plain average and then forgets."""

    def __init__(self, days, start=None):
        self.days, self.value, self.count = days, start, 0

    def add(self, x):
        self.count += 1
        self.value = x if self.value is None else self.value + (x - self.value) / min(self.count + 1, self.days)


def week(day):
    angle = day.weekday() * math.tau / 7
    return (math.cos(angle), math.sin(angle), math.cos(2 * angle), math.sin(2 * angle))


class Filter:
    def __init__(self, profile, weight, noise=NOISE):
        self.noise = noise
        self.profile = profile
        self.reference = weight
        self.readings = {}
        self.resting, self.active = Usual(28), Usual(28)
        self.minutes, self.supper, self.sleep = Usual(28), Usual(28), Usual(28)
        self.carbs, self.recent = Usual(90), Usual(10)
        self.spread, self.seen = 1.0, 0
        self.closed = 0
        self.watched = False
        self.body(weight)
        # Before any diary, what the equations say, next to people of this size if they can be named.
        total, sd = self.equations()
        measured = energy.labelled_water(profile, weight)
        if measured:
            sd = max(sd, 0.12 * total)
            total, sd, _ = energy.combine([("", total, sd), ("", measured * noise["noted"], 0.2 * measured)])
        self.x = [weight, total / 1000, 0.0, 0.0, 1 - energy.COMPENSATED]
        moves = noise.get("moves", 1.0)
        self.x += [weight * r for r in RHYTHM] + [moves * mean for _, mean, _ in DRIVERS.values()]
        spread = [1.2, sd / 1000, 0.35, weight * 0.005, 0.22]
        spread += [weight * 0.0013] * 4 + [moves * sd for _, _, sd in DRIVERS.values()]
        self.p = [[spread[i] ** 2 if i == j else 0.0 for j in range(SIZE)] for i in range(SIZE)]

    def body(self, weight):
        """Refresh what the equations say of this body with the readings so far."""
        self.fat = energy.fat_share(self.profile, weight, self.readings)
        known = {**self.readings, "resting": self.resting.value, "minutes": 7 * (self.minutes.value or 0)}
        self.basal, self.basal_sd, self.sources = energy.resting(self.profile, weight, self.fat, known)
        self.density, self.fat_part, rest = energy.tissue(weight * self.fat[0])
        moving = self.active.value if self.active.value is not None else 0.35 * self.basal
        self.slope = (rest + moving / weight) / 1000  # Mcal a day per kg of body

    def observe(self, h, value, variance):
        ph = [dot(row, h) for row in self.p]
        s = dot(ph, h) + variance
        error = value - dot(h, self.x)
        gain = [v / s for v in ph]
        self.x = [a + k * error for a, k in zip(self.x, gain, strict=True)]
        self.p = [[a - k * b for a, b in zip(row, ph, strict=True)] for row, k in zip(self.p, gain, strict=True)]
        return error, s, gain

    def weigh(self, day, weight):
        """Take in a weigh-in. The odd one (clothes on, after dinner) counts less."""
        h = [1.0, 0.0, 0.0, 1.0, 0.0, *week(day)] + [0.0] * len(DRIVERS)
        variance = (self.spread * self.noise["scale"] * self.reference) ** 2
        error = weight - dot(h, self.x)
        s = sum(a * dot(row, h) for a, row in zip(h, self.p, strict=True)) + variance
        z = abs(error) / math.sqrt(s)
        if z > 2.5:
            # Down to the influence a 2.5-sigma error would have had.
            variance += s * (z / 2.5 - 1)
        error, s, gain = self.observe(h, weight, variance)
        # How noisy this person's weigh-ins are, relative to what is assumed.
        self.seen += 1
        rate = 1 / min(self.seen + 14, 60)
        self.spread = min(3.0, max(0.35, self.spread * math.sqrt(1 + rate * (min(z, 3) ** 2 - 1))))
        return h, error, s, gain

    def equations(self):
        """The maintenance the equations and the watch would give, in the diary's kcal, and its error."""
        eat = 1 - energy.DIGESTION
        if self.active.count < 7:
            total, sd = 1.6 * self.basal, 0.17 * self.basal
        else:
            total = (self.basal + (1 - energy.COMPENSATED / 2) * self.active.value) / eat
            sd = math.hypot(self.basal_sd, 0.25 * self.active.value) / eat
        # What people write down is below what they eat.
        return total * self.noise["noted"], math.hypot(sd, 0.09 * total)

    def anchor(self):
        """Once a week they count as evidence: in full the first time the watch has a week, then lightly."""
        total, sd = self.equations()
        fresh = self.active.count >= 7 and not self.watched
        self.watched = self.watched or fresh
        h = [0.0] * SIZE
        h[M] = 1.0
        return (h, *self.observe(h, total / 1000, (sd / 1000) ** 2 * (1.3 if fresh else 60 / 7)))

    def learn(self, row):
        """What a finished day adds to the person's usual values."""
        for key in ("fat", "lean", "waist"):
            if row.get(key):
                self.readings[key] = row[key]
        for key, usual in (("resting", self.resting), ("sleep", self.sleep)):
            if row.get(key) is not None:
                usual.add(row[key])
        self.minutes.add(row.get("minutes", 0))

    def drivers(self, row):
        """What moves the water overnight, each against this person's usual day."""
        z = dict.fromkeys(DRIVERS, 0.0)
        for tag in row.get("events", ()):
            z[tag] = 1.0
        z["minutes"] = min(3.0, row.get("minutes", 0) / 60) - min(3.0, (self.minutes.value or 0) / 60)
        if row.get("sleep") is not None and self.sleep.value is not None:
            z["sleep"] = max(-4.0, min(4.0, row["sleep"] - self.sleep.value))
        if row.get("closed"):
            carbs = row.get("carbs")
            carbs = row["intake"] * 0.45 / 4 if carbs is None else carbs
            if self.carbs.value is None:
                self.carbs.value = max(120.0, 0.45 * 1000 * self.x[M] / 4)
            z["carbs"] = max(-0.9, min(1.5, carbs / max(60.0, self.carbs.value) - 1))
            self.carbs.add(carbs)
            self.recent.add(z["carbs"])
            if row.get("supper") is not None:
                if self.supper.value is not None:
                    z["supper"] = max(-2.0, min(3.0, (row["supper"] - self.supper.value) / 500))
                self.supper.add(row["supper"])
        elif self.recent.value is not None:
            z["carbs"] = self.recent.value
        return z

    @property
    def lasting(self):
        """Water (kg) that stays while the person keeps eating as lately: a low-carb month, say."""
        return (self.recent.value or 0.0) * self.x[FIRST] / (1 - self.noise["stay"])

    def advance(self, row):
        """From this morning to the next one. Returns the transition and each term's share in kg."""
        n, x = self.noise, self.x
        kcal = self.density / 1000  # Mcal per kg
        z = self.drivers(row)
        active = row.get("active")
        extra = 0.0 if active is None or self.active.value is None else (active - self.active.value) / 1000
        extra = max(-1.5, min(2.5, extra))
        shift = [0.0] * SIZE
        rows = {}
        eat = 1 - energy.DIGESTION
        tissue = [0.0] * SIZE
        if row.get("closed"):
            tissue[M], tissue[K] = -eat / kcal, -extra / kcal
            shift[B] = eat * row["intake"] / 1000 / kcal
            follow = [0.0] * SIZE
            follow[V], follow[M], follow[K] = 1 - n["follow"], -eat * n["follow"], -extra * n["follow"]
            shift[V] = n["follow"] * eat * row["intake"] / 1000
            rows[V] = follow
            self.closed += 1
            wobble, swing = n["closed"], 0.0
        else:
            tissue[V] = 1 / kcal
            follow = [0.0] * SIZE
            follow[V] = math.exp(-1 / n["memory"])
            rows[V] = follow
            wobble, swing = n["open"], n["swing"]
        # A heavier body spends more: the maintenance moves with the tissue, and with the usual activity.
        keep = [self.slope / eat * t for t in tissue]
        shift[M] = self.slope / eat * shift[B]
        if active is not None:
            before = self.active.value
            self.active.add(active)
            if before is not None:
                shift[M] += (1 - energy.COMPENSATED) / eat * (self.active.value - before) / 1000
        keep[M] += 1.0
        rows[M] = keep
        moved = {"diary": shift[B] + tissue[M] * x[M], "activity": tissue[K] * x[K], "trend": tissue[V] * x[V]}
        tissue[B] = 1.0
        rows[B] = tissue
        water = [0.0] * SIZE
        water[G] = n["stay"]
        for i, value in enumerate(z.values()):
            water[FIRST + i] = value
            moved[list(z)[i]] = value * x[FIRST + i]
        moved["water"] = (n["stay"] - 1) * x[G]
        self.signs = [*z.values(), extra]
        rows[G] = water
        # x' = F x + shift, P' = F P F' + Q, where F is the identity except for these rows.
        self.x = [dot(rows[i], x) + shift[i] if i in rows else v for i, v in enumerate(x)]
        p = [[*map(sum, zip(*([f * v for v in self.p[c]] for c, f in enumerate(rows[i]) if f), strict=True))]
             if i in rows else self.p[i] for i in range(SIZE)]  # fmt: skip
        turned = {i: [(c, f) for c, f in enumerate(r) if f] for i, r in rows.items()}
        self.p = []
        for old in p:
            new = list(old)
            for i, terms in turned.items():
                new[i] = sum(f * old[c] for c, f in terms)
            self.p.append(new)
        noise = (wobble / kcal) ** 2
        self.p[B][B] += noise + (0.0002 * self.reference) ** 2
        self.p[M][M] += n["drift"] ** 2
        self.p[V][V] += swing**2
        self.p[G][G] += (self.spread * n["water"] * self.reference) ** 2
        return turned, moved


def expected(state, day):
    h = [1.0, 0.0, 0.0, 1.0, 0.0, *week(day)] + [0.0] * len(DRIVERS)
    return dot(h, state.x), sum(a * dot(row, h) for a, row in zip(h, state.p, strict=True)), h


def run(daily, today, profile, *, noise=NOISE, keep=True, watch=None):
    """Go through the diary day by day. One step per day, with only what was known by then.

    `watch(state, step)` is called at the end of each day, before the next one is known.
    """
    first = min((d for d, row in daily.items() if "weight" in row), default=None)
    if first is None or first > today:
        return None, []
    state = Filter(profile(first), daily[first]["weight"], noise)
    steps = []
    for i in range((today - first).days + 1):
        day = first + DAY * i
        row = daily.get(day, {})
        step = {"day": day, "index": i, "updates": []}
        state.profile = profile(day)
        if "weight" in row:
            step["updates"].append(state.weigh(day, row["weight"]))
            state.body(state.x[B])
        if i % 7 == 0:
            step["updates"].append(state.anchor())
        step.update(x=state.x, tissue=state.x[B], water=state.x[G], maintenance=state.x[M], imbalance=state.x[V])
        step.update(sd=math.sqrt(state.p[B][B]), unsure=math.sqrt(state.p[M][M]), density=state.density)
        step.update(level=dot(expected(state, day)[2], state.x), spread=state.spread, basal=state.basal)
        if keep:
            step["p"] = state.p
        rhythm = dot(week(day), state.x[WEEK:FIRST])
        step.update(
            lasting=state.lasting, carried=state.recent.value or 0.0, prior=state.equations()[0] / noise["noted"]
        )
        step["transition"], step["moved"] = state.advance(row)
        state.learn(row)
        mean, variance, _ = expected(state, day + DAY)
        step["moved"]["rhythm"] = dot(week(day + DAY), state.x[WEEK:FIRST]) - rhythm
        step["next"] = mean
        step["error"] = math.sqrt(variance + (state.spread * noise["scale"] * state.reference) ** 2)
        step["signs"] = state.signs
        step["closed"] = bool(row.get("closed"))
        step["surprise"] = None
        if "weight" in row:
            _, error, s, _ = step["updates"][0]
            step["surprise"] = error / math.sqrt(s)
        if watch:
            watch(state, step)
        steps.append(step)
    return state, steps


def smooth(steps):
    """Bryson–Frazier: go back over the steps so each day also knows what came after it."""
    score = [0.0] * SIZE
    info = [[0.0] * SIZE for _ in range(SIZE)]
    result = []
    for i in range(len(steps) - 1, -1, -1):
        step = steps[i]
        if i < len(steps) - 1:
            # Back through the night: F' score and F' info F.
            score = back(step["transition"], score)
            half = [back(step["transition"], row) for row in info]
            info = [list(r) for r in zip(*(back(step["transition"], c) for c in zip(*half, strict=True)), strict=True)]
        x, p = step["x"], step["p"]
        out = {}
        for name, j in (("tissue", B), ("maintenance", M), ("water", G)):
            row = p[j]
            seen = [dot(row, line) for line in info]
            out[name] = (x[j] + dot(row, score), math.sqrt(max(1e-9, row[j] - dot(seen, row))))
        result.append(out)
        for h, error, s, gain in reversed(step["updates"]):
            # C = I - gain h', so C' v = v - h (gain . v)
            pull = dot(gain, score)
            score = [v - a * pull + a * error / s for v, a in zip(score, h, strict=True)]
            left = [dot(gain, column) for column in info]
            both = dot(left, gain)
            info = [
                [v - h[r] * left[c] - left[r] * h[c] + h[r] * h[c] * (both + 1 / s) for c, v in enumerate(line)]
                for r, line in enumerate(info)
            ]
    return result[::-1]


def back(transition, row):
    """F' row, for F the identity except in the transition's rows."""
    new = [0.0 if i in transition else v for i, v in enumerate(row)]
    for i, terms in transition.items():
        for c, f in terms:
            new[c] += f * row[i]
    return new


def outlook(state, days, *, noise=NOISE):
    """Where the weight goes: as lately (`mid`, `sd`), and at a constant intake (`per` Mcal over maintenance).

    A steady intake is a straight sum: eating the maintenance keeps today's weight, and `per` is what
    each extra Mcal a day has added by then, water first and then tissue, less what the body gives
    back by adapting and by weighing more. `kept` is what each Mcal a day that already reaches the
    tissue adds by then: the pace of now, kept up, only slows down with the weight.
    """
    kcal = state.density / 1000
    eat = 1 - energy.DIGESTION
    pull = state.slope / kcal  # what expenditure takes back a day of each kg gained
    level, v, p = state.x[B], state.x[V], state.p
    bb, bv, vv = p[B][B], p[B][V], p[V][V]
    mm, bm = p[M][M], p[B][M]
    fade = math.exp(-1 / noise["memory"])
    per, kept, sb, sm = 0.0, 0.0, bb, bm
    # Of each extra Mcal, the usual 45 % is carbs, against this person's usual day.
    usual = state.carbs.value or 0.45 * 1000 * state.x[M] / 4
    soak = 0.45 * 1000 / 4 / max(60.0, usual) * state.x[FIRST] / (1 - noise["stay"])
    lasting = state.lasting
    result = []
    for i in range(1, days + 1):
        level += v / kcal
        bb += 2 * bv / kcal + vv / kcal**2 + (noise["open"] / kcal) ** 2
        bv = fade * (bv + vv / kcal)
        vv = fade**2 * vv + noise["swing"] ** 2
        v *= fade
        adapted = energy.ADAPTATION * (1 - math.exp(-i / energy.ADAPTATION_DAYS))
        per += (eat - adapted - per * state.slope) / kcal
        kept += (1 - kept * state.slope) / kcal
        sb = sb * (1 - pull) ** 2 - 2 * (1 - pull) * sm * eat / kcal + mm * (eat / kcal) ** 2
        sb += (noise["closed"] / kcal) ** 2
        sm = sm * (1 - pull) - mm * eat / kcal
        mm += noise["drift"] ** 2
        wet = per + soak * (1 - noise["stay"] ** i)
        result.append(
            dict(mid=level + lasting, sd=math.sqrt(max(1e-9, bb)), per=wet, kept=kept, error=math.sqrt(max(1e-9, sb)))
        )
    return result
