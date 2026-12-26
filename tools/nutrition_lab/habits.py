"""Learn what a day nobody wrote down holds, from invented people: `body.Filter.habits` against the truth.

The scale stays out on purpose. The filter takes this guess as evidence of its own and the weigh-ins
that come after correct it, so nothing counts twice. A robust regression, and a second one for how far
it misses, because a day with lunch written is better known than one in the middle of a trip.
"""

import argparse
import json
import math
import os
from concurrent.futures import ProcessPoolExecutor

import numpy as np
import people
from atalaya_server.nutrition import body

LENGTH = 200


def life(job):
    seed, noise = job
    rows = []
    profile, daily, truth = people.person(seed, LENGTH)
    fact = {t["day"]: t for t in truth}

    def watch(state, step):
        gap, day = step["gap"], step["day"]
        if gap["known"] <= 0.5 and gap["blind"] > 0.5:
            usual = gap["usual"]
            rows.append(
                [
                    fact[day]["noted_eaten"] / 1000 / usual - 1,
                    *gap["habits"],
                    step["maintenance"] / usual - 1,
                    step["imbalance"] / usual,
                ]
            )

    body.run(daily, max(daily), lambda _: profile, noise=noise, keep=False, watch=watch)
    # Nobody counts for more than thirty days, however badly they keep their diary.
    return [(*row, min(1.0, 30 / len(rows))) for row in rows]


def solve(x, y, w, ridge=3.0):
    pull = ridge * np.eye(x.shape[1])
    pull[0, 0] = 0
    return np.linalg.solve((x * w[:, None]).T @ x + pull, (x * w[:, None]).T @ y)


def fit(data):
    y, x, w = data[:, 0], data[:, 1:-1], data[:, -1]
    n = x.shape[1] - 2
    trust = w
    for _ in range(12):
        beta = solve(x, y, trust)
        miss = np.abs(y - x @ beta)
        size = solve(x[:, :n], np.log(miss + 0.02), w)
        sd = np.exp(x[:, :n] @ size)
        # The middle of log|error| of a normal is at 0.53 of its sd.
        sd *= math.sqrt(np.average((miss / sd) ** 2, weights=w))
        trust = w / sd**2 * np.average(sd**2, weights=w) * np.minimum(1, 2.5 * sd / np.maximum(miss, 1e-9))
    size[0] += math.log(math.sqrt(np.average((miss / np.exp(x[:, :n] @ size)) ** 2, weights=w)))
    return dict(
        mean=[round(float(v), 4) for v in beta[:n]],
        spread=[round(float(v), 4) for v in size],
        maintenance=round(float(beta[n]), 4),
        course=round(float(beta[n + 1]), 4),
    ), np.average(miss, weights=w)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--people", type=int, default=300)
    parser.add_argument("--first", type=int, default=80_000_000)
    parser.add_argument("--workers", type=int, default=os.cpu_count())
    parser.add_argument("--filter")
    parser.add_argument("--out", default="habits.json")
    args = parser.parse_args()
    noise = body.NOISE
    if args.filter:
        with open(args.filter) as f:
            noise = {**noise, **json.load(f)}
    with ProcessPoolExecutor(args.workers) as pool:
        lives = pool.map(life, [(args.first + n, noise) for n in range(args.people)], chunksize=4)
        data = np.array([row for rows in lives for row in rows])
    guess, miss = fit(data)
    with open(args.out, "w") as f:
        json.dump(guess, f, indent=1)
    print(len(data), "days, usual error", round(100 * miss, 1), "% of a day\n", json.dumps(guess))


if __name__ == "__main__":
    main()
