"""Private reports must never enter the house's shared expenses or accept client file paths."""

import asyncio
import io
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zipfile import ZipFile

import pytest
from aiohttp import web
from atalaya_server import expense_reader, expenses
from atalaya_server.expense_excel import export
from atalaya_server.viewer import Viewer
from PIL import Image

BASE = "/api/expenses"
HEADER = dict(
    title="Travel",
    manager="Manager",
    date="2026-03-01",
    payment="VISA",
    name="Owner",
    direction="",
    number="007",
    project="Project",
    director="Director",
)
LINE = dict(
    date="2026-02-28", amount=25.50, currency="USD", rate=0.95, category="Comidas", concept="A & B", review=False
)


def test_local_input():
    result = expense_reader.offline(None, "Taxi ayer 18,50 €", "2026-03-01")
    assert result["date"] == "2026-02-28" and result["amount"] == 18.5
    assert result["category"] == "Transporte" and result["review"]
    assert not expenses.complete(expenses.fields({**LINE, "rate": 0}))


@pytest.fixture
async def api(aiohttp_client, tmp_path):
    (tmp_path / "profile.json").write_text(
        json.dumps(dict(projects=[], archive=[dict(id="prior", archive=True, title="old", payment="VISA")]))
    )
    (tmp_path / "prior.xlsx").write_bytes(b"untouched")
    ai = SimpleNamespace(enabled=True, budget=Mock(), structured=AsyncMock(return_value=LINE))
    app = web.Application()
    expenses.setup(app, tmp_path, ai, local_demo=True)
    client = await aiohttp_client(app)
    return client, ai, {"Origin": str(client.make_url("/"))}


async def test_owner_only(aiohttp_client, monkeypatch, tmp_path):
    from atalaya_server import assistant_routes

    app = web.Application()
    expenses.setup(app, tmp_path, None)
    monkeypatch.setattr(assistant_routes, "_viewer", AsyncMock(return_value=Viewer(person="person.other")))
    client = await aiohttp_client(app)
    for path in ("", "/a/excel", "/a/items/b/0"):
        assert (await client.get(BASE + path)).status == 403


async def test_capture(api, tmp_path):
    client, ai, headers = api
    assert (await client.get(BASE, headers={"Origin": "https://other.invalid"})).status == 403
    assert (await client.post(BASE, json=HEADER)).status == 403
    assert await (await client.get(BASE + "/prior/excel")).read() == b"untouched"
    assert (await client.delete(BASE + "/prior", headers=headers)).status == 404

    async def create(path, **kwargs):
        result = await client.post(path, headers=headers, **kwargs)
        assert result.status == 200
        return (await result.json())["id"]

    path = BASE + "/" + await create(BASE, json=HEADER)
    assert (await client.get(path + "/excel")).status == 409
    raw = io.BytesIO()
    Image.new("RGB", (30, 40), "blue").save(raw, "PNG")
    key = await create(path + "/items", data=raw.getvalue())
    url = path + "/items/" + key
    for _ in range(50):
        state = await (await client.get(BASE)).json()
        item = state["reports"][0]["items"][0]
        if not item.get("pending"):
            break
        await asyncio.sleep(0.01)
    assert item["concept"] == "A & B" and not item["review"]
    assert ai.structured.await_args.kwargs["image"].startswith("data:image/jpeg;base64,")
    assert "Manager" not in str(ai.structured.await_args)
    assert state["choices"][0]["number"] == "007"
    assert (await client.get(url + "/0")).content_type == "image/jpeg"
    assert (await client.put(url, headers=headers, json={**LINE, "pages": ["prior.xlsx"]})).status == 200
    assert not (await client.get(url + "/0")).content_type.startswith("application")
    assert (await client.delete(url, headers=headers)).status == 200
    assert not list(tmp_path.glob("*.jpg")) and (tmp_path / "prior.xlsx").exists()
    for _ in range(15):
        await create(path + "/items", json=LINE)
    assert (await client.post(path + "/items", json=LINE, headers=headers)).status == 409


def test_excel(tmp_path):
    # A minimal structural fixture keeps the real template and signature off the repository.
    cells = "".join(
        f'<c r="{c}{n}" s="0"><f>0</f><v>0</v></c>' for n in range(1, 32) for c in "ABCDEFGHIJKLMNOPQRSTUVW"
    )
    with ZipFile(tmp_path / "template.xlsx", "w") as z:
        z.writestr("xl/worksheets/sheet1.xml", f"<worksheet>{cells}</worksheet>")
        z.writestr("xl/styles.xml", '<numFmts count="0"></numFmts><cellXfs count="1"><xf numFmtId="0"/></cellXfs>')
        z.writestr("xl/_rels/workbook.xml.rels", "<Relationships/>")
        z.writestr("xl/workbook.xml", '<sheet name="Hoja1"/>')
        z.writestr("[Content_Types].xml", "<Types></Types>")
    (tmp_path / "signature.png").write_bytes(b"test")
    Image.new("RGB", (30, 40)).save(tmp_path / "page.jpg")
    item = dict(LINE, pages=["page.jpg"], number="", project="", director="")
    with ZipFile(io.BytesIO(export(tmp_path, dict(HEADER, items=[item])))) as z:
        sheet = z.read("xl/worksheets/sheet1.xml").decode()
        assert 'r="K30" s="0"><f>0</f><v>24.225</v>' in sheet
        assert "(1) A &amp; B" in sheet and "007" in sheet and "Director" in sheet
        assert z.read("xl/media/image1.png") == b"test"
        assert z.read("xl/media/receipt1.jpeg") == (tmp_path / "page.jpg").read_bytes()
        assert b"Justificantes" in z.read("xl/workbook.xml")


def test_initial_import_is_bounded_and_write_once(tmp_path, monkeypatch):
    import base64
    import hashlib

    monkeypatch.setattr(expenses, "TEMPLATE_SHA", hashlib.sha256(b"v3").hexdigest())
    files = {"signature.png": base64.b64encode(b"\x89PNG\r\n\x1a\n").decode(), "template.xlsx": "djM="}
    payload = {"profile": {"archive": [], "projects": []}, "files": files}
    with pytest.raises(web.HTTPBadRequest):
        expenses.install_profile(tmp_path, dict(payload, files={**files, "../drafts.json": "e30="}))
    expenses.install_profile(tmp_path, payload)
    assert (tmp_path / "template.xlsx").read_bytes() == b"v3"
    with pytest.raises(web.HTTPConflict):
        expenses.install_profile(tmp_path, payload)
