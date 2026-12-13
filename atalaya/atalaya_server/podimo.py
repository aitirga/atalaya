"""Podimo, the podcasts app: the house's account, its podcasts' episodes and what each one plays from.

Podimo has no public API. Its apps and website speak a private GraphQL API that others have worked out
(podimo-rs, the most current; the archived ThijsRay/podimo before it), and its login changed on 2026-12-12:
the guests' pre-registration it used to start with is gone, and the e-mail and password are asked at once.
So the login tries, in order, the ways seen working: the apps' gateway (graphql.pdm-gateway.com, with the
Android app's headers), the old endpoint (podimo.com/graphql) with the same, the website's (graphql.podimo.com,
with its own headers and arguments) and the older apps' «scope». The first that gives a token is kept with
its endpoint in the data folder (mode 600) and used until Podimo refuses it: then it logs in again, once. A
wrong password stops the tries at once (another way would only send it again). The token goes as it is, with
no «Bearer», and neither it nor the password is ever written to the log.

What can be asked without the account: the search of podcasts (publicSearchPodcasts, region es). The
episodes of a podcast and their audio need it. There is no «my podcasts» to read (Atalaya keeps its own list,
podcasts.py) and no listening position (kept by Atalaya's episodes).

Few requests and kept: a podcast's episodes six hours, a search one hour, two requests at once at most,
with short timeouts. Cloudflare in front of Podimo turns away datacentres; the house is residential.

An episode's audio is a signed HLS playlist on media-cdn-episodes.podimo.com that expires (`Expires=` in it):
it is asked again just before playing when the kept one is about to run out. Only https addresses on
podimo.com hosts are ever handed to a player. The only login Podimo lets through today is the website's
(Cloudflare turns away the apps' headers with a 403, which is left as it is), and its episode lists come
with their addresses empty, Premium or not: then each episode's audio is asked as Podimo's own web player
(open.podimo.com) asks it, `playbackByPodcastEpisode`, on the same endpoint and with the same token.

Errors are short codes the page says in words: no_account, login_failed, unavailable, not_found, premium.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import html
import json
import os
import re
import secrets
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

import aiohttp

from .hub import log

PAGE = 20  # episodes asked at once
MAX_PAGES = 50  # of a podcast, at most (a thousand episodes)
EPISODES_SECONDS = 6 * 3600.0
SEARCH_SECONDS = 3600.0
TOKEN_DAYS = 5  # a token older than this is replaced before it is refused (podimo-rs does the same)
EXPIRY_MARGIN = 600.0  # an audio address that runs out sooner than this is asked for again
MAX_QUERY = 120
DESCRIPTION = 1500
TIMEOUT = aiohttp.ClientTimeout(total=20, connect=8)

GATEWAY = "https://graphql.pdm-gateway.com/graphql"
OLD = "https://podimo.com/graphql"
WEBSITE = "https://graphql.podimo.com/graphql"

APP_HEADERS = {
    "user-os": "android",
    "user-agent": "Podimo/2.45.1 build 566/Android 33",
    "user-version": "2.45.1",
    "user-locale": "es-ES",
}
WEB_HEADERS = {
    "user-os": "web",
    "web-version": "2.0.1",
    "user-agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) "
    "Chrome/131.0 Safari/537.36",
}

ID = re.compile(r"[\w-]{1,40}", re.ASCII)
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
SLUG = re.compile(r"[a-z0-9][a-z0-9-]{0,99}")

_LOGIN_APP = """query AuthorizationAuthorize($email: String!, $password: String!, $locale: String) {
  tokenWithCredentials(email: $email, password: $password, locale: $locale) { token } }"""
_LOGIN_WEB = """query LoginWithEmail($email: String!, $password: String!, $source: UserSource) {
  tokenWithCredentials(email: $email, password: $password, source: $source) { token } }"""
_LOGIN_SCOPE = """query AuthorizationAuthorize($email: String!, $password: String!, $scope: String) {
  tokenWithCredentials(email: $email, password: $password, scope: $scope) { token } }"""


@dataclass(frozen=True)
class Way:
    """One way of logging in: where, as whom (the app or the website) and with which arguments."""

    url: str
    client: str  # "app" | "web": the headers every later request goes with
    query: str
    extra: tuple[tuple[str, str], ...]


LOGINS = (
    Way(GATEWAY, "app", _LOGIN_APP, (("locale", "es-ES"),)),  # podimo-rs PR #93, 2026-12-12
    Way(OLD, "app", _LOGIN_APP, (("locale", "es-ES"),)),
    Way(WEBSITE, "web", _LOGIN_WEB, (("source", "WEB"),)),  # the website's bundle
    Way(OLD, "app", _LOGIN_SCOPE, (("scope", "MOBILE"),)),  # podimo-dl, June 2026
)

_SEARCH = """query PublicSearchPodcasts($search: PublicResourceSearchInput!) {
  publicSearchPodcasts(search: $search) { items { ...SearchPodcastFields } } }
