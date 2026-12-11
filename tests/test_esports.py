"""The day's esports: the briefing the assistant writes each morning, what is kept of it, how it is said and asked."""

import asyncio
import json
from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest
from atalaya_server import esports_brief
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.esports import (
    DemoEsports,
    Esports,
    arrange,
    channel_item,
    parse_youtube_live,
    said_game,
    stream_link,
    twitch_item,
)
from atalaya_server.esports_brief import Briefing, clean, clock_time, event_status
from atalaya_server.tools import MCP, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from test_assistant import WEB, origin

MADRID = ZoneInfo("Europe/Madrid")
NOW = datetime(2026, 12, 12, 10, 0, tzinfo=MADRID).timestamp()


def answer(**changes):
    """What the model answers for a game: a final tonight, a tournament on, a result of yesterday."""
    raw = {
        "headline": "KOI y Heretics se juegan la Superliga",
        "summary": "Final a cinco mapas esta tarde.",
        "spoken": "Hoy a las seis, Movistar KOI contra Heretics en la final de la Superliga.",
        "matches": [
            {
                "start": "2026-12-12T18:00:00",
                "a": "Movistar KOI",
                "b": "Team Heretics",
                "title": None,
                "event": "Superliga",
                "stage": "Final",
                "format": "Bo5",
                "channel": "twitch.tv/lvpes",
                "big": True,
            },
            {
                "start": "2026-12-13T09:00:00Z",
                "a": "Hanwha Life",
                "b": "Dplus KIA",
                "title": None,
                "event": "KeSPA Cup",
                "stage": "Semifinal",
                "format": "Bo3",
                "channel": "https://evil.example/stream",
                "big": False,
            },
            {"start": "2026-11-01T18:00:00", "a": "Old", "b": "Match", "event": "x"},
            {"start": "soon", "a": "No", "b": "Time", "event": "x"},
            {"start": "2026-12-12T20:00:00", "a": None, "b": None, "title": None, "event": "x"},
        ],
        "events": [
            {"name": "Superliga", "start": "2026-12-11", "end": "2026-12-12", "tier": "major", "url": "javascript:x"},
            {
                "name": "LEC Winter",
                "start": "2026-12-17",
                "end": "2027-01-29",
                "tier": "galactic",
                "url": "lolesports.com",
            },
            {"name": "Long gone", "start": "2026-11-01", "end": "2026-11-05", "tier": "top"},
        ],
        "results": [
            {
                "date": "2026-12-11",
                "a": "Movistar KOI",
                "b": "GIANTX",
                "score": "3-0",
                "winner": "a",
                "event": "Superliga",
            },
            {"date": "2026-12-20", "a": "Not", "b": "Yet", "score": "1-0", "winner": "a", "event": "x"},
        ],
        "news": [
            {"title": "Parche 26.24", "text": "Menos escalado.", "url": "https://leagueoflegends.com/x"},
            {"title": ""},
        ],
    }
    return {**raw, **changes}


class FakeBudget:
    def __init__(self):
        self.taken = []

    def take(self, kind, what):
        self.taken.append((kind, what))


class FakeAssistant:
    """The assistant as the briefing uses it: one structured answer per game, from the web."""

    enabled = True
    model = "fake"

    def __init__(self, fail=()):
        self.budget = FakeBudget()
        self.asked = []
        self.fail = set(fail)

    async def structured(self, instructions, text, schema, **options):
        self.asked.append((instructions, text, options))
        if json.loads(text)["game"] in self.fail:
            raise RuntimeError("the web did not answer")
        return answer()


class Clock:
    def __init__(self, now=NOW):
        self.now = now

    def __call__(self):
        return self.now


def briefing(tmp_path, assistant=None, **options):
    return Briefing(
        assistant or FakeAssistant(), tmp_path, lambda: MADRID, clock=options.pop("clock", Clock()), **options
    )


# -- what the model said, made safe -----------------------------------------------------------------


