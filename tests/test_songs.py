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
from atalaya_server.agents.clients import AgentError
from atalaya_server.ai import AssistantError
from atalaya_server.assistant_routes import TOOLBOX
from atalaya_server.pc import PCS, PcError
from atalaya_server.songs import covers, finder, live, pdf, reader
from atalaya_server.songs.demo import demo_songs
from atalaya_server.songs.music import (
    LABELS,
    as_sung,
    clean_song,
    from_text,
    inline_line,
    read_chord,
    show_chord,
    sung_again,
    unfolded,
)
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


@pytest.mark.parametrize("written, text, again", EXAMPLES["again"])
def test_what_is_sung_twice_is_told_from_the_words(written, text, again):
    line, found = sung_again({"text": written, "chords": [{"at": len(written), "name": "C"}]})
    assert (line["text"], found) == (text, again) and line["chords"][0]["at"] == len(text)
    rows = pdf.set_line({"text": written, "chords": []}, 60, 10, pdf.Setting())  # a narrow column
    pills = [op for row in rows for op in row.ops if op[0] == "pill"]
    assert len(pills) == bool(again) and all(op[1] + op[3] <= 60 for op in pills)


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
    # Cover and index, each on a sheet of its own, and three songs; in the compact one they go one after another.
    sides = {"one": 5, "two": 4, "four": 3, "booklet": 4}
    lying = made.count(b"/MediaBox [0 0 841.89 595.28]")
    assert lying == (1 if layout in ("two", "booklet") else 0)  # every page as the first, which the printer turns
    assert songs.count_pages(made) == sides.get(layout, songs.count_pages(made)) >= 2


@pytest.mark.parametrize("count", [1, 5, 28, 68, 150])
@pytest.mark.parametrize("layout", pdf.LAYOUTS)
def test_the_index_is_one_page_and_nothing_leaves_it(layout, count):
    whole = pdf._FRONT.get(layout, layout)
    width, height, margin, *_ = pdf._PANELS[whole]
    entries = [(n, f"Abesti luze samarra, {n}. zenbakiarekin", n + 2) for n in range(1, count + 1)]
    ops = [op for op in pdf.index_panel(entries, whole, pdf.LOOKS["navidad"]) if op[0] == "text"]
    assert ops[0][-1] == "Aurkibidea" and len(ops) == 1 + 3 * count
    for _, face, size, _, x, y, text in ops:
        assert x >= margin - 0.1 and x + pdf.wide(face, size, text) <= width - margin + 0.1
        assert y <= height - margin - 8 and size >= 4
    assert (len({round(op[4]) for op in ops if op[-1].endswith("rekin") or op[-1].endswith("…")}) > 1) == (count > 18)


def test_everything_the_book_says_is_in_basque():
    song = {"title": "Bat", "sections": [{"kind": kind, "lines": [{"text": "la", "chords": []}]} for kind in LABELS]}
    song["sections"].append({"kind": "chorus", "lines": []})
    panels, front = pdf.book_panels([clean_song(song)], {**BOOK, "subtitle": "Gabonak"})
    said = [op[-1] for ops in panels for op in ops if op[0] == "text"]
    assert front == 2 and {"Aurkibidea", "LELOA", "ZUBIA", "SARRERA", "AMAIERA"} <= set(said)
    when = datetime.datetime(2026, 12, 24, 18, 5, tzinfo=datetime.UTC).timestamp()
    assert songs.until(when, datetime.UTC) == "Osteguna, abenduak 24, 18:05 arte"


def test_a_chorus_sung_again_is_a_band_across_the_panel():
    song = {"title": "Bat", "sections": [{"kind": "chorus", "lines": ["la"]}, {"kind": "chorus", "lines": []}]}
    how = pdf.Setting()
    written, again = pdf.set_sections(clean_song(song), 300, 12, how)
    paper = [next(op for op in block.rows[0].ops if op[0] == "rect") for block in (written, again)]
    assert paper[0][1] == paper[1][1] and paper[0][3] == paper[1][3] == 300 - paper[0][1]  # as wide as the chorus
    arrow = next(op[1] for op in again.rows[0].ops if op[0] == "shape")
    words = next(op for op in again.rows[0].ops if op[0] == "text")
    assert arrow[0][0] < arrow[1][0] < words[4] and words[-1] == "LELOA"  # it points to the left, before the word


@pytest.mark.parametrize("what, sections, expected", EXAMPLES["unfold"])
def test_whoever_plays_reads_what_is_sung_again_in_full(what, sections, expected):
    kept = {"sections": [{"kind": kind, "lines": [inline_line(one) for one in lines]} for kind, *lines in sections]}
    index, lines = expected
    read = unfolded(kept)["sections"]
    assert read[index] == {"kind": sections[index][0], "lines": [inline_line(one) for one in lines]}, what
    assert len(read) == len(sections)


def test_the_second_time_of_a_bis_keeps_its_own_chords():
    rep = [[{"at": 99, "name": "Fa", "mine": True}, {"at": 0, "name": "lam"}], [{"at": 2, "name": "G", "doubt": True}]]
    lines = [inline_line("[C]Bat"), {**inline_line("[F]bi (bis)"), "rep": rep}, {**inline_line("hiru"), "rep": rep}]
    song = clean_song({"title": "Bat", "sections": [{"lines": lines}]})
    kept = song["sections"][0]["lines"]
    assert [chord["name"] for chord in kept[1]["rep"][0]] == ["Am", "F"] and "rep" not in kept[2]
    read = [(line["text"], [(one["at"], one["name"]) for one in line["chords"]]) for line in _lines(unfolded(song))]
    assert read[2:4] == [("Bat", [(0, "Am"), (3, "F")]), ("bi", [(2, "G")])]
    guest = as_sung(song["sections"][0])
    assert guest["lines"][1]["rep"] == [[{"at": 0, "name": "Am"}], [{"at": 2, "name": "G"}]]
    assert "rep" not in as_sung(song["sections"][0], chords=False)["lines"][1]
    how = {**BOOK, "subtitle": "", "cover": False, "index": False}

    def printed(again):
        panels, _ = pdf.book_panels([song], {**how, "again": again})
        ops = [op for ops in panels for op in ops if op[0] == "text"]
        return sum(op[1:2] + op[-1:] == ("text", "Bat") for op in ops), any(op[-1] == "BIS" for op in ops)

    assert printed(True) == printed(False) == (2, False)  # other chords: always written out
    del kept[1]["rep"]
    assert printed(True) == (2, False) and printed(False) == (1, True)


def _lines(song):
    return [line for section in song["sections"] for line in section["lines"]]


