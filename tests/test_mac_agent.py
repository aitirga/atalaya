"""atalaya-mac: Moonlight opened with the picture asked for, watched, closed, and the Mac left as it was."""

import json
import os
import plistlib
import sqlite3
import stat
import subprocess
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "mac_agent"))
from atalaya_mac import agent, macos, moonlight, vibepollo  # noqa: E402
from atalaya_mac.config import Config  # noqa: E402

PROGRAM = "/Applications/Moonlight.app/Contents/MacOS/Moonlight"
ENHANCED = "/Applications/MoonlightEnhanced.app/Contents/MacOS/MoonlightEnhanced"
OPEN = {"op": "open", "session": "abcd1234", "host": "salon-pc", "width": 2560, "height": 1440, "hz": 60, "kbps": 30000}


class FakeMac:
    def __init__(self, name="moonlight"):
        self.name = name
        self.program = ENHANCED if name == "enhanced" else PROGRAM
        self.pids = 700 if name == "enhanced" else 900
        self.running = {}  # pid -> command
        self.awake = set()
        self.names = ["Salon-PC", "Otro"]
        self.installed = "6.2.0"
        self.peer = True  # AWDL
        self.asked = []
        self.ended = []
        self.stubborn = False
        self.opens = True
        self.sudo = True
        self.known = []

    def doors(self):
        return self.known

    def version(self):
        return self.installed

    def hosts(self):
        return self.names

    def processes(self):
        return dict(self.running)

    def streaming(self):
        return self.awake & set(self.running)

    def open(self, args):
        self.asked.append(args)
        if self.opens:
            self.running[self.pids + len(self.asked)] = " ".join([self.program, *args])

    def args(self, host, picture):
        real = moonlight.EnhancedSystem if self.name == "enhanced" else moonlight.MacSystem
        return real().args(host, picture)

    def mark(self, host):
        return moonlight.EnhancedSystem().mark(host) if self.name == "enhanced" else moonlight.MacSystem().mark(host)

    def end(self, pid, force):
        self.ended.append((pid, force))
        if force or not self.stubborn:
            self.running.pop(pid, None)

    def awdl(self):
        return self.peer

    def set_awdl(self, on):
        if self.sudo:
            self.peer = on
        return self.sudo


@pytest.fixture
def mac(tmp_path, monkeypatch):
    monkeypatch.setattr(moonlight, "OPEN_SECONDS", 0.3)
    monkeypatch.setattr(moonlight, "CLOSE_SECONDS", 0.3)
    monkeypatch.setattr(moonlight, "AWDL_EVERY", 0.0)
    system = FakeMac()
    return system, moonlight.Player([system], tmp_path / "moonlight.json")


@pytest.fixture
def both(mac, tmp_path):
    normal, enhanced = mac[0], FakeMac("enhanced")
    return normal, enhanced, moonlight.Player([normal, enhanced], tmp_path / "moonlight.json")


async def test_moonlight_opens_on_the_pc_with_the_picture_and_leaves_the_mac_as_it_was(mac):
    system, player = mac
    assert await player.open(OPEN) == {"open": True, "client": "moonlight"}
    (args,) = system.asked
    assert args[:3] == ["stream", "Salon-PC", "Desktop"]
    assert args[3:11] == ["--resolution", "2560x1440", "--fps", "60", "--bitrate", "30000", "--video-codec", "HEVC"]
    assert {"--vsync", "--frame-pacing"} <= set(args)  # without them it stutters
    kept = {"phase": "open", "session": "abcd1234", "error": None}
    assert player.said() == kept | {"client": "moonlight", "instead": False}
    assert not system.peer
    system.peer = True  # macOS switches it on by itself now and then
    assert not await player.look() and not system.peer

    system.running.clear()  # left with Moonlight's own keys
    assert await player.look()
    assert player.said()["phase"] == "off" and system.peer
    assert not await player.look()


