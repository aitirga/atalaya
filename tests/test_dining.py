import pytest
from atalaya_server.dining import DINING_AFTER, DiningLight, warm_kelvin

LAMP = "light.salon_mesa"


class Sensor:
    ieee = "0xa4c138206a47ffff"
    name = "presencia_comedor"

    def __init__(self):
        self.state = {"occupancy": False, "illuminance": 5}

    @property
    def occupied(self):
        return self.state.get("occupancy")


class House:
    """Lights that do what they are told, like Home Assistant's."""

    def __init__(self):
        self.entities = {
            LAMP: {"area": "living_room", "name": None, "device": "salon_mesa"},  # no name of its own
            "light.salon_luna": {"area": "living_room", "name": "Luna"},
            "light.dormitorio_cama": {"area": "bedroom", "name": "Cama"},
            "binary_sensor.presencia_comedor_occupancy": {"area": "living_room", "device": "presencia_comedor"},
        }
        self.states = {
            LAMP: {"s": "off", "a": {"supported_color_modes": ["color_temp"], "friendly_name": "Mesa"}},
            "sun.sun": {"s": "below_horizon", "a": {"elevation": -20}},
            "input_boolean.casa_modo_vacaciones": {"s": "off", "a": {}},
        }
        self.calls = []

    async def call_service(self, domain, service, target, data):
        self.calls.append((service, data))
        for light in target["entity_id"]:
            if service == "turn_off":
                self.states[light] = {**self.states[light], "s": "off"}
            else:
                attributes = {**self.states[light]["a"], "brightness": round(data["brightness_pct"] * 2.55)}
                self.states[light] = {"s": "on", "a": attributes}

    def set_by_hand(self, percent):
        attributes = {**self.states[LAMP]["a"], "brightness": round(percent * 2.55)}
        self.states[LAMP] = {"s": "on" if percent else "off", "a": attributes}


@pytest.fixture
def table():
    house, sensor, clock = House(), Sensor(), [1000.0]
    dining = DiningLight(house, lambda: [sensor], clock=lambda: clock[0], hour=lambda: 21)
    dining.settings[sensor.ieee] = {"enabled": True}

    async def at(seconds, occupied=None):
        clock[0] = 1000.0 + seconds
        if occupied is not None:
            sensor.state["occupancy"] = occupied
        await dining.check()

    return dining, house, sensor, at


async def test_somebody_at_the_table_lights_the_mesa_lamp_and_a_short_visit_turns_it_off(table):
    dining, house, sensor, at = table
    await at(0)
    assert house.calls == []  # off by default
    await at(2, occupied=True)
    assert house.calls == [("turn_on", {"brightness_pct": 79, "transition": 1, "color_temp_kelvin": warm_kelvin(21)})]
    await at(60, occupied=False)  # a minute there: a short visit
    await at(80)
    assert len(house.calls) == 1
    await at(91)  # 30 s after the sensor said nobody
    assert house.calls[-1][0] == "turn_off"
    assert dining.describe(sensor, "living_room")["mode"] == "off"


async def test_coming_back_soon_keeps_it_on_and_a_longer_stay_waits_longer(table):
    _dining, house, _sensor, at = table
    await at(0, occupied=True)
    await at(20, occupied=False)
    await at(40, occupied=True)  # back within the 30 s
    await at(300, occupied=False)  # five minutes: a longer stay, the same 30 s
    await at(329)
    assert len(house.calls) == 1
    await at(330)
    assert house.calls[-1][0] == "turn_off"


async def test_seated_ten_minutes_is_dining_mode_until_two_minutes_after_the_table_empties(table):
    dining, house, sensor, at = table
    await at(0, occupied=True)
    assert dining.describe(sensor, "living_room")["dining_at"] == 1000 + DINING_AFTER
    await at(DINING_AFTER + 1)
    assert house.calls[-1] == ("turn_on", {"brightness_pct": 100, "transition": 3, "color_temp_kelvin": 2400})
    assert dining.describe(sensor, "living_room")["mode"] == "dining"
    await at(2000, occupied=False)
    await at(2029)
    assert house.calls[-1][0] == "turn_on"
    assert dining.describe(sensor, "living_room")["off_at"] == 1000 + 2000 + 30
    await at(2030)
    assert house.calls[-1][0] == "turn_off"


