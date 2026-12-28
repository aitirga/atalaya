"""Large imports from the assistant and MCP. No network, credentials or recorded provider data."""

import asyncio
import json
from datetime import datetime
from unittest.mock import AsyncMock

import pytest
from atalaya_server import esports_archive, esports_catalog, esports_recordings, pandascore, view_chat
from atalaya_server.esports import EsportsError
from atalaya_server.esports_seasons import RETRY
from atalaya_server.esports_tournaments import Tournaments
from atalaya_server.made import Made, MadeError, permitted
from atalaya_server.tools import ToolError
from test_assistant import origin
from test_esports import briefing
from test_esports_archive import BLG, GEN, JDG, T1, Sites, at, raw
from test_made import house, served

SEASON = {"game": "sc2", "year": 2026}
NAME = "Amplía los campeonatos de StarCraft del 2026 mayoritarios e integrados a full con todas sus partidas"
VID = "abcdefghijk"
LINK = f"https://www.youtube.com/watch?v={VID}"
BEGIN = "2026-03-03T08:00:00Z"


def cup(number):
    return {
        "id": number,
        "name": f"Cup {number}",
        "series": [{"id": number, "full_name": "Spring 2026", "begin_at": BEGIN, "end_at": "2026-03-04T20:00:00Z"}],
    }


def played(number=1):
    match = raw(number, BEGIN, T1, GEN)
    match["games"] = [
        {
            "id": 11,
            "position": 1,
            "begin_at": BEGIN,
            "end_at": "2026-03-03T08:30:00Z",
            "status": "finished",
            "winner": {"id": 1},
        },
        {"id": 12, "position": 2, "begin_at": None, "status": "finished", "winner": {"id": 2}},
        {"id": 13, "position": 3, "begin_at": "2026-03-03T09:05:00Z", "status": "finished", "winner": {"id": 1}},
        {"id": 14, "position": 4, "status": "not_started"},
    ]
    match["streams_list"] = [{"raw_url": LINK}]
    return {**pandascore.edition_match(match), "prev": []}


class Calendar:
    def __init__(self, n=2):
        self.events = [cup(i) for i in range(1, n + 1)]
        self.calls = []
        self.broken = set()
        self.stall = None
        self.partial = False
        self.queries = 0

    async def leagues(self, slug):
        self.queries += 1
        return [*self.events, cup(999)]

    async def of_year(self, slug, year):
        return {r["id"]: "top" if r["id"] == 1 else "major" for r in self.events} | {999: "minor"}

    async def edition_matches(self, slug, serie, *, include_inactive=False, background=False):
        assert include_inactive and background
        self.calls.append(serie)
        if self.stall:
            await self.stall.wait()
        if serie in self.broken:
            raise pandascore.PandaScoreError("temporary")
        n = serie * 10
        first = played(n)
        if self.partial:
            return [first]
        # Another board at the same time and a final that must be hidden in searches.
        other = pandascore.edition_match(raw(n + 1, BEGIN, BLG, JDG))
        final = pandascore.edition_match(
            raw(n + 2, "2026-03-04T14:00:00Z", T1, JDG, stage="Playoffs", name="Grand final: T1 vs JDG")
        )
        return [first, {**other, "prev": []}, {**final, "prev": [[first["id"], "winner"], [other["id"], "winner"]]}]


async def checked(wanted, failed=None):
    return {
        (platform, video): {
            "platform": platform,
            "id": video,
            "title": "Day 1",
            "channel": "Channel",
            "handle": "@fixture",
            "live": False,
            "streamed": True,
            "start": at("2026-03-03T07:55:00Z"),
            "seconds": 14400,
        }
        for platform, video in wanted
    }


def install(box, folder, provider):
    brief = briefing(folder, esports=Sites(), pandascore=provider)
    brief.clock.now = datetime.fromisoformat("2026-12-28T15:15:00Z").timestamp()
    box.briefing = brief
    brief.esports.catalog = brief.catalog
    home = brief.tournaments = Tournaments(brief)
    home.check_videos = checked
    return home


