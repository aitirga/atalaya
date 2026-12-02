import asyncio
from pathlib import Path

import pytest
from atalaya_server.app import HUB, create_app
from atalaya_server.demo import DemoHub
from atalaya_server.policy import PolicyError, check_scope, validate_call
from atalaya_server.vacuums import find_vacuums, last_run, map_camera

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"


@pytest.fixture
async def client(aiohttp_client):
    return await aiohttp_client(create_app(DemoHub(), static_dir=WEB))


async def connect(client):
    return await client.ws_connect("/api/ws", headers={"Origin": f"http://{client.host}:{client.port}"})


async def request(ws, **message):
    await ws.send_json(message)
    while True:
        answer = await ws.receive_json(timeout=2)
        if answer["type"] == "result":
            return answer


def _house(**extra):
    """A Dreame robot as the integration names its entities, plus whatever else is asked for."""
    device = {"platform": "dreame_vacuum", "device": "MOVA", "area": None, "hidden": False}
    entities = {
        "vacuum.mova": device,
        "sensor.mova_state": device,
        "sensor.mova_task_status": device,
        "sensor.mova_dust_bag_status": device,
        "sensor.mova_battery_level": device,
        "sensor.mova_main_brush_left": device,
        "sensor.mova_main_brush_time_left": device,
        "sensor.mova_filter_left": device,
        "select.mova_suction_level": device,
        "camera.mova_map": device,
        **extra,
    }
    states = {entity_id: {"s": "1", "a": {}} for entity_id in entities}
    for entity_id in ("sensor.mova_main_brush_left", "sensor.mova_filter_left", "sensor.mova_main_brush_time_left"):
        states[entity_id]["a"]["unit_of_measurement"] = "%" if not entity_id.endswith("_time_left") else "h"
    return entities, states


def test_a_robot_gathers_the_entities_of_its_device():
    entities, states = _house()
    [robot] = find_vacuums(entities, states)
    assert robot.entity == "vacuum.mova" and robot.name == "MOVA"
    assert robot.roles["state"] == "sensor.mova_state"
    assert robot.roles["battery"] == "sensor.mova_battery_level"
    assert robot.roles["suction"] == "select.mova_suction_level"
    assert robot.roles["map"] == "camera.mova_map"
    # Brush first, then filter; the hours left are not a percentage.
    assert robot.consumables == ["sensor.mova_main_brush_left", "sensor.mova_filter_left"]
    assert robot.station == ["sensor.mova_dust_bag_status"]
    assert robot.describe()["rooms_service"] == "dreame_vacuum.vacuum_clean_segment"


def test_a_common_suffix_is_only_taken_from_the_robots_own_name():
    entities, states = _house()
    del entities["sensor.mova_state"], states["sensor.mova_state"]
    entities["sensor.mova_water_tank_state"] = entities["vacuum.mova"]
    states["sensor.mova_water_tank_state"] = {"s": "installed", "a": {}}
    [robot] = find_vacuums(entities, states)
    assert "state" not in robot.roles


def test_any_vacuum_is_a_robot_but_only_dreame_cleans_rooms():
    entities = {"vacuum.roomba": {"platform": "roomba", "device": "Roomba", "area": "salon", "hidden": False}}
    states = {"vacuum.roomba": {"s": "docked", "a": {"friendly_name": "Roomba"}}}
    [robot] = find_vacuums(entities, states)
    assert robot.describe()["rooms_service"] is None and robot.area == "salon"


def test_only_a_robots_map_is_a_camera_atalaya_shows():
    entities, states = _house(**{"camera.door": {"platform": "onvif", "device": "Door", "hidden": False}})
    robots = find_vacuums(entities, states)
    assert map_camera(robots, "camera.mova_map")
    assert not map_camera(robots, "camera.door")


