"""The broadcasts of a championship, day by day, however long ago it was played, and its other editions.

Nothing here asks the AI. Three things that are on the web are put together:

- The editions of each championship and their matches, with the moment every match really began, from
  PandaScore (pandascore.py) for the games it covers: «Worlds» since 2014.
- The whole broadcasts still on YouTube, found by searching everything and inside the channels that keep
  them (Game.library, Game.archives), and on Twitch while it keeps them. A video is only taken when its own
  page says it was broadcast on a day of the championship and its title (or the sides it names) is of it.
- A broadcast began at a known moment and so did each match: the difference is where the match is inside the
  video. That holds only for a video nobody trimmed (it is as long as the broadcast was); for a trimmed one
  only the chapters its description gives are used.

A championship's days come from its matches: those that follow one another make a day, dated when the first
began, so a night that goes past midnight is one day. Days without a video are searched again by who played.

Titles of the sites can give a result away: the page shows `label` («Day 3», «Board 1»), made of words that
tell nothing, and the title itself only with spoilers on.

`Archive` keeps what it found of each tournament in data/esports/archive.json.
"""

from __future__ import annotations

import asyncio
import math
import re
from collections.abc import Callable
from datetime import date, datetime, timedelta, tzinfo
from typing import Any

import aiohttp

from .content_search import SKIPPED, matcher
from .esports import Esports, EsportsError, Game, channel_of, stream_link, title_language, words
from .hub import log
from .pandascore import PandaScoreError, edition

MAX_EDITIONS = 24  # offered of a championship, or found by one search
MAX_ARCHIVES = 60  # tournaments whose broadcasts are kept
MAX_CHECKED = 40  # videos asked of their site in each round
MAX_SESSIONS = 160  # whole broadcasts kept of one tournament
MAX_REFUSED = 400  # videos already asked that were not of it
MAX_CHAPTERS = 40
ROUND_QUERIES = 16
CUT_SECONDS = 1200  # a search YouTube cut short is made again this much later
AGAIN_SECONDS = 600.0  # «Buscar más directos», at most this often per tournament
DAY_GAP = 5 * 3600  # matches further apart than this are of different days
DAY_LENGTH = 16 * 3600
LEAD_SECONDS = 15  # a jump lands this much before the match begins
LATE_SECONDS = 900  # a broadcast that began this much after its first match still has it from the start
TRIMMED_SECONDS = 120  # a video this much shorter than its broadcast was trimmed: its moments are unknown
LONG_SECONDS = 1800
TWITCH_DAYS = 75  # Twitch keeps a channel's broadcasts some weeks
PER_LANGUAGE = 3  # versions of one day kept in each of the house's languages
OTHER_LANGUAGES = 2  # and in any other, only for a day with none in the house's

# The names one championship goes by, the most telling first: what a title or a person may say. The first
# group with a name whose words are all in what is said is the one, so the narrow ones go before the wide.
SAME: dict[str, tuple[tuple[str, ...], ...]] = {
    "lol": (
        ("Esports World Cup", "EWC"),
        ("Mid-Season Invitational", "MSI"),
        ("Worlds", "Mundial", "Mundiales", "Campeonato Mundial", "World Championship"),
        ("EMEA Masters", "European Masters"),
        ("Superliga", "LVP SL"),
    ),
    "chess": (
        ("Esports World Cup", "EWC"),
        ("World Rapid Blitz", "Rapid Blitz", "Rápidas Blitz", "World Blitz", "World Rapid", "Mundial Blitz"),
        ("Women's Candidates", "Candidatas"),
        ("Candidates", "Candidatos"),
        ("Speed Chess Championship", "SCC"),
        ("Chess Olympiad", "Olimpiada", "Olympiad"),
        ("Grand Swiss", "Gran Suizo"),
        ("Tata Steel",),
        ("Freestyle Chess", "Freestyle Grand Slam"),
        ("FIDE World Cup", "Chess World Cup", "Copa Mundo Ajedrez", "Copa Mundial Ajedrez"),
        ("World Chess Championship", "World Championship", "Mundial Ajedrez", "Campeonato Mundo Ajedrez"),
    ),
    "sc2": (
        ("Esports World Cup", "EWC"),
        ("Global StarCraft II League", "GSL", "Code S"),
        ("HomeStory Cup", "HSC"),
        ("ESL SC2 Masters", "DH SC2 Masters", "DreamHack SC2"),
        ("IEM Katowice", "IEM", "Intel Extreme Masters"),
        ("WCS Global Finals", "BlizzCon"),
        ("RSL Revival", "RSL"),
    ),
    "valorant": (("Champions Tour", "VCT", "Valorant Champions"),),
    "dota2": (("The International", "TI"),),
    "rl": (("RLCS World Championship", "Rocket League World Championship", "RLCS Worlds"), ("RLCS",)),
}
# Organisers of several games at once: a title with only their name has to say which game it is.
SHARED = frozenset({"esports world cup", "iem katowice", "wcs global finals"})
# How a title says which game it is, and what is added to a search so it finds that one.
SAID = {
    "lol": ("league of legends", "lol", "leagueoflegends"),
    "chess": ("chess", "ajedrez", "fide"),
    "sc2": ("starcraft", "sc2"),
    "valorant": ("valorant", "vct"),
    "cs2": ("counter strike", "cs2", "csgo", "cs go"),
    "dota2": ("dota", "dota2"),
    "rl": ("rocket league", "rlcs"),
}
OTHER_GAMES = (
    "teamfight",
    "tft",
    "apex",
    "fortnite",
    "overwatch",
    "rainbow six",
    "pubg",
    "free fire",
    "pokemon",
    "cricket",
    "t20",
)
OTHER_GAMES += ("street fighter", "tekken", "honor of kings", "wild rift", "call of duty", "mobile legends")
SPANISH_STAGE = {
    "quarterfinal": "cuartos de final",
    "swiss": "fase suiza",
    "group": "fase de grupos",
    "final": "gran final",
}
# The same, as a channel's own titles say it: what is searched inside it for the days it still lacks.
INSIDE_STAGE = {"play in": "play-in", "group": "swiss", "playoffs": "playoffs día", "quarterfinal": "cuartos"}
INSIDE_STAGE |= {"semifinal": "semifinal", "regular": "semana"}
SEASON = {"primavera": "spring", "verano": "summer", "invierno": "winter", "otono": "fall", "autumn": "fall"}
# Words of a search that only say it is of the past.
PAST_WORDS = SKIPPED | {
    *("pasado", "pasados", "pasada", "pasadas", "anterior", "anteriores", "edicion", "ediciones", "historico"),
    *("torneo", "torneos", "temporada", "temporadas", "campeonatos", "viejo", "viejos", "antiguo", "antiguos"),
    *("past", "previous", "old", "edition", "editions", "tournament", "tournaments", "seasons", "directos", "ano"),
}
GENERIC = {"international", "internacional", "festival", "open", "tournament", "torneo", "chess", "ajedrez", "cup"}
GENERIC |= {"championship", "campeonato", "league", "invitational", "the", "de", "del", "of", "and", "y"}

