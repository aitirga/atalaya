"""The house's bills (electricity, gas and water), and what they teach about prices and consumption.

Atalaya measures some devices and estimates others, but no sensor reads the house's own meters: the
bills do. Each one says, for a period, how much the whole house used and what it cost, split in the
terms a Spanish bill has: energy (per kWh or m³), fixed (power contracted, the standing charge, per
day), taxes (the electricity tax, the hydrocarbons tax, VAT) and the rest (the meter's rent, the
social bonus, the waste taxes of a water bill...).

A bill comes typed, or as its PDF, a photo or the supplier's e-mail (bill_mail.py), which the
assistant's model reads (bill_reader.py). `Bills.receive` keeps the ones whose figures agree with
each other, joins the ones it already had, and leaves the rest in `reviews` for the owner to look at.
The PDFs are kept next to the figures (data/bills/files).

From them come the terms Atalaya prices with (`terms`): the energy price with its taxes (what one
more kWh costs), the fixed charge a day with its taxes, and what the whole house used a day. A gas
bill also brings the conversion factor and two readings of the meter, which gas.py takes so the days
between them are measured, not estimated. Bills are spread over calendar months by their days
(`months`), for the history of what the house spends. What they say about the consumption of the
house is energy_model.py's.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp import web

from .bill_reader import GROUPS, check, clean_lines, group_sums, read_bill

log = logging.getLogger("atalaya")

KINDS = ("power", "gas", "water")
SOURCES = ("manual", "pdf", "photo", "mail")
MAX_BILLS = 600
MAX_REVIEWS = 60
MAX_DAYS = 400  # a bill covers a month or two; a year at most
MAX_FILE = 12 * 1024 * 1024
FILE_TYPES = {
    "application/pdf": "pdf",
    "image/jpeg": "jpg",
    "image/png": "png",
    "image/webp": "webp",
    "image/heic": "heic",
    "image/heif": "heif",
}
NUMBERS = ("total", "energy_cost", "fixed_cost", "taxes", "other_cost", "kwh", "m3", "factor")
PERIODS = ("p1", "p2", "p3")  # kWh of punta, llano and valle
READINGS = ("reading_start", "reading_end")
FIGURES = (*NUMBERS, *READINGS, *PERIODS, "power_kw")
LIMITS = {
    "total": (0.0, 20_000.0),
    "energy_cost": (0.0, 20_000.0),
    "fixed_cost": (0.0, 20_000.0),
    "taxes": (-2_000.0, 20_000.0),
    "other_cost": (-2_000.0, 20_000.0),
    "kwh": (0.0, 200_000.0),
    "m3": (0.0, 20_000.0),
    "factor": (5.0, 20.0),
    "power_kw": (0.0, 100.0),
    **dict.fromkeys(PERIODS, (0.0, 200_000.0)),
    "reading_start": (0.0, 10_000_000.0),
    "reading_end": (0.0, 10_000_000.0),
}


class BillError(ValueError):
    pass


def _day(value: Any, name: str) -> date:
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        raise BillError(f"{name} is a date (YYYY-MM-DD)") from None


def _number(value: Any, name: str) -> float | None:
    if value in (None, ""):
        return None
    try:
        number = float(str(value).replace(",", ".")) if isinstance(value, str) else float(value)
    except (TypeError, ValueError):
        raise BillError(f"{name} is a number") from None
    low, high = LIMITS[name]
    if not low <= number <= high:
        raise BillError(f"{name} goes from {low:g} to {high:g}")
    return number


def span(bill: dict[str, Any]) -> tuple[date, date]:
    """The first and last day a bill counts. Printed between two readings, its first date is the bill before's."""
    end = date.fromisoformat(bill["end"])
    if bill.get("days"):
        return end - timedelta(days=bill["days"] - 1), end
    return date.fromisoformat(bill["start"]), end


def used(bill: dict[str, Any]) -> float | None:
    """What a bill measured, in its unit: m³ of water, kWh of the rest."""
    return bill.get("m3") if bill["kind"] == "water" else bill.get("kwh")


