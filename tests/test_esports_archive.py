"""Championships of any year: their official editions, the broadcasts found of each day, the moment each match
begins inside them, and going on where one was left."""

import asyncio
from datetime import date, datetime

import pytest
from atalaya_server import esports_archive as archive
from atalaya_server import pandascore
from atalaya_server.esports import SLIPS_TO_REST, DemoEsports, Esports, EsportsError, data_seen, youtube_data
from atalaya_server.esports_tournaments import Tournaments, tournament_id
from test_esports import MADRID, briefing
from test_esports_tournaments import GuideAssistant

LEAGUES = [
    {
        "id": 297,
        "name": "Worlds",
        "slug": "league-of-legends-world-championship",
        "series": [
            {
                "id": 20,
                "full_name": "2023",
                "begin_at": "2023-10-10T07:00:00Z",
                "end_at": "2023-11-19T12:00:00Z",
            },
            {
                "id": 19,
                "full_name": "2022",
                "begin_at": "2022-09-29T20:00:00Z",
                "end_at": "2022-11-06T05:00:00Z",
            },
            {"id": 18, "full_name": "2021", "begin_at": None, "end_at": None},
        ],
    },
    {
        "id": 4197,
        "name": "LEC",
        "slug": "league-of-legends-lec",
        "series": [
            {
                "id": 31,
                "full_name": "Summer 2024",
                "begin_at": "2024-06-08T15:00:00Z",
                "end_at": "2024-08-18T20:00:00Z",
            },
            {
                "id": 30,
                "full_name": "Spring 2024",
                "begin_at": "2024-03-09T15:00:00Z",
                "end_at": "2024-04-14T20:00:00Z",
            },
        ],
    },
]


def side(number, acronym, name):
    return {"opponent": {"id": number, "acronym": acronym, "name": name, "image_url": None}}


T1, GEN, BLG, JDG = (
    side(1, "T1", "T1"),
    side(2, "GEN", "Gen.G"),
    side(3, "BLG", "Bilibili Gaming"),
    side(4, "JDG", "JDG Intel Esports Club"),
)


def raw(number, begin, a, b, *, stage="Swiss Stage", name="", games=(), **more):
    return {
        "id": number,
        "name": name or f"{a['opponent']['acronym']} vs {b['opponent']['acronym']}",
        "status": "finished",
        "begin_at": begin,
        "end_at": None,
        "opponents": [a, b],
        "results": [{"team_id": a["opponent"]["id"], "score": 2}, {"team_id": b["opponent"]["id"], "score": 1}],
        "winner_id": a["opponent"]["id"],
        "match_type": "best_of",
        "number_of_games": 3,
        "tournament": {"name": stage},
        "games": [{"position": n, "begin_at": at} for n, at in enumerate(games, 1)],
        "streams_list": [],
        **more,
    }


PLAYED = [
    raw(1, "2023-10-19T05:00:00Z", T1, GEN, games=("2023-10-19T05:10:00Z",)),
    raw(2, "2023-10-19T08:00:00Z", BLG, JDG),
    raw(3, "2023-10-20T05:00:00Z", GEN, BLG),
    raw(4, "2023-11-19T08:00:00Z", T1, BLG, stage="Playoffs", name="Grand final: T1 vs BLG"),
]
MATCHES = [pandascore.edition_match(one) for one in PLAYED]


def at(text):
    return int(datetime.fromisoformat(text).timestamp())


# -- names --------------------------------------------------------------------------------------------


def test_a_championship_is_the_same_one_by_any_of_its_names():
    assert archive.group_of("lol", "Mundial 2023") == archive.group_of("lol", "World Championship")
    assert archive.group_of("lol", "LEC") is None
    assert archive.core("XIII Sunway Sitges Open 2026") == "sunway sitges"
    assert archive.names_of("lol", {"name": "Worlds 2023"})[:2] == ["Worlds", "Mundial"]


