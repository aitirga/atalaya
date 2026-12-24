"""The songs by the songbook they came from: the photos taken one after another of the same sheets.

Nobody says when one songbook ends and another begins, but it shows: some time goes by, the paper and the table are
others, one prints the authors and the other does not, one has chords by hand, and the titles go back to the A. None
is enough alone; two or three at the same place are. It costs nothing: no AI looks at anything. What somebody puts
right (a name, two joined, one split, a song moved) is kept apart and always wins.
"""

from __future__ import annotations

import datetime
import io
import math
from collections.abc import Callable
from typing import Any

from PIL import Image

Song = dict[str, Any]
ENOUGH = 2.0
SIDE = 5  # songs looked at on each side
NEAR = 4  # two songbooks do not begin so close to each other
PAUSE, LONG = 150, 45 * 60  # seconds between photos
DAY = "otro día"
ANOTHER_DAY = 3 * 3600  # past midnight, but not the same evening


def look(picture: bytes) -> list[float]:
    """What a photo of a sheet is like, in a few numbers: its light, its edges, its middle, red ink, colour."""
    with Image.open(io.BytesIO(picture)) as image:
        image.draft("RGB", (200, 260))
        flat = image.convert("RGB").resize((48, 64))
    data = flat.tobytes()
    dots = [data[i : i + 3] for i in range(0, len(data), 3)]
    light = [sum(dot) / 765 for dot in dots]
    middle = [value for i, value in enumerate(light) if 12 <= i % 48 < 36]
    edges = [value for i, value in enumerate(light) if i % 48 < 6 or i % 48 > 41]
    mean = sum(light) / len(light)
    found = [
        mean,
        sum(edges) / len(edges),
        sum(middle) / len(middle),
        5 * sum(dot[0] - max(dot[1], dot[2]) > 22 for dot in dots) / len(dots),
        sum(value < 0.35 for value in light) / len(light),
        4 * sum(dot[0] - dot[2] for dot in dots) / len(dots) / 255,
        2 * sum((max(dot) - min(dot)) / (max(dot) or 1) for dot in dots) / len(dots),
        2 * math.sqrt(sum((value - mean) ** 2 for value in light) / len(light)),
    ]
    return [round(value, 3) for value in found]


def signs(song: Song, picture: bytes) -> dict[str, Any]:
    """What is remembered of a sheet as it was read: later somebody may write an author or put chords."""
    chords = any(line["chords"] for section in song["sections"] for line in section["lines"])
    return {"look": look(picture), "author": bool(song["author"]), "chords": chords}


# ---- where one begins ---------------------------------------------------------------------------------


def _apart(before: list[list[float]], after: list[list[float]]) -> float:
    """How far two groups of photos are, against how much those of each differ among themselves."""

    def middle(group: list[list[float]]) -> list[float]:
        return [sum(values) / len(group) for values in zip(*group, strict=True)]

    one, other = middle(before), middle(after)
    spread = sum(math.dist(item, one) ** 2 for item in before) + sum(math.dist(item, other) ** 2 for item in after)
    return math.dist(one, other) / (math.sqrt(spread / (len(before) + len(after))) + 0.08)


def _share(group: list[Song], what: str) -> float:
    return sum(song["signs"][what] for song in group) / len(group)


def _initial(song: Song, plain: Callable[[str], str]) -> int | None:
    first = next((letter for letter in plain(song["title"]) if letter.isalpha()), "")
    return ord(first) - 97 if "a" <= first <= "z" else None


def _back_to_a(before: list[Song], after: list[Song], plain: Callable[[str], str]) -> bool:
    """Titles in order on both sides that begin again."""

    def rising(letters: list[int]) -> bool:
        return sum(a <= b for a, b in zip(letters, letters[1:], strict=False)) >= 0.7 * (len(letters) - 1)

    one, other = ([x for song in group if (x := _initial(song, plain)) is not None] for group in (before, after))
    if min(len(one), len(other)) < 4 or not rising(one) or not rising(other):
        return False
    return sum(one) / len(one) - sum(other) / len(other) >= 7


def clues(
    songs: list[Song], i: int, zone: datetime.tzinfo | None, plain: Callable[[str], str]
) -> tuple[float, list[str]]:
    """How likely it is that another songbook begins at this song, and why."""
    waited = songs[i]["came"] - songs[i - 1]["came"]
    day, before_day = (datetime.datetime.fromtimestamp(songs[at]["came"], zone).date() for at in (i, i - 1))
    points, why = 0.0, []
    if day != before_day and waited > ANOTHER_DAY:
        points, why = ENOUGH, [DAY]
    elif waited >= LONG:
        points, why = 1.5, [f"{round(waited / 3600) or 1} h después" if waited >= 5400 else "una hora después"]
    elif waited >= PAUSE:
        points, why = 0.6, [f"{round(waited / 60)} min después"]
    before, after = songs[max(0, i - SIDE) : i], songs[i : i + SIDE]
    if _back_to_a(before, after, plain):
        points += 0.9
        why.append("los títulos vuelven a la A")
    before, after = ([song for song in group if song.get("signs")] for group in (before, after))
    if min(len(before), len(after)) >= 3:
        if _apart(*([song["signs"]["look"] for song in group] for group in (before, after))) > 1:
            points += 0.8
            why.append("las hojas se ven distintas")
        for what, yes, no in (
            ("author", "ahora con autores", "ahora sin autores"),
            ("chords", "ahora con acordes", "ahora sin acordes"),
        ):
            change = _share(after, what) - _share(before, what)
            if abs(change) >= 0.75:
                points += 0.9
                why.append(yes if change > 0 else no)
    return points, why


