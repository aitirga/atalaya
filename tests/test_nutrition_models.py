"""The weight models: the equations, the filter, its trained correction and what the page gets."""

import math
import random
import statistics
from datetime import date, timedelta
from pathlib import Path

import pytest
from atalaya_server.nutrition import body, course, energy, evolution, forecast, net

START = date(2026, 1, 5)
MAN = {"height": 178, "age": 38, "male": True}


def life(days, *, maintenance=2500, intake=2500, weight=80.0, noise=0.35, seed=1, closed=True, active=450):
    """Somebody simple: what they eat over their maintenance becomes tissue, and the scale is noisy."""
    rng = random.Random(seed)
    rows, level = {}, weight
    for i in range(days):
        day = START + timedelta(days=i)
        eaten = intake(i) if callable(intake) else intake
        rows[day] = dict(
            weight=level + rng.gauss(0, noise), intake=eaten, carbs=eaten * 0.45 / 4, supper=eaten * 0.3, active=active
        )
        if closed:
            rows[day]["closed"] = True
        level += (eaten - maintenance) / 7700
    return rows


def studied(rows, profile=MAN, kcal=True):
    today = max(rows)
    _, state, steps, answers = forecast.replay(rows, today, lambda _: profile)
    return evolution.describe(rows, state, steps, answers, kcal=kcal)


def test_published_equations():
    # Mifflin–St Jeor 1990 for a man and a woman, by hand.
    man, _, sources = energy.resting(MAN, 80, (0.2, 0.05), {})
    assert sources[0]["value"] == round(9.99 * 80 + 6.25 * 178 - 4.92 * 38 + 5)
    woman, _, sources = energy.resting(MAN | {"male": False}, 80, (0.3, 0.05), {})
    assert sources[0]["value"] == round(9.99 * 80 + 6.25 * 178 - 4.92 * 38 - 161)
    assert woman < man
    # Forbes: a leaner body loses more lean tissue, so a kilo of it is worth less energy.
    lean, fat = energy.tissue(8), energy.tissue(35)
    assert lean[1] < fat[1] and lean[0] < fat[0] < energy.FAT


def test_resting_moves_smoothly_between_equations_and_uses_every_reading():
    values = [energy.resting(MAN, 80, (0.18, 0.04), {"minutes": m})[0] for m in range(0, 400, 10)]
    assert max(abs(a - b) for a, b in zip(values, values[1:], strict=False)) < 20
    plain = energy.resting(MAN, 80, (0.18, 0.04), {})
    watched = energy.resting(MAN | {"basal": 1900}, 80, (0.18, 0.04), {"resting": 1900})
    assert plain[0] < watched[0] < 1900 and watched[1] < plain[1]
    assert sum(s["share"] for s in watched[2]) == pytest.approx(1, abs=0.01)


def test_unknown_sex_and_age_only_widen_the_margin():
    known = energy.fat_share(MAN, 80, {})
    unknown = energy.fat_share({"height": 178}, 80, {})
    assert unknown[1] > known[1]
    assert energy.fat_share({}, 80, {})[0] == pytest.approx(0.25)
    assert energy.labelled_water({"height": 178}, 80) is None


@pytest.mark.parametrize("truth", [2000, 2500, 3100])
def test_maintenance_is_found_from_meals_and_weight(truth):
    told = studied(life(150, maintenance=truth, intake=lambda i: truth + 350 * math.sin(i / 9)))
    assert told["energy"]["total"] == pytest.approx(truth, abs=130)
    assert abs(told["energy"]["total"] - truth) <= 2 * told["energy"]["margin"]


def test_the_past_tells_tissue_from_water():
    rows = life(120, intake=lambda i: 2500 if i < 90 else 2500 - 770)
    month = lambda: next(c for c in studied(rows)["changes"] if c["days"] == 30)  # noqa: E731
    before = month()
    # The scale jumps on the last morning: most of it is not body, and the page says so.
    rows[max(rows)]["weight"] += 1.3
    change = month()
    assert before["tissue"] == pytest.approx(-3, abs=0.6)
    assert change["tissue"] - before["tissue"] < 0.35 and change["water"] > before["water"] + 0.1
    assert abs(change["fat"]) < abs(change["tissue"])


def test_the_future_answers_to_the_plate():
    told = studied(life(120))
    now, weeks = told["now"], {p["days"]: p for p in told["ahead"]}
    assert len(told["ahead"]) == 52 and weeks[28]["mid"] == pytest.approx(80, abs=1)
    # 500 kcal a day less for four weeks is about 1.8 kg of tissue and some water.
    assert 1.6 < 0.5 * weeks[28]["per"] < 2.6
    # The body adapts: a year is far from thirteen times a month.
    assert weeks[364]["per"] < 9 * weeks[28]["per"]
    margins = [p["margin"] for p in told["ahead"]]
    assert margins == sorted(margins) and now["margin"] < margins[0]


