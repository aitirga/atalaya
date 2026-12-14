"""Bertsolaritza: the championship kept by hand, its sessions to watch again and their phases (bertso.py)."""

import json
from datetime import date
from pathlib import Path

import pytest
from atalaya_server import bertso, esports_brief, pc
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.esports import GAMES, DemoEsports, Esports, said_game
from atalaya_server.esports_tournaments import Tournaments
from atalaya_server.tools import Toolbox
from test_assistant import WEB, origin
from test_esports import MADRID, FakeAssistant, briefing
from test_esports_tournaments import GuideAssistant

TODAY = date(2026, 12, 14)
BILBO = "2026-12-05-bilbo"


def test_the_seed_is_the_championship_with_its_seven_semifinals():
    seed = bertso.seed_of("ehbt26")
    assert seed["game"] == "bertso" and len(seed["sessions"]) == 7
    assert [item["round"] for item in seed["sessions"]] == [1, 1, 1, 1, 2, 2, 2]
    for item in seed["sessions"]:
        assert item["clips"] and all(clip["mp4"].startswith(f"https://{bertso.MEDIA_HOST}/") for clip in item["clips"])
        assert item["clips"][0]["start"] == 0
        for one, other in zip(item["clips"], item["clips"][1:], strict=False):  # back to back
            assert abs(one["start"] + one["seconds"] - other["start"]) < 0.05
    assert seed["final"]["date"] == "2026-12-20" and len(seed["final"]["finalists"]) == 8


def test_a_clips_title_says_its_exercise_and_singers():
    assert bertso.exercise("Zortziko handia. Amets Arzallus eta Gorka Pagonabarraga") == {
        "kind": "binaka",
        "label": "Zortziko handia",
        "meter": "zortziko handia",
        "singers": ["Amets Arzallus", "Gorka Pagonabarraga"],
    }
    assert bertso.exercise("Hasierako Agurra. Xabat Illarregi")["kind"] == "agurra"
    assert bertso.exercise("Bakarka Miren Artetxe")["singers"] == ["Miren Artetxe"]  # no stop after the exercise
    assert bertso.exercise("Puntua emanda. Xabat Illarregi")["kind"] == "puntuka"
    assert bertso.exercise("Ganbara. Aitor Bizkarra")["label"] == "Ganbara"
    assert bertso.exercise("Ganbara. Aitor Bizkarra")["kind"] == "kartzela"
    assert bertso.exercise("Bukaerako agurra. Nerea Elustondo")["kind"] == "final_agurrak"
    assert bertso.exercise("Something else. Who")["kind"] == "other"


def test_the_guide_has_each_semifinal_in_its_versions():
    guide = bertso.guide(bertso.seed_of("ehbt26"), "es", TODAY)
    days = {}
    for session in guide["sessions"]:
        days.setdefault(session["date"], []).append(session)
    assert len(days) == 7
    bilbo = days["2026-12-05"]
    assert [s["kind"] for s in bilbo] == ["full", "hitzetik", "onenak"]
    full = bilbo[0]
    assert full["url"] == f"https://bertsoa.eus/saioak/{BILBO}" and full["platform"] == "bertsoa"
    assert full["version"] == "Saio osoa · bertsoa.eus" and full["ai"]  # the AI's phases, packaged
    assert len(full["phases"]) == full["clips"] == 27 and full["chapters"][0]["at"] == 0
    assert any(phase["verses"] and phase["topic"] for phase in full["phases"])
    clips = bertso.guide(bertso.seed_of("ehbt26"), "es", TODAY, folder=Path("nowhere"))["sessions"][0]
    assert not clips["ai"] and len(clips["phases"]) == clips["clips"]  # without a file: one phase per clip
    assert full["results"]["rows"][0]["team"] == "Amets Arzallus"  # in the guide, shown only with spoilers on
    assert bilbo[2]["version"] == "Onenak · Tartalo (no oficial)" and bilbo[2]["ai"]  # matched to the clips
    assert [s["kind"] for s in days["2026-11-28"]] == ["full", "onenak"]  # no EITB programme of Gasteiz
    assert guide["bertso"]["final"]["status"] == "soon"
    assert [phase["status"] for phase in guide["bertso"]["phases"]] == ["over", "over", "over", "soon"]
    assert guide["matches"] == [] and guide["languages"] == ["eu"]


