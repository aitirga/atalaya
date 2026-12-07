"""The devices behind a measured plug, and the house's base (plug_blocks.py, spending.py)."""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest
from atalaya_server import assistant_routes
from atalaya_server.ai import Assistant
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.hub import HubError
from atalaya_server.mcp import MCPServer
from atalaya_server.plug_blocks import (
    BASAL_MIN_W,
    OTHERS,
    Basal,
    Block,
    Blocks,
    Member,
    console_of,
    learn_base,
    member_draw,
    on_spans,
    parse_basal,
    parse_block,
    shared_kwh,
    split,
    timeline,
)
from atalaya_server.tools import Toolbox

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"

TELE = Member("tele", "Tele", "tv", 154.0, 0.5, entity="media_player.tele")
PS5 = Member("ps5", "PS5 Pro", "input", 200.0, 4.0, entity="media_player.tele", source="PS5 Game Console")
APPLE = Member("apple_tv", "Apple TV", "media", 3.0, 0.3, idle_w=1.6, entity="media_player.apple_tv")
SHIELD = Member("shield", "NVIDIA Shield", "fixed", 8.0, 1.5)
BLOCK = Block(
    "bloque_tele", "Bloque de la tele", "sensor.bloque_tele_potencia", "switch.bloque_tele", [TELE, PS5, APPLE, SHIELD]
)


def test_each_device_draws_by_its_state():
    assert member_draw(TELE, "on") == (154.0, True)
    assert member_draw(TELE, "off") == (0.5, False)
    assert member_draw(PS5, "on", "PS5 Game Console") == (200.0, True)
    assert member_draw(PS5, "on", "HDMI 1") == (4.0, False)
    # the input renamed «PlayStation» (so Alexa can name it) still counts as the PS5's
    assert member_draw(PS5, "on", "PlayStation") == (200.0, True)
    assert member_draw(PS5, "on", "PlayStation 4") == (4.0, False)


def test_console_names() -> None:
    assert console_of("PS5 Game Console") == "PS5"
    assert console_of("PlayStation") == "PS5"
    assert console_of("PlayStation 5") == "PS5"
    assert console_of("PlayStation 4") == "PS4"
    assert console_of("Switch2 Game Console") == "Switch 2"
    assert console_of("HDMI 3") is None
    assert member_draw(APPLE, "playing") == (3.0, True)
    assert member_draw(APPLE, "paused") == (1.6, False)
    assert member_draw(APPLE, "standby") == (0.3, False)
    assert member_draw(SHIELD, "whatever") == (1.5, False)  # no signal: always its standby


def test_the_estimates_never_pass_what_the_plug_measures():
    shared = split(100.0, [("tele", 154.0, True), ("apple_tv", 3.0, True)], base=10.0)
    assert shared[OTHERS] == 10.0
    assert sum(shared.values()) == pytest.approx(100.0)
    assert shared["tele"] == pytest.approx(90.0 * 154 / 157)


def test_what_is_left_goes_to_the_devices_in_use_or_else_to_others():
    shared = split(400.0, [("tele", 154.0, True), ("ps5", 200.0, True), ("shield", 1.5, False)], base=12.0)
    assert shared[OTHERS] == 12.0 and shared["shield"] == 1.5
    assert shared["tele"] + shared["ps5"] == pytest.approx(400.0 - 12.0 - 1.5)
    assert shared["ps5"] / shared["tele"] == pytest.approx(200 / 154)
    asleep = split(16.0, [("tele", 0.5, False), ("shield", 1.5, False)], base=10.0)
    assert asleep == {"tele": 0.5, "shield": 1.5, OTHERS: 14.0}
    assert split(5.0, [("tele", 0.5, False)], base=10.0) == {"tele": 0.0, OTHERS: 5.0}


def test_the_base_is_a_low_percentile_of_the_plug_with_the_tv_off_less_the_devices_asleep():
    rows = [(i * 300.0, (i + 1) * 300.0, w) for i, w in enumerate([45, 16, 16, 17, 18, 16, 200, 210, 16, 30])]
    tv_on = [(1800.0, 2400.0)]  # the 200 and 210 W periods
    asleep = 0.5 + 4.0 + 0.3 + 1.5
    assert learn_base(BLOCK, rows, tv_on) == pytest.approx(16 - asleep)
    assert learn_base(BLOCK, rows[:2], []) == pytest.approx(16 - asleep)  # few periods: the lowest
    assert learn_base(BLOCK, [], []) is None
    assert on_spans([(0.0, "off"), (100.0, "on"), (250.0, "off")], 500.0) == [(100.0, 250.0)]


