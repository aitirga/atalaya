"""Aijune's chess tutor (chess_tutor.py): its door is a stand-in and so are the plans' clients."""

import json

import aiohttp
import pytest
from aiohttp import web
from atalaya_server import assistant_routes, chess_tutor
from atalaya_server.access import Access
from atalaya_server.agents.clients import Answer, Exhausted
from atalaya_server.ai import Assistant
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.mcp import MCPServer
from atalaya_server.tools import Toolbox
from atalaya_server.webapps import WebApps
from test_agents import WEB, Key, plans

KEY = "aj_" + "k" * 43


class Door:
    """What backend/tutor.py of Aijune answers."""

    def __init__(self):
        self.rows, self.saved, self.asked, self.key = [], {}, [], KEY

    async def handle(self, request):
        if request.headers.get("Authorization") != f"Bearer {self.key}":
            return web.json_response({"error": "no"}, status=401)
        message = await request.json()
        method, params = message["method"], message["params"]
        self.asked.append(params.get("name") or method)
        if method == "initialize":
            result = {"instructions": "Tutor de ajedrez."}
        elif method == "tools/list":
            names = ("pendientes", "partidas", "partida", "analizar", "guardar_repaso")
            result = {"tools": [{"name": n, "description": n, "inputSchema": {"type": "object"}} for n in names]}
        elif method == "tools/call":
            said = self.call(params["name"], params["arguments"])
            result = {"content": [{"type": "text", "text": json.dumps(said)}], "isError": False}
        else:
            result = {}
        return web.json_response({"jsonrpc": "2.0", "id": message["id"], "result": result})

    def call(self, name, given):
        if name == "pendientes":
            return {"pendientes": self.rows}
        if name == "guardar_repaso":
            self.rows = [row for row in self.rows if row["id"] != given["id"]]
            self.saved[given["id"]] = given["resumen"]
        return {"ok": True}


async def use(ask, name, **arguments):
    """What the official client does with a turn's tools."""
    message = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": arguments}}
    async with (
        aiohttp.ClientSession() as session,
        session.post(ask.tools[0], json=message, headers={"Authorization": f"Bearer {ask.tools[1]}"}) as response,
    ):
        answer = await response.json()
        return answer.get("result")


async def writes(ask):
    ident = ask.parts[0]["text"].split("«")[1].split("»")[0]
    assert not (await use(ask, "partida", id=ident))["isError"]
    assert (await use(ask, "partida", id="another-game"))["isError"]
    assert await use(ask, "partidas") is None
    await use(ask, "guardar_repaso", id=ident, resumen="Bien jugado")
    return Answer("done", 10, 0, 5)


async def idle(_ask):
    return Answer("done")


@pytest.fixture
async def door(aiohttp_server):
    door = Door()
    app = web.Application()
    app.router.add_post(chess_tutor.DOOR, door.handle)
    server = await aiohttp_server(app)

    async def target(name):
        assert name == "aijune"
        return server.make_url("/")

    door.target = target
    return door


async def made(tmp_path, door, **said):
    agents = await plans(tmp_path, **said)
    tutor = chess_tutor.ChessTutor(Key(agents), door.target, tmp_path / "chess.json")
    await tutor.connect(KEY, "person.ana")
    return tutor


async def test_a_plan_writes_what_the_player_asked_for(tmp_path, door):
    tutor = await made(tmp_path, door, claude=[writes])
    door.rows = [{"id": "game-1", "jugadas": 40, "pedido": 5}]
    assert await tutor.step() == "game-1"
    assert door.saved == {"game-1": "Bien jugado"} and tutor.last and tutor.assistant.paid == 0
    asked = tutor.assistant.agents.clients["claude"].asked[0]
    assert asked.instructions == "Tutor de ajedrez." and not asked.web
    assert await tutor.step() is None
    await tutor.assistant.agents.close()


async def test_the_chosen_model_writes_it_and_the_next_one_when_it_cannot(tmp_path, door):
    tutor = await made(tmp_path, door, claude=[writes], codex=[Exhausted("no more")])
    agents = tutor.assistant.agents
    agents.choose({"tasks": {"chess": "codex:gpt-6.3-astra"}})
    door.rows = [{"id": "game-1", "pedido": 5}]
    assert await tutor.step() == "game-1"
    assert len(agents.clients["codex"].asked) == len(agents.clients["claude"].asked) == 1
    await agents.close()


async def test_without_a_plan_of_who_connected_it_the_review_waits_and_nothing_is_paid(tmp_path, door):
    tutor = await made(tmp_path, door)
    door.rows, door.asked = [{"id": "game-1", "pedido": 5}], []
    tutor.assistant.agents.owner = {"claude": "person.another"}
    assert await tutor.step() is None
    assert not door.asked and tutor.assistant.paid == 0 and door.rows


