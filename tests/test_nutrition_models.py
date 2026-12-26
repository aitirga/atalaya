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
    assert change["tissue"] - before["tissue"] < 0.45 and change["water"] > before["water"] + 0.1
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


def test_a_day_that_was_all_written_counts_without_marking_it():
    """Half the days are never marked as complete. They used to be thrown away."""
    marked = life(90, intake=2100)
    forgotten = {d: {k: v for k, v in r.items() if k != "closed" or i % 2} for i, (d, r) in enumerate(marked.items())}
    one, other = studied(marked)["energy"], studied(forgotten)["energy"]
    assert other["closed"] > 0.9 * one["closed"]
    assert other["total"] == pytest.approx(one["total"], abs=60)
    # A breakfast is not a day.
    state = body.Filter(MAN, 80)
    assert state.whole({"intake": 400, "supper": 0}) < 0.05 < 0.5 < state.whole({"intake": 1950, "supper": 700})
    assert state.whole({}) == 0


def test_what_is_written_is_the_least_that_was_eaten():
    def trend(intake):
        state = body.Filter(MAN, 80)
        for _ in range(20):
            state.advance({"intake": 2000, "supper": 600, "closed": True})
        before = state.x[body.B]
        state.advance({"intake": intake, "supper": 0} if intake else {})
        return state.x[body.B] - before

    # A breakfast hardly says how much: a day begun is only a bit more usual than one with nothing.
    assert trend(300) == pytest.approx(trend(None), abs=0.06)
    # A lunch of 4,000 kcal says a lot even though the dinner is missing.
    assert trend(4000) > trend(None) + 0.12


def holiday(extra):
    """Two months written down, a week away with `extra` kcal a day that nobody wrote, and three weeks more."""
    away = range(60, 67)
    rows = life(88, intake=lambda i: 2300 + (extra if i in away else 0), maintenance=2500, noise=0.2)
    days = sorted(rows)
    for i in away:
        rows[days[i]] = {"active": 450}
    return rows, [days[i].isoformat() for i in away]


def test_later_weigh_ins_tell_what_was_eaten_in_a_gap():
    (feast, days), (calm, _) = holiday(1500), holiday(0)
    mean = lambda rows: statistics.mean(studied(rows)["unwritten"][d][0] for d in days)  # noqa: E731
    assert mean(feast) - mean(calm) > 600
    told = studied(feast)
    assert all(margin > 0 and kcal >= 0 for kcal, margin in told["unwritten"].values())
    assert set(told["unwritten"]) == set(days)
    # Ten thousand kcal that nobody wrote are not taken for a slower metabolism.
    whole = studied(life(88, intake=2300, maintenance=2500, noise=0.2))
    assert told["energy"]["total"] == pytest.approx(whole["energy"]["total"], abs=100)
    month = next(c for c in told["changes"] if c["days"] == 30)
    assert month["guessed"] == 7 and month["intake"] > 2350


def test_an_unwritten_day_follows_the_habits_and_what_was_marked():
    def told(**row):
        rows = life(60, intake=lambda i: 2000 + 100 * (i % 3), maintenance=2300, noise=0.2)
        days = sorted(rows)
        rows[days[50]] = {"active": 450, "weight": rows[days[50]]["weight"], **row}
        _, steps = body.run(rows, days[-1], lambda _: MAN, noise=forecast.FILTER)
        past = body.smooth(steps)
        network = evolution.unwritten(rows, steps, past, forecast.LEARNED["fill"])
        return evolution.unwritten(rows, steps, past), network

    for quiet, feast in zip(told(), told(events=["feast"]), strict=True):
        [(kcal, margin)], [(more, _)] = quiet.values(), feast.values()
        assert 1600 < kcal < 2900 and 200 < margin < 1300
        assert more > kcal + 200
    # A diary too short to know anybody leaves it to the filter, and so does a missing network.
    rows = life(5)
    _, steps = body.run(rows, max(rows), lambda _: MAN)
    assert net.fill({d: {} for d in rows}, steps[:0], [], forecast.LEARNED["fill"]) is None
    assert net.fill(rows, steps, body.smooth(steps), None) is None


def test_the_watch_counts_as_soon_as_it_has_a_week():
    """It used to wait for a fixed day, and the goal jumped a week later."""
    rows = life(20)
    days = sorted(rows)
    for day in days[:3]:
        del rows[day]["active"]
    _, steps = body.run(rows, days[-1], lambda _: MAN)
    asked = [s["index"] for s in steps if len(s["updates"]) == 2]
    assert asked == [0, 7, 10, 14]


def test_a_morning_without_the_scale_still_has_a_forecast():
    rows = life(60)
    days = sorted(rows)
    for day in days[50:]:
        del rows[day]["weight"]
    issued = {r["day"]: r for r in forecast.replay(rows, days[-1], lambda _: MAN)[0]}
    known, blind = issued[days[50].isoformat()], issued[(days[-1] + timedelta(days=1)).isoformat()]
    assert blind["since"] == days[49].isoformat() and blind["baseline"] == rows[days[49]]["weight"]
    assert blind["band"] > known["band"] and blind["predicted"] == pytest.approx(80, abs=1)
    # Weeks later there is nothing left to say about tomorrow.
    later = forecast.replay(rows, days[-1] + timedelta(days=20), lambda _: MAN)[0]
    assert later[-1]["day"] <= (days[49] + timedelta(days=forecast.SILENCE + 1)).isoformat()


def test_a_slip_of_the_finger_is_ignored_and_a_real_change_is_not():
    rows = life(60, noise=0.2)
    days = sorted(rows)
    level = lambda: studied(rows)["now"]["level"]  # noqa: E731
    before = level()
    rows[days[-1]] = {**rows[days[-1]], "weight": rows[days[-1]]["weight"] + 10}
    assert level() == pytest.approx(before, abs=0.25)
    typed = forecast.replay(rows, days[-1], lambda _: MAN)[0][-1]
    assert typed["predicted"] == pytest.approx(80, abs=0.8) and typed["baseline"] < 82
    for day in days[-4:-1]:
        rows[day] = {**rows[day], "weight": rows[day]["weight"] + 10}
    assert level() == pytest.approx(before + 10, abs=1.5)


def test_impossible_weights_and_half_days_of_the_watch_stay_out():
    day = [(START + timedelta(days=i)).isoformat() for i in range(4)]
    rows = [dict(kind="measure", day=d, weight=80 - i) for i, d in enumerate(day)]
    rows.append(dict(kind="measure", day=day[1], weight=7))
    rows += [
        dict(kind="energy", day=day[0], active=600),
        dict(kind="energy", day=day[0], resting=1800, restingHour=23),
        dict(kind="energy", day=day[1], active=49),
        dict(kind="energy", day=day[1], resting=596),
        dict(kind="energy", day=day[2], active=90),
        dict(kind="energy", day=day[2], resting=1100, restingHour=13),
        dict(kind="energy", day=day[3], active=300),
    ]
    daily = [forecast.aggregate(rows, True)[date.fromisoformat(d)] for d in day]
    assert [r.get("active") for r in daily] == [600, None, None, 300]
    assert [r.get("weight") for r in daily] == [80, None, 78, 77]


def test_a_network_for_other_features_is_not_read():
    rows = life(20)
    _, steps = body.run(rows, max(rows), lambda _: MAN)
    old = {k: [r[:-1] for r in v] if k == "N" else v for k, v in forecast.LEARNED["net"].items()}
    old["N"] = [r[: len(net.features(steps[0], 0)) - 1] for r in old["N"]]
    assert net.read(steps, old) == [{}] * len(steps)
