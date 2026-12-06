"""The shopping list, kept by Atalaya itself and fed from everywhere.

Items arrive from the page, the assistant (chat and voice), MCP clients and
Siri, through a shortcut that posts what was said to /api/shopping/siri, and Alexa (alexa_list.py). Free
text ("dos litros de leche, pan y algo de fruta") becomes items with a name, a
quantity, an aisle and an emoji: with a cheap model when there is an OpenAI key
(`quick_model`, gpt-6-luna by default), with a keyword table otherwise. Whatever
the model says about a product is remembered, and a person's correction always
wins, so the same product lands in the same aisle every time.

Ticking an item off records the purchase. From those dates the list learns how
often each thing runs out (the median gap between purchases) and suggests it
again when it is about due; a product can also be given a period by hand. With
`shopping_notify` set, the same suggestions go to the phones once a day.

Everything lives in one JSON file in the app's data folder, which Home
Assistant includes in its backups.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import secrets
import statistics
import time
import unicodedata
from collections.abc import Awaitable, Callable
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any

from .hub import log

# The aisles, in the order a supermarket usually has them.
CATEGORIES: tuple[str, ...] = (
    "produce",
    "bakery",
    "meat_fish",
    "dairy",
    "pantry",
    "breakfast",
    "frozen",
    "drinks",
    "household",
    "personal_care",
    "other",
)
EMOJI = {
    "produce": "🥬",
    "bakery": "🥖",
    "meat_fish": "🥩",
    "dairy": "🥛",
    "pantry": "🥫",
    "breakfast": "☕",
    "frozen": "🧊",
    "drinks": "🧃",
    "household": "🧽",
    "personal_care": "🧴",
    "other": "🛒",
}
SOURCES = frozenset({"page", "siri", "alexa", "chat", "voice", "mcp", "suggestion"})

MAX_ITEMS = 200
MAX_NAME = 60
MAX_QUANTITY = 24
MAX_TEXT = 500
MAX_HISTORY = 24
MAX_KNOWN = 600
# Changes a page made without a connection arrive later, and twice when the answer to the first
# try was lost on the way: the last ones are remembered by the id the page gave them.
MAX_OPS = 300
# A change made offline carries when it was made; older than this, or from the future, it counts as now.
MAX_LATE_DAYS = 7
DAY = 86400.0
# Ticked items stay in the cart this long, then leave the list (their purchase is already recorded).
CART_HOURS = 12
# Two ticks this close together are one shopping trip.
SAME_TRIP_DAYS = 0.5
MIN_PERIOD_DAYS, MAX_PERIOD_DAYS = 1, 120
# A product is suggested once this share of its period has passed.
DUE_SHARE = 0.85
NOTIFY_HOUR = 10


def _words(text: str) -> tuple[str, ...]:
    return tuple(text.split())


# What a word most likely is, when no model is at hand. Accent-free, singular stems.
_KEYWORDS: dict[str, tuple[str, ...]] = {
    "produce": _words(
        "fruta verdura manzana platano banana pera naranja mandarina limon lima fresa uva melon sandia kiwi pina "
        "mango aguacate tomate lechuga cebolla ajo patata zanahoria pepino pimiento calabacin berenjena brocoli "
        "espinaca acelga champinon seta puerro apio calabaza judia guisante perejil cilantro albahaca rucula "
        "canonigo frambuesa arandano cereza melocoton nectarina ciruela apple banana orange lemon tomato onion "
        "potato carrot lettuce"
    ),
    "bakery": _words("pan barra baguette molde chapata bolleria croissant magdalena bizcocho tostada picos regana"),
    "meat_fish": _words(
        "carne pollo pechuga muslo ternera cerdo lomo filete chuleta hamburguesa salchicha chorizo jamon pavo "
        "fiambre embutido bacon beicon pescado merluza salmon atun bacalao gamba langostino calamar sepia mejillon "
        "almeja dorada lubina sardina boqueron chicken beef pork fish ham"
    ),
    "dairy": _words(
        "leche yogur yogurt queso mantequilla nata huevo kefir requeson cuajada natilla flan bebida_vegetal "
        "milk cheese butter egg cream"
    ),
    "pantry": _words(
        "arroz pasta macarron espagueti fideo lenteja garbanzo alubia legumbre harina azucar sal aceite vinagre "
        "tomate_frito conserva atun_lata especia pimienta oregano comino caldo salsa mayonesa ketchup mostaza "
        "levadura pan_rallado quinoa cuscus rice pasta flour sugar oil salt"
    ),
    "breakfast": _words(
        "cafe te infusion cacao colacao nesquik cereal avena muesli galleta mermelada miel chocolate nocilla "
        "nutella turron snack patatas_fritas fruto_seco almendra nuez cacahuete coffee tea cereal cookie"
    ),
    "frozen": _words("congelado helado hielo pizza croqueta varita guisante_congelado frozen ice"),
    "drinks": _words(
        "agua refresco cocacola coca zumo cerveza vino cava tonica gaseosa bebida isotonica water juice beer wine soda"
    ),
    "household": _words(
        "papel_cocina papel_higienico servilleta detergente suavizante lavavajillas friegasuelos lejia bayeta "
        "estropajo esponja bolsa_basura bolsa film aluminio pila bombilla limpiador amoniaco quitagrasa ambientador "
        "sal_lavavajillas abrillantador pastilla_lavavajillas toilet_paper detergent sponge"
    ),
    "personal_care": _words(
        "champu gel jabon desodorante pasta_dientes dentifrico cepillo crema colonia compresa tampon panal "
        "toallita algodon bastoncillo cuchilla espuma maquinilla protector_solar shampoo soap toothpaste"
    ),
}

_FILLER = re.compile(
    r"^(?:(?:oye|vale|por favor|porfa|please)\s+)*"
    r"(?:a[nñ]ade|a[nñ]adir|apunta|apuntar|pon|poner|mete|meter|compra|comprar|hace falta|falta|necesito|"
    r"necesitamos|add|put|buy|we need)?\s*(?:a la lista(?: de la compra)?\s*|en la lista\s*)?",
    re.IGNORECASE,
)
_SPLIT = re.compile(r"\s*(?:,|;|\n|\s+y\s+|\s+e\s+|\s+and\s+|\s+más\s+)\s*", re.IGNORECASE)
_QUANTITY = re.compile(
    r"^(?P<q>(?:\d+(?:[.,]\d+)?|un|una|uno|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|doce|media|medio)"
    r"(?:\s*(?:kg|kilos?|g|gr|gramos?|l|litros?|ml|docenas?|paquetes?|botes?|latas?|botellas?|bolsas?|cajas?|"
    r"barras?|unidades?|uds?\.?)\b)?)\s+(?:de\s+)?(?P<rest>.+)$",
    re.IGNORECASE,
)
_READ = re.compile(r"^\s*(?:¿\s*)?(?:qu[eé]|lee|leer|dime|cu[aá]nt|what|read|tell)\b", re.IGNORECASE)
_ARTICLES = {"el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "the", "a", "an", "some", "algo"}


def normalize(name: str) -> str:
    """The key that tells two spellings of a product apart from two products: 'Huevos' == 'huevo'."""
    text = unicodedata.normalize("NFKD", name.lower())
    text = "".join(char for char in text if not unicodedata.combining(char))
    words = [word for word in re.findall(r"[a-z0-9]+", text) if word not in _ARTICLES]
    return " ".join(_singular(word) for word in words)


def _singular(word: str) -> str:
    """Spanish plurals: -ces is -z (nueces), -es after l n r d j y goes (limones, yogures), else -s goes."""
    if len(word) <= 3 or not word.endswith("s"):
        return word
    if len(word) > 4 and word.endswith("ces"):
        return word[:-3] + "z"
    if len(word) > 4 and word.endswith("es") and word[-3] in "lnrdjy":
        return word[:-2]
    return word[:-1]


def guess_category(name: str) -> str:
    key = normalize(name)
    padded = f" {key} "
    words = key.split()
    # The longest match wins: "pasta de dientes" is personal care, "pasta" alone is pantry.
    best, best_length = "other", 0
    for category, keywords in _KEYWORD_KEYS.items():
        for keyword in keywords:
            if " " in keyword:
                hit = f" {keyword} " in padded
            else:
                hit = keyword in words or any(word.startswith(keyword) and len(keyword) >= 4 for word in words)
            if hit and len(keyword) > best_length:
                best, best_length = category, len(keyword)
    return best


_KEYWORD_KEYS = {
    category: tuple(normalize(keyword.replace("_", " ")) for keyword in keywords)
    for category, keywords in _KEYWORDS.items()
}


def _clean_name(name: str) -> str:
    name = re.sub(r"\s+", " ", str(name or "")).strip(" .,;:¡!¿?\"'")
    return (name[:1].upper() + name[1:])[:MAX_NAME] if name else ""


def _clean_quantity(quantity: Any) -> str | None:
    if quantity is None:
        return None
    text = re.sub(r"\s+", " ", str(quantity)).strip()
    return text[:MAX_QUANTITY] or None


def _clean_emoji(emoji: Any) -> str | None:
    text = str(emoji or "").strip()
    # One pictograph (with its modifiers), never words.
    if not text or len(text) > 8 or any(char.isalnum() for char in text):
        return None
    return text


def split_text(text: str) -> list[dict[str, Any]]:
    """Free text to items without a model: commas and 'y' separate them, a leading number is the quantity."""
    text = _FILLER.sub("", text.strip(), count=1).strip()
    items = []
    for part in _SPLIT.split(text):
        part = part.strip(" .")
        if not part:
            continue
        quantity = None
        match = _QUANTITY.match(part)
        if match and match.group("rest"):
            quantity, part = match.group("q"), match.group("rest")
        name = _clean_name(part)
        if name:
            items.append({"name": name, "quantity": quantity})
    return items


def _lower(name: str) -> str:
    """'Leche' -> 'leche' in a sentence, but 'AAA' and 'iPhone' stay as they are."""
    return name if len(name) > 1 and (name[1].isupper() or not name[0].isupper()) else name[:1].lower() + name[1:]


def _spoken(item: dict[str, Any], lang: str) -> str:
    """'3 aguacates', '2 L de leche', 'pan'."""
    name, quantity = _lower(item["name"]), item.get("quantity")
    if not quantity:
        return name
    if re.fullmatch(r"\d+", quantity) or lang != "es":
        return f"{quantity} {name}"
    return f"{quantity} de {name}"


def _join(names: list[str], lang: str) -> str:
    if len(names) <= 1:
        return "".join(names)
    word = " y " if lang == "es" else " and "
    return ", ".join(names[:-1]) + word + names[-1]


# What the cheap model is asked; one call per request, answered in about two seconds.
_PROMPT = """You keep a family's shopping list. Turn what the person said or typed into list operations.
- action: "add" (default), "remove" (take off the list), "bought" (they got it) or "read" (they ask what is on it).
- items: one per product. name: short, natural {language} product name, capitalised, as written on a shopping
  list: plural when buying several ("Limones", "Huevos"), singular for one or for what is not counted ("Leche",
  "Pan"); no quantities or filler words in it. quantity: only if said, short
  ("2 L", "1 kg", "6", "1 docena"); else null. category: the supermarket aisle. emoji: one emoji for the product.
