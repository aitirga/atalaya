"""Songs and their chords: what a song is, how chords are read and named, and lyrics typed or pasted.

A song is sections of lines; a line is its text and the chords over it, each at the character it falls on
({"at", "name"}). Chords are kept in English notation (Am7, F#m, C/G) whatever the sheet used, so they can
be moved up or down and shown as Do Re Mi or as C D E. One that nobody can read as a chord is kept as it is
written. A chord the reader was not sure of has "doubt" until somebody confirms it.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

KINDS = ("verse", "chorus", "bridge", "intro", "end")
LABELS = {"verse": "", "chorus": "Estribillo", "bridge": "Puente", "intro": "Intro", "end": "Final"}
NOTATIONS = ("latin", "english")

MAX_SECTIONS, MAX_LINES, MAX_TEXT, MAX_CHORDS = 40, 80, 200, 40

_LATIN = {"do": "C", "re": "D", "ré": "D", "mi": "E", "fa": "F", "sol": "G", "la": "A", "si": "B"}
_TO_LATIN = {"C": "Do", "D": "Re", "E": "Mi", "F": "Fa", "G": "Sol", "A": "La", "B": "Si"}
_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")

_ROOT = "sol|do|re|ré|mi|fa|la|si|[a-g]"
_QUALITY = re.compile(r"m?(?:maj|dim|aug|sus|add|[#b]?\d{1,2}|[()/,])*")
CANONICAL = re.compile(r"([A-G])([#b]?)([^/]*(?:/\d+)?)(?:/([A-G])([#b]?))?")


def _quality(rest: str, shouted: bool) -> str | None:
    """What follows the root as "m7", "maj7", "sus4"..., "" for a plain major chord, or None if it is not one."""
    if re.fullmatch(r"\s+M", rest):  # "DO M" says it is major; "LAM", all together, is A minor
        return ""
    text = re.sub(r"\s+", "", rest)
    for written, plain in (("Δ", "maj7"), ("°", "dim"), ("º", "dim"), ("ø", "m7b5"), ("+", "aug"), ("ª", "")):
        text = text.replace(written, plain)
    text = re.sub(r"^7M$", "maj7", text)
    text = re.sub(r"(?i)^(mayor|major)(?=7)", "maj", text)
    text = re.sub(r"(?i)^(mayor|major)", "", text)
    text = re.sub(r"(?i)^(menor|minor|min)", "m", text)
    if re.match(r"M(?!aj|AJ)", text):  # CM7 is major; LAM7, all in capitals, is A minor
        text = ("m" if shouted else "maj") + text[1:]
    text = text.lower()
    text = re.sub(r"^(mi|-)", "m", text)
    text = re.sub(r"aum(entado)?", "aug", text)
    text = re.sub(r"dis(m(inuido)?)?", "dim", text).replace("-", "b")
    if text == "maj":
        text = ""
    return text if _QUALITY.fullmatch(text) else None


def _read_root(text: str) -> tuple[str, str, bool] | None:
    """The root at the start of `text` in English, what follows it, and whether it was written in Latin."""
    for pattern in (r"(sol|do|re|ré|mi|fa|la|si)(b(?!\d)|#)?", r"([a-g])(b(?!\d)|#)?"):
        match = re.match(pattern, text, re.I)
        if match:
            root = match[1].lower()
            name = _LATIN.get(root) or root.upper()
            return name + (match[2] or "").lower(), text[match.end() :], root in _LATIN
    return None


def read_chord(written: Any) -> str | None:
    """A chord as somebody wrote it ("LAm", "Sol7", "Re-", "F#m/C#", "Sib") in English notation, or None."""
    text = re.sub(r"[–−—]", "-", str(written or "")).replace("♯", "#").replace("♭", "b")
    text = re.sub(r"[\s*.,;:]+$", "", text).strip()
    text = re.sub(r"^\(([^()]*)\)$", r"\1", text).strip()
    text = re.sub(rf"(?i)^({_ROOT})\s*(sostenido|bemol)", _spelled, text)
    text = re.sub(rf"(?i)(^|/)\s*({_ROOT})\s+(#|b(?!\d))", r"\1\2\3", text)  # "Si b", "Re/Fa #"
    if not text or len(text) > 16:
        return None
    head, slash, bass = text.rpartition("/")
    low = _read_root(bass) if slash else None
    if slash and (low is None or low[1].strip()):
        low = None  # C6/9: the slash is part of the chord
    chord = head if low else text
    for root, rest, latin in _candidates(chord):
        quality = _quality(rest, shouted=latin and chord.upper() == chord and len(chord) > 2)
        if quality is not None:
            return root + quality + (f"/{low[0]}" if low else "")
    return None


def _spelled(match: re.Match[str]) -> str:
    return match[1] + ("#" if match[2].lower() == "sostenido" else "b")


def _candidates(text: str) -> list[tuple[str, str, bool]]:
    """ "Fadd9" is F with a ninth and "Fa7" is Fa: the Latin reading first, then the English one."""
    found = []
    if (first := _read_root(text)) is not None:
        found.append(first)
        if first[2] and text[0].upper() in _STEPS:
            letter = text[0].upper()
            accidental = text[1:2] if text[1:2] in ("#", "b") else ""
            found.append((letter + accidental, text[1 + len(accidental) :], False))
    return found


def _known(name: str) -> re.Match[str] | None:
    """The parts of a chord; None for what only starts like one ("Fin")."""
    match = CANONICAL.fullmatch(name)
    return match if match and _QUALITY.fullmatch(match[3]) else None


def shift_chord(name: str, steps: int) -> str:
    """The chord `steps` semitones up (or down); what is not a chord stays as it is."""
    match = _known(name)
    if not match or steps % 12 == 0:
        return name

    def moved(letter: str, accidental: str) -> str:
        return _NAMES[(_STEPS[letter] + {"#": 1, "b": -1, "": 0}[accidental] + steps) % 12]

    bass = f"/{moved(match[4], match[5])}" if match[4] else ""
    return moved(match[1], match[2]) + match[3] + bass


def show_chord(name: str, notation: str = "latin", steps: int = 0) -> str:
    """The chord as it is printed: "Am7" as "Lam7" for who reads Do Re Mi."""
    name = shift_chord(name, steps)
    match = _known(name)
    if not match or notation != "latin":
        return name
    bass = f"/{_TO_LATIN[match[4]]}{match[5]}" if match[4] else ""
    return _TO_LATIN[match[1]] + match[2] + match[3] + bass


# ---- a song from outside --------------------------------------------------------------------------


def words(value: Any, limit: int = 120) -> str:
    """One clean line of text; nothing outside the basic plane, so the page and Python count letters alike."""
    text = unicodedata.normalize("NFC", str(value or ""))
    text = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202e\ufeff\ud800-\uffff]", " ", text)
    text = "".join(letter for letter in text if ord(letter) < 0x10000)
    return " ".join(text.split())[:limit]


def _letters(value: Any) -> str:
    """As `words`, but the spaces inside a line stay: a chord may stand over one."""
    text = unicodedata.normalize("NFC", str(value or "")).replace("\t", "    ")
    text = re.sub(r"[\x00-\x1f\x7f\u200b-\u200f\u2028-\u202e\ufeff\ud800-\uffff]", "", text)
    return "".join(letter for letter in text if ord(letter) < 0x10000)


def clean_line(line: Any) -> dict[str, Any]:
    line = line if isinstance(line, dict) else {"text": line}
    text = _letters(line.get("text"))[:MAX_TEXT].rstrip()
    chords = []
    for chord in (line.get("chords") if isinstance(line.get("chords"), list) else [])[:MAX_CHORDS]:
        if not isinstance(chord, dict) or not (written := words(chord.get("name"), 16)):
            continue
        at = chord.get("at")
        at = min(max(at, 0), len(text)) if isinstance(at, int) and not isinstance(at, bool) else 0
        kept = {"at": at, "name": read_chord(written) or written}
        if chord.get("doubt"):
            kept["doubt"] = True
            other = words(chord.get("alt"), 16)
            if other and (other := read_chord(other) or other) != kept["name"]:
                kept["alt"] = other
        chords.append(kept)
    clean = {"text": text, "chords": sorted(chords, key=lambda chord: chord["at"])}
    box = line.get("box")  # where it is on the sheet: the photo, and left, top, right and bottom in thousandths
    if isinstance(box, list) and len(box) == 5 and all(type(side) is int and 0 <= side <= 1000 for side in box):
        clean["box"] = box
    return clean


def clean_song(raw: Any) -> dict[str, Any]:
    """What a song may hold, whoever sends it: the page or the reader."""
    raw = raw if isinstance(raw, dict) else {}
    sections = []
    for section in (raw.get("sections") if isinstance(raw.get("sections"), list) else [])[:MAX_SECTIONS]:
        if not isinstance(section, dict):
            continue
        lines = section.get("lines") if isinstance(section.get("lines"), list) else []
        kept = [clean_line(line) for line in lines[:MAX_LINES]]
        while kept and not kept[-1]["text"] and not kept[-1]["chords"]:
            kept.pop()
        kind = section.get("kind") if section.get("kind") in KINDS else "verse"
        if kept or kind == "chorus":  # a chorus with nothing written says «sing it again»
            sections.append({"kind": kind, "lines": kept})
    capo = raw.get("capo")
    return {
        "title": words(raw.get("title")) or "Sin título",
        "author": words(raw.get("author")),
        "capo": capo if isinstance(capo, int) and not isinstance(capo, bool) and 0 <= capo <= 11 else 0,
        "sections": sections,
    }


def inline_line(text: Any) -> dict[str, Any]:
    """ "[C]Noche de [G?Gm]paz" as a line with its chords; after the reader's «?» comes what else it may say."""
    plain, chords, last = "", [], 0
    source = _letters(text)  # before anything is counted
    for match in re.finditer(r"\[([^\[\]]{1,24})\]", source):
        name, doubt, alt = (piece.strip() for piece in match[1].partition("?"))
        plain += source[last : match.start()]
        last = match.end()
        if name:
            chords.append({"at": len(plain), "name": name, **({"doubt": True, "alt": alt} if doubt else {})})
    return clean_line({"text": plain + source[last:], "chords": chords})


