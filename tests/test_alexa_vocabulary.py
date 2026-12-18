"""The daily voice dictionary only suggests names that are still in the house."""

import asyncio
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from atalaya_server.alexa_bridge import Bridge
from atalaya_server.alexa_skill import Skill
from atalaya_server.alexa_vocabulary import KEEP, Vocabulary, clean
from atalaya_server.demo import DemoHub
from atalaya_server.esports_brief import Briefing
from atalaya_server.tools import Toolbox
from atalaya_server.watching import Show

NOW = datetime(2026, 1, 1, 10, tzinfo=UTC).timestamp()


@pytest.fixture
def home(tmp_path):
    hub = DemoHub()
    box = Toolbox(hub)
    box.watching.shows = {
        "show": Show(id="show", name="A Long Title", catalog=4, app="TV", episode_title="private", last_seen=NOW)
    }
    box.watching.tracked = {}
    source = SimpleNamespace(
        games=[{"appid": 41, "name": "New Game"}, {"appid": 42, "name": "private"}], shown=[41], playing=[]
    )
    box.pcs = SimpleNamespace(paired={"private": source}, play=AsyncMock(return_value={"ok": True}))
    channels = [
        SimpleNamespace(name="Open Channel", id="private", house=True),
        SimpleNamespace(name="private", id="other", house=False),
    ]
    box.creators = SimpleNamespace(visible=lambda _person: channels)
    now = [NOW]
    requests = []

    async def generate(prompt, text, schema, **kwargs):
        rows = json.loads(text)
        assert all(set(r) == {"name", "kind", "index"} for r in rows) and "private" not in text
        requests.append(rows)
        variants = {"juego": "jueguito", "serie": "aventura", "esport": "competicion", "canal": "canal abierto"}
        return {"names": [{"index": r["index"], "aliases": [variants[r["kind"]], "apaga la tele"]} for r in rows]}

    ai = SimpleNamespace(enabled=True, budget=Mock(), structured=generate)
    brief = Briefing(ai, tmp_path, lambda: UTC, clock=lambda: now[0], at="08:00")
    brief.games = [next(iter(brief.catalog))]
    box.briefing = brief
    daily = Vocabulary(box, brief, brief.clock)
    brief.voice_update = daily.update
    bridge = Bridge(hub, box, briefing=brief)
    skill = Skill(hub, None, bridge=bridge, series=True, clock=brief.clock)
    bridge.daily = skill.daily = daily
    bridge.actions["seguir_viendo"] = AsyncMock(return_value="OK")
    return SimpleNamespace(
        box=box, now=now, requests=requests, daily=daily, brief=brief, skill=skill, bridge=bridge, source=source
    )


async def turn(home, phrase, device="echo"):
    intent = (
        {"name": "AMAZON.YesIntent"}
        if phrase == "sí"
        else {"name": "FraseLibre", "slots": {"frase": {"value": phrase}}}
    )
    body = {
        "session": {"new": False, "sessionId": "a"},
        "context": {"System": {"device": {"deviceId": device}}},
        "request": {"type": "IntentRequest", "intent": intent},
    }
    return (await home.skill.handle(body))["response"]["outputSpeech"]["text"]


async def test_briefing_generates_only_changes_and_keeps_private_data_out(home):
    home.now[0] -= 10800
    await home.daily.update()
    assert not home.requests
    home.now[0] = NOW
    home.brief.games = []
    await home.brief.tick()
    await asyncio.gather(*home.brief._tasks)
    assert len(home.requests) == 1 and len(home.requests[0]) == 3
    assert home.daily.status()["aliases"] == 3
    assert "aventura" not in json.dumps(home.daily.status())
    home.brief.games = [next(iter(home.brief.catalog))]
    restart = Vocabulary(home.box, home.brief, home.brief.clock)
    await restart.update()
    assert len(home.requests) == 1 and restart.status()["pending"] == 1
    home.now[0] += 86400
    await asyncio.gather(restart.update(), restart.update())
    assert len(home.requests) == 2 and len(home.requests[1]) == 1
    assert restart.status()["pending"] == 0
    assert restart.find("serie", "aventura")[0].target == "show"
    assert not restart.find("serie", "apaga la tele")
    assert not clean(["pausa", "123", "X", "activar https://example.com", None])


