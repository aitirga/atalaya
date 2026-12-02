import pytest
from atalaya_server.policy import PolicyError, validate_call, validate_dismiss, validate_history


def call(**fields):
    return validate_call({"type": "call", **fields})


def test_accepts_a_light_call():
    assert call(domain="light", service="turn_on", target={"entity_id": "light.sofa"}, data={"brightness_pct": 40}) == (
        "light",
        "turn_on",
        {"entity_id": ["light.sofa"]},
        {"brightness_pct": 40},
    )


def test_accepts_an_area_target_for_lights():
    assert call(domain="light", service="turn_off", target={"area_id": ["salon"]})[2] == {"area_id": ["salon"]}


def test_accepts_the_climate_schedule_helpers():
    assert call(
        domain="input_number",
        service="set_value",
        target={"entity_id": "input_number.clima_noche_invierno"},
        data={"value": 16.5},
    )
    assert call(
        domain="input_datetime",
        service="set_datetime",
        target={"entity_id": "input_datetime.clima_hora_de_dormir"},
        data={"time": "23:15:00"},
    )
    with pytest.raises(PolicyError):
        call(domain="input_datetime", service="reload", target={"entity_id": "input_datetime.clima_hora_de_dormir"})


@pytest.mark.parametrize(
    "fields",
    [
        {"domain": "homeassistant", "service": "restart", "target": {"entity_id": "light.sofa"}},
        {"domain": "lock", "service": "unlock", "target": {"entity_id": "lock.puerta"}},
        {"domain": "light", "service": "turn_on"},
        {"domain": "light", "service": "turn_on", "target": {"entity_id": "switch.riego"}},
        {"domain": "light", "service": "turn_on", "target": {"entity_id": "light.Sofa; DROP"}},
        {"domain": "light", "service": "turn_on", "target": {"device_id": "abc"}},
        {"domain": "script", "service": "turn_on", "target": {"area_id": "salon"}},
        {"domain": "light", "service": "turn_on", "target": {"entity_id": "light.a"}, "data": {"entity_id": "all"}},
        {"domain": "light", "service": "turn_on", "target": {"entity_id": "light.a"}, "data": {"x": {"nested": 1}}},
        {"domain": "light", "service": "turn_on", "target": {"entity_id": "light.a"}, "data": {"x": "y" * 3000}},
        {"domain": "light", "service": "turn_on", "target": {"entity_id": ["light.a"] * 100}},
    ],
)
def test_refuses_everything_else(fields):
    with pytest.raises(PolicyError):
        call(**fields)


def test_history_is_for_sensors_and_bounded():
    now = 1_800_000_000.0
    assert validate_history({"entity_ids": ["sensor.t"], "hours": 24}, now) == (["sensor.t"], now - 86400, now)
    # A day: the end is cut at now, so today's chart reaches the present and no further.
    day = {"entity_ids": ["sensor.t"], "start": now - 3600, "end": now - 3600 + 86400}
    assert validate_history(day, now) == (["sensor.t"], now - 3600, now)
    for bad in (
        {"entity_ids": ["person.ana"]},
        {"entity_ids": []},
        {"entity_ids": ["sensor.t"], "hours": 9999},
        {"entity_ids": ["sensor.t"], "hours": True},
        {"entity_ids": ["sensor.t"], "start": now - 86400},  # no end
        {"entity_ids": ["sensor.t"], "start": now - 30 * 86400, "end": now},  # more than a week
        {"entity_ids": ["sensor.t"], "start": now - 900 * 86400, "end": now - 899 * 86400},  # too long ago
        {"entity_ids": ["sensor.t"], "start": now + 3600, "end": now + 7200},  # the future
    ):
        with pytest.raises(PolicyError):
            validate_history(bad, now)


def test_history_covers_climate_and_weather_but_not_lights():
    ids, start, end = validate_history({"entity_ids": ["climate.aire", "weather.casa"]})
    assert ids == ["climate.aire", "weather.casa"] and end - start == 86400
    with pytest.raises(PolicyError):
        validate_history({"entity_ids": ["light.sofa"]})


@pytest.mark.parametrize("bad", [None, "", 7, "x" * 256, ["a"]])
def test_dismiss_needs_a_notification_id(bad):
    assert validate_dismiss({"notification_id": "n1"}) == "n1"
    with pytest.raises(PolicyError):
        validate_dismiss({"notification_id": bad})