# Not a broadcast of the championship, whatever its name says.
_OTHER_THING = re.compile(
    r"\b(?:highlights?|resumen|recap|trailer|teaser?|top \d+|best (?:of|moments|plays)|mejores (?:jugadas|momentos)|"
    r"podcast|pondcast|reacci[oó]n|reaction|draw show|sorteo|24/7|rerun|marathon|vertical stream|tier list|"
    r"documentary|documental|press conference|rueda de prensa|preview show|predictions?)\b",
    re.I,
)
_LATER_GAME = re.compile(r"\b(?:game|mapa?|partida|juego|set)\s*#?\s*[2-9]\b", re.I)
_YEAR = re.compile(r"\b(?:19|20)\d\d\b")


# -- names ------------------------------------------------------------------------------------------


def has_words(said: str, wanted: str) -> bool:
    """Whether every word of `wanted` is a word of `said` (both as esports.words leaves them)."""
    text = f" {said} "
    return bool(wanted) and all(f" {word} " in text for word in wanted.split())


def group_of(game: str, name: Any) -> tuple[str, ...] | None:
    """The championship a name is of, by the names it goes by («Mundial 2023» -> Worlds…); None when unknown."""
    said = words(str(name or ""))
    return next((group for group in SAME.get(game, ()) if any(has_words(said, words(one)) for one in group)), None)


def core(name: Any) -> str:
    """A tournament's name without its year, season or edition: «XIII Sunway Sitges Open 2026» -> «sunway sitges»."""
    head = re.split(r":| [-–|·] ", str(name or ""), maxsplit=1)[0]
    text = re.sub(r"\b(?:split|season|temporada|week|semana)\s*\d+\b", " ", words(_YEAR.sub(" ", head)))
    kept = [
        word
        for word in text.split()
        if word not in SEASON
        and word not in {"spring", "summer", "winter", "fall", "split", "season", "temporada", "edition", "edicion"}
        and not re.fullmatch(r"[ivx]{2,}|x|\d+(?:st|nd|rd|th)", word)
    ]
    telling = [word for word in kept if word not in GENERIC]
    return " ".join(telling if len(telling) >= 2 else kept)


def names_of(game: str, item: dict[str, Any]) -> list[str]:
    """What broadcasts of this tournament call it, the most telling first."""
    official = (item.get("official") or {}).get("name")
    group = group_of(game, official or "") or group_of(game, item.get("name"))
    said = [*(group or ()), *([official] if official and not group else []), core(item.get("name"))]
    said += [str(one) for one in item.get("aliases") or []]
    found: dict[str, str] = {}
    for name in said:
        short = core(name) if name not in (group or ()) else words(name)
        if len(short) >= 2 and short not in GENERIC:
            found.setdefault(short, " ".join(_YEAR.sub(" ", str(name)).split()))
    return list(found.values())[:8]


def of_game(game: str, info: Game | None, title: str) -> bool | None:
    """Whether a title says it is of this game (True) or of another one (False); None when it does not say."""
    said = words(title)
    mine = SAID.get(game) or ((words(info.name),) if info else ())
    if any(has_words(said, words(one)) for one in mine):
        return True
    others = [one for key, group in SAID.items() if key != game for one in group]
    return False if any(f" {one} " in f" {said} " for one in (*others, *OTHER_GAMES)) else None


def sides_in(title: str, match: dict[str, Any]) -> bool:
    """Whether a title names the two sides of a match, by their short or their full names."""
    said = words(title)
    return len(match.get("names") or []) == 2 and all(
        any(len(words(name)) >= 2 and has_words(said, words(name)) for name in side) for side in match["names"]
    )


# -- what a title says without giving anything away -------------------------------------------------

_LABELS: tuple[tuple[str, str], ...] = (
    (r"play ?-?ins?", "Play-In"),
    (r"swiss(?: stage)?|fase suiza|formato suizo", "Swiss stage"),
    (r"group stage|fase de grupos", "Group stage"),
    (r"(?:group|grupo) ([a-h])\b", "Group {}"),
    (r"(?:quarter ?-?finals?|cuartos(?: de final)?|ro ?\.?8|round of 8)", "Quarterfinals"),
    (r"(?:semi ?-?finals?|semifinales|semis|ro ?\.?4)", "Semifinals"),
    (r"(?:grand finals?|gran final|finals day|final day)", "Grand final"),
    (r"(?:ro ?\.?|round of )(16|20|24|32)", "Round of {}"),
    (r"(?:week|semana|w)\s?(\d{1,2})\b", "Week {}"),
    (r"(?:round|ronda|rd\.?|r)\s?(\d{1,2})\b", "Round {}"),
    (r"(?:day|d[ií]a|jornada|d)\s?(\d{1,2})\b", "Day {}"),
    (r"rapid|r[aá]pidas", "Rapid"),
    (r"blitz", "Blitz"),
    (r"(?:board|tablero|stream|canal)\s?([a-d]|\d{1,2})\b", "Board {}"),
    (r"women|femenino|mujeres", "Women"),
)


def label_of(title: str) -> list[str]:
    """The parts of a title that say which broadcast it is and never how it went: [«Swiss stage», «Day 3»]."""
    found: list[str] = []
    text = title
    for pattern, said in _LABELS:
        hit = re.search(rf"\b(?:{pattern})", text, re.I)
        if hit:
            part = next((group for group in hit.groups() if group), "")
            found.append(said.format(part.upper()))
    if any(one.startswith("Round of ") for one in found):
        found = [one for one in found if not re.fullmatch(r"Round \d+", one)]
    if "Rapid" in found and "Blitz" in found:  # the event's own name, not one of its days
        rest = [one for one in ("Rapid", "Blitz") if len(re.findall(rf"\b{one}\b", title, re.I)) > 1]
        found = [one for one in found if one not in ("Rapid", "Blitz") or one in rest]
    return found[:4]


