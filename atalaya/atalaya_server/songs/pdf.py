"""The songbook as a PDF to print: the words alone, or with the chords standing over their syllables.

Every song is set in a panel, the piece of paper it gets: a whole A4 sheet, half of one, a quarter, or a page
of the folded booklet. The letters are as big as the panel allows (`fit`), in one column or two, and a song too
long even at the smallest readable size goes on in the next panel. «flow» sets the songs one after another in
two columns instead, to spend little paper.

A chord is printed exactly over the letter it belongs to. Where two chords would touch, the words open a little
between them (with a hyphen inside a word), so they can always be told apart.
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path
from typing import Any

import segno
from fpdf import FPDF

from . import covers
from .music import EXTRA, LABELS, by_title, chord_label, folded, sung_again, unfolded

A4 = (595.28, 841.89)
FONTS = Path(__file__).parent / "fonts"
FACES = {
    "text": "Lora-Regular",
    "bold": "Lora-Bold",
    "italic": "Lora-Italic",
    "label": "Nunito-Bold",
    "chord": "Nunito-ExtraBold",
}
LAYOUTS = ("one", "two", "four", "booklet", "flow")
STYLES = ("navidad", "sencillo")

# The panel of each layout: its size, its margin, and the biggest and smallest letters a song may have in it.
_PANELS: dict[str, tuple[float, float, float, float, float]] = {
    "one": (A4[0], A4[1], 50, 18, 8.5),
    "two": (A4[1] / 2, A4[0], 34, 13, 7.5),
    "booklet": (A4[1] / 2, A4[0], 36, 13, 7.5),
    "four": (A4[0] / 2, A4[1] / 2, 24, 10.5, 6),
    "flow": (A4[0], A4[1], 42, 10.5, 10.5),
    "wide": (A4[1], A4[0], 44, 18, 8.5),  # the cover and the index of «two», lying as its songs
}

# The cover and the index take a whole sheet, even where several songs share one.
_FRONT = {"two": "wide", "four": "one"}

Color = tuple[int, int, int]
Op = tuple[Any, ...]


@dataclass(frozen=True)
class Look:
    ink: Color = (31, 34, 42)
    soft: Color = (112, 116, 128)
    chord: Color = (176, 36, 44)
    label: Color = (31, 107, 74)
    extra: Color = (106, 69, 189)  # what may be left out
    gold: Color = (201, 151, 43)
    tint: Color = (237, 245, 240)  # the paper of a chorus
    festive: bool = True


LOOKS = {
    "navidad": Look(),
    "sencillo": Look(
        ink=(0, 0, 0),
        soft=(95, 95, 95),
        chord=(0, 0, 0),
        label=(60, 60, 60),
        extra=(95, 95, 95),
        gold=(60, 60, 60),
        tint=(242, 242, 242),
        festive=False,
    ),
}


class _Paper(FPDF):
    """An empty document with the songbook's typefaces."""

    def __init__(self, size: tuple[float, float]) -> None:
        super().__init__(unit="pt", format=size)
        self.set_auto_page_break(False)
        self.set_margin(0)
        self.c_margin = 0
        for face, file in FACES.items():
            self.add_font(face, "", FONTS / f"{file}.ttf")


_RULER: _Paper | None = None


def _ruler() -> _Paper:
    global _RULER
    if _RULER is None:
        _RULER = _Paper(A4)
    return _RULER


_SAME = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2212": "-", "\u202f": " ", "\u2009": " ", "♭": "b", "♯": "#"})


@lru_cache(maxsize=20_000)
def _drawn(face: str, text: str) -> str:
    """A text without the signs the typeface does not have, that would come out as empty boxes: 🎄, ♪…"""
    known = _ruler().fonts[face].cmap
    text = unicodedata.normalize("NFC", text).translate(_SAME)
    return "".join(letter for letter in text if ord(letter) in known)


@lru_cache(maxsize=20_000)
def _unit_width(face: str, text: str) -> float:
    ruler = _ruler()
    ruler.set_font(face, size=100)
    return ruler.get_string_width(_drawn(face, text)) / 100


def wide(face: str, size: float, text: str) -> float:
    return _unit_width(face, text) * size if text else 0.0


# ---- one line, one section ------------------------------------------------------------------------


@dataclass
class Row:
    """A printed row: its height, and what it holds, placed from its top left corner."""

    height: float
    ops: list[Op] = field(default_factory=list)
    wrapped: bool = False  # the continuation of a line too long for its column
    width: float = 0.0


@dataclass
class Block:
    """Rows that stay together, and the space after them."""

    rows: list[Row]
    gap: float = 0.0

    @property
    def height(self) -> float:
        return sum(row.height for row in self.rows)


@dataclass(frozen=True)
class Setting:
    """How a book is printed."""

    chords: bool = True
    notation: str = "english"
    mine: bool = False  # the player's own version
    look: Look = LOOKS["navidad"]


def _shown(line: dict[str, Any], how: Setting) -> list[dict[str, Any]]:
    """The chords of a line that this version prints."""
    return [chord for chord in line["chords"] if how.mine or not chord.get("mine")] if how.chords else []


