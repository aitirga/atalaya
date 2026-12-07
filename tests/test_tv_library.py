"""The TV's library beyond «Seguir viendo»: where they are in a series, «Mi lista», moving through an
episode and turning the TV off later."""

import asyncio

import pytest
from atalaya_server import assistant_routes, tv
from atalaya_server.appliances import find_appliances
from atalaya_server.catalog import TVMAZE, Catalog, where
from atalaya_server.demo import DemoHub
from atalaya_server.guide import Guide
from atalaya_server.tools import CHAT, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from atalaya_server.watching import WATCH_SECONDS, Show, Watching, demo_watching, show_key
from test_assistant import make_client, origin
from test_guide import FRIEREN, Web, play

OWNER = Viewer(address="127.0.0.1", person="person.ana", everyone=True)
BOX = "media_player.apple_tv_salon"
TV = "media_player.tv_salon"
DAY = 86400.0
NOW = 1_800_000_000.0


def season(*aired_days_ago, number=1):
    return [
        {"season": number, "number": n, "name": f"Episode {n}", "aired": NOW - days * DAY}
        for n, days in enumerate(aired_days_ago, start=1)
    ]


def test_where_they_are_counts_what_is_out_what_is_new_and_what_comes_next():
    episodes = season(30, 23, 16, 9, 2, -5)
    episodes.insert(2, {"season": 1, "number": None, "name": "A special", "aired": NOW - 20 * DAY})
    at = where(episodes, 1, 3, NOW - 10 * DAY, NOW)  # the third, watched ten days ago
    assert (at["seen"], at["total"], at["left"], at["fresh"]) == (3, 5, 2, 2)  # the fourth and fifth came out since
    assert at["next"] == {"season": 1, "number": 4, "name": "Episode 4", "aired": NOW - 9 * DAY, "out": True}
    up_to_date = where(episodes, 1, 5, NOW - DAY, NOW)
    assert (up_to_date["left"], up_to_date["fresh"]) == (0, 0)
    assert up_to_date["next"]["number"] == 6 and up_to_date["next"]["out"] is False  # known, not out yet
    assert where(episodes, 1, 6, NOW, NOW)["next"] is None  # the last one
    assert where(episodes, 3, 1, NOW, NOW) is None  # the catalog has no such episode


async def test_the_catalog_reads_when_each_episode_aired(tmp_path):
    web = Web()
    web.pages[f"{TVMAZE}/shows/69956/episodes"] = [
        {"season": 1, "number": 1, "name": "The Journey's End", "airstamp": "2023-09-29T14:00:00+00:00"},
        {"season": 1, "number": 2, "name": "It Didn't Have to Be Magic", "airdate": "2023-10-06", "airstamp": None},
        {"season": 1, "number": 3, "name": "Killing Magic", "airdate": ""},
    ]
    first, second, third = await Catalog(tmp_path, web).episodes(69956)
    assert first["aired"] == 1695996000.0 and second["aired"] == 1696593600.0 and third["aired"] is None


