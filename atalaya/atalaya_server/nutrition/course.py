"""The weeks ahead, by whoever has been right with this person.

Three forecasts: the weight stays, the pace of the last four weeks goes on, or what the filter and
its network expect. The network learned how long a diet lasts from invented people, and nobody has
to be like them, so every third day of the diary its forecasts are compared with what came to be.
Each horizon weighs the three by their record, and widens its margin when it misses too often.
Nothing here looks at a day before it has passed.
"""

import math

from . import body, net

EVERY = 3  # days between the forecasts that are judged
PACE = 28
# Most weeks a real weight goes nowhere, so staying put starts level with the model.
PRIOR = {"stay": 0.45, "pace": 0.1, "model": 0.45}
TRUST = 1.6  # how much one independent stretch of the diary weighs
INSIDE = 1.2816  # standard deviations for four in five
OUTSIDE = 0.2


def watcher(noise):
    """For body.run: keeps in the step what the filter expected at each horizon."""

    def watch(state, step):
        if step["index"] % EVERY == 0:
            path = body.outlook(state, net.AHEAD[-1], noise=noise)
            step["ahead"] = {h: (path[h - 1]["mid"], path[h - 1]["sd"]) for h in net.AHEAD}

    return watch


def level(step):
    return step["tissue"] + step["lasting"]


def pace(steps, i):
    """Kg a day of tissue over the last four weeks, with what was known that day."""
    since = min(PACE, i)
    return (steps[i]["tissue"] - steps[i - since]["tissue"]) / since if since >= 14 else 0.0


def blend(guesses, weights):
    return sum(weights[k] * guesses[k] for k in guesses)


class Course:
    """The record of the three forecasts so far."""

    def __init__(self, state, steps, answers):
        self.path = body.outlook(state, 364, noise=state.noise)
        self.state, self.steps, self.answers = state, steps, answers
        self.lost = {h: dict.fromkeys(PRIOR, 0.0) for h in net.AHEAD}
        self.radius = dict.fromkeys(net.AHEAD, INSIDE)
        due, seen = {}, -99
        for i, step in enumerate(steps):
            if step["surprise"] is not None:
                seen = i
            for h, guesses, sd in due.pop(i, ()) if i - seen <= 3 else ():
                self.learn(h, guesses, sd, level(step))
            for h, (mid, sd) in step.get("ahead", {}).items():
                shift, widen = answers[i].get(h, (0.0, 1.0))
                guesses = self.guesses(i, h, mid + shift * sd)
                due.setdefault(i + h, []).append((h, guesses, sd * widen))

    def guesses(self, i, days, model):
        """A heavier body spends more, so a pace kept up slows down with the weight."""
        slowed = self.path[days - 1]["kept"] * self.state.density / 1000
        now = level(self.steps[i])
        return {"stay": now, "pace": now + pace(self.steps, i) * slowed, "model": model}

    def weights(self, h):
        """Its own record, and half of what the shorter horizons say."""
        lost = dict.fromkeys(PRIOR, 0.0)
        for shorter in net.AHEAD:
            lost = {k: lost[k] / 2 + self.lost[shorter][k] for k in lost}
            if shorter == h:
                break
        least = min(lost.values())
        raw = {k: PRIOR[k] * math.exp(least - v) for k, v in lost.items()}
        total = sum(raw.values())
        return {k: v / total for k, v in raw.items()}

    def learn(self, h, guesses, sd, actual):
        part = EVERY / h  # forecasts that overlap tell almost the same
        missed = abs(actual - blend(guesses, self.weights(h))) > self.radius[h] * sd
        # Only wider than announced: `actual` is an estimate too, and flatters the forecast it came from.
        self.radius[h] = min(3.0, max(INSIDE, self.radius[h] + 0.5 * part * (missed - OUTSIDE)))
        for k, guess in guesses.items():
            self.lost[h][k] = self.lost[h][k] * (1 - part / 8) + TRUST * part * min(4.0, abs(actual - guess) / sd)

    def at(self, days):
        """(expected weight, margin for four in five) that many days from today."""
        # Between horizons, a straight line. Past the last one, the same.
        known = [(0, (0.0, 1.0), INSIDE, self.weights(net.AHEAD[0]))]
        known += [(h, self.answers[-1].get(h, (0.0, 1.0)), self.radius[h], self.weights(h)) for h in net.AHEAD]
        j = next((j for j, k in enumerate(known) if k[0] >= days), len(known) - 1)
        (h0, a, r0, w0), (h1, b, r1, w1) = known[j - 1], known[j]
        part = min(1.0, (days - h0) / (h1 - h0))
        shift, widen = (x + part * (y - x) for x, y in zip(a, b, strict=True))
        weights = {k: w0[k] + part * (w1[k] - w0[k]) for k in PRIOR}
        point = self.path[days - 1]
        guesses = self.guesses(len(self.steps) - 1, days, point["mid"] + shift * point["sd"])
        # Past what the network was taught, the doubt grows faster than the filter believes.
        beyond = max(1.0, days / net.AHEAD[-1]) ** 0.4
        return blend(guesses, weights), (r0 + part * (r1 - r0)) * point["sd"] * widen * beyond
