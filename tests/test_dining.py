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
    await at(99)
    assert len(house.calls) == 1
    await at(100)  # 40 s after the sensor said nobody
    assert house.calls[-1][0] == "turn_off"
    assert dining.describe(sensor, "living_room")["mode"] == "off"


async def test_coming_back_soon_keeps_it_on_and_a_longer_stay_waits_longer(table):
    _dining, house, _sensor, at = table
    await at(0, occupied=True)
    await at(20, occupied=False)
    await at(40, occupied=True)  # back within the 40 s
    await at(300, occupied=False)  # five minutes: a longer stay, a minute
    await at(359)
    assert len(house.calls) == 1
    await at(360)
    assert house.calls[-1][0] == "turn_off"


async def test_seated_ten_minutes_is_dining_mode_until_90_s_after_the_table_empties(table):
    dining, house, sensor, at = table
    await at(0, occupied=True)
    assert dining.describe(sensor, "living_room")["dining_at"] == 1000 + DINING_AFTER
    await at(DINING_AFTER + 1)
    assert house.calls[-1] == ("turn_on", {"brightness_pct": 100, "transition": 3, "color_temp_kelvin": 2400})
    assert dining.describe(sensor, "living_room")["mode"] == "dining"
    await at(2000, occupied=False)
    await at(2089)
    assert house.calls[-1][0] == "turn_on"
    assert dining.describe(sensor, "living_room")["off_at"] == 1000 + 2000 + 90
    await at(2090)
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
    await at(60, occupied=False)  # it last saw somebody at 45 s: first check at 65, second at 85
    lamp = dining.describe(sensor, "living_room")
    assert (lamp["check_every"], lamp["unseen"], lamp["unseen_since"], lamp["off_at"]) == (20, 40, 1045, 1085)
    await at(84)
    assert house.calls[-1][0] == "turn_on"
    await at(85)
    assert house.calls[-1][0] == "turn_off"


async def test_after_three_minutes_on_end_they_stay_and_it_goes_off_after_a_minute(table):
    dining, house, sensor, at = table
    sensor.state["pir_o_to_u_delay"] = 15
    await at(0, occupied=True)
    await at(100)
    assert not dining.describe(sensor, "living_room")["settled"]
    await at(200)
    lamp = dining.describe(sensor, "living_room")
    assert lamp["settled"] and lamp["check_every"] == 30
    await at(300, occupied=False)  # a minute without anybody: 15 s of the sensor and 45 more
    await at(344)
    assert house.calls[-1][0] == "turn_on"
    await at(345)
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
    await at(100)
    assert house.calls[-1][0] == "turn_off"
    fading(house)
    sensor.state["illuminance"] = 60  # the lamp itself still lights the sensor
    await at(101, occupied=True)  # seen again a second later
    assert house.calls[-1] == ("turn_on", {"brightness_pct": 79, "transition": 1, "color_temp_kelvin": warm_kelvin(21)})
    lamp = dining.describe(sensor, "living_room")
    assert (lamp["mode"], lamp["manual"]) == ("on", False)
    await at(150, occupied=False)  # and it goes off again as always
    await at(190)
    assert house.calls[-1][0] == "turn_off"


async def test_back_in_dining_mode_while_it_fades_out_is_dining_mode_again(table):
    dining, house, sensor, at = table
    await at(0, occupied=True)
    await at(DINING_AFTER + 1)
    await at(2000, occupied=False)
    await at(2090)
    assert house.calls[-1][0] == "turn_off"
    fading(house, 100)
    await at(2093, occupied=True)
    assert house.calls[-1] == ("turn_on", {"brightness_pct": 100, "transition": 3, "color_temp_kelvin": 2400})
    assert dining.describe(sensor, "living_room")["mode"] == "dining"


async def test_a_lamp_on_well_after_it_was_turned_off_is_still_somebody_elses(table):
    _dining, house, _sensor, at = table
    await at(0, occupied=True)
    await at(60, occupied=False)
    await at(100)
    house.set_by_hand(45)  # lit from the app a minute later, nobody at the table
    await at(150, occupied=True)
    assert house.calls[-1][0] == "turn_off"  # left as it is


# -- a room's light (any light but the «Mesa»): the study's, since 2026-12-12 ----------------------

STUDY = "light.estudio_estudio"


class StudySensor(Sensor):
    ieee = "0xa4c138208fdeffff"
    name = "presencia_estudio"

    def __init__(self):
        super().__init__()
        self.state["pir_o_to_u_delay"] = 15  # says nobody 15 s after it last saw somebody


