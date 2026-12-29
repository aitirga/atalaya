"""Private housing statements must not change the live household group."""

from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from atalaya_server import assistant_routes, housing
from atalaya_server.viewer import Viewer

URL = "/api/split/housing"
CSV = """Who paid,Amount,Currency,For whom,Split amounts,Purpose,Date & time,Type
Ana,8.35,EUR,Leo;Ana,3.10;5.25,Mesa,2025-11-03 14:25:00,expense
Leo,20,EUR,Ana;Leo,10;10,Sofá,2025-11-04 18:07:20,expense
Leo,1,EUR,Ana,1,,2025-11-04 19:25:00,expense
Leo,0,EUR,Ana;Leo,0;0,Suelo,2025-11-05 00:01:00,expense
"""


@pytest.mark.parametrize("encoding", ["utf-16", "utf-8-sig", "utf-8"])
def test_export_with_exact_shares(encoding):
    result = housing.statement(CSV.encode(encoding))
    assert result["members"] == [
        dict(name="Ana", paid=835, share=1625, transfers=0, balance=-790),
        dict(name="Leo", paid=2100, share=1310, transfers=0, balance=790),
    ]
    assert [r["purpose"] for r in result["rows"]] == ["Suelo", "", "Sofá", "Mesa"]
    assert result["rows"][0]["date"] == "2025-11-05T00:01:00"


@pytest.mark.parametrize("bad", ["3.10;5.24", "3.10;5.251", "8.35", "0;NaN", "-3;11.35"])
def test_invalid_split(bad):
    with pytest.raises(ValueError, match="Fila 2"):
        housing.statement(CSV.replace("3.10;5.25", bad).encode())


async def test_private_import(aiohttp_client, tmp_path, monkeypatch):
    app = web.Application()
    housing.setup(app, tmp_path)
    viewer = AsyncMock(return_value=Viewer(person="person.other"))
    monkeypatch.setattr(assistant_routes, "_viewer", viewer)
    client = await aiohttp_client(app)
    headers = {"Origin": str(client.make_url("/"))}
    for method in ["GET", "POST", "PUT", "PATCH"]:
        assert (await client.request(method, URL, headers=headers)).status == 403
    viewer.return_value = Viewer(person="person.owner", everyone=True)
    assert (await client.get(URL, headers={"Origin": "https://other.invalid"})).status == 403
    assert (await client.put(URL, data=CSV)).status == 403
    assert (await (await client.get(URL)).json())["statement"] is None
    private = tmp_path / "housing.json"
    shared = tmp_path / "split.json"
    shared.write_text("unchanged")
    preview = await (await client.post(URL, data=CSV.encode("utf-16"), headers=headers)).json()
    assert not private.exists()
    headers["If-Match"] = f'"{preview["revision"]}"'
    saved = await (await client.put(URL, data=CSV, headers=headers)).json()
    assert saved["statement"] == preview["statement"]
    assert private.stat().st_mode & 0o777 == 0o600
    assert (await client.put(URL, data=CSV, headers=headers)).status == 409
    headers["If-Match"] = f'"{saved["revision"]}"'
    assert await (await client.put(URL, data=CSV, headers=headers)).json() == saved
    for bad in ["", CSV.replace("Leo", "Eva"), CSV.replace("EUR", "USD"), CSV.replace("Ana;Leo", "Ana;Eva")]:
        assert (await client.put(URL, data=bad, headers=headers)).status == 400
    response = await client.get(URL)
    assert response.headers["Cache-Control"] == "no-store"
    assert await response.json() == saved
    payment = "Ana,5,EUR,Leo,5,Pago,2025-11-06 13:15:00,transfer\n"
    updated = await (await client.put(URL, data=CSV + payment, headers=headers)).json()
    assert len(updated["statement"]["rows"]) == 5
    assert updated["statement"]["members"][0]["balance"] == -290
    assert shared.read_text() == "unchanged"


async def test_edit_expense_record_payment_and_replace(aiohttp_client, tmp_path):
    app = web.Application()
    housing.setup(app, tmp_path, local_demo=True)
    client = await aiohttp_client(app)
    headers = {"Origin": str(client.make_url("/"))}

    async def write(body, expected=200):
        result = await client.patch(URL, headers=headers, json=body)
        assert result.status == expected
        if expected == 200:
            data = await result.json()
            headers["If-Match"] = f'"{data["revision"]}"'
            return data["statement"]

    original = await (await client.post(URL, data=CSV, headers=headers)).json()
    headers["If-Match"] = f'"{original["revision"]}"'
    saved = await (await client.put(URL, data=CSV, headers=headers)).json()
    expense = dict(type="expense", payer="Leo", purpose="Desk", day="2026-03-15", amount=901, firstShare=451)
    await write(expense, 409)
    headers["If-Match"] = f'"{saved["revision"]}"'
    for patch in (
        dict(firstShare=-1),
        dict(firstShare=902),
        dict(amount=0),
        dict(payer="Eve"),
        dict(index=-1),
        dict(amount=1.5),
        dict(day="invalid"),
        dict(type="other"),
    ):
        await write({**expense, **patch}, 400)
    result = await write(expense)
    assert result["rows"][0]["shares"] == {"Ana": 451, "Leo": 450}
    assert result["members"][0]["balance"] == -1241
    result = await write(dict(expense, index=0, firstShare=300))
    assert len(result["rows"]) == 5
    assert result["members"][0]["balance"] == -1090
    result = await write(dict(index=0, delete=True))
    assert result["members"][0]["balance"] == -790
    payment = dict(type="transfer", payer="Ana", amount=790, day="2026-04-04")
    result = await write(payment)
    assert [m["balance"] for m in result["members"]] == [0, 0]
    assert result["members"][0]["paid"] == 835
    assert result["rows"][0]["shares"] == {"Leo": 790}
    assert (await client.put(URL, data=CSV, headers=headers)).status == 409
    assert (await client.put(URL + "?replace=yes", data=CSV, headers=headers)).status == 200
    assert (tmp_path / "housing.previous.json").exists()
