"""One collaborative queue, backed by named playlists and Music Assistant's Spotify provider."""

from __future__ import annotations

import asyncio
import contextlib
import json
import re
import secrets
import time
from pathlib import Path
from typing import Any

from .hub import Hub, HubError, log
from .spotify_api import MusicError, SpotifyAPI

TRACK = re.compile(r"spotify://track/[A-Za-z0-9]{22}")
# A starting point for Endless Mix when the house has never picked a song.
DEFAULT_SEED = "spotify://playlist/37i9dQZF1DXcBWIGoYBM5M"
DEMO = [
    {"uri": f"spotify://track/{i:022d}", "name": name, "artist": artist}
    for i, (name, artist) in enumerate(
        [
            ("One More Time", "Daft Punk"),
            ("Despechá", "Rosalía"),
            ("Get Lucky", "Daft Punk"),
            ("La revolución sexual", "La Casa Azul"),
            ("Levitating", "Dua Lipa"),
            ("Blinding Lights", "The Weeknd"),
        ]
    )
]


def spotify_track(item: dict) -> dict | None:
    uri = item.get("uri", "")
    if not isinstance(uri, str) or not TRACK.fullmatch(uri):
        return None
    artist = ", ".join(a["name"] for a in item.get("artists") or [] if a.get("name"))
    return {"uri": uri, "name": str(item.get("name") or "")[:160], "artist": artist[:160]}


def living_room(hub: Hub, configured: str) -> str:
    """Only a Music Assistant speaker. Never fall back to a random player or a TV."""
    rooms = {a["id"]: a["name"] for a in hub.areas}
    candidates = []
    for key, info in hub.entities.items():
        if not key.startswith("media_player.") or info.get("platform") != "music_assistant" or not info.get("entry"):
            continue
        if configured:
            if key == configured:
                return key
            continue
        area = info.get("area")
        label = f"{key} {area} {rooms.get(area)} {info.get('name')} {info.get('device')} {info.get('model')}"
        label = label.lower().replace("_", " ")
        if "homepod" in label and re.search(r"\b(sal[oó]n|sala de estar|living room)\b", label):
            candidates.append(key)
    groups = [key for key in candidates if "homepods" in key]
    if len(groups) == 1:
        return groups[0]
    return candidates[0] if len(candidates) == 1 else ""


