"""The house's energy bills (electricity and gas), and what they teach about prices and consumption.

Atalaya measures some devices and estimates others, but no sensor reads the house's own meters: the
bills do. Each one says, for a period, how much energy the whole house used and what it cost, split
in the terms a Spanish bill has: energy (per kWh), fixed (power contracted or the gas standing
charge, per day), taxes (the electricity tax, the hydrocarbons tax, VAT) and the rest (the meter's
rent, the social bonus...). A bill comes typed, or read by the assistant's model from its PDF or a
photo; the owner checks the figures before it is kept.

From them come the terms Atalaya prices with (`terms`): the energy price with its taxes (what one
more kWh costs), the fixed charge a day with its taxes, and the kWh a day the whole house used. A gas
bill also brings the conversion factor and two readings of the meter, which gas.py takes so the days
between them are measured, not estimated. Bills are spread over calendar months by their days
(`months`), for the history of what the house spends.
"""

from __future__ import annotations

import base64
import json
import logging
import os
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp import web

log = logging.getLogger("atalaya")

KINDS = ("power", "gas")
MAX_BILLS = 300
MAX_DAYS = 400  # a bill covers a month or two; a year at most
MAX_FILE = 12 * 1024 * 1024
FILE_TYPES = {"application/pdf", "image/jpeg", "image/png", "image/webp", "image/heic", "image/heif"}
NUMBERS = ("total", "energy_cost", "fixed_cost", "taxes", "other_cost", "kwh", "m3", "factor")
READINGS = ("reading_start", "reading_end")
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


def clean(raw: dict[str, Any], today: date | None = None) -> dict[str, Any]:
    """A bill as it is kept, checked: the period, the total and the energy are needed, the rest helps."""
    today = today or date.today()
    kind = raw.get("kind")
    if kind not in KINDS:
        raise BillError("a bill is of electricity (power) or gas")
    start, end = _day(raw.get("start"), "start"), _day(raw.get("end"), "end")
    if end < start:
        raise BillError("the period ends before it starts")
    if (end - start).days + 1 > MAX_DAYS:
        raise BillError("a bill covers a year at most")
    if end > today + timedelta(days=62) or start < today - timedelta(days=6 * 366):
        raise BillError("that period is too far from today")
    bill: dict[str, Any] = {"kind": kind, "start": start.isoformat(), "end": end.isoformat()}
    for name in (*NUMBERS, *READINGS, "power_kw"):
        bill[name] = _number(raw.get(name), name)
    if bill["total"] is None:
        raise BillError("the bill's total is needed")
    if kind == "gas" and bill["kwh"] is None and bill["m3"] is not None:
        bill["kwh"] = round(bill["m3"] * (bill["factor"] or 11.7), 2)
    if not bill["kwh"]:
        raise BillError("the energy of the bill (kWh) is needed" + (" or its m³" if kind == "gas" else ""))
    if (
        bill["reading_start"] is not None
        and bill["reading_end"] is not None
        and bill["reading_end"] < bill["reading_start"]
    ):
        raise BillError("the meter cannot read less at the end of the period")
    bill["supplier"] = str(raw.get("supplier") or "").strip()[:80]
    bill["source"] = raw.get("source") if raw.get("source") in ("manual", "pdf", "photo") else "manual"
    return bill


def derived(bill: dict[str, Any]) -> dict[str, Any]:
    """What a bill says about prices: per kWh, per day, with taxes, and the house's kWh a day."""
    days = (date.fromisoformat(bill["end"]) - date.fromisoformat(bill["start"])).days + 1
    kwh, total = bill["kwh"], bill["total"]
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
        "days": days,
        "kwh_per_day": round(kwh / days, 3) if kwh else None,
        "cost_per_day": round(total / days, 3),
        "price": round(price, 5) if price is not None else None,
        "energy_price": round(energy / kwh, 5) if energy is not None and kwh else None,
        "fixed_per_day": round(max(0.0, fixed_day), 4),
        "tax": round(tax, 4) if tax else None,
        "average_price": round(total / kwh, 5) if kwh else None,
    }


