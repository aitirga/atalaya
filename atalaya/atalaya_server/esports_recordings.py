"""Match recordings, including uploads that are too short to be found as whole broadcasts.

The public pointers to SOOP's English uploads are in the order of the four groups,
semifinals and final on https://www.sc2links.com/tournament/?t_id=872 and ?t_id=874.
Confirm the channel, edition, round, match number and both opponents on YouTube. In
particular, the same players can meet twice in one group. No scores or fixtures are bundled.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from .esports import EsportsError, words
from .esports_archive import label_of, sides_in

# Only public pointers are shipped. Never persist a guessed fixture or claim an
# unavailable upload just because it is listed in a directory.
_SC2 = json.loads((Path(__file__).parent / "data/sc2-2026.json").read_text())


def _index(item: dict[str, Any]) -> dict[str, Any]:
    edition = words(item.get("season_name") or item["name"])
    return _SC2.get(edition, {}) if item["game"] == "sc2" and not item.get("table") else {}


def _pointers(entry: dict[str, Any], category: str) -> dict[str, tuple[str, str]]:
    return {video: (part["channel"], part["title"]) for part in entry.get(category, []) for video in part["videos"]}


def broadcasts(item: dict[str, Any]) -> dict[str, tuple[str, str]]:
    return _pointers(_index(item), "days")


def recording(
    facts: dict[str, Any], match: dict[str, Any], source: str, language: str, at: int, games: list[int]
) -> dict[str, Any]:
    from .esports_tournaments import video_link  # noqa: PLC0415

    video = facts["id"]
    return {
        "platform": facts["platform"],
        "video": video,
        "url": video_link(facts["platform"], video),
        "language": language,
        "channel": facts.get("channel") or "",
        "handle": facts.get("handle") or "",
        "seconds": facts["seconds"],
        "views": facts.get("views") or 0,
        "date": match["date"],
        "match": match["id"],
        "kind": "match",
        "source": source,
        "at": at,
        "games": games,
    }


def _gsl_match(matches: list[dict[str, Any]], title: str, season: str) -> dict[str, Any] | None:
    # One upload repeats a player's name before the edition tag.
    name = words(title).partition(f"2026 gsl s{season} ")[2]
    if name.startswith("finals "):
        stage, index = "playoffs", 2
    elif semi := re.match(r"ro 4 match([12]) ", name):
        stage, index = "playoffs", int(semi[1]) - 1
    elif group := re.match(r"ro (12|8) group ([ab]) match([1-5]) ", name):
        stage = f"group stage {1 if group[1] == '12' else 2} group {group[2]}"
        index = int(group[3]) - 1
    else:
        return None
    candidates = [m for m in matches if words(m.get("stage") or "") == stage]
    if len(candidates) <= index or not sides_in(title, candidates[index]):
        return None
    return candidates[index]


def _cast_match(matches: list[dict[str, Any]], facts: dict[str, Any]) -> dict[str, Any] | None:
    """One upload, both opponents and a single identifiable encounter.

    In a double-final upload only the start of the first series is known.
    The rest have no jump unless somebody provides the timestamps.
    """
    title = words(facts.get("title") or "")
    when = facts.get("start")
    if not when or facts.get("streamed") or not re.search(r"\b(?:v|vs)\b", title):
        return None
    candidates = [
        m
        for m in matches
        if m["status"] == "over" and -43200 <= when - m["begin"] <= 145 * 86400 and sides_in(title, m)
    ]
    if found := re.search(r"\bgroup ([a-f])\b", title):
        candidates = [m for m in candidates if found[0] in words(m.get("stage") or "")]
    elif " groups" in title:
        candidates = [m for m in candidates if "group" in words(m.get("stage") or "")]
    elif "playoff" in title:
        candidates = [m for m in candidates if "playoff" in words(m.get("stage") or "")]
    if len(candidates) > 1:
        labels = (
            ("upper bracket", "upper bracket"),
            ("lower bracket", "lower bracket"),
            ("ub ", "upper bracket"),
            ("lb ", "lower bracket"),
            ("semi final", "semifinal"),
            ("semifinal", "semifinal"),
            ("quarterfinal", "quarterfinal"),
            ("2nd place match", "decider"),
            ("1st place match", "winners"),
            ("decider", "decider"),
            ("elimination", "elimination"),
            ("winners match", "winners"),
            ("grand final", "grand final"),
            ("finals", "grand final"),
        )
        for clue, label in labels:
            if clue in title:
                candidates = [m for m in candidates if label in words(m.get("round") or "")]
                break
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1 and all(m.get("until") and ("final" in words(m.get("round") or "")) for m in candidates):
        combined = sum(m["until"] - m["begin"] for m in candidates)
        if all(m["date"] == candidates[0]["date"] for m in candidates) and facts["seconds"] >= combined > 0:
            return candidates[0]
    return None


def _gsl_session(matches: list[dict[str, Any]], facts: dict[str, Any], season: str) -> dict[str, Any] | None:
    """Full day uploaded later. No inferred chapters from its publication date."""
    title = words(facts.get("title") or "").partition(f"2026 gsl s{season} code s ")[2]
    if "full vod" not in title or facts["seconds"] < 1800:
        return None
    if title.startswith("ro 4 finals "):
        stage = "playoffs"
    elif group := re.match(r"ro ?(12|8) group ([ab]) ", title):
        stage = f"group stage {1 if group[1] == '12' else 2} group {group[2]}"
    else:
        return None
    return _session(matches, facts, stage, official=True)


def _session(
    matches: list[dict[str, Any]], facts: dict[str, Any], stage: str | None, *, official: bool = False
) -> dict[str, Any] | None:
    played = [m for m in matches if m["status"] == "over" and (stage is None or words(m.get("stage") or "") == stage)]
    if len({m["date"] for m in played}) != 1:
        return None
    video = recording(facts, played[0], "SC2Links" if official else "YouTube", "en", 0, [])
    for key in ("games", "at", "match"):
        video.pop(key)
    return {
        **video,
        "id": f"yt:{facts['id']}",
        "kind": "session",
        "official": official,
        "fixtures": [m["id"] for m in played],
        "label": label_of(facts.get("title") or ""),
        "chapters": facts.get("chapters") or [],
        "clock": False,
        "streamed": False,
        "start": None,
        "end": None,
        "thumb": facts.get("thumb") or "",
    }


async def indexed(
    home: Any, item: dict[str, Any], row: dict[str, Any], failures: set[tuple[str, str]], *, recheck: bool = False
) -> None:
    entry = _index(item)
    if not entry:
        return
    key = item["id"]
    pointers = _pointers(entry, "casts")
    gsl = entry.get("gsl") or []
    full = entry.get("full") or []
    recaps = {row["video"]: row for row in entry.get("recaps", [])}
    pending = [("youtube", v) for v in [*gsl, *full, *recaps, *pointers] if recheck or f"yt:{v}" not in row["videos"]]
    for i in range(0, len(pending), 5):
        answers = await home.check_videos(pending[i : i + 5], failures)
        matches = home.archive.matches(key)
        for (_, vid), facts in answers.items():
            if recheck and facts is None and ("youtube", vid) not in failures:
                row["videos"].pop(f"yt:{vid}", None)
            if not facts or facts.get("unchecked") or facts.get("live") or not facts.get("seconds"):
                continue
            if facts.get("platform") != "youtube" or facts.get("id") != vid:
                continue
            title = words(facts.get("title") or "")
            handle = (facts.get("handle") or "").casefold()
            if vid in recaps:
                recap = recaps[vid]
                if (
                    handle == recap["channel"]
                    and recap["title"] in title
                    and facts["seconds"] >= 1800
                    and (session := _session(matches, facts, recap["stage"]))
                ):
                    row["videos"][session["id"]] = session
                continue
            if vid in gsl or vid in full:
                if handle != "@soopesports_en":
                    continue
                season = words(item.get("season_name") or item["name"]).split()[2]
                if vid in full:
                    if session := _gsl_session(matches, facts, season):
                        row["videos"][session["id"]] = session
                        row["index_url"] = entry["index"]
                    continue
                match = _gsl_match(matches, title, season)
            else:
                channel, clue = pointers[vid]
                if handle != channel or clue not in title:
                    continue
                match = _cast_match(matches, facts)
            if match:
                mark = f"yt:{vid}"
                row["videos"][mark] = {
                    **recording(facts, match, "SC2Links" if gsl else "YouTube", "en", 0, []),
                    "id": mark,
                    "official": bool(gsl),
                }
                if entry.get("index"):
                    row["index_url"] = entry["index"]


async def attach(home: Any, args: dict[str, Any], *, broadcast: bool = False) -> dict[str, Any]:
    """The person supplies the association. The provider confirms the public video and its length."""
    from .esports_tournaments import link_moment, video_of  # noqa: PLC0415

    key, url = args.get("id"), args.get("url")
    if not isinstance(key, str) or not home.tournament(key) or not isinstance(url, str) or len(url) > 1024:
        raise EsportsError("use a championship id and a video URL")
    matches = home.archive.matches(key)
    match = next((m for m in matches if m["id"] == args.get("match")), None)
    day = args.get("day")
    if broadcast:
        if not day or not any(m["date"] == day and m["status"] == "over" for m in matches):
            raise EsportsError("select a day with completed matches from this championship")
    elif not match or match["status"] in ("canceled", "postponed", "soon"):
        raise EsportsError("select a match from this championship")
    try:
        pair = video_of(url)
        at = args["at"] if args.get("at") is not None else (link_moment(url) or 0)
    except ValueError:
        pair = None
    if not pair:
        raise EsportsError("use one public YouTube or Twitch recording")
    games = [] if args.get("games") is None else args["games"]
    language = args.get("language") or ""
    if not isinstance(language, str) or not re.fullmatch(r"[a-z]{2}|", language):
        raise EsportsError("language must be a two-letter code")
    if broadcast and (at or games or args.get("match")):
        raise EsportsError("use a full video without match offsets")
    if (
        type(at) is not int
        or at < 0
        or not isinstance(games, list)
        or len(games) > 32
        or any(type(t) is not int or t < at for t in games)
        or games != sorted(set(games))
        or (match and match.get("maps") and len(games) > len(match["maps"]))
    ):
        raise EsportsError("use increasing offsets in whole seconds from the beginning of the video")
    if home.briefing.demo:
        raise EsportsError("unavailable in demo")
    facts = (await home.check_videos([pair])).get(pair)
    if (
        not facts
        or facts.get("live")
        or facts.get("unchecked")
        or not facts.get("seconds")
        or facts.get("id") != pair[1]
        or facts.get("platform") != pair[0]
    ):
        raise EsportsError("the provider could not confirm this recording")
    if (games[-1] if games else at) >= facts["seconds"]:
        raise EsportsError("an offset is outside the recording")
    row = home.archive.kept.get(key)
    if not row:
        raise EsportsError("the championship changed while checking this recording")
    if broadcast:
        session = _session([m for m in home.archive.matches(key) if m["date"] == day], facts, None)
        if not session:
            raise EsportsError("the championship changed while checking this recording")
        # A supplied date, even with recognisable players in the description, says nothing
        # about which boards or chapters the recording covers.
        video = {**session, "language": language, "source": "Atalaya", "fixtures": [], "chapters": []}
        mark = f"saved-day:{day}:{pair[0]}:{pair[1]}"
        for existing in row["videos"].values():
            if (
                existing["kind"] == "session"
                and (existing["platform"], existing["video"]) == pair
                and existing["id"] != mark
            ):
                raise EsportsError("this broadcast is already in the championship")
        target = {"day": day}
        linked = [v for v in row["videos"].values() if v["kind"] == "session" and v["date"] == day]
    else:
        if not match or not any(m["id"] == match["id"] and m["status"] == match["status"] for m in row["matches"]):
            raise EsportsError("the championship changed while checking this recording")
        mark = f"saved:{match['id']}:{pair[0]}:{pair[1]}"
        video = recording(facts, match, "Atalaya", language, at, games)
        target = {"match": match["id"], "at": at}
        linked = [v for v in row["videos"].values() if v.get("match") == match["id"]]
    if mark not in row["videos"] and sum(bool(v.get("manual")) for v in linked) >= 3:
        raise EsportsError("three recordings already linked here")
    old = row["videos"].get(mark)
    row["videos"][mark] = {**video, "id": mark, "manual": True}
    try:
        home.archive.save(required=True)
    except EsportsError:
        if old is None:
            row["videos"].pop(mark, None)
        else:
            row["videos"][mark] = old
        raise
    home._together.pop(key, None)
    return {"id": key, **target, "url": video["url"], "verified": True, "association": "manual"}
