"""The TV seen through Moonlight too: no HDR, every window on it, and what Steam asks told."""

import sys
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest
from atalaya_server import pc as pc_module
from test_pc import FakeDesktop, win
from test_pc_mac_play import HADES, START, House
from test_pc_steam import steam_root  # noqa: F401 - fixture

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "pc_agent"))
from atalaya_pc import agent as agent_module  # noqa: E402
from atalaya_pc import desktop, stream  # noqa: E402

AORUS = (-2000, 100, -1000, 900)


@pytest.fixture
def house(tmp_path, steam_root, monkeypatch):  # noqa: F811
    found = House(tmp_path, steam_root, monkeypatch)
    found.agent.stream = stream.Stream(found.agent, clock=lambda: found.now)
    monkeypatch.setattr(agent_module, "ASKS_FOR", 0.0)
    monkeypatch.setattr(agent_module, "ASKS_EVERY", 0.0)
    return found


async def look(house, seconds=1.0):
    house.now += seconds
    await house.agent.mac.look()
    await house.agent.stream.step()


async def test_hdr_goes_when_somebody_connects_and_comes_back_only_when_all_is_over(house):
    house.say("CLIENT CONNECTED")
    await look(house)
    assert not house.screen.hdr
    house.agent.steam.games()
    house.play()
    house.say("CLIENT DISCONNECTED")
    await look(house, 500)
    assert not house.screen.hdr  # never in the middle of a game
    house.steam.app = 0
    await look(house)
    await look(house, stream.REST_SECONDS - 1)
    assert not house.screen.hdr
    await look(house, 2)
    assert house.screen.hdr and not house.screen.flattened


async def test_a_tv_that_was_not_in_hdr_is_left_as_it_was(house):
    house.screen.hdr = False
    house.say("CLIENT CONNECTED")
    await look(house)
    house.say("CLIENT DISCONNECTED")
    await look(house)
    await look(house, stream.REST_SECONDS + 1)
    assert not house.screen.hdr


async def test_a_game_asked_for_from_outside_starts_without_hdr_and_one_from_home_with_it(house):
    await house.agent.handle({"op": "steam", "action": "launch", "appid": HADES})
    assert house.screen.hdr
    await house.agent.handle({"op": "steam", "action": "launch", "appid": HADES, "sdr": True})
    assert not house.screen.hdr
    await look(house, 60)  # Steam is still starting it, and Moonlight not open yet
    assert not house.screen.hdr


async def test_a_failure_with_hdr_never_stops_the_game(house):
    house.screen.failing = 1
    await house.agent.handle({"op": "steam", "action": "launch", "appid": HADES, "sdr": True})
    assert house.steam.links == [f"steam://rungameid/{HADES}"]


async def test_a_game_played_on_the_mac_alone_is_not_touched(house):
    await house.agent.handle({**START, "appid": HADES})
    house.say("CLIENT CONNECTED")
    await look(house)
    house.agent.mac.session = None  # just over, and its Moonlight not gone yet
    house.desk.list = [replace(win(8), normal=AORUS)]
    await look(house)
    assert house.screen.hdr and not [c for c in house.desk.calls if c[:2] == ("place", 8)]


def test_windows_come_to_the_tv_once_as_they_were_and_off_screen_ones_stay():
    kinds = {1: desktop.SW_SHOWNORMAL, 2: desktop.SW_SHOWMINIMIZED, 3: desktop.SW_SHOWMAXIMIZED}
    windows = [replace(win(hwnd, show=show), normal=AORUS) for hwnd, show in kinds.items()]
    windows += [
        win(4),
        replace(win(5), normal=(10000, 10000, 10007, 10007)),
        replace(win(6), normal=AORUS),
    ]
    fake, placed, settled = FakeDesktop(windows, focus=4), [], {}
    fake.place = lambda window: placed.append((window.hwnd, window.show, window.normal))
    assert desktop.gather(fake, settled, {60}) == 3  # 60: a program of Atalaya's own
    middle = (460, 120, 1460, 920)
    assert placed == [
        (1, desktop.SW_SHOWNOACTIVATE, middle),
        (2, desktop.SW_SHOWMINIMIZED, middle),
        (3, desktop.SW_SHOWNOACTIVATE, middle),
        (3, desktop.SW_SHOWMAXIMIZED, middle),
    ]
    assert desktop.gather(fake, settled, {60}) == 0  # taken back to the monitor: it stays there


async def test_what_steam_waits_for_is_told(house):
    logs = house.steam.root() / "logs"
    logs.mkdir()
    log = logs / "console_log.txt"
    line = "[2026-12-27 23:01:49] GameAction [AppID {}, ActionID 5] : LaunchApp {}\n"
    log.write_text(line.format(HADES, 'changed task to Completed with ""'))
    opened = house.steam.open_link

    def says(*steps):
        def open_link(link):
            opened(link)
            with log.open("a") as handle:
                handle.writelines(line.format(HADES, step) for step in steps)

        house.steam.open_link = open_link

    order = {"op": "steam", "action": "launch", "appid": HADES}
    says('changed task to SynchronizingCloud with ""', 'waiting for user response to SynchronizingCloud "syncfailed"')
    assert (await house.agent.handle(order))["asks"] == "SynchronizingCloud"
    says('changed task to CreatingProcess with ""', 'waiting for user response to CreatingProcess ""')
    assert "asks" not in await house.agent.handle(order)


@pytest.mark.parametrize(
    ("where", "door", "away"),
    [
        ("home", True, False),
        ("not_home", False, True),
        ("Trabajo", False, True),
        ("unknown", True, True),
        (None, False, False),
    ],
)
async def test_who_is_out_is_told_by_where_they_are_and_else_by_the_door(monkeypatch, where, door, away):
    async def person(_request, _pcs):
        return "person.a" if where else None

    monkeypatch.setattr(pc_module, "_person", person)
    request = SimpleNamespace(app={pc_module.ACCESS: SimpleNamespace(outside=lambda _r: door)})
    pcs = SimpleNamespace(hub=SimpleNamespace(states={"person.a": {"s": where}}))
    assert await pc_module._away(request, pcs) is away  # noqa: SLF001
