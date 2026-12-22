"""Public results are provider-owned. Search never follows a channel or borrows somebody else's feed."""

import asyncio
import json
from datetime import datetime

import pytest
from atalaya_server import content_search, kick
from atalaya_server.creators import CreatorsError
from atalaya_server.esports import GAMES, Esports
from test_creators import ANA, LEO, FakeAssistant, Sites, proposal
from test_esports import MADRID, Clock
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
            "searches": [{"text": "GothamChess blitz", "live": False}, {"text": "https://evil.example", "live": True}],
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
    assert len(assistant.asked) == 1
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


# -- what a request means ------------------------------------------------------------------------------


def video(n, title="Partida", **more):
    url = f"https://www.youtube.com/watch?v={n:011d}"
    return {"id": f"yt:{n}", "url": url, "title": title, "name": "Canal", "platform": "youtube", "live": False, **more}


def test_a_day_is_read_apart_from_what_is_asked():
    now = datetime(2026, 12, 22, 15, 0, tzinfo=MADRID)  # a Tuesday

    def day(query, when=now):
        rest, span = content_search.day_of(query, when)
        return rest, span and tuple(datetime.fromtimestamp(at, MADRID).strftime("%d %H") for at in span)

    assert day("ajedrez hoy") == ("ajedrez", ("22 00", "23 00"))
    assert day("¿LoL mañana?") == ("lol", ("23 00", "24 00"))
    assert day("esta noche") == ("", ("22 19", "23 06"))
    assert day("LoL este fin de semana") == ("lol", ("26 00", "28 00"))
    sunday = datetime(2026, 12, 27, 15, 0, tzinfo=MADRID)
    assert day("lol finde", sunday) == ("lol", ("26 00", "28 00"))  # the one it is
    assert day("Hoyos y golf") == ("Hoyos y golf", None)


@pytest.mark.parametrize(
    ("said", "word", "same"),
    [
        ("carlsem", "carlsen", True),
        ("worlsd", "worlds", True),
        ("carlen", "carlsen", True),
        ("carlssen", "carlsen", True),
        ("carl", "carlsen", True),
        ("lck", "lec", False),  # three letters are another league, not a slip
        ("nakamura", "naroditsky", False),
        ("clem", "cloe", False),
    ],
)
def test_one_slip_is_forgiven_in_a_long_word(said, word, same):
    assert content_search.near(said, word) is same


def test_what_the_model_reads_is_cut_by_whole_entries_and_searches_take_turns():
    said = {"now": "hoy", "found": [{"title": "x" * 50}] * 40}
    text = content_search.fitted(said, ("found",), 600)
    assert len(text) <= 600 and 0 < len(json.loads(text)["found"]) < 40
    first, second = [video(1), video(2)], [video(2), video(3)]
    assert [one["id"] for one in content_search.interleaved([first, second], 9)] == ["yt:1", "yt:2", "yt:3"]


class Reader(FakeAssistant):
    """Answers the request first and the sorting after, each time it is asked."""

    def __init__(self, request, picks, fail=False):
        super().__init__(request)
        self.picks, self.fail = picks, fail

    async def structured(self, instructions, text, schema, **options):
        answer = await super().structured(instructions, text, schema, **options)
        if "picks" not in schema["properties"]:
            return answer
        if self.fail:
            raise RuntimeError("OpenAI is down")
        return {"picks": self.picks}


REQUEST = {
    "answer": "El Mundial de rápidas empieza el sábado 26 a las 12:00.",
    "searches": [{"text": "mundial rápidas ajedrez", "live": True}, {"text": "World Rapid 2026", "live": False}],
    "channels": [],
    "follow_ups": ["Resúmenes del Mundial", "el mundial de rápidas", "Resúmenes del Mundial"],
}


def searched(monkeypatch):
    asked = []

    async def videos(_esports, query, _lang, live=False):
        asked.append((query, live))
        if live:
            return [video(9, "Rápidas en directo", live=True)]
        return [video(1, "Dibujos de ajedrez"), video(2, "Ronda 1 completa"), video(3, "Carlsen campeón")]

    monkeypatch.setattr(content_search, "youtube", videos)
    return asked


