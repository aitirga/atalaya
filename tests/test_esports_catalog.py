"""Catalog, discovery and the boundary between local results, web suggestions and following a game."""

import asyncio
import json

import pytest
from atalaya_server import esports_catalog as catalog
from atalaya_server.demo import DemoHub
from atalaya_server.esports import DEFAULT_GAMES, GAMES, DemoEsports, EsportsError, channel_of, said_game
from atalaya_server.esports_brief import Briefing, follows
from atalaya_server.tools import MCP, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from test_assistant import origin
from test_esports import MADRID, Clock, FakeAssistant, answer, briefing
from test_esports import world as catalog_world
from test_pandascore import FakePanda

world = catalog_world

YOUTUBE = {
    "youtube": "@AgeofEmpires",
    "channel_id": "UCidjrp1fZd8TehYD2eYYPvg",
    "label": "Age of Empires",
    "url": "https://www.youtube.com/channel/UCidjrp1fZd8TehYD2eYYPvg",
}


async def checked(_esports, handle):
    return YOUTUBE if handle == YOUTUBE["youtube"] else None


@pytest.mark.parametrize(
    "value",
    [
        "",
        "http://localhost",
        "https://twitch.tv@evil.test/me",
        "@foo?x=1",
        "twitch.tv/videos/12",
        "youtube.com/watch?v=guess",
        "twitch.tv/@channel",
        "youtube.com/login",
        "https://www.youtube.com/@name/live",
        42,
    ],
)
def test_only_channels_are_checked(value):
    with pytest.raises(EsportsError, match="invalid_channel"):
        catalog.channel(value)


def test_normalization_and_video_identity():
    assert catalog.channel("https://www.twitch.tv/ESLCS/") == "eslcs"
    assert catalog.channel("youtube.com/@AgeofEmpires") == "@AgeofEmpires"
    assert said_game("CS:GO") == ["cs2"]
    assert said_game("Liga de Leyendas") == ["lol"]
    assert said_game(None) is None
    assert follows(["José Pérez"], ["jose"])
    assert not follows(["T10"], ["T1"])
    assert channel_of("https://youtube.com/watch?v=AA") == channel_of("https://youtu.be/AA")
    assert channel_of("https://youtube.com/watch?v=AA") != channel_of("https://youtube.com/watch?v=aa")
    assert channel_of("https://twitch.tv/videos/12") != channel_of("https://twitch.tv/videos/13")


async def test_manual_check_has_no_ai_and_confirmation_uses_only_the_checked_record(world, monkeypatch, tmp_path):
    client, kept = world
    kept.assistant = None
    monkeypatch.setattr(catalog, "verify", checked)
    query = {"query": "Age of Empires II", "channel": "https://www.youtube.com/@AgeofEmpires"}
    preview = await client.post("/api/esports/discover", json=query, headers=origin(client))
    data = await preview.json()
    assert data["sources"] == [{"label": YOUTUBE["label"], "url": YOUTUBE["url"]}]
    assert kept.games == list(DEFAULT_GAMES) and not kept.custom
    assert not (tmp_path / "prefs.json").exists()
    save = {"proposal": data["proposal"], "follow": True, "channel": "evil", "name": "Tampered"}
    saved = await (await client.post("/api/esports/follow", json=save, headers=origin(client))).json()
    key = saved["key"]
    assert saved["games"][-1] == {"key": key, "name": query["query"]}
    assert key not in GAMES and kept.esports.catalog[key].archives == ((YOUTUBE["youtube"], YOUTUBE["channel_id"]),)
    assert (await client.post("/api/esports/follow", json=save, headers=origin(client))).status == 400
    again = briefing(tmp_path, esports=DemoEsports())
    assert again.games == kept.games and said_game("Áge of Empires II", again.catalog) == [key]
    assert await again.discovery.preview(again, query["query"], "@abc", "here") == {"existing": key}
    assert catalog.search(again, "ageofempires")["games"][0]["following"]
    again.follow_game(key, None, False)
    assert key not in again.games and not catalog.search(again, "ageofempires")["games"][0]["following"]
    assert not catalog.search(briefing(tmp_path / "other"), "ageofempires")["games"]


