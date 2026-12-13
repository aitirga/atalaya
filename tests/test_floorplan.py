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
        ({"sun_sides": ["up"]}, "sun_sides"),
        ({"sun_sides": []}, "sun_sides"),
        ({"furniture": [{"kind": "spaceship", "x": 1, "z": 1}]}, "kind"),
        ({"furniture": [{"kind": "sofa", "x": 1, "z": 1, "h": 9}]}, "h must be between"),
        ({"lights": [{"entity": "light.a", "x": 1, "z": 1, "kind": "arc", "bx": 2}]}, "base z"),
    ],
)
def test_validate_says_what_is_wrong(change, message):
    with pytest.raises(FloorPlanError, match=message):
        validate({**SMALL, **change})


def test_furniture_and_shaped_lights_keep_what_draws_them():
    plan = validate(
        {
            **SMALL,
            "lights": [
                {"entity": "light.sofa", "x": 2, "z": 1, "kind": "oval", "w": 0.84, "d": 0.42},
                {"entity": "light.mesa", "x": 2, "z": 2, "kind": "arc", "y": 1.3, "bx": 3, "bz": 2},
                {"entity": "light.luna", "x": 1, "z": 2, "kind": "table", "y": 0.67},
            ],
            "furniture": [
                {"kind": "sofa", "x": 2, "z": 2, "w": 3, "d": 1.1, "facing": "north", "extra": "dropped"},
                {"kind": "counter", "x": 2, "z": 1, "w": 3, "d": 0.7, "h": 0.9, "sink": -1, "hob": 0.7, "facing": "up"},
                {"kind": "wardrobe", "x": 2, "z": 1, "w": 3, "d": 0.6, "n": 3.4},
            ],
        }
    )
    assert [light["kind"] for light in plan["lights"]] == ["oval", "arc", "table"]
    assert plan["lights"][0] | {} == {"entity": "light.sofa", "x": 2, "z": 1, "kind": "oval", "w": 0.84, "d": 0.42}
    assert (plan["lights"][1]["bx"], plan["lights"][1]["bz"]) == (3, 2)
    sofa, counter, wardrobe = plan["furniture"]
    assert sofa == {"kind": "sofa", "x": 2, "z": 2, "w": 3, "d": 1.1, "facing": "north"}
    assert "facing" not in counter and (counter["sink"], counter["hob"]) == (-1, 0.7)
    assert wardrobe["n"] == 3
    assert "furniture" not in validate(SMALL)  # a plan without it stays as it was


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


def test_the_model_sees_the_sun_from_the_town_and_never_the_address():
    from atalaya_server.ha import _town

    assert _town(41.43219, 2.18766) == {"latitude": 41.4, "longitude": 2.2}
    assert _town(None, 2.1) is None
    assert _town(True, 2.1) is None


def test_the_sun_can_run_ahead_of_the_real_one():
    assert validate({**SMALL, "sun_ahead": 60})["sun_ahead"] == 60
    assert validate({**SMALL, "sun_ahead": -30})["sun_ahead"] == -30
    assert "sun_ahead" not in validate(SMALL) and "sun_ahead" not in validate({**SMALL, "sun_ahead": 0})
    for wrong in (181, "60", True):
        with pytest.raises(FloorPlanError, match="sun_ahead"):
            validate({**SMALL, "sun_ahead": wrong})


def test_sun_sides_say_where_the_sun_can_come_in():
    assert validate({**SMALL, "sun_sides": ["west", "north"]})["sun_sides"] == ["north", "west"]
    assert "sun_sides" not in validate(SMALL)  # every outer window sees the sky


def test_a_building_across_hides_the_low_sun():
    assert validate({**SMALL, "opposite": {"distance": 100, "height": 13.6}})["opposite"] == {
        "distance": 100,
        "height": 13.6,
    }
    assert "opposite" not in validate(SMALL)
    with pytest.raises(FloorPlanError, match="opposite"):
        validate({**SMALL, "opposite": {"distance": 0, "height": 4}})


def test_a_thermometer_can_be_placed_without_being_drawn():
    thermometer = {"entity": "sensor.termometro_comedor_temperature", "kind": "sensor", "x": 2, "z": 2}
    assert validate({**SMALL, "things": [*SMALL["things"], thermometer]})["things"][-1] == thermometer
