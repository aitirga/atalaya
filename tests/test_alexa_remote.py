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


@pytest.mark.parametrize(
    "words",
    [
        "Para la reproducción.",
        "para",
        "Alexa, para",
        "Pausa la reproducción",
        "detén la reproducción",
        "stop",
        "para la música",
        "para esto",
        "para eso",
        "quita la música",
        "deja de sonar",
        "pausar la música",
    ],
)
def test_stopping_the_playing_itself_is_a_pause(words):
    assert command_of(words) == ("pause", None)


@pytest.mark.parametrize("words", ["sigue la reproducción", "reanuda la música", "continúa la reproducción"])
def test_going_on_with_the_playing_is_play(words):
    assert command_of(words) == ("play", None)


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


def paused_house():
    house = House()
    box = house.states["media_player.apple_tv"]
    box.update(s="paused", lc=iso(NOW - 52))
    box["a"]["media_content_type"] = "video"
    # A queue exposed by a second integration can look like another paused speaker.
    house.entities["media_player.queue"] = {"area": "living_room", "platform": "music_assistant"}
    house.states["media_player.queue"] = {"s": "paused", "lc": iso(NOW - 51), "a": {"media_content_type": "music"}}
    return house


@pytest.mark.parametrize("kind", ["Control de Reproducción", "Música y Audio"])
@pytest.mark.parametrize("music_first", [False, True])
def test_new_echo_music_colliding_with_resume_waits_for_confirmed_video(kind, music_first):
    house = paused_house()
    echo = {"s": "playing", "a": {"media_content_type": "music"}, "lc": iso(NOW - 1)}
    if music_first:
        house.states["media_player.echo"] = echo
    remote = remote_for(house)
    say(house, remote, "Continúa la reproducción.", kind, ago=2)
    assert house.calls == [("media_player", "media_play", ["media_player.apple_tv"], {})]
    house.states["media_player.echo"] = echo
    asyncio.run(remote.check())
    assert len(house.calls) == 1
    house.states["media_player.apple_tv"]["s"] = "playing"
    asyncio.run(remote.check())
    asyncio.run(remote.check())
    assert house.calls[1:] == [("media_player", "media_pause", ["media_player.echo"], {})]
    assert [r["status"] for r in remote.recent] == ["video_resume", "echo_corrected"]


@pytest.mark.parametrize("why", ["pc", "off", "stale", "music", "old_echo", "other_room", "restarted"])
def test_a_hidden_or_stale_pause_or_existing_music_does_not_take_over_resume(why):
    house = paused_house()
    if why == "pc":
        house.states["media_player.tele"]["a"]["source"] = "HDMI 4"
    elif why == "off":
        house.states["media_player.tele"]["s"] = "off"
    elif why == "stale":
        house.states["media_player.apple_tv"]["lc"] = iso(NOW - 3600)
    elif why == "music":
        house.states["media_player.apple_tv"]["a"]["media_content_type"] = "music"
    elif why == "old_echo":
        house.states["media_player.echo"] = {"s": "playing", "a": {"media_content_type": "music"}, "lc": iso(NOW - 9)}
    elif why == "other_room":
        house.entities["event.echo_voice_event"]["area"] = "kitchen"
    else:
        house.states["media_player.tele"]["lc"] = iso(NOW - 30)
    say(house, remote_for(house), "continúa la reproducción")
    assert not house.calls


@pytest.mark.parametrize(
    "words", ["vuelve a poner música", "reanuda la música", "continúa la canción", "pausa el audio"]
)
def test_music_orders_never_resume_the_tv(words):
    house = paused_house()
    say(house, remote_for(house), words)
    assert not house.calls


def test_new_music_request_or_changed_input_invalidates_the_echo_race():
    for mode in ("new", "pc", "late"):
        house = paused_house()
        remote = remote_for(house)
        say(house, remote, "Continúa la reproducción.", ago=2)
        if mode == "new":
            say(house, remote, "Pon una canción", "Música y Audio", ago=1)
        elif mode == "pc":
            house.states["media_player.tele"]["a"]["source"] = "HDMI 4"
        else:
            remote.clock = lambda: NOW + 6
        house.states["media_player.apple_tv"]["s"] = "playing"
        house.states["media_player.echo"] = {"s": "playing", "lc": iso(NOW), "a": {"media_content_type": "music"}}
        asyncio.run(remote.check())
        assert [c[1] for c in house.calls] == ["media_play"]


