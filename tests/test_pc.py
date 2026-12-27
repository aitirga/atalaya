"""The Windows PC on the TV: pairing, its agent's socket, watching a stream and back as it was."""

import asyncio
import base64
import io
import json
import subprocess
import sys
import tarfile
from pathlib import Path

import pytest
from atalaya_server import pc, tv
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.tools import Toolbox
from test_assistant import WEB, origin

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "pc_agent"))
from atalaya_pc import chrome, desktop, power  # noqa: E402
from atalaya_pc.agent import Agent, http_to_ws, update_command  # noqa: E402
from atalaya_pc.config import Config  # noqa: E402

TV_ENTITY = "media_player.tv_salon"


@pytest.fixture
def hub(monkeypatch):
    monkeypatch.setattr(tv, "TV_WAKE_SECONDS", 0.5)
    monkeypatch.setattr(tv, "TV_WAKE_AGAIN_SECONDS", 0.2)
    monkeypatch.setattr(tv, "POLL_SECONDS", 0.01)
    monkeypatch.setattr(pc, "INPUT_WAIT_SECONDS", 0.2)
    monkeypatch.setattr(pc, "WAKE_SECONDS", 0.3)
    monkeypatch.setattr(pc, "NETWORK_WAKE_SECONDS", 0.1)
    return DemoHub()


@pytest.fixture
async def world(hub, tmp_path, aiohttp_client):
    app = create_app(hub, static_dir=WEB, language="es")
    pcs = pc.Pcs(hub, Toolbox(hub).appliances, tmp_path / "pcs.json")
    pc.setup(app, pcs)
    client = await aiohttp_client(app)
    return client, pcs


async def paired(client):
    """Pair a PC the way the install script does; its id and key."""
    code = (await (await client.post("/api/pc/pairing", json={}, headers=origin(client))).json())["code"]
    answer = await (await client.post("/api/pc/pair", json={"code": code, "name": "SALON-PC"})).json()
    return answer["id"], answer["token"]


class FakeAgent:
    """atalaya-pc as Atalaya sees it: says hello, then answers every order and keeps what it got."""

    def __init__(self, ws):
        self.ws = ws
        self.orders = []

    async def run(self):
        async for message in self.ws:
            order = message.json()
            self.orders.append(order)
            result = {"opened": True} if order["op"] == "open" else {"restored": 2}
            if order["op"] == "snapshot":
                result = {"jpeg": "QUJD"}
            await self.ws.send_json({"type": "reply", "id": order["id"], "ok": True, "result": result})


# ---- the package and the TV's input -------------------------------------------------------------


def test_the_agent_is_served_as_a_source_package_that_does_not_change_by_itself():
    name, body = pc.agent_package()
    version = pc.agent_version()
    assert name == f"atalaya_pc-{version}.tar.gz" and version != "0.0.0"
    with tarfile.open(fileobj=io.BytesIO(body)) as tar:
        names = tar.getnames()
    assert f"atalaya_pc-{version}/pyproject.toml" in names
    assert f"atalaya_pc-{version}/atalaya_pc/agent.py" in names
    assert not any("__pycache__" in item for item in names)
    assert pc.agent_package()[1] == body  # the same bytes every time


def test_the_pc_input_is_the_only_one_named_after_its_port(hub):
    item = next(a for a in Toolbox(hub).appliances() if a.kind == "tv")
    assert pc.guess_input(item, hub.states) == "HDMI 1"
    hub.states[TV_ENTITY]["a"]["source_list"] = ["HDMI 1", "HDMI 3", "Apple OTT"]
    assert pc.guess_input(item, hub.states) is None
    assert pc.inputs_of(item, hub.states) == ["HDMI 1", "HDMI 3"]


def test_the_pc_input_is_the_one_the_tv_names_after_a_pc(hub):
    """webOS names an HDMI input after the device it saw on it: «PC» wins over a bare port name."""
    item = next(a for a in Toolbox(hub).appliances() if a.kind == "tv")
    hub.states[TV_ENTITY]["a"]["source_list"] = [
        "Apple OTT",
        "Apps",
        "HDMI 4",
        "LG Gaming Portal",
        "Netflix",
        "PC",
        "PlayStation",
        "Switch2 Game Console",
    ]
    assert pc.guess_input(item, hub.states) == "PC"
    assert pc.inputs_of(item, hub.states) == ["HDMI 4", "PC", "PlayStation", "Switch2 Game Console"]


# ---- pairing ----------------------------------------------------------------------------------


async def test_a_one_time_code_pairs_a_pc_once(world):
    client, pcs = world
    answer = await (await client.post("/api/pc/pairing", json={}, headers=origin(client))).json()
    code = answer["code"]
    assert answer["command"].endswith(f"/pc/install.ps1?code={code} | iex")
    script = await (await client.get(f"/pc/install.ps1?code={code}")).text()
    assert f"$code = '{code}'" in script and f"/pc/{pc.agent_package()[0]}" in script and "__" not in script
    assert (
        await client.post("/api/pc/pair", json={"code": "000000" if code != "000000" else "1", "name": "x"})
    ).status == 403
    ok = await (await client.post("/api/pc/pair", json={"code": code, "name": "SALON-PC"})).json()
    assert ok["ok"] and len(ok["token"]) > 30
    assert (await client.post("/api/pc/pair", json={"code": code, "name": "SALON-PC"})).status == 403
    assert "ya no vale" in await (await client.get(f"/pc/install.ps1?code={code}")).text()
    described = pcs.describe()["pcs"][0]
    assert described["name"] == "SALON-PC" and described["input"] == "HDMI 1" and not described["online"]
    assert "token" not in described and ok["token"] not in (tmp := pcs.path.read_text()) and "SALON-PC" in tmp


async def test_the_page_alone_asks_for_a_code(world):
    client, _pcs = world
    assert (await client.post("/api/pc/pairing", json={}, headers={"Origin": "http://evil.example"})).status == 403


async def test_an_unknown_key_does_not_connect(world):
    client, _pcs = world
    with pytest.raises(Exception):  # noqa: B017 - aiohttp's handshake error
        await client.ws_connect("/api/pc/agent", headers={"Authorization": "Bearer nope"})


# ---- the agent ------------------------------------------------------------------------------


async def test_an_older_agent_is_told_to_update_from_here(world):
    client, pcs = world
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": "0.0.1", "macs": ["AA:BB:CC:DD:EE:FF"], "state": {}})
    order = await asyncio.wait_for(ws.receive_json(), 2)
    assert order["op"] == "update" and order["package"].endswith(f"/pc/{pc.agent_package()[0]}")
    with pytest.raises(pc.PcError, match="updating"):
        await pcs.watch(pc_id, "https://twitch.tv/lec", shield=True)
    assert pcs.describe()["pcs"][0]["online"] and pcs.paired[pc_id].macs == ["AA:BB:CC:DD:EE:FF"]
    package = await client.get(f"/pc/{pc.agent_package()[0]}")
    assert package.status == 200 and (await package.read()) == pc.agent_package()[1]
    await ws.close()
    await asyncio.sleep(0.05)
    assert not pcs.describe()["pcs"][0]["online"]


async def watching(client, hub, url="https://www.twitch.tv/esl_sc2"):
    """A paired PC with its agent connected, asked to put a stream on the TV; its id, agent and answer."""
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": [], "state": {}})
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)
    answer = await (await client.post(f"/api/pc/{pc_id}/watch", json={"url": url}, headers=origin(client))).json()
    return pc_id, (agent, task, ws), answer


async def test_a_tv_deaf_to_the_network_is_switched_on_through_the_apple_tv(world, hub, monkeypatch):
    # An LG switched off a moment ago ignores Wake-on-LAN; the Apple TV, woken, switches it on over HDMI-CEC.
    client, _pcs = world
    hub.states[TV_ENTITY]["s"] = "off"
    plain = hub._call_media_player

    def lg(entity_id, service, data):
        if entity_id == TV_ENTITY and service == "turn_on":
            return None
        plain(entity_id, service, data)
        if entity_id == "media_player.apple_tv_salon" and service == "turn_on":
            hub._update(TV_ENTITY, "on", source="Apple OTT", app_id="com.webos.app.hdmi2")

    monkeypatch.setattr(hub, "_call_media_player", lg)
    _pc_id, (agent, task, ws), answer = await watching(client, hub)
    assert answer["ok"] and answer["tv_on"] is True and answer["input"] == "HDMI 1"
    assert hub.states[TV_ENTITY]["s"] == "on" and hub.states[TV_ENTITY]["a"]["source"] == "HDMI 1"
    task.cancel()
    await ws.close()


async def test_a_tv_that_stays_off_gets_the_pc_when_it_is_switched_on_by_hand(world, hub, monkeypatch):
    client, pcs = world
    hub.states[TV_ENTITY]["s"] = "off"
    plain = hub._call_media_player

    def dead(entity_id, service, data):
        if service != "turn_on" or entity_id != TV_ENTITY:
            plain(entity_id, service, data)

    monkeypatch.setattr(hub, "_call_media_player", dead)
    pc_id, (agent, task, ws), answer = await watching(client, hub)
    assert answer["ok"] and answer["tv_on"] is False and answer["late"] is True
    assert agent.orders[-1]["op"] == "open"  # the stream opens on the PC anyway

    hub._update(TV_ENTITY, "on", source="Live TV", app_id="com.webos.app.livetv")  # its own remote
    for _ in range(50):
        await asyncio.sleep(0.02)
        if hub.states[TV_ENTITY]["a"]["source"] == "HDMI 1":
            break
    assert hub.states[TV_ENTITY]["a"]["source"] == "HDMI 1" and not pcs._late
    task.cancel()
    await ws.close()


async def test_going_back_stops_waiting_for_a_tv_that_stayed_off(world, hub, monkeypatch):
    client, pcs = world
    hub.states[TV_ENTITY]["s"] = "off"
    plain = hub._call_media_player
    monkeypatch.setattr(
        hub, "_call_media_player", lambda e, s, d: None if (e, s) == (TV_ENTITY, "turn_on") else plain(e, s, d)
    )
    pc_id, (agent, task, ws), answer = await watching(client, hub)
    assert answer["tv_on"] is False and pcs._late
    await client.post(f"/api/pc/{pc_id}/back", json={}, headers=origin(client))
    await asyncio.sleep(0.02)
    assert not pcs._late
    task.cancel()
    await ws.close()


async def test_the_pc_is_put_to_sleep_and_woken_again_when_it_is_put_on_the_tv(world, hub, tmp_path, monkeypatch):
    client, pcs = world
    monkeypatch.setattr(pc, "WAKE_SECONDS", 5.0)
    pc_id, token = await paired(client)
    hub.states[TV_ENTITY]["s"] = "on"
    sent = []
    call_service = hub.call_service

    async def through_home_assistant(domain, service, target, data):
        if domain == "wake_on_lan":
            sent.append((service, data["mac"]))
            return
        await call_service(domain, service, target, data)

    monkeypatch.setattr(hub, "call_service", through_home_assistant)
    card = {"name": "Realtek PCIe 2.5GbE", "mac": "AA:BB:CC:DD:EE:FF", "up": True, "wired": True}
    power_said = {"sleep": "s3", "cards": [{**card, "armed": True, "magic": True}]}
    hello = {
        "type": "hello",
        "version": pc.agent_version(),
        "macs": ["AA:BB:CC:DD:EE:FF"],
        "state": {"power": power_said},
    }
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json(hello)
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)
    assert json.loads((tmp_path / "pcs.json").read_text())["pcs"][0]["power"] == power_said

    answer = await (await client.post(f"/api/pc/{pc_id}/sleep", json={}, headers=origin(client))).json()
    assert answer["ok"] and answer["wakes"] and agent.orders[-1]["op"] == "sleep"
    task.cancel()
    await ws.close()  # its agent hangs up and sleeps
    await asyncio.sleep(0.05)
    seen = pcs.describe()["pcs"][0]
    assert not seen["online"] and seen["asleep"] and not seen["waking"] and seen["power"] == power_said
    refused = await client.post(f"/api/pc/{pc_id}/sleep", json={}, headers=origin(client))
    assert refused.status == 400

    # Putting it on the TV wakes it, and the page says it is waking until it connects.
    answer = await (await client.post(f"/api/pc/{pc_id}/show", json={}, headers=origin(client))).json()
    assert answer["ok"] and answer["woke"] and answer["input"] == "HDMI 1"
    assert sent == [("send_magic_packet", "AA:BB:CC:DD:EE:FF")]
    assert pcs.describe()["pcs"][0]["waking"]
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json(hello)
    await asyncio.sleep(0.05)
    seen = pcs.describe()["pcs"][0]
    assert seen["online"] and not seen["asleep"] and not seen["waking"]
    await ws.close()


async def test_putting_the_pc_to_sleep_switches_off_the_tv_showing_it_unless_told_not_to(world, hub):
    client, pcs = world
    pc_id, token = await paired(client)
    hello = {"type": "hello", "version": pc.agent_version(), "macs": [], "state": {}}

    async def asleep():
        ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
        await ws.send_json(hello)
        task = asyncio.create_task(FakeAgent(ws).run())
        await asyncio.sleep(0.05)
        answer = await (await client.post(f"/api/pc/{pc_id}/sleep", json={}, headers=origin(client))).json()
        task.cancel()
        await ws.close()
        await asyncio.sleep(0.05)
        return answer

    hub.states[TV_ENTITY]["s"] = "on"
    hub.states[TV_ENTITY]["a"]["source"] = "HDMI 1"  # showing the PC
    assert pcs.describe()["pcs"][0]["sleep_tv"]
    assert (await asleep())["tv"] == "off" and hub.states[TV_ENTITY]["s"] == "off"

    hub.states[TV_ENTITY]["s"] = "on"
    hub.states[TV_ENTITY]["a"]["source"] = "Netflix"  # somebody turned it to something else: left alone
    assert (await asleep())["tv"] is None and hub.states[TV_ENTITY]["s"] == "on"

    hub.states[TV_ENTITY]["a"]["source"] = "HDMI 1"
    settled = await client.put(f"/api/pc/{pc_id}", json={"sleep_tv": False}, headers=origin(client))
    assert settled.status == 200 and not pcs.paired[pc_id].sleep_tv
    assert (await asleep())["tv"] is None and hub.states[TV_ENTITY]["s"] == "on"
    assert (await client.put(f"/api/pc/{pc_id}", json={"sleep_tv": "no"}, headers=origin(client))).status == 400


async def test_a_pc_that_does_not_wake_is_said_so_and_the_page_can_read_its_input_on_the_tv(world, hub, monkeypatch):
    client, pcs = world
    monkeypatch.setattr(pc, "WAKE_SECONDS", 0.05)
    pc_id, token = await paired(client)
    item = pcs.paired[pc_id]
    item.macs, item.slept, item.input_app = ["AA:BB:CC:DD:EE:FF"], 1.0, "com.webos.app.hdmi1"

    async def through_home_assistant(domain, service, target, data):
        return None

    monkeypatch.setattr(hub, "call_service", through_home_assistant)
    seen = pcs.describe()["pcs"][0]
    # The TV's entity and the PC's input on it: the page reads from the TV's live state whether it shows the PC,
    # since an asleep PC sends nothing that would refresh on_tv.
    assert seen["media"] == TV_ENTITY and seen["input_app"] == "com.webos.app.hdmi1" and not seen["missed"]

    assert await pcs.wake(pc_id)
    assert pcs.describe()["pcs"][0]["waking"]
    await asyncio.sleep(1.2)  # looked at a second after its time is over
    seen = pcs.describe()["pcs"][0]
    assert not seen["waking"] and seen["missed"] and seen["asleep"]  # no more «Encendiendo…»: it did not wake

    hello = {"type": "hello", "version": pc.agent_version(), "macs": item.macs, "state": {}}
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json(hello)
    await asyncio.sleep(0.05)
    seen = pcs.describe()["pcs"][0]
    assert seen["online"] and not seen["missed"]
    await ws.close()


