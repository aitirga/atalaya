"""What is watched on the Apple TV, remembered for «Seguir viendo» and the assistant."""

import json

import pytest
from atalaya_server import assistant_routes, tv
from atalaya_server.appliances import find_appliances
from atalaya_server.demo import DemoHub
from atalaya_server.tools import CHAT, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from atalaya_server.watching import WATCH_SECONDS, Watching, playing_now, show_key
from test_assistant import make_client, origin

OWNER = Viewer(address="127.0.0.1", person="person.ana", everyone=True)
BOX = "media_player.apple_tv_salon"


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setattr(tv, "TV_WAKE_SECONDS", 0.3)
    monkeypatch.setattr(tv, "BOX_WAKE_SECONDS", 0.3)
    monkeypatch.setattr(tv, "BOX_SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(tv, "POLL_SECONDS", 0.01)
    return DemoHub()


def watching_for(hub, folder=None):
    return Watching(hub, lambda: find_appliances(hub.entities, hub.states), folder)


def play(hub, **attributes):
    state = hub.states[BOX]
    state["s"] = "playing"
    state["a"] = {k: v for k, v in state["a"].items() if not k.startswith("media_") and k != "picture"}
    state["a"].update(attributes)


def test_only_something_named_and_playing_counts():
    assert playing_now(None) is None
    assert playing_now({"s": "paused", "a": {"media_title": "Arcane"}}) is None
    assert playing_now({"s": "playing", "a": {"app_name": "Netflix"}}) is None  # on a menu, nothing named
    assert playing_now({"s": "playing", "a": {"media_title": "Bohemian", "media_content_type": "music"}}) is None
    seen = playing_now(
        {"s": "playing", "a": {"app_name": "TV", "media_series_title": "Separación", "media_title": "Hacia la luz"}}
    )
    assert seen["name"] == "Separación" and seen["episode_title"] == "Hacia la luz"


async def test_a_series_is_kept_after_half_a_minute_and_follows_its_episodes(hub, tmp_path):
    watching = watching_for(hub, tmp_path)
    changes = []
    watching.on_change = lambda: changes.append(True)
    play(
        hub, app_name="Crunchyroll", media_series_title="Frieren", media_title="Ep 17", media_season=1, media_episode=17
    )
    await watching.tick(1000)
    await watching.tick(1000 + WATCH_SECONDS / 2)
    assert watching.shows == {}  # zapping is not watching
    await watching.tick(1000 + WATCH_SECONDS)
    show = watching.shows[show_key("Crunchyroll", "Frieren")]
    assert (show.season, show.episode, show.episodes, show.tv) == (1, 17, 1, "tv_salon")
    assert changes

    play(
        hub, app_name="Crunchyroll", media_series_title="Frieren", media_title="Ep 18", media_season=1, media_episode=18
    )
    await watching.tick(2000)
    assert show.episode == 18 and show.episodes == 2

    saved = json.loads((tmp_path / "watched.json").read_text())
    assert saved["shows"][0]["name"] == "Frieren"
    again = watching_for(hub, tmp_path)  # after a restart
    assert again.shows[show.id].episode == 18


async def test_the_cover_is_kept_because_home_assistant_only_has_the_current_one(hub, tmp_path, monkeypatch):
    async def media_image(entity_id):
        return b"\xff\xd8jpeg", "image/jpeg"

    monkeypatch.setattr(hub, "media_image", media_image)
    watching = watching_for(hub, tmp_path)
    play(hub, app_name="TV", media_series_title="Separación", media_title="Hacia la luz", picture="v1")
    await watching.tick(0)
    await watching.tick(WATCH_SECONDS)
    show = watching.shows[show_key("TV", "Separación")]
    path, kind = watching.art_file(show.id)
    assert path.read_bytes() == b"\xff\xd8jpeg" and kind == "image/jpeg"
    assert show.describe()["art"] == f"api/tv/watched/{show.id}/art?v=v1"
    assert watching.forget(show.id) and not path.exists()


def test_the_apple_tv_app_reopens_the_episode_and_the_rest_their_app(hub):
    watching = watching_for(hub)
    from atalaya_server.watching import Show

    apple = Show(id="a", app="TV", name="Separación", episode_title="Hacia la luz", app_id="com.apple.TVWatchList")
    apple.content_id = "umc.cmc.3bnak1y0hzh5r3beo5wgmb7rt"
    netflix = Show(id="n", app="Netflix", name="Arcane", app_id="com.netflix.Netflix", content_id="81234")
    assert apple.link() == "https://tv.apple.com/es/episode/hacia-la-luz/umc.cmc.3bnak1y0hzh5r3beo5wgmb7rt"
    assert netflix.link() is None and netflix.describe()["resumes"] == "app"
    assert watching.find("arca") is None  # nothing kept yet


async def test_the_assistant_lists_and_resumes_what_was_watched(hub, monkeypatch):
    toolbox = Toolbox(hub)
    toolbox.watching = watching_for(hub)
    play(
        hub, app_name="Crunchyroll", media_series_title="Frieren", media_title="Ep 18", media_season=1, media_episode=18
    )
    await toolbox.watching.tick(0)
    await toolbox.watching.tick(WATCH_SECONDS)
    hub.states[BOX]["s"] = "off"
    context = Context(hub, OWNER, CHAT, "127.0.0.1")
    listed = await toolbox.run("tv_watched", {"limit": None}, context)
    assert listed["shows"][0]["name"] == "Frieren" and "art" not in listed["shows"][0]
    resumed = await toolbox.run("tv_resume_show", {"appliance": "tv_salon", "show": "frieren"}, context)
    assert resumed["app"] == "Crunchyroll" and resumed["episode"] == 18
    assert hub.states[BOX]["a"]["app_name"] == "Crunchyroll"
    with pytest.raises(ToolError, match="Frieren"):
        await toolbox.run("tv_resume_show", {"appliance": "tv_salon", "show": "Los Soprano"}, context)


async def test_the_page_gets_the_list_resumes_and_forgets(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    watching = client.server.app[assistant_routes.TOOLBOX].watching
    play(hub, app_name="Netflix", media_title="Arcane")
    await watching.tick(0)
    await watching.tick(WATCH_SECONDS)
    hub.states[BOX]["s"] = "off"
    show_id = show_key("Netflix", None)  # Netflix here names no series: one card for the app

    ws = await client.ws_connect("/api/ws", headers=origin(client))
    snapshot = await ws.receive_json()
    assert [show["name"] for show in snapshot["watched"]] == ["Arcane"]
    await ws.close()

    resumed = await client.post("/api/tv/tv_salon/resume", json={"show": show_id}, headers=origin(client))
    body = await resumed.json()
    assert body["ok"] and body["app"] == "Netflix" and body["link"] is None
    assert hub.states[BOX]["a"]["app_name"] == "Netflix"
    assert (await client.delete(f"/api/tv/watched/{show_id}", headers=origin(client))).status == 200
    assert watching.shows == {}

    missing = await client.post("/api/tv/tv_salon/resume", json={"show": "nope"}, headers=origin(client))
    assert missing.status == 404
    gone = await client.delete("/api/tv/watched/nope", headers=origin(client))
    assert gone.status == 404
    refused = await client.delete("/api/tv/watched/nope", headers={"Origin": "https://evil.example"})
    assert refused.status == 403


async def test_an_app_that_only_names_the_episode_keeps_one_card(hub, tmp_path):
    # Crunchyroll tells the Apple TV the episode's title and nothing else: no series, no numbers.
    watching = watching_for(hub, tmp_path)
    play(hub, app_name="Crunchyroll", media_title="The Hero of the Village", media_content_id="EPISODE-910891")
    await watching.tick(0)
    await watching.tick(WATCH_SECONDS)
    play(hub, app_name="Crunchyroll", media_title="A Journey's End", media_content_id="EPISODE-910892")
    await watching.tick(100)
    await watching.tick(100 + WATCH_SECONDS)
    assert list(watching.shows) == [show_key("Crunchyroll", None)]
    show = watching.shows[show_key("Crunchyroll", None)]
    assert (show.name, show.series, show.episodes) == ("A Journey's End", False, 2)
    assert show.describe()["series"] is False and show.describe()["resumes"] == "app"
    assert watching.find("crunchyroll") is show


async def test_a_show_taken_off_while_it_plays_stays_off_until_something_else_plays(hub, tmp_path):
    watching = watching_for(hub, tmp_path)
    play(hub, app_name="TV", media_series_title="Separación", media_title="Hacia la luz", media_season=2)
    await watching.tick(0)
    await watching.tick(WATCH_SECONDS)
    key = show_key("TV", "Separación")
    assert watching.forget(key)
    await watching.tick(WATCH_SECONDS + 5)
    hub.states[BOX]["a"].update(media_title="El otro", media_episode=6)  # the next episode, by itself
    await watching.tick(100)
    await watching.tick(100 + WATCH_SECONDS)
    hub.states[BOX]["s"] = "paused"  # a pause is not the end of it
    await watching.tick(200)
    hub.states[BOX]["s"] = "playing"
    await watching.tick(300)
    await watching.tick(300 + WATCH_SECONDS)
    assert key not in watching.shows

    hub.states[BOX]["s"] = "idle"  # it stopped: watching it again counts again
    await watching.tick(400)
    hub.states[BOX]["s"] = "playing"
    await watching.tick(500)
    await watching.tick(500 + WATCH_SECONDS)
    assert key in watching.shows

    assert watching.clear("tv_salon") == 1 and watching.shows == {}  # emptied while it plays: the same
    await watching.tick(600)
    await watching.tick(600 + WATCH_SECONDS)
    assert watching.shows == {}
    play(hub, app_name="Netflix", media_series_title="Arcane", media_title="Uno")  # something else
    await watching.tick(700)
    await watching.tick(700 + WATCH_SECONDS)
    play(hub, app_name="TV", media_series_title="Separación", media_title="Hacia la luz", media_season=2)
    await watching.tick(800)
    await watching.tick(800 + WATCH_SECONDS)
    assert set(watching.shows) == {show_key("Netflix", "Arcane"), key}


async def test_library_exposes_the_mobile_episode_without_starting_the_tv(hub):
    watching = watching_for(hub)
    identifier = "12345678-1234-1234-1234-123456789abc"
    play(
        hub,
        app_name="Disney+",
        app_id="com.disney.disneyplus",
        media_series_title="Andor",
        media_title="Episode 1",
        media_content_id=identifier,
    )
    await watching.tick(0)
    await watching.tick(WATCH_SECONDS)
    assert watching.describe()[0]["device_url"] == f"https://www.disneyplus.com/play/{identifier}"
