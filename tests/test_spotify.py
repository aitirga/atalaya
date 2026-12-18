"""Spotify API, room selection and playout without contacting Spotify or switching on any speakers."""

import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import pytest
from atalaya_server import spotify_ai
from atalaya_server.guests import Guests
from atalaya_server.hub import Hub, HubError, HubTimeout
from atalaya_server.spotify import DEMO, Music, best_match, living_room, spotify_track
from atalaya_server.spotify_api import API, LIKED, SCOPES, MusicError, SpotifyAPI, image_of

PLAYER = "media_player.homepods_salon"
LEFT, RIGHT = "media_player.salon", "media_player.salon_3"


class House(Hub):
    mode = "direct"

    def __init__(self):
        super().__init__()
        self.entities = {
            PLAYER: {"platform": "music_assistant", "entry": "ma"},
            LEFT: {"platform": "music_assistant", "entry": "ma", "name": "HomePod izquierdo"},
            RIGHT: {"platform": "music_assistant", "entry": "ma", "name": "HomePod derecho"},
            "media_player.homepod_salon": {"platform": "apple_tv", "entry": "apple"},
            "media_player.homepod_bedroom": {"platform": "music_assistant", "entry": "ma"},
        }
        self.calls = []
        self.queue = {}
        self.fail = False
        self.slow = False

    async def _call_service(self, domain, service, target, data):
        if self.fail:
            raise HubError("offline")
        self.calls.append((domain, service, target, data))
        if self.slow:
            raise HubTimeout("call_service timed out")

    async def ask(self, type_, **fields):
        assert type_ == "call_service" and fields["return_response"]
        if fields["service"] == "search":
            assert fields["service_data"]["config_entry_id"] == "ma"
            return {"response": {"tracks": [*DEMO, {"uri": "file://private"}]}}
        assert fields["service"] == "get_queue" and fields["service_data"]["entity_id"] == PLAYER
        return {"response": {PLAYER: self.queue}}


def test_only_select_unambiguous_music_assistant_homepods():
    hub = House()
    assert living_room(hub, "") == PLAYER
    assert not living_room(hub, "media_player.homepod_salon")
    hub.entities[PLAYER + "_2"] = hub.entities[PLAYER]
    assert not living_room(hub, "")
    assert living_room(hub, PLAYER) == PLAYER


def test_songs_from_music_assistant_and_spotify_pictures_only():
    song = spotify_track(
        {
            "uri": "spotify--LWUyNM7b://track/6V4ntlX6608rd3Ec5SpVhj",
            "name": "Berghain",
            "artists": [{"name": "ROSALÍA"}, {"name": "Björk"}],
            "image": "https://i.scdn.co/image/ab67616d0000b27308256748d3e6c3ed016cab16",
            "album": {"name": "LUX"},
            "duration": 200,
        }
    )
    assert song == {
        "uri": "spotify://track/6V4ntlX6608rd3Ec5SpVhj",
        "name": "Berghain",
        "artist": "ROSALÍA, Björk",
        "album": "LUX",
        "image": "https://i.scdn.co/image/ab67616d0000b27308256748d3e6c3ed016cab16",
        "ms": 200_000,
    }
    assert not spotify_track({"uri": "spotify--x://album/6V4ntlX6608rd3Ec5SpVhj"})
    assert image_of("https://evil.example/i.scdn.co/a.png") == ""
    assert image_of(
        [{"url": "https://i.scdn.co/big", "width": 640}, {"url": "https://i.scdn.co/mid", "width": 300}]
    ) == ("https://i.scdn.co/mid")
    candidates = [
        {"name": "Dreams - 2004 Remaster", "artist": "Fleetwood Mac"},
        {"name": "Dreams", "artist": "The Cranberries"},
    ]
    assert best_match("Dreams", "The Cranberries", candidates) is candidates[1]
    assert best_match("Dreams", "fleetwood mac", candidates) is candidates[0]
    assert not best_match("Landslide", "Fleetwood Mac", candidates)


