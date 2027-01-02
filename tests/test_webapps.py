from pathlib import Path

import pytest
from aiohttp import web
from atalaya_server.access import COOKIE, Access
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.hub import HubError
from atalaya_server.webapps import WebApps

WEB = Path(__file__).parents[1] / "atalaya" / "web"


async def test_public_webapp_is_a_separate_handler(aiohttp_client, aiohttp_server):
    calls = []

    async def upstream(request):
        calls.append((request.path_qs, request.headers, await request.read()))
        return web.Response(text="games", headers={"Set-Cookie": "bad=yes", "Service-Worker-Allowed": "/"})

    server = web.Application()
    server.router.add_route("*", "/{path:.*}", upstream)
    target = await aiohttp_server(server)

    async def lookup(name):
        assert name == "games"
        return target.make_url("/")

    apps = WebApps(["games", "api", "static", "bad/path"], None)
    apps.target = lookup
    hub = DemoHub()
    access = Access(hub, None, "outside.example", 0)
    client = await aiohttp_client(create_app(hub, static_dir=WEB, access=access, webapps=apps))
    access.port = client.server.port
    headers = {"Host": access.host, "Cookie": f"{COOKIE}=secret", "Authorization": "player", "X-Real-IP": "bad"}
    r = await client.put("/games/api/me?q=2", headers=headers, data=b"test")
    assert r.status == 200 and await r.text() == "games"
    assert "Set-Cookie" not in r.headers and "Service-Worker-Allowed" not in r.headers
    assert "https://outside.example/games/" in r.headers["Content-Security-Policy"]
    path, sent, body = calls.pop()
    assert path == "/api/me?q=2" and body == b"test"
    assert "Cookie" not in sent and sent["Authorization"] == "player" and sent["X-Real-IP"] == "127.0.0.1"
    r = await client.get("/games", headers=headers, allow_redirects=False)
    assert r.status == 308 and r.headers["Location"] == "/games/"
    for path in ("/", "/games2/", "/api/health", "/static/other"):
        assert (await client.get(path, headers=headers)).status == 401
    assert (await client.get("/games/", headers={"Host": "other.example"})).status == 403
    assert (await client.post("/games/", headers={**headers, "Origin": "https://other.example"})).status == 403
    assert (await client.get("/games//foo", headers=headers)).status == 400
    assert not calls


async def test_only_local_supervisor_apps():
    info = {"slug": "local_games", "state": "started", "ip_address": "172.30.33.4"}

    async def read(endpoint):
        assert endpoint == "/addons/local_games/info"
        return info

    apps = WebApps(["games"], read)
    for address in ("127.0.0.1", "172.30.32.1", "192.168.1.1"):
        info["ip_address"] = address
        with pytest.raises(HubError):
            await apps.target("games")
    info["ip_address"] = "172.30.33.4"
    assert str(await apps.target("games")) == "http://172.30.33.4:8080"


async def test_cosecre_desktop(aiohttp_client, aiohttp_server):
    async def upstream(request):
        assert request.path == "/api/v1/test"
        assert request.headers["Authorization"] == "Bearer test"
        assert "Cookie" not in request.headers and request.headers["Range"] == "bytes=0-1"
        return web.Response(status=206, body=b"ok", headers={"Content-Range": "bytes 0-1/8", "Set-Cookie": "bad=1"})

    server = web.Application()
    server.router.add_route("*", "/{path:.*}", upstream)
    target = await aiohttp_server(server)

    async def lookup(name):
        assert name == "cosecre"
        return target.make_url("/")

    apps = WebApps(["cosecre", "games"], None)
    apps.target = lookup
    hub = DemoHub()
    access = Access(hub, None, "outside.example", 0)
    client = await aiohttp_client(create_app(hub, static_dir=WEB, access=access, webapps=apps))
    access.port = client.server.port
    path = "/cosecre/api/v1/test"
    headers = {"Host": access.host, "Origin": "null", "Access-Control-Request-Method": "POST"}
    assert (await client.options(path, headers=headers)).status == 204
    for other in ("/games/api/v1/test", "/cosecre/", "/cosecre/api/health"):
        assert (await client.options(other, headers=headers)).status == 403
    assert (await client.post(path, headers={**headers, "Origin": "https://other.example"})).status == 403
    r = await client.get(
        path, headers={**headers, "Cookie": "secret=1", "Authorization": "Bearer test", "Range": "bytes=0-1"}
    )
    assert r.status == 206 and await r.read() == b"ok"
    assert r.headers["Content-Range"] == "bytes 0-1/8"
    assert r.headers["Access-Control-Allow-Origin"] == "null"
    assert "Access-Control-Allow-Credentials" not in r.headers and "Set-Cookie" not in r.headers
