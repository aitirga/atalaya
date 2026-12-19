"""Public results are provider-owned. Search never follows a channel or borrows somebody else's feed."""

import asyncio
import json

import pytest
from atalaya_server import content_search, kick
from atalaya_server.creators import CreatorsError
from test_creators import ANA, LEO, FakeAssistant, Sites, proposal
from test_kick import CHANNEL, LIVE, SLUG


def test_youtube_skips_upcoming_ads_and_forged_ids():
    row = {
        "videoId": "abcdefghijk",
        "ownerText": {"runs": [{"text": "El canal"}]},
        "title": {"runs": [{"text": "🔴 En directo"}]},
        "lengthText": {"simpleText": "12:00"},
    }
    live = {
        **row,
        "videoId": "98765432101",
        "badges": [{"metadataBadgeRenderer": {"style": "BADGE_STYLE_TYPE_LIVE_NOW"}}],
    }
    cards = [
        {"videoRenderer": item}
        for item in (
            row,
            row,
            live,
            {**row, "videoId": "1234567890a", "upcomingEventData": {"startTime": "0"}},
            {**row, "videoId": "../abc12345"},
        )
    ]
    section = {"itemSectionRenderer": {"contents": cards + [{"adSlotRenderer": {"videoRenderer": live}}]}}
    main = {"sectionListRenderer": {"contents": [section]}}
    page = {"contents": {"twoColumnSearchResultsRenderer": {"primaryContents": main}}}
    items = content_search.youtube_items("var ytInitialData = " + json.dumps(page))
    assert [i["live"] for i in items] == [False, True]
    assert items[0]["url"] == "https://www.youtube.com/watch?v=abcdefghijk"
    assert items[0]["duration"] == "12:00"


async def test_gemelos_checks_both_official_sources_without_ai_and_keeps_kick_on_youtube_error(monkeypatch):
    sites = Sites(assistant=FakeAssistant())
    checked = []

    async def resolve(platform, handle):
        checked.append((platform, handle))
        if platform == "youtube":
            raise TimeoutError
        data = {**CHANNEL, "livestream": LIVE}
        return kick.record_of(data, SLUG), [kick.live_of(data, SLUG)]

    async def unavailable(*_):
        raise TimeoutError

    monkeypatch.setattr(sites, "resolve", resolve)
    monkeypatch.setattr(content_search, "youtube", unavailable)
    answer = await sites.discover("el live de la Casa de los Gemelos VIP", ANA, "x")
    assert set(checked) == {("kick", SLUG), ("youtube", "@ZonaGemelosYT")}
    assert answer["failed"] == ["youtube"]
    assert answer["items"][0]["url"] == "https://kick.com/zonagemelosoficial"
    assert not sites.channels and not sites.assistant.budget.taken
    assert kick.live_of({"livestream": {}}, SLUG) is None


async def test_ai_rewrites_video_request_and_discards_invalid_sites(monkeypatch):
    assistant = FakeAssistant(
        {
            "video_query": "GothamChess blitz",
            "channels": [
                {"platform": "fake", "handle": "gothamchess"},
                {"platform": "kick", "handle": "https://[bad/"},
                {"platform": "twitch", "handle": "gothamchess"},
            ],
        }
    )
    sites = Sites(assistant=assistant)

    async def videos(_esports, query, lang):
        assert query == "GothamChess blitz" and lang == "es"
        return [{"url": "https://www.youtube.com/watch?v=abcdefghijk", "live": False}]

    monkeypatch.setattr(content_search, "youtube", videos)
    found = await sites.discover("Vídeos de partidas rápidas de GothamChess", ANA, "x")
    assert assistant.asked[0][2]["web"] == "required"
    assert len(found["proposals"]) == len(found["items"]) == 1
    assert not sites.channels


async def test_local_queries_filter_by_kind_and_viewer_and_ignore_stale_live():
    sites = Sites()
    chess = sites.follow(ANA, proposal=await proposal(sites, "twitch.tv/gothamchess"))
    sites.on_air[chess.id] = [{"id": "tw:chess", "url": chess.url, "live": True}]
    sites.uploads[chess.id] = [{"id": "tv:1", "url": "https://www.twitch.tv/videos/1", "start": 1}]
    await sites.feed(ANA)
    assert [i["id"] for i in sites.search("Gotham en directo", ANA)["items"]] == ["tw:chess"]
    assert [i["id"] for i in sites.search("vídeos de gotham", ANA)["items"]] == ["tv:1"]
    assert not sites.search("Gotham", LEO)["items"]
    sites._live[chess.id] = (0, sites.on_air[chess.id], True)  # noqa: SLF001
    assert not sites.search("directo", ANA)["items"]
    with pytest.raises(CreatorsError):
        await sites.find("https://example.com/abc", ANA)


async def test_repeat_search_reuses_only_ai_and_rechecks_live_and_viewer(monkeypatch):
    assistant = FakeAssistant({"channels": [{"platform": "twitch", "handle": "gothamchess"}]})
    sites = Sites(assistant=assistant)
    original = sites.resolve
    live = False

    async def resolve(kind, value):
        record, _ = await original(kind, value)
        return record, [{"url": "https://www.twitch.tv/gothamchess", "live": True}] if live else []

    monkeypatch.setattr(sites, "resolve", resolve)
    first = await sites.discover("Ajedrez rápido", ANA, "x")
    assert not first["items"]
    live = True
    second = await sites.discover(" ajedrez   rápido ", ANA, "x")
    assert len(assistant.asked) == len(assistant.budget.taken) == 1
    assert second["items"][0]["live"] and first["proposals"][0]["proposal"] != second["proposals"][0]["proposal"]
    await sites.discover("Ajedrez rápido", LEO, "x")
    assert len(assistant.asked) == 2


async def test_concurrent_queries_share_one_call_then_expire():
    cache = content_search.SearchCache()
    calls = 0

    async def ask():
        nonlocal calls
        calls += 1
        await asyncio.sleep(0)
        return {"name": "chess"}

    await asyncio.gather(*(cache.suggestions(("chess",), ask) for _ in range(3)))
    assert calls == 1
    cache.kept[("chess",)] = (0, {"name": "old"})
    assert await cache.suggestions(("chess",), ask) == {"name": "chess"}
    assert calls == 2
