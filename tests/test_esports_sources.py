"""Where a game's championships can be watched: what the AI and YouTube say, checked, kept and used."""

import asyncio

import pytest
from atalaya_server import esports_catalog as catalog
from atalaya_server import esports_sources as sources
from atalaya_server.esports import GAMES, DemoEsports, EsportsError
from test_assistant import origin
from test_esports import briefing
from test_esports import world as sources_world
from test_esports_tournaments import GuideAssistant

world = sources_world
ID = "UCidjrp1fZd8TehYD2eYYPv"


def channel(handle, last="g", **more):
    return {"handle": handle, "id": ID + last, "label": handle[1:], "role": "archive", "language": "es", **more}


def test_only_what_has_the_right_shape_is_kept():
    found = sources.clean(
        {
            "youtube": [
                channel("@LVPward"),
                channel("bad handle"),
                {"handle": "@x"},
                "@y",
                channel("@other", role="boss"),
            ],
            "twitch": [{"login": "lvpes", "language": "ES-es"}, {"login": "no such/login"}],
            "twitch_id": "abc",
            "sites": ["liquipedia.net", 3],
            "championships": "Worlds",
        }
    )
    assert [(row["handle"], row["role"]) for row in found["youtube"]] == [
        ("@LVPward", "archive"),
        ("@other", "archive"),
    ]
    assert found["twitch"] == [{"login": "lvpes", "role": "caster", "language": "es"}]
    assert (found["twitch_id"], found["sites"], found["championships"]) == ("", ["liquipedia.net"], [])
    assert sources.clean(None)["youtube"] == []


def test_what_was_known_stays_and_each_channel_is_once():
    before = {"youtube": [channel("@LVPward", label="LVP")], "championships": ["Worlds"]}
    found = sources.merged(before, {"youtube": [channel("@lvpward"), channel("@New", "a")], "championships": ["LEC"]})
    assert [row["label"] for row in found["youtube"]] == ["LVP", "New"]
    assert found["championships"] == ["Worlds", "LEC"]


def test_the_game_is_watched_where_its_sources_say():
    game = sources.with_sources(
        GAMES["sc2"],
        {
            "youtube": [channel("@Organizer", role="organizer"), channel("@Caster", "a", role="caster")],
            "twitch": [{"login": "neworganizer", "role": "organizer", "language": "en"}],
        },
    )
    assert "@Organizer" in game.youtube and "@Caster" not in game.youtube  # a caster is not on air for the game
    assert ("@Caster", "es") in game.library and "neworganizer" in game.broadcasters
    assert set(GAMES["sc2"].library) <= set(game.library) and GAMES["sc2"].twitch_id == game.twitch_id


class Tube(DemoEsports):
    def __init__(self, rows):
        super().__init__()
        self.rows = rows

    async def youtube_archive(self, query, handle=""):
        return self.rows


def video(n, handle, title, name=""):
    return {"id": f"yt:{handle}{n}", "channel": handle, "name": name or handle[1:], "title": title}


async def test_youtube_itself_says_who_keeps_whole_championships(tmp_path):
    rows = [video(n, "@Vods", f"StarCraft II GSL Code S 2025 Day {n} full broadcast") for n in range(4)]
    rows += [video(n, "@ESLCS", f"ESL Counter-Strike Masters 2025 Day {n}") for n in range(4)]
    rows += [video(n, "@BestOf", f"StarCraft II GSL Code S 2025 Day {n}", "SC2 Highlights") for n in range(4)]
    rows += [video(1, "@Once", "StarCraft II GSL Code S 2025 Day 1")]
    kept = briefing(tmp_path, esports=Tube(rows))
    found = await sources.witnesses(kept.esports, "sc2", GAMES["sc2"], ["GSL"], sources.datetime(2026, 12, 12))
    assert [(row["handle"], row["n"], row["language"]) for row in found] == [("@Vods", 4, "en")]


async def site(_esports, handle):
    if handle == "@Broken":
        raise EsportsError("unavailable")
    known = {"@Vods": "a", "@Spanish": "b", "@Known": "c"}
    if handle in known:
        return {"youtube": handle, "channel_id": ID + known[handle], "label": handle[1:]}
    return {"twitch": handle, "label": handle} if handle == "caster_es" else None


SAID = {
    "channels": [
        {"platform": "youtube", "handle": "https://www.youtube.com/@Spanish", "role": "organizer", "language": "es"},
        {"platform": "youtube", "handle": "@Invented", "role": "official", "language": "en"},
        {"platform": "youtube", "handle": "@Broken", "role": "archive", "language": "en"},
        {"platform": "twitch", "handle": "caster_es", "role": "caster", "language": "es"},
    ],
    "sites": ["liquipedia.net/starcraft2"],
    "championships": ["GSL"],
}


async def test_a_thorough_look_adds_only_channels_that_exist_and_is_kept(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "verify", site)
    rows = [video(n, "@Vods", f"StarCraft II GSL Code S 2025 Day {n}") for n in range(4)]
    kept = briefing(tmp_path, GuideAssistant([SAID]), esports=Tube(rows))
    found = await kept.find_sources("sc2", "here")
    names = [row.get("handle") or row.get("login") for row in found["added"]]
    assert names == ["@Spanish", "@Vods", "caster_es"] and len(kept.assistant.budget.taken) == 1
    assert ("@Spanish", "es") in kept.catalog["sc2"].library
    again = briefing(tmp_path, esports=DemoEsports())
    assert ("@Vods", "en") in again.catalog["sc2"].library  # after a restart too


async def test_without_the_ai_youtube_is_enough_and_one_look_at_a_time(tmp_path, monkeypatch):
    monkeypatch.setattr(catalog, "verify", site)
    rows = [video(n, "@Vods", f"StarCraft II GSL Code S 2025 Day {n}") for n in range(4)]
    kept = briefing(tmp_path, GuideAssistant([RuntimeError("no web")]), esports=Tube(rows))
    both = await asyncio.gather(
        kept.find_sources("sc2", "here"), kept.find_sources("sc2", "here"), return_exceptions=True
    )
    assert [row["handle"] for row in both[0]["added"]] == ["@Vods"] and str(both[1]) == "busy"
    with pytest.raises(EsportsError, match="unknown_game"):
        await kept.find_sources("tetris", "here")


async def test_the_page_asks_for_more_sources(world, monkeypatch):
    client, kept = world
    path, header = "/api/esports/sources", origin(client)
    assert (await client.post(path, json={"game": "lol"}, headers={"Origin": "https://evil.example"})).status == 403
    assert (await client.post(path, json={"game": "tetris"}, headers=header)).status == 400

    async def look(key, _address):
        return {"added": [channel("@Vods")]}

    monkeypatch.setattr(kept, "find_sources", look)
    got = await (await client.post(path, json={"game": "lol"}, headers=header)).json()
    assert got["ok"] and got["added"][0]["handle"] == "@Vods"
    lol = next(row for row in got["all_games"] if row["key"] == "lol")
    assert {"handle": "@LESESPORTS", "language": "es"} in lol["library"]
