"""The board the AI looks up when the official table does not answer: made safe, kept, shared, and sent to the TV."""

import asyncio
import json

import pytest
from atalaya_server import esports_board, esports_brief
from atalaya_server.ai import BudgetError
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.esports import DemoEsports, EsportsError
from atalaya_server.esports_board import clean_board, flat_rows
from test_assistant import WEB, origin
from test_esports import MADRID, Clock, FakeBudget, briefing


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


def test_a_board_with_nothing_but_words_is_no_board():
    note = {"kind": "note", "title": "", "columns": [], "rows": [], "matches": [], "text": "Nada."}
    assert clean_board(board_answer(blocks=[note])) is None
    assert clean_board("nonsense") is None and clean_board({"blocks": "x"}) is None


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

    async def structured(self, instructions, text, schema, **options):
        self.asked.append((instructions, json.loads(text), schema, options))
        await asyncio.sleep(0.01)
        if self.fail:
            raise RuntimeError("the web did not answer")
        return self.answer


async def test_the_board_is_asked_once_and_kept(tmp_path):
    assistant = BoardAssistant()
    clock = Clock()
    kept = briefing(tmp_path, assistant, clock=clock)
    kept.follows["lol"] = ["G2"]
    first, second = await asyncio.gather(kept.ai_board("lol", "phone"), kept.ai_board("lol", "tablet"))
    assert first is second and len(assistant.asked) == 1  # two phones at once share one request
    assert assistant.budget.taken == [("quick", "phone")]
    instructions, asked, schema, options = assistant.asked[0]
    assert schema is esports_board.SCHEMA and options["web"] and asked["they_follow"] == ["G2"]
    assert '"League of Legends"' in instructions and "Spanish" in instructions
    assert first["blocks"][0]["rows"][0]["followed"]

    clock.now += 600
    assert await kept.ai_board("lol", "phone", fresh=False) is first  # still recent
    clock.now += esports_board.BOARD_SECONDS
    await kept.ai_board("lol", "phone")
    assert len(assistant.asked) == 2  # old: looked up again

    again = briefing(tmp_path, BoardAssistant(), clock=clock)  # after a restart, from boards.json
    assert again.kept_board("lol")["title"] == "LEC Winter · Playoffs"
    tv = await again.board({"view": "table", "game": "lol", "tournament": "ai"})
    assert tv["blocks"][1]["kind"] == "bracket" and tv["rows"][0][1] == "G2 Esports"
    assert await again.board({"view": "table", "game": "chess", "tournament": "ai"}) is None  # none looked up


async def test_without_the_ai_or_with_it_failing_there_is_no_board(tmp_path):
    off = BoardAssistant()
    off.enabled = False
    with pytest.raises(EsportsError, match="no_ai"):
        await briefing(tmp_path / "a", off).ai_board("lol")
    with pytest.raises(EsportsError, match="unavailable"):
        await briefing(tmp_path / "b", BoardAssistant(fail=True)).ai_board("lol")
    empty = BoardAssistant(board_answer(blocks=[]))
    with pytest.raises(EsportsError, match="no_board"):
        await briefing(tmp_path / "c", empty).ai_board("lol")
    with pytest.raises(EsportsError, match="unknown_game"):
        await briefing(tmp_path / "d", BoardAssistant()).ai_board("tetris")


async def test_the_demo_house_has_boards_without_a_key(tmp_path):
    kept = briefing(tmp_path, BoardAssistant())
    kept.demo = True
    board = await kept.ai_board("chess")
    assert board["blocks"][0]["kind"] == "table" and not kept.assistant.asked
    assert {game["key"]: game["board"] for game in kept.describe()["all_games"]}["sc2"] is False


@pytest.fixture
async def world(tmp_path, aiohttp_client):
    app = create_app(DemoHub(), static_dir=WEB, language="es")
    kept = briefing(tmp_path, BoardAssistant())
    esports_brief.setup(app, DemoEsports(), kept)
    return await aiohttp_client(app), kept


async def test_the_page_asks_for_a_board(world):
    client, kept = world
    elsewhere = {"Origin": "http://evil.example"}
    assert (await client.post("/api/esports/board", json={"game": "lol"}, headers=elsewhere)).status == 403
    assert (await client.post("/api/esports/board", json={"game": "tetris"}, headers=origin(client))).status == 400
    got = await (await client.post("/api/esports/board", json={"game": "lol"}, headers=origin(client))).json()
    assert got["ok"] and got["board"]["blocks"][0]["kind"] == "table"

    def spent(kind, address):
        raise BudgetError("the assistant has reached today's limit; it is available again tomorrow")

    kept.assistant.budget.take = spent
    kept.clock.now += esports_board.BOARD_SECONDS
    refused = await client.post("/api/esports/board", json={"game": "lol"}, headers=origin(client))
    assert refused.status == 429
    kept.assistant.enabled = False
    assert (await client.post("/api/esports/board", json={"game": "lol"}, headers=origin(client))).status == 503


def test_the_zone_reaches_the_prompt():
    from datetime import datetime

    said = esports_board.instructions(
        "Chess", "fide.com", ["Carlsen"], datetime(2026, 12, 12, tzinfo=MADRID), MADRID, "English"
    )
    assert "Europe/Madrid" in said and '["Carlsen"]' in said and "2026-12-12" in said
