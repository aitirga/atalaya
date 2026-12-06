"""The TV and its Apple TV as one block: found together, driven in one go, cover art without tokens."""

import pytest
from atalaya_server import tv
from atalaya_server.announce import Announcer
from atalaya_server.appliances import find_appliances, status
from atalaya_server.demo import DemoHub
from atalaya_server.hub import picture_version, slim_state
from atalaya_server.tools import CHAT, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from test_assistant import make_client, origin

OWNER = Viewer(address="127.0.0.1", person="person.ana", everyone=True)


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setattr(tv, "TV_WAKE_SECONDS", 0.5)
    monkeypatch.setattr(tv, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(tv, "BOX_WAKE_SECONDS", 0.3)
    monkeypatch.setattr(tv, "BOX_SETTLE_SECONDS", 0.0)
    return DemoHub()


def the_tv(hub):
    return next(item for item in find_appliances(hub.entities, hub.states) if item.kind == "tv")


def test_the_apple_tv_joins_the_tv_of_its_room_and_the_homepods_do_not(hub):
    item = the_tv(hub)
    assert item.roles["streamer"] == "media_player.apple_tv_salon"
    assert item.roles["streamer_remote"] == "remote.apple_tv_salon"
    # «Apple OTT» is the box's HDMI input; «Apple TV» is LG's own app.
    assert item.streamer_input == "Apple OTT"
    assert item.describe()["streamer_input"] == "Apple OTT"
    assert not any("homepod" in entity for entity in item.roles.values())


def test_a_tv_without_an_apple_tv_stays_as_it_was(hub):
    del hub.entities["media_player.apple_tv_salon"]
    item = the_tv(hub)
    assert "streamer" not in item.roles and item.streamer_input is None
    assert "streamer_input" not in item.describe()


def test_the_status_says_what_the_apple_tv_plays(hub):
    hub.states["media_player.tv_salon"]["s"] = "on"
    hub.states["media_player.tv_salon"]["a"]["source"] = "Apple OTT"
    report = status(the_tv(hub), hub.states)
    assert report["streamer_on_screen"] is True
    assert "Netflix" in report["streamer_apps"]
    assert report["streamer_playing"] == {
        "state": "paused",
        "app": "TV",
        "title": "Hacia la luz",
        "series": "Separación",
        "season": 2,
        "episode": 5,
        "duration_s": 3120,
        "position_s": 1415,
    }


def test_an_apple_tv_is_never_the_room_speaker(hub):
    # Sorted, apple_tv_salon would come before homepod_salon: it must not take the living room's announcements.
    assert Announcer(hub).speakers()["salon"] == "media_player.homepod_salon"


def record_calls(hub, monkeypatch):
    calls = []
    real = hub.call_service

    async def call_service(domain, service, target, data):
        calls.append((domain, service, target["entity_id"][0], data))
        await real(domain, service, target, data)

    monkeypatch.setattr(hub, "call_service", call_service)
    return calls


async def test_opening_an_app_from_a_dark_room_wakes_the_box_then_launches(hub, monkeypatch):
    item = the_tv(hub)
    hub.states["media_player.apple_tv_salon"]["s"] = "off"  # asleep, like the TV
    assert hub.states["media_player.tv_salon"]["s"] == "off"
    calls = record_calls(hub, monkeypatch)
    result = await tv.open_app(hub, item, "Crunchyroll")
    assert result == {"ok": True, "tv_on": True, "box_awake": True, "input": "Apple OTT", "app": "Crunchyroll"}
    # The media player's turn_on wakes an Apple TV; the remote's only connects Home Assistant to it.
    assert calls[0] == ("media_player", "turn_on", "media_player.apple_tv_salon", {})
    assert ("remote", "turn_on", "remote.apple_tv_salon", {}) not in calls
    assert calls[-1] == ("media_player", "select_source", "media_player.apple_tv_salon", {"source": "Crunchyroll"})
    assert hub.states["media_player.tv_salon"]["a"]["source"] == "Apple OTT"
    assert hub.states["media_player.apple_tv_salon"]["a"]["app_name"] == "Crunchyroll"


async def test_only_the_apple_tv_apps_and_the_known_keys(hub):
    item = the_tv(hub)
    with pytest.raises(tv.TvError, match="no app"):
        await tv.open_app(hub, item, "Una app que no existe")
    with pytest.raises(tv.TvError, match="unknown key"):
        await tv.press(hub, item, "power_off; rm -rf")
    await tv.press(hub, item, "select")
    assert hub.pressed == [("remote.apple_tv_salon", "select")]


async def test_the_assistant_opens_an_app_by_a_loose_name(hub):
    toolbox = Toolbox(hub)
    context = Context(hub, OWNER, CHAT, "127.0.0.1")
    result = await toolbox.run("tv_open_app", {"appliance": "tv_salon", "app": "disney"}, context)
    assert result["app"] == "Disney+"
    with pytest.raises(ToolError, match="Netflix"):  # tells the model which apps there are
        await toolbox.run("tv_open_app", {"appliance": "tv_salon", "app": "HBO"}, context)


def test_cover_art_reaches_the_page_as_a_version_never_a_token():
    state = {
        "entity_id": "media_player.apple_tv_salon",
        "state": "playing",
        "attributes": {"entity_picture": "/api/media_player_proxy/media_player.apple_tv_salon?token=SECRET&cache=ab12"},
    }
    slim = slim_state(state)
    assert slim["a"]["picture"] == "ab12" and "SECRET" not in repr(slim)
    one = picture_version("/api/media_player_proxy/x?token=a")
    assert one == picture_version("/api/media_player_proxy/x?token=b")  # a new token is not a new picture


async def test_the_page_drives_the_tv_and_gets_the_cover(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    opened = await client.post("/api/tv/tv_salon/app", json={"app": "Prime Video"}, headers=origin(client))
    assert (await opened.json())["ok"] and hub.states["media_player.apple_tv_salon"]["a"]["app_name"] == "Prime Video"
    key = await client.post("/api/tv/tv_salon/key", json={"key": "menu"}, headers=origin(client))
    assert (await key.json())["ok"] and hub.pressed[-1] == ("remote.apple_tv_salon", "menu")
    refused = await client.post(
        "/api/tv/tv_salon/key", json={"key": "menu"}, headers={"Origin": "https://evil.example"}
    )
    assert refused.status == 403
    bad = await client.post("/api/tv/horno/key", json={"key": "menu"}, headers=origin(client))
    assert bad.status == 400

    hub.states["media_player.apple_tv_salon"]["a"].update(picture="v1", media_series_title="Separación")
    cover = await client.get("/api/tv/art/media_player.apple_tv_salon?v=v1", headers=origin(client))
    assert cover.status == 200 and cover.content_type == "image/svg+xml"
    # Only the TV's players: not a HomePod, not any entity the page names.
    other = await client.get("/api/tv/art/media_player.homepod_salon", headers=origin(client))
    assert other.status == 404
