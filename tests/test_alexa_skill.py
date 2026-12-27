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

    async def chat(self, messages, *, mode, viewer, actor, lang, **_):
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
    assert "directives" not in answer["response"]  # older interaction model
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


def test_current_slot_format_and_limits():
    request = asks("FrasePon", None)["request"]
    slot = {"slotValue": {"type": "Simple", "value": "Frieren"}}
    request["intent"]["slots"] = {"frase": slot}
    assert words_of(request) == "pon Frieren"
    slot["slotValue"]["type"] = "List"
    assert words_of(request) is None
    assert words_of(asks("FrasePon", "el siguiente capítulo " + "x" * 300)["request"]) is None
    assert words_of(asks("FrasePon", None)["request"]) is None
    assert words_of(asks("FraseLibre", "prueba de voz")["request"]) == "prueba de voz"


def test_model_supports_one_shot_spanish_and_a_free_follow_up():
    model = interaction_model()["interactionModel"]
    intents = {i["name"]: i for i in model["languageModel"]["intents"]}
    assert "ponga la serie {titulo}" in intents["VerSerie"]["samples"]
    assert {"que ponga la serie {titulo}", "siga con la serie {titulo}"} <= set(intents["VerSerie"]["samples"])
    # Public reference names live only in the slot vocabulary, never in per-show intents or samples.
    assert "frieren" not in json.dumps(intents).lower()
    names = {v["name"]["value"]: v["name"] for v in model["languageModel"]["types"][0]["values"]}
    assert "Sousou no Frieren" in names["Frieren"]["synonyms"]
    assert {"La elfa", "De la elfa"} <= set(names["Frieren"]["synonyms"])
    assert "fire" not in json.dumps(names).lower()
    assert "Attack on Titan" in names["Ataque a los titanes"]["synonyms"]
    assert {"me ponga {frase}", "nos ponga {frase}"} <= set(intents["FrasePon"]["samples"])
    assert "me diga {frase}" in intents["FraseDime"]["samples"]
    assert {"que {frase}", "qué {frase}"} <= set(intents["FraseQue"]["samples"])
    assert "reanude" in intents["FraseSigue"]["samples"]
    assert "apague {frase}" in intents["FraseApaga"]["samples"]
    dialog = model["dialog"]["intents"][0]
    assert dialog["name"] == "FraseLibre"
    assert intents[dialog["name"]]["slots"][0]["samples"] == ["{frase}"]
    assert dialog["slots"][0]["prompts"]["elicitation"] == model["prompts"][0]["id"]


async def test_an_explicit_free_turn_requests_the_slot_only_on_the_new_model():
    skill = Skill(Home(), None)
    answer = await skill.handle(asks("FraseLibre", None))
    assert answer["response"]["directives"][0]["slotToElicit"] == "frase"
    assert answer["response"]["shouldEndSession"] is False
    assert (await skill.handle({"request": {"type": "LaunchRequest"}}))["response"]["directives"][0][
        "slotToElicit"
    ] == "frase"
    assert text_of(await skill.handle(asks("FraseLibre", "¿me oyes?"))) == "Sí, te oigo. Soy Atalaya."
    assert text_of(await skill.handle(asks("FraseDime", "si me oyes"))) == "Sí, te oigo. Soy Atalaya."
    assert not skill.hub.calls


async def test_identical_request_ids_coalesce_during_and_after_work():
    assistant = Assistant(seconds=0.01)
    skill = Skill(Home(), assistant)
    order = asks()
    order["request"]["requestId"] = "request1"
    first, second = await asyncio.gather(skill.handle(order), skill.handle(order))
    assert first == second == await skill.handle(order)
    assert len(assistant.asked) == len(skill.done) == 1
    order["request"]["requestId"] = "request2"
    assert await skill.handle(order) == first
    assert len(assistant.asked) == 2  # actually said a second time


async def test_one_delayed_reply_per_id_and_the_learned_echo_wins(monkeypatch):
    monkeypatch.setattr(alexa_skill, "ANSWER_SECONDS", 0.001)
    home = Home()
    home.states["event.dormitorio_voice_event"] = {"s": datetime.fromtimestamp(NOW - 1, UTC).isoformat()}
    skill = Skill(home, Assistant(seconds=0.03), clock=lambda: NOW)
    skill.devices["dev1"] = "event.salon_voice_event"
    order = asks()
    order["request"]["requestId"] = "request"
    await asyncio.gather(skill.handle(order), skill.handle(order))
    await asyncio.sleep(0.08)
    assert len(home.calls) == 1 and home.calls[0][2] == ["notify.salon_speak"]
    assert skill.recent[-1]["delivery"] == "notify"


