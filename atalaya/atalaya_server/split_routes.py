"""HTTP routes for the shared expenses (split.py), and their exports.

Like the rest of the page's requests they must come from the page (same Origin).
Every change is pushed to every open page over the WebSocket.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import time
from collections.abc import Callable
from typing import Any

from aiohttp import web

from .ai import Assistant
from .assistant_routes import _body, _fail, _same_origin
from .hub import Hub
from .split import Split, SplitError

SPLIT = web.AppKey("split", Split)
MAX_IMPORT = 1024 * 1024  # aiohttp's own limit; a Settle Up group of years of bills is a few hundred kB


def setup(app: web.Application, split: Split, hub: Hub, assistant: Assistant | None = None) -> None:
    app[SPLIT] = split
    split.on_change = lambda: hub.broadcast({"type": "split", "split": split.describe()})
    if assistant is not None and assistant.enabled:
        split.ai = assistant.structured

    # Expenses kept without a category get one a moment later, from the cheap model (split.categorize).
    async def categorizer(_app: web.Application):
        task = asyncio.create_task(split.categorize_forever())
        yield
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    app.cleanup_ctx.append(categorizer)
    app.router.add_get("/api/split", _get)
    app.router.add_put("/api/split", _group)
    app.router.add_post("/api/split/members", _member)
    app.router.add_put("/api/split/members/{id}", _member)
    app.router.add_delete("/api/split/members/{id}", _forget_member)
    app.router.add_post("/api/split/transactions", _transaction)
    app.router.add_put("/api/split/transactions/{id}", _transaction)
    app.router.add_delete("/api/split/transactions/{id}", _forget_transaction)
    app.router.add_get("/api/split/export.json", _export_json)
    app.router.add_get("/api/split/export.csv", _export_csv)
    app.router.add_post("/api/split/import", _import)


def _answer(request: web.Request, extra: dict[str, Any] | None = None) -> web.Response:
    return web.json_response({"ok": True, **request.app[SPLIT].describe(), **(extra or {})})


async def _guarded(request: web.Request, change: Callable[[Split], Any]) -> web.Response:
    try:
        result = change(request.app[SPLIT])
    except SplitError as error:
        return _fail(str(error))
    return _answer(request, None if result is None else {"result": result})


async def _get(request: web.Request) -> web.Response:
    """The group, its members with their balances, the transactions (newest first) and who owes whom."""
    _same_origin(request)
    return _answer(request)


async def _group(request: web.Request) -> web.Response:
    """The group's name and currency."""
    body = await _body(request)
    return await _guarded(request, lambda split: split.configure(body))


async def _member(request: web.Request) -> web.Response:
    """Add a member, or change one: {"name", "active", "defaultWeight"}."""
    body = await _body(request)
    member_id = request.match_info.get("id")
    return await _guarded(request, lambda split: split.put_member(member_id, body))


async def _forget_member(request: web.Request) -> web.Response:
    _same_origin(request)
    return await _guarded(request, lambda split: split.remove_member(request.match_info["id"]))


async def _transaction(request: web.Request) -> web.Response:
    """Add or change an expense or a transfer, in Settle Up's shape."""
    body = await _body(request)
    tx_id = request.match_info.get("id")
    return await _guarded(request, lambda split: split.put_transaction(tx_id, body))


async def _forget_transaction(request: web.Request) -> web.Response:
    _same_origin(request)
    return await _guarded(request, lambda split: split.remove_transaction(request.match_info["id"]))


def _filename(split: Split, extension: str) -> str:
    name = (
        "".join(c if c.isalnum() else "-" for c in str(split.group.get("name") or "gastos")).strip("-").lower()
        or "gastos"
    )
    return f"{name}-{time.strftime('%Y-%m-%d')}.{extension}"


async def _export_json(request: web.Request) -> web.Response:
    """The group as Settle Up keeps it: members, transactions, categories and debts, by id."""
    _same_origin(request)
    split = request.app[SPLIT]
    return web.Response(
        text=json.dumps(split.export_settleup(), indent=1, ensure_ascii=False),
        content_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{_filename(split, "settleup.json")}"',
            "Cache-Control": "no-store",
        },
    )


async def _export_csv(request: web.Request) -> web.Response:
    """A spreadsheet: a row per transaction and a column per member. With a BOM so Excel reads the accents."""
    _same_origin(request)
    split = request.app[SPLIT]
    return web.Response(
        body=("﻿" + split.export_csv()).encode(),
        content_type="text/csv",
        charset="utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{_filename(split, "csv")}"',
            "Cache-Control": "no-store",
        },
    )


async def _import(request: web.Request) -> web.Response:
    """Take a Settle Up group (its JSON, from here or its database) or a spreadsheet of transactions (CSV).

    ?tz= is the browser's offset from UTC in minutes, for a spreadsheet's dates without a zone.
    """
    _same_origin(request)
    if request.content_length is not None and request.content_length > MAX_IMPORT:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_IMPORT, actual_size=request.content_length)
    text = (await request.text()).lstrip("\ufeff")
    if not text.strip():
        return _fail("that file is empty")
    if text.lstrip().startswith(("{", "[")):
        try:
            data = json.loads(text)
        except ValueError:
            return _fail("that file is not valid JSON")
        if not isinstance(data, dict):
            return _fail("that file is not a Settle Up group")
        return await _guarded(request, lambda split: split.import_settleup(data))
    try:
        offset = int(request.query.get("tz", "0"))
    except ValueError:
        offset = 0
    return await _guarded(request, lambda split: split.import_csv(text, offset))