def test_repeated_video_caption_is_not_a_resume_until_a_real_intent_arrives():
    house = paused_house()
    remote = remote_for(house)
    say(house, remote, "Pon Pon Fire en la televisión", kind="Vídeo", ago=12)
    say(house, remote, "Pon Pon Fire en la televisión", kind="Vídeo", ago=2)
    assert not house.calls
    house.states["event.echo_voice_event"]["a"]["intent"] = "AMAZON.ResumeIntent"
    asyncio.run(remote.check())
    asyncio.run(remote.check())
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


def test_explicit_tv_volume_on_a_paused_box_or_pc_uses_one_absolute_call_when_available():
    house = House()
    house.states["media_player.apple_tv"]["s"] = "paused"
    house.states["media_player.tele"]["a"].update(source="HDMI 1", volume_level=0.99, supported_features=4)
    house.states["media_player.homepod_estudio"]["s"] = "playing"
    say(house, remote_for(house), "Sube el volumen de la televisión")
    assert house.calls == [("media_player", "volume_set", ["media_player.tele"], {"volume_level": 1.0})]


async def test_relative_volume_never_continues_on_different_speakers(monkeypatch):
    from atalaya_server.alexa_remote import tv_volume_step

    house = House()
    screen = "media_player.tele"
    house.states[screen]["a"]["sound_output"] = "external_arc"
    call = house.call_service

    async def change_speaker(*args):
        await call(*args)
        house.states[screen]["a"]["sound_output"] = "bt_soundbar"

    monkeypatch.setattr(house, "call_service", change_speaker)
    with pytest.raises(tv_mod.TvError):
        await tv_volume_step(house, screen, "volume_up")
    assert len(house.calls) == 1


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

    async def chat(self, messages, *, mode, viewer, actor, lang, **_):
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


def test_para_la_reproduccion_with_the_echo_playing_is_alexas_own_and_nothing_is_said():
    """2026-12-07 23:16: «Alexa, para» to stop the Echo went to the assistant, which stopped the Echo and the TV."""
    house = House()
    remote, assistant = with_assistant(house)
    house.states["media_player.echo"] = {"s": "playing", "a": {}, "lc": iso(NOW - 300)}
    say(house, remote, "Para la reproducción.")
    assert assistant.asked == []
    assert house.calls == []


def test_para_la_reproduccion_with_nothing_playing_does_nothing():
    house = House()
    remote, assistant = with_assistant(house)
    house.states["media_player.apple_tv"]["s"] = "idle"
    house.states["media_player.tele"]["s"] = "off"
    say(house, remote, "Para la reproducción.")
    assert assistant.asked == []
    assert house.calls == []


def test_a_playing_command_it_does_not_know_stays_alexas():
    house = House()
    remote, assistant = with_assistant(house)
    say(house, remote, "baja un poco esto")
    say(house, remote, "Para la reproducción en todas partes", ago=1)
    assert assistant.asked == []
    assert house.calls == []


def test_the_same_words_from_the_same_echo_twice_are_one_utterance():
    house = House()
    remote = remote_for(house)
    say(house, remote, "Pausa.", ago=10)
    say(house, remote, "Pausa.", ago=2)  # Alexa's second report, 8 s later
    assert house.calls == [("media_player", "media_pause", ["media_player.apple_tv"], {})]


def said_at(house: House, remote: AlexaRemote, words: str, at: float) -> None:
    """Words reported by the Echo at a time of the clock, which moves there."""
    remote.clock = lambda: at + 2
    house.states["event.echo_voice_event"] = {
        "s": iso(at),
        "a": {"voice_command": "Control de Reproducción", "voice_reply": words},
    }
    asyncio.run(remote.check())


