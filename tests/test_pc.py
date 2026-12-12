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
from atalaya_pc import chrome, desktop  # noqa: E402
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
    assert agent.orders[-1]["data"] == {"view": "table", "title": "LEC", "rows": [["1", "G2", "6-1"]]}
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
        assert layer == {"view": "table", "title": "Superliga", "rows": [["1", "KOI", "6-1"]]}
    else:
        assert layer == {"view": "board", "title": "Superliga", "blocks": blocks}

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
    assert "$p.ReturnValue" in command[-1] and "$p.ProcessId" in command[-1]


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


def test_chrome_starts_with_the_switch_that_keeps_it_from_upscaling_only_when_asked(tmp_path, monkeypatch):
    started = []
    monkeypatch.setattr(chrome, "chrome_path", lambda: Path("chrome.exe"))
    monkeypatch.setattr(chrome.subprocess, "Popen", lambda args, **_kw: started.append(args))
    browser = chrome.Chrome(tmp_path / "profile")
    browser._start("https://www.twitch.tv/x")  # noqa: SLF001
    browser.upscale = False
    browser._start("https://www.twitch.tv/x")  # noqa: SLF001
    assert "--disable_vp_super_resolution" not in started[0]
    assert "--disable_vp_super_resolution" in started[1] and started[1][-1] == "https://www.twitch.tv/x"


class UpscalingChrome(chrome.Chrome):
    """A Chrome that says what its GPU does, and keeps what it is asked."""

    def __init__(self, profile, upscaling):
        super().__init__(profile)
        self.upscaling, self.done, self.page = upscaling, [], None

    async def gpu(self):
        return {"name": "NVIDIA GeForce RTX 4080", "nvidia": True, "upscaling": self.upscaling}

    async def state(self):
        return self.page

    async def quit(self):
        self.done.append("quit")
        return True

    async def gone(self):
        return True

    async def open(self, url, shield=False):
        self.done.append(("open", url, shield))
        self.upscaling = self.upscale  # started again, with the switch now wanted
        return {"url": url}

    async def evaluate(self, script, gesture=False):
        self.done.append(script)


async def test_changing_upscaling_starts_chrome_again_on_the_same_page_and_moment(tmp_path):
    browser = UpscalingChrome(tmp_path, upscaling=True)
    agent = Agent(Config("http://x", "t"), browser, None, desktop.StashFile(tmp_path / "s.json"))
    assert await agent.handle({"op": "upscale", "on": True, "now": True}) == {"upscale": True, "restarting": False}
    assert await agent.handle({"op": "upscale", "on": False}) == {"upscale": False, "restarting": False}
    assert browser.done == []  # said on connecting: the Chrome on screen is left alone

    url = "https://www.youtube.com/watch?v=abc"
    browser.page = {"url": url, "shield": True, "video": {"time": 1234.5, "live": False}}
    assert (await agent.handle({"op": "upscale", "on": False, "now": True}))["restarting"] is True
    await agent._restarting  # noqa: SLF001
    assert browser.done[:2] == ["quit", ("open", url, True)]
    assert "seekTo(1234.5, true)" in browser.done[2]
    state = await agent.upscaling()
    assert state["wanted"] is False and state["chrome"] is False and state["nvidia"] is True
    assert state["restarting"] is False

    browser.done.clear()  # a live stream opens at its live edge again: nothing to put back
    browser.page = {"url": "https://www.twitch.tv/x", "shield": False, "video": {"time": 99.0, "live": True}}
    await agent.handle({"op": "upscale", "on": True, "now": True})
    await agent._restarting  # noqa: SLF001
    assert browser.done == ["quit", ("open", "https://www.twitch.tv/x", False)]
    with pytest.raises(ValueError):
        await agent.handle({"op": "upscale", "on": "yes"})
    for bad in (-1, True, "10", 3 * 24 * 3600):
        with pytest.raises(ValueError):
            chrome.resume_script(bad)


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