async def test_no_false_success_on_silence_timeout_or_budget_exhaustion(monkeypatch):
    for text in ("", "…", "..."):
        assert text_of(await Skill(Home(), Assistant(reply=text)).handle(asks())) == alexa_skill.UNCERTAIN
    monkeypatch.setattr(alexa_skill, "WORK_SECONDS", 0.001)
    assert text_of(await Skill(Home(), Assistant(seconds=0.5)).handle(asks())) == alexa_skill.UNCERTAIN

    def exhausted(*args):
        raise alexa_skill.BudgetError

    assistant = Assistant()
    assistant.budget.take = exhausted
    assert text_of(await Skill(Home(), assistant).handle(asks())) == alexa_skill.LIMIT


async def test_an_unrelated_bad_key_cannot_lock_out_the_linked_skill(house):
    session, skill, home, public = house
    headers = {"Host": NAME, HEADER: skill.secret}
    for _ in range(alexa_skill.WRONG[0]):
        skill.knows("bad")
    async with session.post(public + PATH, headers={"Host": NAME}, json=asks()) as response:
        assert response.status == 429
    async with session.post(public + PATH, headers=headers, json=asks()) as response:
        assert response.status == 200
    invalid = asks()
    invalid["request"]["timestamp"] = "2001-01-01T00:00:00Z"
    async with session.post(public + PATH, headers=headers, json=invalid) as response:
        assert response.status == 403
    for invalid in ({"request": []}, {"context": ["x"], "request": {"type": "LaunchRequest"}}):
        async with session.post(public + PATH, headers=headers, json=invalid) as response:
            assert response.status in (400, 403)
    assert len(skill.assistant.asked) == 1


async def test_diagnostics_and_export_never_include_credentials_devices_or_words(house):
    session, skill, home, public = house
    skill.is_ours(asks())
    await skill.handle(asks("FraseBusca", "palabras privadas", "secret_device_id"))
    await skill.handle(asks("AMAZON.FallbackIntent", None))
    for path in ("/api/alexa/status", "/api/alexa/model"):
        async with session.get(home + path) as response:
            data = await response.json()
            assert all(
                value not in str(data)
                for value in (skill.secret, SKILL_ID, "secret_device_id", "palabras privadas", skill.assistant.reply)
            )
            if path.endswith("model"):
                assert data == interaction_model()
                assert "attachment" in response.headers["Content-Disposition"]
            else:
                assert response.headers["Cache-Control"] == "no-store"
                assert data["paired"]
                assert {r["status"] for r in data["recent"]} == {"answered", "fallback"}
                assert next(r for r in data["recent"] if r["status"] == "answered")["intent"] == "FraseBusca"
        async with session.get(public + path, headers={"Host": NAME}) as response:
            assert response.status == 401


@pytest.mark.parametrize(
    ("intent", "slot"),
    [
        ("VerSerie", "Frieren"),
        ("FrasePon", "la serie Frieren"),
        ("FraseQue", "me ponga Frieren por donde íbamos"),
        ("FraseLibre", "pon Frieren en la tele"),
    ],
)
async def test_frieren_targets_the_right_show_without_chat_or_a_second_speaker(monkeypatch, intent, slot):
    from atalaya_server import tv
    from atalaya_server.alexa_bridge import Bridge
    from atalaya_server.direct import Way
    from atalaya_server.tools import Toolbox
    from atalaya_server.watching import Show

    hub = DemoHub()
    box = Toolbox(hub)
    box.watching.shows = {
        "other": Show(id="other", name="Another", app="TV", last_seen=100),
        "series": Show(id="series", name="Frieren: Beyond Journey's End", app="Crunchyroll", season=1, episode=9),
    }
    asked = []

    async def way(show):
        assert show.id == "series"
        return Way("crunchyroll://series/GG5H5XQX4", press=True)

    async def play(_hub, item, link, app, actor, *, press):
        asked.append((item.id, link, app, actor, press))
        return {"plays": "episode"}

    monkeypatch.setattr(box.watching, "way_for", way)
    monkeypatch.setattr(tv, "open_link", play)
    skill = Skill(hub, None, bridge=Bridge(hub, box))
    body = asks(intent, slot)
    if intent == "VerSerie":
        body["request"]["intent"]["slots"] = {"titulo": {"name": "titulo", "value": slot}}
    answer = await skill.handle(body)
    assert "Frieren" in text_of(answer)
    assert asked == [("tv_salon", "crunchyroll://series/GG5H5XQX4", "Crunchyroll", "Alexa", True)]
    assert skill.recent[-1]["route"] == "direct"


