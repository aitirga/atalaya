"""The day's esports: the briefing the assistant writes each morning, what is kept of it, how it is said and asked."""

import asyncio
import json
import time
from datetime import date, datetime, timedelta
from types import SimpleNamespace
from urllib.parse import quote
from zoneinfo import ZoneInfo

import pytest
from atalaya_server import esports as esports_mod
from atalaya_server import esports_brief, esports_broadcasts
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.esports import (
    GAMES,
    DemoEsports,
    Esports,
    Game,
    arrange,
    channel_item,
    event_query,
    event_words,
    names_event,
    parse_youtube_feed,
    parse_youtube_live,
    parse_youtube_search,
    said_game,
    stream_link,
    twitch_item,
    twitch_seconds,
    twitch_video,
)
from atalaya_server.esports_brief import Briefing, clean, clock_time, event_status, glance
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
        "recap": "KOI barrió 3-0 a GIANTX en la semifinal.",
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
                "broadcast": "p2",
            },
            {
                "date": "2026-12-10",
                "a": "G2",
                "b": "FNC",
                "score": "2-1",
                "winner": "a",
                "event": "x",
                "broadcast": "p9",
            },
            {"date": "2026-12-20", "a": "Not", "b": "Yet", "score": "1-0", "winner": "a", "event": "x"},
        ],
        "news": [
            {
                "title": "Parche 26.24",
                "text": "Menos escalado.",
                "url": "https://leagueoflegends.com/x",
                "spoiler": False,
            },
            {"title": "KOI, finalista", "text": "Barrió a GIANTX.", "url": None, "spoiler": True},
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
    assert [result["a"] for result in brief["results"]] == ["Movistar KOI", "G2"] and brief["results"][0]["followed"]
    assert [result["vod"] for result in brief["results"]] == [None, None]  # nothing was offered
    assert [(note["title"], note["spoiler"]) for note in brief["news"]] == [
        ("Parche 26.24", False),
        ("KOI, finalista", True),
    ]
    assert brief["recap"] == "KOI barrió 3-0 a GIANTX en la semifinal."
    assert clean("nonsense", "lol", [], NOW, MADRID)["matches"] == []


PAST = [
    {"name": "LEC", "title": "G2 vs FNC", "start": int(NOW - 2 * 86400), "url": "https://www.youtube.com/watch?v=a"},
    {"name": "LVP", "title": "Superliga · Semifinales", "start": int(NOW - 86400), "url": "https://twitch.tv/videos/1"},
    {"name": "Bad", "title": "Elsewhere", "start": int(NOW - 86400), "url": "https://evil.example/v"},
]


def test_a_replay_is_one_of_the_broadcasts_offered_and_never_the_models_own():
    assert esports_brief.offered(PAST, MADRID)[1] == {
        "id": "p2",
        "channel": "LVP",
        "date": "2026-12-11",
        "title": "Superliga · Semifinales",
    }
    brief = clean(answer(), "lol", [], NOW, MADRID, PAST)
    assert [result["vod"] for result in brief["results"]] == ["https://twitch.tv/videos/1", None]  # p9 does not exist
    wrong = answer()
    wrong["results"][0]["broadcast"] = "p3"
    assert clean(wrong, "lol", [], NOW, MADRID, PAST)["results"][0]["vod"] is None  # not Twitch's or YouTube's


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
    assert len(assistant.asked) == 3 and all(
        options["web"] and options["patient"] for _i, _t, options in assistant.asked
    )
    assert assistant.budget.taken == [("quick", "esports")] * 3
    assert "G2 Esports" in assistant.asked[0][0] and "Spanish" in assistant.asked[0][0]
    assert "No spoilers" in assistant.asked[0][0] and json.loads(assistant.asked[0][1])["previous_broadcasts"] == []
    assert kept.due() == [] and kept.describe()["briefs"]["lol"]["events"][0]["status"] == "live"
    await kept.tick()
    assert len(assistant.asked) == 3  # not again today

    again = briefing(tmp_path, FakeAssistant(), clock=clock)  # kept across restarts
    assert again.briefs["lol"]["headline"] == "KOI y Heretics se juegan la Superliga" and again.due() == []
    clock.now += 86400
    assert again.due() == ["lol", "chess", "sc2"]


def test_a_game_with_nothing_on_is_not_asked_about_every_day():
    now = datetime(2026, 12, 24, 8, 0, tzinfo=MADRID).timestamp()

    def days(ai=True, **brief):
        return (esports_brief.next_time({"ai": ai, **brief}, now, MADRID) - int(now)) // 86400

    def match(day):
        return {"start": datetime(2026, 12, day, 16, 0, tzinfo=MADRID).timestamp()}

    assert days(matches=[], events=[]) == 3 and days(ai=False) == 1
    assert days(events=[{"start": "2027-01-15", "end": "2027-03-14"}]) == 3
    assert days(events=[{"start": "2026-12-15", "end": "2027-01-31"}]) == 1  # under way
    assert days(events=[{"start": "2026-12-15", "end": "2026-12-23"}]) == 3  # over
    assert [days(matches=[match(day)]) for day in (24, 25, 26, 27, 28)] == [1, 1, 1, 2, 3]  # made on its eve
    assert days(events=[{"start": None, "end": None}, {"start": "soon", "end": None}]) == 3


def test_a_briefing_is_said_with_its_age_only_when_it_is_late():
    now = NOW + 2.6 * 86400
    brief = {"at": NOW, "spoken": "Hoy descansan."}
    assert "hace 3 días" in esports_brief.briefing_said({"lol": brief}, now)
    assert "hace" not in esports_brief.briefing_said({"lol": {**brief, "next": NOW + 3 * 86400}}, now)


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


async def test_results_stay_covered_until_the_house_asks_for_them(tmp_path):
    kept = briefing(tmp_path, esports=DemoEsports())
    await kept.refresh(["lol"])
    asked = json.loads(kept.assistant.asked[0][1])["previous_broadcasts"]
    assert [item["id"] for item in asked] == ["p1", "p2", "p3"] and asked[0]["channel"] == "LVP"
    assert kept.briefs["lol"]["results"][0]["vod"] == "https://www.youtube.com/@lolesports"  # the model's «p2»
    assert kept.describe()["spoilers"] is False and kept.summary()["spoiler_free"] is True
    assert kept.summary()["games"]["lol"]["what_happened"].startswith("KOI barrió")
    kept.set_prefs({"spoilers": True})
    assert kept.describe()["spoilers"] is True and briefing(tmp_path).spoilers is True  # kept
    kept.set_prefs({"spoilers": "no"})
    assert kept.spoilers is True  # only a yes or a no


# -- said aloud -------------------------------------------------------------------------------------


async def test_the_day_is_said_game_by_game(tmp_path):
    kept = briefing(tmp_path)
    await kept.refresh(["lol"])
    briefs = kept.current()
    today = esports_brief.today_said(briefs, NOW, MADRID)
    assert today == "De League of Legends, hoy a las 18:00, Movistar KOI contra Team Heretics, final de Superliga."
    assert esports_brief.results_said(briefs) == (
        "De League of Legends: Movistar KOI ganó a GIANTX por 3 a 0 y G2 ganó a FNC por 2 a 1."
    )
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
    alternatives = [{"url": "https://www.twitch.tv/lec"}]
    assert (await Live().pick("lol", {**match, "streams": alternatives}))["url"] == "https://twitch.tv/lec"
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

    past = await (await client.get("/api/esports/past?game=sc2", headers=origin(client))).json()
    assert past["ok"] and past["items"][0]["title"] == "ESL Winter Championship · Semifinales"
    assert past["items"][0]["start"] > past["items"][1]["start"]
    assert (await client.get("/api/esports/past?game=tetris", headers=origin(client))).status == 400

    prefs = await client.put(
        "/api/esports/prefs", json={"follows": {"sc2": ["Reynor"]}, "spoilers": True}, headers=origin(client)
    )
    told = await prefs.json()
    assert told["follows"]["sc2"] == ["Reynor"] and told["spoilers"] is True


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

        async def watch(self, pc_id, url, actor, *, shield):
            assert shield is True
            watched.append((pc_id, url))
            return {"tv_on": True}

    box.briefing, box.esports, box.pcs = kept, DemoEsports(), Pcs()
    told = await box.run("esports_briefing", {"game": "lol"}, context)
    assert told["games"] and told["spoiler_free"] and "do not give results away" in told["note"]
    kept.spoilers = True
    assert "give results away" not in (await box.run("esports_briefing", {"game": "lol"}, context))["note"]
    replays = await box.run("esports_replays", {"game": "chess"}, context)
    assert replays["games"]["chess"][0]["title"] == "Mundial de Rápidas · Día 2 · Rondas 5 a 9"
    assert replays["games"]["chess"][0]["url"] == "https://www.youtube.com/@chess"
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


FEED = """<feed><author><name>LoL Esports</name></author>
<entry><yt:videoId>fFlOTEiQ9x0</yt:videoId><title>GEN vs BLG | WORLDS 2026 | Finals</title>
<published>2026-11-15T01:06:31+00:00</published><media:statistics views="7181231"/></entry>
<entry><yt:videoId>If3Wcu26Gmk</yt:videoId><title>VERTICAL | GEN vs BLG | WORLDS 2026 | Finals</title>
<published>2026-11-15T00:59:06+00:00</published><media:statistics views="927952"/></entry>
<entry><yt:videoId>AAAAAAAAAAA</yt:videoId><title>T1 vs HLE | Not begun yet</title>
<published>2026-11-20T00:00:00+00:00</published><media:statistics views="0"/></entry>
<entry><yt:videoId>gf50dvLAORc</yt:videoId><title>LIVE : Maru, herO &amp; more</title>
<published>2026-11-16T02:09:59+00:00</published><media:statistics views="12"/></entry></feed>"""


def test_a_channels_past_broadcasts_are_read_from_its_feed():
    items = parse_youtube_feed(FEED, "@lolesports")
    assert [item["title"] for item in items] == ["Maru, herO & more", "GEN vs BLG | WORLDS 2026 | Finals"]
    final = items[1]
    assert final["url"] == "https://www.youtube.com/watch?v=fFlOTEiQ9x0" and final["name"] == "LoL Esports"
    assert final["start"] == int(datetime.fromisoformat("2026-11-15T01:06:31+00:00").timestamp())
    assert final["thumb"].startswith("api/esports/thumb?u=https%3A%2F%2Fi.ytimg.com")
    assert parse_youtube_feed("<html>not a feed</html>", "@x") == []


def test_a_twitch_archive_is_a_past_broadcast():
    video = {
        "id": "2300000001",
        "user_login": "lvpes",
        "user_name": "LVP",
        "title": "Superliga · Final",
        "created_at": "2026-12-11T17:00:00Z",
        "duration": "4h30m10s",
        "view_count": 90000,
        "thumbnail_url": "https://static-cdn.jtvnw.net/cf_vods/x/thumb/thumb0-%{width}x%{height}.jpg",
    }
    item = twitch_video(video)
    assert item["url"] == "https://www.twitch.tv/videos/2300000001" and item["seconds"] == 16210
    assert "1280x720" in item["thumb"] and item["name"] == "LVP"
    assert twitch_video({**video, "thumbnail_url": "https://evil.example/x.jpg"})["thumb"] == ""
    assert twitch_video({**video, "id": "../x"}) is None
    assert twitch_seconds("45m") == 2700 and twitch_seconds("") is None and twitch_seconds("soon") is None


def test_live_favourites_come_first_then_the_most_watched():
    stream = {"user_login": "random", "user_name": "Random", "viewer_count": 90000, "thumbnail_url": "x"}
    fav = {"user_login": "lolesports", "user_name": "LoL Esports", "viewer_count": 100, "thumbnail_url": ""}
    items = arrange([twitch_item(stream, {"lolesports"}), channel_item("lec"), twitch_item(fav, {"lolesports"})])
    assert [item["channel"] for item in items] == ["lolesports", "random", "lec"]


class FakeAnswer:
    """An image that arrives in pieces, as aiohttp gives it: `read(n)` returns only the first one."""

    def __init__(self, status, kind="", body=b"", piece=3):
        self.status, self.headers, self._body = status, {"Content-Type": kind}, body
        self._pieces = [body[i : i + piece] for i in range(0, len(body), piece)]
        self.content = self

    async def read(self, _limit=-1):
        return self._pieces[0] if self._pieces else b""

    async def iter_chunked(self, _size):
        for piece in self._pieces:
            yield piece

    async def __aenter__(self):
        return self

    async def __aexit__(self, *_):
        return False


class FakeWeb:
    """Twitch's previews: caedrel live, lvpes off (a redirect), lec failing; YouTube has nothing live."""

    closed = False

    def __init__(self):
        self.asked = []

    def get(self, url, **kwargs):
        self.asked.append((url, kwargs))
        if "live_user_caedrel" in url:
            return FakeAnswer(200, "image/jpeg", b"jpeg")
        if "live_user_lvpes" in url or "live_user_lolesports" in url:
            return FakeAnswer(302, "text/html")
        return FakeAnswer(500, "text/html")


async def test_without_a_twitch_key_the_favourites_say_whether_they_are_live_with_their_picture():
    found = Esports()
    found._session = web = FakeWeb()  # noqa: SLF001
    answer = await found.live("lol")
    by = {item["channel"]: item for item in answer["items"] if item["platform"] == "twitch"}
    assert answer["items"][0]["channel"] == "caedrel" and by["caedrel"]["live"] is True
    assert by["lvpes"]["live"] is False and by["lvpes"]["thumb"] == ""
    assert by["lec"]["live"] is None  # its preview failed: still offered, without knowing
    assert all(kwargs.get("allow_redirects") is False for url, kwargs in web.asked if "previews-ttv" in url)
    # The live one's picture was kept as it came: the page's thumbnail costs no second request.
    preview = "https://static-cdn.jtvnw.net/previews-ttv/live_user_caedrel-1280x720.jpg"
    assert by["caedrel"]["thumb"].endswith(quote(preview, safe=""))
    assert await found.thumb(preview) == (b"jpeg", "image/jpeg")
    assert sum(1 for url, _ in web.asked if url == preview) == 1


async def test_a_thumbnail_that_arrives_in_pieces_is_kept_whole():
    picture = b"\xff\xd8" + b"x" * 1000 + b"\xff\xd9"
    found = Esports()
    answer = FakeAnswer(200, "image/jpeg", picture, piece=100)
    found._session = SimpleNamespace(closed=False, get=lambda *_a, **_k: answer)  # noqa: SLF001
    assert await found.thumb("https://i.ytimg.com/vi/abc/hqdefault.jpg") == (picture, "image/jpeg")


async def test_a_video_without_an_hd_picture_gets_youtube_s_usual_one():
    asked = []

    def get(url, **_kwargs):
        asked.append(url)
        return (
            FakeAnswer(404, "image/jpeg", b"grey") if "maxresdefault" in url else FakeAnswer(200, "image/jpeg", b"hq")
        )

    found = Esports()
    found._session = SimpleNamespace(closed=False, get=get)  # noqa: SLF001
    best = "https://i.ytimg.com/vi/abc/maxresdefault.jpg"
    assert await found.thumb(best) == (b"hq", "image/jpeg")
    assert asked == [best, "https://i.ytimg.com/vi/abc/hqdefault.jpg"]
    assert await found.thumb(best) == (b"hq", "image/jpeg") and len(asked) == 2  # kept: not asked again


async def test_thumbnails_come_only_from_the_image_hosts():
    with pytest.raises(ValueError):
        await Esports().thumb("https://evil.example/a.jpg")


def test_the_demo_house_has_a_day_of_esports():
    kept = esports_brief.demo_briefing(lambda: MADRID, Clock())
    described = kept.describe()
    assert described["demo"] and set(described["briefs"]) == {"lol", "chess", "sc2"}
    assert kept.on_air("lol") and "De League of Legends, hoy" in esports_brief.today_said(kept.current(), NOW, MADRID)


# -- a competition without Twitch, and the list of games ---------------------------------------------

VERSES = Game("Verses", "", (), ("@verses",), archives=(("@verses", "UC" + "v" * 22),))


class Helix(Esports):
    """Esports with a Twitch key whose providers are written down instead of asked."""

    def __init__(self):
        super().__init__("id", "secret")
        self.helix, self.youtube = [], []

    async def _helix(self, params, what="streams"):
        self.helix.append((what, params))
        return []

    async def _youtube_live(self, handle):
        self.youtube.append(("live", handle))
        return []

    async def _youtube_past(self, handle, channel):
        self.youtube.append(("past", handle))
        return []

    async def _twitch_preview(self, login):
        raise AssertionError(f"no preview of {login} was due")


async def test_the_search_is_told_what_is_coming_and_on_but_never_a_result(tmp_path):
    kept = briefing(tmp_path)
    await kept.refresh(["lol"])
    kept.games = ["lol"]
    said, live = await kept.outlook()
    assert said["schedule"][0] == {
        "at": "2026-12-12 18:00",
        "game": "League of Legends",
        "what": "Movistar KOI vs Team Heretics",
        "event": "Superliga",
        "stage": "Final",
        "watch": "https://twitch.tv/lvpes",
    }
    assert "G2 Esports" in said["teams_and_players"] and said["tournaments"][0]["name"] == "Superliga"
    told = json.dumps(said, ensure_ascii=False)
    for result in kept.briefs["lol"]["results"]:
        assert f'"{result["score"]}"' not in told and "winner" not in told
    assert kept.briefs["lol"]["recap"] not in told and live == []


def test_with_no_tournament_near_the_next_one_is_told():
    today = datetime.fromtimestamp(NOW, MADRID).date()

    def event(name, days):
        start = (today + timedelta(days=days)).isoformat()
        return {"name": name, "start": start, "end": start, "tier": "major"}

    far, further, never = event("LEC", 40), event("MSI", 140), event("Worlds", 300)
    assert [e["name"] for e in clean({"events": [never, further, far]}, "lol", [], NOW, MADRID)["events"]] == ["LEC"]
    near = clean({"events": [far, event("KeSPA", 3)]}, "lol", [], NOW, MADRID)["events"]
    assert [e["name"] for e in near] == ["KeSPA"]


async def test_the_streams_its_channels_announce_are_given_to_the_model_with_their_hour(tmp_path, monkeypatch):
    announced = [{"url": "https://www.youtube.com/watch?v=abcdefghijk", "channel": "LES", "title": "Final"}]

    async def of(_esports, game, now):
        assert game.name == "League of Legends" and now == NOW
        return [{**announced[0], "start": NOW + 3600}]

    async def past(_key):
        return {"items": []}

    monkeypatch.setattr(esports_broadcasts, "announced", of)
    monkeypatch.setattr(esports_broadcasts, "verify", lambda *_args: asyncio.sleep(0))
    esports = Esports()
    esports.past = past
    kept = briefing(tmp_path, esports=esports)
    await kept.refresh(["lol"])
    instructions, text, _options = kept.assistant.asked[0]
    start = datetime.fromtimestamp(NOW + 3600, MADRID).isoformat()
    assert json.loads(text)["announced_broadcasts"] == [{**announced[0], "start": start}]
    assert "waiting rooms already scheduled" in instructions


async def test_announced_streams_are_read_from_the_channels_and_a_broken_one_loses_only_its_own(monkeypatch):
    class Page:
        status = 200

        def __init__(self, video):
            self.video = video

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_error):
            return False

        async def text(self):
            return self.video

    class Session:
        def get(self, _url, params, **_options):
            return Page(params["v"])

    esports = Esports()
    esports.session = Session
    now = int(NOW)
    starts = {"soon0000000": now + 7200, "far00000000": now + 40 * 86400, "first000000": now + 60}
    monkeypatch.setattr(esports_broadcasts.creators, "upcoming_start", lambda page, _video: starts.get(page))

    async def streams(handle):
        if handle == "@broken":
            raise TimeoutError
        rows = [{"id": f"yt:{video}", "title": video} for video in [*starts, "nohour00000"]]
        return [], {"name": "Canal", "upcoming": rows}

    esports.youtube_streams = streams
    found = await esports_broadcasts.announced(esports, Game("X", "", (), ("@broken", "@canal")), NOW)
    assert [(row["title"], row["start"]) for row in found] == [
        ("first000000", NOW + 60),
        ("soon0000000", NOW + 7200),
    ]


