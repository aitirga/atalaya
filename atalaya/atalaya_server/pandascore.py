"""The official schedule and results of the esports PandaScore covers, for the day's briefing.

With `pandascore_token`, games listed in VIDEOGAMES get their matches, results and logos from
the provider. When enabled, the assistant uses these rows as facts for the daily briefing.

Only the top of each scene comes (tiers S, A and B), plus every match of whoever the house follows.
Rows come out in the shape the model answers in (esports_brief's _SCHEMA), so they go through the same
checks (esports_brief.clean); the logos go apart, by team name.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta, tzinfo
from typing import Any
from urllib.parse import urlsplit

import aiohttp

from .esports import stream_link, words

API = "https://api.pandascore.co"
VIDEOGAMES = {
    "lol": "lol",
    "sc2": "starcraft-2",
    "cs2": "csgo",
    "dota2": "dota2",
    "valorant": "valorant",
}  # esports.GAMES' key -> PandaScore's slug
TIERS = frozenset({"s", "a", "b"})
LOGO_HOSTS = frozenset({"cdn.pandascore.co", "cdn-api.pandascore.co"})
MAX_TABLES = 3  # the standings of a game: the tournaments running now, or else the last one that had any
PER_PAGE = 100
TIMEOUT = aiohttp.ClientTimeout(total=20)


class PandaScoreError(RuntimeError):
    pass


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


class PandaScore:
    def __init__(self, token: str) -> None:
        self.token = token.strip()
        self._session: aiohttp.ClientSession | None = None

    def session(self) -> aiohttp.ClientSession:
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=TIMEOUT)
        return self._session

    async def close(self) -> None:
        if self._session is not None:
            await self._session.close()

    async def standings(self, key: str) -> list[dict[str, Any]]:
        """The tables of the game's top tournaments running now, or else of the last ones that had one.

        [{id, title, rows: [{rank, team, logo, record}]}]. A playoff with no team placed yet has none.
        """
        slug = VIDEOGAMES.get(key)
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
        slug = VIDEOGAMES.get(key)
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
