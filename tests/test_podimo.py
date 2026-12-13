"""Podimo's podcasts: logging in the ways seen working, the token kept, pages, addresses, who sees what, the demo."""

import json
import stat
import time

import pytest
from atalaya_server import podcasts as podcasts_mod
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.hub import HubError
from atalaya_server.podcasts import Podcasts, podcasts_seen
from atalaya_server.podimo import (
    GATEWAY,
    OLD,
    PAGE,
    WEBSITE,
    DemoPodimo,
    Podimo,
    PodimoError,
    episode_of,
    expires,
    link_of,
    plain,
    podimo_url,
)
from atalaya_server.viewer import Viewer
from test_assistant import WEB, origin

ANA, LEO = "person.ana", "person.leo"
PODCAST = "03e600ee-af08-4952-bd65-a7e8f8ec2225"
SOON = int(time.time()) + 3600
HLS = f"https://media-cdn-episodes.podimo.com/hls/x/master.m3u8?Expires={SOON}&KeyName=k&Signature=s"


class Answer:
    def __init__(self, status, body):
        self.status, self.body = status, body

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False

    async def json(self, content_type=None):
        return self.body


class Session:
    """Podimo stand-in: answers each request with `respond(url, body, headers)` and records them."""

    def __init__(self, respond):
        self.respond, self.sent = respond, []

    def post(self, url, json=None, headers=None, timeout=None):
        self.sent.append((url, json, dict(headers or {})))
        status, body = self.respond(url, json, headers or {})
        return Answer(status, body)


def token(value):
    return {"data": {"tokenWithCredentials": {"token": value}}}


def episode(n, url=HLS):
    return {
        "id": f"ep-{n}",
        "podcastName": "Gente Muerta",
        "title": f"Capítulo {n}",
        "imageUrl": "https://img.podimo.com/episode/x?w=400",
        "description": "<p>Hola &amp; adiós</p><p>Segunda línea</p>",
        "publishDatetime": f"2026-12-{12 - n % 10:02d}T08:00:00.000Z",
        "streamMedia": {"duration": 1800 + n, "url": url},
        "audio": {"url": None, "duration": 1800},
    }


def page(first, count=PAGE, url=HLS):
    return {
        "data": {
            "episodes": [episode(n, url) for n in range(first, first + count)],
            "podcast": {
                "title": "Gente Muerta",
                "authorName": "Maya",
                "images": {"coverImageUrl": "https://img.podimo.com/podcast/x"},
                "webAddress": "https://podimo.com/es/shows/gente-muerta",
            },
        }
    }


def unauthorized():
    return {
        "data": None,
        "errors": [{"message": "Missing authentication token", "extensions": {"exception": {"code": "unauthorized"}}}],
    }


def client(tmp_path, respond, **options):
    session = Session(respond)
    found = Podimo("ana@example.com", "secreto", tmp_path / "token.json", session=lambda: session, **options)
    return found, session


# -- logging in ------------------------------------------------------------------------------------------


async def test_login_tries_the_gateway_first_then_the_old_endpoint_and_keeps_the_raw_token(tmp_path):
    def respond(url, body, headers):
        if "tokenWithCredentials" in body["query"]:
            return (403, {}) if url == GATEWAY else (200, token("tok-1"))
        return 200, page(0)

    podimo, session = client(tmp_path, respond)
    _, found = await podimo.page(PODCAST)
    assert [url for url, *_ in session.sent] == [GATEWAY, OLD, OLD]
    first = session.sent[0]
    assert "authorization" not in first[2] and first[2]["user-os"] == "android"  # the app's headers, no token
    assert first[1]["variables"] == {"email": "ana@example.com", "password": "secreto", "locale": "es-ES"}
    assert session.sent[2][2]["authorization"] == "tok-1"  # as it is: no «Bearer»
    assert found[0]["id"] == "pd:ep-0" and found[0]["description"] == "Hola & adiós\nSegunda línea"
    kept = tmp_path / "token.json"
    assert stat.S_IMODE(kept.stat().st_mode) == 0o600
    assert "secreto" not in kept.read_text() and json.loads(kept.read_text())["url"] == OLD
    again, second = client(tmp_path, respond)  # after a restart: the token is used, no login
    await again.page(PODCAST)
    assert [url for url, *_ in second.sent] == [OLD] and second.sent[0][2]["authorization"] == "tok-1"