async def test_whole_season_in_chat_matches_the_explorer_and_mcp(aiohttp_client, tmp_path):
    client, box = await served(aiohttp_client)
    provider = Calendar()
    home = install(box, tmp_path, provider)

    async def chat(message, mode="chat"):
        resp = await client.post(
            "/api/ai/chat",
            headers=origin(client),
            json={"mode": mode, "messages": [{"role": "user", "content": message}], "lang": "es"},
        )
        assert resp.status == 200
        return [json.loads(line) for line in (await resp.text()).splitlines()]

    async def rpc(method, **params):
        resp = await client.post(
            "/mcp",
            headers={"Authorization": "Bearer " + "x" * 32},
            json={"jsonrpc": "2.0", "id": 3, "method": method, "params": params},
        )
        return (await resp.json())["result"]

    first, reply = await chat(NAME)
    assert first["type"] == "view" and first["view"]["collection"] == SEASON
    assert "Quedan 2" in reply["text"]
    key = first["view"]["id"]
    await home.seasons.worker
    assert sorted(provider.calls) == [1, 2]

    def metadata(response):
        return response["structuredContent"]

    again = metadata(await rpc("tools/call", name="esports_import", arguments=SEASON))
    assert again["view"]["id"] == key and not again["season"]["new"] and provider.queries == 1
    assert (await chat("Busca mis vistas de sc2"))[0]["views"][0]["id"] == key
    assert (await chat("Abre la vista StarCraft 2026", "views"))[0]["view"]["id"] == key
    status = metadata(await rpc("tools/call", name="esports_season", arguments=SEASON))
    assert [status[k] for k in ("total", "matches", "played", "games", "watchable", "pending", "failed")] == [
        2,
        6,
        6,
        6,
        2,
        0,
        0,
    ]
    event = status["championships"][0]
    championship = event["id"]
    assert home.view(championship)["season"] == event
    resource = (await rpc("resources/read", uri="atalaya://seasons/sc2/2026"))["contents"][0]
    assert json.loads(resource["text"]) == status
    event_resource = (await rpc("resources/read", uri="atalaya://tournaments/" + championship))["contents"][0]
    tournament = json.loads(event_resource["text"])
    assert tournament["days"] == ["2026-03-03", "2026-03-04"]
    assert tournament["stages"] == ["Swiss Stage", "Playoffs"]
    assert tournament["matches"][0]["recordings"][0]["at"] == 285
    assert tournament["matches"][1]["recordings"] == []  # same time, other board
    assert tournament["matches"][-1]["prev"] == [["ps10", "winner"], ["ps11", "winner"]]
    assert "a" not in tournament["matches"][-1]
    assert not any(key in one for one in tournament["matches"] for key in ("score", "maps", "winner"))
    assert not any("games" in vod for one in tournament["matches"] for vod in one["recordings"])
    queried = metadata(
        await rpc("tools/call", name="esports_matches", arguments={**SEASON, "query": "T1", "stage": "Playoffs"})
    )
    assert queried["total"] == 0
    page = metadata(await rpc("tools/call", name="esports_matches", arguments={**SEASON, "playable": True, "limit": 1}))
    assert page["total"] == 2 and page["next"] == 1 and len(page["matches"]) == 1
    assert page["matches"][0]["link"].endswith("/2026-03-03/ps10")
    nxt = metadata(
        await rpc("tools/call", name="esports_matches", arguments={**SEASON, "playable": True, "limit": 1, "offset": 1})
    )
    assert nxt["next"] is None and nxt["matches"][0]["id"] == "ps20"
    absent = metadata(await rpc("tools/call", name="esports_matches", arguments={**SEASON, "missing_video": True}))
    assert absent["total"] == status["without_video"] == 4
    result, reply = await chat("Busca partidas sin vídeo en SC2 2026")
    assert result["type"] == "matches" and len(result["matches"]) == 4
    assert all(not m.get("watchable") for m in result["matches"]) and "4 series" in reply["text"]
    result, reply = await chat("Guarda una vista de las series de Cup en StarCraft II de 2026 con vídeo")
    selection = result["view"]
    assert selection["collection"] == {**SEASON, "selection": {"id": "", "query": "Cup", "filter": "video"}}
    repeat = metadata(
        await rpc("tools/call", name="view_from_matches", arguments={**SEASON, "query": "Cup", "filter": "video"})
    )
    assert selection["id"] == repeat["view"]["id"] != key
    assert (await rpc("tools/call", name="view_from_matches", arguments={**SEASON, "id": "unknown"}))["isError"]
    assert (await rpc("tools/call", name="view_from_matches", arguments={**SEASON, "filter": "unknown"}))["isError"]
    assert (await rpc("tools/call", name="view_from_matches", arguments={**SEASON, "year": 2024}))["isError"]
    permitted(selection, "view_from_matches", SEASON, True)
    with pytest.raises(MadeError):
        permitted(selection, "view_from_matches", SEASON, False)
    with pytest.raises(MadeError):
        permitted(selection, "view_from_matches", {**SEASON, "year": 2027}, True)
    args = {"id": championship, "match": "ps10"}
    assert (await rpc("tools/call", name="esports_match", arguments={**args, "map": 1}))["isError"]
    episode = json.loads(
        (await rpc("resources/read", uri=f"atalaya://tournaments/{championship}/matches/ps10"))["contents"][0]["text"]
    )
    assert "maps" not in episode["match"] and episode["match"]["recordings"][0]["jump"] == LINK + "&t=285s"
    broadcasts = json.loads((await rpc("resources/read", uri=tournament["broadcasts_uri"]))["contents"][0]["text"])
    assert broadcasts["total"] == status["sessions"] // 2 == 1
    broadcast = broadcasts["broadcasts"][0]
    assert broadcast["url"] == LINK and broadcast["date"] == "2026-03-03"
    assert broadcast["chapters"] == [{"match": "ps10", "at": 285, "exact": True}]
    for filters, expected in [({"day": "2026-03-04"}, 0), ({"query": "fixture youtube"}, 1), ({"language": "zz"}, 0)]:
        page = metadata(await rpc("tools/call", name="esports_broadcasts", arguments={"id": championship, **filters}))
        assert page["total"] == expected
    home.briefing.spoilers = True
    for n, moment in [(1, 285), (2, None), (3, 4185)]:
        single = metadata(await rpc("tools/call", name="esports_match", arguments={**args, "map": n}))
        assert single["match"]["recordings"][0].get("jump") == (LINK + f"&t={moment}s" if moment else None)
    assert (await rpc("tools/call", name="esports_match", arguments={**args, "map": 4}))["isError"]
    all_data = metadata(await rpc("tools/call", name="esports_tournament", arguments={"id": championship}))
    one = all_data["matches"][0]
    assert one["recordings"][0]["games"] == [285, None, 4185]
    assert [m["id"] for m in one["maps"]] == ["psg11", "psg12", "psg13"]
    assert all_data["matches"][-1]["a"] == "T1" and one["winner"] == "a"
    assert (await rpc("tools/call", name="esports_matches", arguments={**SEASON, "limit": 1000}))["isError"]