def _atoms(line: dict[str, Any], how: Setting) -> list[list[tuple[str, str | None]]]:
    """The line as words and gaps in turn, cut where a chord stands: [[("No", "C"), ("che", None)], [(" ", None)]]."""
    text = line["text"]
    at: dict[int, list[str]] = {}
    for chord in _shown(line, how):
        at.setdefault(min(chord["at"], len(text)), []).append(chord_label(chord, how.notation, how.mine))
    units = []
    for match in re.finditer(r"\S+|\s+", text):
        cuts = [match.start(), *(i for i in range(match.start() + 1, match.end()) if i in at), match.end()]
        unit: list[tuple[str, str | None]] = []
        for start, end in zip(cuts, cuts[1:], strict=False):
            names = at.pop(start, [])
            unit += [("", name) for name in names[:-1]] + [(text[start:end], names[-1] if names else None)]
        units.append(unit)
    for names in at.values():  # past the last word
        units += [[("", name)] for name in names]
    return units


def _ready(line: dict[str, Any], how: Setting) -> tuple[dict[str, Any], str, list[list[tuple[str, str | None]]]]:
    """What there is to place of a line, whatever its size: without its «(bis)», the «(bis)», and its pieces."""
    line, again = sung_again(line)
    return line, again, _atoms(line, how)


def _pill(x: float, base: float, size: float, words: str, color: Color) -> tuple[list[Op], float]:
    """A short word in a rounded box, `base` being the foot of its letters; and how wide it is."""
    side, tall = size * 0.62, size * 1.62
    width = wide("label", size, words) + 2 * side
    return [
        ("pill", x, base - size * 1.17, width, tall, max(0.5, size * 0.1), color, False),
        ("text", "label", size, color, x + side, base, words),
    ], width


def _here(label: str, left: float, width: float, size: float, look: Look) -> Row:
    """«← LELOA»: the chorus goes in here. A band as wide as the chorus is where it is written out."""
    tall, small = size * 1.75, size * 0.9
    middle, start = tall / 2, left + size * 1.03  # its words begin where the lines do
    tip, end, head = start, start + size * 1.15, size * 0.3
    return Row(
        tall,
        [
            ("rect", left, 0, width - left, tall, look.tint),
            ("rect", left, 0, max(1.4, size * 0.16), tall, look.label),
            ("line", tip + head, middle, end, middle, max(0.9, size * 0.13), look.label),
            (
                "shape",
                [(tip, middle), (tip + head * 1.4, middle - head), (tip + head * 1.4, middle + head)],
                look.label,
            ),
            ("text", "label", small, look.label, end + size * 0.45, middle + small * 0.36, label),
        ],
    )


def set_line(line: dict[str, Any], width: float, size: float, how: Setting) -> list[Row]:
    """A line of a song in as many rows as it needs, the chords over their letters; a «(bis)» goes in its own pill."""
    line, again, units = line.get("ready") or _ready(line, how)
    chord_size = size * 0.86
    space = wide("chord", chord_size, " ") * (1.4 if line["text"] else 4)  # with no words under them, apart
    rows: list[Row] = []
    placed: list[tuple[str, float, str]] = []  # "text" | "chord" | "dash", x, words
    x = chord_end = 0.0

    def close(last: bool = False) -> None:
        nonlocal placed
        over = chord_size * 1.24 if any(kind == "chord" for kind, _, _ in placed) else 0.0
        ops: list[Op] = []
        for kind, left, words in placed:
            if kind == "chord":
                ops.append(("text", "chord", chord_size, how.look.chord, left, chord_size * 1.26, words))
            else:
                ops.append(("text", "text", size, how.look.ink, left, over + size, words))
        end = max(
            [
                left + wide("chord" if kind == "chord" else "text", chord_size if kind == "chord" else size, words)
                for kind, left, words in placed
            ]
            or [0.0]
        )
        if last and again:
            made, across = _pill(
                end + size * 0.5 if placed else 0.0, over + size * 0.94, size * 0.6, again.upper(), how.look.label
            )
            ops += made
            end = made[0][1] + across
        played = over and not again and not any(kind == "text" and words.strip() for kind, _, words in placed)
        rows.append(Row(over + size * (0.42 if played else 1.34), ops, wrapped=bool(rows), width=end))
        placed = []

    for unit in units:
        blank = not "".join(text for text, _ in unit).strip() and any(text for text, _ in unit)
        for attempt in (0, 1):
            here, end, new = x, chord_end, []
            for index, (text, chord) in enumerate(unit):
                if chord:
                    if new or placed:
                        free = max(here, end + space) if end else here
                        if free - here > size * 0.42 and index and text and unit[index - 1][0].strip():
                            new.append(("dash", (here + free - wide("text", size, "-")) / 2, "-"))
                        here = free
                    new.append(("chord", here, chord))
                    end = here + wide("chord", chord_size, chord)
                if text:
                    new.append(("text", here, text))
                    here += wide("text", size, text)
            if attempt == 0 and placed and not blank and max(here, end) > width + 0.1:
                close()
                x, chord_end = size * 1.1, 0.0  # what is left of the line, a little in
                continue
            break
        if blank and not placed and not any(chord for _, chord in unit):
            continue  # no space at the start of a row
        placed += new
        x, chord_end = here, end
    if again and placed and x + size * 0.5 + _pill(0, 0, size * 0.6, again.upper(), how.look.label)[1] > width:
        close()  # no room beside the words: under them
    if placed or again or not rows:
        close(last=True)
    return rows


