"""Judge the models on invented people: next day, weeks ahead, maintenance and resting energy."""

import argparse
import json
import os
from collections import defaultdict
from concurrent.futures import ProcessPoolExecutor
from datetime import date, timedelta

import people
import previous
from atalaya_server.nutrition import body, course, evolution, forecast
from tune import crps

DAY = timedelta(days=1)
AHEAD = (7, 14, 30, 60, 90)
WARM = 30
EARLY = 14


def judge(job):
    seed, energy, shifted, length = job
    profile, daily, truth = people.person(seed, length + 90, energy=energy, shifted=shifted)
    days = sorted(daily)
    seen = {d: daily[d] for d in days[:length]}
    real = {t["day"]: t for t in truth}
    out = defaultdict(list)
    issued, state, steps, answers = forecast.replay(seen, days[length - 1], lambda _: profile)
    new = {r["day"]: r for r in issued}
    old = {r["day"]: r for r in previous.replay(seen, days[length - 1], energy)}
    for i, step in enumerate(steps[:-1]):
        after = step["day"] + DAY
        if "weight" not in seen[after] or real[after]["odd"] or real[step["day"]]["odd"]:
            continue
        actual = seen[after]["weight"]
        if "weight" not in seen[step["day"]]:
            # Nobody weighed themselves today, or for days.
            given = new.get(after.isoformat())
            if i >= WARM and given:
                out["gap last"].append(abs(actual - given["baseline"]))
                out["gap v6"].append(abs(actual - given["predicted"]))
                out["gap v6 in80"].append(abs(actual - given["predicted"]) <= given["band"])
            continue
        if i < EARLY:
            # The first two weeks, when a diary knows least.
            given = new[after.isoformat()]
            out["early last"].append(abs(actual - seen[step["day"]]["weight"]))
            out["early filter"].append(abs(actual - step["next"]))
            out["early v6"].append(abs(actual - given["predicted"]))
            out["early v6 in80"].append(abs(actual - given["predicted"]) <= given["band"])
        if i < WARM:
            continue
        out["next last"].append(abs(actual - seen[step["day"]]["weight"]))
        out["next v3"].append(abs(actual - old[after.isoformat()]["predicted"]))
        out["next filter"].append(abs(actual - step["next"]))
        out["next filter in80"].append(abs(actual - step["next"]) < 1.2816 * step["error"])
        given = new[after.isoformat()]
        out["next v6"].append(abs(actual - given["predicted"]))
        out["next v6 in80"].append(abs(actual - given["predicted"]) <= given["band"])
        out["next v6 crps"].append(crps(actual - given["predicted"], given["band"] / 1.2816))
        shift, _ = answers[i].get("next", (0.0, 1.0))
        out["next network"].append(abs(actual - step["next"] - shift * step["error"]))
    for i, step in enumerate(steps):
        fact = real[step["day"]]
        if i < WARM or i % 5:
            continue
        out["level filter"].append(abs(step["tissue"] + step["lasting"] - fact["level"]))
        out["basal"].append(abs(step["basal"] - fact["basal"]))
        if energy and state.closed > 0.5 * len(steps):
            old_one = previous.maintenance(seen, step["day"])
            error = abs(1000 * step["maintenance"] - fact["noted"])
            out["maintenance filter (all)"].append(error)
            out["maintenance in80"].append(error < 1281.6 * step["unsure"])
            shift, widen = answers[i].get("maintenance", (0, 1))
            better = abs(1000 * (step["maintenance"] + shift * step["unsure"]) - fact["noted"])
            out["maintenance v6 (all)"].append(better)
            out["maintenance v6 in80"].append(better < 1281.6 * step["unsure"] * widen)
            if old_one is not None:
                out["maintenance v3"].append(abs(old_one - fact["noted"]))
                out["maintenance filter"].append(error)
    # The past, once it is past: how much of the last 30 days' change was tissue and not water.
    smooth = body.smooth(steps)
    if energy and state.closed > 10:
        plain = evolution.unwritten(seen, steps, smooth)
        usual = [seen[s["day"]]["intake"] for s in steps if s["gap"]["known"] > 0.5]
        for day, (kcal, margin) in evolution.unwritten(seen, steps, smooth, forecast.LEARNED.get("fill")).items():
            fact = real[date.fromisoformat(day)]
            out["unwritten filter"].append(abs(plain[day][0] - fact["noted_eaten"]))
            out["unwritten v6"].append(abs(kcal - fact["noted_eaten"]))
            out["unwritten v6 in80"].append(abs(kcal - fact["noted_eaten"]) <= margin)
            out["unwritten usual"].append(abs(sum(usual) / len(usual) - fact["noted_eaten"]))
    for i in range(30, len(steps), 10):
        now, then = real[steps[i]["day"]], real[steps[i - 30]["day"]]
        change = now["dry"] - then["dry"]
        scale = [seen[days[k]].get("weight") for k in (i - 30, i)]
        if None not in scale:
            out["past 30 scale"].append(abs(scale[1] - scale[0] - change))
            out["past 30 smooth"].append(abs(smooth[i]["tissue"][0] - smooth[i - 30]["tissue"][0] - change))
    # Weeks ahead, from the last day of the diary, against the tissue that was really there.
    path = body.outlook(state, max(AHEAD), noise=forecast.FILTER)
    record = course.Course(state, steps, answers)
    points = [(k - 42, seen[d]["weight"]) for k, d in enumerate(days[length - 43 : length]) if "weight" in seen[d]]
    rate, level = previous.slope(points) if points else (None, None)
    last = [seen[d]["weight"] for d in days[:length] if "weight" in seen[d]][-1]
    for h in AHEAD:
        fact = real[days[length - 1] + h * DAY]["level"]
        out[f"+{h} last"].append(abs(last - fact))
        out[f"+{h} line"].append(abs((level + rate * h if rate is not None else last) - fact))
        out[f"+{h} filter"].append(abs(path[h - 1]["mid"] - fact))
        out[f"+{h} filter in80"].append(abs(path[h - 1]["mid"] - fact) < 1.2816 * path[h - 1]["sd"])
        mid, margin = record.at(h)
        out[f"+{h} pace"].append(abs(record.guesses(length - 1, h, 0.0)["pace"] - fact))
        shift, widen = answers[-1].get(min(h, 60), (0.0, 1.0))
        out[f"+{h} network"].append(abs(path[h - 1]["mid"] + shift * path[h - 1]["sd"] - fact))
        out[f"+{h} v6"].append(abs(mid - fact))
        out[f"+{h} v6 in80"].append(abs(mid - fact) < margin)
    return {k: (sum(map(float, v)), len(v)) for k, v in out.items()}


