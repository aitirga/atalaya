"""Invented people with a real physiology, for training and judging the weight models.

Each one is Hall's 2011 model of body weight (glycogen, extracellular fluid, fat and lean tissue,
adaptation) with a life on top: habits, weekends, diets that start and stop, training, parties,
a diary that forgets things, a watch that errs and a scale stepped on with or without shoes. The
model under test only sees what the diary would hold. `truth` keeps what really happened.

What is missing is not missing by chance: people write less on the day of the feast, stop for a whole
trip, forget to close a day that is all there or close one without its dinner, step on the scale less
when they have let go, mistype a weight, and leave the watch at home.

`shifted=True` is a world the training never sees, to check that nothing depends on the simulator:
other partition of tissue, heavier tails, a diary whose forgetting drifts and a watch that is worse.
"""

import math
import random
from datetime import date, timedelta

START = date(2025, 1, 6)
DAY = timedelta(days=1)
KJ = 4.184
TAGS = ("party", "feast", "drinks", "late", "other")


def mifflin(weight, height, age, male):
    return 9.99 * weight + 6.25 * height - 4.92 * age + (5 if male else -161)


def plan(rng, days):
    """Intended daily imbalance (kcal) of a life: stretches of diet, of holding and of letting go.

    From two weeks to most of a year each, because nobody knows how long a stranger's diet lasts.
    """
    stretch = lambda low, high: round(math.exp(rng.uniform(math.log(low), math.log(high))))  # noqa: E731
    out = []
    mood = rng.choice(["hold", "diet", "hold", "gain"])
    while len(out) < days:
        if mood == "hold":
            length, target = stretch(20, 300), rng.gauss(20, 90)
        elif mood == "diet":
            length, target = stretch(14, 330), -rng.uniform(150, 950)
        else:
            length, target = stretch(14, 200), rng.uniform(100, 500)
        # A diet is followed less and less.
        tired = rng.uniform(0.0, 0.5) if mood == "diet" else 0
        out += [(target * (1 - tired * i / length), mood) for i in range(length)]
        mood = rng.choice(
            {"hold": ["diet", "gain", "hold"], "diet": ["hold", "gain", "diet"], "gain": ["diet", "hold"]}[mood]
        )
    return out[:days]


