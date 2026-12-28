"""HTTP routes for the assistant, the appliances and the MCP server.

The page's own requests (chat, voice, tools, saving drafts, energy) must come
from the page itself: the Origin header has to match the host, so another site
open in the same browser cannot spend the owner's OpenAI key or switch things.
"""

from __future__ import annotations

import json
import time
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from . import oven, tv, view_chat
from .access import ACCESS
from .ai import Assistant, AssistantError, BudgetError
from .automation import ConfigError
from .catalog import CatalogError
from .creations import KINDS, CreationError
from .gas import Gas, GasError
from .hub import HubError, log
from .mcp import MCPServer
from .plug_blocks import BASAL_MIN_W, parse_basal, parse_block
from .policy import PolicyError, time_window
from .spending import Spending
from .tado import Tado, TadoError
from .tools import VOICE, Context, Toolbox, ToolError, save_draft
from .viewer import Viewer, normalize_address

ASSISTANT = web.AppKey("assistant", Assistant)
TOOLBOX = web.AppKey("toolbox", Toolbox)
MCP_SERVER = web.AppKey("mcp", MCPServer)
SPENDING = web.AppKey("spending", Spending)
TADO = web.AppKey("tado", Tado)
GAS = web.AppKey("gas", Gas)
MAX_PHOTO = 8 * 1024 * 1024
PHOTO_TYPES = ("image/jpeg", "image/png", "image/webp", "image/heic", "image/heif")
MAX_BODY = 192 * 1024


def setup(
    app: web.Application,
    toolbox: Toolbox,
    assistant: Assistant,
    mcp: MCPServer,
    tado: Tado | None = None,
    gas: Gas | None = None,
) -> None:
    app[TOOLBOX] = toolbox
    app[ASSISTANT] = assistant
    app[MCP_SERVER] = mcp
    app[SPENDING] = Spending(toolbox, tado, gas)
    app.router.add_route("*", "/mcp", mcp.handle)
    app.router.add_post("/api/ai/chat", _chat)
    app.router.add_post("/api/ai/voice", _voice)
    app.router.add_post("/api/ai/tool", _tool)
    app.router.add_post("/api/ai/save", _save)
    app.router.add_put("/api/ai/creations/{kind}/{id}", _creation_assign)
    app.router.add_delete("/api/ai/creations/{kind}/{id}", _creation_delete)
    hub = toolbox.hub
    toolbox.creations.on_change = lambda: hub.broadcast(
        {"type": "creations", "creations": toolbox.creations.describe(hub.states)}
    )
    app.router.add_get("/api/ai/mcp", _mcp_details)
    app.router.add_get("/api/appliances/energy", _energy)
    app.router.add_post("/api/tv/{id}/app", _tv_app)
    app.router.add_post("/api/tv/{id}/key", _tv_key)
    app.router.add_post("/api/tv/{id}/power", _tv_power)
    app.router.add_get("/api/tv/art/{entity_id}", _tv_art)
    app.router.add_post("/api/tv/{id}/resume", _tv_resume)
    app.router.add_get("/api/tv/watched/{show}/art", _tv_watched_art)
    app.router.add_delete("/api/tv/watched/{show}", _tv_watched_forget)
    app.router.add_delete("/api/tv/watched", _tv_watched_clear)
    app.router.add_post("/api/tv/{id}/find", _tv_find)
    app.router.add_post("/api/tv/{id}/info", _tv_info)
    app.router.add_post("/api/tv/{id}/start", _tv_start)
    app.router.add_post("/api/tv/{id}/text", _tv_text)
    app.router.add_get("/api/tv/poster/{title}", _tv_poster)
    app.router.add_post("/api/tv/{id}/episodes", _tv_episodes)
    app.router.add_post("/api/tv/{id}/seek", _tv_seek)
    app.router.add_post("/api/tv/{id}/episode", _tv_episode)
    app.router.add_post("/api/tv/{id}/sleep", _tv_sleep)
    app.router.add_post("/api/tv/{id}/sound", _tv_sound)
    app.router.add_post("/api/oven/{id}", _oven)
    app.router.add_post("/api/tv/wanted", _tv_want)
    app.router.add_delete("/api/tv/wanted/{key}", _tv_unwant)
    app.router.add_patch("/api/tv/wanted/{key}", _tv_rearrange)
    app.router.add_post("/api/tv/tracked", _tv_track)
    app.router.add_delete("/api/tv/tracked/{key}", _tv_untrack)
    toolbox.watching.on_change = lambda: hub.broadcast(
        {
            "type": "watched",
            "watched": toolbox.watching.describe(),
            "wanted": toolbox.watching.describe_wanted(),
            "tracked": toolbox.watching.describe_tracked(),
        }
    )
    toolbox.sleep.on_change = lambda: hub.broadcast({"type": "tv_sleep", "tv_sleep": toolbox.sleep.describe()})
    app.router.add_get("/api/spending", _spending)
    app.router.add_get("/api/spending/estimates", _spending_estimates)
    app.router.add_put("/api/spending/estimates", _spending_estimates_save)
    app.router.add_get("/api/heating", _heating)
    if gas is not None:
        app[GAS] = gas
        app.router.add_get("/api/gas", _gas)
        app.router.add_post("/api/gas/reading", _gas_reading)
        app.router.add_delete("/api/gas/reading/{id}", _gas_forget)
        app.router.add_put("/api/gas", _gas_settings)
        app.router.add_post("/api/gas/photo", _gas_photo)
    if tado is not None:
        app[TADO] = tado
        tado.zone_from = toolbox.time_zone
        app.router.add_get("/api/tado", _tado)
        app.router.add_post("/api/tado/link", _tado_link)
        app.router.add_delete("/api/tado", _tado_unlink)

        async def start(_app: web.Application) -> None:
            tado.start()

        app.on_startup.append(start)

    async def watch(_app: web.Application) -> None:
        if hub.mode != "demo":  # the demo's list is invented, and its Apple TV only pretends
            toolbox.watching.start()
        toolbox.sleep.start()  # what was pending before a restart

    app.on_startup.append(watch)

    async def close(_app: web.Application) -> None:
        await toolbox.watching.stop()
        await toolbox.sleep.stop()
        await toolbox.guide.close()
        await assistant.close()
        if tado is not None:
            await tado.close()

    app.on_cleanup.append(close)


