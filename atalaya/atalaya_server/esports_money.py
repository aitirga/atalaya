"""The prizes of the tournaments, all of them in US dollars.

The AI is asked for them in dollars, which is how Liquipedia publishes them. What still comes in another currency, or
was kept before, is turned into dollars here: a prize is a round figure («150.000 $», «1,5 M$»), so the rates below, the
European Central Bank's of one day, are close enough and nothing has to be asked for.
"""

from __future__ import annotations

import re

# Units of each currency to the euro: ECB reference rates of 2026-12-24.
_TO_EURO = {
    **{"EUR": 1.0, "USD": 1.0695, "GBP": 0.83718, "CHF": 0.9249, "SEK": 11.238, "DKK": 7.4748, "NOK": 10.664},
    **{"PLN": 4.4243, "CZK": 24.493, "TRY": 55.1905, "BRL": 6.0418, "AUD": 1.6412, "CAD": 1.5362, "CNY": 7.1433},
    **{"KRW": 1427.52, "JPY": 173.21, "INR": 99.3505, "SGD": 1.3894},
}
_NAMES = {
    **{"$": "USD", "us$": "USD", "u$s": "USD", "usd$": "USD", "dólares": "USD", "dolares": "USD", "dollars": "USD"},
    **{"€": "EUR", "euros": "EUR", "euro": "EUR", "£": "GBP", "libras": "GBP", "pounds": "GBP", "₩": "KRW"},
    **{"won": "KRW", "rmb": "CNY", "cn¥": "CNY", "yuan": "CNY", "yuanes": "CNY", "yen": "JPY", "yenes": "JPY"},
    **{"r$": "BRL", "a$": "AUD", "au$": "AUD", "c$": "CAD", "ca$": "CAD", "₺": "TRY", "zł": "PLN", "₹": "INR"},
    **{code.lower(): code for code in _TO_EURO},
}
_TIMES = {
    **{"": 1, "k": 1e3, "mil": 1e3, "thousand": 1e3, "m": 1e6, "mm": 1e6, "mill": 1e6, "millón": 1e6, "millon": 1e6},
    **{"millones": 1e6, "million": 1e6, "b": 1e9, "bn": 1e9, "billion": 1e9},
}


def to_euro(amount: float, currency: str) -> float | None:
    """An amount in euros at the rates above, None for a currency they do not have."""
    rate = _TO_EURO.get(currency.strip().upper())
    return amount / rate if rate else None


def _either(words: dict[str, object]) -> str:
    return "|".join(re.escape(word) for word in sorted(words, key=len, reverse=True) if word)


_PRIZE = re.compile(
    rf"[~≈]?\s*(?P<before>{_either(_NAMES)})?\s*(?P<number>\d[\d.,'\s]*?)\s*(?P<times>{_either(_TIMES)})?\.?"
    rf"\s*(?:de\s+)?(?P<after>{_either(_NAMES)})?(?:\s+(?:base|total|en total|in total|aprox\.?|approx\.?))?",
    re.IGNORECASE,
)


def _number(text: str, times: float) -> float | None:
    """«1.250.000», «1,250,000» and «1,5»: a mark followed by three figures parts thousands, but not in «1.125 M»."""
    text = re.sub(r"['\s]", "", text)
    if re.fullmatch(r"\d{1,3}(?:([.,])\d{3})(?:\1\d{3})*", text) and (
        times < 1e6 or len(re.findall(r"[.,]", text)) > 1
    ):
        return float(re.sub(r"[.,]", "", text))
    text = re.sub(r"[.,](?=.*[.,])", "", text).replace(",", ".")
    try:
        return float(text)
    except ValueError:
        return None


def in_dollars(prize: str | None, english: bool = False) -> str | None:
    """A prize in dollars and in a few characters; as it came when it is not understood or names no currency."""
    found = _PRIZE.fullmatch(prize.strip()) if prize else None
    names = {(found[side] or "").lower() for side in ("before", "after")} - {""} if found else set()
    codes = {_NAMES[name] for name in names}
    if "$" in names and len(codes) == 2:  # «$100K AUD»
        codes.discard("USD")
    if found is None or len(codes) != 1:
        return prize
    times = _TIMES[(found["times"] or "").lower()]
    number = _number(found["number"], times)
    if number is None:
        return prize
    currency = codes.pop()
    amount = number * times
    if currency != "USD":
        amount = float(
            f"{amount / _TO_EURO[currency] * _TO_EURO['USD']:.2g}"
        )  # turned into dollars, it is a round figure
    if amount >= 1e6:
        said = f"{amount / 1e6:.2f}".rstrip("0").rstrip(".")
        return f"{said if english else said.replace('.', ',')} M$"
    said = f"{amount:,.0f}"
    return f"{said if english else said.replace(',', '.')} $"


def dollars(prize: str | None) -> float:
    """How much a prize is, in dollars, to put one before another; 0 when it is not known."""
    found = re.fullmatch(r"([\d.,]+) (M?)\$", in_dollars(prize, english=True) or "")
    return float(found[1].replace(",", "")) * (1e6 if found[2] else 1) if found else 0.0


def with_dollars(kept: object, english: bool = False) -> object:
    """The same for every `prize` of what was kept before."""
    if isinstance(kept, dict):
        return {
            key: in_dollars(value, english)
            if key == "prize" and isinstance(value, str)
            else with_dollars(value, english)
            for key, value in kept.items()
        }
    return [with_dollars(one, english) for one in kept] if isinstance(kept, list) else kept
