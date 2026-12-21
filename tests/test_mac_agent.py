"""atalaya-mac: Moonlight opened with the picture asked for, watched, closed, and the Mac left as it was."""

import json
import stat
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "mac_agent"))
from atalaya_mac import agent, moonlight  # noqa: E402
from atalaya_mac.config import Config  # noqa: E402

PROGRAM = "/Applications/Moonlight.app/Contents/MacOS/Moonlight"
OPEN = {"op": "open", "session": "abcd1234", "host": "salon-pc", "width": 2560, "height": 1440, "hz": 60, "kbps": 30000}


class FakeMac:
    def __init__(self):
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
            self.running[900 + len(self.asked)] = " ".join([PROGRAM, *args])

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
    return system, moonlight.Player(system, tmp_path / "moonlight.json")


async def test_moonlight_opens_on_the_pc_with_the_picture_and_leaves_the_mac_as_it_was(mac):
    system, player = mac
    assert await player.open(OPEN) == {"open": True}
    (args,) = system.asked
    assert args[:3] == ["stream", "Salon-PC", "Desktop"]
    assert args[3:11] == ["--resolution", "2560x1440", "--fps", "60", "--bitrate", "30000", "--video-codec", "HEVC"]
    assert player.said() == {"phase": "open", "session": "abcd1234", "error": None}
    assert not system.peer
    system.peer = True  # macOS switches it on by itself now and then
    assert not await player.look() and not system.peer

    system.running.clear()  # left with Moonlight's own keys
    assert await player.look()
    assert player.said()["phase"] == "off" and system.peer
    assert not await player.look()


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
    with pytest.raises(moonlight.MoonlightError, match="Ya hay un Moonlight"):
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
    again = moonlight.Player(system, player.path)
    assert again.said()["session"] == "abcd1234" and not await again.look()
    system.running.clear()
    third = moonlight.Player(system, player.path)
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


def test_processes_and_who_streams_are_read_from_the_systems_own_tools(monkeypatch):
    said = {
        "/bin/ps": f"  83592 {PROGRAM}\n  901 {PROGRAM} stream Salon-PC Desktop --fps 60\n  7 /bin/zsh -c {PROGRAM}\n",
        "/usr/bin/pmset": '   pid 901(Moonlight): [0x0] 02:33:56 PreventUserIdleDisplaySleep named: "SDL"\n'
        '   pid 44(Safari): [0x0] 00:00:01 PreventUserIdleDisplaySleep named: "x"\n'
        '   pid 83592(Moonlight): [0x0] 00:00:01 PreventUserIdleSystemSleep named: "x"\n',
        "/sbin/ifconfig": "awdl0: flags=8863<UP,BROADCAST,SMART> mtu 1500\n",
    }
    monkeypatch.setattr(moonlight, "_said", lambda *command, seconds=5.0: said.get(command[0], ""))
    system = moonlight.MacSystem()
    assert set(system.processes()) == {83592, 901}
    assert system.streaming() == {901}
    assert system.awdl() is True
    said["/bin/ps"] = "/bin/zsh -c open /Applications/moonlight_awdl_disabler.app/Contents\n"
    assert system.awdl() is True
    said["/bin/ps"] = "/Applications/moonlight_awdl_disabler.app/Contents/MacOS/applet\n"
    assert system.awdl() is None
