"""A small recurrent network that corrects the filter (body.py), learned from invented people.

It reads the filter's own surprises day after day and answers how far, in the filter's margins,
the next weigh-in, the weeks ahead and the maintenance tend to fall from what the filter says, and
how wide the margins should have been. With no answer the filter stands as it is. It is trained by
tools/nutrition_lab in GitHub Actions, on simulated people only, and shipped as `weight.json.gz`
together with the filter's own numbers. Inference is plain Python.

A second one, `fill`, only looks at the past: it reads the whole diary forwards and backwards and says
what the days nobody wrote down held, starting from what the filter deduces. Nothing else uses it.
"""

import gzip
import json
import math
from pathlib import Path

AHEAD = (7, 14, 30, 60)
TARGETS = ("next", *AHEAD, "maintenance")
FILE = Path(__file__).with_name("weight.json.gz")


def load(path=FILE):
    try:
        with gzip.open(path, "rt", encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return {}


def features(step, index):
    """One day as the network sees it: all in the filter's own units, never the person's weight."""
    surprise = step["surprise"]
    error = step["error"]
    angle = step["day"].weekday() * math.tau / 7
    limit = lambda x, top=4.0: max(-top, min(top, x))  # noqa: E731
    return [
        limit(surprise) if surprise is not None else 0.0,
        float(surprise is not None),
        limit(surprise) ** 2 / 4 - 0.25 if surprise is not None else 0.0,
        limit(step["water"] / error),
        limit((step["next"] - step["level"]) / error),
        limit(2 * step["imbalance"]),
        limit(10 * step["sd"] / step["tissue"] ** 0.5),
        limit(4 * step["unsure"]),
        limit(math.log(step["spread"])),
        limit(100 * error / step["tissue"] - 1),
        limit(step["density"] / 1000 - 7.5),
        step["gap"]["known"],
        step["gap"]["blind"] * (1 - step["gap"]["known"]),
        math.sin(angle),
        math.cos(angle),
        1 / math.sqrt(1 + index / 4),
        *(limit(s) for s in step["signs"]),
    ]


def sigmoid(x):
    return 1 / (1 + math.exp(-x)) if x > -60 else 0.0


def lines(matrix, x, bias):
    return [sum(map(float.__mul__, row, x)) + b for row, b in zip(matrix, bias, strict=True)]


class Cell:
    """A gated recurrent unit (GRU) and what is read from it."""

    def __init__(self, data):
        self.data = {k: [[*map(float, r)] for r in v] if k.isupper() else [*map(float, v)] for k, v in data.items()}
        self.h = [0.0] * len(self.data["r"])

    def read(self, x):
        d, both = self.data, [*x, *self.h]
        reset = [sigmoid(v) for v in lines(d["R"], both, d["r"])]
        keep = [sigmoid(v) for v in lines(d["Z"], both, d["z"])]
        fresh = lines(d["N"], x, d["n"])
        past = lines(d["P"], self.h, d["p"])
        self.h = [
            (1 - k) * math.tanh(a + r * b) + k * h
            for k, a, r, b, h in zip(keep, fresh, reset, past, self.h, strict=True)
        ]
        return self.h


class Net(Cell):
    def step(self, x):
        """Read one more day. {target: (shift, widen)} in the filter's margins."""
        out = lines(self.data["O"], [*self.read(x), *x], self.data["o"])
        n = len(TARGETS)
        return {
            t: (2 * math.tanh(out[i] / 2), math.exp(1.5 * math.tanh(out[n + i] / 1.5))) for i, t in enumerate(TARGETS)
        }


def read(steps, data):
    """Corrections for every step, in order. Empty without a network trained on these same features."""
    if not data or not steps or len(data["N"][0]) != len(features(steps[0], 0)):
        return [{} for _ in steps]
    net = Net(data)
    return [net.step(features(step, i)) for i, step in enumerate(steps)]


def gaps(daily, steps, past):
    """Every day for `fill`, against a usual day's food: (usual, features, what the filter deduces, its sd)."""
    whole = [daily[s["day"]]["intake"] / 1000 for s in steps if s["gap"]["known"] > 0.5]
    if len(whole) < 3:
        return []
    usual = max(0.6, sum(whole) / len(whole))
    limit = lambda x, top=3.0: max(-top, min(top, x))  # noqa: E731
    result = []
    for i, (step, seen) in enumerate(zip(steps, past, strict=True)):
        gap, known = step["gap"], step["gap"]["known"] > 0.5
        food, sd = seen.get("intake", (usual, 0.3 * usual))
        after = steps[i + 1]["surprise"] if i + 1 < len(steps) else None
        angle = step["day"].weekday() * math.tau / 7
        upkeep, unsure = seen["maintenance"]
        x = [
            *gap["habits"][1:],
            gap["known"],
            gap["blind"],
            limit(daily[step["day"]]["intake"] / 1000 / usual - 1) if known else 0.0,
            float(known),
            0.0 if known else limit(food / usual - 1),
            limit(sd / usual),
            limit(upkeep / usual - 1),
            limit(unsure / usual),
            limit(step["imbalance"] / usual),
            limit(after) if after is not None else 0.0,
            float(after is not None),
            math.sin(angle),
            math.cos(angle),
        ]
        result.append((usual, x, food, sd))
    return result


def fill(daily, steps, past, data):
    """[(Mcal, sd)] for every day, or None where there is no network to say more than the filter."""
    days = gaps(daily, steps, past) if data else []
    if not days or len(data["ahead"]["N"][0]) != len(days[0][1]):
        return None
    there, back = Cell(data["ahead"]), Cell(data["back"])
    one = [there.read(x) for _, x, _, _ in days]
    two = [back.read(x) for _, x, _, _ in reversed(days)][::-1]
    result = []
    for (usual, x, food, sd), a, b in zip(days, one, two, strict=True):
        shift, widen = lines(data["O"], [*a, *b, *x], data["o"])
        # Real people vary more from day to day than the invented ones, so the margin stays halfway
        # (geometrically) between the filter's and the network's: see tools/nutrition_lab/fed.py.
        result.append((food + usual * math.tanh(shift), sd * math.exp(0.75 * math.tanh(widen / 1.5))))
    return result
