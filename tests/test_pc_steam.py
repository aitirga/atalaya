"""Steam on the PC: its agent reads the games and drives Steam; Atalaya keeps which ones the TV shows."""

import asyncio
import base64
import sys
import time
from pathlib import Path

import pytest
from atalaya_server import pc
from test_assistant import origin
from test_pc import TV_ENTITY, hub, paired, world  # noqa: F401 - fixtures

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "pc_agent"))
from atalaya_pc import chrome, desktop, steam  # noqa: E402
from atalaya_pc.agent import Agent  # noqa: E402
from atalaya_pc.config import Config  # noqa: E402

JPEG = b"\xff\xd8\xff\xe0" + b"cover" * 10


# ---- the agent: reading Steam -----------------------------------------------------------------


def manifest(folder: Path, appid: int, name: str, flags: int = 4, last: int = 0, size: int = 1000) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    (folder / f"appmanifest_{appid}.acf").write_text(
        '"AppState"\n{\n'
        f'\t"appid"\t\t"{appid}"\n\t"name"\t\t"{name}"\n\t"StateFlags"\t\t"{flags}"\n'
        f'\t"installdir"\t\t"{name}"\n\t"SizeOnDisk"\t\t"{size}"\n\t"LastPlayed"\t\t"{last}"\n}}\n'
    )


@pytest.fixture
def steam_root(tmp_path):
    """A Steam with two libraries, a few games, a redistributable and the hours played of one account."""
    root, other = tmp_path / "Steam", tmp_path / "Games"
    apps = root / "steamapps"
    apps.mkdir(parents=True)
    escaped = str(other).replace("\\", "\\\\")
    (apps / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"'
        + str(root).replace("\\", "\\\\")
        + '"\n\t\t"apps"\n\t\t{\n\t\t\t"620"\t\t"1"\n\t\t}\n\t}\n'
        + '\t"1"\n\t{\n\t\t"path"\t\t"'
        + escaped
        + '"\n\t}\n}\n'
    )
    manifest(apps, 620, "Portal 2", last=1_700_000_000)
    manifest(apps, 228980, "Steamworks Common Redistributables")
    manifest(other / "steamapps", 1145360, "Hades", last=1_710_000_000, size=15 << 30)
    manifest(other / "steamapps", 413150, "Stardew Valley", flags=1026)  # updating: not all there
    config = root / "userdata" / "12345" / "config"
    config.mkdir(parents=True)
    (config / "localconfig.vdf").write_text(
        '"UserLocalConfigStore"\n{\n "Software"\n {\n  "Valve"\n  {\n   "Steam"\n   {\n    "apps"\n    {\n'
        '     "620" { "LastPlayed" "1720000000" "Playtime" "1320" }\n'
        '     "1145360" { "Playtime" "45" }\n'
        "    }\n   }\n  }\n }\n}\n"
    )
    return root


class FakeSteam:
    """Windows as steam.py sees it: the registry's keys, the processes and the links opened."""

    def __init__(self, root):
        self._root = root
        self.app = 0
        self.pid = 4242
        self.links = []
        self.ran = []
        self.processes = {}  # pid -> folder
        self.asked = []
        self.ended = []
        self.closes = True  # a game asked to close closes

    def root(self):
        return self._root

    def exe(self):
        return self._root / "steam.exe"

    def running_app(self):
        return self.app

    def steam_pid(self):
        return self.pid

    def user(self):
        return 12345

    def alive(self, pid):
        return pid == self.pid or pid in self.processes

    def open_link(self, link):
        self.links.append(link)

    def run(self, args):
        self.ran.append(args)

    def processes_in(self, folder):
        return [pid for pid, inside in self.processes.items() if inside == folder]

    def ask_to_close(self, pids):
        self.asked.append(set(pids))
        if self.closes:
            for pid in pids:
                self.processes.pop(pid, None)
        return len(pids)

    def end(self, pid):
        self.ended.append(pid)
        self.processes.pop(pid, None)


def test_valve_text_is_read_with_its_escapes_comments_and_conditions():
    text = '// a comment\n"a" { "Path" "C:\\\\Program Files (x86)\\\\Steam" "b" "say \\"hi\\"" [$WIN32] "c" { } }'
    found = steam.parse_vdf(text)
    assert found == {"a": {"Path": "C:\\Program Files (x86)\\Steam", "b": 'say "hi"', "c": {}}}
    assert steam.pick(found, "A", "path") == "C:\\Program Files (x86)\\Steam"
    assert steam.pick(found, "a", "nope", "x") is None


