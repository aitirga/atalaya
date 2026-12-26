"""A video on the Mac: the agent's Chrome at full screen, the server's orders for it, and who was watching."""

import asyncio
import hashlib
import io
import json
import sys
import tarfile
import tomllib
from pathlib import Path

import pytest
from atalaya_server import app as app_module
from atalaya_server import macs, pc
from atalaya_server.tools import CHAT, VOICE, Context, Toolbox, ToolError
from atalaya_server.viewer import Viewer
from test_assistant import origin
from test_mac_play import HADES, TV_ENTITY, hub, world  # noqa: F401

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "mac_agent"))
from atalaya_mac import agent, video  # noqa: E402
from atalaya_mac.chrome import ChromeError  # noqa: E402
from atalaya_mac.config import Config  # noqa: E402

VIDEO = "https://www.youtube.com/watch?v=aqz-KE-bpKQ"


def page(url=VIDEO, shield=True, **now):
    shape = {"paused": False, "muted": False, "live": False, "time": 30.0, "rate": 1, "ended": False, "ad": False}
    return {"url": url, "title": "x", "shield": shield, "blocked": None, "video": {**shape, "volume": 100, **now}}


# ---- the agent --------------------------------------------------------------------------------------


class FakeChrome:
    def __init__(self):
        self.windowed = self.on = self.shield = self.leave = False
        self.page, self.done, self.opens = None, [], True

    async def running(self):
        return self.on

    async def state(self):
        return dict(self.page) if self.on and self.page else None

    async def open(self, url, shield=False):
        if not self.opens:
            raise ChromeError("Chrome no está instalado en el Mac")
        self.on, self.page = True, page(url, shield)
        self.done.append(("open", url, shield))
        return {"url": url, "started": True, "fullscreen": True, "shield": shield}

    async def evaluate(self, script, gesture=False):
        if "__atalayaLeave ===" in script:
            return self.leave
        return self.on if script.startswith("!!window.__atalayaShield") else True

    async def media(self, action):
        self.done.append(("media", action))
        return self.page["video"]

    async def seek(self, by):
        self.done.append(("seek", by))
        return self.page["video"]

    async def volume(self, level):
        self.done.append(("volume", level))
        return self.page["video"]

    async def quit(self):
        was, self.on, self.page = self.on, False, None
        return was

    async def gone(self):
        return True

    def _start(self, url):
        self.done.append(("start", url))
        self.on = True


@pytest.fixture
def mac(monkeypatch):
    said = {"front": [], "volume": 40, "locked": False, "woke": 0}
    monkeypatch.setattr(video, "front_app", lambda: "/Applications/Ghostty.app")
    monkeypatch.setattr(video, "to_front", said["front"].append)
    monkeypatch.setattr(video.macos, "volume", lambda: said["volume"])
    monkeypatch.setattr(video.macos, "set_volume", lambda level: said.update(volume=level))
    monkeypatch.setattr(video.macos, "locked", lambda: said["locked"])
    monkeypatch.setattr(video.macos, "wake_screen", lambda: said.update(woke=said["woke"] + 1))
    chrome = FakeChrome()
    return video.Video(chrome), chrome, said


async def test_a_video_opens_by_itself_and_closing_it_gives_back_what_was_in_front(mac):
    player, chrome, said = mac
    said["locked"] = True
    done = await player.handle({"do": "open", "url": VIDEO, "shield": True})
    assert done["fullscreen"] and done["locked"] and said["woke"] == 1
    assert player.said()["url"] == VIDEO and player.said()["sound"] == 40
    await player.handle({"do": "seek", "by": 30})
    await player.handle({"do": "media", "action": "play_pause"})
    assert chrome.done[1:] == [("seek", 30), ("media", "play_pause")]
    assert await player.handle({"do": "close"}) == {"closed": True}
    assert player.said() is None and said["front"] == ["/Applications/Ghostty.app"]


async def test_the_volume_is_the_macs_or_the_videos_when_the_mac_has_none(mac):
    player, chrome, said = mac
    await player.handle({"do": "open", "url": VIDEO})
    await player.handle({"do": "volume", "level": 60})
    assert said["volume"] == 60 and player.said()["sound"] == 60
    said["volume"] = None
    await player.handle({"do": "volume", "level": 30})
    assert chrome.done[-1] == ("volume", 30)