def snapshot_extras(app: web.Application, viewer: Viewer) -> dict[str, Any]:
    """What the page needs besides the house: whether the assistant is on, the appliances, the shopping list."""
    if TOOLBOX not in app:
        return {}
    return {
        "assistant": app[ASSISTANT].describe(),
        "appliances": [item.describe() for item in app[TOOLBOX].appliances()],
        "shopping": app[TOOLBOX].shopping.describe(),
        "announce": app[TOOLBOX].announcer.describe(),
        "boosts": app[TOOLBOX].booster.describe(),
        "creations": app[TOOLBOX].creations.describe(app[TOOLBOX].hub.states),
        "made": app[TOOLBOX].made.describe(),
        "watched": app[TOOLBOX].watching.describe(),
        "wanted": app[TOOLBOX].watching.describe_wanted(),
        "tracked": app[TOOLBOX].watching.describe_tracked(),
        "tv_people": app[TOOLBOX].watching.people(),
        "tv_sleep": app[TOOLBOX].sleep.describe(),
    }


def _same_origin(request: web.Request) -> None:
    """Our own page, and nobody else's.

    Browsers send Origin with every POST and every cross-origin request, but not
    with a same-origin GET; those are told apart by Sec-Fetch-Site. A response to
    a cross-origin GET could not be read anyway (there are no CORS headers), and
    the host check in app.py stops DNS rebinding.
    """
    origin = request.headers.get("Origin")
    if origin is not None:
        if urlsplit(origin).netloc != request.host:
            raise web.HTTPForbidden(text="cross-origin request refused")
        return
    if request.method != "GET" or request.headers.get("Sec-Fetch-Site") in ("cross-site", "same-site"):
        raise web.HTTPForbidden(text="cross-origin request refused")


async def _body(request: web.Request) -> dict[str, Any]:
    _same_origin(request)
    if request.content_length is not None and request.content_length > MAX_BODY:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_BODY, actual_size=request.content_length)
    try:
        body = json.loads(await request.text())
    except ValueError:
        raise web.HTTPBadRequest(text="invalid JSON") from None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="expected an object")
    return body


