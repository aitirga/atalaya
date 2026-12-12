"""The board the AI looks up when the official table does not answer: made safe, kept, shared, and sent to the TV."""

import asyncio
import json

import pytest
from atalaya_server import esports_board
from atalaya_server.ai import MAX_MESSAGE_CHARS, BudgetError
from atalaya_server.esports import EsportsError
from atalaya_server.esports_board import clean_board, flat_rows
from test_esports import MADRID, NOW, Clock, FakeBudget, briefing


def board_answer(**changes):
    """What the model composes: a table, a bracket, a note, and some things that must not get through."""
    raw = {
        "title": "LEC Winter · Playoffs",
        "as_of": "2026-12-11",
        "summary": "G2 y KC, a la final.",
        "blocks": [
            {
                "kind": "table",
                "title": "Fase regular",
                "columns": ["V-D", "Pts", "Dif", "too many"],
                "rows": [
                    {"rank": "1", "team": "G2 Esports", "cells": ["8-1", "24"], "mark": "in"},
                    {"rank": "2", "team": "<img src=x onerror=alert(1)>", "cells": ["7-2"], "mark": "evil"},
                    {"rank": None, "team": "", "cells": [], "mark": "none"},  # no team: dropped
                ],
                "matches": [],
                "text": "",
            },
            {
                "kind": "bracket",
                "title": "Playoffs",
                "columns": [],
                "rows": [],
                "matches": [
                    {"round": "Semifinal", "date": "2026-12-06", "a": "G2", "b": "FNC", "score": "3-1", "winner": "a"},
                    {"round": "Final", "date": "mañana", "a": "G2", "b": "KC", "score": None, "winner": "b"},
                ],
                "text": "",
            },
            {"kind": "script", "title": "x", "columns": [], "rows": [], "matches": [], "text": "alert(1)"},
            {"kind": "note", "title": "", "columns": [], "rows": [], "matches": [], "text": "Al mejor de cinco."},
        ],
        "sources": ["lol.fandom.com/wiki/LEC", "javascript:alert(1)", "https://lol.fandom.com/wiki/LEC"],
        "seen": "G2 y KC en el marcador.",
        "sure": True,
    }
    return {**raw, **changes}


def test_the_board_keeps_only_known_blocks_and_text():
    board = clean_board(board_answer(), lambda name: "G2" in name, lambda name: "logo.png" if name == "KC" else None)
    assert [block["kind"] for block in board["blocks"]] == ["table", "bracket", "note"]
    table, bracket, _note = board["blocks"]
    assert table["columns"] == ["V-D", "Pts", "Dif"]  # three at most
    assert [row["cells"] for row in table["rows"]] == [["8-1", "24", ""], ["7-2", "", ""]]  # one per column
    assert table["rows"][0]["followed"] and table["rows"][0]["mark"] == "in"
    assert table["rows"][1]["mark"] == "none" and table["rows"][1]["team"] == "<img src=x onerror=alert(1)>"[:40]
    semi, final = bracket["matches"]
    assert semi["winner"] == "a" and semi["followed"] and semi["date"] == "2026-12-06"
    assert final["winner"] == "none" and final["date"] is None  # not played: nobody won yet
    assert final["b_logo"] == "logo.png" and final["a_logo"] is None
    assert board["sources"] == ["https://lol.fandom.com/wiki/LEC"]  # web pages only, once
    assert board["as_of"] == "2026-12-11" and board["title"] == "LEC Winter · Playoffs"


def test_words_alone_are_a_board_only_when_they_say_what_is_on_screen():
    note = {"kind": "note", "title": "", "columns": [], "rows": [], "matches": [], "text": "Nada."}
    assert clean_board(board_answer(blocks=[note], seen="")) is None  # a guess with nothing seen
    show = clean_board(board_answer(blocks=[note], title="", seen="Una partida igualada, sin torneo.", sure=True))
    assert show["seen"] == "Una partida igualada, sin torneo." and show["blocks"][0]["kind"] == "note"
    assert show["title"] == "" and clean_board("nonsense") is None and clean_board({"blocks": "x"}) is None