def test_the_games_installed_in_every_library_come_with_their_hours_played_last_first(steam_root):
    games = steam.Steam(FakeSteam(steam_root)).games()
    assert [game.appid for game in games] == [620, 1145360, 413150]  # no redistributable
    portal, hades, stardew = games
    assert portal.last_played == 1_720_000_000 and portal.playtime == 1320  # the account's own, newer
    assert hades.size == 15 << 30 and hades.playtime == 45 and hades.installed
    assert not stardew.installed
    assert "folder" not in portal.said() and portal.said()["name"] == "Portal 2"


def test_a_pc_without_steam_has_no_games_and_says_nothing():
    nothing = steam.Steam(None)
    assert nothing.games() == [] and nothing.status() is None and nothing.cover(620) is None
    with pytest.raises(OSError):
        nothing.launch(620)


def test_the_game_running_and_big_picture_are_said_with_steam(steam_root):
    system = FakeSteam(steam_root)
    found = steam.Steam(system)
    assert found.status([]) == {"running": True, "game": None, "name": None, "closing": False, "bigpicture": False}
    system.app = 1145360
    said = found.status(["Steam Big Picture Mode", "Notepad"])
    assert said["game"] == 1145360 and said["name"] == "Hades" and said["bigpicture"]
    system.pid = 0  # Steam closed: its last RunningAppID means nothing
    assert found.status(["Big Picture"]) == {
        "running": False,
        "game": None,
        "name": None,
        "closing": False,
        "bigpicture": False,
    }


def test_the_cover_is_the_one_the_steam_client_keeps(steam_root):
    cache = steam_root / "appcache" / "librarycache"
    (cache / "620" / "a1b2").mkdir(parents=True)
    (cache / "620" / "a1b2" / "library_600x900.jpg").write_bytes(JPEG)
    cache.joinpath("1145360_header.jpg").write_bytes(JPEG + b"wide")
    (cache / "413150" / "f00d").mkdir(parents=True)  # a newer client's name for the tall cover
    (cache / "413150" / "f00d" / "library_capsule.jpg").write_bytes(JPEG + b"tall")
    (cache / "413150" / "f00d" / "library_hero.jpg").write_bytes(JPEG + b"hero, much bigger" * 9)
    found = steam.Steam(FakeSteam(steam_root))
    assert base64.b64decode(found.cover(620)) == JPEG
    assert found.cover(1145360) is None and base64.b64decode(found.cover(1145360, wide=True)) == JPEG + b"wide"
    assert base64.b64decode(found.cover(413150)) == JPEG + b"tall" and found.cover(413150, wide=True) is None


async def test_a_game_is_started_through_steam_and_closed_as_a_person_would(steam_root):
    system = FakeSteam(steam_root)
    found = steam.Steam(system)
    assert found.launch(620) == {"launched": 620, "name": "Portal 2"}
    assert system.links == ["steam://rungameid/620"]
    with pytest.raises(ValueError, match="not installed"):
        found.launch(999)
    assert await found.quit_game(wait=0) == {"closed": None}  # nothing running
    system.app = 620
    folder = found.folders[620]
    system.processes = {11: folder, 12: folder, 13: "elsewhere"}
    assert await found.quit_game(wait=0.1) == {"closed": 620, "ended": 0}
    assert system.asked == [{11, 12}] and 13 in system.processes
    system.processes, system.closes = {21: folder}, False  # one that does not listen is ended
    assert await found.quit_game(wait=0.1) == {"closed": 620, "ended": 1}
    assert system.ended == [21]
    found.big_picture(True)
    found.shutdown()
    assert system.links[-1] == "steam://open/bigpicture" and system.ran == [
        [str(steam_root / "steam.exe"), "-shutdown"]
    ]