fragment SearchPodcastFields on PublicPodcastResource { id slug title authorName
  episodesSummary { episodeCount(excludeTrailers: true) } images { cover { url } } }"""

_EPISODES = """query ChannelEpisodesQuery($podcastId: String!, $limit: Int!, $offset: Int!,
    $sorting: PodcastEpisodeSorting) {
  episodes: podcastEpisodes(podcastId: $podcastId, converted: true, published: true, limit: $limit,
    offset: $offset, sorting: $sorting) { ...EpisodeBase }
  podcast: podcastById(podcastId: $podcastId) { title description webAddress authorName language
    images { coverImageUrl } } }
fragment EpisodeBase on PodcastEpisode { id artist podcastName imageUrl description datetime publishDatetime
  title audio { url duration } streamMedia { duration url } }"""


# What Podimo's own web player (open.podimo.com) asks to play an episode, on the website's endpoint: the
# episode lists asked with the website's headers come with their audio addresses empty.
_PLAYBACK = """query PlaybackByPodcastEpisodeQuery($podcastId: ID!, $episodeId: ID!) {
  playbackByPodcastEpisode(podcastId: $podcastId, episodeId: $episodeId) {
    duration track { __typename ... on MediaTrack { url } } } }"""


class PodimoError(ValueError):
    """What Podimo could not give; the message is a short code the page says in words."""


class _Refused(Exception):
    """Podimo did not take the token (HTTP 401, or a GraphQL «unauthorized»)."""


# -- reading what Podimo says ------------------------------------------------------------------------


def plain(value: Any, limit: int) -> str | None:
    """Text without its HTML, its spaces folded, cut at `limit`."""
    if not isinstance(value, str):
        return None
    text = re.sub(r"<\s*(br|/p|/li)\b[^>]*>", "\n", value, flags=re.IGNORECASE)
    text = html.unescape(re.sub(r"<[^>]+>", " ", text))
    lines = [" ".join(line.split()) for line in text.splitlines()]
    text = "\n".join(line for line in lines if line)
    if len(text) > limit:
        text = text[: limit - 1].rsplit(" ", 1)[0].rstrip(" ,.;:") + "…"
    return text or None


def podimo_url(value: Any, *, hosts: tuple[str, ...] = ("podimo.com",)) -> str | None:
    """An https address on one of Podimo's hosts, or None: nothing else reaches a player or a page."""
    if not isinstance(value, str) or len(value) > 4000:
        return None
    try:
        parts = urlsplit(value)
        odd = parts.username is not None or parts.password is not None or parts.port is not None
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or odd or not any(host == h or host.endswith(f".{h}") for h in hosts):
        return None
    return value


def stream_url(value: Any) -> str | None:
    """An audio address Podimo's playback gave: https on a public name (a podcast's own publisher hosts many of
    them, sdmedia.playser.cadenaser.com for the SER's), never an IP, a local name, a port or a user."""
    if not isinstance(value, str) or len(value) > 4000:
        return None
    try:
        parts = urlsplit(value)
        odd = parts.username is not None or parts.password is not None or parts.port is not None
    except ValueError:
        return None
    host = (parts.hostname or "").lower().rstrip(".")
    if parts.scheme != "https" or odd or "." not in host or not re.fullmatch(r"[a-z0-9.-]+", host):
        return None
    if re.fullmatch(r"[0-9.]+", host) or host.endswith((".local", ".lan", ".home", ".internal", ".localhost", ".arpa")):
        return None
    return value


