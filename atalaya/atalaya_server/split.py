"""Shared expenses: who paid what for whom, and who owes whom. Kept in Settle Up's shape.

The household's group is stored the way Settle Up's public API stores one
(https://api.settleup.io/entities/), so its data goes both ways without a
translation table:

- the group: ``name``, ``convertedToCurrency``, ``minimizeDebts``;
- ``members/<memberId>``: ``name``, ``active``, ``defaultWeight`` (a string);
- ``transactions/<txId>``: ``type`` (``expense`` or ``transfer``; income is an
  expense with a negative amount), ``purpose``, ``category`` (an emoji),
  ``currencyCode``, ``dateTime`` (epoch milliseconds), ``timezone``
  (``+01:00``), ``whoPaid`` [{``memberId``, ``weight``}], ``items``
  [{``amount``, ``forWhom`` [{``memberId``, ``weight``}]}], ``exchangeRates``
  ({currency: "how many of currencyCode one of it is worth"}),
  ``fixedExchangeRate``. Amounts and weights are strings, as Settle Up keeps
  them, so nothing is lost to floating point on the way through.

A custom split is weights equal to the amounts, as Settle Up writes it too.
What Atalaya adds of its own (``origin``: the energy month a bill came from)
stays here and is left out of the Settle Up export.

Balances are worked out in the group's currency with Decimal, and the debts are
the fewest transfers that settle everybody (largest creditor with largest
debtor), as Settle Up does with ``minimizeDebts``.
"""

from __future__ import annotations

import asyncio
import calendar
import csv
import hashlib
import io
import json
import logging
import math
import os
import re
import secrets
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from pathlib import Path
from typing import Any

log = logging.getLogger("atalaya")

CENT = Decimal("0.01")
MAX_MEMBERS = 50
MAX_TRANSACTIONS = 20_000
MAX_AMOUNT = Decimal("10000000")
MAX_TEXT = 200
TYPES = ("expense", "transfer")
ORIGINS = ("electricity", "gas")
DEFAULT_GROUP = {"name": "Casa", "convertedToCurrency": "EUR", "minimizeDebts": True}


