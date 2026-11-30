"""The deploy tool against a stand-in Home Assistant with a Supervisor."""

import sys
from pathlib import Path

import pytest
from aiohttp import web

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "tools"))
import deploy  # noqa: E402


class FakeSupervisor:
    def __init__(self, installed="0.1.0", latest="0.2.0", has_app=True):
        self.installed, self.latest, self.has_app = installed, latest, has_app
        self.requests = []

    def store(self):
        apps = [
            {
                "slug": "core_mosquitto",
                "installed": True,
                "version": "7",
                "version_latest": "7",
                "update_available": False,
            }
        ]
        if self.has_app:
            apps.append(
                {
                    "slug": "541f5e19_atalaya",
                    "installed": True,
                    "version": self.installed,
                    "version_latest": self.latest,
                    "update_available": self.installed != self.latest,
                }
            )
        return {"addons": apps, "repositories": []}

    async def handler(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        await ws.send_json({"type": "auth_required"})
        ok = (await ws.receive_json()).get("access_token") == "good"
        await ws.send_json({"type": "auth_ok" if ok else "auth_invalid"})
        if not ok:
            return ws
        async for message in ws:
            data = message.json()
            self.requests.append((data["method"], data["endpoint"], data.get("data")))
            result = None
            if data["endpoint"] == "/store":
                result = self.store()
            elif data["endpoint"].endswith("/update"):
                self.installed = self.latest
            await ws.send_json({"id": data["id"], "type": "result", "success": True, "result": result})
        return ws


@pytest.fixture
async def home_assistant(aiohttp_server):
    async def start(**options):
        fake = FakeSupervisor(**options)
        app = web.Application()
        app.router.add_get("/api/websocket", fake.handler)
        server = await aiohttp_server(app)
        return fake, f"http://127.0.0.1:{server.port}"

    return start


async def test_refreshes_the_store_then_updates(home_assistant):
    fake, url = await home_assistant()
    assert await deploy.deploy(url, "good") == "Atalaya 0.2.0 is installed and running."
    assert fake.requests == [
        ("post", "/store/reload", None),
        ("get", "/store", None),
        ("post", "/store/addons/541f5e19_atalaya/update", {"backup": False}),
        ("get", "/store", None),
    ]


async def test_does_nothing_when_up_to_date(home_assistant):
    fake, url = await home_assistant(installed="0.2.0")
    assert await deploy.deploy(url, "good") == "Atalaya 0.2.0 is already the newest version."
    assert not any(endpoint.endswith("/update") for _, endpoint, _ in fake.requests)


async def test_reports_a_missing_app_and_a_bad_token(home_assistant):
    _, url = await home_assistant(has_app=False)
    with pytest.raises(deploy.DeployError, match="not installed"):
        await deploy.deploy(url, "good")
    with pytest.raises(deploy.DeployError, match="refused the token"):
        await deploy.deploy(url, "bad")