def test_a_day_of_the_plug_is_shared_out_by_what_each_device_did():
    bounds = [0.0, 86400.0]
    rows = [(0.0, 3600.0, 16.0), (3600.0, 7200.0, 300.0)]  # an hour asleep, an hour of PS5
    changes = [(0.0, "off"), (3600.0, "on"), (7200.0, "off")]
    sources = [(0.0, "off", None), (3600.0, "on", "PS5 Game Console"), (7200.0, "off", "PS5 Game Console")]
    timelines = {
        "tele": timeline(TELE, changes, [], 0.0),
        "ps5": timeline(PS5, [], sources, 0.0),
        "apple_tv": timeline(APPLE, [(0.0, "standby")], [], 0.0),
        "shield": timeline(SHIELD, [], [], 0.0),
    }
    kwh = shared_kwh(BLOCK, rows, timelines, 10.0, bounds)
    assert sum(values[0] for values in kwh.values()) == pytest.approx((16 + 300) / 1000)
    assert kwh["ps5"][0] > kwh["tele"][0] > 0.05
    assert kwh[OTHERS][0] == pytest.approx(0.020)  # the base both hours; the devices were scaled into the rest


def test_a_block_and_the_base_are_checked_as_they_come_from_the_page():
    block = parse_block(BLOCK.describe())
    assert block.describe() == BLOCK.describe()
    with pytest.raises(ValueError):
        parse_block({**BLOCK.describe(), "power": "switch.no"})
    with pytest.raises(ValueError):
        parse_block(
            {**BLOCK.describe(), "members": [{"id": "x", "name": "X", "kind": "tv", "on_w": 1, "standby_w": 0}]}
        )
    with pytest.raises(ValueError):
        parse_block({**BLOCK.describe(), "members": [{**TELE.describe(), "on_w": 99999}]})
    lines = parse_basal([{"id": "nevera", "name": "Nevera", "watts": 36}, {"name": "Router ASUS", "watts": "12"}])
    assert [(line.id, line.watts) for line in lines] == [("nevera", 36.0), ("router_asus", 12.0)]
    with pytest.raises(ValueError):
        parse_basal([{"name": "Nevera", "watts": -1}])


def test_what_is_kept_comes_back_and_tiny_lines_are_not_counted(tmp_path):
    blocks = Blocks(tmp_path / "blocks.json")
    assert [line.id for line in blocks.basal] == ["nevera", "red", "servidor"]
    blocks.save([BLOCK], [Basal("nevera", "Nevera", 36.0), Basal("cargador", "Cargador", BASAL_MIN_W / 2)])
    again = Blocks(tmp_path / "blocks.json")
    assert [b.describe() for b in again.kept] == [BLOCK.describe()]
    assert [line.id for line in again.counted_basal()] == ["nevera"]


def test_the_plug_switch_is_never_turned_off():
    hub = DemoHub()
    hub.entities["switch.bloque_tele"] = {"area": "salon", "platform": "homekit_controller"}
    hub.states["switch.bloque_tele"] = {"s": "on", "a": {}}
    hub.keep_on({"switch.bloque_tele"})
    assert hub.entities["switch.bloque_tele"]["hidden"]
    with pytest.raises(HubError):
        asyncio.run(hub.call_service("switch", "turn_off", {"entity_id": ["switch.bloque_tele"]}, {}))
    assert hub._spare_always_on("switch", "turn_off", {"entity_id": ["switch.bloque_tele", "switch.otro"]}) == {
        "entity_id": ["switch.otro"]
    }
    assert hub._spare_always_on("switch", "turn_on", {"entity_id": ["switch.bloque_tele"]}) == {
        "entity_id": ["switch.bloque_tele"]
    }
    hub.keep_on(set())
    assert not hub.entities["switch.bloque_tele"]["hidden"]


@pytest.fixture
async def client(aiohttp_client):
    toolbox = Toolbox(DemoHub())
    app = create_app(toolbox.hub, static_dir=WEB)
    assistant_routes.setup(app, toolbox, Assistant(toolbox, None), MCPServer(toolbox, "token"))
    return await aiohttp_client(app)


def origin(client):
    return {"Origin": f"http://{client.host}:{client.port}"}