async def test_parallel_imports_resume_after_restart_without_duplicates_or_lost_edits(tmp_path):
    box, ctx = house()
    box.made = Made(tmp_path / "made")
    provider = Calendar(26)
    provider.stall = asyncio.Event()
    home = install(box, tmp_path, provider)
    one, two = await asyncio.gather(*(box.run("esports_import", {**SEASON, "videos": False}, ctx) for _ in range(2)))
    assert one["view"]["id"] == two["view"]["id"] and provider.queries == 1
    assert len(home.history["sc2"]) == 26 and one["season"]["total"] == 26
    await asyncio.sleep(0)
    await home.seasons.close()
    assert sum(bool(row.get("pending")) for row in home.history["sc2"].values()) == 26
    key = one["view"]["id"]
    box.made.join(key, {"lang": "en"})
    box.made.manage({"action": "rename", "id": key, "title": "Mi archivo"}, None)
    box.made = Made(tmp_path / "made")
    provider.stall = None
    home = install(box, tmp_path, provider)
    home.seasons.resume()
    await home.seasons.worker
    current = home.seasons.status(**SEASON)
    assert current["matches"] == 78 and current["pending"] == 0 and current["watchable"] == 0
    after = await box.run("esports_import", SEASON, ctx)
    await home.seasons.worker
    assert after["view"]["title"] == "Mi archivo" and box.made.need(key)["state"] == {"lang": "en"}
    assert len(provider.calls) == 27 and home.seasons.status(**SEASON)["watchable"] == 26
    home._take("sc2", [])
    assert len(home.history["sc2"]) == 26
    records = install(box, tmp_path, provider).seasons.status(**SEASON)
    assert records["games"] == 78 and records["pending"] == 0