async def test_manual_requests_then_endless_mix(tmp_path):
    hub = House()
    path = tmp_path / "music.json"
    music = Music(hub, path)
    created = music.edit("create", {"name": "Cumple"})["created"]
    music.edit("select", {"list": created})
    results = (await music.search("song"))["tracks"]
    assert len(results) == len(DEMO)
    with pytest.raises(MusicError):
        music.edit("add", {"uri": "https://bad.example"})
    for result in results[:3]:
        music.edit("add", result)
    with pytest.raises(MusicError, match="dupe"):
        music.edit("add", results[0], guest=True)
    first, second, third = music.pending
    music.edit("down", {"track": first["id"]})
    music.edit("remove", {"track": third["id"]})
    music = Music(hub, path)
    assert music.playlist["name"] == "Cumple" and music.pending == [second, first]
    hub.fail = True
    with pytest.raises(HubError):
        await music.advance()
    assert music.pending == [second, first]
    hub.fail = False
    await music.advance()
    assert music.current == second
    assert hub.calls[-1][:3] == ("music_assistant", "play_media", {"entity_id": [PLAYER]})
    assert hub.calls[-1][-1]["media_id"] == second["uri"]
    with pytest.raises(MusicError):
        music.edit("up", {"track": first["id"] + "stale"})
    with pytest.raises(MusicError, match="changed"):
        music.edit("remove", {"track": second["id"]})  # it already played
    with pytest.raises(MusicError, match="stop"):
        music.edit("delete", {"list": created})
    for track in (first, None):
        hub.states[PLAYER] = {"s": "playing"}
        await music.tick()
        hub.states[PLAYER] = {"s": "idle"}
        await music.tick()
        assert music.current == track
    assert hub.calls[-1][-1]["radio_mode"] and hub.calls[-1][-1]["media_id"] == first["uri"]
    hub.states[PLAYER] = {"s": "playing"}
    hub.queue = {"current_item": {"media_item": DEMO[3]}, "next_item": {"media_item": DEMO[4]}}
    await music.tick()
    assert music.snapshot(False, True)["next"]["name"] == DEMO[4]["name"]
    music.edit("add", (await music.search("more"))["tracks"][2])
    assert not music.snapshot(False, True)["next"]
    hub.queue["current_item"] = hub.queue["next_item"]
    await music.tick()
    assert not music.radio and music.current["uri"] == third["uri"]
    await music.stop()
    assert hub.calls[-1][1] == "media_stop" and not music.player
    music.edit("replay", {})
    assert len(music.pending) == 3


