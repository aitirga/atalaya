"""The energy bills: what is kept, what they say about prices, and how gas and electricity take them."""

import json
import time
from datetime import date, timedelta
from pathlib import Path

import pytest
from atalaya_server import assistant_routes, bills
from atalaya_server.ai import Assistant
from atalaya_server.app import create_app
from atalaya_server.bill_reader import check, read_answer
from atalaya_server.bills import BillError, Bills, apply_gas, clean, demo_bills, derived, span
from atalaya_server.demo import DemoHub
from atalaya_server.gas import Gas
from atalaya_server.mcp import MCPServer
from atalaya_server.tools import Toolbox

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"
TODAY = date(2026, 12, 6)


def power(**extra):
    return {"kind": "power", "start": "2026-10-01", "end": "2026-10-31", "total": "48,90", "kwh": 270, **extra}


def test_a_bill_needs_its_period_its_total_and_its_energy():
    bill = clean(power(supplier="  Luz SA  "), TODAY)
    assert bill["total"] == 48.9 and bill["kwh"] == 270 and bill["supplier"] == "Luz SA"
    assert bill["source"] == "manual" and bill["m3"] is None
    with pytest.raises(BillError, match="electricity"):
        clean({**power(), "kind": "phone"}, TODAY)
    with pytest.raises(BillError, match="water"):
        clean({**power(), "kind": "water"}, TODAY)
    with pytest.raises(BillError, match="before it starts"):
        clean(power(end="2026-09-30"), TODAY)
    with pytest.raises(BillError, match="total"):
        clean(power(total=None), TODAY)
    with pytest.raises(BillError, match="kWh"):
        clean(power(kwh=""), TODAY)
    with pytest.raises(BillError, match="year"):
        clean(power(start="2025-01-01", end="2026-03-01"), TODAY)
    with pytest.raises(BillError, match="too far"):
        clean(power(start="2027-06-01", end="2027-06-30"), TODAY)
    with pytest.raises(BillError, match="number"):
        clean(power(total="mucho"), TODAY)


def test_a_gas_bill_takes_its_kwh_from_the_m3_and_its_readings_only_go_up():
    bill = clean(
        {"kind": "gas", "start": "2026-09-01", "end": "2026-10-31", "total": 60, "m3": 40, "factor": 11.5}, TODAY
    )
    assert bill["kwh"] == 460
    bill = clean({"kind": "gas", "start": "2026-09-01", "end": "2026-10-31", "total": 60, "m3": 10}, TODAY)
    assert bill["kwh"] == 117  # the usual factor when the bill does not print it
    with pytest.raises(BillError, match="meter"):
        clean({**bill, "reading_start": 120, "reading_end": 110}, TODAY)


def test_a_bill_splits_into_the_price_of_a_kwh_and_a_charge_a_day():
    # 100 kWh at 0.10 €, 10 € fixed and 2 € of meter, with 21 % on top: 26.62 € over 10 days.
    bill = clean(
        power(start="2026-11-01", end="2026-11-10", total=26.62, kwh=100, energy_cost=10, fixed_cost=10, other_cost=2),
        TODAY,
    )
    info = derived(bill)
    assert info["days"] == 10 and info["tax"] == 1.21
    assert info["price"] == pytest.approx(0.121)  # one more kWh, taxes included
    assert info["fixed_per_day"] == pytest.approx((26.62 - 12.1) / 10, abs=1e-3)
    assert info["kwh_per_day"] == 10 and info["cost_per_day"] == pytest.approx(2.662)
    plain = derived(clean(power(start="2026-11-01", end="2026-11-10", total=30, kwh=100), TODAY))
    assert plain["price"] == 0.3 and plain["fixed_per_day"] == 0 and plain["tax"] is None


