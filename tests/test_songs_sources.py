"""The chords others have written for a song: found, put over the house's words, and never over somebody's own chords
without asking. No test goes out: the words here are invented."""

import asyncio
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import aiohttp
import pytest
from aiohttp import web
from atalaya_server import songs
from atalaya_server.assistant_routes import TOOLBOX
from atalaya_server.songs import audio, beside, catalog, sources, tune
from atalaya_server.songs.music import from_text
from atalaya_server.songs.store import Songs

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"
WORDS = """La gata del tejado mira la luna
y el gato del molino no tiene cuna

La perra de la fuente bebe despacio
y el burro del camino pide su espacio"""
SHEET = """[C]La gata del te[F]jado mira la [G]luna
[Am]y el gato del mo[F]lino no [G]tiene [C]cuna"""


def song(text, **more):
    return {"id": "a" * 12, "rev": 1, "title": "La gata", "author": "", "key": "", "sections": from_text(text), **more}


def names(sections):
    return [[[one["name"] for one in line["chords"]] for line in part["lines"]] for part in sections]


def over(ours, theirs):
    return tune.lay(ours, {"sections": from_text(theirs)})


# ---- over our words --------------------------------------------------------------------------------


def test_a_sheet_in_another_spelling_goes_over_our_words_and_to_the_verse_it_does_not_have():
    found = over(
        song(WORDS), "[C]La gatta del te[F]xado mira la [G]luna\n[Am]i el gato del mo[F]lino no [G]tiene [C]cuna"
    )
    first, second = found["sections"]
    assert names([first]) == [[["C", "F", "G"], ["Am", "F", "G", "C"]]] == names([second])
    text = first["lines"][0]
    assert [text["text"][one["at"] :][:4] for one in text["chords"]] == ["La g", "ado ", "luna"]
    assert 0.4 < found["fit"] < 0.6 and found["key"] == "C"


def test_other_songs_give_nothing_and_what_was_played_the_second_time_goes_with_the_old_chords():
    assert over(song(WORDS), "[C]Un tren que [G]nunca llega a Zumalde") is None
    ours = song("[Dm]La gata del tejado mira la luna (bis)")
    ours["sections"][0]["lines"][0]["rep"] = [[{"at": 0, "name": "Gm"}]]
    (line,) = over(ours, SHEET)["sections"][0]["lines"]
    assert "rep" not in line and [one["name"] for one in line["chords"]] == ["C", "F", "G"]


@pytest.mark.parametrize(
    "chords, key", [(["C", "F", "G", "C"], "C"), (["Am", "Dm", "E7", "Am"], "Am"), (["D", "G", "A7", "D"], "D")]
)
def test_the_key_is_told_by_the_chords(chords, key):
    assert tune.key_of(chords) == key


# ---- beside the ones there are ---------------------------------------------------------------------


def test_what_is_missing_or_is_another_chord_is_told_in_our_own_tone():
    ours = song("[D]La gata del tejado mira la [A]luna\n[Bm]y el gato del mo[Gm]lino no [A]tiene [D]cuna")
    told = beside.compare(ours, over(ours, SHEET)["sections"])
    assert told["steps"] == 2
    add, swap = told["tips"]
    assert (add["kind"], add["lines"]) == ("add", [{"s": 0, "l": 0, "edits": [{"at": 14, "name": "G"}]}])
    assert swap["kind"] == "swap" and swap["lines"][0]["edits"] == [{"at": 16, "name": "G", "old": "Gm"}]
    assert not swap["yours"]


@pytest.mark.parametrize("mine", ["Fmaj7", "F/C", "Dm7", "F6"])
def test_a_chord_that_can_be_played_for_theirs_is_left_alone(mine):
    ours = song(SHEET.replace("[F]", f"[{mine}]"))
    assert beside.compare(ours, over(ours, SHEET)["sections"])["tips"] == []


def test_a_chord_put_on_purpose_is_told_apart():
    ours = song(SHEET.replace("no [G]", "no [Db7alt]"))
    (tip,) = beside.compare(ours, over(ours, SHEET)["sections"])["tips"]
    assert tip["yours"] and tip["lines"][0]["edits"][0]["old"] == "C#7alt"


