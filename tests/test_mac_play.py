"""A PC's game played on the Mac, from the page: both agents told what to do, and everything back afterwards."""

import asyncio
import json
import time

import pytest
from atalaya_server import mac_play, macs, pc
from atalaya_server.app import create_app
from atalaya_server.tools import Toolbox
from test_assistant import origin
from test_pc import TV_ENTITY, WEB, hub, paired  # noqa: F401 - fixtures

HADES, PORTAL = 1145360, 620
GAMES = [{"appid": HADES, "name": "Hades"}, {"appid": PORTAL, "name": "Portal 2"}]
IDLE = {"steam": {"game": None}, "idle": 3, "mac": {"clients": 0, "session": None, "last": None}}


class Machine:
    """An agent as Atalaya sees it: its socket, what it was asked, and what it answers."""

    def __init__(self, ws):
        self.ws = ws
        self.orders = []
        self.fail = {}  # op (or op/action) -> what it says instead
        self.on = lambda order: {}

    async def run(self):
        async for message in self.ws:
            order = message.json()
            self.orders.append(order)
            wrong = self.fail.get(order["op"]) or self.fail.get(f"{order['op']}/{order.get('action')}")
            if wrong:
                await self.ws.send_json({"type": "reply", "id": order["id"], "ok": False, "error": wrong})
                continue
            result = self.on(order)
            await self.ws.send_json({"type": "reply", "id": order["id"], "ok": True, "result": result})

    def asked(self, op):
        return [order for order in self.orders if order["op"] == op]

    async def say(self, state):
        await self.ws.send_json({"type": "state", "state": state})
        await asyncio.sleep(0.05)


class World:
    def __init__(self, client, pcs, play):
        self.client, self.pcs, self.play = client, pcs, play
        self.tasks = []
        self.ms = 4.0
        self.free = True  # whether the Mac could ask the PC to put everybody out

    async def post(self, path, body, method="post"):
        return await getattr(self.client, method)(path, json=body, headers=origin(self.client))

    async def ask(self, **body):
        answer = await self.post(f"/api/pc/{self.pc_id}/mac", body)
        return answer.status, await answer.json()

    async def connect(self, path, token, hello, on=lambda order: {}):
        ws = await self.client.ws_connect(path, headers={"Authorization": f"Bearer {token}"})
        await ws.send_json({"type": "hello", **hello})
        machine = Machine(ws)
        machine.on = on
        self.tasks.append(asyncio.create_task(machine.run()))
        await asyncio.sleep(0.05)
        return machine

    async def pc_connects(self, state=IDLE):
        self.pc = await self.connect(
            "/api/pc/agent",
            self.pc_token,
            {"version": pc.agent_version(), "macs": ["AA:BB:CC:DD:EE:FF"], "state": state},
            lambda order: {"steam": True, "games": GAMES} if order["op"] == "games" else {"ready": True},
        )

    async def mac_connects(self):
        about = {"version": "6.2.0", "hosts": ["Salon-PC"]}
        hello = {"version": macs.agent_version(macs.AGENT_DIR), "moonlight": about, "state": {"phase": "off"}}
        self.mac = await self.connect(
            "/api/mac/agent",
            self.mac_token,
            hello,
            lambda order: {"ms": self.ms} if order["op"] == "probe" else {"open": True, "free": self.free},
        )

    def session(self, phase="playing", **more):
        """The PC's state while it plays what Atalaya asked for."""
        (order,) = [order for order in self.pc.asked("mac") if order["action"] == "start"][-1:]
        now = {"id": order["session"], "appid": order["appid"], "name": "Hades", "phase": phase, "left": None} | more
        return {**IDLE, "steam": {"game": HADES}, "mac": {"clients": 1, "session": now, "last": None}}

    def over(self, reason="closed"):
        last = {"id": self.pc.asked("mac")[0]["session"], "reason": reason}
        return {**IDLE, "mac": {"clients": 0, "session": None, "last": last}}


