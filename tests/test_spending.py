"""What the house spends: meters, appliances and the heating worked out from its thermostat."""

from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from atalaya_server import assistant_routes
from atalaya_server.ai import Assistant
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.mcp import MCPServer
from atalaya_server.spending import (
    find_meters,
    heaters,
    heating_hours,
    heating_level,
    heating_segments,
    meter_deltas,
    watts,
    window,
)
from atalaya_server.tools import Toolbox

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"
MADRID = ZoneInfo("Europe/Madrid")


def test_only_a_climate_that_just_heats_is_a_heater():
    states = {
        "climate.calefaccion": {"s": "heat", "a": {"hvac_modes": ["off", "heat"]}},
        "climate.aire": {"s": "heat", "a": {"hvac_modes": ["off", "heat", "cool", "auto"]}},
        "climate.radiador": {"s": "auto", "a": {"hvac_modes": ["off", "auto", "heat"]}},
    }
    assert heaters(states) == ["climate.calefaccion", "climate.radiador"]


@pytest.mark.parametrize(
    ("state", "current", "target", "action", "level"),
    [
        ("heat", 21.0, 21.0, None, 0.0),  # at its set point: the boiler rests
        ("heat", 21.5, 21.0, None, 0.0),
        ("heat", 20.9, 21.0, None, 0.33),  # just short of it: low
        ("heat", 20.5, 21.0, None, 0.67),  # half a degree short: medium
        ("heat", 18.0, 21.0, None, 1.0),  # far below: high
        ("off", 15.0, 21.0, None, 0.0),
        ("heat", None, 21.0, None, 0.0),
        ("heat", 21.0, 21.0, "heating", 1.0),  # a thermostat that says so is believed
        ("heat", 18.0, 21.0, "idle", 0.0),
    ],
)
def test_how_hard_a_heater_works(state, current, target, action, level):
    assert heating_level(state, current, target, action) == level


def test_the_heating_is_a_run_of_segments_without_the_idle_ones():
    rows = [
        (0.0, "heat", 19.0, 21.0, None),  # before the window: flat out
        (600.0, "heat", 20.0, 21.0, None),  # still flat out: the same segment
        (1200.0, "heat", 20.6, 21.0, None),
        (1800.0, "heat", 21.2, 21.0, None),  # warm: nothing
        (2400.0, "heat", 20.8, 21.0, None),
    ]
    segments = heating_segments(rows, 300.0, 3000.0)
    assert segments == [[300.0, 1200.0, 1.0], [1200.0, 1800.0, 0.67], [2400.0, 3000.0, 0.33]]
    on, full = heating_hours(segments, [0.0, 1800.0, 3600.0])
    assert on == [0.42, 0.17] and full == [0.36, 0.06]


def test_a_device_is_one_meter_with_its_power_and_its_lifetime_counter():
    entities = {
        "sensor.aire_potencia": {"device": "Aire Salón", "area": "salon", "platform": "addhon"},
        "sensor.aire_energia_total": {"device": "Aire Salón", "area": "salon", "platform": "addhon"},
        "sensor.aire_energia": {"device": "Aire Salón", "area": "salon", "platform": "addhon"},
        "sensor.aire_energia_semana": {"device": "Aire Salón", "area": "salon", "platform": "utility_meter"},
        "sensor.lavadora_energy_this_month": {"device": "Lavadora", "area": "galeria", "platform": "lg_thinq"},
        "sensor.temperatura": {"device": "Aire Salón", "area": "salon", "platform": "addhon"},
    }
    energy = {"device_class": "energy", "unit_of_measurement": "kWh", "state_class": "total_increasing"}
    states = {
        "sensor.aire_potencia": {"s": "0.64", "a": {"device_class": "power", "unit_of_measurement": "kW"}},
        "sensor.aire_energia_total": {"s": "412", "a": energy},
        "sensor.aire_energia": {"s": "12", "a": energy},
        "sensor.aire_energia_semana": {"s": "3", "a": energy},
        "sensor.lavadora_energy_this_month": {"s": "4514", "a": {**energy, "unit_of_measurement": "Wh"}},
        "sensor.temperatura": {"s": "21", "a": {"device_class": "temperature", "unit_of_measurement": "°C"}},
    }
    [meter] = find_meters(entities, states, skip={"sensor.lavadora_energy_this_month"})  # the washer is an appliance
    assert (meter.name, meter.energy, meter.power) == (
        "Aire Salón",
        "sensor.aire_energia_total",
        "sensor.aire_potencia",
    )
    assert watts(states, meter.power) == 640.0
    assert watts(states, "sensor.nothing") is None


def test_a_meter_counts_what_it_went_up_by_each_day_and_skips_its_resets():
    h = 3600.0
    changes = [(0.0, "100"), (h, "101.5"), (2 * h, "0.5"), (3 * h, "2"), (4 * h, "unavailable"), (5 * h, "2.5")]
    assert meter_deltas(changes, [0.0, 2.5 * h, 6 * h], "kWh") == [1.5, 2.0]
    assert meter_deltas([(0.0, "1000"), (h, "3000")], [0.0, 2 * h], "Wh") == [2.0]


