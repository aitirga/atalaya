"""VirtualHere on the PC: its agent takes the hub's controllers and keyboard and keeps them; Atalaya sets it."""

import asyncio
import sys
from pathlib import Path

import pytest
from atalaya_server import pc
from test_assistant import origin
from test_pc import hub, paired, world  # noqa: F401 - fixtures
from test_pc_steam import FakeSteam, steam_root  # noqa: F401 - fixture

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "pc_agent"))
from atalaya_pc import chrome, desktop, virtualhere  # noqa: E402
from atalaya_pc.agent import Agent  # noqa: E402
from atalaya_pc.config import Config  # noqa: E402

LIST = """VirtualHere IPC, below are the available devices:
(Value in brackets = address, * = Auto-Use)

Salon Hub (salon-hub:7575)
   --> (COM3) Steam Controller (salon-hub.112)
   --> Xbox Wireless Controller (salon-hub.113) (In-use by you)
 * --> Logitech K400 Plus (salon-hub.114) (In-use by: laura (PORTATIL))

Auto-Find currently on
Auto-Use All currently off
Reverse Lookup currently off
VirtualHere not running as a service
"""


def test_the_clients_list_says_each_hub_and_device_and_who_uses_it():
    hubs, devices = virtualhere.parse_list(LIST)
    assert hubs == [{"name": "Salon Hub", "address": "salon-hub:7575"}]
    steam, xbox, keyboard = devices
    assert (steam.name, steam.address, steam.hub, steam.mine, steam.other) == (
        "Steam Controller",
        "salon-hub.112",
        "salon-hub:7575",
        False,
        None,
    )
    assert xbox.mine and xbox.other is None
    assert not keyboard.mine and keyboard.other == "laura (PORTATIL)" and keyboard.auto


class FakeClient:
    """The VirtualHere client as virtualhere.py sees it: its LIST, and what USE and STOP USING change."""

    def __init__(self, running=True, hub=True):  # noqa: F811
        self.is_running = running
        self.hub = hub
        self.devices = {"salon-hub.112": ["Steam Controller", None], "salon-hub.113": ["Xbox Controller", None]}
        self.devices["salon-hub.114"] = ["Keyboard", None]
        self.commands = []
        self.started = 0

    def find_client(self):
        return Path("C:/VirtualHere/vhui64.exe")

    def running(self):
        return self.is_running

    def start(self, exe):
        self.started += 1
        self.is_running = True

    def command(self, exe, command):
        self.commands.append(command)
        if not self.is_running:
            return virtualhere.ERROR, "IPC ERROR"
        if command == "LIST":
            lines = ["VirtualHere IPC, below are the available devices:", ""]
            if self.hub:
                lines.append("Salon Hub (salon-hub:7575)")
                for address, (name, who) in self.devices.items():
                    used = " (In-use by you)" if who == "me" else f" (In-use by: {who})" if who else ""
                    lines.append(f"   --> {name} ({address}){used}")
            return virtualhere.OK, "\n".join(lines)
        verb, _, address = command.partition(",")
        if verb == "USE":
            if self.devices[address][1]:
                return virtualhere.FAILED, "FAILED"
            self.devices[address][1] = "me"
        elif verb == "STOP USING":
            self.devices[address][1] = None
        elif verb == "MANUAL HUB ADD":
            self.hub = True
        return virtualhere.OK, "OK"


def test_the_devices_wanted_are_taken_and_the_ones_left_out_or_busy_are_not(monkeypatch):
    monkeypatch.setattr(virtualhere, "START_SECONDS", 0.2)
    client = FakeClient(running=False)
    client.devices["salon-hub.114"][1] = "laura"
    usb = virtualhere.VirtualHere(client)
    looked = usb.check(connect=False)  # only looking never starts the client
    assert looked["client"] and not looked["running"] and client.started == 0
    usb.skip = {"Xbox Controller"}
    state = usb.check(connect=True)
    assert client.started == 1 and state["running"] and usb.hubs == ["salon-hub:7575"]
    assert [c for c in client.commands if c.startswith("USE")] == ["USE,salon-hub.112"]
    assert state["wanted"] == 2 and state["mine"] == 1 and not state["synced"]  # the keyboard is Laura's
    client.devices["salon-hub.114"][1] = None  # she let it go: taken the next time
    state = usb.check(connect=True)
    assert state["synced"] and state["mine"] == 2
    assert next(d for d in state["devices"] if d["name"] == "Xbox Controller")["skipped"]


def test_a_hub_the_client_forgot_is_added_back_and_release_lets_go(monkeypatch):
    monkeypatch.setattr(virtualhere.time, "sleep", lambda _seconds: None)
    client = FakeClient()
    usb = virtualhere.VirtualHere(client)
    assert usb.check(connect=True)["synced"]
    client.hub = False  # the client restarted without auto-find
    for device in client.devices.values():
        device[1] = None
    state = usb.check(connect=True)
    assert "MANUAL HUB ADD,salon-hub:7575" in client.commands and state["synced"]
    usb.active = True
    state = usb.release()
    assert not usb.active and state["mine"] == 0 and client.commands.count("STOP USING,salon-hub.112") == 1