async def test_explicit_living_room_order_handles_empty_alias_and_protects_ambiguous_names():
    from atalaya_server.alexa_bridge import Bridge
    from atalaya_server.tools import Toolbox

    home = Home()
    home.mode = "demo"
    home.areas[0]["name"] = "Sala de estar"
    home.areas.append({"id": "salon", "name": "Salón"})
    home.entities["light.sofa"] = {"area": "living_room"}
    home.states["light.sofa"] = {"s": "on"}
    box = Toolbox(home)
    skill = Skill(home, None, bridge=Bridge(home, box))
    calls = []

    async def call(domain, service, target, data):
        calls.append((domain, service, target))

    home.call_service = call
    answer = await skill.handle(asks("FraseQue", "apague las luces del salón"))
    assert "apagadas" in text_of(answer)
    assert calls == [("light", "turn_off", {"area_id": ["living_room"]})]
    home.entities["light.dos"] = {"area": "salon"}
    assert "varias habitaciones" in text_of(await skill.handle(asks("FraseEnciende", "la luz del salón")))
    assert len(calls) == 1


@pytest.mark.parametrize(
    ("phrase", "action"),
    [
        ("que me ponga el siguiente capítulo", "siguiente_capitulo"),
        ("que pase al episodio anterior", "capitulo_anterior"),
        ("que reanude", "reanudar"),
        ("pon en pausa la tele", "pausa"),
        ("que me diga qué estamos viendo", "que_ponen"),
        ("que active el modo automático", "modo_automatico"),
        ("cuánto llevamos gastado este mes", "gasto"),
        ("que apague la tele en media hora", "tele_dormir"),
        ("podrías apagar la tele en treinta y cinco minutos", "tele_dormir"),
        ("que ponga el volumen de la tele al ochenta por ciento", "tele_volumen"),
        ("adelanta medio minuto", "tele_saltar"),
        ("qué estamos viendo", "que_ponen"),
        ("baja el volumen de la música", None),
        ("que no apague la tele en media hora", None),
        ("que pause la música", None),
        ("pausa la serie y baja las luces", None),
    ],
)
def test_exact_orders_do_not_consume_a_compound_request(phrase, action):
    from atalaya_server.alexa_orders import normalized, scene

    assert (scene(normalized(phrase)) or {}).get("accion") == action


async def test_series_hints_are_opt_in_bounded_and_refresh_when_the_skill_opens():
    from atalaya_server.alexa_bridge import Bridge
    from atalaya_server.tools import Toolbox
    from atalaya_server.watching import Show

    hub = DemoHub()
    box = Toolbox(hub)
    bridge = Bridge(hub, box)
    request = {"request": {"type": "LaunchRequest"}}
    skill = Skill(hub, None, bridge=bridge, series=True)
    box.watching.shows.clear()
    assert (await skill.handle(request))["response"]["directives"][0]["updateBehavior"] == "CLEAR"
    for i in range(16):
        box.watching.shows[str(i)] = Show(
            id=f"private{i}", name=f"Series {i}", episode_title="private", app="TV", last_seen=i
        )
    box.watching.shows["last"] = Show(
        id="private_key", name="La torre: El viaje", app="TV", season=7, episode=9, last_seen=25
    )
    box.watching.shows["app"] = Show(id="app", name="private", app="TV", series=False, last_seen=26)
    assert "directives" not in (await Skill(hub, None, bridge=bridge).handle(request))["response"]
    directive = (await skill.handle(request))["response"]["directives"][0]
    assert directive["type"] == "Dialog.UpdateDynamicEntities" and directive["updateBehavior"] == "REPLACE"
    assert "private" not in json.dumps(directive)
    values = directive["types"][0]["values"]
    assert len(values) == 12 and values[0]["name"] == {"value": "La torre El viaje", "synonyms": ["La torre"]}
    assert "Series 0" not in str(values)
    assert len({v["id"] for v in values}) == len(values)


async def test_new_skill_can_recover_from_a_fallback_with_a_free_turn():
    assistant = Assistant()
    skill = Skill(Home(), assistant, series=True)
    retry = await skill.handle(asks("AMAZON.FallbackIntent", None))
    assert not retry["response"]["shouldEndSession"]
    assert retry["response"]["directives"][0]["updatedIntent"]["name"] == "FraseLibre"
    await skill.handle(asks("FraseLibre", "¿Está todo bien en casa?"))
    assert assistant.asked[0][0].endswith("¿Está todo bien en casa?")


async def test_any_unseen_series_can_be_resumed_by_short_name_without_rebuilding_the_model(monkeypatch):
    from atalaya_server.alexa_bridge import Bridge
    from atalaya_server.tools import Toolbox
    from atalaya_server.watching import Show

    hub = DemoHub()
    box = Toolbox(hub)
    bridge = Bridge(hub, box)
    skill = Skill(hub, Assistant(), bridge=bridge)
    ids = []

    async def resume(data):
        ids.append(data["serie"])
        return "Reanudando."

    monkeypatch.setitem(bridge.actions, "seguir_viendo", resume)
    box.watching.shows["new"] = Show(id="new", name="El viaje: Otra historia", app="TV")
    assert text_of(await skill.handle(asks("FrasePon", "El viaje"))) == "Reanudando."
    box.watching.shows["second"] = Show(id="second", name="Días de verano", app="TV")
    await skill.handle(asks("FraseQue", "nos ponga días de verano en la tele"))
    assert ids == ["new", "second"] and not skill.assistant.asked
    await skill.handle(asks("FrasePon", "El viaje después de cenar"))
    assert len(skill.assistant.asked) == 1 and ids == ["new", "second"]


