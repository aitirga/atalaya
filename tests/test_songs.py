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
from atalaya_server.assistant_routes import TOOLBOX
from atalaya_server.pc import PCS, PcError
from atalaya_server.songs import covers, live, pdf, reader
from atalaya_server.songs.demo import demo_songs
from atalaya_server.songs.music import as_sung, clean_song, from_text, inline_line, read_chord, show_chord
from atalaya_server.songs.store import BOOK, SHARE_SECONDS, Songs
from atalaya_server.viewer import Viewer
from PIL import Image

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"
EXAMPLES = json.loads((Path(__file__).parent / "data" / "chords.json").read_text())
SHEET = {
    "title": "La vaca del portal",
    "author": "",
    "capo": 2,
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
    how = pdf.Setting(notation="latin")
    line = {"text": "Noche de paz", "chords": [{"at": 0, "name": "C"}, {"at": 9, "name": "G7"}]}
    (row,) = pdf.set_line(line, 500, 12, how)
    texts = {op[-1]: op for op in row.ops if op[0] == "text"}
    start = pdf.wide("text", 12, "Noche de ")
    placed = [value for value in texts["Sol7"] if isinstance(value, (int, float))]
    assert any(abs(value - start) < 1 for value in placed), texts


def test_the_players_own_version_and_the_pianos_transpose_are_read_and_kept_apart():
    sheet = {
        **SHEET,
        "capo": 0,
        "trans": "Trans +2",
        "sections": [
            {"kind": "verse", "lines": ["[C|Am7]Noche de [|G7]paz, [CΔ?C7|F]amor"]},
            {"kind": "bridge", "lines": ["[C][G7b9][C/D]"]},
        ],
    }
    (found,) = reader.songs_from({"songs": [sheet]})
    song = found["song"]
    assert song["trans"] == "Trans +2"
    verse, bridge = song["sections"]
    assert verse["lines"][0]["chords"] == [
        {"at": 0, "name": "C", "or": "Am7"},
        {"at": 9, "name": "G7", "mine": True},
        {"at": 14, "name": "Cmaj7", "doubt": True, "alt": "C7", "or": "F"},
    ]
    assert [chord["name"] for chord in bridge["lines"][0]["chords"]] == ["C", "G7b9", "C/D"]  # as on the sheet
    assert as_sung(verse)["lines"][0]["chords"] == [{"at": 0, "name": "C"}, {"at": 14, "name": "Cmaj7"}]
    assert as_sung(bridge, chords=False) is None

    def printed(**how):
        setting = pdf.Setting(**how)
        rows = pdf.heading(song, 1, 500, 12, setting).rows
        rows += [row for block in pdf.set_sections(song, 500, 12, setting) for row in block.rows]
        return [op[-1] for row in rows for op in row.ops if op[0] == "text"]

    assert {"C (Am7)", "(G7)", "CΔ (F)", "Trans +2"} <= set(printed(mine=True))
    plain = printed()
    assert {"C", "CΔ"} <= set(plain) and not {"(G7)", "Trans +2"} & set(plain)


def test_a_book_kept_before_takes_the_new_defaults_once(tmp_path):
    kept = {"songs": [], "book": {"notation": "latin", "cover_art": "olentzero", "layout": "two"}}
    (tmp_path / "songs.json").write_text(json.dumps(kept))
    store = Songs(tmp_path)
    assert (store.book["notation"], store.book["cover_art"], store.book["layout"]) == ("english", "alaia", "two")
    store.set_book({"notation": "latin"})
    store.save()
    assert Songs(tmp_path).book["notation"] == "latin"


@pytest.mark.parametrize(
    "written, shown",
    [
        *((one, "Trans -2") for one in ("TRANS -2", "Transpose - 2", "Transpo -2", "-2", "Trans: −2", "T-2")),
        ("+5", "Trans +5"),
        ("Trans 3", "Trans 3"),
        ("un tono abajo", "un tono abajo"),
        ("", ""),
    ],
)
def test_the_pianos_transpose_is_always_written_alike(written, shown):
    assert clean_song({"trans": written})["trans"] == shown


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
    people = {f"person.{name.lower()}": {"a": {"friendly_name": f"{name} Etxea"}} for name in ("Somebody", "Other")}
    app[TOOLBOX] = SimpleNamespace(hub=SimpleNamespace(states=people))
    app[PCS] = pcs = SimpleNamespace(
        first=lambda: "pc1", show_page=AsyncMock(), keep_page=AsyncMock(return_value=True), back=AsyncMock()
    )
    store = songs.setup(app, tmp_path, assistant, lambda: ZoneInfo("Europe/Madrid"), WEB)
    client = await aiohttp_client(app)
    headers = {"Origin": str(client.make_url("/")).rstrip("/")}

    async def call(method, path, status=200, **body):
        data = body.pop("data", None)
        sent = {"data": data} if data else {"json": body} if method != "GET" else {}
        response = await client.request(method, path, headers=headers, **sent)
        assert response.status == status, await response.text()
        return await response.json() if "json" in response.content_type else await response.read()

    return SimpleNamespace(call=call, store=store, assistant=assistant, client=client, folder=tmp_path, pcs=pcs)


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
    assert [set(song) for song in book["songs"]] == [{"id", "key", "title", "author", "sections"}]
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


# ---- singing together ------------------------------------------------------------------------------

PHONE, OTHER_PHONE = "a" * 16, "b" * 16


async def singing(api):
    """Three songs, somebody leading, and the link's token."""
    text = "[Do]Una\n\nEstribillo\n[Sol]Dos\n\n[Fa]\n\nTres"
    ids = [(await api.call("POST", "/api/songs", title=title, text=text))["id"] for title in "ABC"]
    await api.call("PUT", "/api/songs/book", songs=ids)
    begun = await api.call("POST", "/api/songs/live", on=True, chords=True)
    assert begun["live"]["mine"] and begun["live"]["by"] == "Somebody" and begun["live"]["song"] is None
    return ids, (await api.call("GET", "/api/songs"))["share"]["url"].split("#")[1]


async def test_the_song_picked_reaches_every_phone_at_once(api):
    ids, token = await singing(api)
    book = await api.call("POST", "/api/songbook", token=token)
    assert book["live"] == {"by": "Somebody", "song": None, "section": None, "steps": 0, "sung": [], "asks": {}}
    waits = [
        asyncio.create_task(
            api.call("POST", "/api/songbook/live", token=token, seen=book["seen"], device=phone, follows=True)
        )
        for phone in (PHONE, OTHER_PHONE)
    ]
    await asyncio.sleep(0.1)
    assert not any(wait.done() for wait in waits)  # nothing new: they are kept waiting
    await api.call("POST", "/api/songs/live", song=ids[1])
    async with asyncio.timeout(1):
        first, second = await asyncio.gather(*waits)
    assert first["live"]["song"] == second["live"]["song"] == ids[1]
    assert first["mark"] == book["mark"]  # the songs are the same: nobody fetches them again
    told = await api.call("POST", "/api/songs/live/watch", seen="")
    assert told["live"]["people"] == 2 and "people" not in first["live"]

    await api.call("POST", "/api/songs/live", steps=2)
    now = await api.call("POST", "/api/songs/live", section=1)
    assert now["live"]["section"] == 1 and now["live"]["steps"] == 2
    moved = await api.call("POST", "/api/songs/live", song=ids[0])
    assert moved["live"]["section"] is None and moved["live"]["steps"] == 0
    assert (await api.call("POST", "/api/songs/live", song=ids[1]))["live"]["steps"] == 2  # each song keeps its tone
    await api.call("POST", "/api/songs/live", 409, song="0" * 12)

    # A song put right reaches them too, and the end of it all.
    song = api.store.find(ids[1])
    await api.call("PUT", f"/api/songs/{ids[1]}", rev=song["rev"], song={**song, "title": "Otra"})
    assert (await api.call("POST", "/api/songbook/live", token=token, seen=""))["mark"] != book["mark"]
    assert (await api.call("POST", "/api/songs/live", on=False))["live"] is None
    assert (await api.call("POST", "/api/songbook", token=token))["live"] is None
    await api.call("POST", "/api/songbook/live", 410, token="x" * 32, seen="")


async def test_a_part_is_marked_by_its_place_in_what_the_guests_are_given(api):
    ids, _ = await singing(api)
    token = (await api.call("POST", "/api/songs/share", open=True, chords=False))["share"]["url"].split("#")[1]
    kinds = [section["lines"][0]["text"] for section in api.store.find(ids[0])["sections"]]
    assert kinds == ["Una", "Dos", "", "Tres"]
    await api.call("POST", "/api/songs/live", song=ids[0])  # whoever led still leads with the new link
    await api.call("POST", "/api/songs/live", section=3)
    book = await api.call("POST", "/api/songbook", token=token)
    assert book["songs"][0]["sections"][book["live"]["section"]]["lines"][0]["text"] == "Tres"
    await api.call("POST", "/api/songs/live", section=2)  # only chords: the words alone do not have it
    assert (await api.call("POST", "/api/songbook", token=token))["live"]["section"] is None
    assert (await api.call("POST", "/api/songs/live", section=9))["live"]["section"] is None


async def test_one_leads_at_a_time_and_only_from_the_house(api, monkeypatch):
    ids, _ = await singing(api)
    monkeypatch.setattr(songs, "_viewer", AsyncMock(return_value=Viewer(person="person.other")))
    refused = await api.client.post(
        "/api/songs/live", json={"song": ids[0]}, headers={"Origin": str(api.client.make_url("/")).rstrip("/")}
    )
    assert refused.status == 403 and "Somebody" in await refused.text()
    taken = await api.call("POST", "/api/songs/live", on=True)
    assert taken["live"]["mine"] and taken["live"]["by"] == "Other"
    monkeypatch.setattr(songs, "_viewer", AsyncMock(return_value=Viewer()))
    await api.call("POST", "/api/songs/live", 403, on=True)
    await api.call("POST", "/api/songs/live/tv", 403, on=True)


async def test_hearts_are_counted_once_a_phone_and_go_when_the_song_is_sung(api):
    now = [1_800_000_000.0]
    api.store.clock = lambda: now[0]
    ids, token = await singing(api)
    for phone in (PHONE, PHONE, OTHER_PHONE, "not a phone"):
        await api.call("POST", "/api/songbook/ask", token=token, device=phone, song=ids[2], on=True)
    await api.call("POST", "/api/songbook/ask", token=token, device=PHONE, song="0" * 12, on=True)
    answer = await api.call("POST", "/api/songbook/ask", token=token, device=PHONE, song=ids[0], on=True)
    assert answer["live"]["asks"] == {ids[2]: 2, ids[0]: 1}
    await api.call("POST", "/api/songbook/ask", token=token, device=PHONE, song=ids[0], on=False)
    await api.call("POST", "/api/songbook/ask", 410, token="x", device=PHONE, song=ids[0], on=True)

    await api.call("POST", "/api/songs/live", song=ids[2])
    now[0] += 10
    passed = (await api.call("POST", "/api/songs/live", song=ids[0]))["live"]
    assert passed["sung"] == [] and passed["asks"] == {ids[2]: 2}  # only passed by
    await api.call("POST", "/api/songs/live", song=ids[2])
    now[0] += 100
    sung = (await api.call("POST", "/api/songs/live", song=None))["live"]
    assert sung["sung"] == [ids[2]] and sung["asks"] == {} and sung["song"] is None
    kept = Songs(api.folder).share["live"]  # a restart in the middle of the party loses nobody
    assert kept["by"] == "person.somebody" and kept["sung"] == [ids[2]]
    assert (await api.call("POST", "/api/songs/live", fresh=True))["live"]["sung"] == []


async def test_the_big_screen_needs_no_token_and_the_pc_puts_it_on_the_tv(api):
    await api.call("POST", "/api/songs", title="Nana", text="[Do]Duerme")
    await api.call("POST", "/api/songs/screen", 410)
    await api.call("POST", "/api/songs/live/tv", 409, on=True)
    await singing(api)
    shown = await api.call("POST", "/api/songs/screen")
    assert shown["qr"].startswith("data:image/svg+xml") and shown["live"]["people"] == 0 and not shown["live"]["chords"]
    assert (await api.call("POST", "/api/songs/live", tv_chords=True))["live"]["tv_chords"]
    assert (await api.call("POST", "/api/songs/screen/live", seen=shown["seen"]))["live"]["chords"]

    awake = asyncio.Event()

    async def wake_up(*_):
        await awake.wait()

    api.pcs.show_page.side_effect = wake_up
    assert (await api.call("POST", "/api/songs/live/tv", on=True))["tv"] == "opening"  # the PC may be asleep
    awake.set()
    await asyncio.sleep(0.05)
    assert api.pcs.show_page.await_args.args[:2] == ("pc1", "/cancionero#tv")  # an address without the token
    assert (await api.call("POST", "/api/songs/live/watch", seen=""))["tv"] == "on"
    assert (await api.call("POST", "/api/songs/live/tv", on=False))["tv"] == ""
    api.pcs.back.assert_awaited_once_with("pc1")
    api.pcs.show_page.side_effect = PcError("asleep")
    await api.call("POST", "/api/songs/live/tv", on=True)
    await asyncio.sleep(0.05)
    assert "PC" in (await api.call("POST", "/api/songs/live/watch", seen=""))["tv"]


async def test_a_phone_that_stops_asking_is_no_longer_here(tmp_path):
    ticks = [0.0]
    party = live.Live(Songs(None), ticks=lambda: ticks[0])
    party.here(PHONE, True, 10)
    party.here(OTHER_PHONE, False, 10)  # it looks at another song
    party.here({"not": "one"}, True, 10)
    assert party.people() == 1
    ticks[0] = 11
    assert party.people() == 0
    waiting = asyncio.create_task(party.wait(party.version(), party.version))
    await asyncio.sleep(0)
    party.close()  # the server stops: nobody holds it back
    async with asyncio.timeout(1):
        await waiting
    assert party.waiting == 0
