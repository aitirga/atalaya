"""Tournaments to explore: the list, the guide the AI finds, the videos checked with their sites, the
chapters to jump to, no spoilers, and the PC moving a whole broadcast to the match asked for."""

import asyncio
import json
from datetime import date

import pytest
from atalaya_server import esports_brief, esports_tournaments, pc
from atalaya_server.ai import BudgetError
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.esports import DemoEsports, EsportsError
from atalaya_server.esports_tournaments import (
    Tournaments,
    chapters,
    clean_events,
    clock_seconds,
    draft_guide,
    finish_guide,
    pairing,
    parse_youtube_video,
    safe_chapter,
    tournament_id,
    video_of,
)
from atalaya_server.tools import Toolbox
from test_assistant import WEB, origin
from test_esports import MADRID, Clock, FakeBudget, briefing

DESCRIPTION = """KeSPA Cup 2026 | Quarterfinals Day 1

Follow us on twitter at 10:00 every day
0:00 Pre-show
38:20 - T1 vs DRX
1:16:05 Game 2
(1:58:40) Game 3: T1 vs DRX
3:17:45 Hanwha Life vs BNK FearX | Quarterfinal
5:30:15 Post-game interview with the winner
5:31:00 bad line before
"""


def test_chapters_are_read_from_a_description():
    found = chapters(DESCRIPTION, seconds=6 * 3600)
    assert [chapter["at"] for chapter in found] == [0, 2300, 4565, 7120, 11865, 19815, 19860]
    assert [(c["a"], c["b"]) for c in found][1] == ("T1", "DRX")
    assert (found[3]["a"], found[3]["b"]) == ("T1", "DRX")  # «Game 3: T1 vs DRX»
    assert (found[4]["a"], found[4]["b"]) == ("Hanwha Life", "BNK FearX")
    # What gives a result away is marked: the second and third games, the winner's interview.
    assert [c["safe"] for c in found] == [True, True, False, True, True, False, True]
    assert chapters("Starts at 10:00, see you there") == []  # one stray time is no chapter list
    assert chapters("45:00 Late start\n50:00 And more") == []  # the first must be near the start
    assert chapters(DESCRIPTION, seconds=3600)[-1]["at"] < 3600  # none past the video's end


def test_pairings_moments_and_tells():
    assert pairing("Partida 1: Gen.G vs KT Rolster") == ("Gen.G", "KT Rolster")
    assert pairing("Final | G2 Esports VS. Fnatic (Bo5)") == ("G2 Esports", "Fnatic")
    assert pairing("Ronda 5") == (None, None)
    assert clock_seconds("1:02:30") == 3750 and clock_seconds("62:30") == 3750 and clock_seconds("1h2m30s") == 3750
    assert clock_seconds("1:61") is None and clock_seconds("soon") is None
    assert safe_chapter("Ronda 7", False) and safe_chapter("Previa", False)
    assert not safe_chapter("Armageddon", False) and not safe_chapter("Trophy lift", False)
    assert not safe_chapter("Mapa 3", False) and safe_chapter("Mapa 1", False)


def test_only_single_videos_are_sessions():
    assert video_of("https://www.youtube.com/watch?v=dQw4w9WgXcQ&t=30s") == ("youtube", "dQw4w9WgXcQ")
    assert video_of("https://youtu.be/dQw4w9WgXcQ") == ("youtube", "dQw4w9WgXcQ")
    assert video_of("https://www.twitch.tv/videos/123456") == ("twitch", "123456")
    assert video_of("https://www.twitch.tv/lvpes") is None and video_of("https://youtube.com/@lolesports") is None
    assert video_of("https://evil.example/watch?v=dQw4w9WgXcQ") is None


def player_page(video="abcdefghijk", status="OK", live=False, description=DESCRIPTION):
    player = {
        "playabilityStatus": {"status": status},
        "videoDetails": {
            "videoId": video,
            "title": "KeSPA Cup | Quarterfinals Day 1 | T1 WINS",
            "author": "LoL Esports",
            "lengthSeconds": "25920",
            "shortDescription": description,
            "isLive": live,
        },
        "microformat": {"playerMicroformatRenderer": {"publishDate": "2026-12-09T03:00:00-08:00"}},
    }
    return f"<html><script>var ytInitialPlayerResponse = {json.dumps(player)};var meta = 1;</script></html>"