async def test_an_unavailable_edition_does_not_remove_other_data_and_can_retry(tmp_path):
    box, ctx = house()
    provider = Calendar()
    provider.broken.add(1)
    home = install(box, tmp_path, provider)
    await box.run("esports_import", SEASON, ctx)
    await home.seasons.worker
    assert home.seasons.status(**SEASON)["failed"] == 1 and home.seasons.status(**SEASON)["matches"] == 3
    provider.broken.clear()
    await box.run("esports_import", {**SEASON, "refresh": True}, ctx)
    assert provider.calls == [1, 2]
    home.clock.now += RETRY + 1
    await box.run("esports_import", {**SEASON, "refresh": True}, ctx)
    await home.seasons.worker
    assert home.seasons.status(**SEASON)["matches"] == 6 and not home.seasons.status(**SEASON)["failed"]
    provider.partial = True
    home.clock.now += RETRY + 1
    await box.run("esports_import", {**SEASON, "refresh": True}, ctx)
    await home.seasons.worker
    status = home.seasons.status(**SEASON)
    assert (status["failed"], status["matches"], status["watchable"]) == (2, 6, 2)
    home.briefing.pandascore = None
    with pytest.raises(ToolError, match="PandaScore"):
        await box.run("esports_import", SEASON, ctx)
    assert (await box.run("esports_season", SEASON, ctx))["played"] == 6


async def test_save_failure_keeps_the_previous_guide_and_retries(tmp_path, monkeypatch):
    box, ctx = house()
    home = install(box, tmp_path, Calendar(1))
    real_save = home.archive.save

    def full(*, required=False):
        assert required
        raise EsportsError("no space")

    monkeypatch.setattr(home.archive, "save", full)
    event = (await box.run("esports_import", SEASON, ctx))["season"]["championships"][0]["id"]
    await home.seasons.worker
    assert home.seasons.status(**SEASON)["failed"] == 1 and event not in home.archive.kept
    home.briefing.clock.now += RETRY + 1
    monkeypatch.setattr(home.archive, "save", real_save)
    await box.run("esports_import", {**SEASON, "videos": False}, ctx)
    await home.seasons.worker
    before = home.seasons.status(**SEASON)
    assert before["played"] == 3 and before["watchable"] == 0 and not before["failed"]
    monkeypatch.setattr(home.archive, "save", full)
    with pytest.raises(ToolError, match="no space"):
        await box.run("esports_recording_add", {"id": event, "url": LINK, "match": "ps10"}, ctx)
    assert not home.archive.kept[event]["videos"]
    await box.run("esports_import", SEASON, ctx)
    await home.seasons.worker
    assert home.seasons.status(**SEASON)["failed"] == 1 and not home.archive.kept[event]["videos"]


async def test_manual_day_is_persistent_and_never_guesses_match_coverage(tmp_path):
    box, ctx = house()
    home = install(box, tmp_path, Calendar(1))
    event = (await box.run("esports_import", {**SEASON, "videos": False}, ctx))["season"]["championships"][0]["id"]
    await home.seasons.worker
    args = {"id": event, "url": LINK, "day": "2026-03-03", "language": "de"}
    for bad in [{"day": "2026-03-09"}, {"url": LINK + "&t=10"}, {"language": "abc"}]:
        with pytest.raises(ToolError):
            await box.run("esports_broadcast_add", {**args, **bad}, ctx)
    for _ in range(2):
        saved = await box.run("esports_broadcast_add", args, ctx)
        assert saved["verified"] and saved["day"] == args["day"] and "match" not in saved
    with pytest.raises(ToolError, match="already"):
        await box.run("esports_broadcast_add", {**args, "day": "2026-03-04"}, ctx)
    broadcasts = await box.run("esports_broadcasts", {"id": event, "language": "de"}, ctx)
    assert broadcasts["total"] == 1 and broadcasts["broadcasts"][0]["chapters"] == []
    status = install(box, tmp_path, Calendar()).seasons.status(**SEASON)
    assert status["sessions"] == 1 and status["watchable"] == 0


