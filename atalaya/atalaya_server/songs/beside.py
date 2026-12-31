"""The chords somebody has for a song, beside the ones others have written for it (sources.py): what theirs has and
ours does not, to be offered one line at a time. Nothing is changed here: whoever plays decides, and what they say no
to is not offered again.

Most differences are not mistakes. A chord that can be played for theirs is left alone (Am7 for C), and so is a song
played in another way altogether. What looks done on purpose, such as an altered chord or the same change all through
the song, is told apart: `yours`.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

from .music import CANONICAL, plain, shift_chord, sounds
from .tune import _STEPS, _syllables, spread

ANOTHER = 0.6  # sharing less than this, theirs is another way to play the song, and says nothing of ours
ALIKE = 0.75  # and less than this, its other chords are more likely a choice than a mistake
LEAST = 4  # chords in the same places, to say anything
LOOSE = 3  # chords one after another past the end of a line: they are written in its margin, not over their letters
KEEP = 4  # sheets of each song
SOUGHT_AGAIN = 90 * 86400  # before the agent looks for a song once more
MANY = 3  # the same change in as many lines is a way of playing it
RICH = re.compile(r"alt|b5|b9|#|13|dim|6|/|maj|9|sus|aug")
NEAR = 2  # how many syllables away two chords can be and still be the same one, written with less care


def _parts(name: str) -> tuple[int, str, str] | None:
    """The root, whether it is minor, diminished or major, and the rest of a chord."""
    if not (match := CANONICAL.fullmatch(name)):
        return None
    step = (_STEPS[match[1]] + {"#": 1, "b": -1}.get(match[2], 0)) % 12
    kind = "dim" if re.match(r"dim|m7b5", match[3]) else "m" if re.match(r"m(?!aj)", match[3]) else ""
    return step, kind, match[3]


def _agree(mine: str, theirs: str, steps: int = 0) -> bool:
    """Whether they are the same chord, one perhaps with more in it: C7 and C, D/F# and D."""
    a, b = _parts(mine), _parts(theirs)
    if a is None or b is None:
        return True  # nobody can say
    same = a[0] == (b[0] + steps) % 12 and a[1] == b[1]
    return same or a[0] == (b[0] + steps) % 12 and any(re.search(r"sus|^5$", one[2]) for one in (a, b))


def _notes(name: str) -> set[int]:
    """The notes of a chord, from C."""
    if (parts := _parts(name)) is None:
        return set()
    root, kind, rest = parts
    third, fifth = {"": (4, 7), "m": (3, 7), "dim": (3, 6)}[kind]
    if match := re.search(r"sus(\d?)", rest):
        third = 2 if match[1] == "2" else 5
    if "aug" in rest or "#5" in rest:
        fifth = 8
    notes = {0, third, fifth}
    if re.search(r"maj\d", rest):
        notes.add(11)
    elif re.search(r"(?<!b)(?<!#)(7|9|11|13)|alt", rest) and "add" not in rest:
        notes.add(10)
    elif "6" in rest:
        notes.add(9)
    return {(root + note) % 12 for note in notes}


def _goes(mine: str, theirs: str) -> bool:
    """Whether one can be played for the other: the same chord, or another with most of its notes, as Am7 for C. Not
    C minor for C."""
    a, b = _parts(mine), _parts(theirs)
    if a is None or b is None or _agree(mine, theirs):
        return True
    return a[0] != b[0] and len(_notes(mine) & _notes(theirs)) >= 2


def _by_syllable(line: dict[str, Any]) -> list[tuple[int, dict[str, Any]]]:
    places = _syllables(line["text"])
    return [
        (len(places) if one["at"] >= len(line["text"]) else max(sum(1 for at in places if at <= one["at"]) - 1, 0), one)
        for one in line["chords"]
        if not one.get("mine")
    ]