def test_a_youtube_page_says_what_its_video_is():
    facts = parse_youtube_video(player_page(), "abcdefghijk")
    assert facts["channel"] == "LoL Esports" and facts["seconds"] == 25920 and len(facts["chapters"]) == 7
    assert facts["start"] and not facts["live"]
    assert parse_youtube_video(player_page(status="ERROR"), "abcdefghijk") is None  # gone or private
    assert parse_youtube_video(player_page(), "zzzzzzzzzzz") is None  # another video
    assert parse_youtube_video(player_page(live=True), "abcdefghijk")["chapters"] == []
    assert parse_youtube_video("<html>nothing</html>", "abcdefghijk") is None


def guide_answer():
    """What the model gives: two sessions of a day in two languages, matches, and things that must not pass."""
    return {
        "summary": "La copa de pretemporada de Corea.",
        "format": "Eliminación directa",
        "broadcasts": [
            {
                "url": "twitch.tv/lvpes",
                "name": "LVP",
                "language": "Spanish",
                "casters": ["Ana", "Ana", ""],
                "official": False,
            },
            {"url": "javascript:alert(1)", "name": "x", "language": "en", "casters": [], "official": True},
            {
                "url": "https://www.youtube.com/watch?v=abcdefghijk",
                "name": "a video",
                "language": "en",
                "casters": [],
                "official": True,
            },
        ],
        "sessions": [
            {
                "url": "https://www.youtube.com/watch?v=abcdefghijk",
                "title": "Cuartos · Día 1",
                "date": "2026-12-09",
                "language": "en",
                "channel": "LoL Esports",
                "casters": ["Sam"],
                "matches": [{"a": "T1", "b": "DRX", "at": "0:40:00"}],
            },
            {
                "url": "p1",
                "title": "Cuartos · Día 1",
                "date": "2026-12-09",
                "language": "es",
                "channel": "LVP",
                "casters": ["Ana"],
                "matches": [
                    {"a": "T1", "b": "DRX", "at": "0:41:10"},
                    {"a": "Hanwha Life", "b": "BNK FearX", "at": None},
                ],
            },
            {
                "url": "https://www.youtube.com/watch?v=inventedvid",
                "title": "Made up",
                "date": "2026-12-10",
                "language": "en",
                "channel": "x",
                "casters": [],
                "matches": [],
            },
            {
                "url": "https://www.twitch.tv/lvpes",
                "title": "A channel, not a video",
                "date": None,
                "language": "es",
                "channel": "x",
                "casters": [],
                "matches": [],
            },
        ],
        "matches": [
            {
                "stage": "Cuartos",
                "date": "2026-12-09",
                "a": "T1",
                "b": "DRX",
                "format": "Bo5",
                "spoiler": False,
                "vods": [{"url": "https://www.twitch.tv/videos/999", "language": "es", "channel": "LVP"}],
                "score": "3-1",
                "winner": "a",
            },
            {
                "stage": "Semifinal",
                "date": "2026-12-13",
                "a": "T1",
                "b": "Gen.G",
                "format": "Bo5",
                "spoiler": True,
                "vods": [],
                "score": None,
                "winner": "b",
            },
        ],
        "sources": ["liquipedia.net/leagueoflegends/KeSPA_Cup", "javascript:alert(1)"],
    }


OFFERED = {"p1": {"url": "https://www.youtube.com/watch?v=lvpvideo001"}}


def test_the_guide_keeps_only_what_its_sites_vouched_for():
    draft = draft_guide(guide_answer(), OFFERED)
    assert [row["name"] for row in draft["broadcasts"]] == ["LVP"]  # a channel, only once, never a video or a script
    assert draft["broadcasts"][0]["language"] == "es" and draft["broadcasts"][0]["casters"] == ["Ana"]
    assert [s["video"] for s in draft["sessions"]] == ["abcdefghijk", "lvpvideo001", "inventedvid"]
    assert draft["sources"] == ["https://liquipedia.net/leagueoflegends/KeSPA_Cup"]
    checked = {
        ("youtube", "abcdefghijk"): parse_youtube_video(player_page(), "abcdefghijk"),
        ("youtube", "lvpvideo001"): {"title": "LVP", "seconds": 25000, "chapters": []},
        ("youtube", "inventedvid"): None,  # YouTube says no such video
        ("twitch", "999"): {"unchecked": True},  # Twitch without a key: kept as the model said
    }
    guide = finish_guide(draft, checked, followed=["T1"], logo=lambda name: "t1.png" if name == "T1" else None)
    assert sorted(s["video"] for s in guide["sessions"]) == ["abcdefghijk", "lvpvideo001"]
    english, spanish = sorted(guide["sessions"], key=lambda s: s["language"])
    assert (
        english["chapters"][1]["exact"] and english["chapters"][1]["at"] == 2300
    )  # the description's, not the model's
    assert english["named"].endswith("T1 WINS")  # its own title, kept apart for whoever wants spoilers
    assert [c["at"] for c in spanish["chapters"]] == [2470] and not spanish["chapters"][0]["exact"]
    first, semi = guide["matches"]
    assert {spot["language"] for spot in first["in"]} == {"en", "es"}
    assert first["vods"][0]["checked"] is False and first["followed"] and first["a_logo"] == "t1.png"
    assert first["score"] == "3-1" and first["winner"] == "a"
    assert semi["spoiler"] and semi["winner"] is None and semi["in"] == []  # not played: nobody won
    assert english["chapters"][1]["match"] == first["id"] and not english["chapters"][1]["spoiler"]
    assert guide["languages"] == ["es", "en"] and guide["stages"] == ["Cuartos", "Semifinal"]