async def test_a_series_watched_says_what_is_left_and_what_is_new(tmp_path):
    hub = DemoHub()
    watching = Watching(hub, lambda: find_appliances(hub.entities, hub.states), tmp_path)
    web = Web()
    web.pages[f"{TVMAZE}/search/shows?q=Frieren"] = [{"show": FRIEREN}]
    web.pages[f"{TVMAZE}/shows/69956/episodes"] = [
        {"season": 1, "number": n, "name": f"Episode {n}", "airstamp": "2023-10-06T14:00:00+00:00"} for n in (1, 2, 3)
    ] + [{"season": 1, "number": 4, "name": "To come", "airstamp": "2999-01-01T00:00:00+00:00"}]
    guide = Guide(Catalog(tmp_path, web))
    watching.locate, watching.news = guide.locate, guide.news
    play(
        hub,
        app_name="Crunchyroll",
        media_series_title="Frieren",
        media_title="Episode 1",
        media_season=1,
        media_episode=1,
    )
    await watching.tick(NOW)
    await watching.tick(NOW + WATCH_SECONDS)
    await asyncio.gather(*watching._tasks)  # its series is found...
    await asyncio.gather(*watching._tasks)  # ...and then where they are in it
    show = watching.shows[show_key("Crunchyroll", "Frieren")]
    told = show.describe()
    assert (show.catalog, told["left"], told["fresh"], told["finished"]) == (69956, 2, 0, False)
    assert told["next"]["number"] == 2 and told["next"]["out"]

    hub.states[BOX]["a"].update(media_title="Episode 3", media_episode=3, media_position=1400, media_duration=1470)
    await watching.tick(NOW + WATCH_SECONDS + 5)
    await watching.tick(NOW + 2 * WATCH_SECONDS + 5)
    await asyncio.gather(*watching._tasks)
    told = show.describe()
    assert (told["episode"], told["left"], told["finished"]) == (3, 0, True)  # seen to its credits
    assert told["next"]["number"] == 4 and not told["next"]["out"]
    again = Watching(hub, lambda: [], tmp_path)  # kept with the list
    assert again.shows[show.id].news["left"] == 0


async def test_my_list_keeps_what_was_saved_until_it_starts_being_watched(tmp_path):
    hub = DemoHub()
    watching = Watching(hub, lambda: find_appliances(hub.entities, hub.states), tmp_path)
    changed = []
    watching.on_change = lambda: changed.append(1)
    saved = watching.want({"title": "Separación", "name": "Severance", "catalog": 44933, "year": 2022, "app": "TV"}, 10)
    assert saved["key"] == "c44933" and watching.want({"title": "  "}) is None
    watching.want({"title": "Dune: Parte Dos", "kind": "film"}, 20)
    told = watching.describe_wanted()
    assert [item["key"] for item in told] == ["n-dune parte dos", "c44933"]  # the newest first
    assert told[1]["poster"] == "api/tv/poster/44933" and told[0]["poster"] is None and told[0]["kind"] == "film"
    assert len(changed) == 2
    again = Watching(hub, lambda: [], tmp_path)
    assert set(again.wanted) == {"c44933", "n-dune parte dos"}
    assert watching.unwant("n-dune parte dos") and not watching.unwant("n-dune parte dos")

    play(
        hub, app_name="TV", media_series_title="Separación", media_title="Hacia la luz", media_season=2, media_episode=5
    )
    await watching.tick(0)
    await watching.tick(WATCH_SECONDS)
    assert watching.wanted == {}  # it is being watched now: it lives in «Seguir viendo»


@pytest.fixture
def hub():
    return DemoHub()


def tele(hub):
    return next(item for item in find_appliances(hub.entities, hub.states) if item.id == "tv_salon")


def on_the_box(hub):
    hub.states[TV]["s"] = "on"
    hub.states[TV]["a"]["source"] = "Apple OTT"
    hub.states[BOX]["s"] = "playing"


async def test_the_tv_turns_off_after_some_minutes(hub, tmp_path):
    on_the_box(hub)
    sleep = tv.Sleep(hub, lambda: find_appliances(hub.entities, hub.states), tmp_path)
    changed = []
    sleep.on_change = lambda: changed.append(sleep.describe())
    with pytest.raises(tv.TvError):
        sleep.set(tele(hub), minutes=0)
    with pytest.raises(tv.TvError):
        sleep.set(tele(hub), minutes="soon")
    told = sleep.set(tele(hub), minutes=30)
    await sleep.stop()  # the test moves the clock itself
    until = told["until"]
    assert told["after"] is None and changed[-1] == {"tv_salon": told}
    assert tv.Sleep(hub, lambda: [], tmp_path).describe() == {"tv_salon": told}  # a restart does not forget it
    await sleep.tick(until - 1)
    assert hub.states[TV]["s"] == "on" and sleep.timers
    await sleep.tick(until)
    assert hub.states[TV]["s"] == "off" and hub.states[BOX]["s"] == "off"
    assert sleep.describe() == {} and changed[-1] == {}
    assert tv.Sleep(hub, lambda: [], tmp_path).describe() == {}


