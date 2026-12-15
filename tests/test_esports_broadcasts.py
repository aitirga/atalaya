"""Broadcasts attached to daily and on-demand schedule entries."""

import asyncio
import json

from atalaya_server import esports_broadcasts as broadcasts
from atalaya_server.ai import BudgetError
from atalaya_server.esports import GAMES, DemoEsports
from atalaya_server.esports_brief import Briefing, clean
from test_assistant import origin
from test_esports import MADRID, NOW, Clock, FakeAssistant, answer, briefing
from test_esports import world as esports_world
from test_pandascore import FakePanda

world = esports_world
YT = "https://www.youtube.com/watch?v=abcdefghijk"


def test_only_playable_broadcasts_survive():
    for url in [
        "youtube.com/redirect?q=https://example.com",
        "youtube.com/results?search_query=lol",
        "twitch.tv/videos/123",
        "twitch.tv/directory",
        "twitch.tv/lec/chat",
        "youtu.be/broken",
        "https://youtube.com@evil.test/watch?v=abcdefghijk",
        "twitch.tv@evil.test/foo",
        "javascript:alert(1)",
    ]:
        assert broadcasts.broadcast_url(url) is None
    match = {
        "title": "Ronda 3",
        "start": "2026-12-12T18:00:00",
        "event": "Mundial",
        "streams": [
            {"url": "youtu.be/abcdefghijk?si=x", "language": "ES"},
            {"url": "youtube.com/live/abcdefghijk"},
            {"url": "twitch.tv/Chess?tracking=1", "language": "español"},
            {"url": "www.twitch.tv/chess"},
        ],
    }
    row = clean({"matches": [match]}, "chess", [], NOW, MADRID)["matches"][0]
    assert row["channel"] == YT
    assert row["streams"] == [
        {"url": YT, "language": "es", "official": False},
        {"url": "https://twitch.tv/chess", "language": "", "official": False},
    ]


async def test_official_matches_gain_broadcasts_by_id_never_by_order(tmp_path):
    class Schedule(FakePanda):
        async def facts(self, *args, **kwargs):
            facts = await super().facts(*args, **kwargs)
            first = facts["matches"][0]
            facts["matches"].append({**first, "start": "2026-12-13T17:00:00Z", "channel": None, "streams": []})
            return facts

    class Assistant(FakeAssistant):
        async def structured(self, instructions, text, schema, **options):
            assert options["web"] == "required" and "where to watch" in instructions
            assert [m["id"] for m in json.loads(text)["official_matches"]] == ["m1", "m2"]
            assert schema["properties"]["matches"]["items"]["properties"]["id"]["enum"] == ["m1", "m2"]
            return answer(
                matches=[
                    {"id": "m2", "a": "invented", "streams": [{"url": "twitch.tv/riotgames", "language": "en"}]},
                    {"id": "m1", "streams": [{"url": "twitch.tv/lec"}, {"url": "youtube.com/@LEC"}]},
                    {"id": "m3", "streams": [{"url": "twitch.tv/caedrel"}]},
                ]
            )

    kept = briefing(tmp_path, Assistant(), pandascore=Schedule(), esports=DemoEsports())
    assert await kept.refresh(["lol"])
    first, second = kept.briefs["lol"]["matches"]
    assert first["channel"] == "https://www.twitch.tv/lvpes"
    assert len(first["streams"]) == 4 and first["streams"][0]["official"]
    assert first["streams"][-1]["url"] == "https://www.youtube.com/@LEC"
    assert second["channel"] == "https://twitch.tv/riotgames" and second["a"] == "MKOI"
    assert kept.summary(["lol"])["games"]["lol"]["matches"][1]["channel"] == second["channel"]
    assert briefing(tmp_path).briefs["lol"]["matches"] == [first, second]
    assert len(kept.assistant.budget.taken) == 1


async def test_verify_once_and_reject_wrong_day_or_replay(monkeypatch):
    seen = []

    async def check(_service, key):
        seen.append(key)
        if key == "missing":
            raise TimeoutError
        return {"video:abcdefghijk": NOW + 7200, "video:12345678901": False}[key]

    monkeypatch.setattr(broadcasts, "_check", check)
    options = broadcasts.choices(
        {"streams": [{"url": url} for url in ["twitch.tv/missing", "youtu.be/12345678901", YT, "twitch.tv/lec"]]}
    )
    matches = [{"start": start, "streams": options} for start in [NOW + 8000, NOW + 86400]]
    await broadcasts.verify(DemoEsports(), GAMES["lol"], matches, NOW, [])
    assert [m["channel"] for m in matches] == [YT, "https://twitch.tv/lec"]
    assert sorted(seen) == ["missing", "video:12345678901", "video:abcdefghijk"]