async def test_a_way_that_does_not_know_the_question_gives_way_to_the_next(tmp_path):
    def respond(url, body, headers):
        if "$locale" in body["query"]:
            return 200, {"errors": [{"message": 'Unknown argument "locale" on field "tokenWithCredentials".'}]}
        return 200, token("tok-web")

    podimo, session = client(tmp_path, respond)
    await podimo.login()
    assert [url for url, *_ in session.sent] == [GATEWAY, OLD, WEBSITE]
    assert session.sent[2][1]["variables"]["source"] == "WEB" and session.sent[2][2]["user-os"] == "web"
    assert podimo._client == "web"


async def test_a_wrong_password_stops_at_once(tmp_path):
    podimo, session = client(tmp_path, lambda *_: (200, {"errors": [{"message": "Invalid credentials"}]}))
    with pytest.raises(PodimoError, match="login_failed"):
        await podimo.login()
    assert len(session.sent) == 1  # never sent to another endpoint
    nobody = Podimo("", "", None, session=lambda: session)
    with pytest.raises(PodimoError, match="no_account"):
        await nobody.page(PODCAST)


async def test_nothing_reached_is_unavailable_not_a_wrong_password(tmp_path):
    podimo, _ = client(tmp_path, lambda *_: (403, {}))
    with pytest.raises(PodimoError, match="unavailable"):
        await podimo.login()


async def test_a_refused_token_logs_in_again_once(tmp_path):
    tokens = iter(["old", "new"])

    def respond(url, body, headers):
        if "tokenWithCredentials" in body["query"]:
            return 200, token(next(tokens))
        return (200, unauthorized()) if headers.get("authorization") == "old" else (200, page(0))

    podimo, session = client(tmp_path, respond)
    _, found = await podimo.page(PODCAST)
    assert found and [h.get("authorization") for _, b, h in session.sent if "Channel" in b["query"]] == ["old", "new"]

    always, sent = client(tmp_path / "b", lambda u, b, h: (200, token("t")) if "tokenWith" in b["query"] else (401, {}))
    with pytest.raises(PodimoError, match="login_failed"):
        await always.page(PODCAST)
    assert sum("tokenWith" in b["query"] for _, b, _ in sent.sent) == 2  # once more, never in a loop


# -- episodes, addresses ---------------------------------------------------------------------------------


async def test_pages_stop_when_podimo_repeats_the_first(tmp_path):
    def respond(url, body, headers):
        if "tokenWithCredentials" in body["query"]:
            return 200, token("t")
        return 200, page(0)  # whatever the offset: an endpoint that ignores it

    podimo, session = client(tmp_path, respond)
    _, first, more = await podimo.episodes(PODCAST, 0)
    assert len(first) == PAGE and more
    _, second, more = await podimo.episodes(PODCAST, PAGE)
    assert second == [] and not more
    asked = sum("Channel" in b["query"] for _, b, _ in session.sent)
    await podimo.episodes(PODCAST, 0)
    assert sum("Channel" in b["query"] for _, b, _ in session.sent) == asked  # kept six hours


async def test_a_page_shorter_than_a_page_is_the_last(tmp_path):
    podimo, _ = client(tmp_path, lambda u, b, h: (200, token("t")) if "tokenWith" in b["query"] else (200, page(0, 3)))
    _, found, more = await podimo.episodes(PODCAST, 0)
    assert len(found) == 3 and not more


def test_only_https_addresses_on_podimo_reach_a_player():
    assert podimo_url(HLS) == HLS
    assert podimo_url("https://podimo.com/es/shows/x")
    for wrong in (
        HLS.replace("https", "http"),
        "https://media-cdn-episodes.podimo.com.evil.example/x.m3u8",
        "https://evilpodimo.com/x.m3u8",
        "https://user:pw@media-cdn-episodes.podimo.com/x.m3u8",
        "https://media-cdn-episodes.podimo.com:8443/x.m3u8",
        "file:///etc/passwd",
        "javascript:alert(1)",
        None,
        42,
    ):
        assert podimo_url(wrong) is None, wrong
    assert expires(HLS) == SOON and expires("https://img.podimo.com/x") is None
    item = episode_of(episode(1, url="https://evil.example/x.m3u8"), PODCAST, {"title": "G"})
    assert item["_audio"] is None and item["premium"]


