"""What the agents publish: only with their token, read only by Aitor, and never with the house's origin."""

from __future__ import annotations

import io
import json
import sys
import zipfile
from pathlib import Path
from urllib.parse import urlsplit

import aiohttp
import pytest
from aiohttp import web
from atalaya_server import reports as module
from atalaya_server.access import COOKIE, Access
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.nutrition.records import AITOR, GERARD
from atalaya_server.reports import TICKETS, Reports

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))
import atalaya_publica  # noqa: E402

NAME = "casa.example.com"
PAGE = b"<!doctype html><script src=a.js></script><img src=img/a.png>"


def zipped(**files) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w") as archive:
        for name, body in files.items():
            archive.writestr(name.replace("__", "/").replace("_DOT_", "."), body)
    return out.getvalue()


SITE = zipped(index_DOT_html=PAGE, a_DOT_js=b"1", img__a_DOT_png=b"png", data_DOT_json=b"{}")


class House:
    def __init__(self, session, access, reports, home, public):
        self.session, self.access, self.reports = session, access, reports
        self.urls = {False: f"http://127.0.0.1:{home}", True: f"http://127.0.0.1:{public}"}

    def ask(self, method, path, *, outside=True, token=None, cookie=None, headers=None, **kwargs):
        headers = {**({"Host": NAME} if outside else {}), **(headers or {})}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if cookie:
            headers["Cookie"] = f"{COOKIE}={cookie}"
        return self.session.request(method, self.urls[outside] + path, headers=headers, allow_redirects=False, **kwargs)

    async def publish(self, body=SITE, name="site.zip", key="uno", **more):
        query = {"name": name, "project": "prueba", "key": key, "title": "Uno", **more}
        async with self.ask("POST", "/api/informes", token=self.reports.token, params=query, data=body) as r:
            return r.status, await r.json()

    def let_in(self, person):
        _, cookie = self.access._admit("un móvil", person, "203.0.113.9")
        return cookie


@pytest.fixture
async def house(tmp_path):
    hub = DemoHub()
    hub.states.update({AITOR: {"s": "home", "a": {}}, GERARD: {"s": "home", "a": {}}})
    hub.unrecognised_person = None
    hub.people_devices = {}
    access = Access(hub, None, NAME, 0)
    app = create_app(hub, static_dir=ROOT / "atalaya" / "web", access=access)
    (tmp_path / "informes").mkdir()
    reports = Reports(tmp_path / "informes")
    module.setup(app, reports, hub)
    runner = web.AppRunner(app)
    await runner.setup()
    ports = []
    for _ in range(2):
        site = web.TCPSite(runner, "127.0.0.1", 0)
        await site.start()
        ports.append(site._server.sockets[0].getsockname()[1])
    access.port = ports[1]
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
        yield House(session, access, reports, *ports)
    await runner.cleanup()


async def test_only_the_token_publishes_and_it_opens_nothing_else(house):
    status, said = await house.publish()
    assert status == 200 and said["item"]["files"] == 4
    assert said["item"]["url"] == f"https://{NAME}/informes/{said['item']['id']}/"
    aitor = house.let_in(AITOR)
    for more, expected in (({}, 403), ({"token": "no"}, 401), ({"cookie": aitor}, 403)):
        async with house.ask("POST", "/api/informes?name=a.html&project=p", data=b"x", **more) as r:
            assert r.status == expected, more
    origin = {"Origin": f"https://{NAME}"}
    async with house.ask("POST", "/api/informes?name=a.html&project=p", data=b"x", cookie=aitor, headers=origin) as r:
        assert r.status == 401
    token = house.reports.token
    for path in ("/", "/api/health", "/informes", "/api/informesx", "/api/access", f"/informes/{said['item']['id']}/"):
        async with house.ask("GET", path, token=token) as r:
            assert r.status == 401, path
    async with house.ask("GET", "/api/informes", token=token) as r:
        assert [i["title"] for i in (await r.json())["items"]] == ["Uno"]
    async with house.ask("GET", f"/api/informes/{said['item']['id']}/index.html", token=token) as r:
        assert await r.read() == PAGE and r.content_type == "application/octet-stream"
    assert len(house.reports.items) == 1