async def test_a_review_that_is_not_handed_in_is_not_insisted_on(tmp_path, door):
    tutor = await made(tmp_path, door, claude=[idle] * 9)
    now = [1_800_000_000.0]
    tutor.clock = tutor.assistant.agents.clock = lambda: now[0]
    door.rows = [{"id": "game-1", "pedido": 5}]
    claude = tutor.assistant.agents.clients["claude"]
    for wait, times in ((0, 1), (60, 1), (600, 2), (600, 2), (3600, 3), (9 * 86400, 3)):
        now[0] += wait
        assert await tutor.step() is None
        assert len(claude.asked) == times
    door.rows = [{"id": "game-1", "pedido": 6}]  # asked for again
    claude.said = [writes]
    assert await tutor.step() == "game-1"
    await tutor.assistant.agents.close()


async def test_a_day_has_its_limit(tmp_path, door, monkeypatch):
    monkeypatch.setattr(chess_tutor, "MAX_A_DAY", 1)
    tutor = await made(tmp_path, door, claude=[writes, writes])
    door.rows = [{"id": "game-1", "pedido": 5}, {"id": "game-2", "pedido": 6}]
    assert [await tutor.step(), await tutor.step()] == ["game-1", None]
    await tutor.assistant.agents.close()


async def test_a_key_taken_back_stops_it_and_is_kept_apart(tmp_path, door):
    tutor = await made(tmp_path, door)
    kept = tmp_path / "chess.json"
    assert kept.stat().st_mode & 0o077 == 0
    again = chess_tutor.ChessTutor(tutor.assistant, door.target, kept)
    assert (again.key, again.person) == (KEY, "person.ana")
    door.key = "aj_" + "n" * 43
    assert await again.step() is None and again.describe()["refused"]
    with pytest.raises(chess_tutor.Refused):
        await again.connect(KEY, "person.ana")
    again.leave()
    assert not kept.exists() and not again.describe()["connected"]


async def test_settings_connects_it_and_never_shows_the_key(aiohttp_client, tmp_path, door):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB)
    toolbox = Toolbox(hub)
    ai = Assistant(toolbox, "")
    ai.agents = await plans(tmp_path, owner="person.another")
    tutor = chess_tutor.ChessTutor(ai, door.target, tmp_path / "chess.json")
    chess_tutor.setup(app, tutor, assistant_routes._viewer, assistant_routes._same_origin)
    assistant_routes.setup(app, toolbox, ai, MCPServer(toolbox, "t" * 40))
    page = await aiohttp_client(app)
    origin = {"Origin": f"http://{page.host}:{page.port}"}
    path = "/api/chess-tutor"
    assert (await page.put(path, json={"key": KEY})).status == 403  # no page of ours asked it
    assert (await page.put(path, json={"key": KEY}, headers=origin)).status == 409  # with no plan of theirs
    ai.agents.owner = {"codex": (await hub.identify("127.0.0.1")).person}
    for bad in ("x", "aj_" + "z" * 43, 3):
        assert (await page.put(path, json={"key": bad}, headers=origin)).status == 400
    answer = await page.put(path, json={"key": KEY}, headers=origin)
    assert answer.status == 200 and KEY not in await answer.text()
    shown = await (await page.get(path)).json()
    assert shown["connected"] and shown["here"] and KEY not in json.dumps(shown)
    assert not (await (await page.delete(path, headers=origin)).json())["connected"]
    hub.sees_everyone = frozenset()
    assert (await page.get(path)).status == 403


async def test_asking_for_a_review_wakes_it(aiohttp_client, aiohttp_server, tmp_path, door):
    async def upstream(request):
        return web.json_response({}, status=409 if "full" in request.path else 200)

    server = web.Application()
    server.router.add_route("*", "/{path:.*}", upstream)
    target = await aiohttp_server(server)
    apps = WebApps(["aijune"], None)

    async def lookup(_name):
        return target.make_url("/")

    apps.target = lookup
    tutor = chess_tutor.ChessTutor(Key(await plans(tmp_path)), door.target, None)
    apps.heard = tutor.heard
    hub = DemoHub()
    access = Access(hub, None, "outside.example", 0)
    page = await aiohttp_client(create_app(hub, static_dir=WEB, access=access, webapps=apps))
    access.port = page.server.port
    base = "/aijune/api/ajedrez/tutor/repasos/"

    async def woke(method, path):
        tutor.wake.clear()
        await page.request(method, path, headers={"Host": access.host}, data=b"{}" if method != "GET" else None)
        return tutor.wake.is_set()

    assert not await woke("PUT", base + "game-1")  # nobody has connected it
    tutor.key = KEY
    assert await woke("PUT", base + "game-1")
    assert not await woke("DELETE", base + "game-1")
    assert not await woke("PUT", base + "full-1")
    assert not await woke("PUT", "/aijune/api/me")
