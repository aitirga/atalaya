"""Songs and their chords: what a song is, how chords are read and named, and lyrics typed or pasted.

A song is sections of lines; a line is its text and the chords over it, each at the character it falls on
({"at", "name"}). Chords are kept in English notation (Am7, F#m, C/G) whatever the sheet used, so they can
be moved up or down and shown as C D E or as Do Re Mi. One that nobody can read as a chord is kept as it is
written. A chord the reader was not sure of has "doubt" until somebody confirms it.

Whoever plays has a version of their own: "or" is another chord to play in the same place, a chord that is "mine"
is only in that version, and the song's "trans" says how the piano's transpose button is set. That last one is
told and never applied: the chords stay as they are on the sheet.
"""

from __future__ import annotations

import re
import unicodedata
from typing import Any

KINDS = ("verse", "chorus", "bridge", "intro", "end")
LABELS = {
    "verse": "",
    "chorus": "Leloa",
    "bridge": "Zubia",
    "intro": "Sarrera",
    "end": "Amaiera",
}  # in Basque, as the book
NOTATIONS = ("english", "latin")

MAX_SECTIONS, MAX_LINES, MAX_TEXT, MAX_CHORDS, MAX_NAME = 40, 80, 200, 40, 24
MAX_PART = 30  # letters in the name given to a part

_LATIN = {"do": "C", "re": "D", "ré": "D", "mi": "E", "fa": "F", "sol": "G", "la": "A", "si": "B"}
_TO_LATIN = {"C": "Do", "D": "Re", "E": "Mi", "F": "Fa", "G": "Sol", "A": "La", "B": "Si"}
_STEPS = {"C": 0, "D": 2, "E": 4, "F": 5, "G": 7, "A": 9, "B": 11}
_ORDER = "CDEFGAB"
_LETTERS = (0, 1, 1, 2, 2, 3, 4, 4, 5, 5, 6, 6)  # that each interval over a root moves: E to G# is a third
_NAMES = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")

_ROOT = "sol|do|re|ré|mi|fa|la|si|[a-g]"
_QUALITY = re.compile(r"m?(?:maj|dim|aug|sus|add|alt|[#b]?\d{1,2}|[()/,])*")
# The root, what follows it, and after a slash the bass, or the chord under it (C/Daug).
CANONICAL = re.compile(r"([A-G])([#b]?)([^/]*(?:/\d+)?)(?:/([A-G])([#b]?)([^/]*))?")
KEY = re.compile(r"[A-G][#b]?m?")


def _quality(rest: str, shouted: bool) -> str | None:
    """What follows the root as "m7", "maj7", "sus4"..., "" for a plain major chord, or None if it is not one."""
    if re.fullmatch(r"\s+M", rest):  # "DO M" says it is major; "LAM", all together, is A minor
        return ""
    text = re.sub(r"(?<=\d)\s+(?=\d)", ",", rest)  # "Sol7 9"
    text = re.sub(r"\s+", "", text)
    text = re.sub(r"[∆△]", "Δ", text)  # the ones a keyboard has
    text = re.sub(r"(?:Δ|7M)(?=9|11|13)", "maj", text)
    text = re.sub(r"Δ7?|7M(?![aA])", "maj7", text)
    text = re.sub(r"ø7?", "m7b5", text)
    text = re.sub(r"(?<=[\d(,/])\+(?=\d)", "#", re.sub(r"^\+5$", "aug", text))  # C7+9
    for written, plain in (("°", "dim"), ("º", "dim"), ("+", "aug"), ("ª", "")):
        text = text.replace(written, plain)
    text = re.sub(r"(?i)^(mayor|major)(?=7)", "maj", text)
    text = re.sub(r"(?i)^(mayor|major)", "", text)
    text = re.sub(r"(?i)^(menor|minor|min)", "m", text)
    if re.match(r"M(?!aj|AJ)", text):  # CM7 is major; LAM7, all in capitals, is A minor
        text = ("m" if shouted else "maj") + text[1:]
    text = text.lower()
    text = re.sub(r"^(mi|-)", "m", text)
    text = re.sub(r"aum(entado)?", "aug", text)
    text = re.sub(r"dis(m(inuido)?)?", "dim", text).replace("-", "b")
    text = re.sub(r"/(?=[#b])", ",", text)  # C7(b9/b13): that slash is not a bass
    if text == "maj":
        text = ""
    if re.match(r"[#b]\d", text):  # Cb5 would be the fifth of C flat
        text = "(" + re.sub(r"[()]", "", text) + ")"
    return text if _QUALITY.fullmatch(text) else None


