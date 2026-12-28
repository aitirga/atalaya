"""The official schedule and results of the esports PandaScore covers, for the day's briefing.

With `pandascore_token`, games listed in VIDEOGAMES get their matches, results and logos from
the provider. When enabled, the assistant uses these rows as facts for the daily briefing.

It also keeps every edition of each championship since years ago, with the moment each match really began:
what esports_archive.py needs to find a past championship and to jump to a match inside its broadcasts.

Only the top of each scene comes (tiers S, A and B), plus every match of whoever the house follows.
Rows come out in the shape the model answers in (esports_brief's _SCHEMA), so they go through the same
checks (esports_brief.clean); the logos go apart, by team name.
"""

from __future__ import annotations

import asyncio
import re
import time
from datetime import UTC, datetime, timedelta, tzinfo
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .esports import stream_link, words
from .hub import log

API = "https://api.pandascore.co"
VIDEOGAMES = {
    "lol": "lol",
    "sc2": "starcraft-2",
    "cs2": "csgo",
    "dota2": "dota2",
    "valorant": "valorant",
    "rl": "rl",
}  # esports.GAMES' key -> PandaScore's slug
# The games a house can add that PandaScore covers too, by the name they are added with (esports.words).
MORE_VIDEOGAMES = {
    "overwatch": "ow",
    "overwatch 2": "ow",
    "rainbow six siege": "r6siege",
    "rainbow 6 siege": "r6siege",
    "tom clancy s rainbow six siege": "r6siege",
    "tom clancy s rainbow six siege x": "r6siege",
    "rainbow six siege x": "r6siege",
    "call of duty": "codmw",
    "ea sports fc": "fifa",
    "mobile legends": "mlbb",
    "mobile legends bang bang": "mlbb",
    "honor of kings": "kog",
    "arena of valor": "kog",
    "starcraft brood war": "starcraft-brood-war",
    "starcraft": "starcraft-brood-war",
    "league of legends wild rift": "lol-wild-rift",
    "wild rift": "lol-wild-rift",
}
SLUGS = frozenset({*VIDEOGAMES.values(), *MORE_VIDEOGAMES.values()})
TIERS = frozenset({"s", "a", "b"})
LOGO_HOSTS = frozenset({"cdn.pandascore.co", "cdn-api.pandascore.co"})
MAX_TABLES = 3  # the standings of a game: the tournaments running now, or else the last one that had any
PER_PAGE = 100
MAX_PAGES = 6  # of an edition's matches: a league's whole season
MAX_BRACKETS = 16  # stages of an edition whose bracket is asked for
LEAGUES_SECONDS = 12 * 3600.0  # a game's leagues and their editions are asked again after this long
EDITION_TIERS = {"s": "top", "a": "major"}  # any other is minor
TIMEOUT = aiohttp.ClientTimeout(total=20)


# Leagues whose everyday name is another one.
LEAGUE_NAMES = {"Global StarCraft II League": "GSL", "LVP SL": "Superliga LVP"}


class PandaScoreError(RuntimeError):
    pass


class _TemporaryError(PandaScoreError):
    """A temporary response during a long import, with the provider's requested pause."""

    def __init__(self, status: int, path: str, retry: str | None) -> None:
        super().__init__(f"PandaScore answered {status} to {path}")
        self.delay = 60.0 if status == 429 else 3.0
        if retry:
            try:
                delay = int(retry) if retry.isdecimal() else parsedate_to_datetime(retry).timestamp() - time.time()
                self.delay = max(1.0, float(delay))
            except (TypeError, ValueError, OverflowError, OSError):
                pass  # malformed Retry-After: keep the fallback


def slug_of(key: str) -> str | None:
    """PandaScore's slug of a game: by its key in esports.GAMES, or the slug itself; None when not covered."""
    return VIDEOGAMES.get(key) or (key if key in SLUGS else None)