async def test_it_opens_only_web_links_and_never_over_a_game(mac):
    player, chrome, _said = mac
    for order in (
        {"do": "open", "url": "file:///etc/passwd"},
        {"do": "open", "url": "https://x.com/" + "a" * 3000},
        {"do": "media", "action": "play"},  # nothing open
        {"do": "run"},
    ):
        with pytest.raises(video.VideoError):
            await player.handle(order)
    player.busy = lambda: True
    with pytest.raises(video.VideoError, match="partida"):
        await player.handle({"do": "open", "url": VIDEO})
    player.busy = lambda: False
    chrome.opens = False
    with pytest.raises(video.VideoError, match="instalado"):
        await player.handle({"do": "open", "url": VIDEO})
    assert chrome.done == []


async def test_esc_on_the_mac_closes_it_and_a_window_closed_by_hand_is_noticed(mac):
    player, chrome, said = mac
    await player.handle({"do": "open", "url": VIDEO, "shield": True})
    chrome.leave = True
    assert await player.look() and player.said() is None and said["front"]
    chrome.leave = False
    await player.handle({"do": "open", "url": VIDEO, "shield": True})
    chrome.page = None  # the window closed: Chrome itself stays open on a Mac
    assert await player.look() and player.said() is None and not chrome.on


async def test_after_an_update_the_video_is_found_again_still_without_spoilers(mac):
    player, chrome, _said = mac
    chrome.on, chrome.page = True, page()
    assert await player.look() and chrome.shield and player.said()["url"] == VIDEO
    assert not await player.look()  # nothing new to say


async def test_a_video_that_ended_is_closed_after_a_while(mac, monkeypatch):
    player, chrome, _said = mac
    await player.handle({"do": "open", "url": VIDEO})
    chrome.page["video"]["ended"] = True
    await player.look()
    assert player.said()
    monkeypatch.setattr(video, "ENDED_SECONDS", -1)
    await player.look()
    assert player.said() is None and not chrome.on


async def test_signing_in_is_an_ordinary_window_and_the_next_video_takes_its_place(mac):
    player, chrome, _said = mac
    await player.handle({"do": "signin"})
    assert chrome.windowed and chrome.done == [("start", video.SIGN_IN)] and not await player.look()
    await player.handle({"do": "open", "url": VIDEO})
    assert not chrome.windowed and player.said()["url"] == VIDEO


async def test_chrome_opens_without_its_bar_over_the_video_and_keeps_its_other_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(video, "chrome_app", lambda: Path("/Applications/Google Chrome.app"))
    monkeypatch.setattr(video.subprocess, "run", lambda *args, **more: None)
    settings = tmp_path / "Default" / "Preferences"
    chrome = video.MacChrome(tmp_path)
    chrome._start("about:blank")  # a new profile
    assert json.loads(settings.read_text()) == {"browser": {"show_fullscreen_toolbar": False}}

    settings.write_text(json.dumps({"browser": {"x": 1, "show_fullscreen_toolbar": True}, "signed": "in"}))
    assert not video.bar_hidden(tmp_path)
    chrome._start("about:blank")
    kept = json.loads(settings.read_text())
    assert kept == {"browser": {"x": 1, "show_fullscreen_toolbar": False}, "signed": "in"}

    settings.write_text("{ half")  # not understood: not written over
    chrome._start("about:blank")
    assert settings.read_text() == "{ half"


async def test_a_chrome_left_open_with_its_bar_starts_again_without_it(tmp_path, monkeypatch):
    chrome, done = video.MacChrome(tmp_path), []

    async def said(name, answer=None):
        done.append(name)
        return answer

    monkeypatch.setattr(chrome, "running", lambda: said("running", True))
    monkeypatch.setattr(chrome, "quit", lambda: said("quit"))
    monkeypatch.setattr(chrome, "gone", lambda: said("gone"))
    monkeypatch.setattr(video.Chrome, "open", lambda self, url, shield: said("open", {"fullscreen": True}))
    await chrome.open(VIDEO)
    assert done == ["running", "quit", "gone", "open"]

    done.clear()
    video.hide_bar(tmp_path)
    await chrome.open(VIDEO)
    assert done == ["open"]


async def test_the_agent_passes_the_orders_on_and_says_what_is_shown(mac):
    class Game:
        def said(self):
            return {"phase": "off"}

    program = agent.Agent(Config("http://atalaya:8099", "t"), Game(), None, mac[0])
    await program.handle({"op": "video", "do": "open", "url": VIDEO, "shield": True})
    assert program.state()["phase"] == "off" and program.state()["video"]["url"] == VIDEO


