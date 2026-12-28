"""The assistant's tools to look for things and to manage them: what to watch and the TV's library, the championships
and what the house follows of the esports, and the small pages it makes (made.py). Toolbox adds them to tools.py's."""

from __future__ import annotations

import asyncio
from typing import Any

from . import made as made_mod
from . import tv as tv_mod
from .ai import BudgetError
from .catalog import CatalogError, fold
from .esports import EsportsError, said_game, words
from .tools import CHAT, MCP, Context, Tool, Toolbox, ToolError, _object

MAX_LISTED = 40
ORDERS = ("date", "priority", "importance")


# -- what to watch ---------------------------------------------------------------------------------


async def _tv_find(box: Toolbox, ctx: Context, args: dict[str, Any]) -> Any:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ToolError("say what to look for")
    television = next((item for item in box.appliances() if item.kind == "tv"), None)
    skip = args.get("skip") if isinstance(args.get("skip"), list) else []
    try:
        if box.guide.smart:
            box.guide.assistant.budget.take("quick", ctx.actor)
        found = await box.guide.find(
            query,
            apps=tv_mod.apps(box.hub, television) if television else [],
            watched=box.watching.recent(40),
            lang=None,
            skip=[str(name) for name in skip],
            change=str(args.get("change") or ""),
        )
    except (BudgetError, CatalogError) as error:
        raise ToolError(str(error)) from None
    keys = ("title", "name", "kind", "year", "genres", "app", "app_source", "reason", "synopsis", "imdb", "poster")
    return {
        "titles": [
            {key: item[key] for key in keys if item.get(key)} | {"watched": bool(item.get("watched"))}
            for item in found["results"]
        ],
        "note": "Best first. app_source says how sure the app is. Save one with tv_library, start it with "
        "tv_resume_show or tv_search_on_tv.",
    }


def _named(items: list[dict[str, Any]], name: str) -> dict[str, Any] | None:
    folded = fold(name)
    same = (item for item in items if folded in (fold(item["title"]), fold(item.get("name")), item.get("key")))
    return next(same, None) or next((item for item in items if folded and folded in fold(item["title"])), None)


async def _tv_library(box: Toolbox, ctx: Context, args: dict[str, Any]) -> Any:
    watching, action = box.watching, args.get("action")
    name = str(args.get("name") or "").strip()
    if action == "list":
        return {
            "my_list": [
                {key: item.get(key) for key in ("title", "kind", "year", "app", "by_name", "poster")}
                for item in watching.describe_wanted()
            ],
            "following": [
                {key: item.get(key) for key in ("title", "app", "fresh", "by_name", "poster")}
                for item in watching.describe_tracked()
            ],
        }
    if not name:
        raise ToolError("say which title")
    if action == "save":
        kind = "film" if args.get("kind") == "film" else "series"
        title = await box.guide.resolve(name) if kind == "series" else None
        facts = {"name": title.name, "catalog": title.id, "year": title.year} if title else {"year": args.get("year")}
        saved = watching.want({"title": name, "kind": kind, "app": args.get("app"), **facts}, by=ctx.viewer.person)
        return {"ok": True, "saved": saved["title"]}
    if action in ("remove", "first"):
        item = _named(watching.describe_wanted(), name)
        if item is None:
            raise ToolError(f"{name!r} is not in their list")
        if action == "remove":
            watching.unwant(item["key"])
        else:
            watching.rearrange(item["key"], top=True)
        return {"ok": True, action: item["title"]}
    if action == "follow":
        title = await box.guide.resolve(name)
        if title is None:
            raise ToolError(f"no series is known as {name!r}")
        watching.track({"catalog": title.id, "title": title.name, "app": args.get("app")}, by=ctx.viewer.person)
        return {"ok": True, "following": title.name}
    if action == "unfollow":
        item = _named(watching.describe_tracked(), name)
        if item is None or not watching.untrack(item["key"]):
            raise ToolError(f"{name!r} is not followed")
        return {"ok": True, "unfollowed": item["title"]}
    if action == "forget":
        show = watching.find(name)
        if show is None or not watching.forget(show.id):
            raise ToolError(f"{name!r} is not in what they are watching")
        return {"ok": True, "forgotten": show.name}
    raise ToolError("no such action")


# -- the esports -----------------------------------------------------------------------------------


def _esports(box: Toolbox) -> Any:
    if box.briefing is None or getattr(box.briefing, "tournaments", None) is None:
        raise ToolError("esports are not set up in this house")
    return box.briefing


def _game(briefing: Any, said: Any) -> str:
    keys = said_game(said, briefing.catalog)
    if not keys:
        raise ToolError("say which game, by its key in esports_search")
    return keys[0]


