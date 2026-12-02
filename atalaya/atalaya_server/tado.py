"""tado° in the cloud: when the heating worked and how hard, which a tado X over Matter does not say.

Home Assistant reaches a tado X thermostat over Matter, and Matter carries its
temperature, set point and mode, but not its heating power nor whether it calls
for heat. tado's own cloud has both: per day, when each room called for heat and
how hard (NONE, LOW, MEDIUM, HIGH, the three greys of tado's app), and each room's
heating power right now.

Linking: the owner signs in on tado's own page (an OAuth device code). Atalaya
never sees the password and keeps only the refresh token, in its data folder.
tado's refresh tokens are single use, so each new one is written at once.

Quota: tado allows 100 requests a day to an account without its Auto-Assist
subscription (20 000 with it). Every answer says how many are left (the RateLimit
header), so the requests are spread over what is left of the day, keeping a
reserve for the owner's other apps: about every 20 minutes without Auto-Assist,
every minute with it. Past days do not change and are kept for good.

When a day's report cannot be had (an error, or the quota), the samples of each
room's heating power taken along the day stand in for it, and when there are none
either, spending.py works the heating out from the thermostat's set point.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta, tzinfo
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import aiohttp

log = logging.getLogger("atalaya")

CLIENT_ID = "1bb50063-6b0c-4d11-bd99-387f4a91cc46"  # tado's public client for the device code flow
AUTHORIZE_URL = "https://login.tado.com/oauth2/device_authorize"
TOKEN_URL = "https://login.tado.com/oauth2/token"  # noqa: S105 - a URL, not a secret
MY_API = "https://my.tado.com/api/v2"
HOPS_API = "https://hops.tado.com"
EIQ_API = "https://energy-insights.tado.com/api"  # Energy IQ: the gas tariff, and tado's estimate of the gas
ENERGY_CACHE = 6 * 3600
TIMEOUT = 20
HEADERS = {"Referer": "https://app.tado.com/", "User-Agent": "Atalaya"}

RESERVE = 20  # requests a day left for the owner's other apps
MIN_INTERVAL = 60  # with Auto-Assist's 20 000 a day: today's heating a minute behind at most
MAX_INTERVAL = 2 * 3600
FIRST_INTERVAL = 20 * 60  # before tado has said how many requests are left
BACKFILL_PER_HOUR = 6  # past days fetched in an hour, so a month of them does not eat a day's quota
SAMPLE_DAYS = 40

LOW, MEDIUM, HIGH = 0.33, 0.67, 1.0
LEVELS = {"NONE": 0.0, "LOW": LOW, "MEDIUM": MEDIUM, "HIGH": HIGH}

Segment = list[float]  # [from, to, level]


class TadoError(Exception):
    pass


def power_level(percentage: float | None) -> float:
    """A heating power in % as one of tado's three strengths (0 when it rests)."""
    if percentage is None or percentage <= 0:
        return 0.0
    if percentage <= 100 / 3:
        return LOW
    if percentage <= 200 / 3:
        return MEDIUM
    return HIGH


def _when(text: str) -> float:
    return datetime.fromisoformat(text.replace("Z", "+00:00")).timestamp()


def _level(value: Any) -> float:
    if isinstance(value, str):
        return LEVELS.get(value.upper(), 0.0)
    if isinstance(value, dict):  # {"percentage": 40} in some answers
        value = value.get("percentage")
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return power_level(float(value))
    return 0.0


def merge(segments: list[Segment]) -> list[Segment]:
    """Sorted, without the idle ones, and with touching segments of one level joined."""
    out: list[Segment] = []
    for since, until, level in sorted(segments):
        if until <= since or level <= 0:
            continue
        if out and abs(out[-1][1] - since) < 1 and out[-1][2] == level:
            out[-1][1] = max(out[-1][1], until)
        else:
            out.append([since, until, level])
    return out