def test_a_pasted_link_names_a_podcast():
    assert link_of("https://podimo.com/es/shows/gente-muerta") == ("slug", "gente-muerta")
    assert link_of("podimo.com/es/shows/gente-muerta?utm=x") == ("slug", "gente-muerta")
    assert link_of(PODCAST.upper()) == ("id", PODCAST)
    assert link_of(f"https://open.podimo.com/podcast/{PODCAST}") == ("id", PODCAST)
    assert link_of("https://evil.example/es/shows/gente-muerta") is None
    assert link_of("historia") is None
    assert plain("<b>a</b>  b<br>c", 100) == "a b\nc"


async def test_an_address_about_to_run_out_is_asked_again(tmp_path):
    stale = HLS.replace(str(SOON), str(int(time.time()) + 60))
    pages = iter([page(0, 3, url=stale), page(0, 3)])
    podimo, _ = client(tmp_path, lambda u, b, h: (200, token("t")) if "tokenWith" in b["query"] else (200, next(pages)))
    item = await podimo.audio(PODCAST, "ep-1")
    assert item["_audio"] == HLS


# -- following, who sees what ----------------------------------------------------------------------------


class FakeHub:
    mode = "home"

    def __init__(self):
        self.areas, self.calls, self.refuse = [], [], set()
        self.entities = {
            "media_player.homepods_salon": {
                "platform": "music_assistant",
                "entry": "x",
                "name": "HomePods salón",
                "model": "Sync Group Player",
            },
            "media_player.dormitorio": {"platform": "music_assistant", "entry": "x", "model": "HomePod Mini"},
            "media_player.mac": {"platform": "music_assistant", "entry": "x", "name": "Mac", "model": "MacBook Pro"},
            "media_player.tv": {"platform": "webostv", "entry": "y", "name": "TV"},
        }
        self.states = {
            "media_player.homepods_salon": {"s": "idle", "a": {"volume_level": 0.3, "mass_player_type": "group"}},
            "media_player.dormitorio": {
                "s": "playing",
                "a": {
                    "friendly_name": "Dormitorio",
                    "volume_level": 0.2,
                    "media_title": "La Perla",
                    "media_artist": "ROSALÍA",
                },
            },
            "media_player.mac": {"s": "unavailable", "a": {}},
        }

    async def call_service(self, domain, service, target, data):
        if domain in self.refuse:
            raise HubError("no")
        self.calls.append((domain, service, target, data))


def found(podcast_id, title):
    return {
        "podimo": podcast_id,
        "slug": title.lower().replace(" ", "-"),
        "title": title,
        "author": None,
        "cover": None,
        "count": 3,
    }


class SearchOnly(Podimo):
    def __init__(self, results):
        super().__init__("", "", None)
        self.results = results

    async def search(self, text):
        return self.results


async def test_each_person_sees_the_houses_podcasts_and_their_own(tmp_path):
    podimo = SearchOnly([found("p-1", "Uno"), found("p-2", "Dos"), found("p-3", "Tres")])
    shelf = Podcasts(tmp_path / "podcasts.json", podimo)
    with pytest.raises(PodimoError, match="not_found"):
        shelf.follow(ANA, "pdp:p-1")  # nothing is followed that Podimo did not answer
    await shelf.search("algo", ANA)
    shelf.follow(ANA, "pdp:p-1")
    shelf.follow(LEO, "pdp:p-2")
    shelf.follow(None, "pdp:p-3")  # a device nobody is recognised on follows for the house
    seen = podcasts_seen(shelf.describe(), Viewer(person=ANA))
    assert [p["id"] for p in seen["podcasts"]] == ["pdp:p-1", "pdp:p-3"] and seen["me"] == ANA
    assert [p["id"] for p in podcasts_seen(shelf.describe(), Viewer())["podcasts"]] == ["pdp:p-3"]
    with pytest.raises(PodimoError, match="not_found"):
        shelf.unfollow("pdp:p-2", ANA)  # Leo's own
    hits = (await shelf.search("algo", ANA))["podcasts"]
    assert [(h["id"], h["following"], h["mine"]) for h in hits] == [
        ("pdp:p-1", True, True),
        ("pdp:p-2", False, False),
        ("pdp:p-3", True, False),
    ]
    again = Podcasts(tmp_path / "podcasts.json", podimo)  # read back
    assert again.podcasts["pdp:p-2"].people == [LEO] and again.podcasts["pdp:p-3"].house
    shelf.unfollow("pdp:p-1", ANA)
    assert "pdp:p-1" not in shelf.podcasts  # nobody follows it: forgotten
    with pytest.raises(PodimoError, match="no_account"):
        await shelf.feed(LEO)  # the episodes need the account