async def test_a_pc_that_cannot_be_woken_is_still_put_on_the_tv(world, hub, monkeypatch):
    client, pcs = world
    pc_id, _token = await paired(client)
    pcs.paired[pc_id].macs = ["AA:BB:CC:DD:EE:FF"]
    hub.states[TV_ENTITY]["s"] = "on"
    hub.states[TV_ENTITY]["a"]["source"] = "Netflix"  # the demo has no wake_on_lan: Home Assistant refuses
    answer = await (await client.post(f"/api/pc/{pc_id}/show", json={}, headers=origin(client))).json()
    assert answer["ok"] and not answer["woke"] and hub.states[TV_ENTITY]["a"]["source"] == "HDMI 1"


async def test_the_demo_pc_goes_to_sleep_and_comes_back_when_woken(hub, monkeypatch):
    monkeypatch.setattr(pc, "DEMO_WAKE_SECONDS", 0.05)
    pcs = pc.demo_pcs(hub, Toolbox(hub).appliances)
    await pcs.sleep("demo")
    await asyncio.sleep(1.1)
    seen = pcs.describe()["pcs"][0]
    assert not seen["online"] and seen["asleep"] and seen["power"]["cards"][0]["wired"]
    assert await pcs.wake("demo") and pcs.describe()["pcs"][0]["waking"]
    await asyncio.sleep(0.1)
    seen = pcs.describe()["pcs"][0]
    assert seen["online"] and not seen["asleep"] and not seen["waking"]


async def test_watching_puts_the_tv_on_the_pc_and_back_puts_it_as_it_was(world, hub):
    client, pcs = world
    pc_id, token = await paired(client)
    hub.states[TV_ENTITY]["s"] = "off"
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": [], "state": {}})
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)

    url = "https://www.twitch.tv/lolesports"
    answer = await (await client.post(f"/api/pc/{pc_id}/watch", json={"url": url}, headers=origin(client))).json()
    assert answer["ok"] and answer["tv_on"] and answer["input"] == "HDMI 1"
    assert agent.orders[-1] == {"id": agent.orders[-1]["id"], "op": "open", "url": url, "stash": True}
    assert hub.states[TV_ENTITY]["s"] == "on" and hub.states[TV_ENTITY]["a"]["source"] == "HDMI 1"
    assert pcs.paired[pc_id].before["on"] is False
    assert pcs.describe()["pcs"][0]["on_tv"] and pcs.describe()["pcs"][0]["before"]

    # One of Atalaya's own pages goes by the address the PC knows, and its picture is kept on while it is there.
    base = str(client.make_url("/")).rstrip("/")
    await pcs.show_page(pc_id, "/cancionero#tv")
    assert agent.orders[-1]["url"] == f"{base}/cancionero#tv"
    assert not await pcs.keep_page(pc_id, "/cancionero#tv")  # the PC does not say so yet
    pcs.links[pc_id].state["page"] = {"url": f"{base}/cancionero#tv"}
    assert await pcs.keep_page(pc_id, "/cancionero#tv") and agent.orders[-1]["op"] == "display"

    # A second stream keeps what the TV showed before the first.
    await client.post(f"/api/pc/{pc_id}/watch", json={"url": "https://youtu.be/x"}, headers=origin(client))
    assert pcs.paired[pc_id].before["on"] is False

    back = await (await client.post(f"/api/pc/{pc_id}/back", json={}, headers=origin(client))).json()
    assert back["ok"] and back["tv"] == "off" and back["pc"] == {"restored": 2}
    assert agent.orders[-1]["op"] == "restore" and agent.orders[-1]["close_chrome"] is True
    assert hub.states[TV_ENTITY]["s"] == "off" and pcs.paired[pc_id].before is None
    task.cancel()
    await ws.close()


async def test_showing_the_pc_puts_its_input_and_opens_nothing(world, hub):
    client, pcs = world
    pc_id, _token = await paired(client)
    hub.states[TV_ENTITY]["s"] = "on"
    hub.states[TV_ENTITY]["a"]["source"] = "Netflix"
    answer = await (await client.post(f"/api/pc/{pc_id}/show", json={}, headers=origin(client))).json()
    assert answer["ok"] and answer["tv_on"] and answer["input"] == "HDMI 1"
    assert hub.states[TV_ENTITY]["a"]["source"] == "HDMI 1" and pcs.describe()["pcs"][0]["on_tv"]
    assert pcs.paired[pc_id].before["source"] == "Netflix" and pcs.first() == pc_id


def test_the_demo_house_has_a_pc_on_its_tv_that_plays_what_it_is_told(hub):
    pcs = pc.demo_pcs(hub, Toolbox(hub).appliances)
    described = pcs.describe()["pcs"][0]
    assert described["online"] and described["tv"] and not described["state"].get("page")


async def test_a_console_that_takes_the_tv_just_after_is_sent_back_to_the_pc(world, hub, monkeypatch):
    """A PlayStation woken over HDMI-CEC with the TV pulls it to its input a moment after the PC's."""
    monkeypatch.setattr(pc, "HOLD_SECONDS", 5.0)
    client, pcs = world
    pc_id, token = await paired(client)
    hub.states[TV_ENTITY]["s"] = "off"
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": [], "state": {}})
    task = asyncio.create_task(FakeAgent(ws).run())
    await asyncio.sleep(0.05)

    url = "https://www.youtube.com/watch?v=x"
    answer = await (await client.post(f"/api/pc/{pc_id}/watch", json={"url": url}, headers=origin(client))).json()
    assert answer["shown"] and pcs.paired[pc_id].input_app == "com.webos.app.hdmi1"
    hub._update(TV_ENTITY, "on", source="PS5 Game Console", app_id="com.webos.app.hdmi3")  # noqa: SLF001
    for _ in range(200):
        await asyncio.sleep(0.01)
        if hub.states[TV_ENTITY]["a"]["app_id"] == "com.webos.app.hdmi1":
            break
    assert hub.states[TV_ENTITY]["a"]["app_id"] == "com.webos.app.hdmi1"

    # Back as it was stops holding: the TV is left where it is put.
    await client.post(f"/api/pc/{pc_id}/back", json={}, headers=origin(client))
    assert not pcs._holds  # noqa: SLF001
    task.cancel()
    await ws.close()


async def test_back_leaves_a_tv_somebody_changed_meanwhile(world, hub):
    client, pcs = world
    pc_id, _token = await paired(client)
    pcs.paired[pc_id].before = {"on": True, "source": "Apple OTT", "app_id": "com.webos.app.hdmi2"}
    hub.states[TV_ENTITY]["s"] = "on"
    hub.states[TV_ENTITY]["a"]["source"] = "Netflix"  # not the PC any more
    back = await (await client.post(f"/api/pc/{pc_id}/back", json={}, headers=origin(client))).json()
    assert back["tv"] is None and hub.states[TV_ENTITY]["a"]["source"] == "Netflix"


async def test_without_spoilers_the_remote_sends_only_known_jumps_speeds_and_boards(world):
    client, pcs = world
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": [], "state": {}})
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)

    async def post(path, body):
        return await client.post(f"/api/pc/{pc_id}/{path}", json=body, headers=origin(client))

    await post("watch", {"url": "https://www.youtube.com/watch?v=x", "shield": True})
    assert next(o for o in agent.orders if o["op"] == "open")["shield"] is True
    assert (await post("seek", {"seconds": 120})).status == 200
    seek, toast = agent.orders[-2:]
    assert seek["op"] == "seek" and seek["by"] == 120
    assert toast["op"] == "layer" and toast["data"] == {"view": "toast", "text": "+2 min"}
    assert (await post("speed", {"rate": 2})).status == 200
    assert agent.orders[-2]["rate"] == 2 and agent.orders[-1]["data"]["text"] == "2×"
    assert (await post("shield", {"on": False})).status == 200 and agent.orders[-1] == {
        "id": agent.orders[-1]["id"],
        "op": "shield",
        "on": False,
    }

    sent = len(agent.orders)
    for path, body in [
        ("seek", {"seconds": 45}),  # not one of the remote's jumps
        ("seek", {"seconds": 10.1}),
        ("seek", {"seconds": "10; alert(1)"}),
        ("seek", {"seconds": True}),
        ("speed", {"rate": 3}),
        ("speed", {"rate": True}),
        ("shield", {"on": "false"}),
        ("shield", {}),
        ("board", {"view": []}),
        ("board", {"view": "script"}),
        ("board", {"view": "table", "game": "lol"}),  # nothing to show: no briefing behind it
    ]:
        assert (await post(path, body)).status == 400, (path, body)
    assert len(agent.orders) == sent  # none of them reached the PC

    async def boards(body):
        return {"title": "LEC", "rows": [["1", "G2", "6-1"]]} if body["view"] == "table" else None

    pcs.boards = boards
    assert (await post("board", {"view": "table", "game": "lol", "text": "<b>hi</b>"})).status == 200
    assert agent.orders[-1]["data"] == {"view": "table", "title": "LEC", "rows": [["1", "G2", "6-1"]], "board": "now"}
    assert (await post("board", {"view": "hide"})).status == 200 and agent.orders[-1]["data"] == {"view": "hide"}
    task.cancel()
    await ws.close()


@pytest.mark.parametrize("version", ["0.4.0", "0.3.0", "0.2.2"])
async def test_the_board_of_what_is_on_screen_goes_to_the_tv_and_the_phone(world, version):
    client, pcs = world
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    playing = {"page": {"url": "https://www.twitch.tv/lvpes", "title": "Final", "video": {}}}
    await ws.send_json({"type": "hello", "version": version, "macs": [], "state": playing})
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)
    blocks = [{"kind": "note", "text": "Al mejor de cinco."}]
    asked = []

    async def boards(body):
        asked.append(body)
        if body.get("view") != "now":
            return None
        shot = await body["snapshot"]()
        board = {"title": "Superliga", "blocks": blocks, "shot": shot}
        return {"title": "Superliga", "rows": [["1", "KOI", "6-1"]], "blocks": blocks, "board": board}

    pcs.boards = boards
    sent = await client.post(
        f"/api/pc/{pc_id}/board", json={"view": "now", "page": {"url": "x"}}, headers=origin(client)
    )
    answer = await sent.json()
    assert sent.status == 200 and answer["shown"] and answer["board"]["title"] == "Superliga"
    said = asked[-1]
    assert said["page"] == {"url": "https://www.twitch.tv/lvpes", "title": "Final"}  # the PC's, never the phone's
    assert said["address"] == "127.0.0.1" and said["fresh"] is False
    layer = next(order for order in reversed(agent.orders) if order["op"] == "layer")["data"]
    if version == "0.4.0":
        assert answer["board"]["shot"] == "QUJD" and any(order["op"] == "snapshot" for order in agent.orders)
    else:
        assert answer["board"]["shot"] is None and not any(order["op"] == "snapshot" for order in agent.orders)
    if version == "0.2.2":  # an agent still updating draws only tables
        assert layer == {"view": "table", "title": "Superliga", "rows": [["1", "KOI", "6-1"]], "board": "now"}
    else:
        assert layer == {"view": "board", "title": "Superliga", "blocks": blocks, "board": "now"}  # «Tabla»'s

    async def refused(body):
        return {"error": "no_ai"}

    pcs.boards = refused
    told = await client.post(f"/api/pc/{pc_id}/board", json={"view": "now"}, headers=origin(client))
    assert told.status == 400 and (await told.json())["error"] == "no_ai"
    assert pc.draws_blocks("0.3.1") and pc.draws_blocks("1.0") and not pc.draws_blocks("0.2.9")
    assert not pc.draws_blocks("") and not pc.draws_blocks("x.y") and pc.at_least("0.4.0", (0, 4))
    task.cancel()
    await ws.close()


async def test_nothing_playing_has_no_board(world):
    client, pcs = world
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": [], "state": {"page": None}})
    task = asyncio.create_task(FakeAgent(ws).run())
    await asyncio.sleep(0.05)
    told = await client.post(f"/api/pc/{pc_id}/board", json={"view": "now"}, headers=origin(client))
    assert told.status == 400 and (await told.json())["error"] == "nothing_playing"
    task.cancel()
    await ws.close()


def test_the_layer_draws_a_board_only_from_known_blocks():
    board = {
        "view": "board",
        "title": "LEC",
        "blocks": [
            {
                "kind": "table",
                "title": "x" * 99,
                "columns": ["V-D", "Pts", "Dif", "Más"],
                "rows": [{"rank": "1", "team": "<b>G2</b>" * 20, "cells": ["8-1"] * 5, "mark": "x", "followed": "yes"}]
                * 30,
            },
            {"kind": "bracket", "matches": [{"a": "G2", "b": "KC", "score": "3-1", "winner": "a", "followed": True}]},
            {"kind": "html", "text": "<script>"},
            "nonsense",
        ],
    }
    script = chrome.layer_script(board)
    data = json.loads(script.rsplit("window.__atalayaLayer(", 1)[1].removesuffix(")"))
    table, bracket = data["blocks"]
    assert len(table["rows"]) == 20 and len(table["columns"]) == 3 and len(table["rows"][0]["cells"]) == 3
    assert len(table["title"]) == 60 and len(table["rows"][0]["team"]) == 40
    assert table["rows"][0]["mark"] == "none" and table["rows"][0]["followed"] is False
    assert bracket["matches"][0] == {
        "round": "",
        "date": "",
        "a": "G2",
        "b": "KC",
        "score": "3-1",
        "winner": "a",
        "followed": True,
    }
    assert "view === 'board'" in chrome.LAYER_JS


def test_the_demo_pc_follows_the_speed_and_the_shield(hub):
    pcs = pc.demo_pcs(hub, Toolbox(hub).appliances)
    link = pcs.links["demo"]
    asyncio.run(link.ask("open", url="https://www.youtube.com/watch?v=x", shield=True))
    asyncio.run(link.ask("speed", rate=2.0))
    page = pcs.describe()["pcs"][0]["state"]["page"]
    assert page["shield"] and page["video"]["rate"] == 2.0 and "duration" not in page["video"]
    asyncio.run(link.ask("layer", data={"view": "board", "title": "LEC", "blocks": [], "board": "today"}))
    assert pcs.describe()["pcs"][0]["state"]["page"]["layer"] == "today"  # «Hoy» on the TV: its tile pressed
    asyncio.run(link.ask("layer", data={"view": "toast", "text": "→ 1:00"}))
    assert pcs.describe()["pcs"][0]["state"]["page"]["layer"] == "today"  # a toast leaves the board where it is
    asyncio.run(link.ask("layer", data={"view": "hide"}))
    assert pcs.describe()["pcs"][0]["state"]["page"]["layer"] is None


async def test_only_web_links_and_known_orders(world):
    client, _pcs = world
    pc_id, _token = await paired(client)
    bad = await client.post(f"/api/pc/{pc_id}/watch", json={"url": "file:///C:/x"}, headers=origin(client))
    assert bad.status == 400
    assert (await client.post(f"/api/pc/{pc_id}/media", json={"action": "rm"}, headers=origin(client))).status == 400
    assert (await client.post(f"/api/pc/{pc_id}/key", json={"key": "a"}, headers=origin(client))).status == 400
    # Not connected, and no MAC to wake it with.
    off = await client.post(f"/api/pc/{pc_id}/watch", json={"url": "https://twitch.tv/x"}, headers=origin(client))
    assert off.status == 400 and "wake" in (await off.json())["error"]


# ---- the agent's own logic ------------------------------------------------------------------------


class FakeDesktop:
    def __init__(self, windows, focus):
        self.list = windows
        self.fg = focus
        self.calls = []

    def windows(self):
        return list(self.list)

    def monitor(self, rect):
        """The TV at the origin and a monitor on its left; nothing past them."""
        x = 0 if rect is None else (rect[0] + rect[2]) // 2
        if 0 <= x < 1920:
            return desktop.Monitor((0, 0, 1920, 1080), (0, 0, 1920, 1040), True)
        return desktop.Monitor((-2560, 0, 0, 1440), (-2560, 0, 0, 1400), False) if -2560 <= x < 0 else None

    def visible(self, hwnd):
        return True

    def eligible(self, hwnd):
        return hwnd != 99  # a tool window

    def exists(self, hwnd):
        return hwnd != 3  # closed meanwhile

    def pid(self, hwnd):
        return next(w.pid for w in self.list if w.hwnd == hwnd)

    def foreground(self):
        return self.fg

    def minimize(self, hwnd):
        self.calls.append(("min", hwnd))

    def place(self, window):
        self.calls.append(("place", window.hwnd, window.show))

    def raise_(self, hwnd):
        self.calls.append(("raise", hwnd))

    def focus(self, hwnd):
        self.calls.append(("focus", hwnd))