def test_the_paper_with_chords_writes_out_or_only_names_what_comes_again():
    chorus = {"kind": "chorus", "lines": [inline_line("[C]Hator, ha[G]tor"), inline_line("mutil")]}
    verse = {"kind": "verse", "lines": [inline_line("[F]Araban bagare"), inline_line("Gipuzkun bagera")]}
    short = {"kind": "verse", "lines": [inline_line("Araban bagare...")]}
    song = clean_song({"title": "Bat", "sections": [chorus, verse, {"kind": "chorus"}, short, chorus]})

    def said(**book):
        panels, _ = pdf.book_panels([song], {**BOOK, "subtitle": "", "cover": False, "index": False, **book})
        words = "".join(op[-1] for ops in panels for op in ops if op[0] == "text")
        return tuple(words.count(one) for one in ("LELOA", "mutil", "bagera", "..."))

    assert BOOK["again"] and said() == (3, 3, 2, 0)
    assert said(again=False) == (3, 1, 1, 1)
    assert said(chords=False) == said(chords=False, again=False) == (3, 2, 1, 1)  # the words alone, as written


@pytest.mark.parametrize("words, columns", [("Bizi niz trixterik", 2), ("Bizi niz trixterik eta " * 3, 1)])
def test_a_song_too_long_for_a_page_goes_on_in_order_and_inside_it(words, columns):
    lines = [f"{words} {n}." for n in range(120)]
    song = clean_song({"title": "Luzea", "sections": [{"lines": lines[i : i + 10]} for i in range(0, 120, 10)]})
    width, height, margin, *_ = pdf._PANELS["two"]
    panels = pdf.song_panels(song, 1, "two", pdf.Setting())
    said = [op for ops in panels for op in ops if op[0] == "text" and op[1] == "text"]
    assert len(panels) > 1 and " ".join(" ".join(op[-1] for op in said).split()).replace(" .", ".") == " ".join(
        " ".join(lines).split()
    )
    assert all(
        op[4] + pdf.wide("text", op[2], op[6]) <= width - margin + 0.6 and op[5] < height - margin for op in said
    )
    assert (max(op[4] for op in panels[0] if op[0] == "text" and op[1] == "text") > width / 2) or columns == 1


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


def test_what_was_kept_with_other_names_for_its_notes_is_called_as_now(tmp_path):
    line = {"text": "Bat", "chords": [{"at": 0, "name": "G#m7/D#", "or": "Db"}], "rep": [[{"at": 0, "name": "A#"}]]}
    song = {"id": "a" * 12, "rev": 3, "title": "Bat", "author": "", "key": "G#m", "photos": [], "capo": 0}
    song["sections"] = [{"kind": "verse", "lines": [line]}]
    plan = {"rev": 1, "arrangement": {"parts": [{"bars": [["G#m", "Db7"], []]}]}}
    (tmp_path / "songs.json").write_text(json.dumps({"version": 3, "songs": [song], "arrangements": {"a" * 12: plan}}))
    store = Songs(tmp_path)
    (kept,) = store.songs
    assert (kept["key"], kept["rev"]) == ("Abm", 3)
    (line,) = kept["sections"][0]["lines"]
    assert line["chords"] == [{"at": 0, "name": "Abm7/Eb", "or": "C#"}] and line["rep"] == [[{"at": 0, "name": "Bb"}]]
    assert store.arrangements["a" * 12]["arrangement"]["parts"][0]["bars"] == [["Abm", "C#7"], []]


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
    people["person.somebody"]["a"]["device_trackers"] = ["device_tracker.somebody_iphone"]
    phones = AsyncMock(return_value=["notify.mobile_app_somebody_iphone", "notify.mobile_app_other"])
    hub = SimpleNamespace(states=people, notify_services=phones, call_service=AsyncMock())
    app[TOOLBOX] = SimpleNamespace(hub=hub)
    app[PCS] = pcs = SimpleNamespace(
        first=lambda: "pc1", show_page=AsyncMock(), keep_page=AsyncMock(return_value=True), back=AsyncMock()
    )
    made = []
    monkeypatch.setattr(songs, "Live", lambda kept: made.append(live.Live(kept)) or made[0])
    store = songs.setup(app, tmp_path, assistant, lambda: ZoneInfo("Europe/Madrid"), WEB)
    client = await aiohttp_client(app)
    headers = {"Origin": str(client.make_url("/")).rstrip("/")}

    async def call(method, path, status=200, **body):
        data = body.pop("data", None)
        sent = {"data": data} if data else {"json": body} if method != "GET" else {}
        response = await client.request(method, path, headers=headers, **sent)
        assert response.status == status, await response.text()
        return await response.json() if "json" in response.content_type else await response.read()

    return SimpleNamespace(
        call=call, store=store, assistant=assistant, client=client, folder=tmp_path, pcs=pcs, hub=hub, live=made[0]
    )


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
    assert list((api.folder / "photos").iterdir()), "it can be brought back for some days, with its photo"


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


async def test_the_batches_are_told_and_put_right(api):
    ids = [(await api.call("POST", "/api/songs", title=t, text="La"))["id"] for t in "AB"]
    (one,) = (await api.call("GET", "/api/songs"))["batches"]
    assert one["songs"] == ids and one["name"] == "Tanda 1"
    two = (await api.call("PUT", "/api/songs/batches", song=ids[1], split=True))["batches"]
    assert [batch["songs"] for batch in two] == [[ids[0]], [ids[1]]]
    named = (await api.call("PUT", "/api/songs/batches", song=ids[1], name="Gabonak"))["batches"]
    assert named[1]["name"] == "Gabonak" and Songs(api.folder).marks["names"] == {ids[1]: "Gabonak"}
    assert len((await api.call("PUT", "/api/songs/batches", song=ids[1], join=True))["batches"]) == 1
    await api.call("PUT", "/api/songs/batches", 404, song="0" * 12, join=True)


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
    assert [set(song) for song in book["songs"]] == [{"id", "key", "title", "author", "sections", "art"}]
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
    still = {"by": "Somebody", "song": None, "section": None, "steps": 0, "sung": [], "asks": {}}
    assert len(book["live"].pop("session")) == 6
    assert book["live"] == {**still, "queue": [], "no": [], "making": [], "next": ids[0]}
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


VERSE = (
    "Sorlekhia ützirik gazte nintzalarik\nParisen sarthü nintzan korajez betherik\nplazerez gose eta bürian hartürik"
)
SAME = "Sor lekua utzirik gazte nintzalarik\nParisen sartu nintzan kurajez beterik\nplazerez gose eta burian harturik"