async def test_a_briefing_kept_with_citations_is_read_without_them(tmp_path):
    kept = briefing(tmp_path)
    await kept.refresh(["lol"])
    said = json.loads((tmp_path / "briefing.json").read_text())
    said["games"]["lol"]["summary"] = "Vuelve la LEC. ([lolesports.com](https://lolesports.com/x?utm_source=openai))"
    (tmp_path / "briefing.json").write_text(json.dumps(said))
    assert briefing(tmp_path).briefs["lol"]["summary"] == "Vuelve la LEC."


async def test_a_feed_that_stumbles_is_asked_again_and_keeps_what_it_had(monkeypatch):
    monkeypatch.setattr(esports_mod, "FEED_AGAIN_SECONDS", 0)
    answers = []

    class Answer:
        def __init__(self, status):
            self.status = status

        async def __aenter__(self):
            return self

        async def __aexit__(self, *_error):
            return False

        async def text(self):
            return "feed"

    class Session:
        def get(self, _url, params):
            return Answer(answers.pop(0))

    item = {"id": "yt:a", "title": "Final", "url": "https://www.youtube.com/watch?v=a", "start": time.time() - 60}
    monkeypatch.setattr(esports_mod, "parse_youtube_feed", lambda _text, _handle: [dict(item)])
    found = Esports()
    found.session = Session
    found.catalog["verses"] = Game("Verses", "", (), ("@v",), archives=(("@v", "UC1"),))
    answers[:] = [503, 200]
    assert (await found.past("verses"))["items"][0]["id"] == "yt:a" and not answers
    found._cache.clear()  # noqa: SLF001 - half an hour later
    answers[:] = [503, 503]
    down = await found.past("verses")
    assert down["errors"] and down["items"][0]["id"] == "yt:a"  # still there to watch
    assert found._cache["past:verses"][0] - time.monotonic() <= esports_mod.PAST_AGAIN_SECONDS  # noqa: SLF001
    answers[:] = [404]
    assert await found.youtube_feed({"playlist_id": "x"}, "@v") is None