async def test_manual_recording_and_channel_are_checked_saved_and_idempotent(tmp_path, monkeypatch):
    box, ctx = house()
    home = install(box, tmp_path, Calendar(1))
    event = (await box.run("esports_import", {**SEASON, "videos": False}, ctx))["season"]["championships"][0]["id"]
    await home.seasons.worker
    args = {"id": event, "match": "ps10", "url": LINK + "&t=120", "games": [123, 200, 1000], "language": "es"}
    for bad in [
        {"match": "unknown"},
        {"url": "https://unrelated.example/v"},
        {"games": [110]},
        {"games": [200, 199]},
        {"games": [123, 123]},
        {"games": [20000]},
        {"at": False},
        {"games": [1, 2, 3, 4]},
    ]:
        with pytest.raises(ToolError):
            await box.run("esports_recording_add", {**args, **bad}, ctx)
    for result in (None, {"unchecked": True}, {"live": True}):
        home.check_videos = AsyncMock(return_value={("youtube", VID): result})
        with pytest.raises(ToolError):
            await box.run("esports_recording_add", args, ctx)
    home.check_videos = checked
    assert (await box.run("esports_recording_add", args, ctx))["at"] == 120
    await box.run("esports_recording_add", args, ctx)
    await box.run("esports_recording_add", {**args, "match": "ps11", "at": 2000, "games": []}, ctx)
    guide = home.view(event)
    assert len(guide["matches"][0]["vods"]) == 1 and guide["matches"][0]["vods"][0]["games"] == args["games"]
    assert guide["matches"][1]["vods"][0]["at"] == 2000
    handle = "@newChannel"
    channel = {
        "youtube": handle,
        "label": "New",
        "channel_id": "UC" + "x" * 22,
        "url": "https://www.youtube.com/@newChannel",
    }
    verify = AsyncMock(return_value=channel)
    monkeypatch.setattr(esports_catalog, "verify", verify)
    add = {"game": "sc2", "channel": handle, "language": "es"}
    assert (await box.run("esports_channel_add", add, ctx))["added"]
    assert not (await box.run("esports_channel_add", add, ctx))["added"]
    fresh = install(box, tmp_path, Calendar())
    assert fresh.view(event)["matches"][1]["vods"][0]["at"] == 2000
    channels = await box.run("esports_channels", {"game": "sc2"}, ctx)
    assert [row["handle"] for row in channels["youtube"] if row["archive"]].count(handle) == 1
    verify.return_value = None
    with pytest.raises(ToolError):
        await box.run("esports_channel_add", {**add, "channel": "missing"}, ctx)


async def test_edition_pagination_bracket_and_maps_without_clocks(monkeypatch):
    api = pandascore.PandaScore("")
    monkeypatch.setattr(pandascore, "PER_PAGE", 2)

    def row(n):
        return raw(n, BEGIN, T1, GEN, tournament_id=2) | {
            "tournament": {"id": 2, "has_bracket": True, "name": "Group A"}
        }

    async def get(path, args):
        if path.endswith("/brackets"):
            return [{"id": 3, "previous_matches": [{"match_id": 1, "type": "winner"}]}]
        n = int(args["page"])
        if path.endswith("/matches"):
            return {1: [row(1), row(2)], 2: [row(3)]}[n]
        if path.endswith("/tournaments"):
            return {1: [{"serie_id": 1, "tier": "a"}, {"serie_id": 1, "tier": "s"}], 2: [{"serie_id": 2, "tier": "a"}]}[
                n
            ]
        raise AssertionError(path)

    monkeypatch.setattr(api, "_get", get)
    assert await api.of_year("sc2", 2026) == {1: "top", 2: "major"}
    matches = await api.edition_matches("sc2", 1)
    assert len(matches) == 3 and matches[-1]["prev"] == [["ps1", "winner"]]
    monkeypatch.setattr(pandascore, "MAX_PAGES", 1)
    with pytest.raises(pandascore.PandaScoreError):
        await api.edition_matches("sc2", 1)


@pytest.mark.parametrize("state", ["postponed", "canceled"])
def test_inactive_series_are_kept_separately_and_never_count_as_games(state):
    record = {**raw(1, BEGIN, T1, GEN), "status": state, "begin_at": None, "scheduled_at": BEGIN}
    assert pandascore.edition_match(record) is None
    match = pandascore.edition_match(record, include_inactive=True)
    assert match["status"] == state and not match["maps"] and match["estimated"]


