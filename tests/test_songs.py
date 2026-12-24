"""The songbook: chords stay on their letters from the photo to the paper, and its link lasts a day and shows nothing else."""

import asyncio
import datetime
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from atalaya_server import songs
from atalaya_server.ai import AssistantError
from atalaya_server.songs import covers, pdf, reader
from atalaya_server.songs.demo import demo_songs
from atalaya_server.songs.music import clean_song, from_text, inline_line, read_chord, show_chord
from atalaya_server.songs.store import BOOK, SHARE_SECONDS, Songs
from atalaya_server.viewer import Viewer
from PIL import Image

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"
EXAMPLES = json.loads((Path(__file__).parent / "data" / "chords.json").read_text())
SHEET = {
    "title": "La vaca del portal",
    "author": "",
    "capo": 2,
    "notation": "latin",
    "sections": [
        {"kind": "verse", "lines": ["La [D]vaca del portal [A7]tiene frío,", "[G?]muu"]},
        {"kind": "chorus", "lines": []},
    ],
    "doubts": ["El último acorde se lee mal."],
}


@pytest.mark.parametrize("written, name", EXAMPLES["read"])
def test_chords_are_read_as_people_write_them(written, name):
    assert read_chord(written) == name


@pytest.mark.parametrize("name, notation, steps, shown", EXAMPLES["show"])
def test_chords_are_shown_in_both_notations(name, notation, steps, shown):
    assert show_chord(name, notation, steps) == shown


def test_what_the_model_answers_becomes_positions():
    assert inline_line("La [D]vaca[Em?]") == {
        "text": "La vaca",
        "chords": [{"at": 3, "name": "D"}, {"at": 7, "name": "Em", "doubt": True}],
    }
    (found,) = reader.songs_from({"songs": [SHEET, {"title": "nothing on it", "sections": []}]})
    assert found["song"]["capo"] == 2 and found["doubts"] == SHEET["doubts"]
    assert found["song"]["sections"][1] == {"kind": "chorus", "lines": []}
    assert reader.songs_from({"songs": "nonsense"}) == [] == reader.songs_from(None)


def test_pasted_text_keeps_the_chords_over_their_letters():
    verse, chorus = from_text("Do              Sol7\nNoche de paz, noche de amor\n\nEstribillo\n[Fa]Duerme [Do]ya")
    line = verse["lines"][0]
    assert [(chord["at"], chord["name"]) for chord in line["chords"]] == [(0, "C"), (16, "G7")]
    assert chorus["kind"] == "chorus" and chorus["lines"][0]["text"] == "Duerme ya"
    assert [chord["name"] for chord in chorus["lines"][0]["chords"]] == ["F", "C"]


def test_rows_of_chords_are_told_from_words():
    def names(text):
        return [[chord["name"] for chord in line["chords"]] for part in from_text(text) for line in part["lines"]]

    assert names("La m      Sol 7   Si b\nNoche de paz, noche de amor") == [["Am", "G7", "Bb"]]
    assert names("La la la\nla la la") == [[], []]
    assert names("Mi\nNoche de paz") == [["E"]] and names("la\nNoche de paz") == [[], []]
    assert names("Fa # m   Do\nNoche de paz") == [["F#m", "C"]]


def test_a_doubt_keeps_what_else_it_may_be_and_letters_are_counted_as_kept():
    line = inline_line("[Am?A]Noche de [Sol?]paz")
    assert line["chords"] == [
        {"at": 0, "name": "Am", "doubt": True, "alt": "A"},
        {"at": 9, "name": "G", "doubt": True},
    ]
    assert inline_line("Cafe\u0301 \U0001f384[C]con")["chords"][0]["at"] == 5


def test_what_comes_from_a_browser_is_made_to_fit():
    song = clean_song(
        {
            "title": "x" * 999,
            "capo": "7000",
            "sections": [
                {
                    "kind": "<b>",
                    "lines": [{"text": "hola", "chords": [{"at": 99, "name": "C"}, {"at": -4, "name": "G"}]}],
                }
            ],
        }
    )
    assert len(song["title"]) <= 120 and 0 <= song["capo"] <= 12
    assert song["sections"][0]["kind"] == "verse"
    assert all(0 <= chord["at"] <= 4 for chord in song["sections"][0]["lines"][0]["chords"])


# ---- the paper ------------------------------------------------------------------------------------