async def _championships(box: Toolbox, ctx: Context, args: dict[str, Any]) -> Any:
    briefing = _esports(box)
    order = args.get("order") if args.get("order") in ORDERS else "date"
    query = str(args.get("query") or "").strip()
    try:
        games = [_game(briefing, args["game"])] if args.get("game") else list(briefing.games)
        rows: list[dict[str, Any]] = []
        for game in games:
            if args.get("search") is True and args.get("game"):
                found = await briefing.tournaments.find(game, ctx.actor, query=query)
                rows += [item for item in found["tournaments"] if not query or item["id"] in found["hits"]]
            else:
                listed = briefing.tournaments.listed(game)["tournaments"]
                rows += [item for item in listed if not query or set(words(query).split()) <= set(_said(item))]
    except (EsportsError, BudgetError) as error:
        raise ToolError(str(error)) from None
    if args.get("status") in ("live", "soon", "over"):
        rows = [item for item in rows if item["status"] == args["status"]]
    if order != "date":
        rows.sort(key=lambda item: item[order], reverse=True)
    keys = ("id", "name", "game", "start", "end", "status", "days", "tier", "prize", "priority", "importance")
    return {
        "order": order,
        "total": len(rows),
        "championships": [
            {key: item.get(key) for key in keys}
            | {
                "broadcasts": bool((item.get("guide") or {}).get("sessions")),
                "matches": (item.get("guide") or {}).get("matches", 0),
                "watchable": (item.get("guide") or {}).get("watchable", 0),
                "link": f"#/torneo/{item['id']}",
            }
            for item in rows[:MAX_LISTED]
        ],
        "note": "priority is how much this house would want it now, importance how big it is by itself. When what they "
        "ask for is missing, call again with its game, the query and search true (it takes a few minutes).",
    }


def _said(item: dict[str, Any]) -> list[str]:
    return words(f"{item['name']} {item.get('stage') or ''} {item['start'][:4]}").split()


async def _esports_manage(box: Toolbox, ctx: Context, args: dict[str, Any]) -> Any:
    briefing = _esports(box)
    action, name = args.get("action"), " ".join(str(args.get("name") or "").split())
    try:
        if action == "add_game":  # checked with the sites before anything is kept, like the page does
            found = await briefing.discovery.preview(briefing, name, None, ctx.actor)
            token = found.get("proposal")
            key = briefing.follow_game(found.get("existing"), token, True)
            _fresh(briefing, key, ctx.actor)
            sources = [source["url"] for source in found.get("sources") or []]
            return {"ok": True, "following": briefing.catalog[key].name, "game": key, "sources": sources}
        if action in ("show_results", "hide_results"):
            briefing.set_prefs({"spoilers": action == "show_results"})
            briefing.on_change()
            return {"ok": True, "results_shown": briefing.spoilers}
        key = _game(briefing, args.get("game"))
        if action in ("follow_game", "unfollow_game"):
            briefing.follow_game(key, None, action == "follow_game")
            if action == "follow_game":
                _fresh(briefing, key, ctx.actor)
            briefing.on_change()
            return {"ok": True, "games": list(briefing.games)}
        if action in ("follow_team", "unfollow_team"):
            if not words(name):
                raise ToolError("say which team or player")
            rest = [one for one in briefing.follows.get(key, []) if words(one) != words(name)]
            if action == "unfollow_team" and len(rest) == len(briefing.follows.get(key, [])):
                raise ToolError(f"{name!r} is not followed")
            briefing.set_prefs({"follows": {key: [*rest, name] if action == "follow_team" else rest}})
            briefing.on_change()
            return {"ok": True, "following": briefing.follows[key]}
        if action == "find_channels":
            return {"ok": True, **await briefing.find_sources(key, ctx.actor)}
        if action == "refresh":
            await briefing.ask_again([key])
            return {"ok": True, "note": "started: it takes a minute or two"}
    except (EsportsError, BudgetError) as error:
        raise ToolError(str(error)) from None
    raise ToolError("no such action")


def _fresh(briefing: Any, key: str, actor: str) -> None:
    """A game just followed: its briefing and its championships are looked for, without waiting for them."""
    from .esports_brief import _brief_new  # noqa: PLC0415 - it imports the assistant's routes, which import this

    briefing.on_new_game(key, actor)
    task = asyncio.create_task(_brief_new(briefing, key))
    briefing._tasks.add(task)  # noqa: SLF001 - held, like the rest of what it leaves running
    task.add_done_callback(briefing._tasks.discard)  # noqa: SLF001


# -- the pages it makes ----------------------------------------------------------------------------


async def _view_list(box: Toolbox, _ctx: Context, args: dict[str, Any]) -> Any:
    return {"views": box.made.describe(str(args.get("query") or ""))}


async def _view_get(box: Toolbox, _ctx: Context, args: dict[str, Any]) -> Any:
    try:
        page = box.made.need(args.get("id"))
    except made_mod.MadeError as error:
        raise ToolError(str(error)) from None
    return {**box.made.told(page), "html": page["html"], "state": page["state"]}


async def _view_save(box: Toolbox, ctx: Context, args: dict[str, Any]) -> Any:
    try:
        return {"ok": True, "view": box.made.save(args, ctx.viewer.person)}
    except made_mod.MadeError as error:
        raise ToolError(str(error)) from None


