from datetime import UTC, datetime

import pytest
from atalaya_server.appliances import Appliance, progressing, running_hours, typical_kw
from atalaya_server.estimates import (
    LIGHT_LEVEL,
    STANDBY_W,
    Device,
    Estimates,
    device_profile,
    draw,
    find_devices,
    history_kwh,
    light_watts,
)
from atalaya_server.spending import power_kwh

ENTITIES = {
    "light.salon_sofa": {"device": "Sofá", "model": "LIFX Ceiling 13x26", "platform": "lifx", "area": "living_room"},
    "light.salon_sofa_uplight": {"device": "Sofá", "model": "LIFX Ceiling 13x26", "platform": "lifx"},
    "light.salon_mesa": {"device": "Mesa", "model": "LIFX A21", "platform": "lifx", "area": "living_room"},
    "light.luces_de_casa": {"device": None, "platform": "group"},
    "light.lampara": {"device": "Lámpara", "model": "Shelly", "platform": "shelly"},
    "media_player.apple_tv_salon": {"device": "Apple TV", "model": "Apple TV 4K (gen 2)", "platform": "apple_tv"},
    "media_player.homepod_salon": {"device": "HomePod Salón", "model": "HomePod Mini", "platform": "apple_tv"},
    "media_player.echo_studio_salon": {"device": "Echo Studio", "model": "Echo Studio", "platform": "alexa_devices"},
    "media_player.chromecast": {"device": "Chromecast", "model": "Chromecast", "platform": "cast"},
    "media_player.lg_tv": {"device": "Tele", "model": "OLED77G54LW", "platform": "webostv"},
    "vacuum.robot": {"device": "Robot", "model": "mova.vacuum.r2582a", "platform": "dreame_vacuum"},
}


def test_a_bulb_draws_what_its_model_says():
    assert light_watts("LIFX Colour A19 1200lm") == 11.0
    assert light_watts("LIFX A21") == 16.0
    assert light_watts("LIFX Ceiling 13x26") == 30.0
    assert light_watts("Some bulb") == 9.0
    assert device_profile("media_player.x", "HomePod Mini") == (3.0, 1.0, 1.0)
    assert device_profile("media_player.x", "Chromecast") is None


def test_each_light_and_known_device_is_worked_out_once():
    devices = find_devices(ENTITIES, skip={"media_player.lg_tv"}, skip_devices={"Lámpara"})
    assert [(d.id, d.group) for d in devices] == [
        ("media_player.apple_tv_salon", "devices"),
        ("media_player.echo_studio_salon", "devices"),
        ("media_player.homepod_salon", "devices"),
        ("vacuum.robot", "devices"),
        ("light.salon_mesa", "lights"),
        ("light.salon_sofa", "lights"),
    ]


def test_a_light_draws_by_its_brightness_and_a_little_while_off():
    bulb = Device("light.x", "X", None, "lights", 10.0)
    assert draw(bulb, "on", 255) == 10.0
    assert draw(bulb, "on", 0) == 1.0
    assert draw(bulb, "on") == pytest.approx(10 * (0.1 + 0.9 * LIGHT_LEVEL))
    assert draw(bulb, "off") == STANDBY_W
    assert draw(bulb, "unavailable") == 0.0
    box = Device("media_player.x", "X", None, "devices", 3.0, (3.0, 1.6, 0.3))
    assert (draw(box, "playing"), draw(box, "paused"), draw(box, "off")) == (3.0, 1.6, 0.3)


def test_the_history_counts_only_what_was_not_watched():
    bulb = Device("light.x", "X", None, "lights", 10.0)
    changes = [(0.0, "on"), (7200.0, "off")]
    bounds = [0.0, 3600.0, 7200.0]
    full = draw(bulb, "on") / 1000
    assert history_kwh(bulb, changes, bounds) == pytest.approx([full, full])
    assert history_kwh(bulb, changes, bounds, [[1800.0, 5400.0]]) == pytest.approx([full / 2, full / 2])


class Hub:
    def __init__(self):
        self.states = {"light.x": {"s": "on", "a": {"brightness": 255}}}


def test_looking_each_minute_adds_up_the_day(tmp_path):
    bulb = Device("light.x", "X", None, "lights", 10.0)
    hub, now = Hub(), [1_796_558_400.0]
    path = tmp_path / "days.json"
    estimates = Estimates(hub, lambda: [bulb], lambda: UTC, path, clock=lambda: now[0])
    for _ in range(61):
        estimates.sample()
        now[0] += 60
    day = datetime.fromtimestamp(1_796_558_400.0, UTC).date()
    assert estimates.kwh("light.x", [day])[0] == pytest.approx(0.01)
    assert estimates.spans == [[1_796_558_400.0, 1_796_562_000.0]]
    now[0] += 3600  # down for an hour: not watched
    estimates.sample()
    now[0] += 60
    estimates.sample()
    assert len(estimates.spans) == 2
    estimates.save()
    again = Estimates(hub, lambda: [bulb], lambda: UTC, path, clock=lambda: now[0])
    assert again.spans == estimates.spans
    assert again.kwh("light.x", [day]) == pytest.approx(estimates.kwh("light.x", [day]), abs=1e-5)


def test_a_plug_that_only_reports_power_is_counted_from_its_means():
    rows = [(0.0, 3600.0, 100.0), (3600.0, 7200.0, 50.0), (7200.0, 7500.0, 120.0)]
    assert power_kwh(rows, [0.0, 3600.0, 8000.0]) == pytest.approx([0.1, 0.05 + 0.01])


def test_a_tv_draws_by_its_size():
    tv = Appliance("tele", "Tele", "tv", "webostv", None, model="OLED77G54LW.DEUQLJP")
    assert typical_kw(tv) == pytest.approx(0.154)
    assert typical_kw(Appliance("t", "T", "tv", "webostv", None, model="QE55Q80C")) == pytest.approx(0.079)
    assert typical_kw(Appliance("t", "T", "tv", "webostv", None)) == 0.09


def test_a_dishwasher_without_a_state_runs_while_its_program_goes_on():
    dishwasher = Appliance("lavavajillas", "Lavavajillas", "dishwasher", "home_connect", None)
    changes = [(0.0, "unavailable"), (3600.0, "5"), (5400.0, "60"), (9000.0, "100")]
    hours = running_hours(dishwasher, changes, 0.0, 10800.0, [0.0, 10800.0], progressing)
    assert hours == pytest.approx([1.5])