def test_a_title_says_which_broadcast_it_is_and_never_how_it_went():
    assert archive.label_of("MUNDIAL 2023 | FASE SUIZA DÍA 3 | T1 GANA") == ["Swiss stage", "Day 3"]
    assert archive.label_of("Worlds Quarterfinals: T1 eliminates LNG 3-0") == ["Quarterfinals"]
    assert archive.label_of("GSL Round of 16 Group B") == ["Group B", "Round of 16"]
    assert archive.spoken_in("Mundial de ajedrez · Ronda 4 en directo") == "es"
    assert archive.spoken_in("[ENG] GSL Code S") == "en"
    assert archive.spoken_in("월드 챔피언십 결승") == "ko"


def test_a_video_of_another_game_is_not_of_this_one():
    assert archive.of_game("sc2", None, "ESL Counter-Strike Masters") is False
    assert archive.of_game("sc2", None, "GSL Code S StarCraft II") is True
    assert archive.of_game("sc2", None, "Finals day 2") is None


# -- editions -----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("query", "found"),
    [
        ("Worlds 2023", ["Worlds 2023"]),
        ("el mundial de 2022", ["Worlds 2022"]),
        ("worlds", ["Worlds 2023", "Worlds 2022"]),
        ("LEC verano 2024", ["LEC Summer 2024"]),
        ("lec 2024", ["LEC Summer 2024", "LEC Spring 2024"]),
        ("worlds 1999", []),
        ("", []),
    ],
)
def test_past_editions_are_found_as_a_person_says_them(query, found):
    assert [one["name"] for one in archive.search_editions("lol", LEAGUES, query)] == found


def test_only_a_year_gives_that_years_biggest():
    found = archive.search_editions("lol", LEAGUES, "2024", {31: "major"})
    assert [one["name"] for one in found] == ["LEC Summer 2024"]


def test_a_tournament_of_the_list_is_matched_to_its_official_edition():
    item = {"name": "Mundial 2023", "start": "2023-10-10", "end": "2023-11-19"}
    assert archive.edition_for("lol", item, LEAGUES)["official"] == {"league": 297, "serie": 20, "name": "Worlds"}
    assert archive.edition_for("lol", {**item, "start": "2024-10-10", "end": "2024-11-19"}, LEAGUES) is None
    assert [one["official"]["serie"] for one in archive.editions_of(297, LEAGUES)] == [20, 19]


def test_an_official_match_says_when_it_and_its_games_began():
    first, *_rest, final = MATCHES
    assert first["begin"] == at("2023-10-19T05:00:00+00:00") and first["games"] == [at("2023-10-19T05:10:00+00:00")]
    assert (first["score"], first["winner"], first["spoiler"], first["format"]) == ("2-1", "a", False, "Bo3")
    assert final["round"] == "Grand final" and final["spoiler"]  # who plays it says who won before
    assert pandascore.edition_match(raw(9, "2023-10-19T05:00:00Z", T1, GEN, status="canceled")) is None
    assert pandascore.edition_match({**PLAYED[0], "begin_at": None}) is None


# -- days and moments -----------------------------------------------------------------------------------


def broadcast(**more):
    start = at("2023-10-19T04:30:00+00:00")
    return {
        "id": "yt:aaaaaaaaaaa",
        "date": "2023-10-19",
        "start": start,
        "end": start + 6 * 3600,
        "seconds": 6 * 3600,
        "chapters": [],
        "clock": True,
        **more,
    }


def test_the_clock_says_where_each_match_begins_in_the_video():
    days = archive.dated(MATCHES, MADRID)
    found = archive.with_moments(broadcast(), days)
    assert [(one["at"], one["a"], one["b"]) for one in found] == [
        (1800 - archive.LEAD_SECONDS, "T1", "GEN"),
        (3 * 3600 + 1800 - archive.LEAD_SECONDS, "BLG", "JDG"),
    ]
    assert found[0]["games"] == [2400 - archive.LEAD_SECONDS] and found[0]["exact"]


def test_a_cut_video_never_invents_a_moment():
    cut = broadcast(seconds=5 * 3600)
    assert archive.trimmed(cut) and not archive.trimmed(broadcast())
    assert archive.with_moments({**cut, "clock": False}, archive.dated(MATCHES, MADRID)) == []


