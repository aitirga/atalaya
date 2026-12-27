"""The agent's own tools for the esports and the rounds of the day (esports_research.py)."""

import asyncio
import json
from datetime import UTC, date, datetime, timedelta

import pytest
from aiohttp import web
from atalaya_server import esports_research as research
from atalaya_server.agents import accounts
from atalaya_server.agents.accounts import ASTRA, OPUS, sparing
from atalaya_server.ai import AssistantError
from atalaya_server.esports import DemoEsports, EsportsError
from atalaya_server.esports_brief import Briefing
from atalaya_server.esports_money import dollars
from atalaya_server.esports_research import Rounds, plan_for, public_address, readable, tools_for
from atalaya_server.esports_tournaments import Tournaments, importance, priority
from test_agents import SHAPE, Key, plans

NOON = datetime(2026, 12, 27, 12, tzinfo=UTC).timestamp()


# -- reading pages ---------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "address",
    [
        "127.0.0.1",
        "10.0.0.4",
        "192.168.1.10",
        "100.102.28.20",
        "169.254.1.1",
        "::1",
        "fe80::1%en0",
        "fd00::1",
        "::ffff:192.168.1.1",
        "0.0.0.0",  # noqa: S104
        "224.0.0.1",
        "x",
    ],
)
def test_nothing_of_the_house_is_a_public_address(address):
    assert not public_address(address)


def test_the_internet_is():
    assert public_address("1.1.1.1") and public_address("2606:4700:4700::1111")


@pytest.mark.parametrize(
    "url",
    [
        "http://example.com/",
        "https://192.168.1.10/",
        "https://[::1]/",
        "https://2130706433/",
        "https://homeassistant.local/",
        "https://homeassistant/",
        "https://ha.tail1.ts.net/",
        "https://example.com:8443/",
        "https://a:b@example.com/",
        "file:///data/options.json",
        "https://www.youtube.com/@x",
        "https://liquipedia.net/x",
    ],
)
async def test_the_agent_reads_no_page_of_the_house(url):
    with pytest.raises(ValueError):
        await research.read_page(url)


async def test_a_name_that_points_inside_the_house_reaches_nothing(monkeypatch):
    loop = asyncio.get_running_loop()

    async def inside(host, port, **_):
        return [(2, 1, 6, "", ("93.184.216.34", port)), (2, 1, 6, "", ("192.168.1.10", port))]

    monkeypatch.setattr(loop, "getaddrinfo", inside)
    with pytest.raises(OSError, match="public"):
        await research.PublicResolver().resolve("evil.example", 443)


def test_a_page_is_read_as_text_with_its_links():
    page = "<style>x{}</style><h1>Copa &amp; Liga</h1><script>var a='<b>'</script><p>Mira <a href='/vods'>los <b>VOD</b></a></p><a href='javascript:x'>no</a>"
    text = readable(page, "https://example.com/a")
    assert text == "Copa & Liga\nMira los VOD <https://example.com/vods>\nno"


async def test_a_redirect_is_checked_again(aiohttp_server, monkeypatch):
    app = web.Application()

    async def away(_request):
        raise web.HTTPFound("https://192.168.1.10/secret")

    app.router.add_get("/", away)
    server = await aiohttp_server(app)
    true = research.page_address
    monkeypatch.setattr(research, "page_address", lambda url: url if url.startswith("http://127") else true(url))
    with pytest.raises(ValueError, match="public"):
        await research.read_page(str(server.make_url("/")), connector=__import__("aiohttp").TCPConnector())


# -- the tools -------------------------------------------------------------------------------------------


class Sites(DemoEsports):
    twitch = False

    async def youtube_archive(self, query, handle=""):
        if query == "broken":
            raise EsportsError("YouTube asked for a rest")
        return [
            {"title": f"{query} {handle}", "channel": "@lec", "name": "LEC", "url": "u", "start": NOON, "seconds": 7200}
        ]


async def briefing(tmp_path, **how):
    agents = await plans(tmp_path / "agents", **how)
    ai = Key(agents)
    made = Briefing(ai, tmp_path / "esports", lambda: UTC, esports=Sites(), clock=lambda: NOON)
    made.tournaments = Tournaments(made)
    made.tournaments.rounds = Rounds(made, made.tournaments)
    agents.clock = made.clock
    return made


async def test_the_tools_only_read_and_run_out(tmp_path):
    made = await briefing(tmp_path)
    tools = {tool.name: tool for tool in tools_for(made, None)}
    assert set(tools) == {"read_page", "youtube_broadcasts", "youtube_live", "youtube_video", "channel"}
    assert not any(tool.writes for tool in tools.values())
    assert tools["youtube_broadcasts"].parameters["required"] == ["query"]
    said, good = await tools["youtube_broadcasts"].run({"query": "Worlds"})
    assert good and json.loads(said)[0] == {
        "title": "Worlds ",
        "channel": "@lec",
        "name": "LEC",
        "url": "u",
        "date": "2026-12-27",
        "hours": 2.0,
    }
    assert (await tools["youtube_broadcasts"].run({"query": "broken"}))[1] is False
    assert (await tools["youtube_broadcasts"].run({"query": "x", "channel": "../../etc"}))[1] is False
    assert (await tools["youtube_video"].run({}))[1] is False
    for _ in range(research.MAX_CALLS):
        said, good = await tools["youtube_broadcasts"].run({"query": "x"})
    assert not good and "answer with what you have" in said