def test_another_way_to_play_it_says_nothing():
    ours = song("[C]La gata del te[F#m]jado mira la [Ebm]luna\n[Bbm]y el gato del mo[Ab]lino no [Db]tiene [F#]cuna")
    assert beside.compare(ours, over(ours, SHEET)["sections"])["tips"] == []


def test_the_verses_with_no_chords_are_offered_the_first_ones_at_once_also_when_nothing_was_found():
    ours = song(SHEET + "\n\n" + WORDS.split("\n\n")[1])
    (tip,) = beside.compare(ours)["tips"]
    assert tip["kind"] == "fill" and {one["s"] for one in tip["lines"]} == {1}
    assert [[one["name"] for one in line["edits"]] for line in tip["lines"]] == [["C", "F", "G"], ["Am", "F", "G", "C"]]


def found_for(ours, text=SHEET, source="Hojas"):
    return sources.over(ours, [sources._found(source, "https://hojas.example/1", "La gata", "Nadie", from_text(text))])


def test_chords_written_in_the_margin_are_not_missing():
    ours = song("[D]La gata del te[G]jado mira la [A]luna\ny el gato del molino no tiene cuna[Bm][G][A][D]")
    assert beside.compare(ours, over(ours, SHEET)["sections"])["tips"] == []


def test_what_somebody_says_no_to_is_not_told_again_and_other_words_are_looked_for_again(tmp_path):
    kept = beside.Beside(tmp_path)
    ours = song(SHEET.replace("[Am]", "[E]"))
    assert not kept.looked(ours) and kept.count(ours, 0.6) == 0
    kept.put(ours, found_for(ours))
    told = beside.Beside(tmp_path).tips(ours, 0.6)
    assert told["source"] == "Hojas" and len(told["tips"]) == 1 == kept.count(ours, 0.6)
    kept.refuse(ours, [told["tips"][0]["mark"]])
    assert kept.count(ours, 0.6) == 0 and beside.Beside(tmp_path).tips(ours, 0.6)["tips"] == []
    ours["sections"][0]["lines"][0]["text"] += " llena"
    assert not kept.looked(ours) and kept.tips(ours, 0.6) is None
    kept.only(set())
    assert not beside.Beside(tmp_path).kept


# ---- where they are looked for ----------------------------------------------------------------------


def test_pasted_sheet_preserves_capo_and_credit():
    found = sources.pasted(
        "Cejilla en el 2\n\nC            F\nLa gata del tejado\nG           C\nmira la luna", "https://hojas.example/1"
    )
    assert found["source"] == "hojas.example" and found["url"].endswith("/1")
    assert names(found["song"]["sections"])[-1] == [["D", "G"], ["A", "D"]]


@pytest.mark.parametrize(
    "url, fine",
    [
        ("https://hojas.example/a", True),
        ("http://192.168.1.10/a", False),
        ("http://[::1]/a", False),
        ("https://homeassistant:8123/", False),
        ("https://hojas.example:8123/", False),
        ("file:///etc/passwd", False),
    ],
)
def test_only_addresses_of_the_web_are_opened(url, fine):
    assert sources._may_open(url) is fine


async def test_missing_books_do_not_block_household_sheets():
    ours = song(WORDS)
    other = song(SHEET, id="b" * 12)
    found = await sources.search(sources.Library(None), ours, others=[ours, other])
    assert sources.best_of(found)["source"]["name"] == "Otra hoja de casa"
    assert not any(line["chords"] for line in found[0]["sections"][1]["lines"])
    given = sources.best_of(found)["sections"]  # the verse the sheet does not write is sung to the same tune
    assert all(line["chords"] for part in given for line in part["lines"])
    assert not await sources.search(sources.Library(None), ours, others=[{**other, "guess": "new"}])
    assert sources.best_of([{**found[0], "fit": 0.25, "full": 1.0}])  # one verse of four, with its title
    assert not sources.best_of([{**found[0], "fit": 0.25, "full": 1.0, "match": 0.5}])
    assert not sources.best_of([{**found[0], "fit": 0.25, "full": 0.4}])
    assert not sources.best_of([{**found[0], "count": 1}])


# ---- recordings --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "written, ident",
    [
        ("https://www.youtube.com/watch?v=abcdefghijk&t=3", "abcdefghijk"),
        ("https://youtu.be/abcdefghijk?si=x", "abcdefghijk"),
        ("https://music.youtube.com/watch?v=abcdefghijk", "abcdefghijk"),
        ("https://youtube.com.example/watch?v=abcdefghijk", None),
        ("javascript:alert(1)", None),
    ],
)
def test_the_address_of_a_video(written, ident):
    assert (audio.chosen(written) or {}).get("id") == ident


