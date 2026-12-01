import json
from pathlib import Path

import pytest
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.floorplan import FloorPlan, FloorPlanError, demo_plan, setup, validate

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"


async def connect(client):
    return await client.ws_connect("/api/ws", headers={"Origin": f"http://{client.host}:{client.port}"})


SMALL = {
    "cell": 0.8,
    "grid": ["#####", "#.o.#", "D...W", "#####"],
    "rooms": [{"name": "Salón", "area": "salon", "x": 1, "z": 1, "w": 3, "d": 2}],
    "lights": [{"entity": "light.salon_sofa", "x": 2, "z": 1.5, "kind": "pendant"}],
    "things": [{"entity": "climate.aire_salon", "kind": "ac", "x": 1, "z": 1, "facing": "east"}],
}


def test_validate_returns_the_canonical_plan():
    plan = validate({**SMALL, "grid": ["###", "#.#", "#"]})
    assert plan["grid"] == ["###", "#.#", "#  "]  # rows padded to one width
    assert plan["rooms"][0]["floor"] == "wood"
    assert plan["bearing"] == 0


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ({"grid": ["#x#"]}, "unknown cells"),
        ({"grid": []}, "grid"),
        ({"rooms": [{"name": "A", "x": 1, "z": 1, "w": 1, "d": 1, "area": "Bad Area"}]}, "area"),
        ({"lights": [{"entity": "not an entity", "x": 1, "z": 1}]}, "entity id"),
        ({"things": [{"entity": "light.a", "kind": "rocket", "x": 1, "z": 1}]}, "kind"),
        ({"lights": [{"entity": "light.a", "x": 99, "z": 1}]}, "between"),
        ({"bearing": "north"}, "bearing"),
    ],
)
def test_validate_says_what_is_wrong(change, message):
    with pytest.raises(FloorPlanError, match=message):
        validate({**SMALL, **change})


def test_the_demo_plan_names_the_demo_house_entities():
    plan = demo_plan()
    hub = DemoHub()
    for item in plan["lights"] + plan["things"]:
        assert item["entity"] in hub.states, item["entity"]
    assert {room["area"] for room in plan["rooms"] if "area" in room} <= {area["id"] for area in hub.areas}


def test_a_saved_plan_survives_a_restart_and_a_broken_one_is_ignored(tmp_path):
    path = tmp_path / "plano.json"
    FloorPlan(path).save(SMALL)
    assert FloorPlan(path).describe() == {"plan": validate(SMALL), "custom": True}
    path.write_text("{not json")
    assert FloorPlan(path, default={"x": 1}).describe() == {"plan": {"x": 1}, "custom": False}


@pytest.fixture
async def client(aiohttp_client, tmp_path):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB)
    setup(app, hub, FloorPlan(tmp_path / "plano.json", demo_plan()))
    return await aiohttp_client(app)


def same_origin(client):
    return {"Origin": f"http://{client.host}:{client.port}"}


async def test_the_snapshot_carries_the_plan_and_a_saved_one_is_pushed(client):
    ws = await connect(client)
    snapshot = await ws.receive_json(timeout=2)
    assert snapshot["floorplan"]["custom"] is False
    assert snapshot["floorplan"]["plan"]["name"] == "Casa Demo"

    response = await client.put("/api/floorplan", data=json.dumps(SMALL), headers=same_origin(client))
    assert response.status == 200
    while (message := await ws.receive_json(timeout=2))["type"] != "floorplan":
        pass
    assert message["floorplan"] == {"plan": validate(SMALL), "custom": True}

    response = await client.delete("/api/floorplan", headers=same_origin(client))
    assert (await response.json())["custom"] is False
    await ws.close()


async def test_a_bad_plan_is_refused_with_the_reason(client):
    response = await client.put("/api/floorplan", data=json.dumps({"grid": ["#?#"]}), headers=same_origin(client))
    assert response.status == 400
    assert "unknown cells" in (await response.json())["error"]


async def test_another_website_cannot_change_the_plan(client):
    response = await client.put("/api/floorplan", data=json.dumps(SMALL), headers={"Origin": "https://evil.example"})
    assert response.status == 403