def test_its_own_chapters_are_tied_to_the_matches_of_that_day():
    told = [
        {"at": 0, "title": "Intro", "a": None, "b": None},
        {"at": 1700, "title": "T1 vs Gen.G", "a": "T1", "b": "Gen.G"},
    ]
    found = archive.with_moments(broadcast(chapters=told), archive.dated(MATCHES, MADRID))
    assert [(one["at"], one["match"]) for one in found][0] == (1700, "ps1")  # and the intro only clutters
    assert [one["match"] for one in found] == ["ps1", "ps2"]


def test_a_night_past_midnight_is_one_day():
    late = [
        {**MATCHES[0], "begin": at("2023-10-19T21:00:00+02:00")},
        {**MATCHES[1], "begin": at("2023-10-20T00:30:00+02:00")},
        {**MATCHES[2], "begin": at("2023-10-20T18:00:00+02:00")},
    ]
    assert [one["date"] for one in archive.dated(late, MADRID)] == ["2023-10-19", "2023-10-19", "2023-10-20"]


def test_the_championship_day_by_day():
    matches = archive.dated(MATCHES, MADRID)
    days = archive.days_of([broadcast()], matches, "2023-10-20", start="2023-10-10", end="2023-11-19")
    assert [(day["n"], day["date"], day["state"], day["stages"]) for day in days] == [
        (1, "2023-10-19", "past", ["Swiss Stage"]),
        (2, "2023-10-20", "today", ["Swiss Stage"]),
        (3, "2023-11-19", "soon", ["Playoffs"]),
    ]
    assert days[0]["sessions"] == ["yt:aaaaaaaaaaa"] and days[0]["matches"] == ["ps1", "ps2"]
    waiting = archive.days_of([], matches, "2023-11-01", start="2023-10-10", end="2023-11-19")
    assert "2023-11-01" in [day["date"] for day in waiting]  # today is on the line before anything is known of it


def test_each_day_keeps_the_houses_languages_and_the_organisers_first():
    rows = [
        {**broadcast(), "id": f"yt:{n}", "language": code, "official": official, "views": views}
        for n, (code, official, views) in enumerate(
            [("ko", True, 900000), ("en", False, 100), ("es", True, 5000), ("en", True, 5000), ("", False, 10)]
        )
    ]
    kept = archive.chosen(rows, archive.dated(MATCHES, MADRID))
    assert [one["id"] for one in kept] == ["yt:2", "yt:3", "yt:1"]


# -- looking for the broadcasts --------------------------------------------------------------------------


class Panda:
    """The official feed, with one league's editions."""

    def __init__(self):
        self.asked = []

    async def leagues(self, _slug):
        return LEAGUES

    async def edition_matches(self, _slug, serie):
        self.asked.append(serie)
        return [{**one, "prev": [["ps1", "winner"]] if one["id"] == "ps4" else []} for one in MATCHES]

    async def tiers(self, _slug, series):
        return dict.fromkeys(series, "top")

    async def of_year(self, _slug, _year):
        return {}

    async def close(self):
        pass


SWISS = "Mundial 2023 | Fase suiza día 1"
FOUND = {  # what YouTube finds: id -> (title, channel, start, seconds, streamed)
    "aaaaaaaaaaa": (SWISS, "@LVPward", "2023-10-19T04:30:00+00:00", 6 * 3600, True),
    "bbbbbbbbbbb": ("Worlds 2023 Swiss Day 1", "@lolesports", "2023-10-19T04:00:00+00:00", 7 * 3600, True),
    "ccccccccccc": ("Worlds 2022 Swiss Day 1", "@lolesports", "2023-10-19T04:00:00+00:00", 7 * 3600, True),
    "ddddddddddd": ("T1 vs BLG Worlds 2023 full series", "@lolesports", "2023-11-20T12:00:00+00:00", 3 * 3600, False),
    "eeeeeeeeeee": ("CS2 Major 2023 Day 1", "@other", "2023-10-19T04:00:00+00:00", 7 * 3600, True),
}


