import json

import pytest
from atalaya_server import assistant_routes, shopping_routes
from atalaya_server.ai import Assistant
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.mcp import MCPServer
from atalaya_server.shopping import DAY, Shopping, ShoppingError, guess_category, normalize, split_text
from atalaya_server.tools import CHAT, Context, Toolbox
from atalaya_server.viewer import Viewer
from test_assistant import WEB, FakeAssistant, origin, reply

ANA = Viewer(address="127.0.0.1", person="person.ana", everyone=True)


class Clock:
    def __init__(self):
        self.now = 1_800_000_000.0

    def __call__(self):
        return self.now


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def shopping(tmp_path, clock):
    return Shopping(tmp_path / "list.json", clock=clock)


def test_names_are_compared_without_accents_plurals_or_articles():
    assert normalize("Huevos") == normalize("huevo") == normalize("los huevos")
    assert normalize("Plátanos") == normalize("platano")
    assert normalize("Pan de molde") == "pan molde"


def test_a_sentence_splits_into_items_with_quantities():
    assert split_text("Añade 2 litros de leche, pan de molde y papel de cocina") == [
        {"name": "Leche", "quantity": "2 litros"},
        {"name": "Pan de molde", "quantity": None},
        {"name": "Papel de cocina", "quantity": None},
    ]
    assert split_text("apunta en la lista huevos") == [{"name": "Huevos", "quantity": None}]


@pytest.mark.parametrize(
    ("name", "aisle"),
    [
        ("Plátanos", "produce"),
        ("Pan de molde", "bakery"),
        ("Papel de cocina", "household"),
        ("Pechugas de pollo", "meat_fish"),
        ("Yogures", "dairy"),
        ("Café molido", "breakfast"),
        ("Pasta de dientes", "personal_care"),
        ("Algo raro", "other"),
    ],
)
def test_the_keyword_table_finds_the_aisle(name, aisle):
    assert guess_category(name) == aisle


def test_adding_twice_updates_the_quantity_and_persists(shopping, tmp_path, clock):
    first = shopping.add([{"name": "Leche"}], "page")
    assert first[0]["category"] == "dairy" and first[0]["emoji"]
    again = shopping.add([{"name": "leche", "quantity": "2 L"}], "siri")
    assert again[0]["merged"] and len(shopping.items) == 1 and shopping.items[0]["quantity"] == "2 L"
    reopened = Shopping(tmp_path / "list.json", clock=clock)
    assert [item["name"] for item in reopened.items] == ["Leche"]


def test_a_persons_aisle_wins_over_the_model(shopping):
    item = shopping.add([{"name": "Tofu", "category": "other"}], "page")[0]
    shopping.update(item["id"], {"category": "meat_fish"})
    shopping.remove(item["id"])
    again = shopping.add([{"name": "Tofu", "category": "pantry", "emoji": "🧈"}], "chat")[0]
    assert again["category"] == "meat_fish"


def test_ticking_records_purchases_and_learns_the_rhythm(shopping, clock):
    for _ in range(4):
        item = shopping.add([{"name": "Leche"}], "page")[0]
        shopping.set_done(item["id"], True)
        clock.now += 7 * DAY
    assert shopping.period(normalize("Leche")) == (7.0, True)
    # 7 days after the last purchase it is due, and not on the list any more once the cart is emptied.
    assert [entry["name"] for entry in shopping.describe()["suggestions"]] == ["Leche"]
    shopping.snooze(normalize("Leche"))
    assert shopping.suggestions() == []


def test_unticking_by_mistake_forgets_that_purchase(shopping):
    item = shopping.add([{"name": "Café"}], "page")[0]
    shopping.set_done(item["id"], True)
    shopping.set_done(item["id"], False)
    assert normalize("Café") not in shopping.history


def test_a_product_can_be_given_a_period_by_hand(shopping, clock):
    key = normalize("Pañales")
    shopping.add([{"name": "Pañales"}], "page")
    shopping.set_done(shopping.items[0]["id"], True)
    shopping.set_staple(key, 10)
    clock.now += 9 * DAY
    assert [entry["key"] for entry in shopping.suggestions()] == [key]