async def test_the_agent_starts_a_game_on_a_clear_screen_and_checks_what_it_is_asked(tmp_path, steam_root):
    system = FakeSteam(steam_root)
    agent = Agent(
        Config("http://x", "t"), chrome.Chrome(tmp_path), None, desktop.StashFile(tmp_path / "s.json"), None, system
    )
    closed = []

    async def quit_player():
        closed.append("player")
        return False

    async def no_page():
        return None

    agent.chrome.quit = quit_player  # never a real Chrome on this machine
    agent.chrome.state = no_page
    agent._quit_mpv = quit_player  # noqa: SLF001
    for bad in (
        {"op": "steam", "action": "launch", "appid": True},
        {"op": "steam", "action": "launch", "appid": "620"},
        {"op": "steam", "action": "uninstall"},
        {"op": "game_cover", "appid": -1},
    ):
        with pytest.raises(ValueError):
            await agent.handle(bad)
    assert not closed and not system.links
    started = await agent.handle({"op": "steam", "action": "launch", "appid": 620})
    assert started == {"launched": 620, "name": "Portal 2", "stashed": 0} and system.links == ["steam://rungameid/620"]
    assert closed == ["player", "player"]  # mpv and Chrome closed first
    listed = await agent.handle({"op": "games"})
    assert listed["steam"] and [game["appid"] for game in listed["games"]] == [620, 1145360, 413150]
    system.app = 620
    assert agent._steam_status()["name"] == "Portal 2"  # noqa: SLF001


# ---- Atalaya: the games of each PC ------------------------------------------------------------

GAMES = [
    {"appid": 620, "name": "Portal 2", "size": 1, "last_played": 100, "playtime": 60, "installed": True},
    {"appid": 1145360, "name": "Hades", "size": 2, "last_played": 300, "playtime": 0, "installed": True},
    {"appid": 413150, "name": " Stardew   Valley ", "last_played": 200},
    {"appid": "x", "name": "Bad"},
    {"appid": 7, "name": ""},
]


class SteamAgent:
    """atalaya-pc 0.10 as Atalaya sees it: it has Steam games, starts them and sends covers."""

    def __init__(self, ws, games=GAMES):
        self.ws = ws
        self.games = games
        self.orders = []

    async def run(self):
        async for message in self.ws:
            order = message.json()
            self.orders.append(order)
            result = {}
            if order["op"] == "games":
                result = {"steam": True, "games": self.games}
            elif order["op"] == "game_cover":
                result = {"jpeg": base64.b64encode(JPEG).decode() if order["appid"] == 620 else None}
            elif order["op"] == "steam":
                result = {"launched": order.get("appid")} if order["action"] == "launch" else {"done": True}
            await self.ws.send_json({"type": "reply", "id": order["id"], "ok": True, "result": result})


async def connected(client, version=None):
    pc_id, token = await paired(client)
    ws = await client.ws_connect("/api/pc/agent", headers={"Authorization": f"Bearer {token}"})
    await ws.send_json({"type": "hello", "version": version or pc.agent_version(), "macs": [], "state": {}})
    agent = SteamAgent(ws)
    task = asyncio.create_task(agent.run())
    await asyncio.sleep(0.1)
    return pc_id, agent, task, ws


async def test_a_pc_that_connects_says_its_games_and_the_house_picks_the_ones_the_tv_shows(world):  # noqa: F811
    client, pcs = world
    pc_id, agent, task, ws = await connected(client)
    assert any(order["op"] == "games" for order in agent.orders)  # read as soon as it connected
    item = pcs.paired[pc_id]
    assert [game["appid"] for game in item.games] == [620, 1145360, 413150]
    assert item.games[2]["name"] == "Stardew Valley" and item.games[2]["size"] == 0
    described = pcs.describe()["pcs"][0]
    assert described["steam"] and described["games"] == []

    put = lambda appid, body: client.put(f"/api/pc/{pc_id}/games/{appid}", json=body, headers=origin(client))  # noqa: E731
    assert (await (await put(620, {"shown": True})).json())["shown"]
    playing = await (await put(413150, {"playing": True})).json()
    assert playing == {"ok": True, "shown": True, "playing": True}
    await put(1145360, {"shown": True})
    library = pcs.describe()["pcs"][0]["games"]
    assert [game["appid"] for game in library] == [413150, 1145360, 620]  # playing first, then played last
    assert library[0]["playing"] and not library[1]["playing"]
    assert (await (await put(413150, {"shown": False})).json())["playing"] is False  # hidden: not playing either
    assert (await put(999, {"shown": True})).status == 400
    assert (await put(620, {"shown": "yes"})).status == 400

    listed = await (await client.get(f"/api/pc/{pc_id}/games", headers=origin(client))).json()
    assert listed["can"] and listed["online"] and len(listed["games"]) == 3
    assert {game["appid"]: game["shown"] for game in listed["games"]} == {620: True, 1145360: True, 413150: False}

    # Uninstalled, a game the house picked stays (not installed); one it did not pick goes.
    agent.games = GAMES[:1]
    await client.get(f"/api/pc/{pc_id}/games?fresh=1", headers=origin(client))
    assert {game["appid"]: game["installed"] for game in item.games} == {620: True, 1145360: False}
    assert "Portal 2" in pcs.path.read_text()
    task.cancel()
    await ws.close()