async def test_tapping_an_event_shares_one_search_and_keeps_the_result(world, monkeypatch):
    client, kept = world
    await kept.refresh(["lol"])
    ready, missing = kept.briefs["lol"]["matches"]
    path = "/api/esports/broadcast"
    request = {"game": "lol", "id": missing["id"]}
    changed = []
    kept.on_change = lambda: changed.append(True)
    calls = []

    async def find(_instructions, text, _schema, **options):
        calls.append(json.loads(text))
        assert options["web"] == "required"
        await asyncio.sleep(0.01)
        return {"streams": [{"url": "youtube.com/redirect"}, {"url": "twitch.tv/lck", "language": "en"}]}

    monkeypatch.setattr(kept.assistant, "structured", find)

    async def tap(payload):
        return await client.post(path, headers=origin(client), json=payload)

    assert (await client.post(path, headers={"Origin": "https://evil.test"}, json=request)).status == 403
    assert (await tap({"game": "lol", "id": ready["id"]})).status == 200 and not calls
    assert (await tap({**request, "game": "chess"})).status == 404
    assert (await tap({**request, "id": []})).status == 400
    responses = await asyncio.gather(tap(request), tap(request))
    for response in responses:
        assert (await response.json())["match"]["channel"] == "https://twitch.tv/lck"
    assert (await tap(request)).status == 200
    assert len(calls) == 1 and calls[0]["event"] == "KeSPA Cup" and calls[0]["start"].endswith("+01:00")
    assert len(kept.assistant.budget.taken) == 2 and changed == [True]
    assert briefing(kept.folder).briefs["lol"]["matches"][1]["channel"] == "https://twitch.tv/lck"
    kept.clock.now = missing["until"]
    assert (await tap(request)).status == 404


async def test_no_result_is_retryable_and_respects_budget(world, monkeypatch):
    client, kept = world
    await kept.refresh(["lol"])
    match = kept.briefs["lol"]["matches"][1]
    path = "/api/esports/broadcast"
    request = {"game": "lol", "id": match["id"]}
    for _ in range(2):
        response = await client.post(path, headers=origin(client), json=request)
        assert (await response.json())["match"]["channel"] is None
    assert len(kept.assistant.budget.taken) == 2
    kept.clock.now += 301

    def exhausted(*_args):
        raise BudgetError("daily limit")

    monkeypatch.setattr(kept.assistant.budget, "take", exhausted)
    assert (await client.post(path, headers=origin(client), json=request)).status == 429
    no_ai = Briefing(None, kept.folder, lambda: MADRID, clock=Clock())
    assert not (await no_ai.broadcast("lol", match["id"], "here"))["channel"]


async def test_youtube_waiting_room_is_checked_on_youtube_before_being_saved(monkeypatch, tmp_path):
    from contextlib import asynccontextmanager

    from atalaya_server.esports import Esports

    class YouTube(Esports):
        def session(self):
            return self

        @asynccontextmanager
        async def get(self, url, *, params, allow_redirects, cookies):
            assert url == "https://www.youtube.com/watch" and not allow_redirects
            self.video = params["v"]
            self.status = 200
            yield self

        async def text(self):
            return "var ytInitialPlayerResponse = " + json.dumps(
                {
                    "videoDetails": {"videoId": self.video, "isUpcoming": True},
                    "microformat": {
                        "playerMicroformatRenderer": {
                            "liveBroadcastDetails": {"startTimestamp": "2026-12-12T17:30:00+01:00"}
                        }
                    },
                }
            )

    async def find(*_args, **_kwargs):
        return {"streams": [{"url": "https://youtu.be/abcdefghijk", "language": "es"}]}

    kept = briefing(tmp_path, esports=YouTube())
    kept.briefs["lol"] = clean(answer(), "lol", [], NOW, MADRID)
    row = kept.briefs["lol"]["matches"][0]
    row.update(channel=None, streams=[])
    monkeypatch.setattr(kept.assistant, "structured", find)
    assert (await kept.broadcast("lol", row["id"], "here"))["channel"] == YT
