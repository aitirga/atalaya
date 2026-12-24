"""A song nobody has here, looked for outside (songs/finder.py)."""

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


def test_each_chord_goes_over_its_word():
    lines = ["Hegoak ebaki banizkio", "nerea izango zen", "Bainan honela"]
    told = {
        "key": "Am",
        "sections": [{"first": 1, "kind": "verse"}, {"first": 3, "kind": "chorus"}],
        "lines": [
            {"line": 1, "chords": [{"word": 1, "name": "Am"}, {"word": 3, "name": "E7"}]},
            {"line": 3, "chords": [{"word": 9, "name": "F"}]},
            {"line": 40, "chords": [{"word": 1, "name": "C"}]},
        ],
    }
    made = finder.over(lines, {0}, told)
    assert made["key"] == "Am" and [part["kind"] for part in made["sections"]] == ["verse", "chorus"]
    assert made["sections"][0]["lines"][0]["chords"] == [{"at": 0, "name": "Am"}, {"at": 13, "name": "E7"}]
    assert made["sections"][1]["lines"][0]["chords"] == [{"at": 7, "name": "F"}]  # past the last word: on it
    late = {**told, "sections": [{"first": 3, "kind": "chorus"}]}  # it does not say how it begins
    assert [part["kind"] for part in finder.over(lines, {0, 2}, late)["sections"]] == ["verse", "chorus"]
    assert finder.over(lines, {0}, {**told, "lines": []}) is None


def test_a_song_of_the_house_keeps_its_own_lines():
    song = {
        "title": "Txoria",
        "sections": [
            {"kind": "bridge", "lines": [{"text": "Hegoak ebaki", "chords": [], "box": [0, 1, 2, 3, 4]}]},
            {"kind": "chorus", "lines": []},
            {"kind": "verse", "lines": [{"text": "nerea izango", "chords": []}]},
        ],
    }
    told = {"key": "Am", "sections": [], "lines": [{"line": 2, "chords": [{"word": 2, "name": "E7"}]}]}
    made = finder.onto(song, ["Hegoak ebaki", "nerea izango"], told)
    assert made["key"] == "Am" and made["sections"][:2] == song["sections"][:2]
    assert made["sections"][2]["lines"] == [{"text": "nerea izango", "chords": [{"at": 6, "name": "E7"}]}]
    assert song["sections"][2]["lines"][0]["chords"] == []
    assert finder.onto(song, ["Hegoak ebaki", "nerea izango"], {**told, "lines": []}) is None