async def test_only_aitor_reads_and_the_page_has_no_origin(house):
    item = (await house.publish())[1]["item"]
    where = f"/informes/{item['id']}/"
    for path in ("/informes", where):
        async with house.ask("GET", path) as r:
            assert r.status == 401  # the page that asks to be let in
        for cookie in (house.let_in(GERARD), house.let_in(None)):
            async with house.ask("GET", path, cookie=cookie) as r:
                assert r.status == 403
        async with house.ask("GET", path, outside=False) as r:  # somebody on the Wi-Fi nobody recognises
            assert r.status == 403
    aitor = house.let_in(AITOR)
    async with house.ask("GET", "/informes", cookie=aitor) as r:
        assert r.status == 200 and "Uno" in await r.text()
    async with house.ask("GET", where, cookie=aitor) as r:
        assert r.status == 302
        page = r.headers["Location"]
    assert page.startswith(TICKETS)
    async with house.ask("GET", page, cookie=aitor, headers={"Sec-Fetch-Dest": "document"}) as r:
        policy = r.headers["Content-Security-Policy"]
        assert await r.read() == PAGE and r.content_type == "text/html"
    assert "sandbox allow-scripts" in policy and "allow-same-origin" not in policy
    own = page.rsplit("/", 1)[0] + "/"
    assert f"connect-src http://{NAME}{own} data: blob:;" in policy
    # Its own files go without a cookie, which the browser does not send from a page without an origin.
    async with house.ask("GET", own + "img/a.png", headers={"Sec-Fetch-Dest": "image"}) as r:
        assert await r.read() == b"png"
    # The address alone, copied to another browser, opens nothing.
    for headers in ({}, {"Sec-Fetch-Dest": "document"}, {"Sec-Fetch-Dest": "iframe"}):
        async with house.ask("GET", page, headers=headers) as r:
            assert r.status == 403
    async with house.ask("GET", page, cookie=house.let_in(GERARD)) as r:
        assert r.status == 403
    for wrong in ("../item.json", "%2e%2e/item.json", "..%2fitem.json", "%2e%2e%2f%2e%2e%2ftoken", "no.png"):
        async with house.ask("GET", own + wrong, cookie=aitor, headers={"Sec-Fetch-Dest": "image"}) as r:
            assert r.status == 404, wrong


async def test_a_ticket_ends_and_is_of_one_report_and_one_edition(house):
    first = (await house.publish())[1]["item"]
    second = (await house.publish(key="dos"))[1]["item"]
    image = {"Sec-Fetch-Dest": "image"}
    ticket = house.reports.ticket(first["id"])
    forged = [ticket[:-1] + ("0" if ticket[-1] != "0" else "1"), second["id"] + ticket[16:], "x", first["id"]]
    for bad in forged:
        async with house.ask("GET", f"{TICKETS}{bad}/a.js", headers=image) as r:
            assert r.status == 404, bad
    async with house.ask("GET", f"{TICKETS}{ticket}/a.js", headers=image) as r:
        assert r.status == 200
    now = house.reports.clock()
    house.reports.clock = lambda: now + module.TICKET_SECONDS + 5
    async with house.ask("GET", f"{TICKETS}{ticket}/a.js", headers=image) as r:
        assert r.status == 404
    async with house.ask("GET", f"{TICKETS}{ticket}/", cookie=house.let_in(AITOR)) as r:
        assert r.status == 302 and r.headers["Location"] == f"/informes/{first['id']}/"
    house.reports.clock = lambda: now
    again = (await house.publish(zipped(index_DOT_html=b"nuevo")))[1]["item"]
    assert again["id"] == first["id"] and again["files"] == 1 and again["created"] == first["created"]
    async with house.ask("GET", f"{TICKETS}{ticket}/a.js", headers=image) as r:
        assert r.status == 404