@pytest.mark.parametrize("color", [True, False])
@pytest.mark.parametrize("art", covers.NAMES)
def test_every_cover_fits_any_title(art, color):
    for layout in ("one", "four"):
        width, height, *_ = pdf._PANELS[layout]
        for title in ("Kantutegia", "Cancionero de Navidad de la familia al completo, con primos y vecinos incluidos"):
            ops = pdf.cover(title, "Gabonak 2026", layout, art, color)
            written = [op for op in ops if op[0] == "text"]
            assert " ".join(op[-1] for op in written) == f"{title} Gabonak 2026"
            for _, face, size, _, x, y, text in written:
                assert x > 0 and x + pdf.wide(face, size, text) < width and size < y < height
    for name in covers.ARTS:
        assert covers.picture(name, color).exists()
        assert covers.picture(name, color).with_name(f"{name}-screen.webp").exists()
    assert (covers.FOLDER / f"{art}{'' if color else '-ink'}-small.webp").exists()


@pytest.mark.parametrize("chords", [True, False])
@pytest.mark.parametrize("layout", pdf.LAYOUTS)
def test_every_layout_prints_every_song(layout, chords):
    book = {**BOOK, "layout": layout, "chords": chords}
    made = pdf.book_pdf(demo_songs(), book)
    assert made.startswith(b"%PDF")
    # Cover, index and three songs; in the compact one the songs go one after another.
    sides = {"one": 5, "two": 3, "four": 2, "booklet": 4}
    assert songs.count_pages(made) == sides.get(layout, songs.count_pages(made)) >= 2


def test_a_booklet_reads_in_order_once_folded():
    assert pdf.booklet_order(8) == [(7, 0), (1, 6), (5, 2), (3, 4)]
    assert pdf.booklet_order(5) == [(None, 0), (1, None), (None, 2), (3, 4)]


def test_a_chord_is_printed_over_its_letter():
    how = pdf.Setting(chords=True, notation="latin", look=pdf.LOOKS["navidad"])
    line = {"text": "Noche de paz", "chords": [{"at": 0, "name": "C"}, {"at": 9, "name": "G7"}]}
    (row,) = pdf.set_line(line, 500, 12, how)
    texts = {op[-1]: op for op in row.ops if op[0] == "text"}
    start = pdf.wide("text", 12, "Noche de ")
    placed = [value for value in texts["Sol7"] if isinstance(value, (int, float))]
    assert any(abs(value - start) < 1 for value in placed), texts


# ---- the server -----------------------------------------------------------------------------------


def photo() -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (60, 80), "white").save(out, "JPEG")
    return out.getvalue()


@pytest.fixture
async def api(aiohttp_client, tmp_path, monkeypatch):
    monkeypatch.setattr(songs, "_viewer", AsyncMock(return_value=Viewer(person="person.somebody")))
    (tmp_path / "photos").mkdir()
    assistant = SimpleNamespace(
        enabled=True, model="big", budget=Mock(), structured=AsyncMock(return_value={"songs": [SHEET]})
    )
    app = web.Application()
    store = songs.setup(app, tmp_path, assistant, lambda: ZoneInfo("Europe/Madrid"), WEB)
    client = await aiohttp_client(app)
    headers = {"Origin": str(client.make_url("/")).rstrip("/")}

    async def call(method, path, status=200, **body):
        data = body.pop("data", None)
        sent = {"data": data} if data else {"json": body} if method != "GET" else {}
        response = await client.request(method, path, headers=headers, **sent)
        assert response.status == status, await response.text()
        return await response.json() if "json" in response.content_type else await response.read()

    return SimpleNamespace(call=call, store=store, assistant=assistant, client=client, folder=tmp_path)


async def settled(api):
    for _ in range(200):
        state = await api.call("GET", "/api/songs")
        if not any(song.get("pending") for song in state["songs"]):
            return state
        await asyncio.sleep(0.01)
    raise AssertionError("still reading")


async def test_a_photo_becomes_a_song_of_the_book(api):
    name = (await api.call("POST", "/api/songs/photos", data=photo()))["photo"]
    made = await api.call("POST", "/api/songs/read", photos=[name])
    assert made["songs"][0]["pending"]
    state = await settled(api)
    song = state["songs"][0]
    assert song["title"] == "La vaca del portal" and song["doubts"] and state["book"]["songs"] == [song["id"]]
    assert song["sections"][0]["lines"][1]["chords"] == [{"at": 0, "name": "G", "doubt": True}]
    assert api.assistant.structured.await_args.kwargs["model"] == reader.MODEL
    assert Songs(api.folder).songs == state["songs"]  # it outlives the server

    await api.call("DELETE", f"/api/songs/{song['id']}")
    assert not list((api.folder / "photos").iterdir())