async def test_playing_puts_the_tv_on_the_pc_and_starts_the_game(world, hub):  # noqa: F811
    client, pcs = world
    hub.states[TV_ENTITY]["s"] = "off"
    pc_id, agent, task, ws = await connected(client)
    answer = await (await client.post(f"/api/pc/{pc_id}/play", json={"appid": 620}, headers=origin(client))).json()
    assert answer["ok"] and answer["tv_on"] and answer["input"] == "HDMI 1"
    assert agent.orders[-1] | {"id": 0} == {"id": 0, "op": "steam", "action": "launch", "appid": 620}
    assert hub.states[TV_ENTITY]["a"]["source"] == "HDMI 1" and pcs.paired[pc_id].before["on"] is False
    assert time.time() - next(g for g in pcs.paired[pc_id].games if g["appid"] == 620)["last_played"] < 5
    refused = await client.post(f"/api/pc/{pc_id}/play", json={"appid": "620"}, headers=origin(client))
    assert refused.status == 400

    closed = await (
        await client.post(f"/api/pc/{pc_id}/steam", json={"action": "quit_game"}, headers=origin(client))
    ).json()
    assert closed["ok"] and agent.orders[-1]["action"] == "quit_game"
    big = await (
        await client.post(f"/api/pc/{pc_id}/steam", json={"action": "bigpicture"}, headers=origin(client))
    ).json()
    assert big["ok"] and big["tv_on"] and agent.orders[-1]["action"] == "bigpicture"
    assert (await client.post(f"/api/pc/{pc_id}/steam", json={"action": "rm"}, headers=origin(client))).status == 400

    # A game started on the PC by hand is the one played last from now.
    await ws.send_json({"type": "state", "state": {"steam": {"running": True, "game": 1145360}}})
    await asyncio.sleep(0.05)
    assert time.time() - next(g for g in pcs.paired[pc_id].games if g["appid"] == 1145360)["last_played"] < 5
    task.cancel()
    await ws.close()


async def test_an_older_agent_starts_no_games(world):  # noqa: F811
    client, pcs = world
    pc_id, agent, task, ws = await connected(client, version="0.9.4")
    assert not any(order["op"] == "games" for order in agent.orders)
    pcs.paired[pc_id].games = [dict(GAMES[0])]
    answer = await client.post(f"/api/pc/{pc_id}/play", json={"appid": 620}, headers=origin(client))
    assert answer.status == 400 and "updating" in (await answer.json())["error"]
    listed = await (await client.get(f"/api/pc/{pc_id}/games", headers=origin(client))).json()
    assert not listed["can"] and listed["games"][0]["appid"] == 620
    task.cancel()
    await ws.close()


async def test_a_cover_comes_from_the_pc_once_and_is_kept(world, monkeypatch):  # noqa: F811
    client, pcs = world
    pc_id, agent, task, ws = await connected(client)
    asked_steam = []

    async def from_steam(appid, name):
        asked_steam.append((appid, name))
        return None

    async def from_store(appid):
        asked_steam.append((appid, "store"))
        return None

    monkeypatch.setattr(pc, "_steam_cover", from_steam)
    monkeypatch.setattr(pc, "_store_header", from_store)
    first = await client.get(f"/api/pc/{pc_id}/games/620/cover")
    assert first.status == 200 and await first.read() == JPEG and first.headers["Content-Type"] == "image/jpeg"
    covers = [order for order in agent.orders if order["op"] == "game_cover"]
    again = await client.get(f"/api/pc/{pc_id}/games/620/cover")
    assert await again.read() == JPEG and len([o for o in agent.orders if o["op"] == "game_cover"]) == len(covers)
    assert (pcs.path.parent / "steam-covers" / "620.jpg").read_bytes() == JPEG
    # None at the PC nor at Steam's: a 404 (the page shows the name), kept as missing for a day.
    assert (await client.get(f"/api/pc/{pc_id}/games/1145360/cover?wide=1")).status == 404
    assert asked_steam == [(1145360, "header.jpg"), (1145360, "store")]
    assert (await client.get(f"/api/pc/{pc_id}/games/1145360/cover?wide=1")).status == 404
    assert len(asked_steam) == 2
    pcs._started = time.time() + 1  # noqa: SLF001 - Atalaya restarted (a new version): looked for again
    assert (await client.get(f"/api/pc/{pc_id}/games/1145360/cover?wide=1")).status == 404
    assert len(asked_steam) == 4
    assert (await client.get(f"/api/pc/{pc_id}/games/999/cover")).status == 404  # not one of its games
    assert (await client.get(f"/api/pc/{pc_id}/games/abc/cover")).status == 404
    task.cancel()
    await ws.close()


