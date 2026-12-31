"""The chords of a page of the web, the agent that finds them and the pictures of the songs."""

import io
import json
import os
import subprocess
import time
from types import SimpleNamespace
from unittest.mock import AsyncMock

import aiohttp
import pytest
from aiohttp import web
from atalaya_server.songs import agent, art, catalog, pages, sources
from atalaya_server.songs.music import clean_song, from_text
from PIL import Image

WORDS = "La gata del tejado\nmira la luna llena\nsueña con un barco\ncargado de sirenas"
PAGE = """<html><head><title>La gata - Acordes</title><script>var a = "<pre>Am</pre>";</script></head><body>
<p>Cejilla en el traste 2</p><pre><b>C</b>        <b>G7</b>
La gata del tejado
<b>Am</b>            <b>F</b>
mira la luna llena
<b>C</b>          <b>G7</b>
sueña con un barco
<b>F</b>          <b>C</b>
cargado de sirenas
e|--0--3--5--|
</pre></body></html>"""


def song(text=WORDS, **state):
    return clean_song({"title": "La gata", "author": "", "sections": from_text(text), **state}) | {"id": "a" * 12}


@pytest.fixture
async def site(aiohttp_server, monkeypatch):
    """A site of the web, here: `pages` are its answers, `asked` what it was asked for."""
    asked: list[str] = []
    answers: dict[str, tuple[int, str, bytes, dict[str, str]]] = {}

    async def answer(request):
        asked.append(request.path)
        status, kind, body, headers = answers.get(request.path, (404, "text/plain", b"", {}))
        return web.Response(status=status, content_type=kind, body=body, headers=headers)

    app = web.Application()
    app.router.add_get("/{path:.*}", answer)
    server = await aiohttp_server(app)
    for module in (pages, agent):
        monkeypatch.setattr(module, "_may_open", lambda url: url.startswith(f"http://127.0.0.1:{server.port}/"))

    def put(path, body, kind="text/html", status=200, **headers):
        answers[path] = (status, kind, body if isinstance(body, bytes) else body.encode(), headers)

    return SimpleNamespace(
        put=put, asked=asked, url=lambda path: str(server.make_url(path)), pages=pages.Pages(aiohttp.TCPConnector)
    )


async def test_a_page_gives_its_chords_as_they_sound_and_none_of_its_tabs(site):
    site.put("/gata", PAGE)
    sheet = await site.pages.open(site.url("/gata"), song())
    assert sheet["title"] == "La gata - Acordes" and sheet["source"] == "127.0.0.1"
    (one,) = sources.over(song(), [sheet])
    assert one["fit"] == one["full"] == 1.0 and one["count"] == 8
    assert [chord["name"] for chord in one["sections"][0]["lines"][0]["chords"]] == ["D", "A7"]  # with its capo
    assert await site.pages.open(site.url("/gata#abajo"), song())
    assert site.asked == ["/robots.txt", "/gata"]  # once


@pytest.mark.parametrize(
    "rules, status, read",
    [
        ("User-agent: *\nDisallow: /otra", 200, True),
        ("User-agent: *\nDisallow: /", 200, False),
        ("User-agent: songbook\nDisallow: /ga", 200, False),
        ("no", 404, True),
        ("no", 403, False),
        ("no", 503, False),
    ],
)
async def test_a_page_is_read_only_where_its_site_lets_programs(site, rules, status, read):
    site.put("/robots.txt", rules, "text/plain", status)
    site.put("/gata", PAGE)
    if read:
        assert await site.pages.open(site.url("/gata"), song())
        return
    with pytest.raises(pages.PageError, match="does not let"):
        await site.pages.open(site.url("/gata"), song())
    assert site.asked == ["/robots.txt"]


async def test_a_page_never_leads_into_the_house(site):
    site.put("/gata", "", status=302, Location="http://192.168.1.1/")
    with pytest.raises(pages.PageError, match="not an address"):
        await site.pages.open(site.url("/gata"), song())
    site.put("/nada", "<p>Solo la letra de la gata del tejado</p>")
    with pytest.raises(pages.PageError, match="no chords"):
        await site.pages.open(site.url("/nada"), song())
    assert await site.pages.sheets([catalog.link("Hojas", site.url("/no"), "La gata")], song()) == []
    # As it is at home, a name that is of this machine or of its network reaches nothing.
    home = pages.Pages()
    with pytest.raises(pages.PageError):
        await home.open(site.url("/gata").replace("127.0.0.1", "localhost"), song())


