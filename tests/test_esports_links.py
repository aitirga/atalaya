"""SC2Links is a catalogue of videos. Only connect fixtures with independent schedules."""

from unittest.mock import AsyncMock

import pytest
from atalaya_server import esports_links as links
from atalaya_server import view_sources
from atalaya_server.esports import EsportsError
from atalaya_server.esports_seasons import RETRY
from atalaya_server.tools import ToolError
from test_esports_seasons import SEASON, Calendar, install
from test_made import house

CATALOGUE = """
<a class="v2-tournament-row" href="https://www.sc2links.com/tournament/?t_id=880">
  <span class="t-date">Sep 27, 2026</span><span class="t-name">GSTL 2026</span>
</a>
<a class="v2-tournament-row" href="https://www.sc2links.com/tournament/?t_id=872">
  <span class="t-date">May 17, 2026</span><span class="t-name">GSL 2026 Season 1</span>
</a>
<a class="v2-tournament-row" href="https://wrong.example/tournament/?t_id=880">
  <span class="t-date">Sep 27, 2026</span><span class="t-name">Something else</span>
</a>
"""


def lineup():
    html = ['<h1 class="match-title">GSTL 2026</h1>']
    sides = {"H": "Hwaseung", "T": "T1 ONSYDE", "B": "Basilisk", "N": "NO GG", "S": "Shopify Rebellion"}
    for day in links.EXTRA[880]["broadcasts"]:
        stage = "Playoffs" if len(day["series"]) == 1 else "Groups"
        html.append(f'<span class="v2-round-title">{stage}</span>')
        for part in day["series"]:
            html.append(f'<a href="https://www.sc2links.com/match/?match={part["key"]}" class="v2-watch-btn">Watch</a>')
            for letter in part["teams"]:
                html.append(
                    '<span class="player-block"><span class="race-indicator">Z</span>' + sides[letter] + "</span>"
                )
    return "".join(html)


@pytest.fixture
def download(monkeypatch):
    async def get(url):
        assert url in (links.CATALOGUE, links.EVENT + "880")
        return (CATALOGUE if url == links.CATALOGUE else lineup(), "text/html", url)

    mocked = AsyncMock(side_effect=get)
    monkeypatch.setattr(view_sources, "download", mocked)
    return mocked


async def test_public_directory_as_search_and_ordinary_source(tmp_path, download):
    box, ctx = house()
    install(box, tmp_path, Calendar(1))
    found = await box.run("esports_directory", {"query": "gstl", "year": 2026}, ctx)
    assert found["events"] == [
        {"id": 880, "name": "GSTL 2026", "listed": "2026-09-27", "url": links.EVENT + "880", "supplement": True}
    ]
    assert (await box.run("esports_directory", {"year": 2025}, ctx))["events"] == []
    assert (await box.run("esports_directory", {"limit": 1}, ctx))["next"] == 1
    assert (await box.run("esports_directory", {"offset": 1}, ctx))["events"][0]["id"] == 872
    assert download.await_count == 1
    one = (await box.run("esports_directory", {"event": 880}, ctx))["events"][0]
    assert one["recordings"] == 14 and one["stages"] == {"Groups": 10, "Playoffs": 4}
    for params in (
        {"event": "https://elsewhere.test"},
        {"event": True},
        {"offset": -1},
        {"limit": 51},
        {"year": "2026"},
    ):
        with pytest.raises(ToolError):
            await box.run("esports_directory", params, ctx)
    assert download.await_count == 2
    data = (await box.run("source_discover", {"url": links.CATALOGUE}, ctx))["candidates"][0]
    assert data["format"] == "sc2links" and data["count"] == 2
    saved = (await box.run("source_add", {"url": links.CATALOGUE, "title": "SC2Links"}, ctx))["source"]
    assert saved["format"] == "sc2links"
    assert (await box.run("source_read", {"id": saved["id"], "query": "GSTL"}, ctx))["total"] == 1
    assert (await box.run("source_add", {"url": links.CATALOGUE, "title": "SC2Links", "format": "sc2links"}, ctx))[
        "source"
    ]["id"] == saved["id"]


async def test_combine_providers_and_do_not_infer_game_order_or_spoil_results(tmp_path, download):
    box, ctx = house()
    home = install(box, tmp_path, Calendar(1))
    home.seasons.include_supplements = True

    async def check(keys, failed):
        return {
            (platform, video): {
                "id": video,
                "platform": platform,
                "title": "2026 GSTL round",
                "seconds": 19000,
                "handle": "@SOOPesports_EN",
                "channel": "SOOP",
                "streamed": False,
            }
            for platform, video in keys
        }

    home.check_videos = check
    start = await box.run("esports_import", {**SEASON, "scope": "directory"}, ctx)
    assert start["season"]["pending"] == 1 and not home.briefing.pandascore.calls
    await home.seasons.worker
    status = await box.run("esports_season", SEASON, ctx)
    assert status["games"] == status["games_by_round"] == 124
    assert not status["individual_games"] and status["directory"] == 1
    assert status["played"] == status["team_series"] == status["watchable"] == 14 and status["sessions"] == 9
    event = status["championships"][0]
    assert event["provider"] == "SC2Links"
    hidden = await box.run("esports_tournament", {"id": event["id"]}, ctx)
    assert len(hidden["days"]) == 9 and set(hidden["sources"]) >= {
        links.EXTRA[880]["calendar"],
        links.EXTRA[880]["statistics"],
    }
    assert hidden["matches"][0]["date"] == "2026-08-18"
    assert hidden["matches"][1]["recordings"][0]["at"] == 9090
    assert all("rounds" not in m and "score" not in m for m in hidden["matches"])
    assert "a" not in hidden["matches"][-1]
    home.briefing.spoilers = True
    shown = await box.run("esports_tournament", {"id": event["id"]}, ctx)
    assert sum(r["games"] for m in shown["matches"] for r in m["rounds"]) == 124
    assert not any(m["maps"] for m in shown["matches"])
    assert not any(m.get("start") for m in home.view(event["id"])["matches"])
    with pytest.raises(ToolError):
        await box.run("esports_match", {"id": event["id"], "match": shown["matches"][0]["id"], "map": 1}, ctx)
    assert (await box.run("esports_import", SEASON, ctx))["view"]["id"] == start["view"]["id"]
    await home.seasons.worker
    assert (await box.run("esports_season", SEASON, ctx))["total"] == 2 and download.await_count == 1
    home.briefing.clock.now += RETRY + 1
    download.side_effect = TimeoutError
    await box.run("esports_import", {**SEASON, "scope": "directory", "refresh": True}, ctx)
    await home.seasons.worker
    kept = await box.run("esports_season", SEASON, ctx)
    assert kept["games_by_round"] == 124 and kept["failed"] == 1
    assert home.briefing.pandascore.calls == [1]


def test_facing_the_other_way_flips_both_rounds_and_match():
    series = {"rounds": [[2, 3], [1, 3]], "teams": "SN"}
    assert links._rounds(series, "Shopify Rebellion", "NO GG")["score"] == "0-2"
    flipped = links._rounds(series, "NO GG", "Shopify Rebellion")
    assert flipped["score"] == "2-0" and flipped["rounds"][0]["score"] == "3-2"
    with pytest.raises(EsportsError):
        links._rounds(series, "Shopify Rebellion", "Basilisk")