def test_the_demo_pc_has_games_and_plays_them(hub):  # noqa: F811
    from atalaya_server.tools import Toolbox

    pcs = pc.demo_pcs(hub, Toolbox(hub).appliances)
    library = pcs.describe()["pcs"][0]["games"]
    assert library[0]["playing"] and library[1]["playing"] and not library[2]["playing"]
    asyncio.run(pcs.links["demo"].ask("steam", action="launch", appid=620))
    assert pcs.links["demo"].state["steam"]["name"] == "Portal 2"


async def test_a_cover_from_steams_servers_comes_whole_even_in_many_pieces(aiohttp_server, monkeypatch):
    from aiohttp import web

    big = b"\xff\xd8\xff" + bytes(range(256)) * 2000  # ~500 kB, sent in many chunks

    async def cover(request):
        response = web.StreamResponse(headers={"Content-Type": "image/jpeg"})
        await response.prepare(request)
        for start in range(0, len(big), 7000):
            await response.write(big[start : start + 7000])
        return response

    app = web.Application()
    app.router.add_get("/{appid}/{name}", cover)
    server = await aiohttp_server(app)
    monkeypatch.setattr(pc, "COVER_URLS", (f"http://127.0.0.1:{server.port}/{{appid}}/{{name}}",))
    assert await pc._steam_cover(620, "library_600x900.jpg") == big  # noqa: SLF001


async def test_monster_train_mods_are_an_optional_launch_of_the_same_install(steam_root):
    system = FakeSteam(steam_root)
    library = steam.Steam(system)
    apps = steam_root / "steamapps"
    base, mods = steam.MONSTER_TRAIN, steam.MONSTER_TRAIN_MODS
    manifest(apps, base, "Monster Train 2")
    folder = apps / "common" / "Monster Train 2"
    assert mods not in {g.appid for g in library.games()}
    for path in ("winhttp.dll", "BepInEx/core/BepInEx.Preloader.dll", "BepInEx/plugins/DivineWar/DivineWar.dll"):
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).touch()
    ini = folder / "doorstop_config.ini"
    ini.write_text("[General]\nenabled = false\n")
    games = {g.appid: g for g in library.games()}
    assert games[mods].said() == {
        **games[base].said(),
        "appid": mods,
        "name": "Monster Train 2 - Mods",
        "base_appid": base,
    }
    library.launch(base)
    assert system.links == ["steam://rungameid/2742830"]
    library.launch(mods)
    assert system.ran == [[str(system.exe()), "-applaunch", "2742830", "--doorstop-enabled", "true"]]
    system.app = base
    logs = steam_root / "logs"
    logs.mkdir()
    (logs / "console_log.txt").write_text(
        "GameAction [AppID 2742830, ActionID 3] : LaunchApp changed task to Completed"
    )
    assert library.launch_step(mods, 0) == ("done", None)
    process = logs / "gameprocess_log.txt"
    launch = 'AppID 2742830 adding PID 22 as a tracked process "MonsterTrain2.exe"'
    process.write_text(launch + " --doorstop-enabled true\n")
    assert library.status()["game"] == mods
    with pytest.raises(ValueError, match="Close Monster Train"):
        library.launch(base)
    system.processes = {22: str(folder)}
    assert await library.quit_game(wait=0.1) == {"closed": mods, "ended": 0}
    process.write_text(launch + " --doorstop-enabled true\n" + launch)
    assert library.running_app() == base
    ini.unlink()
    with pytest.raises(ValueError, match="not installed"):
        library.launch(mods)


