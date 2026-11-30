"""What "the whole house" and an area mean when a model switches things."""

import pytest
from atalaya_server.demo import DemoHub
from atalaya_server.tools import CHAT, VOICE, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer

OWNER = Viewer(address="127.0.0.1", person="person.ana", everyone=True)


@pytest.fixture
def hub():
    return DemoHub()


def lights(hub):
    return [e for e in hub.states if e.startswith("light.") and not (hub.entities.get(e) or {}).get("hidden")]


@pytest.mark.parametrize("area", ["all", "ALL", "toda la casa", "casa"])
async def test_all_turns_off_every_light(hub, area):
    toolbox = Toolbox(hub)
    for entity_id in lights(hub):
        hub.states[entity_id]["s"] = "on"
    outcome = await toolbox.run(
        "call_service",
        {"domain": "light", "service": "turn_off", "entity_id": None, "area_id": [area], "data": None},
        Context(hub, OWNER, VOICE, "test"),
    )
    assert "area_id" not in outcome["target"]
    assert all(hub.states[e]["s"] == "off" for e in lights(hub))


async def test_an_unknown_area_is_an_error_the_model_can_read(hub):
    with pytest.raises(ToolError, match="no area 'garaje'.*salon"):
        await Toolbox(hub).run(
            "call_service",
            {"domain": "light", "service": "turn_off", "entity_id": None, "area_id": ["garaje"], "data": None},
            Context(hub, OWNER, CHAT, "test"),
        )


async def test_a_real_area_still_goes_to_home_assistant_as_an_area(hub):
    outcome = await Toolbox(hub).run(
        "call_service",
        {"domain": "light", "service": "turn_off", "entity_id": None, "area_id": ["salon"], "data": None},
        Context(hub, OWNER, CHAT, "test"),
    )
    assert outcome["target"] == {"area_id": ["salon"]}


async def test_all_is_refused_where_areas_are_not_allowed(hub):
    with pytest.raises(ToolError, match="cannot be targeted by area"):
        await Toolbox(hub).run(
            "call_service",
            {"domain": "script", "service": "turn_on", "entity_id": None, "area_id": ["all"], "data": None},
            Context(hub, OWNER, CHAT, "test"),
        )