async def test_enhanced_opens_first_and_moonlight_when_it_is_asked_for(both):
    normal, enhanced, player = both
    assert await player.open(OPEN) == {"open": True, "client": "enhanced"}
    (args,) = enhanced.asked
    assert args[:4] == ["-launchHost", "Salon-PC", "-launchApp", "Desktop"]
    assert args[4:] == ["-launchWidth", "2560", "-launchHeight", "1440", "-launchFps", "60", "-launchKbps", "30000"]
    assert not normal.peer and not normal.asked
    assert await player.close() == {"closed": True} and not enhanced.running and normal.peer
    assert await player.open({**OPEN, "client": "moonlight"}) == {"open": True, "client": "moonlight"}
    assert player.said()["instead"] is False


async def test_one_that_does_not_open_gives_way_to_the_other(both):
    normal, enhanced, player = both
    enhanced.opens = False
    assert await player.open(OPEN) == {"open": True, "client": "moonlight"}
    assert player.said()["instead"] is True
    await player.close()
    normal.opens = False
    with pytest.raises(moonlight.MoonlightError, match="no se ha abierto"):
        await player.open(OPEN)
    assert normal.peer and player.said()["phase"] == "off"


async def test_one_without_a_picture_gives_way_to_the_other_once(both, monkeypatch):
    normal, enhanced, player = both
    results = []
    player.on_result = lambda *result: results.append(result)
    await player.open(OPEN)
    assert not await player.look() and results == []  # it still has time
    monkeypatch.setattr(moonlight, "PICTURE_SECONDS", -1.0)
    assert await player.look()
    assert not enhanced.running and list(normal.running) == [901] and results == [("enhanced", False)]
    assert player.said() == {**player.said(), "phase": "open", "client": "moonlight", "instead": True}
    assert not await player.look() and normal.running  # nor does this one: there is no other to go to
    normal.running.clear()
    assert await player.look() and player.said()["phase"] == "off" and normal.peer


async def test_a_picture_seen_late_is_a_picture(both, monkeypatch):
    _normal, enhanced, player = both
    results = []
    player.on_result = lambda *result: results.append(result)
    await player.open(OPEN)
    monkeypatch.setattr(moonlight, "PICTURE_SECONDS", -1.0)  # Game Mode held this program back
    enhanced.awake = set(enhanced.running)
    assert not await player.look() and results == [("enhanced", True)]
    enhanced.awake = set()  # looked at from another space
    assert not await player.look() and enhanced.running and len(results) == 1


async def test_a_look_that_takes_long_is_not_a_missing_picture(both, monkeypatch):
    _normal, enhanced, player = both
    await player.open(OPEN)
    clock = [player._opened + 2.0]
    monkeypatch.setattr(moonlight.time, "monotonic", lambda: clock[0])

    def slow():
        clock[0] += 60.0  # asked at 2 s, before the picture was there, and answered a minute later
        return set()

    monkeypatch.setattr(enhanced, "streaming", slow)
    assert not await player.look() and enhanced.running


async def test_only_the_moonlight_it_opened_is_closed(mac):
    system, player = mac
    system.running[5] = PROGRAM  # its window, open by hand
    await player.open(OPEN)
    system.stubborn = True
    assert await player.close() == {"closed": True}
    assert system.running == {5: PROGRAM} and system.ended == [(901, False), (901, True)]
    assert await player.close() == {"closed": False}


async def test_a_moonlight_somebody_plays_with_is_not_interrupted(mac):
    system, player = mac
    system.running[5], system.awake = PROGRAM, {5}
    with pytest.raises(moonlight.MoonlightError, match="Ya hay otro Moonlight"):
        await player.open(OPEN)
    assert system.asked == [] and system.ended == [] and system.peer


async def test_opening_the_same_session_twice_opens_one(mac):
    system, player = mac
    await player.open(OPEN)
    await player.open(OPEN)
    assert len(system.asked) == 1
    system.running.clear()  # closed, and back to the game before the PC gives up on it
    await player.open(OPEN)
    assert len(system.asked) == 2


async def test_a_program_that_starts_again_finds_its_moonlight_and_what_it_left_off(mac):
    system, player = mac
    await player.open(OPEN)
    again = moonlight.Player([system], player.path)
    assert again.said()["session"] == "abcd1234" and not await again.look()
    system.running.clear()
    third = moonlight.Player([system], player.path)
    assert await third.look() and system.peer