def _read_root(text: str) -> tuple[str, str, bool] | None:
    """The root at the start of `text` in English, what follows it, and whether it was written in Latin."""
    match = re.match(r"sol|do|re|ré|mi|fa|la|si", text, re.I) or re.match(r"[a-g]", text, re.I)
    if not match:
        return None
    root = match[0].lower()
    name, rest = _LATIN.get(root) or root.upper(), text[match.end() :]
    # Bb9 is the ninth of B flat, but nobody writes C flat nor F flat: Cb9 is C with its ninth lowered.
    if re.match(r"[#b]", rest, re.I) and not (name in "CF" and re.match(r"b(5|9|13)", rest)):
        name, rest = name + rest[0].lower(), rest[1:]
    return name, rest, root in _LATIN


def read_chord(written: Any) -> str | None:
    """A chord as somebody wrote it ("LAm", "Sol7", "Re-", "F#m/C#", "Sib") in English notation, or None."""
    text = re.sub(r"[–−—]", "-", str(written or "")).replace("♯", "#").replace("♭", "b")
    text = re.sub(r"[\s*.,;:]+$", "", text).strip()
    text = re.sub(r"^\(([^()]*)\)$", r"\1", text).strip()
    text = re.sub(rf"(?i)^({_ROOT})\s*(sostenido|bemol)", _spelled, text)
    text = re.sub(rf"(?i)(^|/)\s*({_ROOT})\s+(#|b(?!5|9|13))", r"\1\2\3", text)  # "Si b", "Re/Fa #"
    if not text or len(text) > MAX_NAME:
        return None
    head, slash, bass = text.rpartition("/")
    low = _read_root(bass) if slash and head and head.count("(") == head.count(")") else None
    under = _quality(low[1], shouted=False) if low else None  # C6/9 has none: its slash is part of the chord
    chord = text if low is None or under is None else head
    for root, rest, latin in _candidates(chord):
        quality = _quality(rest, shouted=latin and chord.upper() == chord and len(chord) > 2)
        if quality is not None:
            return root + quality + (f"/{low[0]}{under}" if low and under is not None else "")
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
    return match if match and _QUALITY.fullmatch(match[3]) and _QUALITY.fullmatch(match[6] or "") else None


def _moved(letter: str, accidental: str, steps: int, letters: int | None) -> str:
    to = (_STEPS[letter] + {"#": 1, "b": -1, "": 0}[accidental] + steps) % 12
    if letters is None:
        return _NAMES[to]
    named = _ORDER[(_ORDER.index(letter) + letters) % 7]
    sign = {1: "#", -1: "b", 0: ""}.get((to - _STEPS[named] + 6) % 12 - 6)
    return _NAMES[to] if sign is None or named + sign in ("E#", "B#", "Cb", "Fb") else named + sign


