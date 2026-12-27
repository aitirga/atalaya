"""A PC's game played on the Mac: the agent gets the PC ready, looks after the game and undoes everything."""

import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from test_pc import FakeDesktop, win
from test_pc_steam import FakeSteam, steam_root  # noqa: F401 - fixture

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "pc_agent"))
from atalaya_pc import chrome, desktop, displays, lossless, mac_play  # noqa: E402
from atalaya_pc.agent import Agent  # noqa: E402
from atalaya_pc.config import Config  # noqa: E402

HADES, PORTAL = 1145360, 620
START = {"op": "mac", "action": "start", "session": "abcd1234", "width": 2560, "height": 1440, "hz": 120}


class FakeScreen:
    def __init__(self):
        self.said = []
        self.failing = 0
        self.hdr = True
        self.flattened = False

    def flat(self):
        if self.failing:
            self.failing -= 1
            raise OSError("busy")
        was, self.hdr = self.hdr, False
        self.flattened = self.flattened or was
        return was

    def vivid(self):
        self.hdr, self.flattened = True, False

    def prepare(self, width, height, hz):
        self.said.append(f"{width}x{height}@{hz}")
        return True

    def restore(self):
        if self.failing:
            self.failing -= 1
            raise OSError("busy")
        self.said.append("restored")


class QuietChrome(chrome.Chrome):
    async def pids(self):
        return set()

    async def quit(self):
        return False

    async def state(self):
        return None

    async def running(self):
        return False


class House:
    """The agent with a fake Windows, a Vibepollo log to write in and a clock to move."""

    def __init__(self, tmp_path, root, monkeypatch):
        self.now = 1000.0
        self.logs = tmp_path / "logs"
        self.logs.mkdir(exist_ok=True)
        self.log = self.logs / "sunshine-20261221-133059-817.log"
        self.log.touch()
        self.steam = FakeSteam(root)
        self.desk = FakeDesktop([win(1, "Doc"), win(2, "Mail", pid=22)], focus=1)
        self.screen = FakeScreen()
        self.root = tmp_path
        monkeypatch.setattr(mac_play, "RESTORE_WAIT", 0)
        monkeypatch.setattr(mac_play.power, "wake_display", lambda: True)
        self.agent = self.start()

    def start(self):
        agent = Agent(
            Config("http://x", "t"),
            QuietChrome(self.root / "chrome"),
            self.desk,
            desktop.StashFile(self.root / "stash.json"),
            steam_system=self.steam,
        )
        host = mac_play.HostLog(self.logs)
        agent.mac = mac_play.MacPlay(agent, self.root, host, self.screen, clock=lambda: self.now)
        return agent

    def say(self, text):
        with self.log.open("a") as handle:
            handle.write(f"[2026-12-21 20:53:09.071]: Info: {text}\n")

    async def look(self, seconds=1.0):
        self.now += seconds
        mac = self.agent.mac
        await mac.look()
        async with mac._lock:
            await mac.step()

    def play(self, appid=HADES):
        """Steam runs the game, from its folder."""
        folder = self.agent.steam.folders[appid]
        self.steam.app = appid
        self.steam.processes[77] = folder


@pytest.fixture
def house(tmp_path, steam_root, monkeypatch):  # noqa: F811
    return House(tmp_path, steam_root, monkeypatch)


async def playing(house, **more):
    done = await house.agent.handle({**START, "appid": HADES, **more})
    house.play()
    house.say("CLIENT CONNECTED")
    await house.look()
    return done


async def test_the_pc_gets_ready_and_everything_goes_back_when_the_game_is_closed(house):
    done = await playing(house)
    assert done == {"ready": True, "running": False, "session": "abcd1234"}
    assert house.steam.links == [f"steam://rungameid/{HADES}"]
    assert house.screen.said == ["2560x1440@120"]
    said = house.agent.mac.said()
    assert said["clients"] == 1 and said["session"]["phase"] == "playing" and said["session"]["name"] == "Hades"
    assert json.loads((house.root / "mac-play.json").read_text())["appid"] == HADES

    house.steam.app = 0  # closed from its own menu
    await house.look()
    assert house.agent.mac.active  # it may be a launcher handing over
    await house.look(mac_play.GONE_SECONDS)
    assert not house.agent.mac.active and house.screen.said[-1] == "restored"
    assert house.agent.mac.last["reason"] == "closed"
    assert house.steam.asked == []  # nothing was left to close
    assert not (house.root / "mac-play.json").exists() and house.agent.stash is None