async def test_house_lists_play_and_volume(tmp_path):
    hub = House()
    music = Music(hub, tmp_path / "music.json")
    songs = (await music.search("x"))["tracks"]
    made = music.edit(
        "create",
        {
            "name": "Cena",
            "note": "  algo   tranquilo ",
            "hue": 400,
            "tracks": [s["uri"] for s in songs[:4]],
            "source": "ai",
        },
    )
    key = made["created"]
    assert music.active == "home"  # making a list does not change the one in use
    card = music.summary(key)
    assert card["count"] == 4 and card["hue"] == 40 and card["note"] == "algo tranquilo" and card["source"] == "ai"
    assert music.edit("create", {"name": "cena"}) and any(p["name"] == "cena 2" for p in music.lists.values())
    # The house adds to the list it names; a guest's song always goes to the list in use.
    assert music.edit("add_many", {"list": key, "uris": [s["uri"] for s in songs[3:6]]})["added"] == 2
    music.edit("add", {"uri": songs[7]["uri"], "list": key}, guest=True)
    assert [s["uri"] for s in music.lists["home"]["tracks"]] == [songs[7]["uri"]]
    music.edit("update", {"list": key, "name": "Cena del sábado", "hue": 200})
    assert music.lists[key]["name"] == "Cena del sábado" and music.summary(key)["hue"] == 200
    # Playing a list makes it the one in use and starts from its first song, or from the one asked.
    await music.play(key)
    assert music.active == key and music.current["uri"] == songs[0]["uri"] and music.playlist["cursor"] == 1
    third = music.lists[key]["tracks"][2]
    await music.play(key, third["id"])
    assert music.current["id"] == third["id"] and len(music.pending) == 3
    with pytest.raises(MusicError, match="stop"):
        music.edit("delete", {"list": key})
    music.edit("delete", {"list": "home"})
    assert "home" not in music.lists
    # The volume of the group, and of each HomePod in it.
    hub.states[PLAYER] = {"s": "playing", "a": {"volume_level": 0.3, "group_members": [LEFT, RIGHT]}}
    hub.states[LEFT] = {"s": "playing", "a": {"volume_level": 0.3}}
    hub.states[RIGHT] = {"s": "playing", "a": {"volume_level": 0.25}}
    volume = music.snapshot(True, False)["volume"]
    assert volume["level"] == 0.3 and [s["name"] for s in volume["speakers"]] == [
        "HomePod izquierdo",
        "HomePod derecho",
    ]
    assert "volume" not in music.snapshot(False, False) and "lists" not in music.snapshot(False, True)
    await music.set_volume(1.4)
    await music.set_volume(0.123, RIGHT)
    assert hub.calls[-2:] == [
        ("media_player", "volume_set", {"entity_id": [PLAYER]}, {"volume_level": 1.0}),
        ("media_player", "volume_set", {"entity_id": [RIGHT]}, {"volume_level": 0.12}),
    ]
    with pytest.raises(MusicError):
        await music.set_volume(0.5, "media_player.homepod_bedroom")
    stored = Music(hub, tmp_path / "music.json")
    assert stored.lists[key]["name"] == "Cena del sábado" and songs[5]["uri"] in stored.catalog


class Assistant:
    enabled = True
    model = "main"

    def __init__(self, songs):
        self.songs = songs
        self.asked = []

    async def structured(self, instructions, text, schema, **options):
        self.asked.append((instructions, text, options))
        return {"name": "Domingo  lento", "note": "Para leer.", "hue": 210, "songs": self.songs}


async def test_assistant_composes_only_songs_spotify_has(tmp_path):
    music = Music(House(), tmp_path / "music.json")
    ideas = [
        {"title": "So What", "artist": "Miles Davis"},
        {"title": "Una canción que no existe", "artist": "Nadie"},
        {"title": "Dreams", "artist": "Fleetwood Mac"},
        {"title": "So What", "artist": "Miles Davis"},
    ]
    assistant = Assistant(ideas)
    draft = await spotify_ai.compose(music, assistant, prompt="jazz para un domingo", count=5, lang="es")
    assert [s["name"] for s in draft["tracks"]] == ["So What", "Dreams"]
    assert draft["name"] == "Domingo lento" and draft["hue"] == 210 and draft["missing"] == 2
    assert "Spanish" in assistant.asked[0][0] and assistant.asked[0][2]["model"] == "main"
    key = music.edit("create", {"name": draft["name"], "tracks": [s["uri"] for s in draft["tracks"]]})["created"]
    # More for a list: none of the songs it already has.
    with pytest.raises(MusicError, match="nothing"):
        await spotify_ai.compose(music, assistant, prompt="", count=5, lang="en", mode="more", base=music.detail(key))
    assistant.songs = [*ideas, {"title": "Blue in Green", "artist": "Miles Davis"}]
    more = await spotify_ai.compose(
        music, assistant, prompt="", count=5, lang="en", mode="more", base=music.detail(key)
    )
    assert [s["name"] for s in more["tracks"]] == ["Blue in Green"] and "Dreams" in assistant.asked[-1][1]
    with pytest.raises(MusicError, match="ai"):
        await spotify_ai.compose(music, None, prompt="algo", count=5, lang="es")