async def _viewer(request: web.Request) -> Viewer:
    access = request.app.get(ACCESS)
    if access is not None:  # from outside, whose the device was said to be when it was let in
        return await access.viewer(request)
    return await request.app[TOOLBOX].hub.identify(normalize_address(request.remote))


def _fail(message: str, status: int = 400, **more: Any) -> web.Response:
    return web.json_response({"ok": False, "error": message, **more}, status=status)


async def _chat(request: web.Request) -> web.StreamResponse:
    body = await _body(request)
    assistant = request.app[ASSISTANT]
    address = normalize_address(request.remote)
    try:
        assistant.budget.take("chat", address)
    except BudgetError as error:
        return _fail(str(error), 429)
    mode = body["mode"] if body.get("mode") in ("build", "views") else "chat"
    if not assistant.enabled and not view_chat.command(body.get("messages"), mode, request.app[TOOLBOX].made):
        if mode == "views":
            message = (
                "Try “List my views” or “List my sources”. Free-form chat needs an AI connection."
                if str(body.get("lang", "")).startswith("en")
                else "Prueba «Lista mis vistas» o «Lista mis fuentes». El chat libre requiere una conexión de IA."
            )
            return _fail(message, 503)
        return _fail("the assistant has no OpenAI key: set openai_api_key in the app's options", 503)
    viewer = await _viewer(request)

    # One JSON object per line, as things happen: tool calls, drafts, then the reply.
    response = web.StreamResponse(headers={"Content-Type": "application/x-ndjson", "Cache-Control": "no-store"})
    await response.prepare(request)
    try:
        async for event in assistant.chat(
            body.get("messages"),
            mode=mode,
            viewer=viewer,
            actor=address,
            lang=body.get("lang"),
            cards=body.get("cards") is True,
        ):
            await response.write((json.dumps(event, ensure_ascii=False, default=str) + "\n").encode())
    except AssistantError as error:
        await response.write((json.dumps({"type": "error", "error": str(error)}) + "\n").encode())
    except ConnectionResetError:
        return response
    await response.write_eof()
    return response


async def _voice(request: web.Request) -> web.Response:
    body = await _body(request)
    assistant = request.app[ASSISTANT]
    try:
        assistant.budget.take("voice", normalize_address(request.remote))
        answer = await assistant.voice_call(
            await _viewer(request), body.get("lang"), str(body.get("sdp") or ""), str(body.get("recent") or "")
        )
    except BudgetError as error:
        return _fail(str(error), 429)
    except AssistantError as error:
        return _fail(str(error), 502)
    log.info("%s opened a voice call", request.remote or "unknown")
    return web.json_response({"ok": True, "sdp": answer}, headers={"Cache-Control": "no-store"})


async def _tool(request: web.Request) -> web.Response:
    """A tool the voice model called; the browser relays it here and the answer back to OpenAI."""
    body = await _body(request)
    assistant = request.app[ASSISTANT]
    address = normalize_address(request.remote)
    try:
        assistant.budget.take("tool", address)
    except BudgetError as error:
        return _fail(str(error), 429)
    context = Context(request.app[TOOLBOX].hub, await _viewer(request), VOICE, address)
    outcome = await assistant.run_tool(str(body.get("name") or ""), body.get("arguments") or {}, context)
    return web.json_response(outcome)


async def _save(request: web.Request) -> web.Response:
    """The Save button on a draft: checked again from scratch, then written to Home Assistant."""
    body = await _body(request)
    viewer = await _viewer(request)
    try:
        result = await save_draft(
            request.app[TOOLBOX],
            str(body.get("kind") or ""),
            body.get("config"),
            normalize_address(request.remote),
            viewer.person,
        )
    except (ConfigError, HubError, ToolError) as error:
        return _fail(str(error))
    return web.json_response({"ok": True, **result})


def _creation(request: web.Request) -> tuple[str, str]:
    kind, object_id = request.match_info["kind"], request.match_info["id"]
    if kind not in KINDS:
        raise web.HTTPNotFound(text="automation or script")
    return kind, object_id


