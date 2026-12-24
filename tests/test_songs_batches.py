"""The songs by the songbook they were photographed from (songs/batches.py)."""

import datetime
import io

import pytest
from atalaya_server.songs import batches
from atalaya_server.songs.store import Songs, plain
from PIL import Image

ZONE = datetime.UTC
NOON = int(datetime.datetime(2026, 12, 24, 12, tzinfo=ZONE).timestamp())


def picture(paper, table):
    image = Image.new("RGB", (300, 400), table)
    image.paste(paper, (60, 0, 240, 400))
    kept = io.BytesIO()
    image.save(kept, "JPEG")
    return kept.getvalue()


WHITE, WOOD = picture((235, 235, 238), (220, 220, 225)), picture((215, 205, 235), (90, 70, 50))


def sheets(titles, start, *, photo=WHITE, author="", chords=True, every=20):
    look = batches.look(photo)
    signs = {"look": look, "author": bool(author), "chords": chords}
    return [{"id": f"{t}{start}", "title": t, "came": start + i * every, "signs": signs} for i, t in enumerate(titles)]


def names(songs, marks=None):
    return [[ident[:-10] for ident in one["songs"]] for one in batches.group(songs, marks or {}, ZONE, plain)]


FIRST = ["Agur", "Bagare", "Els Segadors", "Ilargia", "Loretxoa", "Ojalá", "Txikia", "Yo vendo"]
SECOND = ["Aberri", "Ámets", "Baratze", "El rey", "Eperra", "Iturengo", "Urtxintxak"]


def test_another_songbook_shows_by_its_sheets_and_by_going_back_to_the_a():
    first = sheets(FIRST, NOON)
    second = sheets(SECOND, NOON + 160, photo=WOOD, author="Herrikoia", chords=False)
    assert names(first + second) == [FIRST, SECOND]  # sent all at once
    told = batches.group(first + second, {}, ZONE, plain)[1]
    assert told["name"] == "Tanda 2" and told["id"] == second[0]["id"]
    assert told["why"] == [
        "los títulos vuelven a la A",
        "las hojas se ven distintas",
        "ahora con autores",
        "ahora sin acordes",
    ]
    # With one clue alone it is the same one: two sheets of another kind, a coffee, or titles in any order.
    assert names(first) == [FIRST]
    assert names(first + second[:2]) == [FIRST + SECOND[:2]]
    assert names(first + sheets(["Zu", "Zuri", "Zutik", "Zuzen"], NOON + 3600)) == [
        [*FIRST, "Zu", "Zuri", "Zutik", "Zuzen"]
    ]


def test_another_day_is_another_batch_but_not_past_midnight():
    day = 86400
    assert names(sheets(["A"], NOON) + sheets(["B"], NOON + day) + sheets(["C"], NOON + 2 * day)) == [
        ["A"],
        ["B"],
        ["C"],
    ]
    late = NOON + 12 * 3600 - 60
    assert names(sheets(["A", "B"], late, every=90)) == [["A", "B"]]


def test_what_somebody_puts_right_wins():
    songs = sheets(FIRST, NOON) + sheets(SECOND, NOON + 160, photo=WOOD, author="Herrikoia", chords=False)
    marks = {}

    def put(title, **change):
        ident = next(song["id"] for song in songs if song["title"] == title)
        batches.mark(marks, batches.group(songs, marks, ZONE, plain), ident, change)
        return batches.group(songs, marks, ZONE, plain)

    assert [one["name"] for one in put("El rey", name="  Azokako   liburua ")] == ["Tanda 1", "Azokako liburua"]
    moved = put("Eperra", to=songs[0]["id"])
    assert len(moved[0]["songs"]) == 9 and moved[1]["name"] == "Azokako liburua"
    assert len(put("Eperra", to=songs[8]["id"])[1]["songs"]) == 7
    assert len(put("Aberri", to=songs[0]["id"])[1]["songs"]) == 6  # its first one, and it keeps its name
    assert batches.group(songs, marks, ZONE, plain)[1]["name"] == "Azokako liburua"
    split = put("Ilargia", split=True)
    assert [len(one["songs"]) for one in split] == [3, 6, 6] or [len(one["songs"]) for one in split] == [4, 5, 6]
    assert len(put("Ilargia", join=True)) == 2
    assert [one["name"] for one in put("El rey", join=True)] == ["Tanda 1"]
    assert sorted(batches.group(songs, marks, ZONE, plain)[0]["songs"]) == sorted(song["id"] for song in songs)


def test_a_deleted_song_leaves_its_batch_as_it_was(tmp_path):
    kept = Songs(tmp_path, clock=lambda: NOON)
    songs = [kept.add({"title": t, "sections": [{"kind": "verse", "lines": [{"text": t}]}]}) for t in "ABCD"]
    kept.mark_batch(ZONE, songs[2]["id"], {"split": True})
    kept.mark_batch(ZONE, songs[2]["id"], {"name": "Bestea"})
    kept.mark_batch(ZONE, songs[0]["id"], {"to": songs[2]["id"]})
    kept.remove(songs[2])
    found = [
        (one["name"], [kept.find(ident)["title"] for ident in one["songs"]]) for one in Songs(tmp_path).batches(ZONE)
    ]
    assert found == [("Tanda 1", ["B"]), ("Bestea", ["D", "A"])]


@pytest.mark.parametrize("photo", [WHITE, WOOD])
def test_a_look_is_a_few_numbers(photo):
    assert len(batches.look(photo)) == 8 and batches.look(photo) == batches.look(photo)