def _pairs(mine: list[Any], theirs: list[Any], steps: int) -> list[tuple[int | None, int | None]]:
    """Which chord of a line is which of the other one, in their order; None for one alone."""
    best: dict[tuple[int, int], tuple[float, list[tuple[int | None, int | None]]]] = {(0, 0): (0.0, [])}
    for i in range(len(mine) + 1):
        for j in range(len(theirs) + 1):
            if (i, j) == (0, 0):
                continue
            ways = []
            if i:
                cost, way = best[i - 1, j]
                ways.append((cost + 1.0, [*way, (i - 1, None)]))
            if j:
                cost, way = best[i, j - 1]
                ways.append((cost + 1.0, [*way, (None, j - 1)]))
            if i and j:
                away = abs(mine[i - 1][0] - theirs[j - 1][0])
                same = _agree(mine[i - 1][1]["name"], theirs[j - 1][1]["name"], steps)
                if away <= (2 * NEAR if same else NEAR):
                    cost, way = best[i - 1, j - 1]
                    ways.append((cost + 0.15 * away + (0 if same else 1.2), [*way, (i - 1, j - 1)]))
            best[i, j] = min(ways, key=lambda way: way[0])
    return best[len(mine), len(theirs)][1]


def _bare(part: dict[str, Any]) -> bool:
    return any(line["text"] for line in part["lines"]) and not any(line["chords"] for line in part["lines"])


def _filled(song: dict[str, Any], sections: list[dict[str, Any]], steps: int | None) -> dict[str, Any] | None:
    """The parts with no chords at all, with those of another part of the song sung like them, or theirs."""
    ours = spread(song["sections"])
    lines = []
    for s, part in enumerate(song["sections"]):
        if not _bare(part):
            continue
        if not song.get("source") and not sections and any(line["chords"] for line in ours[s]["lines"]):
            source, up = ours[s]["lines"], 0
        elif steps is not None and s < len(sections):
            source, up = sections[s]["lines"], steps
        else:
            continue
        for row, line in enumerate(source):
            edits = [
                {"at": one["at"], "name": shift_chord(one["name"], up)} for one in line["chords"] if not one.get("mine")
            ]
            if edits:
                lines.append({"s": s, "l": row, "edits": edits})
    return {"kind": "fill", "yours": False, "lines": lines} if lines else None