async def test_playing_on_the_speakers_hands_over_only_podimos_address(tmp_path):
    def respond(url, body, headers):
        return (200, token("t")) if "tokenWith" in body["query"] else (200, page(0, 3))

    podimo, _ = client(tmp_path, respond)
    hub = FakeHub()
    shelf = Podcasts(None, podimo, hub, player="media_player.homepods_salon")
    shelf._known["pdp:" + PODCAST] = (time.monotonic() + 60, found(PODCAST, "Gente Muerta"))
    listed = await shelf.episodes("pdp:" + PODCAST, ANA)
    assert listed["podcast"]["title"] == "Gente Muerta" and listed["next"] is None
    assert all("_audio" not in item for item in listed["items"])  # the address is only given to play
    here = await shelf.play(ANA, {"id": "pd:ep-1", "where": "here"})
    assert here["url"] == HLS
    listed = shelf.speakers()
    assert [one["id"] for one in listed["speakers"]] == [
        "media_player.homepods_salon",
        "media_player.dormitorio",
        "media_player.mac",
    ]
    group, room, mac = listed["speakers"]
    assert (
        group["kind"] == "group"
        and group["state"] == "idle"
        and group["volume"] == 0.3
        and group["name"] == "HomePods salón"
    )
    assert (
        room["name"] == "Dormitorio"
        and room["model"] == "HomePod Mini"
        and room["now"] == {"title": "La Perla", "artist": "ROSALÍA"}
    )
    assert mac["kind"] == "computer" and not mac["available"] and mac["state"] == "unavailable"
    for player in ("media_player.tv", "media_player.mac"):  # not Music Assistant's / switched off
        with pytest.raises(PodimoError, match="no_speaker"):
            await shelf.play(ANA, {"id": "pd:ep-1", "where": "speakers", "player": player})
    hub.refuse = {"music_assistant"}
    played = await shelf.play(ANA, {"id": "pd:ep-1", "where": "speakers", "at": 120})
    assert played["playing"]["player"] == "media_player.homepods_salon"
    assert hub.calls[0][:2] == ("media_player", "play_media") and hub.calls[0][3]["media_content_id"] == HLS
    await shelf.control("stop")
    assert shelf.playing is None
    with pytest.raises(PodimoError, match="invalid_episode"):
        await shelf.play(ANA, {"id": "yt:abc", "where": "here"})


async def test_the_speakers_position_is_kept_as_the_episodes(tmp_path, monkeypatch):
    monkeypatch.setattr(podcasts_mod, "WATCH_SECONDS", 0.01)
    told = []
    hub = FakeHub()
    shelf = Podcasts(None, SearchOnly([]), hub, report=lambda person, body: told.append((person, body)))
    shelf.playing = {
        "id": "pd:ep-1",
        "podcast": "pdp:x",
        "title": "Uno",
        "seconds": 1000,
        "player": "media_player.homepods_salon",
        "_person": ANA,
        "_content": None,
        "_seen": False,
        "at": 0,
    }
    hub.states["media_player.homepods_salon"] = {"s": "playing", "a": {"media_position": 300, "media_content_id": "u"}}

    async def stop_later():
        import asyncio

        while not told:
            await asyncio.sleep(0.005)
        hub.states["media_player.homepods_salon"] = {"s": "idle", "a": {}}

    import asyncio

    await asyncio.gather(shelf._follow(0), stop_later())
    assert told[0][0] == ANA and told[0][1]["id"] == "pd:ep-1" and told[0][1]["at"] >= 300
    assert told[-1][1]["ended"] is False and shelf.playing is None


# -- the demo, the routes --------------------------------------------------------------------------------


@pytest.fixture
async def world(aiohttp_client):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB, language="es")
    shelf = podcasts_mod.create(hub, None)
    podcasts_mod.setup(app, shelf, hub)
    return await aiohttp_client(app), shelf