async def test_the_base_is_part_of_what_the_house_spends(client):
    answer = await (await client.get("/api/spending", headers=origin(client))).json()
    basal = [item for item in answer["consumers"] if item.get("group") == "basal"]
    assert {item["name"] for item in basal} == {"Nevera", "Red y router", "Servidor de casa"}
    nevera = next(item for item in basal if item["name"] == "Nevera")
    assert nevera["method"] == "estimated" and nevera["kwh"][0] == pytest.approx(0.036 * 24, abs=0.04)


async def test_the_estimates_are_read_and_changed_from_the_page(client):
    answer = await (await client.get("/api/spending/estimates", headers=origin(client))).json()
    assert answer["ok"] and answer["basal_min_w"] == BASAL_MIN_W and len(answer["basal"]) == 3
    changed = await client.put(
        "/api/spending/estimates",
        json={"basal": [{"id": "nevera", "name": "Nevera", "watts": 40}]},
        headers=origin(client),
    )
    assert (await changed.json())["basal"] == [{"id": "nevera", "name": "Nevera", "watts": 40.0}]
    report = await (await client.get("/api/spending", headers=origin(client))).json()
    assert [item["name"] for item in report["consumers"] if item.get("group") == "basal"] == ["Nevera"]
    refused = await client.put(
        "/api/spending/estimates", json={"basal": [{"name": "", "watts": 1}]}, headers=origin(client)
    )
    assert refused.status == 400


@pytest.fixture
async def block_client(aiohttp_client):
    hub = DemoHub()
    area = hub.entities["media_player.tv_salon"].get("area")
    hub.entities["sensor.bloque_tele_potencia"] = {
        "area": area,
        "device": "Bloque de la tele",
        "platform": "homekit_controller",
    }
    hub.states["sensor.bloque_tele_potencia"] = {
        "s": "60",
        "a": {"device_class": "power", "unit_of_measurement": "W", "state_class": "measurement"},
    }
    hub.entities["switch.bloque_tele"] = {"area": area, "device": "Bloque de la tele", "platform": "homekit_controller"}
    hub.states["switch.bloque_tele"] = {"s": "on", "a": {}}
    toolbox = Toolbox(hub)
    app = create_app(hub, static_dir=WEB)
    assistant_routes.setup(app, toolbox, Assistant(toolbox, None), MCPServer(toolbox, "token"))
    block = Block(
        "bloque_tele",
        "Bloque de la tele",
        "sensor.bloque_tele_potencia",
        "switch.bloque_tele",
        [
            Member("tele", "Tele", "tv", 154.0, 0.5, entity="media_player.tv_salon"),
            Member("apple_tv", "Apple TV", "media", 3.0, 0.3, idle_w=1.6, entity="media_player.apple_tv_salon"),
        ],
    )
    return await aiohttp_client(app), hub, app[assistant_routes.SPENDING], block


async def test_the_block_is_one_measured_row_with_its_devices_inside_and_nothing_counted_twice(block_client):
    client, hub, spending, block = block_client
    spending.blocks.save([])
    alone = await (await client.get("/api/spending", headers=origin(client))).json()
    ids = {item["id"] for item in alone["consumers"]}
    assert "media_player.apple_tv_salon" in ids and "sensor.bloque_tele_potencia" in {
        item.get("power_entity") for item in alone["consumers"]
    }
    tv_rows = [item["id"] for item in alone["consumers"] if item.get("kind") == "tv"]
    assert tv_rows
    spending.blocks.save([block])
    spending.forget()
    before = await (await client.get("/api/spending", headers=origin(client))).json()
    consumers = {item["id"]: item for item in before["consumers"]}
    assert not set(tv_rows) & set(consumers)
    block = consumers["bloque_tele"]
    assert block["kind"] == "block" and block["power_entity"] == "sensor.bloque_tele_potencia"
    assert [part["id"] for part in block["parts"]] == ["tele", "apple_tv", OTHERS]
    for i in range(len(before["days"])):
        assert sum(part["kwh"][i] for part in block["parts"]) == pytest.approx(block["kwh"][i], abs=0.01)
    # The TV and the Apple TV are not rows of their own any more: they are inside the block.
    assert "media_player.apple_tv_salon" not in consumers
    assert not any("media_player.tv_salon" in str(item.get("entities", "")) for item in before["consumers"])
    assert sum(1 for item in before["consumers"] if item.get("power_entity") == "sensor.bloque_tele_potencia") == 1
    assert hub.entities["switch.bloque_tele"]["hidden"]
    live = {part["id"]: part["running_w"] for part in block["parts"]}
    assert sum(live.values()) == pytest.approx(60.0, abs=0.5)