async def test_ai_search_is_explicit_budgeted_and_only_verified_channels_survive(world, monkeypatch):
    client, kept = world
    checked_handles = []

    async def lookup(_esports, handle):
        checked_handles.append(handle)
        return await checked(_esports, handle)

    async def propose(_prompt, text, schema, **options):
        assert options["web"] and json.loads(text) == {"query": "Red Bull Wololo"}
        assert not schema["additionalProperties"]
        return {"name": "Age of Empires II", "youtube": "@AgeofEmpires", "twitch": "nonexistent"}

    monkeypatch.setattr(catalog, "verify", lookup)
    monkeypatch.setattr(kept.assistant, "structured", propose)
    header = origin(client)
    path = "/api/esports/discover"
    query = {"query": "Red Bull Wololo"}
    assert (await client.post(path, json=query, headers={"Origin": "https://other.invalid"})).status == 403
    assert (await client.post(path, json={**query, "channel": None}, headers=header)).status == 400
    assert (await client.get("/api/esports/search?q=wololo", headers=header)).status == 200
    assert not kept.assistant.budget.taken
    data = await (await client.post(path, json=query, headers=header)).json()
    assert len(kept.assistant.budget.taken) == 1
    assert checked_handles == ["@AgeofEmpires", "nonexistent"] and len(data["sources"]) == 1
    again = await (await client.post(path, json=query, headers=header)).json()
    assert len(kept.assistant.budget.taken) == 1 and again["proposal"] != data["proposal"]
    assert checked_handles == ["@AgeofEmpires", "nonexistent"] * 2
    assert not kept.custom
    token = data["proposal"]
    kept.discovery.proposals[token].until = 0
    with pytest.raises(EsportsError, match="expired"):
        kept.follow_game(None, token, True)
    assert not kept.custom


async def test_unverified_channels_and_unknown_games_cannot_change_selection(world, monkeypatch):
    client, kept = world
    monkeypatch.setattr(catalog, "verify", checked)
    header = origin(client)
    for endpoint, body in [
        ("discover", {"query": "Street Fighter", "channel": "unknown"}),
        ("refresh", {"game": "unknown"}),
        ("follow", {"key": "unknown", "follow": True}),
        ("follow", {"key": "cs2", "follow": "false"}),
        ("follow", {"proposal": {}, "follow": True}),
    ]:
        response = await client.post(f"/api/esports/{endpoint}", json=body, headers=header)
        assert response.status == 400
    for body in [{"games": []}, {"follows": {"lol": ["  "]}}, {"games": ["not-a-game"]}]:
        assert (await client.put("/api/esports/prefs", json=body, headers=header)).status == 400
    assert kept.games == list(DEFAULT_GAMES) and not kept.assistant.budget.taken
    kept.set_prefs({"games": ["lol"]})
    with pytest.raises(EsportsError, match="last_game"):
        kept.follow_game("lol", None, False)


async def test_local_and_assistant_search_include_aliases_and_protect_replays(world):
    client, kept = world
    await kept.refresh(["lol"])
    matches = await (await client.get("/api/esports/search?q=superliga", headers=origin(client))).json()
    assert any("KOI" in item["title"] for item in matches["items"])
    assert "3-0" not in json.dumps(matches)
    assert catalog.search(kept, "T1")["games"][0]["key"] == "lol"
    assert not catalog.search(kept, "GIANTX")["items"]
    assert catalog.search(kept, "VCT")["games"] == [{"name": "VALORANT", "key": "valorant", "following": False}]
    hub = DemoHub()
    box = Toolbox(hub)
    box.esports, box.briefing = kept.esports, kept
    ctx = Context(hub, Viewer(address="mcp", everyone=True), MCP, "mcp")
    found = await box.run("esports_search", {"query": "liga de leyendas"}, ctx)
    assert {"live", "match", "past"} <= {item["kind"] for item in found["items"]}
    assert "GIANTX" not in json.dumps(found)
    streams = catalog.search(kept, "LoL en directo")["items"]
    assert streams and all(one["live"] and not one["thumb"] for one in streams)
    past = catalog.search(kept, "repeticiones de LoL")["items"]
    assert past and all(one["kind"] == "past" for one in past)
    with pytest.raises(ToolError, match="unknown game"):
        await box.run("esports_replays", {"game": "unknown"}, ctx)


@pytest.mark.parametrize("assistant", [None, FakeAssistant(fail=["League of Legends"])])
async def test_official_schedule_survives_without_ai(tmp_path, assistant):
    kept = Briefing(assistant, tmp_path, lambda: MADRID, clock=Clock(), pandascore=FakePanda())
    assert await kept.refresh(["lol"])
    row = kept.describe()["briefs"]["lol"]
    assert not row["ai"] and row["source"] == "pandascore"
    assert row["matches"][0]["a"] == "MKOI" and row["results"][0]["score"] == "3-1"
    if assistant is None:
        assert kept.due() == ["sc2"]
        kept.follow_game("valorant", None, True)
        assert kept.due() == ["sc2", "valorant"]


async def test_games_arrive_independently(tmp_path, monkeypatch):
    kept = briefing(tmp_path)
    waiting = asyncio.Event()
    ready = asyncio.Event()

    async def write(_instructions, text, _schema, **_options):
        if json.loads(text)["game"] == "Ajedrez":
            await waiting.wait()
        return answer()

    monkeypatch.setattr(kept.assistant, "structured", write)
    kept.on_change = lambda: ready.set() if "lol" in kept.briefs else None
    run = asyncio.create_task(kept.refresh(["chess", "lol"]))
    try:
        await asyncio.wait_for(ready.wait(), timeout=1)
        assert kept.running == {"chess"} and "lol" in kept.briefs
    finally:
        waiting.set()
        await run