async def test_the_demo_house_finds_follows_lists_and_plays_without_network(world):
    client, shelf = world
    assert isinstance(shelf.podimo, DemoPodimo)
    assert (await client.get("/api/podcasts", headers={"Origin": "http://evil.example"})).status == 403
    got = await (await client.get("/api/podcasts", headers=origin(client))).json()
    assert got["ok"] and got["account"] and got["demo"] and got["me"] == ANA
    seen = [p["id"] for p in got["podcasts"]]
    assert "pdp:demo-cienciaencasa" in seen and "pdp:demo-elultimodirecto" not in seen  # Leo's own
    hits = await (await client.get("/api/podcasts/search?q=historia", headers=origin(client))).json()
    first = hits["podcasts"][0]
    saved = await (await client.post("/api/podcasts/follow", json={"id": first["id"]}, headers=origin(client))).json()
    assert first["id"] == "pdp:demo-historiasdeagua" and first["id"] in [p["id"] for p in saved["podcasts"]]
    feed = await (await client.get("/api/podcasts/feed", headers=origin(client))).json()
    assert feed["items"] and first["id"] in {item["podcast"] for item in feed["items"]}
    assert "pdp:demo-elultimodirecto" not in {item["podcast"] for item in feed["items"]}
    listed = await (await client.get(f"/api/podcasts/{first['id']}/episodes?offset=0", headers=origin(client))).json()
    assert listed["items"] and listed["podcast"]["title"] == first["title"]
    more = await (
        await client.get(f"/api/podcasts/{first['id']}/episodes?offset={listed['next']}", headers=origin(client))
    ).json()
    assert more["items"][0]["id"] not in {item["id"] for item in listed["items"]}
    item = feed["items"][0]["id"]
    here = await (
        await client.post("/api/podcasts/play", json={"id": item, "where": "here"}, headers=origin(client))
    ).json()
    assert here["demo"] and here["url"] is None  # the demo plays nothing
    there = await client.post(
        "/api/podcasts/play", json={"id": item, "where": "speakers", "at": 60}, headers=origin(client)
    )
    assert (await there.json())["playing"]["name"] == "HomePods Salón"
    stopped = await client.post("/api/podcasts/speaker", json={"action": "stop"}, headers=origin(client))
    assert (await stopped.json())["playing"] is None
    gone = await client.delete(f"/api/podcasts/{first['id']}", headers=origin(client))
    assert first["id"] not in [p["id"] for p in (await gone.json())["podcasts"]]
    missing = await client.get("/api/podcasts/pdp:nope/episodes", headers=origin(client))
    assert missing.status == 404


def playback(url=HLS, duration=1834):
    return {
        "data": {"playbackByPodcastEpisode": {"duration": duration, "track": {"__typename": "MediaTrack", "url": url}}}
    }


async def test_a_list_without_addresses_is_not_premium_and_each_episode_asks_its_playback(tmp_path):
    def respond(url, body, headers):
        if "tokenWithCredentials" in body["query"]:
            return (200, token("t")) if url == WEBSITE else (403, {})
        if "playbackByPodcastEpisode" in body["query"]:
            assert body["variables"] == {"podcastId": PODCAST, "episodeId": "ep-1"}
            return 200, playback()
        return 200, page(0, 3, url=None)

    podimo, session = client(tmp_path, respond)
    _, found = await podimo.page(PODCAST)
    assert found and not any(one["premium"] for one in found) and not any(one["_audio"] for one in found)
    item = await podimo.audio(PODCAST, "ep-1", 0)
    assert item["_audio"] == HLS and item["seconds"] == 1834 and item["title"] == "Capítulo 1"
    url, _, headers = session.sent[-1]
    assert url == WEBSITE and headers["authorization"] == "t" and headers["user-os"] == "web"
    asked = len(session.sent)
    await podimo.audio(PODCAST, "ep-1", 0)  # kept until it runs out
    assert len(session.sent) == asked


async def test_a_playback_without_a_public_https_address_is_premium(tmp_path, caplog):
    def respond(url, body, headers):
        if "tokenWithCredentials" in body["query"]:
            return 200, token("t")
        if "playbackByPodcastEpisode" in body["query"]:
            return 200, playback(url="https://192.168.1.9/a.mp3?sig=secret")
        return 200, page(0, 3, url=None)

    podimo, _ = client(tmp_path, respond)
    caplog.set_level("INFO", logger="atalaya")
    with pytest.raises(PodimoError, match="premium"):
        await podimo.audio(PODCAST, "ep-1", 0)
    told = " ".join(r.getMessage() for r in caplog.records)
    assert "https://192.168.1.9/a.mp3…" in told and "secret" not in told