async def _creation_assign(request: web.Request) -> web.Response:
    """Whose an automation or script of the assistant's is: {"person": "person.ana"}, or null for nobody."""
    body = await _body(request)
    kind, object_id = _creation(request)
    toolbox = request.app[TOOLBOX]
    person = body.get("person")
    if person is not None and not (
        isinstance(person, str) and person.startswith("person.") and person in toolbox.hub.states
    ):
        return _fail("there is no such person in this house")
    try:
        item = toolbox.creations.assign(kind, object_id, person)
    except CreationError as error:
        return _fail(str(error), 404)
    log.info("%s gave the %s %r to %s", normalize_address(request.remote), kind, item.get("alias"), person or "nobody")
    return web.json_response({"ok": True, "item": item})


async def _creation_delete(request: web.Request) -> web.Response:
    """Delete from Home Assistant an automation or script the assistant wrote; nothing else can go this way."""
    _same_origin(request)
    kind, object_id = _creation(request)
    toolbox = request.app[TOOLBOX]
    try:
        item = toolbox.creations.need(kind, object_id)
        await toolbox.hub.delete_config(kind, object_id)
        toolbox.creations.forget(kind, object_id)
    except CreationError as error:
        return _fail(str(error), 404)
    except HubError as error:
        return _fail(str(error), 502)
    log.info("%s deleted the %s %r (%s)", normalize_address(request.remote), kind, item.get("alias"), object_id)
    return web.json_response({"ok": True})


async def _energy(request: web.Request) -> web.Response:
    _same_origin(request)
    toolbox = request.app[TOOLBOX]
    try:
        days = max(1, min(10, int(request.query.get("days", "7"))))
    except ValueError:
        days = 7
    results = []
    for item in toolbox.appliances():
        if item.kind == "thermomix":
            continue
        try:
            results.append(await toolbox.energy(item, days))
        except (ToolError, HubError) as error:
            results.append({"appliance": item.id, "error": str(error)})
    return web.json_response({"ok": True, "energy": results})


async def _tv_app(request: web.Request) -> web.Response:
    """Open an Apple TV app on a TV ({app}), or just the Apple TV ({app: null}), turning both on (tv.py)."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    app = body.get("app")
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        result = await tv.open_app(toolbox.hub, item, str(app) if app else None, normalize_address(request.remote))
    except tv.TvError as error:
        return _fail(str(error))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response(result)


async def _tv_key(request: web.Request) -> web.Response:
    """One key of the Apple TV's remote ({key}: up, select, menu, home...)."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        result = await tv.press(toolbox.hub, item, str(body.get("key") or ""), normalize_address(request.remote))
    except tv.TvError as error:
        return _fail(str(error))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response(result)


async def _tv_power(request: web.Request) -> web.Response:
    """Switch the TV on and nothing else: no input is put, no app opened."""
    toolbox = request.app[TOOLBOX]
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        result = await tv.power_on(toolbox.hub, item, normalize_address(request.remote))
    except tv.TvError as error:
        return _fail(str(error))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response(result)


async def _tv_resume(request: web.Request) -> web.Response:
    """Put a show watched before on the TV ({show}: its id in the list): the episode when the app allows it."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    show = toolbox.watching.shows.get(str(body.get("show") or ""))
    if show is None:
        return _fail("no such show", 404)
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        result = await toolbox.watching.resume(item, show, normalize_address(request.remote))
    except tv.TvError as error:
        return _fail(str(error))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response({**result, "show": show.id})


async def _tv_find(request: web.Request) -> web.Response:
    """What to watch ({query}: a title or a wish): a few titles with their facts and where to open them
    (guide.py). {skip: [titles]} asks for more: others than those already shown; {change} corrects the wish."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    guide = toolbox.guide
    skip = body.get("skip")
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        if guide.smart:  # the model is asked, on the owner's key
            request.app[ASSISTANT].budget.take("quick", normalize_address(request.remote))
        found = await guide.find(
            str(body.get("query") or ""),
            apps=tv.apps(toolbox.hub, item),
            watched=toolbox.watching.recent(40),
            lang=str(body.get("lang") or "") or None,
            skip=[str(name) for name in skip if isinstance(name, str)] if isinstance(skip, list) else None,
            change=str(body.get("change") or ""),
        )
    except tv.TvError as error:
        return _fail(str(error))
    except BudgetError as error:
        return _fail(str(error), 429)
    except CatalogError as error:
        return _fail(str(error), 502)
    return web.json_response({"ok": True, **found}, headers={"Cache-Control": "no-store"})