_SCRIPTS = (("ko", "\uac00-\ud7a3"), ("ja", "\u3040-\u30ff"), ("zh", "\u4e00-\u9fff"), ("ru", "\u0400-\u04ff"))
_SCRIPTS += (("th", "\u0e00-\u0e7f"), ("ar", "\u0600-\u06ff"), ("el", "\u0370-\u03ff"))
_SPOKEN = (
    ("vi", {"chung", "ket", "tuan", "ngay", "vong", "ban", "cktg", "binh", "luan"}),
    ("pt", {"quartas", "rodada", "vivo", "ao", "semifinais", "portugues", "cblol", "brasil", "mundialito"}),
    ("fr", {"jour", "semaine", "francais", "groupe", "finale", "quarts", "journee", "contre"}),
    ("de", {"tag", "woche", "deutsch", "gruppe", "viertelfinale", "halbfinale", "kommentar"}),
    ("it", {"giornata", "italiano", "settimana", "partita", "ottavi"}),
    ("tr", {"turkce", "canli", "gun", "hafta", "yayini"}),
    ("es", {"dia", "jornada", "semana", "cuartos", "directo", "espanol", "castellano", "ronda", "partida", "fase"}),
    ("es", {"grupos", "mundial", "torneo", "ajedrez", "gran", "semifinales", "candidatos", "completo", "completa"}),
    ("en", {"day", "week", "round", "live", "group", "stage", "finals", "final", "full", "board", "game", "playoffs"}),
)
_CODES = {"eng": "en", "esp": "es", "spa": "es", "cas": "es", "fra": "fr", "ger": "de", "kor": "ko", "por": "pt"}


def spoken_in(title: str, channel: str = "") -> str:
    """The language a broadcast is in as its title says it, near enough: «[ENG]», its script, its words; or ""."""
    found = re.search(r"[\[(]\s*([A-Za-z]{3})\s*[\])]", title)
    if found and found.group(1).lower() in _CODES:
        return _CODES[found.group(1).lower()]
    if code := title_language(title):
        return code
    for code, span in _SCRIPTS:
        if len(re.findall(f"[{span}]", f"{title} {channel}")) >= 2:
            return code
    said = set(words(title).split())
    for code, telling in _SPOKEN:
        if len(said & telling) >= (1 if code in ("es", "en") else 2):
            return code
    return ""


# -- editions --------------------------------------------------------------------------------------


def same_league(game: str, item: dict[str, Any], league: str) -> bool:
    """Whether a tournament of the list, by its name, is one of that league's."""
    mine = group_of(game, (item.get("official") or {}).get("name") or item.get("name"))
    theirs = group_of(game, league)
    if mine or theirs:
        return mine == theirs
    said, short = words(str(item.get("name") or "")), words(league)
    return has_words(said, short) or (len(core(league).split()) >= 2 and has_words(said, core(league)))


def days_apart(one: str, other: str) -> int:
    return abs((date.fromisoformat(one) - date.fromisoformat(other)).days)


def days_since(day: str, today: date) -> int:
    return (today - date.fromisoformat(day)).days


