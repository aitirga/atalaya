"""Cinema mode: something on the TV and somebody on the sofa (cinema.py)."""

from __future__ import annotations

import asyncio
from typing import Any

from atalaya_server.appliances import find_appliances
from atalaya_server.cinema import ENDED_SECONDS, PAUSE_SECONDS, STEADY_SECONDS, Cinema


class House:
    def __init__(self) -> None:
        self.connected = True
        self.calls: list[tuple[str, list[str], dict[str, Any]]] = []
        self.entities: dict[str, dict[str, Any]] = {
            "media_player.tele": {"area": "living_room", "name": None, "device": "Tele", "platform": "webostv"},
            "media_player.apple_tv": {
                "area": "living_room",
                "name": None,
                "device": "Apple TV",
                "platform": "apple_tv",
                "model": "Apple TV 4K (gen 2)",
            },
            "remote.apple_tv": {"area": "living_room", "name": None, "device": "Apple TV", "platform": "apple_tv"},
            "binary_sensor.radar_5": {"area": "living_room", "name": "Sofá", "device": "radar", "platform": "mqtt"},
            "binary_sensor.radar_3": {"area": "living_room", "name": "Cocina", "device": "radar", "platform": "mqtt"},
            "light.salon_sofa": {"area": "living_room", "name": None, "device": "Sofá", "platform": "hue"},
            "light.salon_mesa": {"area": "living_room", "name": None, "device": "Mesa", "platform": "hue"},
            "light.salon_cocina": {"area": "kitchen", "name": None, "device": "Cocina", "platform": "hue"},
            "light.galeria": {"area": "galeria", "name": None, "device": "Galería", "platform": "hue"},
            "light.terraza": {"area": "terraza", "name": None, "device": "Terraza", "platform": "hue"},
            "light.dormitorio": {"area": "bedroom", "name": None, "device": "Cama", "platform": "hue"},
            "light.luces_del_salon": {"area": "living_room", "name": None, "device": None, "platform": "group"},
        }
        on = lambda name, **a: {"s": "on", "a": {"friendly_name": name, **a}}  # noqa: E731
        self.states: dict[str, dict[str, Any]] = {
            "media_player.tele": {
                "s": "on",
                "a": {"friendly_name": "Tele", "source": "Apple OTT", "source_list": ["Apple OTT", "Netflix"]},
            },
            "media_player.apple_tv": {"s": "playing", "a": {"friendly_name": "Apple TV", "app_name": "Crunchyroll"}},
            "remote.apple_tv": {"s": "on", "a": {"friendly_name": "Apple TV"}},
            "binary_sensor.radar_5": on("presencia_salon Sofá", device_class="occupancy"),
            "binary_sensor.radar_3": {"s": "off", "a": {"friendly_name": "Cocina", "device_class": "occupancy"}},
            "light.salon_sofa": on("Sofá", brightness=255),
            "light.salon_mesa": on("Mesa", brightness=255),
            "light.salon_cocina": {"s": "off", "a": {"friendly_name": "Cocina"}},
            "light.galeria": on("Galería", brightness=200),
            "light.terraza": on("Terraza", brightness=125),
            "light.dormitorio": on("Cama", brightness=255),
            "light.luces_del_salon": on("Luces del salón", entity_id=["light.salon_sofa", "light.salon_mesa"]),
        }

    async def call_service(self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]) -> None:
        self.calls.append((service, target["entity_id"], data))
        for light in target["entity_id"]:  # the lights do as they are told
            if not light.startswith("light."):
                continue
            if service == "turn_off":
                self.states[light] = {"s": "off", "a": {"friendly_name": self.states[light]["a"]["friendly_name"]}}
            else:
                level = data.get("brightness") or round(data.get("brightness_pct", 100) * 2.55)
                self.states[light] = {"s": "on", "a": {**self.states[light]["a"], "brightness": level}}


def cinema(house: House, clock: list[float], path=None) -> Cinema:
    return Cinema(house, lambda: find_appliances(house.entities, house.states), path=path, clock=lambda: clock[0])