def _iso(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sides(match: dict[str, Any]) -> list[dict[str, Any]]:
    return [side.get("opponent") or {} for side in match.get("opponents") or []][:2]


def side_name(opponent: dict[str, Any]) -> str:
    """A team by its usual short name (G2, MKOI), a player by their name."""
    return str(opponent.get("acronym") or opponent.get("name") or "").strip()


def _followed(match: dict[str, Any], follows: list[str]) -> bool:
    wanted = {words(name) for name in follows}
    names = {words(str(o.get(key) or "")) for o in _sides(match) for key in ("acronym", "name", "slug")}
    return bool(wanted & (names - {""}))


def wanted(match: dict[str, Any], follows: list[str]) -> bool:
    """The top of the scene, and anything the house follows."""
    return str((match.get("tournament") or {}).get("tier") or "").lower() in TIERS or _followed(match, follows)


def event_of(match: dict[str, Any]) -> str:
    league = str((match.get("league") or {}).get("name") or "").strip()
    serie = (match.get("serie") or {}).get("full_name") or (match.get("serie") or {}).get("name") or ""
    serie = str(serie).strip()
    return f"{league} {serie}".strip() if serie and serie.casefold() not in league.casefold() else league


def broadcasts(match: dict[str, Any], language: str) -> list[dict[str, Any]]:
    """Keep alternatives in preference order for the player, with the original default first."""
    lang = "es" if language == "Spanish" else "en"

    def rank(row: dict[str, Any]) -> int:
        if row.get("official") and row.get("language") == lang:
            return 0
        if row.get("main"):
            return 1
        return 2 if row.get("official") else 3

    options = {}
    for stream in sorted((s for s in match.get("streams_list") or [] if isinstance(s, dict)), key=rank):
        url = stream_link(stream.get("raw_url"))
        if url:
            code = str(stream.get("language") or "").lower()
            options.setdefault(
                url,
                {
                    "url": url,
                    "language": code if len(code) == 2 and code.isalpha() else "",
                    "official": bool(stream.get("official")),
                },
            )
    return list(options.values())[:10]


def match_row(match: dict[str, Any], language: str) -> dict[str, Any] | None:
    """An announced match as the model would have written it, or None when its sides are not known yet."""
    start = match.get("scheduled_at") or match.get("begin_at")
    a, b = (side_name(o) for o in _sides(match)) if len(_sides(match)) == 2 else ("", "")
    if not (start and a and b):
        return None
    streams = broadcasts(match, language)
    games = match.get("number_of_games")
    return {
        "start": start,
        "a": a,
        "b": b,
        "title": None,
        "event": event_of(match),
        "stage": str((match.get("tournament") or {}).get("name") or "").strip() or None,
        "format": f"Bo{games}" if match.get("match_type") == "best_of" and games else None,
        "channel": streams[0]["url"] if streams else None,
        "streams": streams,
        "big": str((match.get("tournament") or {}).get("tier") or "").lower() == "s",
    }


def result_row(match: dict[str, Any], zone: tzinfo) -> dict[str, Any] | None:
    """A finished match as a result: its day where the house is, the score and who won."""
    sides = _sides(match)
    ended = match.get("end_at") or match.get("begin_at")
    if len(sides) != 2 or not ended or (match.get("forfeit") and not match.get("winner_id")):
        return None
    a, b = side_name(sides[0]), side_name(sides[1])
    if not (a and b):
        return None
    score = {r.get("team_id") or r.get("player_id"): r.get("score") for r in match.get("results") or []}
    ids = [side.get("id") for side in sides]
    points = [score.get(side_id) for side_id in ids]
    winner = match.get("winner_id")
    when = datetime.fromisoformat(str(ended).replace("Z", "+00:00")).astimezone(zone)
    return {
        "date": when.strftime("%Y-%m-%d"),
        "a": a,
        "b": b,
        "score": f"{points[0]}-{points[1]}" if None not in points else "",
        "winner": "a" if winner == ids[0] else "b" if winner == ids[1] else "draw" if match.get("draw") else "none",
        "event": event_of(match),
        "stage": str((match.get("tournament") or {}).get("name") or "").strip() or None,
        "broadcast": None,
    }


def logos_of(matches: list[dict[str, Any]]) -> dict[str, str]:
    """Each side's logo by the name it is shown with, only from PandaScore's image host."""
    found = {}
    for match in matches:
        for opponent in _sides(match):
            url, name = str(opponent.get("image_url") or ""), side_name(opponent)
            if name and urlsplit(url).scheme == "https" and urlsplit(url).hostname in LOGO_HOSTS:
                found.setdefault(name, url)
    return found


def _best_tiers(tournaments: list[dict[str, Any]]) -> dict[int, str]:
    order = {"top": 0, "major": 1, "minor": 2}
    found: dict[int, str] = {}
    for one in tournaments:
        serie = one.get("serie_id") or (one.get("serie") or {}).get("id")
        tier = EDITION_TIERS.get(str(one.get("tier") or "").lower(), "minor")
        if isinstance(serie, int) and order[tier] < order.get(found.get(serie, ""), 3):
            found[serie] = tier
    return found


def tournament_title(tournament: dict[str, Any]) -> str:
    """LEC Winter 2027 · Regular Season."""
    league = str((tournament.get("league") or {}).get("name") or "").strip()
    serie = (tournament.get("serie") or {}).get("full_name") or (tournament.get("serie") or {}).get("name") or ""
    event = f"{league} {serie}".strip() if serie and str(serie).casefold() not in league.casefold() else league
    name = str(tournament.get("name") or "").strip()
    return " · ".join(part for part in (event, name) if part)


def standing_row(entry: dict[str, Any]) -> dict[str, Any] | None:
    """One line of a table: the place, the side, and its wins and losses where the stage counts them."""
    team = entry.get("team") or entry.get("player") or {}
    name = side_name(team)
    if not name:
        return None
    logo = str(team.get("image_url") or "")
    wins, losses = entry.get("wins"), entry.get("losses")
    return {
        "rank": entry.get("rank") if isinstance(entry.get("rank"), int) else None,
        "team": name,
        "logo": logo if urlsplit(logo).scheme == "https" and urlsplit(logo).hostname in LOGO_HOSTS else None,
        "record": f"{wins}-{losses}" if isinstance(wins, int) and isinstance(losses, int) else None,
    }


def once(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The same two sides in the same tournament within a few hours are one match listed twice."""
    kept: list[dict[str, Any]] = []
    for row in rows:
        start = datetime.fromisoformat(str(row["start"]).replace("Z", "+00:00"))
        if not any(
            {row["a"], row["b"]} == {other["a"], other["b"]}
            and row["event"] == other["event"]
            and abs(datetime.fromisoformat(str(other["start"]).replace("Z", "+00:00")) - start) < timedelta(hours=3)
            for other in kept
        ):
            kept.append(row)
    return kept


def epoch(value: Any) -> int | None:
    try:
        return int(datetime.fromisoformat(str(value or "").replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


# A pairing that an earlier result decided: knowing who plays it tells who won before.
_DECIDED = re.compile(
    r"\b(?:quarter ?-?finals?|semi ?-?finals?|finals?|lower|upper|winners?|losers?|elimination|decider|"
    r"advancement|third place|3rd place|tie ?-?breaker|round (?:[2-9]|\d\d))\b",
    re.I,
)


def match_round(match: dict[str, Any]) -> str:
    """«Quarterfinal 2» of «Quarterfinal 2: NRG vs WB»; "" when the name is only its two sides."""
    name = str(match.get("name") or "")
    return " ".join(name.split(":", 1)[0].split())[:40] if ":" in name else ""


def _maps(match: dict[str, Any], ids: list[Any]) -> list[dict[str, Any]]:
    """Keep actual games even without a clock. A scheduled Bo5 is not five games played."""
    found = {}
    for game in match.get("games") or []:
        if not isinstance(game, dict):
            continue
        n = game.get("position")
        if type(n) is not int or not 1 <= n <= 100:
            continue
        begin = epoch(game.get("begin_at"))
        done = game.get("status") == "finished" or game.get("finished") is True
        if not done and (not begin or game.get("status") in ("not_started", "canceled", "postponed")):
            continue
        winner = (game.get("winner") or {}).get("id") if done else None
        found[n] = {
            "id": f"psg{game['id']}" if type(game.get("id")) is int else None,
            "n": n,
            "start": begin,
            "end": epoch(game.get("end_at")) if done else None,
            "seconds": game.get("length") if type(game.get("length")) is int else None,
            "winner": ("a" if winner == ids[0] else "b") if winner and winner in ids else None,
            "status": "over" if done or match.get("status") == "finished" else "live",
        }
    return [found[n] for n in sorted(found)]


def edition_match(match: dict[str, Any], *, include_inactive: bool = False) -> dict[str, Any] | None:
    """One match of an edition with the moment it (and each of its games) began, or None when it was not played
    nor is to be. `spoiler`: who plays it gives away an earlier result."""
    status = match.get("status")
    begin = epoch(match.get("begin_at") or match.get("scheduled_at"))
    inactive = status in ("postponed", "canceled")
    if begin is None or (status not in ("finished", "running", "not_started") and not (inactive and include_inactive)):
        return None
    sides = [*_sides(match), {}, {}][:2]
    a, b = side_name(sides[0]), side_name(sides[1])
    if not inactive and status != "not_started" and not (a and b):
        return None
    stage = " ".join(str((match.get("tournament") or {}).get("name") or "").split())[:40]
    which = match_round(match)
    score = {r.get("team_id") or r.get("player_id"): r.get("score") for r in match.get("results") or []}
    points = [score.get(side.get("id")) for side in sides]
    ids = [side.get("id") for side in sides]
    games = match.get("number_of_games")
    done = status == "finished"
    winner = match.get("winner_id") if done else None
    full = [str(side.get("name") or "").strip() for side in sides]
    maps = [] if inactive else _maps(match, ids)
    return {
        "id": f"ps{match.get('id')}",
        "stage": stage or None,
        "round": which or None,
        "begin": begin,
        "until": epoch(match.get("end_at")) if done else None,
        "status": status if inactive else {"finished": "over", "running": "live"}.get(str(status), "soon"),
        "estimated": not bool(match.get("begin_at")),
        "a": a or "TBD",
        "b": b or "TBD",
        "names": [[name for name in pair if name] for pair in ((a, full[0]), (b, full[1]))],
        "logos": [
            url if urlsplit(url).scheme == "https" and urlsplit(url).hostname in LOGO_HOSTS else None
            for url in (str(side.get("image_url") or "") for side in sides)
        ],
        "format": f"Bo{games}" if match.get("match_type") == "best_of" and games else None,
        "spoiler": bool(_DECIDED.search(which) or (not which and _DECIDED.search(f"{stage} {_playoffs(stage)}"))),
        "score": f"{points[0]}-{points[1]}" if done and None not in points else None,
        "winner": None if not winner else "a" if winner == ids[0] else "b" if winner == ids[1] else None,
        "maps": maps,
        "games": [one["start"] for one in maps if one["start"] is not None],
        "streams": [
            url
            for stream in match.get("streams_list") or []
            if isinstance(stream, dict) and (url := stream_link(stream.get("raw_url")))
        ][:12],
    }


def _bracketed(matches: list[dict[str, Any]]) -> dict[str, int]:
    """The matches whose stage (PandaScore's tournament) is drawn as a bracket: {match: stage}."""
    stages = {f"ps{match.get('id')}": match.get("tournament") or {} for match in matches}
    return {key: s["id"] for key, s in stages.items() if s.get("has_bracket") and isinstance(s.get("id"), int)}


def _playoffs(stage: str) -> str:
    """A match of the playoffs whose name says no round was decided by the stage before."""
    return "finals" if "playoff" in stage.casefold() else ""


def edition(league: dict[str, Any], serie: dict[str, Any]) -> dict[str, Any] | None:
    """One edition of a league («Worlds» + «2023») as a tournament of the list, or None without its dates."""
    start = str(serie.get("begin_at") or "")[:10]
    if not re.fullmatch(r"\d{4}-\d\d-\d\d", start) or not isinstance(serie.get("id"), int):
        return None
    end = str(serie.get("end_at") or "")[:10]
    name = " ".join(str(league.get("name") or "").split())
    name = LEAGUE_NAMES.get(name, name)
    full = " ".join(str(serie.get("full_name") or serie.get("name") or "").split())
    title = f"{name} {full}".strip() if full.casefold() not in name.casefold() else name
    if not re.search(r"\b(?:19|20)\d\d\b", title):
        title = f"{title} {start[:4]}"
    return {
        "name": title[:70],
        "start": start,
        "end": end if end >= start else start,
        "official": {"league": league.get("id"), "serie": serie["id"], "name": name},
    }


class PandaScore:
    def __init__(self, token: str) -> None:
        self.token = token.strip()
        self._leagues: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._session: aiohttp.ClientSession | None = None
        self._import_lock = asyncio.Lock()
        self._import_after = 0.0

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=TIMEOUT)
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def leagues(self, key: str) -> list[dict[str, Any]]:
        """Every league of the game with its editions: [{id, name, series: [{id, full_name, begin_at, end_at}]}]."""
        slug = slug_of(key)
        if slug is None:
            return []
        kept = self._leagues.get(slug)
        if kept and kept[0] > time.monotonic():
            return kept[1]
        found: list[dict[str, Any]] = []
        for page in range(1, MAX_PAGES + 2):
            rows = await self._get(f"/{slug}/leagues", {"per_page": str(PER_PAGE), "page": str(page)})
            if page > MAX_PAGES and rows:
                raise PandaScoreError("too many leagues to list this game in full")
            found += rows
            if len(rows) < PER_PAGE:
                break
        self._leagues[slug] = (time.monotonic() + LEAGUES_SECONDS, found)
        return found

    async def _import_get(self, path: str, params: dict[str, str]) -> list[dict[str, Any]]:
        """Pace a season's fixtures and brackets together. Interactive lookups never wait on this lock."""
        retries = 2
        while True:
            async with self._import_lock:
                wait = self._import_after - time.monotonic()
                if wait > 120:
                    raise PandaScoreError("PandaScore requested a longer pause before retrying the import")
                if wait > 0:
                    await asyncio.sleep(wait)
                self._import_after = time.monotonic() + 1
                try:
                    return await self._get(path, params)
                except (_TemporaryError, aiohttp.ClientConnectionError, TimeoutError) as error:
                    delay = error.delay if isinstance(error, _TemporaryError) else 3
                    self._import_after = time.monotonic() + delay
                    if not retries:
                        raise
                    retries -= 1

    async def edition_matches(
        self, key: str, serie: int, *, include_inactive: bool = False, background: bool = False
    ) -> list[dict[str, Any]]:
        """The matches of one edition, in the order they were played (edition_match)."""
        slug = slug_of(key)
        if slug is None:
            return []
        found: list[dict[str, Any]] = []
        stages: dict[str, int] = {}  # the match -> its stage, for those drawn as a bracket
        get = self._import_get if background else self._get
        for page in range(1, MAX_PAGES + 2):
            asked = {"filter[serie_id]": str(serie), "per_page": str(PER_PAGE), "page": str(page), "sort": "begin_at"}
            rows = await get(f"/{slug}/matches", asked)
            if page > MAX_PAGES and rows:
                raise PandaScoreError("too many matches to import this edition in full")
            found += [row for match in rows if (row := edition_match(match, include_inactive=include_inactive))]
            stages |= _bracketed(rows)
            if len(rows) < PER_PAGE:
                break
        unique = {row["id"]: row for row in found}
        return await self._drawn(sorted(unique.values(), key=lambda row: row["begin"]), stages, importing=background)

    async def _drawn(
        self, matches: list[dict[str, Any]], stages: dict[str, int], *, importing: bool = False
    ) -> list[dict[str, Any]]:
        """The matches with the ones each comes from (`prev`: [[id, "winner" or "loser"]]). Those of a bracket that did
        not answer go without `prev`, so it is asked again another time."""

        async def one(stage: int) -> list[dict[str, Any]] | None:
            try:
                get = self._import_get if importing else self._get
                return await get(f"/tournaments/{stage}/brackets", {"per_page": str(PER_PAGE)})
            except (PandaScoreError, aiohttp.ClientError, TimeoutError) as error:
                log.info("esports: PandaScore did not say the bracket %s: %s", stage, error)
                return None

        asked = list(dict.fromkeys(stages.values()))[:MAX_BRACKETS]
        answers = dict(zip(asked, await asyncio.gather(*(one(stage) for stage in asked)), strict=True))
        found: dict[str, list[list[str]]] = {}
        for rows in answers.values():
            for match in rows or []:
                found[f"ps{match.get('id')}"] = [
                    [f"ps{prev['match_id']}", prev["type"]]
                    for prev in match.get("previous_matches") or []
                    if isinstance(prev, dict) and prev.get("match_id") and prev.get("type") in ("winner", "loser")
                ]
        silent = {match for match, stage in stages.items() if stage in answers and answers[stage] is None}
        return [m if m["id"] in silent else {**m, "prev": found.get(m["id"], [])} for m in matches]

    async def tiers(self, key: str, series: list[int]) -> dict[int, str]:
        """How big each edition is («top», «major», «minor»), by its best tournament."""
        slug = slug_of(key)
        if slug is None or not series:
            return {}
        asked = {"filter[serie_id]": ",".join(str(one) for one in series), "per_page": str(PER_PAGE)}
        return _best_tiers(await self._get(f"/{slug}/tournaments", asked))

    async def of_year(self, key: str, year: int) -> dict[int, str]:
        """The editions of the top two tiers that began in `year`: {serie id: tier}."""
        slug = slug_of(key)
        if slug is None:
            return {}
        asked = {
            "filter[tier]": "s,a",
            "range[begin_at]": f"{year}-01-01T00:00:00Z,{year}-12-31T23:59:59Z",
            "per_page": str(PER_PAGE),
        }
        # A tournament here is just one stage. A single edition can occupy many rows.
        found: list[dict[str, Any]] = []
        for page in range(1, 21):
            rows = await self._get(f"/{slug}/tournaments", {**asked, "page": str(page)})
            found.extend(rows)
            if len(rows) < PER_PAGE:
                return _best_tiers(found)
        raise PandaScoreError("too many stages to list this year in full")

    async def standings(self, key: str) -> list[dict[str, Any]]:
        """The tables of the game's top tournaments running now, or else of the last ones that had one.

        [{id, title, rows: [{rank, team, logo, record}]}]. A playoff with no team placed yet has none.
        """
        slug = slug_of(key)
        if slug is None:
            return []
        running = await self._get(f"/{slug}/tournaments/running", {"per_page": "50"})
        top = [t for t in running if str(t.get("tier") or "").lower() in TIERS]
        tables = await self._tables(top)
        if not tables:
            gone = await self._get(
                f"/{slug}/tournaments/past", {"per_page": "10", "sort": "-end_at", "filter[tier]": "s,a"}
            )
            tables = await self._tables(gone)
        return tables[:MAX_TABLES]

    async def _tables(self, tournaments: list[dict[str, Any]]) -> list[dict[str, Any]]:
        tables = []
        for tournament in tournaments:
            if len(tables) >= MAX_TABLES or not isinstance(tournament.get("id"), int):
                break
            try:
                entries = await self._get(f"/tournaments/{tournament['id']}/standings", {})
            except PandaScoreError as error:
                if "refused the token" in str(error):
                    raise
                continue  # 404: no table yet
            rows = [row for entry in entries if (row := standing_row(entry))]
            if rows:
                tables.append({"id": tournament["id"], "title": tournament_title(tournament), "rows": rows[:24]})
        return tables

    async def _get(self, path: str, params: dict[str, str]) -> list[dict[str, Any]]:
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        async with self.session().get(f"{API}{path}", params=params, headers=headers) as response:
            if response.status in (401, 403):
                raise PandaScoreError("PandaScore refused the token (pandascore_token)")
            if response.status in (408, 429, 500, 502, 503, 504):
                raise _TemporaryError(response.status, path, response.headers.get("Retry-After"))
            if response.status != 200:
                raise PandaScoreError(f"PandaScore answered {response.status} to {path}")
            found = await response.json()
        return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []

    async def facts(
        self,
        key: str,
        follows: list[str],
        now: float,
        zone: tzinfo,
        *,
        language: str = "Spanish",
        ahead_days: int = 7,
        behind_days: int = 4,
    ) -> dict[str, Any] | None:
        """{matches, results, logos} of that game, or None when PandaScore does not cover it."""
        slug = slug_of(key)
        if slug is None:
            return None
        moment = datetime.fromtimestamp(now, UTC)
        coming = f"{_iso(moment)},{_iso(moment + timedelta(days=ahead_days + 1))}"
        gone = f"{_iso(moment - timedelta(days=behind_days))},{_iso(moment)}"
        page = {"per_page": str(PER_PAGE)}
        running, upcoming, past = await asyncio.gather(
            self._get(f"/{slug}/matches/running", page),
            self._get(f"/{slug}/matches/upcoming", {**page, "sort": "begin_at", "range[begin_at]": coming}),
            self._get(f"/{slug}/matches/past", {**page, "sort": "-end_at", "range[end_at]": gone}),
        )
        playing = [m for m in running + upcoming if wanted(m, follows)]
        played = [m for m in past if wanted(m, follows) and m.get("status") == "finished"]
        return {
            "matches": once([row for m in playing if (row := match_row(m, language))]),
            "results": [row for m in played if (row := result_row(m, zone))],
            "logos": logos_of(playing + played),
            "names": {
                side_name(side): str(side["name"])[:80]
                for match in playing + played
                for side in _sides(match)
                if side_name(side) and side.get("name")
            },
        }