async def test_library_launches_variant_by_its_id_but_reuses_steam_cover(world):  # noqa: F811
    client, pcs = world
    pc_id, agent, task, ws = await connected(client)
    try:
        mods = 620 | (1 << 31)
        agent.games = [*GAMES, {"appid": mods, "name": "Portal 2 - Mods", "base_appid": 620}]
        route = f"/api/pc/{pc_id}"
        await client.get(f"{route}/games?fresh=1", headers=origin(client))
        selected = await client.put(f"{route}/games/{mods}", json={"shown": True}, headers=origin(client))
        assert selected.status == 200 and pcs.describe()["pcs"][0]["games"][0]["base_appid"] == 620
        assert await (await client.get(f"{route}/games/{mods}/cover")).read() == JPEG
        assert agent.orders[-1]["appid"] == 620
        played = await client.post(f"{route}/play", json={"appid": mods}, headers=origin(client))
        assert played.status == 200 and agent.orders[-1]["appid"] == mods
    finally:
        task.cancel()
        await ws.close()


def test_purchased_windows_games_are_installable_but_not_launchable_until_ready(steam_root):
    import struct

    def number(n):
        return struct.pack("<I", n)

    def package(package_id, ids):
        appids = b"".join(b"\x02" + str(i).encode() + b"\0" + number(n) for i, n in enumerate(ids))
        return (
            number(package_id) + bytes(32) + b"\0" + str(package_id).encode() + b"\0\0appids\0" + appids + b"\x08" * 3
        )

    cache = steam_root / "appcache"
    (cache / "appinfo").mkdir(parents=True)
    (cache / "packageinfo.vdf").write_bytes(
        number(0x06565528) + number(1) + package(0, [11]) + package(42, [42, 43, 44]) + number(0xFFFFFFFF)
    )
    keys = b"appinfo\0common\0name\0type\0oslist\0"
    table = body = b""
    for appid in (11, 42, 43, 44, 45):
        kind = b"DLC" if appid == 43 else b"Game"
        oslist = b"macos" if appid == 44 else b"windows,macos"
        data = bytes(20) + b"\0" + number(0) + b"\0" + number(1)
        for i, value in enumerate((b"Shroom and Gloom", kind, oslist), 2):
            data += b"\x01" + number(i) + value + b"\0"
        data += b"\x08" * 3
        table += struct.pack("<III", appid, len(body), len(data)) + bytes(68)
        body += data
    shard = cache / "appinfo/appinfo_f8.vdf"
    header = struct.pack("<11I", 0x0756442A, 1, 248, 256, 5, len(table), 5, len(keys), len(body), 0, 0)
    shard.write_bytes(header + table + keys + body)
    system = FakeSteam(steam_root)
    client = steam.Steam(system)
    library = {game.appid: game for game in client.games()}
    assert set(library) == {620, 1145360, 413150, 42}
    assert library[42].installable and not library[42].installed and 42 not in client.names
    with pytest.raises(ValueError, match="not installed"):
        client.launch(42)
    for appid in (11, 43, 44, 45, steam.MONSTER_TRAIN_MODS):
        with pytest.raises(ValueError, match="biblioteca"):
            client.install(appid)
    assert not client.install(42)["installed"]
    manifest(steam_root / "steamapps", 42, "Shroom and Gloom", flags=1026)
    assert client.install(42)["downloading"]
    assert system.links == ["steam://install/42"]
    manifest(steam_root / "steamapps", 42, "Shroom and Gloom")
    assert client.install(42)["installed"]
    assert len([game for game in client.games() if game.appid == 42]) == 1
    client.launch(42)
    assert system.links[-1] == "steam://rungameid/42"
    shard.write_bytes(header)
    (cache / "packageinfo.vdf").write_bytes(number(0x06565528) + bytes(14))
    assert len(client.games()) == 4


async def test_install_wakes_only_the_pc_and_a_missing_game_cannot_be_installed(world):  # noqa: F811
    client, pcs = world
    pc_id, agent, task, ws = await connected(client)
    agent.games = [*GAMES, {"appid": 42, "name": "New", "installed": False, "installable": True}]
    await pcs.read_games(pc_id, fresh=True)
    pcs.choose_game(pc_id, 42, {"shown": True})
    with pytest.raises(pc.PcError, match="instalar"):
        await pcs.play(pc_id, 42)
    path = f"/api/pc/{pc_id}/games/42/install"
    assert (await client.post(path, headers=origin(client), json={})).status == 200
    assert agent.orders[-1]["op"] == "install_game" and agent.orders[-1]["appid"] == 42
    agent.games = GAMES
    await pcs.read_games(pc_id, fresh=True)
    assert (await client.post(path, headers=origin(client), json={})).status == 400
    assert not any(order["op"] == "steam" for order in agent.orders)
    await ws.close()
    await task
