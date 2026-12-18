"""The next and the previous episode on the Apple TV (tv.change_episode)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from atalaya_server import tv as tv_mod
from atalaya_server.appliances import find_appliances
from atalaya_server.hub import Hub


@pytest.fixture(autouse=True)
def quick(monkeypatch):
    for name in ("EPISODE_WAIT_SECONDS", "CREDITS_WAIT_SECONDS", "START_WAIT_SECONDS"):
        monkeypatch.setattr(tv_mod, name, 0.05)
    monkeypatch.setattr(tv_mod, "POLL_SECONDS", 0.01)
    tv_mod._episode_changed.clear()


class House(Hub):
    """An Apple TV whose app takes some of the ways to the next episode: `takes` says which."""

    def __init__(self, takes: str) -> None:
        super().__init__()
        self.takes = takes
        self.calls: list[str] = []
        self.entities = {
            "media_player.tele": {"area": "salon", "device": "Tele", "platform": "webostv"},
            "media_player.apple_tv": {
                "area": "salon",
                "device": "Apple TV",
                "platform": "apple_tv",
                "model": "Apple TV 4K",
            },
            "remote.apple_tv": {"area": "salon", "device": "Apple TV", "platform": "apple_tv"},
        }
        self.states: dict[str, dict[str, Any]] = {
            "media_player.tele": {"s": "on", "a": {"source": "Apple OTT", "source_list": ["Apple OTT"]}},
            "media_player.apple_tv": self.episode("EPISODE-1", "One", position=1300),
            "remote.apple_tv": {"s": "on", "a": {}},
        }

    @staticmethod
    def episode(content: str, title: str, position: float = 0, state: str = "playing") -> dict[str, Any]:
        return {
            "s": state,
            "a": {
                "app_name": "Crunchyroll",
                "media_content_id": content,
                "media_title": title,
                "media_duration": 1470,
                "media_position": position,
            },
        }

    async def call_service(self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]) -> None:
        way = data.get("command") or service
        self.calls.append(way)
        if way == self.takes:
            self.states["media_player.apple_tv"] = self.episode("EPISODE-2", "Two")
        elif way == "media_seek" and self.takes == "select":
            self.states["media_player.apple_tv"] = self.episode("EPISODE-1", "One", 1467, state="paused")
        elif way == "media_previous_track":
            self.states["media_player.apple_tv"] = self.episode("EPISODE-1", "One", 0)


def tv_of(house: House):
    return next(item for item in find_appliances(house.entities, house.states) if item.kind == "tv")


@pytest.mark.parametrize(
    ("takes", "how"), [("media_next_track", "next"), ("media_seek", "credits"), ("select", "select")]
)
def test_the_next_episode_is_reached_by_the_first_way_the_app_takes(takes, how):
    house = House(takes)
    result = asyncio.run(tv_mod.change_episode(house, tv_of(house), "next"))
    assert result == {"ok": True, "changed": True, "how": how}
    assert tv_mod.episode_changed_recently(tv_of(house))


def test_select_is_never_pressed_on_an_episode_still_playing():
    house = House("nothing")
    result = asyncio.run(tv_mod.change_episode(house, tv_of(house), "next"))
    assert result["changed"] is False
    assert "select" not in house.calls


def test_a_previous_that_only_restarts_puts_the_episode_back_where_it_was():
    house = House("nothing")
    result = asyncio.run(tv_mod.change_episode(house, tv_of(house), "previous"))
    assert result["changed"] is False
    assert house.calls == ["media_previous_track", "media_previous_track", "media_seek"]


def test_a_second_next_while_the_first_is_at_it_skips_nothing_more():
    house = House("media_seek")
    tv = tv_of(house)

    async def both():
        return await asyncio.gather(tv_mod.change_episode(house, tv, "next"), tv_mod.change_episode(house, tv, "next"))

    first, second = asyncio.run(both())
    assert first["how"] == "credits" and second["how"] == "already"
    assert house.calls.count("media_seek") == 1
