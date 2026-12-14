"""Bertsolaritza: the championship the house follows, curated by hand, and its sessions to watch again.

Not everything the house follows is a videogame. The Euskal Herriko Bertsolari Txapelketa (every four
years; the 19th, EHBT26, in 2026) is kept here as it is, not looked up by the model: its phases, its
final and where to watch it live, and its seven semifinals as sessions (data/bertso/ehbt26.json, made
from a look at bertsoa.eus, orain.eus and YouTube on 2026-12-14). The tournament explorer
(esports_tournaments.py) shows it like any other tournament, without spending a request.

Each semifinal has several versions:

- «Saio osoa · bertsoa.eus»: the whole session. bertsoa.eus has no single video of it but one MP4 per
  exercise, played back to back («Ikusi osoa»); here too, as one timeline (/api/bertso/session). The
  videos come straight from its host (bideoak-bertsoaeus.nr-md.com, allowed in the page's CSP), never
  through Atalaya. On the TV the PC's Chrome opens Atalaya's own player page with the same clips
  (static/bertso.html, pc.py), so the remote's jumps and pause work on its one <video>.
- «Hitzetik Hortzera · EITB»: ETB1's weekly programme on the session, about an hour, on YouTube.
- «Onenak · Tartalo»: an unofficial fan channel's selection of the session's best bertsoaldiak.

Phases. A session's chapters are its phases (the greeting, each exercise, the scoring). The AI files
made by tools/bertso_phases.py, copied into data/bertso/phases/ as <youtube id>.json or <session
slug>.json, give them with every verse and are marked as detected by AI; without one, the whole
session's phases are its clips (each clip one exercise of one pair or singer), from their titles.

No spoilers: the points, the winners and who went to the final are in the guide but the page shows
them only with spoilers on; so are the YouTube versions' own titles and pictures and the phases that
tell a result (the scoring, a label that names a winner). A head-to-head (buruz buru) is shown with
its singers covered: who sings it is the result.
"""

from __future__ import annotations

import json
import re
from datetime import date
from functools import cache
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit

from aiohttp import web

from .assistant_routes import _fail, _same_origin
from .esports import thumb_path, words

DATA = Path(__file__).parent / "data" / "bertso"
PHASES = DATA / "phases"
SEED_FILES = ("ehbt26.json",)
MEDIA_HOST = "bideoak-bertsoaeus.nr-md.com"  # where bertsoa.eus keeps its videos
SITE = "bertsoa.eus"
TV_PAGE = "/static/bertso.html"  # the player the TV's PC opens (pc.py)
KINDS = frozenset(
    {
        "presentation",
        "agurra",
        "puntuka",
        "binaka",
        "bakarka",
        "kartzela",
        "lau_puntu",
        "buruz_buru",
        "final_agurrak",
        "interview",
        "report",
        "interval",
        "scoring",
        "other",
    }
)
MAX_PHASES, MAX_VERSES, MAX_SINGERS = 80, 24, 8
# Words that tell how a session ended: a phase named so waits for spoilers to be on. Not «puntu»: «Puntuka»
# and «Puntua emanda» are exercises.
_TELLS = re.compile(
    r"irabaz|txapeld|garaile|puntuazio|sailkap|finalera|winner|won\b|wins\b|ganador|gana\b|ganó|campe[oó]n|"
    r"clasificad|puntuaci",
    re.I,
)
# A clip's title, «Zortziko handia. Amets Arzallus eta Gorka Pagonabarraga»: its exercise -> (kind, meter).
EXERCISES = (
    ("hasierako agurra", "agurra", None),
    ("bukaerako agurra", "final_agurrak", None),
    ("zortziko handia", "binaka", "zortziko handia"),
    ("zortziko txikia", "binaka", "zortziko txikia"),
    ("hamarreko txikia", "binaka", "hamarreko txikia"),
    ("hamarreko handia", "binaka", "hamarreko handia"),
    ("puntua emanda", "puntuka", None),
    ("puntuka", "puntuka", "zortziko txikia"),
    ("bakarka", "bakarka", None),
    ("ganbara", "kartzela", None),
    ("kartzela", "kartzela", None),
    ("buruz buru", "buruz_buru", None),
)
LABELS = {
    "es": {
        "full": "Saio osoa · bertsoa.eus",
        "hitzetik": "Hitzetik Hortzera · EITB",
        "onenak": "Onenak · Tartalo (no oficial)",
        "session": "Semifinal {n} · {place}",
    },
    "en": {
        "full": "Saio osoa · bertsoa.eus",
        "hitzetik": "Hitzetik Hortzera · EITB",
        "onenak": "Onenak · Tartalo (unofficial)",
        "session": "Semifinal {n} · {place}",
    },
}


