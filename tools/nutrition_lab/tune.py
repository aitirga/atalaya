"""Fit the filter's own numbers on invented people by the score of its forecasts (CRPS).

A separable evolution strategy (sep-CMA-ES, Ros & Hansen 2008) in log space, on the same people
for every candidate. Prints the numbers and writes them as JSON.
"""

import argparse
import json
import math
import os
import random
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import timedelta

import people
from atalaya_server.nutrition import body

DAY = timedelta(days=1)
AHEAD = (7, 14, 30, 60)
# Which numbers may move, and between what limits.
FREE = dict(
    scale=(0.0005, 0.01),
    water=(0.001, 0.015),
    stay=(0.1, 0.9),
    closed=(0.05, 1.0),
    open=(0.1, 1.5),
    doubt=(0.5, 2.0),
    drift=(0.002, 0.06),
    swing=(0.01, 0.3),
    memory=(3, 200),
    follow=(0.01, 0.4),
    noted=(0.75, 1.0),
    unseen=(0.02, 0.6),
    stray=(0.005, 0.4),
    whole=(0.1, 0.8),
    moves=(0.1, 1.5),
)
CACHE = {}


def crps(error, sd):
    """Of a normal forecast: the error, less what an honest margin earns back."""
    z = error / sd
    pdf = math.exp(-z * z / 2) / math.sqrt(math.tau)
    return sd * (z * math.erf(z / math.sqrt(2)) + 2 * pdf - 1 / math.sqrt(math.pi))


def life(seed, energy):
    if (seed, energy) not in CACHE:
        CACHE[seed, energy] = people.person(seed, 240, energy=energy)
    return CACHE[seed, energy]


def loss(job):
    seed, energy, noise = job
    profile, daily, truth = life(seed, energy)
    days = sorted(daily)
    seen = {d: daily[d] for d in days[:180]}
    total = 0.0
    counted = 0
    # Two readers of the same diary, so that short and long histories both count.
    for length in (70, 180):
        state, steps = body.run(
            {d: seen[d] for d in days[:length]}, days[length - 1], lambda _: profile, noise=noise, keep=False
        )
        path = body.outlook(state, max(AHEAD), noise=noise)
        for h in AHEAD:
            total += crps(path[h - 1]["mid"] - truth[length - 1 + h]["level"], path[h - 1]["sd"]) / math.sqrt(h) * 1.6
        if energy and state.closed > length / 2:
            fact = truth[length - 1]["noted"] / 1000
            total += 3 * crps(steps[-1]["maintenance"] - fact, steps[-1]["unsure"])
    for step in steps[2:-1]:
        after = step["day"] + DAY
        if "weight" in seen[after]:
            total += crps(step["next"] - seen[after]["weight"], step["error"]) / 25
            counted += 1
    return total


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--people", type=int, default=120)
    parser.add_argument("--rounds", type=int, default=12)
    parser.add_argument("--minutes", type=float, default=60)
    parser.add_argument("--habits", help="what habits.py learned")
    parser.add_argument("--out", default="filter.json")
    args = parser.parse_args()
    guess = body.GUESS
    if args.habits:
        with open(args.habits) as f:
            guess = json.load(f)
    rng = random.Random(7)
    names = list(FREE)
    centre = [math.log(body.NOISE[k]) for k in names]
    spread = [0.35 if k not in ("noted", "stay") else 0.12 for k in names]
    size = 4 + int(3 * math.log(len(names))) + 3
    keep = size // 2
    ranks = [math.log(keep + 0.5) - math.log(i + 1) for i in range(keep)]
    ranks = [r / sum(ranks) for r in ranks]
    jobs = [(n, n % 3 != 0) for n in range(args.people)]
    started = time.time()
    best = (math.inf, None)
    with ProcessPoolExecutor(os.cpu_count()) as pool:

        def value(point):
            noise = {k: min(FREE[k][1], max(FREE[k][0], math.exp(v))) for k, v in zip(names, point, strict=True)}
            noise["guess"] = guess
            return sum(pool.map(loss, [(s, e, noise) for s, e in jobs], chunksize=6)) / len(jobs), noise

        print("start", round(value(centre)[0], 4), flush=True)
        for turn in range(args.rounds):
            points = [[c + s * rng.gauss(0, 1) for c, s in zip(centre, spread, strict=True)] for _ in range(size)]
            scored = sorted(((*value(p), p) for p in points), key=lambda r: r[0])
            best = min(best, scored[0][:2], key=lambda r: r[0])
            chosen = [p for _, _, p in scored[:keep]]
            before = centre
            centre = [sum(r * p[i] for r, p in zip(ranks, chosen, strict=True)) for i in range(len(names))]
            for i in range(len(names)):
                var = sum(r * (p[i] - before[i]) ** 2 for r, p in zip(ranks, chosen, strict=True))
                spread[i] = math.sqrt(0.6 * spread[i] ** 2 + 0.4 * var)
            print(
                turn,
                round(scored[0][0], 4),
                {k: float(f"{v:.3g}") for k, v in scored[0][1].items() if k in FREE},
                flush=True,
            )
            if time.time() - started > args.minutes * 60:
                break
        final = value(centre)
        print("mean", round(final[0], 4))
        best = min(best, final, key=lambda r: r[0])
    result = {k: float(f"{best[1][k]:.4g}") for k in names} | {"guess": guess}
    with open(args.out, "w") as f:
        json.dump(result, f, indent=1)
    print(result)


if __name__ == "__main__":
    main()