def test_a_conversation_reported_again_at_each_thing_said_is_done_once():
    # Amazon keeps a conversation under its first words and gives them a new time at each later thing said
    # (2026-12-08: «Para la reproducción.» eleven times in 53 minutes, and the series stopped at each).
    house = House()
    remote = remote_for(house)
    asyncio.run(remote.check())
    for minutes in (0, 8, 15, 23, 30, 45, 53):  # each less than the window after the one before
        said_at(house, remote, "Pausa.", NOW + minutes * 60)
    assert house.calls == [("media_player", "media_pause", ["media_player.apple_tv"], {})]


def test_the_same_words_long_after_are_said_again():
    house = House()
    remote = remote_for(house)
    asyncio.run(remote.check())
    said_at(house, remote, "Pausa.", NOW)
    said_at(house, remote, "Pausa.", NOW + 3 * 3600)
    assert len(house.calls) == 2


def test_video_routing_without_a_title_cannot_play_or_speak():
    house = House()
    remote, assistant = with_assistant(house)
    remote.skill_ready = lambda: True
    missed = []
    remote.missing_title = lambda event, when: missed.append(event)
    say(house, remote, "Di le a Atalaya que ponga en la televisión.", "Vídeo", ago=6)
    say(house, remote, "Di le a Atalaya que ponga en la televisión.", "Vídeo", ago=2)
    assert missed == ["event.echo_voice_event"] and not assistant.asked and not house.calls


@pytest.mark.parametrize("handled", [True, False])
def test_video_routing_defers_to_the_skill_before_attempting_an_exact_title(handled):
    house = House()
    remote, assistant = with_assistant(house)
    remote.skill_ready = lambda: True
    played = []

    async def play(words, area):
        played.append((words, area))
        return "series_play"

    remote.series_request = play
    replies = iter([False, handled])
    remote.skill_handled = lambda *_: next(replies)
    say(house, remote, "Di le a Atalaya que ponga Frieren en la televisión.", "Vídeo")
    assert played == ([] if handled else [("pon frieren en la television", "living_room")])
    assert not house.calls and not assistant.asked


@pytest.mark.parametrize("call", ["Di a", "Di le a", "Dile a", "Pide le a"])
def test_explicit_invocation_in_the_title_beats_a_stale_playback_reply(call):
    house = House()
    remote, assistant = with_assistant(house)
    remote.skill_ready = lambda: True
    say(house, remote, "Pausa.", f"{call} Atalaya que me diga si me oye")
    assert remote.recent[-1]["status"] == "invocation"
    assert not house.calls and not assistant.asked


async def test_a_known_skill_intent_wins_even_without_an_invocation_prefix():
    house = House()
    remote, assistant = with_assistant(house)
    remote.skill_ready = lambda: True
    attrs = {"voice_command": "me diga si me oye", "voice_reply": "Pausa.", "intent": "FraseDime"}
    await remote.heard("event.echo_voice_event", {"s": iso(NOW), "a": attrs})
    assert not house.calls and not assistant.asked


def test_di_a_recovers_only_a_named_video_and_only_once():
    house = House()
    remote, assistant = with_assistant(house)
    remote.skill_ready = lambda: True
    played = []

    async def play(words, area):
        played.append((words, area))
        return "series_play"

    remote.series_request = play
    order = "Di a Atalaya que ponga la serie de la elfa."
    say(house, remote, order, "Música y Audio", ago=12)
    say(house, remote, "No " + order, "Vídeo", ago=10)
    say(house, remote, "Di a Atalaya que ponga la serie", "Vídeo", ago=8)
    assert remote.recent[-1]["status"] == "missing_title" and not played
    say(house, remote, order, "Vídeo", ago=6)
    say(house, remote, order, "Vídeo", ago=2)
    assert played == [("pon la serie de la elfa", "living_room")]
    assert not house.calls and not assistant.asked