def set_sections(song: dict[str, Any], width: float, size: float, how: Setting) -> list[Block]:
    """The song's sections: the verses numbered, the chorus with its name and a bar beside it."""
    look = how.look
    indent = size * 1.45
    blocks: list[Block] = []
    sung = [
        section
        for section in song["sections"]
        if section["kind"] == "verse" and any(line["text"] for line in section["lines"])
    ]
    number = 0
    for section in song["sections"]:
        lines = [line for line in section["lines"] if line["text"] or _shown(line, how)]
        if section["lines"] and not lines:
            continue  # an intro has nothing to sing
        if not section["lines"] and section["kind"] != "chorus":
            continue  # a song with only its title yet
        label = section.get("name") or LABELS[section["kind"]]
        rows: list[Row] = []
        for line in lines:
            rows += set_line(line, width - indent - (size * 0.5 if section["kind"] == "chorus" else 0), size, how)
        for row in rows:
            row.ops = [_shift(op, indent, 0) for op in row.ops]
        extra = section["kind"] == EXTRA
        if extra:
            for row in rows:
                row.ops = [
                    (*op[:3], look.extra, *op[4:]) if op[0] == "text" and op[1] != "chord" else op for op in row.ops
                ]
        if not rows:  # «Leloa»: sung again, not written again
            rows = [_here(label.upper(), indent * 0.42, width, size, look)]
        elif label:
            small = size * 0.72
            rows.insert(
                0,
                Row(
                    small * 1.5,
                    [("text", "label", small, look.extra if extra else look.label, indent, small, label.upper())],
                ),
            )
        if section["kind"] == "chorus" and lines:  # on tinted paper, with a bar at its side
            air = size * 0.3
            rows[0] = Row(
                rows[0].height + air, [_shift(op, 0, air) for op in rows[0].ops], rows[0].wrapped, rows[0].width
            )
            rows[-1].height += air
            bar = max(1.4, size * 0.16)
            for index, row in enumerate(rows):
                more = 0.3 if index < len(rows) - 1 else 0
                row.ops[:0] = [
                    ("rect", indent * 0.42, 0, width - indent * 0.42, row.height + more, look.tint),
                    ("rect", indent * 0.42, 0, bar, row.height + more, look.label),
                ]
        if section["kind"] == "verse" and lines and any(line["text"] for line in lines):
            number += 1
            if len(sung) > 1 and not section.get("name"):
                base = (
                    next(op[5] for op in rows[0].ops if op[1] == "text")
                    if any(op[1] == "text" for op in rows[0].ops)
                    else size
                )
                rows[0].ops.append(("text", "label", size * 0.8, look.label, 0, base, f"{number}."))
        blocks.append(Block(rows, gap=size * 0.78))
    return blocks


def _shift(op: Op, dx: float, dy: float) -> Op:
    if op[0] == "text":
        return (*op[:4], op[4] + dx, op[5] + dy, *op[6:])
    if op[0] in ("rect", "pill"):
        return (op[0], op[1] + dx, op[2] + dy, *op[3:])
    if op[0] == "line":
        return ("line", op[1] + dx, op[2] + dy, op[3] + dx, op[4] + dy, *op[5:])
    if op[0] == "dot":
        return ("dot", op[1] + dx, op[2] + dy, *op[3:])
    return ("shape", [(x + dx, y + dy) for x, y in op[1]], *op[2:])


# ---- a song in its panel ---------------------------------------------------------------------------


def _pieces(face: str, size: float, word: str, width: float) -> list[str]:
    """A word, in more than one piece only if it is wider than the paper."""
    pieces = [""]
    for letter in word:
        if pieces[-1] and wide(face, size, pieces[-1] + letter) > width:
            pieces.append("")
        pieces[-1] += letter
    return pieces


def wrap(face: str, size: float, text: str, width: float) -> list[str]:
    lines: list[str] = []
    for word in (piece for whole in text.split() for piece in _pieces(face, size, whole, width)):
        if lines and wide(face, size, f"{lines[-1]} {word}") <= width:
            lines[-1] += f" {word}"
        else:
            lines.append(word)
    return lines or [""]


def heading(song: dict[str, Any], number: int | None, width: float, size: float, how: Setting) -> Block:
    """The title with its number, and who wrote it."""
    look = how.look
    lead = f"{number}" if number else ""
    title_size = size * 1.55
    while title_size > size * 1.05 and len(wrap("bold", title_size, song["title"], width - title_size * 1.6)) > 2:
        title_size *= 0.93
    badge = max(title_size * 1.12, wide("label", title_size * 0.66, lead) + title_size * 0.5) if lead else 0.0
    left = badge + title_size * 0.42 if lead else 0.0
    rows = []
    for index, words in enumerate(wrap("bold", title_size, song["title"], width - left)):
        ops: list[Op] = [("text", "bold", title_size, look.ink, left, title_size, words)]
        if lead and index == 0:
            small, tall = title_size * 0.66, title_size * 1.12
            ops += [
                ("pill", 0, title_size * 0.08, badge, tall, 0.5, look.chord, True),
                _centred("label", small, (255, 255, 255), badge / 2, title_size * 0.64 + small * 0.36, lead),
            ]
        rows.append(Row(title_size * 1.22, ops))
    if how.chords and how.mine and song.get("trans"):
        rows.append(Row(size * 1.3, [("text", "chord", size * 0.95, look.chord, left, size, song["trans"])]))
    if song["author"]:
        for words in wrap("italic", size * 0.86, song["author"], width - left):
            rows.append(Row(size * 1.2, [("text", "italic", size * 0.86, look.soft, left, size * 0.9, words)]))
    rows.append(
        Row(size * 0.5, [("line", 0, size * 0.42, width, size * 0.42, 0.6, look.gold if look.festive else look.soft)])
    )
    return Block(rows, gap=size * 0.75)


