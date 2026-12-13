"""«Hoy»: what is on summed up by the AI, without spoilers, and today's matches; on the PC and on the Apple TV."""

import asyncio
import json

import pytest
from atalaya_server import esports_brief, now_brief, pc
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.tools import Toolbox
from test_assistant import WEB, origin
from test_esports import MADRID, Clock
from test_pc import FakeAgent, paired


class Budget:
    def __init__(self):
        self.taken = []

    def take(self, kind, what):
        self.taken.append((kind, what))


class Writer:
    """The assistant as «Hoy» uses it: one structured answer, from the web."""

    enabled = True
    model = "fake"

    def __init__(self, fail=False):
        self.budget = Budget()
        self.asked = []
        self.fail = fail

    async def structured(self, instructions, text, schema, **options):
        self.asked.append((instructions, json.loads(text), options))
        if self.fail:
            raise RuntimeError("the web did not answer")
        return {
            "title": "Separación · T2 E5",
            "seen": "El Apple TV reproduce Separación, temporada 2, capítulo 5.",
            "sure": True,
            "summary": "Mark sigue buscando a Gemma dentro de Lumon.",
            "context": "Hasta aquí la temporada ha <b>separado</b> al equipo.  ",
            "sources": ["https://es.wikipedia.org/wiki/Severance", "javascript:alert(1)"],
        }


@pytest.fixture
async def pc_world(tmp_path, aiohttp_client):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB, language="es")
    pcs = pc.Pcs(hub, Toolbox(hub).appliances, tmp_path / "pcs.json")
    pc.setup(app, pcs)
    return await aiohttp_client(app), pcs


def brief(tmp_path, writer=None, clock=None):
    """«Hoy» over the demo's briefing (today's matches), with the AI of `writer` instead of the demo's."""
    clock = clock or Clock()
    briefing = esports_brief.demo_briefing(lambda: MADRID, clock)
    briefing.demo, briefing.assistant = False, writer or Writer()
    return now_brief.NowBrief(briefing, tmp_path), briefing


SHOW = {
    "series": True,
    "app": "TV",
    "name": "Separación",
    "episode_title": "Hacia la luz",
    "season": 2,
    "episode": 5,
    "position": 1415.0,
    "duration": 3120.0,
}


async def test_today_sums_up_what_the_apple_tv_plays_without_spoilers_and_adds_todays_matches(tmp_path):
    now, briefing = brief(tmp_path)
    writer = briefing.assistant
    found = await now.today(now_brief.box_watching(SHOW), address="10.0.0.5")
    board = found["board"]
    assert board["title"] == "Separación · T2 E5" and board["summary"].startswith("Mark") and board["ai"]
    assert board["sources"] == ["https://es.wikipedia.org/wiki/Severance"]  # only web pages
    context, matches = board["blocks"]
    assert context == {
        "kind": "note",
        "title": "Contexto",
        "text": "Hasta aquí la temporada ha <b>separado</b> al equipo.",
    }
    assert matches["kind"] == "table" and matches["rows"] and all(":" in row["rank"] for row in matches["rows"])
    assert found["error"] is None
    # The TV's layer gets the summary first, as a note of its own; an older one, the matches as rows.
    assert (
        found["blocks"][0] == {"kind": "note", "title": "", "text": board["summary"]}
        and found["blocks"][1:] == board["blocks"]
    )
    assert found["rows"][0][0] == matches["rows"][0]["rank"]

    instructions, asked, options = writer.asked[0]
    assert "No spoilers" in instructions and now_brief.ESPORTS_HIDDEN in instructions and options["web"] is True
    assert asked["watching"] == {
        "where": "the Apple TV",
        "app": "TV",
        "series": "Separación",
        "title": None,
        "season": 2,
        "episode": 5,
        "episode_title": "Hacia la luz",
        "at_seconds": 1415,
        "length_seconds": 3120,
    }
    assert writer.budget.taken == [("quick", "10.0.0.5")]

    await now.today(now_brief.box_watching(SHOW))  # kept: the model is not asked again
    await now.today(now_brief.box_watching(SHOW), fresh=True)  # «Volver a escribir» right after: the same
    assert len(writer.asked) == 1
    briefing.clock.now += now_brief.AGAIN_SECONDS + 1
    await now.today(now_brief.box_watching(SHOW), fresh=True)
    assert len(writer.asked) == 2
    assert json.loads((tmp_path / "now.json").read_text())  # kept across restarts
    again, _ = brief(tmp_path)
    assert (await again.summary(now_brief.box_watching(SHOW)))["title"] == "Separación · T2 E5"
    await now.today({**now_brief.box_watching(SHOW), "episode": 6})  # another episode, another summary
    assert len(writer.asked) == 3


async def test_today_without_anything_on_or_without_the_ai_is_just_the_matches(tmp_path):
    now, briefing = brief(tmp_path, Writer(fail=True))
    nothing = await now.today(None)
    assert nothing["error"] == "nothing_playing" and nothing["board"]["ai"] is False
    assert nothing["board"]["title"] == "Hoy" and [b["kind"] for b in nothing["board"]["blocks"]] == ["table"]
    failed = await now.today(now_brief.box_watching(SHOW))
    assert failed["error"] == "unavailable" and failed["board"]["summary"] is None
    briefing.assistant.enabled = False
    assert (await now.today(now_brief.box_watching(SHOW)))["error"] == "no_ai"
    briefing.briefs = {}
    empty = await now.today(None)
    assert empty["board"]["blocks"] == [] and empty["blocks"] == []