def clean(raw: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """A bill as it is kept, checked: the period, the total and the energy are needed, the rest helps."""
    today = today or date.today()
    kind = raw.get("kind")
    if kind not in KINDS:
        raise BillError("a bill is of electricity (power), gas or water")
    start, end = _day(raw.get("start"), "start"), _day(raw.get("end"), "end")
    if end < start:
        raise BillError("the period ends before it starts")
    if (end - start).days + 1 > MAX_DAYS:
        raise BillError("a bill covers a year at most")
    if end > today + timedelta(days=62) or start < today - timedelta(days=6 * 366):
        raise BillError("that period is too far from today")
    bill: dict[str, Any] = {"kind": kind, "start": start.isoformat(), "end": end.isoformat()}
    try:
        days = int(raw.get("days") or 0)
    except (TypeError, ValueError):
        raise BillError("days is a number") from None
    # The days the bill counts: between its two dates, or one more when it counts both.
    bill["days"] = days if days > 0 and days in ((end - start).days, (end - start).days + 1) else None
    for name in FIGURES:
        bill[name] = _number(raw.get(name), name)
    if bill["total"] is None:
        raise BillError("the bill's total is needed")
    if kind == "gas" and bill["kwh"] is None and bill["m3"] is not None:
        bill["kwh"] = round(bill["m3"] * (bill["factor"] or 11.7), 2)
    if kind == "water":
        bill["kwh"] = bill["factor"] = None
        if bill["m3"] is None:
            raise BillError("the water of the bill (m³) is needed")
    elif not bill["kwh"]:
        raise BillError("the energy of the bill (kWh) is needed" + (" or its m³" if kind == "gas" else ""))
    if (
        bill["reading_start"] is not None
        and bill["reading_end"] is not None
        and bill["reading_end"] < bill["reading_start"]
    ):
        raise BillError("the meter cannot read less at the end of the period")
    bill["supplier"] = str(raw.get("supplier") or "").strip()[:80]
    bill["source"] = raw.get("source") if raw.get("source") in SOURCES else "manual"
    for name in ("number", "tariff"):
        bill[name] = str(raw.get(name) or "").strip()[:80]
    bill["issued"] = _day(raw["issued"], "issued").isoformat() if raw.get("issued") else None
    bill["estimated"] = bool(raw.get("estimated"))
    lines = clean_lines(raw.get("lines"))
    sums = group_sums(lines)  # lines that no longer say what the figures do (changed by hand) are dropped
    agree = all(abs((bill[name] or 0) - sums.get(name, 0)) < 0.02 for name in GROUPS.values())
    bill["lines"] = lines if agree else []
    return bill


def derived(bill: dict[str, Any]) -> dict[str, Any]:
    """What a bill says about prices: per kWh (or m³ of water), per day, with taxes, and the house's use a day."""
    first, last = span(bill)
    days = (last - first).days + 1
    kwh, total = used(bill), bill["total"]
    energy, fixed = bill.get("energy_cost"), bill.get("fixed_cost")
    parts = sum(v for v in (energy, fixed, bill.get("other_cost")) if v is not None)
    # What the taxes add on top of the terms: the electricity tax and VAT (power), the hydrocarbons tax and VAT (gas).
    tax = total / parts if energy is not None and parts > 0 and 0.95 <= total / parts <= 1.6 else None
    if energy is not None and kwh:
        price = energy / kwh * (tax or 1.0)  # what one more kWh costs, all in
        fixed_day = (total - price * kwh) / days  # the rest is paid by the day, whatever is used
    else:
        price = total / kwh if kwh else None  # without the split, the average
        fixed_day = 0.0
    return {
        **bill,
        "file": bool(bill.get("file")),
        "days": days,
        "unit": "m³" if bill["kind"] == "water" else "kWh",
        "used": kwh,
        "used_per_day": round(kwh / days, 4) if kwh is not None else None,
        "kwh_per_day": round(kwh / days, 3) if kwh and bill["kind"] != "water" else None,
        "cost_per_day": round(total / days, 3),
        "price": round(price, 5) if price is not None else None,
        "energy_price": round(energy / kwh, 5) if energy is not None and kwh else None,
        "fixed_per_day": round(max(0.0, fixed_day), 4),
        "tax": round(tax, 4) if tax else None,
        "average_price": round(total / kwh, 5) if kwh else None,
    }


def digest(document: bytes) -> str:
    return hashlib.sha256(document).hexdigest()[:24]


@dataclass
class Bills:
    path: Path | None
    bills: list[dict[str, Any]] = field(default_factory=list)
    reviews: list[dict[str, Any]] = field(default_factory=list)  # read, but something does not agree

    def __post_init__(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.warning("bills: could not read %s: %s", self.path, error)
            return
        self.bills = [b for b in data.get("bills") or [] if isinstance(b, dict) and b.get("kind") in KINDS]
        self.reviews = [r for r in data.get("reviews") or [] if isinstance(r, dict) and r.get("draft")]
        self._sort()

    def _sort(self) -> None:
        self.bills.sort(key=lambda b: (b["end"], b["start"]))

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(
                json.dumps({"bills": self.bills, "reviews": self.reviews}, indent=1, ensure_ascii=False)
            )
            os.chmod(temporary, 0o600)
            temporary.replace(self.path)
        except OSError as error:
            log.warning("bills: could not write %s: %s", self.path, error)

    def add(self, raw: dict[str, Any], now: float | None = None) -> dict[str, Any]:
        bill = clean(raw)
        for other in self.bills:
            if other["kind"] == bill["kind"] and other["start"] == bill["start"] and other["end"] == bill["end"]:
                raise BillError("there is already a bill for that period")
        review = next((r for r in self.reviews if r["id"] == raw.get("review")), None)
        if review is not None:  # the owner looked at it: the figures are theirs, the document stays
            self.reviews.remove(review)
            bill["source"] = review["source"]
        bill = {"id": secrets.token_hex(4), **bill, "added": round(now or time.time())}
        bill["file"] = review.get("file") if review is not None else None
        self.bills = [*self.bills, bill][-MAX_BILLS:]
        self._sort()
        self._save()
        return bill

    def update(self, bill_id: str, raw: dict[str, Any]) -> dict[str, Any]:
        index = next((i for i, b in enumerate(self.bills) if b["id"] == bill_id), None)
        if index is None:
            raise BillError("no such bill")
        old = self.bills[index]
        bill = {"id": bill_id, **clean({**old, **raw}), "added": old.get("added"), "file": old.get("file")}
        self.bills[index] = bill
        self._sort()
        self._save()
        return bill

    def remove(self, bill_id: str) -> None:
        kept = [b for b in self.bills if b["id"] != bill_id]
        if len(kept) == len(self.bills):
            raise BillError("no such bill")
        self.bills = kept
        self._save()
        self._tidy()

    # -- a bill read from a document ----------------------------------------------------------

    @property
    def folder(self) -> Path | None:
        return self.path.parent / "files" if self.path is not None else None

    def _tidy(self) -> None:
        """Delete the documents no bill refers to any more."""
        if self.folder is None or not self.folder.is_dir():
            return
        kept = {item.get("file") for item in (*self.bills, *self.reviews)}
        for path in self.folder.iterdir():
            if path.name not in kept:
                path.unlink(missing_ok=True)

    def _keep_file(self, document: bytes | None, mime: str) -> str | None:
        if document is None or self.folder is None or mime not in FILE_TYPES:
            return None
        name = f"{digest(document)}.{FILE_TYPES[mime]}"
        try:
            self.folder.mkdir(exist_ok=True, mode=0o700)
            (self.folder / name).write_bytes(document)
            os.chmod(self.folder / name, 0o600)
        except OSError as error:
            log.warning("bills: could not keep the document: %s", error)
            return None
        return name

    def known(self, document: bytes) -> dict[str, Any] | None:
        """The bill or review this very document already gave: it is not read twice."""
        mark = digest(document)
        return next((b for b in (*self.bills, *self.reviews) if str(b.get("file") or "").startswith(mark)), None)

    def twin(self, draft: dict[str, Any]) -> dict[str, Any] | None:
        """The bill kept for the same number, or for (most of) the same days."""
        try:
            first, last = span(draft)
        except (KeyError, TypeError, ValueError):
            return None
        for bill in self.bills:
            if bill["kind"] != draft["kind"]:
                continue
            if draft.get("number") and draft["number"] == bill.get("number"):
                return bill
            a, b = span(bill)
            shared = (min(b, last) - max(a, first)).days + 1
            if shared * 2 > min((b - a).days, (last - first).days) + 1:
                return bill
        return None

    def _counted(self, draft: dict[str, Any]) -> dict[str, Any]:
        """The draft with its days, when it does not say them (an e-mail): its first date is the bill before's,
        as most print the dates of two readings, unless the bill before ended the day before it."""
        if draft.get("days") or not draft.get("start") or not draft.get("end"):
            return draft
        start = date.fromisoformat(draft["start"])
        gap = (date.fromisoformat(draft["end"]) - start).days
        eve = (start - timedelta(days=1)).isoformat()
        follows = any(b["kind"] == draft["kind"] and b["end"] == eve for b in self.bills)
        return {**draft, "days": gap + 1 if follows else gap} if gap > 0 else draft

    def receive(
        self, draft: dict[str, Any], source: str, document: bytes | None = None, mime: str = ""
    ) -> dict[str, Any]:
        """What becomes of a bill read by the model: {"status", "bill" or "review"}.

        added: its figures agree, it is kept. updated: it was here with less (the e-mail came first, now the
        PDF). duplicate: nothing new. review: something does not agree. not_a_bill: something else.
        """
        if draft.get("kind") not in KINDS:
            return {"status": "not_a_bill", "note": draft.get("note") or ""}
        draft = self._counted(draft)
        problems = check(draft)
        twin = self.twin(draft)
        if twin is not None and draft.get("total") is not None and abs(twin["total"] - draft["total"]) < 0.015:
            return self._join(twin, draft, source, document, mime)
        if twin is not None:
            problems.append("overlap")
        if not problems:
            try:
                bill = self.add({**draft, "source": source})
            except BillError as error:
                log.info("bills: a bill read well was not kept: %s", error)
                problems.append("missing")
            else:
                bill["file"] = self._keep_file(document, mime)
                self._save()
                return {"status": "added", "bill": bill}
        review = {
            "id": secrets.token_hex(4),
            "draft": draft,
            "problems": problems,
            "source": source,
            "file": self._keep_file(document, mime),
            "added": round(time.time()),
        }
        self.reviews = [*self.reviews, review][-MAX_REVIEWS:]
        self._save()
        return {"status": "review", "review": review}

    def _join(
        self, bill: dict[str, Any], draft: dict[str, Any], source: str, document: bytes | None, mime: str
    ) -> dict[str, Any]:
        """Fill in what a kept bill lacks from another reading of it; what it has stays."""
        old = dict(bill)
        try:
            read = clean({**draft, "source": source})
        except BillError:
            return {"status": "duplicate", "bill": bill}
        for name, value in read.items():
            if bill.get(name) in (None, "", []) and value not in (None, "", []):
                bill[name] = value
        if source in ("pdf", "photo") and bill["source"] == "mail" and len(read["lines"]) >= len(bill["lines"]):
            for name in ("lines", *GROUPS.values(), "source"):
                bill[name] = read[name]
        if not bill.get("file"):
            bill["file"] = self._keep_file(document, mime)
        if bill == old:
            return {"status": "duplicate", "bill": bill}
        self._sort()
        self._save()
        return {"status": "updated", "bill": bill}

    def forget_review(self, review_id: str) -> None:
        kept = [r for r in self.reviews if r["id"] != review_id]
        if len(kept) == len(self.reviews):
            raise BillError("no such bill")
        self.reviews = kept
        self._save()
        self._tidy()

    # -- what they say -------------------------------------------------------------------

    def terms(self, kind: str) -> dict[str, Any] | None:
        """The prices of the latest bill of a kind, to price with until the next one."""
        latest = [b for b in self.bills if b["kind"] == kind]
        if not latest:
            return None
        bill = derived(latest[-1])
        return {
            "bill": bill["id"],
            "since": span(latest[-1])[0].isoformat(),
            "until": bill["end"],
            "unit": bill["unit"],
            "used_per_day": bill["used_per_day"],
            "price": bill["price"],
            "fixed_per_day": bill["fixed_per_day"],
            "kwh_per_day": bill["kwh_per_day"],
            "tax": bill["tax"],
            "factor": bill.get("factor"),
            "supplier": bill.get("supplier"),
        }

    def months(self) -> list[dict[str, Any]]:
        """Each calendar month the bills cover, with the money and energy of each kind spread over its days."""
        found: dict[str, dict[str, Any]] = {}
        for bill in self.bills:
            info = derived(bill)
            day, end = span(bill)
            while day <= end:
                key = day.strftime("%Y-%m")
                month = found.setdefault(key, {"month": key, **dict.fromkeys(KINDS)})
                unit = "m3" if bill["kind"] == "water" else "kwh"
                entry = month[bill["kind"]] or {"cost": 0.0, unit: 0.0, "days": 0}
                entry["cost"] += info["cost_per_day"]
                entry[unit] += info["used_per_day"] or 0.0
                entry["days"] += 1
                month[bill["kind"]] = entry
                day += timedelta(days=1)
        months = []
        for key in sorted(found):
            month = found[key]
            first = date.fromisoformat(f"{key}-01")
            length = ((first.replace(day=28) + timedelta(days=4)).replace(day=1) - first).days
            for kind in KINDS:
                entry = month[kind]
                if entry is not None:
                    entry["cost"] = round(entry["cost"], 2)
                    unit = "m3" if kind == "water" else "kwh"
                    entry[unit] = round(entry[unit], 1)
                    entry["whole"] = entry["days"] >= length  # covered by bills from the first day to the last
            months.append({**month, "length": length})
        return months

    def describe(self) -> dict[str, Any]:
        return {
            "bills": [derived(b) for b in reversed(self.bills)],
            "reviews": [{**r, "file": bool(r.get("file"))} for r in reversed(self.reviews)],
            "terms": {kind: self.terms(kind) for kind in KINDS},
            "months": self.months(),
        }


# -- the demo ---------------------------------------------------------------------------


def demo_bills(today: date | None = None) -> Bills:
    """A year and a half of bills: electricity every month, gas every two, heavier in winter."""
    today = today or date.today()
    bills = Bills(None)
    first = (today.replace(day=1) - timedelta(days=1)).replace(day=1)  # last month: the latest bill
    month = first
    for back in range(18):
        start = month
        end = (month.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
        days = (end - start).days + 1
        winter = month.month in (11, 12, 1, 2, 3)
        kwh = round(days * (15.2 if winter else 12.4) * (1 + 0.04 * ((back * 7) % 5 - 2)), 1)
        energy = round(kwh * (0.128 + 0.006 * (back % 4)), 2)
        fixed = round(days * 0.118, 2)
        other = round(days * 0.027, 2)
        taxes = round((energy + fixed) * 0.0511 + (energy + fixed + other) * 1.0511 * 0.21, 2)
        bills.bills.append(
            {
                "id": f"p{back}",
                "kind": "power",
                "start": start.isoformat(),
                "end": end.isoformat(),
                "total": round(energy + fixed + other + taxes, 2),
                "energy_cost": energy,
                "fixed_cost": fixed,
                "taxes": taxes,
                "other_cost": other,
                "kwh": kwh,
                "m3": None,
                "factor": None,
                "reading_start": None,
                "reading_end": None,
                "power_kw": 4.6,
                "supplier": "Comercializadora Demo",
                "source": "pdf" if back % 3 else "manual",
                "added": 0,
            }
        )
        month = (month - timedelta(days=1)).replace(day=1)
    # Gas every two months, ending with last month.
    end = first.replace(day=28) + timedelta(days=4)
    end = end.replace(day=1) - timedelta(days=1)
    reading = 1561.8 - 30
    for back in range(9):
        start = (end.replace(day=1) - timedelta(days=1)).replace(day=1)
        days = (end - start).days + 1
        cold = sum(1 for m in (start.month, end.month) if m in (11, 12, 1, 2, 3))
        m3 = round(days * (0.55 + 1.05 * cold), 1)
        kwh = round(m3 * 11.66, 1)
        energy = round(kwh * (0.061 + 0.004 * (back % 3)), 2)
        fixed = round(days * 0.17, 2)
        taxes = round(kwh * 0.00234 + (energy + fixed + kwh * 0.00234) * 0.21, 2)
        bills.bills.append(
            {
                "id": f"g{back}",
                "kind": "gas",
                "start": start.isoformat(),
                "end": end.isoformat(),
                "total": round(energy + fixed + taxes + 1.2, 2),
                "energy_cost": energy,
                "fixed_cost": fixed,
                "taxes": taxes,
                "other_cost": 1.2,
                "kwh": kwh,
                "m3": m3,
                "factor": 11.66,
                "reading_start": round(reading - m3, 1),
                "reading_end": round(reading, 1),
                "power_kw": None,
                "supplier": "Gas Demo",
                "source": "pdf",
                "added": 0,
            }
        )
        reading -= m3
        end = start - timedelta(days=1)
    # Water every two months too: a quota, the water in brackets, the cànon and the waste taxes.
    end = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    for back in range(9):
        start = (end.replace(day=1) - timedelta(days=1)).replace(day=1)
        days = (end - start).days + 1
        m3 = round(days * (0.27 + 0.02 * ((back * 5) % 4 - 1)))
        energy, fixed, other = round(m3 * 1.83, 2), round(days * 0.34, 2), round(days * 0.37, 2)
        taxes = round((m3 * 1.03 + days * 0.306) * 0.1, 2)
        bills.bills.append(
            {
                **dict.fromkeys(FIGURES),
                "id": f"w{back}",
                "kind": "water",
                "start": start.isoformat(),
                "end": end.isoformat(),
                "total": round(energy + fixed + other + taxes, 2),
                "energy_cost": energy,
                "fixed_cost": fixed,
                "taxes": taxes,
                "other_cost": other,
                "m3": m3,
                "supplier": "Aguas Demo",
                "source": "mail",
                "added": 0,
            }
        )
        end = start - timedelta(days=1)
    bills._sort()  # noqa: SLF001
    return bills


# -- the routes -------------------------------------------------------------------------

BILLS = web.AppKey("bills", Bills)
_HOOKS = web.AppKey("bills_hooks", dict)


def setup(
    app: web.Application,
    bills: Bills,
    *,
    gas: Any = None,
    spending: Any = None,
    assistant: Any = None,
    zone: Callable[[], tzinfo] = lambda: ZoneInfo("UTC"),
    sources: Callable[[], dict[str, Any]] | None = None,
) -> None:
    """/api/bills: the bills, their terms and months; adding one teaches the gas and the electricity its prices."""
    app[BILLS] = bills
    app[_HOOKS] = {"gas": gas, "spending": spending, "assistant": assistant, "zone": zone, "sources": sources}
    if spending is not None:
        spending.bills = bills
    apply_gas(bills, gas, zone=zone())  # the prices of the latest gas bill, from the start
    app.router.add_get("/api/bills", _list)
    app.router.add_post("/api/bills", _add)
    app.router.add_put("/api/bills/{id}", _change)
    app.router.add_delete("/api/bills/{id}", _remove)
    app.router.add_get("/api/bills/{id}/file", _file)
    app.router.add_delete("/api/bills/reviews/{id}", _forget_review)
    if assistant is not None and assistant.enabled:
        app.router.add_post("/api/bills/import", _import)


def apply_gas(bills: Bills, gas: Any, bill: dict[str, Any] | None = None, zone: tzinfo | None = None) -> None:
    """The gas takes its prices from the latest gas bill, and the meter's readings a bill prints."""
    if gas is None:
        return
    zone = zone or ZoneInfo("UTC")
    # A bill without the meter's readings (an e-mail's) still says what its days burned between them all.
    gas.billed = [
        (
            datetime(first.year, first.month, first.day, tzinfo=zone).timestamp(),
            datetime(after.year, after.month, after.day, tzinfo=zone).timestamp(),
            b["kwh"],
        )
        for b in bills.bills
        if b["kind"] == "gas" and (b.get("reading_start") is None or b.get("reading_end") is None)
        for first, after in [(span(b)[0], span(b)[1] + timedelta(days=1))]
    ]
    terms = bills.terms("gas")
    # On start a price the owner typed stands; a bill added or changed since is newer, and wins.
    if terms and terms["price"] and (bill is not None or gas.price_source != "manual"):
        gas.from_bill(terms["price"], terms["fixed_per_day"], terms.get("factor"))
    if bill is None or bill["kind"] != "gas":
        return
    first, last = span(bill)
    for name, day in (("reading_start", first), ("reading_end", last)):
        value = bill.get(name)
        if value is None:
            continue
        # A reading of the start of the period is taken at the start of its first day, the end at the end of its last.
        moment = day + timedelta(days=1 if name == "reading_end" else 0)
        at = datetime(moment.year, moment.month, moment.day, tzinfo=zone).timestamp() - (
            60 if name == "reading_end" else 0
        )
        if at > time.time() or any(abs(r["at"] - at) < 86400 and abs(r["m3"] - value) < 0.01 for r in gas.readings):
            continue
        try:
            gas.add(value, at, "bill")
        except ValueError as error:  # a reading that does not fit the others is left out
            log.info("bills: the gas reading %s of %s was not kept: %s", value, day, error)


def changed(app: web.Application, bill: dict[str, Any] | None, kind: str | None = None) -> None:
    """A bill came, changed or went: the gas takes its prices, and the report is made anew."""
    hooks = app[_HOOKS]
    if (bill or {}).get("kind", kind) == "gas":
        apply_gas(app[BILLS], hooks["gas"], bill, hooks["zone"]())
    if hooks["spending"] is not None:
        hooks["spending"].forget()


def _answer(request: web.Request, extra: dict[str, Any] | None = None) -> web.Response:
    sources = request.app[_HOOKS].get("sources")
    return web.json_response(
        {
            "ok": True,
            **request.app[BILLS].describe(),
            "sources": sources() if sources is not None else {},
            **(extra or {}),
        }
    )


async def _list(request: web.Request) -> web.Response:
    from .assistant_routes import _same_origin

    _same_origin(request)
    return _answer(request)


async def _add(request: web.Request) -> web.Response:
    from .assistant_routes import _body, _fail, _owner_only

    body = await _body(request)
    await _owner_only(request)
    try:
        bill = request.app[BILLS].add(body)
    except BillError as error:
        return _fail(str(error))
    changed(request.app, bill)
    log.info("a %s bill of %s–%s was added: %.2f €", bill["kind"], bill["start"], bill["end"], bill["total"])
    return _answer(request, {"bill": bill})


async def _change(request: web.Request) -> web.Response:
    from .assistant_routes import _body, _fail, _owner_only

    body = await _body(request)
    await _owner_only(request)
    try:
        bill = request.app[BILLS].update(request.match_info["id"], body)
    except BillError as error:
        return _fail(str(error), 404 if "no such" in str(error) else 400)
    changed(request.app, bill)
    return _answer(request, {"bill": bill})


async def _remove(request: web.Request) -> web.Response:
    from .assistant_routes import _fail, _owner_only

    await _owner_only(request)
    bills = request.app[BILLS]
    kind = next((b["kind"] for b in bills.bills if b["id"] == request.match_info["id"]), None)
    try:
        bills.remove(request.match_info["id"])
    except BillError as error:
        return _fail(str(error), 404)
    changed(request.app, None, kind)
    return _answer(request)


async def _forget_review(request: web.Request) -> web.Response:
    from .assistant_routes import _fail, _owner_only

    await _owner_only(request)
    try:
        request.app[BILLS].forget_review(request.match_info["id"])
    except BillError as error:
        return _fail(str(error), 404)
    return _answer(request)


async def _file(request: web.Request) -> web.StreamResponse:
    """The bill's own PDF or photo. It has names, addresses and part of an account number: only for the owner."""
    from .assistant_routes import _owner_only

    await _owner_only(request)
    bills = request.app[BILLS]
    wanted = request.match_info["id"]
    name = next((b.get("file") for b in (*bills.bills, *bills.reviews) if b["id"] == wanted), None)
    if not name or bills.folder is None or not (bills.folder / name).is_file():
        raise web.HTTPNotFound(text="no document")
    return web.FileResponse(bills.folder / name, headers={"Cache-Control": "no-store"})


async def _import(request: web.Request) -> web.Response:
    """A bill's PDF or photo: the model reads it, and it is kept when its figures agree (Bills.receive)."""
    from .ai import AssistantError, BudgetError
    from .assistant_routes import _fail, _owner_only
    from .viewer import normalize_address

    await _owner_only(request)
    kind = (request.content_type or "").lower()
    if kind not in FILE_TYPES:
        return _fail("send the bill as a PDF or a photo", 415)
    if request.content_length is not None and request.content_length > MAX_FILE:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_FILE, actual_size=request.content_length)
    document = bytearray()
    async for chunk in request.content.iter_chunked(64 * 1024):
        document += chunk
        if len(document) > MAX_FILE:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_FILE, actual_size=len(document))
    if not document:
        return _fail("send the bill as a PDF or a photo")
    bills, hooks = request.app[BILLS], request.app[_HOOKS]
    raw = bytes(document)
    if (known := bills.known(raw)) is not None:
        found = {"status": "review", "review": known} if "draft" in known else {"status": "duplicate", "bill": known}
        return _answer(request, {"result": found})
    assistant = hooks["assistant"]
    try:
        assistant.budget.take("quick", normalize_address(request.remote))
        draft = await read_bill(assistant, raw, kind)
    except BudgetError as error:
        return _fail(str(error), 429)
    except AssistantError as error:
        return _fail(str(error), 502)
    result = bills.receive(draft, "pdf" if kind == "application/pdf" else "photo", raw, kind)
    log.info("a document was read as a bill: %s", result["status"])
    if result["status"] in ("added", "updated"):
        changed(request.app, result["bill"])
    return _answer(request, {"result": result})
