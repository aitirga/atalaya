"""The TV's sound while Moonlight takes it: copied only when it is needed, and with little lag."""

import asyncio
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "pc_agent"))
from atalaya_pc import sound  # noqa: E402


class FakeCopier:
    def __init__(self):
        self.virtual = True
        self.fails = False
        self.copies = 0

    def wanted(self):
        return self.virtual

    def copy(self, stop):
        self.copies += 1
        if self.fails:
            raise OSError("the TV is gone")
        while self.virtual and not stop.wait(0.005):
            pass


def house():
    awake = asyncio.Event()
    awake.set()
    agent = SimpleNamespace(awake=awake, quit=asyncio.Event(), mac=SimpleNamespace(active=False))
    copier = FakeCopier()
    return agent, copier, sound.Sound(agent, copier)


async def test_it_copies_only_while_the_virtual_speakers_are_the_output():
    _, copier, found = house()
    copier.virtual = False
    await found.step()
    assert not found.on
    copier.virtual = True
    await found.step()
    await found.step()
    await asyncio.sleep(0.02)
    assert found.on and copier.copies == 1
    copier.virtual = False  # everybody left, and Vibepollo gave the TV its sound back
    await asyncio.sleep(0.05)
    assert not found.on


async def test_a_game_on_the_mac_alone_leaves_the_house_quiet():
    agent, copier, found = house()
    await found.step()
    agent.mac.active = True
    await found.step()
    assert not found.on
    await found.step()
    assert not found.on and copier.copies == 1


async def test_after_a_failure_it_waits_before_trying_again():
    _, copier, found = house()
    copier.fails = True
    await found.step()
    await asyncio.sleep(0.02)
    copier.fails = False
    for _ in range(int(sound.RETRY_SECONDS)):
        await found.step()
    assert copier.copies == 1
    await found.step()
    assert found.on
    await found.stop()


def test_silence_goes_first_after_a_gap_and_what_would_lag_is_dropped():
    assert sound.room(0, 480, 48000, 9600) == (1440, True)
    assert sound.room(1000, 480, 48000, 9600) == (0, True)
    assert sound.room(5600, 480, 48000, 9600) == (0, False)


def test_a_screen_says_its_name():
    edid = bytes(54) + b"\0" * 18 + b"\0\0\0\xfc\0LG TV SSCR2\n " + bytes(38)
    assert sound.panel_name(edid) == "LG TV SSCR2"
    assert sound.panel_name(bytes(128)) is None and sound.panel_name(b"") is None