async def test_the_tv_turns_off_when_the_episode_ends(hub):
    on_the_box(hub)
    sleep = tv.Sleep(hub, lambda: find_appliances(hub.entities, hub.states))
    told = sleep.set(tele(hub), after_episode=True)
    await sleep.stop()
    assert told == {"until": None, "after": "episode"}
    await sleep.tick()
    hub.states[BOX]["s"] = "paused"  # a pause is not the end
    await sleep.tick()
    assert hub.states[TV]["s"] == "on" and sleep.timers
    hub.states[BOX]["s"] = "playing"
    hub.states[BOX]["a"]["media_title"] = "El episodio siguiente"  # the next one started by itself
    await sleep.tick()
    assert hub.states[TV]["s"] == "off" and sleep.describe() == {}

    on_the_box(hub)
    sleep.set(tele(hub), after_episode=True)
    await sleep.stop()
    hub.states[BOX]["s"] = "idle"  # back at the app's menu
    await sleep.tick()
    assert hub.states[TV]["s"] == "off"

    on_the_box(hub)
    sleep.set(tele(hub), minutes=60)
    await sleep.stop()
    hub.states[TV]["s"] = "off"  # somebody turned it off first
    await sleep.tick()
    assert sleep.describe() == {}
    with pytest.raises(tv.TvError, match="nothing is playing"):
        hub.states[BOX]["s"] = "idle"
        sleep.set(tele(hub), after_episode=True)