async def test_what_cannot_be_kept_leaves_what_there_was(house, monkeypatch):
    item = (await house.publish())[1]["item"]
    link = io.BytesIO()
    with zipfile.ZipFile(link, "w") as archive:
        entry = zipfile.ZipInfo("index.html")
        entry.external_attr = 0o120777 << 16
        archive.writestr(entry, "/etc/passwd")
    up = io.BytesIO()
    with zipfile.ZipFile(up, "w") as archive:
        archive.writestr("../fuera.html", "x")
    for body in (b"no es un zip", zipped(), link.getvalue(), up.getvalue(), b""):
        status, said = await house.publish(body)
        assert status == 400 and said["error"], body[:20]
    monkeypatch.setattr(module, "MAX_TOTAL", item["bytes"] + 10)
    assert (await house.publish(zipped(index_DOT_html=b"0" * 5000), key="otro"))[0] == 400
    monkeypatch.setattr(module, "MAX_UPLOAD", 100)
    async with house.ask(
        "POST", "/api/informes?name=a.html&project=p", token=house.reports.token, data=b"0" * 200
    ) as r:
        assert r.status == 413
    folder = house.reports.folder
    assert sorted(p.name for p in folder.iterdir()) == sorted([item["id"], "signing", "token"])
    assert not (folder.parent / "fuera.html").exists()
    # And a restart finds it, with the same token.
    kept = Reports(folder)
    assert kept.items == house.reports.items and kept.token == house.reports.token
    assert (folder / "token").stat().st_mode & 0o777 == 0o600


async def test_wrong_tokens_from_an_address_are_soon_turned_away(house):
    said = []
    for _ in range(module.WRONG_TOKENS[0] + 2):
        async with house.ask("GET", "/api/informes", token="no") as r:
            said.append(r.status)
    assert said[0] == 401 and said[-1] == 429
    assert (await house.publish())[0] == 200


async def test_taking_one_off_is_the_tokens_or_aitors_from_our_own_page(house):
    item = (await house.publish())[1]["item"]
    where, aitor, origin = f"/api/informes/{item['id']}", house.let_in(AITOR), {"Origin": f"https://{NAME}"}
    for headers in ({}, {"Origin": "null"}, {"Origin": "https://evil.example"}):
        async with house.ask("DELETE", where, cookie=aitor, headers=headers) as r:
            assert r.status == 403
    async with house.ask("DELETE", where, cookie=house.let_in(GERARD), headers=origin) as r:
        assert r.status == 401
    async with house.ask("DELETE", where, cookie=aitor, headers=origin) as r:
        assert r.status == 200
    assert not house.reports.items and not (house.reports.folder / item["id"]).exists()
    item = (await house.publish())[1]["item"]
    async with house.ask("DELETE", f"/api/informes/{item['id']}", token=house.reports.token) as r:
        assert r.status == 200


async def test_the_token_is_handed_out_only_at_home_and_to_aitor(house):
    aitor, origin = house.let_in(AITOR), {"Origin": f"https://{NAME}"}
    async with house.ask("POST", "/api/informes/clave", cookie=aitor, headers=origin) as r:
        assert r.status == 403
    home = {"Origin": house.urls[False]}
    async with house.ask("POST", "/api/informes/clave", outside=False, headers=home) as r:
        assert r.status == 403
    house.access.hub.people_devices = {"127.0.0.1": AITOR}
    async with house.ask("POST", "/api/informes/clave", outside=False) as r:
        assert r.status == 403
    async with house.ask("POST", "/api/informes/clave", outside=False, headers=home) as r:
        assert (await r.json()) == {"ok": True, "token": house.reports.token, "url": f"https://{NAME}"}


async def test_a_pdf_goes_to_the_browsers_viewer_and_loose_files_get_a_list(house):
    aitor = house.let_in(AITOR)
    pdf = (await house.publish(b"%PDF-1.7", "informe.pdf", "pdf"))[1]["item"]
    async with house.ask("GET", f"/informes/{pdf['id']}/", cookie=aitor) as r:
        page = r.headers["Location"]
    async with house.ask("GET", page, cookie=aitor) as r:
        assert r.content_type == "application/pdf" and "Content-Security-Policy" not in r.headers
    loose = (await house.publish(zipped(a_DOT_csv=b"1,2", b_DOT_png=b"p"), key="sueltos"))[1]["item"]
    assert loose["entry"] == "index.html" and loose["files"] == 2
    async with house.ask("GET", f"{TICKETS}{house.reports.ticket(loose['id'])}/", cookie=aitor) as r:
        assert 'href="a.csv"' in await r.text()


