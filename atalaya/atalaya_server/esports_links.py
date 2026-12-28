"""SC2Links event directory and extra editions that have an independently checked schedule.

The directory dates may be upload dates. Never infer a fixture or a game time from them.
For the 2026 GSTL, use the organizer's calendar and the index's links into the SOOP videos.
Team series have a custom format. A VOD alone does not tell us how many maps were played.
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections import Counter
from datetime import datetime
from html.parser import HTMLParser
from pathlib import Path
from typing import Any

import aiohttp

from .esports import EsportsError, words

CATALOGUE = "https://www.sc2links.com/vods/"
EVENT = "https://www.sc2links.com/tournament/?t_id="
EXTRA = {row["event"]: row for row in json.loads((Path(__file__).parent / "data/sc2-links.json").read_text()).values()}
_MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]


def _date(value: str) -> str:
    try:
        month, day, year = value.replace(",", "").split()
        return datetime(int(year), _MONTHS.index(month) + 1, int(day)).date().isoformat()
    except (ValueError, OverflowError):
        return ""


class Index(HTMLParser):
    """Read only the stable links, labels and participant fields. Never execute site JavaScript."""

    def __init__(self) -> None:
        super().__init__()
        self.listing: dict[int, dict[str, Any]] = {}
        self.clips: dict[int, dict[str, Any]] = {}
        self.event: dict[str, Any] = {}
        self.clip: dict[str, Any] = {}
        self.stage = ""
        self.name = ""
        self.field = ""
        self.text: list[str] = []
        self.nested = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr = dict(attrs)
        styles = (attr.get("class") or "").split()
        if tag == "a":
            href = attr.get("href") or ""
            if "v2-tournament-row" in styles and (
                m := re.fullmatch(r"https://www\.sc2links\.com/tournament/\?t_id=(\d{1,7})", href)
            ):
                self.event = {"id": int(m[1]), "url": href}
            elif "v2-watch-btn" in styles and (
                m := re.fullmatch(r"https://www\.sc2links\.com/match/\?match=(\d{1,9})", href)
            ):
                self.clip = {"id": int(m[1]), "url": href, "stage": self.stage, "sides": []}
                self.clips[int(m[1])] = self.clip
        if tag == "span" and self.field:
            self.nested += 1
        elif (
            tag in ("span", "h1")
            and styles
            and styles[0] in ("t-date", "t-name", "v2-round-title", "player-block", "match-title")
        ):
            self.field, self.text, self.nested = styles[0], [], 0

    def handle_data(self, text: str) -> None:
        if self.field and not self.nested:
            self.text.append(text)

    def handle_endtag(self, tag: str) -> None:
        if tag == "a" and self.event:
            if self.event.get("name"):
                self.listing[self.event["id"]] = self.event
            self.event = {}
        if not self.field or tag not in ("span", "h1"):
            return
        if self.nested:
            self.nested -= 1
            return
        value = " ".join("".join(self.text).split())[:110]
        if self.field == "match-title":
            self.name = value
        elif self.field == "v2-round-title":
            self.stage = value
        elif self.field == "player-block" and self.clip and value:
            self.clip["sides"].append(value)
        elif self.field == "t-name" and self.event:
            self.event["name"] = value
        elif self.field == "t-date" and self.event:
            self.event["listed"] = _date(value)
        self.field = ""

    @classmethod
    def parse(cls, content: str) -> Index:
        found = cls()
        found.feed(content)
        found.close()
        return found


def dataset(text: str) -> list[dict[str, Any]]:
    return [{k: r.get(k) for k in ("name", "listed", "url", "id")} for r in Index.parse(text).listing.values()]


async def _get(url: str) -> Index:
    from .view_sources import download  # noqa: PLC0415

    try:
        async with asyncio.timeout(18):
            text, mime, final = await download(url)
            if final != url or "html" not in mime:
                raise ValueError
            return await asyncio.to_thread(Index.parse, text)
    except (ValueError, TimeoutError, OSError, LookupError, aiohttp.ClientError):
        raise EsportsError("SC2Links could not be checked. The previous calendar is still available.") from None


class Directory:
    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []
        self.until = 0.0
        self.lock = asyncio.Lock()

    async def find(
        self, query: str, year: int | None, offset: int, limit: int, event: int | None = None
    ) -> dict[str, Any]:
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
            raise EsportsError("Use a nonnegative offset and limit 1–50")
        if event is not None and (type(event) is not int or not 0 < event < 10**7):
            raise EsportsError("Use a SC2Links event number")
        async with self.lock:
            if time.monotonic() >= self.until:
                links = (await _get(CATALOGUE)).listing
                if not links:
                    raise EsportsError("SC2Links returned an empty directory")
                self.rows = list(links.values())
                self.until = time.monotonic() + 3600
        terms = words(query).split()
        rows = [
            {**r, "supplement": r["id"] in EXTRA}
            for r in self.rows
            if (not year or (r.get("listed") or "")[:4] == str(year))
            and (not event or r["id"] == event)
            and all(term in words(r["name"]) for term in terms)
        ]
        if event and rows:
            found = await _get(EVENT + str(event))
            counts = Counter(r["stage"] for r in found.clips.values())
            rows[0].update(recordings=len(found.clips), stages=dict(counts))
        return {
            "source": CATALOGUE,
            "events": rows[offset : offset + limit],
            "total": len(rows),
            "next": offset + limit if len(rows) > offset + limit else None,
            "offset": offset,
        }


def supplements(game: str, year: int) -> list[dict[str, Any]]:
    from .esports_tournaments import tournament_id  # noqa: PLC0415

    if game != "sc2":
        return []
    return [
        {
            **dict.fromkeys(("place", "prize", "note", "stage", "channel")),
            "game": game,
            "id": tournament_id(game, f"SC2Links {event}"),
            "directory": event,
            "season": year,
            "name": source["name"],
            "tier": "major",
            "url": EVENT + str(event),
            "start": source["broadcasts"][0]["day"],
            "end": source["broadcasts"][-1]["day"],
        }
        for event, source in EXTRA.items()
        if source["broadcasts"][0]["day"][:4] == str(year)
    ]


def _rounds(series: dict[str, Any], a: str, b: str) -> dict[str, Any]:
    """Round totals derived from Aligulac event 159169, oriented to SC2Links' sides.

    We can count each played game, but cannot infer its order or individual start time.
    """
    teams = {
        "hwaseung": "H",
        "t1 onsyde": "T",
        "onsyde gaming": "T",
        "basilisk": "B",
        "no gg": "N",
        "shopify rebellion": "S",
    }
    order = teams.get(words(a), "") + teams.get(words(b), "")
    if order not in (series["teams"], series["teams"][::-1]):
        raise EsportsError("SC2Links teams do not match the round statistics")
    rounds = []
    phases = ("Proleague", "All-Kill", "Ace")
    for phase, (left, right) in zip(phases, series["rounds"], strict=False):
        if order != series["teams"]:
            left, right = right, left
        rounds.append(
            {"phase": phase, "games": left + right, "score": f"{left}-{right}", "winner": "a" if left > right else "b"}
        )
    left = sum(r["winner"] == "a" for r in rounds)
    right = len(rounds) - left
    return {"rounds": rounds, "score": f"{left}-{right}", "winner": "a" if left > right else "b"}


async def matches(event: int, zone: Any) -> list[dict[str, Any]]:
    spec = EXTRA[event]
    index = await _get(EVENT + str(event))
    expected = {s["key"] for day in spec["broadcasts"] for s in day["series"]}
    if words(index.name) != words(spec["name"]) or expected != index.clips.keys():
        raise EsportsError("The SC2Links lineup has changed. Check its schedule before importing.")
    result = []
    previous = None
    for day in spec["broadcasts"]:
        playoff = len(day["series"]) == 1
        for series in day["series"]:
            key = series["key"]
            entry = index.clips[key]
            if len(entry["sides"]) != 2 or entry["sides"][0] == entry["sides"][1]:
                raise EsportsError("SC2Links did not return both sides")
            a, b = entry["sides"]
            current = "sl" + str(key)
            # Sort by published day only. Midday is an internal calendar anchor, never shown as a kickoff.
            anchor = int(datetime.fromisoformat(day["day"] + "T12:00:00").replace(tzinfo=zone).timestamp())
            result.append(
                {
                    "id": current,
                    "stage": "Playoffs" if playoff else "Group Stage",
                    "round": entry["stage"],
                    "begin": anchor,
                    "date_only": True,
                    "until": None,
                    "status": "over",
                    "a": a,
                    "b": b,
                    "names": [[a], [b]],
                    "logos": [None, None],
                    "format": None,
                    "spoiler": playoff,
                    **_rounds(series, a, b),
                    "maps": [],
                    "games": [],
                    "streams": [],
                    "prev": [[previous, "winner"]] if previous else [],
                }
            )
            if playoff:
                previous = current
    return result


async def sessions(
    home: Any, item: dict[str, Any], row: dict[str, Any], failures: set[tuple[str, str]], *, recheck: bool
) -> None:
    from .esports_recordings import _session  # noqa: PLC0415

    spec = EXTRA[item["directory"]]
    fixtures = {m["id"]: m for m in home.archive.matches(item["id"])}
    pending = [day for day in spec["broadcasts"] if recheck or "yt:" + day["video"] not in row["videos"]]
    for i in range(0, len(pending), 5):
        group = pending[i : i + 5]
        pairs = [("youtube", day["video"]) for day in group]
        answers = await home.check_videos(pairs, failures)
        for day, pair in zip(group, pairs, strict=True):
            vid = day["video"]
            facts = answers.get(pair)
            if not facts and pair not in failures:
                row["videos"].pop("yt:" + vid, None)
            if not facts or facts.get("live") or facts.get("unchecked") or facts.get("platform") != "youtube":
                continue
            if (
                facts.get("id") != vid
                or (facts.get("handle") or "").casefold() != spec["channel"]
                or spec["edition"] not in words(facts.get("title") or "")
            ):
                continue
            selected = [fixtures["sl" + str(s["key"])] for s in day["series"]]
            if any(not 0 <= s["at"] < (facts.get("seconds") or 0) for s in day["series"]):
                continue
            session = _session(selected, facts, words(selected[0]["stage"]), official=True)
            if not session:
                continue
            session["chapters"] = [
                {
                    "at": series["at"],
                    "a": m["a"],
                    "b": m["b"],
                    "title": f"{m['a']} vs {m['b']}",
                    "safe": True,
                    "spoiler": m["spoiler"],
                    "exact": True,
                    "match": m["id"],
                    "games": [],
                }
                for m, series in zip(selected, day["series"], strict=True)
            ]
            row["videos"][session["id"]] = session