async def test_a_competition_without_twitch_is_asked_only_on_youtube():
    found = Helix()
    found.catalog["verses"] = VERSES
    assert not VERSES.on_twitch and GAMES["lol"].on_twitch
    live = await found.live("verses")
    assert live["items"] == [] and live["twitch"] is False and not live["errors"]
    past = await found.past("verses")
    assert past["items"] == [] and not past["errors"]
    assert found.helix == [] and found.youtube == [("live", "@verses"), ("past", "@verses")]
    # Without a key either, nothing of Twitch is offered for it.
    plain = Esports()
    plain.catalog["verses"] = VERSES
    plain._youtube_live = found._youtube_live  # noqa: SLF001
    assert (await plain.live("verses"))["items"] == []


async def test_a_game_without_favourites_never_asks_twitch_for_everybody():
    found = Helix()
    found.catalog["quiet"] = Game("Quiet", "123", ())
    await found.live("quiet")
    assert found.helix == [("streams", [("game_id", "123"), ("first", "24"), ("language", "es"), ("language", "en")])]


def test_a_game_at_a_glance_says_what_is_on_and_what_is_left_today():
    match = {"start": NOW + 3600, "until": NOW + 3 * 3600}
    over = {"start": NOW - 4 * 3600, "until": NOW - 3600}
    tomorrow = {"start": NOW + 86400, "until": NOW + 90000}
    assert glance({"matches": [match, over, tomorrow]}, [], NOW, MADRID) == {"live": False, "today": 1}
    on = {"start": NOW + 600, "until": NOW + 7200}  # a broadcast opens a while before its match
    assert glance({"matches": [on]}, [], NOW, MADRID) == {"live": True, "today": 1}
    favourite = {"live": True, "featured": True}
    assert glance({}, [favourite], NOW, MADRID)["live"]
    assert not glance({"matches": [{"start": None}]}, [{"live": True, "featured": False}], NOW, MADRID)["live"]


