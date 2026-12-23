"""What explains the bills: a model of the house's electricity, gas and water, fitted to what they say.

Each observation is a stretch of days whose whole use is known: a bill, a day of the distributor's
hourly curve (datadis.py), or the gas between two readings of its meter. What Atalaya counted on
those days (energy_ledger.py) is the other side. The model says how one makes the other:

- **Electricity.** The day's kWh = what the meters measured and the base of the house (as they are),
  + the part with no meter (`base`), + the estimated appliances and the approximate lights and small
  devices, each times a correction, + a little for weekends and for the time of the year.
- **Gas.** The day's kWh = the heating's hours at full power × the boiler's kWh an hour, + the hot
  water and the hob (`base`).
- **Water.** The day's m³ = `base`, + a little for the time of the year.

A house gives a bill a month, far too few to fit that freely. So every coefficient starts from what
is reasonable, with how unsure that is, and the observations pull it as far as they can prove (ridge
regression: the maximum of a Gaussian posterior). With one bill it is mostly the reasonable values
made to agree with it; with a year of them, or weeks of hourly curve, it is the house's own. Old
observations weigh less (HALF_LIFE), as houses change.

A day Atalaya was not looking (before a plug was installed) is taken as the mean of the first weeks
it did, with more doubt. That doubt travels to the forecast's range.

It is told how good it is on what it has not seen: each bill is explained by a model fitted without
it (`error`), next to the plain guess that it will be like the one before (`naive`).
"""

from __future__ import annotations

import logging
import math
import statistics
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import Any

from .bills import Bills, derived, span, used
from .energy_ledger import Ledger
from .gas import BASE_PER_HOUR, Gas

log = logging.getLogger("atalaya")

HALF_LIFE = 240  # days for an observation to weigh half
RANGE = 1.28  # standard deviations either side: 8 in 10 fall inside
LEARN_DAYS = 28  # the first days of a meter, that stand in for those before it
RECENT_DAYS = 14  # what is to come is like these
DRIFT = 0.08  # but a month of a house is not the one before: this share of what is to come, more or less
MAX_TESTS = 24
DATADIS_DAYS = 400  # the newest days of the hourly curve that are used
USUAL_DAYS = {"power": 31, "gas": 60, "water": 61}


# -- the arithmetic -------------------------------------------------------------------------------


def solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Gauss with partial pivoting: a handful of unknowns, not worth a library."""
    n = len(vector)
    rows = [[*matrix[i], vector[i]] for i in range(n)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        if abs(rows[col][col]) < 1e-12:
            raise ValueError("singular")
        for r in range(n):
            if r != col and rows[r][col]:
                factor = rows[r][col] / rows[col][col]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[col], strict=True)]
    return [rows[i][n] / rows[i][i] for i in range(n)]


@dataclass
class Prior:
    name: str
    mean: float
    sd: float
    low: float = -math.inf


@dataclass
class Sample:
    """An observation: the features summed over its days, what they add up to, and its variance."""

    x: list[float]
    y: float
    var: float
    group: str = ""  # tested together: a bill, or a week of days


@dataclass
class Fit:
    priors: list[Prior]
    coefs: list[float]
    cov: list[list[float]]
    scale: float  # how the misses compare with what was expected of them (1: as expected)
    n: int

    def value(self, x: list[float]) -> float:
        return sum(a * b for a, b in zip(x, self.coefs, strict=True))

    def var(self, x: list[float]) -> float:
        return sum(x[i] * self.cov[i][j] * x[j] for i in range(len(x)) for j in range(len(x)))

    def coef(self, name: str) -> float:
        return next(c for p, c in zip(self.priors, self.coefs, strict=True) if p.name == name)

    def describe(self) -> dict[str, dict[str, float]]:
        return {
            p.name: {"value": round(c, 3), "sd": round(math.sqrt(max(0.0, self.cov[i][i])), 3)}
            for i, (p, c) in enumerate(zip(self.priors, self.coefs, strict=True))
        }


def fit(priors: list[Prior], samples: list[Sample]) -> Fit:
    """The coefficients most likely given the priors and the samples; one below its floor is held at it."""
    k = len(priors)
    held: dict[int, float] = {}
    while True:
        a = [[0.0] * k for _ in range(k)]
        b = [0.0] * k
        for i, prior in enumerate(priors):
            a[i][i] = 1 / prior.sd**2
            b[i] = prior.mean / prior.sd**2
        for s in samples:
            for i in range(k):
                b[i] += s.x[i] * s.y / s.var
                for j in range(k):
                    a[i][j] += s.x[i] * s.x[j] / s.var
        for i, value in held.items():
            for j in range(k):
                if j != i and j not in held:
                    b[j] -= a[j][i] * value
                a[i][j] = a[j][i] = 0.0
            a[i][i], b[i] = 1.0, value
        coefs = solve(a, b)
        low = [i for i, p in enumerate(priors) if i not in held and coefs[i] < p.low]
        if not low:
            break
        worst = min(low, key=lambda i: coefs[i] - priors[i].low)
        held[worst] = priors[worst].low
    columns = [solve(a, [1.0 if i == j else 0.0 for i in range(k)]) for j in range(k)]
    misses = sum((s.y - sum(c * x for c, x in zip(coefs, s.x, strict=True))) ** 2 / s.var for s in samples)
    scale = (4 + misses) / (4 + len(samples))  # a few imagined ones as expected, so one bill does not say it all
    cov = [[0.0 if i in held or j in held else columns[j][i] * scale for j in range(k)] for i in range(k)]
    return Fit(priors, coefs, cov, scale, len(samples))


def error_unseen(priors: list[Prior], samples: list[Sample], offsets: list[float]) -> dict[str, Any] | None:
    """How far off, in %, the model is on each group fitted without it, and the guess «like the one before».

    `offsets` is what each sample has on top (already taken off its y): the errors are of the whole.
    """
    groups = list(dict.fromkeys(s.group for s in samples))
    if len(groups) < 2:
        return None
    model, naive = [], []
    whole = {
        g: (
            sum(s.y + o for s, o in zip(samples, offsets, strict=True) if s.group == g),
            sum(s.x[0] for s in samples if s.group == g),  # the first feature is always the days
        )
        for g in groups
    }
    for index, group in enumerate(groups[1:], 1):
        if index < len(groups) - MAX_TESTS:
            continue
        actual, days = whole[group]
        if actual <= 0 or days <= 0:
            continue
        others = fit(priors, [s for s in samples if s.group != group])
        said = sum(others.value(s.x) + o for s, o in zip(samples, offsets, strict=True) if s.group == group)
        before, before_days = whole[groups[index - 1]]
        model.append(abs(said - actual) / actual)
        naive.append(abs(before / before_days * days - actual) / actual)
    if not model:
        return None
    return {
        "model": round(statistics.fmean(model) * 100, 1),
        "naive": round(statistics.fmean(naive) * 100, 1),
        "n": len(model),
    }


def aged(var: float, day: date, today: date) -> float:
    return var * 2 ** (max(0, (today - day).days) / HALF_LIFE)


def season(day: date) -> tuple[float, float]:
    """The time of the year as a point of a circle: 1, 0 in the middle of January."""
    angle = 2 * math.pi * (day.timetuple().tm_yday - 15) / 365.25
    return math.cos(angle), math.sin(angle)


def midnight(day: date) -> float:
    return datetime(day.year, day.month, day.day).timestamp()  # noqa: DTZ001 - as date.fromtimestamp reads it


def days_of(first: date, last: date) -> list[date]:
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


# -- the electricity's days --------------------------------------------------------------------------

POWER = [
    Prior("base", 3.0, 4.0, 0.0),
    Prior("estimated", 1.0, 0.4, 0.0),
    Prior("approx", 1.0, 0.3, 0.0),
    Prior("weekend", 0.0, 0.8),
    Prior("winter", 0.0, 0.8),
    Prior("spring", 0.0, 0.5),
]
POWER_DAY_VAR = 1.6**2  # what a day differs from what it should be, kWh²
GAS_DAY_VAR = 5.0**2
GAS = [Prior("base", 5.0, 4.0, 0.0), Prior("heating", 8.0, 5.0, 0.5)]
WATER = [Prior("base", 0.22, 0.15, 0.0), Prior("winter", 0.0, 0.03), Prior("spring", 0.0, 0.03)]
WATER_DAY_VAR = 0.09**2


@dataclass
class DayUse:
    measured: float
    basal: float
    estimated: float
    approx: float
    var: float  # the doubt of what was not being looked at
    known: bool


class PowerDays:
    """What Atalaya counted on any day; one before a meter was there gets that meter's first weeks' mean."""

    def __init__(self, ledger: Ledger) -> None:
        self.rows = ledger.days
        self.first = min(self.rows, default="9999")
        self.meters: dict[str, tuple[str, str, float, float]] = {}  # since, last, mean, variance
        kwh: dict[str, list[float]] = {}
        since: dict[str, str] = {}
        last: dict[str, str] = {}
        for key, row in self.rows.items():
            for meter, value in row["m"].items():
                since.setdefault(meter, key)
                last[meter] = key
                if len(kwh.setdefault(meter, [])) < LEARN_DAYS:
                    kwh[meter].append(value)
        for meter, values in kwh.items():
            spread = statistics.pvariance(values) if len(values) > 1 else 1.0
            self.meters[meter] = (since[meter], last[meter], statistics.fmean(values), spread)
        head = list(self.rows.values())[:LEARN_DAYS]
        self.estimated = statistics.fmean([sum(r["e"].values()) for r in head]) if head else 0.0
        self.approx = statistics.fmean([r["a"] for r in head]) if head else 0.0
        self.basal = statistics.fmean([r["b"] for r in head]) if head else 0.0

    def of(self, day: date) -> DayUse:
        key = day.isoformat()
        row = self.rows.get(key)
        measured = sum(row["m"].values()) if row else 0.0
        var = 0.0
        missing = 0.0
        for since, last, mean, spread in self.meters.values():
            if row is None and since < key <= last:  # a hole: Atalaya was not running that day
                measured, var = measured + mean, var + spread
            elif key < since:
                measured, var, missing = measured + mean, var + spread + (0.25 * mean) ** 2, missing + mean
        if row is None:
            return DayUse(measured, self.basal, self.estimated, self.approx, var + 1.0, False)
        known = missing <= 0.15 * max(1.0, measured + row["b"])
        return DayUse(measured, row["b"], sum(row["e"].values()), row["a"], var, known)


def power_x(use: DayUse, day: date) -> list[float]:
    cos, sin = season(day)
    return [1.0, use.estimated, use.approx, 1.0 if day.weekday() >= 5 else 0.0, cos, sin]


def add(rows: list[list[float]]) -> list[float]:
    return [sum(column) for column in zip(*rows, strict=True)]


# -- the model of the house ---------------------------------------------------------------------------


@dataclass
class HouseModel:
    """Fits the three models when the report is made, and says what the page needs of them."""

    ledger: Ledger
    bills: Bills
    gas: Gas | None = None
    curve: Callable[[], dict[str, float]] = field(default=lambda: {})  # datadis.py's kWh of each whole day
    night: Callable[[], float | None] = field(default=lambda: None)  # and the W the house never goes below

    def needed(self) -> date | None:
        """The first day of heating the gas model could use: its oldest bill or reading, a year back at most."""
        days = [span(b)[0] for b in self.bills.bills if b["kind"] == "gas"]
        if self.gas is not None and self.gas.readings:
            days.append(date.fromtimestamp(self.gas.readings[0]["at"]))
        return max(min(days), date.today() - timedelta(days=370)) if days else None

    def describe(self, report: dict[str, Any]) -> dict[str, Any]:
        """The models put to the report's days (spending.py): {"power", "gas", "water", "next"}; each may be None."""
        today = date.fromisoformat(report["days"][-1])
        answer: dict[str, Any] = {"power": None, "gas": None, "water": None, "next": []}
        for kind, build in (("power", self._power), ("gas", self._gas), ("water", self._water)):
            try:
                answer[kind] = build(report, today)
            except (ValueError, ZeroDivisionError, ArithmeticError) as error:
                log.warning("the model of the %s failed: %s", kind, error)
                continue
            if answer[kind] is not None:
                forecast = answer[kind].pop("forecast")
                coming = self._next(kind, today, forecast)
                if coming is not None:
                    answer["next"].append(coming)
        return answer

    # -- electricity --------------------------------------------------------------------------------

    def _power(self, report: dict[str, Any], today: date) -> dict[str, Any] | None:
        known = PowerDays(self.ledger)
        curve = {d: v for d, v in sorted(self.curve().items())[-DATADIS_DAYS:]}
        bills = [b for b in self.bills.bills if b["kind"] == "power" and (used(b) or 0) > 0]
        samples: list[Sample] = []
        offsets: list[float] = []
        uses: dict[date, DayUse] = {}

        def use(day: date) -> DayUse:
            if day not in uses:
                uses[day] = known.of(day)
            return uses[day]

        def observe(days: list[date], whole: float, group: str) -> None:
            offset = sum(use(d).measured + use(d).basal for d in days)
            var = sum(POWER_DAY_VAR + use(d).var for d in days) + (0.02 * whole) ** 2
            x = add([power_x(use(d), d) for d in days])
            samples.append(Sample(x, whole - offset, aged(var, days[-1], today), group))
            offsets.append(offset)

        for bill in bills:
            days = days_of(*span(bill))
            if sum(d.isoformat() in curve for d in days) < 0.9 * len(days):  # else its days are known one by one
                observe(days, used(bill), bill["id"])
        for key, whole in curve.items():
            day = date.fromisoformat(key)
            observe([day], whole, f"{day.isocalendar().year}-{day.isocalendar().week}")
        if not samples:
            return None
        model = fit(POWER, samples)

        def said(day: date) -> tuple[float, float]:
            """The whole house that day, and what of it Atalaya does not count."""
            u = use(day)
            counted = u.measured + u.basal
            whole = max(0.0, counted + model.value(power_x(u, day)))
            return whole, whole - counted - u.estimated - u.approx

        # Days of a bill add up to the bill, and a day of the curve is the curve's.
        fixed: dict[date, float] = {day: whole for key, whole in curve.items() for day in [date.fromisoformat(key)]}
        explained = []
        for bill in bills:
            days = days_of(*span(bill))
            guess = {d: said(d)[0] for d in days}
            free = [d for d in days if d not in fixed]
            left = used(bill) - sum(fixed[d] for d in days if d in fixed)
            total = sum(guess[d] for d in free)
            if free and total > 0 and left >= 0:
                fixed.update({d: guess[d] * left / total for d in free})
            explained.append(
                {
                    "bill": bill["id"],
                    "days": len(days),
                    "known_days": sum(use(d).known for d in days),
                    "actual": round(used(bill), 1),
                    "model": round(sum(guess.values()), 1),
                    "measured": round(sum(use(d).measured for d in days), 1),
                    "basal": round(sum(use(d).basal for d in days), 1),
                    "estimated": round(sum(use(d).estimated + use(d).approx for d in days), 1),
                }
            )

        # The report's days: what to add to what it counted to have the whole house.
        rest = []
        for i, key in enumerate(report["days"][:-1]):
            day = date.fromisoformat(key)
            counted = sum(c["kwh"][i] or 0.0 for c in report["consumers"])
            rest.append(round(fixed.get(day, said(day)[0]) - counted, 3))
        recent = [today - timedelta(days=i) for i in range(1, RECENT_DAYS + 1)]
        recent = [d for d in recent if d.isoformat() in self.ledger.days] or recent[:7]
        usual = [use(d) for d in recent]
        coming = DayUse(
            measured=statistics.fmean(u.measured for u in usual),
            basal=statistics.fmean(u.basal for u in usual),
            estimated=statistics.fmean(u.estimated for u in usual),
            approx=statistics.fmean(u.approx for u in usual),
            var=0.0,
            known=True,
        )

        def day_ahead(day: date) -> list[float]:
            return power_x(coming, day)

        week = [today + timedelta(days=i) for i in range(7)]
        counted = coming.measured + coming.basal
        future = statistics.fmean(max(0.0, counted + model.value(day_ahead(d))) for d in week)
        unseen = future - counted - coming.estimated - coming.approx

        def forecast(first: date, last: date) -> tuple[float, float]:
            """The kWh of a stretch of days, gone or to come, and their standard deviation."""
            whole, var, rows, to_come = 0.0, 0.0, [], 0.0
            for day in days_of(first, last):
                if day in fixed:
                    whole += fixed[day]
                    continue
                ahead = day >= today
                x = day_ahead(day) if ahead else power_x(use(day), day)
                some = max(0.0, counted + model.value(x)) if ahead else said(day)[0]
                whole += some
                to_come += some if ahead else 0.0
                var += (POWER_DAY_VAR + (0.0 if ahead else use(day).var)) * model.scale
                rows.append(x)
            return whole, math.sqrt(var + (model.var(add(rows)) if rows else 0.0) + (DRIFT * to_come) ** 2)

        return {
            "basis": "curve" if curve else "bills",
            "n": len(samples),
            "coefs": model.describe(),
            "error": error_unseen(POWER, samples, offsets),
            "rest": rest,
            "rest_day": round(max(0.0, unseen), 3),
            "day": round(future, 3),
            "measured_share": round(min(1.0, coming.measured / future), 3) if future > 0 else None,
            "night_w": self.night(),
            "bills": explained[-12:][::-1],
            "forecast": forecast,
        }

    # -- gas ----------------------------------------------------------------------------------------

    def _gas(self, _report: dict[str, Any], today: date) -> dict[str, Any] | None:
        if self.gas is None:
            return None
        heat = self.ledger.heat
        readings = self.gas.readings
        self.gas.base_per_hour = BASE_PER_HOUR  # until there is something to learn it from
        stretches: list[tuple[float, float, float, str]] = []  # from, to, kWh, id
        for a, b in zip(readings, readings[1:], strict=False):
            stretches.append((a["at"], b["at"], (b["m3"] - a["m3"]) * self.gas.factor, b["id"]))
        for bill in self.bills.bills:
            whole = bill["kind"] == "gas" and (bill.get("reading_start") is None or bill.get("reading_end") is None)
            if whole and used(bill):
                first, last = span(bill)
                stretches.append((midnight(first), midnight(last + timedelta(days=1)), used(bill), bill["id"]))
        samples = []
        for since, until, burned, name in sorted(stretches):
            length = (until - since) / 86400
            last = date.fromtimestamp(until - 1)
            days = days_of(date.fromtimestamp(since), last)
            hours = [heat[d.isoformat()] for d in days if d.isoformat() in heat]
            if length < 1 or len(hours) < 0.8 * len(days):
                continue
            # Readings are taken at any hour: a part of the first and last days.
            x = [length, sum(hours) / len(hours) * length]
            var = GAS_DAY_VAR * (length + (2 if len(days) > length else 0)) + (0.03 * burned) ** 2
            samples.append(Sample(x, burned, aged(var, last, today), name))
        if not samples:
            return None
        model = fit(GAS, samples)
        base, rate = model.coef("base"), model.coef("heating")
        self.gas.base_per_hour = max(0.0, min(0.3, base / 24 / rate)) if rate > 0 else BASE_PER_HOUR
        recent = [heat[k] for k in ((today - timedelta(days=i)).isoformat() for i in range(1, 15)) if k in heat]
        ahead = statistics.fmean(recent) if recent else 0.0

        def hours_of(day: date) -> float:
            return heat.get(day.isoformat(), ahead) if day < today else ahead

        # What the readings and the bills say was burned, shared out over their days as the model has them.
        burnt: dict[date, float] = {}
        inside: dict[date, float] = {}  # the part of the day they span
        for since, until, burned, _name in stretches:
            parts = {}
            for day in days_of(date.fromtimestamp(since), date.fromtimestamp(until)):
                start = midnight(day)
                part = max(0.0, min(until, start + 86400) - max(since, start)) / 86400
                parts[day] = min(part, 1 - inside.get(day, 0.0))
            weights = {day: part * (base + rate * hours_of(day)) for day, part in parts.items()}
            if sum(parts.values()) < 0.9 * (until - since) / 86400 or sum(weights.values()) <= 0:
                continue  # a bill over days that were read already
            for day, weight in weights.items():
                burnt[day] = burnt.get(day, 0.0) + burned * weight / sum(weights.values())
                inside[day] = inside.get(day, 0.0) + parts[day]

        def forecast(first: date, last: date) -> tuple[float, float]:
            x, known, to_come = [0.0, 0.0], 0.0, 0
            for day in days_of(first, last):
                part = 1 - inside.get(day, 0.0)
                known += burnt.get(day, 0.0)
                x[0] += part
                x[1] += part * hours_of(day)
                to_come += day >= today
            # The weather to come is not known: a fifth of the heating, more or less.
            var = model.var(x) + GAS_DAY_VAR * x[0] * model.scale + (0.2 * ahead * to_come * rate) ** 2
            return known + model.value(x), math.sqrt(var)

        return {
            "n": len(samples),
            "coefs": model.describe(),
            "error": error_unseen(GAS, samples, [0.0] * len(samples)),
            "forecast": forecast,
        }

    # -- water --------------------------------------------------------------------------------------

    def _water(self, _report: dict[str, Any], today: date) -> dict[str, Any] | None:
        samples = []
        for bill in self.bills.bills:
            if bill["kind"] != "water" or used(bill) is None:
                continue
            days = days_of(*span(bill))
            x = add([[1.0, *season(d)] for d in days])
            var = WATER_DAY_VAR * len(days) + 0.4  # printed in whole m³
            samples.append(Sample(x, used(bill), aged(var, days[-1], today), bill["id"]))
        if not samples:
            return None
        model = fit(WATER, samples)

        def forecast(first: date, last: date) -> tuple[float, float]:
            x = add([[1.0, *season(d)] for d in days_of(first, last)])
            some = max(0.0, model.value(x))
            var = model.var(x) + WATER_DAY_VAR * x[0] * model.scale + 0.4 + (DRIFT * some) ** 2
            return some, math.sqrt(var)

        month = today.replace(day=1)
        end = (month + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        terms = self.bills.terms("water") or {}
        cubic = forecast(month, end)[0]
        cost = cubic * (terms.get("price") or 0.0) + (terms.get("fixed_per_day") or 0.0) * end.day
        return {
            "n": len(samples),
            "coefs": model.describe(),
            "error": error_unseen(WATER, samples, [0.0] * len(samples)),
            "month_m3": round(cubic, 1),
            "month_cost": round(cost, 2),
            "forecast": forecast,
        }

    # -- the bill to come ---------------------------------------------------------------------------

    def _next(
        self, kind: str, today: date, forecast: Callable[[date, date], tuple[float, float]]
    ) -> dict[str, Any] | None:
        """The bill whose days are going by: when it ends, what it will say and cost, and between what figures."""
        found = [derived(b) for b in self.bills.bills if b["kind"] == kind]
        terms = self.bills.terms(kind)
        if not found or terms is None or terms["price"] is None:
            return None
        length = round(statistics.median(b["days"] for b in found[-6:])) if len(found) > 1 else found[0]["days"]
        if not 20 <= length <= 100:
            length = USUAL_DAYS[kind]
        first = date.fromisoformat(found[-1]["end"]) + timedelta(days=1)
        last = first + timedelta(days=length - 1)
        while last < today:
            first, last = last + timedelta(days=1), last + timedelta(days=length)
        amount, sd = forecast(first, last)
        fixed = terms["fixed_per_day"] * length

        def cost(value: float) -> float:
            return round(max(0.0, value) * terms["price"] + fixed, 2)

        return {
            "kind": kind,
            "start": first.isoformat(),
            "end": last.isoformat(),
            "used": round(amount, 1),
            "unit": terms["unit"],
            "cost": cost(amount),
            "low": cost(amount - RANGE * sd),
            "high": cost(amount + RANGE * sd),
        }