def test_the_cart_empties_itself_after_half_a_day(shopping, clock):
    item = shopping.add([{"name": "Pan"}], "page")[0]
    shopping.set_done(item["id"], True)
    clock.now += 13 * 3600
    assert shopping.describe()["items"] == []


async def test_without_a_model_text_is_split_and_known_products_need_none(shopping):
    result = await shopping.handle_text("leche y 6 huevos", "siri")
    assert [item["name"] for item in result["items"]] == ["Leche", "Huevos"]
    assert result["speech"] == "Apuntado: leche y huevos."

    calls = []

    async def model(instructions, text, schema):
        calls.append(text)
        return {"action": "add", "items": []}

    shopping.ai = model
    remembered = await shopping.handle_text("Leche", "siri")
    assert remembered["via"] == "memory" and calls == []


async def test_the_model_reads_removes_and_ticks(shopping):
    shopping.add([{"name": "Pan"}, {"name": "Leche"}], "page")
    answers = iter(
        [
            {"action": "read", "items": []},
            {"action": "bought", "items": [{"name": "pan", "quantity": None, "category": "bakery", "emoji": "🥖"}]},
            {"action": "remove", "items": [{"name": "Leche", "quantity": None, "category": "dairy", "emoji": "🥛"}]},
        ]
    )

    async def model(instructions, text, schema):
        assert "Spanish" in instructions and schema["properties"]["action"]
        return next(answers)

    shopping.ai = model
    assert (await shopping.handle_text("¿qué falta?", "siri"))["speech"] == "Tienes 2 cosas: pan y leche."
    assert (await shopping.handle_text("ya he comprado el pan", "siri"))["speech"] == "Marcado como comprado: pan."
    assert (await shopping.handle_text("quita la leche", "siri"))["speech"] == "Quitado: leche."
    assert shopping.pending() == []


async def test_a_failing_model_falls_back_to_the_table(shopping):
    async def broken(instructions, text, schema):
        raise RuntimeError("down")

    shopping.ai = broken
    result = await shopping.handle_text("tomates y garbanzos", "siri")
    assert [(item["name"], item["category"]) for item in result["items"]] == [
        ("Tomates", "produce"),
        ("Garbanzos", "pantry"),
    ]


async def test_empty_text_is_refused(shopping):
    with pytest.raises(ShoppingError):
        await shopping.handle_text("  ", "siri")


# ---- the assistant's tools ----------------------------------------------------


async def test_the_assistant_adds_lists_and_ticks(tmp_path):
    toolbox = Toolbox(DemoHub())
    toolbox.shopping = Shopping(tmp_path / "list.json")
    context = Context(toolbox.hub, ANA, CHAT, "127.0.0.1")
    added = await toolbox.run(
        "shopping_add",
        {"items": [{"name": "Manzanas", "quantity": "1 kg", "category": "produce", "emoji": "🍎"}]},
        context,
    )
    assert added["added"][0]["name"] == "Manzanas"
    listed = await toolbox.run("shopping_list", {}, context)
    assert listed["pending"] == 1 and listed["items"][0]["emoji"] == "🍎"
    ticked = await toolbox.run("shopping_update", {"names": ["manzana"], "action": "bought"}, context)
    assert ticked == {"action": "bought", "changed": ["Manzanas"], "not_found": []}


async def test_the_chat_shows_a_shopping_card(tmp_path):
    from test_assistant import function_call

    toolbox = Toolbox(DemoHub())
    toolbox.shopping = Shopping(tmp_path / "list.json")
    assistant = FakeAssistant(
        toolbox,
        [
            {"output": [function_call("shopping_list", {})]},
            reply("Te faltan dos cosas."),
        ],
    )
    events = [
        event
        async for event in assistant.chat(
            [{"role": "user", "content": "¿qué falta?"}], mode="chat", viewer=ANA, actor="127.0.0.1", lang="es"
        )
    ]
    assert events[0]["type"] == "shopping" and events[0]["name"] == "shopping_list"
    assert "shopping_add" in json.dumps(assistant.sent[0][1]["tools"])


# ---- the routes -----------------------------------------------------------------