async def test_the_games_followed_are_the_houses_list_in_its_order(world):
    client, kept = world
    kept.catalog["verses"] = VERSES
    header = origin(client)
    put = lambda games: client.put("/api/esports/prefs", json={"games": games}, headers=header)  # noqa: E731
    told = await (await put(["sc2", "verses", "lol"])).json()
    assert [game["key"] for game in told["games"]] == ["sc2", "verses", "lol"] == kept.games
    assert json.loads((kept.folder / "prefs.json").read_text())["games"] == ["sc2", "verses", "lol"]
    verses = next(game for game in told["all_games"] if game["key"] == "verses")
    assert verses["on_twitch"] is False and verses["twitch"] == [] and verses["youtube"] == ["@verses"]
    assert {"live", "today"} <= set(verses)
    # A game just followed has its briefing asked at once; one already followed is not asked again.
    for _ in range(50):
        if "verses" in kept.briefs:
            break
        await asyncio.sleep(0.01)
    assert set(kept.briefs) == {"verses"}
    refused = await put([])
    assert refused.status == 400 and (await refused.json())["error"] == "last_game"
    many = list(GAMES)[:7] + [f"c{n}" for n in range(6)]
    for key in many[7:]:
        kept.catalog[key] = VERSES
    refused = await put(many)
    assert refused.status == 400 and (await refused.json())["error"] == "too_many"
    assert kept.games == ["sc2", "verses", "lol"]