async def _tv_info(request: web.Request) -> web.Response:
    """One series' card ({show}: its id in «Seguir viendo»; or {catalog}; or {name}): {info} or {info: null}."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    guide = toolbox.guide
    show = toolbox.watching.shows.get(str(body.get("show") or ""))
    name = str(body.get("name") or "").strip()[:200] or (show.name if show and show.series else "")
    catalog_id = body.get("catalog") if isinstance(body.get("catalog"), int) else (show.catalog if show else None)
    if not name and not catalog_id:
        return web.json_response({"ok": True, "info": None})
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        if guide.smart:
            request.app[ASSISTANT].budget.take("quick", normalize_address(request.remote))
        info = await guide.info(
            name=name or None,
            catalog_id=catalog_id,
            apps=tv.apps(toolbox.hub, item),
            watched=toolbox.watching.recent(40),
            lang=str(body.get("lang") or "") or None,
        )
    except tv.TvError as error:
        return _fail(str(error))
    except BudgetError as error:
        return _fail(str(error), 429)
    except CatalogError as error:
        return _fail(str(error), 502)
    if info and show is not None:
        toolbox.watching.place(show.id, info["catalog"])  # its poster, from now on
    if info:
        toolbox.watching.seen(info["catalog"])  # a followed series' card was opened: its new episode is seen
    return web.json_response({"ok": True, "info": info})


async def _tv_start(request: web.Request) -> web.Response:
    """Put a title on the TV: {show} resumes one watched before; {mode: "app", app, name, kind} opens its
    app, on the title and playing where the app can be told (Crunchyroll); {mode: "search", name}
    opens the Apple TV's Search and types the title."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    actor = normalize_address(request.remote)
    show = toolbox.watching.shows.get(str(body.get("show") or ""))
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        if show is not None:
            result = await toolbox.watching.resume(item, show, actor)
        elif body.get("mode") == "search":
            name = str(body.get("name") or "").strip()
            if not name:
                return _fail("say what to search")
            result = await tv.search_on_box(toolbox.hub, item, name, actor)
        else:
            app = str(body.get("app") or "") or None
            name = str(body.get("name") or "").strip()[: tv.MAX_TEXT]
            way = await toolbox.watching.way_named(app, name, series=body.get("kind") != "film")
            if way is not None and app in tv.apps(toolbox.hub, item):
                result = await tv.open_link(toolbox.hub, item, way.link, app, actor, press=way.press)
            else:
                result = await tv.open_app(toolbox.hub, item, app, actor)
    except tv.TvError as error:
        return _fail(str(error))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response(result)


async def _tv_text(request: web.Request) -> web.Response:
    """Write {text} in the text field the Apple TV has on screen ("" empties it)."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        result = await tv.type_text(toolbox.hub, item, str(body.get("text") or ""), normalize_address(request.remote))
    except tv.TvError as error:
        return _fail(str(error))
    return web.json_response(result)


async def _tv_poster(request: web.Request) -> web.Response:
    """A series' poster, fetched by the server and kept, so the page loads nothing from outside."""
    _same_origin(request)
    try:
        found = await request.app[TOOLBOX].guide.catalog.poster(int(request.match_info["title"]))
    except ValueError:
        found = None
    if found is None:
        raise web.HTTPNotFound(text="no poster")
    body, kind = found
    return web.Response(body=body, content_type=kind, headers={"Cache-Control": "private, max-age=604800"})


async def _tv_episodes(request: web.Request) -> web.Response:
    """The episodes of one season of a series ({catalog, season}), for its card."""
    body = await _body(request)
    catalog_id, season = body.get("catalog"), body.get("season")
    if not isinstance(catalog_id, int) or not isinstance(season, int):
        return _fail("say which series and season")
    try:
        episodes = await request.app[TOOLBOX].guide.season(catalog_id, season)
    except CatalogError as error:
        return _fail(str(error), 502)
    return web.json_response({"ok": True, "episodes": episodes[:400]})


async def _tv_seek(request: web.Request) -> web.Response:
    """Jump to {position} seconds of what the Apple TV plays."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        result = await tv.seek(toolbox.hub, item, body.get("position"), normalize_address(request.remote))
    except tv.TvError as error:
        return _fail(str(error))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response(result)


async def _tv_episode(request: web.Request) -> web.Response:
    """The next ({to: "next"}) or the previous ({to: "previous"}) episode of what the Apple TV plays."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        actor = normalize_address(request.remote)
        result = await toolbox.watching.change_episode(item, str(body.get("to") or ""), actor)
    except tv.TvError as error:
        return _fail(str(error))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response(result)