@pytest.fixture
async def world(hub, tmp_path, aiohttp_client, monkeypatch):  # noqa: F811
    monkeypatch.setattr(mac_play, "SLEEP_AFTER_SECONDS", 0.05)
    monkeypatch.setattr(mac_play, "MISSING_SECONDS", 0.3)
    app = create_app(hub, static_dir=WEB, language="es")
    pcs = pc.Pcs(hub, Toolbox(hub).appliances, tmp_path / "pcs.json")
    pc.setup(app, pcs)
    play = mac_play.create(pcs, tmp_path)
    play.macs.person = "person.ana"  # whom the demo house takes these browsers for
    macs.setup(app, play.macs)
    mac_play.setup(app, play)
    client = await aiohttp_client(app)
    found = World(client, pcs, play)
    found.pc_id, found.pc_token = await paired(client)
    code = (await (await found.post("/api/mac/pairing", {})).json())["code"]
    answer = await (await client.post("/api/mac/pair", json={"code": code, "name": "MacBook"})).json()
    found.mac_id, found.mac_token = answer["id"], answer["token"]
    await found.pc_connects()
    await found.mac_connects()
    yield found
    for task in found.tasks:
        task.cancel()


async def test_one_tap_gets_the_pc_ready_then_opens_moonlight_and_leaves_the_tv_alone(world, hub):  # noqa: F811
    hub.states[TV_ENTITY]["s"] = "off"
    status, answer = await world.ask(action="play", appid=HADES)
    assert status == 200 and answer["picture"] == "home"
    (start,) = world.pc.asked("mac")
    assert (start["action"], start["appid"], start["replace"]) == ("start", HADES, False)
    assert (start["width"], start["height"], start["hz"], start["frames"]) == (2560, 1440, 120, "native")
    (opened,) = world.mac.asked("open")
    assert opened["session"] == start["session"] and opened["host"] == "SALON-PC"
    assert (opened["width"], opened["hz"], opened["kbps"]) == (2560, 120, 70_000)
    assert hub.states[TV_ENTITY]["s"] == "off" and world.pc.asked("steam") == []
    shown = world.pcs.describe()["mac"]
    assert shown["session"]["appid"] == HADES and shown["starting"] is None
    assert shown["macs"][0]["online"] and shown["macs"][0]["moonlight"]["version"] == "6.2.0"
    assert "token" not in json.dumps(shown)


@pytest.mark.parametrize(
    ("ms", "picture", "kbps"), [(24.0, "away", 30_000), (140.0, "light", 20_000), (None, "light", 20_000)]
)
async def test_the_picture_is_the_one_the_network_can_carry(world, ms, picture, kbps):
    world.ms = ms
    _status, answer = await world.ask(action="play", appid=HADES)
    assert answer["picture"] == picture
    assert world.mac.asked("open")[0]["kbps"] == kbps and world.mac.asked("open")[0]["hz"] == 60
    assert world.pc.asked("mac")[0]["hz"] == 120  # the monitor stays quick, so frames are caught sooner


async def test_the_moonlight_that_opens_first_is_chosen_for_each_mac(world, tmp_path):
    assert (await world.ask(action="play", appid=HADES))[0] == 200
    assert world.mac.asked("open")[0]["client"] == "enhanced"
    path = f"/api/mac/{world.mac_id}"
    assert (await world.post(path, {"client": "chrome"})).status == 400
    assert (await world.post(path, {"client": "moonlight"})).status == 200
    await world.pc.say(world.session("away", left=60))
    assert (await world.ask(action="resume"))[0] == 200
    assert world.mac.asked("open")[-1]["client"] == "moonlight"
    assert world.play.describe()["macs"][0]["client"] == "moonlight"
    assert macs.Macs(tmp_path / "macs.json").paired[world.mac_id].client == "moonlight"