def _series_skill():
    from atalaya_server.alexa_bridge import Bridge
    from atalaya_server.tools import Toolbox
    from atalaya_server.watching import Show

    hub = DemoHub()
    box = Toolbox(hub)
    box.watching.shows = {"one": Show(id="one", name="Frieren: Beyond Journey's End", app="TV")}
    bridge = Bridge(hub, box)
    resumed = []

    async def resume(data):
        resumed.append(data["serie"])
        return "Reanudando."

    bridge.actions["seguir_viendo"] = resume
    return Skill(hub, Assistant(), bridge=bridge, series=True, clock=lambda: NOW), resumed


def turn(intent, value=None, *, session="a", device="echo", new=False):
    request = asks(intent, value, device)
    request["session"].update(sessionId=session, new=new)
    return request


async def test_a_near_title_only_plays_after_confirmation_on_the_same_echo_and_session():
    skill, resumed = _series_skill()
    answer = await skill.handle(turn("FrasePon", "la serie friren", new=True))
    assert "¿Quieres ver Frieren" in text_of(answer) and not answer["response"]["shouldEndSession"]
    assert "sessionAttributes" not in answer
    assert skill.handled("Pon la serie friren", NOW + 2)
    await skill.handle(turn("AMAZON.YesIntent", session="b"))
    await skill.handle(turn("AMAZON.YesIntent", device="other"))
    assert not resumed and not skill.assistant.asked
    yes = turn("AMAZON.YesIntent")
    assert text_of(await skill.handle(yes)) == "Reanudando."
    await skill.handle(yes)
    assert resumed == ["one"] and not skill.assistant.asked


@pytest.mark.parametrize(
    "words", ["pon fire en la televisión", "fire en en la televisión", "fiebre", "free ren", "fríen"]
)
async def test_uncertain_transcriptions_need_a_yes_and_do_not_launch_a_search(words):
    skill, resumed = _series_skill()
    reply = await skill.handle(turn("FrasePon", words))
    assert "¿Quieres ver Frieren" in text_of(reply) and not reply["response"]["shouldEndSession"]
    assert not resumed and not skill.assistant.asked
    await skill.handle(turn("AMAZON.YesIntent"))
    assert resumed == ["one"]


@pytest.mark.parametrize("exit_word", ["atrás", "salir", "ya está", "gracias"])
async def test_conversation_keeps_context_on_one_echo_and_exits(exit_word):
    skill, played = _series_skill()
    messages = []

    async def chat(history, **kwargs):
        messages.append(history)
        yield {"type": "reply", "text": "Aquí estoy."}

    skill.assistant.chat = chat
    response = await skill.handle(turn("FrasePon", "la elfa", new=True))
    assert played == ["one"] and not response["response"]["shouldEndSession"]
    assert response["response"]["directives"][0]["type"] == "Dialog.ElicitSlot"
    await skill.handle(turn("FraseLibre", "quién es el protagonista"))
    assert messages[-1][0]["content"] == "pon la elfa" and messages[-1][1]["content"] == "Reanudando."
    await skill.handle(turn("FraseLibre", "qué pasó", device="other"))
    assert len(messages[-1]) == 1
    end = await skill.handle(turn("FraseLibre", exit_word))
    assert end["response"]["shouldEndSession"] and "directives" not in end["response"]
    await skill.handle(turn("FraseLibre", "qué pasó"))
    assert len(messages[-1]) == 1 and played == ["one"]


@pytest.mark.parametrize("age", [5, 95])
async def test_missing_title_recovery_is_local_to_the_same_echo_and_expires(age):
    skill, played = _series_skill()
    skill.devices["echo"] = "event.living_voice_event"
    skill.missing_title("event.living_voice_event", NOW - age)

    def launch(device):
        body = turn("FrasePon", device=device, new=True)
        body["request"] = {"type": "LaunchRequest"}
        return body

    assert text_of(await skill.handle(launch("other"))) == "Dime."
    reply = await skill.handle(launch("echo"))
    assert not played and not skill.assistant.asked
    assert ("¿Quieres ver Frieren" in text_of(reply)) == (age < 90)
    await skill.handle(turn("AMAZON.YesIntent"))
    assert played == (["one"] if age < 90 else [])
    assert text_of(await skill.handle(launch("echo"))) == "Dime."


@pytest.mark.parametrize(
    "words", ["mi serie", "mi serie actual", "mi serie en la tele", "la elfa", "la serie de la elfa"]
)
async def test_continue_a_series_without_pronouncing_a_foreign_title(words):
    from atalaya_server.watching import Show

    skill, played = _series_skill()
    skill.bridge.toolbox.watching.shows["app"] = Show(id="app", name="TV", app="TV", series=False, last_seen=100)
    await skill.handle(turn("FrasePon", words))
    assert played == ["one"] and not skill.assistant.asked


