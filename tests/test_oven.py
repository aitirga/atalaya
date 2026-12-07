"""The oven run through the house's scripts (script.horno_*): what it is doing, what it may do now, and doing it."""

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from atalaya_server import oven
from atalaya_server.ai import Assistant
from atalaya_server.app import create_app
from atalaya_server.assistant_routes import setup
from atalaya_server.demo import DemoHub
from atalaya_server.mcp import MCPServer
from atalaya_server.oven import OvenError, describe, oven_of, plan, program_name
from atalaya_server.tools import CHAT, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer

OWNER = Viewer(address="127.0.0.1", person="person.ana", everyone=True)
WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"


def origin(client):
    return {"Origin": f"http://{client.host}:{client.port}"}


@pytest.fixture
def hub():
    return DemoHub()


@pytest.fixture
def box(hub):
    return Toolbox(hub)


def the_oven(box):
    return oven_of(box.appliances())


def now_of(box):
    return describe(the_oven(box), box.hub.states)


async def test_the_running_oven_reads_in_the_scripts_words(box):
    now = now_of(box)
    assert now["state"] == "run" and now["active"] and now["running"]
    assert now["program"] == "aire caliente"
    assert now["setpoint"] == 180 and now["temperature"] == 176
    assert 24 <= now["remaining_minutes"] <= 26
    assert now["duration_minutes"] == 45
    assert now["door"] == "closed" and now["remote_start"] is True
    assert set(now["scripts"]) == set(oven.ACTIONS)
    assert set(now["can"]) == {"start", "temperature", "more_time", "pause", "stop", "power_off", "timer"}


def test_programs_are_understood_however_they_are_said():
    assert program_name(None) == "aire caliente"
    assert program_name("Pizza") == "pizza"
    assert program_name("cooking_oven_program_heating_mode_hot_air_grilling") == "grill con aire"
    assert program_name("gratinar") == "grill"
    assert program_name("coccion lenta") == "cocción lenta"
    assert program_name("hot air") == "aire caliente"
    with pytest.raises(OvenError, match="unknown oven program"):
        program_name("microondas")


async def test_a_start_gets_the_defaults_and_its_limits(box):
    now = now_of(box)
    script, data = plan("start", {"temperature": 200, "minutes": 30}, now)
    assert script == "horno_encender"
    assert data == {
        "programa": "aire caliente",
        "temperatura": 200,
        "minutos": 30,
        "empezar_en": 0,
        "precalentar_rapido": False,
    }
    _, data = plan("start", {}, now)
    assert data["temperatura"] == 180 and data["minutos"] == 0
    with pytest.raises(OvenError, match="between 30 and 275"):
        plan("start", {"temperature": 400}, now)
    with pytest.raises(OvenError, match="between 0 and 1440"):
        plan("start", {"start_in": -5}, now)
    assert plan("more_time", {}, now) == ("horno_mas_tiempo", {"minutos": 5})
    with pytest.raises(OvenError, match="say the minutes"):
        plan("timer", {}, now)


async def test_it_says_why_it_cannot(box, hub):
    now = now_of(box)
    with pytest.raises(OvenError, match="not paused"):
        plan("resume", {}, now)
    hub.states["binary_sensor.horno_remote_start"]["s"] = "off"
    with pytest.raises(OvenError, match="remote start is off"):
        plan("start", {}, now_of(box))
    hub.states["binary_sensor.horno_remote_start"]["s"] = "on"
    hub.states["binary_sensor.horno_door"]["s"] = "on"
    with pytest.raises(OvenError, match="door is open"):
        plan("start", {}, now_of(box))
    with pytest.raises(OvenError, match="unknown oven action"):
        plan("bake", {}, now)


async def test_an_oven_that_is_off_only_starts_or_sets_its_timer(box):
    await oven.act(box.hub, the_oven(box), "power_off", {})
    now = now_of(box)
    assert now["state"] == "inactive" and now["power"] == "off" and not now["active"]
    assert now["setpoint"] is None and now["remaining_minutes"] is None and now["duration_minutes"] is None
    assert set(now["can"]) == {"start", "timer"}
    with pytest.raises(OvenError, match="no program running"):
        plan("more_time", {"minutes": 10}, now)
    with pytest.raises(OvenError, match="already off"):
        plan("power_off", {}, now)