def test_a_link_at_a_moment_of_a_session_is_a_jump_inside_it():
    """Liquipedia links each match to its moment in the day's broadcast: that is a chapter, not another video."""
    answer = guide_answer()
    answer["sessions"][0]["matches"] = []
    answer["matches"][0]["vods"] = [
        {"url": "https://www.youtube.com/watch?v=abcdefghijk&t=1h2m3s", "language": "en", "channel": "LoL Esports"}
    ]
    checked = {
        ("youtube", "abcdefghijk"): {"seconds": 25000, "chapters": []},
        ("youtube", "lvpvideo001"): {"seconds": 25000, "chapters": []},
        ("youtube", "inventedvid"): None,
    }
    guide = finish_guide(draft_guide(answer, OFFERED), checked, followed=[])
    english = next(s for s in guide["sessions"] if s["video"] == "abcdefghijk")
    assert [(c["at"], c["a"], c["exact"]) for c in english["chapters"]] == [(3723, "T1", False)]
    first = guide["matches"][0]
    assert first["vods"] == [] and {"session": english["id"], "at": 3723, "language": "en"} in first["in"]


def test_the_list_keeps_tournaments_for_months():
    today = date(2026, 12, 12)
    found = clean_events(
        [
            {
                "name": "Worlds 2026",
                "start": "2026-10-11",
                "end": "2026-11-04",
                "tier": "top",
                "url": "lolesports.com",
                "channel": "javascript:x",
                "stage": None,
                "place": None,
                "prize": None,
                "note": None,
            },
            {"name": "Ancient", "start": "2025-01-01", "end": "2025-02-01", "tier": "top"},
            {"name": "Far away", "start": "2027-06-01", "end": "2027-06-10", "tier": "major"},
            {"name": "", "start": "2026-12-01", "end": "2026-12-02"},
        ],
        "lol",
        today,
    )
    assert [row["name"] for row in found] == ["Worlds 2026"]
    assert found[0]["id"] == tournament_id("lol", "worlds 2026!") and found[0]["channel"] is None


# -- the list and the guides, kept and paid for once ----------------------------------------------------


class GuideAssistant:
    enabled = True
    model = "fake"

    def __init__(self, answers):
        self.budget = FakeBudget()
        self.asked = []
        self.answers = list(answers)

    async def structured(self, instructions, text, schema, **options):
        self.asked.append((instructions, json.loads(text), schema, options))
        await asyncio.sleep(0.01)
        answer = self.answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer


async def no_checks(wanted):
    return {key: {"seconds": 3600, "chapters": []} for key in wanted}


