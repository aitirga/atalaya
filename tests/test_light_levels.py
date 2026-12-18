from atalaya_server.light_levels import intensity, scaled, warmth, white_for, whites


def test_without_the_helpers_the_defaults_hold():
    assert warmth({}) == 0 and intensity({}) == 85 / 75
    assert warmth({"input_number.luces_calidez": {"s": "unavailable"}}) == 0


def test_the_settings_move_the_whites_and_the_levels():
    states = {"input_number.luces_calidez": {"s": "-200.0"}, "input_number.luces_intensidad": {"s": "100.0"}}
    shift = warmth(states)
    assert (white_for(8, shift), white_for(20, shift), white_for(23, shift)) == (2500, 2200, 2000)
    assert whites(shift) == (2500, 2200, 2000)
    assert scaled(75, intensity(states)) == 100 and scaled(35, intensity(states)) == 47


def test_out_of_range_values_are_held_inside():
    states = {"input_number.luces_calidez": {"s": "9000"}, "input_number.luces_intensidad": {"s": "1"}}
    assert warmth(states) == 1000 and intensity(states) == 20 / 75
    assert scaled(1, 0.2) == 1


def test_the_evening_light_helpers_exist_in_the_demo_and_the_page_may_change_them():
    from atalaya_server.demo import DemoHub
    from atalaya_server.policy import validate_call

    states = DemoHub().states
    for entity_id in ("input_boolean.luces_basal", "input_number.luces_basal_brillo", "input_boolean.luces_basal_mesa"):
        assert entity_id in states
    hours = states["input_number.luces_basal_hasta"]["a"]
    assert (hours["min"], hours["max"]) == (16, 24)
    assert validate_call(
        {"domain": "input_boolean", "service": "turn_off", "target": {"entity_id": "input_boolean.luces_basal_sofa"}}
    )
    level = {
        "domain": "input_number",
        "service": "set_value",
        "target": {"entity_id": "input_number.luces_basal_brillo"},
    }
    assert validate_call({**level, "data": {"value": 25}})[3] == {"value": 25}


async def test_each_presence_limit_is_adjustable_without_changing_the_other_lights_or_modes():
    import json

    from atalaya_server.app import _answer
    from atalaya_server.demo import DemoHub

    hub = DemoHub()
    lamps = {"sofa": 60, "cocina": 100, "luna": 100, "mesa": 100}
    original = {key: state["s"] for key, state in hub.states.items()}
    for lamp, initial in lamps.items():
        entity = f"input_number.luces_presencia_{lamp}"
        state = hub.states[entity]
        assert float(state["s"]) == initial
        assert [state["a"][attr] for attr in ("min", "max", "step")] == [1, 100, 1]
        request = {"type": "call", "domain": "input_number", "service": "set_value", "target": {"entity_id": entity}}
        for value in (initial - 1, 1, 100, initial):
            message = json.dumps({**request, "data": {"value": value}})
            assert (await _answer(hub, message, "localhost"))["ok"]
            assert float(hub.states[entity]["s"]) == value
            assert all(state["s"] == original[key] for key, state in hub.states.items() if key != entity)
    await hub.robot.stop()
