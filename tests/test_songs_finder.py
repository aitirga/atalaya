"""A song nobody has here, looked for outside (songs/finder.py)."""

from types import SimpleNamespace
from unittest.mock import AsyncMock

from atalaya_server.ai import AssistantError
from atalaya_server.songs import finder
from atalaya_server.songs.music import from_text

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


def test_chords_that_cannot_be_played_are_told():
    def wrong(text, key="C"):
        return " ".join(finder.troubles({"key": key, "sections": from_text(text)}))

    assert wrong("[C]Noche de paz\n[G7]noche de amor\n\n[C]Duerme") == ""
    assert wrong("[C]Noche de paz\nnoche de amor\n\nDuerme\nya") == "Lines 3 to 4 have no chords."
    assert "same words" in wrong("[C]Noche de paz\n\n[F]Zu\n\n[Am]Noche de paz\n\n[Am]Noche de paz")
    assert "key you gave" in wrong("[C]Noche [F]de [G]paz", key="F#")
    assert wrong("[Am]Noche [E7]de [G]paz [F]ya", key="Am") == ""
    assert "missing" in wrong("[C]Noche", key="")
    assert "one chord, C" in wrong("\n".join(["[C]La"] * 8)) and "no chords at all" in finder.troubles(None)[0]


async def test_the_pianist_is_asked_again_only_if_something_is_wrong():
    song = {"title": "Zu", "author": "", "sections": from_text("Noche de paz\n\nnoche de amor")}

    def told(*lines):
        return {
            "known": True,
            "key": "C",
            "sections": [],
            "lines": [{"line": n, "chords": [{"word": 1, "name": "C"}]} for n in lines],
        }

    async def play(*answers):
        assistant = SimpleNamespace(model="big", structured=AsyncMock(side_effect=answers))
        return await finder.play(assistant, song), assistant.structured

    made, asked = await play(told(1, 2))
    assert not made["rough"] and asked.await_count == 1
    made, asked = await play(told(1), told(1, 2))
    assert not made["rough"] and made["sections"][1]["lines"][0]["chords"]
    assert "Lines 2 to 2 have no chords." in asked.await_args.args[1]
    made, asked = await play(told(1), told(1))  # it is told, and no more is spent on it
    assert made["rough"] and made["known"] and asked.await_count == 2
    made, _ = await play(told(1), AssistantError("no"))
    assert made["rough"] and made["sections"][0]["lines"][0]["chords"]
    made, _ = await play(told(), told())
    assert made is None
