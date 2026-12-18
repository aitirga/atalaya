import asyncio

from atalaya_server.demo import DemoHub
from atalaya_server.volume import Stepper, percent, steps_only

TV = "media_player.tv_salon"


async def until(check, seconds=3.0):
    for _ in range(int(seconds / 0.02)):
        if check():
            return True
        await asyncio.sleep(0.02)
    return check()


def test_a_tv_on_a_soundbar_only_steps_its_volume():
    hub = DemoHub()
    assert steps_only(hub.states[TV]) and percent(hub.states[TV]) == 18
    hub.states[TV]["a"]["supported_features"] |= 4  # VOLUME_SET
    assert not steps_only(hub.states[TV])


async def test_a_level_is_reached_by_steps_and_the_call_answers_at_once():
    hub = DemoHub()
    sent: list[str] = []
    stepping = hub._call_service

    async def counting(domain, service, target, data):
        sent.append(service)
        await stepping(domain, service, target, data)

    hub._call_service = counting
    await hub.call_service("media_player", "volume_set", {"entity_id": [TV]}, {"volume_level": 0.25})
    assert percent(hub.states[TV]) < 25  # still on its way
    assert await until(lambda: percent(hub.states[TV]) == 25)
    assert sent == ["volume_up"] * 7
    await hub.call_service("media_player", "volume_set", {"entity_id": [TV]}, {"volume_level": 0})
    assert await until(lambda: percent(hub.states[TV]) == 0)
    await hub.robot.stop()


async def test_a_newer_level_replaces_the_one_being_reached():
    hub = DemoHub()
    await hub.call_service("media_player", "volume_set", {"entity_id": [TV]}, {"volume_level": 0.9})
    await asyncio.sleep(0)
    await hub.call_service("media_player", "volume_set", {"entity_id": [TV]}, {"volume_level": 0.1})
    assert await until(lambda: percent(hub.states[TV]) == 10)
    await asyncio.sleep(0.1)
    assert percent(hub.states[TV]) == 10
    await hub.robot.stop()


async def test_a_tv_that_takes_a_level_gets_it_directly():
    hub = DemoHub()
    hub.states[TV]["a"]["supported_features"] |= 4
    await hub.call_service("media_player", "volume_set", {"entity_id": [TV]}, {"volume_level": 0.42})
    assert percent(hub.states[TV]) == 42
    await hub.robot.stop()


async def test_steps_that_overshoot_are_corrected():
    volume = {"level": 30}

    async def send(_entity_id, service):
        # A TV that sometimes counts one press twice.
        volume["level"] += (2 if volume["level"] == 33 else 1) * (1 if service == "volume_up" else -1)

    stepper = Stepper(lambda _e: {"a": {"volume_level": volume["level"] / 100}}, send)
    stepper.start(TV, 0.36)
    assert await until(lambda: volume["level"] == 36 and not stepper._runs)
    await stepper.stop()


async def test_switching_audio_output_cancels_pending_volume_steps():
    hub = DemoHub()
    target = {"entity_id": [TV]}
    await hub.call_service("media_player", "volume_set", target, {"volume_level": 0.95})
    await hub.call_service("webostv", "select_sound_output", target, {"sound_output": "bt_soundbar"})
    await asyncio.sleep(0)
    assert percent(hub.states[TV]) == 18


async def test_double_steps_stop_on_the_target_without_extra_up_or_down_commands():
    current = 20
    sent = []

    async def send(_entity, service):
        nonlocal current
        sent.append(service)
        current += 2

    stepper = Stepper(lambda _e: {"a": {"volume_level": current / 100}}, send)
    stepper.start(TV, 0.26)
    assert await until(lambda: not stepper._runs)
    assert current == 26 and sent == ["volume_up"] * 3


async def test_an_overshoot_is_corrected_as_soon_as_the_soundbar_reports(monkeypatch):
    from atalaya_server import volume

    hub = DemoHub()
    sent = []
    monkeypatch.setattr(volume, "SETTLE_SECONDS", 60)

    async def send(_domain, service, _target, _data):
        sent.append(service)
        level = 0.20 if service == "volume_up" else 0.19
        asyncio.get_running_loop().call_soon(lambda: hub._update(TV, None, volume_level=level))

    monkeypatch.setattr(hub, "_call_service", send)
    await hub.call_service("media_player", "volume_set", {"entity_id": [TV]}, {"volume_level": 0.19})
    assert await until(lambda: not hub._volume._runs, seconds=1)
    assert sent == ["volume_up", "volume_down"] and not hub._waiting