def test_playback_addresses_may_be_the_publishers_but_only_public_https():
    from atalaya_server.podimo import stream_url

    ser = "https://sdmedia.playser.cadenaser.com/playser/a/b.mp3?x=1"
    assert stream_url(ser) == ser and stream_url(HLS) == HLS
    for bad in (
        "http://sdmedia.playser.cadenaser.com/a.mp3",
        "https://10.0.0.2/a.mp3",
        "https://nas.local/a.mp3",
        "https://u:p@cdn.example.com/a.mp3",
        "https://cdn.example.com:8443/a.mp3",
        "https://localhost/a",
        None,
    ):
        assert stream_url(bad) is None


def test_the_shape_of_an_address_keeps_its_host_and_drops_its_signature():
    from atalaya_server.podimo import _shape

    assert _shape({"url": HLS}) == "https://media-cdn-episodes.podimo.com/hls…"
    assert _shape(None) == "no-field" and _shape({"url": None}) == "no-url"


async def test_the_speaker_moves_goes_to_a_moment_and_sets_any_speakers_volume(tmp_path):
    def respond(url, body, headers):
        return (200, token("t")) if "tokenWith" in body["query"] else (200, page(0, 3))

    podimo, _ = client(tmp_path, respond)
    hub = FakeHub()
    shelf = Podcasts(None, podimo, hub, player="media_player.homepods_salon")
    shelf._known["pdp:" + PODCAST] = (time.monotonic() + 60, found(PODCAST, "Gente Muerta"))
    await shelf.episodes("pdp:" + PODCAST, ANA)
    await shelf.play(ANA, {"id": "pd:ep-1", "where": "speakers", "at": 120})
    hub.calls.clear()
    moved = await shelf.play(
        ANA, {"id": "pd:ep-1", "where": "speakers", "at": 300, "player": "media_player.dormitorio"}
    )
    assert moved["playing"]["player"] == "media_player.dormitorio"
    assert ("media_player", "media_stop", {"entity_id": ["media_player.homepods_salon"]}, {}) in hub.calls
    hub.states["media_player.dormitorio"] = {"s": "playing", "a": {"media_position": 310, "volume_level": 0.2}}
    assert shelf.playing_now()["at"] == 310 and shelf.playing_now()["volume"] == 0.2
    assert shelf.speakers()["speakers"][1]["ours"] and shelf.speakers()["speakers"][1]["now"] is None
    hub.calls.clear()
    skipped = await shelf.control("skip", {"seconds": 30})
    assert hub.calls == [
        ("media_player", "media_seek", {"entity_id": ["media_player.dormitorio"]}, {"seek_position": 340})
    ]
    assert skipped["playing"]["at"] == 340
    await shelf.control("seek", {"at": 5000})  # past the end: its last second
    assert hub.calls[-1][3]["seek_position"] == 1800
    await shelf.control("volume", {"level": 0.555})
    assert hub.calls[-1] == (
        "media_player",
        "volume_set",
        {"entity_id": ["media_player.dormitorio"]},
        {"volume_level": 0.56},
    )
    await shelf.control("volume", {"level": 2, "player": "media_player.homepods_salon"})
    assert hub.calls[-1][2:] == ({"entity_id": ["media_player.homepods_salon"]}, {"volume_level": 1.0})
    for bad in ({"level": 0.5, "player": "media_player.tv"}, {"level": 0.5, "player": "media_player.mac"}):
        with pytest.raises(PodimoError, match="no_speaker"):
            await shelf.control("volume", bad)
    with pytest.raises(PodimoError, match="invalid_action"):
        await shelf.control("skip", {"seconds": "lots"})
    await shelf.close()


async def test_a_party_guest_listens_on_their_phone_but_never_takes_the_speakers(world):
    client, shelf = world

    async def guest(_address):
        return Viewer(guest=True)

    shelf.hub.identify = guest
    assert shelf.seen_by(Viewer(guest=True))["speakers"] == []
    seen = await (await client.get("/api/podcasts", headers=origin(client))).json()
    assert seen["speakers"] == [] and seen["playing"] is None
    listed = await (await client.get("/api/podcasts/speakers", headers=origin(client))).json()
    assert listed["speakers"] == []
    feed = await (await client.get("/api/podcasts/feed", headers=origin(client))).json()
    item = feed["items"][0]
    there = await client.post(
        "/api/podcasts/play", json={"id": item["id"], "where": "speakers"}, headers=origin(client)
    )
    assert there.status == 403 and (await there.json())["error"] == "guest"
    volume = await client.post("/api/podcasts/speaker", json={"action": "volume", "level": 1}, headers=origin(client))
    assert volume.status == 403
    here = await client.post("/api/podcasts/play", json={"id": item["id"], "where": "here"}, headers=origin(client))
    assert here.status == 200


