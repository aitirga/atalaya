"""The gas meter: its readings, and the gas of each day spread by how hard the heating worked."""

import pytest
from atalaya_server.gas import BASE_PER_HOUR, Gas, GasError
from atalaya_server.tado import parse_energy

DAY = 86400.0
NOW = 1_800_000_000.0


def test_a_meter_only_goes_up(tmp_path):
    gas = Gas(tmp_path / "gas.json")
    gas.add(1500, NOW - 10 * DAY, now=NOW)
    gas.add(1540.25, NOW - DAY, now=NOW)
    with pytest.raises(GasError, match="cannot go down"):
        gas.add(1499, NOW, now=NOW)
    with pytest.raises(GasError, match="cannot have gone down"):
        gas.add(1600, NOW - 5 * DAY, now=NOW)  # more than what it read four days later
    with pytest.raises(GasError):
        gas.add("mil", now=NOW)
    with pytest.raises(GasError):
        gas.add(1600, NOW + DAY, now=NOW)  # the future
    again = Gas(tmp_path / "gas.json")
    assert [r["m3"] for r in again.readings] == [1500, 1540.25]
    again.remove(again.readings[0]["id"])
    assert len(Gas(tmp_path / "gas.json").readings) == 1


def test_the_gas_between_two_readings_goes_to_the_days_that_heated_most():
    gas = Gas(None, factor=10.0)
    bounds = [NOW + i * DAY for i in range(5)]  # four days
    gas.readings = [{"id": "a", "at": bounds[0], "m3": 100.0}, {"id": "b", "at": bounds[2], "m3": 110.0}]
    work = [3.0, 1.0, 2.0, 0.0]  # hours at full power each day
    kwh, measured, rate = gas.per_day(bounds, work)
    base = BASE_PER_HOUR * 24
    # 100 kWh in the first two days, in proportion to their work (plus a little for the hot water).
    assert kwh[0] == pytest.approx(100 * (3 + base) / (4 + 2 * base), abs=0.01)
    assert kwh[0] + kwh[1] == pytest.approx(100, abs=0.01)
    assert measured == [True, True, False, False]
    # After the last reading, the same rate per hour at full power.
    assert rate == pytest.approx(100 / (4 + 2 * base), abs=0.01)
    assert kwh[2] == pytest.approx(rate * (2 + base), abs=0.01) and kwh[3] == pytest.approx(rate * base, abs=0.01)


def test_one_reading_gives_no_estimate():
    gas = Gas(None, readings=[{"id": "a", "at": NOW, "m3": 100.0}])
    kwh, measured, rate = gas.per_day([NOW, NOW + DAY], [2.0])
    assert kwh == [0.0] and measured == [False] and rate is None


def test_the_price_is_the_owners_or_tados():
    gas = Gas(None)
    gas.tariff(0.09)
    assert gas.price_per_kwh == 0.09
    gas.configure({"price_per_kwh": 0.065, "factor": 11.6})
    gas.tariff(0.09)  # the owner's price wins
    assert (gas.price_per_kwh, gas.factor) == (0.065, 11.6)
    with pytest.raises(GasError):
        gas.configure({"factor": 50})


def test_tados_estimate_is_read_from_its_answer():
    assert parse_energy(
        {"details": {"totalConsumption": 42.5, "totalCostInCents": 3120}, "unit": "m3", "currency": "EUR"}
    ) == {
        "consumption": 42.5,
        "unit": "m3",
        "cost": 31.2,
        "currency": "EUR",
    }
    assert parse_energy({"something": "else"}) is None


def test_the_meter_photo_answer_is_built_from_the_digits():
    from atalaya_server.ai import meter_answer

    read = meter_answer({"whole": "01234", "decimals": "567", "sure": True, "note": ""})
    assert read == {"m3": 1234.567, "sure": True, "note": "", "digits": "01234,567"}
    assert meter_answer({"whole": "0 1 2 3 4", "decimals": "", "sure": True, "note": ""})["m3"] == 1234
    nothing = meter_answer({"whole": "", "decimals": "", "sure": True, "note": "no es un contador"})
    assert nothing["m3"] is None and nothing["note"] == "no es un contador"


def test_a_meter_photo_that_goes_down_or_jumps_is_not_sure():
    from atalaya_server.ai import meter_answer

    last = {"at": NOW - DAY, "m3": 1230.0}
    fine = meter_answer({"whole": "01234", "decimals": "567", "sure": True, "note": ""}, last, now=NOW)
    assert fine["sure"] is True
    lower = meter_answer({"whole": "01229", "decimals": "000", "sure": True, "note": ""}, last, now=NOW)
    assert lower["sure"] is False and "1230" in lower["note"]
    jump = meter_answer({"whole": "12345", "decimals": "000", "sure": True, "note": ""}, last, now=NOW)
    assert jump["sure"] is False


async def test_the_whole_photo_reaches_the_model(aiohttp_client, tmp_path):
    # A phone's photo arrives in many chunks: all of them go to the model, not just the first.
    import base64
    import json

    from atalaya_server import assistant_routes
    from atalaya_server.app import create_app
    from atalaya_server.demo import DemoHub
    from atalaya_server.mcp import MCPServer
    from atalaya_server.tools import Toolbox
    from test_assistant import TOKEN, WEB, FakeAssistant, origin, reply

    hub = DemoHub()
    toolbox = Toolbox(hub)
    answer = {"whole": "01234", "decimals": "567", "sure": True, "note": ""}
    assistant = FakeAssistant(toolbox, [reply(json.dumps(answer))])
    app = create_app(hub, static_dir=WEB, language="es")
    assistant_routes.setup(app, toolbox, assistant, MCPServer(toolbox, TOKEN), gas=Gas(tmp_path / "gas.json"))
    client = await aiohttp_client(app)
    photo = bytes(range(256)) * (3 * 1024 * 1024 // 256)  # 3 MB, more than aiohttp's 1 MB default body

    async def chunks():
        for start in range(0, len(photo), 64 * 1024):
            yield photo[start : start + 64 * 1024]

    response = await client.post(
        "/api/gas/photo", data=chunks(), headers={**origin(client), "Content-Type": "image/jpeg"}
    )
    body = await response.json()
    assert response.status == 200, body
    assert body["m3"] == 1234.567
    sent = assistant.sent[0][1]["input"][0]["content"][1]["image_url"]
    assert base64.b64decode(sent.split(",", 1)[1]) == photo

    too_big = bytes(9 * 1024 * 1024)
    response = await client.post(
        "/api/gas/photo", data=too_big, headers={**origin(client), "Content-Type": "image/jpeg"}
    )
    assert response.status == 413