async def test_of_a_song_that_comes_twice_the_book_keeps_the_most_complete(api):
    async def write(title, text):
        return (await api.call("POST", "/api/songs", title=title, text=text))["id"]

    chorded = VERSE.replace("Sorlekhia", "[C]Sorlekhia").replace("Parisen", "[G7]Parisen")
    bare, other, full = (
        await write("Agur Zuberoa", SAME),
        await write("Otra", "Lara lara la"),
        await write("Agur", chorded),
    )
    third = await write("Agur Xiberua", VERSE)
    listing = await api.call("GET", "/api/songs")
    assert listing["repeated"] == {bare: full, third: full} and len(listing["book"]["songs"]) == 4
    api.store.keep_best({other})
    assert len(api.store.book["songs"]) == 4  # not the one that came
    api.store.keep_best({third})
    assert api.store.book["songs"] == [full, other] and len(api.store.songs) == 4  # none is deleted
    # Somebody who prefers the other puts it, and no phone is offered the same song again.
    await api.call("PUT", "/api/songs/book", songs=[third])
    await api.call("POST", "/api/songs/live", on=True)
    token = (await api.call("GET", "/api/songs"))["share"]["url"].split("#")[1]
    assert [song["title"] for song in (await api.call("POST", "/api/songbook", token=token))["more"]] == ["Otra"]
    # Those already here when this came are looked at once, and what was chosen about the book stays.
    api.store.set_book({"songs": [bare, full, third], "layout": "two", "cover_art": "koroa", "notation": "latin"})
    old = json.loads(api.store.path.read_text()) | {"version": 2}
    api.store.path.write_text(json.dumps(old))
    again = Songs(api.folder)
    assert again.book["songs"] == [full] and again.book["cover_art"] == "koroa" and again.book["notation"] == "latin"


def test_with_as_many_chords_the_longer_or_the_older_is_kept(tmp_path):
    kept = Songs(tmp_path)

    def put(text):
        return kept.add(
            {"title": "A", "sections": [{"kind": "verse", "lines": [{"text": t} for t in text.split("\n")]}]}
        )

    first, second = put(VERSE), put(VERSE)
    assert kept.repeated() == {second["id"]: first["id"]}
    longer = put(f"{VERSE}\n{SAME}")
    assert set(kept.repeated().values()) == {longer["id"]}


async def test_whoever_follows_adds_songs_and_the_book_stays_as_it_was(api):
    ids, token = await singing(api)
    more = {}
    for title in ("Zu", "Árbol", "Casa"):
        more[title] = (await api.call("POST", "/api/songs", title=title, text=f"[Do]{title} de noche"))["id"]
    await api.call("POST", "/api/songs", title="Vacía", text="")
    await api.call("PUT", "/api/songs/book", drop=more["Zu"])  # a new song goes in the book by itself
    await api.call("PUT", "/api/songs/book", songs=ids)
    book = await api.call("POST", "/api/songbook", token=token)
    assert [song["title"] for song in book["more"]] == ["Árbol", "Casa", "Zu"]
    first = {"id": more["Árbol"], "title": "Árbol", "author": "", "first": "Árbol de noche", "art": None}
    assert book["more"][0] == first

    told = await api.call("POST", "/api/songbook/add", token=token, device=PHONE, song=more["Casa"])
    assert [song["id"] for song in told["songs"]] == [*ids, more["Casa"]] and told["mark"] != book["mark"]
    assert told["live"]["asks"] == {more["Casa"]: 1} and len(told["more"]) == 2  # adding it is asking for it
    assert (await api.call("GET", "/api/songs"))["book"]["songs"] == ids
    assert (await api.call("POST", "/api/songs/live", song=more["Casa"]))["live"]["added"] == [more["Casa"]]
    # Whoever leads picks any, and takes out what was added, but not what is being sung.
    led = (await api.call("POST", "/api/songs/live", song=more["Zu"]))["live"]
    assert led["song"] == more["Zu"] and led["added"] == [more["Casa"], more["Zu"]]
    assert more["Zu"] in (await api.call("POST", "/api/songs/live", no=more["Zu"]))["live"]["added"]
    assert (await api.call("POST", "/api/songs/live", no=more["Casa"]))["live"]["added"] == [more["Zu"]]
    await api.call("POST", "/api/songbook/add", 409, token=token, device=PHONE, song=more["Casa"])  # not today
    assert (await api.call("POST", "/api/songs/live", fresh=True))["live"]["no"] == []
    # A tap by mistake is taken back with the heart, unless somebody else wants it too.
    for phone in (PHONE, OTHER_PHONE):
        await api.call("POST", "/api/songbook/add", token=token, device=phone, song=more["Árbol"])
    await api.call("POST", "/api/songbook/ask", token=token, device=PHONE, song=more["Árbol"], on=False)
    assert len((await api.call("POST", "/api/songbook", token=token))["songs"]) == 5
    await api.call("POST", "/api/songbook/ask", token=token, device=OTHER_PHONE, song=more["Árbol"], on=False)
    assert len((await api.call("POST", "/api/songbook", token=token))["songs"]) == 5  # it was not theirs to take out
    await api.call("POST", "/api/songbook/add", token=token, device=PHONE, song=more["Casa"])
    await api.call("POST", "/api/songbook/ask", token=token, device=PHONE, song=more["Casa"], on=False)
    assert more["Casa"] in [song["id"] for song in (await api.call("POST", "/api/songbook", token=token))["more"]]

    assert Songs(api.folder).share["live"]["added"] == [more["Zu"], more["Árbol"]]
    await api.call("POST", "/api/songbook/add", 409, token=token, device=PHONE, song="0" * 12)
    await api.call("POST", "/api/songbook/add", 409, token=token, device="me", song=more["Casa"])
    await api.call("POST", "/api/songbook/add", 410, token="x", device=PHONE, song=more["Casa"])
    await api.call("POST", "/api/songs/live", on=False)
    over = await api.call("POST", "/api/songbook", token=token)
    assert len(over["songs"]) == 3 and over["more"] == []
    await api.call("POST", "/api/songbook/add", 409, token=token, device=PHONE, song=more["Casa"])


LYRICS = "Hegoak ebaki banizkio nerea izango zen\nez zuen alde egingo\n\nBainan honela ez zen gehiago txoria izango"


@pytest.fixture
def outside(api, monkeypatch):
    """Only song identification uses the assistant."""
    api.ready = asyncio.Event()
    api.library = AsyncMock(return_value=[])

    async def structured(instructions, text, schema, **_how):
        if schema is finder.WHICH_SCHEMA:
            api.library.return_value = [{"trackName": "Txoria txori", "artistName": "Laboa", "plainLyrics": LYRICS}]
            return {"songs": [{"title": "Txoria txori", "artist": "Laboa"}] if "ego" in text else []}
        raise AssertionError("Unexpected call for chords")

    api.assistant.structured = AsyncMock(side_effect=structured)
    monkeypatch.setattr(finder, "_library", api.library)
    return api