def score(people_count, *, energy, shifted=False, first=0, length=180, workers=None):
    jobs = [(first + n, energy, shifted, length) for n in range(people_count)]
    total = defaultdict(lambda: [0.0, 0])
    with ProcessPoolExecutor(workers or os.cpu_count()) as pool:
        for part in pool.map(judge, jobs, chunksize=8):
            for k, (s, n) in part.items():
                total[k][0] += s
                total[k][1] += n
    return {k: s / n for k, (s, n) in total.items() if n}


WORLDS = {
    "kcal": dict(energy=True),
    "kcal-shifted": dict(energy=True, shifted=True),
    "weight": dict(energy=False),
    "weight-shifted": dict(energy=False, shifted=True),
}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--people", type=int, default=60)
    parser.add_argument("--first", type=int, default=10_000_000)
    parser.add_argument("--world", choices=WORLDS, action="append")
    parser.add_argument("--out")
    args = parser.parse_args()
    worlds = args.world or list(WORLDS)
    scores = {w: score(args.people, first=args.first, **WORLDS[w]) for w in worlds}
    print(f"{args.people} invented people per world. Errors in kg and kcal; in80 is the share inside the margin.")
    print(f"{'':28}" + "".join(f"{w:>16}" for w in worlds))
    for k in scores[worlds[0]]:
        cells = [scores[w].get(k) for w in worlds]
        texts = ["" if c is None else f"{100 * c:.1f} %" if "in80" in k else f"{c:.3f}" for c in cells]
        print(f"{k:28}" + "".join(f"{t:>16}" for t in texts))
    if args.out:
        with open(args.out, "w") as f:
            json.dump({"people": args.people, **scores}, f, indent=1)


if __name__ == "__main__":
    main()
