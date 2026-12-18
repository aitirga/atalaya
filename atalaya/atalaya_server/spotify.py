"""The house's music: its own playlists, one of them the queue, played through Music Assistant.

The house keeps lists of its own (spotify.json): made by hand, composed by the assistant
(spotify_ai.py) or brought from the Spotify account (spotify_api.py). One of them is the list in
use: what plays next comes from it, and a party's guests add to it. A song a list plays is
counted (its cursor), so the queue is the rest of it; once the list runs out, Spotify's Endless
Mix goes on from its last song. Music Assistant plays on the living room's HomePods.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import re
import secrets
import time
import unicodedata
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

from .hub import Hub, HubError, HubTimeout, log
from .spotify_api import LIKED, MusicError, SpotifyAPI, image_of

# How long a song may take to sound once asked for, and once Home Assistant gave up waiting for the answer.
START_SECONDS, LATE_START_SECONDS = 40, 90
# After a restart, how long what was playing may take to show up again (the house connects first).
RESUME_SECONDS = 120

URI = re.compile(r"spotify(?:--[A-Za-z0-9]+)?://(track|album|artist|playlist)/([A-Za-z0-9]{22})")
BROWSE = re.compile(r"spotify://(album|artist|playlist)/[A-Za-z0-9]{22}")
KINDS = ("track", "artist", "album", "playlist")
MAX_LISTS, MAX_TRACKS, MAX_CATALOG = 100, 500, 5000
# A starting point for Endless Mix when the house has never picked a song.
DEFAULT_SEED = "spotify://playlist/37i9dQZF1DXcBWIGoYBM5M"

# The demo's catalog: no pictures (the page draws a cover from the list's colour), real names.
_DEMO_ALBUMS = [
    (
        "Discovery",
        "Daft Punk",
        "2001",
        "fiesta baile dance electronica party",
        ["One More Time", "Digital Love", "Harder, Better, Faster, Stronger", "Something About Us"],
    ),
    ("MOTOMAMI", "Rosalía", "2022", "fiesta flamenco espanol pop party", ["Despechá", "Saoko", "Candy", "Bizcochito"]),
    (
        "Random Access Memories",
        "Daft Punk",
        "2013",
        "funk disco baile cena dance",
        ["Get Lucky", "Instant Crush", "Lose Yourself to Dance"],
    ),
    (
        "La revolución sexual",
        "La Casa Azul",
        "2007",
        "indie pop espanol alegre fiesta",
        ["La revolución sexual", "Como un fan", "Siempre brilla el sol"],
    ),
    (
        "Future Nostalgia",
        "Dua Lipa",
        "2020",
        "pop fiesta baile party dance",
        ["Levitating", "Don't Start Now", "Physical"],
    ),
    (
        "After Hours",
        "The Weeknd",
        "2020",
        "pop 80s noche synth",
        ["Blinding Lights", "Save Your Tears", "In Your Eyes"],
    ),
    (
        "El mal querer",
        "Rosalía",
        "2018",
        "flamenco espanol tranquilo",
        ["Malamente", "Pienso en tu mirá", "Di mi nombre"],
    ),
    (
        "Currents",
        "Tame Impala",
        "2015",
        "psicodelia indie chill tranquilo",
        ["The Less I Know the Better", "Let It Happen", "Eventually"],
    ),
    ("Rumours", "Fleetwood Mac", "1977", "clasicos rock 70s domingo", ["Dreams", "Go Your Own Way", "The Chain"]),
    (
        "Un verano sin ti",
        "Bad Bunny",
        "2022",
        "reggaeton latino fiesta verano party",
        ["Tití me preguntó", "Me porto bonito", "Ojitos lindos"],
    ),
    (
        "Kind of Blue",
        "Miles Davis",
        "1959",
        "jazz tranquilo cena calma relax",
        ["So What", "Blue in Green", "All Blues"],
    ),
    (
        "Lo que te conté mientras te hacías la dormida",
        "La Oreja de Van Gogh",
        "2003",
        "pop espanol 2000s",
        ["Rosas", "Puedes contar conmigo", "20 de enero"],
    ),
]


def _demo_catalog() -> tuple[list[dict], list[dict], list[dict], dict[str, str]]:
    tracks, albums, artists, tags = [], [], {}, {}
    for a, (album, artist, year, words, songs) in enumerate(_DEMO_ALBUMS):
        if artist not in artists:
            artists[artist] = {"uri": f"spotify://artist/R{len(artists):021d}", "name": artist, "image": ""}
        albums.append({"uri": f"spotify://album/A{a:021d}", "name": album, "artist": artist, "image": "", "year": year})
        for name in songs:
            uri = f"spotify://track/{len(tracks):022d}"
            tracks.append(
                {
                    "uri": uri,
                    "name": name,
                    "artist": artist,
                    "album": album,
                    "ms": 168_000 + len(tracks) * 7_919 % 95_000,
                }
            )
            tags[uri] = words
    return tracks, albums, list(artists.values()), tags


DEMO, DEMO_ALBUMS, DEMO_ARTISTS, DEMO_TAGS = _demo_catalog()
_DEMO_LISTS = [
    (LIKED, "", ("Rosalía", "La Casa Azul", "Tame Impala", "Dua Lipa")),
    (
        "spotify://playlist/P000000000000000000001",
        "Viernes en casa",
        ("Daft Punk", "Dua Lipa", "Bad Bunny", "The Weeknd"),
    ),
    ("spotify://playlist/P000000000000000000002", "Cena tranquila", ("Miles Davis", "Tame Impala", "Fleetwood Mac")),
    (
        "spotify://playlist/P000000000000000000003",
        "Pop español de siempre",
        ("La Oreja de Van Gogh", "La Casa Azul", "Rosalía"),
    ),
]


def demo_playlist(uri: str) -> dict:
    found = next((x for x in _DEMO_LISTS if x[0] == uri), None)
    if not found:
        raise MusicError("private")
    songs = [t for t in DEMO if t["artist"] in found[2]]
    return {
        "uri": uri,
        "type": "playlist",
        "name": found[1],
        "image": "",
        "count": len(songs),
        "owner": "Aitor",
        "liked": uri == LIKED,
        "tracks": songs,
    }


def demo_summary(uri: str) -> dict:
    return {k: v for k, v in demo_playlist(uri).items() if k not in ("tracks", "type")}


def fold(text: str) -> str:
    """A title or a name to compare: no accents, case, «- Remastered» or «(feat. …)»."""
    text = unicodedata.normalize("NFKD", str(text).casefold())
    text = "".join(c for c in text if not unicodedata.combining(c))
    text = re.sub(r"\s+(-|–|\(|\[).*$", "", text)
    return " ".join(re.sub(r"[^\w ]+", " ", text).split())


def _close(a: str, b: str) -> bool:
    a, b = fold(a), fold(b)
    return bool(a and b) and (a == b or a in b or b in a or SequenceMatcher(None, a, b).ratio() >= 0.72)


def best_match(title: str, artist: str, candidates: list[dict]) -> dict | None:
    """The candidate that is the song asked for (the same title by the same artist), if any is."""
    for song in candidates:
        names = [song.get("artist", ""), *song.get("artist", "").split(", ")]
        if _close(title, song.get("name", "")) and any(_close(artist, name) for name in names):
            return song
    return None


def spotify_uri(value: Any, kind: str) -> str | None:
    """Music Assistant names its Spotify instance in its URIs (spotify--LWUyNM7b://track/…); Atalaya does not."""
    match = URI.fullmatch(value) if isinstance(value, str) else None
    return f"spotify://{match[1]}/{match[2]}" if match and match[1] == kind else None


def spotify_track(item: Any) -> dict | None:
    """A song from Music Assistant, Spotify or Atalaya itself, in Atalaya's shape (or None)."""
    if not isinstance(item, dict) or not (uri := spotify_uri(item.get("uri"), "track")):
        return None
    if isinstance(item.get("artist"), str):
        artist = item["artist"]
    else:
        artist = ", ".join(a["name"] for a in item.get("artists") or [] if isinstance(a, dict) and a.get("name"))
    song = {"uri": uri, "name": str(item.get("name") or "")[:160], "artist": artist[:160]}
    album = item.get("album")
    if isinstance(album, dict) and album.get("name"):
        song["album"] = str(album["name"])[:160]
    elif isinstance(album, str) and album:
        song["album"] = album[:160]
    if image := image_of(item.get("image")) or (image_of(album.get("image")) if isinstance(album, dict) else ""):
        song["image"] = image
    if isinstance(item.get("ms"), int):
        song["ms"] = item["ms"]
    elif isinstance(item.get("duration"), (int, float)) and item["duration"] > 0:
        song["ms"] = int(item["duration"] * 1000)  # Music Assistant: seconds
    return song


def hue_of(key: str) -> int:
    return int(hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:4], 16) % 360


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
        self.trio = False
        self.lock = asyncio.Lock()
        self.catalog: dict[str, dict] = {}
        self.active = "home"
        self.lists = {"home": {"name": "Atalaya", "tracks": [], "cursor": 0}}
        # What was playing when the app last stopped ({player, radio}), to go on with it (resume).
        self.resumable: dict | None = None
        self.born = time.monotonic()
        if path and path.exists():
            stored = json.loads(path.read_text())
            self.trio = stored.get("trio") is True
            self.active, self.lists = stored["active"], stored["lists"]
            if isinstance(stored.get("playing"), dict):
                self.resumable = stored["playing"]
        for key, playlist in self.lists.items():
            for song in playlist["tracks"]:
                self.catalog.setdefault(song["uri"], {k: v for k, v in song.items() if k != "id"})
            playlist.setdefault("hue", hue_of(key))
        self.player = ""
        self.current: dict | None = None
        self.suggestion: dict | None = None
        self.radio = False
        self.radio_item = ""
        self.started = 0.0
        self.patience = START_SECONDS
        self.seen_playing = False
        self.error = ""
        # The demo's two speakers, so that their volumes can be tried.
        self.demo_volume = {"demo": 0.35, "demo.left": 0.35, "demo.right": 0.35}

    @property
    def playlist(self) -> dict:
        return self.lists[self.active]

    @property
    def pending(self) -> list:
        return self.playlist["tracks"][self.playlist["cursor"] :]

    def save(self) -> None:
        if self.path:
            stored: dict = {"active": self.active, "lists": self.lists, "trio": self.trio}
            if self.player:
                stored["playing"] = {"player": self.player, "radio": self.radio}
            elif self.resumable:
                stored["playing"] = self.resumable  # not looked at yet: a second restart finds it too
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(stored))
            tmp.replace(self.path)

    def trio_player(self) -> str:
        """A dedicated Music Assistant group, never the Alexa control entity."""
        group = "media_player.atalaya_trio"
        echo = "media_player.atalaya_echo_studio"
        for key in (group, echo):
            info = self.hub.entities.get(key, {})
            state = self.hub.states.get(key, {})
            if info.get("platform") != "music_assistant" or not info.get("entry"):
                return ""
            if state.get("s") in (None, "unknown", "unavailable"):
                return ""
        if self.hub.states[group]["a"].get("mass_player_type") != "group":
            return ""
        return group

    def select_output(self, trio: bool) -> None:
        if self.player or self.resumable:
            raise MusicError("stop")
        if type(trio) is not bool or (trio and not self.trio_player()):
            raise MusicError("changed")
        self.trio = trio
        self.save()

    def target(self) -> str:
        if self.trio:
            return self.trio_player()
        return "demo" if self.demo else living_room(self.hub, self.configured)

    # -- what the pages see ------------------------------------------------------------------------

    def summary(self, key: str) -> dict:
        playlist = self.lists[key]
        covers: list[str] = []
        for song in playlist["tracks"]:
            if (image := song.get("image")) and image not in covers:
                covers.append(image)
                if len(covers) == 4:
                    break
        return {
            "id": key,
            "name": playlist["name"],
            "count": len(playlist["tracks"]),
            "ms": sum(song.get("ms", 0) for song in playlist["tracks"]),
            "covers": covers,
            "image": playlist.get("image", ""),
            "hue": playlist.get("hue", hue_of(key)),
            "note": playlist.get("note", ""),
            "source": playlist.get("source", "own"),
            "spotify": playlist.get("spotify", ""),
            "updated": playlist.get("updated", 0),
        }

    def detail(self, key: str) -> dict:
        if key not in self.lists:
            raise MusicError("changed")
        playlist = self.lists[key]
        return {
            **self.summary(key),
            "tracks": playlist["tracks"],
            "played": playlist["cursor"] if key == self.active else 0,
        }

    def speakers(self) -> dict | None:
        """The volume of what plays, and of each speaker when it is a group of them."""
        player = self.player or self.target()
        if not player:
            return None
        if self.demo:
            names = {"demo.left": "HomePod izquierdo", "demo.right": "HomePod derecho"}
            return {
                "level": self.demo_volume["demo"],
                "speakers": [{"id": k, "name": v, "level": self.demo_volume[k]} for k, v in names.items()],
            }
        attrs = (self.hub.states.get(player) or {}).get("a", {})
        members = [m for m in attrs.get("group_members") or [] if m != player and m in self.hub.entities]
        return {
            "level": attrs.get("volume_level"),
            "speakers": [
                {
                    "id": m,
                    "name": self.hub.entities[m].get("name")
                    or (self.hub.states.get(m) or {}).get("a", {}).get("friendly_name")
                    or m,
                    "level": (self.hub.states.get(m) or {}).get("a", {}).get("volume_level"),
                }
                for m in members
            ]
            if len(members) > 1
            else [],
        }

    def snapshot(self, moderator: bool, guest: bool) -> dict:
        response = {
            "id": self.active,
            "name": self.playlist["name"],
            "hue": self.playlist.get("hue", hue_of(self.active)),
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
            response["reads"] = self.demo or self.api.reads
            response["lists"] = [self.summary(key) for key in self.lists]
            response["played"] = self.playlist["cursor"]
            if moderator:
                response["volume"] = self.speakers()
                if self.trio or "media_player.echo_studio_salon" in self.hub.entities or self.trio_player():
                    response["trio"] = {"selected": self.trio, "available": bool(self.trio_player())}
        return response

    # -- the catalog -------------------------------------------------------------------------------

    async def _query(self, service: str, **data: Any) -> dict:
        result = await self.hub.ask(
            "call_service", domain="music_assistant", service=service, service_data=data, return_response=True
        )
        return (result or {}).get("response") or {}

    def remember(self, songs: list[dict]) -> None:
        """Songs the house may add: those it was shown, so names cannot be made up by a page."""
        for song in songs:
            self.catalog.pop(song["uri"], None)
            self.catalog[song["uri"]] = song
        while len(self.catalog) > MAX_CATALOG:
            del self.catalog[next(iter(self.catalog))]

    async def search(self, query: str, kinds: tuple[str, ...] = ("track",)) -> dict[str, list]:
        """Songs, and for the house artists, albums and playlists too. Without the account, songs only."""
        if not 1 <= len(query) <= 100:
            raise MusicError("query")
        kinds = tuple(kind for kind in KINDS if kind in kinds) or ("track",)
        if self.api.auth:
            found = await self.api.search(query, kinds)
        elif self.demo:
            words = fold(query)
            match = lambda *texts: words in fold(" ".join(texts))  # noqa: E731
            found = {
                "tracks": [t for t in DEMO if match(t["name"], t["artist"], t["album"])][:10],
                "artists": [a for a in DEMO_ARTISTS if match(a["name"])],
                "albums": [a for a in DEMO_ALBUMS if match(a["name"], a["artist"])],
                "playlists": [demo_summary(x[0]) for x in _DEMO_LISTS[1:] if match(x[1])],
            }
        else:
            player = self.target()
            if not player:
                raise MusicError("setup")
            result = await self._query(
                "search", config_entry_id=self.hub.entities[player]["entry"], name=query, media_type=["track"], limit=20
            )
            found = {"tracks": [t for item in result.get("tracks", []) if (t := spotify_track(item))]}
        self.remember(found.get("tracks", []))
        return {kind + "s": found.get(kind + "s", []) for kind in kinds}

    async def find(self, title: str, artist: str) -> dict | None:
        """The song the assistant named, as Spotify has it, or None."""
        if self.api.auth:
            candidates = await self.api.find(title, artist)
        elif self.demo:
            candidates = DEMO
        else:
            player = self.target()
            if not player:
                raise MusicError("setup")
            result = await self._query(
                "search",
                config_entry_id=self.hub.entities[player]["entry"],
                name=f"{artist} {title}",
                media_type=["track"],
                limit=5,
            )
            candidates = [t for item in result.get("tracks", []) if (t := spotify_track(item))]
        return best_match(title, artist, candidates)

    async def browse(self, uri: str) -> dict:
        """An album's songs, an artist's albums or a playlist's songs."""
        if not (BROWSE.fullmatch(uri) or uri == LIKED):
            raise MusicError("changed")
        kind = "playlist" if uri == LIKED else uri.split("/")[2]
        if self.demo and not self.api.auth:
            if kind == "album":
                album = next((a for a in DEMO_ALBUMS if a["uri"] == uri), None)
                if not album:
                    raise MusicError("private")
                found = {**album, "type": "album", "tracks": [t for t in DEMO if t["album"] == album["name"]]}
            elif kind == "artist":
                artist = next((a for a in DEMO_ARTISTS if a["uri"] == uri), None)
                if not artist:
                    raise MusicError("private")
                found = {
                    **artist,
                    "type": "artist",
                    "albums": [a for a in DEMO_ALBUMS if a["artist"] == artist["name"]],
                }
            else:
                found = demo_playlist(uri)
        elif not self.api.auth:
            raise MusicError("login")
        else:
            found = await getattr(self.api, kind)(uri)
        self.remember(found.get("tracks") or [])
        if kind == "playlist":
            found["imported"] = self.imported(uri)
        return found

    def imported(self, uri: str) -> str:
        return next((key for key, p in self.lists.items() if p.get("spotify") == uri), "")

    async def library(self) -> list[dict]:
        """The account's own playlists, each with the list it became here (if it was brought)."""
        if self.demo and not self.api.auth:
            lists = [demo_summary(x[0]) for x in _DEMO_LISTS]
        elif not self.api.auth:
            raise MusicError("login")
        elif not self.api.reads:
            raise MusicError("scope")
        else:
            lists = await self.api.library()
        return [{**item, "imported": self.imported(item["uri"])} for item in lists]

    # -- the lists ---------------------------------------------------------------------------------

    def _unique(self, name: str, skip: str = "") -> str:
        name = " ".join(str(name or "").split())[:48]
        if not name:
            raise MusicError("name")
        taken = {p["name"].casefold() for key, p in self.lists.items() if key != skip}
        base, n = name, 2
        while name.casefold() in taken:
            name = f"{base[:44]} {n}"
            n += 1
        return name

    def _new(self, name: str, songs: list[dict], **fields: Any) -> str:
        if len(self.lists) >= MAX_LISTS:
            raise MusicError("full")
        key = secrets.token_hex(8)
        hue = fields.pop("hue", None)
        self.lists[key] = {
            "name": self._unique(name),
            "tracks": [{**song, "id": secrets.token_hex(8)} for song in songs[:MAX_TRACKS]],
            "cursor": 0,
            "hue": int(hue) % 360 if isinstance(hue, int) and not isinstance(hue, bool) else hue_of(key),
            "created": time.time(),
            "updated": time.time(),
            **{k: v for k, v in fields.items() if v},
        }
        return key

    def adopt(self, found: dict, name: str) -> str:
        """A Spotify playlist brought in: a list of the house's, or the one it became before, refreshed."""
        songs = found.get("tracks") or []
        if not songs:
            raise MusicError("empty")
        self.remember(songs)
        if key := self.imported(found["uri"]):
            if key == self.active and self.player:
                raise MusicError("stop")
            playlist = self.lists[key]
            playlist["tracks"] = [{**song, "id": secrets.token_hex(8)} for song in songs[:MAX_TRACKS]]
            playlist["cursor"] = 0
            playlist["updated"] = time.time()
            if found.get("image"):
                playlist["image"] = found["image"]
        else:
            name = found.get("name") or name
            key = self._new(name, songs, source="spotify", spotify=found["uri"], image=found.get("image", ""))
        self.save()
        return key

    def _key(self, body: dict, guest: bool) -> str:
        """The list a change is for: a guest's always goes to the list in use."""
        if guest or "list" not in body:
            return self.active
        key = str(body["list"])
        if key not in self.lists:
            raise MusicError("changed")
        return key

    def edit(self, action: str, body: dict, guest: bool = False) -> dict:
        """A change to a list. The songs of the list in use that already played stay as they were."""
        key = self._key(body, guest)
        playlist = self.lists[key]
        tracks = playlist["tracks"]
        fixed = playlist["cursor"] if key == self.active else 0
        answer: dict = {}
        if action in ("add", "add_many"):
            uris = [body.get("uri")] if action == "add" else body.get("uris")
            if not isinstance(uris, list) or not 1 <= len(uris) <= MAX_TRACKS:
                raise MusicError("again")
            songs = [self.catalog[uri] for uri in uris if isinstance(uri, str) and uri in self.catalog]
            if not songs:
                raise MusicError("again")
            # A song still waiting in the list is not asked for twice (two guests, one request).
            waiting = {song["uri"] for song in tracks[fixed:]}
            fresh = list({song["uri"]: song for song in songs if song["uri"] not in waiting}.values())
            if not fresh:
                raise MusicError("dupe")
            if len(tracks) >= MAX_TRACKS:
                raise MusicError("full")
            fresh = fresh[: MAX_TRACKS - len(tracks)]
            tracks += [{**song, "id": secrets.token_hex(8)} for song in fresh]
            answer["added"] = len(fresh)
        elif action in ("up", "down", "remove"):
            index = next((i for i, t in enumerate(tracks) if t["id"] == body.get("track")), -1)
            if index < fixed:
                raise MusicError("changed")
            if action == "remove":
                tracks.pop(index)
            else:
                new = index + (1 if action == "down" else -1)
                if fixed <= new < len(tracks):
                    tracks.insert(new, tracks.pop(index))
        elif action == "create":
            uris = body.get("tracks") or []
            if not isinstance(uris, list) or len(uris) > MAX_TRACKS:
                raise MusicError("again")
            songs = [self.catalog[uri] for uri in uris if isinstance(uri, str) and uri in self.catalog]
            if uris and not songs:
                raise MusicError("again")
            source = body.get("source") if body.get("source") in ("own", "ai") else "own"
            note = " ".join(str(body.get("note") or "").split())[:200]
            answer["created"] = self._new(
                str(body.get("name") or ""), songs, hue=body.get("hue"), source=source, note=note
            )
            self.save()
            return answer
        elif action == "update":
            if "name" in body:
                playlist["name"] = self._unique(str(body["name"]), key)
            if "note" in body:
                playlist["note"] = " ".join(str(body["note"] or "").split())[:200]
            if isinstance(body.get("hue"), int) and not isinstance(body["hue"], bool):
                playlist["hue"] = body["hue"] % 360
        elif action == "delete":
            if len(self.lists) == 1:
                raise MusicError("last")
            if key == self.active:
                if self.player:
                    raise MusicError("stop")
                others = sorted((p.get("updated", 0), k) for k, p in self.lists.items() if k != key)
                self.active = others[-1][1]
            del self.lists[key]
            self.save()
            return answer
        elif action == "select":
            if key != self.active:
                self.active = key
                playlist["cursor"] = 0
            self.error = ""
            self.save()
            return answer
        elif action == "replay":
            playlist["cursor"] = 0
            self.error = ""
        else:
            raise MusicError("changed")
        playlist["updated"] = time.time()
        self.save()
        return answer

    # -- playing -----------------------------------------------------------------------------------

    async def play(self, key: str = "", track: str = "") -> None:
        """Play a list now, from its start or from one of its songs; with neither, go on with the one in use."""
        if key and key not in self.lists:
            raise MusicError("changed")
        if key and key != self.active:
            self.active = key
            self.playlist["cursor"] = 0
        if track:
            index = next((i for i, t in enumerate(self.playlist["tracks"]) if t["id"] == track), -1)
            if index < 0:
                raise MusicError("changed")
            self.playlist["cursor"] = index
        elif key and self.playlist["cursor"] >= len(self.playlist["tracks"]):
            self.playlist["cursor"] = 0
        self.save()
        if self.player and not (key or track):
            return
        await self.advance()

    async def set_volume(self, level: Any, speaker: str = "") -> None:
        if not isinstance(level, (int, float)) or isinstance(level, bool):
            raise MusicError("changed")
        level = round(min(1.0, max(0.0, float(level))), 2)
        player = self.player or self.target()
        if not player:
            raise MusicError("setup")
        entity = player
        if speaker:
            if speaker not in [s["id"] for s in (self.speakers() or {}).get("speakers", [])]:
                raise MusicError("changed")
            entity = speaker
        if self.demo:
            self.demo_volume[entity] = level
            if not speaker:
                self.demo_volume.update({k: level for k in self.demo_volume})
            return
        await self.hub.call_service("media_player", "volume_set", {"entity_id": [entity]}, {"volume_level": level})

    def reset(self, error: str = "") -> None:
        was = bool(self.player or self.resumable)
        self.player = ""
        self.resumable = None
        self.current = self.suggestion = None
        self.radio = False
        self.error = error
        if was:
            self.save()  # nothing plays now: a restart has nothing to go on with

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
        patience = START_SECONDS
        if not self.demo:
            try:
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
            except HubTimeout:
                # Music Assistant can take over half a minute to gather an Endless Mix, and starts it all the
                # same (seen at home): it is taken as asked for, and tick() says whether it came to sound.
                # Giving up here left the speakers playing with nothing in Atalaya to stop them.
                log.info("Spotify: no answer yet from Music Assistant for %s: waiting for it to sound", uri)
                patience = LATE_START_SECONDS
        self.player = player
        self.patience = patience
        self.resumable = None
        self.radio_item = ""
        self.radio = track is None
        previous = self.current
        self.current, self.suggestion = track, None
        self.started, self.seen_playing, self.error = time.monotonic(), False, ""
        if track:
            self.playlist["cursor"] += 1
        self.save()
        if track is None and self.demo:
            index = next((i + 1 for i, t in enumerate(DEMO) if t["uri"] == (previous or last or {}).get("uri")), 0)
            self.current, self.suggestion = DEMO[index % len(DEMO)], DEMO[(index + 1) % len(DEMO)]

    def resume(self) -> None:
        """After a restart, go on with what still plays: its song is the list's last one played, or its mix.

        Without this the speakers would be left on their own: the list would stop at this song's end,
        and an Endless Mix could not be stopped from here.
        """
        wanted, player = self.resumable or {}, self.target()
        state = self.hub.states.get(player) if player else None
        if state is None:
            if time.monotonic() - self.born > RESUME_SECONDS:
                self.reset()
            return  # the house is not connected yet
        attrs = state.get("a") or {}
        tracks, cursor = self.playlist["tracks"], self.playlist["cursor"]
        track = tracks[cursor - 1] if not wanted.get("radio") and 0 < cursor <= len(tracks) else None
        playing = spotify_uri(attrs.get("media_content_id"), "track")
        if (
            player != wanted.get("player")
            or state.get("s") != "playing"
            or attrs.get("app_id") not in (None, "music_assistant")
            or not (track or wanted.get("radio"))
            # Another Spotify song than the list's: somebody plays their own music there now.
            or (track and playing and playing != track["uri"])
        ):
            self.reset()
            return
        self.resumable = None
        self.player, self.radio, self.radio_item = player, track is None, ""
        self.current, self.suggestion = track, None
        self.started, self.seen_playing, self.error = time.monotonic(), True, ""
        log.info("Spotify: going on with what was playing on %s", player)

    async def tick(self) -> None:
        if not self.player and self.resumable and not self.demo:
            self.resume()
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
        elif not self.seen_playing and elapsed > self.patience:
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