async def test_a_song_nobody_has_is_looked_for_and_sung(outside):
    api = outside
    ids, token = await singing(api)
    ask = {"token": token, "device": PHONE, "words": "hegoak ebaki"}
    told, same = await asyncio.gather(
        api.call("POST", "/api/songbook/seek", **ask),
        api.call("POST", "/api/songbook/seek", **{**ask, "device": OTHER_PHONE, "words": "Hegoak ebaki "}),
    )
    song = told["found"]["id"]
    assert told["seek"] and same["found"] == told["found"] == {"id": song, "title": "Txoria txori"}
    assert [one["id"] for one in told["songs"]] == [*ids, song]
    assert (await api.call("POST", "/api/songbook", token=token))["live"]["asks"] == {song: 2}
    assert "guess" not in json.dumps(told) and "asked" not in json.dumps(told["songs"])
    # Everybody has its words, and whoever leads is told that the chords are on their way.
    seen = await api.call("POST", "/api/songs/live/watch", seen="")
    assert seen["live"]["playing"] == [song]
    api.ready.set()
    async with asyncio.timeout(2):
        while (seen := await api.call("POST", "/api/songs/live/watch", seen=seen["seen"]))["live"]["playing"]:
            pass
    state = await api.call("GET", "/api/songs")
    kept = next(one for one in state["songs"] if one["id"] == song)
    assert kept["asked"] and "guess" not in kept and not kept["sections"][0]["lines"][0]["chords"]
    assert state["book"]["songs"] == ids and state["batches"][-1]["songs"] == [song]
    assert state["batches"][-1]["name"] == "Pedidas en directo" and len(state["batches"]) == 2
    await api.call("PUT", f"/api/songs/{song}", rev=kept["rev"], song=kept)
    assert "guess" not in api.store.find(song)  # somebody went over them
    # Asked for again, it is here already: no other copy, and no more chords to pay for.
    calls = api.assistant.structured.await_count
    again = await api.call("POST", "/api/songs/live/seek", words="hegoak")
    assert again["found"]["id"] == song and len(api.store.songs) == 4
    assert api.assistant.structured.await_count == calls + 1


async def until(what):
    async with asyncio.timeout(2):
        while not what():
            await asyncio.sleep(0.01)


async def test_a_song_that_arrives_is_told_to_who_leads_and_waits_for_a_yes(outside):
    api = outside
    ids, token = await singing(api)
    ask = {"token": token, "device": PHONE}
    song = (await api.call("POST", "/api/songbook/seek", **ask, words="hegoak ebaki"))["found"]["id"]
    now = (await api.call("POST", "/api/songs/live/watch", seen=""))["live"]
    assert now["wanted"] == [song] and now["making"] == [song] and now["arrived"] == now["queue"] == []
    await asyncio.sleep(0.02)
    api.hub.call_service.assert_not_awaited()  # its chords are not here yet
    api.live.ticks = lambda: 1e9  # nobody has the page in front of them
    api.ready.set()
    await until(lambda: api.hub.call_service.await_count)
    (domain, phone, _, said), _ = api.hub.call_service.await_args
    assert (domain, phone) == ("notify", "mobile_app_somebody_iphone") and "Txoria txori" in said["title"]
    now = (await api.call("POST", "/api/songs/live/watch", seen=""))["live"]
    assert now["arrived"] == [song] and now["making"] == [] and now["next"] == ids[0]  # nobody has said yes
    now = (await api.call("POST", "/api/songs/live", yes=song))["live"]
    assert now["queue"] == [song] and now["wanted"] == [] and now["next"] == song
    assert (await api.call("POST", "/api/songbook", token=token))["live"]["queue"] == [song]
    # One of the house is ready as soon as it is asked for. The one who looks at the page is told there.
    other = (await api.call("POST", "/api/songs", title="Zu", text="[Do]Zu de noche"))["id"]
    await api.call("PUT", "/api/songs/book", songs=ids)
    seen = await api.call("POST", "/api/songs/live/watch", seen="")
    waits = asyncio.create_task(api.call("POST", "/api/songs/live/watch", seen=seen["seen"]))
    await until(api.live.watched)
    await api.call("POST", "/api/songbook/add", **ask, song=other)
    assert (await waits)["live"]["wanted"] == [other]
    assert (await api.call("POST", "/api/songs/live/watch", seen=""))["live"]["arrived"] == [song, other]
    await asyncio.sleep(0.02)
    assert api.hub.call_service.await_count == 1


async def test_the_queue_goes_before_the_book_which_goes_on_where_it_was(api):
    (a, b, c), token = await singing(api)
    extra = (await api.call("POST", "/api/songs", title="D", text="[Do]Lau"))["id"]
    await api.call("PUT", "/api/songs/book", songs=[a, b, c])

    async def lead(**change):
        return (await api.call("POST", "/api/songs/live", **change))["live"]

    assert (await lead(song=a))["next"] == b
    for ident in (c, extra):
        now = await lead(yes=ident)
    assert now["queue"] == [c, extra] and now["added"] == [extra] and now["next"] == c
    assert (await lead(order=[extra]))["queue"] == [extra, c]
    assert (await lead(yes=c, first=True))["queue"] == [c, extra]
    now = await lead(song=c)
    assert now["queue"] == [extra] and now["trail"] == [a]
    now = await lead(song=extra)
    assert now["queue"] == [] and now["next"] == b  # the book had got to A
    now = await lead(back=True)
    assert now["song"] == c and now["queue"] == [extra] and now["trail"] == [a]
    now = await lead(out=extra)
    assert now["queue"] == [] and now["no"] == [] and extra in now["added"]
    now = await lead(no=b)
    assert now["no"] == [b] and now["next"] == a  # it was only passed by
    assert (await lead(yes=b))["no"] == []
    assert (await lead(no=c))["no"] == []  # it is being sung
    await api.call("POST", "/api/songs/live", 409, yes="0" * 12)
    kept = Songs(api.folder).share["live"]
    assert kept["queue"] == [b] and kept["place"] == a


async def test_a_heart_asks_for_a_song_until_something_is_said_of_it(api):
    (a, b, _), token = await singing(api)

    async def heart(ident, on=True, device=PHONE):
        return await api.call("POST", "/api/songbook/ask", token=token, device=device, song=ident, on=on)

    async def wanted():
        return (await api.call("POST", "/api/songs/live/watch", seen=""))["live"]["wanted"]

    await heart(b)
    await heart(b, device=OTHER_PHONE)
    await heart(a)
    assert await wanted() == [b, a] == Songs(api.folder).share["live"]["wanted"]
    await heart(a, on=False)
    await heart(b, on=False)
    assert await wanted() == [b]  # somebody else still would like it
    await api.call("POST", "/api/songs/live", no=b)
    await heart(b)
    assert await wanted() == []
    api.hub.call_service.assert_not_awaited()  # they were here already: nothing has arrived