def person(seed, days=240, *, energy=True, shifted=False):
    rng = random.Random(f"{seed}-{shifted}")
    male = rng.random() < 0.6
    age = rng.triangular(18, 75, 36)
    height = rng.gauss(177 if male else 164, 7)
    weight = min(38, max(19, rng.gauss(26, 3.6))) * (height / 100) ** 2
    bmi = weight / (height / 100) ** 2
    mean = 0.14 * age + (37.31 * math.log(bmi) - 103.94 if male else 39.96 * math.log(bmi) - 102.01)
    fat = weight * min(55, max(7, rng.gauss(mean, 4.5))) / 100
    glycogen, fluid = 0.5, 0.0
    lean = weight - fat - 0.5 * 3.7
    basal = mifflin(weight, height, age, male) * (1 + rng.gauss(0, 0.085))
    # Movement, and what the watch makes of it.
    trains = rng.random() < 0.75
    schedule = [rng.random() < rng.choice([0.15, 0.4, 0.65]) for _ in range(7)] if trains else [False] * 7
    everyday = basal * rng.triangular(0.12, 0.6, 0.25)
    compensated = min(0.6, max(-0.05, rng.gauss(0.28, 0.14)))
    watch = rng.random() < (0.9 if energy else 0)
    watch_bias = math.exp(rng.gauss(0, 0.35 if shifted else 0.25))
    rest_bias = 1 + rng.gauss(0, 0.07)
    burn = rng.uniform(5.5, 11) * weight / 75
    # Food, and what the diary makes of it.
    chaos = rng.uniform(0.06, 0.2)
    weekend = rng.uniform(0, 0.17)
    starch = rng.uniform(0.35, 0.55)
    low_carb = rng.random() < 0.3
    restless_water = math.exp(rng.gauss(-0.05, 0.3))  # some bodies hold steadier than others
    salt = rng.uniform(100, 700) * (1.7 if shifted else 1) * restless_water
    diary = rng.choice([0.0, 0.25, 0.6, 0.85, 0.95, 0.98]) if energy else 0
    forgets = min(0.5, max(-0.08, rng.gauss(0.14, 0.11)))
    forgets_more = rng.gauss(0, 0.0012) if shifted else 0
    # Nobody keeps the same diary, or moves the same, all year: both wander, and jump now and then.
    careless, restless = rng.choice([0, 0.001, 0.003, 0.005]), rng.choice([0, 0.004, 0.01])
    stir = 1.0
    # The scale.
    steady = rng.choice([0.35, 0.6, 0.8, 0.92, 0.98])
    clothes = rng.choice([0.05, 0.1, 0.15, 0.3])
    gut = rng.uniform(0.06, 0.36) * (1.3 if shifted else 1) * restless_water
    linger = rng.uniform(0.2, 0.75)
    # Hall wrote the water that follows the carbs for diets, not for one supper: the kidney follows
    # what is eaten over days, and most of a day's extra carbs is burnt, not stored.
    kidney, stores = rng.uniform(2, 9), rng.uniform(0.15, 0.6)
    evening = rng.choice([0, 0.01, 0.04])
    cycle = rng.uniform(0.2, 0.8) if not male and age < 50 and rng.random() < 0.7 else 0
    phase = rng.randrange(28)
    slim = rng.random() < 0.35  # has a scale that reads body fat
    slim_bias = rng.gauss(0, 3)
    tape = rng.random() < 0.3
    forbes = 10.4 * (math.exp(rng.gauss(0, 0.5)) if shifted else math.exp(rng.gauss(0, 0.15)))
    party_rate = rng.uniform(0.0, 0.12)
    tags_it = rng.random() < 0.6
    slept = rng.gauss(7.2, 0.6)
    # What goes missing, and when.
    candid = rng.uniform(0.1, 1)  # how likely a feast is written down, against any other day
    unclosed = rng.choice([0, 0.05, 0.2, 0.5])  # all written, never marked as complete
    slips = rng.choice([0, 0.02, 0.06])  # marked as complete without one of the meals
    leaves = rng.choice([0, 1 / 90, 1 / 45, 1 / 25])  # a trip or a bad week begins
    bare = rng.choice([0, 0.03, 0.12]) * (1.5 if shifted else 1)  # days without the watch, or half sent
    typos = 0.002 * (2 if shifted else 1)
    away, excess = 0, 0.0
    intended = plan(rng, days)
    adapt = 0.0
    seen_basal = basal
    moving = everyday + sum(schedule) / 7 * 45 * burn
    baseline = (basal + (1 - compensated) * moving) / 0.9
    start_carbs = lately = baseline * starch
    slack = 0.0
    writing, weighing = diary > 0.5, True
    daily, truth = {}, []
    start = START + DAY * rng.randrange(7)
    f0, l0 = fat, lean
    # Polidori 2016: hunger grows with the weight lost. How much differs, and some hold it off.
    appetite = rng.choice([0, 1]) * rng.uniform(0, 60)
    for i in range(days):
        day = start + DAY * i
        weekday = day.weekday()
        row = {}
        if away:
            away -= 1
        elif i > 5 and rng.random() < leaves:
            away = round(math.exp(rng.uniform(math.log(2), math.log(15))))
            excess = rng.gauss(350, 350)
        # Morning: the scale.
        body = fat + lean + glycogen * 3.7 + fluid
        moon = cycle * max(0, math.sin((i + phase) * math.tau / 28)) if cycle else 0
        shown = body + slack + moon + rng.gauss(0, clothes)
        if rng.random() < evening:
            shown += rng.uniform(0.3, 1.6)
        if shifted and rng.random() < 0.02:
            shown += rng.choice([-1, 1]) * rng.uniform(1, 3)
        weighing = rng.random() < (steady if weighing else 0.5 * steady + 0.1) * (0.15 if away else 1)
        odd = rng.random() < typos
        if odd:
            shown += rng.choice([-10, 10, -3, 3])
        if weighing or not i:
            row["weight"] = round(shown, 1 if rng.random() < 0.7 else 2)
        if slim and "weight" in row and energy:
            row["fat"] = round(100 * fat / body + slim_bias + rng.gauss(0, 0.8), 1)
        if tape and i % 14 == 3:
            share = 100 * fat / body
            row["waist"] = round(20 * height / (64 + (0 if male else 12) - share - rng.gauss(0, 3.5)), 1)
        # The day: movement.
        habit, mood = intended[i]
        works = schedule[weekday] if rng.random() < 0.85 else not schedule[weekday] and trains
        minutes = max(10, rng.gauss(48, 18)) if works and rng.random() < 0.9 else 0
        forgets = min(0.55, max(-0.1, forgets + rng.gauss(0, careless) + (rng.random() < 0.004) * rng.gauss(0, 0.07)))
        stir = min(2.0, max(0.5, stir * math.exp(rng.gauss(0, restless) + (rng.random() < 0.003) * rng.gauss(0, 0.2))))
        move = everyday * stir * math.exp(rng.gauss(0, 0.22)) + minutes * burn
        resting = basal + (13 * (fat - f0) + 92 * (lean - l0)) / KJ
        # Food.
        party = rng.random() < party_rate * (2.2 if weekday >= 4 or away else 0.5)
        want = baseline + habit - appetite * (fat + lean - f0 - l0)
        want += (13 * (fat - f0) + 92 * (lean - l0)) / KJ
        want *= (1 + weekend * (1 if weekday >= 5 else -0.4)) * math.exp(rng.gauss(0, chaos))
        tags = []
        if away:
            want += excess
        if party:
            tags = [t for t in TAGS if rng.random() < 0.45] or ["feast"]
            want += rng.uniform(200, 1300) * (("feast" in tags) + 0.5)
        eaten = min(7500, max(500, want))
        share = starch * (0.45 if low_carb and mood == "diet" else 1) * math.exp(rng.gauss(0, 0.13))
        carbs = eaten * min(0.75, share)
        sodium = rng.gauss(0, salt) + 700 * party + 0.3 * (eaten - baseline)
        # Hall 2011, equations 1, 2, 5, 7 and 9.
        lately += (carbs - lately) / kidney
        steady_carbs = lately + stores * (carbs - lately)
        filling = (steady_carbs - start_carbs * (glycogen / 0.5) ** 2) / (17600 / KJ)
        filling = max(-0.35, min(0.3, filling))
        fluid += (sodium - 3000 * fluid - 4000 * (1 - lately / start_carbs)) / 3220
        adapt += (0.14 * (eaten - baseline) - adapt) / 14
        p = forbes * 7.6 / 39.5
        p = p / (p + fat)
        spent = resting + (1 - compensated) * move + 0.1 * eaten + adapt
        waste = p * 960 / 7600 + (1 - p) * 750 / 39500
        spent = (spent + (eaten - 17600 / KJ * filling) * waste) / (1 + waste)
        stored = eaten - spent - 17600 / KJ * filling
        fat = max(2.0, fat + (1 - p) * stored / (39500 / KJ))
        lean += p * stored / (7600 / KJ)
        glycogen = min(1.1, max(0.08, glycogen + filling))
        late = "late" in tags or rng.random() < 0.05
        slack = linger * slack + rng.gauss(0, gut) * (1 - linger**2) ** 0.5
        slack += 0.25 * late + 0.00012 * (eaten - baseline) - (0.3 if "drinks" in tags else 0) * rng.random()
        hours = max(3.5, rng.gauss(slept - (1.3 if party else 0), 0.8))
        # What the diary holds of it.
        if minutes:
            row["minutes"] = round(minutes)
        if watch and rng.random() < 0.96:
            row["active"] = round(move * watch_bias * math.exp(rng.gauss(0, 0.1)))
            if rng.random() < bare:
                row["active"] = round(row["active"] * rng.uniform(0.1, 0.5))
            row["resting"] = round((seen_basal + 10 * (fat + lean - f0 - l0)) * rest_bias)
            row["sleep"] = round(hours + rng.gauss(0, 0.3), 2)
        if tags and tags_it and rng.random() < 0.8:
            row["events"] = tags
        writes = (diary**0.5 if writing else 1 - (1 - diary) ** 0.5) * (0.1 if away else candid if party else 1)
        writing = rng.random() < writes
        supper = min(0.8, max(0.05, rng.gauss(0.33 + 0.2 * late, 0.07)))
        meals = [0.26 * (1 - supper), 0.6 * (1 - supper), 0.14 * (1 - supper), supper]
        if writing and diary:
            kept = [True] * 4
            if rng.random() < slips:
                kept[rng.choice([0, 1, 3])] = False
            else:
                row["closed"] = rng.random() >= unclosed
        elif energy and diary and rng.random() < (0.15 if away else 0.35):
            # Begun and left: mostly before dinner.
            last = rng.randrange(1, 4)
            kept = [k < last for k in range(4)] if rng.random() < 0.75 else [k != last for k in range(4)]
        else:
            kept = None
        if kept:
            if kept != [True] * 4 and writing:
                row["closed"] = True
            share = sum(m for m, k in zip(meals, kept, strict=True) if k)
            missing = min(0.6, forgets + forgets_more * i)
            noted = eaten * (1 - missing) * math.exp(rng.gauss(0, 0.09)) - (150 * rng.random() if party else 0)
            row["intake"] = round(max(250, noted) * share)
            if rng.random() < 0.9:
                row["carbs"] = round(carbs / 4 * row["intake"] / eaten * math.exp(rng.gauss(0, 0.08)))
            row["supper"] = round(row["intake"] * supper / share) if kept[3] else 0
        if not row.get("closed"):
            row.pop("closed", None)
        daily[day] = row
        typical = resting + (1 - compensated) * (moving + everyday * (stir - 1)) + adapt
        truth.append(
            dict(
                day=day,
                dry=fat + lean,
                wet=glycogen * 3.7 + fluid + slack,
                fat=fat,
                basal=resting,
                spent=spent,
                maintenance=typical / 0.9,
                noted=typical / 0.9 * (1 - min(0.6, forgets + forgets_more * i)),
                eaten=eaten,
                noted_eaten=eaten * (1 - min(0.6, forgets + forgets_more * i)),
                away=bool(away),
                odd=odd,
            )
        )
    # The weight without the passing water: what a perfect scale would average over three weeks.
    for i, fact in enumerate(truth):
        near = truth[max(0, i - 10) : i + 11]
        fact["level"] = fact["dry"] + sum(t["wet"] for t in near) / len(near)
    profile = dict(height=round(height), age=int(age), male=male)
    if rng.random() < 0.3:
        # Has not told the app their sex or their age.
        profile = {"height": profile["height"]}
    if rng.random() < 0.3:
        profile["basal"] = round(basal * (1 + rng.gauss(0, 0.09)))
    return profile, daily, truth