async def test_stale_series_follow_and_unfollow_do_not_erase_history(home):
    await home.daily.update()
    watching = home.box.watching
    home.now[0] += KEEP + 1
    assert not home.daily.find("serie", "aventura")
    watching.tracked["c4"] = {"title": "A Long Title", "catalog": 4}
    assert home.daily.find("serie", "aventura")
    watching.shows["show"].last_seen = home.now[0]
    assert watching.untrack("c4")
    assert not home.daily.find("serie", "aventura")
    assert watching.shows["show"].voice_hidden
    assert "ninguna serie" in await turn(home, "pon mi serie")
    await home.daily.update()
    assert "serie:A Long Title" not in home.daily.aliases
    assert "show" in watching.shows


async def test_recognition_and_playback_require_confirmation_on_the_same_device(home):
    await home.daily.update()
    assert "aventura" in await turn(home, "cómo puedo pedir la serie A Long Title")
    assert "A Long Title" in await turn(home, "reconoces la serie aventura")
    assert "¿Quieres ver" in await turn(home, "pon aventura")
    await turn(home, "sí", "another")
    resume = home.bridge.actions["seguir_viendo"]
    resume.assert_not_awaited()
    assert await turn(home, "sí") == "OK"
    resume.assert_awaited_once()
    assert "jugar" in await turn(home, "pon el juego jueguito")
    home.source.shown = []
    assert "Ya no" in await turn(home, "sí")
    home.box.pcs.play.assert_not_awaited()
    home.source.shown = [41]
    await turn(home, "abre el juego jueguito")
    assert "New Game" in await turn(home, "sí")
    home.box.pcs.play.assert_awaited_once_with("private", 41, "Alexa")


async def test_collisions_and_invalid_responses_never_replace_existing_hints(home):
    await home.daily.update()
    home.box.watching.tracked["c9"] = {"catalog": 9, "title": "Other"}
    home.brief.assistant.structured = AsyncMock(return_value={"names": [{"index": 99, "aliases": ["fake"]}]})
    await home.daily.update(manual=True)
    assert home.daily.status()["retry"] and home.daily.find("serie", "aventura")
    home.daily.aliases["serie:Other"] = ["aventura"]
    assert "varias" in await turn(home, "pon aventura")
    await turn(home, "sí")
    home.bridge.actions["seguir_viendo"].assert_not_awaited()


async def test_help_offers_an_alternative_even_when_the_model_just_repeats_the_title(home):
    show = home.box.watching.shows["show"]
    show.name = "Frieren: Beyond Journey's End"
    home.daily.aliases["serie:" + show.name] = ["frieren", "frie ren"]
    assert await turn(home, "cómo puedo pedir la serie Frieren") == "Puedes decir pon la elfa."
    assert len(home.daily.find("serie", "la elfa")) == 1
    home.bridge.actions["seguir_viendo"].assert_not_awaited()


async def test_followed_games_and_shared_channels_only(home):
    await home.daily.update()
    home.bridge.actions["esports_briefing"] = AsyncMock(return_value="Hoy.")
    assert await turn(home, "resumen de competicion") == "Hoy."
    assert "Open Channel" in await turn(home, "reconoces el canal canal abierto")
    home.box.creators.visible(None)[0].house = False
    home.brief.games = []
    assert not home.daily.find("canal", "canal abierto")
    assert not home.daily.find("esport", "competicion")
    await home.daily.update()
    assert len(home.daily.aliases) == 2


async def test_series_scene_follows_activity_but_pinned_title_never_drifts(home):
    bridge = home.bridge
    bridge.resume = AsyncMock(return_value="OK")
    scene = {"accion": "serie_activa"}
    pinned = {**scene, "titulo": "Frieren"}
    shows = home.box.watching.shows
    shows["app"] = Show("app", "TV", "TV", series=False, last_seen=NOW + 10)
    assert await bridge.answer(scene) == "OK"
    bridge.resume.assert_awaited_once_with({**scene, "serie": "show"})
    shows["elf"] = Show("elf", "TV", "Frieren: Beyond Journey’s End", last_seen=NOW + 1)
    assert await bridge.answer(scene) == "OK"
    bridge.resume.assert_awaited_with({**scene, "serie": "elf"})
    assert await bridge.answer(pinned) == "OK"
    bridge.resume.assert_awaited_with({**pinned, "serie": "elf"})
    bridge.resume.reset_mock()
    shows["other"] = Show("other", "TV", "Frieren", last_seen=NOW)
    assert "varias" in await bridge.answer(pinned)
    shows["elf"].voice_hidden = True
    shows["other"].last_seen = NOW - KEEP - 1
    home.daily.aliases["serie:A Long Title"] = ["frieren"]
    assert "No encuentro" in await bridge.answer(pinned)
    assert "Falta" in await bridge.answer({**scene, "titulo": " "})
    shows["show"].voice_hidden = True
    assert "No encuentro" in await bridge.answer(scene)
    bridge.resume.assert_not_awaited()
