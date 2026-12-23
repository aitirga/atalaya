"""The house's own electricity meter, hour by hour, from Datadis: the distributors' official platform.

Every Spanish distributor (e-distribución, i-DE, UFD...) puts the hourly curve of its smart meters at
datadis.es, for the holder of the contract, with an API of its own. It is the whole house's use, day
by day, a couple of days late: what the bills only say once a month. The owner signs up there (free,
with their NIF) and gives Atalaya the user and password in the app's options.

It allows the same question once a day and nothing older than two years, so the months are asked for
one by one, the newest first, and each answer is kept (data/energy/datadis.json). Only whole days are
kept. A refused password is not tried again until the app restarts, so the account is never locked.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import statistics
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import aiohttp

log = logging.getLogger("atalaya")

HOST = "https://datadis.es"
LOGIN = "/nikola-auth/tokens/login"
SUPPLIES = "/api-private/api/get-supplies-v2"
CONSUMPTION = "/api-private/api/get-consumption-data-v2"
TIMEOUT = 180  # it can take minutes to answer
AGAIN = 24.5 * 3600  # the same question is refused within a day
OLDEST_MONTHS = 23
PER_ROUND = 8
PAUSE = 15
SETTLED_DAYS = 12  # a month this long over is complete


class DatadisError(Exception):
    pass


def parse_curve(answer: Any) -> dict[str, list[float]]:
    """{"2026-12-01": [kWh of each hour]} from an answer: only days with all their hours (23 to 25)."""
    days: dict[str, dict[int, float]] = {}
    for row in (answer or {}).get("timeCurve") or [] if isinstance(answer, dict) else []:
        try:
            hour = int(str(row["time"]).split(":")[0])
            kwh = float(row["consumptionKWh"])
            day = datetime.strptime(row["date"], "%Y/%m/%d").date().isoformat()  # noqa: DTZ007 - a calendar day
        except (KeyError, TypeError, ValueError):
            continue
        if 1 <= hour <= 25 and 0 <= kwh < 50:  # the hour is the one that ends: 01:00 to 24:00
            days.setdefault(day, {})[hour] = kwh
    return {day: [round(hours[h], 3) for h in sorted(hours)] for day, hours in days.items() if len(hours) >= 23}


def months_back(today: date) -> list[str]:
    """This month and those before, as Datadis names them ("2026/12"), the newest first."""
    found, month = [], today.replace(day=1)
    for _ in range(OLDEST_MONTHS):
        found.append(month.strftime("%Y/%m"))
        month = (month - timedelta(days=1)).replace(day=1)
    return found


class Datadis:
    def __init__(
        self,
        user: str,
        password: str,
        path: Path | None = None,
        *,
        host: str = HOST,
        clock: Callable[[], float] = time.time,
        pause: float = PAUSE,
    ) -> None:
        self.user, self._password = user.strip(), password
        self.path, self.host, self.clock, self.pause = path, host, clock, pause
        self.days: dict[str, list[float]] = {}
        self.asked: dict[str, float] = {}  # month -> when it was last asked for
        self.supply: dict[str, Any] | None = None
        self.checked: float | None = None
        self.error: str | None = None
        self.refused = False
        self.on_change: Callable[[], None] = lambda: None
        if path is not None and path.exists():
            try:
                data = json.loads(path.read_text())
                self.days = {str(d): [float(v) for v in h] for d, h in (data.get("days") or {}).items()}
                self.asked = {str(m): float(t) for m, t in (data.get("asked") or {}).items()}
                self.supply, self.checked = data.get("supply"), data.get("checked")
            except (OSError, ValueError, TypeError, AttributeError) as error:
                log.warning("datadis: could not read %s: %s", path, error)

    @property
    def enabled(self) -> bool:
        return bool(self.user and self._password)

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        data = {"days": self.days, "asked": self.asked, "supply": self.supply, "checked": self.checked}
        try:
            temporary.write_text(json.dumps(data, separators=(",", ":")))
            os.chmod(temporary, 0o600)
            temporary.replace(self.path)
        except OSError as error:
            log.warning("datadis: could not write %s: %s", self.path, error)

    # -- what it says -----------------------------------------------------------------------------

    def kwh(self) -> dict[str, float]:
        return {day: round(sum(hours), 3) for day, hours in sorted(self.days.items())}

    def night_w(self) -> float | None:
        """What the house draws with everybody asleep: the middle of its nights' quietest hour, in W."""
        recent = [min(hours[1:6]) for _, hours in sorted(self.days.items())[-30:]]
        return round(statistics.median(recent) * 1000) if len(recent) >= 5 else None

    def describe(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "checked": self.checked,
            "error": self.error,
            "days": len(self.days),
            "until": max(self.days, default=None),
        }

    # -- asking -------------------------------------------------------------------------------------

    def due(self, today: date) -> list[str]:
        """The months to ask for now: those under way, and the old ones never asked for."""
        now, found = self.clock(), []
        for month in months_back(today):
            asked = self.asked.get(month)
            first = datetime.strptime(month, "%Y/%m").date()  # noqa: DTZ007 - a calendar month
            settled = (first + timedelta(days=32)).replace(day=1) + timedelta(days=SETTLED_DAYS)
            if self.supply and month < str(self.supply.get("since") or "")[:7]:
                break
            settling = asked is not None and datetime.fromtimestamp(asked).date() < settled  # noqa: DTZ006
            if asked is None or (settling and now - asked >= AGAIN):
                found.append(month)
        return found[:PER_ROUND]

    async def _login(self, http: aiohttp.ClientSession) -> str:
        async with http.post(self.host + LOGIN, data={"username": self.user, "password": self._password}) as response:
            text = (await response.text()).strip()
        if response.status == 200 and text:
            return text
        # It answers a wrong password with a 500 that says «Bad credentials».
        if response.status in (401, 403) or "bad credentials" in text.lower():
            self.refused = True
            raise DatadisError("refused")
        raise DatadisError(f"login {response.status}")

    async def _get(self, http: aiohttp.ClientSession, token: str, path: str, params: dict[str, Any]) -> Any:
        headers = {"Authorization": f"Bearer {token}", "Accept-Encoding": "identity"}
        async with http.get(self.host + path, params=params, headers=headers) as response:
            if response.status == 429:
                raise DatadisError("quota")
            if response.status >= 400:
                raise DatadisError(f"answer {response.status}")
            return await response.json(content_type=None)

    async def _find_supply(self, http: aiohttp.ClientSession, token: str) -> None:
        answer = await self._get(http, token, SUPPLIES, {})
        supplies = [s for s in (answer or {}).get("supplies") or [] if s.get("cups") and s.get("distributorCode")]
        if not supplies:
            raise DatadisError("no supply")
        # Of several, the one with a contract now, the newest.
        best = max(supplies, key=lambda s: (not s.get("validDateTo"), str(s.get("validDateFrom") or "")))
        if len(supplies) > 1:
            log.info("datadis: %d supplies, using the one ending in %s", len(supplies), str(best["cups"])[-6:])
        self.supply = {
            "cups": best["cups"],
            "distributor": best["distributorCode"],
            "point": best.get("pointType") or 5,
            "since": best.get("validDateFrom") or "",
        }

    async def check(self, today: date | None = None) -> int:
        """Ask for what is due; how many days it brought."""
        today = today or date.today()
        months = self.due(today)
        if not self.enabled or self.refused or not months:
            return 0
        brought = 0
        try:
            async with aiohttp.ClientSession(
                timeout=aiohttp.ClientTimeout(total=TIMEOUT), headers={"User-Agent": "Atalaya"}
            ) as http:
                token = await self._login(http)
                if self.supply is None:
                    await self._find_supply(http, token)
                    months = self.due(today)
                for index, month in enumerate(months):
                    if index:
                        await asyncio.sleep(self.pause)
                    self.asked[month] = self.clock()  # asked for, whatever it says: not again today
                    try:
                        answer = await self._get(
                            http,
                            token,
                            CONSUMPTION,
                            {
                                "cups": self.supply["cups"],
                                "distributorCode": self.supply["distributor"],
                                "startDate": month,
                                "endDate": month,
                                "measurementType": 0,
                                "pointType": self.supply["point"],
                            },
                        )
                    except DatadisError as error:
                        if str(error) == "quota":
                            raise
                        log.info("datadis: %s of %s", error, month)  # some months fail for good: the others go on
                        continue
                    curve = parse_curve(answer)
                    brought += len(curve.keys() - self.days.keys())
                    self.days.update(curve)
            self.error = None
        except DatadisError as error:
            self.error = str(error)
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            self.error = type(error).__name__
        if self.error:
            log.warning("datadis: %s", self.error)
        self.checked = round(self.clock())
        self._save()
        if brought:
            log.info("datadis: %d new days of the electricity meter", brought)
            self.on_change()
        return brought