def win(hwnd, title="Doc", show=desktop.SW_SHOWNORMAL, pid=None, cls="Notepad"):
    return desktop.Window(hwnd=hwnd, pid=pid or hwnd * 10, title=title, cls=cls, show=show, normal=(0, 0, 800, 600))


def test_a_stash_keeps_what_is_open_and_restore_puts_it_back_in_order():
    windows = [
        win(1, "Excel", desktop.SW_SHOWMAXIMIZED),
        win(2, "Already down", desktop.SW_SHOWMINIMIZED),
        win(3, "Closed later"),
        win(4, "Chrome (Atalaya)", pid=777),
        win(5, "", cls="Shell_TrayWnd"),
        win(99, "Tool"),
        win(6, "Notes"),
    ]
    fake = FakeDesktop(windows, focus=6)
    kept = desktop.stash(fake, skip_pids={777})
    assert [w.hwnd for w in kept.windows] == [1, 2, 3, 6] and kept.focus == 6
    assert [c for c in fake.calls if c[0] == "min"] == [("min", 1), ("min", 3), ("min", 6)]  # 2 was already down
    fake.calls.clear()
    assert desktop.restore(fake, kept) == 3
    # Bottom of the pile first, minimised ones placed but not raised, the focus given back last.
    assert fake.calls == [
        ("place", 6, desktop.SW_SHOWNORMAL),
        ("raise", 6),
        ("place", 2, desktop.SW_SHOWMINIMIZED),
        ("place", 1, desktop.SW_SHOWMAXIMIZED),
        ("raise", 1),
        ("focus", 6),
    ]


def test_a_second_stash_does_not_forget_the_first_and_survives_a_restart(tmp_path):
    first = desktop.Stash([win(1), win(2)], focus=2)
    second = desktop.Stash([win(5), win(1)], focus=5)
    merged = desktop.merge(first, second)
    assert [w.hwnd for w in merged.windows] == [5, 1, 2] and merged.focus == 2
    kept = desktop.StashFile(tmp_path / "stash.json")
    kept.save(merged)
    assert kept.load() == merged
    kept.save(None)
    assert kept.load() is None


async def test_a_chrome_just_started_is_asked_for_full_screen_until_it_stays(tmp_path, monkeypatch):
    """It turns the first request down, then drops the second at once: the third one stays."""
    monkeypatch.setattr(chrome, "FULLSCREEN_SETTLE_SECONDS", 0)
    pause = asyncio.sleep
    monkeypatch.setattr(chrome.asyncio, "sleep", lambda _s: pause(0))
    browser = chrome.Chrome(tmp_path)
    answers = iter([True, False, True, False, True, True])  # ready, refused, yes, dropped, yes, kept
    asked = []

    async def evaluate(script, gesture=False):
        asked.append(script)
        return next(answers)

    monkeypatch.setattr(browser, "evaluate", evaluate)
    assert await browser._play_fullscreen()  # noqa: SLF001
    assert len(asked) == 6 and asked[-1] == "!!document.fullscreenElement"


def test_the_agent_only_runs_known_media_actions_and_web_links(tmp_path):
    assert "v.muted = !v.muted" in chrome.media_script("mute")
    with pytest.raises(ValueError):
        chrome.media_script("document.cookie")
    assert http_to_ws("http://homeassistant.local:8099/") == "ws://homeassistant.local:8099/api/pc/agent"
    agent = Agent(Config("http://x", "t"), chrome.Chrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    with pytest.raises(ValueError):
        asyncio.run(agent.handle({"op": "open", "url": "javascript:alert(1)"}))
    with pytest.raises(ValueError):
        asyncio.run(agent.handle({"op": "update", "package": "x'; rm -rf"}))
    with pytest.raises(ValueError):
        asyncio.run(agent.handle({"op": "format"}))


def test_the_shield_and_the_layer_are_fixed_scripts_that_take_only_data():
    # A jump: a whole number of seconds within an hour, landing short of the end; the answer has no length.
    script = chrome.seek_script(600)
    assert "v.currentTime + (600)" in script and "Math.min(" in script and "duration - 3" in script
    assert "duration:" not in chrome._STATE and "remaining" not in chrome._STATE  # noqa: SLF001
    for bad in (3601, -3601, 1.5, True, "10"):
        with pytest.raises(ValueError):
            chrome.seek_script(bad)
    assert "v.playbackRate = 2.0" in chrome.speed_script(2.0)
    with pytest.raises(ValueError):
        chrome.speed_script(16.0)
    # The layer: known views only, cut to size, the data a JSON literal drawn with textContent.
    with pytest.raises(ValueError):
        chrome.layer_script({"view": "html"})
    rows = [[f"<img src=x onerror=alert({i})>" * 3] * 9 for i in range(30)]
    script = chrome.layer_script({"view": "table", "title": "x" * 99, "rows": rows})
    data = json.loads(script.rsplit("window.__atalayaLayer(", 1)[1].removesuffix(")"))
    assert len(data["rows"]) == 24 and len(data["rows"][0]) == 6 and len(data["rows"][0][0]) == 40
    assert len(data["title"]) == 60 and "innerHTML" not in chrome.LAYER_JS.split("//", 1)[1].split("\n", 1)[1]
    # Which of the remote's boards it is: «now» («Tabla») or «today» («Hoy»), kept by the page for the state.
    assert data["board"] is None
    named = chrome.layer_script({"view": "board", "title": "LEC", "board": "today"})
    assert '"board": "today"' in named and '"board": null' in chrome.layer_script({"view": "board", "board": "<x>"})
    assert chrome.LAYER_JS.count("window.__atalayaBoard = data.board || null") == 2  # «table» and «board»
    assert chrome.LAYER_JS.count("window.__atalayaBoard = null") == 2  # the end, and hiding
    assert "__atalayaBoard" in chrome.SHOWN_JS
    # The shield hides everything but the marked video, whatever the site calls its parts.
    shield = chrome.shield_script()
    assert "body * { visibility: hidden !important; }" in chrome.SHIELD_CSS and json.dumps(chrome.SHIELD_CSS) in shield
    assert "requestFullscreen" not in shield


def test_the_agent_checks_the_new_orders(tmp_path):
    agent = Agent(Config("http://x", "t"), chrome.Chrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    for order in (
        {"op": "seek", "by": "10"},
        {"op": "speed", "rate": 3},
        {"op": "speed", "rate": True},
        {"op": "shield", "on": "no"},
        {"op": "layer", "data": {"view": "x"}},
    ):
        with pytest.raises(ValueError):
            asyncio.run(agent.handle(order))


def test_the_updater_is_started_by_windows_not_as_a_child_of_the_agent():
    """A child dies with the scheduled task's job when the agent quits; a WMI process does not."""
    command = update_command("http://ha.local:8099/pc/atalaya_pc-0.2.0.tar.gz", uv="C:\\uv.exe")
    assert command[:2] == ["powershell", "-NoProfile"] and "Invoke-CimMethod" in command[-1]
    encoded = command[-1].split("-EncodedCommand ", 1)[1].split("'", 1)[0]
    script = base64.b64decode(encoded).decode("utf-16-le")
    assert "tool install --force 'http://ha.local:8099/pc/atalaya_pc-0.2.0.tar.gz'" in script
    assert script.endswith("Start-ScheduledTask -TaskName 'Atalaya PC'")
    # Windows starts the task every minute: not while uv replaces its files.
    assert script.index("!$_.Repetition.Interval") < script.index("tool install")
    assert "$p.ReturnValue" in command[-1] and "$p.ProcessId" in command[-1]


async def test_the_agent_answers_then_hangs_up_sleeps_and_dials_again_once_awake(tmp_path, monkeypatch):
    agent = Agent(Config("http://x", "t"), chrome.Chrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    monkeypatch.setattr("atalaya_pc.agent.SLEEP_AFTER_SECONDS", 0.01)
    monkeypatch.setattr("atalaya_pc.agent.RESUME_SECONDS", 0.01)
    if sys.platform != "win32":
        with pytest.raises(OSError, match="Windows"):
            await agent.handle({"op": "sleep"})
    slept = []

    def sleep():
        slept.append(agent.awake.is_set())  # nothing is dialled while it sleeps

    monkeypatch.setattr(power, "can_sleep", lambda: None)
    monkeypatch.setattr(power, "sleep", sleep)

    class Socket:
        closed = False

        async def close(self):
            self.closed = True

    agent._ws = socket = Socket()  # noqa: SLF001
    assert await agent.handle({"op": "sleep"}) == {"sleeping": True}
    assert not slept and not socket.closed  # the answer goes first
    await asyncio.wait_for(agent._sleeping, 2)  # noqa: SLF001
    assert socket.closed and slept == [False] and agent.awake.is_set()


def test_the_network_cards_that_can_wake_the_pc_come_first():
    out = (
        '\ufeff[{"name":"Intel Wi-Fi 6E AX211","mac":"11-22-33-44-55-66","up":true,"wired":false,"magic":"Enabled",'
        '"armed":false},{"name":"Realtek PCIe 2.5GbE","mac":"AA-BB-CC-DD-EE-FF","up":true,"wired":true,'
        '"magic":"Disabled","armed":true}]'
    )
    cards = power.parse_cards(out)
    wired = {"name": "Realtek PCIe 2.5GbE", "mac": "AA:BB:CC:DD:EE:FF", "up": True, "wired": True, "armed": True}
    assert cards[0] == {**wired, "magic": False, "saving": []}
    assert cards[1]["magic"] is True and not cards[1]["wired"]
    alone = power.parse_cards('{"name":"One","mac":"x","up":true,"wired":true,"magic":null,"armed":true}')
    assert alone[0]["magic"] is None
    # Read from the driver's registry when PowerShell may not ask the card (no administrator).
    registry = power.parse_cards(
        '{"name":"R","mac":"x","up":true,"wired":true,"magic":"1","armed":true,"saving":"*EEE"}'
    )
    assert registry[0]["magic"] is True and registry[0]["saving"] == ["EEE"]
    off = power.parse_cards('[{"name":"R","mac":"x","magic":"0","saving":["*EEE","EnableGreenEthernet"]}]')[0]
    assert off["magic"] is False and off["saving"] == ["EEE", "EnableGreenEthernet"]
    assert power.parse_cards("not json") == [] and power.parse_cards("") == [] and power.parse_cards("[1]") == []
    if sys.platform != "win32":
        assert power.report() is None and power.sleep_kind() is None


async def test_failed_updater_keeps_the_agent_connected(tmp_path, monkeypatch):
    agent = Agent(Config("http://x", "t"), chrome.Chrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))

    def failed(command, **kwargs):
        assert kwargs["check"]
        raise subprocess.CalledProcessError(1, command)

    monkeypatch.setattr(subprocess, "run", failed)
    with pytest.raises(OSError, match="updater"):
        await agent.handle({"op": "update", "package": "http://ha/pc/atalaya_pc-0.2.1.tar.gz"})
    assert not agent.quit.is_set() and not agent.updating


async def test_no_successful_jump_or_speed_without_video(tmp_path, monkeypatch):
    browser = chrome.Chrome(tmp_path)

    async def empty(script, gesture=False):
        return None

    monkeypatch.setattr(browser, "evaluate", empty)
    with pytest.raises(chrome.ChromeError):
        await browser.seek(10)
    with pytest.raises(chrome.ChromeError):
        await browser.speed(2)
    assert browser.rate == 1


def test_video_actions_on_a_page_with_a_preview():
    """Run the injected scripts against two media elements, including the last seconds and replay."""
    script = """
        const assert = require('node:assert/strict');
        const window = globalThis;
        const video = () => ({
          paused: true, readyState: 4, duration: 100, currentTime: 99, seekable: {length: 0},
          closest: () => null, hasAttribute: () => false, pause() { this.paused = true; }, play() { this.paused = false; }
        });
        const preview = video(), main = video();
        const document = {querySelectorAll: () => [preview, main]};
        main.paused = false;
        (async () => {
    """
    script += f"""
        main.volume = preview.volume = 0.1;
        main.muted = true;
        await {chrome.media_script("full_volume")};
        assert.equal(main.volume, 1);
        assert.equal(main.muted, true);
        assert.equal(preview.volume, 0.1);
        await {chrome.media_script("pause")};
        assert.equal(main.paused, true);
        window.__atalayaShield = {{video: () => main, mark() {{}}}};
        {chrome.seek_script(10)};
        assert.equal(main.currentTime, 99);
        {chrome.seek_script(-10)};
        assert.equal(main.currentTime, 89);
        {chrome.seek_script(600)};
        assert.equal(main.currentTime, 97);
        assert.equal(preview.currentTime, 99);
        let target;
        main.closest = () => ({{seekTo: (time, allowSeek) => target = [time, allowSeek]}});
        {chrome.seek_script(-30)};
        assert.deepEqual(target, [67, true]);
        window.__atalayaEnded = true;
        let view = 'end';
        window.__atalayaLayer = data => view = data.view;
        await {chrome.media_script("play_pause")};
        assert.equal(main.paused, false);
        assert.equal(window.__atalayaEnded, false);
        assert.equal(view, 'hide');
        }})();
    """
    subprocess.run(["node", "-"], input=script, text=True, check=True, timeout=10)  # noqa: S603, S607


async def test_skipping_ads_is_a_setting_of_the_pc_told_to_its_agent(world):
    client, pcs = world
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": [], "state": {}})
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)
    assert {"op": "ads", "skip": True}.items() <= agent.orders[0].items()  # on by default, said on connecting
    assert pcs.describe()["pcs"][0]["skip_ads"] is True

    put = await client.put(f"/api/pc/{pc_id}", json={"skip_ads": False}, headers=origin(client))
    assert put.status == 200 and agent.orders[-1]["op"] == "ads" and agent.orders[-1]["skip"] is False
    assert pcs.paired[pc_id].skip_ads is False and '"skip_ads": false' in pcs.path.read_text()
    bad = await client.put(f"/api/pc/{pc_id}", json={"skip_ads": "yes"}, headers=origin(client))
    assert bad.status == 400
    task.cancel()
    await ws.close()


async def test_upscaling_is_a_setting_of_the_pc_that_restarts_its_chrome_only_when_changed(world):
    client, pcs = world
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": [], "state": {}})
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)
    told = next(order for order in agent.orders if order["op"] == "upscale")
    assert told["on"] is True and "now" not in told  # on connecting: for the next Chrome, not the one on screen
    assert pcs.describe()["pcs"][0]["upscale"] is True

    put = await client.put(f"/api/pc/{pc_id}", json={"upscale": False}, headers=origin(client))
    assert put.status == 200
    assert {"op": "upscale", "on": False, "now": True}.items() <= agent.orders[-1].items()
    assert pcs.paired[pc_id].upscale is False and '"upscale": false' in pcs.path.read_text()
    assert pcs.paired[pc_id].skip_ads is True  # the other setting is left alone
    bad = await client.put(f"/api/pc/{pc_id}", json={"upscale": 1}, headers=origin(client))
    assert bad.status == 400
    task.cancel()
    await ws.close()


async def test_the_player_is_a_setting_of_the_pc_told_to_its_agent(world):
    client, pcs = world
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": [], "state": {}})
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.05)
    assert {"op": "player", "name": "chrome"}.items() <= next(o for o in agent.orders if o["op"] == "player").items()
    put = await client.put(f"/api/pc/{pc_id}", json={"player": "mpv"}, headers=origin(client))
    assert put.status == 200 and agent.orders[-1]["op"] == "player" and agent.orders[-1]["name"] == "mpv"
    assert agent.orders[-1]["now"] is True  # what is on screen moves to it now
    assert pcs.describe()["pcs"][0]["player"] == "mpv" and '"player": "mpv"' in pcs.path.read_text()
    bad = await client.put(f"/api/pc/{pc_id}", json={"player": "vlc"}, headers=origin(client))
    assert bad.status == 400
    task.cancel()
    await ws.close()