async def test_a_session_begun_before_there_was_a_queue_goes_on(api):
    (a, b, _), _ = await singing(api)
    live = api.store.share["live"]
    for name in ("wanted", "queue", "no", "trail", "place"):
        live.pop(name)
    now = (await api.call("POST", "/api/songs/live", yes=b))["live"]
    assert now["queue"] == [b] and now["next"] == b


async def test_looking_outside_has_its_limits(outside):
    api = outside
    ids, token = await singing(api)
    ask = {"token": token, "device": PHONE}
    await api.call("POST", "/api/songbook/seek", 400, **ask, words="  a ")
    await api.call("POST", "/api/songbook/seek", 410, **{**ask, "token": "x"}, words="hegoak")
    await api.call("POST", "/api/songbook/seek", 409, **{**ask, "device": "me"}, words="hegoak")
    for i in range(4):
        await api.call("POST", "/api/songbook/seek", 404, **ask, words=f"asdf {i}")
    calls = api.assistant.structured.await_count
    await api.call("POST", "/api/songbook/seek", 409, **ask, words="hegoak")
    assert api.assistant.structured.await_count == calls and len(api.store.songs) == len(ids)
    api.assistant.structured.side_effect = AssistantError("no")
    await api.call("POST", "/api/songs/live/seek", 503, words="hegoak")
    api.assistant.enabled = False
    assert not (await api.call("POST", "/api/songbook", token=token))["seek"]
    await api.call("POST", "/api/songs/live/seek", 503, words="beste bat")
    api.assistant.enabled = True
    await api.call("POST", "/api/songs/live", on=False)
    await api.call("POST", "/api/songs/live/seek", 409, words="hegoak")


async def test_one_phone_does_not_fill_the_list(api):
    ids, token = await singing(api)
    more = [(await api.call("POST", "/api/songs", title=f"N{i}", text="La"))["id"] for i in range(9)]
    await api.call("PUT", "/api/songs/book", songs=ids)
    for ident in more[:8]:
        await api.call("POST", "/api/songbook/add", token=token, device=PHONE, song=ident)
    await api.call("POST", "/api/songbook/add", 409, token=token, device=PHONE, song=more[8])
    await api.call("POST", "/api/songbook/add", token=token, device=OTHER_PHONE, song=more[8])


async def test_while_somebody_leads_only_they_see_the_chords(api):
    ids, token = await singing(api)  # the link was made with chords

    def chords(book):
        return [
            chord for song in book["songs"] for s in song["sections"] for line in s["lines"] for chord in line["chords"]
        ]

    for path in ("/api/songbook", "/api/songs/screen"):
        shown = await api.call("POST", path, token=token)
        assert not shown["chords"] and not chords(shown) and not any(song["key"] for song in shown["songs"])
    assert any(line["chords"] for s in api.store.find(ids[0])["sections"] for line in s["lines"])
    await api.call("POST", "/api/songs/live", on=False)
    after = await api.call("POST", "/api/songbook", token=token)
    assert after["chords"] and chords(after)


async def test_the_big_screen_needs_no_token_and_the_pc_puts_it_on_the_tv(api):
    await api.call("POST", "/api/songs", title="Nana", text="[Do]Duerme")
    await api.call("POST", "/api/songs/screen", 410)
    await api.call("POST", "/api/songs/live/tv", 409, on=True)
    await singing(api)
    shown = await api.call("POST", "/api/songs/screen")
    assert shown["qr"].startswith("data:image/svg+xml") and shown["live"]["people"] == 0 and not shown["chords"]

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


# ---- chords for the songs that have none -----------------------------------------------------------


async def quiet(api):
    """Until no chords are being thought of."""
    async with asyncio.timeout(2):
        while (state := await api.call("GET", "/api/songs"))["playing"]:
            await asyncio.sleep(0.01)
    return state


async def test_a_song_without_a_source_stays_without_chords_even_with_the_assistant(outside):
    api = outside
    made = await api.call("POST", "/api/songs", title="Hegoak", text=LYRICS)
    song = made["id"]
    await api.call("POST", f"/api/songs/{song}/play")
    kept = api.store.find(song)
    assert (
        "guess" not in kept
        and not kept["key"]
        and not any(line["chords"] for p in kept["sections"] for line in p["lines"])
    )
    api.assistant.structured.assert_not_awaited()


async def test_a_sheet_without_chords_only_transcribes_the_words(outside):
    api = outside
    api.ready.set()
    bare = {**SHEET, "sections": [{"kind": "verse", "lines": ["La vaca del portal tiene frío,", "muu"]}]}
    api.assistant.structured.side_effect = None
    api.assistant.structured.return_value = {"songs": [bare]}
    name = (await api.call("POST", "/api/songs/photos", data=photo()))["photo"]
    await api.call("POST", "/api/songs/read", photos=[name])
    await settled(api)
    (song,) = (await quiet(api))["songs"]
    assert "guess" not in song and song["signs"]["chords"] is False and song["doubts"]
    api.assistant.structured.assert_awaited_once()
    # Read again, what the sheet says counts and not what was thought of.
    api.assistant.structured.side_effect = None
    api.assistant.structured.return_value = {"songs": [SHEET]}
    await api.call("POST", f"/api/songs/{song['id']}/read")
    (song,) = (await settled(api))["songs"]
    assert "guess" not in song and song["capo"] == 2


async def test_startup_never_asks_the_assistant_for_chords(aiohttp_client, tmp_path):
    before = Songs(tmp_path)
    verses = from_text(LYRICS)
    short = before.add({"title": "Hegoak", "sections": verses[:1]})
    long = before.add({"title": "Txoria txori", "sections": verses})
    sung = before.add({"title": "Otra", "sections": from_text("[C]Noche de paz, noche de amor")})
    lines = [{"line": number, "chords": [{"word": 1, "name": "Am"}]} for number in (1, 2, 3)]
    told = {"key": "Am", "sections": [], "lines": lines}
    assistant = SimpleNamespace(enabled=True, model="big", budget=Mock(), structured=AsyncMock(return_value=told))
    app = web.Application()
    store = songs.setup(app, tmp_path, assistant, lambda: ZoneInfo("Europe/Madrid"), WEB)
    await aiohttp_client(app)
    assistant.structured.assert_not_awaited()
    assert store.bare() == [long]
    assert "guess" not in store.find(short["id"]) and store.find(sung["id"])["rev"] == 1


