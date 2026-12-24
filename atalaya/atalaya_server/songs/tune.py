"""Chords written for a song by somebody else, put over the words the house has for it.

The sheet found outside is rarely the same text: another spelling, other line breaks, the chorus written once, the
chords only over the first verse. So a line of ours looks for its letters anywhere in the sheet, and takes the chords
that fall on them; a verse the sheet has without chords, or does not have, takes those of the one before it that is
sung to the same tune, syllable by syllable.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any

from .music import CANONICAL, clean_song, plain, shift_chord, sounds, sung_again

ALIKE = 0.55  # how much of a line's letters must be in the sheet, in threes, to be that line
_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_KEYS = ("C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
_MINOR_KEYS = ("Cm", "C#m", "Dm", "Ebm", "Em", "Fm", "F#m", "Gm", "G#m", "Am", "Bbm", "Bm")
_MAJOR = {(0, ""), (2, "m"), (4, "m"), (5, ""), (7, ""), (9, "m")}
_MINOR = {(0, "m"), (3, ""), (5, "m"), (7, "m"), (7, ""), (8, ""), (10, "")}


def key_of(names: list[str]) -> str:
    """The key some chords are in; "" if they do not say."""
    chords = []
    for name in names:
        if match := CANONICAL.fullmatch(name):
            step = (_STEPS[match[1]] + {"#": 1, "b": -1}.get(match[2], 0)) % 12
            chords.append((step, "m" if re.match(r"m(?!aj)", match[3]) else ""))
    best, most = "", 0.0
    for scale, keys, home in ((_MAJOR, _KEYS, ""), (_MINOR, _MINOR_KEYS, "m")):
        for tonic, key in enumerate(keys):
            degrees = [((step - tonic) % 12, kind) for step, kind in chords]
            points = sum((one in scale) + 0.3 * (one == (0, home)) for one in degrees) / (len(degrees) or 1)
            points += 0.35 * (degrees[-1:] == [(0, home)]) + 0.2 * (degrees[:1] == [(0, home)])
            if points > most + 1e-9:
                best, most = key, points
    return best


def _tonic(key: str) -> int:
    return (_STEPS[key[0]] + {"#": 1, "b": -1}.get(key[1:2], 0)) % 12


def letters_for(key: str, steps: int) -> int | None:
    """How many letters a song in this key moves with those semitones, for shift_chord; None if it is not known."""
    if not key:
        return None
    keys = _MINOR_KEYS if key.endswith("m") else _KEYS
    return "CDEFGAB".index(keys[(_tonic(key) + steps) % 12][0]) - "CDEFGAB".index(key[0])


def _between(mine: str, theirs: str) -> int:
    """The semitones from one key to another; a minor one is as far as the major with its same notes."""
    if not mine or not theirs:
        return 0
    return (_tonic(theirs) + 3 * theirs.endswith("m") - _tonic(mine) - 3 * mine.endswith("m")) % 12


def _moved(line: dict[str, Any], steps: int, letters: int | None) -> dict[str, Any]:
    return {
        **line,
        "chords": [
            {**one, **{name: shift_chord(one[name], steps, letters) for name in ("name", "alt", "or") if one.get(name)}}
            for one in line["chords"]
        ],
    }


def names_of(song: dict[str, Any]) -> list[str]:
    return [chord["name"] for part in song["sections"] for line in part["lines"] for chord in line["chords"]]


# ---- syllables -------------------------------------------------------------------------------------

_VOWELS = re.compile(r"[aeiou](?:(?<=[aeo])[iu](?![aeiou])|(?<=[iu])[aeo])?")  # «ai», «ua» are one, near enough


def _flat(text: str) -> str:
    """Without accents and as long as it was, so that places stay."""
    return "".join((plain(one) or one)[0] for one in text)


def _syllables(text: str) -> list[int]:
    """Where each syllable is sung from: its vowel, or the word's beginning for the first."""
    found = []
    for word in re.finditer(r"\w+", text):
        for number, vowel in enumerate(_VOWELS.finditer(_flat(word[0]))):
            found.append(word.start() if number == 0 else word.start() + vowel.start())
    return found