async def test_the_ai_answers_searches_as_it_says_and_a_cheap_model_sorts_what_comes(monkeypatch):
    asked = searched(monkeypatch)
    picks = [
        {"id": "r3", "say": "Ronda 1 completa", "spoiler": False},
        {"id": "r4", "say": "Última jornada", "spoiler": True},
        {"id": "r1", "say": "En directo", "spoiler": False},
        {"id": "r77", "say": "Inventado", "spoiler": False},
    ]
    assistant = Reader(REQUEST, picks)
    known = {"url": "https://www.twitch.tv/lck", "name": "LCK", "title": "Final", "live": True, "game": "lol"}

    async def outlook():
        return {"schedule": [{"at": "2026-12-26 12:00", "what": "Primera jornada"}]}, [known, {**known, "live": False}]

    sites = Sites(
        assistant=assistant,
        clock=Clock(),
        zone=lambda: MADRID,
        outlook=outlook,
        taste=lambda _person: {"text": "Me gusta Carlsen", "liked": ["algo que vio"]},
    )
    chess = sites.follow(ANA, proposal=await proposal(sites, "twitch.tv/gothamchess"))
    sites.on_air[chess.id] = [{"id": "tw:chess", "url": chess.url, "live": True, "title": "Blitz"}]
    found = await sites.discover("El Mundial de rápidas", ANA, "x")

    said = assistant.asked[0][1]
    assert said["schedule"][0]["what"] == "Primera jornada" and said["likes"] == {"text": "Me gusta Carlsen"}
    assert said["follows"][0]["channel"] == "GothamChess" and [one["title"] for one in said["live_now"]] == [
        "Blitz",
        "Final",
    ]
    assert said["time_zone"] == "Europe/Madrid"
    # What the house knows is live is offered to the sorting too; it left it out here.
    assert {"Blitz", "Final"} <= {one["title"] for one in assistant.asked[1][1]["found"]}
    assert "never say, hint or guess a result" in assistant.asked[0][0]
    assert set(asked) == {("mundial rápidas ajedrez", True), ("World Rapid 2026", False)}
    assert found["answer"] == REQUEST["answer"] and found["follow_ups"] == ["Resúmenes del Mundial"]
    # The live one first, then in the model's order; what it left out or made up is not there.
    assert [(one["id"], one["say"], one["spoiler"]) for one in found["items"]] == [
        ("yt:9", "En directo", False),
        ("yt:2", "Ronda 1 completa", False),
        ("yt:3", "Última jornada", True),
    ]
    assert len(assistant.asked) == 2 and "web" not in assistant.asked[1][2]
    await sites.discover("el mundial de rápidas", ANA, "x")
    assert len(assistant.asked) == 2  # the same request and the same results: nothing is asked again

    leo = await sites.discover("El Mundial de rápidas", LEO, "x")
    assert leo["items"] and "follows" not in assistant.asked[-1][1]  # Ana's channels are not told for Leo


async def test_results_stay_as_they_came_when_they_cannot_be_sorted_and_go_when_none_fits(monkeypatch):
    searched(monkeypatch)
    found = await Sites(assistant=Reader(REQUEST, [], fail=True)).discover("mundial de rápidas", ANA, "x")
    assert [one["id"] for one in found["items"]] == ["yt:9", "yt:1", "yt:2", "yt:3"]
    assert "say" not in found["items"][0] and found["answer"]
    none = await Sites(assistant=Reader(REQUEST, [])).discover("mundial de rápidas", ANA, "x")
    assert none["items"] == [] and none["answer"]


async def test_a_request_only_of_now_also_looks_for_what_is_not_on(monkeypatch):
    asked = searched(monkeypatch)
    request = {**REQUEST, "searches": [{"text": "LEC", "live": True}, {"text": "LEC", "live": True}]}
    await Sites(assistant=Reader(request, [])).discover("la LEC", ANA, "x")
    assert sorted(asked) == [("LEC", False), ("LEC", True)]


PLAN = {
    "answer": "La primera jornada es el 26 a las 12:00.",
    "web": False,
    "searches": [{"text": "World Rapid 2026", "live": False}],
    "streams": [],
    "creator": None,
    "follow_ups": ["Resúmenes del Mundial de rápidas"],
}
ROUND = [{"id": "r2", "say": "Ronda 1 completa", "spoiler": False}]


