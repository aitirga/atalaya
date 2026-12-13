"""The matches inside a long broadcast on the PC's TV, found by looking at it: where each one starts, to jump there.

A day of esports on Twitch or YouTube is one long video with several matches in it, and most come without
chapters. The PC's agent has a scout (atalaya_pc.chrome.Scout): a second Chrome with no window and no sound
that opens the same video and shows any moment of it, while the TV goes on as it was. The cheap model reads
each frame the scout sends and says which match it belongs to (the two sides on the scoreboard or the
draft) and nothing else: never a score.

Finding them:

1. A look every STEP seconds over the whole video says which matches are in it and roughly where.
2. Before the first look at each match, the moment halfway back to the look before is read, again and
   again, until the start is known within PRECISION: a match starts at the first frame that names it (its
   draft, its line-ups, the desk's «up next»), which is where a jump should land.
3. Looks of the same two sides one after another are one match (a best-of-three is one block, its games
   are not told apart); one look alone is not a match (a replay at the desk).

A video whose first FIRST_LOOKS looks are not of esports at all (a talk show, a film) is not a match
broadcast, and nothing more is spent on it; a long pre-show at the desk is. A
Twitch channel live has no past in its player: its recording (found by the scout on its videos page) is
what is looked at and jumped into, and its new part is looked at again every RESCAN_SECONDS while it is on.

What the remote gets: the matches as blocks, all the same size (a block's length would say how a series
went), each with its two sides and where it starts, and whether looking goes on. It shows the one on
and, with spoilers hidden, the sides of the ones after it only once asked (views/pc.js).

Every frame read counts against the assistant's budget (kind "quick"), as the PC's; at most MAX_FRAMES
are read per video. What was found is kept per video in data/esports/live_matches.json.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from .ai import BudgetError
from .hub import log
from .pc import PCS, PcError, Pcs, video_mark

STEP = 600.0  # the first looks, one every ten minutes: shorter than any match
PRECISION = 45.0  # how close a match's start is found
FIRST_LOOKS = 4  # looks with nothing of esports in them: not a match broadcast
MIN_LENGTH = 1800.0  # a shorter video is one match at most
MIN_LOOKS = 2  # looks of the same match for it to be one
MAX_FRAMES = 120  # frames read per video, ever
RESCAN_SECONDS = 300.0  # a live stream's new part is looked at this often
FRAME_SECONDS = 90.0  # the scout opening the video and finding a moment
BUSY_SECONDS = 60.0  # the budget is spent for now: wait
KEPT = 40  # videos remembered
LIVE_KEPT_SECONDS = 6 * 3600  # a live stream's recording, after the TV left the live page for it
MAX_NAME = 24
FINDER = 3  # what was found by an older way of finding is found again
MISSES = 2  # a moment that would not show this many times is taken as showing nothing
OPEN_TRIES = 3  # first looks at a video that would not show

PROMPT = """You see one frame of a video, most often an esports broadcast, and say which match it belongs to.

scene: "match" while a game between two sides is on screen or about to start (the game itself, a draft or pick \
and ban, a loading screen, the line-ups, the players walking on stage, a «next match» card); "desk" for the \
analysts' desk, the casters, an interview or a replay at the desk; "break" for a break screen, an ad, a \
countdown or the schedule; "other" for anything that is not an esports broadcast.

teams: the two sides of the match this frame belongs to, as the broadcast writes them on its scoreboard, draft \
or overlay, left side first: teams by their short tags (G2, MKOI, T1) when it shows them; in a game of one against \
one (chess, StarCraft, fighting games) the two players, by the shortest name the overlay uses for each. \
Empty when the frame does not say which match it is: a desk talking about several matches, a break, a schedule, \
a results table, a bracket. Never take them from a schedule, a table or a bracket.

game: the game played (League of Legends, Counter-Strike 2, Valorant, Dota 2…), or empty.

Do not read scores, results or times: they are not asked for."""

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "scene": {"type": "string", "enum": ["match", "desk", "break", "other"]},
        "teams": {"type": "array", "items": {"type": "string"}},
        "game": {"type": "string"},
    },
    "required": ["scene", "teams", "game"],
    "additionalProperties": False,
}


def _name(raw: Any) -> str:
    return re.sub(r"\s+", " ", str(raw or "")).strip()[:MAX_NAME]


def _key(name: str) -> str:
    return re.sub(r"[^0-9a-z]", "", name.casefold())


COMMON = {"team", "esports", "gaming", "club", "fc", "the"}  # words many sides share


def _last(name: str) -> str:
    """A side's last word that names it: a player's surname («Wesley So» → so), a team's name («Team Liquid»)."""
    words = [_key(word) for word in name.split()]
    words = [word for word in words if word and word not in COMMON]
    return words[-1] if words else ""


