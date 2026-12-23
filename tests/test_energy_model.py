"""What is counted each day is kept, and the model finds in the bills the part of the house nobody measures."""

import random
from datetime import date, timedelta

import pytest
from atalaya_server.bills import Bills
from atalaya_server.demo import DemoHub
from atalaya_server.energy_ledger import Ledger, backfill_heat
from atalaya_server.energy_model import GAS, HouseModel, Prior, Sample, days_of, fit, midnight, solve
from atalaya_server.gas import Gas, demo_gas
from atalaya_server.spending import Spending
from atalaya_server.tools import Toolbox

TODAY = date.today()


def iso(back):
    return (TODAY - timedelta(days=back)).isoformat()


def row(measured, basal=1.0, estimated=0.0, approx=0.0):
    return {"m": {"plug": measured}, "e": {"oven": estimated}, "a": approx, "b": basal}


def report(ledger, days=65):
    """A report of the last days, with what the ledger says of them."""
    keys = [iso(back) for back in range(days, -1, -1)]
    plug = [sum((ledger.days.get(k) or {"m": {}})["m"].values()) for k in keys]
    base = [(ledger.days.get(k) or {"b": 1.0})["b"] for k in keys]
    return {
        "days": keys,
        "consumers": [
            {"id": "plug", "method": "measured", "kwh": plug},
            {"id": "basal:x", "group": "basal", "method": "estimated", "kwh": base},
        ],
        "heating": [],
    }


def power_bill(first, last, kwh, **extra):
    return {"kind": "power", "start": first, "end": last, "total": round(kwh * 0.2 + 20, 2), "kwh": kwh, **extra}


def test_equations_are_solved_and_a_floor_holds():
    assert solve([[2, 1], [1, 3]], [5, 10]) == pytest.approx([1, 3])
    with pytest.raises(ValueError, match="singular"):
        solve([[1, 1], [1, 1]], [1, 2])
    found = fit([Prior("a", 0, 10, 0.0), Prior("b", 0, 10)], [Sample([1, 0], -5, 0.1), Sample([0, 1], 3, 0.1)])
    assert found.coef("a") == 0 and found.coef("b") == pytest.approx(3, abs=0.01)


def test_with_no_observations_the_model_is_what_was_supposed():
    assert fit(GAS, []).coefs == pytest.approx([p.mean for p in GAS])


def test_the_bills_say_what_has_no_meter():
    """A plug measures 4 to 8 kWh a day; the house uses 6 more that nobody counts, and the bills show it."""
    luck = random.Random(3)
    ledger, bills, whole = Ledger(None), Bills(None), {}
    for back in range(300, 0, -1):
        measured = luck.uniform(4, 8)
        ledger.days[iso(back)] = row(measured)
        whole[iso(back)] = measured + 1.0 + 6.0 + luck.gauss(0, 0.8)
    for back in range(300, 30, -30):
        used = sum(whole[iso(back - i)] for i in range(30))
        bills.add(power_bill(iso(back), iso(back - 29), round(used, 1)))
    model = HouseModel(ledger, bills).describe(report(ledger))
    power = model["power"]
    assert power["coefs"]["base"]["value"] == pytest.approx(6.0, abs=0.6)
    assert power["rest_day"] == pytest.approx(6.0, abs=0.6)
    assert power["day"] == pytest.approx(13.0, abs=1.2)
    assert power["error"]["model"] < 4 and power["error"]["n"] >= 7
    # A bill's days add up to the bill, counted and not.
    last = bills.bills[-1]
    days = report(ledger)["days"]
    inside = [i for i, d in enumerate(days[:-1]) if last["start"] <= d <= last["end"]]
    counted = report(ledger)["consumers"]
    total = sum(power["rest"][i] + sum(c["kwh"][i] for c in counted) for i in inside)
    assert len(inside) == 30 and total == pytest.approx(last["kwh"], abs=0.5)
    coming = next(n for n in model["next"] if n["kind"] == "power")
    assert coming["low"] < coming["cost"] < coming["high"]
    assert coming["start"] <= TODAY.isoformat() <= coming["end"]


def test_days_before_a_plug_was_there_are_not_days_at_zero():
    """The bill's days came before the plug: what it measures now is not counted again on top of the bill."""
    ledger, bills = Ledger(None), Bills(None)
    for back in range(8, 0, -1):
        ledger.days[iso(back)] = row(5.0)
    bills.add(power_bill(iso(39), iso(10), 300.0))  # 10 kWh a day: 5 the plug's, 1 the base, 4 of the rest
    power = HouseModel(ledger, bills).describe(report(ledger))["power"]
    assert power["rest_day"] == pytest.approx(4.0, abs=0.4)
    assert power["day"] == pytest.approx(10.0, abs=0.5)
    assert power["bills"][0]["known_days"] == 0 and power["bills"][0]["measured"] == pytest.approx(150)
    assert power["rest"][5] == pytest.approx(9.0, abs=0.3)  # a day of the bill, when the plug counted nothing


