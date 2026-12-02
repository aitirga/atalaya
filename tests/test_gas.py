"""The gas meter: its readings, and the gas of each day spread by how hard the heating worked."""

import pytest
from atalaya_server.gas import BASE_PER_HOUR, Gas, GasError
from atalaya_server.tado import parse_energy

DAY = 86400.0
NOW = 1_800_000_000.0


def test_a_meter_only_goes_up(tmp_path):
    gas = Gas(tmp_path / "gas.json")
    gas.add(1500, NOW - 10 * DAY, now=NOW)
    gas.add(1540.25, NOW - DAY, now=NOW)
    with pytest.raises(GasError, match="cannot go down"):
        gas.add(1499, NOW, now=NOW)
    with pytest.raises(GasError, match="cannot have gone down"):
        gas.add(1600, NOW - 5 * DAY, now=NOW)  # more than what it read four days later
    with pytest.raises(GasError):
        gas.add("mil", now=NOW)
    with pytest.raises(GasError):
        gas.add(1600, NOW + DAY, now=NOW)  # the future
    again = Gas(tmp_path / "gas.json")
    assert [r["m3"] for r in again.readings] == [1500, 1540.25]
    again.remove(again.readings[0]["id"])
    assert len(Gas(tmp_path / "gas.json").readings) == 1


def test_the_gas_between_two_readings_goes_to_the_days_that_heated_most():
    gas = Gas(None, factor=10.0)
    bounds = [NOW + i * DAY for i in range(5)]  # four days
    gas.readings = [{"id": "a", "at": bounds[0], "m3": 100.0}, {"id": "b", "at": bounds[2], "m3": 110.0}]
    work = [3.0, 1.0, 2.0, 0.0]  # hours at full power each day
    kwh, measured, rate = gas.per_day(bounds, work)
    base = BASE_PER_HOUR * 24
    # 100 kWh in the first two days, in proportion to their work (plus a little for the hot water).
    assert kwh[0] == pytest.approx(100 * (3 + base) / (4 + 2 * base), abs=0.01)
    assert kwh[0] + kwh[1] == pytest.approx(100, abs=0.01)
    assert measured == [True, True, False, False]
    # After the last reading, the same rate per hour at full power.
    assert rate == pytest.approx(100 / (4 + 2 * base), abs=0.01)
    assert kwh[2] == pytest.approx(rate * (2 + base), abs=0.01) and kwh[3] == pytest.approx(rate * base, abs=0.01)


def test_one_reading_gives_no_estimate():
    gas = Gas(None, readings=[{"id": "a", "at": NOW, "m3": 100.0}])
    kwh, measured, rate = gas.per_day([NOW, NOW + DAY], [2.0])
    assert kwh == [0.0] and measured == [False] and rate is None


def test_the_price_is_the_owners_or_tados():
    gas = Gas(None)
    gas.tariff(0.09)
    assert gas.price_per_kwh == 0.09
    gas.configure({"price_per_kwh": 0.065, "factor": 11.6})
    gas.tariff(0.09)  # the owner's price wins
    assert (gas.price_per_kwh, gas.factor) == (0.065, 11.6)
    with pytest.raises(GasError):
        gas.configure({"factor": 50})


def test_tados_estimate_is_read_from_its_answer():
    assert parse_energy(
        {"details": {"totalConsumption": 42.5, "totalCostInCents": 3120}, "unit": "m3", "currency": "EUR"}
    ) == {
        "consumption": 42.5,
        "unit": "m3",
        "cost": 31.2,
        "currency": "EUR",
    }
    assert parse_energy({"something": "else"}) is None
