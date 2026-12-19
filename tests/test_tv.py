"""The TV and its Apple TV as one block: found together, driven in one go, cover art without tokens."""

import asyncio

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
    monkeypatch.setattr(tv, "TV_WAKE_AGAIN_SECONDS", 0.2)
    monkeypatch.setattr(tv, "INPUT_SETTLE_SECONDS", 0.05)
    monkeypatch.setattr(tv, "INPUT_WAIT_SECONDS", 0.2)
    monkeypatch.setattr(tv, "LATE_TV_SECONDS", 2.0)
    monkeypatch.setattr(tv, "SHOWN_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(tv, "APP_WAIT_SECONDS", 0.15)
    monkeypatch.setattr(tv, "_locks", {})
    monkeypatch.setattr(tv, "_inputs_file", None)
    monkeypatch.setattr(tv, "_inputs", {})
    monkeypatch.setattr(tv, "_late", {})
    return DemoHub()


def the_tv(hub):
    return next(item for item in find_appliances(hub.entities, hub.states) if item.kind == "tv")


async def test_real_reports_wake_all_readers_without_a_poll_and_cancellation_drops_them(hub, monkeypatch):
    media = the_tv(hub).roles["media"]
    monkeypatch.setattr(tv, "POLL_SECONDS", 60)

    def wait():
        return asyncio.create_task(tv._wait(hub, media, lambda state, _a: state == "on", 60))

    first, second, cancelled = wait(), wait(), wait()
    await asyncio.sleep(0)
    cancelled.cancel()
    await asyncio.gather(cancelled, return_exceptions=True)
    assert len(hub._waiting[media]) == 2
    hub._update(media, "off", source="HDMI 1")
    await asyncio.sleep(0)
    assert not first.done() and not second.done()
    hub._update(media, "on")
    assert await asyncio.wait_for(asyncio.gather(first, second), 1) == [True, True]
    assert not hub._waiting
    assert await tv._wait(hub, media, lambda state, _a: state == "on", 0)
    assert not await asyncio.wait_for(tv._wait(hub, media, lambda *_: False, 0.01), 1)
    assert not hub._waiting


async def test_warm_box_needs_only_one_service_and_no_history(hub, monkeypatch):
    item = the_tv(hub)
    hub._update(item.roles["media"], "on", source="Apple OTT")
    calls = record_calls(hub, monkeypatch)

    async def no_history(*_args, **_kwargs):
        pytest.fail("the TV already shows the box")

    monkeypatch.setattr(hub, "ask", no_history)
    assert (await tv.open_app(hub, item, "YouTube"))["app_open"]
    assert calls == [("media_player", "select_source", item.roles["streamer"], {"source": "YouTube"})]
    calls.clear()
    assert (await tv.open_app(hub, item, None))["box_shown"]
    assert not calls


async def test_a_warm_input_switch_skips_the_grace_period_for_wake(hub, monkeypatch):
    item = the_tv(hub)
    media = item.roles["media"]
    hub._update(media, "on", source="HDMI 1", app_id="com.webos.app.hdmi1")
    tv._inputs[media] = "com.webos.app.hdmi2"
    monkeypatch.setattr(tv, "INPUT_SETTLE_SECONDS", 60)
    calls = record_calls(hub, monkeypatch)
    result = await asyncio.wait_for(tv.open_app(hub, item, "Netflix"), 1)
    assert result["app_open"] and result["box_shown"]
    assert [service for _, service, _, _ in calls] == ["command", "select_source"]


async def test_cold_wake_and_title_lookup_overlap_without_opening_early(hub, monkeypatch):
    item = the_tv(hub)
    media, box = item.roles["media"], item.roles["streamer"]
    hub._update(box, "off")
    toolbox = Toolbox(hub)
    from atalaya_server.watching import Show

    show = Show(id="one", name="Una serie", app="Crunchyroll")
    reached = set()
    release = asyncio.Event()
    original = hub.call_service

    async def wait_for_all(name):
        reached.add(name)
        if reached == {media, box, "lookup"}:
            release.set()
        await release.wait()

    async def lookup(kind, name):
        await wait_for_all("lookup")
        return "GG5H5XQX4"

    async def call(domain, service, target, data):
        if service == "turn_on":
            await wait_for_all(target["entity_id"][0])
        if service == "play_media":
            assert hub.states[media]["s"] == "on" and hub.states[box]["s"] == "on"
        await original(domain, service, target, data)

    monkeypatch.setattr(hub, "call_service", call)
    toolbox.watching.refer = lookup
    try:
        result = await asyncio.wait_for(toolbox.watching.resume(item, show, "Alexa"), 1)
        assert result["plays"] == "episode" and result["pressing"]
        assert hub.played == [(box, "crunchyroll://series/GG5H5XQX4")]
    finally:
        tv.release_source(hub, media)
        await toolbox.sleep.stop()


async def test_an_explicit_source_change_prevents_a_late_app_retry(hub, monkeypatch):
    item = the_tv(hub)
    media = item.roles["media"]
    hub._update(media, "on", source="Apple OTT")
    monkeypatch.setattr(tv, "APP_WAIT_SECONDS", 60)
    sent = asyncio.Event()
    calls = []

    async def no_reply(_domain, service, _target, _data):
        calls.append(service)
        sent.set()

    monkeypatch.setattr(hub, "call_service", no_reply)
    request = asyncio.create_task(tv.open_app(hub, item, "Netflix"))
    await asyncio.wait_for(sent.wait(), 1)
    tv.release_source(hub, media)
    assert await asyncio.wait_for(request, 1) == {"ok": True, "superseded": True}
    assert calls == ["select_source"] and not hub._waiting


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
    assert result == {
        "ok": True,
        "tv_on": True,
        "box_awake": True,
        "box_shown": True,
        "input": "Apple OTT",
        "app": "Crunchyroll",
        "app_open": True,
    }
    # The media player's turn_on wakes an Apple TV; the remote's only connects Home Assistant to it.
    assert calls[0] == ("media_player", "turn_on", "media_player.apple_tv_salon", {})
    assert ("remote", "turn_on", "remote.apple_tv_salon", {}) not in calls
    assert calls[-1] == ("media_player", "select_source", "media_player.apple_tv_salon", {"source": "Crunchyroll"})
    assert hub.states["media_player.tv_salon"]["a"]["source"] == "Apple OTT"
    assert hub.states["media_player.apple_tv_salon"]["a"]["app_name"] == "Crunchyroll"


def dark_living_room(hub):
    """Like the house: TV and Apple TV off, and the TV's list naming the box's input «HDMI 2»."""
    hub.states["media_player.apple_tv_salon"]["s"] = "off"
    attributes = hub.states["media_player.tv_salon"]["a"]
    attributes["source_list"] = ["Live TV", "Netflix", "YouTube", "HDMI 1", "HDMI 2", "Apple TV", "PS5 Game Console"]
    attributes.update(source=None, app_id=None)


def history_of(entity_id, rows):
    async def ask(type_, **fields):
        assert type_ == "history/history_during_period" and fields["entity_ids"] == [entity_id]
        return {entity_id: [{"s": "on", "a": attributes, "lu": 0} for attributes in rows]}

    return ask


async def test_netflix_from_a_dark_room_puts_the_apple_tv_input_by_its_webos_app(hub, monkeypatch):
    dark_living_room(hub)
    item = the_tv(hub)
    assert item.streamer_input is None  # «Apple TV» is LG's app, never the box's input
    hub.ask = history_of(
        "media_player.tv_salon",
        [
            {"source": "Apple OTT", "app_id": "com.webos.app.hdmi2"},
            {"source": "YouTube", "app_id": "youtube.leanback.v4"},
        ],
    )
    calls = record_calls(hub, monkeypatch)
    result = await tv.open_app(hub, item, "Netflix")
    assert result["tv_on"] and result["box_awake"] and result["input"] == "com.webos.app.hdmi2"
    assert [(d, s, e) for d, s, e, _ in calls] == [
        ("media_player", "turn_on", "media_player.apple_tv_salon"),
        ("media_player", "turn_on", "media_player.tv_salon"),
        ("webostv", "command", "media_player.tv_salon"),
        ("media_player", "select_source", "media_player.apple_tv_salon"),
    ]
    assert calls[2][3] == {"command": "system.launcher/launch", "payload": {"id": "com.webos.app.hdmi2"}}
    assert hub.states["media_player.tv_salon"]["a"]["app_id"] == "com.webos.app.hdmi2"
    assert hub.states["media_player.apple_tv_salon"]["a"]["app_name"] == "Netflix"


async def test_the_input_is_learnt_while_the_tv_shows_the_apple_tv(hub, monkeypatch):
    item = the_tv(hub)
    hub.states["media_player.tv_salon"].update(s="on")
    hub.states["media_player.tv_salon"]["a"].update(source="Apple OTT", app_id="com.webos.app.hdmi2")
    await tv.open_app(hub, item, "YouTube")
    dark_living_room(hub)
    calls = record_calls(hub, monkeypatch)
    await tv.open_app(hub, the_tv(hub), "Netflix")  # no history to ask: it was learnt
    assert (
        "webostv",
        "command",
        "media_player.tv_salon",
        {"command": "system.launcher/launch", "payload": {"id": "com.webos.app.hdmi2"}},
    ) in calls


async def test_without_knowing_the_input_lg_apple_tv_app_is_never_opened(hub, monkeypatch):
    dark_living_room(hub)
    calls = record_calls(hub, monkeypatch)
    result = await tv.open_app(hub, the_tv(hub), "Netflix")
    assert result["tv_on"] and result["input"] is None
    assert not any(
        d == "media_player" and s == "select_source" and e == "media_player.tv_salon" for d, s, e, _ in calls
    )
    assert hub.states["media_player.apple_tv_salon"]["a"]["app_name"] == "Netflix"


async def test_an_apple_tv_awake_without_picture_is_woken_with_its_home_key(hub, monkeypatch):
    # Like the house at 14:09: after a long sleep the Apple TV says it is on, the TV goes to HDMI 2,
    # but the input stays «HDMI 2» (no picture) until a key of its remote is pressed.
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    pressed = []
    real_remote, real_webos = hub._call_remote, hub._call_webostv

    def remote(entity_id, service, data):
        pressed.append(data.get("command"))
        real_remote(entity_id, service, data)
        if data.get("command") == "home":
            hub._update("media_player.tv_salon", "on", source="Apple OTT", app_id="com.webos.app.hdmi2")

    def webos(entity_id, service, data):
        real_webos(entity_id, service, data)
        if not pressed:
            hub._update(entity_id, "on", source="HDMI 2")  # the input, but nothing on it yet

    monkeypatch.setattr(hub, "_call_remote", remote)
    monkeypatch.setattr(hub, "_call_webostv", webos)
    calls = record_calls(hub, monkeypatch)
    result = await tv.open_app(hub, the_tv(hub), "Netflix")
    assert result["box_shown"] and pressed == ["home"]
    assert calls[-1] == ("media_player", "select_source", "media_player.apple_tv_salon", {"source": "Netflix"})
    assert hub.states["media_player.tv_salon"]["a"]["source"] == "Apple OTT"


async def test_an_apple_tv_that_never_gives_picture_is_said(hub, monkeypatch):
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    real_webos = hub._call_webostv

    def webos(entity_id, service, data):
        real_webos(entity_id, service, data)
        hub._update(entity_id, "on", source="HDMI 2")

    monkeypatch.setattr(hub, "_call_webostv", webos)
    result = await tv.open_app(hub, the_tv(hub), "Netflix")
    assert result["tv_on"] and result["box_shown"] is False
    assert hub.pressed == [("remote.apple_tv_salon", "home")] * 2  # before and after connecting again


async def test_a_lost_wake_on_lan_is_sent_again(hub, monkeypatch):
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    real = hub._call_media_player
    lost = []

    def first_packet_lost(entity_id, service, data):
        if entity_id == "media_player.tv_salon" and service == "turn_on" and not lost:
            lost.append(True)
            return
        real(entity_id, service, data)

    monkeypatch.setattr(hub, "_call_media_player", first_packet_lost)
    calls = record_calls(hub, monkeypatch)
    result = await tv.open_app(hub, the_tv(hub), "Netflix")
    assert result["tv_on"]
    assert calls.count(("media_player", "turn_on", "media_player.tv_salon", {})) == 2


async def test_the_input_is_asked_again_when_the_tv_opens_its_home_over_it(hub, monkeypatch):
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    real = hub._call_webostv
    ignored = []

    def booting(entity_id, service, data):
        if not ignored:
            ignored.append(data)  # webOS was still opening its home screen
            return
        real(entity_id, service, data)

    monkeypatch.setattr(hub, "_call_webostv", booting)
    calls = record_calls(hub, monkeypatch)
    await tv.open_app(hub, the_tv(hub), "Netflix")
    assert [c for c in calls if c[0] == "webostv"] == [calls[2]] * 2
    assert hub.states["media_player.tv_salon"]["a"]["app_id"] == "com.webos.app.hdmi2"


async def test_a_tv_that_does_not_wake_is_said_and_finished_when_switched_on_by_hand(hub, monkeypatch):
    # An LG cleaning its panel after being switched off ignores Wake-on-LAN; the Apple TV wakes all the same.
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    real = hub._call_media_player

    def deaf_tv(entity_id, service, data):
        if entity_id == "media_player.tv_salon" and service == "turn_on":
            return
        real(entity_id, service, data)

    monkeypatch.setattr(hub, "_call_media_player", deaf_tv)
    calls = record_calls(hub, monkeypatch)
    result = await tv.open_app(hub, the_tv(hub), "Netflix")
    assert result["ok"] and result["tv_on"] is False and result["box_awake"]
    assert hub.states["media_player.apple_tv_salon"]["a"]["app_name"] == "Netflix"  # there when the TV comes on
    assert calls.count(("media_player", "turn_on", "media_player.tv_salon", {})) >= 2

    hub._update("media_player.tv_salon", "on", source="Live TV", app_id="com.webos.app.livetv")  # its own remote
    await asyncio.wait_for(tv._late["tv_salon"], 2)
    assert hub.states["media_player.tv_salon"]["a"]["app_id"] == "com.webos.app.hdmi2"
    assert calls[-1] == ("media_player", "select_source", "media_player.apple_tv_salon", {"source": "Netflix"})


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


async def test_two_taps_in_a_row_wake_everything_once(hub, monkeypatch):
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    calls = record_calls(hub, monkeypatch)
    item = the_tv(hub)
    first, second = await asyncio.gather(tv.open_app(hub, item, "Netflix"), tv.open_app(hub, item, "YouTube"))
    assert first["app_open"] and second["app_open"]
    assert calls.count(("media_player", "turn_on", "media_player.tv_salon", {})) == 1
    assert hub.states["media_player.apple_tv_salon"]["a"]["app_name"] == "YouTube"  # the last tap wins


async def test_an_app_that_does_not_say_it_opened_is_asked_again_and_not_called_a_failure(hub, monkeypatch):
    item = the_tv(hub)
    real = hub._call_media_player
    ignored = []

    def deaf_once(entity_id, service, data):
        if entity_id == "media_player.apple_tv_salon" and service == "select_source" and not ignored:
            ignored.append(data)
            return
        real(entity_id, service, data)

    monkeypatch.setattr(hub, "_call_media_player", deaf_once)
    assert (await tv.open_app(hub, item, "Netflix"))["app_open"] is True
    assert len(ignored) == 1

    def deaf(entity_id, service, data):
        if not (entity_id == "media_player.apple_tv_salon" and service == "select_source"):
            real(entity_id, service, data)

    monkeypatch.setattr(hub, "_call_media_player", deaf)
    # Silent (another app keeps a paused episode): unknown, never a failure shown to anybody.
    assert (await tv.open_app(hub, item, "YouTube"))["app_open"] is None


async def test_a_tv_deaf_to_the_network_is_switched_on_by_the_apple_tv(hub, monkeypatch):
    # Wake-on-LAN does nothing; «home» on a fully awake Apple TV switches the TV on over HDMI-CEC.
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    real_player, real_remote = hub._call_media_player, hub._call_remote

    def deaf_tv(entity_id, service, data):
        if not (entity_id == "media_player.tv_salon" and service == "turn_on"):
            real_player(entity_id, service, data)

    def remote(entity_id, service, data):
        real_remote(entity_id, service, data)
        if data.get("command") == "home":
            hub._update("media_player.tv_salon", "on", source="Apple OTT", app_id="com.webos.app.hdmi2")

    monkeypatch.setattr(hub, "_call_media_player", deaf_tv)
    monkeypatch.setattr(hub, "_call_remote", remote)
    result = await tv.open_app(hub, the_tv(hub), "Netflix")
    assert result["tv_on"] and result["box_shown"] and result["app_open"]
    assert ("remote.apple_tv_salon", "home") in hub.pressed


async def test_an_apple_tv_that_does_not_answer_is_reconnected_and_woken_again(hub, monkeypatch):
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    real = hub._call_media_player
    ignored = []

    def lost_once(entity_id, service, data):
        if entity_id == "media_player.apple_tv_salon" and service == "turn_on" and not ignored:
            ignored.append(True)
            return
        real(entity_id, service, data)

    monkeypatch.setattr(hub, "_call_media_player", lost_once)
    calls = record_calls(hub, monkeypatch)
    result = await tv.open_app(hub, the_tv(hub), "Netflix")
    assert result["box_awake"] and result["app_open"]
    assert ("remote", "turn_on", "remote.apple_tv_salon", {}) in calls
    assert calls.count(("media_player", "turn_on", "media_player.apple_tv_salon", {})) == 2


def test_the_input_learnt_is_kept_across_a_restart(hub, monkeypatch, tmp_path):
    path = tmp_path / "inputs.json"
    tv.keep_inputs(path)
    hub.states["media_player.tv_salon"]["a"].update(source="Apple OTT", app_id="com.webos.app.hdmi2")
    assert tv.learn(hub, the_tv(hub)) == "com.webos.app.hdmi2"
    monkeypatch.setattr(tv, "_inputs", {})  # a restart
    tv.keep_inputs(path)
    assert tv._inputs == {"media_player.tv_salon": "com.webos.app.hdmi2"}
    # LG's Apple TV+ app is never learnt as the box's input.
    monkeypatch.setattr(tv, "_inputs", {})
    hub.states["media_player.tv_salon"]["a"].update(source="Apple TV", app_id="com.apple.appletv")
    assert tv.learn(hub, the_tv(hub)) is None


async def test_the_apple_tv_waking_named_apple_tv_on_its_input_counts_as_shown(hub, monkeypatch):
    # For a few seconds while it wakes, webOS names the Apple TV's input «Apple TV» (its HDMI-CEC
    # name): on com.webos.app.hdmi2 that is the box, not LG's app of Apple TV+.
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    real_webos = hub._call_webostv

    def webos(entity_id, service, data):
        real_webos(entity_id, service, data)
        hub._update(entity_id, "on", source="Apple TV")

    monkeypatch.setattr(hub, "_call_webostv", webos)
    result = await tv.open_app(hub, the_tv(hub), "Netflix")
    assert result["box_shown"] and result["app_open"] and hub.pressed == []
    shown = tv._shown_on(the_tv(hub))
    assert not shown("on", {"source": "Apple TV", "app_id": "com.apple.appletv"})  # LG's own app
    assert not shown("on", {"source": "HDMI 2", "app_id": "com.webos.app.hdmi2"})  # nothing on it


async def test_a_stale_connection_to_the_apple_tv_is_made_again(hub, monkeypatch):
    # As in the house this afternoon: Home Assistant took every order and the Apple TV did nothing
    # until Home Assistant connected to it again.
    dark_living_room(hub)
    tv._inputs["media_player.tv_salon"] = "com.webos.app.hdmi2"
    fresh = []
    real_remote, real_webos = hub._call_remote, hub._call_webostv

    def remote(entity_id, service, data):
        real_remote(entity_id, service, data)
        if service == "turn_on":
            fresh.append(True)

    def webos(entity_id, service, data):
        real_webos(entity_id, service, data)
        if not fresh:
            hub._update(entity_id, "on", source="HDMI 2")

    monkeypatch.setattr(hub, "_call_remote", remote)
    monkeypatch.setattr(hub, "_call_webostv", webos)
    calls = record_calls(hub, monkeypatch)
    result = await tv.open_app(hub, the_tv(hub), "Netflix")
    assert result["box_shown"] and result["app_open"]
    assert ("remote", "turn_off", "remote.apple_tv_salon", {}) in calls
    assert calls.index(("remote", "turn_off", "remote.apple_tv_salon", {})) < calls.index(
        ("remote", "turn_on", "remote.apple_tv_salon", {})
    )


async def test_the_sound_goes_to_the_tv_its_earc_or_bluetooth(hub, monkeypatch):
    monkeypatch.setattr(tv, "SOUND_WAIT_SECONDS", 0.2)
    hub.states["media_player.tv_salon"]["s"] = "on"
    calls = record_calls(hub, monkeypatch)
    item = the_tv(hub)
    result = await tv.sound_output(hub, item, "bt_soundbar")
    assert result == {"ok": True, "sound_output": "bt_soundbar", "took": True}
    assert calls == [("webostv", "select_sound_output", "media_player.tv_salon", {"sound_output": "bt_soundbar"})]
    # Off its eARC an LG takes a level, and back on it only steps (volume.py).
    assert hub.states["media_player.tv_salon"]["a"]["supported_features"] & 4
    await tv.sound_output(hub, item, "external_arc")
    assert not hub.states["media_player.tv_salon"]["a"]["supported_features"] & 4


async def test_headphones_that_do_not_come_are_said(hub, monkeypatch):
    monkeypatch.setattr(tv, "SOUND_WAIT_SECONDS", 0.1)
    hub.states["media_player.tv_salon"]["s"] = "on"
    monkeypatch.setattr(hub, "_call_webostv", lambda *_args: None)  # the TV found no headphones
    result = await tv.sound_output(hub, the_tv(hub), "bt_soundbar")
    assert result == {"ok": True, "sound_output": "external_arc", "took": False}


async def test_only_the_known_outputs_of_a_tv_that_is_on_and_says_where_its_sound_goes(hub):
    item = the_tv(hub)
    hub.states["media_player.tv_salon"]["s"] = "on"
    with pytest.raises(tv.TvError, match="unknown sound output"):
        await tv.sound_output(hub, item, "lineout")
    hub.states["media_player.tv_salon"]["s"] = "off"
    with pytest.raises(tv.TvError, match="is off"):
        await tv.sound_output(hub, item, "tv_speaker")
    hub.states["media_player.tv_salon"]["s"] = "on"
    del hub.states["media_player.tv_salon"]["a"]["sound_output"]  # not an LG
    with pytest.raises(tv.TvError, match="where its sound goes"):
        await tv.sound_output(hub, item, "tv_speaker")


async def test_the_page_chooses_where_the_sound_goes(aiohttp_client, hub, monkeypatch):
    monkeypatch.setattr(tv, "SOUND_WAIT_SECONDS", 0.2)
    hub.states["media_player.tv_salon"]["s"] = "on"
    client = await make_client(aiohttp_client, hub)
    sent = await client.post("/api/tv/tv_salon/sound", json={"output": "tv_speaker"}, headers=origin(client))
    assert (await sent.json())["took"] and hub.states["media_player.tv_salon"]["a"]["sound_output"] == "tv_speaker"
    bad = await client.post("/api/tv/tv_salon/sound", json={"output": "mobile_phone"}, headers=origin(client))
    assert bad.status == 400
    refused = await client.post(
        "/api/tv/tv_salon/sound", json={"output": "tv_speaker"}, headers={"Origin": "https://evil.example"}
    )
    assert refused.status == 403


async def test_the_power_button_wakes_only_the_tv_and_keeps_its_input(hub, monkeypatch):
    item = the_tv(hub)
    dark_living_room(hub)
    hub.states["media_player.tv_salon"]["a"]["source"] = "HDMI 1"
    calls = record_calls(hub, monkeypatch)
    assert await tv.power_on(hub, item) == {"ok": True, "tv_on": True}
    assert calls == [("media_player", "turn_on", "media_player.tv_salon", {})]
    assert hub.states["media_player.tv_salon"]["a"]["source"] == "HDMI 1"
    assert hub.states["media_player.apple_tv_salon"]["s"] == "off"
    # Already on: nothing is sent.
    calls.clear()
    assert await tv.power_on(hub, item) == {"ok": True, "tv_on": True}
    assert calls == []


async def test_a_tv_that_does_not_answer_is_asked_again_by_wake_on_lan_never_by_the_apple_tv(hub, monkeypatch):
    item = the_tv(hub)
    dark_living_room(hub)
    calls = []

    async def deaf(domain, service, target, data):
        calls.append((domain, service, (target.get("entity_id") or [None])[0], data))

    monkeypatch.setattr(hub, "call_service", deaf)
    assert await tv.power_on(hub, item) == {"ok": True, "tv_on": False}
    assert len(calls) >= 2
    assert all(call == ("media_player", "turn_on", "media_player.tv_salon", {}) for call in calls)


async def test_the_power_route_switches_the_tv_on(aiohttp_client, hub):
    client = await make_client(aiohttp_client, hub)
    dark_living_room(hub)
    response = await client.post("/api/tv/tv_salon/power", headers=origin(client))
    assert response.status == 200
    assert await response.json() == {"ok": True, "tv_on": True}
    assert hub.states["media_player.apple_tv_salon"]["s"] == "off"
    bad = await client.post("/api/tv/horno/power", headers=origin(client))
    assert bad.status >= 400