def test_the_latest_bill_sets_the_terms_and_months_spread_the_bills(tmp_path):
    kept = Bills(tmp_path / "bills.json")
    kept.add(power(start="2026-09-15", end="2026-10-14", total=60, kwh=300))
    latest = kept.add(power(start="2026-10-15", end="2026-11-14", total=62, kwh=310))
    with pytest.raises(BillError, match="already"):
        kept.add(power(start="2026-10-15", end="2026-11-14", total=1, kwh=1))
    assert kept.terms("power")["bill"] == latest["id"] and kept.terms("gas") is None
    months = {m["month"]: m for m in kept.months()}
    assert months["2026-10"]["power"]["days"] == 31 and months["2026-10"]["power"]["whole"]
    assert months["2026-09"]["power"]["days"] == 16 and not months["2026-09"]["power"]["whole"]
    assert months["2026-10"]["power"]["cost"] == pytest.approx(14 * 2 + 17 * 2, abs=0.05)
    assert months["2026-10"]["gas"] is None
    again = Bills(tmp_path / "bills.json")
    assert [b["id"] for b in again.bills] == [b["id"] for b in kept.bills]
    assert (tmp_path / "bills.json").stat().st_mode & 0o777 == 0o600
    changed = again.update(latest["id"], {"total": 70})
    assert changed["total"] == 70 and changed["kwh"] == 310
    again.remove(latest["id"])
    assert again.terms("power")["until"] == "2026-10-14"
    with pytest.raises(BillError, match="no such"):
        again.remove(latest["id"])


def test_a_gas_bill_teaches_the_gas_its_prices_and_its_readings():
    kept, gas = Bills(None), Gas(None)
    end = date.today() - timedelta(days=5)
    start = end - timedelta(days=59)
    raw = {
        "kind": "gas",
        "start": start.isoformat(),
        "end": end.isoformat(),
        "total": 80,
        "energy_cost": 50,
        "fixed_cost": 12,
        "other_cost": 1,
        "m3": 60,
        "factor": 11.6,
        "reading_start": 1000,
        "reading_end": 1060,
    }
    bill = kept.add(raw)
    apply_gas(kept, gas, bill)
    assert gas.price_source == "bill" and gas.factor == 11.6
    assert gas.price_per_kwh == pytest.approx(kept.terms("gas")["price"])
    assert [(r["m3"], r["source"]) for r in gas.readings] == [(1000, "bill"), (1060, "bill")]
    apply_gas(kept, gas, bill)  # the same bill again: its readings are not kept twice
    assert len(gas.readings) == 2
    assert gas.readings[1]["at"] - gas.readings[0]["at"] == pytest.approx(60 * 86400 - 60, abs=3700)


def test_on_start_a_price_the_owner_typed_stands_but_a_new_bill_wins():
    kept, gas = Bills(None), Gas(None)
    gas.configure({"price_per_kwh": 0.09})
    end = date.today() - timedelta(days=5)
    bill = kept.add(
        {
            "kind": "gas",
            "start": (end - timedelta(days=30)).isoformat(),
            "end": end.isoformat(),
            "total": 40,
            "kwh": 400,
        }
    )
    apply_gas(kept, gas)
    assert gas.price_source == "manual" and gas.price_per_kwh == 0.09
    apply_gas(kept, gas, bill)
    assert gas.price_source == "bill" and gas.price_per_kwh == 0.1


def test_the_models_reading_is_only_a_draft():
    draft = read_answer(
        {"kind": "other", "start": "1 oct", "end": "2026-10-31", "total": "48", "kwh": 270, "sure": True}
    )
    assert draft["kind"] is None and not draft["sure"] and draft["start"] is None and draft["end"] == "2026-10-31"
    assert draft["total"] is None and draft["kwh"] == 270
    assert read_answer("nada")["sure"] is False


def test_the_demo_has_a_year_and_a_half_of_bills():
    demo = demo_bills(TODAY)
    assert sum(b["kind"] == "power" for b in demo.bills) == 18 and sum(b["kind"] == "gas" for b in demo.bills) == 9
    assert sum(b["kind"] == "water" for b in demo.bills) == 9 and 1 < demo.terms("water")["price"] < 4
    assert demo.terms("power")["until"] == "2026-11-30"
    assert 0.1 < demo.terms("power")["price"] < 0.25 and 0.05 < demo.terms("gas")["price"] < 0.12
    assert all(derived(b)["tax"] for b in demo.bills)