def test_the_answer_keeps_only_what_can_be_trusted():
    brief = clean(answer(), "lol", ["KOI"], NOW, MADRID)
    assert [(match["a"], match["b"]) for match in brief["matches"]] == [
        ("Movistar KOI", "Team Heretics"),
        ("Hanwha Life", "Dplus KIA"),
    ]
    final, semi = brief["matches"]
    assert final["start"] == int(datetime(2026, 12, 12, 18, 0, tzinfo=MADRID).timestamp())  # the house's own time
    assert final["until"] - final["start"] == 4 * 3600  # a Bo5
    assert final["followed"] and final["big"] and final["channel"] == "https://twitch.tv/lvpes"
    assert semi["channel"] is None and not semi["followed"]  # only Twitch and YouTube are put on
    assert semi["start"] == int(datetime(2026, 12, 13, 10, 0, tzinfo=MADRID).timestamp())
    assert [(event["name"], event["tier"], event["url"]) for event in brief["events"]] == [
        ("Superliga", "major", None),
        ("LEC Winter", "minor", "https://lolesports.com"),
    ]
    assert [result["a"] for result in brief["results"]] == ["Movistar KOI"] and brief["results"][0]["followed"]
    assert [note["title"] for note in brief["news"]] == ["Parche 26.24"]
    assert clean("nonsense", "lol", [], NOW, MADRID)["matches"] == []


def test_a_tournament_is_on_coming_or_over():
    event = {"start": "2026-12-10", "end": "2026-12-13"}
    assert event_status(event, date(2026, 12, 12)) == {"status": "live", "days": 1, "progress": 0.625}
    assert event_status(event, date(2026, 12, 8)) == {"status": "soon", "days": 2, "progress": 0.0}
    assert event_status(event, date(2026, 12, 14))["status"] == "over"


def test_the_hour_and_the_game_as_they_are_written_and_said():
    assert clock_time("7:30") == (7, 30) and clock_time("25:00") == (8, 0) and clock_time("pronto") == (8, 0)
    assert said_game("Ajedrez") == ["chess"] and said_game("League of Legends") == ["lol"] and said_game(None) is None
    assert stream_link("youtube.com/@chess") == "https://youtube.com/@chess"
    assert stream_link("https://example.com/live") is None and stream_link("javascript:alert(1)") is None


# -- the morning's run ------------------------------------------------------------------------------


async def test_the_briefing_is_made_once_a_day_from_its_hour(tmp_path):
    clock = Clock(datetime(2026, 12, 12, 7, 0, tzinfo=MADRID).timestamp())
    assistant = FakeAssistant()
    kept = briefing(tmp_path, assistant, clock=clock, at="08:00")
    assert kept.due() == []  # too early
    await kept.tick()
    assert assistant.asked == []

    clock.now = NOW
    assert kept.due() == ["lol", "chess", "sc2"]
    await kept.tick()
    assert len(assistant.asked) == 3 and all(options["web"] for _i, _t, options in assistant.asked)
    assert assistant.budget.taken == [("quick", "esports")] * 3
    assert "G2 Esports" in assistant.asked[0][0] and "Spanish" in assistant.asked[0][0]
    assert kept.due() == [] and kept.describe()["briefs"]["lol"]["events"][0]["status"] == "live"
    await kept.tick()
    assert len(assistant.asked) == 3  # not again today

    again = briefing(tmp_path, FakeAssistant(), clock=clock)  # kept across restarts
    assert again.briefs["lol"]["headline"] == "KOI y Heretics se juegan la Superliga" and again.due() == []
    clock.now += 86400
    assert again.due() == ["lol", "chess", "sc2"]


async def test_a_game_that_fails_keeps_its_old_briefing_and_is_tried_later(tmp_path):
    clock = Clock()
    assistant = FakeAssistant(fail=["Ajedrez"])
    kept = briefing(tmp_path, assistant, clock=clock)
    kept.briefs["chess"] = {"at": int(NOW - 86400), "headline": "Ayer", "matches": []}
    await kept.tick()
    assert kept.error == "the web did not answer" and kept.briefs["chess"]["headline"] == "Ayer"
    assert kept.due() == ["chess"]
    await kept.tick()
    assert len(assistant.asked) == 3  # not before half an hour
    clock.now += esports_brief.RETRY_SECONDS
    await kept.tick()
    assert len(assistant.asked) == 4


async def test_without_the_assistant_or_switched_off_nothing_is_asked(tmp_path):
    assert briefing(tmp_path, FakeAssistant(), auto=False).due() == []
    off = Briefing(None, tmp_path, lambda: MADRID, clock=Clock())
    assert off.due() == [] and not await off.refresh()
    with pytest.raises(ValueError):
        await off.ask_again()