async def test_a_lamp_changed_by_hand_is_left_alone_until_the_table_empties(table):
    dining, house, sensor, at = table
    await at(0, occupied=True)
    await at(10)
    house.set_by_hand(30)  # dimmed from the app
    await at(20)
    await at(DINING_AFTER + 30)  # no dining mode over somebody's choice
    assert len(house.calls) == 1
    assert dining.describe(sensor, "living_room")["manual"]
    await at(DINING_AFTER + 40, occupied=False)
    await at(DINING_AFTER + 110)
    assert house.calls[-1][0] == "turn_off"
    assert not dining.describe(sensor, "living_room")["manual"]


async def test_a_lamp_already_on_when_somebody_sits_is_theirs(table):
    _dining, house, _sensor, at = table
    house.set_by_hand(45)
    await at(0, occupied=True)
    await at(DINING_AFTER + 5)
    assert house.calls == []


async def test_by_day_on_holiday_or_disabled_it_does_nothing(table):
    dining, house, sensor, at = table
    house.states["sun.sun"]["a"]["elevation"] = 30
    sensor.state["illuminance"] = 300
    await at(0, occupied=True)
    assert house.calls == []
    sensor.state["illuminance"] = 10  # dusk while still at the table
    await at(5)
    assert house.calls[-1][0] == "turn_on"
    house.calls.clear()
    house.states["input_boolean.casa_modo_vacaciones"]["s"] = "on"
    await at(1000, occupied=False)
    await at(2000)
    assert house.calls == []
    house.states["input_boolean.casa_modo_vacaciones"]["s"] = "off"
    dining.configure(sensor, enabled=False)
    await at(3000)
    assert house.calls == []


async def test_the_lamp_is_the_rooms_mesa_unless_another_is_chosen(table, tmp_path):
    dining, _house, sensor, _at = table
    described = dining.describe(sensor, "living_room")
    assert described["light"] == LAMP
    assert [choice["name"] for choice in described["choices"]] == ["Luna", "Mesa"]
    dining.configure(sensor, light="light.salon_luna")
    assert dining.describe(sensor, "living_room")["light"] == "light.salon_luna"
    with pytest.raises(ValueError):
        dining.configure(sensor, light="light.dormitorio_cama")
    with pytest.raises(ValueError):
        dining.configure(sensor, enabled="yes")


async def test_settings_and_a_visit_survive_a_restart(tmp_path):
    house, sensor, clock = House(), Sensor(), [1000.0]
    path = tmp_path / "dining.json"
    first = DiningLight(house, lambda: [sensor], path=path, clock=lambda: clock[0], hour=lambda: 21)
    first.configure(sensor, enabled=True)
    sensor.state["occupancy"] = True
    await first.check()
    again = DiningLight(house, lambda: [sensor], path=path, clock=lambda: clock[0], hour=lambda: 21)
    assert again.enabled(sensor.ieee)
    assert again.describe(sensor, "living_room")["mode"] == "on"
    clock[0] += DINING_AFTER + 1
    await again.check()
    assert house.calls[-1][1]["brightness_pct"] == 100  # the visit went on: dining mode, not on again


async def test_two_checks_without_anybody_counting_the_sensors_own_wait(table):
    dining, house, sensor, at = table
    sensor.state["pir_o_to_u_delay"] = 15  # the sensor says nobody after 15 s without seeing anyone
    await at(0, occupied=True)
    await at(60, occupied=False)  # it last saw somebody at 45 s: first check at 60, second at 75
    lamp = dining.describe(sensor, "living_room")
    assert (lamp["check_every"], lamp["unseen"], lamp["unseen_since"], lamp["off_at"]) == (15, 30, 1045, 1075)
    await at(74)
    assert house.calls[-1][0] == "turn_on"
    await at(75)
    assert house.calls[-1][0] == "turn_off"