async def test_the_other_moonlight_and_how_the_update_goes_are_said(world):
    await world.ask(action="play", appid=HADES)
    session = world.play.session["id"]
    assert world.play.describe()["session"].get("instead") is None
    state = {"phase": "open", "session": session, "client": "moonlight", "instead": True}
    enhanced = {"version": "2026.1214.1", "hosts": ["PC"], "building": None, "problem": {"tag": "v3", "what": "build"}}
    await world.mac.ws.send_json(
        {
            "type": "state",
            "state": state,
            "moonlight": {"version": "6.2.0", "hosts": ["Salon-PC"], "enhanced": enhanced},
        }
    )
    await asyncio.sleep(0.05)
    assert world.play.describe()["session"]["instead"] == "moonlight"
    known = world.play.describe()["macs"][0]["moonlight"]
    assert known["version"] == "6.2.0" and known["enhanced"] == enhanced | {"problem": "v3"}


async def test_the_game_over_on_the_pc_closes_moonlight_and_a_pc_that_was_on_stays_on(world):
    await world.ask(action="play", appid=HADES)
    await world.pc.say(world.session())
    assert world.mac.asked("close") == []
    await world.pc.say(world.over())
    await asyncio.sleep(0.15)
    assert len(world.mac.asked("close")) == 1 and world.pc.asked("sleep") == []
    assert world.pcs.describe()["mac"]["session"] is None


async def test_a_pc_woken_for_the_game_goes_back_to_sleep_unless_somebody_uses_it(world, monkeypatch):
    waking = []

    async def wake(pc_id, *, quiet=False):
        waking.append(quiet)
        world.pcs._waking[pc_id] = time.time() + 5
        world.tasks.append(asyncio.create_task(world.pc_connects()))
        return True

    monkeypatch.setattr(world.pcs, "wake", wake)
    monkeypatch.setattr(pc, "WAKE_SECONDS", 2.0)
    await world.pc.ws.close()
    await asyncio.sleep(0.05)
    status, _answer = await world.ask(action="play", appid=HADES)
    assert status == 200 and waking == [True]  # quietly: without the TV
    await asyncio.sleep(0.1)  # the fixture's own wait for the PC that woke
    await world.pc.say(world.session())
    await world.pc.say(world.over("left"))
    world.pcs.links[world.pc_id].used = time.monotonic() - 100
    await asyncio.sleep(0.15)
    assert len(world.pc.asked("sleep")) == 1


async def test_nothing_is_closed_without_asking_and_replacing_is_explicit(world):
    await world.pc.say({**IDLE, "steam": {"game": PORTAL, "name": "Portal 2"}})
    status, answer = await world.ask(action="play", appid=HADES)
    assert status != 200 and "Portal 2" in json.dumps(answer) and world.pc.asked("mac") == []
    status, _answer = await world.ask(action="play", appid=HADES, replace=True)
    assert status == 200 and world.pc.asked("mac")[0]["replace"] is True


async def test_a_moonlight_in_use_or_a_pc_without_vibepollo_is_said(world):
    await world.pc.say({**IDLE, "mac": {"clients": 1, "session": None, "last": None}})
    _status, answer = await world.ask(action="play", appid=HADES)
    assert "Moonlight" in json.dumps(answer)
    await world.pc.say({**IDLE, "mac": None})
    _status, answer = await world.ask(action="play", appid=HADES)
    assert "Vibepollo" in json.dumps(answer) and world.pc.asked("mac") == []


async def test_a_mac_that_is_off_or_a_moonlight_that_does_not_open_leaves_the_pc_as_it_was(world):
    world.mac.fail["open"] = "Moonlight no se ha abierto"
    status, answer = await world.ask(action="play", appid=HADES)
    assert status != 200 and "Moonlight no se ha abierto" in json.dumps(answer)
    assert [order["action"] for order in world.pc.asked("mac")] == ["start", "close"]
    assert world.play.session is None and world.play.starting is None

    await world.mac.ws.close()
    await asyncio.sleep(0.05)
    status, answer = await world.ask(action="play", appid=HADES)
    assert status != 200 and "Mac" in json.dumps(answer) and len(world.pc.asked("mac")) == 2


async def test_back_to_the_game_that_waits_and_with_a_lighter_picture(world):
    status, _answer = await world.ask(action="resume")
    assert status != 200
    await world.ask(action="play", appid=HADES)
    await world.pc.say(world.session("away", left=90))
    status, _answer = await world.ask(action="resume")
    first, second = world.mac.asked("open")
    assert status == 200 and first["session"] == second["session"]
    await world.ask(action="lighter")
    assert len(world.mac.asked("close")) == 1 and world.mac.asked("open")[-1]["width"] == 1920
    again, _answer = await world.ask(action="play", appid=HADES)  # tapped in the library
    assert again == 200 and len(world.pc.asked("mac")) == 1


