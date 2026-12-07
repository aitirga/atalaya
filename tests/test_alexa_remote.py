"""«Alexa, pausa» done on what plays in the Echo's room (alexa_remote.py)."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Any

import pytest
from atalaya_server import tv as tv_mod
from atalaya_server.alexa_bridge import on_now_text
from atalaya_server.alexa_remote import AlexaRemote, command_of
from atalaya_server.appliances import find_appliances

NOW = 1_800_000_000.0


@pytest.fixture(autouse=True)
def fresh_episodes():
    tv_mod._episode_changed.clear()
    tv_mod._episode_changing.clear()


def iso(seconds: float) -> str:
    return datetime.fromtimestamp(seconds, UTC).isoformat()


def test_only_words_that_are_a_playing_command_count():
    assert command_of("Pausa.") == ("pause", None)
    assert command_of("Alexa, pon pausa") == ("pause", None)
    assert command_of("pausa la tele") == ("pause", None)
    assert command_of("Continúa") == ("play", None)
    assert command_of("siguiente capítulo") == ("next_episode", None)
    assert command_of("Capítulo anterior.") == ("previous_episode", None)
    assert command_of("siguiente") == ("next", None)
    assert command_of("adelanta 30 segundos") == ("forward", 30)
    assert command_of("retrocede un minuto") == ("back", 60)
    assert command_of("sube el volumen") == ("volume_up", None)
    assert command_of("¿Qué tal?") is None
    assert command_of("pausa el temporizador") is None
    assert command_of("pon la lista de la compra") is None


class House:
    def __init__(self) -> None:
        self.connected = True
        self.calls: list[tuple[str, str, list[str], dict[str, Any]]] = []
        self.entities = {
            "media_player.tele": {"area": "living_room", "device": "Tele", "platform": "webostv"},
            "media_player.apple_tv": {
                "area": "living_room",
                "device": "Apple TV",
                "platform": "apple_tv",
                "model": "Apple TV 4K (gen 2)",
            },
            "remote.apple_tv": {"area": "living_room", "device": "Apple TV", "platform": "apple_tv"},
            "media_player.homepod_estudio": {"area": "estudio", "device": "HomePod", "platform": "apple_tv"},
            "media_player.echo": {"area": "living_room", "device": "Echo", "platform": "alexa_devices"},
            "event.echo_voice_event": {"area": "living_room", "device": "Echo", "platform": "alexa_devices"},
        }
        self.states: dict[str, dict[str, Any]] = {
            "media_player.tele": {"s": "on", "a": {"source": "Apple OTT", "source_list": ["Apple OTT"]}},
            "media_player.apple_tv": {
                "s": "playing",
                "a": {"app_name": "Crunchyroll", "media_title": "A Real Hero", "media_duration": 1470},
                "lc": iso(NOW - 600),
            },
            "remote.apple_tv": {"s": "on", "a": {}},
            "media_player.homepod_estudio": {"s": "paused", "a": {}, "lc": iso(NOW - 60)},
            "media_player.echo": {"s": "paused", "a": {}, "lc": iso(NOW - 1600)},
            "event.echo_voice_event": {"s": iso(NOW - 100), "a": {}},
        }

    async def call_service(self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]) -> None:
        self.calls.append((domain, service, target["entity_id"], data))


def remote_for(house: House) -> AlexaRemote:
    return AlexaRemote(house, lambda: find_appliances(house.entities, house.states), clock=lambda: NOW)


def say(house: House, remote: AlexaRemote, words: str, kind: str = "Control de Reproducción", ago: float = 3) -> None:
    asyncio.run(remote.check())  # what was there before
    house.states["event.echo_voice_event"] = {
        "s": iso(NOW - ago),
        "a": {"voice_command": kind, "voice_reply": words},
    }
    asyncio.run(remote.check())


def test_pausa_to_a_silent_echo_pauses_the_apple_tv_of_its_room():
    house = House()
    say(house, remote := remote_for(house), "Pausa.")
    assert house.calls == [("media_player", "media_pause", ["media_player.apple_tv"], {})]
    assert remote.done[-1]["command"] == "pause"


def test_sigue_resumes_what_is_paused_in_the_room_first():
    house = House()
    house.states["media_player.apple_tv"]["s"] = "paused"
    say(house, remote_for(house), "Continúa")
    assert house.calls == [("media_player", "media_play", ["media_player.apple_tv"], {})]


def test_an_echo_that_was_playing_its_own_music_keeps_the_command():
    house = House()
    house.states["media_player.echo"] = {"s": "paused", "a": {}, "lc": iso(NOW - 5)}
    say(house, remote_for(house), "Pausa.")
    assert house.calls == []


def test_an_old_event_or_other_words_do_nothing():
    house = House()
    remote = remote_for(house)
    asyncio.run(remote.check())
    house.states["event.echo_voice_event"] = {"s": iso(NOW - 600), "a": {"voice_reply": "Pausa."}}
    asyncio.run(remote.check())
    say(house, remote, "¿Qué tal?")
    assert house.calls == []


def test_the_volume_goes_to_the_tv_the_box_is_on():
    house = House()
    say(house, remote_for(house), "sube el volumen")
    assert {call[2][0] for call in house.calls} == {"media_player.tele"}
    assert [call[1] for call in house.calls] == ["volume_up"] * 3


def test_siguiente_capitulo_changes_the_episode(monkeypatch):
    house = House()
    asked = []

    async def change(hub, tv, direction, actor="", *, fallback=None):
        asked.append((tv.id, direction, actor))
        return {"ok": True, "changed": True, "how": "next"}

    monkeypatch.setattr(tv_mod, "change_episode", change)
    say(house, remote_for(house), "Siguiente capítulo.")
    assert asked == [("tele", "next", "Alexa")]


def test_what_plays_is_said_with_its_time_left():
    state = {
        "s": "playing",
        "a": {"app_name": "Crunchyroll", "media_title": "A Real Hero", "media_duration": 1470},
    }
    assert on_now_text(state, None, 270) == "En Crunchyroll está A Real Hero. Quedan 20 minutos."


class Assistant:
    enabled = True

    def __init__(self) -> None:
        self.asked: list[str] = []

        class Budget:
            def take(self, kind: str, address: str) -> None:
                pass

        self.budget = Budget()

    async def chat(self, messages, *, mode, viewer, actor, lang):
        self.asked.append(messages[-1]["content"])
        yield {"type": "reply", "text": "Pongo el siguiente."}


def with_assistant(house: House) -> tuple[AlexaRemote, Assistant]:
    house.entities["notify.echo_speak"] = {"area": "living_room", "device": "Echo", "platform": "alexa_devices"}
    house.states["notify.echo_speak"] = {"s": "unknown", "a": {}}
    remote = remote_for(house)
    remote.assistant = Assistant()
    return remote, remote.assistant


def test_words_about_the_tv_that_are_not_a_command_go_to_the_assistant_and_its_answer_is_said():
    house = House()
    remote, assistant = with_assistant(house)
    say(house, remote, "quita esto y pon el capítulo que viene", kind="Control de Reproducción")
    assert assistant.asked and assistant.asked[0].endswith("quita esto y pon el capítulo que viene")
    assert house.calls == [("notify", "send_message", ["notify.echo_speak"], {"message": "Pongo el siguiente."})]


def test_the_rest_of_what_is_said_to_alexa_and_what_the_echo_says_stay_out():
    house = House()
    remote, assistant = with_assistant(house)
    say(house, remote, "¿Qué tiempo hace mañana?", kind="Información")
    say(house, remote, "Pongo el capítulo siguiente de la serie.", kind="", ago=2)  # the Echo speaking
    assert assistant.asked == []
    assert house.calls == []
