"""PandaScore's official schedule and results, and the briefing that trusts them over the web."""

import json
from datetime import datetime
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from atalaya_server import pandascore
from atalaya_server.esports_brief import Briefing, official
from atalaya_server.pandascore import PandaScoreError, match_row, once, result_row, wanted
from test_esports import Clock, FakeAssistant

MADRID = ZoneInfo("Europe/Madrid")
KOI = {
    "id": 1,
    "acronym": "MKOI",
    "name": "Movistar KOI",
    "slug": "movistar-koi",
    "image_url": "https://cdn.pandascore.co/images/team/image/1/koi.png",
}
TH = {
    "id": 2,
    "acronym": "TH",
    "name": "Team Heretics",
    "slug": "team-heretics",
    "image_url": "https://evil.example/th.png",
}


def match(**changes):
    """A Superliga final tonight as PandaScore lists it."""
    raw = {
        "scheduled_at": "2026-12-12T18:00:00Z",
        "begin_at": None,
        "end_at": None,
        "opponents": [{"opponent": KOI}, {"opponent": TH}],
        "league": {"name": "Superliga"},
        "serie": {"full_name": "Winter 2026"},
        "tournament": {"name": "Playoffs", "tier": "b"},
        "match_type": "best_of",
        "number_of_games": 5,
        "status": "not_started",
        "streams_list": [
            {"raw_url": "https://www.twitch.tv/lvpes2", "language": "es", "official": False, "main": False},
            {"raw_url": "https://www.twitch.tv/lec", "language": "en", "official": True, "main": True},
            {"raw_url": "https://www.twitch.tv/lvpes", "language": "es", "official": True, "main": False},
        ],
        "results": [],
        "winner_id": None,
    }
    return {**raw, **changes}


def test_a_match_is_written_as_the_model_would():
    row = match_row(match(), "Spanish")
    assert row == {
        "start": "2026-12-12T18:00:00Z",
        "a": "MKOI",
        "b": "TH",
        "title": None,
        "event": "Superliga Winter 2026",
        "stage": "Playoffs",
        "format": "Bo5",
        "channel": "https://www.twitch.tv/lvpes",  # the official one in the house's language
        "streams": [
            {"url": "https://www.twitch.tv/lvpes", "language": "es", "official": True},
            {"url": "https://www.twitch.tv/lec", "language": "en", "official": True},
            {"url": "https://www.twitch.tv/lvpes2", "language": "es", "official": False},
        ],
        "big": False,
    }
    assert match_row(match(), "English")["channel"] == "https://www.twitch.tv/lec"
    assert match_row(match(opponents=[{"opponent": KOI}]), "Spanish") is None  # a side still to be decided


def test_a_finished_match_is_a_result_on_the_houses_day():
    done = match(
        end_at="2026-12-11T23:30:00Z",  # past midnight in Madrid
        status="finished",
        winner_id=2,
        results=[{"team_id": 1, "score": 1}, {"team_id": 2, "score": 3}],
    )
    row = result_row(done, MADRID)
    assert (row["date"], row["score"], row["winner"], row["broadcast"]) == ("2026-12-12", "1-3", "b", None)


def test_only_the_top_and_who_the_house_follows():
    minor = match(tournament={"name": "Qualifier", "tier": "d"})
    assert wanted(match(), []) and not wanted(minor, [])
    assert wanted(minor, ["movistar koi"]) and wanted(minor, ["TH"])


def test_the_same_match_listed_twice_is_one():
    first = match_row(match(), "Spanish")
    again = {**first, "start": "2026-12-12T18:30:00Z"}
    other_day = {**first, "start": "2026-12-14T18:00:00Z"}
    assert once([first, again, other_day]) == [first, other_day]


def test_logos_come_only_from_pandascores_images():
    assert pandascore.logos_of([match()]) == {"MKOI": KOI["image_url"]}