async def test_the_page_moves_through_an_episode_saves_to_the_list_and_sets_the_sleep(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    headers = origin(client)
    toolbox = client.server.app[assistant_routes.TOOLBOX]
    demo = demo_watching(hub, lambda: [])
    toolbox.watching.shows, toolbox.watching.wanted = demo.shows, demo.wanted
    on_the_box(hub)

    moved = await (await client.post("/api/tv/tv_salon/seek", json={"position": 600}, headers=headers)).json()
    assert moved == {"ok": True, "position": 600.0} and hub.states[BOX]["a"]["media_position"] == 600.0
    past = await (await client.post("/api/tv/tv_salon/seek", json={"position": 99999}, headers=headers)).json()
    assert past["position"] == 3118.0  # never past the end
    assert (await client.post("/api/tv/tv_salon/seek", json={"position": "x"}, headers=headers)).status == 400

    listed = await (
        await client.post("/api/tv/tv_salon/episodes", json={"catalog": 4, "season": 2}, headers=headers)
    ).json()
    assert len(listed["episodes"]) == 12 and listed["episodes"][7]["out"] and not listed["episodes"][8]["out"]
    assert (await client.post("/api/tv/tv_salon/episodes", json={"catalog": "4"}, headers=headers)).status == 400

    # The card of one being watched says where they are; one not started says when its next episode comes.
    card = await (await client.post("/api/tv/tv_salon/info", json={"catalog": 4, "lang": "es"}, headers=headers)).json()
    progress = card["info"]["progress"]
    assert (progress["seen"], progress["total"], progress["left"], progress["fresh"]) == (19, 20, 1, 1)
    assert card["info"]["season_list"] == [{"season": 1, "episodes": 12}, {"season": 2, "episodes": 12}]
    assert (card["info"]["upcoming"]["season"], card["info"]["upcoming"]["number"]) == (2, 9)
    silo = await (await client.post("/api/tv/tv_salon/info", json={"catalog": 6, "lang": "es"}, headers=headers)).json()
    assert silo["info"]["progress"] is None  # not started here
    assert (silo["info"]["upcoming"]["season"], silo["info"]["upcoming"]["number"]) == (2, 2)  # its next, to come

    saved = await client.post("/api/tv/wanted", json={"title": "The Bear", "catalog": 8, "year": 2022}, headers=headers)
    assert (await saved.json())["saved"]["key"] == "c8"
    assert [item["key"] for item in toolbox.watching.describe_wanted()] == ["c8", "c6", "c7"]
    assert (await client.delete("/api/tv/wanted/c8", headers=headers)).status == 200
    assert (await client.delete("/api/tv/wanted/c8", headers=headers)).status == 404
    assert (await client.post("/api/tv/wanted", json={}, headers=headers)).status == 400

    asked = await (await client.post("/api/tv/tv_salon/sleep", json={"minutes": 45}, headers=headers)).json()
    assert asked["tv_sleep"]["tv_salon"]["until"] > 0
    extras = assistant_routes.snapshot_extras(client.server.app, OWNER)
    assert extras["tv_sleep"] == asked["tv_sleep"] and [w["key"] for w in extras["wanted"]] == ["c6", "c7"]
    assert extras["watched"][3]["fresh"] == 1  # Andor's new episode
    episode = await (await client.post("/api/tv/tv_salon/sleep", json={"after": "episode"}, headers=headers)).json()
    assert episode["tv_sleep"]["tv_salon"] == {"until": None, "after": "episode"}
    dropped = await (await client.post("/api/tv/tv_salon/sleep", json={"cancel": True}, headers=headers)).json()
    assert dropped["tv_sleep"] == {}
    assert (await client.post("/api/tv/tv_salon/sleep", json={"minutes": 9999}, headers=headers)).status == 400
    assert (await client.post("/api/tv/nope/sleep", json={"minutes": 5}, headers=headers)).status == 400


async def test_the_assistant_keeps_the_list_and_sets_the_sleep_timer(hub):
    toolbox = Toolbox(hub)
    context = Context(hub, OWNER, CHAT, "127.0.0.1")
    toolbox.watching.shows = demo_watching(hub, lambda: []).shows
    added = await toolbox.run("tv_my_list", {"action": "add", "name": "dark"}, context)
    assert added == {"ok": True, "saved": "dark", "known": True}
    unknown = await toolbox.run("tv_my_list", {"action": "add", "name": "Una que no existe"}, context)
    assert unknown["known"] is False
    with pytest.raises(ToolError, match="already watching"):
        await toolbox.run("tv_my_list", {"action": "add", "name": "Arcane"}, context)
    watched = await toolbox.run("tv_watched", {"limit": None}, context)
    assert [item["key"] for item in watched["my_list"]] == ["n-una que no existe", "c7"]
    assert watched["shows"][3]["fresh"] == 1 and "poster" not in watched["shows"][3]
    removed = await toolbox.run("tv_my_list", {"action": "remove", "name": "Dark"}, context)
    assert removed["removed"] == "dark"
    with pytest.raises(ToolError, match="not in their list"):
        await toolbox.run("tv_my_list", {"action": "remove", "name": "Dark"}, context)

    on_the_box(hub)
    timer = await toolbox.run("tv_sleep_timer", {"appliance": "tv_salon", "when": "minutes", "minutes": 30}, context)
    assert timer["ok"] and timer["until"] > 0
    episode = await toolbox.run(
        "tv_sleep_timer", {"appliance": "tv_salon", "when": "episode", "minutes": None}, context
    )
    assert episode["after"] == "episode"
    cancelled = await toolbox.run(
        "tv_sleep_timer", {"appliance": "tv_salon", "when": "cancel", "minutes": None}, context
    )
    assert cancelled == {"ok": True, "cancelled": True}
    await toolbox.sleep.stop()


# ---- who saved it, followed series and emptying «Seguir viendo» ---------------------------------


async def test_my_list_remembers_who_saved_each_title(aiohttp_client, hub):
    watching = Watching(hub, lambda: [], None)
    watching.want({"title": "Silo", "catalog": 6}, 10, by="person.leo")
    watching.want({"title": "Dark", "catalog": 7}, 20)  # from before, or a device nobody is known by
    told = {item["key"]: item for item in watching.describe_wanted()}
    assert (told["c6"]["by"], told["c6"]["by_name"]) == ("person.leo", "Leo")  # the person's name in HA
    assert (told["c7"]["by"], told["c7"]["by_name"]) == (None, None)
    hub.states.pop("person.leo")
    assert watching.describe_wanted()[1]["by_name"] == "leo"  # a person gone: their id still says who

    client = await make_client(aiohttp_client, hub)  # this device is Ana's (the demo's unrecognised person)
    saved = await client.post("/api/tv/wanted", json={"title": "The Bear", "catalog": 8}, headers=origin(client))
    assert (await saved.json())["saved"]["by"] == "person.ana"
    toolbox = client.server.app[assistant_routes.TOOLBOX]
    listed = await toolbox.run("tv_watched", {"limit": None}, Context(hub, OWNER, CHAT, "127.0.0.1"))
    assert listed["my_list"][0]["saved_by"] == "Ana"


async def test_a_followed_series_lights_up_with_a_new_episode_until_it_is_seen(hub, tmp_path):
    watching = Watching(hub, lambda: find_appliances(hub.entities, hub.states), tmp_path)
    out = {"latest": {"season": 2, "episode": 1, "name": "Ep 1", "aired": NOW - 3 * DAY}, "next": None}

    async def latest(catalog_id):
        return out

    watching.latest = latest
    changed = []
    watching.on_change = lambda: changed.append(1)
    assert watching.track({"title": "Silo"}) is None and watching.track({"catalog": True, "title": "x"}) is None
    followed = watching.track({"catalog": 6, "title": "Silo", "app": "TV"}, NOW, by="person.leo")
    assert followed["seen"] == NOW and changed
    await asyncio.gather(*watching._tasks)  # its newest episode, looked up at once
    (told,) = watching.describe_tracked()
    assert told["latest"]["episode"] == 1 and told["fresh"] is False  # out before it was followed: not news
    assert (told["key"], told["poster"], told["by_name"]) == ("c6", "api/tv/poster/6", "Leo")

    # A few hours later the catalog has a new one.
    out = {"latest": {"season": 2, "episode": 2, "name": "Ep 2", "aired": NOW + DAY}, "next": None}
    watching._news_checked = 0.0
    await watching.tick(NOW + 2 * DAY)
    await asyncio.gather(*watching._tasks)
    assert watching.describe_tracked()[0]["fresh"] is True
    assert Watching(hub, lambda: [], tmp_path).describe_tracked()[0]["fresh"] is True  # kept after a restart
    assert watching.seen(6) and watching.describe_tracked()[0]["fresh"] is False  # its card was opened
    assert not watching.seen(6) and not watching.seen(99)

    # Another one comes out, and they watch it: that settles it too.
    out = {"latest": {"season": 2, "episode": 3, "name": "Ep 3", "aired": NOW + 8 * DAY}, "next": None}
    watching._check(watching.tracked["c6"], NOW + 9 * DAY)
    await asyncio.gather(*watching._tasks)
    assert watching.describe_tracked()[0]["fresh"] is True
    play(hub, app_name="TV", media_series_title="Silo", media_title="Ep 3", media_season=2, media_episode=3)
    watching.shows[show_key("TV", "Silo")] = Show(id=show_key("TV", "Silo"), app="TV", name="Silo", catalog=6)
    await watching.tick(NOW + 9 * DAY)
    await watching.tick(NOW + 9 * DAY + WATCH_SECONDS)
    assert watching.describe_tracked()[0]["fresh"] is False

    following = watching.track({"catalog": 6, "title": "Silo"}, NOW + 10 * DAY, by="person.ana")
    assert following["by"] == "person.ana" and following["added"] == NOW  # following again keeps what it knew
    assert watching.untrack("c6") and not watching.untrack("c6") and watching.describe_tracked() == []


async def test_the_page_follows_a_series_and_its_card_settles_it(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    headers = origin(client)
    toolbox = client.server.app[assistant_routes.TOOLBOX]
    toolbox.watching.tracked = demo_watching(hub, lambda: []).tracked
    extras = assistant_routes.snapshot_extras(client.server.app, OWNER)
    assert [(item["title"], item["fresh"]) for item in extras["tracked"]][0] == ("Silo", True)  # the new one first

    await client.post("/api/tv/tv_salon/info", json={"catalog": 6, "lang": "es"}, headers=headers)
    assert not any(item["fresh"] for item in toolbox.watching.describe_tracked())

    followed = await client.post("/api/tv/tracked", json={"catalog": 4, "title": "Andor"}, headers=headers)
    assert (await followed.json())["tracked"]["by"] == "person.ana"
    await asyncio.gather(*toolbox.watching._tasks)
    andor = next(item for item in toolbox.watching.describe_tracked() if item["key"] == "c4")
    assert andor["latest"]["episode"] == 8 and andor["next"]["episode"] == 9 and not andor["fresh"]
    assert (await client.post("/api/tv/tracked", json={"title": "Andor"}, headers=headers)).status == 400
    assert (await client.delete("/api/tv/tracked/c4", headers=headers)).status == 200
    assert (await client.delete("/api/tv/tracked/c4", headers=headers)).status == 404
    refused = await client.delete("/api/tv/tracked/c6", headers={"Origin": "https://evil.example"})
    assert refused.status == 403


async def test_seguir_viendo_is_emptied_by_tv(aiohttp_client, hub, tmp_path):
    client = await make_client(aiohttp_client, hub)
    watching = client.server.app[assistant_routes.TOOLBOX].watching
    watching.folder = tmp_path
    watching.shows = demo_watching(hub, lambda: []).shows
    (tmp_path / "cover.jpg").write_bytes(b"jpeg")
    first = next(iter(watching.shows.values()))
    first.art = "cover.jpg"
    watching.shows["elsewhere"] = Show(id="elsewhere", app="TV", name="Otra", tv="tv_dormitorio")

    emptied = await client.delete("/api/tv/watched?tv=tv_salon", headers=origin(client))
    assert (await emptied.json()) == {"ok": True, "removed": 5}
    assert list(watching.shows) == ["elsewhere"] and not (tmp_path / "cover.jpg").exists()
    assert watching.clear() == 1 and watching.clear() == 0
    refused = await client.delete("/api/tv/watched", headers={"Origin": "https://evil.example"})
    assert refused.status == 403


async def test_a_title_of_my_list_can_be_given_to_somebody_else_or_put_first(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    toolbox = client.server.app[assistant_routes.TOOLBOX]
    watching = toolbox.watching
    watching.want({"title": "Silo", "catalog": 6}, 10)
    watching.want({"title": "Dark", "catalog": 7}, 20, by="person.ana")
    assert [person["name"] for person in watching.people()] == ["Ana", "Leo"]

    given = await client.patch("/api/tv/wanted/c6", json={"by": "person.leo"}, headers=origin(client))
    assert (await given.json())["saved"]["by"] == "person.leo"
    assert watching.describe_wanted()[1]["by_name"] == "Leo"
    first = await client.patch("/api/tv/wanted/c6", json={"top": True}, headers=origin(client))
    assert first.status == 200 and [item["key"] for item in watching.describe_wanted()] == ["c6", "c7"]
    assert watching.wanted["c6"]["by"] == "person.leo"  # putting it first leaves whose it is

    nobody = await client.patch("/api/tv/wanted/c7", json={"by": None}, headers=origin(client))
    assert (await nobody.json())["saved"]["by"] is None
    assert (await client.patch("/api/tv/wanted/c7", json={"by": "person.nadie"}, headers=origin(client))).status == 400
    assert (await client.patch("/api/tv/wanted/c99", json={"top": True}, headers=origin(client))).status == 404
    assert (await client.patch("/api/tv/wanted/c6", json={"top": True})).status == 403  # not from our page