async def _tv_sleep(request: web.Request) -> web.Response:
    """Turn the TV off later: {minutes}, or {after: "episode"}; {cancel: true} drops what was pending."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    actor = normalize_address(request.remote)
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        if body.get("cancel"):
            toolbox.sleep.cancel(item.id)
        elif body.get("after") == "episode":
            toolbox.sleep.set(item, after_episode=True, actor=actor)
        else:
            toolbox.sleep.set(item, minutes=body.get("minutes"), actor=actor)
    except tv.TvError as error:
        return _fail(str(error))
    return web.json_response({"ok": True, "tv_sleep": toolbox.sleep.describe()})


async def _tv_sound(request: web.Request) -> web.Response:
    """Send the TV's sound to {output}: tv_speaker, external_arc (its eARC) or bt_soundbar (Bluetooth)."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    try:
        item = tv.tv_of(toolbox.appliances(), request.match_info["id"])
        output = str(body.get("output") or "")
        result = await tv.sound_output(toolbox.hub, item, output, normalize_address(request.remote))
    except tv.TvError as error:
        return _fail(str(error))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response(result)


async def _oven(request: web.Request) -> web.Response:
    """Run the oven through the house's scripts: {action, program, temperature, minutes, start_in, fast_preheat}."""
    body = await _body(request)
    toolbox = request.app[TOOLBOX]
    try:
        item = oven.oven_of(toolbox.appliances(), request.match_info["id"])
        result = await oven.act(
            toolbox.hub, item, str(body.get("action") or ""), body, normalize_address(request.remote)
        )
    except oven.OvenError as error:
        return _fail(str(error))
    except HubError as error:
        return _fail(str(error), 502)
    return web.json_response({**result, "oven": oven.describe(item, toolbox.hub.states)})


async def _tv_want(request: web.Request) -> web.Response:
    """Save a title to «Mi lista» ({title, name, catalog, year, kind, app}, as a result or a card has them)."""
    body = await _body(request)
    saved = request.app[TOOLBOX].watching.want(body, by=(await _viewer(request)).person)
    if saved is None:
        return _fail("say which title")
    return web.json_response({"ok": True, "saved": saved})


async def _tv_unwant(request: web.Request) -> web.Response:
    """Take a title off «Mi lista»."""
    _same_origin(request)
    if not request.app[TOOLBOX].watching.unwant(request.match_info["key"]):
        return _fail("not in the list", 404)
    return web.json_response({"ok": True})


async def _tv_rearrange(request: web.Request) -> web.Response:
    """Give a title of «Mi lista» to somebody ({by: "person.x" or null}) or put it first ({top: true})."""
    body = await _body(request)
    give = "by" in body
    by = body.get("by")
    if give and by is not None and not isinstance(by, str):
        return _fail("by is a person")
    try:
        key = request.match_info["key"]
        item = request.app[TOOLBOX].watching.rearrange(key, by=by, give=give, top=body.get("top") is True)
    except ValueError as error:
        return _fail(str(error))
    if item is None:
        return _fail("not in the list", 404)
    return web.json_response({"ok": True, "saved": item})


async def _tv_track(request: web.Request) -> web.Response:
    """Follow a series of the catalog ({catalog, title, app}): its new episodes light it up."""
    body = await _body(request)
    followed = request.app[TOOLBOX].watching.track(body, by=(await _viewer(request)).person)
    if followed is None:
        return _fail("say which series of the catalog")
    return web.json_response({"ok": True, "tracked": followed})


async def _tv_untrack(request: web.Request) -> web.Response:
    """Stop following a series."""
    _same_origin(request)
    if not request.app[TOOLBOX].watching.untrack(request.match_info["key"]):
        return _fail("not followed", 404)
    return web.json_response({"ok": True})


