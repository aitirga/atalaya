"""The house as an MCP server, so Claude Code, Claude Desktop or any MCP client can use it.

Streamable HTTP transport at /mcp, answering each JSON-RPC request with plain
JSON (no server-initiated messages, so no event stream). The client proves who
it is with a bearer token: the `mcp_token` option, or one generated on first
start and shown in Settings to the owner of the house.

    claude mcp add --transport http atalaya http://homeassistant.local:8099/mcp \\
        --header "Authorization: Bearer <token>"

The tools are the ones in tools.py; an MCP client may also save automations
and scripts, which the page only drafts.
"""

from __future__ import annotations

import hmac
import json
import secrets
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from aiohttp import web

from . import __version__
from .hub import log
from .tools import MCP, Context, Toolbox, ToolError
from .viewer import Viewer

PROTOCOL_VERSIONS = ("2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05")
MAX_REQUEST = 256 * 1024

INSTRUCTIONS = (
    "Atalaya is a home dashboard over Home Assistant. Start with home_overview, which lists the areas, what is in "
    "them and the appliances. Use call_service to switch things and control_appliance for the oven, dishwasher, "
    "washer and TV (oven_status and oven_control for the oven when the house has its scripts: duration, more time, "
    "delayed start, kitchen timer). Announcements out loud in some rooms (a sound, words or both): "
    "announce_options, then announce. "
    "The family's shopping list: shopping_list, shopping_add, shopping_update. Automations and "
    "scripts: draft them with propose_automation/propose_script to show the person, "
    "and save them with save_automation/save_script once they agree. Locks and alarm panels are not available."
)


def load_token(configured: str | None, path: Path) -> str:
    """The configured token, or the one generated earlier, or a new one (kept in `path`)."""
    if configured and configured.strip():
        return configured.strip()
    try:
        stored = path.read_text().strip()
        if len(stored) >= 32:
            return stored
    except OSError:
        pass
    token = secrets.token_urlsafe(32)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(token)
        path.chmod(0o600)
    except OSError as error:
        log.warning("could not keep the MCP token in %s (%s): it changes on every start", path, error)
    return token


class MCPServer:
    def __init__(self, toolbox: Toolbox, token: str) -> None:
        self.toolbox = toolbox
        self.token = token

    def authorized(self, request: web.Request) -> bool:
        header = request.headers.get("Authorization", "")
        scheme, _, given = header.partition(" ")
        return scheme.lower() == "bearer" and hmac.compare_digest(given.strip().encode(), self.token.encode())

    async def handle(self, request: web.Request) -> web.StreamResponse:
        # A browser page on another site must not reach this through a visitor (DNS rebinding);
        # MCP clients send no Origin at all.
        origin = request.headers.get("Origin")
        if origin and urlsplit(origin).netloc != request.host:
            raise web.HTTPForbidden(text="cross-origin MCP request refused")
        if request.method == "GET":
            # No server-to-client stream: every answer comes in the POST's response.
            raise web.HTTPMethodNotAllowed("GET", ["POST"])
        if request.method == "DELETE":
            return web.Response(status=204)
        if not self.authorized(request):
            return web.json_response(
                {"error": "missing or wrong bearer token"},
                status=401,
                headers={"WWW-Authenticate": 'Bearer realm="atalaya"'},
            )
        if request.content_length and request.content_length > MAX_REQUEST:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_REQUEST, actual_size=request.content_length)
        try:
            payload = json.loads(await request.text())
        except ValueError:
            return web.json_response(_error(None, -32700, "parse error"), status=400)

        actor = f"mcp@{request.remote or 'unknown'}"
        if isinstance(payload, list):
            answers = [a for a in [await self.dispatch(item, actor) for item in payload] if a is not None]
            return web.json_response(answers) if answers else web.Response(status=202)
        answer = await self.dispatch(payload, actor)
        if answer is None:
            return web.Response(status=202)
        return web.json_response(answer)

    async def dispatch(self, message: Any, actor: str) -> dict[str, Any] | None:
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0":
            return _error(None, -32600, "invalid request")
        ident, method, params = message.get("id"), message.get("method"), message.get("params") or {}
        if ident is None or method is None:
            return None  # a notification (initialized, cancelled) or a response: nothing to answer
        try:
            if method == "initialize":
                asked = params.get("protocolVersion")
                return _result(
                    ident,
                    {
                        "protocolVersion": asked if asked in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0],
                        "capabilities": {"tools": {"listChanged": False}},
                        "serverInfo": {"name": "atalaya", "title": "Atalaya", "version": __version__},
                        "instructions": INSTRUCTIONS,
                    },
                )
            if method == "ping":
                return _result(ident, {})
            if method == "tools/list":
                tools = [
                    {
                        "name": tool.name,
                        "description": tool.description,
                        "inputSchema": tool.parameters,
                        "annotations": {"readOnlyHint": not tool.writes},
                    }
                    for tool in self.toolbox.for_audience(MCP)
                ]
                return _result(ident, {"tools": tools})
            if method == "tools/call":
                return _result(ident, await self.call(params, actor))
            if method in ("resources/list", "prompts/list"):
                return _result(ident, {method.split("/")[0]: []})
            return _error(ident, -32601, f"method not found: {method}")
        except Exception:  # noqa: BLE001 - a bad call must not take the endpoint down
            log.exception("MCP %s failed", method)
            return _error(ident, -32603, "internal error")

    async def call(self, params: dict[str, Any], actor: str) -> dict[str, Any]:
        name = params.get("name")
        context = Context(self.toolbox.hub, Viewer(address="mcp", everyone=True), MCP, actor)
        try:
            result = await self.toolbox.run(str(name), params.get("arguments") or {}, context)
        except ToolError as error:
            return {"content": [{"type": "text", "text": str(error)}], "isError": True}
        text = json.dumps(result, ensure_ascii=False, default=str)
        return {"content": [{"type": "text", "text": text}], "isError": False}


def _result(ident: Any, result: dict[str, Any]) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "result": result}


def _error(ident: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": ident, "error": {"code": code, "message": message}}