def edition_for(game: str, item: dict[str, Any], leagues: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The official edition a tournament of the list is: its league by the name, the nearest by the dates."""
    known = (item.get("official") or {}).get("serie")
    best: tuple[int, dict[str, Any]] | None = None
    for league in leagues:
        name = str(league.get("name") or "")
        if known is None and not same_league(game, item, name):
            continue
        for serie in league.get("series") or []:
            if known is not None and serie.get("id") != known:
                continue
            found = edition(league, serie)
            if found is None:
                continue
            if known is not None:
                return found
            apart = days_apart(found["start"], item["start"]) + days_apart(found["end"], item["end"])
            inside = found["start"] <= item["start"] and item["end"] <= found["end"]
            if (apart <= 14 or inside) and (best is None or apart < best[0]):
                best = (apart, found)
    return best[1] if best else None


def editions_of(league_id: Any, leagues: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every edition of a league, the newest first, its qualifiers left out."""
    league = next((one for one in leagues if one.get("id") == league_id), None)
    if league is None:
        return []
    found = [edition(league, serie) for serie in league.get("series") or []]
    kept = [one for one in found if one and not re.search(r"qualifier|promotion", one["name"], re.I)]
    return sorted(kept, key=lambda one: one["start"], reverse=True)


def search_editions(
    game: str,
    leagues: list[dict[str, Any]],
    query: str,
    of_year: dict[int, str] | None = None,
    *,
    limit: int | None = MAX_EDITIONS,
) -> list[dict[str, Any]]:
    """The editions a search names («Worlds 2023», «LEC verano 2024»), the newest first. With only a year,
    the ones in `of_year` (that year's biggest)."""
    said = words(query)
    years = set(_YEAR.findall(said))
    group = group_of(game, said)
    aliases = {word for name in group or () for word in words(name).split()}
    rest = [SEASON.get(word, word) for word in said.split() if word not in years and word not in PAST_WORDS]
    rest = [word for word in rest if word not in aliases]
    if not years and not group and not rest:
        return []

    def looked(loose: bool) -> list[dict[str, Any]]:
        matches = matcher(" ".join(rest), loose=loose)
        found = []
        for league in leagues:
            name = str(league.get("name") or "")
            if group and group_of(game, name) != group:
                continue
            for serie in league.get("series") or []:
                one = edition(league, serie)
                if one is None or (years and not years & {one["start"][:4], one["end"][:4]}):
                    continue
                if not group and not rest and one["official"]["serie"] not in (of_year or {}):
                    continue
                if matches(one["name"], league.get("slug")):
                    found.append(one)
        return found

    found = looked(False) or (looked(True) if rest else [])
    asked = re.search(r"qualif|clasific|promotion|promocion", said)
    found = [one for one in found if asked or not re.search(r"qualifier|promotion", one["name"], re.I)]
    return sorted(found, key=lambda one: one["start"], reverse=True)[:limit]


# -- days ------------------------------------------------------------------------------------------


def dated(matches: list[dict[str, Any]], zone: tzinfo) -> list[dict[str, Any]]:
    """The matches with the day each belongs to: those that follow one another are one day's, the first's."""
    found, first, last = [], 0, 0
    for match in sorted(matches, key=lambda one: one["begin"]):
        if not found or match["begin"] - last > DAY_GAP or match["begin"] - first > DAY_LENGTH:
            first = match["begin"]
        last = max(match["begin"], match.get("until") or 0) if match["begin"] >= last else last
        found.append({**match, "date": datetime.fromtimestamp(first, zone).date().isoformat()})
    return found


def covered(video: dict[str, Any], matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The matches that began while a broadcast was on."""
    start, seconds = video.get("start"), video.get("seconds")
    if not start or not seconds:
        return []
    fixtures = video.get("fixtures")
    return [
        m
        for m in matches
        if -LATE_SECONDS <= m["begin"] - start < seconds - 60
        and m["status"] in ("over", "live")
        and (fixtures is None or m["id"] in fixtures)
    ]


def unopposed(match: dict[str, Any], matches: list[dict[str, Any]]) -> bool:
    """Is there a single board on air? Allow up to a minute of overlap in provider clocks."""
    for other in matches:
        if other["id"] == match["id"] or other.get("status") in ("soon", "postponed", "canceled"):
            continue
        first, second = sorted((match, other), key=lambda m: m["begin"])
        if (
            second["begin"] - first["begin"] < 60
            or (first.get("until") or first["begin"] + 3600) > second["begin"] + 60
        ):
            return False
    return True


def _named_group(title: str, assigned: list[dict[str, Any]]) -> bool:
    """Some finished groups only have scheduled starts. The stream must name
    the group and all its participants, and the times must be sequential.
    These chapters are labelled as estimates, never as exact map markers.
    """
    group = words(assigned[0].get("stage") or "") if assigned else ""
    return bool(
        re.fullmatch(r"group [a-h]", group)
        and has_words(words(title), group)
        and len(assigned) >= 3
        and all(m.get("estimated") and words(m.get("stage") or "") == group and sides_in(title, m) for m in assigned)
        and all(b["begin"] - a["begin"] >= 900 for a, b in zip(assigned, assigned[1:], strict=False))
    )


def trimmed(video: dict[str, Any]) -> bool:
    """Whether a video is not the whole broadcast it was, so moments counted from its start are wrong."""
    start, end, seconds = video.get("start"), video.get("end"), video.get("seconds")
    if not start or not seconds:
        return True
    return bool(end) and abs(end - start - seconds) > TRIMMED_SECONDS


def same_side(one: str | None, other: str | None) -> bool:
    one, other = words(one or ""), words(other or "")
    return len(one) > 1 and bool(other) and (has_words(one, other) or has_words(other, one))


def same_pair(a: str | None, b: str | None, x: str | None, y: str | None) -> bool:
    return (same_side(a, x) and same_side(b, y)) or (same_side(a, y) and same_side(b, x))


def _is(chapter: dict[str, Any], match: dict[str, Any]) -> bool:
    if not chapter.get("a"):
        return False
    a, b = match.get("names") or [[match["a"]], [match["b"]]]
    return any(same_pair(chapter["a"], chapter["b"], x, y) for x in a for y in b)


def with_moments(session: dict[str, Any], matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A session's chapters: the ones its description gives, and where each match of the day begins by the clock."""
    own = [dict(chapter) for chapter in session.get("chapters") or []]
    sure = bool(session.get("clock"))
    during = covered(session, matches) if sure else []
    today = during or [m for m in matches if session.get("date") and m.get("date") == session["date"]]
    if session.get("fixtures") is not None:
        today = [m for m in today if m["id"] in session["fixtures"]]
    for chapter in own:
        paired = [one for one in today if _is(chapter, one)]
        if sure and len(paired) > 1:
            paired.sort(key=lambda m: abs(m["begin"] - session["start"] - chapter["at"]))
        match = paired[0] if paired and (sure or len(paired) == 1) else None
        if match:
            chapter.update(match=match["id"], spoiler=match["spoiler"])
            if sure and match in during and not chapter.get("games"):
                chapter["games"] = game_moments(session, match)
    told = {chapter.get("match") for chapter in own}
    by_clock = []
    for match in during:
        if match["id"] in told:
            continue
        at = max(0, match["begin"] - session["start"] - LEAD_SECONDS)
        games = game_moments(session, match)
        by_clock.append(
            {
                "at": at,
                "title": f"{match['a']} vs {match['b']}",
                "a": match["a"],
                "b": match["b"],
                "exact": not match.get("estimated"),
                "safe": True,
                "match": match["id"],
                "spoiler": match["spoiler"],
                "games": games,
            }
        )
    if by_clock:  # «Intro», «Draft 2»: chapters that name nobody only clutter a day whose matches are known
        own = [chapter for chapter in own if chapter.get("a")]
    found = sorted([*own, *by_clock], key=lambda chapter: chapter["at"])[:MAX_CHAPTERS]
    for chapter in found:
        chapter.setdefault("match", None)
        chapter.setdefault("spoiler", False)
    return found


def game_moments(session: dict[str, Any], match: dict[str, Any]) -> list[int | None]:
    """Keep the original positions. Missing or implausible clocks must not shift all later game buttons."""
    maps = match.get("maps") or [{"n": n, "start": at} for n, at in enumerate(match.get("games") or [], 1)]
    moments: list[int | None] = [None] * max((one["n"] for one in maps), default=0)
    for one in maps:
        start, end = one["start"], one.get("end")
        if not start or (end and end - start < 30):
            continue
        at = start - session["start"]
        if -LATE_SECONDS <= at < session["seconds"]:
            moments[one["n"] - 1] = max(0, at - LEAD_SECONDS)
    return moments if any(at is not None for at in moments) else []


def days_of(
    sessions: list[dict[str, Any]], matches: list[dict[str, Any]], today: str, *, start: str = "", end: str = ""
) -> list[dict[str, Any]]:
    """The championship day by day: [{date, n, state, stages, sessions, matches}], ids only, the oldest first."""
    rows: dict[str, dict[str, Any]] = {}

    def row(day: str) -> dict[str, Any]:
        return rows.setdefault(day, {"date": day, "stages": [], "sessions": [], "matches": []})

    for match in matches:
        if match.get("date"):
            found = row(match["date"])
            found["matches"].append(match["id"])
            if match.get("stage") and match["stage"] not in found["stages"]:
                found["stages"].append(match["stage"])
    for session in sessions:
        if session.get("date"):
            found = row(session["date"])
            found["sessions"].append(session["id"])
            if not found["matches"]:
                parts = session.get("label") or []
                parts = [one for one in parts if one != "Women" and not one.startswith("Board")]
                found["stages"] += [one for one in parts[:2] if one not in found["stages"]]
    if start and end and start <= today <= end:  # on now: today is on the line even before it begins
        row(today)
    days = [rows[day] for day in sorted(rows)]
    for n, day in enumerate(days, 1):
        day["n"] = n
        day["state"] = "past" if day["date"] < today else "today" if day["date"] == today else "soon"
        day["stages"] = day["stages"][:3]
    return days


# -- choosing the broadcasts -------------------------------------------------------------------------


def worth(video: dict[str, Any], share: float) -> float:
    """How good a broadcast of a day is: in the house's languages, the organiser's, whole, watched."""
    points = {"es": 30.0, "en": 24.0, "": 8.0}.get(video["language"], 0.0)
    points += (28 if video.get("official") else 0) + 26 * share + (6 if video.get("clock") else 0)
    return points + 4 * math.log10((video.get("views") or 0) + 1)


def chosen(videos: list[dict[str, Any]], matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The versions kept of each day: a few per language, the best first, then every day in order."""
    by_day: dict[str, list[dict[str, Any]]] = {}
    for video in videos:
        by_day.setdefault(video["date"], []).append(video)
    found = []
    for day in sorted(by_day):
        played = [m for m in matches if m.get("date") == day and m["status"] in ("over", "live")]
        rows = sorted(
            by_day[day],
            key=lambda v: -worth(v, len(covered(v, played)) / len(played) if played and v.get("clock") else 0.5),
        )
        count: dict[str, int] = {}
        kept = []
        mine = sum(v["language"] in ("es", "en") for v in rows)
        for video in rows:
            code = video["language"]
            limit = PER_LANGUAGE if code in ("es", "en") else OTHER_LANGUAGES
            if mine and code not in ("es", "en"):  # one that says no language may be theirs, when there is little else
                limit = 1 if code == "" and mine < 2 else 0
            if not matches and code in ("es", "en"):
                limit += 2  # boards of one round, each its own broadcast
            if count.get(code, 0) >= limit and not video.get("manual"):
                continue
            count[code] = count.get(code, 0) + 1
            kept.append(video)
        found += kept
    return found[-MAX_SESSIONS:]


# -- looking for them ---------------------------------------------------------------------------------


class Archive:
    """What is known of each tournament's days, and the search that finds it."""

    def __init__(self, briefing: Any, check: Callable[[list[tuple[str, str]]], Any]) -> None:
        self.briefing = briefing
        self.check = check  # Tournaments.check_videos: what the site says of each video
        self.kept: dict[str, dict[str, Any]] = {}  # tournament id -> what was found
        self.running: dict[str, asyncio.Task[Any]] = {}
        self._turn = asyncio.Semaphore(1)  # one championship at a time: YouTube refuses a crowd of searches
        self._leagues: dict[str, list[dict[str, Any]]] = {}  # as last answered: the page reads them without waiting

    # -- kept ---------------------------------------------------------------------------------------

    def load(self) -> None:
        kept = self.briefing._read("archive.json")  # noqa: SLF001 - the briefing's own folder
        if isinstance(kept, dict):
            self.kept = {key: row for key, row in kept.items() if isinstance(row, dict)}

    def save(self, *, required: bool = False) -> None:
        if self.briefing.demo:
            return
        if len(self.kept) > MAX_ARCHIVES:
            newest = sorted(
                (key for key, row in self.kept.items() if not row.get("imported")),
                key=lambda key: self.kept[key].get("at") or 0,
                reverse=True,
            )
            for key in newest[MAX_ARCHIVES:]:
                self.kept.pop(key)
        try:
            self.briefing._write("archive.json", self.kept)  # noqa: SLF001
        except EsportsError:
            if required:
                raise
            log.warning("esports: could not keep the championships' broadcasts")

    def forget(self, key: str) -> None:
        self.kept.pop(key, None)

    # -- the official editions ------------------------------------------------------------------------

    def _slug(self, game: str) -> str | None:
        return self.briefing.slug(game) if self.briefing.pandascore is not None else None

    async def leagues(self, game: str) -> list[dict[str, Any]]:
        """The game's leagues with their editions; the last ones known when PandaScore does not answer."""
        slug = self._slug(game)
        if slug is None:
            return []
        try:
            self._leagues[game] = await self.briefing.pandascore.leagues(slug)
        except (PandaScoreError, aiohttp.ClientError, TimeoutError) as error:
            log.info("esports %s: PandaScore did not say its leagues: %s", game, error)
        return self._leagues.get(game, [])

    async def editions(self, game: str, query: str) -> list[dict[str, Any]]:
        """The editions a search names, with how big each is; [] for a game nobody keeps the editions of."""
        leagues = await self.leagues(game)
        if not leagues:
            return []
        slug = self._slug(game)
        said = words(query)
        year = next(iter(_YEAR.findall(said)), None)
        tiers: dict[int, str] = {}
        try:
            if year and not group_of(game, said) and not [w for w in said.split() if w not in PAST_WORDS | {year}]:
                tiers = await self.briefing.pandascore.of_year(slug, int(year))
            found = search_editions(game, leagues, query, tiers)
            wanted = [one["official"]["serie"] for one in found]
            tiers = tiers or await self.briefing.pandascore.tiers(slug, wanted)
        except (PandaScoreError, aiohttp.ClientError, TimeoutError) as error:
            log.info("esports %s: PandaScore did not say how big its editions are: %s", game, error)
            found = search_editions(game, leagues, query, tiers)
        return [{**one, "tier": tiers.get(one["official"]["serie"], "minor")} for one in found]

    def others(self, item: dict[str, Any]) -> list[dict[str, Any]]:
        """The other editions of a tournament's championship, from what was last answered (never waits)."""
        leagues = self._leagues.get(item["game"]) or []
        official = item.get("official") or (self.kept.get(item["id"]) or {}).get("official")
        if not official:
            return []
        rows = editions_of(official.get("league"), leagues)
        return [one for one in rows if one["official"]["serie"] != official.get("serie")][:MAX_EDITIONS]

    # -- the search -----------------------------------------------------------------------------------

    def due(self, item: dict[str, Any], today: date, now: float) -> bool:
        """Whether a tournament's broadcasts are worth looking for again on opening it: often while it is on,
        now and then for some weeks, once for one of long ago."""
        row = self.kept.get(item["id"])
        if row is None:
            return item["start"] <= today.isoformat()
        if row.get("again"):  # YouTube did not let the last search end
            return now >= row["again"] and item["start"] <= today.isoformat()
        age = now - (row.get("at") or 0)
        ended = (today - date.fromisoformat(item["end"])).days
        if item["start"] > today.isoformat():
            return False
        if not row.get("at"):
            return True
        return age > (3600 if ended <= 0 else 3 * 3600 if ended <= 3 else 3 * 86400 if ended <= 30 else 10**12)

    def look(self, item: dict[str, Any], *, fresh: bool = False) -> bool:
        """Start looking for a tournament's broadcasts unless it was just done; True while it is being done."""
        key = item["id"]
        if key in self.running:
            return True
        now = self.briefing.clock()
        row = self.kept.get(key)
        today = datetime.fromtimestamp(now, self.briefing.zone()).date()
        if (
            self.briefing.demo
            or self.briefing.esports is None
            or item.get("pending")
            or item.get("table")
            or item.get("directory")
        ):
            return False
        if fresh and row and now < (row.get("again") or (row.get("at") or 0) + AGAIN_SECONDS):
            return False
        if not fresh and not self.due(item, today, now):
            undrawn = row and any("prev" not in match for match in row.get("matches") or [])
            if not undrawn or now < row.get("drawn", 0) + AGAIN_SECONDS or self._slug(item["game"]) is None:
                return False
            task = asyncio.create_task(self._redraw(dict(item)))  # kept before its bracket was asked for
        else:
            task = asyncio.create_task(self._look(dict(item), fresh))
        self.running[key] = task
        task.add_done_callback(lambda done: self._done(key, done))
        return True

    def _done(self, key: str, task: asyncio.Task[Any]) -> None:
        self.running.pop(key, None)
        if not task.cancelled() and (error := task.exception()):
            log.warning("esports: the broadcasts of %s were not looked for: %r", key, error)

    async def _look(self, item: dict[str, Any], fresh: bool) -> None:
        async with self._turn:
            await self._search(item, fresh)

    async def _search(self, item: dict[str, Any], fresh: bool) -> None:
        key, game = item["id"], item["game"]
        before = self.kept.get(key) or {}
        row: dict[str, Any] = {
            **before,
            "official": before.get("official"),
            "matches": before.get("matches") or [],
            "videos": dict(before.get("videos") or {}),
            "refused": [] if fresh else list(before.get("refused") or []),
            "at": before.get("at"),
        }
        row.pop("again", None)
        row.pop("twitch", None)
        if not row.get("imported") or not row["matches"]:
            await self._official(game, item, row)
        latest = self.kept.get(key, {})
        if latest.get("imported"):
            row["imported"] = latest["imported"]
            if latest["imported"] != before.get("imported"):
                row["matches"] = latest["matches"]
            row["videos"].update(latest.get("videos") or {})
        self.kept[key] = row
        info = self.briefing.catalog.get(game)
        names = names_of(game, item | {"official": item.get("official") or row["official"]})
        if info is not None and names:
            await self._round(game, info, item, row, self._first(game, info, item, names, row))
            if more := self._second(game, item, names, row):
                await self._round(game, info, item, row, more)
        row["at"] = int(self.briefing.clock())
        if row.pop("cut", False):
            row["again"] = row["at"] + CUT_SECONDS
        self.save()

    async def _redraw(self, item: dict[str, Any]) -> None:
        """Only the official matches again, with where each comes from; its broadcasts stay as they are."""
        row = self.kept[item["id"]]
        try:
            await self._official(item["game"], item, row)
        finally:  # after it, not before: the page is put together again when this changes
            row["drawn"] = int(self.briefing.clock())
        self.save()

    async def _official(self, game: str, item: dict[str, Any], row: dict[str, Any]) -> None:
        slug = self._slug(game)
        if slug is None:
            return
        found = edition_for(game, item, await self.leagues(game))
        if found is None:
            return
        row["official"] = found["official"]
        try:
            matches = await self.briefing.pandascore.edition_matches(slug, found["official"]["serie"])
        except (PandaScoreError, aiohttp.ClientError, TimeoutError) as error:
            log.info("esports %s: PandaScore did not say the matches of %s: %s", game, item["name"], error)
            return
        if matches:
            row["matches"] = matches

    def _first(
        self, game: str, info: Game, item: dict[str, Any], names: list[str], row: dict[str, Any]
    ) -> list[tuple[str, str]]:
        """What is searched first, as (query, channel): its names with the year, its stages, and its name inside
        each channel that keeps the game's broadcasts."""
        year = item["start"][:4]
        what = (SAID.get(game) or (words(info.name),))[0]
        spanish = next((n for n in names if spoken_in(n) == "es"), names[0])
        found = [(f"{name} {year} {what}", "") for name in names[:3]]
        found += [
            (f"{names[0]} {year} {what} day 1 full broadcast", ""),
            (f"{spanish} {year} {what} día 1 directo", ""),
        ]
        stages = " ".join(words(f"{m.get('stage')} {m.get('round')}") for m in row["matches"])
        for stage, said in SPANISH_STAGE.items():
            if stage in stages or not row["matches"]:
                found += [(f"{names[0]} {year} {what} {stage}", ""), (f"{spanish} {year} {said} directo", "")]
        handles = dict.fromkeys([handle for handle, _ in info.library] + [handle for handle, _ in info.archives])
        asked = (item.get("official") or row.get("official") or {}).get("name") or names[0]
        short = min((n for n in names if words(n) in {words(asked), words(names[0])}), key=len, default=names[0])
        found += [(f"{short} {year}", handle) for handle in handles]
        return list(dict.fromkeys(found))[: ROUND_QUERIES + len(handles)]

    def _second(self, game: str, item: dict[str, Any], names: list[str], row: dict[str, Any]) -> list[tuple[str, str]]:
        """The days still without a broadcast in the house's languages, searched by who played, or by their number."""
        year = item["start"][:4]
        matches = [m for m in dated(row["matches"], self.briefing.zone()) if m["status"] == "over"]
        videos = list(row["videos"].values())
        sessions = [video for video in videos if video["kind"] == "session"]
        last = {match["date"]: match for match in matches}  # the last match of a day is the one its titles name
        spoken = {code: {v["date"] for v in sessions if v["language"] == code} for code in ("es", "en")}
        found = []
        for day in sorted(set(last) - spoken["es"] - spoken["en"]):
            found.append((f"{names[0]} {year} {last[day]['a']} vs {last[day]['b']}", ""))
        # A channel that has some of its days has more: they are searched inside it, stage by stage.
        missing = sorted(set(last) - spoken["es"])
        stages = " ".join(words(f"{last[day].get('stage')} {last[day].get('round')}") for day in missing)
        wanted = [said for stage, said in INSIDE_STAGE.items() if stage in stages]
        keepers = [v["handle"] for v in sessions if v["language"] == "es" and v["handle"].startswith("@")]
        for handle in sorted(set(keepers), key=lambda one: -keepers.count(one))[:3]:
            found += [(f"{names[0]} {year} {said}", handle) for said in wanted]
        if not matches:
            for unit in ("Round", "Day"):
                numbers = {int(p.split()[1]) for v in videos for p in v["label"] if re.fullmatch(rf"{unit} \d+", p)}
                missing = sorted(set(range(1, max(numbers, default=0) + 1)) - numbers)
                found += [(f"{names[0]} {year} {unit} {n}", "") for n in missing]
        return found[: ROUND_QUERIES + 4]

    async def _round(
        self, game: str, info: Game, item: dict[str, Any], row: dict[str, Any], queries: list[tuple[str, str]]
    ) -> None:
        """Search, ask each likely video's own page, and keep the ones that are of the championship."""
        esports: Esports = self.briefing.esports
        slots = asyncio.Semaphore(5)

        async def one(query: str, handle: str) -> list[dict[str, Any]]:
            async with slots:
                try:
                    return await esports.youtube_archive(query, handle)
                except (EsportsError, aiohttp.ClientError, OSError, TimeoutError) as error:
                    log.info("esports %s: YouTube's search for %s: %s", game, query, error)
                    row["cut"] = row.get("cut") or esports.youtube_rests()
                    return []

        jobs = [one(query, handle) for query, handle in queries]
        if not row.get("twitch"):
            row["twitch"] = True
            jobs.append(self._twitch(info, item, row))
        found: dict[str, dict[str, Any]] = {}
        for rows in await asyncio.gather(*jobs):
            for video in rows:
                found.setdefault(video["id"], video)
        for match in row["matches"]:  # the official feed names some broadcasts itself
            for url in match["streams"]:
                if video := re.search(r"[?&]v=([\w-]{11})", url):
                    found.setdefault(f"yt:{video[1]}", {"id": f"yt:{video[1]}", "title": "", "named": True})
        likely = self._likely(game, info, item, row, found)
        asked = {("youtube" if v["id"].startswith("yt:") else "twitch", v["id"][3:]): v for v in likely}
        for at in range(0, len(asked), 10):  # a few at a time: the page sees the days fill in
            some = list(asked)[at : at + 10]
            facts = await self.check(some)
            silent = [m for m in some if m[0] == "youtube" and (facts.get(m) or {}).get("unchecked")]
            row["cut"] = row.get("cut") or len(silent) > len(some) // 2
            for mark in some:
                self._take(game, info, item, row, asked[mark], facts.get(mark))
        row["refused"] = row["refused"][-MAX_REFUSED:]

    async def _twitch(self, info: Game, item: dict[str, Any], row: dict[str, Any]) -> list[dict[str, Any]]:
        zone = self.briefing.zone()
        since = datetime.combine(date.fromisoformat(item["start"]), datetime.min.time(), zone).timestamp()
        until = datetime.combine(date.fromisoformat(item["end"]), datetime.min.time(), zone).timestamp() + 2 * 86400
        if self.briefing.clock() - until > TWITCH_DAYS * 86400:
            return []
        logins = [channel_of(url) for match in row["matches"] for url in match["streams"] if "twitch.tv/" in url]
        told = sorted(set(logins), key=lambda login: -logins.count(login))
        try:
            return await self.briefing.esports.twitch_archive(
                list(dict.fromkeys([*info.broadcasters, *told[:8]])), since, until
            )
        except (EsportsError, aiohttp.ClientError, OSError, TimeoutError) as error:
            log.info("esports: Twitch did not say what it keeps of %s: %s", item["name"], error)
            return []

    def _likely(
        self, game: str, info: Game, item: dict[str, Any], row: dict[str, Any], found: dict[str, dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """The videos worth asking about: their title is of it and their rough day can be; the best guesses first."""
        names = names_of(game, item | {"official": item.get("official") or row["official"]})
        known = {*row["videos"], *row["refused"]}
        begin = datetime.combine(
            date.fromisoformat(item["start"]), datetime.min.time(), self.briefing.zone()
        ).timestamp()
        until = datetime.combine(date.fromisoformat(item["end"]), datetime.min.time(), self.briefing.zone()).timestamp()
        featured = self._featured(info)
        kept = []
        for video in found.values():
            if video["id"] in known:
                continue
            if video.get("named"):
                kept.append((90.0, video))
                continue
            title = video["title"]
            slack = 2 * 86400 + (video.get("about") or 0)
            if (
                not begin - slack
                <= video["start"]
                <= until + slack + (0 if video.get("streamed", True) else 90 * 86400)
            ):
                continue
            if not self._is_of(game, info, names, item, row["matches"], title):
                continue
            language = featured.get(video["channel"].casefold()) or spoken_in(title, video["name"])
            points = {"es": 40, "en": 34, "": 14}.get(language, 0) + (
                24 if video["channel"].casefold() in featured else 0
            )
            points += 12 if video.get("streamed", True) else 0
            points += 3 * math.log10((video.get("views") or 0) + 1) + min(video.get("seconds") or 0, 6 * 3600) / 1800
            kept.append((points, video))
        kept.sort(key=lambda pair: -pair[0])
        return [video for _, video in kept[:MAX_CHECKED]]

    @staticmethod
    def _featured(info: Game) -> dict[str, str]:
        """The channels known to keep the game's championships: {handle: language or ""}."""
        found = {handle.casefold(): "" for handle, _ in info.archives}
        found |= {handle.casefold(): "" for handle in info.youtube}
        return found | {handle.casefold(): code for handle, code in info.library}

    @staticmethod
    def _is_of(
        game: str, info: Game, names: list[str], item: dict[str, Any], matches: list[dict[str, Any]], title: str
    ) -> bool:
        """Whether a title is of this edition: it names it and no other year, or names two sides that met in it."""
        if _OTHER_THING.search(title) or of_game(game, info, title) is False:
            return False
        said = words(title)
        years = set(_YEAR.findall(said))
        if years and not years & {item["start"][:4], item["end"][:4]}:
            return False
        met = any(sides_in(title, match) for match in matches)
        name = next((one for one in names if has_words(said, words(one))), None)
        if name is None:
            return met
        shared = any(words(one) in SHARED for one in names)
        return met or not shared or of_game(game, info, title) is True

    def _take(
        self,
        game: str,
        info: Game,
        item: dict[str, Any],
        row: dict[str, Any],
        guess: dict[str, Any],
        facts: dict[str, Any] | None,
    ) -> None:
        """Keep a video as a day's broadcast or as one match's own, by what its site says; else refuse it."""
        zone = self.briefing.zone()
        key = guess["id"]
        if facts is None or facts.get("unchecked") or facts.get("live"):
            if facts is None:
                row["refused"].append(key)
            return
        title, seconds, start = facts.get("title") or guess["title"], facts.get("seconds") or 0, facts.get("start")
        names = names_of(game, item | {"official": item.get("official") or row["official"]})
        matches = dated(row["matches"], zone)
        streamed = facts.get("streamed", True)
        clock = streamed and not trimmed(facts)
        during = covered(facts, matches) if streamed else []
        day = datetime.fromtimestamp(start, zone).date().isoformat() if start else None
        inside = bool(day) and _in_days(day, item["start"], item["end"])
        fixtures = guess.get("fixtures")
        if fixtures is not None:
            assigned = [m for m in during if m["id"] in fixtures]
            if fixtures and not assigned:
                return
            # Several boards can have the same generic provider URL. Only use
            # a clock if the board can be identified. Chapters can still help.
            if row.get("imported") and clock and not _named_group(title, assigned):
                fixtures = [m["id"] for m in assigned if unopposed(m, assigned)]
                if assigned and game == "sc2":
                    fixtures.extend(m["id"] for m in during if m not in assigned and unopposed(m, matches))
            if assigned:
                during = assigned
        good = seconds >= LONG_SECONDS and (
            (bool(fixtures) and bool(during)) or self._is_of(game, info, names, item, matches, title)
        )
        met = [
            match for match in matches if match["status"] not in ("canceled", "postponed") and sides_in(title, match)
        ]
        if row.get("imported") and fixtures is None and not during:
            # Opponents frequently meet in different editions. Require an event name
            # and a plausible upload window before linking a general search result.
            named = any(has_words(words(title), words(name)) for name in names if words(name) not in SHARED)
            good = good and named and bool(start)
            met = [m for m in met if start and -43200 <= start - m["begin"] <= 145 * 86400]
        if row.get("imported") and fixtures is None and during and clock:
            # A broad search result has no board assignment from the provider.
            fixtures = [m["id"] for m in during if unopposed(m, matches)]
        handle = (facts.get("handle") or guess.get("channel") or "").casefold()
        featured = self._featured(info)
        video = {
            "id": key,
            **({"fixtures": fixtures} if fixtures is not None else {}),
            "platform": facts["platform"],
            "video": facts["id"],
            "url": stream_link(guess.get("url")) or f"https://www.youtube.com/watch?v={facts['id']}",
            "named": title,
            "label": label_of(title),
            "language": featured.get(handle) or spoken_in(title, facts.get("channel") or ""),
            "channel": facts.get("channel") or guess.get("name") or "",
            "handle": handle,
            "official": handle in featured or handle in info.broadcasters,
            "start": start,
            "end": facts.get("end"),
            "seconds": seconds,
            "views": facts.get("views") or guess.get("views") or 0,
            "thumb": facts.get("thumb") or "",
            "chapters": facts.get("chapters") or [],
            "clock": clock,
            "streamed": streamed,
        }
        paired = [match for chapter in video["chapters"] for match in matches if _is(chapter, match)]
        alone = met and not _LATER_GAME.search(title)
        if good and during and (clock or not alone or fixtures is not None):
            row["videos"][key] = {**video, "kind": "session", "date": during[0]["date"]}
        elif good and len({match["id"] for match in paired}) >= 2:  # uploaded later, its chapters say which day it is
            dates = [match["date"] for match in paired]
            row["videos"][key] = {**video, "kind": "session", "date": max(set(dates), key=dates.count), "clock": False}
        elif good and alone and (not row.get("imported") or len(met) == 1):
            # Uploaded later, or cut: the match alone. Its day is the match's, the nearest before the upload.
            before = [m for m in met if not start or m["begin"] <= start + 86400] or met
            match = before[-1]
            row["videos"][key] = {**video, "kind": "match", "match": match["id"], "date": match["date"]}
        elif good and inside and not matches and (streamed or video["chapters"] or seconds >= 3 * 3600):
            row["videos"][key] = {**video, "kind": "session", "date": day, "clock": clock}
        else:
            row["refused"].append(key)

    # -- what the page gets ----------------------------------------------------------------------------

    def matches(self, key: str) -> list[dict[str, Any]]:
        return dated((self.kept.get(key) or {}).get("matches") or [], self.briefing.zone())

    def sessions(self, key: str, matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The day's broadcasts chosen among all those found, as a guide's sessions (esports_tournaments.py)."""
        videos = [v for v in ((self.kept.get(key) or {}).get("videos") or {}).values() if v.get("kind") == "session"]
        if not matches and any(video.get("streamed") for video in videos):
            videos = [video for video in videos if video.get("streamed")]  # an upload's day is not the one played
        return [
            {**video, "title": "", "casters": [], "checked": True, "archive": True} for video in chosen(videos, matches)
        ]

    def alone(self, key: str) -> dict[str, list[dict[str, Any]]]:
        """The videos of a single match, by the match: {id: [vod]}, the house's languages and the most watched first."""
        found: dict[str, list[dict[str, Any]]] = {}
        for video in ((self.kept.get(key) or {}).get("videos") or {}).values():
            if video.get("kind") == "match":
                found.setdefault(video["match"], []).append(video)
        selected = {}
        for match, rows in found.items():
            unique = {}
            for video in sorted(rows, key=lambda v: (not v.get("manual"), -worth(v, 1))):
                unique.setdefault(video["video"], video)
            selected[match] = list(unique.values())[:3]
        return selected

    async def close(self) -> None:
        running = list(self.running.values())
        for task in running:
            task.cancel()
        await asyncio.gather(*running, return_exceptions=True)


def _in_days(day: str, start: str, end: str) -> bool:
    return (
        (date.fromisoformat(start) - timedelta(days=1)).isoformat()
        <= day
        <= (date.fromisoformat(end) + timedelta(days=1)).isoformat()
    )
