"""Atalaya puts a PC nobody uses to sleep, and wakes it when its TV is switched on."""

import asyncio
import sys
import time
from pathlib import Path

from atalaya_server import pc
from test_assistant import origin
from test_pc import TV_ENTITY, FakeAgent, hub, paired, world  # noqa: F401 - fixtures

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "pc_agent"))
from atalaya_pc import virtualhere  # noqa: E402

MINUTE = 60.0


def test_a_game_big_picture_or_a_video_playing_is_using_the_pc():
    assert pc.in_use({"steam": {"game": 620}}) == "game"
    assert pc.in_use({"steam": {"game": None, "closing": True}}) == "game"
    assert pc.in_use({"steam": {"bigpicture": True}}) == "bigpicture"
    assert pc.in_use({"page": {"video": {"paused": False}}}) == "video"
    assert pc.in_use({"page": {"video": {"paused": True}}}) is None
    assert pc.in_use({"page": {"video": {"paused": False, "ended": True}}}) is None
    assert pc.in_use({"page": {"url": "https://example.com", "video": None}, "steam": None}) is None
    assert pc.in_use({}) is None


async def connected(client, pcs, state):
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    hello = {"type": "hello", "version": pc.agent_version(), "macs": ["AA:BB:CC:DD:EE:FF"], "state": state}
    await ws.send_json(hello)
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)
    return pc_id, pcs.links[pc_id], agent, task, ws


def slept(agent):
    return any(order["op"] == "sleep" for order in agent.orders)


async def test_a_pc_nobody_uses_is_put_to_sleep_and_one_in_use_is_not(world, hub):  # noqa: F811
    client, pcs = world
    hub.states[TV_ENTITY]["s"] = "on"
    pc_id, link, agent, task, ws = await connected(client, pcs, {"idle": 31, "steam": {"game": 620}})
    link.used = time.monotonic() - 31 * MINUTE
    await pcs.look()
    assert not slept(agent)  # a game is running: it is in use, whatever the keyboard says

    link.state = {"idle": 31, "steam": {"game": None}, "page": {"video": {"paused": False}}}
    link.game, link.used = None, time.monotonic() - 31 * MINUTE
    await pcs.look()
    assert not slept(agent)  # a video is playing

    link.state = {"idle": 31, "steam": {"game": None}, "page": {"video": {"paused": True}}}
    link.used = time.monotonic() - 31 * MINUTE
    pcs.paired[pc_id].auto_sleep = False
    await pcs.look()
    assert not slept(agent)  # the house said not to

    pcs.paired[pc_id].auto_sleep = True
    link.state["idle"] = 12  # somebody used the mouse 12 minutes ago
    await pcs.look()
    assert not slept(agent)
    link.state["idle"] = 31
    await pcs.look()
    assert slept(agent) and pcs.paired[pc_id].slept
    task.cancel()
    await ws.close()


async def test_asking_it_something_from_here_is_using_it(world, hub):  # noqa: F811
    client, pcs = world
    _pc_id, link, agent, task, ws = await connected(client, pcs, {"idle": 45, "steam": {"game": None}})
    link.used = time.monotonic() - 45 * MINUTE
    await link.ask("games")  # Atalaya reading its games by itself is not somebody using it
    assert time.monotonic() - link.used > 40 * MINUTE
    await link.ask("media", action="play_pause")
    await pcs.look()
    assert not slept(agent)  # somebody pressed play on the remote just now
    task.cancel()
    await ws.close()


async def test_it_sleeps_sooner_once_a_game_closed_and_nobody_touched_it(world, hub):  # noqa: F811
    client, pcs = world
    hub.states[TV_ENTITY]["s"] = "on"
    _pc_id, link, agent, task, ws = await connected(client, pcs, {"idle": 40, "steam": {"game": 620}})
    await pcs.look()
    assert link.game == 620
    link.state = {"idle": 40, "steam": {"game": None}}
    await pcs.look()
    assert link.game is None and link.game_closed is not None and not slept(agent)

    # Five minutes later, somebody moved the mouse two minutes ago: they are at it, not gone.
    link.game_closed = link.used = time.monotonic() - 5.5 * MINUTE
    link.state["idle"] = 2
    await pcs.look()
    assert not slept(agent)
    link.state["idle"] = 45  # the gamepad does not count: nothing since the game
    await pcs.look()
    assert slept(agent)
    task.cancel()
    await ws.close()


