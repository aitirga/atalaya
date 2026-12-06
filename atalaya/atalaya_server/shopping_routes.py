"""HTTP routes for the shopping list: the page's own buttons, and Siri.

The page's requests must come from the page (same Origin), like the assistant's.
Siri's come from the Shortcuts app on a phone, which sends no Origin at all: it
posts what was said to /api/shopping/siri and reads the plain-text answer out
loud. A browser always sends an Origin with a POST, so another website open in
the same browser still cannot reach it; the host check in app.py stops DNS
rebinding. Like the page, it is open to the home network and the tailnet.

Every change is pushed to every open page over the WebSocket.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from .ai import Assistant, BudgetError
from .alexa_list import AlexaInbox, ListMirror
from .assistant_routes import ASSISTANT, TOOLBOX, _body, _fail
from .hub import Hub, HubError, log
from .shopping import Shopping, ShoppingError
from .tools import Toolbox
from .viewer import normalize_address

SHOPPING = web.AppKey("shopping", Shopping)
_SPEECH_LANG = web.AppKey("shopping_lang", str)
MAX_SIRI_BODY = 8 * 1024


def setup(
    app: web.Application,  # after assistant_routes.setup, whose keys it uses
    toolbox: Toolbox,
    assistant: Assistant,
    *,
    language: str | None = None,
    notify: list[str] | None = None,
) -> None:
    shopping = toolbox.shopping
    hub = toolbox.hub
    app[SHOPPING] = shopping
    app[_SPEECH_LANG] = language or ""
    # The list is also written into Home Assistant (sensor.atalaya_lista_compra), so Alexa can read it out.
    mirror = ListMirror(hub, shopping)

    def changed() -> None:
        hub.broadcast({"type": "shopping", "shopping": shopping.describe()})
        mirror.poke()

    shopping.on_change = changed
    if assistant.enabled:
        shopping.ai = assistant.structured

    app.router.add_post("/api/shopping", _change)
    app.router.add_get("/api/shopping/siri", _siri)
    app.router.add_post("/api/shopping/siri", _siri)

    # «Alexa, añade … a la lista de la compra»: Amazon's list is emptied into this one (alexa_list.py).
    inbox = AlexaInbox(hub, shopping, lambda: _lang_of(app, hub, None))

    async def alexa(_app: web.Application):
        tasks = [asyncio.create_task(inbox.run()), asyncio.create_task(mirror.run())]
        yield
        for task in tasks:
            task.cancel()
        for task in tasks:
            with contextlib.suppress(asyncio.CancelledError):
                await task

    app.cleanup_ctx.append(alexa)

    services = [name.removeprefix("notify.") for name in notify or [] if name.strip()]
    if services:

        async def send(title: str, message: str) -> None:
            for service in services:
                try:
                    await hub.call_service("notify", service, {}, {"title": title, "message": message})
                except HubError as error:
                    log.warning("could not send the shopping reminder to notify.%s: %s", service, error)

        async def reminders(_app: web.Application):
            task = asyncio.create_task(shopping.remind(send, toolbox.time_zone, lambda: _lang_of(app, hub, None)))
            yield
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task

        app.cleanup_ctx.append(reminders)


def _lang_of(app: web.Application, hub: Hub, request: web.Request | None) -> str:
    wanted = ""
    if request is not None:
        wanted = request.query.get("lang") or request.headers.get("Accept-Language", "")
    wanted = wanted or app[_SPEECH_LANG] or str(hub.home.get("language") or "es")
    return "es" if wanted.lower().startswith(("es", "ca", "gl", "eu")) else "en"


def _take_budget(request: web.Request, address: str) -> None:
    """Text that needs the model counts against the assistant's daily allowance."""
    assistant = request.app[ASSISTANT]
    if assistant.enabled:
        assistant.budget.take("quick", address)


