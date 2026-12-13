"""Spotify API, room selection and playout without contacting Spotify or switching on any speakers."""

import base64
import hashlib
from urllib.parse import parse_qs, urlsplit

import pytest
from atalaya_server.guests import Guests
from atalaya_server.hub import Hub, HubError
from atalaya_server.spotify import DEMO, Music, living_room
from atalaya_server.spotify_api import API, MusicError, SpotifyAPI

PLAYER = "media_player.homepods_salon"


class House(Hub):
    mode = "direct"

    def __init__(self):
        super().__init__()
        self.entities = {
            PLAYER: {"platform": "music_assistant", "entry": "ma"},
            "media_player.homepod_salon": {"platform": "apple_tv", "entry": "apple"},
            "media_player.homepod_bedroom": {"platform": "music_assistant", "entry": "ma"},
        }
        self.calls = []
        self.queue = {}
        self.fail = False

    async def _call_service(self, domain, service, target, data):
        if self.fail:
            raise HubError("offline")
        self.calls.append((domain, service, target, data))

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


async def test_manual_requests_then_endless_mix(tmp_path):
    hub = House()
    path = tmp_path / "music.json"
    music = Music(hub, path)
    music.edit("create", {"name": "Cumple"})
    results = await music.search("song")
    assert len(results) == len(DEMO)
    with pytest.raises(MusicError):
        music.edit("add", {"uri": "https://bad.example"})
    for result in results[:3]:
        music.edit("add", result)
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
    with pytest.raises(MusicError):
        music.edit("select", {"list": "home"})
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
    music.edit("add", (await music.search("more"))[2])
    assert not music.snapshot(False, True)["next"]
    hub.queue["current_item"] = hub.queue["next_item"]
    await music.tick()
    assert not music.radio and music.current["uri"] == third["uri"]
    await music.stop()
    assert hub.calls[-1][1] == "media_stop" and not music.player
    music.edit("replay", {})
    assert len(music.pending) == 3


async def test_pkce_refresh_search_and_private_export(tmp_path, monkeypatch):
    music = Music(House(), tmp_path / "music.json")
    api = music.api
    redirect = "https://house.example/spotify/callback"
    url = api.begin("a" * 32, redirect)
    params = parse_qs(urlsplit(url).query)
    assert params["scope"] == ["playlist-modify-private"]
    assert params["redirect_uri"] == [redirect]
    assert "code_verifier" not in params
    calls = []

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
            return {"access_token": "short", "refresh_token": "refresh", "expires_in": 5}
        assert kwargs["headers"]["Authorization"] == "Bearer renewed"
        if url == API + "/search":
            assert kwargs["params"] == {"q": "Rosalía", "type": "track", "limit": "10"}
            return {
                "tracks": {
                    "items": [
                        {"id": "a" * 22, "name": "Despechá", "artists": [{"name": "Rosalía"}], "private": "x"},
                        None,
                    ]
                }
            }
        if url == API + "/me/playlists":
            assert kwargs["json"] == {"name": "Atalaya", "public": False}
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
    results = await music.search("Rosalía")
    assert results == [{"name": "Despechá", "artist": "Rosalía", "uri": "spotify://track/" + "a" * 22}]
    music.edit("add", results[0])
    assert await api.export(music.playlist) == "https://open.spotify.com/playlist/copy"
    assert SpotifyAPI(api.path).auth["refresh_token"] == "refresh"
    assert not api.path.stat().st_mode & 0o077
    await api.disconnect()
    assert not api.auth and not api.path.exists()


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