def pour(blocks: list[Block], columns: int, height: float) -> list[list[Block]] | None:
    """The blocks in that many columns of that height, whole; None when they do not fit."""
    filled: list[list[Block]] = [[]]
    used = 0.0
    for block in blocks:
        if filled[-1] and used + block.height > height + 0.1:
            filled.append([])
            used = 0.0
        if block.height > height + 0.1 or len(filled) > columns:
            return None
        filled[-1].append(block)
        used += block.height + block.gap
    return filled


def _balanced(blocks: list[Block], columns: int, height: float) -> list[list[Block]] | None:
    """As `pour`, with the columns as even as they can be."""
    best = pour(blocks, columns, height)
    if best is None or columns == 1:
        return best
    low, high = 0.0, height
    for _ in range(12):
        middle = (low + high) / 2
        if (tried := pour(blocks, columns, middle)) is None:
            low = middle
        else:
            best, high = tried, middle
    return best


@dataclass
class Fit:
    size: float
    columns: list[list[Block]]
    column_width: float


def fit(song: dict[str, Any], width: float, height: float, biggest: float, smallest: float, how: Setting) -> Fit | None:
    """The biggest letters with which the song fits in one panel, breaking lines only when it makes them much bigger."""
    whole: Fit | None = None
    broken: Fit | None = None
    size = biggest
    while size >= smallest - 0.01 and whole is None:
        for count in (1, 2):
            gutter = size * 1.6
            column = (width - gutter * (count - 1)) / count
            blocks = set_sections(song, column, size, how)
            rows = [row for block in blocks for row in block.rows]
            if any(row.width > column + 0.5 for row in rows):
                continue  # a word wider than the column
            wraps = any(row.wrapped for row in rows)
            if wraps and broken is not None:
                continue
            columns = _balanced(blocks, count, height)
            if columns is None:
                continue
            found = Fit(size, columns, column)
            if not wraps:
                whole = found
                break
            broken = found
        size -= 0.25
    if whole and broken and broken.size > whole.size * 1.3:
        return broken
    return whole or broken


def _stack(blocks: list[Block], x: float, y: float) -> list[Op]:
    ops: list[Op] = []
    for block in blocks:
        for row in block.rows:
            ops += [_shift(op, x, y) for op in row.ops]
            y += row.height
        y += block.gap
    return ops


def _split(blocks: list[Block], height: float) -> list[Block]:
    """Sections taller than a column, cut in pieces that fit."""
    cut: list[Block] = []
    for block in blocks:
        piece: list[Row] = []
        for row in block.rows:
            if piece and sum(r.height for r in piece) + row.height > height:
                cut.append(Block(piece))
                piece = []
            piece.append(row)
        cut.append(Block(piece, block.gap))
    return cut


def song_panels(song: dict[str, Any], number: int, layout: str, how: Setting) -> list[list[Op]]:
    """The panels a song takes: one, unless it is very long."""
    wide_, _, margin, biggest, smallest = _PANELS[layout]
    width = wide_ - 2 * margin
    head = heading(song, number, width, max(smallest * 1.25, biggest * 0.95), how)
    body = _body(json.dumps(song["sections"]), layout, head.height + head.gap, how)
    again = _going_on(song, number, width, how)
    return [[*_stack([again if index else head], margin, margin), *ops] for index, ops in enumerate(body)]


@lru_cache(maxsize=160)
def _body(sections: str, layout: str, top: float, how: Setting) -> list[list[Op]]:
    """What goes under the title of a song in each of its panels, the title taking `top`. Finding how large it can be
    is the slow part of a book: it is kept, so putting the songs in another order or changing the cover is quick."""
    song = {"sections": json.loads(sections)}
    for line in (line for section in song["sections"] for line in section["lines"]):
        line["ready"] = _ready(line, how)  # it will be tried in many sizes
    wide_, tall, margin, biggest, smallest = _PANELS[layout]
    width, height = wide_ - 2 * margin, tall - 2 * margin - 12  # the page number sits under it
    found = fit(song, width, height - top, biggest, smallest, how)
    if found is not None:
        step = found.column_width + found.size * 1.6
        ops: list[Op] = []
        for index, column in enumerate(found.columns):
            ops += _stack(column, margin + index * step, margin + top)
        return [ops]
    # Too long for one: it goes on in the next ones, as few as they can be, and in them as large as it goes.
    tried = _laid_on(song, smallest * 1.15, width, height, top, how)
    size = biggest
    while size > smallest * 1.15:
        larger = _laid_on(song, size, width, height, top, how)
        if len(larger) <= len(tried):
            tried = larger
            break
        size -= 0.25
    return [[_shift(op, margin, margin) for op in ops] for ops in tried]


