"""Bring a missing championship into the same explorer from a connected table.

One stable source per edition. This path is local: neither the rows, player names nor
the tournament name are sent to a discovery service. No results or appearances are
inferred from a scheduled best-of. Recording links are added separately.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, tzinfo
from typing import Any

from .esports import EsportsError
from .esports_seasons import MAX_IMPORTED, overview
from .esports_tournaments import tournament_id

COLUMNS = ("id", "begin", "a", "b", "end", "stage", "round", "format", "score", "maps", "previous")
MAX_MATCHES = 600


def _text(value: Any, size: int = 64) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, int)) or isinstance(value, bool):
        raise ValueError
    text = " ".join(str(value).split())
    if len(text) > size:
        raise ValueError
    return text


def _instant(value: str, zone: tzinfo) -> int:
    stamp = datetime.fromisoformat(value)
    if not 1990 <= stamp.year <= 2100:
        raise ValueError
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=zone)
    return int(stamp.timestamp())


def _maps(value: Any, key: str) -> list[dict[str, Any]]:
    """Each element is a real game played. '?' means its winner is unknown."""
    raw = _text(value, 1000)
    if not raw:
        return []
    entries = json.loads(raw) if raw.startswith("[") else list(raw.lower())
    if not isinstance(entries, list) or len(entries) > 32:
        raise ValueError
    games = []
    for n, result in enumerate(entries, 1):
        if result not in ("a", "b", "?"):
            raise ValueError
        games.append(
            {
                "id": f"{key}g{n}",
                "n": n,
                "start": None,
                "end": None,
                "seconds": None,
                "status": "over",
                "winner": None if result == "?" else result,
            }
        )
    return games


def _match(record: dict[str, Any], key: str, zone: tzinfo) -> dict[str, Any]:
    a, b = _text(record["a"]), _text(record["b"])
    if not a or not b or a.casefold() == b.casefold():
        raise ValueError
    start = _text(record["begin"])
    begin = _instant(start, zone)
    end = _instant(_text(record["end"]), zone) if record.get("end") else None
    if end is not None and end < begin:
        raise ValueError
    score, fmt = _text(record.get("score")), _text(record.get("format"))
    if fmt and not re.fullmatch(r"Bo(?:[1-9]|[12]\d|3[0-2])", fmt, re.I):
        raise ValueError
    maps = _maps(record.get("maps"), key)
    if fmt and len(maps) > int(fmt[2:]):
        raise ValueError
    winner = None
    if score:
        if not re.fullmatch(r"\d{1,2}-\d{1,2}", score):
            raise ValueError
        x, y = map(int, score.split("-"))
        if fmt and x + y > int(fmt[2:]):
            raise ValueError
        if maps and (
            x + y != len(maps) or any(sum(g["winner"] == side for g in maps) > n for side, n in (("a", x), ("b", y)))
        ):
            raise ValueError
        winner = "a" if x > y else "b" if y > x else None
    return {
        "id": key,
        "stage": _text(record.get("stage")) or None,
        "round": _text(record.get("round")) or None,
        "begin": begin,
        "date_only": bool(re.fullmatch(r"\d{4}-\d\d-\d\d", start)),
        "until": end,
        "status": "over" if score or maps or end else "soon",
        "a": a,
        "b": b,
        "names": [[a], [b]],
        "logos": [None, None],
        "format": "Bo" + fmt[2:] if fmt else None,
        "spoiler": True,
        "score": score or None,
        "winner": winner,
        "maps": maps,
        "games": [],
        "streams": [],
        "prev": [],
    }


def _rows(source: dict[str, Any], mapping: Any, zone: tzinfo) -> list[dict[str, Any]]:
    if mapping is None:
        mapping = {}
    if not isinstance(mapping, dict) or any(
        k not in COLUMNS or (v != "" and v not in source["fields"]) for k, v in mapping.items()
    ):
        raise EsportsError("Map known match fields to columns in the source")
    if any(mapping.get(k, k) not in source["fields"] for k in ("id", "begin", "a", "b")):
        raise EsportsError("Map id, begin, a and b to columns in this source")
    if not 1 <= len(source["rows"]) <= MAX_MATCHES or source.get("clipped"):
        raise EsportsError("Use 1–600 matches without truncated fields")
    found, links = {}, {}
    try:
        for i, row in enumerate(source["rows"], 1):
            record = {k: row.get(mapping.get(k, k)) for k in COLUMNS}
            ref = _text(record["id"])
            if not re.fullmatch(r"[a-zA-Z0-9_-]+", ref) or ref in found:
                raise ValueError
            key = "t" + tournament_id(source["id"], ref.encode().hex())
            found[ref] = _match(record, key, zone)
            if prev := _text(record.get("previous"), 160):
                links[ref] = (i, prev)
        order = {ref: i for i, ref in enumerate(found)}
        for ref, link in links.items():
            i, prev = link
            match = found[ref]
            seen = set()
            for item in prev.split(","):
                edge, _, parent = item.strip().partition(":")
                if edge not in ("winner", "loser") or parent not in found or parent in seen or len(seen) >= 2:
                    raise ValueError
                earlier = found[parent]
                same_day = earlier["date_only"] and match["date_only"] and earlier["begin"] == match["begin"]
                if earlier["begin"] >= match["begin"] and not (same_day and order[parent] < order[ref]):
                    raise ValueError
                seen.add(parent)
                match["prev"].append([found[parent]["id"], edge])
    except (ValueError, TypeError, OverflowError, RecursionError):
        raise EsportsError(f"Check match id, date, opponents, scores, maps and bracket links in row {i}") from None
    return sorted(found.values(), key=lambda m: m["begin"])


def integrate(home: Any, game: str, source: dict[str, Any], args: dict[str, Any]) -> dict[str, Any]:
    """Preview by default. Saving or updating needs a specific snapshot revision."""
    zone = home.briefing.zone()
    key = tournament_id(game, "source " + source["id"])
    current = home.tournament(key)
    if current and current.get("table", {}).get("id") != source["id"]:
        raise EsportsError("This championship already exists in another source")
    name = args.get("title") or (current or {}).get("name") or source["title"]
    if not isinstance(name, str) or not name.strip() or len(name) > 85:
        raise EsportsError("Choose a short championship name")
    matches = _rows(source, args.get("columns"), zone)
    start = datetime.fromtimestamp(matches[0]["begin"], zone).date()
    end = datetime.fromtimestamp(max(m["until"] or m["begin"] for m in matches), zone).date()
    if (end - start).days > 366 or (current and current["season"] != start.year):
        raise EsportsError("Use a separate source for each season")
    old = home.archive.kept.get(key)
    by_id = {m["id"]: m for m in matches}
    for previous in (old or {}).get("matches") or []:
        new = by_id.get(previous["id"])
        if (
            not new
            or (new["a"], new["b"]) != (previous["a"], previous["b"])
            or (previous["status"] == "over" and new["status"] != "over")
            or len(new["maps"]) < len(previous["maps"])
        ):
            raise EsportsError("The update would lose matches, sides or games. The existing championship was kept.")
    if not current and len(home.seasons._all()) >= MAX_IMPORTED:
        raise EsportsError("Too many imported championships")
    description = {"id": source["id"], "revision": source["revision"], "title": source["title"]}
    if source.get("reference") or source.get("url"):
        description["reference"] = source.get("reference") or source["url"]
    item = {
        **dict.fromkeys(("stage", "place", "prize", "channel", "url", "note")),
        "id": key,
        "season": start.year,
        "tier": "minor",
        "game": game,
        "name": " ".join(name.split()),
        "start": start.isoformat(),
        "end": end.isoformat(),
        "table": description,
        "updated": int(home.briefing.clock()),
    }
    preview = {
        "source": description,
        "year": start.year,
        "game": game,
        "title": item["name"],
        "start": item["start"],
        "end": item["end"],
        "matches": len(matches),
        "games": sum(len(m["maps"]) for m in matches),
        "update": bool(current),
    }
    if args.get("commit") is not True:
        return {"preview": preview}
    if type(args.get("revision")) is not int or args["revision"] != source["revision"]:
        raise EsportsError("Preview the current revision before importing this table")
    archive = {"videos": {}, "refused": [], **(old or {}), "matches": matches, "imported": item["updated"]}
    if description.get("reference"):
        archive["index_url"] = description["reference"]
    kept = home.history.setdefault(game, {})
    kept[key] = item
    home.archive.kept[key] = archive
    home._together.pop(key, None)
    try:
        home.archive.save(required=True)
        home._save(required=True)
    except EsportsError:
        if current:
            kept[key] = current
        else:
            kept.pop(key, None)
        if old:
            home.archive.kept[key] = old
        else:
            home.archive.kept.pop(key, None)
        home.archive.save()
        raise
    return {"source": description, "championship": overview(item, home.together(key), False), "year": start.year}
