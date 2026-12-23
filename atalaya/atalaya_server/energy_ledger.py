"""What Atalaya counted each day, kept for good, to be put against the bills.

A bill comes weeks after its days, and Home Assistant's recorder forgets in ten days what each
device did. So each day that ends is written down here while its history is still there: what every
meter measured, what the appliances were estimated to use, the lights and small devices together,
the base of the house, and the hours the heating worked. Written days do not change any more.

A device counts from the day it first gave a figure. Before that it was not «at zero», it was not
being looked at, and energy_model.py has to know the difference.

Kept in data/estimates/ledger.json. The heating of the days before Atalaya comes from tado, which
remembers it, a few days an hour (tado.py's quota).
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

log = logging.getLogger("atalaya")

FRESH_DAYS = 8  # the recorder keeps about ten: an older day's report may be missing its history
SETTLE_DAYS = 2  # a day this recent may still get late figures
LOOK_SECONDS = 1800
MEASURED = ("measured", "power")


class Ledger:
    """days: {"2026-12-20": {"m": {meter: kWh}, "e": {appliance: kWh}, "a": kWh, "b": kWh}}; heat: {day: hours}."""

    def __init__(self, path: Path | None = None, fresh_days: int = FRESH_DAYS) -> None:
        self.path = path
        self.fresh_days = fresh_days
        self.days: dict[str, dict[str, Any]] = {}
        self.heat: dict[str, float] = {}  # hours at full power
        if path is None or not path.exists():
            return
        try:
            data = json.loads(path.read_text())
            self.days = {str(d): row for d, row in (data.get("days") or {}).items() if isinstance(row, dict)}
            self.heat = {str(d): float(h) for d, h in (data.get("heat") or {}).items()}
        except (OSError, ValueError, TypeError, AttributeError) as error:
            log.warning("ledger: could not read %s: %s", path, error)

    def save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        try:
            data = {"days": self.days, "heat": self.heat}
            temporary.write_text(json.dumps(data, separators=(",", ":")))
            os.chmod(temporary, 0o600)
            temporary.replace(self.path)
        except OSError as error:
            log.warning("ledger: could not write %s: %s", self.path, error)

    def ingest(self, report: dict[str, Any], told: Callable[[date], bool] = lambda _day: False) -> bool:
        """Write down the days of a report (spending.py) that ended; `told` says whether tado reported a day's heating.

        Returns whether anything changed.
        """
        days = report["days"]
        today = date.fromisoformat(days[-1])
        before = (json.dumps(self.days, sort_keys=True), dict(self.heat))
        for i, key in enumerate(days[:-1]):
            day = date.fromisoformat(key)
            age = (today - day).days
            if report["heating"] and (age <= self.fresh_days or told(day)):
                hours = round(sum(heater["hours_full"][i] for heater in report["heating"]), 2)
                if key not in self.heat or age <= SETTLE_DAYS:
                    self.heat[key] = hours
            if age > self.fresh_days or (key in self.days and age > SETTLE_DAYS):
                continue
            row: dict[str, Any] = {"m": {}, "e": {}, "a": 0.0, "b": 0.0}
            for consumer in report["consumers"]:
                kwh = consumer["kwh"][i] or 0.0
                if consumer.get("group") == "basal":
                    row["b"] += kwh
                elif consumer["method"] == "approx":
                    row["a"] += kwh
                elif consumer["method"] in MEASURED:
                    seen = any(v > 0 for v in consumer["kwh"][: i + 1]) or self.since(consumer["id"], key)
                    if seen:
                        row["m"][consumer["id"]] = round(kwh, 3)
                elif consumer["method"] == "estimated":
                    row["e"][consumer["id"]] = round(kwh, 3)
            row["a"], row["b"] = round(row["a"], 3), round(row["b"], 3)
            self.days[key] = row
        changed = before != (json.dumps(self.days, sort_keys=True), self.heat)
        if changed:
            self.days = dict(sorted(self.days.items()))
            self.heat = dict(sorted(self.heat.items()))
            self.save()
        return changed

    def since(self, meter: str, day: str) -> bool:
        """Whether a meter was already giving figures before this day."""
        return any(meter in row["m"] for key, row in self.days.items() if key < day)


async def backfill_heat(ledger: Ledger, spending: Any, since: date) -> int:
    """Ask tado for the heating of the days since `since` that the ledger lacks; it answers a few an hour."""
    tado = spending.tado
    if tado is None or not tado.linked:
        return 0
    rooms = set(spending.rooms().values())
    zone = spending.toolbox.time_zone()
    day, found = datetime.now(zone).date() - timedelta(days=1), 0
    while day >= since and rooms:
        key = day.isoformat()
        if key not in ledger.heat:
            hours = 0.0
            for room in rooms:
                segments = await tado.day(room, day)
                if segments is None or f"{room}|{key}" not in tado.days:
                    break
                hours += sum((until - start) / 3600 * level for start, until, level in segments)
            else:
                ledger.heat[key] = round(hours, 2)
                found += 1
        day -= timedelta(days=1)
    if found:
        ledger.heat = dict(sorted(ledger.heat.items()))
        ledger.save()
    return found


async def keep(ledger: Ledger, spending: Any, needed: Callable[[], date | None]) -> None:
    """Have the report made now and then, so no day goes by unwritten with nobody looking at the page."""
    await asyncio.sleep(120)  # let Home Assistant and tado connect first
    last = 0.0
    while True:
        try:
            if time.time() - last >= LOOK_SECONDS:
                last = time.time()
                since = needed()
                if since is not None and await backfill_heat(ledger, spending, since):
                    spending.forget()
                await spending.report()  # it calls ingest
        except Exception:  # noqa: BLE001 - the next look tries again
            log.exception("ledger: a look failed")
        await asyncio.sleep(LOOK_SECONDS)