_ON = 9.0  # the size of the title over the pages after the first


def _going_on(song: dict[str, Any], number: int, width: float, how: Setting) -> Block:
    """Over the pages after the first of a song: which one it is."""
    size = _ON
    name = wrap("italic", size, song["title"], width - size * 3)[0]
    ops: list[Op] = [
        ("text", "label", size, how.look.chord, 0, size, str(number)),
        ("text", "italic", size, how.look.soft, wide("label", size, f"{number}") + size * 0.6, size, name),
    ]
    return Block([Row(size * 1.3, ops)], gap=size * 0.6)


def _laid_on(
    song: dict[str, Any], size: float, width: float, height: float, top: float, how: Setting
) -> list[list[Op]]:
    """A song over as many panels as it takes at a size, in two columns where its lines fit in them. On the first
    one there is `top` over it, and on the others `_going_on`."""
    gutter, after = size * 1.6, _ON * 1.9
    column, count = (width - gutter) / 2, 2
    rows = [row for block in set_sections(song, column, size, how) for row in block.rows]
    if any(row.wrapped or row.width > column + 0.5 for row in rows):
        column, count = width, 1
    blocks = _split(set_sections(song, column, size, how), height - top)
    panels: list[list[Op]] = [[]]
    start, used, slot = top, top, 0
    for block in blocks:
        if used > start and used + block.height > height:
            slot += 1
            if slot == count:
                panels.append([])
                slot, start = 0, after
            used = start
        panels[-1] += _stack([block], slot * (column + gutter), used)
        used += block.height + block.gap
    return panels


def flow_panels(songs: list[dict[str, Any]], how: Setting) -> tuple[list[list[Op]], list[int]]:
    """The songs one after another in two columns: the pages, and on which of them each song starts."""
    wide_, tall, margin, size, _ = _PANELS["flow"]
    gutter = 26.0
    column = (wide_ - 2 * margin - gutter) / 2
    height = tall - 2 * margin - 12
    pages: list[list[Op]] = [[]]
    starts: list[int] = []
    slot, used = 0, 0.0

    def move_on() -> None:
        nonlocal slot, used
        slot, used = slot + 1, 0.0
        if slot == 2:
            slot = 0
            pages.append([])

    for number, song in enumerate(songs, start=1):
        head = heading(song, number, column, size * 0.92, how)
        blocks = _split(set_sections(song, column, size, how), height * 0.8)
        # The title never stays alone at the foot of a column.
        first = head.height + head.gap + (blocks[0].height if blocks else 0)
        if used and used + first > height:
            move_on()
        starts.append(len(pages) - 1)
        for block in [head, *blocks]:
            if used and used + block.height > height:
                move_on()
            pages[-1] += _stack([block], margin + slot * (column + gutter), margin + used)
            used += block.height + block.gap
        used += size * 1.5
    return pages, starts


# ---- cover, index and the rest ----------------------------------------------------------------------


def _star(x: float, y: float, radius: float, color: Color) -> Op:
    from math import cos, pi, sin

    points = [
        (x + r * sin(pi * i / 5), y - r * cos(pi * i / 5))
        for i in range(10)
        for r in (radius if i % 2 == 0 else radius * 0.42,)
    ]
    return ("shape", points, color)


def _flake(x: float, y: float, radius: float, color: Color) -> list[Op]:
    from math import cos, pi, sin

    ops: list[Op] = []
    pen = max(0.5, radius * 0.09)
    for arm in range(6):
        dx, dy = cos(pi * arm / 3), sin(pi * arm / 3)
        ops.append(("line", x, y, x + dx * radius, y + dy * radius, pen, color))
        for side in (-1, 1):
            bx, by = cos(pi * arm / 3 + side * pi / 4), sin(pi * arm / 3 + side * pi / 4)
            at = 0.58 * radius
            ops.append(
                (
                    "line",
                    x + dx * at,
                    y + dy * at,
                    x + dx * at + bx * radius * 0.3,
                    y + dy * at + by * radius * 0.3,
                    pen,
                    color,
                )
            )
    return ops


def _tree(x: float, top: float, height: float, look: Look) -> list[Op]:
    """A Christmas tree of three tiers with its star and a few baubles, `x` being its middle."""
    ops: list[Op] = [
        (
            "rect",
            x - height * 0.045,
            top + height * 0.86,
            height * 0.09,
            height * 0.14,
            (120, 82, 50) if look.festive else look.label,
        )
    ]
    for start, end, half in ((0.42, 0.88, 0.36), (0.22, 0.64, 0.28), (0.04, 0.4, 0.19)):
        ops.append(
            (
                "shape",
                [
                    (x, top + height * start),
                    (x + height * half, top + height * end),
                    (x - height * half, top + height * end),
                ],
                look.label,
            )
        )
    for dx, dy, color in (
        (-0.05, 0.3, look.gold),
        (0.07, 0.36, look.chord),
        (-0.13, 0.55, look.chord),
        (0.02, 0.5, look.gold),
        (0.14, 0.59, look.gold),
        (-0.2, 0.8, look.gold),
        (-0.04, 0.72, look.chord),
        (0.1, 0.8, look.chord),
        (0.23, 0.82, look.gold),
    ):
        ops.append(("dot", x + dx * height, top + dy * height, height * 0.021, color))
    ops.append(_star(x, top + height * 0.02, height * 0.085, look.gold))
    return ops