def group(
    songs: list[Song], marks: dict[str, Any], zone: datetime.tzinfo | None, plain: Callable[[str], str]
) -> list[dict[str, Any]]:
    """The batches, the oldest first: { id, name, songs, from, to, why }. `songs`, in the order they came."""
    found = [clues(songs, i, zone, plain) if i else (0.0, []) for i in range(len(songs))]
    cuts = marks.get("cuts", {})

    def begins(i: int) -> bool:
        if (told := cuts.get(songs[i]["id"])) is not None:
            return told
        points, why = found[i]
        if DAY in why:
            return True
        before = [found[j][0] for j in range(max(1, i - NEAR), i)]
        after = [found[j][0] for j in range(i + 1, min(len(songs), i + NEAR + 1))]
        return points >= ENOUGH and points > max(before, default=0) and points >= max(after, default=0)

    batches: list[dict[str, Any]] = []
    for i, song in enumerate(songs):
        if not i or begins(i):
            batches.append({"id": song["id"], "why": found[i][1], "songs": []})
        batches[-1]["songs"].append(song["id"])
    home = {ident: batch for batch in batches for ident in batch["songs"]}
    for ident, other in marks.get("moves", {}).items():
        if ident in home and other in home and home[ident] is not home[other]:
            home[ident]["songs"].remove(ident)
            home[other]["songs"].append(ident)
    came = {song["id"]: song["came"] for song in songs}
    names = marks.get("names", {})
    batches = [batch for batch in batches if batch["songs"]]
    for number, batch in enumerate(batches, 1):
        times = [came[ident] for ident in batch["songs"]]
        name = next((names[ident] for ident in batch["songs"] if ident in names), "")
        batch.update(name=name or f"Tanda {number}", named=bool(name), **{"from": min(times), "to": max(times)})
    return batches


# ---- what somebody puts right ----------------------------------------------------------------------------


def mark(marks: dict[str, Any], batches: list[dict[str, Any]], ident: str, change: dict[str, Any]) -> None:
    """{name}: of the batch the song is in. {join: true}: that batch goes with the one before. {split: true}: another
    begins at this song. {to: song}: the song goes to the batch of that other."""
    names, cuts, moves = (marks.setdefault(what, {}) for what in ("names", "cuts", "moves"))
    at = next(i for i, batch in enumerate(batches) if ident in batch["songs"])
    batch = batches[at]
    if batch.get("fixed"):  # those asked for in the live mode, which came from no songbook
        return
    if isinstance(change.get("name"), str):
        for one in batch["songs"]:
            names.pop(one, None)
        if name := " ".join(change["name"].split())[:60]:
            names[batch["songs"][0]] = name
    if change.get("join") is True and at:
        cuts[batch["id"]] = False
        if batch["id"] not in batch["songs"]:  # its first song was moved away: the rest follow it by hand
            moves.update({one: batches[at - 1]["songs"][0] for one in batch["songs"]})
        for one in batch["songs"]:  # one name for both: the one before's
            names.pop(one, None)
    if change.get("split") is True and ident != batch["songs"][0]:
        cuts[ident] = True
        moves.pop(ident, None)
    other = change.get("to")
    if isinstance(other, str) and other not in batch["songs"] and any(other in one["songs"] for one in batches):
        name = names.pop(ident, None)  # it stays with those left
        if name and (left := [one for one in batch["songs"] if one != ident]):
            names[left[0]] = name
        moves.pop(ident, None)  # so that it goes last
        moves[ident] = other


def forget(marks: dict[str, Any], batches: list[dict[str, Any]], ident: str) -> None:
    """A song is deleted: what was said of its batch by its name passes to another of it."""
    batch = next((one for one in batches if ident in one["songs"]), None)
    heir = next((one for one in batch["songs"] if one != ident), None) if batch else None
    for what in ("names", "cuts"):
        value = marks.get(what, {}).pop(ident, None)
        if value is not None and heir and (what == "names" or batch["id"] == ident or value is False):
            marks[what].setdefault(heir, value)
    moves = marks.get("moves", {})
    moves.pop(ident, None)
    for one, other in list(moves.items()):
        if other == ident:
            if heir:
                moves[one] = heir
            else:
                del moves[one]