async def test_tournaments_are_found_guided_and_kept(tmp_path, monkeypatch):
    found = {
        "tournaments": [
            {
                "name": "Worlds 2026",
                "stage": None,
                "start": "2026-10-11",
                "end": "2026-11-04",
                "place": None,
                "tier": "top",
                "prize": None,
                "channel": None,
                "url": None,
                "note": None,
            }
        ]
    }
    assistant = GuideAssistant([found, guide_answer()])
    clock = Clock()
    kept = briefing(tmp_path, assistant, clock=clock)
    tournaments = Tournaments(kept)
    monkeypatch.setattr(tournaments, "check_videos", no_checks)

    listed = await tournaments.find("lol", "phone")
    assert [item["name"] for item in listed["tournaments"]] == ["Worlds 2026"]
    assert listed["tournaments"][0]["status"] == "over" and assistant.budget.taken == [("quick", "phone")]
    assert (await tournaments.find("lol", "phone"))["tournaments"] and len(assistant.asked) == 1  # asked a moment ago

    key = listed["tournaments"][0]["id"]
    first, second = await asyncio.gather(tournaments.guide(key, "phone"), tournaments.guide(key, "tablet"))
    assert len(assistant.asked) == 2  # two phones at once share one request
    instructions, asked, schema, options = assistant.asked[1]
    assert (
        schema is esports_tournaments.GUIDE_SCHEMA and options["web"] and asked["tournament"]["name"] == "Worlds 2026"
    )
    assert "Spanish and English casters" in instructions
    assert first["sessions"] and first["tournament"]["name"] == "Worlds 2026"
    assert first["broadcasts"][0]["live"] is False

    again = Tournaments(briefing(tmp_path, GuideAssistant([]), clock=clock))  # after a restart
    assert again.described(key)["sessions"][0]["title"] == "Cuartos · Día 1"
    assert again.playing("https://www.youtube.com/watch?v=abcdefghijk&t=40s")["kind"] == "session"
    assert again.playing("https://www.twitch.tv/lvpes")["kind"] == "broadcast"
    assert again.playing("https://www.youtube.com/watch?v=zzzzzzzzzzz") is None


async def test_without_the_ai_or_a_guide_there_is_an_answer_that_says_so(tmp_path):
    off = GuideAssistant([])
    off.enabled = False
    tournaments = Tournaments(briefing(tmp_path / "a", off))
    tournaments._take("lol", [{"name": "Worlds 2026", "start": "2026-10-11", "end": "2026-11-04"}])  # noqa: SLF001
    key = tournament_id("lol", "Worlds 2026")
    with pytest.raises(EsportsError, match="no_ai"):
        await tournaments.guide(key)
    with pytest.raises(EsportsError, match="not_found"):
        await tournaments.guide("nothing")
    failing = Tournaments(briefing(tmp_path / "b", GuideAssistant([RuntimeError("down")])))
    failing._take("lol", [{"name": "Worlds 2026", "start": "2026-10-11", "end": "2026-11-04"}])  # noqa: SLF001
    with pytest.raises(EsportsError, match="unavailable"):
        await failing.guide(key)


async def test_the_briefings_tournaments_join_the_list(tmp_path):
    kept = briefing(tmp_path, GuideAssistant([]))
    kept.briefs = {
        "lol": {"events": [{"name": "KeSPA Cup", "start": "2026-12-08", "end": "2026-12-15", "tier": "major"}]}
    }
    listed = Tournaments(kept).listed("lol")
    assert [(item["name"], item["status"]) for item in listed["tournaments"]] == [("KeSPA Cup", "live")]
    assert json.loads((tmp_path / "tournaments.json").read_text())["history"]["lol"]


def test_the_demo_house_has_guides_without_a_key():
    kept = esports_brief.demo_briefing(lambda: MADRID)
    tournaments = Tournaments(kept)
    names = {item["name"]: item for item in tournaments.listed("lol")["tournaments"]}
    assert names["KeSPA Cup"]["guide"]["sessions"] == 4 and names["Worlds 2026"]["status"] == "over"
    worlds = tournaments.described(names["Worlds 2026"]["id"])
    final = next(m for m in worlds["matches"] if m["round"] == "Grand final")
    assert final["spoiler"] and final["in"]  # covered, and there to jump to in both languages


# -- the page --------------------------------------------------------------------------------------------


@pytest.fixture
async def world(tmp_path, aiohttp_client):
    app = create_app(DemoHub(), static_dir=WEB, language="es")
    kept = esports_brief.demo_briefing(lambda: MADRID)
    esports_brief.setup(app, DemoEsports(), kept)
    return await aiohttp_client(app), kept


async def test_the_page_lists_opens_and_finds_what_is_on(world):
    client, _kept = world
    same = {"Sec-Fetch-Site": "same-origin"}
    listed = await (await client.get("/api/esports/tournaments?game=lol", headers=same)).json()
    assert listed["ok"] and any(item["guide"] for item in listed["tournaments"])
    assert (await client.get("/api/esports/tournaments?game=tetris", headers=same)).status == 400
    key = next(item["id"] for item in listed["tournaments"] if item["name"] == "KeSPA Cup")
    elsewhere = {"Origin": "http://evil.example"}
    assert (await client.post("/api/esports/tournament", json={"id": key}, headers=elsewhere)).status == 403
    got = await (await client.post("/api/esports/tournament", json={"id": key}, headers=origin(client))).json()
    assert got["ok"] and got["guide"]["languages"] == ["es", "en"]
    missing = await client.post("/api/esports/tournament", json={"id": "../etc"}, headers=origin(client))
    assert missing.status == 404
    url = got["guide"]["sessions"][0]["url"]
    playing = await (await client.get("/api/esports/playing", params={"url": url}, headers=same)).json()
    assert playing["playing"]["tournament"]["name"] == "KeSPA Cup"


