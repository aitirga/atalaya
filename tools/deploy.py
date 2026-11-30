"""Make the Home Assistant on your network install the newest Atalaya now.

Home Assistant notices a new release on its own, but only when it next refreshes
the app store. This asks it to refresh and update straight away. It needs
HA_URL and HA_TOKEN (a long-lived token of an administrator) in the environment,
which `just deploy` loads from .env, and must run from the same network.
"""

from __future__ import annotations

import asyncio
import os
import sys
from typing import Any

import aiohttp

SLUG_SUFFIX = "_atalaya"
UPDATE_TIMEOUT = 15 * 60  # the device rebuilds the image


class DeployError(RuntimeError):
    pass


class Supervisor:
    """The Supervisor API, reached through Home Assistant's WebSocket."""

    def __init__(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        self._ws = ws
        self._next_id = 0

    async def request(self, endpoint: str, method: str = "get", data: dict[str, Any] | None = None) -> Any:
        self._next_id += 1
        message: dict[str, Any] = {
            "id": self._next_id,
            "type": "supervisor/api",
            "endpoint": endpoint,
            "method": method,
            "timeout": None,
        }
        if data is not None:
            message["data"] = data
        await self._ws.send_json(message)
        while True:
            answer = await self._ws.receive_json(timeout=UPDATE_TIMEOUT)
            if answer.get("id") != self._next_id or answer.get("type") != "result":
                continue
            if not answer.get("success"):
                error = answer.get("error") or {}
                raise DeployError(f"{method.upper()} {endpoint}: {error.get('message') or error.get('code')}")
            return answer.get("result")


def find_app(store: dict[str, Any]) -> dict[str, Any]:
    for app in store.get("addons", []):
        if app["slug"].endswith(SLUG_SUFFIX) and app.get("installed"):
            return app
    raise DeployError("Atalaya is not installed on this Home Assistant")


async def deploy(url: str, token: str) -> str:
    ws_url = url.rstrip("/").replace("http", "ws", 1) + "/api/websocket"
    async with aiohttp.ClientSession() as http, http.ws_connect(ws_url, max_msg_size=0) as ws:
        await ws.receive_json(timeout=30)
        await ws.send_json({"type": "auth", "access_token": token})
        if (await ws.receive_json(timeout=30)).get("type") != "auth_ok":
            raise DeployError("Home Assistant refused the token")

        supervisor = Supervisor(ws)
        await supervisor.request("/store/reload", "post")
        app = find_app(await supervisor.request("/store"))
        if not app.get("update_available"):
            return f"Atalaya {app['version']} is already the newest version."
        print(f"Updating Atalaya {app['version']} -> {app['version_latest']} (the device rebuilds the image)...")
        await supervisor.request(f"/store/addons/{app['slug']}/update", "post", {"backup": False})
        app = find_app(await supervisor.request("/store"))
        return f"Atalaya {app['version']} is installed and running."


def main() -> int:
    url, token = os.environ.get("HA_URL"), os.environ.get("HA_TOKEN")
    if not url or not token:
        print("Set HA_URL and HA_TOKEN in .env (see .env.example).", file=sys.stderr)
        return 2
    try:
        print(asyncio.run(deploy(url, token)))
    except (DeployError, aiohttp.ClientError, TimeoutError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
