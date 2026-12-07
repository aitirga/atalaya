"""Cinema mode: something on the TV and somebody on the sofa (cinema.py)."""

from __future__ import annotations

import asyncio
from typing import Any

from atalaya_server.appliances import find_appliances
from atalaya_server.cinema import STEADY_SECONDS, Cinema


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
        ("turn_on", ["light.salon_sofa"], {"brightness_pct": 10, "transition": 3}),
        ("turn_off", ["light.galeria", "light.salon_mesa"], {"transition": 3}),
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
    assert len(house.calls) == 4