class Sites(DemoEsports):
    def __init__(self):
        super().__init__()
        self.searched = []

    async def youtube_archive(self, query, handle=""):
        self.searched.append((query, handle))
        return [
            {
                "id": f"yt:{key}",
                "title": title,
                "channel": channel,
                "name": channel,
                "start": at(start),
                "seconds": seconds,
                "views": 1000,
                "streamed": streamed,
                "about": 86400,
                "url": f"https://www.youtube.com/watch?v={key}",
            }
            for key, (title, channel, start, seconds, streamed) in FOUND.items()
        ]


async def said_by_the_site(wanted, failed=None):
    found = {}
    for platform, video in wanted:
        title, channel, start, seconds, streamed = FOUND[video]
        begin = at(start)
        found[(platform, video)] = {
            "platform": platform,
            "id": video,
            "title": title,
            "channel": channel,
            "handle": channel,
            "start": begin,
            "end": begin + seconds,
            "seconds": seconds,
            "streamed": streamed,
            "live": False,
            "views": 1000,
            "chapters": [],
            "thumb": "",
        }
    return found


@pytest.fixture
def house(tmp_path):
    kept = briefing(tmp_path, GuideAssistant([]), esports=Sites())
    kept.pandascore = Panda()
    kept.esports.catalog = kept.catalog
    tournaments = Tournaments(kept)
    tournaments.archive.check = said_by_the_site
    return tournaments


async def looked(tournaments, key):
    tournaments.look(key)
    await asyncio.gather(*tournaments.archive.running.values())
    await asyncio.sleep(0)
    return tournaments.view(key)


async def test_a_past_championship_is_found_without_the_ai_and_its_days_can_be_watched(house):
    found = await house.find("lol", query="Worlds 2023")
    key = tournament_id("lol", "Worlds 2023")
    assert found["official"] and found["hits"] == [key]
    assert not house.briefing.assistant.asked and not house.briefing.assistant.budget.taken
    guide = await looked(house, key)
    assert [day["date"] for day in guide["days"]] == ["2023-10-19", "2023-10-20", "2023-11-19"]
    # The day's broadcasts are the ones of this edition; the final has its own video, uploaded the day after.
    assert {one["id"] for one in guide["sessions"]} == {"yt:aaaaaaaaaaa", "yt:bbbbbbbbbbb"}
    assert {one["language"] for one in guide["sessions"]} == {"es", "en"}
    final = next(one for one in guide["matches"] if one["id"] == "ps4")
    assert [vod["url"] for vod in final["vods"]] == ["https://www.youtube.com/watch?v=ddddddddddd"]
    first = next(one for one in guide["matches"] if one["id"] == "ps1")
    assert {(row["session"], row["at"]) for row in first["in"]} == {
        ("yt:aaaaaaaaaaa", 1800 - archive.LEAD_SECONDS),
        ("yt:bbbbbbbbbbb", 3600 - archive.LEAD_SECONDS),
    }
    assert "GANA" not in str(guide["sessions"]) and all(one["title"] == "" for one in guide["sessions"])


async def test_its_other_editions_are_one_tap_away(house):
    await house.find("lol", query="Worlds 2023")
    key = tournament_id("lol", "Worlds 2023")
    await looked(house, key)
    others = house.view(key)["editions"]
    assert [(one["name"], one["serie"]) for one in others] == [("Worlds 2022", 19)]
    opened = await house.open_edition("lol", 19)
    assert house.tournament(opened)["name"] == "Worlds 2022"
    with pytest.raises(EsportsError, match="not_found"):
        await house.open_edition("lol", 999)


async def test_what_was_found_is_kept_and_not_asked_again(house):
    await house.find("lol", query="Worlds 2023")
    key = tournament_id("lol", "Worlds 2023")
    await looked(house, key)
    asked = len(house.briefing.esports.searched)
    house.look(key)
    assert not house.archive.running and len(house.briefing.esports.searched) == asked  # one of long ago: once
    again = Tournaments(house.briefing)
    assert len(again.view(key)["sessions"]) == 2


