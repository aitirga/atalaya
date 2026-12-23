"""The gas the boiler burns: from readings of the meter, spread over the days by how hard it heated.

No sensor reads the gas meter, so its readings come from the owner, typed or from a
photo the assistant's model reads (the owner checks the number before it is kept).

Between two readings the gas used is known. It is spread over those days in
proportion to how hard the heating worked each day (its hours at full power,
from tado or worked out, spending.py), plus a little every hour for the hot water
and the hob (BASE_PER_HOUR). After the last reading, and before the first, the
same rate (kWh per hour at full power, from the readings of the last weeks) gives
an estimate. A day with no reading on both sides is estimated, not measured.

A cubic metre is FACTOR kWh (Spanish bills give 11.5 to 11.9, the gas's heating
value times the pressure correction), at price_per_kwh, plus a fixed charge a day.
"""

from __future__ import annotations

import json
import logging
import os
import secrets
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger("atalaya")

FACTOR = 11.7  # kWh per m³
PRICE_PER_KWH = 0.07  # € per kWh, about Spain's regulated rate
BASE_PER_HOUR = 0.04  # hours at full power an hour that the hot water and the hob burn, heating or not
RATE_DAYS = 60  # readings this recent set the rate for the days without them
MAX_READINGS = 400
MAX_M3 = 10_000_000


class GasError(ValueError):
    pass