async def test_closing_from_the_phone_is_done_by_the_pc(world):
    await world.ask(action="play", appid=HADES)
    status, _answer = await world.ask(action="close")
    assert status == 200 and [order["action"] for order in world.pc.asked("mac")] == ["start", "close"]


async def test_atalaya_restarted_in_the_middle_still_follows_the_game(world, tmp_path):
    await world.ask(action="play", appid=HADES)
    again = mac_play.MacPlay(world.pcs, world.play.macs, tmp_path / "mac-play.json")
    world.play.session = None  # the one before is gone
    again.seen(world.pc_id, world.session())
    assert again.session["appid"] == HADES
    again.seen(world.pc_id, world.over())
    await asyncio.sleep(0.05)
    assert again.session is None and len(world.mac.asked("close")) == 1


async def test_a_mac_without_network_when_the_game_ended_closes_moonlight_when_it_is_back(world):
    await world.ask(action="play", appid=HADES)
    await world.pc.say(world.session())
    session = world.mac.asked("open")[0]["session"]
    await world.mac.say({"phase": "open", "session": session})
    assert world.mac.asked("close") == []
    await world.mac.ws.close()
    await world.pc.say(world.over())
    await world.mac_connects()
    assert world.mac.asked("close") == []  # what it says when it dials in is empty here
    await world.mac.say({"phase": "open", "session": session})
    assert len(world.mac.asked("close")) == 1
    await world.mac.say({"phase": "off", "session": None})
    assert len(world.mac.asked("close")) == 1


async def test_a_late_state_does_not_end_a_game_but_one_missing_for_good_does(world):
    await world.ask(action="play", appid=HADES)
    await world.pc.ws.send_json({"type": "state", "state": IDLE})  # sent before the game started
    await world.pc.say(world.session())
    await asyncio.sleep(0.1)
    assert world.play.session is not None and world.mac.asked("close") == []
    await asyncio.sleep(0.3)
    assert world.play.session is not None
    await world.pc.say(IDLE)  # its agent started again, and there is nothing
    await asyncio.sleep(0.45)
    assert world.play.session is None and len(world.mac.asked("close")) == 1


async def test_meanwhile_the_pc_is_in_use_and_not_for_the_tv(world, hub):  # noqa: F811
    await world.ask(action="play", appid=HADES)
    await world.pc.say(world.session())
    hub.states[TV_ENTITY]["s"] = "off"
    for path, body in (("play", {"appid": PORTAL}), ("show", {}), ("watch", {"url": "https://twitch.tv/x"})):
        answer = await world.post(f"/api/pc/{world.pc_id}/{path}", body)
        assert answer.status != 200 and (await answer.json())["error"] == pc.BUSY
    assert hub.states[TV_ENTITY]["s"] == "off"
    assert pc.in_use({"mac": {"clients": 1, "session": None}}) == "mac"  # Moonlight opened by hand
    assert pc.in_use({"mac": {"clients": 0, "session": {"phase": "away"}}}) == "mac"
    assert pc.in_use(IDLE) is None and pc.in_use({"mac": None}) is None


async def test_each_game_keeps_how_its_frames_are_made(world, tmp_path):
    assert (await world.ask(action="frames", appid=HADES, frames="retro"))[0] == 200
    assert (await world.ask(action="frames", appid=HADES, frames="more"))[0] != 200
    assert (await world.ask(action="frames", appid="1", frames="retro"))[0] != 200
    world.ms = 30.0
    await world.ask(action="play", appid=HADES)
    order = world.pc.asked("mac")[0]
    assert (order["frames"], order["hz"]) == ("retro", 60)  # frames past the stream's rate would be thrown away
    assert json.loads((tmp_path / "mac-play.json").read_text())["frames"] == {str(HADES): "retro"}
    await world.ask(action="frames", appid=HADES, frames="auto")
    assert world.play.frames == {}