@pytest.mark.parametrize("condition", ["paused", "stale", "handled", "other_room"])
def test_di_a_recovers_resume_only_with_recent_video_in_the_same_room(condition):
    house = paused_house()
    remote, assistant = with_assistant(house)
    remote.skill_ready = lambda: True
    replies = iter([False, condition == "handled"])
    remote.skill_handled = lambda *_: next(replies)
    if condition == "stale":
        house.states["media_player.apple_tv"]["lc"] = iso(NOW - 7200)
    if condition == "other_room":
        house.entities["event.echo_voice_event"]["area"] = "elsewhere"
    say(house, remote, "Di a Atalaya que continúe la reproducción", "Control de Reproducción")
    assert not assistant.asked
    assert house.calls == (
        [("media_player", "media_play", ["media_player.apple_tv"], {})] if condition == "paused" else []
    )


def test_words_for_the_houses_own_skill_are_left_to_it():
    house = House()
    remote, assistant = with_assistant(house)
    say(house, remote, "Abre Atalaya.", kind="Skills")
    assert len(assistant.asked) == 1  # with no skill set up, the assistant still answers
    remote.skill_ready = lambda: True
    say(house, remote, "Dile a Atalaya que ponga la serie", kind="Skills", ago=2)
    say(house, remote, "Abre Atalaya.", kind="Otra cosa", ago=1)
    assert len(assistant.asked) == 1
    other, asked = with_assistant(House())  # the rest goes on as before
    other.skill_ready = lambda: True
    say(other.hub, other, "¿Cuánto le queda al capítulo?")
    assert len(asked.asked) == 1


def test_the_same_question_twice_is_answered_once():
    house = House()
    remote, assistant = with_assistant(house)
    say(house, remote, "¿Cuánto le queda al capítulo?", ago=12)
    say(house, remote, "¿Cuánto le queda al capítulo?", ago=4)
    assert len(assistant.asked) == 1


def test_the_assistant_for_alexa_never_touches_an_echos_player():
    from atalaya_server.policy import PolicyError
    from atalaya_server.tools import without_alexa_players

    house = House()

    class Box:
        hub = house

    target = {"entity_id": ["media_player.echo", "media_player.tele"]}
    assert without_alexa_players(Box(), target) == {"entity_id": ["media_player.tele"]}
    assert without_alexa_players(Box(), {"area_id": ["living_room"]}) == {
        "entity_id": ["media_player.apple_tv", "media_player.tele"]
    }
    with pytest.raises(PolicyError):
        without_alexa_players(Box(), {"entity_id": ["media_player.echo"]})


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("Pon la tele en pausa, por favor", ("pause", None)),
        ("Pasa al siguiente episodio", ("next_episode", None)),
        ("Pon el capítulo que viene", ("next_episode", None)),
        ("Vuelve al episodio anterior", ("previous_episode", None)),
        ("Sigue la reproducción en Atalaya.", ("play", None)),
        ("Adelanta treinta segundos", ("forward", 30)),
        ("Retrocede dos minutos", ("back", 120)),
        ("Retrocede cero minutos", None),
        ("Adelanta 9999 minutos", None),
        ("No pongas la tele en pausa", None),
        ("Pon canciones de la Atalaya", None),
    ],
)
def test_more_natural_playback_orders(text, expected):
    assert command_of(text) == expected


def test_music_smart_home_and_speech_are_never_replayed_as_orders():
    house = House()
    remote, assistant = with_assistant(house)
    say(house, remote, "Pon canciones de la Atalaya.", "Música y Audio", ago=8)
    say(house, remote, "Pon canciones de la Atalaya.", "Solicitud", ago=7)
    say(house, remote, "Apaga la tele.", "Casa inteligente", ago=6)
    say(house, remote, "Apaga la tele.", "", ago=5)
    say(house, remote, "Pausa.", "Alarma", ago=4)
    say(house, remote, "Siguiente capítulo.", "Escena", ago=3)
    assert not house.calls and not assistant.asked


def test_tv_specific_commands_never_control_an_unrelated_speaker():
    house = House()
    house.states["media_player.apple_tv"]["s"] = "off"
    house.states["media_player.homepod_estudio"]["s"] = "playing"
    say(house, remote_for(house), "Pausa la tele")
    assert not house.calls


