"""Import whole seasons into the existing championship explorer.

The catalogue is small and returned immediately. The match lists (including their games and
bracket edges) come first, then the recordings. A pending stage lives with the tournament:
a restart, a second chat or a second call over MCP need not restart a season.
"""

from __future__ import annotations

import asyncio
import re
from collections import defaultdict
from datetime import datetime
from typing import Any

import aiohttp

from . import esports_archive as archive
from . import esports_links, esports_recordings
from .esports import DemoEsports, EsportsError, words
from .hub import log
from .pandascore import PandaScoreError

MAX_IMPORTED = 200
RETRY = 600
CACHE = 6 * 3600
_FAILURES = (PandaScoreError, EsportsError, aiohttp.ClientError, TimeoutError, OSError, ValueError)


def year_number(year: Any) -> int:
    if type(year) is not int or not 1990 <= year <= 2100:
        raise EsportsError("year must be an integer from 1990 to 2100")
    return year


def _playable(match: dict[str, Any], sessions: set[str]) -> bool:
    return any(spot.get("session") in sessions for spot in match.get("in") or []) or any(
        v.get("checked") for v in match.get("vods") or []
    )


def overview(item: dict[str, Any], guide: dict[str, Any], searching: bool) -> dict[str, Any]:
    """The numbers for a season, not a result or the length of any individual match."""
    rows = guide.get("matches") or []
    sessions = {s["id"] for s in guide.get("sessions") or [] if s.get("checked")}
    played = [m for m in rows if m.get("status") == "over" or (not m.get("status") and m.get("score"))]
    individual = sum(g["status"] == "over" for m in played for g in m.get("maps") or [])
    by_round = sum(r["games"] for m in played if not m.get("maps") for r in m.get("rounds") or [])
    return {
        **{k: item.get(k) for k in ("id", "game", "name", "tier", "start", "end")},
        "matches": len(rows),
        "played": len(played),
        "postponed": sum(m.get("status") == "postponed" for m in rows),
        "canceled": sum(m.get("status") == "canceled" for m in rows),
        "games": individual + by_round,
        "individual_games": individual,
        "games_by_round": by_round,
        "watchable": sum(_playable(m, sessions) for m in played),
        "without_video": sum(not _playable(m, sessions) for m in played),
        "days": len(guide.get("days") or []),
        "sessions": len(sessions),
        "pending": item.get("pending") or ("videos" if searching else None),
        "error": item.get("import_error"),
        "unchecked": item.get("unchecked", 0),
        "provider": "SC2Links" if item.get("directory") else "PandaScore" if item.get("official") else "Atalaya",
        **({"directory": item["directory"], "team_series": True} if item.get("directory") else {}),
        **({"table": item["table"]} if item.get("table") else {}),
        "link": f"#/torneo/{item['id']}",
    }