async def test_what_the_house_knows_is_answered_without_the_web(monkeypatch):
    asked = searched(monkeypatch)
    assistant = Reader(REQUEST, ROUND)
    assistant.plan, told = PLAN, []

    async def tell(part):
        told.append(part)

    found = await Sites(assistant=assistant).discover("¿Cuándo es el mundial de rápidas?", ANA, "x", tell)
    assert found["answer"] == PLAN["answer"] and found["follow_ups"] == PLAN["follow_ups"]
    assert [one["id"] for one in found["items"]] == ["yt:2"] and asked == [("World Rapid 2026", False)]
    assert not any(options.get("web") for *_, options in [*assistant.planned, *assistant.asked])
    # The words are told before the platforms answer, in the same shape as the rest.
    assert [(part["answer"], part["items"], part["more"]) for part in told] == [(PLAN["answer"], [], True)]
    assert "more" not in found and set(found) | {"more"} == set(told[0])
    assert (
        "never state it" in assistant.planned[0][0] and "never say, hint or guess a result" in assistant.planned[0][0]
    )


async def test_what_the_web_adds_goes_after_what_was_already_told(monkeypatch):
    asked = searched(monkeypatch)
    web = {
        **REQUEST,
        "searches": [{"text": "World Rapid 2026", "live": False}, {"text": "Chess.com ES", "live": True}],
        "channels": [{"platform": "youtube", "handle": "@LofiGirl", "why": "Radios."}],
    }
    assistant = Reader(web, ROUND)
    assistant.plan, told = {**PLAN, "answer": None, "web": True}, []

    async def tell(part):
        told.append(part)
        assistant.picks = [{"id": "r1", "say": "En directo", "spoiler": False}]

    found = await Sites(assistant=assistant).discover("mundial de rápidas", ANA, "x", tell)
    assert [[one["id"] for one in part["items"]] for part in told] == [["yt:2"]]
    # Its own search is not made twice, and what was left out the first time does not come back.
    assert asked == [("World Rapid 2026", False), ("Chess.com ES", True)]
    assert [said["searched"] for _, said, options in assistant.asked if options.get("web")] == [["World Rapid 2026"]]
    assert [one["id"] for one in found["items"]] == ["yt:9", "yt:2"]
    assert found["answer"] == REQUEST["answer"] and found["proposals"][0]["name"] == "Lofi Girl"


async def test_when_the_web_fails_what_there_was_stays_and_says_so(monkeypatch):
    searched(monkeypatch)

    class Down(Reader):
        async def structured(self, instructions, text, schema, **options):
            if options.get("web"):
                raise RuntimeError("OpenAI is down")
            return await super().structured(instructions, text, schema, **options)

    assistant = Down(REQUEST, ROUND)
    assistant.plan = {**PLAN, "answer": None, "web": True}
    found = await Sites(assistant=assistant).discover("mundial de rápidas", ANA, "x")
    assert [one["id"] for one in found["items"]] == ["yt:2"] and found["failed"] == ["web"]
    assistant.plan = RuntimeError("OpenAI is down")
    with pytest.raises(RuntimeError):
        await Sites(assistant=assistant).discover("mundial de rápidas", ANA, "x")


async def test_a_page_that_leaves_stops_the_web_search(monkeypatch):
    searched(monkeypatch)
    stopped = asyncio.Event()

    class Slow(Reader):
        async def structured(self, instructions, text, schema, **options):
            if not options.get("web"):
                return await super().structured(instructions, text, schema, **options)
            try:
                await asyncio.sleep(60)
            finally:
                stopped.set()

    async def gone(_part):
        await asyncio.sleep(0)
        raise ConnectionResetError

    assistant = Slow(REQUEST, ROUND)
    assistant.plan = {**PLAN, "web": True}
    sites = Sites(assistant=assistant)
    with pytest.raises(ConnectionResetError):
        await sites.discover("mundial de rápidas", ANA, "x", gone)
    async with asyncio.timeout(1):
        await stopped.wait()
    assert not sites._asking.locked()  # noqa: SLF001


