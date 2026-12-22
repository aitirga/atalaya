"""atalaya-mac: Moonlight Enhanced built from each new release, put in place, and taken back when it does not work."""

import plistlib
import sys
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "mac_agent"))
from atalaya_mac import agent, enhanced, moonlight  # noqa: E402
from atalaya_mac.config import Config  # noqa: E402

DAY = 86400
BUILD = """#!/bin/bash
echo "$1" >> "$2/asked"
[ "$1" = v9 ] && exit 1
[ "$1" = v8 ] && sleep 30
mkdir -p "$2/MoonlightEnhanced.app/Contents"
cat > "$2/MoonlightEnhanced.app/Contents/Info.plist" <<EOF
<plist version="1.0"><dict><key>CFBundleShortVersionString</key><string>${1#v}</string>
<key>AtalayaLaunch</key><integer>1</integer></dict></plist>
EOF
"""


class FakePlayer:
    playing = False

    def busy(self):
        return self.playing

    def about(self):
        return {"moonlight": {"version": "6.2.0", "hosts": ["PC"]}, "enhanced": {"version": "1", "hosts": ["PC"]}}


def put(app, version, ours=True):
    (app / "Contents").mkdir(parents=True)
    info = {"CFBundleShortVersionString": version} | ({"AtalayaLaunch": 1} if ours else {})
    (app / "Contents" / "Info.plist").write_bytes(plistlib.dumps(info))


@pytest.fixture
def one(tmp_path, monkeypatch):
    script = tmp_path / "build.sh"
    script.write_text(BUILD)
    monkeypatch.setattr(enhanced, "SCRIPT", script)
    monkeypatch.setattr(enhanced, "LOOK_SECONDS", 0.05)
    monkeypatch.setattr(enhanced, "_said", lambda *command: "Now drawing from 'AC Power'")
    monkeypatch.setattr(enhanced.macos, "programs", dict)  # nothing open
    app = tmp_path / "Applications" / "MoonlightEnhanced.app"
    put(app, "1")
    return enhanced.Enhanced(FakePlayer(), tmp_path / "kept", app)


def release(tag, days, **more):
    out = datetime.fromtimestamp(time.time() - days * DAY, UTC).isoformat().replace("+00:00", "Z")
    return {"tag_name": tag, "published_at": out, **more}


def test_the_newest_release_that_others_have_already_tried():
    out = [
        release("v2026.1220.1", 1),
        release("v2026.1214.9", 8),
        release("v2026.1214.74432", 7),
        release("nightly", 9),
    ]
    assert enhanced.newest(out, time.time()) == "v2026.1214.74432"
    assert enhanced.newest([*out, release("v2026.1215.1", 5, draft=True)], time.time()) == "v2026.1214.74432"
    assert enhanced.newest({"message": "rate limit"}, time.time()) is None


async def test_a_new_one_takes_its_place_and_stays_when_it_shows_a_picture(one):
    said = []
    one.on_change = lambda: said.append(one.said()["building"])
    assert await one.update("v2")
    assert one.version() == "2" and said[0] == "v2" and one.said() == {"building": None, "problem": None}
    one.result("moonlight", False)  # nothing to do with it
    one.result("enhanced", True)
    one.result("enhanced", False)  # later on, the network: not its fault
    assert one.version() == "2" and one.said()["problem"] is None


async def test_a_new_one_without_a_picture_is_taken_back_and_not_tried_again(one, monkeypatch):
    await one.update("v2")
    again = enhanced.Enhanced(one.player, one.path.parent, one.app)  # this program started again meanwhile
    again.result("enhanced", False)
    assert again.version() == "1" and again.said()["problem"] == {"tag": "v2", "what": "picture"}
    assert again.kept["bad"] == ["v2"]


async def test_one_that_cannot_be_built_leaves_the_one_there_was(one):
    assert await one.update("v9")
    assert one.version() == "1" and one.said()["problem"] == {"tag": "v9", "what": "build"}


async def test_a_game_stops_the_build(one, monkeypatch):
    one.on_change = lambda: setattr(one.player, "playing", True)  # it starts right then
    assert not await one.update("v8")
    assert one.version() == "1" and one.said() == {"building": None, "problem": None}


async def test_one_that_is_open_is_not_replaced_until_it_is_closed(one, monkeypatch):
    looks = [{7: f"{one.app}/Contents/MacOS/MoonlightEnhanced"}] * 2 + [{7: "/bin/zsh"}]
    monkeypatch.setattr(enhanced.macos, "programs", lambda: looks.pop(0))
    assert await one.update("v2")
    assert looks == [] and one.version() == "2"


async def test_looking_for_a_new_one(one, monkeypatch, aiohttp_server):
    from aiohttp import web

    found = [release("v3", 10)]

    async def releases(_request):
        return web.json_response(found)

    app = web.Application()
    app.router.add_get("/releases", releases)
    server = await aiohttp_server(app)
    monkeypatch.setattr(enhanced, "RELEASES", str(server.make_url("/releases")))
    one.player.playing = True
    assert not await one.update() and one.version() == "1"
    one.player.playing = False
    assert await one.update() and one.version() == "3"
    assert await one.update() and (one.work / "asked").read_text() == "v3\n"  # already there
    found.insert(0, release("v9", 5))
    assert await one.update() and await one.update()
    assert (one.work / "asked").read_text() == "v3\nv9\n" and one.version() == "3"  # it does not build: once


async def test_the_official_one_is_left_alone(one, tmp_path):
    app = tmp_path / "Official" / "MoonlightEnhanced.app"
    put(app, "1", ours=False)
    other = enhanced.Enhanced(FakePlayer(), tmp_path / "other", app)
    assert await other.update() and other.version() is None and not other.work.exists()


def test_what_the_mac_says_is_also_read_by_an_older_atalaya(one):
    one.building = "v2"
    about = agent.Agent(Config("http://atalaya:8099", "t"), one.player, one).about()
    assert (about["version"], about["hosts"]) == ("6.2.0", ["PC"])
    assert about["enhanced"] == {"version": "1", "hosts": ["PC"], "building": "v2", "problem": None}


def test_the_recipe_goes_with_the_program():
    folder = enhanced.SCRIPT.parent if enhanced.SCRIPT.name == "enhanced.sh" else None
    patch = (folder / "launch.patch").read_text()
    assert moonlight.ENHANCED_MARK in enhanced.SCRIPT.read_text()
    options = [part for part in moonlight.EnhancedSystem().args("PC", moonlight.Picture(2560, 1440, 60, 30000))[::2]]
    assert all(f'@"{option[1:]}"' in patch for option in options)