@pytest.fixture
async def client(aiohttp_client):
    toolbox = Toolbox(DemoHub())
    app = create_app(toolbox.hub, static_dir=WEB)
    assistant_routes.setup(app, toolbox, Assistant(toolbox, None), MCPServer(toolbox, "token"))
    bills.setup(app, Bills(None), gas=Gas(None), spending=app[assistant_routes.SPENDING])
    return await aiohttp_client(app)


def origin(client):
    return {"Origin": f"http://{client.host}:{client.port}"}


async def test_a_bill_added_prices_the_electricity(client):
    empty = await (await client.get("/api/bills", headers=origin(client))).json()
    assert empty["ok"] and empty["bills"] == [] and empty["terms"] == {"power": None, "gas": None, "water": None}
    before = await (await client.get("/api/spending", headers=origin(client))).json()
    assert before["price_source"] == "option"
    end = date.today() - timedelta(days=3)
    raw = power(
        start=(end - timedelta(days=29)).isoformat(),
        end=end.isoformat(),
        total=60,
        kwh=250,
        energy_cost=40,
        fixed_cost=9,
    )
    added = await client.post("/api/bills", json=raw, headers=origin(client))
    answer = await added.json()
    assert added.status == 200 and answer["bill"]["kind"] == "power" and len(answer["bills"]) == 1
    after = await (await client.get("/api/spending", headers=origin(client))).json()
    assert after["price_source"] == "bill" and after["price_per_kwh"] == answer["terms"]["power"]["price"]
    bad = await client.post("/api/bills", json={**raw, "total": None}, headers=origin(client))
    assert bad.status == 400
    gone = await client.delete(f"/api/bills/{answer['bill']['id']}", headers=origin(client))
    assert gone.status == 200 and (await gone.json())["bills"] == []
    assert (await client.delete("/api/bills/nope", headers=origin(client))).status == 404
    assert (await client.get("/api/bills", headers={"Sec-Fetch-Site": "cross-site"})).status == 403


def test_bill_readings_in_the_future_are_left_out():
    kept, gas = Bills(None), Gas(None)
    start = date.today() - timedelta(days=10)
    end = date.today() + timedelta(days=20)
    bill = kept.add(
        {
            "kind": "gas",
            "start": start.isoformat(),
            "end": end.isoformat(),
            "total": 30,
            "kwh": 300,
            "reading_start": 5,
            "reading_end": 9,
        }
    )
    apply_gas(kept, gas, bill)
    assert [r["m3"] for r in gas.readings] == [5] and gas.readings[0]["at"] < time.time()


# -- read by the model ---------------------------------------------------------------------------------


def told(kind="power", **extra):
    """What the model answers for a bill whose figures agree: printed between two readings, 30 days."""
    lines = {
        "power": [("Potencia", "fixed", 12.0), ("Consumo", "energy", 30.0), ("IVA", "tax", 8.82)],
        "gas": [("Fijo", "fixed", 10.0), ("Variable", "energy", 30.0), ("IVA", "tax", 8.4)],
        "water": [("Quota", "fixed", 15.0), ("Consum", "energy", 20.0), ("Residus", "other", 15.0)],
    }[kind]
    use = {
        "power": {"kwh": 250.0, "p1": 60.0, "p2": 70.0, "p3": 120.0},
        "gas": {"kwh": 466.4, "m3": 40.0, "factor": 11.66, "reading_start": 100, "reading_end": 140},
        "water": {"m3": 12.0, "reading_start": 80, "reading_end": 92},
    }[kind]
    return {
        "kind": kind,
        "start": "2026-10-11",
        "end": "2026-11-10",
        "days": 30,
        "number": f"{kind}-1",
        "supplier": "Luz SA",
        "total": round(sum(line[2] for line in lines), 2),
        **use,
        "lines": [{"label": a, "group": b, "amount": c} for a, b, c in lines],
        "sure": True,
        "note": "",
        **extra,
    }


