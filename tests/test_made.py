"""The pages the assistant makes (made.py) and its tools to look for and to manage (manage_tools.py)."""

import json
import shutil
import subprocess

import pytest
from atalaya_server import assistant_routes
from atalaya_server import made as made_mod
from atalaya_server.ai import Assistant, _clip, _event_for
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.esports import EsportsError
from atalaya_server.esports_brief import demo_briefing
from atalaya_server.esports_tournaments import Tournaments
from atalaya_server.made import READS, TAPS, Made, MadeError, demo_made, permitted
from atalaya_server.mcp import MCPServer
from atalaya_server.tools import CHAT, MCP, VOICE, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from test_assistant import WEB, origin

OWNER = Viewer(address="127.0.0.1", person="person.ana", everyone=True)
PAGE = {"title": "Voto", "emoji": "🍿", "about": "x", "tools": ["tv_watched", "call_service"], "html": "<p>Hola</p>"}


def house():
    hub = DemoHub()
    return Toolbox(hub), Context(hub, OWNER, CHAT, "127.0.0.1")


async def served(aiohttp_client):
    box, _ = house()
    ai = Assistant(box, None)
    app = create_app(box.hub, static_dir=WEB, language="es")
    assistant_routes.setup(app, box, ai, MCPServer(box, "x" * 32))
    made_mod.setup(app, box.made, box.hub)
    return await aiohttp_client(app), box


# -- the pages ---------------------------------------------------------------------------------------------


def test_a_page_is_kept_changed_and_put_back(tmp_path):
    made = Made(tmp_path, clock=lambda: 5)
    told = made.save({**PAGE, "html": "<!doctype html><html><body class=x><p>Hola</p></body></html>"}, "person.ana")
    key = told["id"]
    assert made.pages[key]["html"] == "<p>Hola</p>" and told["taps"] == ["call_service"] and not told["undo"]
    made.join(key, {"Ana": 1, "Luis": 2})
    assert made.join(key, {"Luis": None, "Eva": 3}) == {"Ana": 1, "Eva": 3}
    assert made.save({**PAGE, "id": key, "title": "Otro", "html": "<b>2</b>"}, "person.luis")["undo"]
    again = Made(tmp_path)  # after a restart
    assert again.pages[key]["person"] == "person.ana" and again.pages[key]["state"] == {"Ana": 1, "Eva": 3}
    assert again.undo(key)["title"] == "Voto" and again.pages[key]["html"] == "<p>Hola</p>"
    with pytest.raises(MadeError):
        again.undo(key)
    again.delete(key)
    assert not list(tmp_path.iterdir()) and not again.describe()


@pytest.mark.parametrize(
    "wrong",
    [
        {"title": " "},
        {"html": ""},
        {"html": "x" * (made_mod.MAX_HTML + 1)},
        {"tools": ["save_automation"]},
        {"id": "../../x"},
    ],
)
def test_a_wrong_page_is_not_kept(tmp_path, wrong):
    with pytest.raises(MadeError):
        Made(tmp_path).save({**PAGE, **wrong}, None)
    assert not list(tmp_path.iterdir())


def test_what_it_keeps_has_a_limit():
    made = demo_made()
    key = next(iter(made.pages))
    with pytest.raises(MadeError):
        made.join(key, {"a": "x" * made_mod.MAX_STATE})
    assert made.pages[key]["state"] == {}


def test_what_a_page_may_do():
    page = {"tools": ["tv_watched", "call_service", "control_appliance"]}
    permitted(page, "tv_watched", {}, False)
    permitted(page, "call_service", {"domain": "light"}, True)
    for tool, args, tapped in (
        ("call_service", {"domain": "light"}, False),  # by itself
        ("call_service", {"domain": "cover"}, True),
        ("call_service", {"domain": "script"}, True),
        ("shopping_add", {}, True),  # not one of its own
        ("control_appliance", {}, True),  # nor one any page may have
        ("tv_watched", [], True),
    ):
        with pytest.raises(MadeError):
            permitted(page, tool, args, tapped)


def test_pages_only_use_tools_there_are_and_none_that_is_risky():
    tools = house()[0].tools
    assert set(tools) >= READS | TAPS and not READS & TAPS
    assert not any(tools[name].writes for name in READS)
    risky = {"oven_control", "control_appliance", "announce", "save_automation", "save_script", "view_save"}
    assert not risky & (READS | TAPS)


async def test_the_page_is_served_shut_in(aiohttp_client):
    client, box = await served(aiohttp_client)
    key = box.made.save({**PAGE, "html": "<script>1</script>"}, None)["id"]
    box.made.join(key, {"x": "</script><script>alert(1)</script>"})
    answer = await client.get(f"/api/made/{key}/page?dark=1&lang=xx")
    policy, text = answer.headers["Content-Security-Policy"], await answer.text()
    assert (
        policy.startswith("sandbox allow-scripts;") and "default-src 'none'" in policy and "same-origin" not in policy
    )
    assert "</script><script>alert" not in text and 'lang="es" class=dark' in text
    assert "frame-src 'self'" in (await client.get("/")).headers["Content-Security-Policy"]
    assert (await client.get("/api/made/nothing/page")).status == 404