async def test_the_phones_are_told_once_what_is_played_today(tmp_path):
    sent = []

    async def send(title, message):
        sent.append((title, message))

    kept = briefing(tmp_path, send=send)
    await kept.tick()
    await kept.tick()
    assert len(sent) == 1 and sent[0][0] == "Esports hoy"
    assert "a las 18:00, Movistar KOI contra Team Heretics, final de Superliga" in sent[0][1]


async def test_who_is_followed_marks_what_is_already_known(tmp_path):
    kept = briefing(tmp_path)
    await kept.refresh(["lol"])
    semi = kept.briefs["lol"]["matches"][1]
    assert not semi["followed"]
    kept.set_prefs({"games": ["lol", "nope"], "follows": {"lol": ["Dplus KIA", "Dplus KIA", ""], "tetris": ["x"]}})
    assert kept.games == ["lol"] and kept.follows["lol"] == ["Dplus KIA"] and semi["followed"]
    assert briefing(tmp_path).follows["lol"] == ["Dplus KIA"]  # kept


# -- said aloud -------------------------------------------------------------------------------------


async def test_the_day_is_said_game_by_game(tmp_path):
    kept = briefing(tmp_path)
    await kept.refresh(["lol"])
    briefs = kept.current()
    today = esports_brief.today_said(briefs, NOW, MADRID)
    assert today == "De League of Legends, hoy a las 18:00, Movistar KOI contra Team Heretics, final de Superliga."
    assert esports_brief.results_said(briefs) == "De League of Legends: Movistar KOI ganó a GIANTX por 3 a 0."
    assert esports_brief.briefing_said(briefs, NOW).startswith("League of Legends: Hoy a las seis")
    assert "hace 3 días" in esports_brief.briefing_said(briefs, NOW + 3 * 86400)
    tomorrow = esports_brief.today_said(briefs, NOW + 15 * 3600, MADRID)  # at one in the morning, the final over
    assert tomorrow.startswith("De League of Legends, hoy a las 10:00, Hanwha Life contra Dplus KIA")
    assert esports_brief.today_said({}, NOW, MADRID) == "Todavía no tengo el resumen de esports de hoy."


async def test_the_match_on_air_is_the_one_put_on(tmp_path):
    clock = Clock()
    kept = briefing(tmp_path, clock=clock)
    await kept.refresh(["lol"])
    assert kept.on_air("lol") is None
    clock.now = datetime(2026, 12, 12, 18, 30, tzinfo=MADRID).timestamp()
    match = kept.on_air("lol")
    assert match["a"] == "Movistar KOI"

    class Live(Esports):
        async def live(self, key):
            return {"items": [{"name": "LEC", "url": "https://twitch.tv/lec", "live": True}]}

    assert await Live().pick("lol", match) == {
        "name": "Movistar KOI contra Team Heretics",
        "url": "https://twitch.tv/lvpes",
        "match": True,
    }
    assert await Live().pick("lol") == {"name": "LEC", "url": "https://twitch.tv/lec", "match": False}


# -- the page's and the assistant's ------------------------------------------------------------------


@pytest.fixture
async def world(tmp_path, aiohttp_client):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB, language="es")
    kept = briefing(tmp_path)
    esports_brief.setup(app, DemoEsports(), kept)
    client = await aiohttp_client(app)
    return client, kept


async def test_the_page_reads_the_briefing_and_asks_for_a_new_one(world):
    client, kept = world
    elsewhere = {"Origin": "http://evil.example"}
    assert (await client.get("/api/esports", headers=elsewhere)).status == 403  # not from another page
    got = await (await client.get("/api/esports", headers=origin(client))).json()
    assert got["smart"] and got["time"] == "08:00" and got["briefs"] == {}
    asked = await client.post("/api/esports/refresh", json={"game": "ajedrez"}, headers=origin(client))
    assert asked.status == 200
    for _ in range(50):
        if "chess" in kept.briefs:
            break
        await asyncio.sleep(0.01)
    assert list(kept.briefs) == ["chess"]
    soon = await client.post("/api/esports/refresh", json={}, headers=origin(client))
    assert soon.status == 429  # just made

    live = await (await client.get("/api/esports/live?game=lol", headers=origin(client))).json()
    assert live["ok"] and live["items"][0]["live"]
    assert (await client.get("/api/esports/live?game=tetris", headers=origin(client))).status == 400

    prefs = await client.put("/api/esports/prefs", json={"follows": {"sc2": ["Reynor"]}}, headers=origin(client))
    assert (await prefs.json())["follows"]["sc2"] == ["Reynor"]