async def test_a_sheet_with_two_songs_and_one_that_cannot_be_read(api):
    api.assistant.structured.return_value = {"songs": [SHEET, {**SHEET, "title": "Otra"}]}
    name = (await api.call("POST", "/api/songs/photos", data=photo()))["photo"]
    await api.call("POST", "/api/songs/read", photos=[name])
    state = await settled(api)
    assert [song["title"] for song in state["songs"]] == ["La vaca del portal", "Otra"]
    await api.call("DELETE", f"/api/songs/{state['songs'][0]['id']}")
    assert (api.folder / "photos" / name).exists()  # the other song still shows it

    api.assistant.structured.side_effect = AssistantError("no")
    await api.call("POST", f"/api/songs/{state['songs'][1]['id']}/read")
    (song,) = (await settled(api))["songs"]
    assert song["failed"] and song["title"] == "Otra" and song["sections"]  # what was there stays

    await api.call("POST", "/api/songs/read", 400, photos=["../../songs.json"])
    await api.call("POST", "/api/songs/photos", 400, data=b"not a picture")


async def test_a_sheet_photographed_sideways_is_kept_upright(api):
    out = io.BytesIO()
    sheet = Image.new("RGB", (80, 60), "white")
    sheet.paste("black", (0, 0, 10, 10))
    sheet.save(out, "JPEG")
    line = {"text": "[C]Noche", "photo": 0, "box": [100, 200, 150, 700]}
    api.assistant.structured.return_value = {
        "turns": [90],
        "songs": [{**SHEET, "sections": [{"kind": "verse", "lines": [line]}]}],
    }
    name = (await api.call("POST", "/api/songs/photos", data=out.getvalue()))["photo"]
    await api.call("POST", "/api/songs/read", photos=[name])
    (song,) = (await settled(api))["songs"]
    (kept,) = song["photos"]
    assert kept != name and not (api.folder / "photos" / name).exists()
    with Image.open(api.folder / "photos" / kept) as upright:
        assert upright.size == (60, 80) and upright.getpixel((55, 5))[0] < 90  # its corner went to the right
    assert song["sections"][0]["lines"][0]["box"] == [0, 300, 100, 800, 150]
    assert (await api.call("GET", f"/api/songs/photos/{kept}?small")).startswith(b"\xff\xd8")


async def test_a_sheet_read_again_changes_only_its_song(api):
    def sheet(*titles):
        return {"songs": [{**SHEET, "title": title} for title in titles]}

    async def again(song):
        await api.call("POST", f"/api/songs/{song['id']}/read")
        return (await settled(api))["songs"]

    api.assistant.structured.side_effect = AssistantError("no")
    name = (await api.call("POST", "/api/songs/photos", data=photo()))["photo"]
    await api.call("POST", "/api/songs/read", photos=[name])
    (failed,) = (await settled(api))["songs"]
    api.assistant.structured.side_effect = None
    api.assistant.structured.return_value = sheet("Olentzero", "Hator hator")
    one, two = await again(failed)  # the first reading failed: now both songs come
    assert [one["title"], two["title"]] == ["Olentzero", "Hator hator"]

    api.assistant.structured.return_value = sheet("OLENTZERO.", "Hator, hator!")
    assert [song["title"] for song in await again(two)] == ["Olentzero", "Hator, hator!"]
    api.assistant.structured.return_value = sheet("Olentzero", "Hator mutil")
    assert [song["title"] for song in await again(two)] == ["Olentzero", "Hator mutil"]  # by its place on the sheet
    api.assistant.structured.return_value = sheet("Olentzero")
    one, two = await again(two)
    assert two["title"] == "Hator mutil" and two["failed"] and two["sections"]  # never the other one


async def test_an_account_without_the_best_model_reads_with_the_usual_one(api):
    async def structured(*_args, model, **_how):
        if model == reader.MODEL:
            raise AssistantError("OpenAI: The model `x` does not exist or you do not have access to it.")
        return {"songs": [SHEET]}

    api.assistant.structured = structured
    name = (await api.call("POST", "/api/songs/photos", data=photo()))["photo"]
    await api.call("POST", "/api/songs/read", photos=[name])
    assert (await settled(api))["songs"][0]["title"] == "La vaca del portal"


async def test_the_book_changes_one_thing_at_a_time(api):
    a, b, c = [(await api.call("POST", "/api/songs", title=title, text="La"))["id"] for title in "ABC"]

    async def change(**what):
        return (await api.call("PUT", "/api/songs/book", **what))["book"]["songs"]

    assert await change(order=[c, a]) == [c, a, b]  # one that the page did not know of stays
    assert await change(drop=a) == [c, b]
    assert await change(add=[a, "bogus", b]) == [c, b, a]