def test_the_official_rows_replace_the_models_and_keep_its_replay():
    said = {
        "headline": "h",
        "matches": [{"start": "2026-12-12T19:00:00+01:00", "a": "MKOI", "b": "TH", "event": "Superliga"}],
        "results": [{"date": "2026-12-11", "a": "giantx", "b": "MKOI", "score": "0-3", "broadcast": "p2"}],
    }
    facts = {
        "matches": [],
        "results": [
            {"date": "2026-12-11", "a": "MKOI", "b": "GX", "score": "3-1", "broadcast": None},
            {"date": "2026-12-11", "a": "MKOI", "b": "GIANTX", "score": "3-1", "broadcast": None},
        ],
        "logos": {},
    }
    merged = official(said, facts)
    assert merged["headline"] == "h" and merged["matches"] == []
    assert [row["broadcast"] for row in merged["results"]] == [None, "p2"]  # the same sides, in any order


class FakePanda:
    def __init__(self, fail=False):
        self.fail = fail
        self.asked = []

    async def facts(self, key, follows, now, zone, **options):
        self.asked.append(key)
        if self.fail:
            raise PandaScoreError("PandaScore answered 500")
        if key == "chess":
            return None
        return {
            "matches": [match_row(match(), "Spanish")],
            "results": [
                {
                    "date": "2026-12-11",
                    "a": "MKOI",
                    "b": "GX",
                    "score": "3-1",
                    "winner": "a",
                    "event": "Superliga",
                    "stage": "Semifinal",
                    "broadcast": None,
                }
            ],
            "logos": {"MKOI": KOI["image_url"]},
        }

    async def close(self):
        pass


async def test_the_briefing_takes_the_schedule_and_results_from_pandascore(tmp_path):
    assistant = FakeAssistant()
    panda = FakePanda()
    brief = Briefing(assistant, tmp_path, lambda: MADRID, clock=Clock(), pandascore=panda)
    assert await brief.refresh(["lol", "chess"])
    lol = brief.briefs["lol"]
    assert [(m["a"], m["b"], m["channel"]) for m in lol["matches"]] == [("MKOI", "TH", "https://www.twitch.tv/lvpes")]
    assert lol["matches"][0]["start"] == int(datetime(2026, 12, 12, 19, 0, tzinfo=MADRID).timestamp())
    assert lol["matches"][0]["a_logo"].startswith("api/esports/thumb?u=https%3A%2F%2Fcdn.pandascore.co")
    assert lol["matches"][0]["b_logo"] is None
    assert [(r["a"], r["score"]) for r in lol["results"]] == [("MKOI", "3-1")]  # not the model's 3-0
    assert lol["headline"] == "KOI y Heretics se juegan la Superliga"  # its words are kept
    told = {json.loads(text)["game"]: (instructions, json.loads(text)) for instructions, text, _ in assistant.asked}
    assert "official_matches" in told["League of Legends"][1] and "ARE the schedule" in told["League of Legends"][0]
    assert "official_matches" not in told["Ajedrez"][1]  # PandaScore does not cover chess: the web, as before
    assert "a_logo" not in brief.briefs["chess"]["matches"][0]


async def test_without_pandascore_the_briefing_is_the_webs(tmp_path):
    brief = Briefing(FakeAssistant(), tmp_path, lambda: MADRID, clock=Clock(), pandascore=FakePanda(fail=True))
    assert await brief.refresh(["lol"])
    assert [r["score"] for r in brief.briefs["lol"]["results"]] == ["3-0", "2-1"]


# ---- the standings ----------------------------------------------------------------------------------


GROUPS = [
    {"rank": 1, "team": KOI, "wins": 6, "losses": 1, "total": 7},
    {"rank": 2, "team": TH, "wins": 5, "losses": 2, "total": 7},
]
BRACKET = [{"rank": 1, "team": KOI, "last_match": {"id": 9}}, {"rank": 2, "team": {"name": ""}}]