class Music:
    def __init__(self, hub: Hub, path: Path | None, player: str = "") -> None:
        self.hub = hub
        self.demo = hub.mode == "demo"
        self.path = path
        self.api = SpotifyAPI(path.with_name("spotify-account.json") if path else None)
        self.configured = player
        self.lock = asyncio.Lock()
        self.catalog: dict[str, dict] = {}
        self.active = "home"
        self.lists = {"home": {"name": "Atalaya", "tracks": [], "cursor": 0}}
        if path and path.exists():
            stored = json.loads(path.read_text())
            self.active, self.lists = stored["active"], stored["lists"]
        self.player = ""
        self.current: dict | None = None
        self.suggestion: dict | None = None
        self.radio = False
        self.radio_item = ""
        self.started = 0.0
        self.seen_playing = False
        self.error = ""

    @property
    def playlist(self) -> dict:
        return self.lists[self.active]

    @property
    def pending(self) -> list:
        return self.playlist["tracks"][self.playlist["cursor"] :]

    def save(self) -> None:
        if self.path:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"active": self.active, "lists": self.lists}))
            tmp.replace(self.path)

    def target(self) -> str:
        return "demo" if self.demo else living_room(self.hub, self.configured)

    def snapshot(self, moderator: bool, guest: bool) -> dict:
        response = {
            "id": self.active,
            "name": self.playlist["name"],
            "queue": self.pending,
            "current": self.current,
            "next": self.suggestion if not self.pending else None,
            "radio": self.radio,
            "on": bool(self.player),
            "ready": bool(self.target()),
            "moderator": moderator,
            "error": self.error,
            "demo": self.demo,
        }
        if not guest:
            response["connected"] = bool(self.api.auth)
            response["lists"] = {key: value["name"] for key, value in self.lists.items()}
            response["played"] = self.playlist["cursor"]
        return response

    async def _query(self, service: str, **data: Any) -> dict:
        result = await self.hub.ask(
            "call_service", domain="music_assistant", service=service, service_data=data, return_response=True
        )
        return (result or {}).get("response") or {}

    async def search(self, query: str) -> list[dict]:
        if not 1 <= len(query) <= 100:
            raise MusicError("query")
        if self.api.auth:
            tracks = [t for item in await self.api.search(query) if (t := spotify_track(item))]
        elif self.demo:
            tracks = [t for t in DEMO if query.casefold() in f"{t['name']} {t['artist']}".casefold()]
        else:
            player = self.target()
            if not player:
                raise MusicError("setup")
            result = await self._query(
                "search", config_entry_id=self.hub.entities[player]["entry"], name=query, media_type=["track"], limit=20
            )
            tracks = [t for item in result.get("tracks", []) if (t := spotify_track(item))]
        for track in tracks:
            self.catalog[track["uri"]] = track
        while len(self.catalog) > 2000:
            del self.catalog[next(iter(self.catalog))]
        return tracks

    def edit(self, action: str, body: dict) -> None:
        playlist = self.playlist
        tracks = playlist["tracks"]
        if action == "add":
            item = self.catalog.get(str(body.get("uri")))
            if not item:
                raise MusicError("again")
            if len(tracks) >= 500:
                raise MusicError("full")
            tracks.append({**item, "id": secrets.token_hex(8)})
        elif action in ("up", "down", "remove"):
            index = next((i for i, t in enumerate(tracks) if t["id"] == body.get("track")), -1)
            if index < playlist["cursor"]:
                raise MusicError("changed")
            if action == "remove":
                tracks.pop(index)
            else:
                new = index + (1 if action == "down" else -1)
                if playlist["cursor"] <= new < len(tracks):
                    tracks.insert(new, tracks.pop(index))
        elif action in ("create", "select", "replay"):
            if self.player:
                raise MusicError("stop")
            if action == "create":
                name = " ".join(str(body.get("name") or "").split())
                if not 1 <= len(name) <= 48 or name in [p["name"] for p in self.lists.values()]:
                    raise MusicError("name")
                if len(self.lists) >= 100:
                    raise MusicError("full")
                self.active = secrets.token_hex(8)
                self.lists[self.active] = {"name": name, "tracks": [], "cursor": 0}
            elif action == "select":
                key = str(body.get("list"))
                if key not in self.lists:
                    raise MusicError("changed")
                self.active = key
            else:
                playlist["cursor"] = 0
            self.error = ""
        else:
            raise MusicError("changed")
        self.save()

    def reset(self, error: str = "") -> None:
        self.player = ""
        self.current = self.suggestion = None
        self.radio = False
        self.error = error

    async def stop(self) -> None:
        if self.player and not self.demo:
            await self.hub.call_service("media_player", "media_stop", {"entity_id": [self.player]}, {})
        self.reset()

    async def skip(self) -> None:
        if self.radio and not self.demo and not self.pending:
            await self.hub.call_service("media_player", "media_next_track", {"entity_id": [self.player]}, {})
        else:
            await self.advance()

    async def advance(self) -> None:
        """Consume a request only after HA accepts it. Otherwise start Spotify's Endless Mix."""
        player = self.player or self.target()
        if not player:
            raise MusicError("setup")
        track = self.pending[0] if self.pending else None
        last = self.playlist["tracks"][-1] if self.playlist["tracks"] else None
        uri = (track or last or {}).get("uri", DEFAULT_SEED)
        if not self.demo:
            await self.hub.call_service(
                "music_assistant",
                "play_media",
                {"entity_id": [player]},
                {
                    "media_id": uri,
                    "enqueue": "replace",
                    "radio_mode": track is None,
                    "shuffle": False,
                },
            )
        self.player = player
        self.radio_item = ""
        self.radio = track is None
        previous = self.current
        self.current, self.suggestion = track, None
        self.started, self.seen_playing, self.error = time.monotonic(), False, ""
        if track:
            self.playlist["cursor"] += 1
            self.save()
        elif self.demo:
            index = next((i + 1 for i, t in enumerate(DEMO) if t["uri"] == (previous or last or {}).get("uri")), 0)
            self.current, self.suggestion = DEMO[index % len(DEMO)], DEMO[(index + 1) % len(DEMO)]

    async def tick(self) -> None:
        if not self.player:
            return
        elapsed = time.monotonic() - self.started
        if self.demo:
            if elapsed >= 30:
                await self.advance()
            return
        state = self.hub.states.get(self.player, {})
        status, attrs = state.get("s"), state.get("a", {})
        if status == "playing":
            if attrs.get("app_id") not in (None, "music_assistant"):
                self.reset()
                return
            self.seen_playing = True
            if self.radio:
                queue = await self._query("get_queue", entity_id=self.player)
                queue = queue.get(self.player, queue)
                # Library matches can have a library URI, even when the stream is Spotify.
                # Compare queue item IDs so two copies of a song still count as two turns.
                item = queue.get("current_item") or {}
                key = item.get("queue_item_id") or (item.get("media_item") or {}).get("uri")
                if self.pending and self.radio_item and key and key != self.radio_item:
                    await self.advance()
                else:
                    self.radio_item = key or self.radio_item
                    self.current = spotify_track(item.get("media_item") or {})
                    self.suggestion = spotify_track((queue.get("next_item") or {}).get("media_item") or {})
                self.error = ""
        elif status == "idle" and self.seen_playing:
            await self.advance()
        elif not self.seen_playing and elapsed > 40:
            self.reset("playback")
        elif status == "off":
            self.reset()

    async def run(self) -> None:
        while True:
            await asyncio.sleep(3)
            async with self.lock:
                try:
                    await self.tick()
                except (HubError, OSError, MusicError) as error:
                    log.warning("Spotify playback: %s", error)
                    # Keep Stop available if the speaker is still running its own queue.
                    if self.radio:
                        self.error = "playback"
                    else:
                        self.reset("playback")

    @contextlib.asynccontextmanager
    async def running(self):
        task = asyncio.create_task(self.run())
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