async def test_channel_video_lookup_rechecks_live_and_rejects_paths(monkeypatch):
    from unittest.mock import AsyncMock, Mock

    e = Esports()
    tab = AsyncMock(return_value=([], {"name": "Chess"}))
    monkeypatch.setattr(e, "youtube_streams", tab)
    response = FakeAnswer(200)
    response.text = AsyncMock(return_value=LIVE_PAGE)
    web = Mock()
    web.get.return_value = response
    monkeypatch.setattr(e, "session", lambda: web)
    with pytest.raises(ValueError):
        await e.channel_videos("@chess/../watch")
    tab.assert_not_awaited()
    videos = await e.channel_videos("@chess")
    assert videos[0]["url"] == "https://www.youtube.com/watch?v=_nmV_lN4Ohw"
    tab.return_value = (videos * 2, {"name": "Chess"})
    assert len(await e.channel_videos("@chess")) == 2
    web.get.assert_called_once()


# -- a tournament on now, looked up on YouTube by its name ------------------------------------------


def search_result(video, title, handle, name, *, live=False, when=None, length=None, views="3,730 views"):
    owner = {
        "text": name,
        "navigationEndpoint": {"browseEndpoint": {"browseId": "UC" + "x" * 22, "canonicalBaseUrl": f"/{handle}"}},
    }
    found = {
        "videoId": video,
        "title": {"runs": [{"text": title}]},
        "ownerText": {"runs": [owner]},
        "badges": [{"metadataBadgeRenderer": {"style": "BADGE_STYLE_TYPE_LIVE_NOW", "label": "LIVE"}}] if live else [],
        "viewCountText": {"runs": [{"text": "208"}, {"text": " watching"}]} if live else {"simpleText": views},
    }
    if when:
        found["publishedTimeText"] = {"simpleText": when}
    if length:
        found["lengthText"] = {"simpleText": length}
    return {"videoRenderer": found}