def test_every_packaged_phase_file_reads_and_fits_its_session():
    files = sorted(bertso.PHASES.glob("*.json"))
    assert files
    for path in files:
        found = bertso.ai_phases(path.stem)
        assert found and found["ai"], path.name
        item = bertso.session(path.stem)
        if item:  # a whole session's: its times are the session's, clips back to back
            total = sum(clip["seconds"] for clip in item[1]["clips"])
            assert found["phases"][-1]["start"] < total and all(p["kind"] in bertso.KINDS for p in found["phases"])


def phase_file(**more):
    return {
        "video": "abcdefghijk",
        "title": "HITZETIK HORTZERA",
        "duration": 3600,
        "generated": "2026-12-14T10:00:00+00:00",
        "method": {"asr": "gpt-transcribe", "labeller": "gpt"},
        "phases": [
            {"start": 0, "end": 60, "kind": "presentation", "label": "Aurkezpena", "singers": [], "verses": []},
            {
                "start": 60,
                "end": 400,
                "kind": "binaka",
                "label": "Zortziko handia",
                "singers": ["Amets Arzallus", "Alaia Martin"],
                "topic": "Ama eta alaba",
                "meter": "zortziko handia",
                "verses": [
                    {"start": 70, "end": 100, "singer": "Amets Arzallus"},
                    {"start": 20, "end": 30, "singer": "out of its phase"},
                    {"start": 105, "end": 135, "singer": "Alaia Martin"},
                ],
            },
            {"start": 400, "end": None, "kind": "scoring", "label": "Puntuazioak", "singers": [], "verses": []},
            {"start": 3000, "kind": "buruz_buru", "label": "Buruz burukoa", "singers": ["A", "B"], "verses": []},
            {"start": 3300, "kind": "made up", "label": "Arzallus irabazle", "singers": [], "verses": []},
            {"start": "late", "kind": "other"},
        ],
        **more,
    }


def test_the_ais_phases_are_made_safe(tmp_path):
    (tmp_path / "abcdefghijk.json").write_text(json.dumps(phase_file()))
    found = bertso.ai_phases("abcdefghijk", tmp_path)
    assert found["ai"] and "gpt-transcribe" in found["method"]
    phases = found["phases"]
    assert [p["kind"] for p in phases] == ["presentation", "binaka", "scoring", "buruz_buru", "other"]
    assert [v["singer"] for v in phases[1]["verses"]] == ["Amets Arzallus", "Alaia Martin"]
    assert phases[2]["end"] == 3000 and phases[-1]["end"] == 3600  # gaps closed, the last to the video's end
    assert [p["safe"] for p in phases] == [True, True, False, True, False]  # the scoring, a phase naming a winner
    assert phases[3]["spoiler"]  # a head-to-head is there, its singers covered
    chapters = bertso.chapters_of(phases)
    assert not chapters[3]["safe"] and chapters[1]["title"] == "Zortziko handia · Amets Arzallus, Alaia Martin"
    assert bertso.ai_phases("../etc", tmp_path) is None and bertso.ai_phases("missing", tmp_path) is None


def test_an_ai_file_replaces_the_clips_phases(tmp_path):
    (tmp_path / f"{BILBO}.json").write_text(json.dumps(phase_file(video=BILBO, duration=5733)))
    (tmp_path / "mn11NIMMMTo.json").write_text(json.dumps(phase_file(video="mn11NIMMMTo")))
    guide = bertso.guide(bertso.seed_of("ehbt26"), "es", TODAY, folder=tmp_path)
    full = next(s for s in guide["sessions"] if s["id"] == f"bz:{BILBO}")
    eitb = next(s for s in guide["sessions"] if s["id"] == "yt:mn11NIMMMTo")
    assert full["ai"] and eitb["ai"] and len(eitb["phases"]) == 5
    assert bertso.playlist(BILBO, tmp_path)["ai"]