class FakeTables(pandascore.PandaScore):
    """PandaScore answering from a table of paths; a path it does not know is a 404."""

    def __init__(self, answers):
        super().__init__("token")
        self.answers = answers
        self.asked = []

    async def _get(self, path, params):
        self.asked.append(path)
        if path not in self.answers:
            raise PandaScoreError(f"PandaScore answered 404 to {path}")
        return self.answers[path]


def tournament(number, tier="s", name="Regular Season"):
    return {"id": number, "tier": tier, "name": name, "league": {"name": "LEC"}, "serie": {"full_name": "Winter 2027"}}


async def test_the_standings_are_the_running_top_tournaments_with_a_table():
    panda = FakeTables(
        {
            "/lol/tournaments/running": [tournament(1), tournament(2, tier="d"), tournament(3, name="Playoffs")],
            "/tournaments/1/standings": GROUPS,
            # 3 is a playoff with nobody placed yet: no table (404), and it is skipped.
        }
    )
    tables = await panda.standings("lol")
    assert [t["title"] for t in tables] == ["LEC Winter 2027 · Regular Season"]
    assert tables[0]["rows"][0] == {"rank": 1, "team": "MKOI", "logo": KOI["image_url"], "record": "6-1"}
    assert tables[0]["rows"][1]["logo"] is None  # not PandaScore's image host
    assert "/tournaments/2/standings" not in panda.asked  # tier D is not the top of the scene
    assert await panda.standings("chess") == []


async def test_with_no_table_running_the_last_ones_that_had_one_are_shown():
    panda = FakeTables(
        {
            "/lol/tournaments/running": [tournament(3, name="Playoffs")],
            "/lol/tournaments/past": [tournament(4, name="Playoffs")],
            "/tournaments/4/standings": BRACKET,
        }
    )
    tables = await panda.standings("lol")
    assert [row["team"] for row in tables[0]["rows"]] == ["MKOI"]  # a side with no name is left out
    assert tables[0]["rows"][0]["record"] is None  # a bracket has places, not wins and losses


async def test_the_tvs_boards_are_text_the_server_writes(tmp_path):
    panda = FakePanda()
    brief = Briefing(FakeAssistant(), tmp_path, lambda: MADRID, clock=Clock(), pandascore=panda)
    assert await brief.refresh(["lol"])
    today = await brief.board({"view": "today", "game": "lol"})
    assert today == {"title": "Hoy", "rows": [["19:00", "MKOI – TH", "Superliga Winter 2026"]]}

    async def standings(_key):
        return [{"id": 7, "title": "Superliga · Playoffs", "rows": [pandascore.standing_row(e) for e in GROUPS]}]

    panda.standings = standings
    table = await brief.board({"view": "table", "game": "lol", "tournament": 7})
    assert table == {"title": "Superliga · Playoffs", "rows": [["1", "MKOI", "6-1"], ["2", "TH", "5-2"]]}
    shown = await brief.standings("lol")
    assert shown[0]["rows"][0]["logo"].startswith("api/esports/thumb?u=")  # through Atalaya, as the page's CSP wants
    assert await brief.board({"view": "table", "game": "fifa"}) is None
    assert await brief.board({"view": "table", "game": "lol", "tournament": 999}) is None
    assert await brief.board({"view": "today", "game": ["lol"]}) is None


async def test_empty_official_calendar_uses_web_matches_and_keeps_official_results(tmp_path):
    class EmptyCalendar(FakePanda):
        async def facts(self, *args, **kwargs):
            return {**await super().facts(*args, **kwargs), "matches": []}

    assistant = FakeAssistant()
    brief = Briefing(assistant, tmp_path, lambda: MADRID, clock=Clock(), pandascore=EmptyCalendar())
    assert await brief.refresh(["lol"])
    schedule = brief.briefs["lol"]
    assert schedule["matches"] and schedule["source"] == "web"
    assert [r["score"] for r in schedule["results"]] == ["3-1"]
    assert "no scheduled matches" in assistant.asked[0][0]