def test_the_policy_lets_a_robot_clean_rooms_and_nothing_else_through_that_service():
    entities, _ = _house(**{"vacuum.other": {"platform": "roborock"}})
    call = {"domain": "dreame_vacuum", "service": "vacuum_clean_segment", "target": {"entity_id": "vacuum.mova"}}
    domain, service, target, data = validate_call({**call, "data": {"segments": [3, 1], "repeats": 2}})
    check_scope(domain, target, entities)
    assert data == {"segments": [3, 1], "repeats": 2}
    with pytest.raises(PolicyError):  # the service's targets are vacuums, not lights
        validate_call({**call, "target": {"entity_id": "light.sofa"}})
    with pytest.raises(PolicyError):  # and only Dreame's own vacuums
        check_scope("dreame_vacuum", {"entity_id": ["vacuum.other"]}, entities)
    with pytest.raises(PolicyError):
        validate_call({**call, "service": "vacuum_remote_control_move_step"})
    check_scope("select", {"entity_id": ["select.mova_suction_level"]}, entities)
    assert validate_call({"domain": "vacuum", "service": "return_to_base", "target": {"entity_id": "vacuum.mova"}})


async def test_the_demo_robot_cleans_the_rooms_it_is_sent_to(client):
    ws = await connect(client)
    snapshot = await ws.receive_json()
    [robot] = snapshot["vacuums"]
    assert robot["entity"] == "vacuum.mova_p50_ultra" and robot["roles"]["map"] == "camera.mova_p50_ultra_map"
    answer = await request(
        ws,
        id=1,
        type="call",
        domain="dreame_vacuum",
        service="vacuum_clean_segment",
        target={"entity_id": robot["entity"]},
        data={"segments": [2]},
    )
    assert answer["ok"], answer
    hub = client.server.app[HUB]
    assert hub.states["vacuum.mova_p50_ultra"]["s"] == "cleaning"
    assert hub.states["vacuum.mova_p50_ultra"]["a"]["current_segment"] == 2
    await request(ws, id=2, type="call", domain="vacuum", service="pause", target={"entity_id": robot["entity"]})
    assert hub.states["vacuum.mova_p50_ultra"]["s"] == "paused"
    await hub.robot.stop()


async def test_the_map_is_served_for_the_robots_camera_only(client):
    response = await client.get("/api/vacuum/map/camera.mova_p50_ultra_map")
    assert response.status == 200 and response.content_type == "image/svg+xml"
    assert response.headers["Cache-Control"] == "no-store"
    assert b"Cocina" in await response.read()
    assert (await client.get("/api/vacuum/map/camera.anything")).status == 404
    refused = await client.get("/api/vacuum/map/camera.mova_p50_ultra_map", headers={"Sec-Fetch-Site": "cross-site"})
    assert refused.status == 403


def test_the_demo_robot_returns_home_and_charges():
    async def run():
        hub = DemoHub()
        hub.robot.battery = 90
        hub.robot.call("vacuum", "start", {})
        hub.robot.call("vacuum", "return_to_base", {})
        assert hub.states["vacuum.mova_p50_ultra"]["s"] == "returning"
        await hub.robot.stop()

    asyncio.run(run())


def test_the_last_clean_is_the_last_run_that_ended():
    m = 60.0
    changes = [
        (0.0, "docked"),
        (10 * m, "cleaning"),  # a morning clean, paused for a while and back home
        (30 * m, "paused"),
        (40 * m, "cleaning"),
        (55 * m, "returning"),
        (57 * m, "docked"),
        (100 * m, "cleaning"),  # a minute washing the mops is not a clean
        (101 * m, "docked"),
        (200 * m, "cleaning"),  # still out: not over yet
        (210 * m, "unavailable"),
    ]
    assert last_run(changes) == {"start": 600, "end": 57 * 60, "minutes": 35}
    assert last_run([(0.0, "cleaning"), (300.0, "unavailable"), (900.0, "error")]) == {
        "start": 0,
        "end": 900,
        "minutes": 15,
    }
    assert last_run([(0.0, "docked")]) is None


async def test_the_robot_says_when_it_last_cleaned(client):
    answer = await (await client.get("/api/vacuum/last/vacuum.mova_p50_ultra")).json()
    assert answer["days"] == 10
    last = answer["last"]
    assert 2 <= last["minutes"] <= 48 and last["end"] - last["start"] <= 48 * 60  # every other day at 10:30
    assert (await client.get("/api/vacuum/last/vacuum.anything")).status == 404
    refused = await client.get("/api/vacuum/last/vacuum.mova_p50_ultra", headers={"Sec-Fetch-Site": "cross-site"})
    assert refused.status == 403