async def test_failed_preferences_write_is_retryable(tmp_path, monkeypatch):
    kept = briefing(tmp_path, esports=DemoEsports())
    monkeypatch.setattr(catalog, "verify", checked)
    preview = await kept.discovery.preview(kept, "Age of Empires", "@AgeofEmpires", "here")
    kept.folder = tmp_path / "not-a-folder"
    kept.folder.write_text("exists")
    with pytest.raises(EsportsError, match="save_failed"):
        kept.follow_game(None, preview["proposal"], True)
    assert kept.games == list(DEFAULT_GAMES) and not kept.custom
    kept.folder = tmp_path
    assert kept.follow_game(None, preview["proposal"], True) in kept.games


async def test_scoreboard_acronyms_can_be_found_and_starred_by_full_name(tmp_path, monkeypatch):
    from atalaya_server.pandascore import PandaScore
    from test_pandascore import match

    panda = PandaScore("fake")

    async def get(path, _params):
        return [match()] if path.endswith("/upcoming") else []

    monkeypatch.setattr(panda, "_get", get)
    kept = Briefing(None, tmp_path, lambda: MADRID, clock=Clock(), pandascore=panda)
    assert await kept.refresh(["lol"])
    matches = kept.briefs["lol"]["matches"]
    assert matches[0]["a"] == "MKOI" and matches[0]["followed"]
    assert catalog.search(kept, "Team Heretics")["items"][0]["title"] == "MKOI vs TH"
    kept.set_prefs({"follows": {"lol": ["T1"]}})
    assert not matches[0]["followed"]
    kept.set_prefs({"follows": {"lol": ["Héretics", "heretics"]}})
    assert matches[0]["followed"] and kept.follows["lol"] == ["Héretics"]


async def test_custom_game_reaches_the_assistant_and_resolves_after_restart(tmp_path, monkeypatch):
    kept = briefing(tmp_path, esports=DemoEsports())
    monkeypatch.setattr(catalog, "verify", checked)
    preview = await kept.discovery.preview(kept, "Age of Empires", "@AgeofEmpires", "here")
    key = kept.follow_game(None, preview["proposal"], True)
    assert await kept.refresh([key])
    data = json.loads(kept.assistant.asked[0][1])
    assert data["game"] == "Age of Empires" and data["their_channels"] == ["youtube.com/@AgeofEmpires"]
    again = briefing(tmp_path, esports=DemoEsports())
    assert again.summary([key])["games"][key]["game"] == "Age of Empires"


async def test_verification_uses_the_provider_identity_and_rejects_an_offsite_redirect(monkeypatch):
    service = DemoEsports()
    service.client_id = service.client_secret = "fake"

    async def users(params, endpoint):
        assert endpoint == "users" and params == [("login", "eslcs")]
        return [{"login": "another_user"}]

    monkeypatch.setattr(service, "_helix", users)
    assert not await catalog.verify(service, "eslcs")

    class Reject:
        status = 302
        headers = {"Location": "https://other.invalid/channel"}

        def get(self, url, **kwargs):
            assert url == "https://www.youtube.com/@AgeofEmpires"
            assert not kwargs["allow_redirects"]
            return self

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(service, "session", Reject)
    assert not await catalog.verify(service, "https://m.youtube.com/@AgeofEmpires?si=shared")


async def test_no_web_search_after_the_ai_budget_is_exhausted(world, monkeypatch):
    client, kept = world

    def exhausted(*_args):
        raise RuntimeError("limit")

    monkeypatch.setattr(kept.assistant.budget, "take", exhausted)
    path = "/api/esports/discover"
    response = await client.post(path, json={"query": "Red Bull Wololo"}, headers=origin(client))
    assert (await response.json())["error"] == "limit_reached"
    assert not kept.assistant.asked
    monkeypatch.setattr(catalog, "verify", checked)
    manual = {"query": "Age of Empires", "channel": "@AgeofEmpires"}
    assert (await client.post(path, json=manual, headers=origin(client))).status == 200


async def test_a_day_a_slip_and_small_words_are_understood(world):
    _client, kept = world
    await kept.refresh(["lol"])
    kept.clock = Clock(kept.briefs["lol"]["matches"][0]["start"] - 3600)

    def titles(query):
        return [item["title"] for item in catalog.search(kept, query)["items"] if item["kind"] == "match"]

    assert titles("lol hoy") == ["Movistar KOI vs Team Heretics"]
    assert titles("mañana") == ["Hanwha Life vs Dplus KIA"]
    assert titles("lol") == ["Movistar KOI vs Team Heretics", "Hanwha Life vs Dplus KIA"]
    assert titles("la final de la superliga") == titles("final superliga") != []
    assert titles("movisatr") == ["Movistar KOI vs Team Heretics"]  # one slip, only when nothing else matches
    assert catalog.search(kept, "hoy")["games"] == []  # a day alone is about matches, not the catalogue
    kept.clock = Clock(kept.clock() - 4 * 86400)
    assert titles("lol hoy")[0] == "Movistar KOI vs Team Heretics"  # none that day: the next ones