@dataclass
class Gas:
    path: Path | None
    readings: list[dict[str, Any]] = field(default_factory=list)  # {id, at, m3, source}
    factor: float = FACTOR
    price_per_kwh: float = PRICE_PER_KWH
    fixed_per_day: float = 0.0
    priced: bool = False  # whether the owner or a bill set the price (else tado's tariff, when there is one, may)
    price_source: str = "default"  # where the price came from: default, tado, bill or manual
    # What the bills without readings burned, [(from, to, kWh)] (bills.py), and the hot water and hob learnt from
    # all of it, in hours at full power an hour (energy_model.py). Neither is kept here: they come again on start.
    billed: list[tuple[float, float, float]] = field(default_factory=list)
    base_per_hour: float = BASE_PER_HOUR

    def __post_init__(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.warning("gas: could not read %s: %s", self.path, error)
            return
        self.readings = sorted(
            (r for r in data.get("readings") or [] if isinstance(r, dict) and "at" in r and "m3" in r),
            key=lambda r: r["at"],
        )
        self.factor = float(data.get("factor") or FACTOR)
        self.price_per_kwh = float(data.get("price_per_kwh") or PRICE_PER_KWH)
        self.fixed_per_day = float(data.get("fixed_per_day") or 0.0)
        self.priced = bool(data.get("priced"))
        self.price_source = str(data.get("price_source") or ("manual" if self.priced else "default"))

    def _save(self) -> None:
        if self.path is None:
            return
        data = {
            "readings": self.readings,
            "factor": self.factor,
            "price_per_kwh": self.price_per_kwh,
            "fixed_per_day": self.fixed_per_day,
            "priced": self.priced,
            "price_source": self.price_source,
        }
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(data, indent=1))
            os.chmod(temporary, 0o600)
            temporary.replace(self.path)
        except OSError as error:
            log.warning("gas: could not write %s: %s", self.path, error)

    # -- readings and settings -----------------------------------------------------------

    def add(self, m3: Any, at: Any = None, source: str = "manual", now: float | None = None) -> dict[str, Any]:
        """Keep a reading of the meter (m³). A meter only goes up: one lower than an earlier reading is refused."""
        now = time.time() if now is None else now
        try:
            value = float(m3)
            when = now if at in (None, "") else float(at)
        except (TypeError, ValueError):
            raise GasError("a reading is a number of m³") from None
        if not 0 <= value < MAX_M3:
            raise GasError("that is not a reading of a gas meter")
        if not now - 3 * 365 * 86400 < when <= now + 300:
            raise GasError("a reading's date cannot be in the future or years ago")
        before = [r for r in self.readings if r["at"] <= when]
        after = [r for r in self.readings if r["at"] > when]
        if before and value < before[-1]["m3"]:
            raise GasError(f"the meter read {before[-1]['m3']:g} m³ before that: it cannot go down")
        if after and value > after[0]["m3"]:
            raise GasError(f"the meter read {after[0]['m3']:g} m³ after that: it cannot have gone down")
        reading = {"id": secrets.token_hex(4), "at": round(when), "m3": round(value, 3), "source": source}
        self.readings = sorted([*self.readings, reading], key=lambda r: r["at"])[-MAX_READINGS:]
        self._save()
        return reading

    def remove(self, reading_id: str) -> None:
        kept = [r for r in self.readings if r["id"] != reading_id]
        if len(kept) == len(self.readings):
            raise GasError("no such reading")
        self.readings = kept
        self._save()

    def configure(self, values: dict[str, Any]) -> None:
        """The conversion factor (kWh per m³), the price per kWh and the fixed charge a day."""
        limits = {"factor": (5.0, 20.0), "price_per_kwh": (0.0, 2.0), "fixed_per_day": (0.0, 20.0)}
        for key, (low, high) in limits.items():
            if key not in values:
                continue
            try:
                value = float(values[key])
            except (TypeError, ValueError):
                raise GasError(f"{key} is a number") from None
            if not low <= value <= high:
                raise GasError(f"{key} goes from {low:g} to {high:g}")
            setattr(self, key, value)
            if key == "price_per_kwh":
                self.priced = True
                self.price_source = "manual"
        self._save()

    def from_bill(self, price_per_kwh: float, fixed_per_day: float, factor: float | None = None) -> None:
        """The latest gas bill's prices, taxes included (bills.py): they beat tado's tariff and the defaults."""
        changed = (
            abs(self.price_per_kwh - price_per_kwh) > 1e-6
            or abs(self.fixed_per_day - fixed_per_day) > 1e-6
            or (factor is not None and abs(self.factor - factor) > 1e-6)
            or self.price_source != "bill"
        )
        if not changed or not 0 < price_per_kwh < 2:
            return
        self.price_per_kwh = round(price_per_kwh, 5)
        self.fixed_per_day = round(max(0.0, min(20.0, fixed_per_day)), 4)
        if factor is not None and 5 <= factor <= 20:
            self.factor = factor
        self.priced = True
        self.price_source = "bill"
        self._save()

    def tariff(self, price_per_kwh: float) -> None:
        """tado's tariff, when the owner has not set a price of their own."""
        if not self.priced and 0 < price_per_kwh < 2 and abs(price_per_kwh - self.price_per_kwh) > 1e-6:
            self.price_per_kwh = price_per_kwh
            self.price_source = "tado"
            self._save()

    def describe(self) -> dict[str, Any]:
        return {
            "readings": self.readings[-60:],
            "factor": self.factor,
            "price_per_kwh": self.price_per_kwh,
            "fixed_per_day": self.fixed_per_day,
            "priced": self.priced,
            "price_source": self.price_source,
        }

    # -- the estimate ----------------------------------------------------------------------

    def per_day(self, bounds: list[float], work: list[float]) -> tuple[list[float], list[bool], float | None]:
        """kWh per day [bounds[i], bounds[i+1]), whether each is measured (readings on both sides), and the rate.

        `work` is each day's heating in hours at full power.
        """
        days = len(bounds) - 1
        weight = [work[i] + self.base_per_hour * (bounds[i + 1] - bounds[i]) / 3600 for i in range(days)]
        kwh = [0.0] * days
        measured = [False] * days

        def share(since: float, until: float, i: int) -> float:
            """The part of day i's weight inside [since, until]."""
            span = bounds[i + 1] - bounds[i]
            overlap = min(until, bounds[i + 1]) - max(since, bounds[i])
            return weight[i] * overlap / span if overlap > 0 and span > 0 else 0.0

        # What is known: between two readings, and over a bill's days that no two readings span.
        pairs = [
            (a["at"], b["at"], (b["m3"] - a["m3"]) * self.factor)
            for a, b in zip(self.readings, self.readings[1:], strict=False)
        ]
        read = (self.readings[0]["at"], self.readings[-1]["at"]) if pairs else (0.0, 0.0)
        spans = sorted([*pairs, *(b for b in self.billed if b[1] <= read[0] + 3600 or b[0] >= read[1] - 3600)])

        # The rate: kWh per unit of weight over the recent ones that fall in the days known.
        used = 0.0
        weighed = 0.0
        for since, until, burned in spans:
            if until < bounds[-1] - RATE_DAYS * 86400 or since < bounds[0]:
                continue
            w = sum(share(since, until, i) for i in range(days))
            if w > 0:
                used += burned
                weighed += w
        rate = used / weighed if weighed > 0 else None

        # Their days take their part of it.
        for since, until, burned in spans:
            whole = sum(share(since, until, i) for i in range(days))
            if whole <= 0:
                continue
            # They may begin before the days known: scale by the part of the time that is inside.
            if since < bounds[0] or until > bounds[-1]:
                inside = (min(until, bounds[-1]) - max(since, bounds[0])) / max(1.0, until - since)
                burned *= max(0.0, min(1.0, inside))
            for i in range(days):
                part = share(since, until, i)
                if part > 0:
                    kwh[i] += burned * part / whole
                    if since <= bounds[i] and until >= bounds[i + 1]:
                        measured[i] = True
        # The rest, before, after and between them, at the rate.
        if rate is not None:
            edge = bounds[0]
            for since, until, _burned in [*spans, (bounds[-1], bounds[-1], 0.0)]:
                for i in range(days):
                    kwh[i] += rate * share(edge, since, i)
                edge = max(edge, until)
        return [round(v, 3) for v in kwh], measured, (round(rate, 3) if rate is not None else None)


def demo_gas() -> Gas:
    """The demo house's meter, read twice in the last weeks."""
    now = time.time()
    return Gas(
        None,
        readings=[
            {"id": "demo1", "at": round(now - 15 * 86400), "m3": 1520.4, "source": "manual"},
            {"id": "demo2", "at": round(now - 3 * 86400), "m3": 1561.8, "source": "photo"},
        ],
    )