def _centred(face: str, size: float, color: Color, x: float, y: float, text: str) -> Op:
    return ("text", face, size, color, x - wide(face, size, text) / 2, y, text)


def _title(
    title: str, subtitle: str, room: float, tall: float, biggest: float
) -> tuple[list[str], float, list[str], float]:
    """The title and the subtitle as lines, and their sizes: as big as they fit in `room` and `tall`."""
    size = biggest
    while True:
        lines = wrap("bold", size, title, room)
        small = size * 0.4
        under = wrap("italic", small, subtitle, room) if subtitle else []
        height = len(lines) * size * 1.12 + len(under) * small * 1.35
        whole = all(
            wide(face, big, word) <= room
            for face, big, words in (("bold", size, title), ("italic", small, subtitle or ""))
            for word in words.split()
        )
        if size < 8 or (len(lines) <= 3 and height <= tall and whole):
            return lines, size, under, small
        size *= 0.95


def cover(title: str, subtitle: str, layout: str, art: str, color: bool) -> list[Op]:
    width, height, *_ = _PANELS[layout]
    middle = width / 2
    unit = width / 100
    if (drawing := covers.ARTS.get(art)) and width > height:  # the title at one side, the drawing at the other
        top, bottom = drawing.scene
        across = min(width * 0.6, height / (bottom - top) * A4[0] / A4[1])
        top = min(top, max(0.0, bottom - height / (across * A4[1] / A4[0])))  # some of its sky, up to the edge
        tall = across * A4[1] / A4[0] * (bottom - top)
        room = width - across
        look = LOOKS["navidad" if color else "sencillo"]
        lines, size, under, small = _title(title, subtitle, room * 0.84, height * 0.6, 62)
        y = height / 2 - (len(lines) * size * 1.12 + len(under) * small * 1.35) / 2 + size * 0.86
        ops: list[Op] = [("image", covers.picture(art, color), room, height - tall, across, tall, top, bottom)]
        for face, big, step, ink, words in (
            (*("bold", size, size * 1.12), look.ink, lines),
            (*("italic", small, small * 1.35), look.soft, under),
        ):
            for line in words:
                ops.append(_centred(face, big, ink, room / 2 + width * 0.01, y, line))
                y += step
        return ops
    if drawing:
        ops = [("image", covers.picture(art, color), 0, 0, width, height, 0, 1)]
        lines, size, under, small = _title(title, subtitle, width * drawing.wide, height * drawing.tall, unit * 14)
        y = height * drawing.middle - (len(lines) * size * 1.12 + len(under) * small * 1.35) / 2 + size * 0.86
        for line in lines:
            ops.append(_centred("bold", size, drawing.title if color else covers.BLACK, middle, y, line))
            y += size * 1.12
        for line in under:
            ops.append(
                _centred("italic", small, drawing.subtitle if color else covers.BLACK, middle, y - size * 0.3, line)
            )
            y += small * 1.35
        return ops

    look = LOOKS["navidad" if color else "sencillo"]
    lines, size, under, small = _title(title, subtitle, width * 0.76, height * 0.3, unit * 9.2)
    ops = []
    if art == "arbola":
        for inset, pen, line_color in ((unit * 5, unit * 0.32, look.chord), (unit * 6.4, unit * 0.12, look.gold)):
            left, top, right, bottom = inset, inset, width - inset, height - inset
            for line in (
                (left, top, right, top),
                (right, top, right, bottom),
                (right, bottom, left, bottom),
                (left, bottom, left, top),
            ):
                ops.append(("line", *line, pen, line_color))
        pale = (178, 202, 214) if color else (190, 190, 190)
        for fx, fy, radius in (
            (0.18, 0.13, 3.4),
            (0.82, 0.17, 4.6),
            (0.3, 0.24, 2.2),
            (0.69, 0.1, 2.0),
            (0.14, 0.34, 2.6),
            (0.87, 0.37, 2.4),
            (0.5, 0.09, 2.6),
        ):
            ops += _flake(fx * width, fy * height, radius * unit, pale)
        tree = height * 0.31
        ops += _tree(middle, height * 0.165, tree, look)
        y = height * 0.165 + tree + size * 1.75
    else:
        y = height * 0.4
        ops.append(("line", width * 0.2, y - size * 1.5, width * 0.8, y - size * 1.5, 1, look.ink))
    for line in lines:
        ops.append(_centred("bold", size, look.ink, middle, y, line))
        y += size * 1.18
    for line in under:
        ops.append(_centred("italic", small, look.soft, middle, y + small * 0.5, line))
        y += small * 1.35
    if art != "arbola":
        ops.append(("line", width * 0.2, y + size * 0.3, width * 0.8, y + size * 0.3, 1, look.ink))
    return ops