def settle(c: Cinema, clock: list[float], seconds: float) -> None:
    end = clock[0] + seconds
    while clock[0] < end:
        asyncio.run(c.check())
        clock[0] += 5


def test_watching_on_the_sofa_dims_the_sofa_and_turns_the_room_off_but_not_the_terrace():
    house, clock = House(), [1000.0]
    c = cinema(house, clock)
    settle(c, clock, STEADY_SECONDS + 10)
    assert house.calls == [
        ("turn_on", ["light.salon_sofa"], {"brightness_pct": 23, "transition": 2}),
        ("turn_off", ["light.galeria", "light.salon_mesa"], {"transition": 2}),
    ]
    settle(c, clock, 120)  # once: lights turned up again by hand stay
    assert len(house.calls) == 2


def test_nothing_without_somebody_on_the_sofa_or_something_on():
    house, clock = House(), [1000.0]
    house.states["binary_sensor.radar_5"]["s"] = "off"
    settle(cinema(house, clock), clock, 60)
    assert house.calls == []
    house = House()
    house.states["media_player.apple_tv"]["s"] = "paused"
    settle(cinema(house, clock), clock, 60)
    assert house.calls == []


def test_a_light_that_is_off_is_never_turned_on():
    house, clock = House(), [1000.0]
    house.states["light.salon_sofa"] = {"s": "off", "a": {"friendly_name": "Sofá"}}
    settle(cinema(house, clock), clock, 60)
    assert [call[0] for call in house.calls] == ["turn_off"]


def test_it_starts_again_after_the_tv_was_off_but_not_after_a_restart(tmp_path):
    house, clock = House(), [1000.0]
    path = tmp_path / "state.json"
    settle(cinema(house, clock, path), clock, 60)
    assert len(house.calls) == 2
    settle(cinema(house, clock, path), clock, 60)  # a restart while watching
    assert len(house.calls) == 2
    c = cinema(house, clock, path)
    house.states["media_player.tele"]["s"] = "off"
    settle(c, clock, 120)
    house.states["media_player.tele"]["s"] = "on"
    settle(c, clock, 60)
    assert sum(call[2] == {"brightness_pct": 23, "transition": 2} for call in house.calls) == 2


def test_a_pause_brings_the_sofa_up_and_the_play_down_again():
    house, clock = House(), [1000.0]
    c = cinema(house, clock)
    settle(c, clock, STEADY_SECONDS + 10)
    house.calls.clear()
    house.states["media_player.apple_tv"]["s"] = "paused"
    settle(c, clock, PAUSE_SECONDS + 10)
    assert house.calls == [("turn_on", ["light.salon_sofa"], {"brightness_pct": 45, "transition": 2})]
    house.states["media_player.apple_tv"]["s"] = "playing"
    settle(c, clock, 10)
    assert house.calls[-1] == ("turn_on", ["light.salon_sofa"], {"brightness_pct": 23, "transition": 2})


def test_when_what_played_ends_the_lights_go_back_to_the_base():
    house, clock = House(), [1000.0]
    c = cinema(house, clock)
    handed: list[list[str]] = []

    async def handback(lights: list[str]) -> list[str]:
        handed.append(sorted(lights))
        return [light for light in lights if light.startswith("light.salon")]  # the automation leads these

    c.handback = handback
    settle(c, clock, STEADY_SECONDS + 10)
    house.calls.clear()
    house.states["media_player.apple_tv"]["s"] = "idle"  # back to the menu
    settle(c, clock, ENDED_SECONDS + 10)
    assert handed == [["light.galeria", "light.salon_cocina", "light.salon_mesa", "light.salon_sofa"]]
    assert house.calls == [("turn_on", ["light.galeria"], {"brightness": 200, "transition": 2})]
    assert not c.active