@dataclass
class Bills:
    path: Path | None
    bills: list[dict[str, Any]] = field(default_factory=list)

    def __post_init__(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.warning("bills: could not read %s: %s", self.path, error)
            return
        self.bills = [b for b in data.get("bills") or [] if isinstance(b, dict) and b.get("kind") in KINDS]
        self._sort()

    def _sort(self) -> None:
        self.bills.sort(key=lambda b: (b["end"], b["start"]))

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps({"bills": self.bills}, indent=1, ensure_ascii=False))
            os.chmod(temporary, 0o600)
            temporary.replace(self.path)
        except OSError as error:
            log.warning("bills: could not write %s: %s", self.path, error)

    def add(self, raw: dict[str, Any], now: float | None = None) -> dict[str, Any]:
        bill = clean(raw)
        for other in self.bills:
            if other["kind"] == bill["kind"] and other["start"] == bill["start"] and other["end"] == bill["end"]:
                raise BillError("there is already a bill for that period")
        bill = {"id": secrets.token_hex(4), **bill, "added": round(now or time.time())}
        self.bills = [*self.bills, bill][-MAX_BILLS:]
        self._sort()
        self._save()
        return bill

    def update(self, bill_id: str, raw: dict[str, Any]) -> dict[str, Any]:
        index = next((i for i, b in enumerate(self.bills) if b["id"] == bill_id), None)
        if index is None:
            raise BillError("no such bill")
        old = self.bills[index]
        bill = {"id": bill_id, **clean({**old, **raw}), "added": old.get("added")}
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

    # -- what they say -------------------------------------------------------------------

    def terms(self, kind: str) -> dict[str, Any] | None:
        """The prices of the latest bill of a kind, to price with until the next one."""
        latest = [b for b in self.bills if b["kind"] == kind]
        if not latest:
            return None
        bill = derived(latest[-1])
        return {
            "bill": bill["id"],
            "since": bill["start"],
            "until": bill["end"],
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
            day = date.fromisoformat(bill["start"])
            end = date.fromisoformat(bill["end"])
            while day <= end:
                key = day.strftime("%Y-%m")
                month = found.setdefault(key, {"month": key, "power": None, "gas": None, "days": {}})
                entry = month[bill["kind"]] or {"cost": 0.0, "kwh": 0.0, "days": 0}
                entry["cost"] += info["cost_per_day"]
                entry["kwh"] += info["kwh_per_day"] or 0.0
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
                    entry["kwh"] = round(entry["kwh"], 1)
                    entry["whole"] = entry["days"] >= length  # covered by bills from the first day to the last
            months.append({"month": key, "power": month["power"], "gas": month["gas"], "length": length})
        return months

    def describe(self) -> dict[str, Any]:
        return {
            "bills": [derived(b) for b in reversed(self.bills)],
            "terms": {kind: self.terms(kind) for kind in KINDS},
            "months": self.months(),
        }


# -- reading one --------------------------------------------------------------------------

READ_INSTRUCTIONS = """You read Spanish household energy bills (facturas de luz y de gas: Iberdrola, Endesa, Naturgy,
Repsol, TotalEnergies, Holaluz, Octopus, curenergía, Comercializadora de Referencia...). Give the figures of
this one bill, as printed, in euros with the decimal point:

- kind: "power" for electricity, "gas" for natural gas, "other" for anything else.
- start, end: the billing period (periodo de facturación), as YYYY-MM-DD, both days included.
- total: the total to pay (total factura / importe total), taxes included.
- energy_cost: the energy term (término de energía / consumo, energía consumida), before taxes; for an
  electricity bill with periods P1-P3, their sum. Do not include the power term here.
- fixed_cost: the fixed terms before taxes: electricity's power term (término de potencia, P1+P2) or gas's
  fixed term (término fijo). Not the meter rent.
- taxes: every tax together (impuesto eléctrico / impuesto especial sobre la electricidad, impuesto
  especial sobre hidrocarburos, IVA or IGIC).
- other_cost: everything else (alquiler de equipos de medida, bono social, servicios, descuentos as negatives).
- kwh: the energy used in kWh (for gas, the kWh the bill converts the m³ to).
- m3: gas only, the m³ used. factor: gas only, the kWh per m³ the bill uses (factor de conversión, about 11-12).
- reading_start, reading_end: gas only, the meter's readings in m³ at the start and end of the period
  (lectura anterior / lectura actual), when printed.
- power_kw: electricity only, the power contracted (potencia contratada) in kW, the highest period.
- supplier: the company that sends the bill.
Use null for anything the bill does not show. Never guess a number. sure is false when part of the bill
is unreadable or the figures do not add up to the total; say why in note (in Spanish, one sentence)."""

_NUMBER = {"type": ["number", "null"]}
READ_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "kind": {"type": "string", "enum": ["power", "gas", "other"]},
        "start": {"type": ["string", "null"]},
        "end": {"type": ["string", "null"]},
        **{name: _NUMBER for name in (*NUMBERS, *READINGS, "power_kw")},
        "supplier": {"type": ["string", "null"]},
        "sure": {"type": "boolean"},
        "note": {"type": "string"},
    },
    "required": ["kind", "start", "end", *NUMBERS, *READINGS, "power_kw", "supplier", "sure", "note"],
    "additionalProperties": False,
}


def read_answer(raw: Any) -> dict[str, Any]:
    """The model's reading of a bill, as a draft for the owner to check: nothing is kept yet."""
    if not isinstance(raw, dict):
        return {"kind": None, "sure": False, "note": "no answer"}
    draft: dict[str, Any] = {"kind": raw.get("kind") if raw.get("kind") in KINDS else None}
    for name in ("start", "end"):
        value = str(raw.get(name) or "")
        draft[name] = value if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else None
    for name in (*NUMBERS, *READINGS, "power_kw"):
        value = raw.get(name)
        draft[name] = (
            round(float(value), 4) if isinstance(value, (int, float)) and not isinstance(value, bool) else None
        )
    draft["supplier"] = str(raw.get("supplier") or "")[:80]
    draft["sure"] = bool(raw.get("sure")) and draft["kind"] is not None
    draft["note"] = str(raw.get("note") or "")[:300]
    return draft


