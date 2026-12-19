"""Model-proposed cards are opt-in, time-bounded and inert."""

import json

import pytest
from atalaya_server import card_design
from atalaya_server.demo import DemoHub
from atalaya_server.tools import Toolbox
from test_assistant import OWNER, FakeAssistant, reply

DESIGN = {"layout": "compact", "palette": "cobalt", "motif": "rings"}


@pytest.mark.parametrize(
    "bad",
    [
        None,
        "red",
        {},
        {**DESIGN, "style": "url(x)"},
        {**DESIGN, "motif": []},
        {**DESIGN, "layout": "<script>"},
        {**DESIGN, "palette": "#f00"},
    ],
)
def test_bad_or_missing_design_never_loses_the_answer(bad):
    assert card_design.finish({"title": "ok", "design": bad}, 0.1) == {"title": "ok"}
    assert card_design.fields({"design": bad}) == {}


def test_late_design_is_dropped_without_changing_shared_results():
    answer = {"title": "ok", "design": DESIGN}
    assert card_design.finish(answer, 13) == {"title": "ok"}
    assert card_design.finish(answer, 13, web=True)["design"] == DESIGN
    assert card_design.finish(answer, 36, web=True) == {"title": "ok"}
    assert answer["design"] == DESIGN


async def test_one_model_call_and_no_change_to_ordinary_schemas():
    result = {"title": "Final de ajedrez", "design": DESIGN}
    assistant = FakeAssistant(Toolbox(DemoHub()), [reply(json.dumps(result)), reply('{"title":"plain"}')])

    async def post(path, body, seconds=None):
        assistant.sent.append((path, body))
        return assistant.script.pop(0)

    assistant._post = post  # noqa: SLF001
    schema = {
        "type": "object",
        "properties": {"title": {"type": "string"}},
        "required": ["title"],
        "additionalProperties": False,
    }
    assert await assistant.structured("Create a title", "chess", schema, card=True) == result
    assert len(assistant.sent) == 1
    sent = assistant.sent[0][1]["text"]["format"]["schema"]
    assert sent["required"] == ["title", "design"]
    assert "null" in sent["properties"]["design"]["type"]
    assert await assistant.structured("Create a title", "chess", schema) == {"title": "plain"}
    assert "design" not in assistant.sent[1][1]["text"]["format"]["schema"]["properties"]


async def test_web_chat_delivers_text_and_design_separately_and_skips_short_orders():
    message = "Consejos para el torneo de ajedrez de esta noche y cómo seguir los comentarios en español."
    assistant = FakeAssistant(
        Toolbox(DemoHub()), [reply(json.dumps({"reply": message, "design": DESIGN})), reply("Hecho")]
    )

    async def ask(text):
        return [
            event
            async for event in assistant.chat(
                [{"role": "user", "content": text}], mode="chat", viewer=OWNER, actor="test", lang="es", cards=True
            )
        ]

    assert await ask("¿Cómo puedo seguir el torneo de ajedrez de esta noche?") == [
        {"type": "reply", "text": message, "design": DESIGN}
    ]
    assert await ask("Apaga la tele") == [{"type": "reply", "text": "Hecho"}]
    assert "text" not in assistant.sent[1][1]