async def test_the_demo_speakers_answer_the_picker_and_follow_what_plays(world):
    client, shelf = world
    listed = await (await client.get("/api/podcasts/speakers", headers=origin(client))).json()
    kinds = {one["id"]: one["kind"] for one in listed["speakers"]}
    assert listed["speaker"] == "media_player.homepods_salon" and kinds["media_player.homepods_salon"] == "group"
    assert any(not one["available"] for one in listed["speakers"]) and any(one["now"] for one in listed["speakers"])
    feed = await (await client.get("/api/podcasts/feed", headers=origin(client))).json()
    item = feed["items"][0]
    await client.post(
        "/api/podcasts/play",
        json={"id": item["id"], "where": "speakers", "at": 42, "podcast": item["podcast"]},
        headers=origin(client),
    )
    shelf.clock = lambda: shelf.playing["_since"] + 10
    now = (await (await client.get("/api/podcasts/speakers", headers=origin(client))).json())["playing"]
    assert now["at"] == 52 and now["player"] == "media_player.homepods_salon"
    skipped = await (
        await client.post("/api/podcasts/speaker", json={"action": "skip", "seconds": -15}, headers=origin(client))
    ).json()
    assert skipped["playing"]["at"] == 37
    paused = await (await client.post("/api/podcasts/speaker", json={"action": "pause"}, headers=origin(client))).json()
    assert paused["playing"]["paused"] is True
    await client.post("/api/podcasts/speaker", json={"action": "volume", "level": 0.6}, headers=origin(client))
    listed = await (await client.get("/api/podcasts/speakers", headers=origin(client))).json()
    group = next(one for one in listed["speakers"] if one["id"] == "media_player.homepods_salon")
    assert group["volume"] == 0.6 and group["ours"] and group["state"] == "paused"


def test_what_kind_each_speaker_is():
    from atalaya_server.podcasts import speaker_kind

    lg = speaker_kind("media_player.lg_webos_tv_oled77g54lw", "OLED77G54LW.DEUQLJP", {}, "[LG] webOS TV OLED77G54LW")
    assert lg == "tv"
    assert speaker_kind("media_player.homepods_salon", "Sync Group Player", {"mass_player_type": "group"}) == "group"
    assert speaker_kind("media_player.salon", "HomePod Mini", {}, "Salón") == "speaker"
    assert speaker_kind("media_player.mac", "MacBook Pro (MacBookPro18,1)", {}, "Aitor's MacBook") == "computer"


async def test_an_empty_music_assistant_group_says_so_until_it_has_speakers(tmp_path):
    def respond(url, body, headers):
        return (200, token("t")) if "tokenWith" in body["query"] else (200, page(0, 3))

    class EmptyGroup(FakeHub):
        async def call_service(self, domain, service, target, data):
            if domain == "music_assistant":
                raise HubError("An empty group cannot play media, consider adding members first")
            await super().call_service(domain, service, target, data)

    podimo, _ = client(tmp_path, respond)
    hub = EmptyGroup()
    shelf = Podcasts(None, podimo, hub, player="media_player.homepods_salon")
    shelf._known["pdp:" + PODCAST] = (time.monotonic() + 60, found(PODCAST, "Gente Muerta"))
    await shelf.episodes("pdp:" + PODCAST, ANA)
    with pytest.raises(PodimoError, match="empty_group"):
        await shelf.play(ANA, {"id": "pd:ep-1", "where": "speakers"})
    assert hub.calls == []  # not handed to the player's own play_media either
    group = next(one for one in shelf.speakers()["speakers"] if one["id"] == "media_player.homepods_salon")
    assert group["state"] == "empty" and not group["available"]
    hub.states["media_player.homepods_salon"]["a"]["group_members"] = ["media_player.salon", "media_player.salon_3"]
    assert next(one for one in shelf.speakers()["speakers"] if one["id"] == "media_player.homepods_salon")["available"]
