"""The person's weight, told: what it did, what it runs on and where it is heading.

Takes the filter's days (body.py) with the network's corrections (net.py) and keeps the few
numbers the page draws. Everything about energy stays out for a person without calories.
"""

import math
from datetime import timedelta

from . import body, course, energy

DAY = timedelta(days=1)
WEEKS = 52
YEAR = 366
INSIDE = course.INSIDE
WINDOWS = (7, 30, 90)


def corrected(value, sd, answer):
    shift, widen = answer or (0.0, 1.0)
    return value + shift * sd, sd * widen


def upkeep(steps, answers):
    """Every day's maintenance in the diary's kcal, its margin, the resting energy and the equations' guess.

    With what was known that morning: the weigh-in counts, the day's meals do not, so that the
    goal stays put while the day is being eaten.
    """
    result = {}
    for i, step in enumerate(steps):
        answer = answers[i - 1].get("maintenance") if i else None
        value, sd = corrected(step["maintenance"], step["unsure"], answer)
        result[step["day"].isoformat()] = [
            round(100 * value) * 10,
            round(1000 * INSIDE * sd),
            round(step["basal"]),
            round(step["prior"]),
        ]
    return result


def ahead(state, steps, answers, level, pace):
    """Every week for a year: what is likely, the same pace kept up, and what each extra Mcal a day would change."""
    record = course.Course(state, steps, answers)
    result = []
    for days in range(7, 7 * WEEKS + 1, 7):
        point = record.path[days - 1]
        mid, margin = record.at(days)
        result.append(
            dict(
                days=days,
                mid=round(mid, 2),
                margin=round(margin, 2),
                steady=round(level + point["kept"] * pace, 2),
                per=round(point["per"], 2),
                error=round(INSIDE * point["error"], 2),
            )
        )
    return result


def describe(daily, state, steps, answers, *, kcal):
    """None until there is a weight to talk about."""
    if not steps:
        return None
    past = body.smooth(steps)
    today = steps[-1]["day"]
    water = [state.x[body.FIRST] / (1 - state.noise["stay"]) * s["carried"] for s in steps]
    days = {}
    for step, seen, lasting in zip(steps, past, water, strict=True):
        level, sd = seen["tissue"]
        days[step["day"].isoformat()] = [round(level + lasting, 2), round(INSIDE * sd, 2)]
    share, spread = state.fat
    level = past[-1]["tissue"][0]
    changes = []
    for window in WINDOWS:
        if len(steps) <= window:
            continue
        i = len(steps) - 1 - window
        tissue = level - past[i]["tissue"][0]
        fat_part = energy.tissue(share * (level - tissue / 2))[1]
        closed = [daily[s["day"]]["intake"] for s in steps[i:-1] if s["closed"]]
        row = dict(
            days=window,
            tissue=round(tissue, 2),
            water=round(past[-1]["water"][0] + water[-1] - past[i]["water"][0] - water[i], 2),
            fat=round(tissue * fat_part, 2),
            margin=round(INSIDE * math.hypot(past[-1]["tissue"][1], past[i]["tissue"][1]), 2),
        )
        if kcal and len(closed) >= 0.5 * window:
            row["intake"] = round(sum(closed) / len(closed))
        if kcal:
            row["upkeep"] = round(1000 * sum(p["maintenance"][0] for p in past[i:]) / (window + 1))
        changes.append(row)
    # The pace kept in the last four weeks, as Mcal a day over or under the maintenance.
    since = min(28, len(steps) - 1)
    pace = (level - past[-1 - since]["tissue"][0]) * state.density / 1000 / since if since >= 14 else 0.0
    result = dict(
        days=dict(list(days.items())[-YEAR:]),
        now=dict(
            level=days[today.isoformat()][0],
            margin=days[today.isoformat()][1],
            fat=round(100 * share, 1),
            fatMargin=round(100 * INSIDE * spread, 1),
        ),
        changes=changes,
        ahead=ahead(state, steps, answers, days[today.isoformat()][0], pace),
    )
    if not kcal:
        return result
    daily_upkeep = upkeep(steps, answers)
    total, margin, basal, prior = daily_upkeep[today.isoformat()]
    active = state.active.value
    result["energy"] = dict(
        basal=basal,
        basalMargin=round(INSIDE * state.basal_sd),
        sources=state.sources,
        # Moving more takes a little from the rest (Careau 2021), so not every active kcal adds up.
        active=None if active is None else round((1 - energy.COMPENSATED) * active),
        total=total,
        margin=margin,
        equations=prior,
        closed=state.closed,
    )
    result["upkeep"] = dict(list(daily_upkeep.items())[-YEAR:])
    return result