@pytest.mark.parametrize("kind", ["power", "gas", "water"])
def test_a_bill_whose_figures_agree_is_kept_on_its_own(kind):
    kept = Bills(None)
    result = kept.receive(read_answer(told(kind)), "pdf")
    assert result["status"] == "added" and result["bill"]["source"] == "pdf" and not kept.reviews
    info = derived(kept.bills[0])
    assert info["days"] == 30 and span(kept.bills[0])[0] == date(2026, 10, 12)  # the 11th was the bill before's
    assert info["unit"] == ("m³" if kind == "water" else "kWh") and info["price"] > 0
    assert kept.months()[0][kind]["days"] == 20


@pytest.mark.parametrize(
    ("wrong", "problem"),
    [
        ({"total": 60.82}, "sum"),
        ({"days": 45}, "days"),
        ({"p3": 20.0}, "periods"),
        ({"kwh": None}, "missing"),
        ({"kwh": 9000.0, "p1": None}, "price"),
        ({"sure": False}, "unsure"),
    ],
)
def test_a_bill_whose_figures_do_not_agree_waits_for_the_owner(wrong, problem):
    kept = Bills(None)
    draft = read_answer(told(**wrong))
    assert problem in check(draft)
    result = kept.receive(draft, "mail")
    assert result["status"] == "review" and problem in result["review"]["problems"] and not kept.bills


def test_the_meter_of_a_bill_has_to_give_its_m3():
    assert "meter" in check(read_answer(told("gas", reading_end=170)))
    assert "meter" in check(read_answer(told("gas", kwh=700.0)))
    assert "meter" in check(read_answer(told("water", reading_end=99)))


def test_an_advert_is_not_a_bill():
    kept = Bills(None)
    assert kept.receive(read_answer(told(kind="power") | {"kind": "other"}), "mail")["status"] == "not_a_bill"
    assert not kept.bills and not kept.reviews


def test_the_pdf_of_a_bill_that_came_by_mail_completes_it(tmp_path):
    kept = Bills(tmp_path / "bills.json")
    mail = told("gas", m3=None, factor=None, reading_start=None, reading_end=None, number=None, days=None)
    assert kept.receive(read_answer(mail), "mail")["status"] == "added"
    assert derived(kept.bills[0])["days"] == 30  # unsaid: its first date is taken as the bill before's
    pdf = b"%PDF-1.4 the bill"
    result = kept.receive(read_answer(told("gas")), "pdf", pdf, "application/pdf")
    assert result["status"] == "updated" and len(kept.bills) == 1
    assert kept.bills[0]["reading_end"] == 140 and kept.bills[0]["source"] == "pdf"
    assert kept.known(pdf) is kept.bills[0]
    assert (kept.folder / kept.bills[0]["file"]).read_bytes() == pdf
    assert (kept.folder / kept.bills[0]["file"]).stat().st_mode & 0o777 == 0o600
    assert kept.receive(read_answer(told("gas")), "pdf", pdf, "application/pdf")["status"] == "duplicate"
    kept.remove(kept.bills[0]["id"])
    assert not list(kept.folder.iterdir())  # and the document goes with it


def test_another_bill_for_the_same_days_waits_and_the_owner_settles_it(tmp_path):
    kept = Bills(tmp_path / "bills.json")
    kept.receive(read_answer(told()), "pdf")
    other = told(number="power-2", total=62.82)
    other["lines"][1]["amount"] = 42.0
    review = kept.receive(read_answer(other), "pdf", b"%PDF-2", "application/pdf")["review"]
    assert review["problems"] == ["overlap"]
    assert Bills(tmp_path / "bills.json").reviews[0]["id"] == review["id"]
    kept.remove(kept.bills[0]["id"])
    bill = kept.add({**review["draft"], "review": review["id"]})
    assert not kept.reviews and bill["source"] == "pdf" and bill["file"] == review["file"]
    kept.receive(read_answer(told(number="power-3", total=1.0)), "pdf")
    kept.forget_review(kept.reviews[0]["id"])
    with pytest.raises(BillError, match="no such"):
        kept.forget_review("nope")