async def test_leaving_moonlight_gives_two_minutes_to_come_back(house):
    await playing(house)
    house.say("CLIENT DISCONNECTED")
    await house.look()
    await house.look(60)
    said = house.agent.mac.said()["session"]
    assert said["phase"] == "away" and said["left"] == 60
    house.say("CLIENT CONNECTED")  # back in time
    await house.look()
    assert house.agent.mac.said()["session"]["phase"] == "playing" and house.steam.asked == []

    house.say("CLIENT DISCONNECTED")
    await house.look()
    await house.look(119)
    assert house.agent.mac.active and house.steam.asked == []
    await house.look(1)
    assert house.steam.asked == [{77}] and not house.agent.mac.active
    assert house.agent.mac.last["reason"] == "left" and house.screen.said[-1] == "restored"


async def test_closing_from_atalaya_ends_it_once_and_closing_again_does_nothing(house):
    await playing(house)
    assert await house.agent.handle({"op": "mac", "action": "close"}) == {"closed": True}
    assert await house.agent.handle({"op": "mac", "action": "close"}) == {"closed": False}
    assert house.steam.asked == [{77}] and house.screen.said == ["2560x1440@120", "restored"]


async def test_a_moonlight_that_never_connects_leaves_nothing_open(house):
    await house.agent.handle({**START, "appid": HADES})
    house.play()
    await house.look(mac_play.JOIN_SECONDS - 1)
    assert house.agent.mac.active and house.agent.mac.said()["session"]["left"] is None
    await house.look(1)
    assert house.agent.mac.last["reason"] == "never" and house.steam.asked == [{77}]


async def test_an_agent_that_starts_again_carries_on_with_the_game(house):
    await playing(house)
    house.agent = house.start()  # updated, or it crashed
    assert house.agent.mac.active
    await house.look()
    assert house.agent.mac.said()["session"]["phase"] == "playing" and house.steam.asked == []
    house.steam.app = 0
    await house.look()
    await house.look(mac_play.GONE_SECONDS)
    assert not house.agent.mac.active and house.screen.said[-1] == "restored"


async def test_a_pc_restarted_in_the_middle_puts_everything_back(house):
    await playing(house)
    house.steam.app, house.steam.processes = 0, {}
    house.log = house.logs / "sunshine-20261221-230000-000.log"  # Vibepollo started again: nobody connected
    house.log.touch()
    house.agent = house.start()
    await house.look()
    await house.look(mac_play.GONE_SECONDS)
    assert not house.agent.mac.active and house.screen.said[-1] == "restored"


async def test_displays_that_do_not_go_back_at_once_are_tried_again(house):
    await playing(house)
    house.screen.failing = 2
    await house.agent.handle({"op": "mac", "action": "close"})
    assert house.screen.said[-1] == "restored" and not house.agent.mac.active


async def test_a_moonlight_somebody_uses_and_a_game_on_the_tv_are_not_interrupted(house):
    house.say("CLIENT CONNECTED")
    with pytest.raises(ValueError, match="Moonlight"):
        await house.agent.handle({**START, "appid": HADES})
    house.say("CLIENT DISCONNECTED")
    house.agent.steam.games()
    house.play(PORTAL)
    with pytest.raises(ValueError, match="Portal 2"):
        await house.agent.handle({**START, "appid": HADES})
    assert not house.agent.mac.active and house.screen.said == [] and house.steam.asked == []

    await house.agent.handle({**START, "appid": HADES, "replace": True})
    assert house.steam.asked == [{77}] and house.agent.mac.active


def test_a_session_vibepollo_closes_itself_does_not_count_for_ever(house):
    host = house.agent.mac.host
    for name in ("AA-1", "BB-2"):
        house.say(f"session_history: begin_session uuid={name} protocol=rtsp")
        house.say("CLIENT CONNECTED")
    assert host.clients() == 2
    house.say("Session ended")  # left with Moonlight's «Quit»: there is no CLIENT DISCONNECTED
    house.say("session_history: end_session uuid=AA-1")
    assert host.clients() == 1
    house.say("CLIENT DISCONNECTED")
    house.say("session_history: end_session uuid=BB-2")
    assert host.clients() == 0


