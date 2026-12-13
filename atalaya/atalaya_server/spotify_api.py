"""Spotify Web API for the household. Only the server holds the PKCE verifier and tokens.

Spotify's Personal tier (once Development Mode) shapes what is asked here: a search brings at most
ten of each kind, an artist's top tracks and recommendations are gone, a playlist's songs come from
/playlists/{id}/items (each one under `item`), and only the account's own playlists open whole.
Everything this module answers is already in Atalaya's shape (spotify.py): a song is
{uri, name, artist, album, image, ms}, and an album, an artist or a playlist {uri, name, image, …}.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import aiohttp

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"
# Search the catalog and save private copies, then read the account's own lists and liked songs.
SCOPES = ("playlist-modify-private", "playlist-read-private", "playlist-read-collaborative", "user-library-read")
READS = "playlist-read-private"
LIKED = "spotify://collection/liked"
ID = re.compile(r"[A-Za-z0-9]{22}")
# Covers come from Spotify's image servers only (the page's CSP allows just these).
IMAGE = re.compile(r"https://(?:[a-z0-9-]+\.)*(?:scdn\.co|spotifycdn\.com)/[A-Za-z0-9._~/%-]{1,300}")
MAX_IMPORT = 500


class MusicError(ValueError):
    """A short error code translated by the page."""


def image_of(value: Any) -> str:
    """The picture nearest 300 px from Spotify's sizes, or a URL as Music Assistant gives it."""
    if isinstance(value, str):
        return value if IMAGE.fullmatch(value) else ""
    images = [i for i in value or [] if isinstance(i, dict) and isinstance(i.get("url"), str)]
    images.sort(key=lambda i: abs((i.get("width") or 300) - 300))
    return next((i["url"] for i in images if IMAGE.fullmatch(i["url"])), "")


def _names(people: Any) -> str:
    return ", ".join(str(p["name"]) for p in people or [] if isinstance(p, dict) and p.get("name"))[:160]


def track_of(item: Any, album: dict | None = None) -> dict | None:
    """A Spotify track as a song of Atalaya's; `album` for the simplified tracks inside an album."""
    if not isinstance(item, dict) or item.get("type", "track") != "track" or item.get("is_local"):
        return None
    if not ID.fullmatch(str(item.get("id") or "")) or item.get("is_playable") is False:
        return None
    disc = item["album"] if isinstance(item.get("album"), dict) else album or {}
    song = {
        "uri": "spotify://track/" + item["id"],
        "name": str(item.get("name") or "")[:160],
        "artist": _names(item.get("artists")),
    }
    if disc.get("name"):
        song["album"] = str(disc["name"])[:160]
    if image := image_of(disc.get("images")):
        song["image"] = image
    if isinstance(item.get("duration_ms"), int):
        song["ms"] = item["duration_ms"]
    return song


def album_of(item: Any) -> dict | None:
    if not isinstance(item, dict) or not ID.fullmatch(str(item.get("id") or "")):
        return None
    return {
        "uri": "spotify://album/" + item["id"],
        "name": str(item.get("name") or "")[:160],
        "artist": _names(item.get("artists")),
        "image": image_of(item.get("images")),
        "year": str(item.get("release_date") or "")[:4],
    }


def artist_of(item: Any) -> dict | None:
    if not isinstance(item, dict) or not ID.fullmatch(str(item.get("id") or "")):
        return None
    return {
        "uri": "spotify://artist/" + item["id"],
        "name": str(item.get("name") or "")[:160],
        "image": image_of(item.get("images")),
    }


def playlist_of(item: Any) -> dict | None:
    if not isinstance(item, dict) or not ID.fullmatch(str(item.get("id") or "")):
        return None
    # `tracks` was renamed `items` in 2026; either may come.
    count = item["items"] if isinstance(item.get("items"), dict) else item.get("tracks")
    owner = item.get("owner") if isinstance(item.get("owner"), dict) else {}
    return {
        "uri": "spotify://playlist/" + item["id"],
        "name": str(item.get("name") or "")[:160],
        "image": image_of(item.get("images")),
        "count": int(count.get("total") or 0) if isinstance(count, dict) else 0,
        "owner": str(owner.get("display_name") or owner.get("id") or "")[:80],
    }


def spotify_id(uri: str, kind: str) -> str:
    prefix = f"spotify://{kind}/"
    key = uri[len(prefix) :] if isinstance(uri, str) and uri.startswith(prefix) else ""
    if not ID.fullmatch(key):
        raise MusicError("changed")
    return key


