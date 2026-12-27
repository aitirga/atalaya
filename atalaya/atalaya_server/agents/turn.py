"""The tools a client may use while it answers one question: a small MCP server on this machine only.

It listens on a port of its own at 127.0.0.1, never on the page's, and each question gets a key that stops working
when it is answered. A key opens only that question's tools, run for the person who asked.
"""

from __future__ import annotations

import hmac
import json
import secrets
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import Any

from aiohttp import web

from .. import __version__
from ..hub import log

MAX_BODY = 1024 * 1024
PROTOCOL = "2025-06-18"


@dataclass
class TurnTool:
    name: str
    description: str
    parameters: dict[str, Any]
    run: Callable[[dict[str, Any]], Awaitable[tuple[str, bool]]]  # what it says, and whether it went well
    writes: bool = False


class Turns:
    def __init__(self) -> None:
        self._open: dict[str, dict[str, TurnTool]] = {}
        self._runner: web.AppRunner | None = None
        self._url = ""

    async def _start(self) -> None:
        if self._runner is not None:
            return
        app = web.Application(client_max_size=MAX_BODY)
        app.router.add_route("*", "/mcp", self._handle)
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        await web.TCPSite(self._runner, "127.0.0.1", 0).start()
        self._url = f"http://127.0.0.1:{self._runner.addresses[0][1]}/mcp"

    async def close(self) -> None:
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    @asynccontextmanager
    async def open(self, tools: list[TurnTool]) -> AsyncIterator[tuple[str, str]]:
        await self._start()
        key = secrets.token_urlsafe(32)
        self._open[key] = {tool.name: tool for tool in tools}
        try:
            yield self._url, key
        finally:
            self._open.pop(key, None)

    def _tools(self, request: web.Request) -> dict[str, TurnTool] | None:
        given = request.headers.get("Authorization", "").removeprefix("Bearer ").strip().encode()
        return next((tools for key, tools in self._open.items() if hmac.compare_digest(key.encode(), given)), None)

    async def _handle(self, request: web.Request) -> web.Response:
        tools = self._tools(request)
        if tools is None or request.headers.get("Origin"):
            return web.json_response({"error": "closed"}, status=401)
        if request.method != "POST":
            return web.Response(status=405 if request.method == "GET" else 204)
        try:
            message = json.loads(await request.text())
            ident, method, params = message.get("id"), message.get("method"), message.get("params") or {}
        except (ValueError, AttributeError):
            return web.Response(status=400)
        if ident is None or method is None:
            return web.Response(status=202)
        answer = {"jsonrpc": "2.0", "id": ident}
        if method == "initialize":
            answer["result"] = {
                "protocolVersion": params.get("protocolVersion") or PROTOCOL,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "atalaya", "version": __version__},
            }
        elif method == "tools/list":
            answer["result"] = {
                "tools": [
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "inputSchema": tool.parameters,
                        "annotations": {"readOnlyHint": not tool.writes},
                    }
                    for tool in tools.values()
                ]
            }
        elif method == "tools/call" and params.get("name") in tools:
            text, good = await self._call(tools[params["name"]], params.get("arguments"))
            answer["result"] = {"content": [{"type": "text", "text": text}], "isError": not good}
        elif method in ("resources/list", "prompts/list", "resources/templates/list"):
            answer["result"] = {"resourceTemplates" if "templates" in method else method.split("/")[0]: []}
        elif method == "ping":
            answer["result"] = {}
        else:
            answer["error"] = {"code": -32601, "message": "not found"}
        return web.json_response(answer)

    @staticmethod
    async def _call(tool: TurnTool, arguments: Any) -> tuple[str, bool]:
        try:
            return await tool.run(arguments if isinstance(arguments, dict) else {})
        except Exception:  # noqa: BLE001 - a tool that fails is told to the client, which goes on
            log.exception("the agent's tool %s failed", tool.name)
            return "the tool failed", False