async def test_the_frames_change_while_the_game_is_played(world):
    world.ms = 30.0
    await world.ask(action="play", appid=HADES)
    await world.pc.say(world.session())
    assert (await world.ask(action="frames", appid=HADES, frames="smooth"))[0] == 200
    order = world.pc.asked("mac")[-1]
    assert (order["action"], order["frames"], order["hz"]) == ("frames", "smooth", 60)
    assert order["session"] == world.play.session["id"]
    await world.ask(action="frames", appid=PORTAL, frames="smooth")  # another game: only remembered
    assert world.pc.asked("mac")[-1] is order


async def test_a_lighter_picture_also_slows_the_generated_frames(world):
    await world.ask(action="frames", appid=HADES, frames="smooth")
    await world.ask(action="play", appid=HADES)
    assert world.pc.asked("mac")[0]["hz"] == 120  # at home the picture goes at 120
    await world.pc.say(world.session())
    assert (await world.ask(action="lighter"))[0] == 200
    assert [(order["action"], order["hz"]) for order in world.pc.asked("mac")] == [("start", 120), ("frames", 60)]


async def test_another_game_right_after_one_waits_for_its_moonlight_to_leave(world):
    await world.ask(action="play", appid=HADES)
    await world.pc.say(world.session())
    leaving = {**world.over("asked"), "mac": {**world.over("asked")["mac"], "clients": 1}}
    await world.pc.say(leaving)  # over, but Vibepollo has not seen its Moonlight go
    asked = asyncio.create_task(world.ask(action="play", appid=PORTAL))
    await asyncio.sleep(0.4)
    assert not asked.done() and len(world.pc.asked("mac")) == 1
    await world.pc.say(world.over("asked"))
    assert (await asked)[0] == 200 and world.pc.asked("mac")[-1]["appid"] == PORTAL


async def test_somebody_elses_moonlight_is_said_at_once(world):
    await world.pc.say({**IDLE, "mac": {"clients": 1, "session": None, "last": None}})
    status, answer = await world.ask(action="play", appid=HADES)
    assert status != 200 and "Moonlight" in answer["error"] and world.pc.asked("mac") == []


async def test_forcing_puts_out_who_is_connected_and_opens_this_one(world):
    await world.pc.say({**IDLE, "mac": {"clients": 1, "session": None, "last": None}})
    status, answer = await world.ask(action="play", appid=HADES)
    assert status != 200 and answer["force"] is True and world.mac.asked("free") == []
    status, _answer = await world.ask(action="play", appid=HADES, force=True)
    assert status == 200 and world.mac.asked("free")[0]["host"] == "SALON-PC"
    (start,) = world.pc.asked("mac")
    assert start["action"] == "start" and start["force"] is True and start["replace"] is False
    assert [order["op"] for order in world.mac.orders] == ["probe", "free", "open"]


async def test_forcing_another_game_closes_the_one_on_the_mac_but_never_one_not_spoken_of(world):
    await world.ask(action="play", appid=HADES)
    await world.pc.say(world.session())
    status, answer = await world.ask(action="play", appid=PORTAL)
    assert status != 200 and answer["force"] is True and "Hades" in answer["error"]
    assert (await world.ask(action="play", appid=PORTAL, force=True))[0] == 200
    assert [order["action"] for order in world.pc.asked("mac")] == ["start", "close", "start"]
    assert world.play.session["appid"] == PORTAL

    world.play.session = None
    await world.pc.say({**IDLE, "steam": {"game": PORTAL, "name": "Portal 2"}, "mac": {"clients": 1, "session": None}})
    status, answer = await world.ask(action="play", appid=HADES, force=True)  # the page did not know of it
    assert status != 200 and answer["force"] is True and "Portal 2" in answer["error"]
    assert len(world.pc.asked("mac")) == 3 and len(world.mac.asked("free")) == 1


