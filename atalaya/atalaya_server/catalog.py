"""Facts about series, from public sources: what it is, its poster, its IMDb score.

* TVmaze (api.tvmaze.com, a public API with no key) knows the series: name, year,
  genres, summary (in English), poster, where it first aired, its IMDb id and its
  episodes by name, which is how an episode's title leads back to its series.
* IMDb publishes its scores as a file for personal use (datasets.imdbws.com): it is
  fetched once a week and read for the ids asked, which are then remembered.

Nothing about the household leaves the house: only a title typed in the search box
(or the name of what is watched) reaches TVmaze. Posters are fetched by the server
and kept next to the list, so the page never loads anything from outside.
"""

from __future__ import annotations

import asyncio
import gzip
import html
import json
import re
import time
import unicodedata
from collections.abc import Awaitable, Callable
from dataclasses import asdict, dataclass, field, fields
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any
from urllib.parse import quote

import aiohttp

from .hub import log

TVMAZE = "https://api.tvmaze.com"
POSTERS = "https://static.tvmaze.com/"
IMDB_RATINGS = "https://datasets.imdbws.com/title.ratings.tsv.gz"
TITLE_SECONDS = 14 * 86400.0  # a series changes little: its facts are kept two weeks
EPISODES_SECONDS = 12 * 3600.0
RATINGS_SECONDS = 7 * 86400.0
MAX_POSTER_BYTES = 1024 * 1024
MAX_RATINGS_BYTES = 64 * 1024 * 1024
MAX_TITLES = 600
SAME_NAME = 0.82  # how alike two names must be to be the same series («Separación» is not «Separation Anxiety»)
SAME_NAME_THAT_YEAR = 0.5  # less when the year agrees too
SAME_EPISODE = 0.86
# How many of a search's first results are asked for their other names when none is named as asked.
AKA_TRIES = 2
POSTER_TYPES = {".jpg": "image/jpeg", ".png": "image/png", ".webp": "image/webp", ".svg": "image/svg+xml"}

Fetch = Callable[[str], Awaitable[bytes]]


class CatalogError(RuntimeError):
    """A source did not answer."""


def fold(text: str | None) -> str:
    """A name without accents, case or punctuation: «Separación» and «separacion» are one."""
    plain = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", plain.lower()).strip()


def alike(one: str | None, other: str | None) -> float:
    a, b = fold(one), fold(other)
    if not a or not b:
        return 0.0
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


def same_series(asked: str | None, name: str | None) -> float:
    """How surely `asked` names the series `name`: «Frieren» is «Frieren: Beyond Journey's End»."""
    a, b = fold(asked), fold(name)
    if a and b and a != b and f" {a} " in f" {b} ":
        return max(0.9, alike(asked, name))
    return alike(asked, name)


def _aired(episode: dict[str, Any]) -> float | None:
    """When an episode first aired, or will: TVmaze's `airstamp`, else noon of its `airdate`."""
    day = episode.get("airdate")
    for value in (episode.get("airstamp"), f"{day}T12:00:00+00:00" if day else None):
        try:
            return datetime.fromisoformat(str(value)).timestamp()
        except (TypeError, ValueError):
            continue
    return None


def where(
    episodes: list[dict[str, Any]], season: int | None, episode: int | None, since: float, now: float
) -> dict[str, Any] | None:
    """Where somebody is in a series, having watched `season`·`episode` last at `since`:

    {seen, total, left, fresh, next}: how many of the episodes already out they are at, how many are out
    after it, how many of those came out since they last watched, and the one that follows (out or not).
    None when the catalog does not have that episode."""
    numbered = [item for item in episodes if item.get("number") is not None and item.get("season")]
    at = next((i for i, item in enumerate(numbered) if (item["season"], item["number"]) == (season, episode)), None)
    if at is None:
        return None
    after = [item for item in numbered[at + 1 :] if _out(item, now)]
    return {
        "seen": at + 1,
        "total": max(at + 1, sum(1 for item in numbered if _out(item, now))),
        "left": len(after),
        "fresh": sum(1 for item in after if item["aired"] > since),
        "next": upcoming(numbered[at + 1], now) if at + 1 < len(numbered) else None,
    }