async def test_with_room_made_the_game_takes_the_place_of_who_was_connected(house):
    house.say("session_history: begin_session uuid=AA-1 protocol=rtsp")
    with pytest.raises(ValueError, match="otro Moonlight") as refused:
        await house.agent.handle({**START, "appid": HADES})
    assert refused.value.force is True
    await house.agent.handle({**START, "appid": HADES, "force": True})
    assert house.agent.mac.said()["clients"] == 0
    house.say("session_history: end_session uuid=AA-1")  # written late: it is not the new one
    house.say("session_history: begin_session uuid=CC-3 protocol=rtsp")
    house.play()
    await house.look()
    assert house.agent.mac.said()["session"]["phase"] == "playing" and house.agent.mac.said()["clients"] == 1


async def test_the_game_already_running_moves_to_the_mac_without_starting_again(house):
    house.agent.steam.games()
    house.play(HADES)
    done = await house.agent.handle({**START, "appid": HADES})
    assert done["running"] and house.steam.links == [] and house.screen.said == ["2560x1440@120"]
    again = await house.agent.handle({**START, "appid": HADES})  # tapped twice
    assert again["running"] and house.screen.said == ["2560x1440@120"]
    with pytest.raises(ValueError, match="Hades"):
        await house.agent.handle({**START, "appid": PORTAL})


async def test_a_game_that_does_not_start_leaves_the_pc_as_it_was(house, monkeypatch):
    def broken(_link):
        raise OSError("no shell")

    monkeypatch.setattr(house.steam, "open_link", broken)
    with pytest.raises(OSError):
        await house.agent.handle({**START, "appid": HADES})
    assert not house.agent.mac.active and house.screen.said[-1] == "restored"


@pytest.mark.parametrize(
    "wrong",
    [{"appid": "620"}, {"width": 800}, {"hz": 75}, {"hz": True}, {"frames": "x"}, {"session": "../x"}, {"appid": 9}],
)
async def test_only_known_pictures_and_installed_games(house, wrong):
    with pytest.raises(ValueError):
        await house.agent.handle({**START, "appid": HADES, **wrong})
    assert not house.agent.mac.active and house.screen.said == []


async def test_nothing_takes_the_screen_nor_puts_the_pc_to_sleep_meanwhile(house):
    await playing(house)
    for order in ({"op": "open", "url": "https://x.com"}, {"op": "sleep"}, {"op": "restore"}, {"op": "stash"}):
        with pytest.raises(ValueError, match="Hades en el Mac"):
            await house.agent.handle(order)
    with pytest.raises(ValueError, match="Hades en el Mac"):
        await house.agent.handle({"op": "steam", "action": "quit_game"})


async def test_an_update_waits_for_the_game_to_end(house, monkeypatch):
    updated = []

    async def update(package):
        updated.append(package)

    monkeypatch.setattr(house.agent, "update", update)
    await playing(house)
    link = "http://atalaya:8099/pc/atalaya_pc-9.tar.gz"
    assert await house.agent.handle({"op": "update", "package": link}) == {"waiting": True}
    assert updated == []
    await house.agent.handle({"op": "mac", "action": "close"})
    assert updated == [link]


def test_the_displays_are_read_with_the_whole_module_and_only_changed_with_a_way_back(tmp_path, monkeypatch):
    module = tmp_path / "displays" / "DisplayConfig"
    module.mkdir(parents=True)
    (tmp_path / "displays" / "layout.json").write_text(
        '{"primary": "GSM83CD", "secondary": "GBT2729", "virtual": "SDD5429"}'
    )
    ran = []

    def run(command, env, **_more):
        ran.append((command, env))
        return SimpleNamespace(returncode=0, stdout="2560x1440", stderr="")

    monkeypatch.setenv("SYSTEMROOT", "C:/Windows")
    monkeypatch.setattr(mac_play.subprocess, "run", run)
    screen = mac_play.WinScreen(tmp_path)
    (module / "DisplayConfig.dll").touch()
    assert screen.prepare(2560, 1440, 120) is False and ran == []  # the DLL alone cannot read a layout back
    (module / "DisplayConfig.psd1").touch()
    assert screen.prepare(2560, 1440, 120) is True
    command, env = ran[0]
    assert command[command.index("-ExecutionPolicy") + 1] == "Bypass"
    assert env["ATALAYA_DISPLAYCONFIG"].endswith("DisplayConfig.psd1") and env["ATALAYA_MONITOR"] == "GBT2729"
    script = command[-1]
    assert script.index("-isnot") < script.index("Enable-Display") < script.index("Set-DisplayResolution")
    screen.restore()
    assert len(ran) == 1  # nothing kept, nothing to put back
    screen.before.touch()
    screen.restore()
    assert "Use-DisplayConfig" in ran[1][0][-1] and not screen.before.exists()


