"""The house's Alexa skill: who may call it, what it hears and what it answers."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from atalaya_server import alexa_skill
from atalaya_server.access import Access
from atalaya_server.alexa_skill import HEADER, INTENTS, PATH, Skill, interaction_model, lambda_code, spoken, words_of
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"
NAME = "casa.example.com"
NOW = 1_800_000_000.0
SKILL_ID = "amzn1.ask.skill.11111111-2222-3333-4444-555555555555"


class Budget:
    def take(self, _kind: str, _address: str) -> None:
        return None


class Assistant:
    enabled = True

    def __init__(self, reply: str = "Pongo Frieren por donde ibais.", seconds: float = 0.0) -> None:
        self.reply, self.seconds, self.asked, self.budget = reply, seconds, [], Budget()

    async def chat(self, messages, *, mode, viewer, actor, lang):
        self.asked.append((messages[-1]["content"], viewer.address, actor))
        await asyncio.sleep(self.seconds)
        yield {"type": "reply", "text": self.reply}


class Home:
    """What the skill needs of the house: its Echos and somewhere to speak."""

    def __init__(self) -> None:
        self.areas = [{"id": "living_room", "name": "Salón"}, {"id": "bedroom", "name": "Dormitorio"}]
        self.entities = {
            "event.salon_voice_event": {"platform": "alexa_devices", "device": "d1", "area": "living_room"},
            "notify.salon_speak": {"platform": "alexa_devices", "device": "d1"},
            "event.dormitorio_voice_event": {"platform": "alexa_devices", "device": "d2", "area": "bedroom"},
            "notify.dormitorio_speak": {"platform": "alexa_devices", "device": "d2"},
        }
        self.states: dict = {}
        self.calls: list = []

    async def call_service(self, domain, service, target, data=None):
        self.calls.append((domain, service, target["entity_id"], data or {}))


def asks(intent: str = "FraseQue", value: str | None = "ponga Frieren por donde íbamos", device: str = "dev1") -> dict:
    slots = {"frase": {"name": "frase", "value": value}} if value is not None else {}
    return {
        "version": "1.0",
        "session": {"new": True, "application": {"applicationId": SKILL_ID}},
        "context": {"System": {"application": {"applicationId": SKILL_ID}, "device": {"deviceId": device}}},
        "request": {"type": "IntentRequest", "intent": {"name": intent, "slots": slots}},
    }


def text_of(answer: dict) -> str:
    return answer["response"]["outputSpeech"]["text"]


# ---- what is said ----------------------------------------------------------------------------------


def test_the_first_word_is_put_back_before_what_the_slot_caught():
    assert words_of(asks()["request"]) == "que ponga Frieren por donde íbamos"
    assert words_of(asks("FrasePon", "el siguiente capítulo")["request"]) == "pon el siguiente capítulo"
    assert words_of(asks("FraseCuanto", "llevamos gastado este mes")["request"]) == "cuánto llevamos gastado este mes"
    assert words_of(asks("FraseQue", None)["request"]) is None
    assert words_of(asks("FrasePausa", None)["request"]) == "pausa"  # said alone
    assert words_of(asks("AMAZON.FallbackIntent", None)["request"]) is None


def test_the_model_has_every_intent_with_a_word_before_its_slot():
    model = interaction_model()["interactionModel"]["languageModel"]
    assert model["invocationName"] == "atalaya"
    names = {intent["name"] for intent in model["intents"]}
    assert set(INTENTS) <= names and {"AMAZON.StopIntent", "AMAZON.HelpIntent", "AMAZON.FallbackIntent"} <= names
    for intent in model["intents"]:
        for sample in intent["samples"]:
            # AMAZON.SearchQuery never stands alone, and each way of saying it is one of a kind
            assert "{frase}" not in sample or (sample.endswith(" {frase}") and len(sample.split()) in (2, 3))
    samples = [sample for intent in model["intents"] for sample in intent["samples"]]
    assert len(samples) == len(set(samples))
    # «dile a Atalaya que ponga…» arrives as «ponga…»: the form after «que» is there too
    assert {"pon {frase}", "ponga {frase}", "que ponga {frase}", "apague {frase}", "pausa"} <= set(samples)


def test_an_answer_is_said_without_the_marks_of_writing():
    assert spoken("**Hecho**: pongo [Frieren](https://x.example) en la tele.\n\n- uno") == (
        "Hecho: pongo Frieren en la tele. - uno"
    )
    assert len(spoken("palabra " * 300)) <= alexa_skill.MAX_SPOKEN + 1


def test_the_code_passes_the_request_on_with_the_secret():
    code = lambda_code("https://casa.example.com/api/alexa-skill", "s3cret")
    compile(code, "lambda_function.py", "exec")
    assert "'https://casa.example.com/api/alexa-skill'" in code and "'s3cret'" in code and HEADER in code


# ---- what is answered ------------------------------------------------------------------------------


async def test_the_words_go_to_the_assistant_and_its_answer_is_the_skills():
    home, assistant = Home(), Assistant()
    skill = Skill(home, assistant, clock=lambda: NOW)
    answer = await skill.handle(asks())
    assert text_of(answer) == "Pongo Frieren por donde ibais." and answer["response"]["shouldEndSession"]
    [(question, address, actor)] = assistant.asked
    assert question.endswith("que ponga Frieren por donde íbamos") and (address, actor) == ("alexa", "Alexa")
    assert home.calls == []  # said by the skill itself, not again on the Echo


async def test_opening_the_skill_waits_for_the_order():
    skill = Skill(Home(), Assistant())
    answer = await skill.handle({"request": {"type": "LaunchRequest"}})
    assert text_of(answer) == alexa_skill.HELLO and not answer["response"]["shouldEndSession"]
    assert (await skill.handle({"request": {"type": "SessionEndedRequest"}}))["response"] == {}
    assert text_of(await skill.handle(asks("AMAZON.StopIntent", None))) == "Vale."
    lost = await skill.handle(asks("AMAZON.FallbackIntent", None))
    assert text_of(lost) == alexa_skill.NOT_UNDERSTOOD and not lost["response"]["shouldEndSession"]
    assert skill.done[-1]["intent"] == "AMAZON.FallbackIntent"  # kept, to see what was not understood


async def test_a_slow_answer_is_said_later_on_the_echo_spoken_to(monkeypatch):
    monkeypatch.setattr(alexa_skill, "ANSWER_SECONDS", 0.02)
    home, assistant = Home(), Assistant(seconds=0.08)
    # the bedroom's Echo is the one whose voice event moved at the request
    home.states["event.dormitorio_voice_event"] = {"s": datetime.fromtimestamp(NOW - 2, UTC).isoformat()}
    home.states["event.salon_voice_event"] = {"s": datetime.fromtimestamp(NOW - 900, UTC).isoformat()}
    skill = Skill(home, assistant, clock=lambda: NOW)
    assert text_of(await skill.handle(asks())) == alexa_skill.WORKING
    await asyncio.sleep(0.15)
    assert home.calls == [
        ("notify", "send_message", ["notify.dormitorio_speak"], {"message": "Pongo Frieren por donde ibais."})
    ]
    assert skill.devices == {"dev1": "event.dormitorio_voice_event"}  # learnt for the next time


async def test_with_no_echo_told_apart_the_living_rooms_speaks(monkeypatch):
    monkeypatch.setattr(alexa_skill, "ANSWER_SECONDS", 0.02)
    home = Home()
    skill = Skill(home, Assistant(seconds=0.06), clock=lambda: NOW)
    await skill.handle(asks())
    await asyncio.sleep(0.12)
    assert home.calls[0][2] == [alexa_skill.DEFAULT_ECHO]


async def test_without_the_assistant_it_says_so():
    assert text_of(await Skill(Home(), None).handle(asks())) == alexa_skill.NO_ASSISTANT


# ---- who may call ----------------------------------------------------------------------------------


def test_the_secret_and_the_skill_are_kept(tmp_path):
    path = tmp_path / "alexa_skill.json"
    first = Skill(Home(), None, path)
    assert first.is_ours(asks()) and first.skill_id == SKILL_ID
    again = Skill(Home(), None, path)
    assert again.secret == first.secret and again.skill_id == SKILL_ID
    other = asks()
    other["context"]["System"]["application"]["applicationId"] = "amzn1.ask.skill.another"
    assert not again.is_ours(other)
    assert not Skill(Home(), None).is_ours({"request": {}})


def test_too_many_wrong_secrets_close_the_path():
    now = [NOW]
    skill = Skill(Home(), None, clock=lambda: now[0])
    for _ in range(alexa_skill.WRONG[0]):
        assert not skill.knows("nope") and not skill.knows(None)
    assert skill.closed()
    now[0] += alexa_skill.WRONG[1] + 1
    assert not skill.closed() and skill.knows(skill.secret)


@pytest.fixture
async def house(tmp_path):
    hub = DemoHub()
    access = Access(hub, tmp_path / "devices.json", NAME, 0)
    app = create_app(hub, static_dir=WEB, access=access)
    skill = Skill(Home(), Assistant(), tmp_path / "alexa_skill.json")
    alexa_skill.setup(app, skill, access)
    runner = web.AppRunner(app)
    await runner.setup()
    sites = [web.TCPSite(runner, "127.0.0.1", 0), web.TCPSite(runner, "127.0.0.1", 0)]
    for site in sites:
        await site.start()
    home, public = (site._server.sockets[0].getsockname()[1] for site in sites)
    access.port = public
    async with aiohttp.ClientSession(cookie_jar=aiohttp.DummyCookieJar()) as session:
        yield session, skill, f"http://127.0.0.1:{home}", f"http://127.0.0.1:{public}"
    await runner.cleanup()


async def test_from_the_internet_only_the_skill_with_its_secret_is_answered(house):
    session, skill, home, public = house
    outside = {"Host": NAME}  # as the skill's code calls: no cookie, no Origin
    async with session.post(public + PATH, json=asks(), headers=outside) as response:
        assert response.status == 403
    async with session.post(public + PATH, json=asks(), headers={**outside, HEADER: "wrong"}) as response:
        assert response.status == 403
    async with session.post(public + PATH, json=asks(), headers={**outside, HEADER: skill.secret}) as response:
        assert response.status == 200
        assert text_of(await response.json()) == "Pongo Frieren por donde ibais."
    # the same secret from another skill is refused once ours is known
    other = json.loads(json.dumps(asks()).replace(SKILL_ID, "amzn1.ask.skill.another"))
    async with session.post(public + PATH, json=other, headers={**outside, HEADER: skill.secret}) as response:
        assert response.status == 403
    # and the secret is never told outside, nor does the open path open anything else
    async with session.get(public + PATH, headers=outside) as response:
        assert response.status == 401
    async with session.post(public + "/api/chat", json={}, headers={**outside, HEADER: skill.secret}) as response:
        assert response.status in (401, 403)
    async with session.get(home + PATH) as response:
        told = await response.json()
        assert told["url"] == f"https://{NAME}{PATH}" and skill.secret in told["code"]
