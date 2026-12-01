"""How long it takes somebody to get home from where they are, by public transport or on foot.

The speed a distance shrinks at (presence.py) is fine in a car, but not on the
metro (no GPS underground) nor waiting on a platform. Once somebody is on their
way home, Atalaya asks Transitous (https://transitous.org, open public transport
data, no key) for the journeys from their last location to home, and takes the
soonest arrival, waits for the next train included. Walking is reckoned here: a
straight line made 30 % longer for the streets, at 5 km/h. The quicker of the two
wins.

Only two places are sent: where the person is and where home is, never who they
are. A journey is asked again only when they have moved or it has aged, and never
more often than once every few seconds overall; when Transitous does not answer,
the arrival falls back to the speed (presence.py) for a while.
"""

from __future__ import annotations

import logging
import math
import time
from collections.abc import Mapping
from datetime import datetime
from typing import Any

import aiohttp

log = logging.getLogger(__name__)

PLAN_URL = "https://api.transitous.org/api/v5/plan"
USER_AGENT = "Atalaya (Home Assistant app; https://github.com/aitirga/atalaya)"
TIMEOUT = 12.0
WALK_SPEED = 5 / 3.6  # m/s
WALK_DETOUR = 1.3  # streets are longer than a straight line
MIN_SPACING = 15.0  # seconds between two questions to Transitous, whoever they are for
BACKOFF = 10 * 60.0  # after a failure, this long without asking


def walking_minutes(metres: float) -> int:
    return math.ceil(metres * WALK_DETOUR / WALK_SPEED / 60)


def soonest_arrival(plan: Mapping[str, Any]) -> float | None:
    """The earliest arrival (epoch seconds) among a plan's journeys, None when it has none."""
    arrivals: list[float] = []
    for journey in [*(plan.get("itineraries") or []), *(plan.get("direct") or [])]:
        try:
            arrivals.append(datetime.fromisoformat(str(journey["endTime"]).replace("Z", "+00:00")).timestamp())
        except (KeyError, TypeError, ValueError):
            continue
    return min(arrivals) if arrivals else None


class TransitRouter:
    """Asks Transitous how long it takes to get home, at most once every few seconds, and rests after failures."""

    def __init__(self, url: str = PLAN_URL) -> None:
        self.url = url
        self._last_asked = 0.0
        self._resting_until = 0.0

    def ready(self, now: float | None = None) -> bool:
        now = time.monotonic() if now is None else now
        return now >= self._resting_until and now - self._last_asked >= MIN_SPACING

    async def minutes_home(self, origin: Mapping[str, float], home: Mapping[str, float]) -> int | None:
        """Minutes from now until the soonest arrival home by public transport; None when there is no answer."""
        self._last_asked = time.monotonic()
        params = {
            "fromPlace": f"{origin['latitude']:.5f},{origin['longitude']:.5f}",
            "toPlace": f"{home['latitude']:.5f},{home['longitude']:.5f}",
            "numItineraries": "3",
        }
        try:
            async with (
                aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=TIMEOUT)) as http,
                http.get(self.url, params=params, headers={"User-Agent": USER_AGENT}) as response,
            ):
                if response.status != 200:
                    raise aiohttp.ClientError(f"HTTP {response.status}")
                plan = await response.json()
        except (aiohttp.ClientError, TimeoutError, ValueError) as error:
            self._resting_until = time.monotonic() + BACKOFF
            log.warning("Transitous did not answer (%s): arrivals by speed for a while", error)
            return None
        arrival = soonest_arrival(plan)
        if arrival is None:
            return None
        return max(0, math.ceil((arrival - time.time()) / 60))