def newest(episodes: list[dict[str, Any]], now: float) -> dict[str, Any]:
    """What a followed series has out: {latest, next}, its newest episode out and the first still to come,
    each {season, episode, name, aired}, or None."""
    numbered = [item for item in episodes if item.get("number") is not None and item.get("season")]
    out = [item for item in numbered if _out(item, now)]
    to_come = [item for item in numbered if item.get("aired") is not None and item["aired"] > now]

    def told(item: dict[str, Any] | None) -> dict[str, Any] | None:
        if item is None:
            return None
        return {
            "season": item["season"],
            "episode": item["number"],
            "name": item.get("name") or None,
            "aired": item["aired"],
        }

    latest = max(out, key=lambda item: (item["aired"], item["season"], item["number"]), default=None)
    return {"latest": told(latest), "next": told(min(to_come, key=lambda item: item["aired"], default=None))}


def _out(episode: dict[str, Any], now: float) -> bool:
    return episode.get("aired") is not None and episode["aired"] <= now


def upcoming(episode: dict[str, Any], now: float) -> dict[str, Any]:
    """An episode as the page shows it: whether it is out yet, and when."""
    aired = episode.get("aired")
    return {
        "season": episode.get("season"),
        "number": episode.get("number"),
        "name": episode.get("name") or None,
        "aired": aired,
        "out": _out(episode, now),
    }


def _year(date: Any) -> int | None:
    match = re.match(r"(\d{4})", str(date or ""))
    return int(match.group(1)) if match else None


def _plain(markup: str | None) -> str | None:
    text = html.unescape(re.sub(r"<[^>]+>", " ", markup or ""))
    return re.sub(r"\s+", " ", text).strip() or None


@dataclass
class Title:
    """One series, as TVmaze describes it."""

    id: int
    name: str
    year: int | None = None
    ended: int | None = None
    status: str | None = None
    genres: list[str] = field(default_factory=list)
    summary: str | None = None  # in English
    language: str | None = None
    runtime: int | None = None
    channel: str | None = None  # where it first aired: Netflix, Apple TV, NTV...
    imdb: str | None = None
    image: str | None = None  # the poster, at TVmaze
    score: float | None = None  # TVmaze's own average, for when IMDb has none
    at: float = 0.0


def title_from(show: dict[str, Any], now: float | None = None) -> Title:
    channel = (show.get("webChannel") or {}).get("name") or (show.get("network") or {}).get("name")
    image = (show.get("image") or {}).get("medium")
    runtime = show.get("averageRuntime") or show.get("runtime")
    return Title(
        id=int(show["id"]),
        name=str(show.get("name") or ""),
        year=_year(show.get("premiered")),
        ended=_year(show.get("ended")),
        status=show.get("status"),
        genres=[str(genre) for genre in show.get("genres") or []],
        summary=_plain(show.get("summary")),
        language=show.get("language"),
        runtime=int(runtime) if runtime else None,
        channel=str(channel) if channel else None,
        imdb=(show.get("externals") or {}).get("imdb") or None,
        image=str(image) if image else None,
        score=(show.get("rating") or {}).get("average"),
        at=time.time() if now is None else now,
    )


def scan_ratings(path: Path, wanted: set[str]) -> dict[str, tuple[float, int]]:
    """IMDb's score and votes of these ids, read from its ratings file (tconst, averageRating, numVotes)."""
    need = {tconst.encode() for tconst in wanted}
    found: dict[str, tuple[float, int]] = {}
    with gzip.open(path, "rb") as file:
        for line in file:
            tconst, _, rest = line.partition(b"\t")
            if tconst in need:
                score, _, votes = rest.partition(b"\t")
                try:
                    found[tconst.decode()] = (float(score), int(votes))
                except ValueError:
                    continue
                if len(found) == len(need):
                    break
    return found