def test_delayed_full_upload_has_no_chapters_and_both_opponents_are_required_for_casts():
    stage = "Group Stage 2 - Group A"
    first = {**played(), "stage": stage, "date": "2026-03-03", "round": "Winners match", "names": [["a1"], ["b2"]]}
    second = {**first, "id": "ps2", "round": "Decider"}
    video = {
        "platform": "youtube",
        "id": VID,
        "seconds": 12000,
        "start": first["begin"] + 3 * 86400,
        "title": "2026 GSL S1 Code S Ro.8 Group A Full VOD",
    }
    session = esports_recordings._gsl_session([first, second], video, "1")
    assert session["fixtures"] == ["ps1", "ps2"] and not session["clock"] and not session["chapters"]
    assert esports_recordings._gsl_session([first, second], video, "2") is None
    assert esports_recordings._gsl_session([first, {**second, "date": "2026-03-04"}], video, "1") is None
    assert esports_recordings._cast_match([first, second], {**video, "title": "Group A a1 vs b2"}) is None
    assert esports_recordings._cast_match([first, second], {**video, "title": "Group A decider a1 vs b2"}) == second
    assert esports_recordings._cast_match([first], {**video, "title": "Group A a1 vs c3"}) is None
    assert (
        esports_recordings._cast_match([first], {**video, "title": "Group A a1 vs b2", "start": first["begin"] - 86400})
        is None
    )


def test_rematches_are_not_confused_or_assigned_by_name_alone():
    stage = "Group Stage 2 - Group A"
    matches = [{"stage": stage, "names": [["a1"], ["b2"]], "id": n} for n in range(5)]
    assert esports_recordings._gsl_match(matches, "[2026 GSL S1] Ro.8 Group A Match5 a1 vs b2", "1")["id"] == 4
    assert esports_recordings._gsl_match(matches, "[2026 GSL S1] Ro.8 Group A Match1 b2 vs a1", "1")["id"] == 0
    assert esports_recordings._gsl_match(matches, "[2026 GSL S1] Ro.8 Group A Match1 a1 vs c3", "1") is None
    assert esports_recordings._gsl_match(matches, "[2026 GSL S1] Ro.8 Group A Match1 b2 vs a1", "2") is None
    assert not esports_archive.with_moments({"clock": False, "chapters": []}, [played()])


@pytest.mark.parametrize(
    "bad",
    [
        "No importes los torneos de Starcraft en 2026",
        "¿Cómo importar las temporadas de SC2 de 2026?",
        "Crea una vista comparando 2026 con 2025 de SC2",
        "Importa solo la GSL de 2026 de SC2",
        "Integra los campeonatos de 2026 de SC2 sin videos",
        "Integra los campeonatos de sc2 de 2026 y borra todo",
        "Importa los torneos de 2026 de LoL y SC2",
    ],
)
def test_direct_chat_only_routes_unambiguous_commands(bad):
    assert view_chat.command([{"role": "user", "content": bad}], "chat", Made(None)) is None
    assert view_chat.command([{"role": "user", "content": NAME}], "build", Made(None)) is None


TABLE = [
    {
        "ref": "q1",
        "fecha": "2026-01-03T14:00:00+01:00",
        "a": "One",
        "b": "Two",
        "maps": ["a", "b", "a"],
        "score": "2-1",
        "format": "Bo3",
    },
    {"ref": "q2", "fecha": "2026-01-03T17:00:00+01:00", "a": "Three", "b": "Four", "maps": "bb", "score": "0-2"},
    {
        "ref": "f",
        "fecha": "2026-01-04",
        "a": "One",
        "b": "Four",
        "previous": "winner:q1,winner:q2",
        "stage": "Final",
        "format": "Bo5",
    },
]


async def test_same_day_bracket_in_file_keeps_order_and_credit_without_faking_a_clock(tmp_path):
    box, ctx = house()
    home = install(box, tmp_path, Calendar())
    rows = [dict(match, fecha="2026-04-04") for match in TABLE]
    reference = "https://example.org/tournament"
    upload = {"title": "Cup", "content": json.dumps(rows), "reference": reference, "commit": True}
    source = (await box.run("source_file", upload, ctx))["source"]
    columns = {"begin": "fecha", "id": "ref", "format": ""}
    args = {"source": source["id"], "title": "Test", "game": "sc2", "columns": columns, "revision": 1, "commit": True}
    key = (await box.run("esports_from_source", args, ctx))["championship"]["id"]
    event = await box.run("esports_tournament", {"id": key}, ctx)
    assert reference in event["sources"]
    matches = home.archive.matches(key)
    assert all(m["date_only"] for m in matches)
    assert matches[-1]["prev"] == [[m["id"], "winner"] for m in matches[:2]]