SEARCH_PAGE = {
    "contents": {
        "sectionListRenderer": {
            "contents": [
                {
                    "itemSectionRenderer": {
                        "contents": [
                            search_result(
                                "nXZ8mjt2cl0", "Stellar Fest 2 - Lunar Cup Day 2", "@UrsaTVCanada", "UrsaTV", live=True
                            ),
                            search_result(
                                "riOJP-a3n7o",
                                "[FR] Shin vs Solar - Stellar Fest 2: Main Bracket",
                                "@comebacktv2425",
                                "ComeBack TV",
                                live=True,
                            ),
                            search_result(
                                "DpFvIpzDik4",
                                "Stellar Fest 2 - Lunar Cup Day 1",
                                "@UrsaTVCanada",
                                "UrsaTV",
                                when="Streamed 21h ago",
                                length="6:45:57",
                            ),
                            search_result(
                                "ku8335umE9c",
                                "SERRAL vs CLEM | Stellar Fest 2 Qualifiers",
                                "@PiGCasts",
                                "PiG",
                                when="2mo ago",
                                length="1:20:33",
                            ),
                            search_result(
                                "aaaaaaaaaaa",
                                "Stellar Fest 2 clip",
                                "@clips",
                                "Clips",
                                when="Streamed 2d ago",
                                length="12:00",
                            ),
                            search_result(
                                "FXlUENuL5HA", "Fireplace for Long Sleep", "@Ultra-Relax", "Ultra Relax", live=True
                            ),
                        ]
                    }
                }
            ]
        }
    }
}