class SpotifyAPI:
    def __init__(self, path: Path | None):
        self.path = path
        self.auth = json.loads(path.read_text()) if path and path.exists() else {}
        self.pending: dict = {}
        self.lock = asyncio.Lock()
        self.retry = 0.0

    @property
    def reads(self) -> bool:
        """Whether the account was linked with leave to read its own playlists (the first links were not)."""
        return READS in str(self.auth.get("scope") or "").split()

    def begin(self, client: str, redirect: str) -> str:
        if not redirect or not re.fullmatch(r"[a-zA-Z0-9]{32}", client):
            raise MusicError("client")
        verifier = secrets.token_urlsafe(64)
        digest = hashlib.sha256(verifier.encode()).digest()
        state = secrets.token_urlsafe(32)
        self.pending = {
            "client_id": client,
            "redirect_uri": redirect,
            "code_verifier": verifier,
            "state": state,
            "until": time.time() + 600,
        }
        return (
            ACCOUNTS
            + "/authorize?"
            + urlencode(
                {
                    "response_type": "code",
                    "client_id": client,
                    "redirect_uri": redirect,
                    "state": state,
                    "scope": " ".join(SCOPES),
                    "code_challenge_method": "S256",
                    "code_challenge": base64.urlsafe_b64encode(digest).decode().rstrip("="),
                }
            )
        )

    async def finish(self, state: str, code: str) -> None:
        async with self.lock:
            if (
                not self.pending
                or self.pending["until"] < time.time()
                or not secrets.compare_digest(self.pending["state"].encode(), state.encode())
            ):
                raise MusicError("login")
            fields, self.pending = self.pending, {}
            if not code:
                raise MusicError("login")
            await self._exchange(
                grant_type="authorization_code",
                code=code,
                **{k: fields[k] for k in ("client_id", "redirect_uri", "code_verifier")},
            )

    async def disconnect(self) -> None:
        async with self.lock:
            if self.path:
                self.path.unlink(missing_ok=True)
            self.pending = self.auth = {}

    async def _exchange(self, **fields: str) -> None:
        data = await self._request("POST", ACCOUNTS + "/api/token", data=fields)
        refresh = data.get("refresh_token") or fields.get("refresh_token")
        if not refresh or not data.get("access_token"):
            raise MusicError("login")
        renewing = fields["grant_type"] == "refresh_token"
        auth = {
            "client_id": fields["client_id"],
            "refresh_token": refresh,
            "access_token": data["access_token"],
            "expires": time.time() + int(data["expires_in"]),
            # A refresh keeps what the account allowed; a new link says it again.
            "scope": str(data.get("scope") or (self.auth.get("scope", "") if renewing else "")),
        }
        if self.path:
            tmp = self.path.with_suffix(".tmp")
            tmp.touch(mode=0o600)
            tmp.write_text(json.dumps(auth))
            tmp.replace(self.path)
        self.auth = auth

    async def _request(self, method, url, **kwargs):
        if self.retry > time.time():
            raise MusicError("slow")
        try:
            async with (
                aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=12)) as session,
                session.request(method, url, allow_redirects=False, **kwargs) as result,
            ):
                if result.status == 429:
                    self.retry = time.time() + int(result.headers.get("Retry-After", "30"))
                    raise MusicError("slow")
                if result.status == 401 or url.startswith(ACCOUNTS) and result.status in (400, 403):
                    raise MusicError("login")
                if result.status in (403, 404):
                    # Somebody else's list, or one of Spotify's own: the Personal tier does not open them.
                    raise MusicError("private")
                if not 200 <= result.status < 300:
                    raise MusicError("spotify")
                return await result.json()
        except (aiohttp.ClientError, TimeoutError, json.JSONDecodeError) as exc:
            raise MusicError("spotify") from exc

    async def _call(self, method, path, **kwargs):
        async with self.lock:
            if not self.auth:
                raise MusicError("login")
            if self.auth["expires"] < time.time() + 60:
                await self._exchange(
                    grant_type="refresh_token",
                    client_id=self.auth["client_id"],
                    refresh_token=self.auth["refresh_token"],
                )
            token = self.auth["access_token"]
        return await self._request(method, API + path, headers={"Authorization": f"Bearer {token}"}, **kwargs)

    # -- the catalog -------------------------------------------------------------------------------

    async def search(self, query: str, kinds: tuple[str, ...] = ("track",)) -> dict[str, list]:
        """Up to ten of each kind (Spotify's limit now): tracks, artists, albums, playlists."""
        data = await self._call("GET", "/search", params={"q": query, "type": ",".join(kinds), "limit": "10"})
        shape = {"track": track_of, "artist": artist_of, "album": album_of, "playlist": playlist_of}
        found = {}
        for kind in kinds:
            items = (data.get(kind + "s") or {}).get("items") or []
            found[kind + "s"] = [x for item in items if (x := shape[kind](item))]
        return found

    async def find(self, title: str, artist: str) -> list[dict]:
        """Candidates for one song the assistant named: by its fields first, then as plain words."""

        def clean(text: str) -> str:
            return re.sub(r'["\n]', " ", text).strip()[:80]

        for query in (f'track:"{clean(title)}" artist:"{clean(artist)}"', f"{clean(title)} {clean(artist)}"):
            data = await self._call("GET", "/search", params={"q": query, "type": "track", "limit": "5"})
            if found := [x for item in (data.get("tracks") or {}).get("items") or [] if (x := track_of(item))]:
                return found
        return []

    async def album(self, uri: str) -> dict:
        data = await self._call("GET", f"/albums/{spotify_id(uri, 'album')}")
        songs = [x for item in (data.get("tracks") or {}).get("items") or [] if (x := track_of(item, data))]
        return {**(album_of(data) or {}), "type": "album", "tracks": songs}

    async def artist(self, uri: str) -> dict:
        key = spotify_id(uri, "artist")
        data, albums = await asyncio.gather(
            self._call("GET", f"/artists/{key}"),
            self._call("GET", f"/artists/{key}/albums", params={"include_groups": "album,single", "limit": "10"}),
        )
        found = [x for item in albums.get("items") or [] if (x := album_of(item))]
        return {**(artist_of(data) or {}), "type": "artist", "albums": found}

    async def _pages(self, path: str, size: int, limit: int, params: dict | None = None) -> tuple[list[dict], int]:
        songs: list[dict] = []
        offset = total = 0
        while len(songs) < limit:
            page = await self._call("GET", path, params={**(params or {}), "limit": str(size), "offset": str(offset)})
            entries = page.get("items") or []
            total = int(page.get("total") or 0)
            for entry in entries:
                if isinstance(entry, dict) and (song := track_of(entry.get("item") or entry.get("track"))):
                    songs.append(song)
            offset += len(entries)
            if not entries or not page.get("next"):
                break
        return songs[:limit], total

    async def playlist(self, uri: str, limit: int = MAX_IMPORT) -> dict:
        """A playlist with its songs, 100 a page. Only the account's own ones open whole."""
        if uri == LIKED:
            songs, total = await self._pages("/me/tracks", 50, limit)
            return {
                "uri": LIKED,
                "type": "playlist",
                "name": "",
                "image": "",
                "count": total,
                "owner": "",
                "liked": True,
                "tracks": songs,
            }
        key = spotify_id(uri, "playlist")
        data = await self._call(
            "GET",
            f"/playlists/{key}",
            params={"fields": "id,name,images,owner(display_name,id),items(total),tracks(total)"},
        )
        songs, _ = await self._pages(f"/playlists/{key}/items", 100, limit)
        return {**(playlist_of(data) or {}), "type": "playlist", "tracks": songs}

    async def library(self) -> list[dict]:
        """The account's playlists (up to 100), with its liked songs first."""
        pages = [await self._call("GET", "/me/playlists", params={"limit": "50"})]
        if pages[0].get("next"):
            pages.append(await self._call("GET", "/me/playlists", params={"limit": "50", "offset": "50"}))
        lists = [x for page in pages for item in page.get("items") or [] if (x := playlist_of(item))]
        liked = await self._call("GET", "/me/tracks", params={"limit": "1"})
        if total := int(liked.get("total") or 0):
            lists.insert(0, {"uri": LIKED, "name": "", "image": "", "count": total, "owner": "", "liked": True})
        return lists

    async def export(self, playlist: dict) -> str:
        uris = ["spotify:track:" + t["uri"].split("/")[-1] for t in playlist["tracks"]]
        if not uris:
            raise MusicError("changed")
        body = {"name": playlist["name"], "public": False}
        if playlist.get("note"):
            body["description"] = playlist["note"][:300]
        created = await self._call("POST", "/me/playlists", json=body)
        key = created["id"]
        for pos in range(0, len(uris), 100):
            await self._call("POST", f"/playlists/{key}/items", json={"uris": uris[pos : pos + 100]})
        return f"https://open.spotify.com/playlist/{key}"
