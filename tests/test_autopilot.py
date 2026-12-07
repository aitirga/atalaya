"""Automatic mode: what is held by hand, and the button that gives it back (autopilot.py)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime
from types import SimpleNamespace
from typing import Any
from zoneinfo import ZoneInfo

from atalaya_server.autopilot import AUTO, BLIND_TARGET, MODE, PAUSE, Autopilot, white_for

ZONE = ZoneInfo("Europe/Madrid")
NOW = datetime(2026, 12, 7, 23, 0, tzinfo=ZONE).timestamp()
LIGHTS = {"cocina": "light.salon_cocina", "sofa": "light.salon_sofa", "mesa": "light.salon_mesa"}
LIGHT_AUTOMATION = {"variables": {"memoria": "input_text.salon_luz", "luces": LIGHTS}}
BLIND_AUTOMATION = {
    "variables": {
        "pos": "{{ state_attr('cover.persiana','current_position') | float(-1) }}",
        "ultimo": f"{{{{ states('{BLIND_TARGET}') | float(-1) }}}}",
    },
    "actions": [{"action": "cover.set_cover_position", "target": {"entity_id": "cover.persiana"}}],
}


def local(hour: int, minute: int = 0) -> str:
    return datetime(2026, 12, 7, hour, minute, tzinfo=ZONE).strftime("%Y-%m-%d %H:%M:%S")


class House:
    def __init__(self) -> None:
        self.home = {"time_zone": "Europe/Madrid"}
        self.calls: list[tuple[str, str, list[str], dict[str, Any]]] = []
        self.configs = {
            "automation.salon_luz": LIGHT_AUTOMATION,
            "automation.persiana_sol": BLIND_AUTOMATION,
            "automation.otra": {"alias": "Otra"},
        }
        memory = {"a": {"sofa": 35}, "m": {"cocina": int(NOW - 600), "mesa": 0}, "t": NOW - 900, "f": 0}
        moved = datetime.fromtimestamp(NOW - 1800, ZONE).isoformat()
        self.states: dict[str, dict[str, Any]] = {
            "automation.salon_luz": {"s": "on", "a": {}},
            "automation.persiana_sol": {"s": "on", "a": {}},
            "automation.otra": {"s": "on", "a": {}},
            MODE: {"s": "Manual", "a": {"options": ["Auto", "Invierno", "Verano", "Manual"]}},
            PAUSE: {"s": local(23, 40), "a": {}},
            "climate.aire_salon": {"s": "cool", "a": {"friendly_name": "Aire Salón"}},
            "input_boolean.clima_aire_salon_puesto_por_el_sistema": {"s": "off", "a": {}},
            "input_text.salon_luz": {"s": json.dumps(memory), "a": {}},
            "light.salon_cocina": {
                "s": "on",
                "a": {"friendly_name": "Cocina", "brightness": 200, "color_mode": "hs", "hs_color": [10, 80]},
            },
            "light.salon_sofa": {
                "s": "on",
                "a": {"friendly_name": "Sofá", "brightness": 90, "color_mode": "color_temp", "color_temp_kelvin": 2200},
            },
            "light.salon_mesa": {"s": "off", "a": {"friendly_name": "Mesa"}},
            "cover.persiana": {"s": "open", "a": {"friendly_name": "Persiana", "current_position": 40}, "lu": moved},
            BLIND_TARGET: {"s": "100.0", "a": {"min": 0, "max": 100}},
            "input_number.persiana_salon_pausa_manual": {"s": "120.0", "a": {}},
        }

    async def get_config(self, _kind: str, entity_id: str) -> dict[str, Any]:
        return self.configs[entity_id]

    async def call_service(self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]) -> None:
        self.calls.append((domain, service, target["entity_id"], data))


class Booster:
    def __init__(self) -> None:
        self.boosts = {"climate.dormitorio": SimpleNamespace(until=NOW + 1200)}
        self.stopped: list[str] = []

    async def stop_all(self, _actor: str) -> list[str]:
        self.stopped, self.boosts = sorted(self.boosts), {}
        return self.stopped


def pilot(house: House, booster: Any = None, cinema: Any = None) -> tuple[Autopilot, list[list[str]]]:
    handed: list[list[str]] = []

    async def handback(lights: list[str]) -> list[str]:
        handed.append(lights)
        return lights

    async def sleep(_seconds: float) -> None:
        return None

    autopilot = Autopilot(house, booster=booster, cinema=cinema, handback=handback, clock=lambda: NOW, sleep=sleep)
    return autopilot, handed


def test_it_lists_what_is_held_by_hand():
    house = House()
    state = asyncio.run(pilot(house, booster=Booster())[0].describe())
    kinds = [item["kind"] for item in state["items"]]
    assert state["auto"] is False
    assert kinds == ["climate_manual", "climate_pause", "aircon", "boost", "light", "blind"]
    light = next(item for item in state["items"] if item["kind"] == "light")
    assert light["name"] == "Cocina"  # the other automation's order on Mesa (0) is not somebody's
    blind = next(item for item in state["items"] if item["kind"] == "blind")
    assert blind["until"] == round(NOW - 1800 + 120 * 60)


def test_nothing_held_is_all_automatic_and_the_button_touches_nothing():
    house = House()
    house.states[MODE]["s"] = "Auto"
    house.states[PAUSE]["s"] = local(20, 0)
    house.states["climate.aire_salon"]["s"] = "off"
    house.states["input_text.salon_luz"]["s"] = json.dumps({"a": {}, "m": {}, "t": 0, "f": 0})
    house.states["light.salon_cocina"]["a"] = {
        "friendly_name": "Cocina",
        "color_mode": "color_temp",
        "color_temp_kelvin": 2400,
    }
    house.states[BLIND_TARGET]["s"] = "42.0"
    autopilot, handed = pilot(house)
    assert asyncio.run(autopilot.describe()) == {"auto": True, "items": []}
    answer = asyncio.run(autopilot.resume("test"))
    assert answer["resumed"] == [] and house.calls == [] and handed == []


def test_the_button_gives_everything_back():
    house = House()
    booster = Booster()
    autopilot, handed = pilot(house, booster=booster)
    answer = asyncio.run(autopilot.resume("test"))
    assert answer["resumed"] == ["boost", "aircon", "climate_manual", "climate_pause", "lights", "blind"]
    assert booster.stopped == ["climate.dormitorio"]
    calls = [(domain, service, entities[0], data) for domain, service, entities, data in house.calls]
    assert ("input_boolean", "turn_on", "input_boolean.clima_aire_salon_puesto_por_el_sistema", {}) in calls
    assert ("input_select", "select_option", MODE, {"option": AUTO}) in calls
    assert ("input_datetime", "set_datetime", PAUSE, {"datetime": local(23, 0)}) in calls
    # the pause is lifted last of the climate: it is what wakes the controller
    climate = [call[2] for call in calls if call[0] in ("input_boolean", "input_select", "input_datetime")]
    assert climate[-1] == PAUSE
    # the light in a colour goes to the hour's white first (only that one), then they are all handed back
    assert ("light", "turn_on", "light.salon_cocina", {"color_temp_kelvin": white_for(23), "transition": 1}) in calls
    assert not any(call[0] == "light" and call[2] == "light.salon_sofa" for call in calls)
    assert handed == [sorted(LIGHTS.values())]
    # the blind's position becomes its automation's own, and it looks again now
    assert ("input_number", "set_value", BLIND_TARGET, {"value": 40}) in calls
    assert ("automation", "trigger", "automation.persiana_sol", {"skip_condition": False}) in calls


def test_a_blind_whose_pause_is_over_is_not_held():
    house = House()
    house.states["cover.persiana"]["lu"] = datetime.fromtimestamp(NOW - 3 * 3600, ZONE).isoformat()
    state = asyncio.run(pilot(house)[0].describe())
    assert "blind" not in [item["kind"] for item in state["items"]]


def test_cinema_holds_are_released():
    house = House()
    released: list[bool] = []
    cinema = SimpleNamespace(
        held={"tv1"},
        appliances=lambda: [SimpleNamespace(id="tv1", name="Tele", kind="tv")],
        release_holds=lambda: released.append(True) or ["tv1"],
    )
    autopilot, _ = pilot(house, cinema=cinema)
    state = asyncio.run(autopilot.describe())
    assert {"kind": "cinema", "entity": "tv1", "name": "Tele"} in state["items"]
    assert "cinema" in asyncio.run(autopilot.resume("test"))["resumed"] and released == [True]


def test_whites_by_the_hour():
    assert (white_for(8), white_for(20), white_for(23), white_for(3)) == (2700, 2400, 2200, 2200)