def test_an_audio_file_has_to_come_by_https():
    found = audio.chosen("https://hojas.example/musica/la_gata.mp3")
    assert found["kind"] == "file" and found["title"] == "la gata"
    assert audio.chosen("http://hojas.example/la_gata.mp3") is None


@pytest.mark.parametrize(
    "author, name",
    [
        ("Musika: Ane Rekalde; Hitzak: Jon Lasa", "Ane Rekalde"),
        ("Herrikoia", ""),
        ("Ane Rekalde / Jon Lasa", "Ane Rekalde"),
    ],
)
def test_who_sings_it_is_told_from_what_the_sheet_says(author, name):
    assert audio.singer(author) == name


def test_the_recording_of_who_sings_it_goes_before_a_lesson_or_an_hour_of_songs():
    def video(ident, title, by, seconds):
        return {"kind": "youtube", "id": ident, "title": title, "by": by, "seconds": seconds}

    found = [
        video("a", "La gata (karaoke)", "Canta tú", 180),
        video("b", "La gata y otras 30 canciones", "Nadie", 3600),
        video("c", "Otra cosa", "Alguien", 200),
        video("d", "La gata", "Nadie - Topic", 190),
    ]
    ranked = audio.rank({"title": "La gata", "author": "Nadie"}, found)
    assert ranked[0]["id"] == "d" and ranked[0]["sure"]
    assert not next(one for one in ranked if one["id"] == "c")["sure"]


# ---- the server ---------------------------------------------------------------------------------------


@pytest.fixture
def house(aiohttp_client, tmp_path, monkeypatch):
    """A songbook that looks outside, where there is what `found` says for each title."""
    found = {}

    async def search(library, ours, asked="", *, others=None):
        return found_for(ours, found[asked or ours["title"]]) if (asked or ours["title"]) in found else []

    search = AsyncMock(side_effect=search)
    recording = {"kind": "youtube", "id": "abcdefghijk", "title": "La gata", "by": "Nadie", "seconds": 180}
    monkeypatch.setattr(sources, "search", search)
    monkeypatch.setattr(catalog.Catalog, "refresh", AsyncMock())
    monkeypatch.setattr(catalog.Catalog, "find", AsyncMock(return_value=([], True)))
    monkeypatch.setattr(sources.Library, "ready", AsyncMock(return_value=True))
    monkeypatch.setattr(sources.Library, "songs", [1], raising=False)
    monkeypatch.setattr(sources.Library, "__init__", lambda self, folder: setattr(self, "_coming", None))
    monkeypatch.setattr(audio.Audio, "pick", AsyncMock(return_value=recording))
    monkeypatch.setattr(audio.Audio, "about", AsyncMock(side_effect=lambda one: one))
    for name in ("CALM_SECONDS", "PAUSE_SECONDS", "HEAR_SECONDS"):
        monkeypatch.setattr(songs, name, 0)

    async def start(*texts, **state):
        before = Songs(tmp_path)
        for title, text in texts:
            before.add({"title": title, "sections": from_text(text)}, **state)
        assistant = SimpleNamespace(enabled=False, model="big", budget=Mock(), structured=AsyncMock())
        app = web.Application()
        app[TOOLBOX] = SimpleNamespace(hub=None)
        store = songs.setup(app, tmp_path, assistant, lambda: ZoneInfo("Europe/Madrid"), WEB, outside=True)
        client = await aiohttp_client(app)
        headers = {"Origin": str(client.make_url("/")).rstrip("/")}

        async def call(method, path, status=200, **body):
            response = await client.request(
                method, f"/api/songs{path}", headers=headers, json=None if method == "GET" else body
            )
            assert response.status == status, await response.text()
            return await response.json() if "json" in response.content_type else await response.text()

        return SimpleNamespace(store=store, call=call, assistant=assistant)

    return SimpleNamespace(start=start, found=found, search=search, folder=tmp_path)


async def until(done):
    async with asyncio.timeout(3):
        while not done():
            await asyncio.sleep(0.01)