async def test_a_spent_budget_still_shows_the_guide_kept(tmp_path, monkeypatch):
    kept = briefing(tmp_path, GuideAssistant([guide_answer()]))
    tournaments = Tournaments(kept)
    monkeypatch.setattr(tournaments, "check_videos", no_checks)
    tournaments._take("lol", [{"name": "Worlds 2026", "start": "2026-10-11", "end": "2026-11-04"}])  # noqa: SLF001
    key = tournament_id("lol", "Worlds 2026")
    await tournaments.guide(key)

    def spent(kind, address):
        raise BudgetError("the assistant has reached today's limit")

    kept.assistant.budget.take = spent
    assert await tournaments.guide(key, fresh=True)  # a moment ago: what is kept answers, nothing is spent
    kept.clock.now += esports_tournaments.GUIDE_AGAIN_SECONDS
    with pytest.raises(BudgetError):
        await tournaments.guide(key, fresh=True)
    with pytest.raises(BudgetError):
        await tournaments.find("lol")
    assert tournaments.described(key)["sessions"]  # what the route answers with, marked stale


# -- the PC moves a whole broadcast to a match -------------------------------------------------------------


def test_a_video_opens_at_a_moment():
    assert (
        pc.at_link("https://www.youtube.com/watch?v=abcdefghijk&t=5s", 3723)
        == "https://www.youtube.com/watch?v=abcdefghijk&t=3723s"
    )
    assert pc.at_link("https://www.twitch.tv/videos/123", 3723) == "https://www.twitch.tv/videos/123?t=1h2m3s"
    assert pc.video_mark("https://youtu.be/abcdefghijk") == pc.video_mark(
        "https://www.youtube.com/watch?v=abcdefghijk&t=9s"
    )
    assert pc.video_mark("https://www.twitch.tv/lvpes") is None


async def test_the_pc_moves_to_a_match_without_loading_again(monkeypatch):
    monkeypatch.setattr(pc, "INPUT_WAIT_SECONDS", 0.2)
    hub = DemoHub()
    pcs = pc.demo_pcs(hub, Toolbox(hub).appliances)
    url = "https://www.youtube.com/watch?v=abcdefghijk"
    opened = await pcs.seek_to("demo", url, 2300)
    assert pcs.links["demo"].state["page"]["url"].endswith("t=2300s")  # not on yet: opened at that moment
    assert opened["opened"] and pcs.links["demo"].state["page"]["shield"]
    moved = await pcs.seek_to("demo", url, 2900)
    assert moved["moved"] == 600 and pcs.links["demo"].state["page"]["video"]["time"] == 2900
    far = await pcs.seek_to("demo", url, 20000)  # more than the agent jumps at once: several jumps, not loaded again
    assert far["opened"] is None and far["moved"] == 17100 and pcs.links["demo"].state["page"]["video"]["time"] == 20000
    back = await pcs.seek_to("demo", url, 100)
    assert (
        back["opened"] is None and back["moved"] == -19900 and pcs.links["demo"].state["page"]["video"]["time"] == 100
    )
    with pytest.raises(pc.PcError):
        await pcs.seek_to("demo", "https://www.twitch.tv/lvpes", 10)
    with pytest.raises(pc.PcError):
        await pcs.seek_to("demo", url, -5)


async def test_targeted_search_shares_budget_and_preserves_a_newer_schedule(tmp_path):
    row = {"name": "Winter Cup", "start": "2026-12-11", "end": "2026-12-16", "channel": "twitch.tv/lec"}
    assistant = GuideAssistant([{"tournaments": [row]}, {"tournaments": []}])
    kept = briefing(tmp_path, assistant)
    kept.briefs = {"lol": {"at": kept.clock() - 100, "events": [{**row, "end": "2026-12-14"}]}}
    tournaments = Tournaments(kept)
    first, other = await asyncio.gather(tournaments.find("lol", query=" G2 "), tournaments.find("lol", query="g2"))
    assert first["hits"] == other["hits"] == [tournament_id("lol", "Winter Cup")]
    assert first["tournaments"][0]["end"] == "2026-12-16"
    assert (await tournaments.find("lol", query="G2"))["cached"]
    assert assistant.asked[0][1]["search"] == "G2"
    assert "@LESESPORTS" in assistant.asked[0][1]["candidate_channels"]
    assert (await tournaments.find("lol", query="T1"))["hits"] == []
    with pytest.raises(EsportsError, match="invalid_query"):
        await tournaments.find("lol", query="x" * 81)
    assert len(assistant.budget.taken) == 2