def shift_chord(name: str, steps: int, letters: int | None = None) -> str:
    """The chord `steps` semitones up (or down); what is not a chord stays as it is. `letters` says how many letters
    that is in the song's key (tune.letters_for), so that each note keeps the name it has there: F# in D is G# in E,
    never Ab. The same as shiftChord in songbook/model.js."""
    match = _known(name)
    if not match or steps % 12 == 0:
        return name
    root = _moved(match[1], match[2], steps, letters)
    if not match[4]:
        return root + match[3]
    bass = _moved(match[4], match[5], steps, letters)
    if letters is not None:  # the bass is named from its chord: the third under an E is G#
        over = {"#": 1, "b": -1, "": 0}
        at = _STEPS[match[4]] + over[match[5]] + steps - _STEPS[root[0]] - over[root[1:]]
        bass = _moved(root[0], root[1:], at % 12, _LETTERS[at % 12]) if at % 12 else root
    return f"{root}{match[3]}/{bass}{match[6]}"


def _delta(quality: str) -> str:
    """maj7 as a pianist writes it: Δ, mΔ, Δ9."""
    return re.sub(r"maj(?=\d)", "Δ", re.sub(r"\(maj7\)|maj7", "Δ", quality))


def show_chord(name: str, notation: str = "english", steps: int = 0) -> str:
    """The chord as it is printed: "Cmaj7" as "CΔ", or "DoΔ" for who reads Do Re Mi."""
    name = shift_chord(name, steps)
    match = _known(name)
    if not match:
        return name
    names = _TO_LATIN if notation == "latin" else {letter: letter for letter in _STEPS}
    bass = f"/{names[match[4]]}{match[5]}{_delta(match[6])}" if match[4] else ""
    return names[match[1]] + match[2] + _delta(match[3]) + bass


def chord_label(chord: dict[str, Any], notation: str = "english", mine: bool = False) -> str:
    """What is written over the letter; in the player's own version, with the other chord that can go there."""
    name = show_chord(chord["name"], notation)
    if mine and chord.get("mine"):
        return f"({name})"
    return f"{name} ({show_chord(chord['or'], notation)})" if mine and chord.get("or") else name


def as_sung(section: dict[str, Any], chords: bool = True) -> dict[str, Any] | None:
    """A section as everybody but the player sees it: no doubts, photos nor chords of the player's own version,
    and only its words if so chosen."""
    lines = []
    for line in section["lines"]:
        over = [{"at": one["at"], "name": one["name"]} for one in line["chords"] if chords and not one.get("mine")]
        if line["text"] or over:
            lines.append({"text": line["text"], "chords": over})
            if chords and line.get("rep"):
                lines[-1]["rep"] = [
                    [{"at": one["at"], "name": one["name"]} for one in again if not one.get("mine")]
                    for again in line["rep"]
                ]
    named = {"name": section["name"]} if section.get("name") else {}
    return {"kind": section["kind"], **named, "lines": lines} if lines or not section["lines"] else None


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


def _clean_chords(raw: Any, length: int) -> list[dict[str, Any]]:
    chords = []
    for chord in (raw if isinstance(raw, list) else [])[:MAX_CHORDS]:
        if not isinstance(chord, dict) or not (written := words(chord.get("name"), MAX_NAME)):
            continue
        at = chord.get("at")
        at = min(max(at, 0), length) if isinstance(at, int) and not isinstance(at, bool) else 0
        kept = {"at": at, "name": read_chord(written) or written}
        if chord.get("doubt"):
            kept["doubt"] = True
            other = words(chord.get("alt"), MAX_NAME)
            if other and (other := read_chord(other) or other) != kept["name"]:
                kept["alt"] = other
        if chord.get("mine") is True:
            kept["mine"] = True
        other = words(chord.get("or"), MAX_NAME)
        if other and (other := read_chord(other) or other) != kept["name"]:
            kept["or"] = other
        chords.append(kept)
    return sorted(chords, key=lambda chord: chord["at"])


