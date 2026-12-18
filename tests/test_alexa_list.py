import pytest
from atalaya_server.alexa_list import AlexaInbox, alexa_lists
from atalaya_server.hub import Hub, HubError
from atalaya_server.shopping import Shopping

LIST = "todo.cuenta_shopping_list"


class FakeHub(Hub):
    """Home Assistant with one Alexa account whose shopping list holds `items`."""

    def __init__(self, items):
        super().__init__()
        self.entities = {
            LIST: {"platform": "alexa_devices"},
            "todo.cuenta_to_do_list": {"platform": "alexa_devices"},
            "todo.shopping_list": {"platform": "shopping_list"},
        }
        self.items = list(items)
        self.removed = []
        self.fail_remove = False
        self._count()

    def _count(self):
        self.states = {LIST: {"s": str(len(self.items))}, "todo.cuenta_to_do_list": {"s": "3"}}

    async def ask(self, type_, **fields):
        assert (type_, fields["service"], fields["return_response"]) == ("call_service", "get_items", True)
        return {"response": {fields["target"]["entity_id"]: {"items": [dict(i) for i in self.items]}}}

    async def _call_service(self, domain, service, target, data):
        assert (domain, service, target) == ("todo", "remove_item", {"entity_id": [LIST]})
        if self.fail_remove:
            raise HubError("Home Assistant is not connected")
        self.removed.append(data["item"])
        self.items = [i for i in self.items if i["uid"] != data["item"]]
        self._count()


def item(uid, summary, status="needs_action"):
    return {"uid": uid, "summary": summary, "status": status}


@pytest.fixture
def shopping(tmp_path):
    return Shopping(tmp_path / "shopping.json")


def test_only_the_shopping_lists_of_alexa_accounts_are_followed():
    assert alexa_lists(FakeHub([]).entities) == [LIST]


async def test_what_is_said_to_alexa_moves_to_the_house_list(shopping):
    hub = FakeHub([item("a1", "leche"), item("a2", "2 barras de pan"), item("a3", "ya comprado", "completed")])
    added = await AlexaInbox(hub, shopping, lambda: "es").sweep()
    names = sorted(i["name"].lower() for i in shopping.pending())
    assert names == ["leche", "pan"] and {i["source"] for i in added} == {"alexa"}
    assert next(i for i in shopping.pending() if i["name"].lower() == "pan")["quantity"]
    assert hub.removed == ["a1", "a2"]  # Amazon's list is left empty; a completed item is not touched


async def test_an_empty_alexa_list_asks_home_assistant_nothing(shopping):
    hub = FakeHub([])

    async def no_questions(*_args, **_kwargs):
        raise AssertionError("asked for the items of an empty list")

    hub.ask = no_questions
    assert await AlexaInbox(hub, shopping, lambda: "es").sweep() == []


async def test_if_removing_fails_the_item_is_not_added_twice(shopping):
    hub = FakeHub([item("a1", "leche")])
    hub.fail_remove = True
    inbox = AlexaInbox(hub, shopping, lambda: "es")
    with pytest.raises(HubError):
        await inbox.sweep()
    hub.fail_remove = False
    await inbox.sweep()  # the next sweep finds it again
    assert [i["name"].lower() for i in shopping.pending()] == ["leche"] and hub.items == []


async def test_an_incomplete_item_stays_on_amazon_until_imported(shopping, monkeypatch):
    hub = FakeHub([item("blank", "  "), item("missing", None), item("good", "pan")])
    inbox = AlexaInbox(hub, shopping, lambda: "es")
    await inbox.sweep()
    assert hub.removed == ["good"]
    hub.items[0]["summary"] = "leche"
    monkeypatch.setattr(shopping, "add", lambda *_args: [])
    await inbox.sweep()
    assert hub.removed == ["good"]


async def test_an_offline_account_does_not_block_the_other_list(shopping):
    hub = FakeHub([item("a1", "leche")])
    offline = "todo.a_shopping_list"
    hub.entities[offline] = {"platform": "alexa_devices"}
    hub.states[offline] = {"s": "1"}
    ask = hub.ask

    async def get_items(type_, **fields):
        if fields["target"]["entity_id"] == offline:
            raise HubError("account offline")
        return await ask(type_, **fields)

    hub.ask = get_items
    with pytest.raises(HubError):
        await AlexaInbox(hub, shopping, lambda: "es").sweep()
    assert hub.removed == ["a1"]
    assert [i["name"].lower() for i in shopping.pending()] == ["leche"]


async def test_the_house_list_is_written_for_home_assistant_to_read(shopping):
    from atalaya_server.alexa_list import LIST_ENTITY, ListMirror, list_state

    shopping.add([{"name": "leche", "quantity": "2 litros"}, {"name": "pan"}], "page")
    state, attributes = list_state(shopping)
    assert state == "2" and attributes["productos"] == ["Leche (2 litros)", "Pan"]

    written = []

    class Writer(FakeHub):
        async def write_state(self, entity_id, state, attributes):
            written.append((entity_id, state, attributes["productos"]))

    mirror = ListMirror(Writer([]), shopping)
    assert await mirror.write() and written == [(LIST_ENTITY, "2", ["Leche (2 litros)", "Pan"])]


async def test_a_house_without_the_rest_api_warns_once(shopping, caplog):
    from atalaya_server.alexa_list import ListMirror

    mirror = ListMirror(Hub(), shopping)  # the base hub cannot write entities
    assert not await mirror.write() and not await mirror.write()
    assert sum("could not write" in r.message for r in caplog.records) == 1