def test_the_shared_file_goes_whole_in_the_package_and_its_change_moves_the_version():
    """chrome.py is the PC's. When this fails: bump the version in mac_agent/pyproject.toml, and put the new hash."""
    name, body = pc.agent_package(macs.AGENT_DIR, macs.PACKAGE)
    ours = (pc.AGENT_DIR / "atalaya_pc" / "chrome.py").read_bytes()
    with tarfile.open(fileobj=io.BytesIO(body)) as tar:
        member = tar.getmember(name.removesuffix(".tar.gz") + "/atalaya_mac/chrome.py")
        assert member.isreg() and tar.extractfile(member).read() == ours
    settings = tomllib.loads((macs.AGENT_DIR / "pyproject.toml").read_text())
    assert settings["tool"]["atalaya"]["shared"] == hashlib.sha256(ours).hexdigest()[:16]


# ---- the server -------------------------------------------------------------------------------------


@pytest.fixture
async def with_chrome(world):  # noqa: F811
    now = {"time": 30.0, "live": False}

    def answers(order):
        if order.get("do") == "open":
            return {"fullscreen": True, "shield": order["shield"], "locked": False}
        return dict(now)

    hello = {"version": macs.agent_version(macs.AGENT_DIR), "chrome": "143.0", "state": {"phase": "off"}}
    world.mac = await world.connect("/api/mac/agent", world.mac_token, hello, answers)
    world.now = now
    return world


async def order(world, what, body):  # noqa: F811
    answer = await world.post(f"/api/mac/{world.mac_id}/{what}", body)
    return answer.status, await answer.json()


async def test_a_video_goes_to_the_mac_and_the_tv_is_not_touched(with_chrome, hub):  # noqa: F811
    world, opened, shown = with_chrome, [], []  # noqa: F811
    world.play.macs.on_open.append(lambda url, person: opened.append(url))
    world.play.macs.on_page.append(shown.append)
    before = dict(hub.states[TV_ENTITY])
    status, answer = await order(world, "watch", {"url": VIDEO, "shield": True})
    assert status == 200 and answer["opened"]["fullscreen"]
    (asked,) = world.mac.asked("video")
    assert (asked["do"], asked["url"], asked["shield"]) == ("open", VIDEO, True)
    assert opened == [VIDEO] and hub.states[TV_ENTITY] == before and not world.pc.asked("open")
    await world.mac.ws.send_json({"type": "state", "state": {"phase": "off", "video": page()}})
    status, answer = await order(world, "video", {"do": "media", "action": "mute"})
    assert status == 200 and shown[-1]["url"] == VIDEO
    (described,) = world.play.describe()["macs"]
    assert described["chrome"] == "143.0" and described["state"]["video"]["url"] == VIDEO


async def test_a_moment_moves_the_video_that_is_on_and_opens_another(with_chrome):
    world = with_chrome  # noqa: F811
    await world.mac.ws.send_json({"type": "state", "state": {"phase": "off", "video": page()}})
    await order(world, "video", {"do": "media", "action": "mute"})
    status, answer = await order(world, "seek_to", {"url": VIDEO, "at": 7230})
    assert status == 200 and answer["moved"] == 7200
    assert [one["by"] for one in world.mac.asked("video") if one["do"] == "seek"] == [3600, 3600]
    status, answer = await order(world, "seek_to", {"url": "https://youtu.be/jNQXAC9IVRw", "at": 5, "shield": False})
    last = world.mac.asked("video")[-1]
    assert status == 200 and last["do"] == "open" and "5" in last["url"] and last["shield"] is False


async def test_what_cannot_be_put_there_is_said(with_chrome):
    world = with_chrome  # noqa: F811
    for what, body in (
        ("watch", {"url": "javascript:alert(1)"}),
        ("seek_to", {"url": VIDEO, "at": -1}),
        ("video", {"do": "run"}),
        ("video", {"do": "volume", "level": 101}),
        ("video", {"do": "seek", "by": 1.5}),
        ("video", {"do": "media", "action": "quit"}),
    ):
        assert (await order(world, what, body))[0] == 400
    assert world.mac.asked("video") == []
    world.play.macs.chrome[world.mac_id] = ""
    status, answer = await order(world, "watch", {"url": VIDEO})
    assert status == 400 and "Google Chrome" in answer["error"]
    world.play.macs.links[world.mac_id].version = "0.2.1"
    status, answer = await order(world, "watch", {"url": VIDEO})
    assert status == 400 and "actualizando" in answer["error"]
    del world.play.macs.links[world.mac_id]
    status, answer = await order(world, "watch", {"url": VIDEO})
    assert status == 400 and "no está conectado" in answer["error"]