async def test_demo_composes_imports_and_browses_without_spotify(tmp_path):
    hub = House()
    hub.mode = "demo"
    music = Music(hub, None)
    draft = await spotify_ai.compose(music, None, prompt="cena tranquila con jazz", count=6, lang="es")
    assert len(draft["tracks"]) == 6 and draft["tracks"][0]["artist"] == "Miles Davis"
    changed = await spotify_ai.compose(music, None, prompt="más fiesta", count=6, lang="es", mode="refine", base=draft)
    assert changed["prompt"] == "cena tranquila con jazz; más fiesta"
    found = await music.search("daft", ("track", "artist", "album", "playlist"))
    assert found["artists"][0]["name"] == "Daft Punk" and len(found["albums"]) == 2
    album = await music.browse(found["albums"][0]["uri"])
    assert album["type"] == "album" and [s["name"] for s in album["tracks"]][:2] == ["One More Time", "Digital Love"]
    artist = await music.browse(found["artists"][0]["uri"])
    assert len(artist["albums"]) == 2
    shelf = await music.library()
    assert shelf[0]["uri"] == LIKED and not any(item["imported"] for item in shelf)
    key = music.adopt(await music.browse(shelf[1]["uri"]), "")
    assert music.lists[key]["name"] == "Viernes en casa" and music.summary(key)["source"] == "spotify"
    assert music.adopt(await music.browse(shelf[1]["uri"]), "") == key  # brought again: refreshed, not doubled
    assert (await music.library())[1]["imported"] == key


async def test_pkce_refresh_search_import_and_private_export(tmp_path, monkeypatch):
    music = Music(House(), tmp_path / "music.json")
    api = music.api
    redirect = "https://house.example/spotify/callback"
    url = api.begin("a" * 32, redirect)
    params = parse_qs(urlsplit(url).query)
    assert params["scope"] == [" ".join(SCOPES)]
    assert params["redirect_uri"] == [redirect]
    assert "code_verifier" not in params
    calls = []
    track = {
        "id": "a" * 22,
        "name": "Despechá",
        "artists": [{"name": "Rosalía"}],
        "album": {"name": "MOTOMAMI", "images": [{"url": "https://i.scdn.co/image/m", "width": 300}]},
        "duration_ms": 157_000,
        "private": "x",
    }

    async def exchange(method, url, **kwargs):
        calls.append((method, url, kwargs))
        if url.endswith("/api/token"):
            fields = kwargs["data"]
            assert "client_secret" not in fields
            if fields["grant_type"] == "refresh_token":
                assert fields["refresh_token"] == "refresh"
                return {"access_token": "renewed", "expires_in": 3600}
            digest = hashlib.sha256(fields["code_verifier"].encode()).digest()
            assert params["code_challenge"] == [base64.urlsafe_b64encode(digest).decode().rstrip("=")]
            return {"access_token": "short", "refresh_token": "refresh", "expires_in": 5, "scope": " ".join(SCOPES)}
        assert kwargs["headers"]["Authorization"] == "Bearer renewed"
        if url == API + "/search":
            assert kwargs["params"] == {"q": "Rosalía", "type": "track", "limit": "10"}
            return {"tracks": {"items": [track, None]}}
        if url == API + "/me/playlists" and method == "GET":
            return {
                "items": [
                    {
                        "id": "p" * 22,
                        "name": "Mía",
                        "images": [],
                        "items": {"total": 1},
                        "owner": {"display_name": "Gere"},
                    }
                ]
            }
        if url == API + "/me/tracks":
            return {"items": [], "total": 0}
        if url == API + "/playlists/" + "p" * 22:
            return {"id": "p" * 22, "name": "Mía", "images": [{"url": "https://mosaic.scdn.co/640/x"}]}
        if url == API + "/playlists/" + "p" * 22 + "/items":
            return {"items": [{"item": track}, {"item": {"type": "episode", "id": "e" * 22}}], "next": None}
        if url == API + "/me/playlists":
            assert kwargs["json"] == {"name": "Mía", "public": False}
            return {"id": "copy"}
        assert url == API + "/playlists/copy/items"
        assert kwargs["json"]["uris"] == ["spotify:track:" + "a" * 22]
        return {}

    monkeypatch.setattr(api, "_request", exchange)
    with pytest.raises(MusicError):
        await api.finish("invalid", "code")
    assert not calls
    await api.finish(params["state"][0], "code")
    with pytest.raises(MusicError):
        await api.finish(params["state"][0], "code")
    results = (await music.search("Rosalía"))["tracks"]
    assert results == [
        {
            "uri": "spotify://track/" + "a" * 22,
            "name": "Despechá",
            "artist": "Rosalía",
            "album": "MOTOMAMI",
            "image": "https://i.scdn.co/image/m",
            "ms": 157_000,
        }
    ]
    assert api.reads and (await music.library())[0]["name"] == "Mía"
    key = music.adopt(await music.browse("spotify://playlist/" + "p" * 22), "")
    assert (
        music.lists[key]["tracks"][0]["name"] == "Despechá"
        and music.lists[key]["image"] == "https://mosaic.scdn.co/640/x"
    )
    assert await api.export(music.lists[key]) == "https://open.spotify.com/playlist/copy"
    assert SpotifyAPI_refresh(api.path) == "refresh"
    assert not api.path.stat().st_mode & 0o077
    await api.disconnect()
    assert not api.auth and not api.path.exists()