async def read_bill(assistant: Any, document: bytes, mime: str) -> dict[str, Any]:
    """Ask the assistant's model what a bill (a PDF or a photo) says."""
    from .ai import AssistantError

    data = f"data:{mime};base64,{base64.b64encode(document).decode()}"
    part = (
        {"type": "input_file", "filename": "factura.pdf", "file_data": data}
        if mime == "application/pdf"
        else {"type": "input_image", "image_url": data, "detail": "high"}
    )
    response = await assistant._post(  # noqa: SLF001 - the same call as the meter's photo (ai.py)
        "/responses",
        {
            "model": assistant.model,
            "instructions": READ_INSTRUCTIONS,
            "input": [{"role": "user", "content": [{"type": "input_text", "text": "Read this bill."}, part]}],
            "store": False,
            "reasoning": {"effort": "low"},
            "text": {"format": {"type": "json_schema", "name": "bill", "schema": READ_SCHEMA, "strict": True}},
        },
    )
    text = "".join(
        piece.get("text", "")
        for item in response.get("output") or []
        if item.get("type") == "message"
        for piece in item.get("content") or []
        if piece.get("type") == "output_text"
    )
    try:
        return read_answer(json.loads(text))
    except ValueError:
        raise AssistantError("the model did not answer in JSON") from None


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
        kwh = round(days * (9.8 if winter else 7.6) * (1 + 0.04 * ((back * 7) % 5 - 2)), 1)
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
) -> None:
    """/api/bills: the bills, their terms and months; adding one teaches the gas and the electricity its prices."""
    app[BILLS] = bills
    app[_HOOKS] = {"gas": gas, "spending": spending, "assistant": assistant, "zone": zone}
    if spending is not None:
        spending.bills = bills
    apply_gas(bills, gas)  # the prices of the latest gas bill, from the start
    app.router.add_get("/api/bills", _list)
    app.router.add_post("/api/bills", _add)
    app.router.add_put("/api/bills/{id}", _change)
    app.router.add_delete("/api/bills/{id}", _remove)
    if assistant is not None and assistant.enabled:
        app.router.add_post("/api/bills/read", _read)


def apply_gas(bills: Bills, gas: Any, bill: dict[str, Any] | None = None, zone: tzinfo | None = None) -> None:
    """The gas takes its prices from the latest gas bill, and the meter's readings a bill prints."""
    if gas is None:
        return
    zone = zone or ZoneInfo("UTC")
    terms = bills.terms("gas")
    # On start a price the owner typed stands; a bill added or changed since is newer, and wins.
    if terms and terms["price"] and (bill is not None or gas.price_source != "manual"):
        gas.from_bill(terms["price"], terms["fixed_per_day"], terms.get("factor"))
    if bill is None or bill["kind"] != "gas":
        return
    for name, day in (("reading_start", bill["start"]), ("reading_end", bill["end"])):
        value = bill.get(name)
        if value is None:
            continue
        # A reading of the start of the period is taken at the start of its first day, the end at the end of its last.
        moment = date.fromisoformat(day) + timedelta(days=1 if name == "reading_end" else 0)
        at = datetime(moment.year, moment.month, moment.day, tzinfo=zone).timestamp() - (
            60 if name == "reading_end" else 0
        )
        if at > time.time() or any(abs(r["at"] - at) < 86400 and abs(r["m3"] - value) < 0.01 for r in gas.readings):
            continue
        try:
            gas.add(value, at, "bill")
        except ValueError as error:  # a reading that does not fit the others is left out
            log.info("bills: the gas reading %s of %s was not kept: %s", value, day, error)


def _after_change(request: web.Request, bill: dict[str, Any] | None, kind: str | None = None) -> None:
    hooks = request.app[_HOOKS]
    if (bill or {}).get("kind", kind) == "gas":
        apply_gas(request.app[BILLS], hooks["gas"], bill, hooks["zone"]())
    if hooks["spending"] is not None:
        hooks["spending"].forget()


def _answer(request: web.Request, extra: dict[str, Any] | None = None) -> web.Response:
    return web.json_response({"ok": True, **request.app[BILLS].describe(), **(extra or {})})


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
    _after_change(request, bill)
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
    _after_change(request, bill)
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
    _after_change(request, None, kind)
    return _answer(request)


async def _read(request: web.Request) -> web.Response:
    """Read a bill's PDF or photo with the assistant's model; the page shows the figures to check, nothing is kept."""
    from .ai import AssistantError, BudgetError
    from .assistant_routes import _fail, _same_origin
    from .viewer import normalize_address

    _same_origin(request)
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
    assistant = request.app[_HOOKS]["assistant"]
    try:
        assistant.budget.take("quick", normalize_address(request.remote))
        draft = await read_bill(assistant, bytes(document), kind)
    except BudgetError as error:
        return _fail(str(error), 429)
    except AssistantError as error:
        return _fail(str(error), 502)
    draft["source"] = "pdf" if kind == "application/pdf" else "photo"
    return web.json_response({"ok": True, "draft": draft}, headers={"Cache-Control": "no-store"})