async def test_the_tv_says_what_the_ai_saw_when_there_is_no_competition(tmp_path):
    words = BoardAssistant(board_answer(blocks=[], title="", seen="Un directo de partidas clasificatorias."))
    tv = await briefing(tmp_path, words).board({"view": "now", "page": {"url": TWITCH}})
    assert tv["title"] == "En pantalla" and tv["rows"] == []
    assert tv["blocks"] == [{"kind": "note", "title": "", "text": "Un directo de partidas clasificatorias."}]


def test_an_older_tv_gets_the_board_as_a_plain_table():
    rows = flat_rows(clean_board(board_answer()))
    assert rows[0] == ["1", "G2 Esports", "8-1", "24", ""]
    assert rows[2:] == [["Semifinal", "G2 3-1 FNC"], ["Final", "G2 – KC"]]


# -- kept, shared and paid for once -----------------------------------------------------------------


class BoardAssistant:
    """The assistant as the board uses it: one structured answer, after a moment reading the web."""

    enabled = True
    model = "fake"

    def __init__(self, answer=None, fail=False):
        self.budget = FakeBudget()
        self.asked = []
        self.answer = answer or board_answer()
        self.fail = fail

    async def structured(self, instructions, text, schema, image=None, **options):
        self.asked.append((instructions, json.loads(text), schema, {**options, "image": image}))
        await asyncio.sleep(0.01)
        if self.fail:
            raise RuntimeError("the web did not answer")
        return self.answer


TWITCH = "https://www.twitch.tv/lvpes"


def schedule(kept):
    """The day's schedule puts the Superliga's final on LVP's channel, now."""
    kept.briefs["lol"] = {
        "matches": [
            {
                "start": NOW - 600,
                "until": NOW + 4 * 3600,
                "channel": "https://twitch.tv/lvpes",
                "a": "Movistar KOI",
                "b": "Team Heretics",
                "title": None,
                "event": "Superliga",
                "stage": "Final",
                "format": "Bo5",
            }
        ],
        "results": [],
        "events": [],
    }


def test_what_is_on_screen_is_known_by_its_channel(tmp_path):
    kept = briefing(tmp_path, BoardAssistant())
    schedule(kept)
    seen = kept.watching(TWITCH + "?referrer=raid", "Final Superliga")
    assert seen["game"] == "lol" and seen["match"]["event"] == "Superliga" and seen["title"] == "Final Superliga"
    login = kept.catalog["chess"].channels[0]
    assert kept.watching(f"https://www.twitch.tv/{login}")["game"] == "chess"  # one of the game's channels
    assert kept.watching("https://www.youtube.com/watch?v=abc")["game"] is None  # nothing known: the AI looks


async def test_the_board_of_what_is_on_screen_is_asked_once_with_a_snapshot_and_kept(tmp_path):
    assistant = BoardAssistant()
    clock = Clock()
    kept = briefing(tmp_path, assistant, clock=clock)
    kept.follows["lol"] = ["G2"]
    schedule(kept)
    shots = []

    async def snapshot():
        shots.append(1)
        return "AAAA"

    first, second = await asyncio.gather(
        kept.now_board(TWITCH, "", "phone", snapshot=snapshot), kept.now_board(TWITCH, "", "tablet")
    )
    assert first is second and len(assistant.asked) == 1 and shots == [1]  # two phones share one request
    assert assistant.budget.taken == [("quick", "phone")]
    instructions, asked, schema, options = assistant.asked[0]
    assert schema is esports_board.SCHEMA and options["web"] and options["image"] == "data:image/jpeg;base64,AAAA"
    assert asked["snapshot"] == "attached" and asked["watching"]["match"]["a"] == "Movistar KOI"
    assert asked["watching"]["game"] == "League of Legends" and '"League of Legends"' in instructions
    assert "snapshot wins" in instructions and "Spanish" in instructions
    assert first["blocks"][0]["rows"][0]["followed"] and first["seen"] == "G2 y KC en el marcador."

    clock.now += 120  # within AGAIN_SECONDS
    assert await kept.now_board(TWITCH + "?x=1", snapshot=snapshot) is first  # same channel, still recent
    assert await kept.now_board(TWITCH, fresh=True) is first  # asked again too soon
    clock.now += esports_board.BOARD_SECONDS
    await kept.now_board(TWITCH)
    assert len(assistant.asked) == 2 and assistant.asked[1][1]["snapshot"] == "none"  # old: looked up again

    again = briefing(tmp_path, BoardAssistant(), clock=clock)  # after a restart, from boards.json
    tv = await again.board({"view": "now", "page": {"url": TWITCH, "title": ""}, "address": "phone"})
    assert tv["blocks"][1]["kind"] == "bracket" and tv["rows"][0][1] == "G2 Esports" and tv["board"]["title"]


