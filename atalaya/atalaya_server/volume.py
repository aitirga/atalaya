"""A TV's volume set to a level when the TV only takes "louder" and "quieter".

Home Assistant offers ``media_player.volume_set`` only to players that accept a
level. An LG TV playing through a soundbar (``sound_output: external_arc``)
does not: it reports its volume (0-100, as ``volume_level`` 0-1) but changes it
one step at a time. For those, a level is reached by sending as many
``volume_up`` or ``volume_down`` as it takes, checking the reported volume and
correcting the difference.

The steps run in the background, so the request that asked for them answers at
once; a newer level for the same TV replaces the one being reached.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import Awaitable, Callable
from typing import Any

log = logging.getLogger("atalaya")

VOLUME_SET = 4  # MediaPlayerEntityFeature.VOLUME_SET
VOLUME_STEP = 1024  # MediaPlayerEntityFeature.VOLUME_STEP

ROUNDS = 3  # send the difference, see where it landed, correct it (twice at most)
SETTLE_SECONDS = 1.5  # how long the TV may take to report the last step
POLL_SECONDS = 0.1

Send = Callable[[str, str], Awaitable[None]]  # (entity_id, "volume_up" | "volume_down")
Wait = Callable[[str, float], Awaitable[None]]
Read = Callable[[str], "dict[str, Any] | None"]  # an entity's current state


def steps_only(state: dict[str, Any] | None) -> bool:
    """Whether a player changes its volume by steps but not to a level."""
    if not state:
        return False
    features = state["a"].get("supported_features") or 0
    return not features & VOLUME_SET and bool(features & VOLUME_STEP)


def percent(state: dict[str, Any] | None) -> int | None:
    level = (state or {}).get("a", {}).get("volume_level")
    return round(float(level) * 100) if isinstance(level, (int, float)) else None


class Stepper:
    """Reaches volume levels by steps, one run per player."""

    def __init__(self, state: Read, send: Send, wait: Wait | None = None) -> None:
        self._state = state
        self._send = send
        self._wait = wait
        self._runs: dict[str, asyncio.Task[None]] = {}

    def cancel(self, entity_id: str) -> None:
        if task := self._runs.pop(entity_id, None):
            task.cancel()

    def start(self, entity_id: str, level: float) -> None:
        self.cancel(entity_id)
        target = max(0, min(100, round(level * 100)))
        task = asyncio.create_task(self._reach(entity_id, target))
        self._runs[entity_id] = task
        task.add_done_callback(lambda done: self._finished(entity_id, done))

    def _finished(self, entity_id: str, task: asyncio.Task[None]) -> None:
        if self._runs.get(entity_id) is task:
            del self._runs[entity_id]
        if not task.cancelled() and task.exception():
            log.warning("could not set the volume of %s: %s", entity_id, task.exception())

    async def stop(self) -> None:
        for task in self._runs.values():
            task.cancel()
        for task in list(self._runs.values()):
            with contextlib.suppress(asyncio.CancelledError):
                await task
        self._runs.clear()

    async def _reach(self, entity_id: str, target: int) -> None:
        output = ((self._state(entity_id) or {}).get("a") or {}).get("sound_output")
        for _ in range(ROUNDS):
            now = percent(self._state(entity_id))
            if now is None or now == target:
                return
            up = target > now
            service = "volume_up" if up else "volume_down"
            for _ in range(abs(target - now)):
                state = self._state(entity_id)
                if ((state or {}).get("a") or {}).get("sound_output") != output:
                    return
                level = percent(state)
                if level is None or level == target:
                    return
                if (level < target) != up:
                    break  # a double step crossed the target, correct without pressing further
                await self._send(entity_id, service)
            await self._landed(entity_id, target, up)

    async def _landed(self, entity_id: str, target: int, up: bool) -> None:
        """Stop waiting on reaching or crossing the target. Reports never extend the deadline."""
        loop = asyncio.get_running_loop()
        end = loop.time() + SETTLE_SECONDS
        while (left := end - loop.time()) > 0:
            level = percent(self._state(entity_id))
            if level is None or level == target or (level < target) != up:
                return
            if self._wait:
                await self._wait(entity_id, left)
            else:
                await asyncio.sleep(min(POLL_SECONDS, left))