def test_a_steady_pace_is_kept_up():
    told = studied(life(120, intake=2500 - 550))
    quarter = next(p for p in told["ahead"] if p["days"] == 91)
    assert quarter["steady"] - told["now"]["level"] == pytest.approx(-6, abs=1.3)


def test_a_long_diet_that_holds_is_not_forecast_to_rebound():
    """The network only knows invented diets. This person's own record goes first."""
    rows = life(190, intake=2500 - 300, noise=0.25)
    today = max(rows)
    _, state, steps, answers = forecast.replay(rows, today, lambda _: MAN)
    record = course.Course(state, steps, answers)
    now = course.level(steps[-1])
    assert record.weights(30)["pace"] > 0.8 and record.at(60)[0] < now - 1.2
    # Somebody who has held the same weight all along is expected to go on.
    held = {d: {"weight": 80 + 0.3 * math.sin(3 * i), "active": 450} for i, d in enumerate(rows)}
    _, state, steps, answers = forecast.replay(held, today, lambda _: MAN)
    assert course.Course(state, steps, answers).at(60)[0] == pytest.approx(80, abs=0.8)


def test_no_meal_of_the_day_moves_its_goal():
    rows = life(60)
    today = max(rows)
    morning = {**rows, today: {"weight": rows[today]["weight"], "active": 450}}
    key = today.isoformat()
    assert studied(rows)["upkeep"][key] == studied(morning)["upkeep"][key]
    # And past days keep what was known by then.
    earlier = {d: r for d, r in rows.items() if d <= today - timedelta(days=9)}
    then = max(earlier).isoformat()
    assert studied(earlier)["upkeep"][then] == studied(rows)["upkeep"][then]


def test_without_calories_nothing_about_energy_leaves():
    rows = {d: {"weight": r["weight"]} for d, r in life(90).items()}
    told = studied(rows, {"height": 170}, kcal=False)
    assert "energy" not in told and "upkeep" not in told
    assert not any("intake" in c or "upkeep" in c for c in told["changes"])


@pytest.mark.parametrize(
    "rows",
    [
        {START: {"weight": 80}},
        {START: {"weight": 80}, START + timedelta(days=500): {"weight": 95}},
        {START: {"weight": 80}, START + timedelta(days=1): {"weight": 180}, START + timedelta(days=2): {"weight": 80}},
        {START + timedelta(days=i): {"weight": 80, "intake": 60, "closed": True} for i in range(40)},
        {START + timedelta(days=i): {"weight": 45, "intake": 9000, "closed": True, "active": 0} for i in range(40)},
        {START: {"weight": 80}, **{START + timedelta(days=i): {"active": 500, "fat": 3} for i in range(1, 30)}},
    ],
)
def test_odd_diaries_never_break_it(rows):
    told = studied(rows, {})
    numbers = [v for p in told["ahead"] for v in p.values()] + [v for d in told["days"].values() for v in d]
    assert all(math.isfinite(v) for v in numbers)
    assert forecast.replay({}, START)[1:3] == (None, [])


def test_the_margin_learns_its_misses():
    judge = forecast.Judge()
    rng = random.Random(4)
    hits = []
    for _ in range(600):
        actual = rng.gauss(0, 2.0)  # twice as wide as announced
        hits.append(abs(actual) <= judge.radius)
        judge.learn(actual, dict.fromkeys(forecast.EXPERTS, 0.0), 0.0, 1.0)
    assert sum(hits[200:]) / 400 == pytest.approx(0.8, abs=0.05)
    for _ in range(60):
        judge.learn(0.0, {"last": 0.0, "filter": 2.0, "net": 2.0}, 2.0, 1.0)
    assert judge.weights["last"] > 0.9


def test_the_shipped_network_is_complete_and_modest():
    data = forecast.LEARNED
    assert data["people"] >= 10_000 and set(body.NOISE) == set(data["filter"])
    rows = life(80)
    _, _, steps, answers = forecast.replay(rows, max(rows), lambda _: MAN)
    assert set(answers[-1]) == set(net.TARGETS)
    for answer in answers:
        assert all(abs(shift) <= 2 and 0.2 < widen < 5 for shift, widen in answer.values())
    # Without the file, the filter stands alone.
    assert net.read(steps, None) == [{}] * len(steps) and net.load(net.FILE.with_name("missing.gz")) == {}


def test_at_first_no_forecast_is_trusted_more_than_another():
    # Invented people made the network look better than it is with real ones.
    assert len(set(forecast.Judge().weights.values())) == 1
    assert course.PRIOR["stay"] >= course.PRIOR["model"]


def test_invented_people_are_as_noisy_as_real_ones(monkeypatch):
    # NoHoW's smart scales: 0.62-0.64 % of the weight (Turicchi 2020). It was 1.4 % until December 2026.
    monkeypatch.syspath_prepend(str(Path(__file__).parents[1] / "tools" / "nutrition_lab"))
    import real

    crowd = [n for n in map(real.invented, range(50_000_000, 50_000_060)) if n]
    share, jump = (statistics.median(column) for column in zip(*crowd, strict=True))
    assert 0.5 < share < 0.75 and 0.3 < jump < 0.6