async def test_reconnecting_keeps_the_game_also_when_it_is_not_the_one_kept_here(world):
    await world.ask(action="play", appid=HADES)
    await world.pc.say(world.session())
    session = world.play.session
    assert (await world.ask(action="resume", force=True))[0] == 200
    assert [order["op"] for order in world.mac.orders][-2:] == ["free", "open"] and world.play.session == session

    world.play.session = None  # Atalaya lost its file
    assert (await world.ask(action="play", appid=HADES, force=True))[0] == 200
    assert world.play.session["id"] == session["id"] == world.mac.asked("open")[-1]["session"]
    assert [order["action"] for order in world.pc.asked("mac")] == ["start"]  # the game itself was never touched


async def test_a_mac_that_cannot_ask_the_pc_waits_for_it_to_be_free(world, monkeypatch):
    monkeypatch.setattr(mac_play, "LET_GO_SECONDS", 0.3)
    world.free = False
    await world.pc.say({**IDLE, "mac": {"clients": 1, "session": None, "last": None}})
    status, answer = await world.ask(action="play", appid=HADES, force=True)
    assert status != 200 and "No he podido" in answer["error"] and world.pc.asked("mac") == []
    assert world.play.session is None and world.play.starting is None
    asked = asyncio.create_task(world.ask(action="play", appid=HADES, force=True))
    await asyncio.sleep(0.1)
    await world.pc.say(IDLE)
    assert (await asked)[0] == 200


async def test_an_unknown_key_does_not_connect_and_a_code_works_once(world):
    from aiohttp import WSServerHandshakeError

    for headers in ({}, {"Authorization": "Bearer "}, {"Authorization": f"Bearer {world.pc_token}"}):
        with pytest.raises(WSServerHandshakeError):
            await world.client.ws_connect("/api/mac/agent", headers=headers)
    code = (await (await world.post("/api/mac/pairing", {})).json())["code"]
    wrong = await world.client.post("/api/mac/pair", json={"code": "no", "name": "x"})
    odd = await world.client.post("/api/mac/pair", json={"code": "ñandú", "name": "x"})
    right = await world.client.post("/api/mac/pair", json={"code": code, "name": "MacBook"})
    again = await world.client.post("/api/mac/pair", json={"code": code, "name": "Otro"})
    assert (wrong.status, odd.status, right.status, again.status) == (403, 403, 200, 403)
    assert (await right.json())["id"] == world.mac_id  # the same Mac, with a new key


async def test_the_installer_comes_with_this_address_and_only_for_a_code_that_waits(world):
    gone = await (await world.client.get("/mac/install.sh?code=000000")).text()
    assert "exit 1" in gone and "uv" not in gone
    answer = await (await world.post("/api/mac/pairing", {})).json()
    assert answer["command"].startswith("curl -fsSL 'http://127.0.0.1")
    script = await (await world.client.get(f"/mac/install.sh?code={answer['code']}")).text()
    assert "__" not in script.replace("__pycache__", "") and answer["code"] in script
    name, body = pc.agent_package(macs.AGENT_DIR, macs.PACKAGE)
    assert name.startswith("atalaya_mac-") and f"/mac/{name}" in script
    served = await world.client.get(f"/mac/{name}")
    assert await served.read() == body and (await world.client.get("/mac/other.tar.gz")).status == 404


async def test_an_older_mac_is_told_to_update_from_here(world):
    await world.mac.ws.close()
    old = await world.connect("/api/mac/agent", world.mac_token, {"version": "0.0.1", "state": {}})
    (order,) = old.asked("update")
    assert order["package"].endswith(f"/mac/{pc.agent_package(macs.AGENT_DIR, macs.PACKAGE)[0]}")


async def test_the_demo_house_plays_on_its_mac(hub, monkeypatch):  # noqa: F811
    pcs = pc.demo_pcs(hub, Toolbox(hub).appliances)
    play = mac_play.demo(pcs)
    appid = pcs.paired["demo"].games[0]["appid"]
    await play.play("demo", appid)
    assert pc.mac_session(pcs.links["demo"].state)["phase"] == "playing" and play.session
    await play.close("demo")
    await asyncio.sleep(0)
    assert play.session is None and pc.mac_session(pcs.links["demo"].state) is None