@pytest.fixture
def study():
    house, sensor, clock, hour = House(), StudySensor(), [1000.0], [21]
    house.entities[STUDY] = {"area": "estudio", "name": None, "device": "Estudio"}
    house.entities["binary_sensor.presencia_estudio_occupancy"] = {"area": "estudio", "device": "presencia_estudio"}
    house.states[STUDY] = {"s": "off", "a": {"supported_color_modes": ["color_temp"], "friendly_name": "Estudio"}}
    house.states["input_boolean.modo_estudio"] = {"s": "off", "a": {}}
    house.states["input_boolean.clima_modo_noche"] = {"s": "off", "a": {}}
    dining = DiningLight(house, lambda: [sensor], clock=lambda: clock[0], hour=lambda: hour[0])
    dining.settings[sensor.ieee] = {"enabled": True}

    def light(percent):
        attributes = {**house.states[STUDY]["a"], "brightness": round(percent * 2.55)}
        house.states[STUDY] = {"s": "on" if percent else "off", "a": attributes}

    async def at(seconds, occupied=None):
        clock[0] = 1000.0 + seconds
        if occupied is not None:
            sensor.state["occupancy"] = occupied
        await dining.check()

    return dining, house, sensor, at, hour, light


def offs(house):
    return [call for call in house.calls if call[0] == "turn_off"]


async def test_any_light_but_the_mesa_follows_the_room():
    house, sensor = House(), Sensor()
    dining = DiningLight(house, lambda: [sensor])
    assert dining.describe(sensor, "living_room")["kind"] == "table"
    dining.configure(sensor, light="light.salon_luna")
    assert dining.describe(sensor, "living_room")["kind"] == "room"


async def test_somebody_passing_through_the_study_lights_it_and_it_goes_off_as_soon_as_the_sensor_says_nobody(study):
    dining, house, sensor, at, _hour, _light = study
    assert dining.describe(sensor, "estudio")["light"] == STUDY  # the only light of the room
    await at(0, occupied=True)
    assert house.calls == [("turn_on", {"brightness_pct": 85, "transition": 1, "color_temp_kelvin": warm_kelvin(21)})]
    await at(40, occupied=False)  # in and out: the sensor says nobody 15 s after it last saw them
    assert house.calls[-1] == ("turn_off", {"transition": 4})


async def test_a_settled_stay_waits_three_minutes_without_anybody_and_one_in_between_waits_in_proportion(study):
    dining, house, _sensor, at, _hour, _light = study
    await at(0, occupied=True)
    await at(600, occupied=False)  # ten minutes: settled, off 3 min after it last saw them (585 s)
    await at(764)
    assert offs(house) == []
    await at(765)
    assert len(offs(house)) == 1

    await at(1000, occupied=True)
    await at(1180, occupied=False)  # three minutes: half way between passing (1 min) and settled (5 min)
    lamp = dining.describe(_sensor, "estudio")
    assert (lamp["unseen"], lamp["off_at"]) == (90, 1000 + 1180 + 75)
    await at(1254)
    assert len(offs(house)) == 1
    await at(1255)
    assert len(offs(house)) == 2


async def test_the_studys_level_follows_the_hour_and_the_night_mode(study):
    dining, house, sensor, at, hour, _light = study
    hour[0] = 3
    await at(0, occupied=True)
    assert house.calls[-1][1]["brightness_pct"] == 40  # 35 % in the small hours, at an intensity of 85
    hour[0] = 7
    await at(10)
    assert house.calls[-1] == ("turn_on", {"brightness_pct": 85, "transition": 3, "color_temp_kelvin": warm_kelvin(7)})
    house.states["input_boolean.clima_modo_noche"]["s"] = "on"
    await at(20)
    assert house.calls[-1][1]["brightness_pct"] == 14  # 12 % in the night mode
    assert not dining.describe(sensor, "estudio")["manual"]  # its own change, not somebody's
    await at(900, occupied=False)  # settled, but at night 1 min 30 s at most
    await at(974)
    assert offs(house) == []
    await at(975)
    assert len(offs(house)) == 1


async def test_the_study_mode_holds_the_light_until_it_ends(study):
    dining, house, sensor, at, _hour, light = study
    await at(0, occupied=True)
    house.states["input_boolean.modo_estudio"]["s"] = "on"
    light(100)  # «Modo estudio» puts it at 100 %
    await at(30)
    await at(600, occupied=False)
    await at(2000)
    assert offs(house) == []
    assert dining.describe(sensor, "estudio")["held"]
    house.states["input_boolean.modo_estudio"]["s"] = "off"
    await at(2002)
    assert len(offs(house)) == 1


async def test_the_study_light_changed_by_hand_stays_while_somebody_is_there(study):
    dining, house, sensor, at, _hour, light = study
    await at(0, occupied=True)
    light(30)  # dimmed with the switch on the wall
    await at(10)
    await at(400)
    assert len(house.calls) == 1
    assert dining.describe(sensor, "estudio")["manual"]
    await at(500, occupied=False)
    await at(664)
    assert offs(house) == []
    await at(665)  # settled: 3 min after it last saw them (485 s), as any other time
    assert len(offs(house)) == 1


async def test_by_day_the_study_is_left_dark(study):
    _dining, house, sensor, at, _hour, _light = study
    house.states["sun.sun"]["a"]["elevation"] = 30
    sensor.state["illuminance"] = 300
    await at(0, occupied=True)
    assert house.calls == []