async def test_a_house_without_the_scripts_keeps_the_plain_controls(box, hub):
    for action in oven.SCRIPTS.values():
        hub.states.pop(f"script.{action}")
    now = now_of(box)
    assert now["scripts"] == [] and now["can"] == []
    with pytest.raises(OvenError, match="no oven scripts"):
        await oven.act(hub, the_oven(box), "stop", {})


async def test_the_whole_evening_through_the_scripts(box, hub):
    item = the_oven(box)
    await oven.act(hub, item, "start", {"program": "pizza", "temperature": 220, "minutes": 20})
    now = now_of(box)
    assert now["program"] == "pizza" and now["setpoint"] == 220 and now["duration_minutes"] == 20
    await oven.act(hub, item, "more_time", {"minutes": 10})
    now = now_of(box)
    assert now["duration_minutes"] == 30 and 29 <= now["remaining_minutes"] <= 30
    await oven.act(hub, item, "temperature", {"temperature": 200})
    assert now_of(box)["setpoint"] == 200
    await oven.act(hub, item, "pause", {})
    assert now_of(box)["paused"] and "resume" in now_of(box)["can"]
    await oven.act(hub, item, "resume", {})
    assert now_of(box)["running"]
    await oven.act(hub, item, "timer", {"minutes": 5})
    assert 295 <= now_of(box)["timer_seconds"] <= 300
    await oven.act(hub, item, "stop", {})
    assert now_of(box)["state"] == "ready" and now_of(box)["power"] == "on"


def test_the_kitchen_timer_counts_down_from_when_it_was_set(box, hub):
    set_at = (datetime.now(UTC) - timedelta(seconds=100)).isoformat()
    hub.states["number.horno_alarm_clock"] = {"s": "300", "a": {}, "lc": set_at}
    assert 195 <= now_of(box)["timer_seconds"] <= 200
    hub.states["number.horno_alarm_clock"] = {"s": "60", "a": {}, "lc": set_at}
    assert now_of(box)["timer_seconds"] == 0


async def test_the_assistant_runs_it_and_reads_it(box):
    context = Context(box.hub, OWNER, CHAT, "test")
    read = await box.run("oven_status", {"oven": None}, context)
    assert read["program"] == "aire caliente"
    done = await box.run(
        "oven_control",
        {
            "oven": None,
            "action": "more_time",
            "program": None,
            "temperature": None,
            "minutes": 10,
            "start_in": None,
            "fast_preheat": None,
        },
        context,
    )
    assert done["called"] == "script.horno_mas_tiempo" and done["data"] == {"minutos": 10}
    with pytest.raises(ToolError, match="not paused"):
        await box.run(
            "oven_control",
            {
                "oven": None,
                "action": "resume",
                "program": None,
                "temperature": None,
                "minutes": None,
                "start_in": None,
                "fast_preheat": None,
            },
            context,
        )
    listed = await box.run("list_appliances", {}, context)
    horno = next(item for item in listed["appliances"] if item["kind"] == "oven")
    assert "oven_control" in horno["can"][0]


async def test_the_page_runs_it_from_its_own_origin_only(aiohttp_client, hub, box):
    app = create_app(hub, static_dir=WEB, language="es")
    setup(app, box, Assistant(box, None), MCPServer(box, "t" * 40))
    client = await aiohttp_client(app)
    answer = await client.post(
        "/api/oven/horno", json={"action": "temperature", "temperature": 190}, headers=origin(client)
    )
    body = await answer.json()
    assert answer.status == 200 and body["oven"]["setpoint"] == 190
    refused = await client.post("/api/oven/horno", json={"action": "resume"}, headers=origin(client))
    assert refused.status == 400 and "not paused" in (await refused.json())["error"]
    foreign = await client.post(
        "/api/oven/horno", json={"action": "power_off"}, headers={"Origin": "https://evil.example"}
    )
    assert foreign.status == 403
    assert (await client.post("/api/oven/nada", json={"action": "stop"}, headers=origin(client))).status == 400