class Seasons:
    def __init__(self, tournaments: Any) -> None:
        self.home = tournaments
        self.brief = tournaments.briefing
        self.archive = tournaments.archive
        self.worker: asyncio.Task[None] | None = None
        self._catalogue = asyncio.Lock()
        self._checked: dict[tuple[str, int], float] = {}
        self.directory = esports_links.Directory()
        self.include_supplements = self.brief.esports is not None and not isinstance(self.brief.esports, DemoEsports)

    def _all(self) -> list[dict[str, Any]]:
        return [item for kept in self.home.history.values() for item in kept.values() if item.get("season")]

    def _items(self, game: str, year: int) -> list[dict[str, Any]]:
        if game not in self.brief.catalog:
            raise EsportsError("unknown_game")
        year_number(year)
        if self.brief.demo:
            self.home._from_briefs()
        items = [
            item
            for item in self.home.history.get(game, {}).values()
            if item.get("season") == year or (self.brief.demo and item.get("start", "")[:4] == str(year))
        ]
        return sorted(items, key=lambda one: (one.get("tier") != "top", one["start"], one["name"]))

    def status(self, game: str, year: int) -> dict[str, Any]:
        rows = [
            overview(item, self.home.together(item["id"]) or {}, item["id"] in self.archive.running)
            for item in self._items(game, year)
        ]
        totals = {
            field: sum(row[field] for row in rows)
            for field in (
                "matches",
                "played",
                "games",
                "individual_games",
                "games_by_round",
                "watchable",
                "without_video",
                "sessions",
                "postponed",
                "canceled",
                "unchecked",
            )
        }
        return {
            "game": game,
            "year": year,
            "demo": self.brief.demo,
            "total": len(rows),
            "tables": sum(bool(r.get("table")) for r in rows),
            "directory": sum(bool(r.get("directory")) for r in rows),
            "team_series": sum(r["played"] for r in rows if r.get("team_series")),
            **totals,
            "pending": sum(bool(r["pending"]) for r in rows),
            "failed": sum(bool(r["error"]) for r in rows),
            "championships": rows,
        }

    async def start(self, game: str, year: int, *, videos: bool, refresh: bool, scope: str = "full") -> dict[str, Any]:
        before = self._items(game, year)
        if scope not in ("full", "pandascore", "directory"):
            raise EsportsError("Choose full, pandascore or directory")
        if self.brief.demo:
            return self.status(game, year)
        extras = esports_links.supplements(game, year) if self.include_supplements and scope != "pandascore" else []
        if scope == "directory" and not extras:
            raise EsportsError("No supplemental editions available for this game and year")
        slug = self.brief.slug(game)
        if scope != "directory" and (not slug or not self.brief.pandascore):
            raise EsportsError(
                "This season needs PandaScore and a supported game. Existing editions are still readable."
            )
        async with self._catalogue:
            now = self.brief.clock()
            items = self._items(game, year)
            age = now - self._checked.get((game, year), -1e12)
            held = self.home.history.setdefault(game, {})
            needed = sum(one["id"] not in held for one in extras)
            if len(self._all()) + needed > MAX_IMPORTED:
                raise EsportsError("Too many imported championships. No existing season was removed.")
            if scope != "directory" and (
                not any(item.get("official") for item in items) or age >= (RETRY if refresh else CACHE)
            ):
                try:
                    leagues = await self.brief.pandascore.leagues(slug)
                    tiers = await self.brief.pandascore.of_year(slug, year)
                except _FAILURES as error:
                    raise EsportsError("PandaScore unavailable. Previously imported matches have been kept.") from error
                self.archive._leagues[game] = leagues
                rows = archive.search_editions(game, leagues, str(year), tiers, limit=None)
                rows = [
                    row
                    for row in rows
                    if row["start"][:4] == str(year) and tiers.get(row["official"]["serie"]) in ("major", "top")
                ]
                if not rows and not items:
                    raise EsportsError("No S or A editions found for this season")
                known = {(item.get("official") or {}).get("serie") for item in items}
                count = len({row["official"]["serie"] for row in rows} - known)
                if len(self._all()) + count + needed > MAX_IMPORTED:
                    raise EsportsError("Too many imported championships. No existing season was removed.")
                for row in rows:
                    row["tier"] = tiers[row["official"]["serie"]]
                    key = self.home._edition(game, row)
                    item = self.home.history[game][key]
                    item.update(season=year, season_name=row["name"], start=row["start"], end=row["end"])
                self._checked[game, year] = now
            for one in extras:
                held.setdefault(one["id"], {**one, "updated": int(now)})
            for item in self._items(game, year):
                if (
                    item.get("table")
                    or (scope == "pandascore" and item.get("directory"))
                    or (scope == "directory" and not item.get("directory"))
                ):
                    continue
                kept = self.archive.kept.get(item["id"]) or {}
                if item.get("pending"):
                    if videos:
                        item["want_videos"] = True
                    continue
                item["want_videos"] = videos
                last = item.get("attempted")
                if last is not None and now - last < RETRY and item.get("import_error"):
                    continue
                imported = kept.get("imported")
                old = imported is None or now - imported >= (RETRY if refresh else CACHE)
                ongoing = item["end"] >= datetime.fromtimestamp(now, self.brief.zone()).date().isoformat()
                if imported is None or (old and (refresh or ongoing or item.get("import_error") == "matches")):
                    item["pending"] = "matches"
                elif videos and (
                    not item.get("videos_checked")
                    or now - item["videos_checked"] >= CACHE
                    or (item.get("unchecked") and now - item["videos_checked"] >= RETRY)
                ):
                    item["pending"] = "videos"
                if item.get("pending"):
                    item.pop("import_error", None)
            self.home._save(required=True)
            self.resume()
        return {**self.status(game, year), "new": len(self._items(game, year)) - len(before)}

    def resume(self) -> None:
        if self.brief.demo or (self.worker and not self.worker.done()):
            return
        if any(item.get("pending") for item in self._all()):
            self.worker = asyncio.create_task(self._run())

    async def close(self) -> None:
        if self.worker:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)

    async def _run(self) -> None:
        while pending := [item for item in self._all() if item.get("pending")]:
            item = min(pending, key=lambda r: (r["pending"] != "matches", r["tier"] != "top", r["start"]))
            step = item["pending"]
            try:
                if step == "matches":
                    row = await self._matches(item)
                else:
                    row, unchecked = await self._videos(item)
                self._commit(item["id"], row)
            except Exception as error:  # noqa: BLE001 - a bad edition never stops all the others
                log.warning("esports: season %s (%s) unavailable: %s", item["id"], step, type(error).__name__)
                item["import_error"] = step
            else:
                item.pop("import_error", None)
                if step == "videos":
                    item["videos_checked"] = int(self.brief.clock())
                    item["unchecked"] = unchecked
            item["attempted"] = int(self.brief.clock())
            item.pop("pending", None)
            if step == "matches" and item.get("want_videos") and not item.get("import_error"):
                item["pending"] = "videos"
            self.home._together.pop(item["id"], None)
            self.home._save()

    def _commit(self, key: str, row: dict[str, Any]) -> None:
        """Publish the new guide only when we can keep it across a restart."""
        old = self.archive.kept.get(key)
        self.archive.kept[key] = row
        try:
            self.archive.save(required=True)
        except EsportsError:
            if old is None:
                self.archive.kept.pop(key, None)
            else:
                self.archive.kept[key] = old
            raise
        if old is not None:
            # Archive._search may still hold this dictionary while checking a different channel.
            old.update(row)
            self.archive.kept[key] = old

    async def _matches(self, item: dict[str, Any]) -> dict[str, Any]:
        key, game = item["id"], item["game"]
        if event := item.get("directory"):
            matches = await esports_links.matches(event, self.brief.zone())
            prev = self.archive.kept.get(key, {"videos": {}, "refused": []})
            return {**prev, "matches": matches, "index_url": item["url"], "imported": int(self.brief.clock())}
        provider = self.brief.pandascore
        if not provider or not self.brief.slug(game):
            raise EsportsError("no provider")
        matches = await provider.edition_matches(
            self.brief.slug(game), item["official"]["serie"], include_inactive=True, background=True
        )
        if not matches:
            raise EsportsError("no matches")
        row = self.archive.kept.get(key, {"videos": {}, "refused": []})
        # A partial provider response must not erase completed matches, games or bracket edges.
        old = {m["id"]: m for m in row.get("matches") or [] if m.get("status") == "over"}
        if not old.keys() <= {m["id"] for m in matches if m["status"] == "over"}:
            raise EsportsError("incomplete matches")
        for match in matches:
            previous = old.get(match["id"], {})
            if "prev" not in match and previous.get("prev"):
                match["prev"] = previous["prev"]
            if previous.get("maps") and not {m["n"] for m in previous["maps"]} <= {
                m["n"] for m in match.get("maps", [])
            }:
                match["maps"], match["games"] = previous["maps"], previous["games"]
        return {**row, "official": item["official"], "matches": matches, "imported": int(self.brief.clock())}

    async def _videos(self, item: dict[str, Any]) -> tuple[dict[str, Any], int]:
        """Check the stream IDs on the fixtures first. Wider online searches stay on demand."""
        key, game = item["id"], item["game"]
        if self.brief.esports is None:
            raise EsportsError("no video provider")
        references: dict[str, list[str]] = defaultdict(list)
        original = self.archive.kept[key]
        before = dict(original["videos"])
        row = {**original, "videos": dict(before), "refused": []}
        for match in row["matches"]:
            if match["status"] in ("soon", "postponed", "canceled"):
                continue
            for url in match.get("streams") or []:
                if found := re.search(r"(?:[?&]v=|youtu\.be/|/live/|/embed/)([\w-]{11})(?![\w-])", url):
                    references[found[1]].append(match["id"])
        extra = esports_recordings.broadcasts(item)
        recheck = bool(item.get("unchecked")) or (
            bool(item.get("videos_checked")) and self.brief.clock() - item["videos_checked"] >= CACHE
        )
        failures: set[tuple[str, str]] = set()
        pending = [
            ("youtube", vid)
            for vid in dict.fromkeys([*references, *extra])
            if recheck or f"yt:{vid}" not in row["videos"]
        ]
        for i in range(0, len(pending), 5):
            answers = await self.home.check_videos(pending[i : i + 5], failures)
            for (_, vid), facts in answers.items():
                if recheck and facts is None and ("youtube", vid) not in failures:
                    row["videos"].pop(f"yt:{vid}", None)
                if not facts or facts.get("live") or facts.get("unchecked") or not facts.get("streamed"):
                    continue
                if facts.get("platform") != "youtube" or facts.get("id") != vid:
                    continue
                fixtures = references.get(vid)
                if not fixtures:
                    handle, title = extra[vid]
                    if handle != (facts.get("handle") or "").casefold() or title not in words(facts.get("title") or ""):
                        continue
                    fixtures = [m["id"] for m in archive.covered(facts, row["matches"])]
                    if not fixtures:
                        continue
                mark = f"yt:{vid}"
                self.archive._take(
                    game,
                    self.brief.catalog[game],
                    item,
                    row,
                    {"id": mark, "title": "", "fixtures": fixtures},
                    facts,
                )
                if mark in row["videos"]:
                    row["videos"][mark]["source"] = "PandaScore" if vid in references else "YouTube"
        if item.get("directory"):
            await esports_links.sessions(self.home, item, row, failures, recheck=recheck)
        else:
            await esports_recordings.indexed(self.home, item, row, failures, recheck=recheck)
        # A manual link or a separate search may have finished during the network requests.
        latest = self.archive.kept[key]
        videos = dict(latest["videos"])
        for mark in before.keys() | row["videos"].keys():
            if videos.get(mark) != before.get(mark):
                continue
            if mark in row["videos"]:
                videos[mark] = row["videos"][mark]
            else:
                videos.pop(mark, None)
        refused = list(dict.fromkeys([*latest["refused"], *row["refused"]]))[-archive.MAX_REFUSED :]
        updated = {**latest, "videos": videos, "refused": refused}
        if row.get("index_url"):
            updated["index_url"] = row["index_url"]
        return updated, len(failures)

    def select(self, game: str, year: int | None, key: str | None) -> list[dict[str, Any]]:
        if key:
            item = self.home.tournament(key)
            if not item or item["game"] != game or (year and item.get("season", int(item["start"][:4])) != year):
                raise EsportsError("unknown championship for this game and year")
            return [item]
        if year is None:
            raise EsportsError("specify year or championship id")
        return self._items(game, year)

    def matches(
        self,
        game: str,
        *,
        year: int | None = None,
        key: str | None = None,
        query: str = "",
        day: str = "",
        stage: str = "",
        playable: bool = False,
        missing_video: bool = False,
        match_id: str = "",
        status: str = "",
        offset: int = 0,
        limit: int = 15,
        details: bool = False,
    ) -> dict[str, Any]:
        """Search what is actually visible. A player filter must not reveal that they reached the final."""
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 50:
            raise EsportsError("offset must be nonnegative and limit between 1 and 50")
        if playable and missing_video:
            raise EsportsError("choose either playable or missing_video")
        if status not in ("", "over", "live", "soon", "postponed", "canceled"):
            raise EsportsError("unknown match status")
        items = self.select(game, year, key)
        show = self.brief.spoilers
        terms = words(query).split()
        rows = []
        for item in items:
            guide = self.home.together(item["id"]) or {}
            sessions = {s["id"] for s in guide.get("sessions") or [] if s.get("checked")}
            for n, m in enumerate(guide.get("matches") or [], 1):
                if (match_id and match_id != m["id"]) or (status and status != m.get("status")):
                    continue
                watchable = _playable(m, sessions)
                if (day and day != m.get("date")) or (playable and not watchable):
                    continue
                if missing_video and (watchable or m.get("status") != "over"):
                    continue
                if stage and words(stage) not in words(m.get("stage") or ""):
                    continue
                covered = not show and (m.get("spoiler") or m.get("prev"))
                fields = [item["name"], m.get("stage"), m.get("round"), m.get("date"), m.get("id")]
                if not covered:
                    fields.extend([m.get("a"), m.get("b"), m.get("a_name"), m.get("b_name")])
                text = words(" ".join(filter(None, fields)))
                if not all(word in text for word in terms):
                    continue
                rows.append((item, n, m, guide, covered, watchable))
        rows.sort(key=lambda hit: (hit[2].get("date") or "", hit[2].get("start") or 0))
        result = []
        for item, n, m, guide, covered, watchable in rows[offset : offset + limit]:
            out = {k: m.get(k) for k in ("id", "date", "stage", "round", "format", "status")}
            out.update(
                championship=item["id"],
                name=item["name"],
                number=n,
                watchable=watchable,
                link=f"#/torneo/{item['id']}" + (f"/{m['date']}/{m['id']}" if m.get("date") else ""),
            )
            if not covered:
                out.update(a=m.get("a"), b=m.get("b"))
            if show:
                out.update(score=m.get("score"), winner=m.get("winner"))
            if details:
                out["prev"] = m.get("prev") or []
                out["recordings"] = recordings(m, guide, show)
                if show:
                    out["maps"] = m.get("maps") or []
                    if m.get("rounds"):
                        out["rounds"] = m["rounds"]
            result.append(out)
        return {
            "matches": result,
            "total": len(rows),
            "offset": offset,
            "next": offset + limit if len(rows) > offset + limit else None,
            "spoilers": show,
        }


def recordings(match: dict[str, Any], guide: dict[str, Any], show: bool) -> list[dict[str, Any]]:
    """Verified links only. The number of game timestamps can itself reveal a score."""
    found = []
    for spot in match.get("in") or []:
        session = next(
            (s for s in guide.get("sessions") or [] if s["id"] == spot["session"] and s.get("checked")), None
        )
        if not session:
            continue
        row = {k: session.get(k) for k in ("url", "channel", "language", "source")}
        chapter = next((c for c in session.get("chapters") or [] if c.get("match") == match["id"]), {})
        if show:
            row["games"] = chapter.get("games") or []
        found.append({**row, "at": spot["at"], "exact": bool(chapter.get("exact")), "kind": "broadcast"})
    for video in match.get("vods") or []:
        if video.get("checked"):
            row = {k: video.get(k) for k in ("url", "channel", "language", "at", "source")}
            if show:
                row["games"] = video.get("games") or []
            found.append({**row, "kind": "match"})
    return found