async def _tv_watched_art(request: web.Request) -> web.FileResponse:
    """The cover kept for a show watched before (Home Assistant only has the one playing now)."""
    _same_origin(request)
    found = request.app[TOOLBOX].watching.art_file(request.match_info["show"])
    if found is None:
        raise web.HTTPNotFound(text="no cover")
    path, kind = found
    return web.FileResponse(path, headers={"Content-Type": kind, "Cache-Control": "private, max-age=86400"})


async def _tv_watched_forget(request: web.Request) -> web.Response:
    """Take a show off the «Seguir viendo» row."""
    _same_origin(request)
    if not request.app[TOOLBOX].watching.forget(request.match_info["show"]):
        return _fail("no such show", 404)
    return web.json_response({"ok": True})


async def _tv_watched_clear(request: web.Request) -> web.Response:
    """Empty the «Seguir viendo» row: of one TV (?tv=<its id>), or of all of them."""
    _same_origin(request)
    gone = request.app[TOOLBOX].watching.clear(request.query.get("tv") or None)
    return web.json_response({"ok": True, "removed": gone})


async def _tv_art(request: web.Request) -> web.Response:
    """The cover art a TV or its Apple TV shows, fetched from Home Assistant so the page never holds its token."""
    _same_origin(request)
    toolbox = request.app[TOOLBOX]
    entity_id = request.match_info["entity_id"]
    if entity_id not in tv.art_entities(toolbox.appliances()):
        raise web.HTTPNotFound(text="no such player")
    try:
        body, kind = await toolbox.hub.media_image(entity_id)
    except HubError:
        raise web.HTTPNotFound(text="no cover art") from None
    # The page asks with ?v=<which picture>, so one answer can be kept for a while.
    return web.Response(body=body, content_type=kind, headers={"Cache-Control": "private, max-age=3600"})


async def _spending(request: web.Request) -> web.Response:
    """What the house draws now and has used day by day (spending.py)."""
    _same_origin(request)
    try:
        report = await request.app[SPENDING].report()
    except HubError as error:
        return _fail(str(error))
    return web.json_response({"ok": True, **report})


def _estimates_answer(spending: Spending) -> dict[str, Any]:
    blocks = spending.protect()
    return {
        "ok": True,
        "blocks": [block.describe() for block in blocks],
        "basal": [line.describe() for line in spending.blocks.basal],
        "basal_min_w": BASAL_MIN_W,
    }


async def _spending_estimates(request: web.Request) -> web.Response:
    """The devices behind each plug and the house's base (plug_blocks.py)."""
    _same_origin(request)
    return web.json_response(_estimates_answer(request.app[SPENDING]))


async def _spending_estimates_save(request: web.Request) -> web.Response:
    """Change the devices behind the plugs and the house's base: {"blocks": [...], "basal": [...]}, either or both."""
    body = await _body(request)
    await _owner_only(request)
    spending = request.app[SPENDING]
    try:
        blocks = [parse_block(raw) for raw in body["blocks"]] if "blocks" in body else None
        basal = parse_basal(body["basal"]) if "basal" in body else None
    except (ValueError, TypeError) as error:
        return _fail(str(error))
    spending.blocks.save(blocks, basal)
    spending.forget()
    return web.json_response(_estimates_answer(spending))


async def _heating(request: web.Request) -> web.Response:
    """When each heater worked and how hard, from `start` to `end` (a day or a week), for the climate charts."""
    _same_origin(request)
    now = time.time()
    try:
        start, end = time_window(float(request.query["start"]), float(request.query["end"]), now)
    except (KeyError, ValueError, PolicyError):
        start, end = now - 86400, now
    spending = request.app[SPENDING]
    try:
        heaters = await spending.heating(start, end)
    except HubError as error:
        return _fail(str(error))
    tado = spending.tado.describe() if spending.tado is not None else None
    return web.json_response({"ok": True, "heaters": heaters, "tado": tado})


def _gas_answer(request: web.Request, extra: dict[str, Any] | None = None) -> web.Response:
    request.app[SPENDING].forget()
    return web.json_response({"ok": True, **request.app[GAS].describe(), **(extra or {})})


async def _gas(request: web.Request) -> web.Response:
    """The gas meter's readings and how they are priced."""
    _same_origin(request)
    return web.json_response({"ok": True, **request.app[GAS].describe()})


