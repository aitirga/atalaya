"""Replay the same template used by the Home Assistant dusk automation, without devices."""

import ast
import json
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml
from jinja2 import Environment, StrictUndefined

CONFIG = yaml.safe_load((Path(__file__).parents[1] / "docs" / "atardecer.yaml").read_text())
NAMES = CONFIG["variables"]
NOW = 1_800_000_000


class States(dict):
    def __call__(self, entity):
        return self[entity].state if entity in self else "unknown"

    def put(self, name, value, age=0):
        self[NAMES[name]] = SimpleNamespace(state=str(value), last_updated=NOW - age)


def parse(text, default):
    try:
        return json.loads(text)
    except ValueError:
        return default


@pytest.fixture(scope="module")
def forecast():
    env = Environment(undefined=StrictUndefined, autoescape=False)  # noqa: S701 - numeric template, no HTML
    env.filters["from_json"] = parse
    template = env.from_string(CONFIG["actions"][0]["variables"]["nivel"])

    def run(window=70, dining=32, sun=14, rising=False, age=0, dining_age=0, lit=False, previous=None):
        states = States()
        if window is not None:
            states.put("ventana", window, age)
        if dining is not None:
            states.put("comedor", dining, dining_age)
        states.put("grupo", "on" if lit else "off")
        states.put("memoria", json.dumps(previous))
        solar = {"elevation": sun, "rising": rising}
        result = template.render(
            **NAMES,
            states=states,
            is_state=lambda entity, value: states(entity) == value,
            now=lambda: NOW,
            state_attr=lambda _entity, attr: solar[attr],
            as_timestamp=lambda stamp: stamp,
        )
        return ast.literal_eval(result)

    return run


def previous(room, kitchen, age=60):
    return {"fase": "tarde", "salon": room, "cocina": kitchen, "t": NOW - age}


def test_both_meters_contribute_but_the_kitchen_starts_before_the_sofa(forecast):
    bright = forecast(480, 200)
    assert bright["salon"] == bright["cocina"] == 0
    afternoon = forecast(260, 100)
    assert afternoon["salon"] == 0 < afternoon["cocina"] < 100
    assert 0 < forecast(70, 55)["salon"] < forecast(70, 10)["salon"] < 100
    dark = forecast(10, 0)
    assert dark["salon"] == dark["cocina"] == 100


def test_an_abrupt_drop_is_spread_over_minutes_and_repeated_events_do_not_accelerate_it(forecast):
    level = 0
    for _ in range(20):
        result = forecast(5, 0, previous=previous(level, level))
        assert result["salon"] == level + 5 == result["cocina"]
        assert forecast(5, 0, previous=result) == result
        level = result["salon"]
    assert level == 100


def test_reflected_light_cannot_dim_the_room_at_dusk_and_clouds_can_clear_earlier(forecast):
    before = previous(70, 98)
    assert forecast(280, 100, 8, lit=True, previous=before)["salon"] == 70
    assert forecast(280, 100, 14, lit=True, previous=before)["salon"] == 68
    assert forecast(280, 100, 8, lit=False, previous=before)["salon"] == 68


def test_missing_or_stale_lux_falls_back_to_the_other_meter_then_to_the_sun(forecast):
    assert forecast(None, 0)["salon"] == 100
    assert forecast(0, None)["salon"] == 100
    assert forecast(0, 0, age=1000, dining_age=1000)["salon"] == 0
    assert forecast("unavailable", "unknown", sun=3)["salon"] == 50
    assert forecast(800, 200, sun=-1)["salon"] == 100
    assert forecast(0, 0, previous=previous(0, 0, 300))["salon"] == 100


def test_day_night_and_missing_sun_leave_the_normal_automation_in_charge(forecast):
    assert forecast(rising=True) == {"fase": "dia"}
    assert forecast(sun=-3) == {"fase": "noche"}
    assert forecast(sun=None) == {"fase": "sin_sol"}
    assert CONFIG["actions"][-1]["action"] == "input_text.set_value"
    assert CONFIG["actions"][-1]["target"]["entity_id"] == NAMES["memoria"]