def parse_day_report(report: dict[str, Any]) -> list[Segment]:
    """When a room called for heat in a day report, and how hard: [[from, to, level]]."""
    intervals = ((report.get("callForHeat") or {}).get("dataIntervals")) or []
    segments = []
    for item in intervals:
        try:
            segments.append([_when(item["from"]), _when(item["to"]), _level(item.get("value"))])
        except (KeyError, TypeError, ValueError):
            continue
    return merge(segments)


def samples_to_segments(samples: list[list[float]], start: float, end: float, gap: float) -> list[Segment]:
    """Samples [when, level] as segments: each holds until the next one, or for `gap` at most."""
    segments = []
    for index, (when, level) in enumerate(samples):
        until = samples[index + 1][0] if index + 1 < len(samples) else when + gap
        until = min(until, when + gap, end)
        since = max(when, start)
        if until > since:
            segments.append([since, until, level])
    return merge(segments)


def _first(data: dict[str, Any], *keys: str) -> Any:
    for key in keys:
        if data.get(key) is not None:
            return data[key]
    return None


def parse_energy(answer: dict[str, Any]) -> dict[str, Any] | None:
    """tado's estimate of a month's gas from an Energy IQ answer, whichever of its shapes it comes in."""
    details = answer.get("details") if isinstance(answer.get("details"), dict) else {}
    source = {**answer, **details}
    consumption = _first(source, "totalConsumption", "consumption")
    cents = _first(source, "totalCostInCents", "costInCents")
    cost = _first(source, "totalCost", "cost")
    if isinstance(consumption, dict):
        consumption = _first(consumption, "value", "amount")
    if cents is not None:
        cost = float(cents) / 100
    if consumption is None and cost is None:
        return None
    return {
        "consumption": float(consumption) if isinstance(consumption, (int, float)) else None,
        "unit": str(_first(source, "unit", "consumptionUnit") or "m3"),
        "cost": float(cost) if isinstance(cost, (int, float)) else None,
        "currency": str(_first(source, "currency") or "EUR"),
    }


def parse_rate_limit(header: str | None) -> tuple[int | None, int | None]:
    """(requests left, seconds until they are renewed) from `"perday";r=57;t=1301`."""
    if not header:
        return None, None
    left = re.search(r"\br=(\d+)", header)
    reset = re.search(r"\bt=(\d+)", header)
    return (int(left.group(1)) if left else None, int(reset.group(1)) if reset else None)


def pace(remaining: int | None, reset_seconds: float | None, per_round: int) -> float:
    """Seconds between two rounds of requests so that what is left lasts until it is renewed."""
    if remaining is None or reset_seconds is None:
        return FIRST_INTERVAL
    budget = remaining - RESERVE
    if budget < per_round:
        return max(MIN_INTERVAL, min(float(reset_seconds) + 60, 6 * 3600))
    return max(MIN_INTERVAL, min(MAX_INTERVAL, reset_seconds / (budget / per_round)))


def _normal(text: str) -> str:
    table = str.maketrans("áéíóúüñ", "aeiouun")
    return re.sub(r"[^a-z0-9]+", " ", text.lower().translate(table)).strip()


def match_rooms(heaters: dict[str, list[str]], rooms: dict[str, str]) -> dict[str, str]:
    """Which tado room each heater is: by name (its area, its own name), or the only one with the only one."""
    if len(heaters) == 1 and len(rooms) == 1:
        return {next(iter(heaters)): next(iter(rooms))}
    found = {}
    for entity_id, labels in heaters.items():
        words = [_normal(label) for label in labels if label]
        for room_id, name in rooms.items():
            room = _normal(name)
            if room and any(room == word or room in word.split() or word == room for word in words):
                found[entity_id] = room_id
                break
    return found