async def test_after_three_minutes_on_end_they_stay_and_it_still_goes_off_after_30_s(table):
    dining, house, sensor, at = table
    sensor.state["pir_o_to_u_delay"] = 15
    await at(0, occupied=True)
    await at(100)
    assert not dining.describe(sensor, "living_room")["settled"]
    await at(200)
    lamp = dining.describe(sensor, "living_room")
    assert lamp["settled"] and lamp["check_every"] == 15
    await at(300, occupied=False)  # 30 s without anybody: 15 s of the sensor and 15 more
    await at(314)
    assert house.calls[-1][0] == "turn_on"
    await at(315)
    assert house.calls[-1][0] == "turn_off"


async def test_somebody_very_still_seen_again_before_the_second_check_keeps_it_on(table):
    _dining, house, sensor, at = table
    sensor.state["pir_o_to_u_delay"] = 15
    await at(0, occupied=True)
    await at(40, occupied=False)  # sitting still: the sensor lost them for a moment
    await at(50, occupied=True)
    await at(60, occupied=False)
    await at(70)
    assert [call[0] for call in house.calls] == ["turn_on"]


async def test_the_lamp_follows_the_warmth_and_intensity_settings(table):
    dining, house, sensor, at = table
    house.states["input_number.luces_calidez"] = {"s": "300.0", "a": {}}
    house.states["input_number.luces_intensidad"] = {"s": "30.0", "a": {}}
    await at(2, occupied=True)
    assert house.calls == [("turn_on", {"brightness_pct": 28, "transition": 1, "color_temp_kelvin": 2700})]


def fading(house, percent=79):
    """The lamp told to go off, still saying it is on while it fades out (as the real ones do)."""
    attributes = {**house.states[LAMP]["a"], "brightness": round(percent * 2.55)}
    house.states[LAMP] = {"s": "on", "a": attributes}


async def test_somebody_back_while_the_lamp_fades_out_lights_it_again(table):
    dining, house, sensor, at = table
    await at(0, occupied=True)
    await at(60, occupied=False)
    await at(91)
    assert house.calls[-1][0] == "turn_off"
    fading(house)
    sensor.state["illuminance"] = 60  # the lamp itself still lights the sensor
    await at(92, occupied=True)  # seen again a second later
    assert house.calls[-1] == ("turn_on", {"brightness_pct": 79, "transition": 1, "color_temp_kelvin": warm_kelvin(21)})
    lamp = dining.describe(sensor, "living_room")
    assert (lamp["mode"], lamp["manual"]) == ("on", False)
    await at(150, occupied=False)  # and it goes off again as always
    await at(180)
    assert house.calls[-1][0] == "turn_off"


async def test_back_in_dining_mode_while_it_fades_out_is_dining_mode_again(table):
    dining, house, sensor, at = table
    await at(0, occupied=True)
    await at(DINING_AFTER + 1)
    await at(2000, occupied=False)
    await at(2030)
    assert house.calls[-1][0] == "turn_off"
    fading(house, 100)
    await at(2033, occupied=True)
    assert house.calls[-1] == ("turn_on", {"brightness_pct": 100, "transition": 3, "color_temp_kelvin": 2400})
    assert dining.describe(sensor, "living_room")["mode"] == "dining"


async def test_a_lamp_on_well_after_it_was_turned_off_is_still_somebody_elses(table):
    _dining, house, _sensor, at = table
    await at(0, occupied=True)
    await at(60, occupied=False)
    await at(91)
    house.set_by_hand(45)  # lit from the app a minute later, nobody at the table
    await at(150, occupied=True)
    assert house.calls[-1][0] == "turn_off"  # left as it is