def index_panel(entries: list[tuple[int, str, int]], layout: str, look: Look) -> list[Op]:
    """The songs with their number and the page they are on: always one page, in as many columns as that takes."""
    width, height, margin, biggest, _ = _PANELS[layout]
    title = biggest * 1.55 if layout != "flow" else 20
    inside, room = width - 2 * margin, height - 2 * margin - 12 - title * 2
    most = 13 if width > 400 else 11
    # The longest ones are cut, or written smaller: they do not decide for all the others.
    lengths = sorted(wide("text", 1, name) for _, name, _ in entries)
    longest = lengths[-1 - len(lengths) // 12]
    lead = max(1.9, wide("label", 1, str(max(number for number, _, _ in entries))) + 0.7)
    for columns in (1, 2, 3):  # both sides of the page are used as soon as there is something to put in them
        rows = -(-len(entries) // columns)
        gutter = most * 2.4
        column = (inside - gutter * (columns - 1)) / columns
        size = min(most, room / rows / 1.5)
        if size >= (most if columns == 1 else 5.5) and (columns > 1 or len(entries) <= 18):
            break
    # A little smaller before a title is cut: its number, the title, a few dots and the page.
    size = max(min(size, column / (longest + 4.6)), min(size, 7.5 if width > 400 else 6.5))
    step = min(max(size * 1.85, min(room / rows, size * 2.3)), room / rows)
    ops: list[Op] = [
        ("text", "bold", title, look.ink, margin, margin + title, "Aurkibidea"),
        ("line", margin, margin + title * 1.42, margin + inside, margin + title * 1.42, 0.8, look.gold),
    ]
    for place, (number, name, page) in enumerate(entries):
        x = margin + place // rows * (column + gutter)
        y = margin + title * 2 + place % rows * step
        ops.append(("text", "label", size, look.chord, x, y + size, str(number)))
        left, right = x + size * lead, x + column
        tail = str(page)
        space = right - left - wide("label", size, tail) - size
        small = max(size * 0.78, min(size, size * space / (wide("text", size, name) or 1)))
        while len(name) > 1 and wide("text", small, name) > space:
            name = name[:-2].rstrip() + "…"
        ops.append(("text", "text", small, look.ink, left, y + size, name))
        ops.append(("text", "label", size, look.soft, right - wide("label", size, tail), y + size, tail))
        dot = left + wide("text", small, name) + size * 0.5
        while dot < right - wide("label", size, tail) - size * 0.5:
            ops.append(("dot", dot, y + size * 0.94, size * 0.035, look.soft))
            dot += size * 0.42
    return ops


def _footer(ops: list[Op], page: int, layout: str, look: Look) -> None:
    width, height, margin, *_ = _PANELS[layout]
    size = 9 if width > 400 else 7.5
    y = height - margin + (margin * 0.38 if margin > 30 else 6)
    ops.append(_centred("label", size, look.soft, width / 2, y, str(page)))
    if look.festive:
        reach = wide("label", size, str(page)) / 2 + size * 1.1
        ops += [
            _star(width / 2 - reach, y - size * 0.35, size * 0.3, look.gold),
            _star(width / 2 + reach, y - size * 0.35, size * 0.3, look.gold),
        ]


# ---- on paper ----------------------------------------------------------------------------------------


def paint(pdf: FPDF, ops: list[Op], dx: float = 0, dy: float = 0) -> None:
    for op in ops:
        kind = op[0]
        if kind == "text":
            _, face, size, color, x, y, text = op
            pdf.set_font(face, size=size)
            pdf.set_text_color(*color)
            pdf.text(x + dx, y + dy, _drawn(face, text))
        elif kind == "line":
            _, x1, y1, x2, y2, pen, color = op
            pdf.set_draw_color(*color)
            pdf.set_line_width(pen)
            pdf.line(x1 + dx, y1 + dy, x2 + dx, y2 + dy)
        elif kind == "rect":
            _, x, y, w, h, color = op
            pdf.set_fill_color(*color)
            pdf.rect(x + dx, y + dy, w, h, style="F")
        elif kind == "pill":
            _, x, y, w, h, pen, color, full = op
            pdf.set_draw_color(*color)
            pdf.set_fill_color(*color)
            pdf.set_line_width(pen)
            style = "F" if full else "D"
            pdf.rect(x + dx, y + dy, w, h, style=style, round_corners=True, corner_radius=h / 2 - 0.01)
        elif kind == "dot":
            _, x, y, radius, color = op
            pdf.set_fill_color(*color)
            pdf.ellipse(x - radius + dx, y - radius + dy, 2 * radius, 2 * radius, style="F")
        elif kind == "image":  # the part of it from `top` to `bottom`
            _, path, x, y, w, h, top, bottom = op
            whole = h / (bottom - top)
            with pdf.rect_clip(x + dx, y + dy, w, h):
                pdf.image(path, x + dx, y + dy - top * whole, w, whole)
        else:
            _, points, color = op
            pdf.set_fill_color(*color)
            pdf.polygon([(x + dx, y + dy) for x, y in points], style="F")


def book_panels(songs: list[dict[str, Any]], book: dict[str, Any]) -> tuple[list[list[Op]], int]:
    """The book's panels in reading order, cover, index and songs; and how many are before the songs."""
    layout = book["layout"]
    whole = _FRONT.get(layout, layout)
    how = Setting(book["chords"], book["notation"], book["mine"], LOOKS[book["style"]])
    if how.chords:  # whoever plays reads straight down; the words alone stay as they were written
        songs = [(unfolded if book.get("again", True) else folded)(song) for song in songs]
    front = []
    if book["cover"]:
        front = [cover(book["title"], book["subtitle"], whole, book["cover_art"], book["cover_color"])]
    if layout == "flow":
        body, starts = flow_panels(songs, how)
    else:
        body, starts = [], []
        for number, song in enumerate(songs, start=1):
            starts.append(len(body))
            body += song_panels(song, number, layout, how)
    if book["index"] and songs:
        before = len(front) + 1
        entries = [(n, song["title"], before + starts[n - 1] + 1) for n, song in enumerate(songs, start=1)]
        if book.get("index_az"):
            entries.sort(key=lambda entry: by_title({"title": entry[1]}))
        front.append(index_panel(entries, whole, how.look))
    panels = [*front, *body]
    for page, ops in enumerate(panels, start=1):
        if page > int(book["cover"]):
            _footer(ops, page, whole if page <= len(front) else layout, how.look)
    return panels, len(front)


def booklet_order(count: int) -> list[tuple[int | None, int | None]]:
    """Which two pages go on each side of the sheets, so that folded in the middle they read in order."""
    total = -(-count // 4) * 4
    sides: list[tuple[int, int]] = []
    for sheet in range(total // 4):
        sides.append((total - 1 - 2 * sheet, 2 * sheet))
        sides.append((2 * sheet + 1, total - 2 - 2 * sheet))
    return [(a if a < count else None, b if b < count else None) for a, b in sides]


def book_pdf(songs: list[dict[str, Any]], book: dict[str, Any]) -> bytes:
    layout = book["layout"]
    panels, front = book_panels(songs, book)
    across = layout in ("two", "booklet")
    pdf = _Paper((A4[1], A4[0]) if across else A4)
    pdf.set_title(book["title"])
    pdf.set_creator("Atalaya")
    width, height, *_ = _PANELS[layout]
    guide = (205, 205, 205)

    def sheet(cells: list[tuple[int | None, float, float]]) -> None:
        pdf.add_page()
        for panel, dx, dy in cells:
            if panel is not None and panel < len(panels):
                paint(pdf, panels[panel], dx, dy)

    if layout in _FRONT:
        for ops in panels[:front]:
            pdf.add_page()
            paint(pdf, ops)
        panels = panels[front:]
    if layout in ("one", "flow"):
        for index in range(len(panels)):
            sheet([(index, 0, 0)])
    elif layout == "two":
        for index in range(0, len(panels), 2):
            sheet([(index, 0, 0), (index + 1, width, 0)])
            pdf.set_dash_pattern(dash=3, gap=4)
            paint(pdf, [("line", width, 14, width, height - 14, 0.4, guide)])
            pdf.set_dash_pattern()
    elif layout == "four":
        for index in range(0, len(panels), 4):
            sheet([(index + i, (i % 2) * width, (i // 2) * height) for i in range(4)])
            pdf.set_dash_pattern(dash=3, gap=4)
            paint(
                pdf,
                [
                    ("line", width, 10, width, 2 * height - 10, 0.4, guide),
                    ("line", 10, height, 2 * width - 10, height, 0.4, guide),
                ],
            )
            pdf.set_dash_pattern()
    else:
        for left, right in booklet_order(len(panels)):
            sheet([(left, 0, 0), (right, width, 0)])
    return bytes(pdf.output())


def poster_pdf(title: str, url: str, until: str, art: str, color: bool) -> bytes:
    """An A4 sheet to hang up: the book's cover in small, its name, the QR and until when it works."""
    look = LOOKS["navidad" if color else "sencillo"]
    pdf = _Paper(A4)
    pdf.set_title(f"{title} · QR")
    pdf.add_page()
    middle = A4[0] / 2
    ops: list[Op] = []
    if drawing := covers.ARTS.get(art):
        top, bottom = drawing.scene
        tall = 200.0
        across = tall / (bottom - top) * A4[0] / A4[1]
        ops.append(("image", covers.picture(art, color), middle - across / 2, 34, across, tall, top, bottom))
    elif art == "arbola":
        for fx, fy, radius in ((0.14, 0.09, 20), (0.86, 0.11, 26), (0.24, 0.2, 12), (0.78, 0.22, 13)):
            ops += _flake(fx * A4[0], fy * A4[1], radius, (178, 202, 214) if color else (190, 190, 190))
        ops += _tree(middle, 62, 150, look)
    y = 286.0
    lines, size, _, _ = _title(title, "", A4[0] - 120, 38 * 1.2 * 3, 38)
    for line in lines:
        ops.append(_centred("bold", size, look.ink, middle, y, line))
        y += size * 1.2
    ops.append(_centred("italic", 17, look.soft, middle, y, "Eskaneatu kantuak mugikorrean jarraitzeko"))
    matrix = segno.make_qr(url, error="m").matrix
    side = 270.0
    module, left, top = side / len(matrix), middle - side / 2, y + 34
    for row, cells in enumerate(matrix):
        column = 0
        while column < len(cells):
            run = column
            while run < len(cells) and cells[run]:
                run += 1
            if run > column:
                # A hair over its place: no viewer shows a line between two rows of the code.
                ops.append(
                    (
                        "rect",
                        left + column * module,
                        top + row * module,
                        (run - column) * module,
                        module + 0.15,
                        (0, 0, 0),
                    )
                )
            column = max(run, column + 1)
    ops.append(_centred("label", 14, look.label, middle, top + side + 40, until))
    paint(pdf, ops)
    return bytes(pdf.output())