class Tado:
    """A link to the owner's tado account, the day reports it gives and the samples taken along the day."""

    def __init__(self, folder: Path | None, zone: tzinfo | None = None) -> None:
        self.folder = folder
        self.zone = zone
        self.zone_from: Callable[[], tzinfo] | None = None  # the house's time zone, once Home Assistant says it
        self.refresh_token: str | None = None
        self.home_id: int | None = None
        self.home_name = ""
        self.rooms: dict[str, str] = {}
        self.day_report: bool | None = None  # whether tado gives day reports for this home
        self.days: dict[str, list[Segment]] = {}  # "room|2026-12-01" -> segments of a past day
        self.today: dict[str, tuple[float, str, list[Segment]]] = {}  # room -> (fetched at, date, segments)
        self.samples: dict[str, list[list[float]]] = {}  # room -> [[when, level]]
        self.pending: dict[str, Any] | None = None
        self.error: str | None = None
        self.remaining: int | None = None
        self.reset_at: float | None = None
        self.blocked_until = 0.0
        self.next_round = 0.0
        self._access: str | None = None
        self._expires = 0.0
        self._backfills: list[float] = []
        self._energy: dict[str, tuple[float, Any]] = {}
        self._lock = asyncio.Lock()
        self._http: aiohttp.ClientSession | None = None
        self._task: asyncio.Task[None] | None = None
        self._login: asyncio.Task[None] | None = None
        self._load()

    # -- the state on disk -------------------------------------------------------------

    def _path(self, name: str) -> Path | None:
        return self.folder / name if self.folder is not None else None

    def _read(self, name: str) -> Any:
        path = self._path(name)
        if path is None or not path.exists():
            return None
        try:
            return json.loads(path.read_text())
        except (OSError, ValueError) as error:
            log.warning("tado: could not read %s: %s", name, error)
            return None

    def _write(self, name: str, data: Any) -> None:
        path = self._path(name)
        if path is None:
            return
        temporary = path.with_suffix(".tmp")
        try:
            temporary.write_text(json.dumps(data, separators=(",", ":")))
            os.chmod(temporary, 0o600)
            temporary.replace(path)
        except OSError as error:
            log.warning("tado: could not write %s: %s", name, error)

    def _load(self) -> None:
        account = self._read("account.json") or {}
        self.refresh_token = account.get("refresh_token")
        self.home_id = account.get("home_id")
        self.home_name = account.get("home_name") or ""
        self.rooms = {str(k): str(v) for k, v in (account.get("rooms") or {}).items()}
        self.day_report = account.get("day_report")
        self.days = self._read("days.json") or {}
        self.samples = self._read("samples.json") or {}

    def _save_account(self) -> None:
        self._write(
            "account.json",
            {
                "refresh_token": self.refresh_token,
                "home_id": self.home_id,
                "home_name": self.home_name,
                "rooms": self.rooms,
                "day_report": self.day_report,
            },
        )

    # -- what the page sees ------------------------------------------------------------

    @property
    def linked(self) -> bool:
        return bool(self.refresh_token)

    def describe(self) -> dict[str, Any]:
        pending = self.pending if self.pending and self.pending["expires_at"] > time.time() else None
        return {
            "linked": self.linked,
            "home": self.home_name,
            "rooms": sorted(self.rooms.values()),
            "pending": {k: pending[k] for k in ("code", "url", "expires_at")} if pending else None,
            "error": self.error,
            "remaining": self.remaining,
        }

    # -- linking -------------------------------------------------------------------------

    def _session(self) -> aiohttp.ClientSession:
        if self._http is None or self._http.closed:
            self._http = aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT), headers=HEADERS)
        return self._http

    async def link(self) -> dict[str, Any]:
        """Ask tado for a code the owner confirms on tado's page; the link completes on its own once they do."""
        async with self._session().post(
            AUTHORIZE_URL, data={"client_id": CLIENT_ID, "scope": "offline_access"}
        ) as response:
            if response.status != 200:
                raise TadoError(f"tado refused to start the sign-in ({response.status})")
            answer = await response.json(content_type=None)
        code = answer["user_code"]
        url = answer.get("verification_uri_complete") or (
            f"{answer['verification_uri']}?{urlencode({'user_code': code})}"
        )
        self.pending = {
            "code": code,
            "url": url,
            "device_code": answer["device_code"],
            "interval": max(2, int(answer.get("interval") or 5)),
            "expires_at": time.time() + int(answer.get("expires_in") or 300),
        }
        self.error = None
        if self._login and not self._login.done():
            self._login.cancel()
        self._login = asyncio.create_task(self._await_login(self.pending))
        return self.describe()

    async def _await_login(self, pending: dict[str, Any]) -> None:
        params = {
            "client_id": CLIENT_ID,
            "device_code": pending["device_code"],
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
        }
        while time.time() < pending["expires_at"] and self.pending is pending:
            await asyncio.sleep(pending["interval"])
            try:
                async with self._session().post(TOKEN_URL, params=params) as response:
                    answer = await response.json(content_type=None)
                    status = response.status
            except (aiohttp.ClientError, TimeoutError, ValueError) as error:
                log.debug("tado: waiting for the sign-in: %s", error)
                continue
            if status == 200 and answer.get("refresh_token"):
                self._took(answer)
                self.pending = None
                try:
                    await self._discover()
                except (TadoError, aiohttp.ClientError, TimeoutError) as error:
                    self.error = str(error)
                    log.warning("tado: linked, but the home could not be read: %s", error)
                log.info("tado: linked to %s (%d rooms)", self.home_name or "a home", len(self.rooms))
                self.start()
                return
            if answer.get("error") not in ("authorization_pending", "slow_down"):
                self.error = str(answer.get("error_description") or answer.get("error") or status)
                self.pending = None
                return
        if self.pending is pending:
            self.pending = None

    def unlink(self) -> None:
        """Forget the account, its token and everything it gave."""
        if self._task:
            self._task.cancel()
            self._task = None
        self.refresh_token = None
        self._access = None
        self.home_id = None
        self.home_name = ""
        self.rooms = {}
        self.day_report = None
        self.days, self.today, self.samples = {}, {}, {}
        self.pending = None
        self.error = None
        for name in ("account.json", "days.json", "samples.json"):
            path = self._path(name)
            if path is not None:
                path.unlink(missing_ok=True)

    # -- requests ------------------------------------------------------------------------

    def _took(self, answer: dict[str, Any]) -> None:
        self._access = answer["access_token"]
        self._expires = time.time() + int(answer.get("expires_in") or 600) - 30
        if answer.get("refresh_token"):
            self.refresh_token = answer["refresh_token"]
            self._save_account()  # the old one no longer works: keep the new one before anything else

    async def _token(self) -> str:
        async with self._lock:
            if self._access and time.time() < self._expires:
                return self._access
            if not self.refresh_token:
                raise TadoError("tado is not linked")
            data = {"client_id": CLIENT_ID, "grant_type": "refresh_token", "refresh_token": self.refresh_token}
            async with self._session().post(TOKEN_URL, data=data) as response:
                answer = await response.json(content_type=None)
                if response.status in (400, 401):
                    self.error = "tado no longer accepts the link: link it again"
                    self.refresh_token = None
                    self._save_account()
                    raise TadoError(self.error)
                if response.status != 200:
                    raise TadoError(f"tado did not renew the session ({response.status})")
            self._took(answer)
            return self._access or ""

    async def _get(self, url: str, params: dict[str, str] | None = None) -> Any:
        if time.time() < self.blocked_until:
            raise TadoError("tado's daily quota is used up")
        for attempt in range(2):
            headers = {"Authorization": f"Bearer {await self._token()}"}
            async with self._session().get(url, params=params, headers=headers) as response:
                left, reset = parse_rate_limit(response.headers.get("RateLimit"))
                if left is not None:
                    self.remaining = left
                if reset is not None:
                    self.reset_at = time.time() + reset
                if response.status == 401 and attempt == 0:
                    self._access = None
                    continue
                if response.status == 429:
                    self.blocked_until = self.reset_at or time.time() + 3600
                    raise TadoError("tado's daily quota is used up")
                if response.status >= 400:
                    raise TadoError(f"tado answered {response.status} to {url.split('?')[0]}")
                return await response.json(content_type=None)
        raise TadoError("tado refused the session")

    async def _discover(self) -> None:
        me = await self._get(f"{MY_API}/me")
        homes = me.get("homes") or []
        if not homes:
            raise TadoError("the tado account has no home")
        self.home_id = int(homes[0]["id"])
        self.home_name = str(homes[0].get("name") or "")
        rooms = await self._get(f"{HOPS_API}/homes/{self.home_id}/rooms", {"ngsw-bypass": "true"})
        if isinstance(rooms, dict):
            rooms = rooms.get("rooms") or []
        self.rooms = {str(room["id"]): str(room.get("name") or room["id"]) for room in rooms if "id" in room}
        self._save_account()

    # -- the day reports and the samples -------------------------------------------------

    def _zone(self) -> tzinfo | None:
        return self.zone or (self.zone_from() if self.zone_from else None)

    def _date(self, when: float) -> date:
        return datetime.fromtimestamp(when, self._zone()).date()

    async def _report(self, room: str, day: date) -> list[Segment]:
        report = await self._get(
            f"{MY_API}/homes/{self.home_id}/zones/{room}/dayReport", {"date": day.isoformat(), "ngsw-bypass": "true"}
        )
        return parse_day_report(report or {})

    async def _round(self) -> None:
        """One round: today's report of every room, or, when tado gives none, every room's power now."""
        if not self.home_id:
            await self._discover()
        now = time.time()
        today = self._date(now)
        if self.day_report is not False:
            try:
                for room in self.rooms:
                    self.today[room] = (now, today.isoformat(), await self._report(room, today))
                if self.day_report is None:
                    self.day_report = True
                    self._save_account()
                return
            except TadoError as error:
                if self.day_report is None and "answered 4" in str(error):
                    log.info("tado: no day reports for this home (%s): sampling the heating power instead", error)
                    self.day_report = False
                    self._save_account()
                else:
                    raise
        rooms = await self._get(f"{HOPS_API}/homes/{self.home_id}/rooms", {"ngsw-bypass": "true"})
        if isinstance(rooms, dict):
            rooms = rooms.get("rooms") or []
        horizon = now - SAMPLE_DAYS * 86400
        for room in rooms:
            if "id" not in room:
                continue
            level = power_level((room.get("heatingPower") or {}).get("percentage"))
            series = [s for s in self.samples.get(str(room["id"]), []) if s[0] >= horizon]
            series.append([round(now), level])
            self.samples[str(room["id"])] = series
        self._write("samples.json", self.samples)

    def interval(self) -> float:
        reset = self.reset_at - time.time() if self.reset_at else None
        per_round = max(1, len(self.rooms)) if self.day_report is not False else 1
        return pace(self.remaining, reset, per_round)

    def start(self) -> None:
        """Keep today's heating up to date, at the pace the quota allows."""
        if self.linked and (self._task is None or self._task.done()):
            self._task = asyncio.create_task(self._run())

    async def _run(self) -> None:
        while self.linked:
            try:
                await self._round()
                self.error = None
            except (TadoError, aiohttp.ClientError, TimeoutError, ValueError, KeyError) as error:
                self.error = str(error) or type(error).__name__
                log.warning("tado: %s", self.error)
            wait = self.interval()
            self.next_round = time.time() + wait
            await asyncio.sleep(wait)

    async def close(self) -> None:
        for task in (self._task, self._login):
            if task:
                task.cancel()
                with contextlib.suppress(asyncio.CancelledError, Exception):
                    await task
        if self._http is not None:
            await self._http.close()

    async def _cached(self, key: str, fetch: Callable[[], Any]) -> Any:
        """An Energy IQ answer, asked for at most every few hours (and None when tado gives none)."""
        cached = self._energy.get(key)
        if cached and time.time() - cached[0] < ENERGY_CACHE:
            return cached[1]
        if not (self.linked and self.home_id) or time.time() < self.blocked_until:
            return cached[1] if cached else None
        try:
            value = await fetch()
        except (TadoError, aiohttp.ClientError, TimeoutError, ValueError, KeyError, TypeError) as error:
            log.info("tado: no %s: %s", key, error)
            value = None
        self._energy[key] = (time.time(), value)
        return value

    async def tariff(self) -> dict[str, Any] | None:
        """The gas tariff the owner gave tado: {"cents": per unit, "unit": "m3" or "kWh"}, the newest one."""

        async def fetch() -> dict[str, Any] | None:
            answer = await self._get(f"{EIQ_API}/homes/{self.home_id}/tariffs")
            tariffs = answer if isinstance(answer, list) else (answer or {}).get("tariffs") or []
            tariffs = [t for t in tariffs if isinstance(t, dict) and t.get("tariffInCents") is not None]
            if not tariffs:
                return None
            newest = max(tariffs, key=lambda t: str(t.get("startDate") or ""))
            return {"cents": float(newest["tariffInCents"]), "unit": str(newest.get("unit") or "kWh")}

        return await self._cached("tariff", fetch)

    async def energy(self, month: str) -> dict[str, Any] | None:
        """tado's own estimate of a month's gas ("2026-12"): {consumption, unit, cost, currency}, if it gives one."""

        async def fetch() -> dict[str, Any] | None:
            answer = await self._get(
                f"{EIQ_API}/homes/{self.home_id}/consumption", {"month": month, "ngsw-bypass": "true"}
            )
            if not isinstance(answer, dict):
                return None
            log.info("tado: Energy IQ for %s has %s", month, ", ".join(sorted(answer)))
            return parse_energy(answer)

        return await self._cached(f"energy|{month}", fetch)

    def _may_backfill(self) -> bool:
        now = time.time()
        self._backfills = [t for t in self._backfills if now - t < 3600]
        allowed = BACKFILL_PER_HOUR * (8 if (self.remaining or 0) > 1000 else 1)  # Auto-Assist: a month in an hour
        if len(self._backfills) >= allowed or now < self.blocked_until:
            return False
        return self.remaining is None or self.remaining > RESERVE + 10

    async def day(self, room: str, day: date) -> list[Segment] | None:
        """When the room called for heat that day, or None when tado has not said (spending.py estimates it)."""
        today = self._date(time.time())
        key = f"{room}|{day.isoformat()}"
        if day == today:
            fresh = self.today.get(room)
            if fresh and fresh[1] == day.isoformat():
                return fresh[2]
        elif day < today:
            if key in self.days:
                return self.days[key]
            if self.day_report is not False and self.linked and self.home_id and self._may_backfill():
                self._backfills.append(time.time())
                try:
                    segments = await self._report(room, day)
                except (TadoError, aiohttp.ClientError, TimeoutError, ValueError) as error:
                    log.debug("tado: no report for %s: %s", key, error)
                else:
                    self.days[key] = segments
                    self._write("days.json", self.days)
                    return segments
        else:
            return []
        samples = self.samples.get(room)
        if not samples:
            return None
        zone = self._zone()
        start = datetime(day.year, day.month, day.day, tzinfo=zone).timestamp()
        end = (datetime(day.year, day.month, day.day, tzinfo=zone) + timedelta(days=1)).timestamp()
        if samples[-1][0] < start or samples[0][0] > end:
            return None
        gap = max(self.interval(), MIN_INTERVAL) * 1.5
        return samples_to_segments(samples, start, min(end, time.time()), gap)