async def test_two_editors_do_not_overwrite_each_other(api):
    made = await api.call("POST", "/api/songs", title="Nana", text="[Do]Duerme")
    path, song = f"/api/songs/{made['id']}", made["songs"][0]
    saved = await api.call("PUT", path, rev=song["rev"], song={**song, "title": "Nana nueva"})
    refused = await api.call("PUT", path, 409, rev=song["rev"], song={**song, "title": "Vieja"})
    assert refused["stale"] and refused["song"]["title"] == "Nana nueva" and refused["song"]["rev"] == saved["rev"]
    await api.call("PUT", path, rev=saved["rev"], song=song, save="abc")
    refused = await api.call("PUT", path, 409, rev=saved["rev"], song=song, save="abd")
    assert refused["song"]["save"] == "abc"  # the editor whose answer got lost knows it was its own


async def test_the_book_is_printed_as_chosen(api):
    ids = [(await api.call("POST", "/api/songs", title=title, text="[Do]La la"))["id"] for title in "ABC"]
    state = await api.call(
        "PUT", "/api/songs/book", songs=[ids[2], "bogus", ids[0]], layout="one", style="x", index=False
    )
    assert state["book"]["songs"] == [ids[2], ids[0]] and state["book"]["style"] == "navidad"
    first = await api.call("GET", "/api/songs/book")
    assert first["pages"] == 3
    assert (await api.call("GET", "/api/songs/book.pdf")).startswith(b"%PDF")
    await api.call("PUT", "/api/songs/book", chords=False)
    assert (await api.call("GET", "/api/songs/book"))["key"] != first["key"]
    await api.call("PUT", "/api/songs/book", songs=[])
    await api.call("GET", "/api/songs/book.pdf", 409)


async def test_the_subtitle_follows_the_year_until_somebody_writes_one(api):
    def on(year, month):
        return lambda: datetime.datetime(year, month, 5, 12).timestamp()

    async def subtitle(**change):
        return (await api.call("PUT", "/api/songs/book", **change))["book"]["subtitle"]

    api.store.clock = on(2026, 12)
    assert (await api.call("GET", "/api/songs"))["book"]["title"] == "Kantutegia"
    assert await subtitle() == "Gabonak 2026"
    api.store.clock = on(2027, 1)
    assert await subtitle() == "Gabonak 2026"  # the same Christmas
    assert await subtitle(subtitle="Gabonak 2026") == "Gabonak 2026"  # left as it was, it still follows the year
    api.store.clock = on(2027, 12)
    assert await subtitle() == "Gabonak 2027"
    assert await subtitle(subtitle="En casa de la abuela") == "En casa de la abuela"
    assert await subtitle(subtitle="") == "" == Songs(api.folder).current()["subtitle"]


async def test_the_link_shows_the_songs_for_a_day_and_nothing_else(api):
    now = [1_800_000_000.0]
    api.store.clock = lambda: now[0]
    made = await api.call("POST", "/api/songs", title="Nana", text="[Do]Duerme ya")
    hidden = await api.call("POST", "/api/songs", title="Secreta", text="Fuera del libro")
    await api.call("PUT", "/api/songs/book", songs=[made["id"]])
    share = (await api.call("POST", "/api/songs/share", open=True, chords=True))["share"]
    assert share["end"] - now[0] == SHARE_SECONDS == 86_400
    page, token = share["url"].split("#")
    assert page.endswith("/cancionero") and len(token) >= 32

    book = await api.call("POST", "/api/songbook", token=token)
    assert [set(song) for song in book["songs"]] == [{"id", "title", "author", "capo", "sections"}]
    assert "Secreta" not in json.dumps(book) and hidden["id"] not in json.dumps(book)
    assert book["songs"][0]["sections"][0]["lines"] == [{"text": "Duerme ya", "chords": [{"at": 0, "name": "C"}]}]
    await api.call("POST", "/api/songbook", 410, token=token[:-1])
    await api.call("POST", "/api/songbook", 410, token="")
    assert (await api.call("GET", "/api/songs/share.pdf")).startswith(b"%PDF")

    # A new one ends the one before, and the words alone carry no chords.
    newer = (await api.call("POST", "/api/songs/share", open=True, chords=False))["share"]["url"].split("#")[1]
    await api.call("POST", "/api/songbook", 410, token=token)
    assert '"chords": [{' not in json.dumps(await api.call("POST", "/api/songbook", token=newer))

    now[0] += SHARE_SECONDS - 1
    await api.call("POST", "/api/songbook", token=newer)
    now[0] += 1
    await api.call("POST", "/api/songbook", 410, token=newer)
    assert (await api.call("GET", "/api/songs"))["share"] is None


async def test_only_the_household_opens_the_link(api, monkeypatch):
    await api.call("POST", "/api/songs", title="Nana", text="Duerme")
    monkeypatch.setattr(songs, "_viewer", AsyncMock(return_value=Viewer()))
    await api.call("POST", "/api/songs/share", 403, open=True)
    response = await api.client.post("/api/songs", json={"title": "x"}, headers={"Origin": "https://elsewhere.test"})
    assert response.status == 403