async def test_the_command_publishes_a_folder_without_its_hidden_files(house, tmp_path, monkeypatch, capsys):
    import asyncio

    folder = tmp_path / "medidas"
    (folder / ".git").mkdir(parents=True)
    for name in ("index.html", "a.csv", ".env", ".git/config"):
        (folder / name).write_text(name)
    config = tmp_path / "conf" / "publica.json"
    monkeypatch.setattr(atalaya_publica, "CONFIG", config)
    house.access.hub.people_devices = {"127.0.0.1": AITOR}

    async def run(*args):
        monkeypatch.setattr(sys, "argv", ["atalaya-publica", *args])
        await asyncio.to_thread(atalaya_publica.main)
        return capsys.readouterr().out

    home = house.urls[False]
    said = await run("setup", home, "--url", home)
    assert house.reports.token not in said and config.stat().st_mode & 0o777 == 0o600
    item = json.loads(await run("add", str(folder), "--project", "prueba", "--title", "Medición ñ", "--json"))
    assert item["title"] == "Medición ñ" and item["key"] == "medidas" and item["files"] == 2
    assert urlsplit(item["url"]).netloc == NAME
    assert "Se lee: index.html, 10 bytes" in await run("check", item["id"])
    assert item["id"] in await run("list")
    (folder / "fuera").symlink_to(config)
    with pytest.raises(SystemExit):
        await run("add", str(folder))
    await run("rm", item["id"])
    assert not house.reports.items


async def test_assets_is_the_same_private_catalogue_and_downloads_are_attachments(house):
    item = (await house.publish(title="</template><script>alert()</script>"))[1]["item"]
    owner, other = house.let_in(AITOR), house.let_in(GERARD)
    download = f"/assets/{item['id']}/download"
    for path in ("/assets", "/assets/", "/informes/", download):
        async with house.ask("GET", path, token=house.reports.token) as response:
            assert response.status == 401
        async with house.ask("GET", path, cookie=other) as response:
            assert response.status == 403
        async with house.ask("GET", path, cookie=owner) as response:
            assert response.status == 200 and "no-store" in response.headers["Cache-Control"]
            if path == download:
                assert response.content_type == "application/octet-stream"
                assert response.headers["Content-Disposition"].startswith("attachment;")
                with zipfile.ZipFile(io.BytesIO(await response.read())) as archive:
                    assert archive.read("index.html") == PAGE and archive.read("img/a.png") == b"png"
                    assert len(archive.namelist()) == 4
            else:
                body = await response.text()
                assert item["url"] in body and "&lt;script&gt;alert()" in body and "__BUILD__" not in body
    item = (await house.publish(PAGE, "página.html", "page"))[1]["item"]
    async with house.ask("GET", f"/assets/{item['id']}/download", cookie=owner) as response:
        assert response.headers["Content-Disposition"].endswith("p%C3%A1gina.html")
        assert response.content_type == "application/octet-stream" and await response.read() == PAGE


async def test_assets_edit_persists_and_a_stale_page_cannot_overwrite_or_delete(house):
    item = (await house.publish())[1]["item"]
    path = f"/api/informes/{item['id']}"
    owner = house.let_in(AITOR)
    headers = {"Origin": f"https://{NAME}", "If-Match": f'"{item["revision"]}"'}
    edit = {"title": " Nuevo ", "note": "con tabla", "group": "Mediciones"}
    async with house.ask("PATCH", path, cookie=owner, json=edit) as response:
        assert response.status == 403
    async with house.ask("PATCH", path, cookie=house.let_in(GERARD), headers=headers, json=edit) as response:
        assert response.status == 401
    for invalid in ({"project": "otro"}, {"key": "other"}, {"title": "  "}, {"note": []}):
        async with house.ask("PATCH", path, cookie=owner, headers=headers, json=invalid) as response:
            assert response.status == 400
    async with house.ask("PATCH", path, cookie=owner, headers=headers, json=edit) as response:
        changed = (await response.json())["item"]
        assert changed["title"] == "Nuevo" and changed["url"] == item["url"]
        assert changed["group"] == edit["group"] and changed["note"] == edit["note"]
    assert Reports(house.reports.folder).items[item["id"]]["title"] == "Nuevo"
    for method in ("PATCH", "DELETE"):
        async with house.ask(method, path, cookie=owner, headers=headers, json=edit) as response:
            assert response.status == 412
    headers["If-Match"] = f'"{changed["revision"]}"'
    await house.publish()
    async with house.ask("DELETE", path, cookie=owner, headers=headers) as response:
        assert response.status == 412 and item["id"] in house.reports.items