async def test_a_song_with_no_chords_gets_the_ones_written_for_it_and_not_the_ai_s(house):
    house.found["La gata"] = SHEET
    home = await house.start(("La gata", WORDS))
    (kept,) = home.store.songs
    await until(lambda: kept.get("source"))
    assert kept["source"] == {
        "name": "Hojas",
        "url": "https://hojas.example/1",
        "title": "La gata",
        "artist": "Nadie",
    }
    assert "guess" not in kept and names(kept["sections"])[0][0] == ["C", "F", "G"]
    home.assistant.structured.assert_not_awaited()


async def test_what_the_ai_thought_of_is_changed_and_somebody_s_chords_only_get_an_offer(house):
    house.found.update({"La gata": SHEET, "Mía": SHEET})
    mine = SHEET.replace("[Am]", "[E]")
    home = await house.start(("La gata", "[Dm]" + WORDS), guess="new", offered=True)
    guessed = home.store.songs[0]
    await until(lambda: guessed.get("source"))
    assert "guess" not in guessed
    own = home.store.add({"title": "Mía", "sections": from_text(mine)})
    await until(
        lambda: (
            (house.folder / "beside.json").exists()
            and json.loads((house.folder / "beside.json").read_text()).get(own["id"], {}).get("found")
        )
    )
    answer = await home.call("GET", "")
    assert own["rev"] == 1 and names(own["sections"])[0][1][0] == "E"
    assert answer["tips"] == {own["id"]: 1}
    told = (await home.call("POST", f"/{own['id']}/tips"))["told"]
    assert told["tips"][0]["lines"][0]["edits"] == [{"at": 0, "name": "Am", "old": "E"}]
    await home.call("POST", f"/{own['id']}/tips", no=[told["tips"][0]["mark"]])
    assert (await home.call("GET", ""))["tips"] == {}


async def test_the_editor_looks_for_chords_with_what_it_has_and_keeps_whose_they_are(house, monkeypatch):
    home = await house.start(("La gata", SHEET))
    (kept,) = home.store.songs
    house.found["otra gata"] = SHEET
    (one,) = (await home.call("POST", f"/{kept['id']}/chords", words="otra gata"))["found"]
    assert one["same"] == 1 and one["count"] == 7 and one["sections"][0]["lines"][0]["text"].startswith("La gata")
    pasted = "[D]La gata del te[G]jado mira la [A]luna\n[Bm]y el gato del mo[G]lino no [A]tiene [D]cuna"
    (one,) = (await home.call("POST", f"/{kept['id']}/chords", text=pasted))["found"]
    assert one["key"] == "D" and one["source"] == "Pegado"
    assert "válido" in await home.call("POST", f"/{kept['id']}/chords", 400, url="http://192.168.1.10/hoja")
    await home.call("POST", f"/{kept['id']}/chords", 503, web=True)  # there is no AI in this house
    source = {"name": "Pegado", "url": "javascript:alert(1)", "title": "", "artist": ""}
    song_now = {**json.loads(json.dumps(kept)), "sections": one["sections"], "source": source}
    await home.call("PUT", f"/{kept['id']}", rev=kept["rev"], song=song_now)
    assert kept["source"] == {**source, "url": ""}
    del song_now["source"]  # an app that was open since before
    await home.call("PUT", f"/{kept['id']}", rev=kept["rev"], song=song_now)
    assert kept["source"]["name"] == "Pegado"
    await home.call("PUT", f"/{kept['id']}", rev=kept["rev"], song={**song_now, "source": None})
    assert "source" not in kept


async def test_every_song_gets_a_recording_once_and_whoever_takes_it_out_wants_none(house):
    home = await house.start(("La gata", SHEET))
    (kept,) = home.store.songs
    await until(lambda: "audio" in kept)
    assert kept["audio"]["id"] == "abcdefghijk" and kept["rev"] == 1
    await home.call("PUT", f"/{kept['id']}/audio", audio=None)
    home.store.save()
    await asyncio.sleep(0.05)
    assert kept["audio"] is None
    await home.call("PUT", f"/{kept['id']}/audio", audio="https://youtu.be/ABCDEFGHIJK")
    assert kept["audio"]["id"] == "ABCDEFGHIJK"
    await home.call("PUT", f"/{kept['id']}/audio", 400, audio="https://hojas.example/nada")