async def test_the_pc_with_the_shield_never_gets_results_and_keeps_a_live_channel_a_short_while(tmp_path):
    now, briefing = brief(tmp_path)
    briefing.spoilers = True  # the house shows results, but the shield on screen says otherwise
    page = {
        "url": "https://www.twitch.tv/lvpes",
        "title": "FINAL: KOI vs Heretics",
        "video": {"live": True, "time": 3600.4},
        "shield": True,
    }
    await now.answer({"view": "today", "page": page, "address": "pc"})
    instructions, asked, _ = briefing.assistant.asked[-1]
    assert now_brief.ESPORTS_HIDDEN in instructions
    watching = asked["watching"]
    assert watching["title"] is None and watching["live"] is True and watching["spoilers_hidden"] is True
    assert watching["at_seconds"] == 3600 and watching["url"] == page["url"]
    briefing.clock.now += now_brief.LIVE_SECONDS + 1  # live: what it shows changes
    await now.answer({"view": "today", "page": {**page, "shield": False}, "address": "pc"})
    instructions, asked, _ = briefing.assistant.asked[-1]
    assert now_brief.ESPORTS_SHOWN in instructions and asked["watching"]["title"] == "FINAL: KOI vs Heretics"
    assert len(briefing.assistant.asked) == 2
    # The standings still come from the esports briefing.
    assert await now.answer({"view": "table", "game": "lol"}) == await briefing.board({"view": "table", "game": "lol"})


async def test_today_on_the_pc_goes_to_the_phone_and_on_the_tv_only_when_asked(pc_world, tmp_path):
    client, pcs = pc_world
    now, briefing = brief(tmp_path)
    pcs.boards = now.answer
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    page = {"url": "https://www.youtube.com/watch?v=abc", "title": "Final", "video": {"time": 10.0}, "shield": False}
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": [], "state": {"page": page}})
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)
    told = await client.post(f"/api/pc/{pc_id}/board", json={"view": "today"}, headers=origin(client))
    answer = await told.json()
    assert told.status == 200 and answer["board"]["summary"] and answer["shown"] is False
    assert not any(order["op"] == "layer" for order in agent.orders)
    assert briefing.assistant.asked[-1][1]["watching"]["url"] == page["url"]  # the PC's page, never the phone's
    assert any(order["op"] == "snapshot" for order in agent.orders)  # the AI reads the screen too
    shown = await (
        await client.post(f"/api/pc/{pc_id}/board", json={"view": "today", "show": True}, headers=origin(client))
    ).json()
    assert shown["shown"] is True and len(briefing.assistant.asked) == 1  # the same summary, now on the TV
    layer = next(order for order in reversed(agent.orders) if order["op"] == "layer")["data"]
    assert layer["view"] == "board" and layer["blocks"][0]["text"] == answer["board"]["summary"]
    assert layer["board"] == "today"  # named for «Hoy»'s tile, which the phone presses while it is on the TV
    task.cancel()
    await ws.close()


async def test_the_apple_tvs_today_sums_up_its_episode_even_paused(aiohttp_client, tmp_path):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB, language="es")
    now, briefing = brief(tmp_path)
    now_brief.setup(app, now, Toolbox(hub))
    client = await aiohttp_client(app)
    told = await client.post("/api/tv/tv_salon/today", json={}, headers=origin(client))
    answer = await told.json()
    assert told.status == 200 and answer["board"]["title"] == "Separación · T2 E5" and answer["error"] is None
    watching = briefing.assistant.asked[-1][1]["watching"]
    assert watching["series"] == "Separación" and watching["episode"] == 5 and watching["where"] == "the Apple TV"
    hub.states["media_player.apple_tv_salon"] = {"s": "idle", "a": {}}
    idle = await (await client.post("/api/tv/tv_salon/today", json={}, headers=origin(client))).json()
    assert idle["error"] == "nothing_playing" and idle["board"]["ai"] is False
    assert (await client.post("/api/tv/nope/today", json={}, headers=origin(client))).status == 404
    assert (await client.post("/api/tv/tv_salon/today", json={})).status == 403  # another site's page


def test_the_demo_house_sums_up_what_it_plays_without_the_ai(tmp_path):
    summary = now_brief.demo_summary(now_brief.box_watching(SHOW), 0.0, english=False)
    assert summary["title"] == "Separación · T2 E5" and summary["summary"] and summary["context"]


def test_a_games_name_fits_a_cell_of_the_tvs_table():
    assert [now_brief._short(name) for name in ("League of Legends", "Counter-Strike 2", "StarCraft II")] == [  # noqa: SLF001
        "LoL",
        "CS2",
        "StarCraft II",
    ]


def test_what_the_model_says_is_cut_and_kept_only_when_it_says_something():
    assert now_brief.clean_summary({"summary": "", "context": " "}, 0) is None
    assert now_brief.clean_summary("nope", 0) is None
    long = now_brief.clean_summary({"title": "x" * 500, "summary": "y" * 900, "sources": ["https://a"] * 9}, 0)
    assert len(long["title"]) == now_brief.MAX_TITLE and len(long["summary"]) == now_brief.MAX_TEXT
    assert len(long["sources"]) == now_brief.MAX_SOURCES and long["sure"] is False