def test_chrome_starts_with_the_switch_that_keeps_it_from_upscaling_only_when_asked(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(chrome, "chrome_path", lambda: Path("chrome.exe"))
    monkeypatch.setattr(chrome.subprocess, "Popen", lambda args, **_kw: started.append(args))
    browser = chrome.Chrome(tmp_path / "profile")
    browser._start("https://www.twitch.tv/x")  # noqa: SLF001
    browser.upscale = False
    browser._start("https://www.twitch.tv/x")  # noqa: SLF001
    assert "--disable_vp_super_resolution" not in started[0] and "--disable_vp_auto_hdr" not in started[0]
    assert {"--disable_vp_super_resolution", "--disable_vp_auto_hdr"} <= set(started[1])
    assert started[1][-1] == "https://www.twitch.tv/x"
    assert "--disable-backgrounding-occluded-windows" in started[0]  # it keeps playing behind its twin


class TwinChrome(chrome.Chrome):
    """One of Atalaya's two Chromes: says what its GPU does, plays a video and writes down what it is asked."""

    def __init__(self, profile, port=chrome.PORT, upscaling=True, done=None):
        super().__init__(profile, port)
        self.upscaling, self.done, self.page, self.video = upscaling, [] if done is None else done, None, None
        self.twins = {}

    def twin(self):
        other = super().twin()
        if other.port not in self.twins:
            self.twins[other.port] = TwinChrome(other.profile, other.port, other.upscale, self.done)
            self.twins[other.port].twins = {self.port: self}
        found = self.twins[other.port]
        found.upscale, found.skip_ads = self.upscale, self.skip_ads
        return found

    async def gpu(self):
        return {"name": "NVIDIA GeForce RTX 4080", "nvidia": True, "upscaling": self.upscaling}

    async def state(self):
        return self.page and {**self.page, "video": self.video and dict(self.video)}

    async def cookies(self):
        return [{"name": "SID", "value": "x", "domain": ".youtube.com"}]

    async def pids(self):
        return {self.port}

    async def quit(self):
        self.done.append(("quit", self.port))
        self.page = None
        return True

    async def start_hushed(self, url, shield, cookies):
        self.done.append(("start", self.port, url, shield, cookies[0]["name"]))
        self.upscaling = self.upscale  # started with the switches now wanted
        self.page = {"url": url, "shield": shield}
        self.video = {"time": 0.0, "paused": False, "live": False, "muted": True}
        return {"url": url}

    async def go(self, silent, play):
        self.done.append(("go", self.port, silent, play, self.video["time"]))
        return True

    async def evaluate(self, script, gesture=False):
        if script == chrome.WHERE_JS:  # the video on screen moves on each time it is asked
            self.video["time"] += 0.5
            return {"time": self.video["time"], "paused": self.video["paused"]}
        if script == chrome.CUED_JS:
            return True
        if script.startswith("(() => {\n      const v ="):  # cue_script
            self.done.append(("cue", self.port, round(float(script.split("seekTo(")[1].split(",")[0]), 1)))
            self.video["time"], self.video["paused"] = float(script.split("seekTo(")[1].split(",")[0]), True
        return None


class Screen:
    """Windows' side: which windows are held on top."""

    def __init__(self):
        self.pinned = set()

    def windows_of(self, pids):
        return [pid * 10 for pid in pids]

    def topmost(self, hwnd, on):
        (self.pinned.add if on else self.pinned.discard)(hwnd)

    def exists(self, hwnd):
        return True

    def focus(self, hwnd):
        self.focused = hwnd


async def test_changing_upscaling_hands_over_to_a_twin_chrome_lined_up_behind_the_one_on_screen(tmp_path, monkeypatch):
    monkeypatch.setattr("atalaya_pc.agent.LEAD_SECONDS", 2.0)
    browser = TwinChrome(tmp_path / "chrome")
    screen = Screen()
    agent = Agent(Config("http://x", "t"), browser, screen, desktop.StashFile(tmp_path / "s.json"))
    assert await agent.handle({"op": "upscale", "on": True, "now": True}) == {"upscale": True, "restarting": False}
    assert await agent.handle({"op": "upscale", "on": False}) == {"upscale": False, "restarting": False}
    assert browser.done == []  # said on connecting: the Chrome on screen is left alone

    url = "https://www.youtube.com/watch?v=abc"
    browser.page = {"url": url, "shield": True}
    browser.video = {"time": 1234.5, "paused": False, "live": False, "muted": False}
    browser.rate = 1.0
    assert (await agent.handle({"op": "upscale", "on": False, "now": True}))["restarting"] is True
    await agent._restarting  # noqa: SLF001
    twin = agent.chrome
    assert twin.port == chrome.PORT + 1 and twin.profile.name == "chrome-2" and twin.upscale is False
    assert browser.done[0] == ("start", twin.port, url, True, "SID")  # signed in as the one on screen
    assert browser.done[1] == ("cue", twin.port, 1236.5)  # paused ahead of it, by the lead
    go = browser.done[2]
    assert go[:4] == ("go", twin.port, False, True) and go[4] == 1236.5  # its sound, and it plays
    assert browser.done[3] == ("quit", chrome.PORT)  # the old one closes over it, only then
    assert screen.pinned == set() and screen.focused == twin.port * 10  # held on top meanwhile
    state = await agent.upscaling()
    assert state["wanted"] is False and state["chrome"] is False and state["restarting"] is False

    browser.done.clear()  # a live stream: both at the live edge, nothing to line up; back to the first profile
    twin.video = {"time": 99.0, "paused": False, "live": True, "muted": True}
    await agent.handle({"op": "upscale", "on": True, "now": True})
    await agent._restarting  # noqa: SLF001
    assert agent.chrome is browser and browser.upscaling is True
    assert [step[0] for step in browser.done] == ["start", "go", "quit"]
    assert browser.done[1][2:4] == (True, False)  # muted as it was, and already playing

    with pytest.raises(ValueError):
        await agent.handle({"op": "upscale", "on": "yes"})
    for bad in (-1, True, "10", 3 * 24 * 3600):
        with pytest.raises(ValueError):
            chrome.cue_script(bad)


async def test_a_twin_whose_page_never_gets_a_video_leaves_the_one_on_screen(tmp_path, monkeypatch):
    monkeypatch.setattr("atalaya_pc.agent.TAKEOVER_SECONDS", 0.05)
    monkeypatch.setattr("atalaya_pc.agent.POLL_SECONDS", 0.01)
    browser = TwinChrome(tmp_path / "chrome")
    agent = Agent(Config("http://x", "t"), browser, Screen(), desktop.StashFile(tmp_path / "s.json"))
    browser.page = {"url": "https://www.youtube.com/watch?v=abc", "shield": False}
    browser.video = {"time": 10.0, "paused": False, "live": False, "muted": False}
    twin = browser.twin()

    async def broken(url, shield, cookies):
        twin.page, twin.video = {"url": url, "shield": shield}, None
        return {"url": url}

    twin.start_hushed = broken
    await agent.handle({"op": "upscale", "on": False, "now": True})
    await agent._restarting  # noqa: SLF001
    assert agent.chrome is browser  # the one on screen stays, and only the twin is closed
    assert ("quit", twin.port) in browser.done and ("quit", browser.port) not in browser.done


async def test_the_agent_starts_on_the_twin_that_is_running_or_was_used_last(tmp_path):
    first = chrome.Chrome(tmp_path / "chrome")
    twin = first.twin()
    assert (twin.profile.name, twin.port) == ("chrome-2", chrome.PORT + 1)
    assert (twin.twin().profile, twin.twin().port) == (first.profile, first.port)
    first.port = twin.port = 1  # nothing listens there: neither is running
    assert await first.current() is first  # never used either
    (twin.profile).mkdir(parents=True)
    (twin.profile / "Local State").write_text("{}")
    picked = await first.current()
    assert picked.profile == twin.profile
    await picked.close_session()


def test_the_hush_and_cue_scripts_keep_the_twin_silent_and_paused_where_asked():
    assert "__atalayaSpeak" in chrome.HUSH_JS and "HTMLMediaElement.prototype" in chrome.HUSH_JS
    cue = chrome.cue_script(12.345)
    assert "seekTo(12.35, true)" in cue and "pauseVideo" in cue
    silent = chrome.go_script(True, False)
    assert "__atalayaSpeak?.(true)" in silent and "playVideo" not in silent
    assert "playVideo" in chrome.go_script(False, True)


def test_the_ads_script_presses_only_youtubes_skip_and_blocks_nothing(tmp_path):
    script = chrome.ads_script(True)
    assert "window.__atalayaSkipAds = true" in script and "ytp-skip-ad-button" in script
    assert "window.__atalayaSkipAds = false" in chrome.ads_script(False)
    assert "currentTime" not in script and "playbackRate" not in script  # an ad is skipped, never fast-forwarded
    browser = chrome.Chrome(tmp_path)
    with pytest.raises(ValueError):
        asyncio.run(browser.ads("no"))


def test_the_quality_is_raised_to_the_best_and_said_without_words():
    assert "const ensure = true;" in chrome.quality_script(True)
    assert "const ensure = false;" in chrome.quality_script(False) and "setPlaybackQualityRange" in chrome.QUALITY_JS
    assert chrome.quality_said({"now": "1080p60", "best": "1080p60", "max": True}) == "1080p60 ✓"
    assert chrome.quality_said({"now": "720p", "best": "1080p60", "max": False}) == "720p → 1080p60"
    assert chrome.quality_said(None) == "" and chrome.quality_said({"now": ""}) == ""
    script = chrome.layer_script({"view": "board", "title": "x", "blocks": [], "quality": "1080p60 ✓" * 9})
    data = json.loads(script.rsplit("window.__atalayaLayer(", 1)[1].removesuffix(")"))
    assert len(data["quality"]) == 40 and "data.quality" in chrome.LAYER_JS


def test_the_agent_takes_a_snapshot_when_asked(tmp_path):
    agent = Agent(Config("http://x", "t"), chrome.Chrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))

    async def snapshot():
        return "QUJD"

    agent.chrome.snapshot = snapshot
    assert asyncio.run(agent.handle({"op": "snapshot"})) == {"jpeg": "QUJD"}
    assert chrome.SNAPSHOT_WIDTH >= 1280 and chrome.MAX_SNAPSHOT < 256 * 1024


# ---- the experimental mpv player ------------------------------------------------------------------


class FakeMpv:
    """mpv's JSON IPC on a Unix socket: properties, the commands the agent sends, and an event in between."""

    def __init__(self, path):
        self.path = path
        self.props = {
            "pid": 4242,
            "pause": False,
            "mute": False,
            "time-pos": 75.5,
            "duration": 3600.0,
            "speed": 1.0,
            "eof-reached": False,
            "video-params/h": 1080,
            "display-height": 2160,
            "media-title": "LVP Superliga",
        }
        self.commands = []
        self.server = None

    async def start(self):
        self.server = await asyncio.start_unix_server(self._client, path=self.path)

    async def _client(self, reader, writer):
        line = await reader.readline()
        message = json.loads(line)
        command, request = message["command"], message["request_id"]
        self.commands.append(command)
        writer.write(b'{"event":"property-change","name":"x"}\n')  # mpv's events share the pipe
        answer = {"request_id": request, "error": "success"}
        if command[0] == "get_property":
            if command[1] in self.props and self.props[command[1]] is not None:
                answer["data"] = self.props[command[1]]
            else:
                answer["error"] = "property unavailable"
        elif command[0] == "cycle":
            self.props[command[1]] = not self.props[command[1]]
        elif command[0] == "set_property":
            self.props[command[1]] = command[2]
        elif command[0] == "seek" and command[2].startswith("relative"):
            self.props["time-pos"] += command[1]
        elif command[0] == "quit":
            self.server.close()
        writer.write(json.dumps(answer).encode() + b"\n")
        await writer.drain()
        writer.close()


@pytest.fixture
def short_socket():
    # A Unix socket's path is short (about 100 bytes): pytest's tmp_path is too long on a Mac.
    import tempfile

    folder = tempfile.mkdtemp(prefix="mpv", dir="/tmp")
    yield str(Path(folder) / "s")


async def test_mpv_is_driven_through_its_ipc_and_never_says_how_long_a_video_is(short_socket):
    from atalaya_pc.mpv import Mpv, is_channel

    fake = FakeMpv(short_socket)
    await fake.start()
    player = Mpv(short_socket)
    player.url = "https://www.youtube.com/watch?v=abc"
    page = await player.state()
    assert page["title"] == "LVP Superliga" and page["player"] == "mpv" and page["shield"] is False
    video = page["video"]
    assert video["live"] is False and video["time"] == 75.5 and video["height"] == 1080 and video["screen"] == 2160
    assert "duration" not in video and "remaining" not in video
    assert (await player.media("play_pause"))["paused"] is True
    assert (await player.media("mute"))["muted"] is True
    assert (await player.media("full_volume"))["muted"] is True
    assert fake.props["volume"] == 100
    assert (await player.seek(-30))["time"] == 45.5
    assert (await player.speed(2.0))["rate"] == 2.0
    for bad in (3601, True, "10"):
        with pytest.raises(ValueError):
            await player.seek(bad)
    with pytest.raises(ValueError):
        await player.media("quit")
    fake.props["duration"] = None  # a live stream
    assert (await player.state())["video"]["live"] is True
    assert is_channel("https://www.twitch.tv/lvpes") and not is_channel("https://www.twitch.tv/videos/123")
    assert await player.quit() is True and ["quit"] in fake.commands


async def test_an_mpv_that_does_not_answer_ties_up_nothing(short_socket, monkeypatch):
    # mpv busy opening a video (yt-dlp, the upscaler) can take its time to answer: each question gives up
    # whole after its seconds, without a thread left reading, so the agent can still reconnect and work.
    from atalaya_pc import mpv as mpv_mod

    held = []

    async def silent(reader, writer):
        held.append(writer)  # listens, never answers

    server = await asyncio.start_unix_server(silent, path=short_socket)

    def no_threads(*_args, **_kwargs):
        raise AssertionError("mpv's IPC must not block a thread")

    monkeypatch.setattr(asyncio, "to_thread", no_threads)
    player = mpv_mod.Mpv(short_socket)
    started = asyncio.get_running_loop().time()
    for _ in range(40):  # more than a thread pool holds
        with pytest.raises(mpv_mod.MpvError, match="not answering"):
            await player.call("get_property", "time-pos", seconds=0.05)
    assert asyncio.get_running_loop().time() - started < 10
    server.close()

    # Windows: the same conversation over a named pipe, through the event loop's pipe connection.
    fake = FakeMpv(short_socket)
    await fake.start()
    loop = asyncio.get_running_loop()

    async def pipe_connection(factory, path):
        return await loop.create_unix_connection(factory, path)

    monkeypatch.setattr(mpv_mod.sys, "platform", "win32")
    monkeypatch.setattr(loop, "create_pipe_connection", pipe_connection, raising=False)
    assert await mpv_mod.Mpv(short_socket).get("media-title") == "LVP Superliga"


class OpeningChrome(TwinChrome):
    """Atalaya's Chrome, writing down the links it is asked to open."""

    async def open(self, url, shield=False):
        self.done.append(("open", url, shield))
        self.page = {"url": url, "shield": shield}
        return {"url": url}


class ScriptedChrome(OpeningChrome):
    """Also writes down the scripts it runs on its page."""

    async def evaluate(self, script, gesture=False):
        self.done.append(("script", script))