def test_without_a_client_nothing_is_tried():
    assert virtualhere.VirtualHere(None).check(connect=True) is None

    class NoClient(FakeClient):
        def find_client(self):
            return None

    client = NoClient()
    assert virtualhere.VirtualHere(client).check(connect=True) == {
        "client": False,
        "running": False,
        "hubs": [],
        "devices": [],
        "error": None,
    }
    assert client.commands == []


async def test_a_game_gets_the_controllers_before_it_starts_and_any_page_gets_them_too(tmp_path, steam_root):  # noqa: F811
    events = []
    client = FakeClient()
    original = client.command

    def command(exe, text):
        events.append(text)
        return original(exe, text)

    client.command = command
    system = FakeSteam(steam_root)
    system.open_link = lambda link: events.append(link)
    agent = Agent(
        Config("http://x", "t"),
        chrome.Chrome(tmp_path),
        None,
        desktop.StashFile(tmp_path / "s.json"),
        None,
        system,
        client,
    )

    async def nothing(*_args, **_kwargs):
        return False

    agent.chrome.quit = nothing
    agent._quit_mpv = nothing  # noqa: SLF001
    await agent.handle({"op": "steam", "action": "launch", "appid": 620})
    assert events.index("USE,salon-hub.112") < events.index("steam://rungameid/620")
    assert agent.usb.active and agent.usb.state["synced"]
    assert (await agent.state())["usb"]["mine"] == 3

    # Kept off by the house: nothing is taken.
    await agent.handle({"op": "usb", "keep": False, "skip": []})
    for device in client.devices.values():
        device[1] = None
    events.clear()
    await agent.usb_connect()
    assert not any(event.startswith("USE") for event in events) and not agent.usb.active
    for bad in ({"op": "usb", "keep": "yes"}, {"op": "usb", "skip": "Keyboard"}, {"op": "usb", "action": "steal"}):
        with pytest.raises(ValueError):
            await agent.handle(bad)
    connected = await agent.handle({"op": "usb", "action": "connect"})
    assert connected["synced"] and agent.usb.keep


# ---- Atalaya ---------------------------------------------------------------------------------


class UsbAgent:
    def __init__(self, ws):
        self.ws = ws
        self.orders = []

    async def run(self):
        async for message in self.ws:
            order = message.json()
            self.orders.append(order)
            result = {"synced": True, "mine": 3, "wanted": 3} if order["op"] == "usb" else {}
            if order["id"]:
                await self.ws.send_json({"type": "reply", "id": order["id"], "ok": True, "result": result})


async def connected(client, version=None):
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": version or pc.agent_version(), "macs": [], "state": {}})
    agent = UsbAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.1)
    return pc_id, agent, task, ws


async def test_the_pc_is_told_how_to_keep_the_controllers_and_the_page_can_take_them(world):  # noqa: F811
    client, pcs = world
    pc_id, agent, task, ws = await connected(client)
    assert {"id": 0, "op": "usb", "keep": True, "skip": []} in agent.orders
    settle = await client.put(
        f"/api/pc/{pc_id}", json={"usb_keep": False, "usb_skip": ["  Keyboard  "]}, headers=origin(client)
    )
    assert (await settle.json())["ok"]
    assert pcs.paired[pc_id].usb_skip == ["Keyboard"] and not pcs.paired[pc_id].usb_keep
    assert agent.orders[-1] | {"id": 0} == {"id": 0, "op": "usb", "keep": False, "skip": ["Keyboard"]}
    assert pcs.describe()["pcs"][0]["usb_skip"] == ["Keyboard"]
    for bad in ({"usb_keep": "no"}, {"usb_skip": "Keyboard"}, {"usb_skip": [1]}):
        assert (await client.put(f"/api/pc/{pc_id}", json=bad, headers=origin(client))).status == 400
    taken = await (await client.post(f"/api/pc/{pc_id}/usb", json={"action": "connect"}, headers=origin(client))).json()
    assert taken["usb"]["synced"] and agent.orders[-1]["action"] == "connect"
    assert (await client.post(f"/api/pc/{pc_id}/usb", json={"action": "x"}, headers=origin(client))).status == 400
    task.cancel()
    await ws.close()


async def test_an_older_agent_is_not_asked_about_virtualhere(world):  # noqa: F811
    client, _pcs = world
    pc_id, agent, task, ws = await connected(client, version="0.10.2")
    assert not any(order["op"] == "usb" for order in agent.orders)
    answer = await client.post(f"/api/pc/{pc_id}/usb", json={"action": "connect"}, headers=origin(client))
    assert answer.status == 400 and "updating" in (await answer.json())["error"]
    task.cancel()
    await ws.close()


def test_the_demo_pc_has_its_controllers_and_lets_them_go(hub):  # noqa: F811
    from atalaya_server.tools import Toolbox

    pcs = pc.demo_pcs(hub, Toolbox(hub).appliances)
    link = pcs.links["demo"]
    assert link.state["usb"]["synced"] and link.state["usb"]["mine"] == 3
    asyncio.run(link.ask("usb", action="release"))
    assert link.state["usb"]["mine"] == 0 and not link.state["usb"]["synced"]
    asyncio.run(link.ask("usb", action="connect"))
    assert link.state["usb"]["synced"]