def test_a_meter_that_rises_faster_than_any_device_could_is_not_believed():
    # The air conditioners' integration gave Wh as kWh until it was fixed: 4 "kWh" every 16 minutes.
    q = 16 * 60.0
    changes = [(0.0, "17254"), (q, "17258"), (2 * q, "17262"), (3 * q, "7.838"), (4 * q, "7.841"), (5 * q, "7.844")]
    assert meter_deltas(changes, [0.0, 6 * q], "kWh") == [pytest.approx(0.006)]
    # Slow rises of the old readings, after a gap, would pass for real ones: what came before the new unit is out.
    slow = [(0.0, "17356"), (4 * 3600.0, "17359"), (5 * 3600.0, "17.36"), (6 * 3600.0, "17.422")]
    assert meter_deltas(slow, [0.0, 7 * 3600.0], "kWh") == [pytest.approx(0.062)]
    # A real reset (a new meter, to nothing) keeps what was counted before it.
    reset = [(0.0, "50"), (3600.0, "52"), (7200.0, "0.001"), (10800.0, "1")]
    assert meter_deltas(reset, [0.0, 11000.0], "kWh") == [pytest.approx(2.999)]
    # A counter that was offline for a day and caught up is believed: 9 kWh over 24 h is a heater's.
    assert meter_deltas([(0.0, "10"), (86400.0, "19")], [0.0, 90000.0], "kWh") == [9.0]


def test_the_report_runs_from_the_first_of_last_month_to_now():
    now = datetime(2026, 12, 2, 7, 30, tzinfo=MADRID)
    days, bounds = window(now)
    assert days[0] == date(2026, 11, 1) and days[-1] == date(2026, 12, 2) and len(days) == 32
    assert len(bounds) == len(days) + 1 and bounds[-1] == now.timestamp()
    assert bounds[1] - bounds[0] == 86400
    january = window(datetime(2027, 1, 15, 12, tzinfo=MADRID))[0]
    assert january[0] == date(2026, 12, 1)


@pytest.fixture
async def client(aiohttp_client):
    toolbox = Toolbox(DemoHub())
    app = create_app(toolbox.hub, static_dir=WEB)
    assistant_routes.setup(app, toolbox, Assistant(toolbox, None), MCPServer(toolbox, "token"))
    return await aiohttp_client(app)


def origin(client):
    return {"Origin": f"http://{client.host}:{client.port}"}


async def test_the_demo_house_reports_what_it_spends(client):
    answer = await (await client.get("/api/spending", headers=origin(client))).json()
    assert answer["ok"] and answer["price_per_kwh"] > 0
    consumers = {item["name"]: item for item in answer["consumers"]}
    salon = consumers["Aire Salón"]
    assert salon["method"] == "measured" and salon["power_entity"] == "sensor.aire_salon_potencia"
    assert len(salon["kwh"]) == len(answer["days"]) and sum(salon["kwh"][:-1]) > 0
    assert consumers["Enchufe Estudio"]["power_entity"] == "sensor.enchufe_estudio_potencia"
    assert any(item["method"] == "estimated" for item in answer["consumers"])  # the appliances
    [heating] = answer["heating"]
    assert heating["entity"] == "climate.calefaccion" and heating["method"] == "estimated"
    assert len(heating["hours_on"]) == len(answer["days"]) and sum(heating["hours_on"]) > 0


async def test_the_heating_is_given_for_the_charts(client):
    answer = await (await client.get("/api/heating?hours=24", headers=origin(client))).json()
    [heater] = answer["heaters"]
    assert heater["entity"] == "climate.calefaccion" and heater["segments"]
    assert all(0 < level <= 1 and start < end for start, end, level in heater["segments"])
    refused = await client.get("/api/heating", headers={"Sec-Fetch-Site": "cross-site"})
    assert refused.status == 403


def test_the_set_points_are_given_at_each_change():
    from atalaya_server.spending import set_points

    rows = [
        (0.0, "heat", 19.0, 16.0, None),  # before the window: what it was at the start
        (500.0, "heat", 19.5, 16.0, None),  # only the temperature moved
        (900.0, "heat", 19.5, 21.0, None),
        (1500.0, "off", 20.0, 21.0, None),
        (4000.0, "heat", 20.0, 17.0, None),  # after the window
    ]
    assert set_points(rows, 300.0, 3000.0) == [[300.0, "heat", 16.0], [900.0, "heat", 21.0], [1500.0, "off", 21.0]]


async def test_the_demo_house_reports_its_gas(client):
    answer = await (await client.get("/api/spending", headers=origin(client))).json()
    assert answer["gas"] is None  # this client was set up without a meter