def _same_side(a: str, b: str) -> bool:
    """«G2» and «G2 Esports», «MKOI» and «mkoi», «So» and «Wesley So», «Pragg» and «Praggnanandhaa R»: the
    same side as the model wrote it at two moments."""
    ka, kb = _key(a), _key(b)
    if not ka or not kb:
        return False
    if ka == kb or (min(len(ka), len(kb)) >= 2 and (ka.startswith(kb) or kb.startswith(ka))):  # noqa: PLR2004
        return True
    la, lb = _last(a), _last(b)  # the surnames, or a team's own name without «Team»
    if la == lb and len(la) >= 2:  # noqa: PLR2004
        return True
    return min(len(la), len(lb)) >= 3 and (la.startswith(lb) or lb.startswith(la))  # noqa: PLR2004


def same_match(a: list[str], b: list[str]) -> bool:
    """Two looks at the same pairing, whichever side each wrote first."""
    if len(a) != 2 or len(b) != 2:  # noqa: PLR2004
        return False
    return (_same_side(a[0], b[0]) and _same_side(a[1], b[1])) or (_same_side(a[0], b[1]) and _same_side(a[1], b[0]))


def read_look(raw: Any) -> dict[str, Any]:
    """The model's answer as a look: {teams: two names or none, game, esports: whether it is an esports broadcast}."""
    raw = raw if isinstance(raw, dict) else {}
    teams = [_name(side) for side in raw.get("teams") or [] if _name(side)]
    if len(teams) != 2 or _key(teams[0]) == _key(teams[1]) or raw.get("scene") in ("break", "other"):  # noqa: PLR2004
        teams = []
    game = _name(raw.get("game"))
    return {"teams": teams, "game": game, "esports": raw.get("scene") != "other" or bool(game)}


def _looks(found: dict[str, Any]) -> list[tuple[float, dict[str, Any]]]:
    return sorted(((float(at), look) for at, look in (found.get("looks") or {}).items()), key=lambda item: item[0])


def groups(found: dict[str, Any]) -> list[list[tuple[float, dict[str, Any]]]]:
    """The looks that name a match, gathered while they name the same one (the looks naming none in between
    do not part them)."""
    gathered: list[list[tuple[float, dict[str, Any]]]] = []
    for at, look in _looks(found):
        if not look.get("teams"):
            continue
        if gathered and same_match(gathered[-1][-1][1]["teams"], look["teams"]):
            gathered[-1].append((at, look))
        else:
            gathered.append([(at, look)])
    return gathered


def _usual(side: str, spelled: list[str]) -> str:
    """How a side was written most often among the looks of its match, the shorter on a tie."""
    return min((name for name in spelled if _same_side(side, name)), key=lambda name: (-spelled.count(name), len(name)))


def blocks(found: dict[str, Any]) -> list[dict[str, Any]]:
    """The matches found, in order: {teams, at, game}. A match seen once is not one, unless it is the last of a
    stream still live (it has only just started)."""
    gathered = groups(found)
    index = 1
    while index < len(gathered) - 1:  # one look of another match inside a match (a replay at the desk)
        before, alone, after = gathered[index - 1 : index + 2]
        if len(alone) == 1 and same_match(before[-1][1]["teams"], after[0][1]["teams"]):
            gathered[index - 1 : index + 2] = [before + after]
        else:
            index += 1
    kept = [
        group
        for index, group in enumerate(gathered)
        if len(group) >= MIN_LOOKS or (found.get("live") and index == len(gathered) - 1)
    ]
    merged: list[list[tuple[float, dict[str, Any]]]] = []
    for group in kept:  # a look of no match kept between two of the same one parted them
        if merged and same_match(merged[-1][-1][1]["teams"], group[0][1]["teams"]):
            merged[-1].extend(group)
        else:
            merged.append(list(group))
    said = []
    for group in merged:
        # Each side by the way it was written most often, the shorter on a tie: «Praggnanandhaa», not a cut full name.
        spelled = [side for _, look in group for side in look["teams"]]
        names = [_usual(side, spelled) for side in group[0][1]["teams"]]
        games = [look["game"] for _, look in group if look.get("game")]
        said.append({"teams": names, "at": int(group[0][0]), "game": max(set(games), key=games.count) if games else ""})
    return said