def compare(song: dict[str, Any], sections: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """What the chords of somebody else, already over the same words (`lay`), say of the ones a song has:
    { steps: how many semitones theirs go up to be in its tone, same: how much of it goes with theirs, seen: in how
    many places, tips }. Each tip is a line, and the ones like it in the other verses: { kind, yours, lines: [{ s, l,
    edits: [{ at, name, old? }] }] }, where `old` is the chord it would be instead of. A "fill" has every line of the
    parts with no chords; an "add" only puts chords, and a "swap" changes some."""
    sections = sections or []
    if not sounds(song):
        return {"steps": 0, "same": 0.0, "seen": 0, "tips": []}
    bare = {s for s, part in enumerate(song["sections"]) if _bare(part)}
    lines = [
        (s, row, _by_syllable(line), _by_syllable(sections[s]["lines"][row]))
        for s, part in enumerate(song["sections"])
        for row, line in enumerate(part["lines"])
        if s not in bare and s < len(sections) and row < len(sections[s]["lines"])
    ]

    def shared(steps: int) -> int:
        return sum(
            1
            for _, _, mine, theirs in lines
            for i, j in _pairs(mine, theirs, steps)
            if i is not None and j is not None and _agree(mine[i][1]["name"], theirs[j][1]["name"], steps)
        )

    steps = max(range(12), key=lambda one: (shared(one), one == 0))
    found: list[tuple[int, int, list[dict[str, Any]]]] = []
    good = bad = 0
    sounding = ""  # the chord of ours that goes on from the line before
    for s, row, mine, theirs in lines:
        text = song["sections"][s]["lines"][row]["text"]
        loose = sum(one["at"] >= len(text) for _, one in mine) >= LOOSE
        if not text or loose:
            sounding = mine[-1][1]["name"] if mine else sounding
            continue
        edits: list[dict[str, Any]] = []
        pairs = _pairs(mine, theirs, steps)
        pairs.sort(key=lambda pair: mine[pair[0]][0] if pair[0] is not None else theirs[pair[1]][0])  # as they sound
        for i, j in pairs:
            if j is None:
                sounding = mine[i][1]["name"]
                continue
            other = theirs[j][1]
            name = shift_chord(other["name"], steps)
            if i is None:
                if not sounding or not _goes(sounding, name):
                    edits.append({"at": min(other["at"], len(text)), "name": name})
                    sounding = name
                continue
            chord = mine[i][1]
            sounding = chord["name"]
            if _goes(sounding, name) or (chord.get("or") and _goes(chord["or"], name)):
                good += 1
            else:
                bad += 1
                edits.append({"at": chord["at"], "name": name, "old": sounding})
        if edits:
            found.append((s, row, edits))
    seen = good + bad
    same = round(good / seen, 2) if seen else 0.0
    sure = seen >= LEAST and same >= ANOTHER
    tips = []
    if fill := _filled(song, sections, steps if sure else None):
        tips.append(fill)
    if sure:
        once: dict[tuple[Any, ...], dict[str, Any]] = {}
        for s, row, edits in found:
            mark = (song["sections"][s]["kind"], row, tuple((one["name"], one.get("old")) for one in edits))
            kind = "swap" if any("old" in one for one in edits) else "add"
            tip = once.setdefault(mark, {"kind": kind, "yours": False, "lines": []})
            tip["lines"].append({"s": s, "l": row, "edits": edits})
        swaps = Counter(
            pair
            for tip in once.values()
            for pair in {(one["old"], one["name"]) for one in tip["lines"][0]["edits"] if "old" in one}
        )
        for tip in once.values():
            olds = [one for one in tip["lines"][0]["edits"] if "old" in one]
            tip["yours"] = bool(olds) and (
                same < ALIKE or all(RICH.search(one["old"]) or swaps[one["old"], one["name"]] >= MANY for one in olds)
            )
        tips += sorted(once.values(), key=lambda tip: (tip["yours"], tip["kind"] == "swap"))
    return {"steps": steps, "same": same, "seen": seen, "tips": tips}


def _hash(what: Any) -> str:
    return hashlib.sha256(json.dumps(what, ensure_ascii=False).encode()).hexdigest()[:16]


def words_of(song: dict[str, Any]) -> str:
    """A name for its words, which stays while only the chords change."""
    return _hash(
        [2, song["title"], song["author"], [[line["text"] for line in part["lines"]] for part in song["sections"]]]
    )


def mark_of(song: dict[str, Any], tip: dict[str, Any]) -> str:
    """A name for a tip, which stays wherever its line goes."""
    first = tip["lines"][0]
    text = plain(song["sections"][first["s"]]["lines"][first["l"]]["text"])
    return _hash([tip["kind"], text, [[one["name"], one.get("old")] for one in first["edits"]]])


class Beside:
    """What was found for each song, and what somebody said no to, kept in one file of the songbook's `folder`."""

    def __init__(self, folder: Path | None) -> None:
        self.path = folder / "beside.json" if folder else None
        self.kept: dict[str, dict[str, Any]] = {}
        self._told: dict[str, tuple[Any, dict[str, Any] | None]] = {}
        if self.path and self.path.exists():
            try:
                self.kept = json.loads(self.path.read_text())
            except (OSError, ValueError):
                self.kept = {}  # it is all looked for again

    def save(self) -> None:
        if self.path:
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(self.kept, ensure_ascii=False))
            temporary.replace(self.path)

    def looked(self, song: dict[str, Any]) -> bool:
        """Whether its chords were looked for with the words it has now."""
        return self.kept.get(song["id"], {}).get("words") == words_of(song)

    def due(self, song: dict[str, Any]) -> bool:
        kept = self.kept.get(song["id"], {})
        return not self.looked(song) or kept.get("checked", 0) + 86400 < time.time()

    def links(self, song: dict[str, Any]) -> list[dict[str, str]]:
        kept = self.kept.get(song["id"], {})
        return kept.get("links", []) if kept.get("query") == [song["title"], song["author"]] else []

    def complete(self, song: dict[str, Any]) -> bool:
        return self.kept.get(song["id"], {}).get("complete", True)

    def needs_links(self, song: dict[str, Any]) -> bool:
        kept = self.kept.get(song["id"], {})
        asked = kept.get("query") == [song["title"], song["author"]]
        return not asked or "web" not in kept or kept.get("retry", 0) < time.time()

    def unsought(self, song: dict[str, Any]) -> bool:
        """Whether the agent (agent.py) has not looked for it by the name it has, or it was long ago."""
        name, when = self.kept.get(song["id"], {}).get("sought") or (None, 0)
        return name != [song["title"], song["author"]] or when + SOUGHT_AGAIN < time.time()

    def sought(self, song: dict[str, Any]) -> None:
        self.kept.setdefault(song["id"], {"no": []})["sought"] = [[song["title"], song["author"]], time.time()]
        self.save()

    def record(self, song: dict[str, Any], links: list[dict[str, str]], complete: bool) -> None:
        kept = self.kept.setdefault(song["id"], {"no": []})
        if not complete:
            links = list({one["url"]: one for one in [*links, *self.links(song)]}.values())[:8]
        kept.update(
            query=[song["title"], song["author"]],
            links=links,
            complete=complete,
            retry=time.time() + (7 * 86400 if links else 86400) if complete else time.time() + 3600,
        )
        self.save()

    def put(self, song: dict[str, Any], found: list[dict[str, Any]], where: str = "found") -> None:
        """What was found for a song over its words: `found` in the songbooks, or on the `web`."""
        sheets = [
            {
                **{name: one[name] for name in ("source", "url", "title", "artist", "fit")},
                "chords": [[line["chords"] for line in part["lines"]] for part in one["sections"]],
            }
            for one in found[:KEEP]
        ]
        old = self.kept.get(song["id"], {})
        same = old.get("words") == words_of(song)  # what was found over other words says nothing of these
        kept = {
            **old,
            **({} if same else {"found": [], "checked": 0}),
            "words": words_of(song),
            where: sheets,
            "no": old.get("no", []),
        }
        if where == "found":
            kept["checked"] = time.time()
            if not same:
                kept.pop("web", None)
        self.kept[song["id"]] = kept
        self._told.pop(song["id"], None)
        self.save()

    def refuse(self, song: dict[str, Any], marks: list[str]) -> None:
        if kept := self.kept.get(song["id"]):
            kept["no"] = list(dict.fromkeys([*kept["no"], *marks]))[-200:]
            self._told.pop(song["id"], None)
            self.save()

    def only(self, idents: set[str]) -> None:
        """Forget the songs that are not here any more."""
        if gone := self.kept.keys() - idents:
            for ident in gone:
                del self.kept[ident]
            self.save()

    def tips(self, song: dict[str, Any], enough: float) -> dict[str, Any] | None:
        """What to offer for a song: { source, url, title, artist, same, steps, tips }, from the sheet most like
        it; each tip with its `mark`. None if it was not looked for with these words, or has no chords."""
        kept = self.kept.get(song["id"])
        if not kept or not sounds(song) or kept.get("words") != words_of(song):
            return None
        best: dict[str, Any] | None = None
        most = -1.0
        for sheet in [*kept["found"], *kept.get("web", [])]:
            if sheet["fit"] < enough:
                continue
            sections = [
                {
                    **part,
                    "lines": [
                        {"text": line["text"], "chords": over}
                        for line, over in zip(part["lines"], chords, strict=False)
                    ],
                }
                for part, chords in zip(song["sections"], sheet["chords"], strict=False)
            ]
            told = compare(song, sections)
            points = told["same"] + 0.2 * min(told["seen"] / 12, 1) if told["seen"] >= LEAST else 0.0
            if points > most:
                most = points
                best = {**{name: sheet[name] for name in ("source", "url", "title", "artist")}, **told}
        if best is None:
            best = {"source": "", "url": "", "title": "", "artist": "", **compare(song)}
        tips = [{**tip, "mark": mark_of(song, tip)} for tip in best["tips"]]
        return {**best, "tips": [tip for tip in tips if tip["mark"] not in kept["no"]]}

    def count(self, song: dict[str, Any], enough: float) -> int:
        """How many tips a song has, without those that look done on purpose."""
        key = song["rev"]
        if (told := self._told.get(song["id"])) is None or told[0] != key:
            told = self._told[song["id"]] = (key, self.tips(song, enough))
        return sum(not tip["yours"] for tip in told[1]["tips"]) if told[1] else 0