@pytest.mark.parametrize(
    "start", ["Di a Atalaya que", "Di le a Atalaya que", "Dile a Atalaya que", "Pídele a Atalaya", "Abre Atalaya para"]
)
async def test_full_invocation_kept_in_the_free_slot_goes_directly_to_local_actions(start):
    skill, played = _series_skill()
    await skill.handle(turn("FraseLibre", f"Alexa, {start} me diga si está encendida la tele"))
    assert skill.recent[-1]["route"] == "direct" and not played
    await skill.handle(turn("FraseLibre", f"{start} ponga la serie de la elfa"))
    assert played == ["one"] and not skill.assistant.asked
    assert skill.handled("Di le a Atalaya que ponga Frieren", NOW + 2)


def test_asking_atalaya_keeps_the_question_word():
    from atalaya_server.alexa_orders import normalized

    assert normalized("Pregúntale a Atalaya qué estamos viendo") == "que estamos viendo"


async def test_missing_title_inside_the_skill_never_opens_search():
    skill, played = _series_skill()
    reply = await skill.handle(turn("FrasePon", "en la televisión"))
    assert "¿Quieres ver Frieren" in text_of(reply) and not played and not skill.assistant.asked
    await skill.handle(turn("AMAZON.NoIntent"))
    await skill.handle(turn("AMAZON.YesIntent"))
    assert not played


@pytest.mark.parametrize(
    ("name", "words"),
    [
        ("Frieren: Beyond Journey's End", "ponga sousou no frieren en la tv"),
        ("Ataque a los titanes", "ponga la serie shingeki no kyojin"),
        ("One Piece", "ponga wan pis en la televisión"),
        ("La torre – Un nuevo comienzo", "ponga la torre en la tele"),
    ],
)
async def test_spoken_names_resolve_only_in_the_current_library(name, words):
    skill, resumed = _series_skill()
    skill.bridge.toolbox.watching.shows["one"].name = name
    await skill.handle(turn("FraseQue", words))
    assert resumed == ["one"] and not skill.assistant.asked


async def test_echo_video_events_are_silent_and_never_guess_a_title(monkeypatch):
    from atalaya_server.alexa_orders import video_request

    skill, played = _series_skill()
    bridge = skill.bridge
    area = bridge.hub.entities["media_player.tv_salon"]["area"]
    monkeypatch.setattr(bridge, "resume", bridge.actions["seguir_viendo"])
    assert await video_request(bridge, "pon pon fire en la television", area) == "title_unclear"
    assert await video_request(bridge, "pon frieren en la tele", "another-room") == "no_player"
    assert await video_request(bridge, "pon una serie y apaga la tele", area) is None
    assert not played
    assert await video_request(bridge, "pon frieren en la tele", area) == "series_play"
    assert played == ["one"] and not skill.assistant.asked


async def test_an_echo_repeating_a_skill_title_with_a_different_carrier_phrase_does_not_play_twice():
    skill, played = _series_skill()
    await skill.handle(turn("FraseQue", "ponga la serie Frieren"))
    assert skill.handled("Pon Frieren en la televisión", NOW + 2)
    assert not skill.handled("Pon otra serie en la televisión", NOW + 2)
    assert played == ["one"]


@pytest.mark.parametrize("words", ["continúa la reproducción", "sigue viendo", "retoma lo que estaba viendo"])
async def test_a_paused_video_resumes_without_reopening_the_app_or_searching(monkeypatch, words):
    import time

    skill, _ = _series_skill()
    hub = skill.hub
    skill.bridge.actions["seguir_viendo"] = skill.bridge.resume
    calls = []

    async def collect(domain, service, target, data):
        calls.append((domain, service, target["entity_id"], data))

    monkeypatch.setattr(hub, "call_service", collect)
    hub._update("media_player.tv_salon", "on", source="Apple OTT")
    hub._update("media_player.apple_tv_salon", "paused", media_content_type="video")
    hub.states["media_player.tv_salon"]["lc"] = datetime.fromtimestamp(time.time() - 600, UTC).isoformat()
    hub.states["media_player.apple_tv_salon"]["lc"] = datetime.fromtimestamp(time.time() - 52, UTC).isoformat()
    answer = await skill.handle(turn("FraseLibre", words))
    assert text_of(answer) == "Sigo."
    assert calls == [("media_player", "media_play", ["media_player.apple_tv_salon"], {})]
    assert not skill.assistant.asked