def test_lines_that_no_longer_say_what_the_figures_do_are_dropped():
    kept = Bills(None)
    bill = kept.receive(read_answer(told()), "pdf")["bill"]
    assert len(bill["lines"]) == 3
    assert len(kept.update(bill["id"], {"supplier": "Otra"})["lines"]) == 3
    assert kept.update(bill["id"], {"energy_cost": 31})["lines"] == []


def test_a_gas_bill_without_readings_still_measures_its_days():
    kept, gas = Bills(None), Gas(None)
    mail = told("gas", m3=None, factor=None, reading_start=None, reading_end=None)
    bill = kept.receive(read_answer(mail), "mail")["bill"]
    apply_gas(kept, gas, bill)
    (since, until, kwh) = gas.billed[0]
    assert kwh == 466.4 and until - since == 30 * 86400
    bounds = [since - 86400 + i * 86400 for i in range(33)]
    burned, measured, rate = gas.per_day(bounds, [1.0] * 32)
    assert sum(burned[1:31]) == pytest.approx(466.4, abs=0.1) and all(measured[1:31])
    assert not measured[0] and burned[31] == pytest.approx(466.4 / 30, abs=0.1) and rate


class Model:
    """The assistant, answering what it is told to and counting how often it is asked."""

    enabled, model = True, "test"

    def __init__(self, *answers):
        self.answers, self.asked = list(answers), []
        self.budget = type("Budget", (), {"take": lambda *_: None})()

    async def _post(self, _path, body, _seconds=None):
        self.asked.append(body)
        text = json.dumps(self.answers.pop(0))
        return {"output": [{"type": "message", "content": [{"type": "output_text", "text": text}]}]}


async def test_a_pdf_is_read_kept_and_given_back(aiohttp_client, tmp_path):
    toolbox = Toolbox(DemoHub())
    app = create_app(toolbox.hub, static_dir=WEB)
    assistant_routes.setup(app, toolbox, Assistant(toolbox, None), MCPServer(toolbox, "token"))
    model = Model(told(), told(total=1.0, number="x", start="2026-08-10", end="2026-09-09"))
    kept = Bills(tmp_path / "bills.json")
    bills.setup(app, kept, gas=Gas(None), spending=app[assistant_routes.SPENDING], assistant=model)
    client = await aiohttp_client(app)
    headers = {**origin(client), "Content-Type": "application/pdf"}

    async def send(body, **changed):
        return await client.post("/api/bills/import", data=body, headers={**headers, **changed})

    answer = await (await send(b"%PDF-1")).json()
    assert answer["result"]["status"] == "added" and answer["terms"]["power"]["price"]
    sent = model.asked[0]["input"][0]["content"][1]
    assert sent["type"] == "input_file" and model.asked[0]["store"] is False
    assert (await (await send(b"%PDF-1")).json())["result"]["status"] == "duplicate"
    assert len(model.asked) == 1  # the same document is not paid for twice
    waiting = await (await send(b"%PDF-2")).json()
    assert waiting["result"]["status"] == "review" and waiting["reviews"][0]["file"] is True
    got = await client.get(f"/api/bills/{answer['result']['bill']['id']}/file", headers=origin(client))
    assert got.status == 200 and await got.read() == b"%PDF-1" and got.content_type == "application/pdf"
    assert (await client.get("/api/bills/nope/file", headers=origin(client))).status == 404
    review = waiting["reviews"][0]["id"]
    gone = await client.delete(f"/api/bills/reviews/{review}", headers=origin(client))
    assert (await gone.json())["reviews"] == []
    assert (await send(b"x", **{"Content-Type": "text/html"})).status == 415
    assert (await send(b"%PDF-3", Origin="http://elsewhere")).status == 403