async def test_the_tvs_layout_is_not_put_back_during_the_game(house, monkeypatch):
    folder = house.root / "atalaya-pc" / "displays"
    (folder / "DisplayConfig").mkdir(parents=True)
    (folder / "DisplayConfig" / "DisplayConfig.dll").touch()
    (folder / "layout.json").write_text('{"primary": "GSM83CD", "secondary": "GBT2729", "virtual": "SDD5429"}')
    restored = []
    monkeypatch.setattr(displays, "data_dir", lambda: house.root / "atalaya-pc")
    monkeypatch.setattr(displays.sys, "platform", "win32")
    monkeypatch.setattr(displays, "CHECK_SECONDS", 0.01)
    monkeypatch.setattr(displays, "active", lambda: ("GBT2729",))
    monkeypatch.setattr(displays, "restore", restored.append)
    house.agent.display.state = "on"
    house.agent.mac.session = mac_play.Session("abcd1234", HADES, "Hades", 2560, 1440, 120)
    keeper = asyncio.create_task(displays.keep(house.agent))
    await asyncio.sleep(0.05)
    assert restored == []
    house.agent.mac.session = None
    async with asyncio.timeout(5):  # as soon as it looks again
        while not restored:
            await asyncio.sleep(0.01)
    keeper.cancel()


def test_who_is_connected_is_read_from_the_newest_log_as_it_grows(tmp_path):
    host = mac_play.HostLog(tmp_path)
    assert host.clients() is None and mac_play.HostLog(None).clients() is None
    first = tmp_path / "sunshine-20261221-115904-022.log"
    first.write_bytes(b"[x]: Info: CLIENT CONNECTED\r\n[x]: Info: CLIENT DISC")
    assert host.clients() == 1  # half a line says nothing yet
    with first.open("ab") as handle:
        handle.write(b"ONNECTED\r\n[x]: Info: CLIENT CONNECTED\r\n[x]: Info: CLIENT CONNECTED\r\n")
    assert host.clients() == 2
    (tmp_path / "sunshine-20261221-133059-817.log").write_bytes(b"[x]: Info: starting\n")
    assert host.clients() == 0


def test_old_games_are_enlarged_and_the_rest_only_get_more_frames():
    assert b"<ScalingType>Off</ScalingType>" in lossless.profile(120)
    assert b"<ScalingType>LS1</ScalingType>" in lossless.profile(120, "retro")
    assert b"<LSFG3Target>120</LSFG3Target>" in lossless.profile(120, "retro")


async def test_the_frames_change_without_leaving_the_game(house, monkeypatch):
    ran = []

    async def watch(_sample, _tries):
        ran.append(house.agent.mac.motion.mode)
        try:
            await asyncio.Event().wait()
        finally:
            ran.append("stopped")

    monkeypatch.setattr(house.agent.mac.motion, "watch", watch)
    await playing(house)
    order = {"op": "mac", "action": "frames", "session": "abcd1234", "frames": "smooth", "hz": 60}
    assert await house.agent.handle(order) == {"frames": "smooth"}
    await asyncio.sleep(0)
    assert ran == ["smooth"] and house.screen.said == ["2560x1440@120", "2560x1440@60"]
    assert json.loads((house.root / "mac-play.json").read_text())["frames"] == "smooth"
    await house.agent.handle(order)  # the same again changes nothing
    assert ran == ["smooth"] and len(house.screen.said) == 2
    await house.agent.handle({**order, "frames": "native", "hz": 120})
    assert ran == ["smooth", "stopped"] and house.screen.said[-1] == "2560x1440@120"
    for wrong in ({"session": "ffff0000"}, {"frames": "x"}, {"hz": 75}):
        with pytest.raises(ValueError):
            await house.agent.handle({**order, **wrong})


async def test_lossless_scaling_that_cannot_capture_a_game_is_left_alone(house, monkeypatch):
    motion = house.agent.mac.motion
    tries = []

    async def fail(video):
        tries.append(video)
        raise OSError("no output")

    async def sample():
        return 1, 0.0

    async def sleep(_seconds):
        said.append(motion.status)

    said = []
    monkeypatch.setattr(motion, "reconcile", fail)
    monkeypatch.setattr(lossless.asyncio, "sleep", sleep)
    await motion.watch(sample, mac_play.FRAME_TRIES)
    assert len(tries) == mac_play.FRAME_TRIES and motion.status == "failed"
    assert said == ["waiting"]  # its window may not be ready yet: said only when it is given up