def test_broadcasts_drop_unsafe_and_duplicate_links():
    rows = match()["streams_list"]
    options = pandascore.broadcasts(
        match(streams_list=[*rows, *rows, {"raw_url": "https://evil.example/lec"}]), "English"
    )
    assert len(options) == 3
    assert options[0]["url"] == "https://www.twitch.tv/lec"


async def test_bulk_import_retries_temporary_failures_and_spaces_out_brackets(aiohttp_server, monkeypatch):
    observed, delays = [], []

    async def serve(request):
        path = request.path
        observed.append(path)
        if observed.count(path) == 1:
            return web.Response(status=429 if path.endswith("matches") else 503, headers={"Retry-After": "9"})
        if path.endswith("brackets"):
            return web.json_response([{"id": 3, "previous_matches": [{"match_id": 1, "type": "winner"}]}])
        return web.json_response(
            [
                match(
                    id=3,
                    status="finished",
                    begin_at="2026-03-03T08:00:00Z",
                    tournament={"id": 7, "name": "Final", "has_bracket": True},
                )
            ]
        )

    async def pause(seconds):
        delays.append(seconds)

    app = web.Application()
    app.router.add_get("/{path:.*}", serve)
    server = await aiohttp_server(app)
    monkeypatch.setattr(pandascore, "API", str(server.make_url("/")).rstrip("/"))
    monkeypatch.setattr(pandascore.asyncio, "sleep", pause)
    client = pandascore.PandaScore("test")
    try:
        rows = await client.edition_matches("sc2", 4, background=True)
        assert rows[0]["prev"] == [["ps1", "winner"]]
        assert observed == ["/starcraft-2/matches"] * 2 + ["/tournaments/7/brackets"] * 2
        assert [round(delay) for delay in delays if delay] == [9, 1, 9]
    finally:
        await client.close()


async def test_import_never_spins_on_provider_outage_or_delays_interactive_reads(monkeypatch):
    from unittest.mock import AsyncMock

    client = pandascore.PandaScore("test")
    pause = AsyncMock()
    monkeypatch.setattr(pandascore.asyncio, "sleep", pause)
    get = AsyncMock(side_effect=pandascore._TemporaryError(429, "/matches", "invalid"))
    monkeypatch.setattr(client, "_get", get)
    with pytest.raises(PandaScoreError):
        await client.edition_matches("sc2", 1, background=True)
    assert get.await_count == 3 and pause.await_count == 2
    with pytest.raises(PandaScoreError):
        await client.edition_matches("sc2", 1)
    assert get.await_count == 4 and pause.await_count == 2
    get.side_effect = pandascore._TemporaryError(503, "/matches", "600")
    with pytest.raises(PandaScoreError, match="longer pause"):
        await client.edition_matches("sc2", 1, background=True)
    assert get.await_count == 5


async def test_an_editions_matches_say_where_each_comes_from(monkeypatch):
    def played(number, stage, bracket):
        return match(
            id=number,
            name=f"Match {number}: MKOI vs TH",
            begin_at="2026-12-12T18:00:00Z",
            status="finished",
            tournament={"id": stage, "name": "Playoffs", "has_bracket": bracket},
        )

    asked = []

    async def get(self, path, params):
        asked.append(path)
        if path == "/tournaments/7/brackets":
            before = [{"match_id": 1, "type": "winner"}, {"match_id": 2, "type": "loser"}, {"match_id": None}]
            return [{"id": 3, "previous_matches": before}]
        if path.startswith("/tournaments"):
            raise PandaScoreError("PandaScore answered 500")
        return [played(1, 7, True), played(2, 8, True), played(3, 7, True), played(4, 9, False)]

    monkeypatch.setattr(pandascore.PandaScore, "_get", get)
    found = await pandascore.PandaScore("x").edition_matches("lol", 1)
    assert {one["id"]: one.get("prev") for one in found} == {
        "ps1": [],
        "ps2": None,  # its bracket did not answer: asked again another time
        "ps3": [["ps1", "winner"], ["ps2", "loser"]],
        "ps4": [],
    }
    assert "/tournaments/9/brackets" not in asked  # a round robin has none