# ---- the order of the book, and its paper ----------------------------------------------------------


async def test_the_book_keeps_its_order_by_itself(api):
    async def make(title, author=""):
        body = {"title": title, "sections": from_text(f"[C]{title} abestu dezagun denok batera")}
        return api.store.add({**body, "author": author})["id"]

    zu, arbola, bagare = await make("Zu"), await make("¡Árbola!", "Laboa"), await make("Bagare", "Benito")
    assert api.store.book["songs"] == [zu, arbola, bagare] and api.store.book["sort"] == "hand"
    book = (await api.call("PUT", "/api/songs/book", sort="title"))["book"]
    assert book["songs"] == [arbola, bagare, zu]
    izar = await make("Izar")  # a new one goes in its place
    assert api.store.book["songs"] == [arbola, bagare, izar, zu]
    assert (await api.call("PUT", "/api/songs/book", sort="author"))["book"]["songs"] == [bagare, arbola, izar, zu]
    assert (await api.call("PUT", "/api/songs/book", sort="sheets"))["book"]["songs"] == [zu, arbola, bagare, izar]
    mixed = (await api.call("PUT", "/api/songs/book", sort="random"))["book"]["songs"]
    assert sorted(mixed) == sorted([zu, arbola, bagare, izar])
    assert (await api.call("PUT", "/api/songs/book", title="Beste bat"))["book"]["songs"] == mixed  # it stays so
    book = (await api.call("PUT", "/api/songs/book", order=[izar, zu, bagare, arbola]))["book"]
    assert book["sort"] == "hand" and book["songs"] == [izar, zu, bagare, arbola]
    assert (await api.call("PUT", "/api/songs/book", sort="nonsense"))["book"]["sort"] == "hand"


def test_the_index_may_go_by_title_whatever_the_order():
    made = [clean_song({"title": title, "sections": [{"lines": ["la"]}]}) for title in ("Zu", "Árbola")]

    def index(**more):
        panels, _ = pdf.book_panels(made, {**BOOK, "subtitle": "", "cover": False, **more})
        return [op[-1] for op in panels[0] if op[0] == "text"][1:7]

    assert index() == ["1", "Zu", "2", "2", "Árbola", "3"]
    assert index(index_az=True) == ["2", "Árbola", "3", "1", "Zu", "2"]


async def test_the_book_is_printed_at_home(api, monkeypatch):
    api.store.add({"title": "Zu", "sections": from_text("[C]Zu")})
    paper = songs.printer.Printer
    monkeypatch.setattr(paper, "find", AsyncMock(return_value=False))
    assert not (await api.call("GET", "/api/songs/printer"))["there"]
    await api.call("POST", "/api/songs/printer", 409)
    monkeypatch.setattr(paper, "find", AsyncMock(return_value=True))
    start = Mock()
    monkeypatch.setattr(paper, "start", start)
    monkeypatch.setattr(songs.printer, "cut", lambda document, first, last: (first, last))
    await api.call("POST", "/api/songs/printer", copies=2)  # cover, index and the song: two sheets
    assert start.call_args.args[1:3] == (2, 2) and "DuplexNoTumble ColorModel=Gray" in start.call_args.args[3]
    await api.call("POST", "/api/songs/printer", first=2, last=2, color=True)
    assert start.call_args.args[:3] == ((3, 3), 1, 1) and "RGB" in start.call_args.args[3]
    for bad in ({"copies": 0}, {"copies": 21}, {"copies": True}, {"first": 3}):
        await api.call("POST", "/api/songs/printer", 400, **bad)
    monkeypatch.setattr(songs, "_viewer", AsyncMock(return_value=Viewer(person=None)))
    for method in ("GET", "POST", "DELETE"):  # a guest on the Wi-Fi
        await api.call(method, "/api/songs/printer", 403)


def test_a_part_with_a_name_of_its_own() -> None:
    verse = {"kind": "verse", "lines": [inline_line("[C]Bat")]}
    parts = [verse, {**verse, "name": "  Umeen   zatia "}, {**verse, "name": " "}, {"kind": "chorus", "name": "B" * 50}]
    song = clean_song({"title": "x", "sections": parts})
    assert [section.get("name") for section in song["sections"]] == [None, "Umeen zatia", None, "B" * 30]
    assert as_sung(song["sections"][1])["name"] == "Umeen zatia"
    assert "name" not in as_sung(song["sections"][0])
    blocks = pdf.set_sections(song, 300, 12, pdf.Setting())
    printed = [[op[-1] for row in block.rows for op in row.ops if op[0] == "text"] for block in blocks]
    assert [("1." in one, "2." in one, "3." in one, "UMEEN ZATIA" in one) for one in printed[:3]] == [
        (True, False, False, False),
        (False, False, False, True),  # its name in the place of its number; the others keep theirs
        (False, False, True, False),
    ]
    assert "B" * 30 in printed[3]


def rehearsal_part():
    return {
        "id": "p1",
        "name": "Entrada suave",
        "kind": "intro",
        "bars": [["Dm"], ["C", "F/A"], [], ["G7"]],
        "rows": ["20000100", "00100010", "21112111", "10001000", "10110101", "10000000", "20000000"],
        "on": [True, False, True, True, False],
        "levels": [78, 70, 67, 55, 60],
        "guitar": "pick",
    }


async def test_rehearsals_are_independent_private_and_recoverable(api):
    song = api.store.add(SHEET)
    ident = song["id"]
    path = f"/api/songs/{ident}/arrangement"
    before = json.dumps(song)
    edition = {"bpm": 86, "meter": "4/4", "parts": [rehearsal_part()]}
    assert (await api.call("GET", path))["rev"] == 0
    saved = await api.call("PUT", path, rev=0, arrangement=edition)
    assert saved == {"ok": True, "rev": 1, "arrangement": edition}
    assert (await api.call("PUT", path, rev=0, arrangement=edition)) == saved  # lost reply
    assert (await api.call("GET", path))["arrangement"] == edition
    assert Songs(api.folder).rehearsal(ident)["arrangement"] == edition
    assert json.dumps(song) == before
    assert "Entrada suave" not in json.dumps(await api.call("GET", "/api/songs"))
    stale = await api.call("PUT", path, 409, rev=0, arrangement={**edition, "bpm": 100})
    assert stale["stale"] and stale["rev"] == 1 and stale["arrangement"] == edition
    assert (await api.call("PUT", path, rev=1, arrangement={**edition, "bpm": 100}))["rev"] == 2
    await api.call("DELETE", f"/api/songs/{ident}")
    await api.call("GET", path, 404)
    await api.call("POST", f"/api/songs/{ident}/back")
    assert (await api.call("GET", path))["arrangement"]["bpm"] == 100
    api.store.remove(song)
    api.store.clock = lambda: api.store.trash[0]["gone"] + 31 * 86400
    api.store.remove(api.store.add(SHEET))
    assert ident not in Songs(api.folder).arrangements