async def test_changing_the_player_moves_what_is_on_screen_there_at_the_same_moment(
    tmp_path, short_socket, monkeypatch
):
    from atalaya_pc import agent as agent_mod
    from atalaya_pc.mpv import Mpv

    fake = FakeMpv(short_socket)
    browser = ScriptedChrome(tmp_path, upscaling=True)
    agent = Agent(Config("http://x", "t"), browser, None, desktop.StashFile(tmp_path / "s.json"))
    agent.mpv = Mpv(short_socket)
    started = []

    def start(exe, args, url):
        started.append((exe, args, url))
        agent.mpv.url = url
        asyncio.get_running_loop().create_task(fake.start())

    monkeypatch.setattr(agent.mpv, "start", start)
    monkeypatch.setattr(agent_mod, "mpv_exe", lambda: Path("C:/mpv/mpv.exe"))
    url = "https://www.youtube.com/watch?v=abc"
    await agent.handle({"op": "player", "name": "mpv"})
    await agent.open(url, stash=False, shield=True)  # a match without spoilers, in mpv
    assert not any(arg.startswith("--start=") for arg in started[0][1])
    await agent._slot  # noqa: SLF001
    assert (await agent.state())["page"]["shield"] is True  # still without spoilers: the phone and «Hoy» know it

    moved = await agent.handle({"op": "player", "name": "chrome", "now": True})
    assert moved == {"player": "chrome", "mpv": True, "moving": True}
    await agent._moving  # noqa: SLF001
    assert ["quit"] in fake.commands and ("open", url, True) in browser.done  # with its shield, in Chrome
    resumed = [step[1] for step in browser.done if step[0] == "script"]
    assert resumed and "jump(75.5)" in resumed[-1]  # where mpv was, in the player's own count
    again = await agent.handle({"op": "player", "name": "chrome", "now": True})
    assert again["moving"] is False  # already there

    browser.video = {"time": 600.0, "paused": False, "live": False, "muted": False}  # and back to mpv
    assert (await agent.handle({"op": "player", "name": "mpv", "now": True}))["moving"] is True
    await agent._moving  # noqa: SLF001
    assert started[-1][2] == url and "--start=600.0" in started[-1][1]
    await agent.mpv.quit()


async def test_in_mpv_mode_youtube_and_twitch_open_in_mpv_and_the_remote_follows_it(
    tmp_path, short_socket, monkeypatch
):
    from atalaya_pc import agent as agent_mod
    from atalaya_pc.mpv import Mpv

    fake = FakeMpv(short_socket)
    browser = OpeningChrome(tmp_path, upscaling=True)
    agent = Agent(Config("http://x", "t"), browser, None, desktop.StashFile(tmp_path / "s.json"))
    agent.mpv = Mpv(short_socket)
    started = []

    def start(exe, args, url):
        started.append((exe, args, url))
        agent.mpv.url = url
        asyncio.get_running_loop().create_task(fake.start())

    monkeypatch.setattr(agent.mpv, "start", start)
    monkeypatch.setattr(agent_mod, "mpv_exe", lambda: None)
    assert await agent.handle({"op": "player", "name": "mpv"}) == {"player": "mpv", "mpv": False, "moving": False}
    with pytest.raises(ValueError):
        await agent.handle({"op": "player", "name": "vlc"})
    await agent.open("https://www.twitch.tv/lvpes", stash=False)  # not installed: Chrome, as before
    assert started == [] and ("open", "https://www.twitch.tv/lvpes", False) in browser.done

    monkeypatch.setattr(agent_mod, "mpv_exe", lambda: Path("C:/mpv/mpv.exe"))
    browser.done.clear()
    opened = await agent.open("https://www.twitch.tv/lvpes", stash=False)
    assert opened["player"] == "mpv" and started[0][2] == "https://www.twitch.tv/lvpes"
    assert ("quit", chrome.PORT) in browser.done  # Chrome goes away: one player on screen
    assert any(arg.startswith("--ytdl-format=") and "1080" in arg for arg in started[0][1])
    await agent._slot  # noqa: SLF001
    assert ["script-message", "aji-slot", "1011"] in fake.commands  # the Performance slot, upscaling being on
    state = await agent.state()
    assert state["page"]["player"] == "mpv" and state["player"] == {"wanted": "mpv", "mpv": True}

    await agent.handle({"op": "media", "action": "play_pause"})
    assert fake.props["pause"] is True
    assert await agent.handle({"op": "shield", "on": True}) == {"shield": False}
    shown = []

    async def show(data):
        shown.append(data)
        return data.get("view") != "hide"

    monkeypatch.setattr(agent.painter, "show", show)
    fake.props["container-fps"] = 60.0
    assert await agent.handle({"op": "layer", "data": {"view": "toast", "text": "→ 1:23:00"}}) == {"shown": True}
    await agent.handle({"op": "layer", "data": {"view": "table", "title": "LEC", "rows": [["1", "G2"]]}})
    assert shown[-1]["quality"] == "1080p60"  # what mpv plays, as Chrome's boards say it
    assert await agent.handle({"op": "layer", "data": {"view": "hide"}}) == {"shown": False}
    with pytest.raises(ValueError):
        await agent.handle({"op": "layer", "data": {"view": "page"}})  # what Chrome would refuse

    async def snapshot():
        return "frame"

    monkeypatch.setattr(agent.painter, "snapshot", snapshot)
    assert await agent.handle({"op": "snapshot"}) == {"jpeg": "frame"}  # mpv's picture for the AI: Chrome is closed
    agent.painter.board = "today"
    assert (await agent.state())["page"]["layer"] == "today"  # «Hoy» over mpv: the phone presses its tile
    assert await agent.handle({"op": "upscale", "on": False, "now": True}) == {"upscale": False, "restarting": False}
    assert fake.commands[-1] == ["script-message", "aji-slot", "0"]  # at once, nothing started again

    browser.done.clear()
    await agent.open("https://example.com/page", stash=False)  # not YouTube or Twitch: Chrome, and mpv goes
    assert ["quit"] in fake.commands and ("open", "https://example.com/page", False) in browser.done


class Process:
    """A started mpv's process: it goes only when ended, or when told to quit if it listens."""

    def __init__(self):
        self.code = None
        self.pid = 4242

    def poll(self):
        return self.code

    def kill(self):
        self.code = 1


async def test_an_mpv_too_busy_to_answer_is_ended_when_closed(short_socket, monkeypatch):
    # Upscaling at full tilt, mpv did not answer on its pipe in time: it was taken for closed and played on
    # behind Chrome, both heard at once. The mpv started here is ended when it does not go.
    from atalaya_pc import mpv as mpv_mod

    async def silent(reader, writer):
        await asyncio.sleep(5)

    server = await asyncio.start_unix_server(silent, path=short_socket)
    monkeypatch.setattr(mpv_mod, "QUIT_SECONDS", 0.3)
    player = mpv_mod.Mpv(short_socket)
    player.process, player.url = Process(), "https://www.youtube.com/watch?v=abc"
    process = player.process
    assert await player.quit() is True
    assert process.code == 1 and player.process is None and player.url is None
    server.close()


class DroppingMpv(FakeMpv):
    """An mpv whose upscaler does not keep up: it loses most of its frames."""

    def __init__(self, path, lost_each_look):
        super().__init__(path)
        self.lost = 0
        self.lost_each_look = lost_each_look
        self.props.update({"video-params/w": 1920, "container-fps": 60.0, "frame-drop-count": 0})

    async def _client(self, reader, writer):
        self.lost += self.lost_each_look
        self.props["frame-drop-count"] = self.lost
        await super()._client(reader, writer)