_OR_NULL = {"type": ["string", "null"]}
WRITTEN = frozenset({CHAT, MCP})  # html is not dictated: the voice does not write pages

TOOLS = [
    Tool(
        "tv_find",
        "Find films and series for a title or a wish («algo corto y divertido», «pelis como Arrival de menos de dos "
        "horas»), with their app, their IMDb score and why each. `change` corrects a search just made («más "
        "recientes», «sin terror», «solo películas»); `skip`: the titles already shown.",
        _object(
            {
                "query": {"type": "string"},
                "change": _OR_NULL,
                "skip": {"type": ["array", "null"], "items": {"type": "string"}},
            },
            ["query", "change", "skip"],
        ),
        _tv_find,
    ),
    Tool(
        "tv_library",
        "Manage the TV's library: list («Mi lista» and the series followed), save a film or series for one day, "
        "remove it, put it first; follow a series to hear of its new episodes, unfollow it; forget takes one off "
        "«Seguir viendo». Several titles are several calls.",
        _object(
            {
                "action": {
                    "type": "string",
                    "enum": ["list", "save", "remove", "first", "follow", "unfollow", "forget"],
                },
                "name": {"type": ["string", "null"], "description": "the title; null to list"},
                "kind": {"type": ["string", "null"], "enum": ["film", "series", None], "description": "for save"},
                "year": {"type": ["integer", "null"], "description": "for save"},
                "app": {"type": ["string", "null"], "description": "the app it is on, when known"},
            },
            ["action", "name", "kind", "year", "app"],
        ),
        _tv_library,
        writes=True,
    ),
    Tool(
        "esports_championships",
        "The championships of the games the house follows, past and to come, in order of date, of priority (what this "
        "house would want now) or of importance (how big each is). `search` true looks for one of any year that is "
        "not there yet, in `game`.",
        _object(
            {
                "game": {"type": ["string", "null"], "description": "a key of esports_search; null for all"},
                "query": {"type": ["string", "null"], "description": "words of its name, its year"},
                "order": {"type": ["string", "null"], "enum": [*ORDERS, None]},
                "status": {"type": ["string", "null"], "enum": ["live", "soon", "over", None]},
                "search": {"type": ["boolean", "null"]},
            },
            ["game", "query", "order", "status", "search"],
        ),
        _championships,
    ),
    Tool(
        "esports_manage",
        "Change what the house follows of the esports, when asked to: add_game looks for a new game or competition by "
        "`name`, checks its channels and follows it (a minute or two); follow_game and unfollow_game, for one of the "
        "catalog; follow_team and unfollow_team, for a team or player (`name`) of `game`; find_channels looks again "
        "for everywhere a game is broadcast; refresh makes its briefing again; show_results and hide_results.",
        _object(
            {
                "action": {
                    "type": "string",
                    "enum": [
                        "add_game",
                        "follow_game",
                        "unfollow_game",
                        "follow_team",
                        "unfollow_team",
                        "find_channels",
                        "refresh",
                        "show_results",
                        "hide_results",
                    ],
                },
                "game": {"type": ["string", "null"], "description": "a key of esports_search"},
                "name": _OR_NULL,
            },
            ["action", "game", "name"],
        ),
        _esports_manage,
        writes=True,
    ),
    Tool(
        "view_list",
        "Search saved views by title, topic, tool or source, pinned first. Use view_open to show one.",
        _object({"query": _OR_NULL}),
        _view_list,
        WRITTEN,
    ),
    Tool(
        "view_get",
        "One of those pages whole, with its html: read it before changing it.",
        _object({"id": {"type": "string"}}, ["id"]),
        _view_get,
        WRITTEN,
    ),
    Tool(
        "view_save",
        "Make a small interactive page («vista») for the house, or change one (its `id`, with all its html again): a "
        "vote, a comparison, a bracket to fill in, a game, a countdown, a board with buttons. Use it when they ask for "
        "something to look at or to touch rather than an answer. It opens in Atalaya by itself. " + made_mod.GUIDE,
        _object(
            {
                "id": {"type": ["string", "null"], "description": "null for a new one"},
                "title": {"type": "string"},
                "emoji": {"type": "string"},
                "about": {"type": "string", "description": "what it is for, in a few words"},
                "tools": {
                    "type": "array",
                    "items": {"type": "string", "enum": sorted(made_mod.READS | made_mod.TAPS)},
                    "description": "the tools its script runs, and no others",
                },
                "html": {"type": "string"},
                "revision": {"type": ["integer", "null"], "description": "from view_get when editing"},
                "sources": {
                    "type": ["array", "null"],
                    "items": {"type": "string"},
                    "description": "allowed source ids from view_sources. Omit to keep existing ids",
                },
            },
            ["id", "title", "emoji", "about", "tools", "html"],
        ),
        _view_save,
        WRITTEN,
        writes=True,
    ),
]