def test_undone_from_the_page_it_waits_for_the_tv_off():
    house, clock = House(), [1000.0]
    c = cinema(house, clock)
    settle(c, clock, STEADY_SECONDS + 10)
    asyncio.run(c.set("tele", False))
    assert house.states["light.salon_sofa"]["a"]["brightness"] == 255  # back as it was
    house.calls.clear()
    settle(c, clock, 120)
    assert house.calls == []


def test_stopping_what_plays_ends_it_at_once_and_it_waits_again_before_starting():
    house, clock = House(), [1000.0]
    c = cinema(house, clock)
    settle(c, clock, STEADY_SECONDS + 10)
    house.states["media_player.apple_tv"]["s"] = "idle"
    settle(c, clock, 15)
    assert not c.active
    house.calls.clear()
    house.states["media_player.apple_tv"]["s"] = "playing"  # a second of something
    settle(c, clock, 10)
    assert not c.active and house.calls == []


def test_the_lights_are_handed_back_to_the_automation_as_its_own():
    import json as json_

    from atalaya_server import cinema as cinema_mod

    house = House()
    house.states["automation.luz"] = {"s": "on", "a": {}}
    house.states["input_text.memoria"] = {
        "s": json_.dumps({"a": {}, "m": {"sofa": 1796678322, "mesa": 1796679104}, "t": 1, "f": 4}),
        "a": {},
    }
    house.states["light.salon_sofa"]["a"]["brightness"] = 51

    async def get_config(kind, entity_id):
        if entity_id == "automation.luz":
            return {
                "variables": {
                    "memoria": "input_text.memoria",
                    "luces": {"sofa": "light.salon_sofa", "mesa": "light.salon_mesa"},
                }
            }
        return {}

    house.get_config = get_config

    async def run():
        handed = await cinema_mod.follower_handback(house)(["light.salon_sofa", "light.salon_mesa", "light.galeria"])
        await asyncio.sleep(0)
        return handed

    assert asyncio.run(run()) == ["light.salon_mesa", "light.salon_sofa"]
    written = next(call for call in house.calls if call[0] == "set_value")[2]["value"]
    memory = json_.loads(written)
    assert memory["m"] == {} and memory["a"] == {"sofa": 20, "mesa": 100} and memory["f"] == 0
    assert ("trigger", ["automation.luz"], {}) in house.calls


def test_the_sofa_at_a_level_chosen_by_hand_and_back_as_it_was():
    house, clock = House(), [1000.0]
    house.states["light.salon_sofa"] = {"s": "off", "a": {"friendly_name": "Sofá"}}
    c = cinema(house, clock)
    state = asyncio.run(c.set("tele", True, 40))  # held and slid: on now, the sofa at 40 % though it was off
    assert house.states["light.salon_sofa"]["s"] == "on"
    assert house.states["light.salon_sofa"]["a"]["brightness"] == 102  # noqa: PLR2004
    assert house.states["light.salon_mesa"]["s"] == "off"
    assert state["active"]["tele"]["level"] == 40  # noqa: PLR2004
    house.calls.clear()
    asyncio.run(c.set("tele", True, 10))  # slid again with the mode on: only the sofa moves
    assert house.calls == [("turn_on", ["light.salon_sofa"], {"brightness_pct": 10, "transition": 2})]
    house.states["media_player.apple_tv"]["s"] = "paused"  # paused: up from the level chosen
    settle(c, clock, PAUSE_SECONDS + 10)
    paused = house.states["light.salon_sofa"]["a"]["brightness"]
    assert paused == round(c._pause_percent(10) * 2.55)  # noqa: SLF001 - the house's pause, at least 10 + 15
    assert paused > round(10 * 2.55)
    asyncio.run(c.set("tele", False))  # undone: the sofa off again, the table back
    assert house.states["light.salon_sofa"]["s"] == "off"
    assert house.states["light.salon_mesa"]["a"]["brightness"] == 255  # noqa: PLR2004
    for wrong in (0, 101, 40.5, "40", True):
        try:
            asyncio.run(c.set("tele", True, wrong))
        except ValueError:
            continue
        raise AssertionError(wrong)