def test_links_to_a_session():
    assert bertso.session_of(f"https://bertsoa.eus/saioak/{BILBO}") == BILBO
    assert bertso.session_of(f"http://192.168.1.10:8099/static/bertso.html?s={BILBO}#t=30") == BILBO
    assert bertso.session_of("https://bertsoa.eus/saioak/2026-01-01-nowhere") is None
    assert bertso.session_of("https://www.youtube.com/watch?v=abcdefghijk") is None
    assert bertso.tv_link("http://h:8099/", BILBO, 75) == f"http://h:8099/static/bertso.html?s={BILBO}#t=75"
    assert bertso.moment_of(pc.at_link(f"https://bertsoa.eus/saioak/{BILBO}", 120)) == 120
    assert bertso.moment_of(f"http://h/static/bertso.html?s={BILBO}#t=42") == 42
    assert pc.video_mark(f"https://bertsoa.eus/saioak/{BILBO}") == f"bz:{BILBO}"


def test_the_championship_is_one_tournament_and_never_asks_the_model(tmp_path):
    kept = briefing(tmp_path, GuideAssistant([]))
    tournaments = Tournaments(kept)
    tournaments._take(  # noqa: SLF001 - as the briefing's events come in
        "bertso",
        [
            {"name": "Bertsolari Txapelketa Nagusia 2026", "start": "2026-09-19", "end": "2026-12-20"},
            {"name": "Bizkaiko Bertsolari Txapelketa 2026", "start": "2026-12-01", "end": "2026-12-30"},
        ],
    )
    tournaments._save()  # noqa: SLF001
    listed = tournaments.listed("bertso")["tournaments"]
    assert sorted(item["name"] for item in listed) == [
        "Bizkaiko Bertsolari Txapelketa 2026",
        "Euskal Herriko Bertsolari Txapelketa 2026",  # the briefing's name for it is the same one
    ]
    seeded = next(item for item in listed if item["id"] == "ehbt26")
    assert seeded["guide"]["sessions"] == 20 and seeded["guide"]["languages"] == ["eu"]
    assert seeded["curated"] and seeded["status"] == "live"
    saved = json.loads((tmp_path / "tournaments.json").read_text())
    assert "ehbt26" not in saved["history"].get("bertso", {})  # made from the seed each time, never kept


async def test_the_guide_of_the_championship_is_there_without_the_ai(tmp_path):
    off = GuideAssistant([])
    off.enabled = False
    tournaments = Tournaments(briefing(tmp_path, off))
    guide = await tournaments.guide("ehbt26")
    assert guide["tournament"]["name"] == "Euskal Herriko Bertsolari Txapelketa 2026" and guide["bertso"]
    assert off.asked == []
    url = f"https://bertsoa.eus/saioak/{BILBO}"
    assert tournaments.playing(url)["id"] == f"bz:{BILBO}"


def test_the_game_lives_on_youtube_and_keeps_its_own_videos():
    game = GAMES["bertso"]
    assert not game.on_twitch and game.uploads and game.about
    assert game.about_it("Bilboko BERTSO ONENAK (Finalaurrekoa, EHBT 2026)")
    assert game.about_it("HITZETIK HORTZERA: Euskal Herriko Bertsolari Txapelketa")
    assert not game.about_it("Gaur egun: albisteak")
    assert GAMES["lol"].about_it("anything")
    for said in ("bertsolaritza", "bertsos", "Bertsolaris", "bertso txapelketa", "txapelketa nagusia"):
        assert said_game(said) == ["bertso"]


class Feeds(Esports):
    def __init__(self):
        super().__init__()
        self.asked = []

    async def _youtube_live(self, handle):
        return [
            {
                "id": "yt:a",
                "url": "https://www.youtube.com/watch?v=aaaaaaaaaaa",
                "platform": "youtube",
                "title": "Albisteak zuzenean",
                "live": True,
                "featured": True,
                "viewers": 9,
            },
            {
                "id": "yt:b",
                "url": "https://www.youtube.com/watch?v=bbbbbbbbbbb",
                "platform": "youtube",
                "title": "Bertsolari Txapelketa: Finala",
                "live": True,
                "featured": True,
                "viewers": 5,
            },
        ]

    async def _youtube_past(self, handle, channel, uploads=False):
        self.asked.append((handle, uploads))
        return [
            {"id": f"yt:{handle}1", "url": f"u{handle}1", "title": "Futbola", "start": 2_000_000_000},
            {"id": f"yt:{handle}2", "url": f"u{handle}2", "title": "Ganbara. Bertso hautatua", "start": 2_000_000_000},
        ]