async def test_the_page_starts_with_the_briefing(world):
    client, kept = world
    await kept.refresh(["lol"])
    ws = await client.ws_connect("/api/ws", headers=origin(client))
    snapshot = await ws.receive_json()
    assert snapshot["esports"]["briefs"]["lol"]["matches"][0]["a"] == "Movistar KOI"
    await ws.close()


async def test_the_assistant_tells_the_briefing_and_puts_a_stream_on(tmp_path):
    hub = DemoHub()
    box = Toolbox(hub)
    context = Context(hub, Viewer(address="mcp", everyone=True), MCP, "mcp")
    with pytest.raises(ToolError):
        await box.run("esports_briefing", {"game": None}, context)
    kept = briefing(tmp_path, clock=Clock(datetime(2026, 12, 12, 18, 30, tzinfo=MADRID).timestamp()))
    kept.clock.now = NOW
    await kept.refresh(["lol"])
    kept.clock.now = datetime(2026, 12, 12, 18, 30, tzinfo=MADRID).timestamp()
    watched = []

    class Pcs:
        def first(self):
            return "pc1"

        async def watch(self, pc_id, url, actor):
            watched.append((pc_id, url))
            return {"tv_on": True}

    box.briefing, box.esports, box.pcs = kept, DemoEsports(), Pcs()
    told = await box.run("esports_briefing", {"game": "lol"}, context)
    assert told["games"] and "note" in told
    on = await box.run("esports_watch", {"game": "lol", "url": None}, context)
    assert on["on_tv"] == "Movistar KOI contra Team Heretics" and watched == [("pc1", "https://www.twitch.tv/lvpes")]
    await box.run("esports_watch", {"game": None, "url": "youtube.com/@chess"}, context)
    assert watched[-1] == ("pc1", "https://youtube.com/@chess")
    with pytest.raises(ToolError):
        await box.run("esports_watch", {"game": None, "url": "https://example.com/x"}, context)
    await box.sleep.stop()


# -- what is live -----------------------------------------------------------------------------------

LIVE_PAGE = """<html><head><link rel="canonical" href="https://www.youtube.com/watch?v=_nmV_lN4Ohw">
<meta name="title" content="Game 11: SINDAROV v. GUKESH &amp; more"></head>
<script>{"isLiveNow":true,"ownerChannelName":"Chess.com","originalViewCount":"18703"}</script></html>"""


def test_a_youtube_channel_live_now_is_found_on_its_live_page():
    item = parse_youtube_live(LIVE_PAGE, "@chess")
    assert item["url"] == "https://www.youtube.com/watch?v=_nmV_lN4Ohw"
    assert item["title"] == "Game 11: SINDAROV v. GUKESH & more" and item["name"] == "Chess.com"
    assert item["viewers"] == 18703 and item["thumb"].startswith("api/esports/thumb?u=https%3A%2F%2Fi.ytimg.com")
    channel_page = '<link rel="canonical" href="https://www.youtube.com/@chess">'
    assert parse_youtube_live(channel_page, "@chess") is None


def test_live_favourites_come_first_then_the_most_watched():
    stream = {"user_login": "random", "user_name": "Random", "viewer_count": 90000, "thumbnail_url": "x"}
    fav = {"user_login": "lolesports", "user_name": "LoL Esports", "viewer_count": 100, "thumbnail_url": ""}
    items = arrange([twitch_item(stream, {"lolesports"}), channel_item("lec"), twitch_item(fav, {"lolesports"})])
    assert [item["channel"] for item in items] == ["lolesports", "random", "lec"]


async def test_thumbnails_come_only_from_the_image_hosts():
    with pytest.raises(ValueError):
        await Esports().thumb("https://evil.example/a.jpg")


def test_the_demo_house_has_a_day_of_esports():
    kept = esports_brief.demo_briefing(lambda: MADRID, Clock())
    described = kept.describe()
    assert described["demo"] and set(described["briefs"]) == {"lol", "chess", "sc2"}
    assert kept.on_air("lol") and "De League of Legends, hoy" in esports_brief.today_said(kept.current(), NOW, MADRID)