@pytest.fixture
async def client(aiohttp_client, tmp_path):
    hub = DemoHub()
    toolbox = Toolbox(hub)
    toolbox.shopping = Shopping(tmp_path / "list.json")
    app = create_app(hub, static_dir=WEB, language="es")
    assistant_routes.setup(app, toolbox, Assistant(toolbox, None), MCPServer(toolbox, "t" * 40))
    shopping_routes.setup(app, toolbox, Assistant(toolbox, None), language="es")
    return await aiohttp_client(app)


async def test_siri_posts_text_and_hears_plain_text(client):
    answer = await client.post("/api/shopping/siri", json={"text": "leche, pan y tomates"})
    assert answer.status == 200 and answer.content_type == "text/plain"
    assert await answer.text() == "Apuntado: leche, pan y tomates."
    plain = await client.post("/api/shopping/siri", data=b"huevos", headers={"Accept": "application/json"})
    assert (await plain.json())["items"][0]["name"] == "Huevos"
    listing = await client.get("/api/shopping/siri")
    assert await listing.text() == "Tienes 4 cosas: tomates, pan, leche y huevos."


async def test_other_websites_cannot_post_to_siri(client):
    refused = await client.post("/api/shopping/siri", json={"text": "x"}, headers={"Origin": "https://evil.example"})
    assert refused.status == 403
    sneaky = await client.post("/api/shopping/siri", json={"text": "x"}, headers={"Sec-Fetch-Site": "cross-site"})
    assert sneaky.status == 403


async def test_the_page_changes_the_list_and_every_page_hears_it(client):
    ws = await client.ws_connect("/api/ws", headers=origin(client))
    snapshot = await ws.receive_json()
    assert snapshot["shopping"]["items"] == [] and "produce" in snapshot["shopping"]["categories"]

    assert (await client.post("/api/shopping", json={"op": "add", "text": "pan"})).status == 403
    added = await client.post("/api/shopping", json={"op": "add", "text": "pan y leche"}, headers=origin(client))
    items = (await added.json())["items"]
    pushed = await ws.receive_json(timeout=2)
    assert pushed["type"] == "shopping" and len(pushed["shopping"]["items"]) == 2

    done = await client.post(
        "/api/shopping", json={"op": "done", "id": items[0]["id"], "done": True}, headers=origin(client)
    )
    assert (await done.json())["item"]["done"] is True
    edit = await client.post(
        "/api/shopping", json={"op": "update", "id": items[1]["id"], "quantity": "2 L"}, headers=origin(client)
    )
    assert (await edit.json())["item"]["quantity"] == "2 L"
    cleared = await client.post("/api/shopping", json={"op": "clear_done"}, headers=origin(client))
    assert (await cleared.json())["cleared"] == 1
    missing = await client.post("/api/shopping", json={"op": "remove", "id": "nope"}, headers=origin(client))
    assert missing.status == 400
    await ws.close()


def test_the_siri_shortcut_posts_what_was_said(tmp_path):
    import sys
    from pathlib import Path

    sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
    import siri_shortcut

    assert siri_shortcut.endpoint("homeassistant.local:8099") == "http://homeassistant.local:8099/api/shopping/siri"
    assert siri_shortcut.endpoint("http://x:8099/api/shopping/siri/") == "http://x:8099/api/shopping/siri"
    with pytest.raises(ValueError):
        siri_shortcut.endpoint("ftp://x")
    actions = siri_shortcut.build("http://x:8099/api/shopping/siri")["WFWorkflowActions"]
    ask, fetch, show = actions
    assert fetch["WFWorkflowActionParameters"]["WFURL"] == "http://x:8099/api/shopping/siri"
    field = fetch["WFWorkflowActionParameters"]["WFJSONValues"]["Value"]["WFDictionaryFieldValueItems"][0]
    assert field["WFKey"]["Value"]["string"] == "text"
    assert (
        field["WFValue"]["Value"]["attachmentsByRange"]["{0, 1}"]["OutputUUID"]
        == ask["WFWorkflowActionParameters"]["UUID"]
    )
    assert len(set(siri_shortcut.NAMES)) == len(siri_shortcut.NAMES) >= 4
    shown = show["WFWorkflowActionParameters"]["Text"]["Value"]["attachmentsByRange"]["{0, 1}"]
    assert shown["OutputUUID"] == fetch["WFWorkflowActionParameters"]["UUID"]