async def _change(request: web.Request) -> web.Response:
    """The page's buttons: add (typed text), tick, untick, edit, remove, empty the cart, snooze, set a rhythm."""
    body = await _body(request)
    shopping = request.app[SHOPPING]
    address = normalize_address(request.remote)
    op = body.get("op")
    # A change the page queued (maybe offline) carries an id and when it was made. One that arrives
    # twice, because the answer to the first try was lost, is done once.
    op_id = str(body["op_id"])[:80] if isinstance(body.get("op_id"), str) and body["op_id"] else None
    at = float(body["at"]) if isinstance(body.get("at"), (int, float)) and not isinstance(body["at"], bool) else None
    if op_id and op_id in shopping.ops:
        return web.json_response({"ok": True, "repeated": True, "ids": shopping.ops[op_id]})
    try:
        if op == "add":
            _take_budget(request, address)
            lang = _lang_of(request.app, request.app[TOOLBOX].hub, request)
            result = await shopping.handle_text(str(body.get("text") or ""), "page", lang, address, op_id)
        elif op == "add_item":
            entry = body.get("item") if isinstance(body.get("item"), dict) else {}
            result = {"items": shopping.add([entry], str(body.get("source") or "page"), address, op_id)}
        elif op in ("done", "remove", "update", "clear_done", "snooze"):
            shopping.note(op_id)  # before the change, so the pages hear of both at once
            result = _apply(shopping, op, body, at)
        elif op == "staple":
            every = body.get("every")
            shopping.set_staple(str(body.get("key") or ""), float(every) if every else None)
            result = {"staple": shopping.staple(str(body.get("key") or ""))}
        elif op == "staple_info":
            result = {"staple": shopping.staple(str(body.get("key") or ""))}
        else:
            return _fail("unknown operation")
    except BudgetError as error:
        return _fail(str(error), 429)
    except (ShoppingError, ValueError, TypeError) as error:
        return _fail(str(error))
    if op != "staple_info":
        log.info("%s shopping %s", address, op)
    return web.json_response({"ok": True, **result})


def _apply(shopping: Shopping, op: str, body: dict[str, Any], at: float | None) -> dict[str, Any]:
    """The changes to what is already on the list, which a page may send late."""
    if op == "done":
        return {"item": shopping.set_done(str(body.get("id")), bool(body.get("done")), at)}
    if op == "remove":
        return {"item": shopping.remove(str(body.get("id")))}
    if op == "update":
        changes = {k: body[k] for k in ("name", "quantity", "category", "emoji") if k in body}
        return {"item": shopping.update(str(body.get("id")), changes)}
    if op == "clear_done":
        return {"cleared": shopping.clear_done()}
    shopping.snooze(str(body.get("key") or ""))
    return {}


def _siri_guard(request: web.Request) -> None:
    """The Shortcuts app sends no Origin; a browser does, and then it must be our own page."""
    origin = request.headers.get("Origin")
    if origin is not None:
        if urlsplit(origin).netloc != request.host:
            raise web.HTTPForbidden(text="cross-origin request refused")
    elif request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        raise web.HTTPForbidden(text="cross-origin request refused")


def _reply(request: web.Request, payload: dict[str, Any], status: int = 200) -> web.Response:
    """Plain text for Siri to read out; JSON for whoever asks for it."""
    wants_json = "application/json" in request.headers.get("Accept", "") or request.query.get("format") == "json"
    if wants_json:
        return web.json_response(payload, status=status, headers={"Cache-Control": "no-store"})
    return web.Response(
        text=payload.get("speech") or payload.get("error") or "",
        status=status,
        content_type="text/plain",
        charset="utf-8",
        headers={"Cache-Control": "no-store"},
    )


async def _siri(request: web.Request) -> web.Response:
    """What was said to Siri: "leche y huevos", "quita el pan", "¿qué falta?". GET reads the list."""
    _siri_guard(request)
    shopping = request.app[SHOPPING]
    hub = request.app[TOOLBOX].hub
    lang = _lang_of(request.app, hub, request)
    address = normalize_address(request.remote)
    if request.method == "GET":
        return _reply(request, {"ok": True, "speech": shopping.summary(lang), "items": shopping.pending()})
    if request.content_length is not None and request.content_length > MAX_SIRI_BODY:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_SIRI_BODY, actual_size=request.content_length)
    raw = (await request.text())[:MAX_SIRI_BODY]
    text = raw
    with contextlib.suppress(ValueError):
        parsed = json.loads(raw)
        if isinstance(parsed, dict):
            text = str(parsed.get("text") or parsed.get("input") or "")
        elif isinstance(parsed, str):
            text = parsed
    text = text or request.query.get("text", "")
    try:
        _take_budget(request, address)
        result = await shopping.handle_text(text, "siri", lang, "Siri")
    except BudgetError as error:
        return _reply(request, {"ok": False, "error": str(error)}, 429)
    except ShoppingError as error:
        speech = "No he oído nada que apuntar." if lang == "es" else "I did not hear anything to add."
        return _reply(request, {"ok": False, "error": str(error), "speech": speech}, 400)
    log.info("%s (Siri) shopping %s: %s", address, result["action"], [item.get("name") for item in result["items"]])
    return _reply(request, {"ok": True, **result})