async def test_a_plan_looks_deeper_and_the_key_as_before(tmp_path):
    made = await briefing(tmp_path, claude=["{}", AssistantError("x")])
    how = plan_for(made, "lol", 400)
    assert how["plan"]["seconds"] == 400
    ai, claude = made.assistant, made.assistant.agents.clients["claude"]
    claude.said = ['{"ok": true}']
    assert await ai.structured("Find it.", "x", SHAPE, effort="low", web="required", **how) == {"ok": True}
    asked = claude.asked[0]
    assert (
        asked.effort == "medium" and asked.tools and "tools of the house" in asked.instructions and asked.seconds == 400
    )
    for name in ai.agents.clients:
        ai.agents.status[name].state = "signed_out"
    assert plan_for(made, "lol", 400) == {}
    await ai.agents.close()


# -- the rounds --------------------------------------------------------------------------------------------


def event(name, start, end, **more):
    today = date(2026, 12, 27)
    days = {"start": (today + timedelta(start)).isoformat(), "end": (today + timedelta(end)).isoformat()}
    return {"id": name, "name": name, "game": "lol", "tier": "top", "stage": None, "prize": None, **days, **more}


async def test_a_round_never_pays_and_leaves_most_of_the_plan(tmp_path):
    made = await briefing(tmp_path)
    agents, rounds = made.assistant.agents, made.tournaments.rounds
    seen = []

    async def job():
        seen.append(await agents.candidates("esports"))
        agents.status["codex"].state = agents.status["claude"].state = "signed_out"
        with pytest.raises(AssistantError, match="no plan"):
            await made.assistant.structured("x", "x", SHAPE)

    rounds.wanted = lambda: [("find:lol", job)]
    agents.clients["claude"].on_windows([{"kind": "seven_day", "used": 80, "resets": NOON + 999}])
    assert agents.ready("claude")  # still there for its owner
    assert await rounds.step() == "find:lol"
    assert seen == [[ASTRA]] and made.assistant.paid == 0 and not sparing.get()
    assert await rounds.step() is None  # nobody left to ask
    assert Rounds(made, made.tournaments).last("lol") == int(NOON)


async def test_what_is_on_goes_first_and_nothing_is_repeated(tmp_path):
    made = await briefing(tmp_path)
    tournaments, rounds = made.tournaments, made.tournaments.rounds
    made.games = ["lol"]
    tournaments.history["lol"] = {
        one["id"]: one for one in (event("Worlds", -2, 3), event("Old", -40, -30), event("Open", -1, 1, tier="minor"))
    }
    names = [name for name, _ in rounds.wanted()]
    assert names == ["brief:lol", "guide:lol:Worlds", "find:lol", "sources:lol"]
    done = []

    async def did(*_args, **_how):
        done.append(1)

    made.refresh = tournaments.guide = tournaments.find = made.find_sources = did
    assert [await rounds.step() for _ in range(5)] == [*names, None] and len(done) == 4
    made.clock = lambda: NOON - 9 * 3600  # three in the morning
    rounds.done.clear()
    assert await rounds.step() is None


async def test_no_more_rounds_than_a_days_worth(tmp_path):
    made = await briefing(tmp_path)
    rounds = made.tournaments.rounds

    async def job():
        return None

    rounds.wanted = lambda: [("find:lol", job)]
    rounds.day, rounds.count = "2026-12-27", research.MAX_A_DAY
    assert await rounds.step() is None
    rounds.day = "2026-12-26"
    assert await rounds.step() == "find:lol"


# -- the order ---------------------------------------------------------------------------------------------


def test_how_big_and_how_wanted_a_championship_is():
    assert [dollars(one) for one in ("1 M$", "150.000 $", None, "Honor")] == [1_000_000, 150_000, 0, 0]
    small, big = {"tier": "major", "prize": "50.000 $"}, {"tier": "major", "prize": "1 M$"}
    assert (
        importance({"tier": "top"})
        > importance(big)
        > importance(small)
        > importance({"tier": "minor", "prize": "9 M$"})
    )
    live, soon, over = ({**small, "status": s, "days": 3} for s in ("live", "soon", "over"))
    assert priority(live, False, False) > priority(soon, False, False) > priority(over, False, False)
    worlds = {"tier": "top", "prize": "5 M$", "asked": True, "status": "over", "days": 0}
    assert priority({**worlds}, True, True) < priority({"tier": "minor", "status": "live", "days": 0}, False, False)
    assert priority(soon, True, False) > priority(live, False, False)  # their own team comes before


async def test_the_list_says_both(tmp_path):
    made = await briefing(tmp_path)
    made.tournaments.history["lol"] = {"Worlds": event("Worlds", -2, 3)}
    row = made.tournaments.listed("lol")["tournaments"][0]
    assert row["importance"] == 300 and row["priority"] >= 90


def test_the_accounts_are_looked_at_many_times_a_day():
    assert accounts.CHECK_SECONDS <= 3 * 3600 and OPUS.startswith("claude:")