async def test_live_events_are_not_overwritten_while_another_command_runs():
    from atalaya_server.hub import Hub

    house = House()
    hub = Hub()
    hub.connected, hub.states, hub.entities = True, house.states, house.entities
    hub.call_service = house.call_service
    remote = remote_for(hub)
    hub.on_voice_event = remote.changed
    event = "event.echo_voice_event"
    for ago, attrs in [
        (4, {"voice_command": "Pausa la tele", "voice_reply": "No hay música."}),
        (3, {"voice_command": "Control de Reproducción", "voice_reply": "Pausa la tele."}),
        (2, {"voice_command": "Control de Reproducción", "voice_reply": "Sube el volumen."}),
        (1, {"voice_command": "", "voice_reply": "Pausa la tele."}),
    ]:
        hub.set_state(event, {"s": iso(NOW - ago), "a": attrs})
    await asyncio.gather(*remote._workers.values())
    await remote.check()  # polling may also see the last update
    assert [call[1] for call in house.calls] == ["media_pause", "volume_up", "volume_up", "volume_up"]


def test_a_second_record_of_a_skill_order_is_not_sent_to_the_player():
    from atalaya_server.alexa_skill import Skill

    house = House()
    remote, assistant = with_assistant(house)
    skill = Skill(house, None, clock=lambda: NOW)
    skill.done = [{"at": NOW - 5, "said": "que me ponga el siguiente capítulo"}]
    remote.skill_ready = lambda: True
    remote.skill_handled = skill.handled
    say(house, remote, "Siguiente capítulo")
    say(house, remote, "Usa Atalaya para poner la serie", "Skills", ago=1)
    assert not assistant.asked and not house.calls and not remote.done


def test_other_services_never_turn_an_echo_reply_into_a_tv_command():
    house = House()
    remote, assistant = with_assistant(house)
    say(house, remote, "Pon canciones de la Atalaya", "Música y Audio", ago=6)
    assert remote.recent[-1]["status"] == "other_service"
    say(house, remote, "Pausa.", "No pares", ago=5)
    say(house, remote, "Apaga la tele.", "Solicitud de anuncio", ago=4)
    say(house, remote, "Siguiente capítulo", "No", ago=3)
    assert not assistant.asked and not house.calls


def test_a_known_skill_order_can_only_mask_its_own_echo():
    from atalaya_server.alexa_skill import Skill

    house = House()
    skill = Skill(house, None, clock=lambda: NOW)
    skill.done = [{"at": NOW - 5, "said": "pausa la tele", "event": "event.otro_voice_event"}]
    remote = remote_for(house)
    remote.skill_handled = skill.handled
    say(house, remote, "Pausa la tele")
    assert len(house.calls) == 1 and house.calls[0][1] == "media_pause"


async def test_a_stalled_assistant_expires_and_the_next_command_still_runs(monkeypatch):
    from atalaya_server import alexa_remote

    house = House()
    remote, assistant = with_assistant(house)

    async def stalled(*_args, **_kwargs):
        await asyncio.sleep(10)
        yield {"type": "reply", "text": "old"}

    monkeypatch.setattr(assistant, "chat", stalled)
    monkeypatch.setattr(alexa_remote, "ASK_SECONDS", 0.01)
    for i, words in enumerate(("¿Cuándo termina el capítulo?", "Pausa la tele")):
        remote.changed(
            "event.echo_voice_event",
            {"s": iso(NOW - 2 + i), "a": {"voice_command": "Control de Reproducción", "voice_reply": words}},
        )
    await asyncio.gather(*remote._workers.values())
    assert [call[1] for call in house.calls] == ["send_message", "media_pause"]
    assert [trace["status"] for trace in remote.recent] == ["error", "player"]


async def test_an_echo_can_finish_the_same_event_before_the_next_poll():
    house = House()
    remote = remote_for(house)
    event = "event.echo_voice_event"
    for command, reply in [
        ("", "Pausa."),
        ("Control de Reproducción", "Pausa."),
        ("Control de Reproducción", "Pausa."),
    ]:
        house.states[event] = {"s": iso(NOW - 1), "a": {"voice_command": command, "voice_reply": reply}}
        await remote.check()
    assert [c[1] for c in house.calls] == ["media_pause"]