@pytest.mark.parametrize("reason", ["expired", "new", "cancel", "denied", "interrupted", "changed"])
async def test_an_expired_or_replaced_suggestion_never_plays(reason):
    skill, resumed = _series_skill()
    await skill.handle(turn("FrasePon", "frierren"))
    if reason == "expired":
        skill.clock = lambda: NOW + 100
    elif reason == "cancel":
        await skill.handle(turn("AMAZON.CancelIntent"))
    elif reason == "denied":
        await skill.handle(turn("AMAZON.NoIntent"))
    elif reason == "interrupted":
        await skill.handle(turn("AMAZON.HelpIntent"))
    elif reason == "changed":
        await skill.handle(
            {
                "session": {"sessionId": "a"},
                "context": turn("AMAZON.NoIntent")["context"],
                "request": {"type": "SessionEndedRequest"},
            }
        )
    await skill.handle(turn("AMAZON.YesIntent", new=reason == "new"))
    assert not resumed and not skill.assistant.asked


async def test_the_title_check_is_read_only_for_the_typed_and_open_slots():
    skill, resumed = _series_skill()
    typed = turn("PruebaSerie")
    typed["request"]["intent"]["slots"] = {"titulo": {"name": "titulo", "value": "Frieren"}}
    for req in (
        typed,
        turn("FraseSi", "reconoce la serie Frieren"),
        turn("FraseDime", "si reconoces la serie Frieren"),
    ):
        assert "Sí, reconozco Frieren" in text_of(await skill.handle(req))
    assert "No la encuentro" in text_of(await skill.handle(turn("FraseLibre", "conoces la serie desconocida")))
    assert not resumed and not skill.assistant.asked
    assert text_of(await skill.handle(turn("FraseQuiero", "seguir viendo Frieren"))) == "Reanudando."
    assert resumed == ["one"]


async def test_two_similar_titles_need_the_full_title():
    from atalaya_server.watching import Show

    skill, resumed = _series_skill()
    skill.bridge.toolbox.watching.shows["two"] = Show(id="two", name="Frieren: Otra historia", app="TV")
    for title in ("frieren", "friren"):
        reply = await skill.handle(turn("FrasePon", title))
        assert not reply["response"]["shouldEndSession"] and "título completo" in text_of(reply)
        await skill.handle(turn("AMAZON.YesIntent"))
    assert not resumed and not skill.assistant.asked
    await skill.handle(turn("FrasePon", "Frieren otra historia"))
    assert resumed == ["two"]


def test_private_storage_survives_unknown_device_entries(tmp_path):
    path = tmp_path / "alexa_skill.json"
    skill = Skill(Home(), None, path)
    assert path.stat().st_mode & 0o777 == 0o600
    path.write_text(json.dumps({"secret": skill.secret, "skill_id": SKILL_ID, "devices": "bad"}))
    restored = Skill(Home(), None, path)
    assert restored.secret == skill.secret and restored.skill_id == SKILL_ID and restored.devices == {}


async def test_tv_volume_and_seeking_use_existing_television_controls_only(monkeypatch):
    from atalaya_server.alexa_bridge import Bridge
    from atalaya_server.tools import Toolbox

    hub = DemoHub()
    box = Toolbox(hub)
    hub.states["media_player.tv_salon"]["s"] = "on"
    hub.states["media_player.apple_tv_salon"] = {"s": "paused", "a": {"media_position": 42, "media_duration": 120}}
    skill = Skill(hub, None, bridge=Bridge(hub, box))
    calls = []

    async def collect(domain, service, target, data):
        calls.append((domain, service, target["entity_id"], data))

    monkeypatch.setattr(hub, "call_service", collect)
    answer = await skill.handle(asks("FrasePon", "el volumen de la tele al veintidós por ciento"))
    assert "22 por ciento" in text_of(answer)
    assert calls == [("media_player", "volume_set", ["media_player.tv_salon"], {"volume_level": 0.22})]
    answer = await skill.handle(asks("FrasePon", "el volumen de la tele al 150"))
    assert "entre cero y cien" in text_of(answer) and len(calls) == 1
    await skill.handle(asks("FraseQue", "baje el volumen de la tele"))
    assert [c[1] for c in calls[1:]] == ["volume_down"] * 3
    await skill.handle(asks("FraseAdelanta", "treinta y dos segundos"))
    assert calls[-1] == ("media_player", "media_seek", ["media_player.apple_tv_salon"], {"seek_position": 74.0})
    await skill.handle(asks("FraseRetrocede", "dos minutos"))
    assert calls[-1][-1] == {"seek_position": 0}
    assert not any(c[0] == "notify" for c in calls)
    await box.sleep.stop()


