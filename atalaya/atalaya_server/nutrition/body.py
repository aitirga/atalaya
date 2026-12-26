"""What the scale, the diary and the watch say together about one body.

A Kalman filter over an energy-balance model (energy.py). Each morning the weight is tissue, plus
water and gut contents that come and go within days, plus the weekly rhythm, plus the scale's
noise. Tissue follows the energy balance: a closed diary day moves it by what was eaten minus the
maintenance, which is learned in the diary's own kcal, so a diary that always forgets the oil
still gives the right target.

Nobody writes everything down. A day without a closed diary counts for as much as its log looks
whole (`whole`): all of it, or just the least that was eaten, or nothing, and then it follows the
recent imbalance plus what this person's unwritten days tend to hold, which the later weigh-ins teach.

The filter only looks back: `run` gives for each day what was known then. `smooth` goes over it
backwards to explain the past, the meals nobody wrote included. Plain Python, 18 numbers of state,
a year in well under a second.
"""

import math
from datetime import timedelta

from . import energy
from .records import EVENTS

DAY = timedelta(days=1)
# What an unwritten day tends to hold, over what this person usually writes, by tools/nutrition_lab/habits.py.
# Only for starting: the trained file (net.py) brings the latest.
# fmt: off
GUESS = {
    "mean": [
        0.108, 0.158, 0.041, 0.295, -0.185, -0.144, 0.088, -0.042,
        0.03, -0.005, -0.106, 0.031, 0.384, 0.029, 0.067, 0.036,
    ],
    "spread": [
        -1.381, 0.151, 0.052, 0.093, -0.145, 0.257, -0.267, -0.035,
        0.055, -0.011, -0.038, -0.04, 0.402, -0.043, -0.124, -0.009,
    ],
    "maintenance": 0.433, "course": 0.555,
}
# fmt: on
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
# Last, what this person's unwritten days hold over what the habits say (Mcal/day).
U = FIRST + len(DRIVERS)
SIZE = U + 1
FEAST = {"feast": 0.7}  # Mcal: what a marked excess adds to a day nobody wrote down
TREAT = 0.3  # the same, for the other marks
ODD = 6.0  # standard deviations: a slip of the finger, unless the next weigh-in says the same
# The weekly rhythm of 1,421 people with a connected scale, in parts of the weight: highest on
# Monday, lowest on Friday (Turicchi et al., PLoS ONE 2020;15:e0232152, table 2).
RHYTHM = (0.00167, 0.00013, 0.00053, -0.00021)
# Where tools/nutrition_lab/tune.py starts: what it found last. The trained file (net.py) brings the latest ones.
NOISE = dict(
    scale=0.00267,  # of the weight: the scale, the clothes, the moment
    water=0.00377,  # of the weight: a day's change in water nobody recorded
    stay=0.408,  # share of the water left the next day
    closed=0.575,  # Mcal: a closed day still has guesses in it
    open=0.559,  # Mcal: a day without a diary, for who does not keep one
    doubt=1.0,  # how far to trust what the habits say of an unwritten day, against their own margin
    drift=0.0158,  # Mcal: how much the maintenance wanders in a day
    swing=0.0854,  # Mcal: how much the imbalance changes in a day without a diary
    memory=25.1,  # days: an imbalance does not last for ever
    follow=0.174,  # how fast the recent imbalance follows the diary
    noted=0.787,  # share of the food that a diary usually holds
    unseen=0.15,  # Mcal: how far one person's unwritten days stray from what the habits say
    stray=0.03,  # Mcal: how far one stretch without a diary strays from the others, more each day
    whole=0.4,  # how often a day left open has everything written
    moves=0.769,  # how much carbs, dinners and parties move the water, against DRIVERS
    guess=GUESS,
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
        self.eaten, self.dines, self.missed = Usual(28), Usual(28), Usual(45)
        self.spread, self.seen, self.odd = 1.0, 0, None
        self.closed, self.idle, self.weekday = 0, None, 0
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
        self.x += [0.0]
        spread = [1.2, sd / 1000, 0.35, weight * 0.005, 0.22]
        spread += [weight * 0.0013] * 4 + [moves * sd for _, _, sd in DRIVERS.values()] + [noise["unseen"]]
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
        """Take in a weigh-in. The odd one (clothes on, after dinner) counts less, a typing slip almost nothing."""
        h = scale(day)
        variance = (self.spread * self.noise["scale"] * self.reference) ** 2
        error = weight - dot(h, self.x)
        s = sum(a * dot(row, h) for a, row in zip(h, self.p, strict=True)) + variance
        z = abs(error) / math.sqrt(s)
        before, self.odd = self.odd, None
        if z > ODD and before is not None and abs(weight - before) < abs(error) / 4:
            # Twice the same: the body did change while nobody looked.
            self.p[B] = list(self.p[B])
            self.p[B][B] += error**2
            s += error**2
            z = abs(error) / math.sqrt(s)
        if z > ODD:
            self.odd = weight
            error, s, gain = self.observe(h, weight, variance + s * z**2)
            return h, error, s, gain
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

    @property
    def fresh(self):
        """The watch has its first week, and nobody has asked it yet."""
        return self.active.count >= 7 and not self.watched

    def anchor(self):
        """Once a week they count as evidence: in full as soon as the watch has a week, then lightly."""
        total, sd = self.equations()
        fresh = self.fresh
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
        if self.known > 0.5:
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

    def whole(self, row):
        """How likely the day's log is to hold everything that was eaten: 0 without one."""
        intake = row.get("intake")
        if not intake:
            return 0.0
        said = 0.985 if row.get("closed") else self.noise["whole"]
        # A whole day falls near the usual one. What was begun and left, anywhere below it.
        short = min(0.0, intake / max(600.0, self.eaten.value or 1000 * self.x[M]) - 1) / 0.25
        odds = said / (1 - said) * 1.6 * math.exp(-(short**2) / 2)
        if row.get("supper") is not None:
            # And it has a dinner, if this person dines. Most logs are left before it.
            dines = min(0.95, max(0.1, 0.9 if self.dines.value is None else self.dines.value))
            odds *= dines / 0.25 if row["supper"] else (1 - dines) / 0.75
        return odds / (1 + odds)

    def habits(self, row, extra):
        """What is known of a day nobody wrote down without asking the scale, as `guess` reads it."""
        usual = self.usual
        minutes = min(3.0, row.get("minutes", 0) / 60) - min(3.0, (self.minutes.value or 0) / 60)
        day = self.weekday
        return [
            1.0,
            float(day >= 5),
            float(day == 4),
            min(1.5, (row.get("intake") or 0) / 1000 / usual),
            float(bool(row.get("intake"))),
            float(bool(row.get("supper"))),
            min(0.5, self.known),
            math.exp(-(self.idle or 0) / 3),
            extra / usual,
            minutes,
            self.missed.value or 0.0,
            *(float(tag in row.get("events", ())) for tag in EVENTS),
        ]

    @property
    def usual(self):
        """What this person writes on a whole day (Mcal), leaning on the maintenance while there are few."""
        n = min(28, self.eaten.count)
        return max(0.6, (n * (self.eaten.value or 0) / 1000 + 3 * self.x[M]) / (n + 3))

    def balance(self, row, extra):
        """The day's intake less its expenditure (Mcal): the terms on the state, the rest, and its variance.

        A day without a log holds what this person's habits say (`guess`, learned without the scale, so
        the weigh-ins that follow are fresh evidence) and what theirs have been teaching (U). Where there
        is no diary to miss, or not for weeks, it goes on as lately.
        """
        n, x, eat = self.noise, self.x, 1 - energy.DIGESTION
        blind = 0.0 if self.idle is None else math.exp(-self.idle / 21)
        excess = sum(FEAST.get(tag, TREAT) for tag in row.get("events", ()))
        terms = [0.0] * SIZE
        terms[V] = 1.0 - blind
        rest = (1 - blind) * excess
        variance = (1 - blind) * (n["open"] ** 2 + (0.5 * excess) ** 2)
        log = [0.0] * SIZE
        log[M], log[K] = -eat, -extra
        eaten = eat * (row.get("intake") or 0) / 1000
        if blind:
            guess, seen, usual = n["guess"], self.habits(row, extra), self.usual
            terms[U] = blind
            terms[M] = blind * eat * (guess["maintenance"] - 1)
            terms[V] += blind * eat * guess["course"]
            terms[K] = -blind * extra
            rest += blind * eat * usual * (1 - guess["maintenance"] + dot(guess["mean"], seen))
            sd = usual * math.exp(max(-3.0, min(0.0, dot(guess["spread"], seen))))
            variance += blind * (n["doubt"] * eat * sd) ** 2
        if eaten:
            # What is written was eaten: that is the least.
            rest += max(0.0, dot(log, x) + eaten - dot(terms, x) - rest)
        p = self.known if self.known > 0.5 else 0.0
        apart = dot(log, x) + eaten - dot(terms, x) - rest
        terms = [p * a + (1 - p) * b for a, b in zip(log, terms, strict=True)]
        rest = p * eaten + (1 - p) * rest
        variance = p * n["closed"] ** 2 + (1 - p) * variance + p * (1 - p) * apart**2
        return terms, rest, variance, blind

    def advance(self, row):
        """From this morning to the next one. Returns the transition and each term's share in kg."""
        n, x = self.noise, self.x
        kcal = self.density / 1000  # Mcal per kg
        p = self.known = self.whole(row)
        z = self.drivers(row)
        active = row.get("active")
        extra = 0.0 if active is None or self.active.value is None else (active - self.active.value) / 1000
        extra = max(-1.5, min(2.5, extra))
        shift, rows = [0.0] * SIZE, {}
        eat = 1 - energy.DIGESTION
        usual, habits = self.usual, self.habits(row, extra)
        terms, rest, variance, blind = self.balance(row, extra)
        self.gap = dict(terms=terms, rest=rest, extra=extra, kcal=kcal, known=p, blind=blind)
        self.gap.update(usual=usual, habits=habits)
        tissue = [t / kcal for t in terms]
        shift[B] = rest / kcal
        # The recent imbalance follows what is written and slowly fades without it.
        fade = math.exp(-1 / n["memory"])
        follow = [0.0] * SIZE
        follow[V] = p * (1 - n["follow"]) + (1 - p) * fade
        if p:
            follow[M], follow[K] = -p * n["follow"] * eat, -p * n["follow"] * extra
            shift[V] = p * n["follow"] * eat * row["intake"] / 1000
        rows[V] = follow
        # The days of one trip are alike, so they stray together. Back at the diary, what is usual returns.
        if p > 0.5:
            rows[U] = [0.0] * SIZE
            rows[U][U] = 0.95
        stray = 0.08 if p > 0.5 else blind * n["stray"]
        swing = (1 - p) * n["swing"]
        if p > 0.5:
            self.closed += 1
            self.idle = 0
            self.eaten.add(row["intake"])
            if row.get("supper") is not None:
                self.dines.add(float(row["supper"] > 0))
        elif self.idle is not None:
            self.idle += 1
        if self.idle is not None:
            self.missed.add((1 - p) * blind)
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
        written = p * eat * ((row.get("intake") or 0) / 1000 - x[M]) / kcal
        moved = {"diary": written, "activity": -p * extra * x[K] / kcal}
        moved["trend"] = dot(tissue, x) + shift[B] - sum(moved.values())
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
        old_p = [[*map(sum, zip(*([f * v for v in self.p[c]] for c, f in enumerate(rows[i]) if f), strict=True))]
             if i in rows else self.p[i] for i in range(SIZE)]  # fmt: skip
        turned = {i: [(c, f) for c, f in enumerate(r) if f] for i, r in rows.items()}
        self.p = []
        for old in old_p:
            new = list(old)
            for i, terms in turned.items():
                new[i] = sum(f * old[c] for c, f in terms)
            self.p.append(new)
        self.gap["noise"] = variance / kcal**2 + (0.0002 * self.reference) ** 2
        self.p[B][B] += self.gap["noise"]
        self.p[M][M] += n["drift"] ** 2
        self.p[V][V] += swing**2
        self.p[U][U] += stray**2
        self.p[G][G] += (self.spread * n["water"] * self.reference) ** 2
        return turned, moved


def scale(day):
    """What the scale adds up that morning: tissue, water and the weekly rhythm."""
    return [1.0, 0.0, 0.0, 1.0, 0.0, *week(day)] + [0.0] * (SIZE - FIRST)


def expected(state, day):
    h = scale(day)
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
        state.profile, state.weekday = profile(day), day.weekday()
        if "weight" in row:
            step["updates"].append(state.weigh(day, row["weight"]))
            step["odd"] = state.odd is not None
            state.body(state.x[B])
        if i % 7 == 0 or state.fresh:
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
        step["gap"] = state.gap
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
        later, held = score[B], [row[B] for row in info]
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
        if i < len(steps) - 1:
            out["intake"] = eaten(step, score, info, later, held)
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


def eaten(step, score, info, later, held):
    """What was eaten that day, in Mcal of the diary, seen from the end: the log, and what the weight did after.

    `later` and `held` are the score and the information of the next morning about the tissue: how far
    the day strayed from what was expected of it.
    """
    gap, x, p = step["gap"], step["x"], step["p"]
    eat, kcal, noise = 1 - energy.DIGESTION, gap["kcal"], gap["noise"]
    terms = list(gap["terms"])
    terms[M] += eat
    terms[K] += gap["extra"]
    spread = [dot(row, terms) for row in p]
    value = dot(terms, x) + dot(spread, score) + gap["rest"] + kcal * noise * later
    variance = dot(spread, terms) - dot([dot(row, spread) for row in info], spread)
    variance += kcal**2 * noise * (1 - noise * held[B])
    variance -= 2 * kcal * noise * dot(spread, back(step["transition"], held))
    return value / eat, math.sqrt(max(1e-6, variance)) / eat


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
    # The weeks ahead will have their unwritten days too, as many as lately.
    miss = state.missed.value or 0.0
    v += miss * state.x[U]
    bb, bv, vv = p[B][B], p[B][V] + miss * p[B][U], p[V][V] + 2 * miss * p[V][U] + miss**2 * p[U][U]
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