async def test_what_cannot_be_opened_says_why_and_leaves_nothing_changed(mac):
    system, player = mac
    system.opens = False
    with pytest.raises(moonlight.MoonlightError, match="no se ha abierto"):
        await player.open(OPEN)
    assert system.peer and player.said()["phase"] == "off"
    with pytest.raises(moonlight.MoonlightError, match="emparejado"):
        await player.open({**OPEN, "host": "Salon"})
    system.installed = None
    with pytest.raises(moonlight.MoonlightError, match="instalado"):
        await player.open(OPEN)


async def test_the_only_pc_paired_is_the_one_whatever_its_name_in_atalaya(mac):
    system, player = mac
    system.names = ["Salon-PC"]
    await player.open({**OPEN, "host": "PC del salón"})
    assert system.asked[0][1] == "Salon-PC"


async def test_without_permission_awdl_is_left_alone(mac):
    system, player = mac
    system.sudo = False
    await player.open(OPEN)
    system.running.clear()
    await player.look()
    assert system.peer and json.loads(player.path.read_text())["awdl_off"] is False


@pytest.mark.parametrize(
    "wrong", [{"width": 800}, {"hz": 144}, {"hz": True}, {"kbps": 10**9}, {"kbps": "1"}, {"session": "$(x)"}]
)
async def test_only_known_pictures(mac, wrong):
    system, player = mac
    with pytest.raises(ValueError):
        await player.open({**OPEN, **wrong})
    assert system.asked == []


async def test_the_agent_takes_no_other_order_nor_a_package_from_elsewhere(mac):
    program = agent.Agent(Config("http://atalaya:8099", "t"), mac[1])
    with pytest.raises(ValueError):
        await program.handle({"op": "run", "command": "ls"})
    for link in ("http://evil/mac/x.tar.gz", "http://atalaya:8099.evil/mac/x", "http://atalaya:8099/mac/x --with y"):
        with pytest.raises(ValueError, match="package"):
            await program.handle({"op": "update", "package": link})
    assert agent.to_ws("https://casa.example/") == "wss://casa.example/api/mac/agent"


async def test_the_distance_to_home_is_the_quickest_try(aiohttp_server):
    from aiohttp import web

    server = await aiohttp_server(web.Application())
    assert 0 < await agent.distance(str(server.make_url(""))) < 50
    assert await agent.distance("http://127.0.0.1:1", 1) is None


def test_the_key_is_readable_only_by_its_owner(tmp_path):
    path = Config("http://atalaya:8099/", "secret", "MacBook").save(tmp_path / "config.json")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert Config.load(path) == Config("http://atalaya:8099", "secret", "MacBook")
    path.write_text("[]")
    assert Config.load(path) is None


def test_the_enhanced_that_takes_orders_and_the_pcs_it_knows(tmp_path):
    app = tmp_path / "MoonlightEnhanced.app"
    (app / "Contents").mkdir(parents=True)
    info = {"CFBundleShortVersionString": "2026.1214.1"}
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))
    kept = tmp_path / "hosts.sqlite"
    system = moonlight.EnhancedSystem(app, kept)
    assert system.version() is None and system.hosts() == []  # the official one: it cannot be told what to open
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info | {"AtalayaLaunch": 1}))
    with sqlite3.connect(kept) as base:
        base.execute("create table ZHOST (ZNAME text, ZPAIRSTATE integer)")
        base.executemany("insert into ZHOST values (?, ?)", [("Salon-PC", 2), ("Visto", 1)])
    assert system.version() == "2026.1214.1" and system.hosts() == ["Salon-PC"]