async def test_it_sleeps_a_while_after_its_tv_is_switched_off(world, hub):  # noqa: F811
    client, pcs = world
    hub.states[TV_ENTITY]["s"] = "on"
    pc_id, link, agent, task, ws = await connected(client, pcs, {"idle": 4, "steam": {"game": None}})
    link.used = time.monotonic() - 4 * MINUTE
    await pcs.look()
    assert not slept(agent)  # 4 minutes of nothing, with the TV on: not yet
    hub.states[TV_ENTITY]["s"] = "off"
    await pcs.look()
    assert not slept(agent)  # the TV just went off
    pcs._tv_off_at[pc_id] -= 3.5 * MINUTE  # noqa: SLF001
    await pcs.look()
    assert slept(agent)
    task.cancel()
    await ws.close()


async def test_an_older_agent_is_never_put_to_sleep_by_itself(world, hub):  # noqa: F811
    client, pcs = world
    _pc_id, link, agent, task, ws = await connected(client, pcs, {"idle": 500})
    link.version = "0.11.1"
    link.used = time.monotonic() - 500 * MINUTE
    await pcs.look()
    assert not slept(agent)
    task.cancel()
    await ws.close()


async def test_switching_its_tv_on_wakes_a_pc_that_is_asleep(world, hub, monkeypatch):  # noqa: F811
    client, pcs = world
    pc_id, _token = await paired(client)
    pcs.paired[pc_id].macs = ["AA:BB:CC:DD:EE:FF"]
    woken = []

    async def wake(target):
        woken.append(target)
        return True

    monkeypatch.setattr(pcs, "wake", wake)
    hub.states[TV_ENTITY]["s"] = "on"
    await pcs.look()
    assert woken == []  # on when Atalaya started: nobody just switched it on
    hub.states[TV_ENTITY]["s"] = "off"
    await pcs.look()
    hub.states[TV_ENTITY]["s"] = "on"
    await pcs.look()
    assert woken == [pc_id]
    await pcs.look()
    assert woken == [pc_id]  # once, when it went on

    settled = await client.put(f"/api/pc/{pc_id}", json={"wake_with_tv": False}, headers=origin(client))
    assert settled.status == 200
    hub.states[TV_ENTITY]["s"] = "off"
    await pcs.look()
    hub.states[TV_ENTITY]["s"] = "on"
    await pcs.look()
    assert woken == [pc_id]


async def test_the_page_chooses_when_it_sleeps_by_itself(world, hub):  # noqa: F811
    client, pcs = world
    pc_id, _token = await paired(client)
    seen = pcs.describe()["pcs"][0]
    assert seen["auto_sleep"] and seen["idle_minutes"] == 30 and seen["wake_with_tv"]
    body = {"auto_sleep": False, "idle_minutes": 60}
    assert (await client.put(f"/api/pc/{pc_id}", json=body, headers=origin(client))).status == 200
    assert not pcs.paired[pc_id].auto_sleep and pcs.paired[pc_id].idle_minutes == 60
    for bad in ({"idle_minutes": 7}, {"idle_minutes": True}, {"auto_sleep": "no"}, {"wake_with_tv": 1}):
        assert (await client.put(f"/api/pc/{pc_id}", json=bad, headers=origin(client))).status == 400


# ---- VirtualHere's window ----------------------------------------------------------------------


class HidingClient:
    """A VirtualHere client with one hub of two free devices, that says how its windows were hidden."""

    def __init__(self):
        self.free = {"hub.1": True, "hub.2": True}
        self.hidden = []

    def find_client(self):
        return Path("C:/VirtualHere/vhui64.exe")

    def running(self):
        return True

    def start(self, exe):
        raise AssertionError("it is running")

    def hide(self, minimized_only=False):
        self.hidden.append(minimized_only)
        return 1

    def command(self, exe, command):
        if command == "LIST":
            lines = ["Hub (hub:7575)"] + [
                f"   --> Pad {address} ({address}){'' if free else ' (In-use by you)'}"
                for address, free in self.free.items()
            ]
            return virtualhere.OK, "\n".join(lines)
        self.free[command.split(",", 1)[1]] = False
        return virtualhere.OK, "OK"


def test_the_clients_window_is_hidden_once_and_after_taking_devices_and_only_minimised_otherwise():
    client = HidingClient()
    usb = virtualhere.VirtualHere(client)
    usb.check(connect=False)
    assert client.hidden == [False]  # the first look hides whatever it shows
    usb.check(connect=False)
    assert client.hidden == [False, True]  # then only a window left minimised (the little bar in a corner)
    usb.check(connect=True)
    assert client.hidden == [False, True, False]  # it took the devices: whatever it popped up goes