async def test_the_link_gives_nobody_the_sources_nor_the_recordings(house):
    home = await house.start(("La gata", SHEET))
    (kept,) = home.store.songs
    await until(lambda: "audio" in kept)
    home.store.credit(kept, {"name": "Hojas"})
    home.store.open_share(chords=True)
    token = home.store.share["token"]
    told = await home.call("POST", "/../songbook", token=token)
    assert "abcdefghijk" not in json.dumps(told) and "Hojas" not in json.dumps(told)


async def test_a_volume_added_to_the_connected_library_is_discovered(tmp_path, monkeypatch):
    library = sources.Library(tmp_path)
    (tmp_path / "kantak.pdf").touch()
    monkeypatch.setattr(library, "_index", lambda name: [{"book": name}])
    assert await library.ready() and library.songs == [{"book": "kantak"}]
    (tmp_path / "haurrak.pdf").touch()
    library._next = float("-inf")
    assert await library.ready()
    await library._coming
    assert library.songs == [{"book": "kantak"}, {"book": "haurrak"}]


async def test_late_search_cannot_overwrite_an_edit(house):
    started, finish = asyncio.Event(), asyncio.Event()

    async def delayed(library, ours, **kwargs):
        started.set()
        await finish.wait()
        return found_for(ours)

    house.search.side_effect = delayed
    home = await house.start(("La gata", WORDS))
    await asyncio.wait_for(started.wait(), 2)
    kept = home.store.songs[0]
    home.store.change(kept, song("[Dm]" + WORDS), kept["rev"])
    finish.set()
    await until(lambda: house.search.await_count >= 2)
    assert not kept.get("source") and names(kept["sections"])[0][0] == ["Dm"]


def test_unreviewed_guesses_disappear_once_even_in_trash_and_previous_readings(tmp_path):
    store = Songs(tmp_path)
    mine = store.add(song(SHEET))
    saved = json.loads(json.dumps(mine))
    old = store.add(song(SHEET), guess="known", rough=True, offered=True, save="stale")
    store.keep_before(old)
    gone = store.add(song(SHEET), guess="new")
    store.remove(gone)
    store = Songs(tmp_path)
    assert store.find(mine["id"]) == saved
    cleaned = store.find(old["id"])
    assert cleaned["rev"] == 2 and cleaned["key"] == ""
    assert not set(cleaned) & {"guess", "rough", "offered", "save"}
    assert not any(line["chords"] for p in cleaned["sections"] for line in p["lines"])
    assert store.go_back(cleaned) and "guess" not in cleaned
    assert "guess" not in store.bring_back(gone["id"])
    assert Songs(tmp_path).find(old["id"]) == cleaned


async def test_removing_attributed_chords_sticks_across_restart(house):
    house.found["La gata"] = SHEET
    home = await house.start(("La gata", WORDS))
    kept = home.store.songs[0]
    await until(lambda: kept.get("source"))
    home.store.change(kept, song(WORDS), kept["rev"])
    assert not kept.get("source") and kept.get("offered")
    assert not Songs(house.folder).bare()
    await home.call("POST", f"/{kept['id']}/play")
    await until(lambda: kept.get("source"))


def test_catalogue_links_are_ranked_by_artist_without_guessing_the_filename():
    page = """<tr><td>\n<a href="/aj/">Alguien</A></TD><td><ul class=b_main id=b_main0>
    <li id='r000' lcd='R-1'><a href="javascript:">La gata</a></li></ul></td></tr>
    <tr><td><a href="/jd/">Julia Diaz</A></TD><td><ul class=b_main id=b_main1>
    <li id='r001' lcd='R-1'>Otra luna</li><li id='r002' lcd='R-1'>La gata</li></ul></td></tr>
    <script>var hds=['jd','jd','aj'];var fns=[%s];</script>"""
    for files in (
        "'la_gata_2','otra_luna','la_gata'",
        "'la_gata','otra_luna','la_gata_2'",
    ):  # now one way, now the other
        links = catalog.ranked(catalog.lacuerda(page % files), ["la gata"], "Julia Díaz")
        assert [one["artist"] for one in links] == ["Julia Diaz", "Alguien"]
        assert links[0]["url"].startswith("https://acordes.lacuerda.net/jd/la_gata")
    assert not catalog.lacuerda(page % "'nada','nada','nada'")
    assert not catalog.ranked(links, ["Otra gata"], "Julia Díaz")
    assert catalog.variants("Agur Zuberoa (Nere etxea)") == ["agur zuberoa", "agur xiberua", "nere etxea", "nire etxea"]
    assert (
        catalog.acordesweb('<a href="/cancion/julia/la-gata" class="card"><div>La gata</div><div>Julia</div></a>')[0][
            "artist"
        ]
        == "Julia"
    )
    assert not catalog.acordesweb('<a href="https://mal.example/cancion/a/b">La gata</a>')