class Catalog:
    """Series by name or id, their episodes, IMDb scores and posters, each kept for a while."""

    def __init__(self, folder: Path | None, fetch: Fetch | None = None) -> None:
        self.folder = folder
        self._fetch_with = fetch
        self._http: aiohttp.ClientSession | None = None
        self.titles: dict[int, Title] = {}
        self.ratings: dict[str, tuple[float, int, float]] = {}  # imdb id -> score, votes, when read
        self.texts: dict[str, str] = {}  # "<id>:<lang>" -> the summary in that language
        self._episodes: dict[int, tuple[float, list[dict[str, Any]]]] = {}
        self._other_names: dict[int, list[str]] = {}
        self._ratings_lock = asyncio.Lock()
        self._load()

    async def close(self) -> None:
        if self._http is not None:
            await self._http.close()

    # -- the sources -----------------------------------------------------------

    async def _fetch(self, url: str, limit: int = 4 * 1024 * 1024, seconds: float = 12.0) -> bytes:
        if self._fetch_with is not None:
            return await self._fetch_with(url)
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(headers={"User-Agent": "Atalaya"})
        try:
            async with self._http.get(url, timeout=aiohttp.ClientTimeout(total=seconds)) as response:
                if response.status != 200:
                    raise CatalogError(f"{url.split('/')[2]} answered {response.status}")
                body = bytearray()
                async for chunk in response.content.iter_chunked(64 * 1024):  # read(n) gives only what has come
                    body += chunk
                    if len(body) > limit:
                        raise CatalogError(f"{url.split('/')[2]} sent too much")
        except (aiohttp.ClientError, TimeoutError) as error:
            raise CatalogError(f"could not reach {url.split('/')[2]} ({type(error).__name__})") from None
        return bytes(body)

    async def _json(self, path: str) -> Any:
        try:
            return json.loads(await self._fetch(f"{TVMAZE}{path}"))
        except ValueError:
            raise CatalogError("TVmaze did not answer in JSON") from None

    # -- series ------------------------------------------------------------------

    async def search(self, name: str, limit: int = 6) -> list[Title]:
        """The series TVmaze finds for these words, the likeliest first."""
        name = name.strip()[:120]
        if not name:
            return []
        found = await self._json(f"/search/shows?q={_quote(name)}")
        titles = [title_from(item["show"]) for item in found if isinstance(item, dict) and item.get("show")][:limit]
        for title in titles:
            self._keep(title)
        return titles

    async def best(self, name: str, year: int | None = None) -> Title | None:
        """The series this name means: the first result of that year; else the one named exactly so; else
        the first, in TVmaze's order, named like it («Frieren» is its first result, not «Frieden»); else
        one of the first that TVmaze also knows by this name."""
        try:
            titles = await self.search(name)
        except CatalogError as error:
            log.info("catalog: %s", error)
            return None
        if year is not None:
            for title in titles[:3]:
                near = title.year is not None and abs(title.year - year) <= 1
                if near and same_series(name, title.name) >= SAME_NAME_THAT_YEAR:
                    return title
        exact = next((title for title in titles if alike(name, title.name) == 1.0), None)
        named = exact or next((title for title in titles if same_series(name, title.name) >= SAME_NAME), None)
        if named:
            return named
        # TVmaze files an anime under its Japanese name and finds it by the others it keeps.
        for title in titles[:AKA_TRIES]:
            if any(same_series(name, aka) >= SAME_NAME for aka in await self._akas(title.id)):
                return title
        return None

    async def _akas(self, title_id: int) -> list[str]:
        """The other names TVmaze keeps for a series."""
        if title_id not in self._other_names:
            try:
                found = await self._json(f"/shows/{int(title_id)}/akas")
            except CatalogError as error:
                log.info("catalog: %s", error)
                return []
            names = [item.get("name") for item in found if isinstance(item, dict)]
            self._other_names[title_id] = [str(name) for name in names if name]
        return self._other_names[title_id]

    async def title(self, title_id: int) -> Title | None:
        known = self.titles.get(title_id)
        if known and time.time() - known.at < TITLE_SECONDS:
            return known
        try:
            title = title_from(await self._json(f"/shows/{int(title_id)}"))
        except (CatalogError, KeyError, TypeError) as error:
            log.info("catalog: %s", error)
            return known
        self._keep(title)
        self._save()
        return title

    async def episodes(self, title_id: int, max_age: float = EPISODES_SECONDS) -> list[dict[str, Any]]:
        """Every episode of a series, in order: {season, number, name, aired}; `aired` is when it first aired
        (or will), in seconds, and a special has no number. `max_age`: how old a copy kept may be."""
        cached = self._episodes.get(title_id)
        if cached and time.time() - cached[0] < max_age:
            return cached[1]
        try:
            raw = await self._json(f"/shows/{int(title_id)}/episodes")
        except CatalogError as error:
            log.info("catalog: %s", error)
            return cached[1] if cached else []
        episodes = [
            {
                "season": item.get("season"),
                "number": item.get("number"),
                "name": str(item.get("name") or ""),
                "aired": _aired(item),
            }
            for item in raw
            if isinstance(item, dict)
        ]
        self._episodes[title_id] = (time.time(), episodes)
        return episodes

    async def episode_named(self, title_id: int, name: str) -> dict[str, Any] | None:
        """The episode of this series with this title, if it has one."""
        episodes = await self.episodes(title_id)
        ranked = sorted(episodes, key=lambda episode: alike(name, episode["name"]), reverse=True)
        return ranked[0] if ranked and alike(name, ranked[0]["name"]) >= SAME_EPISODE else None

    # -- IMDb's scores -------------------------------------------------------------

    async def rated(self, imdb_ids: list[str]) -> dict[str, tuple[float, int]]:
        """IMDb's (score, votes) for these ids; an id IMDb has no score for is left out."""
        now = time.time()
        wanted = {i for i in imdb_ids if i and re.fullmatch(r"tt\d{5,10}", i)}
        missing = {i for i in wanted if i not in self.ratings or now - self.ratings[i][2] > RATINGS_SECONDS}
        if missing and self.folder is not None:
            async with self._ratings_lock:
                path = await self._ratings_file()
                if path is not None:
                    try:
                        found = await asyncio.to_thread(scan_ratings, path, missing)
                    except (OSError, EOFError) as error:  # a broken file: it is fetched again the next time
                        log.warning("catalog: could not read IMDb's ratings: %s", error)
                        path.unlink(missing_ok=True)
                    else:
                        for imdb_id in missing:
                            score, votes = found.get(imdb_id, (0.0, 0))
                            self.ratings[imdb_id] = (score, votes, now)
                        self._save()
        return {i: self.ratings[i][:2] for i in wanted if i in self.ratings and self.ratings[i][1] > 0}

    async def _ratings_file(self) -> Path | None:
        """IMDb's ratings file, fetched again when it is a week old; the old one stays if that fails."""
        if self.folder is None:
            return None
        path = self.folder / "imdb-ratings.tsv.gz"
        if path.exists() and time.time() - path.stat().st_mtime < RATINGS_SECONDS:
            return path
        try:
            body = await self._fetch(IMDB_RATINGS, MAX_RATINGS_BYTES, 90.0)
            temporary = path.with_suffix(".tmp")
            await asyncio.to_thread(temporary.write_bytes, body)
            temporary.replace(path)
            log.info("catalog: IMDb's ratings fetched (%.1f MB)", len(body) / 1e6)
        except (CatalogError, OSError) as error:
            log.warning("catalog: could not fetch IMDb's ratings: %s", error)
        return path if path.exists() else None

    # -- posters -------------------------------------------------------------------

    async def poster(self, title_id: int) -> tuple[bytes, str] | None:
        """A series' poster, kept next to the list once fetched."""
        if self.folder is not None:
            for suffix, kind in POSTER_TYPES.items():
                path = self.folder / "posters" / f"{int(title_id)}{suffix}"
                if path.exists():
                    return await asyncio.to_thread(path.read_bytes), kind
        title = await self.title(title_id)
        if title is None or not title.image or not title.image.startswith(POSTERS):
            return None
        suffix = next((s for s in POSTER_TYPES if s != ".svg" and title.image.lower().endswith(s)), ".jpg")
        try:
            body = await self._fetch(title.image, MAX_POSTER_BYTES)
        except CatalogError as error:
            log.info("catalog: %s", error)
            return None
        if self.folder is not None:
            try:
                (self.folder / "posters").mkdir(exist_ok=True)
                (self.folder / "posters" / f"{int(title_id)}{suffix}").write_bytes(body)
            except OSError as error:
                log.warning("catalog: could not keep a poster: %s", error)
        return body, POSTER_TYPES[suffix]

    # -- for the page ----------------------------------------------------------------

    def describe(self, title: Title, rating: tuple[float, int] | None = None) -> dict[str, Any]:
        return {
            "catalog": title.id,
            "name": title.name,
            "year": title.year,
            "ended": title.ended,
            "status": title.status,
            "genres": title.genres[:4],
            "runtime": title.runtime,
            "channel": title.channel,
            "summary": title.summary,
            "poster": f"api/tv/poster/{title.id}" if title.image else None,
            "imdb": (
                {
                    "id": title.imdb,
                    "url": f"https://www.imdb.com/title/{title.imdb}/",
                    "rating": rating[0] if rating else None,
                    "votes": rating[1] if rating else None,
                }
                if title.imdb
                else None
            ),
            "score": title.score,
        }

    # -- the file ----------------------------------------------------------------------

    def _keep(self, title: Title) -> None:
        self.titles[title.id] = title
        if len(self.titles) > MAX_TITLES:
            for old in sorted(self.titles.values(), key=lambda t: t.at)[: len(self.titles) - MAX_TITLES]:
                self.titles.pop(old.id, None)

    def keep_text(self, title_id: int, lang: str, text: str) -> None:
        self.texts[f"{title_id}:{lang}"] = text
        self._save()

    def _load(self) -> None:
        path = self.folder / "catalog.json" if self.folder else None
        if path is None or not path.exists():
            return
        try:
            data = json.loads(path.read_text())
            known = {f.name for f in fields(Title)}
            self.titles = {
                int(item["id"]): Title(**{k: v for k, v in item.items() if k in known}) for item in data["titles"]
            }
            self.ratings = {key: (float(v[0]), int(v[1]), float(v[2])) for key, v in data["ratings"].items()}
            self.texts = {str(key): str(text) for key, text in data.get("texts", {}).items()}
        except (OSError, ValueError, KeyError, TypeError, IndexError) as error:
            log.warning("could not read the series catalog in %s: %s", path, error)

    def _save(self) -> None:
        if self.folder is None:
            return
        path = self.folder / "catalog.json"
        temporary = path.with_suffix(".tmp")
        kept = {key: text for key, text in self.texts.items() if int(key.split(":")[0]) in self.titles}
        body = {"titles": [asdict(title) for title in self.titles.values()], "ratings": self.ratings, "texts": kept}
        try:
            temporary.write_text(json.dumps(body))
            temporary.replace(path)
        except OSError as error:
            log.warning("could not keep the series catalog in %s: %s", path, error)