# The categories the AI chooses from (Settle Up's are emoji too), and what each covers, for the model.
AUTO_CATEGORIES = {
    "🛒": "supermarket, groceries, food shopping (Mercadona, Lidl, Hipercor, market, butcher, bakery)",
    "🍽️": "restaurant, bar, café, takeaway, delivery, dinner or lunch out",
    "🏠": "rent, mortgage, community fees, home insurance, furniture, things for the house",
    "💡": "electricity bill",
    "🔥": "gas bill, butane",
    "💧": "water bill",
    "📶": "internet, phone, mobile",
    "📺": "subscriptions: streaming, apps, software, smart-home services",
    "🧽": "cleaning products, cleaner, laundry, household supplies",
    "🛠️": "repairs, DIY, tools, plumber, electrician, smart-home devices and gadgets",
    "🚗": "car, fuel, parking, tolls, taxi, public transport",
    "✈️": "travel, flights, hotels, trips",
    "🎉": "leisure, outings, bowling, cinema, concerts, parties, games",
    "🎁": "gifts, presents, birthdays",
    "💊": "health, pharmacy, doctor",
    "👕": "clothes, shoes",
    "🐾": "pets",
    "📦": "anything else, or when it is unclear",
}
AUTO_BATCH = 100  # different descriptions in one call to the model
AUTO_DEBOUNCE = 1.5  # s: a few expenses saved in a row go in one call
AUTO_RETRY = 600.0  # s: after the model fails, before the backlog is tried again on its own
_AUTO_PROMPT = (
    "You sort a household's shared expenses into categories. Each line of the input is a number, a tab "
    "and what the expense was for, as the people wrote it (Spanish, Catalan or English, often a shop's "
    "name). Answer every number with the one emoji whose category fits best:\n"
    + "\n".join(f"{emoji} {what}" for emoji, what in AUTO_CATEGORIES.items())
)
_AUTO_SCHEMA = {
    "type": "object",
    "properties": {
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "n": {"type": "integer"},
                    "emoji": {"type": "string", "enum": list(AUTO_CATEGORIES)},
                },
                "required": ["n", "emoji"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["items"],
    "additionalProperties": False,
}
StructuredCall = Callable[[str, str, dict[str, Any]], Awaitable[Any]]
OWN_FIELDS = ("origin", "categoryAuto")  # Atalaya's, left out of the Settle Up export


class SplitError(ValueError):
    pass


def _decimal(value: Any, what: str) -> Decimal:
    try:
        number = Decimal(str(value).strip().replace(",", "."))
    except (InvalidOperation, ValueError):
        raise SplitError(f"{what} is not a number") from None
    if not number.is_finite() or abs(number) >= MAX_AMOUNT:
        raise SplitError(f"{what} is out of range")
    return number


def _text(value: Any, what: str, limit: int = MAX_TEXT) -> str:
    text = str(value or "").strip()
    if len(text) > limit:
        raise SplitError(f"{what} is too long")
    return text


def _plain(number: Decimal, cents: bool = True) -> str:
    """A Decimal as Settle Up writes it, "12.5": no exponent or trailing zeros; amounts to the cent."""
    if cents:
        number = number.quantize(CENT, ROUND_HALF_UP)
    text = format(number.normalize(), "f")
    return "0" if text in ("-0", "0") else text


def _id() -> str:
    return secrets.token_hex(6)


def _shares(total: Decimal, weights: list[tuple[str, Decimal]]) -> dict[str, Decimal]:
    """Split total by the weights; the cents left over by rounding go to the first ones, so it adds up."""
    weight = sum(w for _, w in weights)
    if weight <= 0:
        raise SplitError("the weights add up to nothing")
    shares = {member: (total * w / weight).quantize(CENT, ROUND_HALF_UP) for member, w in weights}
    left = total.quantize(CENT, ROUND_HALF_UP) - sum(shares.values())
    step = CENT if left > 0 else -CENT
    for member, _ in weights:
        if left == 0:
            break
        shares[member] += step
        left -= step
    return shares


@dataclass
class Split:
    path: Path | None
    group: dict[str, Any] = field(default_factory=lambda: dict(DEFAULT_GROUP))
    members: dict[str, dict[str, Any]] = field(default_factory=dict)
    transactions: dict[str, dict[str, Any]] = field(default_factory=dict)
    categories: dict[str, str] = field(default_factory=dict)  # Settle Up's groupCategories: emoji → name
    on_change: Callable[[], None] | None = None
    ai: StructuredCall | None = None  # the cheap model, to give expenses without a category one (categorize)
    _wake: asyncio.Event | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            data = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.warning("split: could not read %s: %s", self.path, error)
            return
        self.group = {**DEFAULT_GROUP, **(data.get("group") or {})}
        self.members = dict(data.get("members") or {})
        self.transactions = dict(data.get("transactions") or {})
        self.categories = dict(data.get("groupCategories") or {})

    # -- keeping it ------------------------------------------------------------------------

    def _data(self) -> dict[str, Any]:
        return {
            "group": self.group,
            "members": self.members,
            "transactions": self.transactions,
            "groupCategories": self.categories,
        }

    def _save(self) -> None:
        if self.path is not None:
            temporary = self.path.with_suffix(".tmp")
            try:
                temporary.write_text(json.dumps(self._data(), indent=1, ensure_ascii=False))
                os.chmod(temporary, 0o600)
                temporary.replace(self.path)
            except OSError as error:
                log.warning("split: could not write %s: %s", self.path, error)
        if self.on_change is not None:
            self.on_change()

    @property
    def currency(self) -> str:
        return str(self.group.get("convertedToCurrency") or "EUR")

    # -- the group and its members ------------------------------------------------------------

    def configure(self, values: dict[str, Any]) -> None:
        if "name" in values:
            name = _text(values["name"], "the group's name", 60)
            if not name:
                raise SplitError("the group needs a name")
            self.group["name"] = name
        if "currency" in values:
            code = _text(values["currency"], "the currency", 3).upper()
            if len(code) != 3 or not code.isalpha():
                raise SplitError("a currency is a three-letter code, such as EUR")
            self.group["convertedToCurrency"] = code
        self._save()

    def put_member(self, member_id: str | None, values: dict[str, Any]) -> dict[str, Any]:
        """Add a member (no id) or change one: name, active, defaultWeight."""
        if member_id is None:
            if len(self.members) >= MAX_MEMBERS:
                raise SplitError("too many members")
            member_id = _id()
            current: dict[str, Any] = {"active": True, "defaultWeight": "1"}
        elif member_id in self.members:
            current = dict(self.members[member_id])
        else:
            raise SplitError("no such member")
        if "name" in values or "name" not in current:
            name = _text(values.get("name"), "a name", 60)
            if not name:
                raise SplitError("a member needs a name")
            if any(m["name"].casefold() == name.casefold() for i, m in self.members.items() if i != member_id):
                raise SplitError(f"there is already somebody called {name}")
            current["name"] = name
        if "active" in values:
            current["active"] = bool(values["active"])
        if "defaultWeight" in values:
            weight = _decimal(values["defaultWeight"], "a weight")
            if weight < 0:
                raise SplitError("a weight cannot be negative")
            current["defaultWeight"] = _plain(weight, cents=False)
        self.members[member_id] = current
        self._save()
        return {"id": member_id, **current}

    def remove_member(self, member_id: str) -> None:
        """Only somebody no transaction mentions: otherwise they are made inactive, as in Settle Up."""
        if member_id not in self.members:
            raise SplitError("no such member")
        if any(member_id in _mentioned(tx) for tx in self.transactions.values()):
            raise SplitError("they appear in some expenses: make them inactive instead")
        del self.members[member_id]
        self._save()

    # -- transactions ---------------------------------------------------------------------------

    def _check(self, values: dict[str, Any], now: float) -> dict[str, Any]:
        """A transaction in Settle Up's shape, from what the page or an import sends."""
        kind = values.get("type") or "expense"
        if kind not in TYPES:
            raise SplitError("a transaction is an expense or a transfer")

        def parties(raw: Any, what: str) -> list[dict[str, str]]:
            if not isinstance(raw, list) or not raw:
                raise SplitError(f"{what}: nobody")
            out = []
            for entry in raw:
                member = str((entry or {}).get("memberId") or "")
                if member not in self.members:
                    raise SplitError(f"{what}: unknown member {member or '?'}")
                weight = _decimal(entry.get("weight", "1"), "a weight")
                if weight < 0:
                    raise SplitError("a weight cannot be negative")
                out.append({"memberId": member, "weight": _plain(weight, cents=False)})
            if sum(Decimal(p["weight"]) for p in out) <= 0:
                raise SplitError(f"{what}: the weights add up to nothing")
            return out

        items = values.get("items")
        if not isinstance(items, list) or not items:
            raise SplitError("a transaction needs an amount")
        clean_items = []
        for item in items:
            amount = _decimal((item or {}).get("amount"), "the amount")
            clean_items.append({"amount": _plain(amount), "forWhom": parties(item.get("forWhom"), "for whom")})
        total = sum(Decimal(i["amount"]) for i in clean_items)
        if total == 0:
            raise SplitError("the amount is zero")
        if kind == "transfer" and total < 0:
            raise SplitError("a transfer is a positive amount")

        code = _text(values.get("currencyCode") or self.currency, "the currency", 3).upper()
        rates = {}
        for currency, rate in (values.get("exchangeRates") or {}).items():
            value = _decimal(rate, "an exchange rate")
            if value <= 0:
                raise SplitError("an exchange rate must be positive")
            rates[str(currency).upper()[:3]] = _plain(value, cents=False)
        if code != self.currency and self.currency not in rates:
            raise SplitError(f"an amount in {code} needs its rate to {self.currency}")

        try:
            when = int(values.get("dateTime") or now * 1000)
        except (TypeError, ValueError):
            raise SplitError("the date is not a time") from None
        if not 0 < when <= (now + 400 * 86400) * 1000:
            raise SplitError("the date is out of range")

        tx: dict[str, Any] = {
            "type": kind,
            "purpose": _text(values.get("purpose"), "the description"),
            "category": _text(values.get("category"), "the category", 16),
            "currencyCode": code,
            "dateTime": when,
            "timezone": _text(values.get("timezone") or "+00:00", "the time zone", 6),
            "whoPaid": parties(values.get("whoPaid"), "who paid"),
            "items": clean_items,
            "exchangeRates": rates,
            "fixedExchangeRate": bool(values.get("fixedExchangeRate")),
        }
        for optional in ("receiptUrl", "entryMode", "templateId"):
            if values.get(optional):
                tx[optional] = _text(values[optional], optional, 500)
        origin = values.get("origin")
        if (
            isinstance(origin, dict)
            and origin.get("kind") in ORIGINS
            and str(origin.get("month", ""))[:7].count("-") == 1
        ):
            tx["origin"] = {"kind": origin["kind"], "month": str(origin["month"])[:7]}
        return tx

    def put_transaction(self, tx_id: str | None, values: dict[str, Any], now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        if tx_id is not None and tx_id not in self.transactions:
            raise SplitError("no such transaction")
        if tx_id is None and len(self.transactions) >= MAX_TRANSACTIONS:
            raise SplitError("too many transactions")
        tx = self._check(values, now)
        before = self.transactions.get(tx_id) if tx_id is not None else None
        if before is not None and tx["type"] == "expense" and tx["category"] == before.get("category"):
            # The icon is the AI's to choose: a new description gets a new one; the same keeps its mark.
            if _folded(tx["purpose"]) != _folded(before.get("purpose") or ""):
                tx["category"] = ""
            elif before.get("categoryAuto"):
                tx["categoryAuto"] = True
        tx_id = tx_id or _id()
        self.transactions[tx_id] = tx
        self._save()
        if tx["type"] == "expense" and not tx["category"]:
            self.wake()
        return {"id": tx_id, **tx}

    def remove_transaction(self, tx_id: str) -> None:
        if self.transactions.pop(tx_id, None) is None:
            raise SplitError("no such transaction")
        self._save()

    # -- money ------------------------------------------------------------------------------------

    def _in_group(self, tx: dict[str, Any], amount: Decimal) -> Decimal:
        """An amount of the transaction in the group's currency (Settle Up: 1 of the group's = rate of the tx's)."""
        if tx.get("currencyCode", self.currency) == self.currency:
            return amount
        return amount / Decimal(tx["exchangeRates"][self.currency])

    def effects(self, tx: dict[str, Any]) -> dict[str, Decimal]:
        """What a transaction does to each member's balance, in the group's currency: paid minus owed."""
        total = self._in_group(tx, sum(Decimal(item["amount"]) for item in tx["items"]))
        net: dict[str, Decimal] = {}
        for member, share in _shares(total, [(p["memberId"], Decimal(p["weight"])) for p in tx["whoPaid"]]).items():
            net[member] = net.get(member, Decimal(0)) + share
        for item in tx["items"]:
            amount = self._in_group(tx, Decimal(item["amount"]))
            for member, share in _shares(
                amount, [(p["memberId"], Decimal(p["weight"])) for p in item["forWhom"]]
            ).items():
                net[member] = net.get(member, Decimal(0)) - share
        return net

    def balances(self) -> dict[str, Decimal]:
        balance = {member: Decimal(0) for member in self.members}
        for tx in self.transactions.values():
            for member, value in self.effects(tx).items():
                balance[member] = balance.get(member, Decimal(0)) + value
        return balance

    def debts(self) -> list[dict[str, str]]:
        """The fewest transfers that leave everybody at zero: {from, to, amount}, as Settle Up's /debts."""
        balance = self.balances()
        owed = sorted(([v, m] for m, v in balance.items() if v >= CENT), reverse=True)
        owing = sorted(([-v, m] for m, v in balance.items() if v <= -CENT), reverse=True)
        out = []
        while owed and owing:
            owed.sort(reverse=True)
            owing.sort(reverse=True)
            amount = min(owed[0][0], owing[0][0])
            out.append({"from": owing[0][1], "to": owed[0][1], "amount": _plain(amount.quantize(CENT))})
            owed[0][0] -= amount
            owing[0][0] -= amount
            owed = [entry for entry in owed if entry[0] >= CENT]
            owing = [entry for entry in owing if entry[0] >= CENT]
        return out

    def describe(self) -> dict[str, Any]:
        balance = self.balances()
        return {
            "group": self.group,
            "currency": self.currency,
            "members": [
                {"id": i, **m, "balance": _plain(balance.get(i, Decimal(0)).quantize(CENT))}
                for i, m in self.members.items()
            ],
            "transactions": sorted(
                ({"id": i, **tx} for i, tx in self.transactions.items()), key=lambda tx: tx["dateTime"], reverse=True
            ),
            "debts": self.debts(),
            "categories": self.categories,
            "ai": self.ai is not None,
        }

    # -- the categories the AI gives, after the expense is kept ----------------------------------------

    def wake(self) -> None:
        """Expenses without a category are waiting: the categorizer gets to them in a moment."""
        if self._wake is not None:
            self._wake.set()

    def uncategorized(self) -> dict[str, list[str]]:
        """Expenses without a category, by what they were for (folded): {description: [tx ids]}."""
        waiting: dict[str, list[str]] = {}
        for tx_id, tx in self.transactions.items():
            if tx["type"] == "expense" and not tx.get("category"):
                waiting.setdefault(_folded(tx.get("purpose") or ""), []).append(tx_id)
        return waiting

    def _set_auto(self, tx_ids: list[str], emoji: str) -> int:
        done = 0
        for tx_id in tx_ids:
            tx = self.transactions.get(tx_id)
            if tx is not None and not tx.get("category"):  # a person may have chosen one meanwhile
                tx["category"] = emoji
                tx["categoryAuto"] = True
                done += 1
        return done

    async def categorize(self) -> int:
        """Give a category to one batch of expenses that have none; how many got one (0: nothing left).

        What a person already chose for the same description is used first, and needs no model;
        an expense with no description is "📦". The rest go to the model, one line per description.
        """
        waiting = self.uncategorized()
        if not waiting:
            return 0
        # A person's choice for a description wins; the AI's own earlier one saves asking again.
        known: dict[str, str] = {}
        guessed: dict[str, str] = {}
        for tx in self.transactions.values():
            if tx.get("category") and tx["type"] == "expense":
                into = guessed if tx.get("categoryAuto") else known
                into.setdefault(_folded(tx.get("purpose") or ""), _first_emoji(tx["category"]))
        known = {**guessed, **known}
        done = 0
        for purpose in list(waiting):
            emoji = "📦" if not purpose else known.get(purpose)
            if emoji:
                done += self._set_auto(waiting.pop(purpose), emoji)
        if waiting and self.ai is not None:
            batch = list(waiting)[:AUTO_BATCH]
            originals = {p: self.transactions[waiting[p][0]].get("purpose", "")[:80] for p in batch}
            text = "\n".join(f"{n}\t{originals[p]}" for n, p in enumerate(batch))
            answer = await self.ai(_AUTO_PROMPT, text, _AUTO_SCHEMA)
            chosen = {item.get("n"): item.get("emoji") for item in (answer or {}).get("items") or []}
            for n, purpose in enumerate(batch):
                emoji = chosen.get(n)
                done += self._set_auto(waiting[purpose], emoji if emoji in AUTO_CATEGORIES else "📦")
        if done:
            self._save()
            log.info("split: %d expenses got a category on their own", done)
        return done

    async def categorize_forever(self) -> None:
        """Run while the app does: whenever expenses without a category appear, and once at the start."""
        self._wake = asyncio.Event()
        self._wake.set()
        while True:
            await self._wake.wait()
            await asyncio.sleep(AUTO_DEBOUNCE)
            self._wake.clear()
            try:
                while await self.categorize():
                    await asyncio.sleep(0)
            except Exception as error:  # noqa: BLE001 - the model or the network: try again later
                log.warning("split: the categories could not be chosen (%s)", error)
                await asyncio.sleep(AUTO_RETRY)
                self._wake.set()

    # -- Settle Up and spreadsheets ------------------------------------------------------------------

    def export_settleup(self) -> dict[str, Any]:
        """The group as Settle Up's database holds it, one key per path under the group's id."""
        return {
            "format": "settleup",
            "version": 1,
            "exportedAt": int(time.time() * 1000),
            "group": self.group,
            "members": self.members,
            "transactions": {
                i: {k: v for k, v in tx.items() if k not in OWN_FIELDS} for i, tx in self.transactions.items()
            },
            "groupCategories": self.categories,
            "debts": self.debts(),
        }

    def import_settleup(self, data: dict[str, Any], now: float | None = None) -> dict[str, int]:
        """Take a Settle Up group (this export, or its database's members/transactions for one group).

        Members and transactions are matched by id, so importing the same file twice changes nothing;
        everything is checked first, and nothing is kept if any of it is wrong.
        """
        now = time.time() if now is None else now
        members = data.get("members")
        transactions = data.get("transactions")
        if not isinstance(members, dict) or not isinstance(transactions, dict):
            raise SplitError("this is not a Settle Up group: it needs members and transactions")
        before = (dict(self.members), dict(self.transactions), dict(self.group), dict(self.categories))
        try:
            for member_id, member in members.items():
                if not isinstance(member, dict) or not str(member.get("name") or "").strip():
                    raise SplitError(f"member {member_id} has no name")
                self.members[str(member_id)] = {
                    "name": _text(member["name"], "a name", 60),
                    "active": bool(member.get("active", True)),
                    "defaultWeight": _plain(_decimal(member.get("defaultWeight", "1"), "a weight"), cents=False),
                }
            if len(self.members) > MAX_MEMBERS:
                raise SplitError("too many members")
            group = data.get("group") or {}
            if group.get("convertedToCurrency"):
                self.group["convertedToCurrency"] = str(group["convertedToCurrency"]).upper()[:3]
            if group.get("name"):
                self.group["name"] = _text(group["name"], "the group's name", 60)
            added = 0
            for tx_id, tx in transactions.items():
                if not isinstance(tx, dict):
                    raise SplitError(f"transaction {tx_id} is not an object")
                try:
                    checked = self._check(tx, now)
                except SplitError as error:
                    raise SplitError(f"transaction {tx_id} ({tx.get('purpose') or '?'}): {error}") from None
                added += str(tx_id) not in self.transactions
                self.transactions[str(tx_id)] = checked
            if len(self.transactions) > MAX_TRANSACTIONS:
                raise SplitError("too many transactions")
            for emoji, name in (data.get("groupCategories") or {}).items():
                self.categories[_text(emoji, "a category", 16)] = _text(name, "a category's name", 60)
        except SplitError:
            self.members, self.transactions, self.group, self.categories = before
            raise
        self._save()
        self.wake()
        return {"members": len(members), "transactions": len(transactions), "new": added}

    def export_csv(self) -> str:
        """One row per transaction, a column per member with what it did to their balance: sums in a spreadsheet."""
        names = {i: m["name"] for i, m in self.members.items()}
        order = list(self.members)
        out = io.StringIO()
        writer = csv.writer(out)
        writer.writerow(
            [
                "Date",
                "Type",
                "Purpose",
                "Category",
                "Amount",
                "Currency",
                "Who paid",
                "For whom",
                "Split",
                "Id",
                *[names[i] for i in order],
            ]
        )
        for tx_id, tx in sorted(self.transactions.items(), key=lambda pair: pair[1]["dateTime"]):
            when = time.strftime("%Y-%m-%d %H:%M", time.gmtime(tx["dateTime"] / 1000 + _offset(tx.get("timezone"))))
            total = sum(Decimal(item["amount"]) for item in tx["items"])
            for_whom = [p for item in tx["items"] for p in item["forWhom"]]
            effects = self.effects(tx)
            writer.writerow(
                [
                    when,
                    tx["type"],
                    tx["purpose"],
                    tx.get("category", ""),
                    _plain(total.quantize(CENT)),
                    tx.get("currencyCode", self.currency),
                    ";".join(names.get(p["memberId"], p["memberId"]) for p in tx["whoPaid"]),
                    ";".join(names.get(p["memberId"], p["memberId"]) for p in for_whom),
                    ";".join(p["weight"] for p in for_whom),
                    tx_id,
                    *[_plain(effects.get(i, Decimal(0)).quantize(CENT)) for i in order],
                ]
            )
        return out.getvalue()

    def import_csv(self, text: str, utc_offset_minutes: int = 0, now: float | None = None) -> dict[str, int]:
        """Take a spreadsheet of transactions: this one's own export, or Settle Up's, or one written by hand.

        The columns are found by their names, in English or Spanish (CSV_COLUMNS); a row needs an amount,
        who paid and for whom. Names become members (matched to the ones there are, ignoring case). With
        no split the amount is shared equally; a split is one weight or amount per person, as Settle Up
        writes it. Dates without a zone are the browser's (utc_offset_minutes). A row's id is its Id
        column, or made from its content, so importing the same file twice adds nothing.
        """
        now = time.time() if now is None else now
        text = text.lstrip("\ufeff")
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t")
        except csv.Error:
            dialect = csv.excel
        rows = [row for row in csv.reader(io.StringIO(text), dialect) if any(cell.strip() for cell in row)]
        if not rows:
            raise SplitError("the spreadsheet is empty")
        header = [_folded(cell) for cell in rows[0]]
        column = {}
        for key, names in CSV_COLUMNS.items():
            for i, name in enumerate(header):
                if name in names and key not in column:
                    column[key] = i
        missing = [key for key in ("amount", "who_paid", "for_whom") if key not in column]
        if missing:
            raise SplitError(
                f"columns not recognised (found: {', '.join(rows[0])}); it needs an amount, who paid and for whom"
            )
        zone = _zone(utc_offset_minutes)
        names = {m["name"].casefold(): i for i, m in self.members.items()}
        members = {i: dict(m) for i, m in self.members.items()}

        def member(name: str) -> str:
            key = name.strip().casefold()
            if key not in names:
                # The id comes from the name in the file, so the same file finds the same member again,
                # and keeps the name they were given here since ("Aitor Iraola" renamed "Aitor").
                new_id = "csv-" + hashlib.sha256(key.encode()).hexdigest()[:10]
                names[key] = new_id
                members.setdefault(new_id, {"name": name.strip()[:60], "active": True, "defaultWeight": "1"})
            return names[key]

        def cell(row: list[str], key: str) -> str:
            i = column.get(key)
            return row[i].strip() if i is not None and i < len(row) else ""

        transactions = {}
        for number, row in enumerate(rows[1:], start=2):
            where = f"row {number}"
            payers = _names(cell(row, "who_paid"), dialect.delimiter)
            for_whom = _names(cell(row, "for_whom"), dialect.delimiter)
            if not cell(row, "amount") and not payers:
                continue  # a total or a note at the end
            if not payers or not for_whom:
                raise SplitError(f"{where}: it needs who paid and for whom")
            try:
                amount = _decimal(_number(cell(row, "amount")), "the amount")
            except SplitError as error:
                raise SplitError(f"{where}: {error}") from None
            split = [part for part in re.split(r"[;|]", cell(row, "split")) if part.strip()]
            if split and len(split) != len(for_whom):
                raise SplitError(f"{where}: {len(for_whom)} people but {len(split)} parts in the split")
            weights = [_number(part) for part in split] if split else ["1"] * len(for_whom)
            kind = "transfer" if _folded(cell(row, "type")) in TRANSFER_WORDS else "expense"
            currency = (cell(row, "currency") or self.currency).upper()[:3]
            rates = {}
            if currency != self.currency and cell(row, "rate"):
                rates[self.currency] = _number(cell(row, "rate"))
            when = _parse_date(cell(row, "date"), zone, where) if cell(row, "date") else int(now * 1000)
            tx = {
                "type": kind,
                "purpose": cell(row, "purpose"),
                "category": cell(row, "category")[:16],
                "currencyCode": currency,
                "dateTime": when,
                "timezone": zone,
                "whoPaid": [{"memberId": member(name), "weight": "1"} for name in payers],
                "items": [
                    {
                        "amount": str(amount),
                        "forWhom": [
                            {"memberId": member(n), "weight": w} for n, w in zip(for_whom, weights, strict=True)
                        ],
                    }
                ],
                "exchangeRates": rates,
                "fixedExchangeRate": bool(rates),
            }
            digest = hashlib.sha256(json.dumps(tx, sort_keys=True).encode()).hexdigest()[:12]
            tx_id = cell(row, "id") or f"csv-{digest}"
            transactions[tx_id] = tx
        if not transactions:
            raise SplitError("the spreadsheet has no transactions")
        return self.import_settleup({"members": members, "transactions": transactions}, now=now)


# Column names a spreadsheet may use, folded (lower case, no accents or punctuation).
CSV_COLUMNS = {
    "date": {
        "date",
        "date time",
        "date and time",
        "datetime",
        "time",
        "when",
        "fecha",
        "fecha y hora",
        "fecha hora",
        "cuando",
    },
    "type": {"type", "tipo", "kind"},
    "purpose": {"purpose", "description", "what for", "title", "note", "notes"}
    | {"concepto", "descripcion", "titulo", "motivo", "nota"},
    "category": {"category", "categoria"},
    "amount": {"amount", "importe", "cantidad", "total", "cost", "coste", "precio", "price", "monto"},
    "currency": {"currency", "currency code", "moneda", "divisa"},
    "who_paid": {"who paid", "paid by", "payer", "payers", "quien pago", "pagado por", "pago", "pagador"},
    "for_whom": {"for whom", "for", "beneficiaries", "participants"}
    | {"para quien", "para", "beneficiarios", "participantes"},
    "split": {"split", "split amounts", "split weights", "weights", "shares"}
    | {"reparto", "importes", "pesos", "partes"},
    "rate": {"exchange rate", "rate", "tipo de cambio", "cambio"},
    "id": {"id", "transaction id", "txid"},
}
TRANSFER_WORDS = {"transfer", "payment", "settlement", "settle up", "reimbursement"} | {
    "transferencia",
    "pago",
    "reembolso",
}
DATE_FORMATS = (
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%dT%H:%M",
    "%Y-%m-%d",
    "%d/%m/%Y %H:%M:%S",
    "%d/%m/%Y %H:%M",
    "%d/%m/%Y",
    "%d/%m/%y",
    "%d.%m.%Y %H:%M",
    "%d.%m.%Y",
    "%d-%m-%Y %H:%M",
    "%d-%m-%Y",
)


def _folded(text: str) -> str:
    plain = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode().lower()
    return " ".join(re.sub(r"[^a-z0-9]+", " ", plain).split())


def _first_emoji(text: str) -> str:
    """ "🍲 Food" (Settle Up's own category with its name) as "🍲"."""
    return (text or "").split(" ")[0]


def _names(text: str, delimiter: str) -> list[str]:
    """People in one cell: "Ana;Leo", or "Ana, Leo" when the columns are not split by commas."""
    separators = r"[;|]" if delimiter == "," else r"[;|,]"
    return [name.strip() for name in re.split(separators, text) if name.strip()]


def _number(text: str) -> str:
    """ "1.234,56 €", "1,234.56" or "-12,5" as "1234.56", "-12.5"."""
    cleaned = re.sub(r"[^\d,.\-]", "", text)
    if "," in cleaned and "." in cleaned:
        decimal = "," if cleaned.rfind(",") > cleaned.rfind(".") else "."
        cleaned = cleaned.replace("." if decimal == "," else ",", "").replace(",", ".")
    elif cleaned.count(",") == 1:
        cleaned = cleaned.replace(",", ".")
    elif cleaned.count(".") > 1 or cleaned.count(",") > 1:
        cleaned = cleaned.replace(",", "").replace(".", "")
    return cleaned or text


def _zone(utc_offset_minutes: int) -> str:
    minutes = max(-14 * 60, min(14 * 60, int(utc_offset_minutes)))
    sign = "-" if minutes < 0 else "+"
    return f"{sign}{abs(minutes) // 60:02d}:{abs(minutes) % 60:02d}"


def _parse_date(text: str, zone: str, where: str) -> int:
    """Milliseconds, from a date in one of DATE_FORMATS (day before month) or epoch ms/s."""
    if re.fullmatch(r"\d{10}(\d{3})?", text):
        return int(text) * (1 if len(text) == 13 else 1000)
    trimmed = re.sub(r"(\.\d+)?(Z|[+-]\d\d:?\d\d)$", "", text.strip())
    for pattern in DATE_FORMATS:
        try:
            parsed = datetime.strptime(trimmed, pattern)
        except ValueError:
            continue
        return int((calendar.timegm(parsed.timetuple()) - _offset(zone)) * 1000)
    raise SplitError(f"{where}: the date {text!r} is not one I can read (2026-11-30 or 30/11/2026)")


def _offset(zone: Any) -> int:
    """Seconds east of UTC from Settle Up's "+01:00"; 0 when it is missing or odd."""
    text = str(zone or "")
    if len(text) != 6 or text[0] not in "+-" or text[3] != ":" or not (text[1:3] + text[4:]).isdigit():
        return 0
    seconds = int(text[1:3]) * 3600 + int(text[4:]) * 60
    return -seconds if text[0] == "-" else seconds


def _mentioned(tx: dict[str, Any]) -> set[str]:
    return {p["memberId"] for p in tx["whoPaid"]} | {p["memberId"] for item in tx["items"] for p in item["forWhom"]}


def demo_split(now: float | None = None) -> Split:
    """The demo house's flatmates and a month of their shared bills."""
    now = time.time() if now is None else now
    split = Split(None)
    split.members = {
        "ana": {"name": "Ana", "active": True, "defaultWeight": "1"},
        "leo": {"name": "Leo", "active": True, "defaultWeight": "1"},
        "eva": {"name": "Eva", "active": True, "defaultWeight": "1"},
    }
    day = 86400 * 1000
    at = int(now * 1000)
    everyone = [{"memberId": m, "weight": "1"} for m in split.members]

    def expense(tx_id: str, days: int, purpose: str, category: str, amount: str, payer: str, **extra: Any) -> None:
        split.transactions[tx_id] = {
            "type": "expense",
            "purpose": purpose,
            "category": category,
            "currencyCode": "EUR",
            "dateTime": at - days * day,
            "timezone": "+01:00",
            "whoPaid": [{"memberId": payer, "weight": "1"}],
            "items": [{"amount": amount, "forWhom": everyone}],
            "exchangeRates": {},
            "fixedExchangeRate": False,
            **extra,
        }

    expense("d1", 26, "Alquiler", "🏠", "1350", "ana")
    expense("d2", 19, "Compra semanal", "🛒", "86.40", "leo")
    expense("d3", 12, "Internet", "📶", "35", "eva")
    expense("d4", 5, "Compra semanal", "🛒", "92.15", "ana")
    expense("d6", 1, "Cena de cumpleaños", "🍽️", "64.80", "eva")
    expense("d7", 0, "Ferretería: tacos y una broca", "", "18.40", "leo")  # the AI gives it a category
    # A year and a half before that, for the year's charts: the same bills every month, a little
    # dearer in winter, and now and then a dinner, a trip or a repair. Paid in turns.
    people = list(split.members)
    extras = [
        ("Cena en el japonés", "🍽️", 58),
        ("Escapada a la playa", "✈️", 240),
        ("Fontanero", "🛠️", 95),
        ("Productos de limpieza", "🧽", 24),
        ("Regalo para Marta", "🎁", 45),
        ("Cine y palomitas", "🎉", 33),
    ]
    for month in range(1, 19):
        days = 31 + month * 30
        winter = 1 + 0.35 * max(0.0, math.cos((month + 1) * math.pi / 6))
        payer = people[month % 3]
        expense(f"h{month}a", days, "Alquiler", "🏠", "1350", people[(month + 1) % 3])
        expense(f"h{month}b", days - 6, "Luz", "💡", f"{48 * winter:.2f}", payer)
        expense(f"h{month}c", days - 9, "Gas", "🔥", f"{22 * winter * winter:.2f}", people[(month + 2) % 3])
        expense(f"h{month}d", days - 12, "Internet", "📶", "35", "eva")
        for week in range(3):
            expense(
                f"h{month}e{week}",
                days - 3 - week * 9,
                "Compra semanal",
                "🛒",
                f"{78 + (month * 7 + week * 13) % 31}.{month % 9}0",
                people[(month + week) % 3],
            )
        name, emoji, amount = extras[month % len(extras)]
        expense(f"h{month}f", days - 15, name, emoji, str(amount + month % 4 * 5), payer)
    split.transactions["d5"] = {
        "type": "transfer",
        "purpose": "",
        "category": "",
        "currencyCode": "EUR",
        "dateTime": at - 2 * day,
        "timezone": "+01:00",
        "whoPaid": [{"memberId": "leo", "weight": "1"}],
        "items": [{"amount": "300", "forWhom": [{"memberId": "ana", "weight": "1"}]}],
        "exchangeRates": {},
        "fixedExchangeRate": False,
    }
    return split