def test_failed_catalogue_preserves_links_and_does_not_forget_refusals(tmp_path):
    ours = song(WORDS)
    kept = beside.Beside(tmp_path)
    links = [catalog.link("Hojas", "https://hojas.example/1", "La gata")]
    kept.record(ours, links, True)
    assert kept.needs_links(ours)  # nobody has read those pages yet
    kept.put(ours, [])
    kept.put(ours, [], "web")
    kept.refuse(ours, ["one"])
    kept.record(ours, [], False)
    assert kept.links(ours) == links and not kept.needs_links(ours)
    assert kept.kept[ours["id"]]["no"] == ["one"]
    ours["title"] = "Otra"
    assert kept.needs_links(ours) and not kept.looked(ours) and not kept.links(ours)


async def test_indexed_links_survive_unavailable_search_sites(monkeypatch):
    directory = catalog.Catalog()
    eu = catalog.TAB + "/2017/01/euskal-kanten-estekak-e.html"
    ca = catalog.ACORDS + "/sitemap/cancons/1.xml"
    directory.index = directory._group(
        [eu, ca],
        [
            '<a href="http://www.kantuan.eus/a"><span>Agur Xiberua_1</span></a><a href="javascript:">Nada</a>',
            "<loc>https://www.acordscatala.cat/ca/julia/la-gata</loc>",
        ],
    )
    assert directory.indexed("Agur Zuberoa", "")[0]["url"].startswith(eu + "#:~:text=")
    monkeypatch.setattr(catalog, "page_of", AsyncMock(side_effect=TimeoutError))
    links, ok = await directory.find("La gata", "Julia")
    assert not ok and links[0]["name"] == "Acords Català" and links[0]["artist"] == "Julia"


async def test_a_catalogue_link_is_not_an_arrangement(house, monkeypatch):
    link = catalog.link("Archivo", "https://hojas.example/1", "La gata", "Julia")
    monkeypatch.setattr(catalog.Catalog, "find", AsyncMock(return_value=([link], True)))
    home = await house.start(("La gata", WORDS), guess="new")
    kept = home.store.songs[0]
    path = f"/{kept['id']}/chords"
    answer = await home.call("POST", path, refresh=True)
    assert answer["links"] == [link] and not answer["found"]
    assert not kept.get("guess") and not kept.get("source")
    assert not any(line["chords"] for part in kept["sections"] for line in part["lines"])
    pasted = await home.call("POST", path, url=link["url"], text=SHEET)
    assert pasted["found"][0]["source"] == "Archivo" and pasted["found"][0]["artist"] == "Julia"
    assert (await home.call("GET", ""))["references"] == {kept["id"]: 1}


async def test_open_session_only_protects_the_current_song(house, monkeypatch):
    playing = {}
    monkeypatch.setattr(songs.Live, "state", property(lambda self: playing))
    home = await house.start()
    house.found.update({"La gata": SHEET, "La gata (otra)": SHEET})
    now = home.store.add(song(WORDS))
    playing["song"] = now["id"]
    later = home.store.add(song(WORDS, title="La gata (otra)"))
    await until(lambda: later.get("source"))
    assert not now.get("source")
    playing.clear()
    home.store.save()
    await until(lambda: now.get("source"))


async def test_an_empty_error_of_lacuerda_means_it_has_no_such_song(aiohttp_client):
    async def search(request):
        said = {"nada": "", "roto": "<b>Fatal error</b>"}[request.query["exp"]]
        return web.Response(status=500, text=said, content_type="text/html")

    app = web.Application()
    app.router.add_get("/busca.php", search)
    client = await aiohttp_client(app)
    async with aiohttp.ClientSession() as session:
        assert await catalog.page_of(session, str(client.make_url("/busca.php?canc=1&exp=nada"))) == ""
        with pytest.raises(ValueError, match="status 500"):
            await catalog.page_of(session, str(client.make_url("/busca.php?canc=1&exp=roto")))
