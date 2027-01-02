"""Each person's own links and webs in Casa › Tools (own_tools.py): whose they are and who is sent them."""

import json

import pytest
from atalaya_server import own_tools
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.hub import Hub
from atalaya_server.own_tools import MAX_ITEMS, OwnToolError, OwnTools, clean_url, person_named
from atalaya_server.viewer import Viewer
from test_assistant import WEB, origin

ANA = Viewer(address="10.0.0.2", person="person.ana", everyone=True)
LEO = Viewer(address="10.0.0.3", person="person.leo")
NOBODY = Viewer(address="10.0.0.4")
LINK = {"url": "https://example.org/a", "title": "A"}


async def served(aiohttp_client, monkeypatch, viewer):
    hub = DemoHub()
    now = {"viewer": viewer}

    async def identify(_address):
        return now["viewer"]

    monkeypatch.setattr(hub, "identify", identify)
    app = create_app(hub, static_dir=WEB, language="es")
    own = OwnTools(None)
    own_tools.setup(app, own, hub)
    return await aiohttp_client(app), own, now


async def add(client, **body):
    answer = await client.post("/api/own-tools", json={**LINK, **body}, headers=origin(client))
    return answer.status, await answer.json()


@pytest.mark.parametrize(
    ("said", "kept"),
    [
        ("example.org/x", "https://example.org/x"),
        ("casa.local:8123", "https://casa.local:8123"),
        (" http://10.0.0.5:3000/ ", "http://10.0.0.5:3000/"),
    ],
)
def test_an_address_is_made_whole(said, kept):
    assert clean_url(said) == kept


@pytest.mark.parametrize(
    "said",
    ["", None, "javascript:alert(1)", "data:text/html,x", "file:///etc/passwd", "https://a:b@example.org", "https://"]
    + ["https://exa mple.org", "https://example.org\\@x", "https://example.org/" + "x" * 600, "https://x:99999"],
)
def test_what_is_not_a_web_page_is_refused(said):
    with pytest.raises(OwnToolError):
        clean_url(said)


def test_a_person_is_known_by_name():
    states = {"person.geraitor": {"a": {"friendly_name": "Aitor Iraola"}}, "light.gerard": {}, "person.gerard": {}}
    assert person_named(states, "AITOR") == "person.geraitor" and person_named(states, "gerard") == "person.gerard"
    assert person_named(states, "person.gerard") == "person.gerard"
    assert person_named(states, "luis") is None and person_named(states, "") is None


def test_things_are_kept_once_per_address_and_survive_a_restart(tmp_path):
    own = OwnTools(tmp_path / "items.json", clock=lambda: 5)
    first = own.save({**LINK, "emoji": "🍲"}, "person.ana")
    assert own.save({**LINK, "title": "B"}, "person.ana")["id"] == first["id"]
    own.save(LINK, "person.leo")
    again = OwnTools(tmp_path / "items.json")
    assert [(item["person"], item["title"]) for item in again.items] == [("person.ana", "B"), ("person.leo", "A")]
    with pytest.raises(OwnToolError):
        again.drop(first["id"], "person.leo")
    again.drop(first["id"], "person.ana")
    assert len(json.loads((tmp_path / "items.json").read_text())["items"]) == 1
    (tmp_path / "items.json").write_text("[]")
    assert OwnTools(tmp_path / "items.json").items == []


def test_there_is_a_most_for_each_person():
    own = OwnTools(None)
    for n in range(MAX_ITEMS):
        own.save({"url": f"https://example.org/{n}"}, "person.ana")
    with pytest.raises(OwnToolError):
        own.save(LINK, "person.ana")
    assert own.save(LINK, "person.leo")


def test_each_person_is_sent_their_own_and_what_is_shared():
    own = OwnTools(None)
    own.save({**LINK, "title": "de Ana"}, "person.ana")
    own.save({**LINK, "title": "de Leo"}, "person.leo")
    own.save({"url": "https://example.org/b", "title": "de los dos", "shared": True}, "person.leo")
    message = {"type": "own_tools", "items": own.items}

    def titles(viewer):
        told = [item["title"] for item in Hub.view(message, viewer)["items"]]
        assert told == [item["title"] for item in own.seen_by(viewer)]
        return told

    assert titles(ANA) == ["de Ana", "de los dos"]  # who sees everybody is not shown Leo's own either
    assert titles(LEO) == ["de Leo", "de los dos"]
    assert titles(NOBODY) == []
    assert Hub.view(message, Viewer(guest=True)) is None


async def test_it_is_whose_the_device_is(aiohttp_client, monkeypatch):
    client, own, now = await served(aiohttp_client, monkeypatch, LEO)
    assert (await add(client))[0] == 200 and own.items[0]["person"] == "person.leo"
    assert (await add(client, person="Ana"))[0] == 403  # only who sees everybody adds for somebody else
    assert (await add(client, person="Luis"))[0] == 400
    now["viewer"] = ANA
    status, told = await add(client, person="leo", url="https://example.org/b")
    assert status == 200 and own.items[1]["person"] == "person.leo" and told["name"] == "Leo"
    assert (await add(client, id=own.items[0]["id"], title="Z"))[0] == 404  # and changes nobody else's
    gone = await client.delete(f"/api/own-tools?id={own.items[0]['id']}", headers=origin(client))
    assert gone.status == 404 and len(own.items) == 2


async def test_a_computer_that_is_nobodys_may_only_add(aiohttp_client, monkeypatch):
    client, own, _ = await served(aiohttp_client, monkeypatch, NOBODY)
    assert (await add(client))[0] == 403  # it has to say whose
    assert (await add(client, person="Leo"))[0] == 200
    status, told = await add(client, person="Leo", title="changed")
    assert status == 200 and own.items[0]["title"] == "A" and "title" not in told["item"]
    key = own.items[0]["id"]
    assert (await add(client, person="Leo", id=key))[0] == 403
    assert (await client.delete(f"/api/own-tools?id={key}", headers=origin(client))).status == 404
    assert (await (await client.get("/api/own-tools")).json())["items"] == []


async def test_another_website_cannot_add(aiohttp_client, monkeypatch):
    client, own, _ = await served(aiohttp_client, monkeypatch, LEO)
    for headers in ({}, {"Origin": "https://example.org"}):
        assert (await client.post("/api/own-tools", json=LINK, headers=headers)).status == 403
    assert own.items == []