async def test_streamers_of_a_game_in_a_language_come_from_twitchs_own_lists(monkeypatch):
    calls = []

    async def helix(params, what="streams"):
        calls.append((what, dict(params)))
        if what == "search/categories":
            return [{"id": "1", "name": "Chess Titans"}, {"id": "743", "name": "Chess"}]
        return [{"user_login": "elo", "user_name": "Elo", "title": "SoloQ", "language": "es", "viewer_count": 9}]

    esports = Esports("id", "secret")
    monkeypatch.setattr(esports, "_helix", helix)
    found = await content_search.twitch_top(esports, "league of legends", "es")
    assert [(one["url"], one["lang"], one["live"], one["kind"]) for one in found] == [
        ("https://www.twitch.tv/elo", "es", True, "live")
    ]
    assert calls == [("streams", {"first": "14", "language": "es", "game_id": GAMES["lol"].twitch_id})]
    calls.clear()
    esports.catalog.clear()
    await content_search.twitch_top(esports, "Chess", "")
    assert calls[1] == ("streams", {"first": "14", "game_id": "743"})
    assert await content_search.twitch_top(esports, "Ajedrez rápido", "es") == []  # never another category's
    calls.clear()
    await content_search.twitch_top(esports, "", "es")
    assert calls == [("streams", {"first": "14", "language": "es"})]


async def test_the_ai_can_ask_for_streams_by_kind_and_the_web_steps_in_without_twitchs_key(monkeypatch):
    searched(monkeypatch)
    kinds = []

    async def top(_esports, category, language):
        kinds.append((category, language))
        return [{**video(7, "SoloQ", live=True), "lang": "es"}]

    monkeypatch.setattr(content_search, "twitch_top", top)
    said = [{"category": "League of Legends", "language": "ES"}, {"category": None, "language": "español"}, "x"]
    assistant = Reader({**REQUEST, "searches": []}, [{"id": "r1", "say": "SoloQ en español", "spoiler": False}])
    assistant.plan = {**PLAN, "answer": None, "searches": [], "streams": said}
    sites = Sites(assistant=assistant)
    sites.esports = Esports("id", "secret")
    found = await sites.discover("streamers de LoL en castellano", ANA, "x")
    assert kinds == [("League of Legends", "es")] and [one["id"] for one in found["items"]] == ["yt:7"]
    assert assistant.asked[0][1]["found"][0]["lang"] == "es" and not any(o.get("web") for *_, o in assistant.asked)
    await Sites(assistant=assistant).discover("streamers de LoL en castellano", LEO, "x")
    assert any(options.get("web") for *_, options in assistant.asked) and len(kinds) == 1


async def test_a_creators_name_is_looked_up_on_every_site(monkeypatch):
    searched(monkeypatch)
    assistant = Reader(REQUEST, ROUND)
    assistant.plan = {**PLAN, "answer": None, "searches": [], "creator": "GothamChess"}
    sites = Sites(assistant=assistant)
    monkeypatch.setattr(sites, "_candidates", lambda _site, _name: asyncio.sleep(0, []))
    found = await sites.discover("gothamchess", ANA, "x")
    assert [(one["platform"], one["name"]) for one in found["proposals"]] == [("twitch", "GothamChess")]


async def test_a_live_search_without_ai_asks_for_live_and_an_exact_name_hides_its_namesakes(monkeypatch):
    asked = searched(monkeypatch)
    sites = Sites(assistant=FakeAssistant())
    sites.esports.client_id = sites.esports.client_secret = "key"  # noqa: S105 - a fake one
    looked = []

    async def candidates(site, query):
        looked.append((site, query))
        return ["gothamchess", "gothamchess_streamss"] if site == "twitch" else []

    async def twitch(_esports, _query):
        return []

    async def resolve(kind, value):
        if kind != "twitch":
            return None
        return {"platform": "twitch", "handle": value, "name": value, "channel_id": None, "avatar": None}, []

    monkeypatch.setattr(sites, "_candidates", candidates)
    monkeypatch.setattr(sites, "resolve", resolve)
    monkeypatch.setattr(content_search, "twitch_live", twitch)
    found = await sites.find("GothamChess en directo", ANA)
    assert [one["handle"] for one in found["proposals"]] == ["gothamchess"]
    assert ("twitch", "gothamchess") in looked and ("gothamchess", True) in asked
    assert not sites.assistant.asked and not sites.assistant.budget.taken


async def test_a_slip_still_finds_what_one_follows():
    sites = Sites()
    sites.follow(ANA, proposal=await proposal(sites, "@kurzgesagt"))
    assert [one["name"] for one in sites.search("kurzgesat", ANA)["channels"]] == ["Kurzgesagt"]
    assert not sites.search("cocina", ANA)["channels"]