async def test_a_song_is_found_inside_a_whole_songbook(site, monkeypatch):
    leaf = "    C        G7\n    La gata del tejado\n    Am            F\n    mira la luna llena\n"
    more = "    C          G7\n    sueña con un barco\n    F          C\n    cargado de sirenas\n"
    book = "\f".join(
        ["Índice\nLa gata"] + ["C  G\nOtra canción de un perro muy grande"] * 30 + [leaf, more] + ["Fin"] * 9
    )
    done = SimpleNamespace(stdout=book.encode())
    monkeypatch.setattr(pages.subprocess, "run", lambda *_, **__: done)
    site.put("/libro.pdf", b"%PDF-1.7 ...", "application/pdf")
    (one,) = sources.over(song(), [await site.pages.open(site.url("/libro.pdf") + "#page=32", song())])
    assert one["fit"] == 1.0 and one["count"] == 8
    with pytest.raises(pages.PageError, match="not in it"):
        await site.pages.open(site.url("/libro.pdf"), song("El tren de la costa pasa\ncon todas sus ventanas"))
    monkeypatch.setattr(
        pages.subprocess, "run", lambda *_, **__: (_ for _ in ()).throw(subprocess.TimeoutExpired("a", 1))
    )
    site.put("/otro.pdf", b"%PDF-1.7 ...", "application/pdf")
    with pytest.raises(pages.PageError, match="did not answer"):
        await site.pages.open(site.url("/otro.pdf"), song())


async def test_the_agent_only_says_where_and_is_told_how_well_each_page_goes(site):
    site.put("/gata", PAGE)
    site.put("/perro", PAGE.replace("La gata del tejado", "El perro").replace("mira la luna llena", "ladra"))
    directory = SimpleNamespace(
        find=AsyncMock(return_value=([catalog.link("Hojas", site.url("/perro"), "La gata")], True))
    )
    said = {}

    async def structured(prompt, text, schema, *, plan, web, **_):
        assert "La gata del tejado" in text and web == "required" and "never with chords" in prompt
        tools = {tool.name: tool for tool in plan["tools"]}
        said["found"] = await tools["catalogues"].run({"title": "La gata", "artist": ""})
        said["good"] = await tools["check_page"].run({"url": site.url("/gata")})
        said["none"] = await tools["check_page"].run({"url": site.url("/no")})
        return {"title": "", "author": "", "pages": [site.url("/gata"), site.url("/no")], "note": "Está en Hojas."}

    sheets, links, note = await agent.chords(SimpleNamespace(structured=structured), directory, site.pages, song())
    assert [sheet["url"] for sheet in sheets] == [site.url("/gata")] and note == "Está en Hojas."
    assert [link["url"] for link in links] == [site.url("/no")]  # it cannot be read here: somebody may look at it
    told = json.loads(said["good"][0])
    assert told["covers"] == "100 %" and told["chords"] == 8
    assert said["found"][1] and said["none"] == ("it answered 404", False)


async def test_without_a_plan_the_pages_it_names_are_read_afterwards(site):
    site.put("/gata", PAGE)
    told = {"title": "", "author": "", "pages": [site.url("/gata"), "http://10.0.0.1/"], "note": ""}
    key = SimpleNamespace(structured=AsyncMock(return_value=told))
    sheets, links, _ = await agent.chords(key, SimpleNamespace(), site.pages, song())
    assert [sheet["url"] for sheet in sheets] == [site.url("/gata")] and not links


def picture(size=(1536, 1024), color="red"):
    raw = io.BytesIO()
    Image.new("RGB", size, color).save(raw, "PNG")
    return raw.getvalue()


@pytest.mark.parametrize("size", [(1536, 1024), (1024, 1024), (900, 1400)])
def test_a_picture_is_kept_in_two_sizes_of_the_same_shape(tmp_path, size):
    name = art.keep(picture(size), tmp_path / "art")
    assert art.NAME.fullmatch(name)
    sizes = {path.name: Image.open(path).size for path in (tmp_path / "art").iterdir()}
    assert sizes == {f"{name}.webp": (1080, 720), f"{name}-s.webp": (480, 320)}
    art.remove(name, tmp_path / "art")
    assert not list((tmp_path / "art").iterdir())


def test_a_broken_picture_is_only_a_wrong_value(tmp_path):
    for raw in (b"", b"no image", picture()[:900]):
        with pytest.raises((OSError, ValueError)):
            art.keep(raw, tmp_path / "art")


def test_the_pictures_of_the_last_day_are_counted(tmp_path):
    for _ in range(3):
        old = art.keep(picture((60, 40)), tmp_path)
    assert art.lately(tmp_path) == 3
    long_ago = time.time() - 90_000
    os.utime(tmp_path / f"{old}-s.webp", (long_ago, long_ago))
    assert art.lately(tmp_path) == 2