async def test_an_upscaler_the_card_cannot_keep_up_with_is_turned_off_and_not_asked_again(
    tmp_path, short_socket, monkeypatch
):
    from atalaya_pc import agent as agent_mod
    from atalaya_pc.mpv import Mpv

    fake = DroppingMpv(short_socket, lost_each_look=20)
    await fake.start()
    agent = Agent(Config("http://x", "t"), OpeningChrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    agent.mpv = Mpv(short_socket)
    agent.painter.mpv = agent.mpv
    agent.mpv.url = "https://www.youtube.com/watch?v=abc"
    shown = []

    async def show(data):
        shown.append(data)
        return True

    monkeypatch.setattr(agent.painter, "show", show)
    monkeypatch.setattr(agent_mod, "GUARD_SETTLE_SECONDS", 0)
    monkeypatch.setattr(agent_mod, "GUARD_SECONDS", 0.05)
    await agent._mpv_upscale(True)  # noqa: SLF001
    assert ["script-message", "aji-slot", "1011"] in fake.commands
    await asyncio.wait_for(agent._guard, 5)  # noqa: SLF001
    assert fake.commands[-1] == ["script-message", "aji-slot", "0"]
    assert shown and "no llega" in shown[-1]["text"]
    assert agent._too_much == 1920 * 1080 * 60.0  # noqa: SLF001

    fake.commands.clear()
    await agent._mpv_upscale(True)  # the next video, as heavy: not asked again  # noqa: SLF001
    assert fake.commands[-1] == ["script-message", "aji-slot", "0"]
    assert agent._guard.done()  # nothing to watch  # noqa: SLF001
    await agent._mpv_upscale(True, by_hand=True)  # turned on by hand: tried again  # noqa: SLF001
    assert fake.commands[-1] == ["script-message", "aji-slot", "1011"]
    agent._guard.cancel()  # noqa: SLF001

    # One that keeps up loses nothing and is left on.
    steady = DroppingMpv(short_socket + "2", lost_each_look=0)
    await steady.start()
    agent.mpv = Mpv(short_socket + "2")
    agent.mpv.url = "https://www.youtube.com/watch?v=abc"
    agent._too_much = None  # noqa: SLF001
    await agent._mpv_upscale(True)  # noqa: SLF001
    await asyncio.sleep(0.4)
    assert (await agent.upscaling())["recent_drops"] == 0
    assert not agent._guard.done() and ["script-message", "aji-slot", "0"] not in steady.commands  # noqa: SLF001
    agent._guard.cancel()  # noqa: SLF001


async def test_the_layer_is_laid_over_mpv_as_a_picture_and_taken_away(tmp_path, short_socket):
    from atalaya_pc.mpv import Mpv
    from atalaya_pc.painter import OVERLAY, Painter

    fake = FakeMpv(short_socket)
    await fake.start()
    painter = Painter(tmp_path / "chrome-layer", Mpv(short_socket))
    painter.folder = tmp_path
    bgra = bytes((0, 0, 80, 80)) * (4 * 2)
    await painter._lay({"x": 10, "y": 20, "width": 4, "height": 2, "bgra": bgra})  # noqa: SLF001
    add = fake.commands[-1]
    assert add[:4] == ["overlay-add", OVERLAY, 10, 20] and add[5:] == [0, "bgra", 4, 2, 16]
    assert Path(add[4]).read_bytes() == bgra
    await painter._lay(None)  # nothing shows: taken away  # noqa: SLF001
    assert fake.commands[-1] == ["overlay-remove", OVERLAY]


async def test_the_snapshot_in_mpv_is_of_its_video_alone_and_none_without_a_picture(tmp_path, short_socket):
    from atalaya_pc.mpv import Mpv
    from atalaya_pc.painter import Painter

    fake = FakeMpv(short_socket)
    await fake.start()
    painter = Painter(tmp_path / "chrome-layer", Mpv(short_socket))
    painter.folder = tmp_path
    assert await painter.snapshot() is None  # mpv wrote no frame (nothing playing yet): no snapshot, and no error
    shot = fake.commands[-1]
    assert shot[0] == "screenshot-to-file" and shot[2] == "video"  # the video alone, never the layer laid over it
    assert not list(tmp_path.glob("atalaya-snapshot*"))


async def test_the_painter_says_which_board_it_laid_over_mpv(tmp_path, short_socket, monkeypatch):
    from atalaya_pc.mpv import Mpv
    from atalaya_pc.painter import OVERLAY, Painter

    fake = FakeMpv(short_socket)
    await fake.start()
    painter = Painter(tmp_path / "chrome-layer", Mpv(short_socket))
    painter.folder = tmp_path
    drawn = []

    async def ready(screen):
        return None

    async def draw(data, scale):  # what the painter's page shows once `data` is drawn, as _draw reads it
        drawn.append(data)
        view = (data or {}).get("view")
        if view == "hide":
            return None
        board = data.get("board") if view == "board" else painter.board
        return {"x": 0, "y": 0, "width": 1, "height": 1, "bgra": bytes(4), "board": board}

    monkeypatch.setattr(painter, "_ready", ready)
    monkeypatch.setattr(painter, "_draw", draw)
    assert await painter.show({"view": "board", "title": "LEC", "blocks": [], "board": "now"})
    assert painter.board == "now"  # «Tabla» on the TV
    await painter.show({"view": "toast", "text": "→ 1:00"})
    assert painter.board == "now"  # a toast over it changes nothing
    painter._later.cancel()  # noqa: SLF001
    await painter.show({"view": "hide"})
    assert painter.board is None and fake.commands[-1] == ["overlay-remove", OVERLAY]
    await painter.show({"view": "board", "title": "Hoy", "blocks": [], "board": "today"})
    await painter.close()  # mpv gone: nothing on the TV
    assert painter.board is None


def test_twitchs_gates_are_pressed_and_a_channel_not_live_is_said():
    assert "content-classification-gate-overlay-start-watching-button" in chrome.GATE_JS
    assert "player-overlay-mature-accept" in chrome.GATE_JS
    assert "home-offline-carousel" in chrome._BLOCKED and "'offline'" in chrome._BLOCKED  # noqa: SLF001


async def test_scaler_persists_across_taps_and_reconnect_and_switches_to_mpv_in_one_order(world):
    client, pcs = world
    pc_id, token = await paired(client)
    path = f"/api/pc/{pc_id}"
    assert pcs.describe()["pcs"][0]["scaler"] == "auto"
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    hello = {"type": "hello", "version": pc.agent_version(), "state": {}}
    await ws.send_json(hello)
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    try:
        put = await client.put(path, json={"scaler": "performance", "upscale": True}, headers=origin(client))
        assert put.status == 200
        assert {"op": "upscale", "mode": "performance", "player": "mpv", "now": True}.items() <= agent.orders[
            -1
        ].items()
        assert pcs.describe()["pcs"][0]["player"] == "mpv"
        off = await client.put(path, json={"upscale": False}, headers=origin(client))
        assert off.status == 200
        assert agent.orders[-1]["mode"] == "performance" and not agent.orders[-1]["on"]
        bad = await client.put(path, json={"scaler": "foo", "upscale": True}, headers=origin(client))
        assert bad.status == 400
        assert not pcs.paired[pc_id].upscale and '"scaler": "performance"' in pcs.path.read_text()
    finally:
        task.cancel()
        await ws.close()
    async with client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"}) as ws:
        await ws.send_json(hello)
        orders = [await ws.receive_json(timeout=3) for _ in range(3)]
        assert {"op": "upscale", "mode": "performance", "on": False}.items() <= orders[1].items()
        assert orders[2]["name"] == "mpv"


async def test_auto_steps_down_from_balanced_to_performance_then_reports_natural(tmp_path, short_socket, monkeypatch):
    from atalaya_pc import agent as agent_mod
    from atalaya_pc.mpv import Mpv

    fake = DroppingMpv(short_socket, lost_each_look=20)
    fake.props["container-fps"] = 25.0
    await fake.start()
    agent = Agent(Config("http://x", "t"), OpeningChrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    agent.mpv = Mpv(short_socket)
    agent.mpv.url = "https://www.youtube.com/watch?v=abc"
    agent.player = "mpv"

    async def show(data):
        return True

    monkeypatch.setattr(agent.painter, "show", show)
    monkeypatch.setattr(agent_mod, "GUARD_SETTLE_SECONDS", 0)
    monkeypatch.setattr(agent_mod, "GUARD_SECONDS", 0.025)
    await agent.handle({"op": "upscale", "on": True, "mode": "auto", "now": True})
    await asyncio.wait_for(agent._guard, 4)
    assert [cmd[2] for cmd in fake.commands if cmd[0] == "script-message"] == ["1010", "1011", "0"]
    status = await agent.upscaling()
    assert status["applied"] == "natural" and status["limited"] and status["mode"] == "auto"
    with pytest.raises(ValueError):
        await agent.handle({"op": "upscale", "on": True, "mode": "other"})
    await agent.mpv.quit()


async def test_mpv_switch_to_vsr_reopens_on_d3d11_at_same_position_and_tap_clears_filter(
    tmp_path, short_socket, monkeypatch
):
    from atalaya_pc import agent as agent_mod
    from atalaya_pc.mpv import Mpv

    fake = FakeMpv(short_socket)
    fake.props.update({"video-params/h": 720, "pause": True, "mute": True, "speed": 1.5})
    await fake.start()
    agent = Agent(Config("http://x", "t"), OpeningChrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    agent.mpv = Mpv(short_socket)
    agent.player = "mpv"
    agent.mpv.url = "https://www.youtube.com/watch?v=abc"
    started = []

    def start(exe, args, url):
        started.append(args)
        agent.mpv.url = url
        asyncio.get_running_loop().create_task(fake.start())

    async def warm():
        return None

    monkeypatch.setattr(agent.painter, "warm", warm)
    monkeypatch.setattr(agent.mpv, "start", start)
    monkeypatch.setattr(agent_mod, "mpv_exe", lambda: Path("C:/mpv/mpv.exe"))
    assert (await agent.handle({"op": "upscale", "on": True, "mode": "vsr", "now": True}))["restarting"]
    await agent._moving
    await agent._slot
    assert {
        "--start=75.5",
        "--mute=yes",
        "--pause",
        "--speed=1.5",
        "--gpu-api=d3d11",
        "--hwdec=d3d11va",
        "--no-config",
    } <= set(started[0])
    assert ["vf", "set", "@vsr:d3d11vpp=scale=3.000000:scaling-mode=nvidia"] in fake.commands
    assert not any(cmd[0] == "script-message" for cmd in fake.commands)
    await agent.handle({"op": "upscale", "on": False, "now": True})
    assert len(started) == 1 and fake.commands[-1] == ["vf", "set", ""]
    assert (await agent.upscaling())["applied"] == "natural"
    await agent.mpv.quit()
    await agent.painter.chrome.close_session()


@pytest.fixture
def model_home(monkeypatch, tmp_path):
    from atalaya_pc import agent as agent_mod
    from atalaya_pc import scalers

    home = tmp_path / "animejanai"
    (home / "onnx").mkdir(parents=True)
    for name in (*scalers.CUSTOM.values(), scalers.TEMPORAL):
        (home / "onnx" / (name + ".onnx")).touch()
    (home / "animejanai.conf").write_text("[slot_1]\nprofile_name=Personal\n")
    monkeypatch.setattr(agent_mod, "mpv_exe", lambda: tmp_path / "mpv.exe")
    return home


async def test_remote_models_at_60_switch_in_place_and_leave_personal_profiles_alone(
    tmp_path, model_home, short_socket, monkeypatch
):
    from atalaya_pc import agent as agent_mod
    from atalaya_pc import scalers
    from atalaya_pc.mpv import Mpv

    fake = DroppingMpv(short_socket, lost_each_look=0)
    fake.props["pause"] = True
    fake.props["glsl-shaders"] = ["personal.glsl"]
    fake.props["vf"] = [{"name": "animejanai", "label": "aji", "params": {"slot": "1002"}}, {"name": "other"}]
    await fake.start()
    agent = Agent(Config("http://x", "t"), OpeningChrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    agent.mpv = Mpv(short_socket)
    agent.mpv.url = "https://www.youtube.com/watch?v=abc"
    agent.player = "mpv"

    async def choose(mode):
        await agent.handle({"op": "upscale", "on": True, "mode": mode, "now": True})

    assert set((await agent.upscaling())["models"]) == set(pc.MPV_SCALERS)
    for mode, slot in [
        ("auto", "21"),
        ("balanced", "1010"),
        ("performance_sharp", "22"),
        ("detail", "22"),
        ("temporal", "24"),
        ("performance", "1011"),
        ("balanced_sharp", "21"),
    ]:
        await choose(mode)
        assert fake.commands[-1] == ["script-message", "aji-slot", slot]
        expected = ["personal.glsl"]
        if mode == "detail":
            assert (model_home / scalers.SHADER).read_bytes() == scalers.DETAIL
            expected.append(str(model_home / scalers.SHADER))
        assert fake.props["glsl-shaders"] == expected
        assert (await agent.upscaling())["applied"] == ("balanced_sharp" if mode == "auto" else mode)
    assert fake.props["vf"][1] == {"name": "other"}
    assert fake.props["pause"] and fake.props["time-pos"] == 75.5
    assert sum(c[:2] == ["set_property", "vf"] for c in fake.commands) == 1
    assert (model_home / "animejanai.conf").read_text() == "[slot_1]\nprofile_name=Personal\n"
    conf = (model_home / scalers.PROFILE).read_text()
    for mode, model in scalers.CUSTOM.items():
        assert f"[slot_{scalers.SLOTS[mode]}]" in conf and f"chain_1_model_1_name={model}" in conf
    assert "gameup" not in conf.lower()
    assert "chain_1_temporal_fix_before_upscale=yes" in conf
    assert f"chain_1_temporal_fix_model={scalers.TEMPORAL}" in conf
    assert f"chain_1_model_1_name={scalers.CUSTOM['performance_sharp']}" in conf.split("[slot_24]")[1]

    async def show(data):
        return True

    monkeypatch.setattr(agent.painter, "show", show)
    monkeypatch.setattr(agent_mod, "GUARD_SETTLE_SECONDS", 0)
    monkeypatch.setattr(agent_mod, "GUARD_SECONDS", 0.02)
    fake.props["pause"] = False
    fake.lost_each_look = 20
    fake.commands.clear()
    for mode, first in [("auto", "21"), ("detail", "22"), ("temporal", "24")]:
        fake.commands.clear()
        await choose(mode)
        await asyncio.wait_for(agent._guard, 5)
        assert [cmd[2] for cmd in fake.commands if cmd[0] == "script-message"] == [first, "22", "1011", "0"]
        assert fake.props["glsl-shaders"] == ["personal.glsl"]
    (model_home / "onnx" / (scalers.TEMPORAL + ".onnx")).unlink()
    assert "temporal" not in (await agent.upscaling())["models"]
    await agent.mpv.quit()


@pytest.mark.parametrize("mode", pc.MPV_SCALERS)
async def test_each_remote_model_selects_mpv_and_chrome_clears_the_choice(world, mode):
    client, pcs = world
    pc_id, _ = await paired(client)
    item = pcs.settle(pc_id, {"scaler": mode, "upscale": True})
    assert (item.player, item.scaler) == ("mpv", mode)
    pcs.settle(pc_id, {"player": "chrome"})
    assert (item.player, item.scaler) == ("chrome", "auto")


async def test_retired_upscaler_preferences_migrate_without_enabling_upscaling(world):
    client, pcs = world
    pc_id, _ = await paired(client)
    item = pcs.paired[pc_id]
    item.upscale, item.scaler, item.player = False, "gameup", "mpv"
    pcs.changed()
    pcs._load()
    restored = pcs.paired[pc_id]
    assert (restored.upscale, restored.scaler, restored.player) == (False, "auto", "mpv")
    with pytest.raises(pc.PcError, match="unknown scaler"):
        pcs.settle(pc_id, {"scaler": "gameup"})


def test_retire_gameup_keeps_custom_models_and_settings(model_home, monkeypatch):
    from atalaya_pc import scalers

    exe = model_home.parent / "mpv.exe"
    model = model_home / "onnx/2x-GameUp_TSCUNET_Atalaya_fp16io.onnx"
    old = model_home / "atalaya-v1.conf"
    old.write_text(f"[slot_23]\nchain_1_model_1_name={model.stem}\n[slot_25]\nprofile_name=Personal\n")
    model.write_bytes(b"custom weights")
    cache = model.with_suffix(".timing.cache")
    cache.touch()
    scalers.retire_gameup(exe)
    assert model.exists() and cache.exists() and old.exists()
    assert "gameup" not in scalers.available(exe)
    from unittest.mock import Mock

    digest = Mock()
    digest.hexdigest.return_value = "c9bd986b260bc77427ce4a5648d4b6c5066de7b93b98b76806bb9095361c2a2a"
    monkeypatch.setattr(scalers.hashlib, "file_digest", lambda *_: digest)
    scalers.retire_gameup(exe)
    scalers.retire_gameup(exe)
    assert not model.exists() and not cache.exists() and old.exists()
    # The unmodified file generated by 0.9.2 is disposable.
    ini = "[global]\nconfig_version=3\nbackend=CUDA\nlogging=yes\nnative=yes\n"
    for key, name in scalers.CUSTOM.items():
        ini += f"\n[slot_{scalers.SLOTS[key]}]\nprofile_name=Atalaya {key}\nchain_1_model_1_name={name}\n"
    old.write_bytes(
        (
            ini
            + f"\n[slot_23]\nprofile_name=Atalaya gameup\nchain_1_model_1_name={model.stem}\nchain_1_model_1_frames=5\n"
        ).encode()
    )
    scalers.retire_gameup(exe)
    assert not old.exists()
    assert (model_home / "animejanai.conf").exists()


# --- the pointer, kept off the video ---------------------------------------------------------------


def test_a_pointer_left_still_over_the_video_goes_to_the_corner_and_a_moving_one_is_left_alone():
    from atalaya_pc.pointer import Keeper, Look

    corner = (3839, 2159)
    keeper = Keeper(still_seconds=3)
    assert keeper.steps(0, Look((1920, 1080), True, corner)) == []  # just seen: it may be someone's
    assert keeper.steps(2, Look((1920, 1080), True, corner)) == []
    assert keeper.steps(4, Look((1920, 1080), True, corner)) == [corner]  # still for 4 s: put away
    assert keeper.steps(6, Look(corner, False, corner)) == []  # hidden there by the player: done

    keeper = Keeper(still_seconds=3)
    for second, x in enumerate(range(100, 1100, 100)):  # someone moving the mouse
        assert keeper.steps(second * 2, Look((x, 500), True, corner)) == []
    assert keeper.steps(30, Look((900, 500), True, corner)) == []  # it was moved at 18 s, then rested
    assert keeper.steps(40, Look((900, 500), False, corner)) == []  # the player hid it by itself: left there


def test_a_pointer_still_drawn_in_the_corner_is_nudged_once():
    from atalaya_pc.pointer import Keeper, Look

    corner = (1919, 1079)
    keeper = Keeper(still_seconds=3)
    keeper.steps(0, Look((10, 10), True, corner))
    assert keeper.steps(4, Look((10, 10), True, corner)) == [corner]
    assert keeper.steps(6, Look(corner, True, corner)) == [(1918, 1079), corner]  # moved, so it is redrawn
    assert keeper.steps(8, Look(corner, True, corner)) == []  # something there draws it: only its tip shows


class FakePointer:
    def __init__(self, at, shown=True, corner=(3839, 2159)):
        self.at, self.shown, self.corner, self.put_at = at, shown, corner, []

    def look(self):
        from atalaya_pc.pointer import Look

        return Look(self.at, self.shown and self.at != self.corner, self.corner)

    def put(self, at):
        self.put_at.append(at)
        self.at = at


class RunningChrome(TwinChrome):
    def __init__(self, profile, on):
        super().__init__(profile)
        self.on = on

    async def running(self):
        return self.on


@pytest.mark.parametrize("on_tv", [True, False])
async def test_the_agent_puts_the_pointer_away_only_while_its_player_is_on_the_tv(tmp_path, on_tv):
    mouse = FakePointer((1920, 1080))
    agent = Agent(
        Config("http://x", "t"), RunningChrome(tmp_path, on_tv), None, desktop.StashFile(tmp_path / "s.json"), mouse
    )
    keeping = asyncio.create_task(agent.keep_pointer(every=0.01, still=0.0))
    await asyncio.sleep(0.1)
    agent.quit.set()
    await keeping
    assert mouse.put_at == ([(3839, 2159)] if on_tv else [])  # and once there, hidden, it is left alone


# ---- waking: the hello comes a moment after the connection, and old timers do not speak -----------


async def _asleep(client, pcs, hub, monkeypatch, seconds):
    """A paired PC that is asleep and wakes by network; the magic packets sent to it."""
    monkeypatch.setattr(pc, "WAKE_SECONDS", seconds)
    pc_id, token = await paired(client)
    item = pcs.paired[pc_id]
    item.macs, item.slept = ["AA:BB:CC:DD:EE:FF"], 1.0
    hub.states["media_player.tv_salon"]["s"] = "on"
    real, sent = hub.call_service, []

    async def through(domain, service, target, data):
        if domain == "wake_on_lan":
            sent.append(data["mac"])
            return None
        return await real(domain, service, target, data)

    monkeypatch.setattr(hub, "call_service", through)
    return pc_id, token, item, sent


async def test_a_woken_pc_is_given_orders_only_once_it_has_said_hello(world, hub, monkeypatch):
    client, pcs = world
    pc_id, token, item, _ = await _asleep(client, pcs, hub, monkeypatch, 8.0)
    agents = []

    async def agent_wakes():
        await asyncio.sleep(0.2)
        ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
        await asyncio.sleep(1.2)  # the agent reads its cards and its state before it says hello
        await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": item.macs, "state": {}})
        agents.append(FakeAgent(ws))
        await agents[0].run()

    waking = asyncio.create_task(agent_wakes())
    try:
        # Without spoilers: connected but not yet heard, it looked like an agent too old to hide them.
        assert (await pcs.watch(pc_id, "https://www.twitch.tv/lec", shield=True))["ok"]
        assert [order["op"] for order in agents[0].orders if order["op"] == "open"] == ["open"]
    finally:
        waking.cancel()


async def test_a_moment_of_a_video_wakes_a_pc_that_is_asleep(world, hub, monkeypatch):
    client, pcs = world
    pc_id, token, item, sent = await _asleep(client, pcs, hub, monkeypatch, 8.0)

    async def agent_wakes():
        await asyncio.sleep(0.2)
        ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
        await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": item.macs, "state": {}})
        await FakeAgent(ws).run()

    waking = asyncio.create_task(agent_wakes())
    try:
        answer = await client.post(
            f"/api/pc/{pc_id}/seek_to",
            json={"url": "https://www.youtube.com/watch?v=abc", "at": 3600},
            headers=origin(client),
        )
        assert answer.status == 200 and sent == item.macs
    finally:
        waking.cancel()


async def test_a_pc_that_woke_and_was_put_to_sleep_again_is_not_said_to_have_missed_its_wake(world, hub, monkeypatch):
    client, pcs = world
    pc_id, token, item, _ = await _asleep(client, pcs, hub, monkeypatch, 0.3)
    assert await pcs.wake(pc_id)  # its timer speaks at 1.3 s
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "macs": item.macs, "state": {}})
    agent = asyncio.create_task(FakeAgent(ws).run())
    await asyncio.sleep(0.1)
    assert pcs.describe()["pcs"][0]["online"]
    assert (await (await client.post(f"/api/pc/{pc_id}/sleep", json={}, headers=origin(client))).json())["ok"]
    agent.cancel()
    await ws.close()
    await asyncio.sleep(1.5)
    seen = pcs.describe()["pcs"][0]
    assert seen["asleep"] and not seen["missed"]


async def test_volume_follows_only_the_visible_pc(world, hub):
    client, _pcs = world
    pc_id, (agent, task, ws), _answer = await watching(client, hub)

    async def volume(level):
        response = await client.post(f"/api/pc/{pc_id}/volume", json={"level": level}, headers=origin(client))
        return await response.json()

    try:
        for bad in (True, -1, 101, "10", 2.5):
            assert not (await volume(bad))["ok"]
        assert (await volume(25))["ok"]
        hub.states[TV_ENTITY]["a"].update(source="Apple OTT", app_id="com.webos.app.hdmi2")
        assert (await volume(60))["result"] == {"linked": False}
        assert [o["level"] for o in agent.orders if o["op"] == "volume"] == [25]
    finally:
        task.cancel()
        await ws.close()


async def test_linked_volume_range_and_player(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from atalaya_pc import keys

    agent = Agent(Config("http://x", "t"), chrome.Chrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    levels = []
    monkeypatch.setattr(keys, "display_volume", levels.append)
    for player in (agent.chrome, agent.mpv):
        monkeypatch.setattr(player, "running", AsyncMock(return_value=True))
        monkeypatch.setattr(player, "media", AsyncMock())
    for level in (0, 25, 100):
        await agent.handle({"op": "volume", "level": level})
    agent.mpv.media.assert_awaited_with("full_volume")
    agent.chrome.media.assert_not_awaited()
    agent.mpv.running.return_value = False
    await agent.handle({"op": "volume", "level": 10})
    agent.chrome.media.assert_awaited_once_with("full_volume")
    for bad in (-1, 101, False):
        with pytest.raises(ValueError):
            await agent.handle({"op": "volume", "level": bad})
    assert levels == [80, 85, 100, 82]


def test_display_volume_leaves_headphones_and_unknown_outputs_alone(monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from atalaya_pc import keys

    endpoint = Mock()
    endpoint.GetMasterVolumeLevelScalar.return_value = 0.85
    endpoint.GetMute.return_value = 1
    device = SimpleNamespace(EndpointVolume=endpoint, properties={})
    audio = SimpleNamespace(GetSpeakers=lambda: device)
    monkeypatch.setitem(sys.modules, "pycaw.utils", SimpleNamespace(AudioUtilities=audio))
    monkeypatch.setattr(keys, "sys", SimpleNamespace(platform="win32"))
    factor = "{1DA5D803-D492-4EDD-8C23-E0C0FFEE7F0E} 0"
    for kind in (None, 3, 5):
        device.properties[factor] = kind
        with pytest.raises(OSError):
            keys.display_volume(85)
    endpoint.SetMasterVolumeLevelScalar.assert_not_called()
    keys.display_volume(30, manual=True)
    endpoint.SetMasterVolumeLevelScalar.assert_called_once_with(0.30, None)
    endpoint.reset_mock()
    device.properties[factor] = 9
    assert keys.display_volume() == {"display": True, "windows": 85, "muted": True}
    endpoint.SetMasterVolumeLevelScalar.assert_not_called()
    keys.display_volume(85)
    endpoint.SetMasterVolumeLevelScalar.assert_called_once_with(0.85, None)


async def test_quiet_pc_waits_for_the_soundbar_to_step_down_and_ignores_old_levels(world, hub):
    client, pcs = world
    pc_id, (agent, task, ws), _answer = await watching(client, hub)
    try:
        hub.states[TV_ENTITY]["a"]["volume_level"] = 1.0
        old = asyncio.create_task(pcs.volume(pc_id, 30))
        await asyncio.sleep(0)
        latest = asyncio.create_task(pcs.volume(pc_id, 10))
        await asyncio.sleep(0)
        assert not old.done() and not latest.done()
        hub.states[TV_ENTITY]["a"]["volume_level"] = 0.25
        assert await old == {"linked": False}
        assert not latest.done()
        hub.states[TV_ENTITY]["a"]["volume_level"] = 0.10
        await latest
        assert [o["level"] for o in agent.orders if o["op"] == "volume"] == [10]
    finally:
        task.cancel()
        await ws.close()


async def test_separate_audio_commands_require_visible_pc(world, hub):
    client, pcs = world
    pc_id, (agent, task, ws), _ = await watching(client, hub)
    try:
        for target in ("windows", "player"):
            response = await client.post(
                f"/api/pc/{pc_id}/volume", json={"target": target, "level": 17}, headers=origin(client)
            )
            assert (await response.json())["ok"]
        assert [(o["target"], o["level"]) for o in agent.orders if o["op"] == "audio"] == [
            ("windows", 17),
            ("player", 17),
        ]
        for target, level in (("bad", 10), ("windows", False), ("player", 101)):
            with pytest.raises(pc.PcError):
                await pcs.audio(pc_id, target, level)
        hub.states[TV_ENTITY]["a"].update(source="Apple OTT", app_id="com.webos.app.hdmi2")
        with pytest.raises(pc.PcError):
            await pcs.audio(pc_id, "player", 20)
    finally:
        task.cancel()
        await ws.close()


async def test_player_volume_leaves_windows_untouched(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    from atalaya_pc import agent as agent_mod
    from atalaya_pc import keys

    agent = Agent(Config("http://x", "t"), chrome.Chrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    levels = []
    monkeypatch.setattr(keys, "display_volume", lambda level, manual=False: levels.append((level, manual)))
    monkeypatch.setattr(agent.mpv, "running", AsyncMock(return_value=False))
    monkeypatch.setattr(agent.chrome, "running", AsyncMock(return_value=True))
    monkeypatch.setattr(agent.chrome, "volume", AsyncMock(return_value={"volume": 38}))
    await agent.handle({"op": "audio", "target": "player", "level": 38})
    agent.chrome.volume.assert_awaited_once_with(38)
    assert not levels
    await agent.handle({"op": "audio", "target": "windows", "level": 41})
    assert levels == [(41, True)]
    assert not agent_mod.for_mpv("https://www.youtube.com/@chess")
    assert agent_mod.for_mpv("https://www.youtube.com/watch?v=abcdefghijk")


async def test_an_explicit_source_change_releases_the_pc_input(world, hub):
    client, pcs = world
    pc_id, (_, task, ws), _ = await watching(client, hub)
    try:
        assert pc_id in pcs._holds  # noqa: SLF001
        hub.on_source_choice(TV_ENTITY)
        assert not pcs._holds  # noqa: SLF001
    finally:
        task.cancel()
        await ws.close()


async def test_lost_wake_packets_retry_until_hello_without_extending_the_deadline(world, hub, monkeypatch):
    client, pcs = world
    pc_id, token, item, sent = await _asleep(client, pcs, hub, monkeypatch, 3.0)
    monkeypatch.setattr(pc, "WAKE_RETRY_DELAYS", (0.02, 0.2))
    assert await pcs.wake(pc_id)
    until = pcs._waking[pc_id]
    assert await pcs.wake(pc_id)
    assert pcs._waking[pc_id] == until and sent == item.macs
    async with asyncio.timeout(1):
        while len(sent) < 2:
            await asyncio.sleep(0.005)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "state": {}})
    await ws.receive_json()
    await asyncio.sleep(0.25)
    assert sent == item.macs * 2 and not pcs._wake_retries
    await ws.close()


async def test_one_unusable_card_does_not_prevent_waking_on_the_next_one(world, hub, monkeypatch):
    client, pcs = world
    pc_id, _, item, sent = await _asleep(client, pcs, hub, monkeypatch, 3.0)
    item.macs.insert(0, "00:00:00:00:00:00")
    original = hub.call_service

    async def send(domain, service, target, data):
        if data.get("mac") == item.macs[0]:
            raise pc.HubError("adapter unavailable")
        await original(domain, service, target, data)

    monkeypatch.setattr(hub, "call_service", send)
    assert await pcs.wake(pc_id)
    assert sent == item.macs[1:]


async def test_input_list_arrives_after_power_on_and_first_selection_is_rejected(world, hub, monkeypatch):
    client, pcs = world
    state = hub.states[TV_ENTITY]
    state["s"] = "off"
    state["a"].update(source=None, source_list=[], app_id=None)
    pc_id, _ = await paired(client)
    assert pcs.paired[pc_id].input is None
    plain = hub._call_media_player
    attempts = []

    def lg(entity, service, data):
        if service == "turn_on":
            state["a"]["source_list"] = ["HDMI 1", "Apple OTT"]
        if service == "select_source":
            attempts.append(data["source"])
            if len(attempts) == 1:
                raise pc.HubError("not ready")
        plain(entity, service, data)

    monkeypatch.setattr(hub, "_call_media_player", lg)
    assert (await pcs.show(pc_id))["shown"]
    assert attempts == ["HDMI 1", "HDMI 1"]
    assert pcs.paired[pc_id].input_app == "com.webos.app.hdmi1"


async def test_reselecting_the_active_pc_refreshes_the_port_and_prevents_idle_sleep(world, hub, monkeypatch):
    client, pcs = world
    pc_id, (agent, task, ws), _ = await watching(client, hub)
    try:
        link = pcs.links[pc_id]
        link.used -= 3600
        link.state = {"idle": 60}
        hub.states[TV_ENTITY]["a"]["source"] = "PC"
        calls = []
        plain = hub._call_webostv

        def lg(entity, service, data):
            calls.append(data["payload"]["id"])
            plain(entity, service, data)

        monkeypatch.setattr(hub, "_call_webostv", lg)
        assert (await pcs.show(pc_id))["shown"]
        await pcs.look()
        assert calls == ["com.webos.app.hdmi1"]
        assert not any(order["op"] == "sleep" for order in agent.orders)
    finally:
        task.cancel()
        await ws.close()


async def test_apple_tv_takeovers_and_an_explicit_change_during_startup(world, hub, monkeypatch):
    client, pcs = world
    pc_id, _ = await paired(client)
    hub.states[TV_ENTITY]["s"] = "on"
    assert (await pcs.show(pc_id))["shown"]
    for _ in range(3):
        hub._update(TV_ENTITY, "on", source="Apple OTT", app_id="com.webos.app.hdmi2")
        async with asyncio.timeout(1):
            while hub.states[TV_ENTITY]["a"]["app_id"] != "com.webos.app.hdmi1":
                await asyncio.sleep(0.01)
    monkeypatch.setattr(tv, "BOX_SETTLE_SECONDS", 0.0)
    item = pcs._tv(pcs.paired[pc_id])
    assert (await tv.open_app(hub, item, None))["box_shown"]
    assert not pcs._holds and not pcs.describe()["pcs"][0]["on_tv"]


async def test_a_new_source_choice_cancels_the_pc_while_the_tv_is_still_waking(world, hub, monkeypatch):
    client, pcs = world
    pc_id, _ = await paired(client)
    hub.states[TV_ENTITY]["s"] = "off"
    turning_on = asyncio.Event()

    async def slow(tv):
        turning_on.set()
        await asyncio.sleep(10)
        return True

    monkeypatch.setattr(pcs, "_wake_tv", slow)
    pc_request = asyncio.create_task(pcs.show(pc_id))
    await asyncio.wait_for(turning_on.wait(), 1)
    hub._update(TV_ENTITY, "on", source="Apple OTT", app_id="com.webos.app.hdmi2")
    monkeypatch.setattr(tv, "BOX_SETTLE_SECONDS", 0.0)
    await tv.open_app(hub, pcs._tv(pcs.paired[pc_id]), None)
    assert (await asyncio.wait_for(pc_request, 1))["superseded"]
    assert not pcs._late and not pcs._holds
    assert hub.states[TV_ENTITY]["a"]["source"] == "Apple OTT"


async def test_pc_selection_cancels_a_late_apple_tv_switch(world, hub, monkeypatch):
    client, pcs = world
    pc_id, _ = await paired(client)
    hub.states[TV_ENTITY]["s"] = "off"
    monkeypatch.setattr(tv, "BOX_SETTLE_SECONDS", 0.0)
    plain = hub._call_media_player
    monkeypatch.setattr(
        hub, "_call_media_player", lambda e, s, d: None if (e, s) == (TV_ENTITY, "turn_on") else plain(e, s, d)
    )
    item = pcs._tv(pcs.paired[pc_id])
    assert not (await tv.open_app(hub, item, None))["tv_on"]
    assert item.id in tv._late
    monkeypatch.setattr(hub, "_call_media_player", plain)
    assert (await pcs.show(pc_id))["shown"]
    assert item.id not in tv._late


async def test_unconfirmed_input_is_reported_without_holding_the_wrong_source(world, hub, monkeypatch):
    client, pcs = world
    pc_id, _ = await paired(client)
    pcs.paired[pc_id].input_app = "com.webos.app.hdmi1"
    hub._update(TV_ENTITY, "on", source="HDMI 1", app_id="com.webos.app.hdmi2")
    monkeypatch.setattr(hub, "call_service", _ignore_service)
    assert not (await pcs.show(pc_id))["shown"]
    assert pcs.paired[pc_id].input_app == "com.webos.app.hdmi1"
    assert not pcs._holds and not pcs.describe()["pcs"][0]["on_tv"]


async def _ignore_service(*args):
    pass


@pytest.mark.parametrize("display", ["off", "dim"])
async def test_display_sleep_turns_off_only_the_pc_input_after_continuous_loss(world, hub, display):
    client, pcs = world
    pc_id, (agent, task, ws), _ = await watching(client, hub)
    try:
        item, link = pcs.paired[pc_id], pcs.links[pc_id]
        item.auto_sleep = False
        link.state = {"display": display, "idle": 0}
        await pcs.look()
        assert hub.states[TV_ENTITY]["s"] == "on"
        pcs._dark_since[pc_id] -= pc.DARK_SECONDS
        link.state["display"] = "on"
        await pcs.look()
        assert not pcs._dark_since and hub.states[TV_ENTITY]["s"] == "on"

        link.state["display"] = display
        await pcs.look()
        pcs._dark_since[pc_id] -= pc.DARK_SECONDS
        hub._update(TV_ENTITY, "on", source="Apple OTT", app_id="com.webos.app.hdmi2")
        await pcs.look()
        assert hub.states[TV_ENTITY]["s"] == "on" and not pcs._dark_since

        await pcs.show(pc_id)
        assert any(order["op"] == "display" for order in agent.orders)
        item.sleep_tv = False
        await pcs.look()
        assert not pcs._dark_since
        item.sleep_tv = True
        await pcs.look()
        pcs._dark_since[pc_id] -= pc.DARK_SECONDS
        await pcs.look()
        assert hub.states[TV_ENTITY]["s"] == "off"
        assert not pcs._holds and not item.before
        assert not any(order["op"] == "sleep" for order in agent.orders)
    finally:
        task.cancel()
        await ws.close()


async def test_an_lg_losing_the_named_pc_signal_can_turn_off_even_without_an_agent(world, hub):
    client, pcs = world
    pc_id, _ = await paired(client)
    item = pcs.paired[pc_id]
    item.input_app = "com.webos.app.hdmi1"
    hub._update(TV_ENTITY, "on", source="HDMI 1", app_id=item.input_app)
    await pcs.look()
    assert not pcs._dark_since  # a TV configured by port name alone
    item.input = "PC"
    hub._update(TV_ENTITY, "on", source="PC")
    await pcs.look()
    assert not pcs._dark_since  # agent unreachable, but a picture
    hub._update(TV_ENTITY, "on", source="HDMI 1")
    pcs._waking[pc_id] = 1e12
    await pcs.look()
    assert not pcs._dark_since  # starting up
    pcs._waking.clear()
    await pcs.look()
    pcs._dark_since[pc_id] -= pc.DARK_SECONDS
    hub.connected = False
    await pcs.look()
    assert hub.states[TV_ENTITY]["s"] == "on" and not pcs._dark_since
    hub.connected = True
    await pcs.look()
    pcs._dark_since[pc_id] -= pc.DARK_SECONDS
    await pcs.look()
    assert hub.states[TV_ENTITY]["s"] == "off"


async def test_windows_display_notifications_and_one_shot_wake(tmp_path, monkeypatch):
    import ctypes

    agent = Agent(Config("http://x", "t"), chrome.Chrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"))
    setting = power._DisplaySetting()
    setting.guid[:] = power._DISPLAY
    setting.size = 4
    for value, expected in [(0, "off"), (1, "on"), (2, "dim"), (3, None)]:
        setting.value = value
        assert agent.display._changed(None, 0x8013, ctypes.pointer(setting)) == 0
        assert agent.display.state == expected
    setting.size = 0
    setting.value = 0
    agent.display._changed(None, 0x8013, ctypes.pointer(setting))
    assert agent.display.state is None
    monkeypatch.setattr(power, "wake_display", lambda: True)
    assert await agent.handle({"op": "display"}) == {"requested": True}


def test_display_layout_requires_three_distinct_local_model_codes(tmp_path):
    from atalaya_pc import displays

    path = tmp_path / "layout.json"
    assert displays.profile(path) is None
    ids = {"primary": "AAA1234", "secondary": "BBB2345", "virtual": "CCC3456"}
    path.write_text(json.dumps(ids))
    assert displays.profile(path) == tuple(ids.values())
    for bad in ["AAA1234", "", "invalid model", "*", None, 123]:
        path.write_text(json.dumps({**ids, "virtual": bad}))
        assert displays.profile(path) is None


async def test_display_recovery_skips_sleep_and_correct_layout_and_rechecks_after_restore(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from atalaya_pc import displays

    ids = {"primary": "AAA1234", "secondary": "BBB2345", "virtual": "CCC3456"}
    folder = tmp_path / "displays"
    (folder / "DisplayConfig").mkdir(parents=True)
    (folder / "DisplayConfig" / "DisplayConfig.dll").touch()
    (folder / "layout.json").write_text(json.dumps(ids))
    monkeypatch.setattr(displays, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setattr(displays, "data_dir", lambda: tmp_path)
    monkeypatch.setattr(displays, "CHECK_SECONDS", 0.01)
    agent = SimpleNamespace(awake=asyncio.Event(), quit=asyncio.Event(), display=SimpleNamespace(state="off"))
    agent.mac = SimpleNamespace(active=False)
    desired = tuple(ids.values())[:2]
    active = Mock(side_effect=[desired, (*desired, ids["virtual"]), desired])
    restore = Mock(side_effect=lambda _: agent.quit.set())
    monkeypatch.setattr(displays, "active", active)
    monkeypatch.setattr(displays, "restore", restore)
    agent.awake.set()
    task = asyncio.create_task(displays.keep(agent))
    await asyncio.sleep(0.04)
    active.assert_not_called()
    agent.display.state = "on"
    await asyncio.wait_for(task, 2)
    restore.assert_called_once_with(tuple(ids.values()))
    assert active.call_count == 3


class FrontDesktop(FakeDesktop):
    """A screen where a game took the front back after the video opened."""

    def windows_of(self, pids):
        return [w.hwnd for w in self.list if w.pid in pids]

    def focus(self, hwnd):
        super().focus(hwnd)
        self.fg = hwnd


def test_the_video_comes_back_in_front_of_a_game_that_covered_it():
    game = win(1, "Order of the Sinking Star", pid=50, cls="UnityWndClass")
    player = win(2, "mpv", pid=70, cls="mpv")
    fake = FrontDesktop([game, player], focus=1)
    assert desktop.to_front(fake, {70}) == "«Order of the Sinking Star» (UnityWndClass)"
    assert fake.calls == [("min", 1), ("focus", 2)]
    fake.calls.clear()
    assert desktop.to_front(fake, {70}) is None and fake.calls == []  # already in front: left alone
    # The taskbar in front is not put away, but the video is focused again.
    fake.list.append(win(5, "", cls="Shell_TrayWnd", pid=4))
    fake.fg = 5
    assert desktop.to_front(fake, {70}) == "«» (Shell_TrayWnd)" and fake.calls == [("focus", 2)]
    # No window of the player yet: nothing to bring forward.
    assert desktop.to_front(FrontDesktop([game], focus=1), {70}) is None
    assert [w["title"] for w in desktop.pile(fake)] == ["Order of the Sinking Star", "mpv"]


async def test_after_opening_the_agent_keeps_the_player_in_front_for_a_while(tmp_path, monkeypatch):
    monkeypatch.setattr("atalaya_pc.agent.FRONT_EVERY", 0.01)
    monkeypatch.setattr("atalaya_pc.agent.FRONT_SECONDS", 0.2)
    game = win(1, "Game", pid=50)
    player = win(2, "mpv", pid=70, cls="mpv")
    fake = FrontDesktop([game, player], focus=2)
    agent = Agent(Config("http://x", "t"), chrome.Chrome(tmp_path), fake, desktop.StashFile(tmp_path / "s.json"))
    alive = {70}

    async def pids():
        return set(alive)

    agent._keep_in_front(pids)  # noqa: SLF001
    await asyncio.sleep(0.03)
    fake.fg = 1  # the game takes the screen back
    await asyncio.sleep(0.05)
    assert ("min", 1) in fake.calls and fake.fg == 2
    alive.clear()  # the player closed: the watch ends early
    await asyncio.wait_for(agent._front, 1)  # noqa: SLF001


async def test_lsfg_is_independent_of_scaling_and_follows_the_tv_input(world, hub):
    client, pcs = world
    pc_id, token = await paired(client)
    path = f"/api/pc/{pc_id}"
    tv_state = hub.states[TV_ENTITY]
    tv_state["s"] = "on"
    tv_state["a"]["source"] = "HDMI 1"
    bad = await client.put(path, json={"lsfg": "yes"}, headers=origin(client))
    assert bad.status == 400
    assert pcs.describe()["pcs"][0]["lsfg"] is False
    await client.put(path, json={"lsfg": True, "scaler": "balanced_sharp"}, headers=origin(client))
    assert '"lsfg": true' in pcs.path.read_text()
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "state": {}})
    agent = FakeAgent(ws)
    task = asyncio.create_task(agent.run())
    try:
        await asyncio.sleep(0.05)
        for source in ("Apple OTT", "Apple OTT", "HDMI 1"):
            tv_state["a"]["source"] = source
            await pcs.look()
        put = await client.put(path, json={"lsfg": False}, headers=origin(client))
        assert put.status == 200
        await asyncio.sleep(0.05)
        assert [o["on"] for o in agent.orders if o["op"] == "lsfg"] == [True, False, True, False]
        item = pcs.paired[pc_id]
        assert item.player == "mpv" and item.upscale and item.scaler == "balanced_sharp"
        assert not item.lsfg
    finally:
        task.cancel()
        await ws.close()


async def test_lsfg_only_follows_our_foreground_player_after_the_spatial_filter(tmp_path, monkeypatch):
    from unittest.mock import AsyncMock

    api = FrontDesktop([win(1, pid=70), win(2, pid=80)], focus=1)
    browser = chrome.Chrome(tmp_path)
    agent = Agent(Config("", ""), browser, api, desktop.StashFile(tmp_path / "s.json"))
    monkeypatch.setattr(browser, "pids", AsyncMock(return_value={70}))
    monkeypatch.setattr(browser, "evaluate", AsyncMock(return_value=24))
    monkeypatch.setattr(agent.mpv, "running", AsyncMock(return_value=False))
    assert await agent._motion_video() == (1, 24)
    api.fg = 2
    assert await agent._motion_video() is None
    props = {"pid": 80, "fullscreen": True, "container-fps": 25, "speed": 2}
    monkeypatch.setattr(agent.mpv, "running", AsyncMock(return_value=True))
    monkeypatch.setattr(agent.mpv, "get", AsyncMock(side_effect=props.get))
    assert await agent._motion_video() is None
    agent._applied = "balanced_sharp"
    assert await agent._motion_video() == (2, 50)
    for reason in ("pause", "eof-reached"):
        props[reason] = True
        assert await agent._motion_video() is None
        props[reason] = False
    props["fullscreen"] = False
    assert await agent._motion_video() is None
    with pytest.raises(ValueError):
        await agent.handle({"op": "lsfg", "on": 1})


async def test_lsfg_is_idempotent_and_skips_native_rates(tmp_path, monkeypatch):
    from unittest.mock import Mock

    from atalaya_pc import lossless

    motion = lossless.Lossless(None, None)
    started = []

    async def start(hwnd):
        started.append(hwnd)
        motion.process = Mock()
        motion.process.poll.return_value = None
        motion.target = hwnd
        motion.status = "active"

    monkeypatch.setattr(lossless, "refresh_rate", lambda: 60)
    monkeypatch.setattr(motion, "start", start)
    monkeypatch.setattr(motion, "overlay", lambda: motion.process is not None)
    await motion.reconcile((1, 59.94))
    assert not started and motion.status == "native"
    await motion.reconcile((1, 24))
    first = motion.process
    await motion.reconcile((1, 24))
    await motion.reconcile((2, 30))
    first.terminate.assert_called_once()
    assert started == [1, 2]
    await motion.reconcile(None)
    assert motion.status == "waiting" and motion.process is None


async def test_lsfg_leaves_existing_sessions_alone_and_restores_settings_on_cancel(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from unittest.mock import Mock

    from atalaya_pc import lossless

    exe = tmp_path / "steamapps/common/Lossless Scaling/LosslessScaling.exe"
    exe.parent.mkdir(parents=True)
    exe.touch()
    system = Mock()
    system.root.return_value = tmp_path
    system.processes_in.return_value = [120]
    motion = lossless.Lossless(system, FrontDesktop([win(2)], focus=2))
    monkeypatch.setattr(lossless, "sys", SimpleNamespace(platform="win32"))
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    settings = tmp_path / "Lossless Scaling/Settings.xml"
    settings.parent.mkdir()
    original = b"user profile\r\n"
    settings.write_bytes(original)
    launched = asyncio.Event()
    process = Mock()
    process.poll.return_value = None

    def launch(*args, **kwargs):
        launched.set()
        return process

    monkeypatch.setattr(lossless, "subprocess", SimpleNamespace(Popen=launch))
    await motion.start(2)
    assert motion.status == "busy" and not launched.is_set() and settings.read_bytes() == original
    system.processes_in.return_value = []
    motion.hz = 120
    task = asyncio.create_task(motion.start(2))
    await asyncio.wait_for(launched.wait(), 2)
    assert b"<ScalingType>Off" in settings.read_bytes()
    assert b"<FrameGeneration>LSFG4" in settings.read_bytes()
    assert b"<LSFG3Target>120" in settings.read_bytes()
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    process.terminate.assert_called_once()
    assert settings.read_bytes() == original and list(settings.parent.iterdir()) == [settings]


def test_a_broadcast_is_told_by_its_site_and_jumps_stay_within_it():
    """What YouTube's and Twitch's players report for a broadcast, as seen on the real sites."""
    script = """
        const assert = require('node:assert/strict');
        const window = globalThis;
        const ranges = (...pairs) => ({length: pairs.length, start: i => pairs[i][0], end: i => pairs[i][1]});
        const video = (more) => ({
          paused: false, muted: false, volume: 1, videoHeight: 1080, readyState: 4, playbackRate: 1, closest: () => null, hasAttribute: () => false,
          pause() { this.paused = true; }, play() { this.paused = false; return Promise.resolve(); }, ...more
        });
        let main;
        const document = {querySelectorAll: () => [main]};
        (async () => {
    """
    script += f"""
        // YouTube: a length an hour past the live edge, and a player that counts from the broadcast's start.
        const sought = [];
        const clock = {{current: 9979270, seekableStart: 9936164, seekableEnd: 9979444, offset: 9932399}};
        const player = {{
          getVideoData: () => ({{isLive: true}}), getProgressState: () => clock,
          seekTo: (time, allow) => sought.push([time, allow]), playVideo() {{ main.paused = false; }},
        }};
        main = video({{duration: 50390, currentTime: 46871, seekable: ranges([0, 50390]), closest: () => player}});
        let state = await {chrome.media_script("state")};
        assert.deepEqual([state.live, state.behind], [true, 174]);
        assert.ok(!('duration' in state));
        {chrome.seek_script(-30)};
        assert.deepEqual(sought.pop(), [9979240, true]);
        {chrome.seek_script(600)};
        assert.deepEqual(sought.pop(), [9979442, true]);  // the live edge, not ten minutes past it
        await {chrome.media_script("live")};
        assert.deepEqual(sought.pop(), [9979442, true]);
        player.seekToLiveHead = () => sought.push('head');
        await {chrome.media_script("live")};
        assert.equal(sought.pop(), 'head');
        // Put back where it was after Chrome restarts: the element's time, in the player's own count.
        {chrome.resume_script(46000)};
        assert.deepEqual(sought.pop(), [9978399, true]);
        // Twitch: no length, «seekable» for ever, and only a few seconds loaded.
        main = video({{duration: Infinity, currentTime: 70, seekable: ranges([0, 1073741824]), buffered: ranges([66, 79])}});
        state = await {chrome.media_script("live")};
        assert.equal(main.currentTime, 77);
        assert.deepEqual([state.live, state.behind], [true, null]);
        {chrome.seek_script(600)};
        assert.equal(main.currentTime, 77);
        {chrome.seek_script(-30)};
        assert.equal(main.currentTime, 66);
        // Paused, Twitch drops the broadcast: play() is interrupted while its player loads it again.
        main.paused = true;
        main.play = () => Promise.reject(Object.assign(new Error('interrupted'), {{name: 'AbortError'}}));
        assert.equal((await {chrome.media_script("play_pause")}).live, true);
        main.play = () => Promise.reject(Object.assign(new Error('no'), {{name: 'NotAllowedError'}}));
        await assert.rejects({chrome.media_script("play")});
        // A broadcast that can be gone back in says where its edge is; a video not loaded yet is not one.
        main = video({{duration: Infinity, currentTime: 500, seekable: ranges([0, 1245]), buffered: ranges([480, 520])}});
        assert.equal((await {chrome.media_script("state")}).behind, 745);
        main = video({{duration: NaN, currentTime: 0, seekable: ranges(), buffered: ranges()}});
        state = await {chrome.media_script("state")};
        assert.deepEqual([state.live, state.behind], [false, null]);
        }})();
    """
    subprocess.run(["node", "-"], input=script, text=True, check=True, timeout=10)  # noqa: S603, S607


async def test_private_compute_wakes_without_display_and_respects_existing_sleep(world, monkeypatch):
    client, pcs = world
    item, token = pcs.pair(pcs.new_code()["code"], "AITOR-PC")
    item.vision_key = "01" * 32
    item.macs = ["AA:BB:CC:DD:EE:FF"]
    item.slept = 1
    stages = []
    sent = asyncio.Event()

    async def packets(_):
        sent.set()

    monkeypatch.setattr(pcs, "_packets", packets)
    job = asyncio.create_task(pcs.compute(item, {"message": "opaque"}, stages.append))
    await asyncio.wait_for(sent.wait(), 1)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    state = {"idle": 100, "display": "off"}
    await ws.send_json({"type": "hello", "version": pc.agent_version(), "state": state, "vision": item.vision_key})
    while True:
        order = await asyncio.wait_for(ws.receive_json(), 2)
        assert order["op"] not in ("display", "sleep", "open")
        if order["op"] == "vision":
            assert pcs._sleep_due(item, pcs.links[item.id], 1e15) is None
            for key, stage in [(0, "sam2"), (order["id"], "done"), (order["id"], "mesh-2-4")]:
                await ws.send_json({"type": "vision_progress", "id": key, "stage": stage})
            await ws.send_json({"type": "reply", "id": order["id"], "ok": True, "result": "sealed"})
            break
    assert await job == "sealed"
    assert stages == ["waking", "gpu", "mesh-2-4"]
    assert not pcs.links[item.id]._progress
    assert item.id not in pcs._computing and item.id not in pcs._quiet_wake
    assert pcs._sleep_due(item, pcs.links[item.id], 1e15)
    assert item.vision_key not in json.dumps(pcs.describe())
    # An open game does not refuse the job.
    pcs.links[item.id].state["steam"] = {"game": 123}
    job = asyncio.create_task(pcs.compute(item, {"message": "opaque"}, stages.append))
    while (order := await asyncio.wait_for(ws.receive_json(), 2))["op"] != "vision":
        pass
    await ws.send_json({"type": "reply", "id": order["id"], "ok": True, "result": "again"})
    assert await job == "again"
    pcs.links[item.id].vision_key = "02" * 32
    assert pcs.vision_target() is None
    await ws.close()


async def test_worker_progress_filters_logs_and_keeps_final_ciphertext():
    from unittest.mock import AsyncMock, Mock

    from atalaya_pc.vision import exchange

    stream = asyncio.StreamReader(limit=900_000)
    stream.feed_data(b"!loading\n!not-a-stage\n!mask-1-2\r\n!done\n!packing\n" + b"A" * 100_000 + b"\n")
    stream.feed_eof()
    process = Mock(stdout=stream, wait=AsyncMock(return_value=0))
    process.stdin.drain = AsyncMock()
    notify = AsyncMock()
    assert await exchange(process, b"sealed", notify) == "A" * 100_000
    process.stdin.write.assert_called_once_with(b"sealed")
    assert [call.args[0] for call in notify.await_args_list] == ["loading", "mask-1-2", "packing"]