async def test_bad_rehearsals_never_partially_replace_a_save(api):
    part = rehearsal_part()
    path = f"/api/songs/{api.store.add(SHEET)['id']}/arrangement"
    valid = {"bpm": 86, "meter": "4/4", "parts": [part]}
    await api.call("PUT", path, rev=0, arrangement=valid)
    for bad in [
        {"bpm": 201},
        {"meter": "3/4"},
        {"meter": {}},
        {"meter": "7/8"},
        {"pickup": 8},
        {"pickup": -1},
        {"pickup": True},
        {"pickup": None},
        {"parts": []},
        {"parts": [part, part]},
        {"parts": [{**part, "id": str(i), "bars": [[]] * 64} for i in range(9)]},
    ]:
        await api.call("PUT", path, 400, rev=1, arrangement={**valid, **bad})
    for bad in [
        {"bars": [["unknown"]]},
        {"bass": "unknown"},
        {"swing": 68},
        {"swing": False},
        {"fills": 1},
        {"vary": "yes"},
        {"style": "invalid id"},
        {"style": None},
        {"bars": [["F"] * 5]},
        {"bars": [[]] * 65},
        {"levels": [True] * 5},
        {"on": [0] * 5},
        {"name": ""},
        {"rows": ["99999999"] * 7},
        {"rows": ["00000000"] * 6},
        {"guitar": "piano"},
        {"kind": "none"},
    ]:
        await api.call("PUT", path, 400, rev=1, arrangement={**valid, "parts": [{**part, **bad}]})
    await api.call("PUT", path, 400, rev=True, arrangement=valid)
    assert (await api.call("GET", path))["arrangement"] == valid
    other = await api.client.put(path, json={"rev": 1, "arrangement": valid}, headers={"Origin": "https://example.org"})
    assert other.status == 403


async def test_optional_playing_techniques_survive_saving_and_reopening(api):
    part = {**rehearsal_part(), "bass": "connect", "swing": 62, "fills": True, "style": "swing", "vary": True}
    ident = api.store.add(SHEET)["id"]
    path = f"/api/songs/{ident}/arrangement"
    plan = {"bpm": 110, "meter": "4/4", "parts": [part]}
    saved = await api.call("PUT", path, rev=0, arrangement=plan)
    assert saved["arrangement"] == Songs(api.folder).rehearsal(ident)["arrangement"] == plan
    with_six = {**part, "rows": [row[:6] for row in part["rows"]]}
    await api.call("PUT", path, 400, rev=1, arrangement={**plan, "meter": "6/8", "parts": [with_six]})
    assert (await api.call("GET", path))["rev"] == 1


async def test_a_zortziko_keeps_its_five_eighths_its_dotted_swing_and_its_anacrusis(api):
    ident = api.store.add(SHEET)["id"]
    path = f"/api/songs/{ident}/arrangement"
    part = {**rehearsal_part(), "style": "zortziko", "swing": 75, "rows": ["20010", "01101", "21121", *["20010"] * 4]}
    plan = {"bpm": 152, "meter": "5/8", "pickup": 2, "parts": [part]}
    await api.call("PUT", path, 400, rev=0, arrangement={**plan, "pickup": 5})
    await api.call("PUT", path, 400, rev=0, arrangement={**plan, "parts": [{**part, "swing": 76}]})
    saved = await api.call("PUT", path, rev=0, arrangement=plan)
    assert saved["arrangement"] == Songs(api.folder).rehearsal(ident)["arrangement"] == plan
    two = {**part, "swing": 50, "rows": ["2010"] * 7}
    march = {"bpm": 112, "meter": "2/4", "pickup": 0, "parts": [two]}
    assert (await api.call("PUT", path, rev=1, arrangement=march))["arrangement"] == march
    await api.call("PUT", path, 400, rev=2, arrangement={**march, "parts": [{**two, "swing": 75}]})


def arrangement_request():
    return {
        "bpm": 86,
        "meter": "4/4",
        "kind": "intro",
        "bars": 4,
        "style": "Cuerdas largas, guitarra suave",
        "tracks": ["strings", "guitar"],
        "rows": rehearsal_part()["rows"],
    }


async def test_rehearsal_proposals_are_bounded_anonymous_and_only_change_selected_layers(api):
    song = api.store.add(SHEET)
    path = f"/api/songs/{song['id']}/arrangement"
    api.assistant.structured.return_value = {
        "a": {"guitar": "20101011", "strings": "10000000", "stroke": "pick", "kick": "00000000"},
        "b": {"guitar": "20010101", "strings": "10001000", "stroke": "strum"},
    }
    data = arrangement_request()
    choice = await api.call("POST", path + "/generate", **data, song=song, audio="private", name="borrador")
    api.assistant.budget.take.assert_called_once()
    call = api.assistant.structured.await_args
    brief, schema = json.loads(call.args[1]), call.args[2]
    assert set(brief) == {"bpm", "meter", "bars", "kind", "tracks", "style", "pattern"}
    assert song["title"] not in call.args[1] and "private" not in call.args[1]
    assert not call.kwargs.get("web")
    assert set(schema["properties"]["a"]["properties"]) == {"strings", "guitar", "stroke"}
    a, b = choice["choices"]
    assert a["rows"][:4] == b["rows"][:4] == data["rows"][:4]
    assert a["rows"][4:] == ["20101011", "10000000", "20000000"] and a["guitar"] == "pick"
    assert b["rows"][4:] == ["20010101", "10001000", "20000000"] and b["guitar"] == "strum"
    assert (await api.call("GET", path))["rev"] == 0


