"""What a Moonlight that looks at the TV needs, while it looks: the game is on the TV and seen from elsewhere too.

Vibepollo sends the primary display, the TV. Two things spoiled that picture:

- the TV in HDR: a Moonlight without it gets it washed out. HDR is turned off before the game starts when Atalaya
  says that it was asked for from outside the house, and otherwise as somebody connects. It comes back once nobody
  has been connected and no game has run for REST_SECONDS, never in the middle of a game;
- windows that open on the other monitor, where whoever looks cannot see them: they are brought to the TV, each of
  them once, so that one taken back to the monitor stays there.

A game played on a Mac alone (mac_play.py) has the monitor to itself and looks after its own displays.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable
from typing import Any

from . import desktop

log = logging.getLogger("atalaya-pc")

LOOK_SECONDS = 1.0
REST_SECONDS = 120.0
RETRY_SECONDS = 60.0
TRIES = 3


class Stream:
    def __init__(self, agent: Any, clock: Callable[[], float] = time.monotonic) -> None:
        self.agent = agent
        self.clock = clock
        self._seen = False  # whoever is connected has had the TV made ready
        self._tries = 0
        self._apart = False  # they are connected to a game on the Mac: not looked after here until they leave
        self._idle: float | None = None  # since when nobody is connected and no game runs
        self._not_before = float("-inf")  # HDR that could not be put back is tried again after this
        self._settled: dict[int, int] = {}  # windows already where they should be
        self._lock = asyncio.Lock()

    async def flat(self) -> bool:
        """The TV without HDR, until nobody needs it so. False when it could not be done."""
        async with self._lock:
            self._idle = self.clock()
            try:
                if await asyncio.to_thread(self.agent.mac.screen.flat):
                    log.info("the TV is out of HDR for whoever looks from outside")
            except Exception as error:  # noqa: BLE001 - a washed out picture never stops a game
                log.warning("could not turn HDR off: %s", error)
                return False
            return True

    def forget(self) -> None:
        """Windows have been put back where they were: look at all of them again."""
        self._settled.clear()

    async def watch(self) -> None:
        while not self.agent.quit.is_set():
            await asyncio.sleep(LOOK_SECONDS)
            if not self.agent.awake.is_set():
                continue
            try:
                await self.step()
            except Exception:  # noqa: BLE001 - it goes on looking
                log.exception("looking after the picture sent failed")

    async def step(self) -> None:
        mac = self.agent.mac
        if mac.active:
            self._apart = True
            return
        if not mac.clients:
            self._seen = self._apart = False
            self._tries = 0
            self._settled.clear()
            await self._rest()
            return
        self._idle = None
        if self._apart:
            return
        if not self._seen:
            self._tries += 1
            self._seen = await self.flat() or self._tries >= TRIES
        await self.gather()

    async def gather(self, only: set[int] | None = None) -> int:
        """Bring to the TV what is on the other monitor (of the processes `only`, when given)."""
        api = self.agent.api
        if api is None:
            return 0
        skip = await self.agent.players()
        moved = await asyncio.to_thread(desktop.gather, api, self._settled if only is None else {}, skip, only)
        if moved:
            log.info("brought %d windows to the TV", moved)
        return moved

    async def _rest(self) -> None:
        """HDR back, once nobody has looked and nothing has been played for a while."""
        screen, now = self.agent.mac.screen, self.clock()
        if not screen.flattened or await asyncio.to_thread(self.agent.mac.running):
            self._idle = None
            return
        self._idle = now if self._idle is None else self._idle
        if now - self._idle < REST_SECONDS or now < self._not_before:
            return
        async with self._lock:
            try:
                await asyncio.to_thread(screen.vivid)
                log.info("the TV is in HDR again")
            except Exception as error:  # noqa: BLE001 - a TV that is off: later
                self._not_before = now + RETRY_SECONDS
                log.warning("could not turn HDR on again: %s", error)
