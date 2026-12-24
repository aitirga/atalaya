"""The songbook on paper: nothing past the margin, nothing smaller than it has to be, nothing left out."""

import pytest
from atalaya_server.songs import pdf
from atalaya_server.songs.music import from_text
from atalaya_server.songs.store import BOOK

LAYOUTS = ["one", "two", "booklet", "four", "flow"]


def song(text, title="Kanta", author=""):
    return {"title": title, "author": author, "key": "C", "trans": "", "capo": 0, "sections": from_text(text)}


def book(layout, **more):
    return {**BOOK, "subtitle": "", "layout": layout, "cover": False, "index": False, "chords": True, **more}


def written(ops, face=None):
    return [op for op in ops if op[0] == "text" and (face is None or op[1] == face)]


def past(ops, layout):
    width, _, margin, *_ = pdf._PANELS[layout]
    return [op[6] for op in written(ops) if op[4] + pdf.wide(op[1], op[2], op[6]) > width - margin + 2]


@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_chord_wider_than_the_last_word_stays_on_the_paper(layout):
    line = " ".join(["[C]kantatzen"] * 5) + " [Bm7b5]a"
    panels, _ = pdf.book_panels([song("\n".join([line] * 6))], book(layout, notation="latin"))
    assert not [words for ops in panels for words in past(ops, layout)]
    assert sum(op[6] == "Sim7b5" for ops in panels for op in written(ops, "chord")) == 6


def test_a_long_song_uses_its_pages_and_says_which_it_is():
    verse = "\n".join(f"[C]Lerro hau [G7]kantatzen da {i}" for i in range(14))
    panels, _ = pdf.book_panels([song("\n\n".join([verse] * 5), "Luzea")], book("one"))
    assert len(panels) == 2
    sizes = {op[2] for ops in panels for op in written(ops, "text")}
    assert sizes == {max(sizes)} and max(sizes) > 10
    assert any(op[6] == "Luzea" for op in written(panels[1], "italic"))
    words = [op[6] for ops in panels for op in written(ops, "text")]
    assert sum("kantatzen" in one for one in words) == 70, "every line, once"


def test_one_long_title_does_not_make_the_index_small():
    names = [f"Kanta {i}" for i in range(14)]
    for layout in ("one", "booklet"):
        look = pdf.LOOKS["navidad"]
        short = pdf.index_panel([(i + 1, name, i + 3) for i, name in enumerate(names)], layout, look)
        long = [*names[:-1], "Hau da munduko kanturik luzeena eta ez da inoiz amaitzen, " * 2]
        both = pdf.index_panel([(i + 1, name, i + 3) for i, name in enumerate(long)], layout, look)
        assert written(both, "text")[0][2] == written(short, "text")[0][2]
        assert not past(both, layout) and written(both, "text")[-1][6].endswith("…")


def test_the_numbers_of_a_big_index_do_not_touch_the_titles():
    entries = [(i + 1, f"Kanta {i + 1}", i + 3) for i in range(130)]
    ops = pdf.index_panel(entries, "one", pdf.LOOKS["navidad"])
    name = next(op for op in written(ops) if op[6] == "Kanta 120")
    number = min((op for op in written(ops, "label") if op[5] == name[5] and op[6] == "120"), key=lambda op: op[4])
    assert number[4] + pdf.wide("label", number[2], "120") + 1 < name[4]


@pytest.mark.parametrize("layout", LAYOUTS)
def test_a_title_with_no_spaces_is_broken_and_not_lost(layout):
    title = "Donaudampfschifffahrtselektrizitätenhauptbetriebswerkbauunterbeamtengesellschaft" * 2
    panels, _ = pdf.book_panels([song("[C]La", title)], book(layout))
    assert "".join(op[6] for op in written(panels[0], "bold")) == title and not past(panels[0], layout)


def test_the_poster_says_the_whole_title(monkeypatch):
    seen = []
    monkeypatch.setattr(pdf, "paint", lambda _paper, ops, *_: seen.extend(ops))
    title = "Gure etxeko Gabonetako kantutegi handia eta ederra lagun guztiekin batera abesteko gaur gauean"
    pdf.poster_pdf(title, "https://ex.org/#a", "gaur", "soila", True)
    lines = written(seen, "bold")
    assert " ".join(op[6] for op in lines) == title
    assert all(op[4] >= 0 and op[4] + pdf.wide("bold", op[2], op[6]) <= pdf.A4[0] for op in lines)


def test_a_row_of_chords_alone_takes_no_room_for_words():
    how = pdf.Setting(True, "english", False, pdf.LOOKS["navidad"])
    alone, sung = ({"text": text, "chords": [{"at": 0, "name": "C"}]} for text in ("", "La la"))
    assert pdf.set_line(alone, 300, 12, how)[0].height < 0.75 * pdf.set_line(sung, 300, 12, how)[0].height


def test_signs_the_typeface_does_not_have_leave_no_boxes():
    assert pdf._drawn("bold", "Gabon ♥ gaua 🎄") == "Gabon  gaua "
    assert pdf._drawn("text", "La\u2011la\u202fla “ñ” …") == "La-la la “ñ” …"
    assert pdf._drawn("chord", "B♭7 F♯m ø ×") == "Bb7 F#m ø ×"
    # An accent written apart is drawn as one letter.
    assert pdf._drawn("text", "cancio\u0301n") == "canción" and pdf.wide("text", 10, "🎄") == 0