def _sung_like(source: dict[str, Any], target: dict[str, Any]) -> dict[str, Any]:
    """`target` with the chords of a line sung to the same tune."""
    source, text = sung_again(source)[0], sung_again(target)[0]["text"]
    ours, theirs = _syllables(text), _syllables(source["text"])
    if not ours or not theirs:
        return target
    chords = []
    for chord in source["chords"]:
        if chord["at"] >= len(source["text"]):
            at = len(text)
        else:
            number = max(sum(1 for place in theirs if place <= chord["at"]) - 1, 0)
            if abs(len(ours) - len(theirs)) > 1:
                number = round(number * len(ours) / len(theirs))
            at = 0 if chord["at"] == 0 else ours[min(number, len(ours) - 1)]
        if not chords or chords[-1]["at"] != at or chords[-1]["name"] != chord["name"]:
            chords.append({"at": at, "name": chord["name"]})
    return {**target, "chords": chords}


def _said(part: dict[str, Any]) -> list[int]:
    return [i for i, line in enumerate(part["lines"]) if line["text"]]


def spread(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The parts with no chords take those of another sung to the same tune; twice, for the ones that are like one of
    those."""
    return _spread(_spread(sections))


def _spread(sections: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """From the nearest one of their kind with as many lines, or half as many; or as long, with its lines cut in other
    places."""
    done = [{**part, "lines": [*part["lines"]]} for part in sections]
    for index, part in enumerate(done):
        mine = _said(part)
        if not mine or any(line["chords"] for line in part["lines"]):
            continue
        best, least = None, 3.0
        for other, model in enumerate(sections):
            theirs = _said(model)
            if other == index or not theirs or len(mine) % len(theirs) or not any(x["chords"] for x in model["lines"]):
                continue
            lengths = [len(_syllables(model["lines"][i]["text"])) for i in theirs]
            each = [
                abs(len(_syllables(part["lines"][i]["text"])) - lengths[n % len(theirs)]) for n, i in enumerate(mine)
            ]
            far = sum(each) / len(each) + 0.05 * abs(index - other) + 0.6 * (model["kind"] != part["kind"])
            far += 0.5 * (len(mine) // len(theirs) - 1) + (0.2 if other > index else 0)
            if far < least:
                best, least = model, far
        if best:
            theirs = _said(best)
            for n, i in enumerate(mine):
                part["lines"][i] = _sung_like(best["lines"][theirs[n % len(theirs)]], part["lines"][i])
            continue
        runs = [(_joined(model["lines"], part["lines"]), model) for model in sections if model["kind"] == part["kind"]]
        cost, lines = min((run for run, _ in runs if run), key=lambda run: run[0], default=(9.0, []))
        if cost <= 2.0:
            part["lines"] = lines
    return done


def _joined(model: list[dict[str, Any]], lines: list[dict[str, Any]]) -> tuple[float, list[dict[str, Any]]] | None:
    """The lines with the chords of a part whose lines are cut in other places: each takes one or more of them, those
    that are as long. How far they are, in syllables a line, and the lines."""
    if not any(line["chords"] for line in model):
        return None
    theirs = [line for line in model if line["text"]]
    long = [len(_syllables(line["text"])) for line in theirs]
    mine = [len(_syllables(line["text"])) for line in lines]
    best: dict[tuple[int, int], tuple[float, int]] = {(0, 0): (0.0, 0)}  # lines of each used -> the cost, how many now
    for i, length in enumerate(mine):
        for (done, used), (cost, _) in [item for item in best.items() if item[0][0] == i]:
            for count in range(3 if length else 1):
                if not length or (count := count + 1) <= len(theirs) - used:
                    far = cost + (abs(sum(long[used : used + count]) - length) if length else 0)
                    if far < best.get((done + 1, used + count), (1e9, 0))[0]:
                        best[done + 1, used + count] = (far, count)
    ends = [(cost + _left_out(long, used), used) for (done, used), (cost, _) in best.items() if done == len(lines)]
    if not ends:
        return None
    cost, used = min(ends)
    placed = []
    for i in range(len(lines), 0, -1):
        count = best[i, used][1]
        placed.append(_sung_like(_as_one(theirs[used - count : used]), lines[i - 1]) if count else lines[i - 1])
        used -= count
    return cost / max(len(lines), 1), placed[::-1]


def _left_out(long: list[int], used: int) -> float:
    """What it costs to leave the last lines of a part unsung: little, they are often the last one again."""
    return 0.15 * sum(long[used:])


def _as_one(lines: list[dict[str, Any]]) -> dict[str, Any]:
    text, chords = "", []
    for line in lines:
        start = len(text) + bool(text)
        chords += [{"at": start + one["at"], "name": one["name"]} for one in line["chords"]]
        text = f"{text} {line['text']}".strip()
    return {"text": text, "chords": chords}


# ---- over our words --------------------------------------------------------------------------------


def _letters(text: str) -> tuple[str, list[int]]:
    """Its letters alone, and where each one is in it."""
    flat = _flat(text)
    places = [i for i, one in enumerate(flat) if one.isalnum()]
    return "".join(flat[i] for i in places), places


def _threes(text: str) -> set[str]:
    return {text[i : i + 3] for i in range(max(len(text) - 2, 1))}


class _Sheet:
    """Every sung line of a sheet, one after another, by its letters."""

    def __init__(self, sections: list[dict[str, Any]]) -> None:
        self.text = ""
        self.starts: list[int] = []  # where a word begins
        self.chords: list[tuple[int, bool, str]] = []  # the letter it is over, whether it is past the line's end
        for part in sections:
            for line in part["lines"]:
                letters, places = _letters(line["text"])
                if not letters:
                    continue
                base = len(self.text)
                self.starts += [base + i for i, at in enumerate(places) if i == 0 or at != places[i - 1] + 1]
                for chord in line["chords"]:
                    under = sum(1 for at in places if at < chord["at"])
                    past = under >= len(places)
                    self.chords.append((base + (len(places) - 1 if past else under), past, chord["name"]))
                self.text += letters
        self.threes = [self.text[i : i + 3] for i in range(len(self.text))]

    def place(self, letters: str, after: int) -> tuple[int, float]:
        """Where a line of ours is, and how much it is that one; `after` is where the one before ended."""
        wanted, best, most = _threes(letters), (-1, 0.0), 0.0
        for start in self.starts:
            here = set(self.threes[start : start + max(len(letters) - 2, 1)])
            alike = len(wanted & here) / max(len(wanted | here), 1)
            alike = 2 * alike / (1 + alike)
            points = alike + 0.08 * (0 <= start - after <= 3) - 0.02 * (start < after)
            if points > most + 1e-9:
                best, most = (start, alike), points
        return best


def lay(song: dict[str, Any], sheet: dict[str, Any], *, key: str = "", extend: bool = True) -> dict[str, Any] | None:
    """The song with the chords of a sheet over its own words: { key, sections, fit }, `fit` being how much of its
    words are in the sheet. None if nothing sounds."""
    theirs = _Sheet(spread(sheet["sections"]) if extend else sheet["sections"])
    if not theirs.text or not theirs.chords:
        return None
    sections, after, sung, found = [], 0, 0, 0
    # What is played and not sung is ours, whatever they have: it goes on in the tone of their chords.
    ours = key_of(names_of(song))
    steps = _between(ours, key or key_of(names_of(sheet)))
    letters_moved = letters_for(ours, steps)
    for part in song["sections"]:
        lines = []
        for line in part["lines"]:
            if not line["text"]:
                lines.append(_moved(line, steps, letters_moved))
                continue
            text = sung_again(line)[0]["text"]
            letters, places = _letters(text)
            line = {**{name: value for name, value in line.items() if name != "rep"}, "chords": []}
            if len(letters) >= 3:
                sung += len(letters)
                start, alike = theirs.place(letters, after)
                if alike >= ALIKE:
                    found += len(letters)
                    after = start + len(letters)
                    line["chords"] = _over(theirs, start, letters, places, text)
            lines.append(line)
        sections.append({**part, "lines": lines})
    if not found or not any(line["chords"] for part in sections for line in part["lines"] if line["text"]):
        return None
    laid = clean_song({**song, "capo": 0, "sections": spread(sections) if extend else sections})
    if not sounds(laid):
        return None
    return {"key": key or key_of(names_of(laid)), "sections": laid["sections"], "fit": round(found / sung, 2)}


def _over(sheet: _Sheet, start: int, letters: str, places: list[int], text: str) -> list[dict[str, Any]]:
    """The chords the sheet has over these letters, each on its letter in our line."""
    end = min(start + len(letters), len(sheet.text))
    blocks = SequenceMatcher(None, sheet.text[start:end], letters, autojunk=False).get_matching_blocks()
    words = [match.start() for match in re.finditer(r"\S+", text)]
    chords: list[dict[str, Any]] = []
    for at, past, name in sheet.chords:
        if not start <= at < end:
            continue
        near = at - start
        mine = min(
            (block.b + min(max(near - block.a, 0), max(block.size - 1, 0)) for block in blocks if block.size),
            key=lambda place: abs(place - near),
            default=near,
        )
        place = places[min(mine, len(places) - 1)]
        if past and mine >= len(places) - 2:
            place = len(text)
        elif begin := [word for word in words if word <= place <= word + 1]:
            place = begin[0]  # sheets are not that exact: a letter in, it is the word's
        if not chords or (chords[-1]["at"], chords[-1]["name"]) != (place, name):
            chords.append({"at": place, "name": name})
    return chords