def _quote(text: str) -> str:
    return quote(text, safe="")


# -- the demo house -------------------------------------------------------------------------

# id, name, year, ended, genres, channel, imdb, score, votes, runtime
_DEMO = (
    (1, "Severance", 2022, None, ["Drama", "Science-Fiction"], "Apple TV", "tt11280740", 8.7, 381000, 50),
    (2, "Frieren: Beyond Journey's End", 2023, None, ["Anime", "Fantasy"], "NTV", "tt22248376", 8.9, 92000, 25),
    (3, "Arcane", 2021, 2024, ["Animation", "Action", "Fantasy"], "Netflix", "tt11126994", 9.0, 412000, 41),
    (4, "Andor", 2022, 2025, ["Drama", "Science-Fiction"], "Disney+", "tt9253284", 8.6, 298000, 45),
    (5, "Fallout", 2024, None, ["Drama", "Science-Fiction", "Action"], "Prime Video", "tt12637874", 8.3, 305000, 60),
    (6, "Silo", 2023, None, ["Drama", "Science-Fiction", "Mystery"], "Apple TV", "tt14688458", 8.1, 211000, 50),
    (7, "Dark", 2017, 2020, ["Drama", "Science-Fiction", "Mystery"], "Netflix", "tt5753856", 8.7, 498000, 55),
    (8, "The Bear", 2022, None, ["Drama", "Comedy"], "Disney+", "tt14452776", 8.5, 290000, 34),
)
_DEMO_SUMMARY = "An invented summary for the demo house: what the series is about, in two calm sentences."
_DEMO_NAMES = {(2, 1, 17): "Well Then, Take Care", (2, 1, 18): "First-Class Mage Exam", (2, 1, 19): "Well-Laid Plans"}
_DAY = 86400.0
# Each demo series' seasons: how many episodes, and how many days ago its latest one aired (one a week before
# it; a negative number is a season still to come). The rest have two old seasons of eight.
_DEMO_SEASONS = {
    1: ((9, 900.0), (10, -32.0)),  # the fifth of its second season aired three days ago, the sixth is to come
    2: ((28, 600.0),),
    3: ((9, 1400.0), (9, 380.0)),
    4: ((12, 1100.0), (12, -27.0)),  # its eighth aired yesterday: a new episode for whoever left it at the seventh
    5: ((8, 500.0),),
    6: ((10, 700.0), (10, -60.0)),  # its second season started three days ago: news for whoever follows it
}