def test_the_hourly_curve_is_taken_day_by_day_and_the_bill_is_not_counted_twice():
    ledger, bills = Ledger(None), Bills(None)
    curve = {}
    for back in range(60, 2, -1):
        measured = 3.0 + back % 5
        ledger.days[iso(back)] = row(measured)
        curve[iso(back)] = measured + 1 + 5
    bills.add(power_bill(iso(50), iso(21), 360.0))
    house = HouseModel(ledger, bills, curve=lambda: curve, night=lambda: 120.0)
    power = house.describe(report(ledger))["power"]
    assert power["basis"] == "curve" and power["n"] == 58 and power["night_w"] == 120
    assert power["coefs"]["base"]["value"] == pytest.approx(5.0, abs=0.5)
    assert power["error"]["model"] < 5


def test_the_gas_is_split_in_heating_and_hot_water():
    ledger, gas, bills = Ledger(None), Gas(None, factor=11.7), Bills(None)
    burnt = 0.0
    for back in range(80, 0, -1):
        ledger.heat[iso(back)] = hours = float((back // 10) % 4)
        if back % 5 == 0:
            day = TODAY - timedelta(days=back)
            gas.readings.append({"id": str(back), "at": midnight(day), "m3": 100 + burnt / 11.7, "source": "manual"})
        burnt += 6 + 9 * hours  # hot water and hob, and the boiler's kWh an hour
    model = HouseModel(ledger, bills, gas).describe(report(ledger))["gas"]
    assert model["coefs"]["base"]["value"] == pytest.approx(6, abs=1.2)
    assert model["coefs"]["heating"]["value"] == pytest.approx(9, abs=0.7)
    assert gas.base_per_hour == pytest.approx(6 / 24 / 9, abs=0.01)
    assert model["error"]["model"] < model["error"]["naive"]


def test_the_water_goes_from_its_bills_alone():
    bills = Bills(None)
    for back, m3 in ((180, 16), (120, 15), (60, 17)):
        bills.add({"kind": "water", "start": iso(back), "end": iso(back - 59), "total": 70, "m3": m3})
    model = HouseModel(Ledger(None), bills).describe(report(Ledger(None)))
    assert model["power"] is None and model["gas"] is None
    assert model["water"]["coefs"]["base"]["value"] == pytest.approx(16 / 60, abs=0.02)
    coming = model["next"][0]
    assert coming["kind"] == "water" and coming["unit"] == "m³" and 13 < coming["used"] < 19


def test_a_day_is_written_once_and_a_new_plug_counts_from_its_first_figure(tmp_path):
    ledger = Ledger(tmp_path / "ledger.json")
    keys = [iso(back) for back in range(12, -1, -1)]

    def made(plug):
        return {
            "days": keys,
            "consumers": [
                {"id": "plug", "method": "measured", "kwh": plug},
                {"id": "oven", "method": "estimated", "kwh": [0.5] * 13},
                {"id": "light.a", "method": "approx", "group": "lights", "kwh": [0.25] * 13},
                {"id": "basal:fridge", "method": "estimated", "group": "basal", "kwh": [0.8] * 13},
            ],
            "heating": [{"hours_full": [2.0] * 13}],
        }

    assert ledger.ingest(made([0.0] * 9 + [3.0, 0.0, 3.0, 1.0]))
    assert iso(12) not in ledger.days and iso(0) not in ledger.days and len(ledger.days) == 8
    assert "plug" not in ledger.days[iso(5)]["m"]  # it was not there
    assert ledger.days[iso(3)] == {"m": {"plug": 3.0}, "e": {"oven": 0.5}, "a": 0.25, "b": 0.8}
    assert ledger.days[iso(2)]["m"] == {"plug": 0.0}  # it was, and used nothing
    assert ledger.heat[iso(8)] == 2.0 and iso(9) not in ledger.heat
    # A week later the recorder has forgotten: what was written stays.
    assert Ledger(tmp_path / "ledger.json").days == ledger.days
    assert not ledger.ingest(made([0.0] * 11 + [3.0, 1.0])) or ledger.days[iso(3)]["m"] == {"plug": 3.0}
    assert ledger.days[iso(3)]["m"] == {"plug": 3.0}


async def test_tado_is_asked_for_the_heating_of_the_days_before():
    spending = Spending(Toolbox(DemoHub()))

    class FakeTado:
        linked, days, rooms = True, {}, {"1": "Casa"}

        async def day(self, room, day):
            if day < TODAY - timedelta(days=3):
                return None  # the quota
            self.days[f"{room}|{day.isoformat()}"] = found = [[0.0, 7200.0, 0.5]]
            return found

    spending.tado = FakeTado()
    spending.rooms = lambda: {"climate.casa": "1"}
    ledger = Ledger(None)
    assert await backfill_heat(ledger, spending, TODAY - timedelta(days=10)) >= 2
    assert set(ledger.heat.values()) == {1.0}


async def test_the_demo_house_has_its_model():
    from atalaya_server.bills import demo_bills

    spending = Spending(Toolbox(DemoHub()), gas=demo_gas())
    spending.bills = demo_bills()
    spending.ledger = Ledger(None, fresh_days=70)
    spending.model = HouseModel(spending.ledger, spending.bills, spending.gas)
    house = (await spending.report())["house"]
    assert house["power"]["n"] == 18 and len(house["power"]["rest"]) == len((await spending.report())["days"]) - 1
    assert {n["kind"] for n in house["next"]} == {"power", "gas", "water"}
    assert days_of(TODAY, TODAY) == [TODAY]