def test_processes_and_who_streams_are_asked_of_the_system(monkeypatch):
    running = {
        83592: (PROGRAM, []),
        901: (PROGRAM, ["stream", "Salon-PC", "Desktop", "--fps", "60"]),
        7: ("/bin/zsh", ["-c", PROGRAM]),
        44: ("/Applications/Safari.app/Contents/MacOS/Safari", []),
    }
    monkeypatch.setattr(macos, "programs", lambda: {pid: path for pid, (path, _) in running.items()})
    monkeypatch.setattr(macos, "arguments", lambda pid: ["Moonlight", *running[pid][1]])
    monkeypatch.setattr(macos, "keeps_screen_on", lambda pid: pid in {901, 44})
    monkeypatch.setattr(macos, "is_up", lambda name: name == "awdl0")
    system = moonlight.MacSystem()
    assert set(system.processes()) == {83592, 901} and system.streaming() == {901}
    assert system.mark("Salon-PC") in f"{system.processes()[901]} "
    assert system.awdl() is True
    running[8] = ("/Applications/moonlight_awdl_disabler.app/Contents/MacOS/applet", [])
    assert system.awdl() is None


@pytest.mark.skipif(sys.platform != "darwin", reason="macOS itself is asked")
def test_what_macos_says_of_a_program():
    with subprocess.Popen(["/usr/bin/caffeinate", "-d", "-t", "20"]) as one:
        for _ in range(50):
            if macos.keeps_screen_on(one.pid):
                break
            time.sleep(0.1)
        assert macos.programs()[one.pid] == "/usr/bin/caffeinate"
        assert macos.arguments(one.pid) == ["/usr/bin/caffeinate", "-d", "-t", "20"]
        assert macos.keeps_screen_on(one.pid) and not macos.keeps_screen_on(os.getpid())
        one.terminate()
    assert macos.arguments(one.pid) == [] and one.pid not in macos.programs()
    assert macos.is_up("lo0") is True and macos.is_up("none0") is None


async def test_awdl_that_takes_long_to_go_off_delays_nothing_and_comes_back(mac, monkeypatch):
    system, player = mac
    monkeypatch.setattr(moonlight, "AWDL_WAIT_SECONDS", 0.05)
    quick, asked = system.set_awdl, []

    def slow(on):
        asked.append(on)
        time.sleep(0 if on else 0.4)
        return quick(on)

    system.set_awdl = slow
    start = time.monotonic()
    await player.open(OPEN)
    assert time.monotonic() - start < 0.3 and system.peer  # still on its way
    assert not await player.look() and asked == [False]
    await player.close()
    assert asked == [False, True] and system.peer


async def test_making_room_closes_what_plays_here_and_puts_everybody_out_of_the_pc(both, monkeypatch):
    normal, enhanced, player = both
    door = vibepollo.Door("Salon-PC", (("10.0.0.2", 47984),), b"", b"", b"")
    other = vibepollo.Door("Otro", (), b"", b"", b"")
    normal.known = enhanced.known = [door, other]
    asked = []
    monkeypatch.setattr(vibepollo, "let_go", lambda doors: asked.append(doors) or True)
    await player.open(OPEN)
    normal.running = {5: PROGRAM, 6: PROGRAM, 7: f"{PROGRAM} stream Salon-PC Desktop --fps 60"}
    normal.awake, normal.stubborn = {5}, True  # one plays, one only has its window open, one was lost sight of
    program = agent.Agent(Config("http://atalaya:8099", "t"), player)
    assert await program.handle({"op": "free", "host": "salon-pc"}) == {"free": True}
    assert normal.running == {6: PROGRAM} and not enhanced.running and asked == [[door, door]]
    assert player.said()["phase"] == "off" and normal.peer
    assert (await player.open({**OPEN, "session": "beef1234"}))["open"]


async def test_what_making_room_could_solve_is_said_as_such(mac):
    system, player = mac
    system.running[5], system.awake = PROGRAM, {5}
    sent = []

    class Socket:
        async def send_json(self, message):
            sent.append(message)

    program = agent.Agent(Config("http://atalaya:8099", "t"), player)
    await program._answer(Socket(), {"id": 1, **OPEN})
    await program._answer(Socket(), {"id": 2, **OPEN, "width": 1})
    replies = [message for message in sent if message["type"] == "reply"]
    assert [(one["ok"], one.get("force")) for one in replies] == [(False, True), (False, None)]
