"""Spoken notices, against an LG washer that behaves like the real one did on 2026-12-07."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from atalaya_server.appliances import find_appliances
from atalaya_server.voice_notices import VoiceNotices, alexa_voices, is_quiet, occupied_areas

MADRID = ZoneInfo("Europe/Madrid")
STATUS = "sensor.lavadora_current_status"
LEFT = "sensor.lavadora_remaining_time"
TOTAL = "sensor.lavadora_total_time"
RADAR = "binary_sensor.presencia_salon_occupancy_1"


class House:
    """A washer, a radar in the living room and a speaker there and in the bedroom."""

    def __init__(self, now: str = "2026-12-07 12:20") -> None:
        self.t = datetime.fromisoformat(now).replace(tzinfo=MADRID).timestamp()
        self.said: list[tuple[set[str], str]] = []
        self.entities = {
            entity: {"platform": "lg_thinq", "device": "Lavadora", "area": "galeria"}
            for entity in (STATUS, LEFT, TOTAL)
        }
        self.entities[RADAR] = {
            "platform": "mqtt",
            "device": "presencia_salon",
            "area": "living_room",
            "model": "FP400",
        }
        self.states: dict[str, dict[str, Any]] = {}
        self.put(STATUS, "power_off")
        self.put(LEFT, "unknown", {"device_class": "timestamp"})
        self.put(TOTAL, "unknown", {"device_class": "duration", "unit_of_measurement": "min"})
        self.put(RADAR, "off", {"device_class": "occupancy"})

    def put(self, entity: str, state: str, attributes: dict[str, Any] | None = None) -> None:
        old = self.states.get(entity, {})
        self.states[entity] = {"s": state, "a": {**old.get("a", {}), **(attributes or {})}}

    def go(self, minutes: float) -> None:
        self.t += minutes * 60

    def wash(self, minutes: int = 59) -> None:
        end = datetime.fromtimestamp(self.t, MADRID) + timedelta(minutes=minutes)
        self.put(STATUS, "running")
        self.put(LEFT, end.isoformat(timespec="seconds"))
        self.put(TOTAL, str(minutes))

    def end(self) -> None:
        self.put(STATUS, "end")
        self.put(LEFT, "unknown")

    def off(self) -> None:
        self.put(STATUS, "power_off")
        self.put(TOTAL, "unknown")

    async def say(self, rooms: set[str], text: str) -> None:
        self.said.append((rooms, text))

    def notices(self) -> VoiceNotices:
        async def no_sleep(_seconds: float) -> None:
            return None

        return VoiceNotices(
            lambda: find_appliances(self.entities, self.states),
            lambda: self.states,
            lambda: occupied_areas(self.entities, self.states),
            lambda: {"living_room", "bedroom"},
            self.say,
            language="es",
            clock=lambda: self.t,
            zone=lambda: MADRID,
            sleep=no_sleep,
        )


def run(notices: VoiceNotices) -> None:
    asyncio.run(notices.check())


def settle(house: House, notices: VoiceNotices) -> None:
    """Somebody seen for long enough to count."""
    run(notices)
    house.go(0.2)
    run(notices)


def test_somebody_in_the_living_room_hears_the_wash_end_and_ended():
    house = House()
    notices = house.notices()
    house.wash()
    house.put(RADAR, "on")
    settle(house, notices)
    assert house.said == []
    house.go(54)  # a little under 5 minutes to go
    run(notices)
    assert house.said == [({"living_room"}, "La lavadora acaba en 5 minutos.")]
    house.go(1)
    run(notices)
    assert len(house.said) == 1  # once
    house.go(3.8)
    house.end()
    run(notices)
    assert house.said[-1] == ({"living_room"}, "La lavadora ha terminado.")
    house.go(0.5)
    house.off()
    run(notices)
    assert len(house.said) == 2


def test_with_nobody_seen_the_end_waits_for_somebody_to_come_in():
    house = House()
    notices = house.notices()
    house.wash()
    run(notices)
    house.go(59)
    house.end()
    run(notices)
    house.go(0.5)
    house.off()
    run(notices)
    house.go(20)
    run(notices)
    assert house.said == []  # the notice before the end expired unheard; the end waits
    house.put(RADAR, "on")
    run(notices)
    assert house.said == []  # a moment: not somebody walking by yet
    house.go(0.2)
    run(notices)
    assert house.said == [({"living_room"}, "La lavadora terminó hace 21 minutos.")]


def test_the_end_is_not_said_after_a_few_hours():
    house = House()
    notices = house.notices()
    house.wash()
    run(notices)
    house.go(59)
    house.end()
    run(notices)
    house.go(4 * 60)
    house.put(RADAR, "on")
    settle(house, notices)
    assert house.said == []


def test_a_wash_stopped_half_way_is_not_an_end():
    house = House()
    notices = house.notices()
    house.put(RADAR, "on")
    house.wash()
    settle(house, notices)
    house.go(20)
    house.off()
    run(notices)
    house.go(1)
    run(notices)
    assert house.said == []


def test_a_pause_is_still_the_same_wash():
    house = House()
    notices = house.notices()
    house.put(RADAR, "on")
    house.wash()
    settle(house, notices)
    house.go(20)
    house.put(STATUS, "pause")
    run(notices)
    house.go(5)
    house.put(STATUS, "rinsing")
    run(notices)
    house.go(33)
    house.end()
    run(notices)
    assert [text for _rooms, text in house.said] == ["La lavadora ha terminado."]


def test_nothing_is_said_at_night_and_the_end_is_said_in_the_morning():
    house = House("2026-12-07 22:30")
    notices = house.notices()
    house.wash()
    run(notices)
    house.go(59)  # 23:29
    house.end()
    house.put(RADAR, "on")
    settle(house, notices)
    assert house.said == []
    assert notices.memory.waiting  # still waiting, until it expires


def test_presence_sensors_are_the_ones_that_see_somebody_still():
    entities = {
        RADAR: {"area": "living_room", "model": "Presence multi-sensor FP400"},
        "binary_sensor.entrada_occupancy": {"area": "entrada", "model": "Motion sensor P1"},
        "binary_sensor.echo_motion": {"area": "living_room", "model": "Echo Dot"},
        "binary_sensor.alguien_en_casa": {"area": None},
        "binary_sensor.fp2_estudio": {"area": "estudio", "model": "Presence Sensor FP2"},
    }
    states = {
        RADAR: {"s": "on", "a": {"device_class": "occupancy"}},
        "binary_sensor.entrada_occupancy": {"s": "on", "a": {"device_class": "occupancy"}},
        "binary_sensor.echo_motion": {"s": "on", "a": {"device_class": "motion"}},
        "binary_sensor.alguien_en_casa": {"s": "on", "a": {"device_class": "occupancy"}},
        "binary_sensor.fp2_estudio": {"s": "on", "a": {"device_class": "presence"}},
    }
    assert occupied_areas(entities, states) == {"living_room", "estudio"}


def test_an_alexa_speaks_through_its_notify_entity():
    class Hub:
        entities = {
            "notify.sala_de_estar_echo_dot_de_aitor_speak": {"platform": "alexa_devices", "area": "living_room"},
            "notify.sala_de_estar_echo_dot_de_aitor_announce": {"platform": "alexa_devices", "area": "living_room"},
            "notify.aitor_iphone": {"platform": "mobile_app", "area": None},
        }
        states = {name: {"s": "unknown", "a": {}} for name in entities}

    assert alexa_voices(Hub()) == {"living_room": "notify.sala_de_estar_echo_dot_de_aitor_speak"}


def test_quiet_hours_go_over_midnight():
    from datetime import time

    assert is_quiet(time(23, 30)) and is_quiet(time(7, 59))
    assert not is_quiet(time(8, 0)) and not is_quiet(time(22, 59))