async def test_a_long_day_still_reaches_the_model_whole_with_the_screen(tmp_path):
    """The model is told at most MAX_MESSAGE_CHARS: a busy day is trimmed a list at a time, never cut mid-way."""
    assistant = BoardAssistant()
    kept = briefing(tmp_path, assistant)
    schedule(kept)
    result = {"date": "2026-12-11", "a": "Movistar KOI", "b": "Team Heretics", "score": "3-2", "event": "Superliga"}
    kept.briefs["lol"]["results"] = [{**result, "stage": f"Jornada {n}"} for n in range(200)]

    async def snapshot():
        return "QUJD"

    await kept.now_board(TWITCH, snapshot=snapshot)
    _instructions, asked, _schema, options = assistant.asked[0]
    assert 0 < len(asked["results"]) < 200 and options["image"] == "data:image/jpeg;base64,QUJD"
    assert len(json.dumps(asked, ensure_ascii=False, separators=(",", ":"))) <= MAX_MESSAGE_CHARS


async def test_a_snapshot_that_fails_leaves_the_address(tmp_path):
    assistant = BoardAssistant()
    kept = briefing(tmp_path, assistant)

    async def broken():
        raise RuntimeError("the PC did not answer")

    await kept.now_board("https://www.youtube.com/watch?v=abc", snapshot=broken)
    assert assistant.asked[0][3]["image"] is None and assistant.asked[0][1]["watching"]["url"].endswith("v=abc")


async def test_without_the_ai_or_with_it_failing_there_is_no_board(tmp_path):
    off = BoardAssistant()
    off.enabled = False
    with pytest.raises(EsportsError, match="no_ai"):
        await briefing(tmp_path / "a", off).now_board(TWITCH)
    with pytest.raises(EsportsError, match="unavailable"):
        await briefing(tmp_path / "b", BoardAssistant(fail=True)).now_board(TWITCH)
    empty = BoardAssistant(board_answer(blocks=[], seen=""))
    with pytest.raises(EsportsError, match="no_board"):
        await briefing(tmp_path / "c", empty).now_board(TWITCH)
    with pytest.raises(EsportsError, match="nothing_playing"):
        await briefing(tmp_path / "d", BoardAssistant()).now_board("")
    told = await briefing(tmp_path / "e", off).board({"view": "now", "page": {"url": TWITCH}})
    assert told == {"error": "no_ai"}  # said to the PC's route, which says it to the phone


async def test_the_budget_is_counted_and_can_refuse(tmp_path):
    assistant = BoardAssistant()

    def spent(kind, address):
        raise BudgetError("the assistant has reached today's limit; it is available again tomorrow")

    assistant.budget.take = spent
    kept = briefing(tmp_path, assistant)
    assert "limit" in (await kept.board({"view": "now", "page": {"url": TWITCH}}))["error"]
    assert not assistant.asked


async def test_the_demo_house_has_boards_without_a_key(tmp_path):
    kept = briefing(tmp_path, BoardAssistant())
    kept.demo = True
    board = await kept.now_board("https://www.youtube.com/watch?v=x")
    assert board["blocks"][0]["kind"] == "bracket" and board["seen"] and not kept.assistant.asked


def test_the_prompt_says_the_zone_and_works_without_a_game():
    from datetime import datetime

    said = esports_board.instructions(
        "Chess", "fide.com", ["Carlsen"], datetime(2026, 12, 12, tzinfo=MADRID), MADRID, "English"
    )
    assert "Europe/Madrid" in said and '["Carlsen"]' in said and "2026-12-12" in said and '("Chess")' in said
    unknown = esports_board.instructions(None, esports_board.ANY_SOURCES, [], datetime(2026, 12, 12), MADRID, "Spanish")
    assert "on its TV, and asks" in unknown and "Liquipedia" in unknown