# ---- whose the Mac is -------------------------------------------------------------------------------


async def test_nobody_but_its_person_is_told_there_is_a_mac_nor_can_use_it(with_chrome, hub):  # noqa: F811
    world = with_chrome  # noqa: F811
    await world.mac.ws.send_json({"type": "state", "state": {"phase": "off", "video": page()}})
    await world.ask(action="play", appid=HADES)
    await world.pc.ws.send_json({"type": "state", "state": world.session()})
    await asyncio.sleep(0.05)

    async def seen(person):
        hub.unrecognised_person = person
        socket = await world.client.ws_connect("/api/ws", headers=origin(world.client))
        first = await socket.receive_json()
        world.pcs.changed(save=False)
        while (later := await socket.receive_json()).get("type") != "pc":
            pass
        await socket.close()
        return first["pc"], later["pc"]

    for shown in await seen("person.ana"):
        assert shown["mac"]["macs"][0]["state"]["video"] and shown["pcs"][0]["state"]["mac"]["session"]
    for person in ("person.leo", None):
        for shown in await seen(person):
            assert shown["mac"] is None and "mac" not in shown["pcs"][0]["state"]
            assert shown["pcs"][0]["state"]["steam"]["game"] is None and "MacBook" not in json.dumps(shown)

    asked = len(world.mac.orders)
    for person in ("person.leo", None):
        hub.unrecognised_person = person
        mac, computer = f"/api/mac/{world.mac_id}", f"/api/pc/{world.pc_id}"
        for path, body in (
            (f"{mac}/watch", {"url": VIDEO}),
            (f"{mac}/seek_to", {"url": VIDEO, "at": 3}),
            (f"{mac}/video", {"do": "close"}),
            (mac, {"client": "moonlight"}),
            ("/api/mac/pairing", {}),
            (f"{computer}/mac", {"action": "close"}),
        ):
            assert (await world.post(path, body)).status == 403, path
        assert (await world.client.delete(mac, headers=origin(world.client))).status == 403
        for what in ("sleep", "back", "stash", "watch"):  # what would end the game says only that the PC is busy
            answer = await world.post(f"{computer}/{what}", {"url": VIDEO})
            assert answer.status == 400 and (await answer.json())["error"] == pc.BUSY
    assert len(world.mac.orders) == asked and "Mac" not in pc.BUSY


async def test_any_device_taken_for_its_person_shows_it_also_one_recognised_later(with_chrome, hub, monkeypatch):  # noqa: F811
    world = with_chrome  # noqa: F811
    monkeypatch.setattr(app_module, "IDENTIFY_RETRY_SECONDS", 0)
    hub.unrecognised_person = None
    socket = await world.client.ws_connect("/api/ws", headers=origin(world.client))
    assert (await socket.receive_json())["pc"]["mac"] is None
    hub.unrecognised_person = "person.ana"  # its address is now known to be hers; the page stays open
    world.pcs.changed(save=False)
    again = await asyncio.wait_for(socket.receive_json(), 3)
    assert again["type"] == "snapshot" and again["pc"]["mac"]["macs"][0]["online"]
    await socket.close()


async def test_the_assistant_offers_the_mac_only_to_its_person(with_chrome, hub):  # noqa: F811
    box = Toolbox(hub)
    box.macs = with_chrome.play.macs

    class Esports:
        async def pick(self, key, match):
            return {"name": "LVP", "url": "https://www.twitch.tv/lvpes"}

    box.esports = Esports()
    for audience in (CHAT, VOICE):
        assert "mac_watch" in {tool.name for tool in box.for_audience(audience, "person.ana")}
        for person in ("person.leo", None):
            offered = box.for_audience(audience, person)
            assert "mac_watch" not in {tool.name for tool in offered}
            assert not any("the Mac" in tool.description for tool in offered)
    theirs = Context(hub, Viewer(person="person.ana"), CHAT, "test")
    done = await box.run("mac_watch", {"game": "lol", "url": None}, theirs)
    assert done["on_mac"] == "LVP" and with_chrome.mac.asked("video")[-1]["shield"] is True
    with pytest.raises(ToolError, match="no tool"):
        await box.run("mac_watch", {"game": "lol", "url": None}, Context(hub, Viewer(person="person.leo"), CHAT, "x"))


def test_the_macs_of_the_house_are_aitors():
    assert macs.Macs(None).person == macs.PERSON == "person.geraitor"