def test_youtube_s_search_gives_what_is_live_and_the_finished_broadcasts():
    found = {item["id"]: item for item in parse_youtube_search(SEARCH_PAGE, NOW)}
    live = found["yt:nXZ8mjt2cl0"]
    assert live["live"] and live["viewers"] == 208 and live["channel"] == "@UrsaTVCanada" and live["name"] == "UrsaTV"
    assert found["yt:riOJP-a3n7o"]["language"] == "fr"
    day = found["yt:DpFvIpzDik4"]
    assert "live" not in day and day["seconds"] == 6 * 3600 + 45 * 60 + 57 and day["start"] == NOW - 21 * 3600
    assert day["views"] == 3730
    # An upload (highlights, a recap) and a short fragment are no whole broadcast.
    assert "yt:ku8335umE9c" not in found and "yt:aaaaaaaaaaa" not in found
    assert (
        event_words("Stellar Fest 2: Lunar Cup") == ["stellar", "fest"]
        and event_query("Stellar Fest 2: Lunar Cup") == "Stellar Fest 2"
    )
    assert names_event("$30000 STELLAR FEST 2 - Lunar Cup LIVE", ["stellar", "fest"])
    assert not names_event("Fireplace for Long Sleep", ["stellar", "fest"]) and not names_event("anything", [])
    assert event_query("2026") == ""


async def test_a_tournament_on_now_brings_its_youtube_broadcasts_live_and_past():
    found = Esports()
    asked = []

    async def search(query, live):
        asked.append((query, live))
        return parse_youtube_search(SEARCH_PAGE, time.time())

    async def nothing(*_args):
        return []

    found.youtube_search = search
    found._youtube_live = nothing  # noqa: SLF001
    found._youtube_past = nothing  # noqa: SLF001

    async def offline(login):
        return channel_item(login, live=False)

    found._twitch_preview = offline  # noqa: SLF001
    found.events = lambda game, live: [{"id": "t1", "name": "Stellar Fest 2: Lunar Cup"}] if game == "sc2" else []
    live = await found.live("sc2")
    on = [item for item in live["items"] if item["platform"] == "youtube"]
    assert {item["id"] for item in on} == {"yt:riOJP-a3n7o", "yt:nXZ8mjt2cl0"}  # the fireplace is not of it
    assert all(item["event"] == "t1" and item["live"] for item in on) and live["errors"] == []
    past = await found.past("sc2")
    assert [item["id"] for item in past["items"]] == ["yt:DpFvIpzDik4"]  # the live ones are not past yet
    assert asked == [("Stellar Fest 2", True), ("Stellar Fest 2", False)]
