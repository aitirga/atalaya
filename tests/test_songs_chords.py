"""The songbook: chords written by others are laid over our words without losing ours, and named as in their key."""

import json
import subprocess
from pathlib import Path

import pytest
from atalaya_server.songs import audio, beside, finder, sources
from atalaya_server.songs.music import MAX_LINES, from_text, shift_chord
from atalaya_server.songs.tune import key_of, lay, letters_for, names_of

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web" / "static"
WORDS = """Sarrera
{intro}

{a}Sagarra lorean dago {b}etxe aurrean
{c}Txoriak kantari datoz {a}goizean goiz

Leloa
{b}Goazen lagunok mendira {c}eguzkia bila
{b}Goazen lagunok mendira {a}kantatzera"""


def sheet(**chords):
    text = WORDS.format(
        **{name: f"[{chord}]" for name, chord in chords.items() if name != "intro"}, intro=chords["intro"]
    )
    return {"title": "T", "author": "", "sections": from_text(text)}


OURS = sheet(intro="D  G  A7", a="D", b="G", c="A7")


def intro(song):
    return [chord["name"] for chord in song["sections"][0]["lines"][0]["chords"]]


def test_what_is_played_and_not_sung_stays_with_the_chords_of_others():
    put = lay(OURS, sheet(intro="C", a="D", b="Em", c="A"))
    assert [part["kind"] for part in put["sections"]] == ["intro", "verse", "chorus"] and intro(put) == ["D", "G", "A7"]
    higher = lay(OURS, sheet(intro="C", a="E", b="A", c="B7"))
    assert intro(higher) == ["E", "A", "B7"], "in the tone of the rest"
    assert lay(OURS, {"sections": from_text("[C]Another thing [G]altogether\n[F]nothing like [C]it")}) is None


def test_the_same_chords_have_nothing_to_say_to_each_other():
    told = beside.compare(OURS, lay(OURS, OURS)["sections"])
    assert told["same"] == 1.0 and told["seen"] and not told["tips"]


def test_a_chord_keeps_the_name_it_has_in_its_key():
    letters = letters_for("D", 2)
    assert [shift_chord(name, 2, letters) for name in ("D", "F#m", "G", "A7", "D/F#")] == [
        "E",
        "G#m",
        "A",
        "B7",
        "E/G#",
    ]
    letters = letters_for("C", 5)
    assert [shift_chord(name, 5, letters) for name in ("C", "F", "G7", "Dm", "C/E")] == ["F", "Bb", "C7", "Gm", "F/A"]
    found = sources.pasted("Cejilla 2\n\n[D]Sagarra lo[F#m]rean dago\n[G]etxe au[A7]rrean [D]dago")
    assert names_of(found["song"]) == ["E", "G#m", "A", "B7", "E"]


def test_the_screens_and_the_server_move_chords_alike():
    names = ["C", "C#m7", "Db", "Ebmaj7", "F#m7b5", "Gb", "G#dim", "Ab/C", "D/F#", "Bb7/D", "A7/C#", "Em/B", "F#/A#"]
    cases = [[name, steps, letters] for name in names for steps in range(-6, 7) for letters in (None, *range(-3, 7))]
    script = (
        f"const {{ shiftChord }} = await import('{(WEB / 'songbook' / 'model.js').as_uri()}');"
        "let text = ''; for await (const piece of process.stdin) text += piece;"
        "console.log(JSON.stringify(JSON.parse(text).map((one) => shiftChord(...one))));"
    )
    done = subprocess.run(  # noqa: S603
        ["node", "--input-type=module", "-e", script],  # noqa: S607
        input=json.dumps(cases), capture_output=True, text=True, timeout=30, check=True,
    )  # fmt: skip
    theirs = json.loads(done.stdout)
    assert [(case, shift_chord(*case)) for case in cases] == list(zip(cases, theirs, strict=True))


@pytest.mark.parametrize(
    ("said", "fret"),
    [
        ("Cejilla 2", 2), ("Capo: 3rd fret", 3), ("cejilla en el traste 5", 5), ("Capo 2\nAcordes: C G", 2),
        ("Sin cejilla. 3 acordes", 0), ("No capo - 4/4", 0), ("Capo: no. 4 acordes", 0), ("Cejilla 15", 0), ("nada", 0),
    ],
)  # fmt: skip
def test_the_capo_of_a_sheet(said, fret):
    assert sources._capo(said) == fret


def test_a_chorus_only_named_is_not_the_verse_that_follows():
    kinds = lambda text: [(part["kind"], len(part["lines"])) for part in from_text(text)]  # noqa: E731
    assert kinds("Leloa\nLa la\n\nUna\n\nLeloa\n\nDos\nTres") == [
        ("chorus", 1),
        ("verse", 1),
        ("chorus", 0),
        ("verse", 2),
    ]
    assert kinds("Una\n\nRefrain\n\nLa la\nLa") == [("verse", 1), ("chorus", 2)], "the first time its words come after"


async def test_a_very_long_song_keeps_all_its_words():
    lines = [f"Lerroa {n} da" for n in range(180)]
    song = finder._song({"title": "Luzea", "author": "", "text": "\n".join(lines)})
    assert [line["text"] for part in song["sections"] for line in part["lines"]] == lines
    assert all(len(part["lines"]) <= MAX_LINES for part in song["sections"])


def test_an_address_pasted_any_way():
    assert audio.chosen("youtu.be/dQw4w9WgXcQ")["id"] == "dQw4w9WgXcQ"
    assert audio.chosen("www.youtube.com/watch?v=dQw4w9WgXcQ")["id"] == "dQw4w9WgXcQ"
    assert audio.chosen("http://[bad") is None and audio.chosen("hola") is None
    assert audio.chosen("https://ex.org/a/kanta_bat.mp3")["title"] == "kanta bat"


def test_the_key_of_the_example():
    assert key_of(names_of(OURS)) == "D"


def test_a_note_alone_over_the_words_is_a_chord():
    lines = from_text("Sol\nJin bedi gure artila\n   Do\nbertan goxo\nFa\n\nRe\nLa la la\nSi")[0]["lines"]
    assert [(line["text"], [chord["name"] for chord in line["chords"]]) for line in lines] == [
        ("Jin bedi gure artila", ["G"]),
        ("bertan goxo", ["C"]),
        ("", ["F"]),
    ]
    # With no chords anywhere they are words.
    assert from_text("El sol\nsol\nLa la la\nLa")[0]["lines"][1]["text"] == "sol"
    assert [line["text"] for line in from_text("Luna\ny\nSol")[0]["lines"]] == ["Luna", "y", "Sol"]