_HEADING = re.compile(
    r"\W*(?:(estribillo|coro|chorus|refr[aá]n|leloa|errepika|tornada)|(puente|bridge|zubia)|(intro\w*|sarrera)"
    r"|(final|outro|coda|amaiera)|(?:estrofa|verso|verse|ahapaldia|strofa)\s*\d*)\s*\d*\W*",
    re.I,
)


def _heading(line: str) -> str | None:
    match = _HEADING.fullmatch(line.strip())
    if not match:
        return None
    return next((kind for kind, group in zip(KINDS[1:], match.groups(), strict=True) if group), "verse")


def _chord_row(line: str, words_follow: bool = False) -> list[tuple[int, str]] | None:
    """The chords of a line that only has chords, each with its column; None when it has words."""
    tokens: list[tuple[int, str]] = []
    end = -1
    for match in re.finditer(r"\S+", line):
        token = match[0].strip("|") if match[0].strip("|()") else ""
        if tokens and match.start() == end + 1 and re.fullmatch(r"[#b]?(m|7|maj7|m7|dim|aum|sus4)?", token):
            together = f"{tokens[-1][1]} {token}"  # "Si b", "La m", "Fa # m"
            if read_chord(together):
                tokens[-1] = (tokens[-1][0], together)
                end = match.end()
                continue
        end = match.end()
        if token and token not in ("-", "–", "/", "%"):
            tokens.append((match.start(), token))
    if not tokens or any(read_chord(token) is None for _, token in tokens):
        return None
    if line != line.lstrip():
        return tokens  # hanging over the next line: nobody writes words like that
    said = [re.sub(r"\W", "", token) for _, token in tokens]
    if len(said) == 1 and said[0].lower() in ("la", "si", "mi", "a", "e"):
        return tokens if said[0][0].isupper() and words_follow else None
    if len({token.lower() for token in said}) == 1 and said[0].lower() in _LATIN and "  " not in line:
        return None  # "La la la"
    return tokens


