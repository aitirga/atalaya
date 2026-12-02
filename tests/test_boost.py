import asyncio
import json
import time
from datetime import datetime

import pytest
from atalaya_server import boost
from atalaya_server.app import create_app
from atalaya_server.boost import COOL, HEAT, PAUSE, Booster, BoostError, season, strongest_fan
from atalaya_server.demo import DemoHub
from test_app import WEB

LAST = "input_number.clima_ultima_consigna_tado"
FLAG = "input_boolean.clima_aire_salon_puesto_por_el_sistema"


@pytest.fixture
def hub():
    hub = DemoHub()
    hub._put(LAST, "21.0", "Clima · última consigna Tado", min=0, max=30, step=0.5)
    hub._put(FLAG, "off", "Clima · aire salón puesto por el sistema")
    hub.calls = []
    real = hub.call_service

    async def recording(domain, service, target, data):
        hub.calls.append((domain, service, target.get("entity_id"), data))
        await real(domain, service, target, data)

    hub.call_service = recording
    return hub


@pytest.fixture
def booster(hub, tmp_path):
    booster = Booster(hub, tmp_path / "boosts.json")
    booster.settle = 0
    return booster


async def settled(booster):
    while booster._tasks:
        await asyncio.gather(*booster._tasks)
        # A finished task leaves the set in a callback, one turn of the loop later, and gathering
        # finished tasks does not wait: without this turn the loop spins on them for ever.
        await asyncio.sleep(0)


def state(hub, entity_id):
    return (
        hub.states[entity_id]["s"],
        hub.states[entity_id]["a"].get("temperature"),
        hub.states[entity_id]["a"].get("fan_mode"),
    )


def expire(booster):
    for item in booster.boosts.values():
        item.until = time.time() - 1


def pause_end(booster):
    return booster._pause_end()


# -- the season --------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "month", "temperature", "expected"),
    [
        ("Auto", 12, 25.0, HEAT),  # winter months heat, whatever the room
        ("Auto", 2, None, HEAT),
        ("Auto", 7, 19.0, COOL),  # summer months cool
        ("Auto", 4, 20.0, HEAT),  # in between, the room decides: below halfway between the comforts
        ("Auto", 10, 24.0, COOL),
        ("Auto", 5, None, HEAT),
        ("Invierno", 7, 28.0, HEAT),  # the mode helper wins over the month
        ("Verano", 1, 15.0, COOL),
    ],
)
def test_the_season_follows_the_controller(hub, mode, month, temperature, expected):
    hub.states["input_select.clima_modo"]["s"] = mode
    assert season(hub.states, temperature, datetime(2026, month, 15, 12)) == expected


def test_the_strongest_fan():
    assert strongest_fan(["high", "medium", "low", "auto"]) == "high"
    assert strongest_fan(["Auto", "Turbo", "High"]) == "Turbo"
    assert strongest_fan(["auto", "quiet"]) is None
    assert strongest_fan(None) is None


# -- a room without the controller ------------------------------------------------------


async def test_a_push_runs_the_room_flat_out_and_puts_it_back(hub, booster):
    assert state(hub, "climate.aire_dormitorio") == ("off", 21.0, "auto")
    answer = await booster.start(["dormitorio"], HEAT, "test")
    await settled(booster)
    assert answer["mode"] == HEAT and answer["units"] == ["climate.aire_dormitorio"]
    assert answer["until"] == pytest.approx(time.time() + 3600, abs=5)
    assert state(hub, "climate.aire_dormitorio") == ("heat", 30.0, "high")
    assert set(booster.describe()) == {"climate.aire_dormitorio"}
    assert not any(call[2] == [PAUSE] for call in hub.calls)  # the controller does not drive this one

    expire(booster)
    await booster._finish(list(booster.boosts))
    assert state(hub, "climate.aire_dormitorio")[0] == "off"
    assert booster.describe() == {}
    assert json.loads((booster.path).read_text()) == {}


async def test_a_unit_that_was_on_gets_its_mode_set_point_and_fan_back(hub, booster):
    hub._update("climate.aire_estudio", "cool", temperature=24.0, fan_mode="low")
    await booster.start("Estudio", HEAT, "test")  # by name, too
    await settled(booster)
    assert state(hub, "climate.aire_estudio") == ("heat", 30.0, "high")
    await booster.stop(["estudio"], "test")
    assert state(hub, "climate.aire_estudio") == ("cool", 24.0, "low")


async def test_cool_goes_to_the_lowest_set_point(hub, booster):
    await booster.start(["estudio"], COOL, "test")
    await settled(booster)
    assert state(hub, "climate.aire_estudio") == ("cool", 16.0, "high")


async def test_a_unit_changed_by_hand_during_the_push_is_left_alone(hub, booster):
    await booster.start(["dormitorio"], HEAT, "test")
    await settled(booster)
    hub._update("climate.aire_dormitorio", None, temperature=25.0)
    expire(booster)
    await booster._finish(list(booster.boosts))
    assert state(hub, "climate.aire_dormitorio")[:2] == ("heat", 25.0)


async def test_pushing_again_starts_the_hour_again_and_keeps_what_was_there_before(hub, booster):
    await booster.start(["dormitorio"], HEAT, "test")
    await settled(booster)
    first = booster.boosts["climate.aire_dormitorio"]
    first.until -= 1800
    await booster.start(["dormitorio"], HEAT, "test")
    await settled(booster)
    again = booster.boosts["climate.aire_dormitorio"]
    assert again.until == pytest.approx(time.time() + 3600, abs=5)
    assert again.previous["state"] == "off"