def SpotifyAPI_refresh(path):  # noqa: N802 - reads the stored link as a restart would
    return SpotifyAPI(path).auth["refresh_token"]


async def test_reprint_event_after_restart_and_revoke(tmp_path):
    path = tmp_path / "event.json"
    guests = Guests(path, lambda: 10)
    guests.create(5, 20, "home", "Atalaya")
    original = guests.describe("https://example.org")
    assert original["url"].startswith("https://example.org/evento#") and original["active"]
    assert Guests(path, lambda: 12).describe("https://example.org") == original
    assert not path.stat().st_mode & 0o077
    await guests.revoke()
    assert not Guests(path, lambda: 15).present()
    assert not Guests(path, lambda: 25).present()


async def test_a_restart_goes_on_with_what_was_playing(tmp_path):
    hub = House()
    path = tmp_path / "music.json"
    music = Music(hub, path)
    songs = (await music.search("x"))["tracks"]
    music.edit("add_many", {"uris": [s["uri"] for s in songs[:2]]})
    first, second = music.pending
    await music.play()
    playing = {
        "s": "playing",
        "a": {"app_id": "music_assistant", "media_content_id": "spotify--LWUyNM7b" + first["uri"][7:]},
    }
    hub.states[PLAYER] = playing

    # The app restarts while the first song plays: it is still the one playing, and the second follows it.
    music = Music(hub, path)
    assert not music.player and not music.snapshot(True, False)["on"]
    await music.tick()
    assert music.player == PLAYER and music.current == first and music.pending == [second]
    hub.states[PLAYER] = {"s": "idle", "a": {"app_id": "music_assistant"}}
    await music.tick()
    assert music.current == second and hub.calls[-1][-1]["media_id"] == second["uri"]

    # The same with the Endless Mix, which has to be stoppable from here.
    hub.states[PLAYER] = playing
    await music.tick()
    hub.states[PLAYER] = {"s": "idle", "a": {}}
    await music.tick()
    assert music.radio
    hub.queue = {"current_item": {"queue_item_id": "q1", "media_item": DEMO[5]}}
    hub.states[PLAYER] = {"s": "playing", "a": {"app_id": "music_assistant"}}
    music = Music(hub, path)
    await music.tick()
    assert music.radio and music.current["uri"] == DEMO[5]["uri"]
    await music.stop()
    assert hub.calls[-1][1] == "media_stop" and not Music(hub, path).resumable

    # Nothing is taken over when the speakers play something else, are silent, or the music was stopped.
    for state in (
        {"s": "playing", "a": {"app_id": "music_assistant", "media_content_id": "spotify--x" + second["uri"][7:]}},
        {"s": "playing", "a": {"app_id": "com.apple.tvairplayd"}},
        {"s": "idle", "a": {"app_id": "music_assistant"}},
    ):
        music.edit("replay", {})
        await music.play()
        hub.states[PLAYER] = state
        music = Music(hub, path)
        assert music.resumable and music.playlist["cursor"] == 1
        await music.tick()
        assert not music.player and not music.resumable and not Music(hub, path).resumable

    # A house that is not connected yet is waited for, but not for ever.
    await music.play()
    del hub.states[PLAYER]
    music = Music(hub, path)
    await music.tick()
    assert music.resumable and Music(hub, path).resumable
    music.born -= 600
    await music.tick()
    assert not music.resumable and not Music(hub, path).resumable