@pytest.mark.parametrize(
    ("words", "action"),
    [
        ("que encienda la televisión", "tele_encender"),
        ("que apague la tele", "tele_apagar"),
        ("dime si está encendida la tele", "tele_estado"),
        ("que silencie la televisión", "tele_silenciar"),
        ("activa el sonido de la tele", "tele_escuchar"),
        ("pon el ordenador en la tele", "tele_pc"),
        ("que cambie al apple TV", "tele_app"),
        ("que ponga la entrada HDMI uno", "tele_entrada"),
        ("que ponga el sonido de la tele por la barra de sonido", "tele_sonido"),
        ("pulsa arriba en el Apple TV", "tele_tecla"),
        ("no apagues la tele", None),
        ("que encienda la tele si estamos en casa", None),
        ("apaga la tele y enciende la luz", None),
        ("enciende la tele del dormitorio", None),
        ("pon el ordenador en suspensión", None),
        ("que silencie la música", None),
        ("pon HDMI dos y apaga la tele", None),
        ("pulsa comprar en la tele", None),
    ],
)
def test_only_exact_tv_requests_use_local_controls(words, action):
    from atalaya_server.alexa_orders import normalized, scene

    assert (scene(normalized(words)) or {}).get("accion") == action


async def test_skill_opens_installed_apps_by_name_without_a_static_list_or_chat():
    from atalaya_server.alexa_bridge import Bridge
    from atalaya_server.tools import Toolbox

    hub = DemoHub()
    box = Toolbox(hub)
    assistant = Assistant()
    skill = Skill(hub, assistant, bridge=Bridge(hub, box))
    hub._update("media_player.tv_salon", "on", source="Apple OTT")
    attrs = hub.states["media_player.apple_tv_salon"]["a"]
    attrs["source_list"] = [*attrs["source_list"], "Nuevo Cine"]
    for words, app in [
        ("abra Disney plus", "Disney+"),
        ("ponga you tube en la tele", "YouTube"),
        ("abra Nuevo Cine", "Nuevo Cine"),
    ]:
        answer = await skill.handle(asks("FraseQue", words))
        assert app in text_of(answer) and skill.recent[-1]["route"] == "direct"
        assert hub.states["media_player.apple_tv_salon"]["a"]["app_name"] == app
    assert not assistant.asked
    hub.states["media_player.apple_tv_salon"]["a"]["source_list"].append("Nuevocine")
    for words in ("abra Nuevo Cine", "abra netflix y apague la tele", "no ponga YouTube", "ponga Netfli"):
        await skill.handle(asks("FraseQue", words))
        assert skill.recent[-1]["route"] == "assistant"
    assert hub.states["media_player.apple_tv_salon"]["a"]["app_name"] == "Nuevo Cine"
    assert len(assistant.asked) == 4
    await box.sleep.stop()


async def test_skill_uses_tv_state_and_only_the_inputs_listed_on_the_tv():
    from atalaya_server.alexa_bridge import Bridge
    from atalaya_server.tools import Toolbox

    hub = DemoHub()
    box = Toolbox(hub)
    skill = Skill(hub, None, bridge=Bridge(hub, box))
    media = "media_player.tv_salon"
    released = []
    hub.on_source_choice = released.append
    assert "apagada" in text_of(await skill.handle(asks("FraseDime", "si está encendida la tele")))
    await skill.handle(asks("FraseEnciende", "la tele"))
    assert hub.states[media]["s"] == "on"
    await skill.handle(asks("FraseSilencia", "la tele"))
    assert hub.states[media]["a"]["is_volume_muted"]
    await skill.handle(asks("FraseQuita", "el silencio de la tele"))
    assert not hub.states[media]["a"]["is_volume_muted"]
    await skill.handle(asks("FraseCambia", "a HDMI uno"))
    assert hub.states[media]["a"]["source"] == "HDMI 1"
    assert "No veo" in text_of(await skill.handle(asks("FrasePon", "HDMI cuatro")))
    assert hub.states[media]["a"]["source"] == "HDMI 1" and released == [media]
    await skill.handle(asks("FraseLibre", "pulsa derecha en la tele"))
    assert hub.pressed == [("remote.apple_tv_salon", "right")]
    await skill.handle(asks("FraseApaga", "la tele"))
    assert hub.states[media]["s"] == "off" and released == [media, media]
    await box.sleep.stop()


async def test_slow_tv_action_acknowledges_early_and_only_runs_once(monkeypatch):
    from atalaya_server.alexa_bridge import Bridge
    from atalaya_server.tools import Toolbox

    hub = DemoHub()
    box = Toolbox(hub)
    bridge = Bridge(hub, box)
    skill = Skill(hub, None, bridge=bridge)
    request = asks("FrasePon", "el Apple TV")
    request["request"]["requestId"] = "tv-wake"
    monkeypatch.setattr(alexa_skill, "TV_ANSWER_SECONDS", 0.02)
    finish = asyncio.Event()
    calls = []

    async def open_box(_data):
        calls.append("wake")
        await finish.wait()
        return "Listo."

    async def speak(domain, service, _target, data):
        assert (domain, service) == ("notify", "send_message")
        calls.append(data["message"])

    monkeypatch.setitem(bridge.actions, "tele_app", open_box)
    monkeypatch.setattr(hub, "call_service", speak)
    answer = await asyncio.wait_for(skill.handle(request), 1)
    assert text_of(answer) == alexa_skill.WORKING and calls == ["wake"]
    assert await skill.handle(request) == answer
    finish.set()
    await asyncio.gather(*skill._tasks)
    assert calls == ["wake", "Listo."]
    assert skill.recent[-1]["ack_ms"] <= skill.recent[-1]["ms"]
    assert skill.recent[-1]["delivery"] == "notify"
    await box.sleep.stop()