async def test_a_page_asks_through_the_server(aiohttp_client):
    client, box = await served(aiohttp_client)
    key = box.made.save({**PAGE, "tools": ["tv_watched", "shopping_add"]}, None)["id"]
    head = origin(client)

    async def run(**said):
        answer = await client.post(f"/api/made/{key}/run", json=said, headers=head)
        return answer.status, await answer.json()

    assert (await run(tool="tv_watched", args={"limit": 2}))[1]["ok"]
    items = {"items": [{"name": "Pan", "quantity": None, "category": "panaderia", "emoji": "🍞"}]}
    assert (await run(tool="shopping_add", args=items))[0] == 400
    assert (await run(tool="shopping_add", args=items, tapped=True))[0] == 200
    assert (await run(tool="get_states", args={"entity_ids": []}, tapped=True))[0] == 400
    kept = await client.put(f"/api/made/{key}/state", json={"patch": {"Ana": 1}}, headers=head)
    assert (await kept.json())["state"] == {"Ana": 1}
    away = await client.post(
        f"/api/made/{key}/run", json={"tool": "tv_watched", "args": {}}, headers={"Origin": "null"}
    )
    assert away.status == 403  # from inside the frame itself, whose origin is nobody's


# -- making them -------------------------------------------------------------------------------------------


async def test_the_assistant_makes_and_reads_them_but_not_by_voice():
    box, ctx = house()
    said = {**PAGE, "id": None, "html": "<p>" + "á" * 30_000}
    saved = await box.run("view_save", said, ctx)
    key = saved["view"]["id"]
    event = _event_for("view_save", said, {"ok": True, "result": saved})
    assert event == {"type": "view", "view": saved["view"]} and "html" not in event["view"]
    assert "html" not in _event_for("view_save", said, {"ok": False, "error": "x"})["arguments"]
    whole = _clip({"ok": True, "result": await box.run("view_get", {"id": key}, ctx)})
    assert json.loads(whole)["result"]["html"] == said["html"]  # never cut: it is given back whole
    assert (await box.run("view_list", {}, ctx))["views"][0]["title"] == "Voto"
    with pytest.raises(ToolError):
        await box.run("view_save", {**said, "tools": ["announce"]}, ctx)
    voice = {tool.name for tool in box.for_audience(VOICE)}
    assert "tv_library" in voice and not {"view_save", "view_get"} & voice
    assert "view_save" in {tool.name for tool in box.for_audience(MCP)}


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_the_frames_own_script_is_valid():
    subprocess.run(["node", "--check", "-"], input=made_mod._BRIDGE.encode(), check=True, capture_output=True)  # noqa: S607


# -- looking for and managing ------------------------------------------------------------------------------


async def test_the_library_is_managed_by_its_names():
    box, ctx = house()

    async def do(action, name=None, **more):
        return await box.run(
            "tv_library", {"action": action, "name": name, "kind": None, "year": None, "app": None, **more}, ctx
        )

    await do("save", "Arrival", kind="film", year=2016)
    await do("save", "Whiplash", kind="film")
    await do("first", "arrival")
    listed = (await do("list"))["my_list"]
    assert listed[0]["title"] == "Arrival" and (listed[0]["kind"], listed[0]["year"]) == ("film", 2016)
    await do("remove", "Arrival")
    assert "Arrival" not in [one["title"] for one in (await do("list"))["my_list"]]
    for action in ("remove", "first", "unfollow", "forget"):
        with pytest.raises(ToolError):
            await do(action, "Nada parecido")
    with pytest.raises(ToolError):
        await do("save")


async def test_titles_are_found_and_corrected():
    box, ctx = house()
    found = await box.run("tv_find", {"query": "algo corto", "change": "solo series", "skip": None}, ctx)
    assert found["titles"] and all(one["title"] for one in found["titles"])


async def esports_house():
    box, ctx = house()
    box.briefing = demo_briefing(box.time_zone)
    box.briefing.tournaments = Tournaments(box.briefing)
    return box, ctx, box.briefing


async def test_the_championships_in_the_order_asked():
    box, ctx, _ = await esports_house()

    async def ask(**said):
        blank = {"game": None, "query": None, "order": None, "status": None, "search": None}
        return (await box.run("esports_championships", {**blank, **said}, ctx))["championships"]

    big = [one["importance"] for one in await ask(order="importance")]
    assert big == sorted(big, reverse=True) and len(big) > 3
    assert {one["status"] for one in await ask(status="live")} == {"live"}
    assert all("Worlds" in one["name"] for one in await ask(query="worlds"))
    with pytest.raises(ToolError):
        await ask(game="nothing at all")


async def test_what_is_followed_changes_when_asked():
    box, ctx, briefing = await esports_house()

    async def do(action, game=None, name=None):
        return await box.run("esports_manage", {"action": action, "game": game, "name": name}, ctx)

    before = list(briefing.follows["lol"])
    assert (await do("follow_team", "lol", "Los Ratones"))["following"] == [*before, "Los Ratones"]
    await do("follow_team", "lol", "los ratones")  # once each
    assert len(briefing.follows["lol"]) == len(before) + 1
    await do("unfollow_team", "lol", "LOS RATONES")
    assert briefing.follows["lol"] == before
    with pytest.raises(ToolError):
        await do("unfollow_team", "lol", "Los Ratones")
    assert (await do("show_results"))["results_shown"] is True
    assert (await do("hide_results"))["results_shown"] is False
    for wrong in (("follow_team", "lol", " "), ("follow_team", None, "T1"), ("add_game", None, "Rocket League")):
        with pytest.raises((ToolError, EsportsError)):
            await do(*wrong)