async def test_a_broad_channel_gives_only_the_bertso_videos(monkeypatch):
    feeds = Feeds()
    live = await feeds.live("bertso")
    assert [item["id"] for item in live["items"]] == ["yt:b"]
    monkeypatch.setattr("atalaya_server.esports.time.time", lambda: 2_000_000_100)
    past = await feeds.past("bertso")
    assert {item["title"] for item in past["items"]} == {"Ganbara. Bertso hautatua"}
    assert all(uploads for _handle, uploads in feeds.asked)  # the channels' uploads, not only their lives


async def test_the_briefing_is_told_it_is_not_a_videogame(tmp_path):
    assistant = FakeAssistant()
    kept = briefing(tmp_path, assistant)
    await kept._ask("bertso")  # noqa: SLF001
    instructions = assistant.asked[0][0]
    assert "not a videogame" in instructions and "`a` and `b` null" in instructions
    await kept._ask("lol")  # noqa: SLF001
    assert "not a videogame" not in assistant.asked[1][0]


# -- the page and the TV -----------------------------------------------------------------------------------


@pytest.fixture
async def client(aiohttp_client):
    app = create_app(DemoHub(), static_dir=WEB, language="es")
    esports_brief.setup(app, DemoEsports(), esports_brief.demo_briefing(lambda: MADRID))
    return await aiohttp_client(app)


async def test_the_page_gets_a_session_to_play(client):
    same = {"Sec-Fetch-Site": "same-origin"}
    answer = await client.get("/api/bertso/session", params={"s": BILBO}, headers=same)
    assert "media-src 'self' blob: https:" in answer.headers["Content-Security-Policy"]  # bertsoa.eus's videos
    found = await answer.json()
    assert found["ok"] and len(found["clips"]) == 27 and found["page"].endswith(BILBO)
    assert found["clips"][1]["start"] == pytest.approx(found["clips"][0]["seconds"], abs=0.05)
    assert (await client.get("/api/bertso/session", params={"s": "nothing"}, headers=same)).status == 404
    elsewhere = {"Origin": "http://evil.example"}
    assert (await client.get("/api/bertso/session", params={"s": BILBO}, headers=elsewhere)).status == 403
    got = await (await client.post("/api/esports/tournament", json={"id": "ehbt26"}, headers=origin(client))).json()
    assert got["ok"] and got["guide"]["bertso"]["final"]["tv"] == "ETB1"
    page = await client.get("/static/bertso.html")
    assert page.status == 200 and "bertso-tv.js" in await page.text()


async def test_the_tv_plays_a_session_on_atalayas_page(monkeypatch):
    monkeypatch.setattr(pc, "INPUT_WAIT_SECONDS", 0.2)
    hub = DemoHub()
    pcs = pc.demo_pcs(hub, Toolbox(hub).appliances)
    url = f"https://bertsoa.eus/saioak/{BILBO}"
    opened = await pcs.watch("demo", url, shield=True)
    page = pcs.links["demo"].state["page"]
    assert page["url"] == f"http://127.0.0.1:8099/static/bertso.html?s={BILBO}" and opened["opened"]
    assert page["shield"] is False  # the shield would stop it at the end of each clip
    moved = await pcs.seek_to("demo", url, 1200)  # a phase: the page goes to its new moment
    assert moved["opened"] and pcs.links["demo"].state["page"]["url"].endswith(f"?s={BILBO}#t=1200")
    pcs.links["demo"].base = ""  # an agent whose address is not known: bertsoa.eus's own page
    await pcs.watch("demo", url)
    assert pcs.links["demo"].state["page"]["url"] == url