def demo_episodes(title_id: int, now: float) -> list[dict[str, Any]]:
    episodes = []
    for season, (count, days_ago) in enumerate(_DEMO_SEASONS.get(title_id, ((8, 900.0), (8, 500.0))), start=1):
        for number in range(1, count + 1):
            name = _DEMO_NAMES.get((title_id, season, number), f"Episode {number}")
            aired = now - (days_ago + 7 * (count - number)) * _DAY
            episodes.append({"season": season, "number": number, "name": name, "aired": aired})
    return episodes


class DemoCatalog(Catalog):
    """A handful of invented entries, with drawn posters and no network."""

    def __init__(self) -> None:
        super().__init__(None)
        now = time.time()
        for title_id, name, year, ended, genres, channel, imdb, score, votes, runtime in _DEMO:
            self.titles[title_id] = Title(
                id=title_id,
                name=name,
                year=year,
                ended=ended,
                status="Ended" if ended else "Running",
                genres=genres,
                summary=_DEMO_SUMMARY,
                language="English",
                runtime=runtime,
                channel=channel,
                imdb=imdb,
                image=f"demo:{title_id}",
                score=score,
                at=now,
            )
            self.ratings[imdb] = (score, votes, now)

    async def search(self, name: str, limit: int = 6) -> list[Title]:
        want = fold(name)
        ranked = sorted(self.titles.values(), key=lambda title: alike(want, title.name), reverse=True)
        return [t for t in ranked if want and (want in fold(t.name) or alike(want, t.name) >= SAME_NAME)][:limit]

    async def title(self, title_id: int) -> Title | None:
        return self.titles.get(title_id)

    async def episodes(self, title_id: int, max_age: float = EPISODES_SECONDS) -> list[dict[str, Any]]:
        return demo_episodes(title_id, time.time())

    async def rated(self, imdb_ids: list[str]) -> dict[str, tuple[float, int]]:
        return {i: self.ratings[i][:2] for i in imdb_ids if i in self.ratings}

    async def poster(self, title_id: int) -> tuple[bytes, str] | None:
        title = self.titles.get(title_id)
        return (_demo_poster(title), "image/svg+xml") if title else None


_DEMO_COLOURS = (
    "#0f2a44,#3b5b8c,#d9a066",
    "#18312a,#3f7a62,#e9d8a6",
    "#2a1238,#6b3fa0,#f08fb0",
    "#3a1c12,#a3522b,#f2c078",
)


def _demo_poster(title: Title) -> bytes:
    start, middle, end = _DEMO_COLOURS[title.id % len(_DEMO_COLOURS)].split(",")
    words = "".join(c for c in title.name if c.isalnum() or c in " -·:")[:30].split(":")[0]
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 400 600">'
        '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1">'
        f'<stop offset="0" stop-color="{start}"/><stop offset=".6" stop-color="{middle}"/>'
        f'<stop offset="1" stop-color="{end}"/></linearGradient></defs>'
        '<rect width="400" height="600" fill="url(#g)"/>'
        '<circle cx="290" cy="170" r="74" fill="#fff" opacity=".28"/>'
        f'<text x="32" y="540" font-family="Georgia, serif" font-size="46" fill="#fff">{html.escape(words)}</text>'
        "</svg>"
    ).encode()