- Reuse these names when it is the same product: {known}.
- On the list now: {current}."""

_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["action", "items"],
    "properties": {
        "action": {"type": "string", "enum": ["add", "remove", "bought", "read"]},
        "items": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["name", "quantity", "category", "emoji"],
                "properties": {
                    "name": {"type": "string"},
                    "quantity": {"type": ["string", "null"]},
                    "category": {"type": "string", "enum": list(CATEGORIES)},
                    "emoji": {"type": "string"},
                },
            },
        },
    },
}

# instructions, input, JSON schema -> the parsed object. Raises on any failure.
StructuredCall = Callable[[str, str, dict[str, Any]], Awaitable[dict[str, Any]]]


class ShoppingError(ValueError):
    """The request cannot be done; the message is safe to show."""


class Shopping:
    def __init__(
        self,
        path: Path | None,
        *,
        on_change: Callable[[], None] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.path = path
        self.on_change = on_change
        self.clock = clock
        self.ai: StructuredCall | None = None
        self.items: list[dict[str, Any]] = []
        self.history: dict[str, list[float]] = {}  # key -> purchase times
        self.known: dict[str, dict[str, Any]] = {}  # key -> name, category, emoji, fixed (set by a person)
        self.staples: dict[str, dict[str, Any]] = {}  # key -> every (days), snooze (until), told (when)
        self.ops: dict[str, list[str]] = {}  # a page's change -> the items it added (see MAX_OPS)
        self._load()

    # -- storage ---------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None:
            return
        try:
            data = json.loads(self.path.read_text())
        except FileNotFoundError:
            return
        except (OSError, ValueError) as error:
            log.warning("could not read the shopping list in %s (%s): starting empty", self.path, error)
            return
        self.items = [item for item in data.get("items") or [] if isinstance(item, dict) and item.get("id")]
        self.history = {k: [float(t) for t in v] for k, v in (data.get("history") or {}).items()}
        self.known = dict(data.get("known") or {})
        self.staples = dict(data.get("staples") or {})
        ops = data.get("ops") if isinstance(data.get("ops"), dict) else {}
        self.ops = {str(op): [str(i) for i in ids] for op, ids in ops.items() if isinstance(ids, list)}

    def _save(self) -> None:
        if self.path is None:
            return
        data = {
            "items": self.items,
            "history": self.history,
            "known": self.known,
            "staples": self.staples,
            "ops": self.ops,
        }
        temporary = self.path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1))
            temporary.replace(self.path)
        except OSError as error:
            log.warning("could not save the shopping list in %s (%s)", self.path, error)

    def _changed(self) -> None:
        self._save()
        if self.on_change is not None:
            self.on_change()

    # -- what the page and the models read ------------------------------------

    def describe(self) -> dict[str, Any]:
        self._purge()
        return {
            "items": list(self.items),
            "suggestions": self.suggestions(),
            "categories": list(CATEGORIES),
            # The page drops from its queue what is already here, and learns the ids of what it added.
            "applied": dict(self.ops),
        }

    def note(self, op_id: str | None, ids: list[str] | None = None) -> None:
        """Remember that a page's change was done, before telling the pages about it."""
        if not op_id:
            return
        self.ops.pop(op_id, None)
        self.ops[op_id] = list(ids or [])
        for old in list(self.ops)[:-MAX_OPS]:
            del self.ops[old]

    def pending(self) -> list[dict[str, Any]]:
        return [item for item in self.items if not item.get("done")]

    def summary(self, lang: str = "es") -> str:
        """The list read aloud: aisle by aisle, quantities included."""
        pending = self.pending()
        if not pending:
            return "La lista de la compra está vacía." if lang == "es" else "The shopping list is empty."
        ordered = sorted(pending, key=lambda item: CATEGORIES.index(item.get("category", "other")))
        names = [_spoken(item, lang) for item in ordered]
        count = len(names)
        if lang == "es":
            head = "Tienes una cosa: " if count == 1 else f"Tienes {count} cosas: "
        else:
            head = "One thing: " if count == 1 else f"{count} things: "
        return head + _join(names, lang) + "."

    # -- learning what runs out ------------------------------------------------

    def period(self, key: str) -> tuple[float | None, bool]:
        """Days between purchases of a product: set by a person, or learned; and whether it was learned."""
        chosen = (self.staples.get(key) or {}).get("every")
        if chosen:
            return float(chosen), False
        trips: list[float] = []
        for when in sorted(self.history.get(key, [])):
            if not trips or when - trips[-1] >= SAME_TRIP_DAYS * DAY:
                trips.append(when)
        if len(trips) < 3:
            return None, True
        gaps = [(b - a) / DAY for a, b in zip(trips, trips[1:], strict=False)]
        return max(MIN_PERIOD_DAYS, min(MAX_PERIOD_DAYS, statistics.median(gaps))), True

    def suggestions(self) -> list[dict[str, Any]]:
        """Products that are probably running out and are not on the list, the most overdue first."""
        now = self.clock()
        on_list = {item["key"] for item in self.items if not item.get("done")}
        found = []
        for key in set(self.history) | set(self.staples):
            if key in on_list:
                continue
            prefs = self.staples.get(key) or {}
            if prefs.get("snooze", 0) > now:
                continue
            every, learned = self.period(key)
            if not every:
                continue
            purchases = self.history.get(key) or []
            last = max(purchases) if purchases else prefs.get("since")
            if not last:
                continue
            since = (now - last) / DAY
            if since < every * DUE_SHARE:
                continue
            known = self.known.get(key) or {}
            found.append(
                {
                    "key": key,
                    "name": known.get("name") or key.capitalize(),
                    "category": known.get("category") or "other",
                    "emoji": known.get("emoji") or EMOJI[known.get("category") or "other"],
                    "every": round(every),
                    "since": round(since),
                    "learned": learned,
                    "overdue": round(since / every, 2),
                }
            )
        return sorted(found, key=lambda entry: -entry["overdue"])[:8]

    def staple(self, key: str) -> dict[str, Any]:
        """What the item sheet shows about a product's rhythm."""
        every, learned = self.period(key)
        purchases = len(self.history.get(key, []))
        return {"every": round(every) if every else None, "learned": learned, "purchases": purchases}

    # -- changing the list -----------------------------------------------------

    def _find(self, item_id: str) -> dict[str, Any]:
        for item in self.items:
            if item["id"] == item_id:
                return item
        raise ShoppingError("that item is no longer on the list")

    def find_by_name(self, name: str, *, done: bool | None = False) -> dict[str, Any] | None:
        key = normalize(name)
        candidates = [item for item in self.items if done is None or bool(item.get("done")) == done]
        for item in candidates:
            if item["key"] == key:
                return item
        # "leche" finds "Leche sin lactosa" when it is the only one that fits.
        loose = [item for item in candidates if key and (key in item["key"] or item["key"] in key)]
        return loose[0] if len(loose) == 1 else None

    def _remember(self, key: str, name: str, category: str, emoji: str | None, *, fixed: bool = False) -> None:
        before = self.known.get(key) or {}
        if before.get("fixed") and not fixed:
            return
        self.known[key] = {"name": name, "category": category, "emoji": emoji or EMOJI[category], "fixed": fixed}
        if len(self.known) > MAX_KNOWN:
            # Forget products never bought, oldest first (dicts keep insertion order).
            for stale in [k for k in self.known if k not in self.history][: len(self.known) - MAX_KNOWN]:
                self.known.pop(stale, None)

    def resolve(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Fill in an item's aisle and emoji: what a person chose before, then what was given, then a guess."""
        name = _clean_name(entry.get("name"))
        if not name:
            raise ShoppingError("an item needs a name")
        key = normalize(name) or name.lower()
        known = self.known.get(key) or {}
        given = entry.get("category") if entry.get("category") in CATEGORIES else None
        if known.get("fixed"):
            category, emoji = known["category"], known.get("emoji")
        else:
            category = given or known.get("category") or guess_category(name)
            emoji = _clean_emoji(entry.get("emoji")) or known.get("emoji")
        if category not in CATEGORIES:
            category = "other"
        if known.get("name") and normalize(known["name"]) == key:
            name = known["name"]  # the spelling already on file
        return {
            "name": name,
            "key": key,
            "quantity": _clean_quantity(entry.get("quantity")),
            "category": category,
            "emoji": emoji or EMOJI[category],
        }

    def add(
        self, entries: list[dict[str, Any]], source: str, by: str | None = None, op_id: str | None = None
    ) -> list[dict[str, Any]]:
        """Put items on the list; one already there gets the new quantity instead of a twin."""
        source = source if source in SOURCES else "page"
        now = self.clock()
        added = []
        for entry in entries[:40]:
            item = self.resolve(entry)
            existing = self.find_by_name(item["name"])
            if existing is not None and existing["key"] == item["key"]:
                if item["quantity"]:
                    existing["quantity"] = item["quantity"]
                added.append({**existing, "merged": True})
                continue
            if len(self.pending()) >= MAX_ITEMS:
                raise ShoppingError("the list is full")
            item.update({"id": secrets.token_hex(5), "source": source, "added": now, "done": False, "done_at": None})
            if by:
                item["by"] = str(by)[:40]
            self.items.append(item)
            self._remember(item["key"], item["name"], item["category"], item["emoji"])
            prefs = self.staples.get(item["key"])
            if prefs:
                prefs.pop("snooze", None)
            added.append(item)
        self.note(op_id, [item["id"] for item in added])
        if added or op_id:
            self._changed()
        return added

    def set_done(self, item_id: str, done: bool, at: float | None = None) -> dict[str, Any]:
        """Tick or untick. `at` is when it was ticked, for a tick that arrives late (made offline)."""
        item = self._find(item_id)
        if bool(item.get("done")) == done:
            return item
        now = self.clock()
        if at is not None and now - MAX_LATE_DAYS * DAY <= at <= now:
            now = at
        history = self.history.setdefault(item["key"], [])
        if done:
            item["done"], item["done_at"] = True, now
            history.append(now)
            del history[:-MAX_HISTORY]
            prefs = self.staples.get(item["key"])
            if prefs:
                prefs.pop("told", None)
                prefs.pop("snooze", None)
        else:
            if item.get("done_at") in history:
                history.remove(item["done_at"])  # ticked by mistake: it was not bought
            if not history:
                self.history.pop(item["key"], None)
            item["done"], item["done_at"] = False, None
        self._changed()
        return item

    def remove(self, item_id: str) -> dict[str, Any]:
        item = self._find(item_id)
        self.items.remove(item)
        self._changed()
        return item

    def update(self, item_id: str, changes: dict[str, Any]) -> dict[str, Any]:
        """A person's edit: the aisle they pick is remembered for good."""
        item = self._find(item_id)
        if "name" in changes:
            name = _clean_name(changes["name"])
            if not name:
                raise ShoppingError("an item needs a name")
            item["name"], item["key"] = name, normalize(name) or name.lower()
        if "quantity" in changes:
            item["quantity"] = _clean_quantity(changes["quantity"])
        fixed = False
        if "category" in changes:
            if changes["category"] not in CATEGORIES:
                raise ShoppingError("unknown aisle")
            if changes["category"] != item["category"]:
                item["category"] = changes["category"]
                if item["emoji"] in EMOJI.values():
                    item["emoji"] = EMOJI[item["category"]]
            fixed = True
        if "emoji" in changes and _clean_emoji(changes["emoji"]):
            item["emoji"] = _clean_emoji(changes["emoji"])
            fixed = True
        self._remember(
            item["key"],
            item["name"],
            item["category"],
            item["emoji"],
            fixed=fixed or bool((self.known.get(item["key"]) or {}).get("fixed")),
        )
        self._changed()
        return item

    def clear_done(self) -> int:
        before = len(self.items)
        self.items = [item for item in self.items if not item.get("done")]
        if len(self.items) != before:
            self._changed()
        return before - len(self.items)

    def snooze(self, key: str) -> None:
        """Not now: ask again in half a period (at least a day)."""
        every, _ = self.period(key)
        prefs = self.staples.setdefault(key, {})
        prefs["snooze"] = self.clock() + max(1.0, (every or 2) * 0.5) * DAY
        self._changed()

    def set_staple(self, key: str, every: float | None) -> None:
        """Every how many days a product runs out (None: learn it from the purchases)."""
        prefs = self.staples.setdefault(key, {})
        if every:
            prefs["every"] = max(MIN_PERIOD_DAYS, min(MAX_PERIOD_DAYS, float(every)))
            prefs.setdefault("since", self.clock())
        else:
            prefs.pop("every", None)
            prefs.pop("since", None)
        if not prefs:
            self.staples.pop(key, None)
        self._changed()

    def _purge(self) -> None:
        cutoff = self.clock() - CART_HOURS * 3600
        kept = [item for item in self.items if not (item.get("done") and (item.get("done_at") or 0) < cutoff)]
        if len(kept) != len(self.items):
            self.items = kept
            self._save()

    # -- words in, list out ----------------------------------------------------

    async def interpret(self, text: str, lang: str = "es") -> dict[str, Any]:
        """What a sentence asks of the list: an action and the items it names."""
        text = str(text or "").strip()[:MAX_TEXT]
        if not text:
            raise ShoppingError("say what to add")
        key = normalize(_FILLER.sub("", text, count=1))
        if key in self.known:  # a product seen before needs no model
            known = self.known[key]
            return {"action": "add", "items": [{**known, "quantity": None}], "via": "memory"}
        if self.ai is not None:
            known_names = [entry["name"] for entry in list(self.known.values())[-80:]]
            current = [item["name"] for item in self.pending()][:60]
            instructions = _PROMPT.format(
                language="Spanish" if lang == "es" else "English",
                known=", ".join(known_names) or "none yet",
                current=", ".join(current) or "nothing",
            )
            try:
                result = await self.ai(instructions, text, _SCHEMA)
                action = result.get("action")
                if action in ("add", "remove", "bought", "read") and isinstance(result.get("items"), list):
                    return {"action": result["action"], "items": result["items"], "via": "ai"}
            except Exception as error:  # noqa: BLE001 - any failure falls back to the keyword table
                log.warning("the shopping model failed (%s): splitting the text instead", error)
        if _READ.match(text) and "?" in text or re.match(r"^\s*(?:lee|dime|read)\b", text, re.IGNORECASE):
            return {"action": "read", "items": [], "via": "rules"}
        return {"action": "add", "items": split_text(text), "via": "rules"}

    async def handle_text(
        self, text: str, source: str, lang: str = "es", by: str | None = None, op_id: str | None = None
    ) -> dict[str, Any]:
        """Interpret and do it; `speech` is the answer for a voice to read out."""
        lang = "es" if lang.startswith("es") else "en"
        result = await self.interpret(text, lang)
        action, entries = result["action"], result["items"]
        names: list[str] = []
        if action == "read":
            return {"action": "read", "items": self.pending(), "speech": self.summary(lang), "via": result["via"]}
        if action == "add":
            done = self.add(entries, source, by, op_id)
            names = [_lower(item["name"]) for item in done]
            speech = (
                (f"Apuntado: {_join(names, lang)}." if lang == "es" else f"Added {_join(names, lang)}.")
                if names
                else ("No he entendido qué apuntar." if lang == "es" else "I did not catch what to add.")
            )
            return {"action": "add", "items": done, "speech": speech, "via": result["via"]}
        touched = []
        for entry in entries:
            item = self.find_by_name(str(entry.get("name") or ""))
            if item is None:
                continue
            touched.append(self.set_done(item["id"], True) if action == "bought" else self.remove(item["id"]))
        names = [_lower(item["name"]) for item in touched]
        if not names:
            speech = "No lo encuentro en la lista." if lang == "es" else "That is not on the list."
        elif action == "bought":
            speech = f"Marcado como comprado: {_join(names, lang)}." if lang == "es" else f"Got {_join(names, lang)}."
        else:
            speech = f"Quitado: {_join(names, lang)}." if lang == "es" else f"Removed {_join(names, lang)}."
        return {"action": action, "items": touched, "speech": speech, "via": result["via"]}

    # -- reminders on the phones -----------------------------------------------

    async def remind(
        self, send: Callable[[str, str], Awaitable[None]], zone: Callable[[], tzinfo], lang: Callable[[], str]
    ) -> None:
        """Once a day, from NOTIFY_HOUR, tell the phones what is probably running out (once per product)."""
        last_day = None
        while True:
            await asyncio.sleep(1800)
            now = datetime.now(zone())
            if now.hour < NOTIFY_HOUR or now.date() == last_day:
                continue
            last_day = now.date()
            fresh = [entry for entry in self.suggestions() if not (self.staples.get(entry["key"]) or {}).get("told")]
            if not fresh:
                continue
            words = lang()
            names = _join([f"{entry['emoji']} {entry['name']}" for entry in fresh[:5]], words)
            title = "La compra" if words == "es" else "Shopping"
            body = f"Puede que se esté acabando: {names}." if words == "es" else f"Probably running out: {names}."
            with contextlib.suppress(Exception):
                await send(title, body)
                for entry in fresh:
                    self.staples.setdefault(entry["key"], {})["told"] = self.clock()
                self._save()


def demo_shopping() -> Shopping:
    """A list with some history, for the demo house: the suggestions have something to learn from."""
    shopping = Shopping(None)
    now = time.time()
    for name, category, emoji, every, times in (
        ("Leche", "dairy", "🥛", 6, 5),
        ("Café", "breakfast", "☕", 14, 4),
        ("Pan de molde", "bakery", "🍞", 5, 4),
        ("Huevos", "dairy", "🥚", 9, 3),
        ("Papel de cocina", "household", "🧻", 20, 3),
    ):
        key = normalize(name)
        shopping.history[key] = [now - (every * (times - i) + 1.5) * DAY for i in range(times)]
        shopping.known[key] = {"name": name, "category": category, "emoji": emoji, "fixed": False}
    shopping.add(
        [
            {"name": "Tomates", "quantity": "1 kg", "category": "produce", "emoji": "🍅"},
            {"name": "Aguacates", "quantity": "3", "category": "produce", "emoji": "🥑"},
            {"name": "Plátanos", "quantity": None, "category": "produce", "emoji": "🍌"},
            {"name": "Salmón", "quantity": "2 lomos", "category": "meat_fish", "emoji": "🐟"},
            {"name": "Yogures naturales", "quantity": None, "category": "dairy", "emoji": "🥣"},
            {"name": "Garbanzos", "quantity": "1 bote", "category": "pantry", "emoji": "🫘"},
            {"name": "Detergente", "quantity": None, "category": "household", "emoji": "🧴"},
        ],
        "page",
    )
    for item, source in zip(shopping.items, ("siri", "chat", "page", "siri", "voice", "page", "page"), strict=False):
        item["source"] = source
        item["added"] = now - 3600 * (1 + shopping.items.index(item) * 5)
    shopping.add([{"name": "Pasta de dientes", "category": "personal_care", "emoji": "🪥"}], "page")
    shopping.set_done(shopping.items[-1]["id"], True)
    return shopping