async def test_rehearsal_generation_rejects_bad_input_and_bad_model_answers(api):
    path = f"/api/songs/{api.store.add(SHEET)['id']}/arrangement/generate"
    valid = arrangement_request()
    for bad in [
        {"tracks": []},
        {"tracks": ["pad"] * 2},
        {"tracks": ["unknown"]},
        {"style": "a" * 241},
        {"bars": -1},
        {"bpm": "80"},
        {"kind": "other"},
        {"rows": ["00000"] * 7},
    ]:
        await api.call("POST", path, 400, **{**valid, **bad})
    api.assistant.budget.take.assert_not_called()
    api.assistant.enabled = False
    await api.call("POST", path, 503, **valid)
    api.assistant.enabled = True
    six = {**valid, "tracks": ["drums"], "rows": ["000000"] * 7, "meter": "6/8"}
    take = {"kick": "200001", "snare": "000200", "hat": "211211", "fills": True}
    for answer in [
        None,
        {},
        {"a": take},
        {"a": take, "b": take},
        {"a": take, "b": {**take, "kick": "22222222"}},
        {"a": take, "b": {**take, "fills": 1}},
        {"a": take, "b": {**dict.fromkeys(take, "000000"), "fills": False}},
    ]:
        api.assistant.structured.return_value = answer
        await api.call("POST", path, 502, **six)
    api.assistant.structured.return_value = {"a": take, "b": {**take, "hat": "110110"}}
    assert (await api.call("POST", path, **six))["choices"][1]["rows"][2] == "110110"
    bass = {**six, "tracks": ["drums", "bass"]}
    a = {**take, "bass": "200100", "movement": "fifth"}
    api.assistant.structured.return_value = {"a": a, "b": {**a, "movement": "invalid"}}
    await api.call("POST", path, 502, **bass)
    api.assistant.structured.return_value = {"a": a, "b": {**a, "movement": "connect", "fills": False}}
    choices = (await api.call("POST", path, **bass))["choices"]
    assert [(one["bass"], one["fills"]) for one in choices] == [("fifth", True), ("connect", False)]
    assert set(api.assistant.structured.await_args.args[2]["properties"]["a"]["properties"]) == set(a)
    api.assistant.structured.side_effect = AssistantError("private message")
    assert b"private" not in await api.call("POST", path, 502, **six)


async def test_a_song_found_outside_is_chosen_and_added_once(api, monkeypatch):
    words = [f"{one} bederatzi hamar hamaika hamabi hamahiru" for one in ("Zazpi", "Zortzi", "Hamalau")]
    song = songs.clean_song(
        {
            "title": "Zenbakiak",
            "author": "Inor",
            "sections": [{"kind": "verse", "lines": [{"text": one, "chords": []} for one in words]}],
        }
    )
    offered = AsyncMock(return_value=[song])
    monkeypatch.setattr(songs.finder, "offered", offered)
    [one] = (await api.call("POST", "/api/songs/seek", words="zenbakiak"))["found"]
    assert (one["title"], one["author"], one["here"], one["source"]) == ("Zenbakiak", "Inor", None, "")
    assert one["verses"] == [words]
    api.assistant.budget.take.assert_not_called()  # looking by the title costs nothing
    before = len(api.store.songs)
    added = await api.call("POST", "/api/songs/seek", take=one["key"])
    assert len(added["songs"]) == before + 1 and added["id"] in added["book"]["songs"]
    [again] = (await api.call("POST", "/api/songs/seek", words="zenbakiak", deep=True))["found"]
    assert again["here"] == added["id"]
    api.assistant.budget.take.assert_called_once()
    twice = await api.call("POST", "/api/songs/seek", take=again["key"])
    assert twice["here"] is True and len(twice["songs"]) == before + 1
    # While singing it goes in the queue, and not in the book.
    await api.call("POST", "/api/songs/live", on=True, chords=True)
    other = {
        **song,
        "title": "Koloreak",
        "sections": songs.finder.stanzas([["Gorria beltza eta berdea dira", "zuria horia eta urdina ere bai"]]),
    }
    offered.return_value = [songs.clean_song(other)]
    [one] = (await api.call("POST", "/api/songs/seek", words="koloreak"))["found"]
    sung = await api.call("POST", "/api/songs/seek", take=one["key"], live=True)
    assert sung["id"] in api.live.state["queue"] and sung["id"] not in sung["book"]["songs"]
    await api.call("POST", "/api/songs/seek", 400, words="a")
    await api.call("POST", "/api/songs/seek", 410, take="nothing")
    offered.side_effect = songs.finder.SilentError
    await api.call("POST", "/api/songs/seek", 503, words="zenbakiak")


def painted(color="red"):
    raw = io.BytesIO()
    Image.new("RGB", (900, 600), color).save(raw, "PNG")
    return raw.getvalue()


async def test_a_song_has_a_picture_drawn_or_of_ones_own(api):
    drawn = AsyncMock(return_value=SimpleNamespace(pictures=[painted()]))
    api.assistant.agents = SimpleNamespace(clients={"codex": None}, ready=lambda _: True, draw=drawn)
    ident = api.store.add(
        {
            "title": "Hator",
            "sections": [{"kind": "verse", "lines": [{"text": "Hator, hator, mutil etxera", "chords": []}]}],
        }
    )["id"]
    bare = api.store.add({"title": "Sin letra"})["id"]

    async def state():
        told = await api.call("GET", "/api/songs")
        return told, next(song for song in told["songs"] if song["id"] == ident).get("art")

    await api.call("POST", f"/api/songs/{bare}/art", 409, draw=True)
    told = await api.call("POST", f"/api/songs/{ident}/art", draw=True)
    assert told["draws"] and told["drawing"] == [ident]
    for _ in range(200):
        told, first = await state()
        if first:
            break
        await asyncio.sleep(0.01)
    assert not told["drawing"] and "Hator, hator" in drawn.await_args.args[1]
    for name in (first, f"{first}-s"):
        assert (await api.call("GET", f"/cancionero/art/{name}.webp"))[8:12] == b"WEBP"

    async def send(data, status):
        headers = {"Origin": str(api.client.make_url("/")).rstrip("/"), "Content-Type": "image/png"}
        async with api.client.post(f"/api/songs/{ident}/art", data=data, headers=headers) as response:
            assert response.status == status

    await send(b"nothing", 400)
    assert (await state())[1] == first
    await send(painted("blue"), 200)
    _, own = await state()
    assert own != first
    await api.call("GET", f"/cancionero/art/{first}.webp", 404)  # the one before is not kept
    await api.call("POST", f"/api/songs/{ident}/art", draw=False)
    assert (await state())[1] is None and not list((api.folder / "art").iterdir())


async def test_a_picture_that_could_not_be_drawn_says_so(api):
    drawn = AsyncMock(side_effect=AgentError("no room"))
    api.assistant.agents = SimpleNamespace(clients={"codex": None}, ready=lambda _: True, draw=drawn)
    ident = api.store.add(
        {
            "title": "Hator",
            "sections": [{"kind": "verse", "lines": [{"text": "Hator, hator, mutil etxera", "chords": []}]}],
        }
    )["id"]
    await api.call("POST", f"/api/songs/{ident}/art", draw=True)
    for _ in range(200):
        told = await api.call("GET", "/api/songs")
        if told["undrawn"]:
            break
        await asyncio.sleep(0.01)
    assert "No se pudo dibujar" in told["undrawn"][ident] and not told["drawing"]