async def test_one_kept_before_its_bracket_was_asked_for_gets_it_without_searching_again(house):
    await house.find("lol", query="Worlds 2023")
    key = tournament_id("lol", "Worlds 2023")
    await looked(house, key)
    kept = house.archive.kept[key]
    kept["matches"] = [{k: v for k, v in match.items() if k != "prev"} for match in kept["matches"]]
    searched = len(house.briefing.esports.searched)
    house._together.clear()  # as after a restart: the page is first put together without the bracket
    assert not any(match["prev"] for match in house.view(key)["matches"])
    house.look(key)
    assert house.view(key)["searching"]  # and asked for again while the bracket is on its way
    guide = await looked(house, key)
    final = next(one for one in guide["matches"] if one["id"] == "ps4")
    assert final["prev"] == [["ps1", "winner"]] and len(guide["sessions"]) == 2
    assert len(house.briefing.esports.searched) == searched
    house.look(key)
    assert not house.archive.running


async def test_a_search_youtube_cuts_short_is_made_again_later(house, monkeypatch):
    sites = house.briefing.esports
    whole = Sites.youtube_archive

    async def refused(_query, _handle=""):
        raise EsportsError("YouTube's search page had no data")

    monkeypatch.setattr(sites, "youtube_archive", refused)
    monkeypatch.setattr(sites, "youtube_rests", lambda: True)
    await house.find("lol", query="Worlds 2023")
    key = tournament_id("lol", "Worlds 2023")
    assert not (await looked(house, key))["sessions"]
    house.look(key, fresh=True)
    assert not house.archive.running  # not at once, not even when asked
    house.briefing.clock.now += archive.CUT_SECONDS
    monkeypatch.setattr(sites, "youtube_archive", lambda query, handle="": whole(sites, query, handle))
    assert len((await looked(house, key))["sessions"]) == 2 and "again" not in house.archive.kept[key]


async def test_championships_take_turns(house, monkeypatch):
    now = most = 0

    async def slow(_query, _handle=""):
        nonlocal now, most
        now += 1
        most = max(most, now)
        await asyncio.sleep(0)
        now -= 1
        return []

    monkeypatch.setattr(house.briefing.esports, "youtube_archive", slow)
    await house.find("lol", query="worlds")
    for name in ("Worlds 2023", "Worlds 2022"):
        house.look(tournament_id("lol", name))
    assert len(house.archive.running) == 2  # both are on their way for the page
    await asyncio.gather(*house.archive.running.values())
    assert 0 < most <= 5


async def test_the_searches_stop_when_youtube_stops_answering(monkeypatch):
    sites = Esports()
    asked = []

    async def empty(mark, _query, _handle):
        asked.append(mark)
        raise EsportsError("YouTube's search page had no data")

    monkeypatch.setattr(sites, "_ask_archive", empty)
    for n in range(SLIPS_TO_REST + 4):
        with pytest.raises(EsportsError):
            await sites.youtube_archive(f"worlds {n}")
    assert len(asked) == SLIPS_TO_REST and sites.youtube_rests()
    monkeypatch.setattr(sites, "_rest_until", 0.0)
    with pytest.raises(EsportsError, match="no data"):
        await sites.youtube_archive("worlds")
    await sites.close()