async def test_missing_event_from_table_is_bound_persistent_and_never_used_for_external_search(tmp_path):
    box, ctx = house()
    box.made = Made(tmp_path / "made")
    provider = Calendar(1)
    home = install(box, tmp_path, provider)
    source = (await box.run("source_store", {"title": "Local", "rows": TABLE}, ctx))["source"]
    args = {"source": source["id"], "title": "Extra 2026", "game": "sc2", "columns": {"id": "ref", "begin": "fecha"}}
    preview = (await box.run("esports_from_source", args, ctx))["preview"]
    assert preview["games"] == 5 and preview["matches"] == 3 and preview["year"] == 2026
    assert not home.history.get("sc2") and not box.made.pages
    args.update(commit=True)
    with pytest.raises(ToolError, match="revision"):
        await box.run("esports_from_source", args, ctx)
    args["revision"] = 1
    result = await box.run("esports_from_source", args, ctx)
    key = result["championship"]["id"]
    assert result["championship"]["table"]["id"] == source["id"]
    assert (await box.run("esports_from_source", args, ctx))["championship"]["id"] == key
    assert (await box.run("esports_season", SEASON, ctx))["tables"] == 1
    event = await box.run("esports_tournament", {"id": key}, ctx)
    assert event["total"] == 3 and all("a" not in m for m in event["matches"])
    assert event["matches"][2]["prev"] == [[m["id"], "winner"] for m in event["matches"][:2]]
    assert not home.archive.look(home.tournament(key), fresh=True)
    with pytest.raises(ToolError, match="local"):
        await box.run("esports_expand", {"id": key}, ctx)
    with pytest.raises(ToolError, match="championship"):
        await box.run("source_manage", {"action": "remove", "title": "Local", "id": source["id"], "revision": 1}, ctx)
    assert not provider.calls
    home = install(box, tmp_path, provider)
    home.briefing.spoilers = True
    assert home.together(key)["matches"][0]["maps"][1]["winner"] == "b"
    refresh = await box.run("esports_import", SEASON, ctx)
    assert refresh["view"]["id"] == result["view"]["id"]
    await home.seasons.worker
    assert provider.calls == [1]
    assert (await box.run("esports_season", SEASON, ctx))["total"] == 2
    changed = TABLE[:2] + [{**TABLE[2], "score": "3-0", "maps": "aaa"}]
    await box.run("source_store", {"id": source["id"], "action": "replace", "revision": 1, "rows": changed}, ctx)
    with pytest.raises(ToolError, match="revision"):
        await box.run("esports_from_source", args, ctx)
    assert (await box.run("esports_from_source", args | {"revision": 2}, ctx))["championship"]["games"] == 8
    await box.run("source_store", {"id": source["id"], "action": "replace", "revision": 2, "rows": TABLE[:1]}, ctx)
    with pytest.raises(ToolError, match="would lose"):
        await box.run("esports_from_source", args | {"revision": 3}, ctx)
    assert len(home.together(key)["matches"]) == 3


@pytest.mark.parametrize(
    "bad",
    [
        {"ref": "q2"},
        {"ref": "a/b"},
        {"fecha": "yesterday"},
        {"score": "3-0"},
        {"maps": "aaa"},
        {"maps": ["x"]},
        {"format": "Bo1"},
        {"a": "two"},
        {"previous": "winner:f"},
        {"previous": "winner:missing"},
    ],
)
async def test_table_refuses_invalid_matches_and_brackets(tmp_path, bad):
    box, ctx = house()
    home = install(box, tmp_path, Calendar(1))
    rows = [TABLE[0] | bad, *TABLE[1:]]
    source = (await box.run("source_store", {"title": "Invalid", "rows": rows}, ctx))["source"]
    args = {
        "source": source["id"],
        "game": "sc2",
        "columns": {"id": "ref", "begin": "fecha"},
        "commit": True,
        "revision": 1,
    }
    with pytest.raises(ToolError, match="row"):
        await box.run("esports_from_source", args, ctx)
    assert not home.history.get("sc2") and not home.archive.kept
