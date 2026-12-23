"""Where bills and consumption come from on their own: the mailbox (bill_mail.py) and Datadis (datadis.py).

Both are looked at every few hours while the app runs, and once now when the owner asks
(POST /api/bills/check). `describe` says to the page whether each is set up, when it last looked and
what went wrong. The users and passwords live in the app's options and are never sent to the page.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from typing import Any

from aiohttp import web

from .bill_mail import Mailbox
from .bill_reader import read_bill
from .bills import BILLS, changed
from .datadis import Datadis

log = logging.getLogger("atalaya")

LOOK_SECONDS = 6 * 3600
FIRST_SECONDS = 90
ASK_SECONDS = 60  # the owner's «look now», at most once a minute

SOURCES = web.AppKey("bill_sources", "Sources")


class Sources:
    def __init__(self, mailbox: Mailbox | None = None, datadis: Datadis | None = None, assistant: Any = None) -> None:
        self.mailbox, self.datadis, self.assistant = mailbox, datadis, assistant
        self._lock = asyncio.Lock()
        self._asked = 0.0

    def describe(self) -> dict[str, Any]:
        return {
            "mail": self.mailbox.describe() if self.mailbox else {"enabled": False},
            "datadis": self.datadis.describe() if self.datadis else {"enabled": False},
            "checking": self._lock.locked(),
        }

    @property
    def enabled(self) -> bool:
        return bool((self.mailbox and self.mailbox.enabled) or (self.datadis and self.datadis.enabled))

    async def look(self, app: web.Application) -> None:
        async def read(document: bytes | str, mime: str) -> dict[str, Any]:
            self.assistant.budget.take("quick", "bill_mail")
            return await read_bill(self.assistant, document, mime)

        async with self._lock:
            if self.mailbox is not None and self.assistant is not None and self.assistant.enabled:
                await self.mailbox.check(app[BILLS], read, lambda bill: changed(app, bill))
            if self.datadis is not None:
                await self.datadis.check()

    async def run(self, app: web.Application) -> None:
        await asyncio.sleep(FIRST_SECONDS)
        while True:
            try:
                await self.look(app)
            except Exception:  # noqa: BLE001 - the next look tries again
                log.exception("bill sources: a look failed")
            await asyncio.sleep(LOOK_SECONDS)


async def _check(request: web.Request) -> web.Response:
    """Look now: it goes on after the answer, as Datadis can take minutes; GET /api/bills says how it went."""
    from .assistant_routes import _fail, _owner_only

    await _owner_only(request)
    sources = request.app[SOURCES]
    if not sources.enabled:
        return _fail("no mailbox and no Datadis account are set up in the app's options", 409)
    if sources._lock.locked() or time.monotonic() - sources._asked < ASK_SECONDS:  # noqa: SLF001
        return web.json_response({"ok": True, "started": False, "sources": sources.describe()})
    sources._asked = time.monotonic()  # noqa: SLF001
    task = asyncio.create_task(sources.look(request.app))
    request.app[_TASKS].add(task)
    task.add_done_callback(request.app[_TASKS].discard)
    await asyncio.sleep(0)
    return web.json_response({"ok": True, "started": True, "sources": sources.describe()})


_TASKS = web.AppKey("bill_sources_tasks", set)


def setup(app: web.Application, sources: Sources, *extra: Any) -> None:
    """The looks while the app runs; `extra` are other coroutine functions kept going next to them."""
    app[SOURCES] = sources
    app[_TASKS] = set()
    app.router.add_post("/api/bills/check", _check)

    async def start(_app: web.Application) -> None:
        if sources.enabled:
            app[_TASKS].add(asyncio.create_task(sources.run(app)))
        for keep in extra:
            app[_TASKS].add(asyncio.create_task(keep()))

    async def stop(_app: web.Application) -> None:
        tasks = list(app[_TASKS])
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError, Exception):
                await task

    app.on_startup.append(start)
    app.on_cleanup.append(stop)
