"""A tap on a series ends with its episode playing: each app is told the way it understands (direct.py)."""

import json

import pytest
from atalaya_server import assistant_routes, direct, tv
from atalaya_server.appliances import find_appliances
from atalaya_server.catalog import fold
from atalaya_server.demo import DemoHub
from atalaya_server.guide import Guide
from atalaya_server.hub import HubError
from atalaya_server.watching import WATCH_SECONDS, Show, Watching, playing_now, show_key
from test_assistant import make_client, origin

BOX = "media_player.apple_tv_salon"
REMOTE = "remote.apple_tv_salon"
AHSOKA = "9ba9fc2b-f0dc-4ba7-a7f4-4f37d21a742e"
DISNEY = {
    "app_name": "Disney+",
    "app_id": direct.DISNEY,
    "media_title": "Ahsoka",
    "media_artist": "S1:E8 Part Eight: The Jedi, the Witch, and the Warlord",
    "media_content_id": AHSOKA,
}
FRIEREN = "Frieren: Beyond Journey's End"


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setattr(tv, "TV_WAKE_SECONDS", 0.3)
    monkeypatch.setattr(tv, "BOX_WAKE_SECONDS", 0.3)
    monkeypatch.setattr(tv, "BOX_SETTLE_SECONDS", 0.0)
    monkeypatch.setattr(tv, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(tv, "START_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(tv, "START_WAIT_SECONDS", 0.05)
    return DemoHub()


def watching_for(hub, folder=None):
    return Watching(hub, lambda: find_appliances(hub.entities, hub.states), folder)


def the_tv(hub):
    return tv.tv_of(find_appliances(hub.entities, hub.states), "tv_salon")


def play(hub, **attributes):
    state = hub.states[BOX]
    state["s"] = "playing"
    state["a"] = {k: v for k, v in state["a"].items() if not k.startswith("media_") and k != "picture"}
    state["a"].update(attributes)


def links(hub):
    return [media for entity, media in hub.played if entity == BOX]


def selects(hub):
    return [key for remote, key in hub.pressed if remote == REMOTE]


def test_each_app_is_told_its_own_way():
    disney = Show(id="d", app="Disney+", name="Ahsoka", app_id=direct.DISNEY, content_id=AHSOKA)
    assert direct.way(disney) == direct.Way(f"https://www.disneyplus.com/play/{AHSOKA}")
    apple = Show(id="a", app="TV", name="Separación", episode_title="Hacia la luz", app_id=direct.APPLE_TV)
    apple.content_id = "umc.cmc.3bnak1y0hzh5r3beo5wgmb7rt"
    assert direct.way(apple).link == "https://tv.apple.com/es/episode/hacia-la-luz/umc.cmc.3bnak1y0hzh5r3beo5wgmb7rt"
    assert not direct.way(apple).press  # the button in focus there may be a purchase
    frieren = Show(id="c", app="Crunchyroll", name=FRIEREN, app_id=direct.CRUNCHYROLL, content_id="EPISODE-910897")
    assert direct.way(frieren) is None  # what it reports leads nowhere
    assert direct.way(frieren, "GG5H5XQX4") == direct.Way("crunchyroll://series/GG5H5XQX4", press=True)
    assert direct.way(frieren, "not an id") is None
    card = Show(id="c2", app="Crunchyroll", name="A Real Hero", app_id=direct.CRUNCHYROLL, series=False)
    assert direct.way(card, "GG5H5XQX4") is None  # an episode nobody placed: its series is not known
    netflix = Show(id="n", app="Netflix", name="Arcane", app_id=direct.NETFLIX, content_id="81234", series=False)
    assert direct.way(netflix) is None  # what it reports is not trusted: its page is looked up
    assert direct.way(netflix, "81435684") == direct.Way("https://www.netflix.com/title/81435684", press=True)
    assert direct.way(netflix, "GG5H5XQX4") is None
    prime = Show(id="p", app="Prime Video", name="Fallout", app_id="com.amazon.aiv.AIVApp", content_id="x")
    assert direct.way(prime, "81435684") is None


def test_the_page_id_is_only_taken_from_the_page_of_that_series():
    page = "https://www.crunchyroll.com/es-es/series/GG5H5XQX4/frieren-beyond-journeys-end"
    assert direct.crunchyroll_ref(page, FRIEREN) == "GG5H5XQX4"
    assert direct.crunchyroll_ref("https://www.crunchyroll.com/series/GG5H5XQX4", FRIEREN) == "GG5H5XQX4"
    assert direct.crunchyroll_ref(page, "Dandadan") is None  # another series' page
    assert direct.crunchyroll_ref("https://www.crunchyroll.com/series/GG5H5XQ0D/dan-da-dan", "Dandadan") == "GG5H5XQ0D"
    assert direct.crunchyroll_ref("https://www.crunchyroll.com/watch/G0DUND0K2/a-real-hero", FRIEREN) is None
    assert direct.crunchyroll_ref("", FRIEREN) is None
    assert direct.page_ref("crunchyroll", page, FRIEREN) == "GG5H5XQX4"
    assert direct.page_ref("netflix", "https://www.netflix.com/es/title/81435684?source=35", "Arcane") == "81435684"
    assert direct.page_ref("netflix", "https://www.netflix.com/title/80100172", "Dark") == "80100172"
    assert direct.page_ref("netflix", "https://www.netflix.com/es/Title/80192098", "La casa de papel") == "80192098"
    assert direct.page_ref("netflix", "https://www.netflix.com/watch/80100172", "Dark") is None
    assert direct.page_ref("netflix", page, "Dark") is None and direct.page_ref("prime", page, FRIEREN) is None


def test_disney_names_the_series_as_the_title_and_the_episode_as_the_artist():
    playing = playing_now({"s": "playing", "a": DISNEY}, 0)
    assert (playing["name"], playing["series"], playing["season"], playing["episode"]) == ("Ahsoka", True, 1, 8)
    assert playing["episode_title"] == "Part Eight: The Jedi, the Witch, and the Warlord"
    assert playing["key"] == show_key("Disney+", "Ahsoka")
    film = playing_now({"s": "playing", "a": {**DISNEY, "media_title": "Soul", "media_artist": "Pixar"}}, 0)
    assert film["series"] is False and film["name"] == "Soul"


async def test_a_disney_series_takes_over_the_card_it_had_as_an_app(hub, tmp_path):
    watching = watching_for(hub, tmp_path)
    key = show_key("Disney+", None)
    watching.shows[key] = Show(id=key, app="Disney+", name="Ahsoka", series=False, last_seen=1)
    play(hub, **DISNEY)
    await watching.tick(100)
    await watching.tick(100 + WATCH_SECONDS)
    assert list(watching.shows) == [show_key("Disney+", "Ahsoka")]
    described = watching.describe()[0]
    assert (described["season"], described["episode"], described["resumes"]) == (1, 8, "episode")


async def test_the_page_of_a_crunchyroll_series_is_looked_up_once_and_kept(hub, tmp_path):
    asked = []

    async def refer(kind, name):
        asked.append((kind, name))
        return {"crunchyroll": "GG5H5XQX4", "netflix": "81435684"}[kind]

    watching = watching_for(hub, tmp_path)
    watching.refer = refer
    show = Show(id="c", app="Crunchyroll", name=FRIEREN, app_id=direct.CRUNCHYROLL)
    assert watching.way(show) is None and watching.resumes(show) == "episode"  # it will be looked up on the tap
    assert (await watching.way_for(show, 0)).link == "crunchyroll://series/GG5H5XQX4"
    assert (await watching.way_for(show, 10)).press and asked == [("crunchyroll", FRIEREN)]
    named = await watching.way_named("Crunchyroll", "frieren beyond journey s end", now=20)
    assert named.link.endswith("GG5H5XQX4") and len(asked) == 1
    assert await watching.way_named("Crunchyroll", FRIEREN, series=False) is None  # a film has no series page
    assert await watching.way_named("Disney+", FRIEREN) is None
    # Netflix the same way, a film too; the same name in another app is another page.
    arcane = Show(id="n", app="Netflix", name="Arcane", app_id=direct.NETFLIX, series=False)
    assert watching.resumes(arcane) == "episode"
    assert await watching.way_for(arcane, 30) == direct.Way("https://www.netflix.com/title/81435684", press=True)
    assert (await watching.way_named("netflix", FRIEREN, series=False, now=40)).link.endswith("/title/81435684")
    assert asked[1:] == [("netflix", "Arcane"), ("netflix", FRIEREN)]
    saved = json.loads((tmp_path / "watched.json").read_text())
    assert set(saved["refs"]) == {f"crunchyroll|{fold(FRIEREN)}", "netflix|arcane", f"netflix|{fold(FRIEREN)}"}
    # What 0.9.33 kept, by the name alone, was Crunchyroll's.
    saved["refs"] = {fold(FRIEREN): saved["refs"][f"crunchyroll|{fold(FRIEREN)}"]}
    (tmp_path / "watched.json").write_text(json.dumps(saved))
    again = watching_for(hub, tmp_path)  # after a restart
    assert again.way(show) == direct.Way("crunchyroll://series/GG5H5XQX4", press=True)


async def test_a_series_whose_page_nobody_finds_just_opens_its_app(hub):
    asked = []

    async def refer(kind, name):
        asked.append(name)
        return None

    watching = watching_for(hub)
    watching.refer = refer
    show = Show(id="c", app="Crunchyroll", name="Dandadan", app_id=direct.CRUNCHYROLL)
    assert await watching.way_for(show) is None and await watching.way_for(show) is None
    assert asked == ["Dandadan"] and watching.resumes(show) == "app"  # not asked again today


async def test_the_guide_reads_the_page_from_the_models_answer():
    class Model:
        enabled = True
        answer = "https://www.crunchyroll.com/series/GG5H5XQX4/frieren-beyond-journeys-end"

        async def structured(self, instructions, text, schema, **options):
            assert options.get("web") and "Frieren" in text
            return {"address": self.answer}

    guide = Guide(None, Model())
    assert await guide.page_of("crunchyroll", FRIEREN) == "GG5H5XQX4"
    assert await guide.page_of("netflix", FRIEREN) is None  # not a Netflix page
    Model.answer = "https://www.crunchyroll.com/series/GRDV0019R/jujutsu-kaisen"
    assert await guide.page_of("crunchyroll", FRIEREN) is None
    Model.answer = "https://www.netflix.com/es/title/81435684"
    assert await guide.page_of("netflix", "Frieren") == "81435684"
    assert await guide.page_of("prime", FRIEREN) is None
    assert await Guide(None, None).page_of("crunchyroll", FRIEREN) is None


async def test_select_is_pressed_until_the_app_plays(hub, monkeypatch):
    call = hub.call_service

    async def answering(domain, service, target, data):
        await call(domain, service, target, data)
        if service == "send_command" and len(selects(hub)) == 2:  # the first only chose who is watching
            play(hub, app_name="Crunchyroll", media_title="A Real Hero")

    monkeypatch.setattr(hub, "call_service", answering)
    item = the_tv(hub)
    play(hub, app_name="Disney+", media_title="Ahsoka")  # something else was on: it is paused first
    opened = await tv.open_link(hub, item, "crunchyroll://series/GG5H5XQX4", "Crunchyroll", press=True)
    assert opened["plays"] == "episode" and opened["pressing"]
    assert links(hub) == ["crunchyroll://series/GG5H5XQX4"]
    assert await tv._starting[item.id]
    assert selects(hub) == ["select", "select"]
    assert hub.states[BOX]["s"] == "playing" and item.id not in tv._starting


async def test_a_trailer_on_the_page_does_not_count_and_a_link_that_plays_gets_no_key(hub, monkeypatch):
    call = hub.call_service

    async def answering(domain, service, target, data):
        await call(domain, service, target, data)
        if service == "play_media":  # Netflix's page plays a trailer under its buttons
            play(hub, app_name="Netflix", media_title="Arcane")

    monkeypatch.setattr(hub, "call_service", answering)
    item = the_tv(hub)
    await tv.open_link(hub, item, "https://www.netflix.com/title/81435684", "Netflix", press=True)
    assert await tv._starting[item.id] and selects(hub) == ["select"]
    hub.states[BOX]["s"] = "idle"
    await tv.open_link(hub, item, f"https://www.disneyplus.com/play/{AHSOKA}", "Disney+")
    assert item.id not in tv._starting and selects(hub) == ["select"]


async def test_a_link_the_apple_tv_refuses_falls_back_to_the_app(hub, monkeypatch):
    call = hub.call_service

    async def refusing(domain, service, target, data):
        if service == "play_media":
            raise HubError("Command failed: Open URL failed")
        await call(domain, service, target, data)

    monkeypatch.setattr(hub, "call_service", refusing)
    opened = await tv.open_link(
        hub, the_tv(hub), "https://www.crunchyroll.com/series/GG5H5XQX4", "Crunchyroll", press=True
    )
    assert opened["link"] is None and opened["plays"] == "app" and not opened["pressing"]
    assert hub.states[BOX]["a"]["app_name"] == "Crunchyroll" and selects(hub) == []


async def test_the_page_starts_the_episode_of_what_was_watched_and_of_a_new_series(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    watching = client.server.app[assistant_routes.TOOLBOX].watching

    async def refer(kind, name):
        return {"crunchyroll": "GG5H5XQX4", "netflix": "80100172"}[kind]

    watching.refer = refer
    play(hub, **DISNEY)
    await watching.tick(0)
    await watching.tick(WATCH_SECONDS)
    hub.states[BOX]["s"] = "off"
    show_id = show_key("Disney+", "Ahsoka")
    resumed = await client.post("/api/tv/tv_salon/resume", json={"show": show_id}, headers=origin(client))
    body = await resumed.json()
    assert body["plays"] == "episode" and body["link"] == f"https://www.disneyplus.com/play/{AHSOKA}"
    assert links(hub) == [body["link"]] and not body["pressing"]

    new = {"mode": "app", "app": "Crunchyroll", "name": FRIEREN}
    started = await (await client.post("/api/tv/tv_salon/start", json=new, headers=origin(client))).json()
    assert started["link"] == "crunchyroll://series/GG5H5XQX4" and started["pressing"]
    tv._starting.pop("tv_salon").cancel()
    film = {"mode": "app", "app": "Netflix", "name": "Dark", "kind": "film"}
    opened = await (await client.post("/api/tv/tv_salon/start", json=film, headers=origin(client))).json()
    assert opened["link"] == "https://www.netflix.com/title/80100172" and opened["pressing"]
    tv._starting.pop("tv_salon").cancel()
    plain = {"mode": "app", "app": "Prime Video", "name": "Fallout"}
    opened = await (await client.post("/api/tv/tv_salon/start", json=plain, headers=origin(client))).json()
    assert opened["app"] == "Prime Video" and "link" not in opened