async def test_what_cannot_be_pushed(hub, booster):
    with pytest.raises(BoostError, match="ninguna habitación"):
        await booster.start(["garaje"], HEAT, "test")
    with pytest.raises(BoostError):
        await booster.start([], HEAT, "test")
    with pytest.raises(BoostError):
        await booster.start(["dormitorio"], "dry", "test")
    hub._put(
        "climate.radiador_cocina", "off", "Radiador", "cocina", hvac_modes=["off", "heat"], min_temp=5, max_temp=25
    )
    with pytest.raises(BoostError, match="enfriar"):
        await booster.start(["cocina"], COOL, "test")
    hub._update("climate.aire_estudio", "unavailable")
    with pytest.raises(BoostError):
        await booster.start(["estudio"], HEAT, "test")
    assert booster.boosts == {}


# -- the living room, where the controller drives the boiler and the air conditioner ----


async def test_the_living_room_keeps_the_controller_away_and_hands_it_back(hub, booster):
    hub._update("climate.aire_salon", "off")
    before_push = time.time()
    await booster.start(["salon"], HEAT, "test")
    await settled(booster)
    assert state(hub, "climate.calefaccion")[:2] == ("heat", 30.0)
    assert state(hub, "climate.aire_salon") == ("heat", 30.0, "high")
    # The controller is paused for the hour, and told the boiler's set point before it changes.
    assert pause_end(booster) == pytest.approx(before_push + 3600, abs=5)
    calls = [(c[0], c[1], c[2]) for c in hub.calls]
    assert calls.index(("input_number", "set_value", [LAST])) < calls.index(
        ("climate", "set_temperature", ["climate.calefaccion"])
    )
    assert hub.states[LAST]["s"] == "30.0"

    # "Pausa por cambio manual" took the air conditioner for a change by hand: two hours.
    await booster._set_pause(before_push + 2 * 3600 + 3)
    expire(booster)
    await booster._finish(list(booster.boosts))
    assert state(hub, "climate.calefaccion")[:2] == ("heat", 21.0)
    assert hub.states[LAST]["s"] == "21.0"
    assert state(hub, "climate.aire_salon")[0] == "off"
    assert pause_end(booster) <= time.time() + 1  # lifted: the controller takes over


async def test_a_pause_renewed_by_hand_during_the_push_is_kept(hub, booster):
    await booster.start(["salon"], HEAT, "test")
    await settled(booster)
    mine = time.time() + 3 * 3600  # somebody changed the boiler by hand an hour in
    await booster._set_pause(mine)
    await booster.stop(["salon"], "test")
    assert pause_end(booster) == pytest.approx(mine, abs=1)


async def test_the_air_the_controller_had_switched_on_is_given_back_to_it(hub, booster):
    hub._update("climate.aire_salon", "heat", temperature=23.0, fan_mode="auto")
    hub._update(FLAG, "on")
    await booster.start(["salon"], HEAT, "test")
    await settled(booster)
    hub._update(FLAG, "off")  # what "pausa por cambio manual" does when the set point moves
    await booster.stop(["salon"], "test")
    assert state(hub, "climate.aire_salon") == ("heat", 23.0, "auto")
    assert hub.states[FLAG]["s"] == "on"


async def test_a_boiler_that_was_off_goes_back_off_and_the_controller_knows(hub, booster):
    hub._update("climate.calefaccion", "off")
    await booster.start(["salon"], HEAT, "test")
    await settled(booster)
    await booster.stop(["salon"], "test")
    assert hub.states["climate.calefaccion"]["s"] == "off"
    assert hub.states[LAST]["s"] == "0.0"


# -- the clock and the file -------------------------------------------------------------


async def test_a_push_survives_a_restart_and_ends_on_time(hub, booster, tmp_path):
    await booster.start(["dormitorio"], HEAT, "test")
    await settled(booster)
    expire(booster)
    booster._save()

    again = Booster(hub, tmp_path / "boosts.json")
    assert set(again.boosts) == {"climate.aire_dormitorio"}
    clock = asyncio.create_task(again.run())
    for _ in range(50):
        if not again.boosts:
            break
        await asyncio.sleep(0.01)
    clock.cancel()
    assert again.boosts == {}
    assert hub.states["climate.aire_dormitorio"]["s"] == "off"


async def test_an_undo_that_fails_is_tried_again(hub, booster):
    await booster.start(["dormitorio"], HEAT, "test")
    await settled(booster)
    hub._update("climate.aire_dormitorio", "unavailable")
    expire(booster)
    with pytest.raises(boost.HubError):
        await booster._finish(list(booster.boosts))
    assert set(booster.boosts) == {"climate.aire_dormitorio"}


# -- the page ------------------------------------------------------------------------------


async def test_the_page_pushes_and_stops_a_room(hub, booster, aiohttp_client):
    app = create_app(hub, static_dir=WEB)
    boost.setup(app, booster)
    client = await aiohttp_client(app)
    ws = await client.ws_connect("/api/ws", headers={"Origin": f"http://{client.host}:{client.port}"})
    snapshot = await ws.receive_json()
    assert snapshot["boosts"] == {}

    await ws.send_json({"id": 1, "type": "boost", "rooms": ["dormitorio"], "mode": "heat"})
    answer = None
    while answer is None:
        message = await ws.receive_json()
        if message.get("type") == "result":
            answer = message
    assert answer["ok"] and answer["data"]["units"] == ["climate.aire_dormitorio"]
    await settled(booster)

    await ws.send_json({"id": 2, "type": "boost", "action": "stop", "rooms": ["dormitorio"]})
    while (message := await ws.receive_json()).get("type") != "result":
        pass
    assert message["ok"] and message["data"]["stopped"] == ["climate.aire_dormitorio"]

    await ws.send_json({"id": 3, "type": "boost", "rooms": ["garaje"]})
    while (message := await ws.receive_json()).get("type") != "result":
        pass
    assert not message["ok"]
    await ws.close()