def next_moment(found: dict[str, Any]) -> float | None:
    """Where to look next: the first look not taken yet every STEP to the end, then halfway back from each
    match's first look to the look before it, while that is more than PRECISION away. None: all is known."""
    end = float(found.get("end") or 0)
    taken = [at for at, _ in _looks(found)]
    at = STEP / 10
    while at < end - 30:
        if not any(abs(at - done) < STEP / 2 for done in taken):
            return at
        at += STEP
    for group in groups(found):
        first = group[0][0]
        before = max((done for done in taken if done < first), default=0.0)
        if first - before > PRECISION:
            return round((first + before) / 2, 1)
    return None


def _channel(url: str) -> str | None:
    """A Twitch channel's name in its address (twitch.tv/lec), None for anything else."""
    parts = urlsplit(url or "")
    path = parts.path.strip("/").split("/")
    host = (parts.hostname or "").lower().removeprefix("www.").removeprefix("m.")
    if host == "twitch.tv" and len(path) == 1 and re.fullmatch(r"[A-Za-z0-9_]{2,40}", path[0]):
        return path[0].lower()
    return None


def _bare(url: str) -> str:
    parts = urlsplit(url)
    query = "&".join(item for item in parts.query.split("&") if item and not item.startswith("t="))
    return parts._replace(query=query, fragment="").geturl()


