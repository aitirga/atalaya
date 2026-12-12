from atalaya_server.light_levels import intensity, scaled, warmth, white_for, whites


def test_without_the_helpers_the_defaults_hold():
    assert warmth({}) == 0 and intensity({}) == 1.15
    assert warmth({"input_number.luces_calidez": {"s": "unavailable"}}) == 0


def test_the_settings_move_the_whites_and_the_levels():
    states = {"input_number.luces_calidez": {"s": "-200.0"}, "input_number.luces_intensidad": {"s": "130.0"}}
    shift = warmth(states)
    assert (white_for(8, shift), white_for(20, shift), white_for(23, shift)) == (2500, 2200, 2000)
    assert whites(shift) == (2500, 2200, 2000)
    assert scaled(75, intensity(states)) == 98 and scaled(90, intensity(states)) == 100


def test_out_of_range_values_are_held_inside():
    states = {"input_number.luces_calidez": {"s": "9000"}, "input_number.luces_intensidad": {"s": "1"}}
    assert warmth(states) == 1000 and intensity(states) == 0.5
    assert scaled(1, 0.5) == 1