async def test_the_one_on_the_tv_says_its_day_and_the_ones_beside_it(house, monkeypatch):
    monkeypatch.setitem(
        FOUND,
        "fffffffffff",
        ("Mundial 2023 | Fase suiza día 2", "@LVPward", "2023-10-20T04:30:00+00:00", 5 * 3600, True),
    )
    await house.find("lol", query="Worlds 2023")
    key = tournament_id("lol", "Worlds 2023")
    await looked(house, key)
    playing = house.playing("https://www.youtube.com/watch?v=aaaaaaaaaaa&t=60")
    assert (playing["day"], playing["days"], playing["before"]) == (1, 3, None)
    assert playing["after"]["id"] == "yt:fffffffffff" and playing["after"]["n"] == 2
    assert {one["id"] for one in playing["sessions"]} == {"yt:aaaaaaaaaaa", "yt:bbbbbbbbbbb"}

    now = house.clock()
    progress = {"yt:aaaaaaaaaaa": {"at": 13000, "length": 21600, "done": False, "when": now - 60}}
    [left] = house.left(progress)
    assert left["tournament"]["name"] == "Worlds 2023" and (left["n"], left["at"]) == (1, 13000)
    assert (left["match"]["a"], left["match"]["b"]) == ("BLG", "JDG")
    progress["yt:aaaaaaaaaaa"]["done"] = True
    assert house.left(progress)[0]["after"]["id"] == "yt:fffffffffff"  # seen to the end: the next day
    progress["yt:aaaaaaaaaaa"]["when"] = now - 400 * 86400
    assert house.left(progress) == [] and house.left({}, "chess") == []


async def test_what_is_on_now_is_looked_for_ahead_the_biggest_first(house):
    kept = house.briefing
    kept.set_prefs({"games": ["lol"]})
    today = datetime.fromtimestamp(kept.clock(), MADRID).date()
    house._take(  # noqa: SLF001
        "lol",
        [
            {"name": "Copa pequeña", "start": today.isoformat(), "end": today.isoformat(), "tier": "minor"},
            {"name": "KeSPA Cup", "start": today.isoformat(), "end": today.isoformat(), "tier": "major"},
            {"name": "Demacia Cup", "start": "2026-10-01", "end": "2026-10-09", "tier": "top"},
        ],
    )
    assert house.look_ahead() == tournament_id("lol", "KeSPA Cup")
    assert house.look_ahead() is None  # one at a time
    await asyncio.gather(*house.archive.running.values())
    await asyncio.sleep(0)
    assert house.look_ahead() is None  # it was just done


async def test_a_game_just_followed_has_its_championships_looked_for(house, monkeypatch):
    seen = []

    async def find(game, address):
        seen.append((game, address))
        raise EsportsError("busy")

    monkeypatch.setattr(house, "find", find)
    house.new_game("cs2", "here")
    await asyncio.gather(*house._settling)  # noqa: SLF001
    assert seen == [("cs2", "here")]
    house.found["cs2"] = house.clock()
    house.new_game("cs2", "here")
    assert not house._settling  # noqa: SLF001 - searched days ago: nothing is spent


def test_how_often_a_tournament_is_looked_for(house):
    now = house.clock()
    item = {"id": "x", "start": "2026-12-01", "end": "2026-12-10"}
    due = house.archive.due
    assert due(item, date(2026, 12, 5), now) and not due(item, date(2026, 11, 5), now)
    house.archive.kept["x"] = {"at": now - 2 * 3600}
    assert due(item, date(2026, 12, 5), now)  # on now: every hour
    assert not due(item, date(2026, 12, 12), now) and not due(item, date(2027, 6, 1), now)


# -- YouTube's page ----------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "script",
    [
        'var ytInitialData = {"contents": {"title": "Final «T1» ❤️ it\'s"}};',
        'window["ytInitialData"] = {"contents": {"title": "Final «T1» ❤️ it\'s"}};',
        r"var ytInitialData = '\x7b\x22contents\x22: \x7b\x22title\x22: \x22Final «T1» \u2764\ufe0f it\'s\x22\x7d\x7d';"
        "window['ytInitialData'] = JSON.parse(window['ytInitialData']);",
    ],
)
def test_youtubes_data_is_read_however_it_is_written(script):
    page = f"<html><script>{script}</script><script>a.ytInitialData,b</script></html>"
    assert youtube_data(page) == {"contents": {"title": "Final «T1» ❤️ it's"}}


def test_a_page_without_data_says_what_it_has_instead():
    page = "<title>Before you continue</title><script>ytInitialData = 'not json'</script>"
    assert youtube_data(page) is None and youtube_data("<html></html>") is None
    assert "Before you continue" in data_seen(page) and "not json" in data_seen(page)
