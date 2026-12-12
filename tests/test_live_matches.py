"""The matches inside a long broadcast, found by looking at frames (live_matches.py)."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

from atalaya_server import live_matches as lm
from atalaya_server.ai import BudgetError

# A day of a league: pre-show until 40 min, G2-MKOI to 2 h 10, desk, KC-FNC from 2 h 30 to 4 h, desk to 4 h 20.
DAY = [(0, None), (2400, ("G2", "MKOI")), (7800, None), (9000, ("KC", "FNC")), (14400, None)]
LENGTH = 15600.0


def on_at(at: float) -> tuple[str, str] | None:
    return next(teams for start, teams in reversed(DAY) if start <= at)


class Budget:
    def __init__(self, left: int = 10_000) -> None:
        self.left = left

    def take(self, kind: str, address: str) -> None:
        assert kind == "quick"
        if self.left <= 0:
            raise BudgetError("the assistant has reached today's limit; it is available again tomorrow")
        self.left -= 1


class Model:
    """Reads the frame's moment back from the fake scout's «jpeg» and says what DAY has on then."""

    enabled = True

    def __init__(self, budget: Budget | None = None, scene: str = "match") -> None:
        self.budget = budget or Budget()
        self.scene = scene
        self.asked = 0

    async def structured(self, instructions: str, text: str, schema: dict[str, Any], **options: Any) -> Any:
        self.asked += 1
        at = float(options["image"].split(",", 1)[1])
        teams = on_at(at)
        return {"scene": self.scene if teams else "desk", "teams": list(teams or []), "game": "League of Legends"}


class Link:
    def __init__(self, page: dict[str, Any], length: float = LENGTH) -> None:
        self.state = {"page": page}
        self.length = length
        self.asked: list[tuple[str, dict[str, Any]]] = []

    async def ask(self, op: str, seconds: float = 45, **args: Any) -> Any:
        self.asked.append((op, args))
        if op == "scout":
            return {"at": args["at"], "end": self.length, "live": False, "jpeg": str(args["at"])}
        if op == "scout_recording":
            return {"url": "https://www.twitch.tv/videos/777"}
        raise AssertionError(op)


class Pcs:
    def __init__(self, link: Link) -> None:
        self._link = link
        self.paired = {"pc": object()}

    def link(self, pc_id: str) -> Link:
        return self._link


async def _until_done(finder: lm.LiveMatches) -> dict[str, Any]:
    answer = await finder.answer("pc")
    for task in list(finder.running.values()):
        await task
    return await finder.answer("pc") if answer else answer


def test_the_matches_of_a_day_are_found_with_their_starts(tmp_path: Path) -> None:
    link = Link({"url": "https://www.twitch.tv/videos/123?t=1h2m3s", "video": {"live": False}})
    model = Model()
    finder = lm.LiveMatches(Pcs(link), model, tmp_path)
    answer = asyncio.run(_until_done(finder))
    assert answer["state"] == "done"
    assert answer["url"] == "https://www.twitch.tv/videos/123"
    assert [block["teams"] for block in answer["blocks"]] == [["G2", "MKOI"], ["KC", "FNC"]]
    starts = [block["at"] for block in answer["blocks"]]
    assert 2400 <= starts[0] <= 2400 + lm.PRECISION
    assert 9000 <= starts[1] <= 9000 + lm.PRECISION
    assert model.asked <= 40  # a look every ten minutes and a few to find each start
    assert (tmp_path / "live_matches.json").exists()
    # Asked again, it answers from what was found: nothing more is looked at.
    again = lm.LiveMatches(Pcs(link), model, tmp_path)
    before = model.asked
    assert asyncio.run(_until_done(again))["blocks"] == answer["blocks"]
    assert model.asked == before


def test_a_video_of_no_esports_is_given_up_soon(tmp_path: Path) -> None:
    link = Link({"url": "https://www.youtube.com/watch?v=abc", "video": {}})

    class Nothing(Model):
        async def structured(self, *args: Any, **options: Any) -> Any:
            self.asked += 1
            return {"scene": "other", "teams": [], "game": ""}

    model = Nothing()
    answer = asyncio.run(_until_done(lm.LiveMatches(Pcs(link), model, tmp_path)))
    assert answer["state"] == "none"
    assert answer["blocks"] == []
    assert model.asked == lm.FIRST_LOOKS


def test_a_short_video_and_a_page_with_no_video_are_not_looked_at(tmp_path: Path) -> None:
    link = Link({"url": "https://www.youtube.com/watch?v=abc", "video": {}}, length=900)
    model = Model()
    assert asyncio.run(_until_done(lm.LiveMatches(Pcs(link), model, tmp_path)))["state"] == "short"
    assert model.asked == 1
    nothing = Link({"url": "https://www.twitch.tv/directory", "video": {}})
    assert asyncio.run(lm.LiveMatches(Pcs(nothing), model, tmp_path).answer("pc"))["state"] == "off"
    assert asyncio.run(lm.LiveMatches(Pcs(link), model, None).answer("pc"))["state"] == "off"  # the demo


def test_a_live_twitch_channel_is_looked_at_in_its_recording(tmp_path: Path) -> None:
    link = Link({"url": "https://www.twitch.tv/lec", "video": {"live": True}})
    answer = asyncio.run(_until_done(lm.LiveMatches(Pcs(link), Model(), tmp_path)))
    assert link.asked[0] == ("scout_recording", {"channel": "lec"})
    assert answer["url"] == "https://www.twitch.tv/videos/777"
    assert answer["live"] is True and answer["channel"] == "https://www.twitch.tv/lec"
    assert len(answer["blocks"]) == 2  # noqa: PLR2004


def test_the_budget_spent_stops_the_looking(tmp_path: Path) -> None:
    link = Link({"url": "https://www.twitch.tv/videos/9", "video": {}})
    model = Model(Budget(left=3))
    answer = asyncio.run(_until_done(lm.LiveMatches(Pcs(link), model, tmp_path)))
    assert answer["state"] == "spent"
    assert model.asked == 3  # noqa: PLR2004


def test_looks_are_one_match_whatever_side_comes_first_and_however_written() -> None:
    assert lm.same_match(["G2", "MKOI"], ["Movistar KOI", "G2 Esports"]) is False  # MKOI is not Movistar KOI
    assert lm.same_match(["G2", "MKOI"], ["mkoi", "G2 Esports"])
    assert not lm.same_match(["G2", "MKOI"], ["G2", "KC"])
    assert lm.same_match(["Pragg", "Wesley So"], ["So", "R Praggnanandhaa"])
    assert lm.same_match(["Team Liquid", "Fnatic"], ["FNC", "Liquid"]) is False  # FNC is not Fnatic: tags are asked for
    assert lm.same_match(["Team Liquid", "FNC"], ["FNC", "Liquid"])
    assert not lm.same_match(["Team Liquid", "FNC"], ["Team Vitality", "FNC"])
    assert lm.read_look({"scene": "match", "teams": ["T1", "T1"], "game": ""})["teams"] == []
    assert lm.read_look({"scene": "break", "teams": ["T1", "GEN"], "game": ""})["teams"] == []
    # A replay seen once at the desk between two looks of a match does not part it; seen once alone, it is no match.
    found = {
        "end": 9000,
        "looks": {
            "100": {"teams": ["G2", "MKOI"]},
            "700": {"teams": ["T1", "GEN"]},
            "1300": {"teams": ["G2", "MKOI"]},
            "1900": {"teams": ["KC", "FNC"]},
            "2500": {"teams": ["KC", "FNC"]},
        },
    }
    assert [block["teams"] for block in lm.blocks(found)] == [["G2", "MKOI"], ["KC", "FNC"]]


def test_a_side_is_said_the_way_it_was_written_most() -> None:
    found = {
        "end": 9000,
        "looks": {
            "100": {"teams": ["Wesley So", "Praggnanandhaa Rameshbab"]},
            "700": {"teams": ["Praggnanandhaa", "Wesley So"]},
            "1300": {"teams": ["So", "Praggnanandhaa"]},
        },
    }
    assert lm.blocks(found)[0]["teams"] == ["Wesley So", "Praggnanandhaa"]
