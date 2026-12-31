"""A song nobody has here, looked for outside (songs/finder.py)."""

import pytest
from atalaya_server.songs import finder

WORDS = "Hegoak ebaki banizkio\nnerea izango zen\n\nBainan honela\nez zen gehiago txoria izango\n\nBainan honela\nEz zen gehiago, txoria izango!"


def record(title, artist, text=WORDS, **more):
    return {"trackName": title, "artistName": artist, "plainLyrics": text, **more}


def test_with_the_whole_title_nobody_else_is_asked():
    found = [record("Txoria txori (Zuzenean)", "Mikel Laboa"), record("Txoria", "Beste bat")]
    assert finder.pick(found, [], "txoria txori")["title"] == "Txoria txori"
    assert finder.pick(found, [], "Laboa txoria TXORI")["author"] == "Mikel Laboa"
    assert finder.pick(found, [], "hegoak ebaki") is None  # its words: the AI knows whose they are
    assert finder.pick([record("Lau teilatu gainean", "X")], [], "lau teilatu") is None
    assert finder.pick([record("Txoria txori", "X", "la")], [], "txoria txori") is None
    assert finder.pick([record("Txoria txori", "X", instrumental=True)], [], "txoria txori") is None


def test_the_likeliest_song_wins_and_then_the_words_most_agree_on():
    other = WORDS.replace("nerea", "nirea")
    found = [
        record("Txoria txori", "Joan Baez", other),
        record("Txoria txori", "Mikel Laboa"),
        record("Txoria txori", "Mikel Laboa"),
        record("Hegoak", "Beste bat", other),
    ]
    best = finder.pick(found, [("Txoria txori", "Mikel Laboa"), ("Hegoak", "")], "hegoak ebaki")
    assert best["author"] == "Mikel Laboa" and "nerea" in best["text"]
    assert finder.pick(found, [("Ikusi mendizaleak", "")], "x") is None
    assert finder.pick([record("LAU TEILATU", "ITOIZ")], [], "lau teilatu")["title"] == "Lau teilatu"


def test_what_comes_again_is_the_chorus():
    parts = finder._song({"title": "Txoria txori", "author": "Mikel Laboa", "text": WORDS})["sections"]
    assert [part["kind"] for part in parts] == ["verse", "chorus", "chorus"]


def test_to_choose_one_each_singer_comes_once_and_what_only_shares_a_word_does_not():
    other = "Beste hitz batzuk dira hemen\nkantu honek ez du zerikusirik\n\nInola ere ez, lagun maitea"
    found = [
        record("07 - TXORIA TXORI", "MIKEL LABOA"),
        record("Txoria txori (Zuzenean)", "Mikel Laboa"),
        record("Txoria Txori", "Joan Baez", WORDS.upper()),  # the same words: one is enough
        record("Txoria Txori", "Etsaiak", other),
        record("Nire txoria", "Beste bat", other + " bai"),
        record("Txoria txori", "Isila", instrumental=True),
    ]
    told = finder.several(found, "txoria txori")
    assert [(one["title"], one["author"]) for one in told] == [
        ("Txoria txori", "Mikel laboa"),
        ("Txoria Txori", "Etsaiak"),
    ]
    assert finder.several([record("Boga", "Kodes")], "boga boga") == []
    assert finder.several(found, "hegoak ebaki") == []  # nobody's title: the model knows whose words they are
    assert finder.several(found, "hegoak ebaki", [("Txoria txori", "Etsaiak")])[0]["author"] == "Etsaiak"


async def test_a_library_that_does_not_answer_is_not_one_without_the_song(monkeypatch):
    async def silent(*_args, **_query):
        return None

    monkeypatch.setattr(finder, "_library", silent)
    with pytest.raises(finder.SilentError):
        await finder.offered(None, "txoria txori")