def clean_line(line: Any) -> dict[str, Any]:
    line = line if isinstance(line, dict) else {"text": line}
    text = _letters(line.get("text"))[:MAX_TEXT].rstrip()
    clean: dict[str, Any] = {"text": text, "chords": _clean_chords(line.get("chords"), len(text))}
    box = line.get("box")  # where it is on the sheet: the photo, and left, top, right and bottom in thousandths
    if isinstance(box, list) and len(box) == 5 and all(type(side) is int and 0 <= side <= 1000 for side in box):
        clean["box"] = box
    rep = line.get("rep")  # with a «(bis)», the chords of each line sung again, if they are not those of the first time
    if isinstance(rep, list) and 0 < len(rep) <= MAX_LINES and sung_again(clean)[1]:
        clean["rep"] = [_clean_chords(chords, MAX_TEXT) for chords in rep]
    return clean


def transpose(raw: Any) -> str:
    """How the piano's button is set, always written alike: "TRANS -2", "Transpo - 2" and "-2" are "Trans -2"."""
    text = words(raw, 24)
    match = re.fullmatch(r"(?:t|tr|trans[a-z]*)?\W{0,2}?\s*([+\-–−]?)\s*(\d{1,2})", text, re.I)
    if not match:
        return text
    return f"Trans {'-' if match[1] in ('-', '–', '−') else match[1]}{match[2]}"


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
            name = words(section.get("name"), MAX_PART)
            sections.append({"kind": kind, **({"name": name} if name else {}), "lines": kept})
    capo = raw.get("capo")
    return {
        "title": words(raw.get("title")) or "Sin título",
        "author": words(raw.get("author")),
        "key": key if isinstance(key := raw.get("key"), str) and KEY.fullmatch(key) else "",
        "trans": transpose(raw.get("trans")),
        "capo": capo if isinstance(capo, int) and not isinstance(capo, bool) and 0 <= capo <= 11 else 0,
        "sections": sections,
    }


def sounds(song: dict[str, Any]) -> bool:
    """Whether it has any chord."""
    return any(line["chords"] for section in song["sections"] for line in section["lines"])


def plain(text: str) -> str:
    """Without accents or capitals, to put names in order."""
    return "".join(one for one in unicodedata.normalize("NFD", text.casefold()) if not unicodedata.combining(one))


def by_title(song: dict[str, Any]) -> str:
    """To put titles in order: «¡Ay!» goes with the A."""
    return re.sub(r"^\W+", "", plain(song["title"]))


_AGAIN = re.compile(
    r"\s*(?:\(\s*(?:(bis)|[x×]\s*(\d)|(\d)\s*(?:[x×]|aldiz|veces))\s*\)|(?<=\s)(bis))([.,;:!?]*)\s*$", re.I
)


def sung_again(line: dict[str, Any]) -> tuple[dict[str, Any], str]:
    """A line without the «(bis)» at its end, and what is shown in its place: "bis", "×3" or nothing."""
    if not (match := _AGAIN.search(line["text"])):
        return line, ""
    text = line["text"][: match.start()] + match[5]
    chords = [{**chord, "at": min(chord["at"], len(text))} for chord in line["chords"]]
    times = match[2] or match[3]
    return {**line, "text": text, "chords": chords}, f"×{times}" if times else "bis"


# ---- what is sung again, in full -------------------------------------------------------------------
# As songbook/model.js does on the screen: the same examples test both.

_SHORT = re.compile(r"(?:\.{3}|…)[\s)\]]*$")  # «Araban bagare...», «Jin bedi gure artila (...)»


def _bare(text: str) -> str:
    return "".join(one for one in plain(text) if one.isalnum())


def _words_of(section: dict[str, Any]) -> str:
    return _bare("".join(line["text"] for line in section["lines"]))


def _named_by(sections: list[dict[str, Any]], index: int) -> dict[str, Any] | None:
    """The section written out before this one that it only names («Leloa») or begins («Araban bagare...»)."""
    section = sections[index]
    before = range(index - 1, -1, -1)
    if not section["lines"]:
        if section["kind"] != "chorus":
            return None
        return next(
            (
                sections[i]
                for i in before
                if sections[i]["kind"] == "chorus" and sections[i]["lines"] and not _named_by(sections, i)
            ),
            None,
        )
    start = _words_of(section)
    if len(section["lines"]) > 1 or not start or not _SHORT.search(section["lines"][0]["text"]):
        return None
    return next(
        (sections[i] for i in before if len(sections[i]["lines"]) > 1 and _words_of(sections[i]).startswith(start)),
        None,
    )


