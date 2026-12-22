"""Moonlight Enhanced kept up to date: built here from each new release, with the options it is opened with.

The official one cannot be told what to open, so it is built from its source with a small change
(recipe/launch.patch). A release waits a few days before it is taken, for others to find what is wrong with it. It is
built only while nothing is being played and the Mac is plugged in, and it takes the place of the old one, which is
kept: if the new one shows no picture the first time, the old one comes back and that release is not tried again.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import re
import shutil
import signal
import subprocess
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp

from . import macos
from .moonlight import ENHANCED_APP, ENHANCED_MARK, Player, _said, app_info

log = logging.getLogger("atalaya-mac")

RELEASES = "https://api.github.com/repos/skyhua0224/moonlight-macos-enhanced/releases?per_page=20"
SCRIPT = Path(__file__).resolve().parent / "recipe" / "enhanced.sh"
SETTLED_DAYS = 3.0
CHECK_SECONDS = 24 * 3600.0
RETRY_SECONDS = 3600.0
FIRST_SECONDS = 600.0  # not while the Mac is starting
LOOK_SECONDS = 5.0  # a game that starts stops the build
BUILD_SECONDS = 3600.0
_TAG = re.compile(r"v(\d+(?:\.\d+)*)")


def number(tag: str) -> tuple[int, ...]:
    found = _TAG.fullmatch(tag)
    return tuple(int(part) for part in found[1].split(".")) if found else ()


def newest(releases: Any, now: float) -> str | None:
    """The newest release that has been out for a few days."""
    settled = []
    for one in releases if isinstance(releases, list) else []:
        tag, out = str(one.get("tag_name") or ""), str(one.get("published_at") or "")
        with contextlib.suppress(ValueError):
            days = (now - datetime.fromisoformat(out).timestamp()) / 86400
            if number(tag) and not one.get("draft") and days >= SETTLED_DAYS:
                settled.append(tag)
    return max(settled, key=number, default=None)


class Enhanced:
    def __init__(self, player: Player, folder: Path, app: Path = ENHANCED_APP) -> None:
        self.player = player
        self.app = app
        self.work = folder / "enhanced"
        self.old = self.work / "previous" / app.name
        self.path = folder / "enhanced.json"
        self.on_change: Callable[[], Any] = lambda: None
        self.building: str | None = None
        self.kept: dict[str, Any] = {"trial": False, "bad": [], "problem": None, "checked": 0.0}
        with contextlib.suppress(OSError, ValueError):
            self.kept |= json.loads(self.path.read_text())
        player.on_result = self.result

    def _save(self) -> None:
        with contextlib.suppress(OSError):
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.kept))
        self.on_change()

    def said(self) -> dict[str, Any]:
        return {"building": self.building, "problem": self.kept["problem"]}

    def version(self) -> str | None:
        info = app_info(self.app)
        return str(info.get("CFBundleShortVersionString") or "") or None if info.get(ENHANCED_MARK) else None

    # --- a new one -------------------------------------------------------------------------------

    async def keep(self) -> None:
        await asyncio.sleep(FIRST_SECONDS)
        while True:
            wait = RETRY_SECONDS
            try:
                if time.time() - self.kept["checked"] >= CHECK_SECONDS and await self.update():
                    self.kept["checked"] = time.time()
                    self._save()
            except (OSError, TimeoutError, ValueError, aiohttp.ClientError) as error:
                log.info("Moonlight Enhanced could not be looked after: %s", error)
            except Exception:  # noqa: BLE001 - it is tried again later
                log.exception("looking after Moonlight Enhanced failed")
            await asyncio.sleep(wait)

    async def update(self, tag: str | None = None) -> bool:
        """Build and put in place the newest release, or the one given; False when it has to wait."""
        have = self.version()
        if tag is None:
            if have is None:  # it is only kept up to date where somebody chose to have it
                return True
            limit = aiohttp.ClientTimeout(total=30)
            async with aiohttp.ClientSession(timeout=limit) as http, http.get(RELEASES) as answer:
                answer.raise_for_status()
                tag = newest(await answer.json(), time.time())
            if tag is None or number(tag) <= number(f"v{have}") or tag in self.kept["bad"]:
                return True
            if await asyncio.to_thread(self._busy):
                return False
        log.info("building Moonlight Enhanced %s (now %s)", tag, have)
        self.building = tag
        self.on_change()
        try:
            built = await self._build(tag)
            if built is None:
                return False
            if not built:
                self._bad(tag, "build")
                return True
            for _ in range(int(BUILD_SECONDS / LOOK_SECONDS)):
                if not await asyncio.to_thread(self._open):
                    break
                await asyncio.sleep(LOOK_SECONDS)
            else:
                return False
            await asyncio.to_thread(self.install, self.work / self.app.name)
        finally:
            self.building = None
            self.on_change()
        self.kept |= {"trial": self.old.exists(), "problem": None}
        self._save()
        log.info("Moonlight Enhanced is now %s", tag)
        return True

    def _open(self) -> bool:
        inside = f"{self.app}/"
        return self.player.busy() or any(path.startswith(inside) for path in macos.programs().values())

    def _busy(self) -> bool:
        return self.player.busy() or "AC Power" not in _said("/usr/bin/pmset", "-g", "batt")

    async def _build(self, tag: str) -> bool | None:
        """Whether it was built; None when a game started meanwhile, and it was left for later."""
        self.work.mkdir(parents=True, exist_ok=True)
        with (self.work / "build.log").open("wb") as said:
            job = await asyncio.create_subprocess_exec(
                *("/usr/bin/nice", "-n", "15", "/bin/bash", str(SCRIPT), tag, str(self.work)),
                stdout=said,
                stderr=subprocess.STDOUT,
                stdin=asyncio.subprocess.DEVNULL,
                start_new_session=True,
            )
            end = time.monotonic() + BUILD_SECONDS
            try:
                while True:
                    with contextlib.suppress(TimeoutError):
                        return await asyncio.wait_for(asyncio.shield(job.wait()), LOOK_SECONDS) == 0
                    if await asyncio.to_thread(self.player.busy):
                        log.info("a game started: Moonlight Enhanced is left for later")
                        return None
                    if time.monotonic() > end:
                        return False
            finally:
                if job.returncode is None:
                    with contextlib.suppress(ProcessLookupError):
                        os.killpg(job.pid, signal.SIGKILL)
                    await job.wait()

    def _bad(self, tag: str, problem: str) -> None:
        log.warning("Moonlight Enhanced %s does not work here (%s): the one there was stays", tag, problem)
        self.kept["bad"] = [*self.kept["bad"], tag][-10:]
        self.kept["problem"] = {"tag": tag, "what": problem}
        self._save()

    def install(self, new: Path) -> None:
        """Put it in place, keeping the one there was; whatever fails, one of the two is left there."""
        if not app_info(new).get(ENHANCED_MARK):
            raise OSError("what was built is not Moonlight Enhanced")
        shutil.rmtree(self.old.parent, ignore_errors=True)
        self.old.parent.mkdir(parents=True)
        if self.app.exists():
            shutil.move(self.app, self.old)
        try:
            shutil.move(new, self.app)
        except OSError:
            if self.old.exists():
                shutil.rmtree(self.app, ignore_errors=True)
                shutil.move(self.old, self.app)
            raise

    # --- whether it works --------------------------------------------------------------------------

    def result(self, client: str, worked: bool) -> None:
        """What the player saw the first time it opened after a change."""
        if client != "enhanced" or not self.kept["trial"]:
            return
        self.kept["trial"] = False
        if worked or not app_info(self.old).get(ENHANCED_MARK):
            self._save()
            return
        tag = f"v{self.version()}"
        shutil.rmtree(self.app, ignore_errors=True)
        shutil.move(self.old, self.app)
        self._bad(tag, "picture")