def test_the_party_qr_knows_its_list_by_id(tmp_path):
    guests = Guests(tmp_path / "event.json", lambda: 100)
    guests.create(50, 200, "abc", "Cena")
    assert guests.describe("https://casa.example")["id"] == "abc"


async def test_a_mix_that_music_assistant_is_slow_to_start_is_waited_for(tmp_path):
    hub = House()
    music = Music(hub, tmp_path / "music.json")
    song = (await music.search("x"))["tracks"][0]
    music.edit("add", {"uri": song["uri"]})
    await music.play()
    hub.states[PLAYER] = {"s": "playing"}
    await music.tick()
    # The list is over. Home Assistant gives up waiting for the Endless Mix, which starts a moment later.
    hub.slow = True
    hub.states[PLAYER] = {"s": "idle"}
    await music.tick()
    assert music.player == PLAYER and music.radio and not music.error and hub.calls[-1][-1]["radio_mode"]
    music.started -= 60  # longer than a song asked for in time is given
    await music.tick()
    assert music.snapshot(True, False)["on"]  # it can be stopped from here
    hub.states[PLAYER] = {"s": "playing"}
    hub.queue = {"current_item": {"queue_item_id": "q1", "media_item": DEMO[4]}}
    await music.tick()
    assert music.current["uri"] == DEMO[4]["uri"] and not music.error

    # One that never comes to sound is said to have failed, a little later.
    hub.slow = False
    await music.stop()
    hub.slow = True
    hub.states[PLAYER] = {"s": "idle"}
    await music.play()
    music.started -= 100
    await music.tick()
    assert not music.player and music.error == "playback"


async def test_trio_uses_one_queue_and_requires_the_music_assistant_bridge(tmp_path):
    hub = House()
    path = tmp_path / "music.json"
    music = Music(hub, path)
    group = "media_player.atalaya_trio"
    echo = "media_player.atalaya_echo_studio"
    hub.entities[group] = hub.entities[PLAYER]
    hub.states[group] = {"s": "idle", "a": {"mass_player_type": "group"}}
    hub.entities[echo] = {"platform": "alexa_devices", "entry": "alexa"}
    hub.states[echo] = {"s": "idle", "a": {}}
    assert music.target() == PLAYER
    with pytest.raises(MusicError):
        music.select_output(True)
    hub.entities[echo] = hub.entities[PLAYER]
    assert "trio" not in music.snapshot(False, True)
    assert music.snapshot(True, False)["trio"] == {"available": True, "selected": False}
    music.select_output(True)
    music = Music(hub, path)
    assert music.target() == group
    await music.play()
    with pytest.raises(MusicError, match="stop"):
        music.select_output(False)
    await music.set_volume(0.13)
    await music.stop()
    assert [(service, target["entity_id"]) for _, service, target, _ in hub.calls] == [
        ("play_media", [group]),
        ("volume_set", [group]),
        ("media_stop", [group]),
    ]
    hub.states[echo]["s"] = "unavailable"
    assert not music.target()
    with pytest.raises(MusicError, match="setup"):
        await music.play()
    music.select_output(False)
    assert music.target() == PLAYER