def from_text(text: str) -> list[dict[str, Any]]:
    """Typed or pasted lyrics as sections: chords over the words, in [brackets], or none."""
    sections: list[dict[str, Any]] = []
    current: dict[str, Any] | None = None
    waiting: list[tuple[int, str]] | None = None

    def add(line: dict[str, Any]) -> None:
        nonlocal current
        if current is None:
            current = {"kind": "verse", "lines": []}
            sections.append(current)
        current["lines"].append(line)

    def flush() -> None:
        nonlocal waiting
        if waiting:
            add(clean_line({"text": "", "chords": [{"at": 0, "name": name} for _, name in waiting]}))
        waiting = None

    written = [_letters(raw).rstrip() for raw in re.split(r"\r\n|\r|\n", str(text))[:1000]]
    for number, line in enumerate(written):
        if not line.strip():
            flush()
            if current is not None and current["lines"]:
                current = None
            continue
        if (kind := _heading(line)) is not None:
            flush()
            current = {"kind": kind, "lines": []}
            sections.append(current)
            continue
        if (row := _chord_row(line, words_follow=any(written[number + 1 : number + 2]))) is not None:
            flush()
            waiting = row
            continue
        if waiting:
            margin = len(line) - len(line.lstrip())
            chords = [{"at": max(0, column - margin), "name": name} for column, name in waiting]
            waiting = None
            add(clean_line({"text": line.strip(), "chords": chords}))
        else:
            add(inline_line(line.strip()))
    flush()
    return [section for section in sections if section["lines"] or section["kind"] == "chorus"]