async def _gas_reading(request: web.Request) -> web.Response:
    """Keep a reading of the gas meter, typed or read from a photo and checked: {"m3": 1234.567, "at": unix time}."""
    body = await _body(request)
    source = "photo" if body.get("source") == "photo" else "manual"
    try:
        reading = request.app[GAS].add(body.get("m3"), body.get("at"), source)
    except GasError as error:
        return _fail(str(error))
    log.info("%s read the gas meter: %s m³", normalize_address(request.remote) or "unknown", reading["m3"])
    return _gas_answer(request, {"reading": reading})


async def _gas_forget(request: web.Request) -> web.Response:
    await _owner_only(request)
    try:
        request.app[GAS].remove(request.match_info["id"])
    except GasError as error:
        return _fail(str(error), 404)
    return _gas_answer(request)


async def _gas_settings(request: web.Request) -> web.Response:
    """The kWh per m³, the price per kWh and the fixed charge a day of the gas."""
    body = await _body(request)
    await _owner_only(request)
    try:
        request.app[GAS].configure(body)
    except GasError as error:
        return _fail(str(error))
    return _gas_answer(request)


async def _gas_photo(request: web.Request) -> web.Response:
    """Read a photo of the gas meter with the assistant's model; the page shows the number to check, not kept yet."""
    _same_origin(request)
    kind = (request.content_type or "").lower()
    if kind not in PHOTO_TYPES:
        return _fail("send a photo (JPEG, PNG, WebP or HEIC)", 415)
    if request.content_length is not None and request.content_length > MAX_PHOTO:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_PHOTO, actual_size=request.content_length)
    # The photo arrives in chunks, and `content.read(n)` gives only what has come so far: read to the end.
    image = bytearray()
    async for chunk in request.content.iter_chunked(64 * 1024):
        image += chunk
        if len(image) > MAX_PHOTO:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_PHOTO, actual_size=len(image))
    if not image:
        return _fail("send a photo (JPEG, PNG, WebP or HEIC)")
    assistant = request.app[ASSISTANT]
    try:
        assistant.budget.take("quick", normalize_address(request.remote))
        readings = request.app[GAS].readings
        answer = await assistant.read_meter(bytes(image), kind, readings[-1] if readings else None)
    except BudgetError as error:
        return _fail(str(error), 429)
    except AssistantError as error:
        return _fail(str(error), 502)
    return web.json_response({"ok": True, **answer}, headers={"Cache-Control": "no-store"})


async def _owner_only(request: web.Request) -> None:
    _same_origin(request)
    viewer = await _viewer(request)
    if not viewer.everyone:
        raise web.HTTPForbidden(text="only the owner of the house changes this")


async def _owner(request: web.Request) -> Tado:
    _same_origin(request)
    viewer = await _viewer(request)
    if not viewer.everyone:
        raise web.HTTPForbidden(text="only the owner of the house links tado")
    return request.app[TADO]


async def _tado(request: web.Request) -> web.Response:
    """Whether the owner's tado account is linked, and the sign-in under way."""
    _same_origin(request)
    return web.json_response({"ok": True, **request.app[TADO].describe()}, headers={"Cache-Control": "no-store"})


async def _tado_link(request: web.Request) -> web.Response:
    """Start the sign-in on tado's page: the answer has its link and the code to check there."""
    tado = await _owner(request)
    try:
        answer = await tado.link()
    except (TadoError, OSError, TimeoutError, ValueError, KeyError) as error:
        return _fail(f"tado: {error}", 502)
    log.info("%s started linking tado", normalize_address(request.remote) or "unknown")
    return web.json_response({"ok": True, **answer}, headers={"Cache-Control": "no-store"})


async def _tado_unlink(request: web.Request) -> web.Response:
    tado = await _owner(request)
    tado.unlink()
    request.app[SPENDING].forget()
    log.info("%s unlinked tado", normalize_address(request.remote) or "unknown")
    return web.json_response({"ok": True, **tado.describe()})


async def _mcp_details(request: web.Request) -> web.Response:
    """How to connect an MCP client. The token only goes to the owner of the house."""
    _same_origin(request)
    viewer = await _viewer(request)
    if not viewer.everyone:
        return _fail("only the owner of the house sees the MCP token", 403)
    return web.json_response(
        {"ok": True, "token": request.app[MCP_SERVER].token, "path": "/mcp"}, headers={"Cache-Control": "no-store"}
    )