async def test_failed_search_is_not_a_cached_success(tmp_path):
    assistant = GuideAssistant([RuntimeError("down"), {"tournaments": []}])
    tournaments = Tournaments(briefing(tmp_path, assistant))
    with pytest.raises(EsportsError, match="unavailable"):
        await tournaments.find("sc2")
    assert not (await tournaments.find("sc2"))["cached"]
    assert len(assistant.asked) == 2


def test_duplicate_titles_keep_the_guide_without_merging_distinct_events(tmp_path):
    kept = briefing(tmp_path)
    row = {"start": "2026-12-12", "end": "2026-12-22"}
    names = ["Sunway Sitges", "XIII Sunway Sitges International Chess Festival 2026", "Sunway Sitges Junior"]
    kept.briefs = {"chess": {"events": [{**row, "name": name} for name in names]}}
    tournaments = Tournaments(kept)
    key = tournament_id("chess", names[1])
    tournaments.guides[key] = {"at": kept.clock()}
    items = tournaments.listed("chess")["tournaments"]
    assert {item["name"] for item in items} == set(names[1:])
    assert tournaments.described(key)["tournament"]["name"] == names[1]
    assert esports_tournaments.same_edition(
        {**row, "name": "Mundial FIDE de Rápidas y Blitz 2026"},
        {**row, "start": "2026-12-13", "name": "Mundiales FIDE de rápidas y blitz"},
    )


async def test_a_tournament_on_now_is_looked_up_on_youtube_and_shows_what_it_finds(tmp_path):
    kept = briefing(tmp_path, GuideAssistant([]))
    kept.briefs = {
        "sc2": {
            "events": [
                {"name": "Stellar Fest 2: Lunar Cup", "start": "2026-12-11", "end": "2026-12-13", "tier": "top"},
                {"name": "Stellar Fest 2: Clasificador", "start": "2026-12-09", "end": "2026-12-10", "tier": "major"},
                {"name": "Old Cup", "start": "2026-09-01", "end": "2026-09-02", "tier": "minor"},
                {"name": "Weekly Open", "start": "2026-12-12", "end": "2026-12-12", "tier": "minor"},
            ]
        }
    }
    tournaments = Tournaments(kept)
    tournaments.listed("sc2")
    live = tournaments.on_youtube("sc2", True)
    assert [event["name"] for event in live] == ["Stellar Fest 2: Lunar Cup", "Weekly Open"]  # the biggest first
    # The qualifier, ended, has the same name to ask YouTube for: asked once, as the one on now.
    assert [event["name"] for event in tournaments.on_youtube("sc2", False)] == [
        "Stellar Fest 2: Lunar Cup",
        "Weekly Open",
    ]
    item = tournaments.tournament(live[0]["id"])
    streams = [
        {
            "platform": "youtube",
            "live": True,
            "channel": "@UrsaTVCanada",
            "name": "UrsaTV",
            "viewers": 208,
            "title": "Stellar Fest 2 - Lunar Cup Day 2",
            "language": "",
        },
        {
            "platform": "youtube",
            "live": True,
            "channel": "@comebacktv2425",
            "name": "ComeBack TV",
            "viewers": 331,
            "title": "[FR] Shin vs Solar - Stellar Fest 2",
            "language": "fr",
        },
        {
            "platform": "youtube",
            "live": True,
            "channel": "@WardiTV",
            "name": "WardiTV",
            "viewers": 900,
            "title": "WardiTV Daily",
            "language": "",
        },
    ]
    guide = [{"id": "x", "url": "https://www.twitch.tv/UrsaTV_eSports", "platform": "twitch", "name": "UrsaTV"}]
    found = tournaments.with_youtube(item, guide, streams)
    assert [row["url"] for row in found] == [
        "https://www.twitch.tv/UrsaTV_eSports",
        "https://www.youtube.com/@comebacktv2425",
        "https://www.youtube.com/@UrsaTVCanada",
    ]
    assert found[1]["language"] == "fr" and found[2]["platform"] == "youtube"