# A «(bis)»: the sheet does not say how many lines it takes. A long one is sung again alone; a short one is half of
# what is sung, and comes with the one before it. Whoever plays may say otherwise.
_LONG = 10  # syllables
_VOWELS = re.compile(r"[aeiouáéíóúàèìòùäëïöüâêîôûy]+", re.I)


def _settled(chords: list[dict[str, Any]], length: int) -> list[dict[str, Any]]:
    return [
        {
            **{name: value for name, value in chord.items() if name not in ("doubt", "alt")},
            "at": min(chord["at"], length),
        }
        for chord in chords
    ]


def _open_lines(lines: list[dict[str, Any]], every: bool) -> list[dict[str, Any]]:
    """The lines with every «(bis)» written out, or only those whose second time has other chords."""
    out: list[dict[str, Any]] = []
    most = 0  # the lines since the last one with a «(bis)», this one too
    for index, line in enumerate(lines):
        plain_line, again = sung_again(line)
        times = 0 if not again else 2 if again == "bis" else int(again[1:])
        most += 1
        if not plain_line["text"] or times < 2:
            out.append(line)
            most = 0 if again else most
            continue
        alone = most == 1 or not lines[index - 1]["text"] or len(_VOWELS.findall(plain_line["text"])) >= _LONG
        rep = line.get("rep") or []
        count, rest = divmod(len(rep), times - 1)
        if rest or not 0 < count <= most:
            count, rep = 1 if alone else 2, []
        most = 0
        more = []
        for i in range(count * (times - 1)):
            source, _ = sung_again(lines[index - count + 1 + i % count])
            chords = _settled(rep[i] if rep else source["chords"], len(source["text"]))
            box = {"box": source["box"]} if "box" in source else {}
            more.append({"text": source["text"], "chords": chords, **box})
        first = [_settled(one["chords"], MAX_TEXT) for one in (sung_again(one)[0] for one in lines[: index + 1])]
        if every or any(one["chords"] != first[index - count + 1 + i % count] for i, one in enumerate(more)):
            out += [{name: value for name, value in plain_line.items() if name != "rep"}, *more]
        else:
            out.append(line)
    return out


def _same_words(source: dict[str, Any], target: dict[str, Any]) -> list[dict[str, Any]] | None:
    """The chords of a line over another with the same words, or all but one of them; None if they are others."""
    a, b = (list(re.finditer(r"\S+", line["text"])) for line in (source, target))
    if len(a) != len(b):
        return None
    if sum(_bare(one[0]) != _bare(other[0]) for one, other in zip(a, b, strict=True)) > (len(a) > 1):
        return None
    chords = []
    for chord in source["chords"]:
        i = max((n for n, word in enumerate(a) if word.start() <= chord["at"]), default=-1)
        if i < 0:
            at = 0
        elif chord["at"] >= len(source["text"]):
            at = len(target["text"])
        else:
            at = b[i].start() + min(chord["at"] - a[i].start(), len(b[i][0]))
        chords.append({**chord, "at": at})
    return _settled(chords, len(target["text"]))


def _sounds(section: dict[str, Any]) -> bool:
    return any(line["chords"] for line in section["lines"])


def unfolded(song: dict[str, Any], every: bool = True) -> dict[str, Any]:
    """The song as whoever plays reads it, from top to bottom: every part or line that comes again is written out
    where it is sung, with its chords. Without `every`, a «(bis)» with the same chords stays as it is."""
    sections = []
    for index, section in enumerate(song["sections"]):
        whole = _named_by(song["sections"], index) or section
        sections.append({**section, "lines": _open_lines(whole["lines"], every)})
    for index, section in enumerate(sections):
        if not section["lines"] or _sounds(section):
            continue
        for one in reversed(sections[:index]):
            if len(one["lines"]) != len(section["lines"]) or not _sounds(one):
                continue
            placed = [_same_words(line, mine) for line, mine in zip(one["lines"], section["lines"], strict=True)]
            if None not in placed:
                lines = [{**line, "chords": over} for line, over in zip(section["lines"], placed, strict=True)]
                sections[index] = {**section, "lines": lines}
                break
    return {**song, "sections": sections}


