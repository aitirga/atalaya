"""Spotify Web API for the household. Only the server holds the PKCE verifier and tokens."""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import re
import secrets
import time
from pathlib import Path
from urllib.parse import urlencode

import aiohttp

ACCOUNTS = "https://accounts.spotify.com"
API = "https://api.spotify.com/v1"


class MusicError(ValueError):
    """A short error code translated by the page."""


class SpotifyAPI:
    def __init__(self, path: Path | None):
        self.path = path
        self.auth = json.loads(path.read_text()) if path and path.exists() else {}
        self.pending: dict = {}
        self.lock = asyncio.Lock()
        self.retry = 0.0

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
                    "scope": "playlist-modify-private",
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
        auth = {
            "client_id": fields["client_id"],
            "refresh_token": refresh,
            "access_token": data["access_token"],
            "expires": time.time() + int(data["expires_in"]),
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
                if result.status in (401, 403) or result.status == 400 and url.startswith(ACCOUNTS):
                    raise MusicError("login")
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

    async def search(self, query: str) -> list:
        data = await self._call("GET", "/search", params={"q": query, "type": "track", "limit": "10"})
        return [
            {**item, "uri": "spotify://track/" + item["id"]}
            for item in data["tracks"]["items"]
            if item and item.get("id") and item.get("is_playable", True)
        ]

    async def export(self, playlist: dict) -> str:
        uris = ["spotify:track:" + t["uri"].split("/")[-1] for t in playlist["tracks"]]
        if not uris:
            raise MusicError("changed")
        created = await self._call("POST", "/me/playlists", json={"name": playlist["name"], "public": False})
        key = created["id"]
        for pos in range(0, len(uris), 100):
            await self._call("POST", f"/playlists/{key}/items", json={"uris": uris[pos : pos + 100]})
        return f"https://open.spotify.com/playlist/{key}"