async def test_opening_a_new_model_asks_for_free_speech_even_with_titles_off(tmp_path):
    path = tmp_path / "alexa_skill.json"
    skill = Skill(Home(), None, path)
    assert "directives" not in (await skill.handle({"request": {"type": "LaunchRequest"}}))["response"]
    await skill.handle(turn("PruebaVoz"))
    restored = Skill(Home(), None, path)
    answer = await restored.handle({"request": {"type": "LaunchRequest"}})
    [directive] = answer["response"]["directives"]
    assert directive["type"] == "Dialog.ElicitSlot"
    assert directive["updatedIntent"]["name"] == "FraseLibre"
    assert text_of(await restored.handle(turn("FraseLibre", "probando uno dos tres"))) == "Sí, te oigo. Soy Atalaya."


async def test_launch_refreshes_titles_or_elicits_free_speech_never_both():
    skill, resumed = _series_skill()

    async def open_for(user):
        context = {"System": {"user": {"userId": user}}}
        answer = await skill.handle({"context": context, "request": {"type": "LaunchRequest"}})
        [directive] = answer["response"]["directives"]
        assert not answer["response"]["shouldEndSession"] and text_of(answer) == "Dime."
        return directive["type"]

    assert await open_for("customer1") == "Dialog.UpdateDynamicEntities"
    assert await open_for("customer1") == "Dialog.ElicitSlot"
    assert await open_for("customer2") == "Dialog.UpdateDynamicEntities"
    assert await open_for(None) == await open_for(None) == "Dialog.UpdateDynamicEntities"
    assert "customer1" not in str(skill.describe(None)) and "customer1" not in str(skill.recent)
    skill.clock = lambda: NOW + 24 * 60
    assert await open_for("customer1") == "Dialog.ElicitSlot"
    skill.clock = lambda: NOW + 25 * 60
    assert await open_for("customer1") == "Dialog.UpdateDynamicEntities"
    skill.bridge.toolbox.watching.shows["one"].name = "Otra historia"
    assert await open_for("customer1") == "Dialog.UpdateDynamicEntities"
    assert await open_for("customer1") == "Dialog.ElicitSlot"
    skill.bridge.toolbox.watching.shows.clear()
    [clear] = (
        await skill.handle({"session": {"user": {"userId": "customer1"}}, "request": {"type": "LaunchRequest"}})
    )["response"]["directives"]
    assert clear["updateBehavior"] == "CLEAR" and not resumed


async def test_an_amazon_retry_does_not_change_the_launch_directive():
    skill, _ = _series_skill()
    request = {"request": {"type": "LaunchRequest", "requestId": "first"}, "session": {"user": {"userId": "private"}}}
    first = await skill.handle(request)
    assert first == await skill.handle(request)
    assert first["response"]["directives"][0]["type"] == "Dialog.UpdateDynamicEntities"
    request["request"]["requestId"] = "second"
    assert (await skill.handle(request))["response"]["directives"][0]["type"] == "Dialog.ElicitSlot"


@pytest.mark.parametrize("phrase", ["cancela", "para", "salir", "no", "nada", "olvídalo por favor"])
async def test_a_cancel_during_free_dictation_never_acts(phrase):
    skill, resumed = _series_skill()
    response = await skill.handle(turn("FraseLibre", phrase))
    assert text_of(response) == "Vale." and response["response"]["shouldEndSession"]
    assert not resumed and not skill.assistant.asked


@pytest.mark.parametrize(
    "phrase",
    [
        "la serie Frieren",
        "serie Frieren",
        "Alexa, dile a Atalaya que ponga Frieren",
        "que me ponga Frieren",
        "me pones Frieren",
    ],
)
async def test_an_open_order_can_include_the_invocation_or_just_the_series(phrase):
    skill, resumed = _series_skill()
    await skill.handle(turn("FraseLibre", phrase))
    assert resumed == ["one"] and not skill.assistant.asked
    assert skill.recent[-1]["intent"] == "FraseLibre" and "Frieren" not in str(skill.recent[-1])


async def test_diagnostics_do_not_repeat_an_unknown_intent_supplied_by_the_caller():
    skill, resumed = _series_skill()
    await skill.handle(turn("attackerProvidedText", "some private words"))
    assert not resumed and "attackerProvidedText" not in str(skill.recent)
    assert "some private words" not in str(skill.recent)