def folded(song: dict[str, Any]) -> dict[str, Any]:
    """The song with what comes again only named, each chorus written out once. One with other words or other chords
    stays."""
    seen: list[tuple[str, list[str]]] = []
    sections = []
    for index, section in enumerate(unfolded(song, every=False)["sections"]):
        kept = song["sections"][index]
        if section["kind"] != "chorus" and _named_by(song["sections"], index):
            section = {**kept, "lines": [{**line, "chords": []} for line in kept["lines"]]}  # «Araban bagare...»
        elif section["kind"] == "chorus" and section["lines"]:
            this = (_words_of(section), [chord["name"] for line in section["lines"] for chord in line["chords"]])
            if this in seen:
                section = {**section, "lines": []}
            else:
                seen.append(this)
        sections.append(section)
    return {**song, "sections": sections}


def inline_line(text: Any) -> dict[str, Any]:
    """ "[C|Am]Noche de [G?Gm]paz" as a line with its chords. After the reader's «?» comes what else it may say, and
    after a bar the other chord that can be played there; with nothing before the bar, it is in that version only."""
    plain, chords, last = "", [], 0
    source = _letters(text)  # before anything is counted
    for match in re.finditer(r"\[([^\[\]]{1,60})\]", source):
        first, _, other = (piece.strip() for piece in match[1].partition("|"))
        mine = not first and bool(other)
        name, doubt, alt = (piece.strip() for piece in (other if mine else first).partition("?"))
        plain += source[last : match.start()]
        last = match.end()
        if name:
            chord = {"at": len(plain), "name": name, **({"doubt": True, "alt": alt} if doubt else {})}
            chords.append({**chord, **({"mine": True} if mine else {"or": other.strip("?")})})
    return clean_line({"text": plain + source[last:], "chords": chords})


_HEADING = re.compile(
    r"\W*(?:(estribillo|coro|chorus|refr[aá]n|refrain|leloa|errepika|tornada)|(puente|bridge|zubia)|(intro\w*|sarrera)"
    r"|(final|outro|coda|amaiera)|(?:estrofa|verso|verse|ahapaldia|strofa)\s*\d*)\s*\d*\W*",
    re.I,
)


def _heading(line: str) -> str | None:
    match = _HEADING.fullmatch(line.strip())
    if not match:
        return None
    return next((kind for kind, group in zip(KINDS[1:], match.groups(), strict=True) if group), "verse")


def _chord_row(line: str, likely: bool = False) -> list[tuple[int, str]] | None:
    """The chords of a line that only has chords, each with its column; None when it has words. One alone that is a
    word too («Sol», «La») is a chord where one is `likely`: with words under it, or after others."""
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
    if len(said) == 1 and said[0].lower() in (*_LATIN, "a", "e"):
        return tokens if said[0][0].isupper() and likely else None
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
            # A chorus only named, once it has been written, says «sing it again»: what comes next is another part.
            named = (
                current is not None
                and current["kind"] == "chorus"
                and any(one["kind"] == "chorus" and one["lines"] for one in sections)
            )
            if current is not None and (current["lines"] or named):
                current = None
            continue
        if (kind := _heading(line)) is not None:
            flush()
            current = {"kind": kind, "lines": []}
            sections.append(current)
            continue
        likely = any(written[number + 1 : number + 2]) or any(
            one["chords"] for part in sections for one in part["lines"]
        )
        if (row := _chord_row(line, likely)) is not None:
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
