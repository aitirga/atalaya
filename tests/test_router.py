"""Jev in front of the chat: everyday orders done without the model, everything else passed on."""

import pytest
from atalaya_server.ai import Assistant
from atalaya_server.demo import DemoHub
from atalaya_server.router import Jev, JevError, Router
from atalaya_server.tools import Toolbox
from atalaya_server.viewer import Viewer

OWNER = Viewer(address="127.0.0.1", person="person.ana", everyone=True)


class FakeJev(Jev):
    def __init__(self, answers=None, error=False):
        super().__init__("ts-test")
        self.answers = answers or {}
        self.error = error
        self.asked = []

    async def ask(self, state, questions):
        self.asked.append((state, questions))
        if self.error:
            raise JevError("down")
        return self.answers


def says(accion, estancia=None, escena=None, sure=0.97):
    answers = {"accion": {"choice": accion, "confidence": sure}}
    if estancia:
        answers["estancia"] = {"choice": estancia, "confidence": sure}
    if escena:
        answers["escena"] = {"choice": escena, "confidence": sure}
    return answers


class NoModel(Assistant):
    """Fails if the order reaches OpenAI."""

    async def _post(self, path, body):
        raise AssertionError("the model was asked")


@pytest.fixture
def hub():
    return DemoHub()


def lights_on(hub):
    return [e for e, s in hub.states.items() if e.startswith("light.") and s["s"] == "on"]


async def test_turning_off_every_light_needs_no_model(hub):
    for entity_id in [e for e in hub.states if e.startswith("light.")]:
        hub.states[entity_id]["s"] = "on"
    assistant = NoModel(Toolbox(hub), "sk-test")
    assistant.router = Router(FakeJev(says("luces_apagar", "sin_estancia")), assistant.toolbox)
    events = [
        e
        async for e in assistant.chat(
            [{"role": "user", "content": "apaga las luces"}], mode="chat", viewer=OWNER, actor="t", lang="es"
        )
    ]
    assert events[-1] == {"type": "reply", "text": "Hecho: he apagado las luces de toda la casa.", "by": "jev"}
    assert not lights_on(hub)
    state, questions = assistant.router.jev.asked[0]
    assert "apaga las luces" in state
    assert "salon" in questions["estancia"]["criteria"]


async def test_whole_house_and_no_room_add_up_when_switching_off(hub):
    split = says("luces_apagar")
    split["estancia"] = {
        "choice": "toda_la_casa",
        "confidence": 0.51,
        "probabilities": {"toda_la_casa": 0.57, "sin_estancia": 0.43, "salon": 0.0},
    }
    done = await Router(FakeJev(split), Toolbox(hub)).route("apaga las luces", OWNER, "t", "es")
    assert done["arguments"]["area_id"] == ["all"]
    split["accion"]["choice"] = "luces_encender"  # every light on is not a default: the model asks
    assert await Router(FakeJev(split), Toolbox(hub)).route("enciende las luces", OWNER, "t", "es") is None


async def test_a_room_goes_as_that_area(hub):
    router = Router(FakeJev(says("persianas_bajar", "salon")), Toolbox(hub))
    done = await router.route("baja la persiana del salón", OWNER, "t", "es")
    assert done["arguments"]["area_id"] == ["salon"]
    assert done["reply"].startswith("Hecho: estoy bajando las persianas de")


@pytest.mark.parametrize(
    "answers",
    [
        says("otra", "salon"),  # not an everyday order
        says("luces_apagar", "salon", sure=0.6),  # Jev is not sure
        says("luces_encender", "sin_estancia"),  # every light on, unasked: let the model ask
        says("escena", "sin_estancia", "ninguna"),
        says("luces_apagar", "un_sitio_que_no_existe"),
        {},
    ],
)
async def test_anything_doubtful_goes_to_the_model(hub, answers):
    assert await Router(FakeJev(answers), Toolbox(hub)).route("pon algo", OWNER, "t", "es") is None


async def test_jev_down_or_a_long_text_goes_to_the_model(hub):
    assert await Router(FakeJev(error=True), Toolbox(hub)).route("apaga", OWNER, "t", "es") is None
    jev = FakeJev(says("luces_apagar", "toda_la_casa"))
    assert await Router(jev, Toolbox(hub)).route("x" * 400, OWNER, "t", "es") is None
    assert not jev.asked


async def test_a_scene_by_its_name(hub):
    router = Router(FakeJev(), Toolbox(hub))
    scenes = router._scenes(OWNER)
    if not scenes:
        pytest.skip("the demo house has no scenes")
    key, (entity_id, name) = next(iter(scenes.items()))
    router.jev.answers = says("escena", "sin_estancia", key)
    done = await router.route(f"pon {name}", OWNER, "t", "en")
    assert done["arguments"]["entity_id"] == [entity_id]
    assert done["reply"] == f"Done: scene {name} is on."


async def test_build_mode_never_skips_the_model(hub):
    class Model(Assistant):
        async def _post(self, path, body):
            return {"output": [{"type": "message", "content": [{"type": "output_text", "text": "borrador"}]}]}

    assistant = Model(Toolbox(hub), "sk-test")
    assistant.router = Router(FakeJev(says("luces_apagar", "toda_la_casa")), assistant.toolbox)
    events = [
        e
        async for e in assistant.chat(
            [{"role": "user", "content": "apaga las luces"}], mode="build", viewer=OWNER, actor="t", lang="es"
        )
    ]
    assert events[-1]["text"] == "borrador"
    assert not assistant.router.jev.asked