def expires(url: str) -> float | None:
    """When a signed address runs out (its `Expires=` epoch), if it says."""
    found = parse_qs(urlsplit(url).query).get("Expires") or re.findall(r"[?&~]Expires=(\d{9,11})", url)
    try:
        return float(found[0]) if found else None
    except ValueError:
        return None


def when(value: Any) -> int | None:
    """An ISO date (with or without its Z) as epoch seconds."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value / 1000 if value > 1e12 else value)
    if not isinstance(value, str) or not value:
        return None
    try:
        moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return int(moment.timestamp())


def seconds(*values: Any) -> int | None:
    for value in values:
        if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
            return int(value)
    return None


def podcast_of(raw: Any) -> dict[str, Any] | None:
    """A podcast as the search gives it: {podimo, slug, title, author, cover, count}."""
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not ID.fullmatch(raw["id"]):
        return None
    slug = raw.get("slug") if isinstance(raw.get("slug"), str) and SLUG.fullmatch(raw["slug"]) else None
    cover = podimo_url(((raw.get("images") or {}).get("cover") or {}).get("url"))
    count = (raw.get("episodesSummary") or {}).get("episodeCount")
    return {
        "podimo": raw["id"],
        "slug": slug,
        "title": plain(raw.get("title"), 120) or raw["id"],
        "author": plain(raw.get("authorName"), 80),
        "cover": cover,
        "count": count if isinstance(count, int) else None,
    }


def episode_of(raw: Any, podcast_id: str, podcast: dict[str, Any]) -> dict[str, Any] | None:
    """An episode as the page draws it, and (apart, `_audio`) where its audio is: never sent to a page."""
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not ID.fullmatch(raw["id"]):
        return None
    stream = raw.get("streamMedia") or {}
    audio = raw.get("audio") or {}
    hls = podimo_url(stream.get("url"))
    return {
        "id": f"pd:{raw['id']}",
        "podcast": f"pdp:{podcast_id}",
        "podcast_title": plain(raw.get("podcastName"), 120) or podcast.get("title"),
        "title": plain(raw.get("title"), 200) or "",
        "cover": podimo_url(raw.get("imageUrl")) or podcast.get("cover"),
        "published": when(raw.get("publishDatetime")) or when(raw.get("datetime")),
        "seconds": seconds(stream.get("duration"), audio.get("duration")),
        "description": plain(raw.get("description"), DESCRIPTION),
        # Nothing to play with this account: Podimo's Premium (unverified: what a free account is given).
        "premium": hls is None and podimo_url(audio.get("url")) is None,
        "_audio": hls or podimo_url(audio.get("url")),
    }


def _shape(value: Any) -> str:
    """What an audio address looks like, for the log: missing, or its host and the first part of its path."""
    if not isinstance(value, dict):
        return "no-field" if value is None else type(value).__name__
    url = value.get("url")
    if not isinstance(url, str) or not url:
        return "no-url"
    try:
        parts = urlsplit(url)
    except ValueError:
        return "bad-url"
    first = parts.path.strip("/").split("/", 1)[0][:20]
    return f"{parts.scheme}://{parts.hostname}/{first}…"


def _audible(data: dict[str, Any]) -> bool:
    """Whether any episode of an answer has an address to play."""
    for raw in data.get("episodes") or []:
        if isinstance(raw, dict):
            for key in ("streamMedia", "audio"):
                if podimo_url((raw.get(key) or {}).get("url")):
                    return True
    return False


def public(item: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in item.items() if not k.startswith("_")}


def link_of(raw: str) -> tuple[str, str] | None:
    """What a pasted podcast link names: ("slug", …) from podimo.com/es/shows/<slug>, ("id", …) from a uuid."""
    value = raw.strip()
    if UUID.fullmatch(value.lower()):
        return ("id", value.lower())
    if "podimo" not in value.lower():
        return None
    url = value if "://" in value else f"https://{value}"
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    host = (parts.hostname or "").lower()
    if parts.scheme not in ("http", "https") or not (host == "podimo.com" or host.endswith(".podimo.com")):
        return None
    path = [piece for piece in parts.path.split("/") if piece]
    for n, piece in enumerate(path):
        nxt = path[n + 1].lower() if n + 1 < len(path) else ""
        if piece in ("shows", "show", "podcast", "podcasts") and nxt:
            if UUID.fullmatch(nxt):
                return ("id", nxt)
            if SLUG.fullmatch(nxt):
                return ("slug", nxt)
    return None


# -- the account ------------------------------------------------------------------------------------


class Podimo:
    """The house's Podimo account: login, its token kept, and the few questions Atalaya asks."""

    demo = False

    def __init__(
        self,
        email: str = "",
        password: str = "",
        token_path: Path | None = None,
        *,
        session: Callable[[], aiohttp.ClientSession] | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.email = email.strip()
        self._password = password
        self.token_path = token_path
        self.clock = clock
        self._session_factory = session
        self._session: aiohttp.ClientSession | None = None
        self._slots = asyncio.Semaphore(2)
        self._login_lock = asyncio.Lock()
        self._token: str | None = None
        self._url, self._client = OLD, "app"
        self._token_at = 0.0
        self._unique = secrets.token_hex(8)  # the app's «user-unique-id»: one per start, as a fresh install
        self._episodes: dict[tuple[str, int], tuple[float, dict[str, Any], list[dict[str, Any]]]] = {}
        self._searches: dict[str, tuple[float, list[dict[str, Any]]]] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._errors_seen: list[str] = []  # the last answer's GraphQL errors, short, for the log only
        self._playback: dict[str, tuple[float, str | None, float | None]] = {}  # episode -> (until, url, seconds)
        self._read_token()

    @property
    def account(self) -> bool:
        return bool(self.email and self._password)

    @property
    def _account_key(self) -> str:
        return hashlib.sha256(self.email.lower().encode()).hexdigest()[:16]

    def session(self) -> aiohttp.ClientSession:
        if self._session_factory is not None:
            return self._session_factory()
        if self._session is None or self._session.closed:
            self._session = aiohttp.ClientSession(timeout=TIMEOUT)
        return self._session

    async def close(self) -> None:
        if self._session is not None and not self._session.closed:
            await self._session.close()

    # -- the token, kept ---------------------------------------------------------------------------

    def _read_token(self) -> None:
        if self.token_path is None or not self.account or not self.token_path.exists():
            return
        try:
            kept = json.loads(self.token_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(kept, dict) or kept.get("account") != self._account_key:
            return  # another account's, from before the options changed
        if not isinstance(kept.get("token"), str) or kept.get("url") not in (GATEWAY, OLD, WEBSITE):
            return
        self._token, self._url = kept["token"], kept["url"]
        self._client = "web" if kept.get("client") == "web" else "app"
        self._token_at = float(kept.get("at") or 0)

    def _keep_token(self) -> None:
        if self.token_path is None:
            return
        kept = {
            "account": self._account_key,
            "token": self._token,
            "url": self._url,
            "client": self._client,
            "at": self._token_at,
        }
        try:
            self.token_path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.token_path.with_suffix(".tmp")
            with contextlib.suppress(FileNotFoundError):
                temporary.unlink()
            descriptor = os.open(temporary, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(descriptor, "w", encoding="utf-8") as file:
                json.dump(kept, file)
            temporary.replace(self.token_path)
        except OSError as error:
            log.warning("podimo: could not keep the token: %s", type(error).__name__)

    def _forget_token(self) -> None:
        self._token = None
        if self.token_path is not None:
            with contextlib.suppress(OSError):
                self.token_path.unlink()

    # -- asking ------------------------------------------------------------------------------------

    def _headers(self, client: str, token: str | None) -> dict[str, str]:
        headers = {"content-type": "application/json", "accept": "application/json"}
        headers.update(WEB_HEADERS if client == "web" else {**APP_HEADERS, "user-unique-id": self._unique})
        if token:
            headers["authorization"] = token  # as it is: Podimo takes no «Bearer»
        return headers

    async def _post(
        self, url: str, client: str, query: str, variables: dict[str, Any], token: str | None = None
    ) -> tuple[int, dict[str, Any]]:
        """(HTTP status, the JSON answer); a failure to reach Podimo raises PodimoError("unavailable")."""
        body = {"query": query, "variables": variables}
        try:
            async with (
                self._slots,
                self.session().post(url, json=body, headers=self._headers(client, token), timeout=TIMEOUT) as answer,
            ):
                status = answer.status
                try:
                    found = await answer.json(content_type=None)
                except (ValueError, aiohttp.ContentTypeError):
                    found = {}
        except (aiohttp.ClientError, TimeoutError) as error:
            log.info("podimo: %s did not answer (%s)", urlsplit(url).hostname, type(error).__name__)
            raise PodimoError("unavailable") from error
        return status, found if isinstance(found, dict) else {}

    @staticmethod
    def _errors(found: dict[str, Any]) -> list[dict[str, Any]]:
        errors = found.get("errors")
        return [e for e in errors if isinstance(e, dict)] if isinstance(errors, list) else []

    @staticmethod
    def _code(error: dict[str, Any]) -> str:
        extensions = error.get("extensions") or {}
        exception = extensions.get("exception") or {}
        return str(exception.get("code") or extensions.get("code") or "").lower()

    @classmethod
    def _unauthorized(cls, found: dict[str, Any]) -> bool:
        return any(
            cls._code(e) in ("unauthorized", "unauthenticated") or "authentication" in str(e.get("message")).lower()
            for e in cls._errors(found)
        )

    @classmethod
    def _malformed(cls, found: dict[str, Any]) -> bool:
        """Errors about the question itself (an argument this endpoint does not know): another way may do."""
        for error in cls._errors(found):
            message = str(error.get("message") or "")
            if cls._code(error) in ("graphql_validation_failed", "graphql_parse_failed") or re.match(
                r"(Unknown argument|Cannot query field|Unknown type|Variable \"|Field \"|Syntax Error)", message
            ):
                return True
        return False

    async def login(self) -> None:
        """Try each way in turn; keep the first token given. A wrong password stops at once."""
        if not self.account:
            raise PodimoError("no_account")
        reached = False
        for way in LOGINS:
            variables = {"email": self.email, "password": self._password, **dict(way.extra)}
            try:
                status, found = await self._post(way.url, way.client, way.query, variables)
            except PodimoError:
                continue  # not reached: the next way may be
            if status == 401:
                raise PodimoError("login_failed")
            if status != 200:
                log.info("podimo: logging in at %s answered %s", urlsplit(way.url).hostname, status)
                continue
            reached = True
            token = ((found.get("data") or {}).get("tokenWithCredentials") or {}).get("token")
            if isinstance(token, str) and token:
                self._token, self._url, self._client, self._token_at = token, way.url, way.client, self.clock()
                self._keep_token()
                log.info("podimo: logged in at %s", urlsplit(way.url).hostname)
                return
            if self._malformed(found):
                continue
            raise PodimoError("login_failed")  # an answer about the account: the next way would say the same
        raise PodimoError("unavailable" if not reached else "login_failed")

    async def ask(self, query: str, variables: dict[str, Any], way: tuple[str, str] | None = None) -> dict[str, Any]:
        """A question that needs the account: logs in when needed, and once more when the token is refused.
        `way` (endpoint, headers) asks somewhere other than where the login was."""
        if not self.account:
            raise PodimoError("no_account")
        for attempt in (1, 2):
            async with self._login_lock:
                if self._token and self.clock() - self._token_at > TOKEN_DAYS * 86400:
                    self._forget_token()
                if not self._token:
                    await self.login()
                token = self._token
            try:
                url, client = way or (self._url, self._client)
                return await self._answer(url, client, query, variables, token)
            except _Refused:
                if attempt == 2:
                    raise PodimoError("login_failed") from None
                async with self._login_lock:
                    if self._token == token:
                        log.info("podimo: the token was refused; logging in again")
                        self._forget_token()
        raise PodimoError("unavailable")  # not reached

    async def _answer(
        self, url: str, client: str, query: str, variables: dict[str, Any], token: str | None
    ) -> dict[str, Any]:
        status, found = await self._post(url, client, query, variables, token)
        if status == 401 or (token and self._unauthorized(found)):
            raise _Refused
        if status != 200:
            log.info("podimo: %s answered %s", urlsplit(url).hostname, status)
            raise PodimoError("unavailable")
        data = found.get("data")
        self._errors_seen = [
            f"{self._code(e) or '-'}:{str(e.get('message'))[:80]}@{'.'.join(map(str, e.get('path') or []))}"
            for e in self._errors(found)[:3]
        ]
        if self._errors(found):
            messages = " ".join(str(e.get("message")) for e in self._errors(found)).lower()
            if "not found" in messages or "not_found" in messages:
                raise PodimoError("not_found")
            if not isinstance(data, dict) or not any(v is not None for v in data.values()):
                log.info("podimo: an error answered: %s", messages[:200])
                raise PodimoError("unavailable")
        if not isinstance(data, dict):
            raise PodimoError("unavailable")
        return data

    # -- what is asked -----------------------------------------------------------------------------

    def _lock(self, key: str) -> asyncio.Lock:
        return self._locks.setdefault(key, asyncio.Lock())

    async def search(self, text: str) -> list[dict[str, Any]]:
        """Podcasts that match, as Podimo's own search finds them in Spain (no account needed)."""
        key = " ".join(text.lower().split())[:MAX_QUERY]
        if not key:
            return []
        async with self._lock(f"search:{key}"):
            kept = self._searches.get(key)
            if kept and kept[0] > time.monotonic():
                return kept[1]
            variables = {"search": {"query": key, "region": "es", "limit": 20, "offset": 0}}
            data = None
            for url, client in ((WEBSITE, "web"), (OLD, "app")):
                try:
                    data = await self._answer(url, client, _SEARCH, variables, None)
                    break
                except (PodimoError, _Refused):
                    continue
            if data is None:
                raise PodimoError("unavailable")
            items = ((data.get("publicSearchPodcasts") or {}).get("items")) or []
            found = [one for raw in items if (one := podcast_of(raw))]
            self._searches = {k: v for k, v in self._searches.items() if v[0] > time.monotonic()}
            while len(self._searches) >= 128:
                self._searches.pop(next(iter(self._searches)))
            self._searches[key] = (time.monotonic() + SEARCH_SECONDS, found)
            return found

    async def by_slug(self, slug: str) -> dict[str, Any] | None:
        """The podcast of a show page's address (podimo.com/es/shows/<slug>), found through the search."""
        found = await self.search(slug.replace("-", " "))
        return next((one for one in found if one["slug"] == slug), None)

    async def page(
        self, podcast_id: str, offset: int = 0, *, fresh: bool = False
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """A podcast ({title, author, cover, description, web}) and PAGE of its episodes from `offset`, newest first."""
        if not ID.fullmatch(podcast_id) or offset < 0 or offset >= PAGE * MAX_PAGES:
            raise PodimoError("not_found")
        key = (podcast_id, offset)
        async with self._lock(f"page:{podcast_id}:{offset}"):
            kept = self._episodes.get(key)
            if kept and kept[0] > time.monotonic() and not fresh:
                return kept[1], kept[2]
            variables = {"podcastId": podcast_id, "limit": PAGE, "offset": offset, "sorting": "PUBLISHED_DESCENDING"}
            data = await self.ask(_EPISODES, variables)
            raw = data.get("podcast")
            if not isinstance(raw, dict) and not data.get("episodes"):
                raise PodimoError("not_found")
            raw = raw if isinstance(raw, dict) else {}
            podcast = {
                "podimo": podcast_id,
                "title": plain(raw.get("title"), 120),
                "author": plain(raw.get("authorName"), 80),
                "cover": podimo_url((raw.get("images") or {}).get("coverImageUrl")),
                "description": plain(raw.get("description"), DESCRIPTION),
                "web": podimo_url(raw.get("webAddress")),
            }
            episodes = [one for item in data.get("episodes") or [] if (one := episode_of(item, podcast_id, podcast))]
            if episodes and not _audible(data):
                # The website's login (the one Podimo lets in) lists the episodes with their addresses empty,
                # Premium or not: each one's audio is asked when it is played (playbackByPodcastEpisode).
                for one in episodes:
                    one["premium"] = False
            self._episodes[key] = (time.monotonic() + EPISODES_SECONDS, podcast, episodes)
            return podcast, episodes

    async def episodes(self, podcast_id: str, offset: int = 0) -> tuple[dict[str, Any], list[dict[str, Any]], bool]:
        """A page of episodes and whether there are more. A page that repeats the one before ends the list:
        an endpoint that ignores `offset` answers the first page again and again."""
        podcast, found = await self.page(podcast_id, offset)
        if offset > 0:
            _, before = await self.page(podcast_id, max(0, offset - PAGE))
            if {one["id"] for one in found} & {one["id"] for one in before}:
                return podcast, [], False
        return podcast, found, len(found) >= PAGE and offset + PAGE < PAGE * MAX_PAGES

    async def audio(self, podcast_id: str, episode: str, offset: int | None = None) -> dict[str, Any]:
        """The episode (with `_audio`, an address that lasts a while yet), asked again when the kept one runs out.

        `offset` is the page it was seen on; without it the first five pages are looked through. When the list
        gave no address (the website's login), the episode's playback is asked for it.
        """
        wanted = f"pd:{episode}"
        for at in [offset] if offset is not None else range(0, PAGE * 5, PAGE):
            _, found = await self.page(podcast_id, at)
            item = next((one for one in found if one["id"] == wanted), None)
            if item is None:
                if len(found) < PAGE:
                    break
                continue
            url = item.get("_audio")
            if url is None:
                return {**item, **await self.playback(podcast_id, episode)}
            end = expires(url)
            if end is None or end - self.clock() > EXPIRY_MARGIN:
                return item
            _, found = await self.page(podcast_id, at, fresh=True)
            item = next((one for one in found if one["id"] == wanted), None)
            if item is not None and item.get("_audio"):
                return item
            raise PodimoError("premium" if item is not None else "not_found")
        raise PodimoError("not_found")

    async def playback(self, podcast_id: str, episode: str) -> dict[str, Any]:
        """{"_audio", "seconds"?} of one episode as Podimo's web player asks it; kept until it runs out.
        Nothing to play (the account cannot, or an address that is not public https) is «premium»."""
        if not ID.fullmatch(podcast_id) or not ID.fullmatch(episode):
            raise PodimoError("not_found")
        kept = self._playback.get(episode)
        if kept and kept[0] > self.clock():
            if kept[1] is None:
                raise PodimoError("premium")
            return {"_audio": kept[1], **({"seconds": kept[2]} if kept[2] else {})}
        async with self._lock(f"playback:{episode}"):
            data = await self.ask(_PLAYBACK, {"podcastId": podcast_id, "episodeId": episode})
            raw = data.get("playbackByPodcastEpisode") or {}
            track = raw.get("track") if isinstance(raw, dict) else None
            url = stream_url((track or {}).get("url")) if isinstance(track, dict) else None
            length = seconds(raw.get("duration")) if isinstance(raw, dict) else None
            if url is None:
                log.info(
                    "podimo: no playback for %s: %s; errors: %s",
                    episode,
                    _shape(track),
                    "; ".join(self._errors_seen) or "none",
                )
                self._playback[episode] = (self.clock() + 600, None, None)
                raise PodimoError("premium")
            end = expires(url)
            until = min(end - EXPIRY_MARGIN, self.clock() + 3600) if end else self.clock() + 1800
            while len(self._playback) >= 256:
                self._playback.pop(next(iter(self._playback)))
            self._playback[episode] = (until, url, length)
            return {"_audio": url, **({"seconds": length} if length else {})}


# -- the demo house ----------------------------------------------------------------------------------


class DemoPodimo(Podimo):
    """Invented Spanish podcasts and their episodes, for the demo house: nothing is asked of Podimo."""

    demo = True

    _PODCASTS = (
        ("demo-cienciaencasa", "ciencia-en-casa", "Ciencia en casa", "Lucía Ferrer", 58, "física cocina química"),
        ("demo-historiasdeagua", "historias-de-agua", "Historias de agua", "Mar Ibarra", 112, "historia mar barcos"),
        ("demo-elultimodirecto", "el-ultimo-directo", "El último directo", "Dani y Bea", 203, "esports juegos humor"),
        ("demo-crimenesdelnorte", "crimenes-del-norte", "Crímenes del norte", "Iker Zubiri", 41, "true crime misterio"),
        ("demo-mesaparados", "mesa-para-dos", "Mesa para dos", "Carmen Ruiz", 77, "cocina recetas restaurantes"),
        ("demo-pensarmejor", "pensar-mejor", "Pensar mejor", "Andrés Gil", 95, "filosofía psicología ideas"),
    )
    _TITLES = {
        "demo-cienciaencasa": [
            "¿Por qué el pan se pone duro?",
            "La física de una sartén antiadherente",
            "El microondas no calienta de dentro afuera",
            "Hielo que arde: el metano del fondo del mar",
            "Cómo funciona de verdad un frigorífico",
        ],
        "demo-historiasdeagua": [
            "El galeón que se hundió dos veces",
            "Faros: la última luz de la costa",
            "Balleneros vascos en Terranova",
            "El canal que unió dos océanos",
        ],
        "demo-elultimodirecto": [
            "La final que nadie vio venir",
            "Hablamos con una caster de la LEC",
            "Speedruns: romper un juego en 4 minutos",
            "El ajedrez vuelve a estar de moda",
        ],
        "demo-crimenesdelnorte": [
            "La desaparición de la casa del puerto",
            "El caso de las cartas sin remite",
            "Un robo en el museo de Bilbao",
        ],
        "demo-mesaparados": [
            "Lentejas como las de la abuela",
            "Tres restaurantes donde comer con niños",
            "El secreto de una buena tortilla",
        ],
        "demo-pensarmejor": [
            "Decidir con poca información",
            "Por qué recordamos mal",
            "La trampa de estar siempre ocupado",
        ],
    }

    def __init__(self, **options: Any) -> None:
        super().__init__("demo@atalaya.local", "demo", None, **options)

    @property
    def account(self) -> bool:
        return True

    async def search(self, text: str) -> list[dict[str, Any]]:
        words = [w for w in text.lower().split() if w]
        found = []
        for pid, slug, title, author, count, about in self._PODCASTS:
            haystack = f"{title} {author} {about} {slug}".lower()
            if not words or any(w in haystack for w in words):
                found.append(
                    {"podimo": pid, "slug": slug, "title": title, "author": author, "cover": None, "count": count}
                )
        return found

    async def page(
        self, podcast_id: str, offset: int = 0, *, fresh: bool = False
    ) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        row = next((p for p in self._PODCASTS if p[0] == podcast_id), None)
        if row is None:
            raise PodimoError("not_found")
        pid, slug, title, author, count, about = row
        podcast = {
            "podimo": pid,
            "title": title,
            "author": author,
            "cover": None,
            "description": f"{title}, con {author}: {about.replace(' ', ', ')}. Un episodio nuevo cada semana.",
            "web": f"https://podimo.com/es/shows/{slug}",
        }
        titles = self._TITLES.get(pid, ["Episodio"])
        now = self.clock()
        shift = sum(map(ord, pid)) % 5
        episodes = []
        for n in range(offset, min(count, offset + PAGE)):
            name = titles[n % len(titles)] if n < len(titles) else f"{titles[n % len(titles)]} (parte {n // 3 + 1})"
            episodes.append(
                {
                    "id": f"pd:{pid}-{n}",
                    "podcast": f"pdp:{pid}",
                    "podcast_title": title,
                    "title": name,
                    "cover": None,
                    "published": int(now - (n * 7 + shift) * 86400 - 3600 * (shift + 2)),
                    "seconds": 1500 + ((n * 7919 + shift * 613) % 2700),
                    "description": f"{name}. {author} lo cuenta en {title} con calma y con invitados. "
                    "Un episodio inventado para la casa de demostración.",
                    "premium": n % 4 == 3,
                    "_audio": None,
                }
            )
        return podcast, episodes

    async def audio(self, podcast_id: str, episode: str, offset: int | None = None) -> dict[str, Any]:
        for at in range(0, PAGE * 5, PAGE):
            _, found = await self.page(podcast_id, at)
            item = next((one for one in found if one["id"] == f"pd:{episode}"), None)
            if item is not None:
                return item
        raise PodimoError("not_found")