class LiveMatches:
    def __init__(self, pcs: Pcs, assistant: Any, folder: Path | None) -> None:
        self.pcs = pcs
        self.assistant = assistant
        self.path = folder / "live_matches.json" if folder else None
        self.found: dict[str, dict[str, Any]] = {}
        self.running: dict[str, asyncio.Task[None]] = {}
        self.recordings: dict[str, tuple[float, str | None]] = {}  # channel -> (until, its live stream's recording)
        if self.path and self.path.exists():
            with contextlib.suppress(OSError, ValueError):
                kept = json.loads(self.path.read_text())
                self.found = kept if isinstance(kept, dict) else {}

    @property
    def enabled(self) -> bool:
        return self.path is not None and bool(getattr(self.assistant, "enabled", False))

    async def answer(self, pc_id: str) -> dict[str, Any]:
        """What the remote shows of the video on the PC's TV: {state, blocks, url, live, channel}.

        state: "off" (nothing to look at, or no assistant), "looking", "done", "none" (no match in it),
        "short", "spent" (the budget ran out), "failed" (the PC could not open it). Asking starts the looking,
        or its next round for a live stream.
        """
        page = (self.pcs.link(pc_id).state.get("page") or {}) if self.enabled else {}
        source = await self._source(pc_id, page) if page.get("url") else None
        if source is None:
            return {"state": "off", "blocks": []}
        key = source["key"]
        if (self.found.get(key) or {}).get("v") != FINDER:
            self.found[key] = {"url": source["url"], "looks": {}, "end": 0, "frames": 0, "v": FINDER}
        found = self.found[key]
        if source.get("channel"):  # the recording of a live stream: still growing after a jump into it
            found["channel"], found["live_seen"] = source["channel"], time.time()
        seen = time.time() - float(found.get("live_seen") or 0)
        found["live"] = bool(found.get("channel")) and seen < LIVE_KEPT_SECONDS
        task = self.running.get(key)
        stale = time.time() - float(found.get("at") or 0) > RESCAN_SECONDS
        unseen = found.get("state") in ("done", "failed") and not found["looks"]  # nothing was ever seen
        if (task is None or task.done()) and (not found.get("state") or unseen or (found["live"] and stale)):
            self.running[key] = asyncio.create_task(self._look(pc_id, key))
        looking = key in self.running and not self.running[key].done()
        return {
            "state": "looking" if looking else found.get("state") or "looking",
            "blocks": blocks(found),
            "url": source["url"],
            "live": found["live"],
            "channel": found.get("channel") if found["live"] else None,
            # What was read at each moment (sides only, never a score): to see why a match starts where it does.
            "looks": [[int(at), look.get("teams") or []] for at, look in _looks(found)],
        }

    async def _source(self, pc_id: str, page: dict[str, Any]) -> dict[str, Any] | None:
        """What to look at for the page on the TV: the video itself, or a live Twitch channel's recording."""
        url = str(page.get("url") or "")
        mark = video_mark(url)
        if mark:
            return {"key": mark, "url": _bare(url), "live": False}
        channel = _channel(url)
        if channel is None or not (page.get("video") or {}).get("live"):
            return None
        until, recording = self.recordings.get(channel, (0.0, None))
        if until < time.time():
            try:
                answer = await self.pcs.link(pc_id).ask("scout_recording", seconds=FRAME_SECONDS, channel=channel)
                recording = answer.get("url") if isinstance(answer, dict) else None
            except PcError as error:
                log.info("live matches: no recording of %s: %s", channel, error)
                recording = None
            self.recordings[channel] = (time.time() + RESCAN_SECONDS, recording)
        mark = video_mark(recording)
        if not recording or not mark:
            return None
        return {"key": mark, "url": recording, "live": True, "channel": f"https://www.twitch.tv/{channel}"}

    async def _look(self, pc_id: str, key: str) -> None:
        found = self.found[key]
        found["state"] = None
        try:
            found["state"] = await self._find(pc_id, found)
        except PcError as error:  # the PC away or restarting (updating itself): asked again on the next look
            log.info("live matches: the PC could not look at %s: %s", found["url"], error)
            found["state"] = None
        except Exception:
            log.exception("live matches: looking at %s failed", found["url"])
            found["state"] = "done"
        finally:
            found["at"] = time.time()
            self._save()

    async def _find(self, pc_id: str, found: dict[str, Any]) -> str:
        # How long it is: the first look says. A live stream's recording grows: its page is loaded again
        # and looked at where the last round ended.
        for _ in range(OPEN_TRIES):  # an ad before the video, a slow start: tried again
            if found["end"]:
                break
            if not await self._frame(pc_id, found, STEP / 10):
                return "spent"
        if not found["end"]:
            return "failed"
        grown = found.get("live") and found["frames"] > 1
        if grown and not await self._frame(pc_id, found, max(STEP / 10, found["end"] - 30), reload=True):
            return "spent"
        if found["end"] < MIN_LENGTH and not found.get("live"):
            return "short"
        while (at := next_moment(found)) is not None:
            if found["frames"] >= MAX_FRAMES:
                return "done"
            if len(found["looks"]) >= FIRST_LOOKS and not any(look.get("esports") for look in found["looks"].values()):
                return "none"
            if not await self._frame(pc_id, found, at):
                return "spent"
        log.info("live matches: %s has %d matches (%d frames)", found["url"], len(blocks(found)), found["frames"])
        return "done" if groups(found) or len(found["looks"]) < FIRST_LOOKS else "none"

    async def _frame(self, pc_id: str, found: dict[str, Any], at: float, reload: bool = False) -> bool:
        """Look at one moment and keep what the model read there; False when the budget is spent for today."""
        while True:
            try:
                self.assistant.budget.take("quick", f"pc-scout:{pc_id}")
                break
            except BudgetError as error:
                if "today" in str(error):
                    return False
                await asyncio.sleep(BUSY_SECONDS)
        found["frames"] += 1
        shot = await self.pcs.link(pc_id).ask("scout", seconds=FRAME_SECONDS, url=found["url"], at=at, reload=reload)
        shot = shot if isinstance(shot, dict) else {}
        end = shot.get("end")
        # The length only from a moment reached and drawn: an ad before the video has its own.
        if shot.get("jpeg") and isinstance(end, int | float) and not isinstance(end, bool) and end > 0:
            found["end"] = float(end)
        look: dict[str, Any] = {"teams": [], "game": "", "esports": True}  # not seen: nothing said
        if not shot.get("jpeg"):
            misses = found.setdefault("misses", {})
            misses[str(round(at, 1))] = misses.get(str(round(at, 1)), 0) + 1
            if misses[str(round(at, 1))] < MISSES:
                return True  # asked again next time round
        else:
            answer = await self.assistant.structured(
                PROMPT, f"A frame at {int(at)} s.", SCHEMA, image=f"data:image/jpeg;base64,{shot['jpeg']}"
            )
            look = read_look(answer)
        found["looks"][str(round(at, 1))] = look
        return True

    def _save(self) -> None:
        if self.path is None:
            return
        newest = sorted(self.found.items(), key=lambda item: float(item[1].get("at") or 0), reverse=True)[:KEPT]
        self.found = dict(newest)
        with contextlib.suppress(OSError):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.found, ensure_ascii=False))
            tmp.replace(self.path)


LIVE_MATCHES = web.AppKey("live_matches", LiveMatches)


def setup(app: web.Application, matches: LiveMatches) -> None:
    app[LIVE_MATCHES] = matches
    app.router.add_get("/api/pc/{id}/matches", _matches)


async def _matches(request: web.Request) -> web.Response:
    """The matches inside the video on the PC's TV, as they are found: {state, blocks, url, live, channel}."""
    pcs = request.app[PCS]
    pc_id = request.match_info["id"]
    if pc_id not in pcs.paired:
        raise web.HTTPNotFound(text="no such PC")
    try:
        return web.json_response(await request.app[LIVE_MATCHES].answer(pc_id))
    except PcError:
        return web.json_response({"state": "off", "blocks": []})