# -- the seed --------------------------------------------------------------------------------------


@cache
def seeds() -> dict[str, dict[str, Any]]:
    """The championships kept by hand, by their id."""
    found = {}
    for name in SEED_FILES:
        seed = json.loads((DATA / name).read_text(encoding="utf-8"))
        found[seed["id"]] = seed
    return found


def seed_of(key: str) -> dict[str, Any] | None:
    return seeds().get(key)


def session(slug: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """(championship, session) of a session's slug («2026-12-05-bilbo»), or None."""
    for seed in seeds().values():
        for item in seed["sessions"]:
            if item["slug"] == slug:
                return seed, item
    return None


def same_event(game: str, name: str) -> bool:
    """Whether a tournament the briefing or the model named is one kept here («Bertsolari Txapelketa Nagusia 2026»)."""
    said = f" {words(name)} "
    for seed in seeds().values():
        if seed["game"] != game or seed["start"][:4] not in said and seed["end"][:4] not in said:
            continue
        if any(f" {words(alias)} " in said for alias in seed["aliases"]):
            return True
    return False


def tournament(seed: dict[str, Any], language: str = "es") -> dict[str, Any]:
    """The championship as the tournaments' list keeps one."""
    texts = seed["texts"].get(language) or seed["texts"]["es"]
    return {
        "id": seed["id"],
        "game": seed["game"],
        "name": seed["name"],
        "stage": texts["stage"],
        "start": seed["start"],
        "end": seed["end"],
        "place": seed["place"],
        "tier": seed["tier"],
        "prize": None,
        "channel": seed["channel"],
        "url": seed["url"],
        "note": texts["note"],
        "curated": True,
    }


# -- links -----------------------------------------------------------------------------------------


def session_of(url: str | None) -> str | None:
    """The session a link is: bertsoa.eus's page of it, or the TV's player page of it; None for anything else."""
    parts = urlsplit(url or "")
    host = (parts.hostname or "").lower().removeprefix("www.")
    path = parts.path.rstrip("/")
    if host == SITE and path.startswith("/saioak/"):
        slug = path.removeprefix("/saioak/")
    elif path.endswith(TV_PAGE):
        slug = (parse_qs(parts.query).get("s") or [""])[0]
    else:
        return None
    return slug if session(slug) else None


def page_of(slug: str) -> str:
    return f"https://{SITE}/saioak/{slug}"


def moment_of(url: str | None) -> int:
    """The moment a session's link opens at: «?t=120s» (pc.at_link) or the player page's «#t=120»."""
    parts = urlsplit(url or "")
    found = (parse_qs(parts.query).get("t") or parse_qs(parts.fragment).get("t") or ["0"])[0].removesuffix("s")
    return int(found) if found.isdigit() else 0


def tv_link(base: str, slug: str, at: int = 0) -> str:
    """Atalaya's player page of a session as the TV's PC reaches it (`base`: how its agent reached us)."""
    return f"{base.rstrip('/')}{TV_PAGE}?{urlencode({'s': slug})}" + (f"#t={int(at)}" if at > 0 else "")


# -- phases ----------------------------------------------------------------------------------------


def _cut(value: Any, limit: int) -> str:
    plain = re.sub(r"\s+", " ", str(value or "")).strip()
    return plain if len(plain) <= limit else plain[:limit].rsplit(" ", 1)[0] + "…"


def _seconds(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not 0 <= value < 48 * 3600:
        return None
    return round(float(value), 1)


def exercise(title: str) -> dict[str, Any]:
    """What a clip's title says: {kind, label, meter, singers}. «Zortziko handia. A eta B» -> binaka, A and B."""
    text = _cut(title, 160)
    # Also «Bakarka Miren Artetxe», with no stop after the exercise.
    known = next((row for row in EXERCISES if text.casefold().startswith(row[0])), None)
    if known:
        name, kind, meter = known
        label, who = name.capitalize(), text[len(name) :].lstrip(" .:-–")
    else:
        head, _stop, who = text.partition(".")
        kind, meter, label = "other", None, head.strip()
    singers = [name.strip(" .") for name in re.split(r"\s+eta\s+|,\s*", who.strip()) if name.strip(" .")]
    return {"kind": kind, "label": label, "meter": meter, "singers": singers[:MAX_SINGERS]}


def stage_order(item: dict[str, Any]) -> list[str]:
    """A session's bertsolaris in the order they first sang (its clips'), never in the order of their points."""
    known = {words(name): name for name in item["singers"]}
    order: list[str] = []
    for clip in item["clips"]:
        for name in exercise(clip["title"])["singers"]:
            found = known.get(words(name))
            if found and found not in order:
                order.append(found)
    return order + sorted(name for name in item["singers"] if name not in order)


def safe(phase: dict[str, Any]) -> bool:
    """Whether a phase can be shown without spoilers: not the scoring, nor one whose words tell a result."""
    if phase["kind"] == "scoring":
        return False
    return not _TELLS.search(" ".join(str(phase.get(key) or "") for key in ("label", "topic", "topic_eu")))


def _finish(phases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for phase in phases:
        phase["safe"] = safe(phase)
        phase["spoiler"] = phase["kind"] == "buruz_buru"  # who sings it is who leads
    return phases


def clip_phases(clips: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """A whole session's phases from its clips: one per clip, its exercise and singers from its title."""
    phases = []
    for n, clip in enumerate(clips):
        found = exercise(clip["title"])
        start = float(clip["start"])
        phases.append(
            {
                "start": round(start, 1),
                "end": round(start + float(clip["seconds"]), 1),
                **found,
                "topic": None,
                "clip": n,
                "verses": [],
            }
        )
    return _finish(phases)


def clean_phases(raw: Any, duration: float | None = None) -> list[dict[str, Any]]:
    """An AI phase file's phases made safe: known kinds, times in order, texts cut, verses inside their phase."""
    rows = [row for row in (raw.get("phases") if isinstance(raw, dict) else None) or [] if isinstance(row, dict)]
    found = []
    for row in rows:
        start, end = _seconds(row.get("start")), _seconds(row.get("end"))
        if start is None or (duration and start >= duration):
            continue
        verses = []
        for verse in row.get("verses") or []:
            if not isinstance(verse, dict):
                continue
            at, until = _seconds(verse.get("start")), _seconds(verse.get("end"))
            if at is None or at < start or (end is not None and at >= end):
                continue
            verses.append({"start": at, "end": until, "singer": _cut(verse.get("singer"), 40) or None})
        verses.sort(key=lambda verse: verse["start"])
        clip = row.get("clip")
        found.append(
            {
                "start": start,
                "end": end,
                "kind": row.get("kind") if row.get("kind") in KINDS else "other",
                "label": _cut(row.get("label"), 60) or None,
                "singers": [name for name in (_cut(s, 40) for s in row.get("singers") or []) if name][:MAX_SINGERS],
                "topic": _cut(row.get("topic"), 220) or None,
                "topic_eu": _cut(row.get("topic_eu"), 220) or None,
                "meter": _cut(row.get("meter"), 40) or None,
                "clip": clip if isinstance(clip, int) and not isinstance(clip, bool) and clip >= 0 else None,
                "verses": verses[:MAX_VERSES],
            }
        )
    found.sort(key=lambda phase: phase["start"])
    kept: list[dict[str, Any]] = []
    for phase in found:
        if kept and phase["start"] <= kept[-1]["start"]:
            continue
        if kept and (kept[-1]["end"] is None or kept[-1]["end"] > phase["start"]):
            kept[-1]["end"] = phase["start"]
        kept.append(phase)
    if kept and kept[-1]["end"] is None and duration:
        kept[-1]["end"] = round(float(duration), 1)
    return _finish(kept[:MAX_PHASES])


def ai_phases(name: str, folder: Path | None = None) -> dict[str, Any] | None:
    """The AI's phases of a video or session (<youtube id>.json, <session slug>.json), or None without a file."""
    if not re.fullmatch(r"[\w-]{1,80}", name, re.ASCII):
        return None
    path = (folder or PHASES) / f"{name}.json"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    duration = _seconds(raw.get("duration")) if isinstance(raw, dict) else None
    phases = clean_phases(raw, duration)
    if not phases:
        return None
    method = raw.get("method") if isinstance(raw.get("method"), dict) else {}
    return {
        "phases": phases,
        "ai": True,
        "generated": _cut(raw.get("generated"), 40) or None,
        "method": _cut(" · ".join(str(value) for value in method.values() if value), 160) or None,
    }


def chapters_of(phases: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The phases as the explorer's chapters (and the PC's remote's list of jumps)."""
    return [
        {
            "at": int(phase["start"]),
            "title": " · ".join(filter(None, [phase["label"] or phase["kind"], ", ".join(phase["singers"][:3])])),
            "a": None,
            "b": None,
            "exact": True,
            "safe": phase["safe"] and not phase["spoiler"],
            "match": None,
            "spoiler": phase["spoiler"],
        }
        for phase in phases
    ]


# -- the guide -------------------------------------------------------------------------------------


def _table(points: list[dict[str, Any]]) -> list[dict[str, Any]]:
    ordered = sorted(points, key=lambda row: -row["points"])
    return [
        {"rank": n, "team": row["name"], "logo": None, "record": f"{row['points']:g}".replace(".", ",")}
        for n, row in enumerate(ordered, 1)
    ]


def _status(start: str, end: str, today: date) -> str:
    return "over" if end < today.isoformat() else "soon" if start > today.isoformat() else "live"


def _versions(seed: dict[str, Any], item: dict[str, Any], language: str, folder: Path | None) -> list[dict[str, Any]]:
    labels = LABELS.get(language) or LABELS["es"]
    title = labels["session"].format(n=item["n"], place=item["place"])
    common = {
        "title": title,
        "date": item["date"],
        "language": "eu",
        "casters": [],
        "singers": stage_order(item),
        "gai_jartzailea": item.get("gai_jartzailea"),
        "start": None,
        "checked": True,
        "round": item["round"],
        "results": {"winner": item["results"]["winner"], "rows": _table(item["results"]["points"])},
    }
    whole = ai_phases(item["slug"], folder) or {"phases": clip_phases(item["clips"]), "ai": False}
    versions = [
        {
            **common,
            "id": f"bz:{item['slug']}",
            "url": item["page"],
            "platform": "bertsoa",
            "video": item["slug"],
            "version": labels["full"],
            "kind": "full",
            "channel": SITE,
            "named": None,
            "seconds": round(sum(clip["seconds"] for clip in item["clips"])),
            "thumb": "",
            "clips": len(item["clips"]),
            **whole,
            "chapters": chapters_of(whole["phases"]),
        }
    ]
    for video in item["videos"]:
        found = ai_phases(video["id"], folder) or {"phases": [], "ai": False}
        versions.append(
            {
                **common,
                "id": f"yt:{video['id']}",
                "url": f"https://www.youtube.com/watch?v={video['id']}",
                "platform": "youtube",
                "video": video["id"],
                "version": labels[video["kind"]],
                "kind": video["kind"],
                "official": video["official"],
                "channel": video["channel"].lstrip("@"),
                "named": video["title"],  # its own title, shown only with spoilers on
                "seconds": video["seconds"],
                "thumb": thumb_path(f"https://i.ytimg.com/vi/{video['id']}/maxresdefault.jpg"),
                **found,
                "chapters": chapters_of(found["phases"]),
            }
        )
    return versions


def guide(seed: dict[str, Any], language: str, today: date, folder: Path | None = None) -> dict[str, Any]:
    """The championship's guide, in the explorer's shape and a little more (`bertso`: its phases, the final and
    the standings). Made from the seed and the phase files; nothing is asked of anybody."""
    texts = seed["texts"].get(language) or seed["texts"]["es"]
    sessions = [version for item in seed["sessions"] for version in _versions(seed, item, language, folder)]
    final = seed["final"]
    return {
        "summary": texts["summary"],
        "format": texts["format"],
        "broadcasts": [
            {
                "id": "eitb",
                "url": seed["channel"],
                "platform": "youtube",
                "name": "EITB",
                "language": "eu",
                "casters": [],
                "official": True,
            }
        ],
        "sessions": sessions,
        "matches": [],
        "stages": [],
        "languages": ["eu"],
        "sources": seed["sources"],
        "curated": True,
        "bertso": {
            "short": seed["short"],
            "phases": [
                {
                    "key": phase["key"],
                    "name": phase.get(language) or phase["es"],
                    "eu": phase["eu"],
                    "start": phase["start"],
                    "end": phase["end"],
                    "sessions": phase["sessions"],
                    "status": _status(phase["start"], phase["end"], today),
                }
                for phase in seed["phases"]
            ],
            "final": {
                **{key: final[key] for key in ("date", "time", "venue", "tv", "champion", "watch")},
                "finalists": final["finalists"],  # who went through: shown only with spoilers on
                "status": _status(final["date"], final["date"], today),
            },
            "standings": [
                {
                    "id": "finalaurrekoak",
                    "title": seed["standings"]["title"],
                    "note": seed["standings"]["note"],
                    "rows": _table(seed["standings"]["rows"]),
                }
            ],
        },
    }


def playlist(slug: str, folder: Path | None = None) -> dict[str, Any] | None:
    """A whole session to play as one: its clips back to back, the moment each starts, and its phases."""
    found = session(slug)
    if found is None:
        return None
    seed, item = found
    whole = ai_phases(slug, folder) or {"phases": clip_phases(item["clips"]), "ai": False}
    return {
        "slug": slug,
        "title": f"{item['place']} · {seed['short']}",
        "date": item["date"],
        "page": item["page"],
        "seconds": round(sum(clip["seconds"] for clip in item["clips"]), 1),
        "clips": [
            {"src": clip["mp4"], "start": clip["start"], "seconds": clip["seconds"], "title": clip["title"]}
            for clip in item["clips"]
            if urlsplit(clip["mp4"]).hostname == MEDIA_HOST
        ],
        **whole,
    }


# -- wiring ----------------------------------------------------------------------------------------


async def _session(request: web.Request) -> web.Response:
    """?s=<slug>: a whole session's clips to play back to back (the page's player and the TV's)."""
    _same_origin(request)
    found = playlist(request.query.get("s", "")[:80])
    if found is None:
        return _fail("not_found", 404)
    return web.json_response({"ok": True, **found}, headers={"Cache-Control": "no-store"})


def setup(app: web.Application) -> None:
    app.router.add_get("/api/bertso/session", _session)
