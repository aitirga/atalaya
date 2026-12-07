"""The robot's keeper, against a robot that behaves like the real one did."""

from __future__ import annotations

import asyncio
from datetime import datetime, time
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from atalaya_server import robot_keeper
from atalaya_server.robot_keeper import (
    Keeper,
    cleaned_seconds,
    is_quiet,
    own_rooms,
    own_times,
    parse_time,
    quiet_hours,
)

MADRID = ZoneInfo("Europe/Madrid")
ROBOT = "vacuum.robot"
MODE = "select.robot_cleaning_mode"
ERROR = "sensor.robot_error"
WARNING = "sensor.robot_low_water_warning"
CLEAN_TANK = "sensor.robot_clean_water_tank_status"
DIRTY_TANK = "sensor.robot_dirty_water_tank_status"
BATTERY = "sensor.robot_battery_level"
CLEAR = "button.robot_clear_warning"
ROOMS = [10, 2, 8, 6, 7, 5, 4, 3]
# As the real robot gives it: eight rooms at 08:10 from Monday to Friday, at 12:00 at the weekend.
SCHEDULE = [
    {
        "id": 1,
        "enabled": True,
        "invalid": False,
        "time": "08:10",
        "repeats": "0111110",
        "options": [str(0x43211900 + r) for r in ROOMS],
    },
    {
        "id": 5,
        "enabled": True,
        "invalid": False,
        "time": "12:00",
        "repeats": "1000001",
        "options": [str(0x43211900 + r) for r in ROOMS],
    },
]


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=MADRID)


class Home:
    """A house with one Dreame robot, a clock that only moves when somebody sleeps, and a record of everything."""

    def __init__(self, now: str = "2026-12-04 08:00", schedule: Any = None) -> None:
        self.t = at(now).timestamp()
        self.water = True  # whether there is clean water to mop with
        self.starts = True  # whether the robot obeys
        self.broken_history = False
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.told: list[tuple[str, str]] = []
        self.sent: list[dict[str, Any]] = []
        self.changes: list[tuple[float, str]] = []
        self.entities = {
            entity: {"platform": "dreame_vacuum", "device": "Robot", "area": None}
            for entity in (ROBOT, MODE, ERROR, WARNING, CLEAN_TANK, DIRTY_TANK, BATTERY, CLEAR)
        }
        self.states: dict[str, dict[str, Any]] = {}
        long_ago = self.t - 20 * 3600
        attributes = {"schedule": schedule or [], "dnd": [{"enabled": True, "start": "22:00", "end": "08:00"}]}
        self.put(ROBOT, "docked", attributes | {"started": False, "paused": False}, when=long_ago)
        self.put(MODE, "sweeping_and_mopping", {"options": ["sweeping", "mopping", "sweeping_and_mopping"]})
        self.put(ERROR, "no_error")
        self.put(WARNING, "no_warning")
        self.put(CLEAN_TANK, "installed")
        self.put(DIRTY_TANK, "installed")
        self.put(BATTERY, "100")
        self.put(CLEAR, "unknown")

    def put(self, entity: str, state: str, attributes: dict[str, Any] | None = None, when: float | None = None) -> None:
        old = self.states.get(entity, {})
        moment = self.t if when is None else when
        changed = old.get("lc") if old.get("s") == state else datetime.fromtimestamp(moment, MADRID).isoformat()
        self.states[entity] = {"s": state, "a": {**old.get("a", {}), **(attributes or {})}, "lc": changed}
        if entity == ROBOT and old.get("s") != state:
            self.changes.append((moment, state))

    def state(self, entity: str = ROBOT) -> str:
        return self.states[entity]["s"]

    def clock(self) -> float:
        return self.t

    async def sleep(self, seconds: float) -> None:
        self.t += seconds

    def go(self, text: str) -> None:
        self.t = at(text).timestamp()

    async def history(self, entity_ids: list[str], hours: float) -> dict[str, list[tuple[float, str]]]:
        if self.broken_history:
            raise RuntimeError("recorder asleep")
        since = self.t - hours * 3600
        before = [change for change in self.changes if change[0] < since]
        rows = ([(since, before[-1][1])] if before else []) + [change for change in self.changes if change[0] >= since]
        return {entity_ids[0]: rows}

    async def tell(self, title: str, message: str) -> None:
        self.told.append((title, message))

    async def call(self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]) -> None:
        self.calls.append((f"{domain}.{service}", data))
        if domain == "select":
            self.put(MODE, data["option"])
        elif domain == "button":
            self.put(ERROR, "no_error")
        elif service == "stop":
            self.put(ROBOT, "docked", {"started": False, "paused": False, "active_segments": []})
            self.put(MODE, self.mode)
        elif service == "return_to_base":
            self.put(ROBOT, "docked", {"started": False, "paused": False})
        elif service in ("start", "vacuum_clean_segment"):
            self.start(data.get("segments"))

    mode = "sweeping_and_mopping"

    def start(self, segments: list[int] | None = None) -> None:
        """What the robot does when told to clean: it leaves, unless it has to mop and has no water."""
        if not self.starts:
            return
        if self.state(MODE) != "unavailable":
            self.mode = self.state(MODE)
        extra = {"active_segments": segments} if segments else {}
        if "mopping" in self.mode and not self.water:
            self.put(ERROR, "water_tank_dry")
            self.put(ROBOT, "paused", {"started": True, "paused": True} | extra)
        else:
            self.put(ROBOT, "cleaning", {"started": True, "paused": False} | extra)
        self.put(MODE, "unavailable")  # the robot hides its modes while a task lasts

    def finish(self) -> None:
        self.put(ROBOT, "docked", {"started": False, "paused": False, "active_segments": []})
        self.put(MODE, self.mode)

    def keeper(self, path: Any = None) -> Keeper:
        return Keeper(
            lambda: self.states,
            lambda: self.entities,
            self.call,
            self.history,
            self.tell,
            broadcast=self.sent.append,
            zone=lambda: MADRID,
            path=path,
            clock=self.clock,
            sleep=self.sleep,
        )

    def services(self) -> list[str]:
        return [name for name, _data in self.calls]


def run(coroutine: Any) -> Any:
    return asyncio.run(coroutine)


def notices(keeper: Keeper) -> list[str]:
    return [notice["kind"] for notice in keeper.describe()["robot"]["notices"]]


# -- reading the robot ----------------------------------------------------------------


def test_times_are_read_with_or_without_a_leading_zero():
    assert parse_time("8:30") == time(8, 30)
    assert parse_time("08:30") == time(8, 30)
    assert parse_time("25:00") is None
    assert parse_time("soon") is None
    assert parse_time(None) is None


def test_the_robots_own_timetable_says_when_it_cleans_each_day():
    friday, saturday, sunday = 4, 5, 6
    assert own_times(SCHEDULE, friday) == [time(8, 10)]
    assert own_times(SCHEDULE, saturday) == [time(12, 0)]
    assert own_times(SCHEDULE, sunday) == [time(12, 0)]
    assert own_times([{"time": "07:00", "repeats": 0b0000010}], 0) == [time(7, 0)]  # days as bits, Sunday the lowest
    assert own_times([{"time": "07:00", "repeats": 0b0000010}], 1) == []
    assert own_times([{"time": "07:00", "repeats": "0111110", "enabled": False}], 0) == []
    assert own_times(None, 0) == []


def test_a_day_counts_from_either_end_of_the_digits():
    # Monday only, written from one end or the other: both are waited for.
    assert own_times([{"time": "07:00", "repeats": "0100000"}], 0) == [time(7, 0)]
    assert own_times([{"time": "07:00", "repeats": "0000010"}], 0) == [time(7, 0)]
    assert own_times([{"time": "07:00", "repeats": "0001000"}], 0) == []


def test_the_rooms_of_the_timetable_are_the_lowest_byte_of_each_option():
    assert own_rooms(SCHEDULE, 4) == ROOMS
    assert own_rooms([{"options": []}], 4) == []
    assert own_rooms("nothing", 4) == []
    weekend = [
        {"time": "12:00", "repeats": "1000001", "options": ["2", "3"]},
        {"time": "08:10", "repeats": "0111110", "options": ["5"]},
    ]
    assert own_rooms(weekend, 5) == [2, 3]
    assert own_rooms(weekend, 1) == [5]


def test_quiet_hours_are_the_robots_and_the_night():
    spans = quiet_hours([{"enabled": True, "start": "14:00", "end": "16:00"}])
    assert is_quiet(spans, time(15, 0))
    assert is_quiet(spans, time(23, 30))
    assert is_quiet(spans, time(7, 59))
    assert not is_quiet(spans, time(8, 0))
    assert not is_quiet(quiet_hours(None), time(12, 0))
    assert not is_quiet(quiet_hours([{"enabled": False, "start": "10:00", "end": "13:00"}]), time(12, 0))


def test_cleaning_time_counts_only_what_falls_in_the_day():
    changes = [(0.0, "cleaning"), (500.0, "paused"), (900.0, "cleaning"), (1000.0, "docked"), (1200.0, "cleaning")]
    assert cleaned_seconds(changes, 0, 2000) == 500 + 100 + 800
    assert cleaned_seconds(changes, 400, 2000) == 100 + 100 + 800
    assert cleaned_seconds([], 0, 100) == 0


# -- when it is the keeper's turn -------------------------------------------------------


def test_working_days_and_weekends_have_their_time():
    home = Home("2026-12-04 07:00")  # a Friday
    keeper = home.keeper()
    assert keeper.due({}, at("2026-12-04 07:00")) == at("2026-12-04 08:30")
    assert keeper.due({}, at("2026-12-05 07:00")) == at("2026-12-05 10:30")
    assert keeper.due({}, at("2026-12-06 07:00")) == at("2026-12-06 10:30")


def test_a_holiday_is_a_free_day_when_the_house_has_a_workday_sensor():
    home = Home("2026-12-08 07:00")  # a Tuesday, and a holiday
    keeper = home.keeper()
    assert keeper.due({}, at("2026-12-08 07:00")) == at("2026-12-08 08:30")
    home.entities["binary_sensor.workday_sensor"] = {"platform": "workday", "device": "Workday"}
    home.put("binary_sensor.workday_sensor", "off")
    assert keeper.due({}, at("2026-12-08 07:00")) == at("2026-12-08 10:30")
    home.put("binary_sensor.workday_sensor", "on")
    assert keeper.due({}, at("2026-12-08 07:00")) == at("2026-12-08 08:30")
    home.put("binary_sensor.workday_sensor", "unavailable")
    assert keeper.due({}, at("2026-12-12 07:00")) == at("2026-12-12 10:30")  # a Saturday, by the calendar


def test_the_robots_own_timetable_gets_its_chance_first():
    keeper = Home().keeper()
    attributes = {"schedule": SCHEDULE}
    assert keeper.due(attributes, at("2026-12-04 07:00")) == at("2026-12-04 08:30")  # its 08:10 has had twenty minutes
    assert keeper.due(attributes, at("2026-12-05 07:00")) == at("2026-12-05 12:20")  # its 12:00 comes later


# -- the daily clean --------------------------------------------------------------------


def test_nothing_happens_before_the_time():
    home = Home("2026-12-04 08:29")
    run(home.keeper().check())
    assert home.calls == []


def test_a_robot_that_has_not_cleaned_is_sent_out_to_its_usual_rooms():
    home = Home("2026-12-04 08:00", SCHEDULE)
    keeper = home.keeper()
    run(keeper.check())  # learns the rooms
    home.go("2026-12-04 08:30")
    run(keeper.check())
    assert home.calls == [("dreame_vacuum.vacuum_clean_segment", {"segments": ROOMS})]
    assert home.state() == "cleaning"
    assert keeper.describe()["robot"] == {"due": None, "done": True, "dry": False, "notices": []}
    home.finish()
    run(keeper.check())
    assert len(home.calls) == 1  # once a day
    assert home.told == []


def test_without_a_timetable_to_learn_from_it_cleans_the_whole_house():
    home = Home("2026-12-04 08:30")
    run(home.keeper().check())
    assert home.services() == ["vacuum.start"]


def test_a_robot_that_already_cleaned_today_is_left_alone():
    home = Home("2026-12-04 08:10")
    home.start()
    home.go("2026-12-04 09:00")
    home.finish()
    keeper = home.keeper()
    run(keeper.check())
    assert home.calls == []
    assert keeper.describe()["robot"]["done"] is True


def test_a_room_cleaned_early_is_not_the_days_clean():
    home = Home("2026-12-04 07:50")
    home.start()
    home.go("2026-12-04 07:55")
    home.finish()
    home.go("2026-12-04 08:30")
    run(home.keeper().check())
    assert home.services() == ["vacuum.start"]


def test_a_robot_cleaning_at_its_time_is_not_disturbed():
    home = Home("2026-12-04 08:25")
    home.start()
    home.go("2026-12-04 08:30")
    run(home.keeper().check())
    assert home.calls == []


def test_it_waits_for_the_battery():
    home = Home("2026-12-04 08:30")
    home.put(BATTERY, "12")
    keeper = home.keeper()
    run(keeper.check())
    assert home.calls == []
    home.put(BATTERY, "40")
    run(keeper.check())
    assert home.services() == ["vacuum.start"]


def test_too_late_in_the_evening_it_does_not_go_out():
    home = Home("2026-12-04 21:05")
    run(home.keeper().check())
    assert home.calls == []


# -- water ------------------------------------------------------------------------------


def test_without_water_it_goes_out_to_sweep_only_and_says_so():
    home = Home("2026-12-04 08:30")
    home.water = False
    keeper = home.keeper()
    run(keeper.check())
    # It tried to mop, the robot complained, and the keeper started again without mopping.
    assert home.services() == ["vacuum.start", "button.press", "vacuum.stop", "select.select_option", "vacuum.start"]
    assert ("select.select_option", {"option": "sweeping"}) in home.calls
    assert home.state() == "cleaning"
    described = keeper.describe()["robot"]
    assert described["done"] and described["dry"]
    assert notices(keeper) == ["no_water"]
    assert len(home.told) == 1
    assert "sin fregar" in home.told[0][0]
    assert home.sent[-1] == {"type": "robot_keeper", "robot_keeper": keeper.describe()}


def test_a_robot_already_complaining_is_not_asked_to_mop_first():
    home = Home("2026-12-04 08:30")
    home.water = False
    home.put(WARNING, "no_water_left")
    run(home.keeper().check())
    assert home.services() == ["select.select_option", "vacuum.start"]
    assert home.state() == "cleaning"


def test_a_full_dirty_tank_also_means_sweeping_only():
    home = Home("2026-12-04 08:30")
    home.put(DIRTY_TANK, "not_installed_or_full")
    keeper = home.keeper()
    run(keeper.check())
    assert home.services() == ["select.select_option", "vacuum.start"]
    assert notices(keeper) == ["dirty_tank"]
    assert "agua sucia" in home.told[0][1]


def test_mopping_comes_back_when_the_tank_is_filled():
    home = Home("2026-12-04 08:30")
    home.water = False
    keeper = home.keeper()
    run(keeper.check())
    home.go("2026-12-04 09:30")
    home.finish()
    run(keeper.check())
    assert home.state(MODE) == "sweeping"  # the robot forgot its complaint, the tank is as dry as it was
    assert notices(keeper) == ["no_water"]
    home.go("2026-12-04 19:00")
    home.water = True
    home.put(CLEAN_TANK, "not_installed")
    run(keeper.check())
    assert home.state(MODE) == "sweeping"
    home.put(CLEAN_TANK, "installed")
    run(keeper.check())
    assert home.state(MODE) == "sweeping_and_mopping"
    assert notices(keeper) == []


def test_a_tank_that_says_nothing_gets_another_try_the_next_day():
    home = Home("2026-12-04 08:30")
    home.water = False
    keeper = home.keeper()
    run(keeper.check())
    home.go("2026-12-04 09:30")
    home.finish()
    home.go("2026-12-04 23:00")
    run(keeper.check())
    assert home.state(MODE) == "sweeping"
    home.go("2026-12-05 00:01")
    run(keeper.check())
    assert home.state(MODE) == "sweeping_and_mopping"
    home.go("2026-12-05 10:30")
    run(keeper.check())  # still dry: it complains again, and sweeps again
    assert home.state() == "cleaning"
    assert home.mode == "sweeping"
    assert notices(keeper) == ["no_water"]
    assert len(home.told) == 2


def test_a_mode_somebody_chose_meanwhile_is_theirs():
    home = Home("2026-12-04 08:30")
    home.water = False
    keeper = home.keeper()
    run(keeper.check())
    home.go("2026-12-04 09:30")
    home.finish()
    home.put(MODE, "mopping")
    home.water = True
    home.put(CLEAN_TANK, "low_water")
    home.put(CLEAN_TANK, "installed")
    run(keeper.check())
    assert home.state(MODE) == "mopping"
    assert keeper.watches["robot"].restore == ""


def test_a_warning_from_before_the_tank_was_filled_is_forgotten():
    # As on 2026-12-07: it finished at 09:07, said "no water left" at 09:10, and kept saying it
    # after the tank was filled at 10:55, until somebody cleared it.
    home = Home("2026-12-04 08:30")
    keeper = home.keeper()
    run(keeper.check())
    home.go("2026-12-04 09:07")
    home.finish()
    home.go("2026-12-04 09:10")
    home.put(WARNING, "no_water_left")
    run(keeper.check())
    assert notices(keeper) == ["no_water"]
    pressed = home.services().count("button.press")
    home.go("2026-12-04 10:55")
    home.put(CLEAN_TANK, "not_installed")
    run(keeper.check())
    assert notices(keeper) == ["no_water"]  # out to be filled
    home.go("2026-12-04 10:56")
    home.put(CLEAN_TANK, "installed")
    run(keeper.check())
    assert notices(keeper) == []
    assert home.services().count("button.press") == pressed + 1  # the robot is told to forget it too
    run(keeper.check())
    assert home.services().count("button.press") == pressed + 1  # once
    # A tank that runs dry again warns again.
    home.go("2026-12-04 12:00")
    home.put(WARNING, "no_warning")
    home.put(WARNING, "no_water_left")
    run(keeper.check())
    assert notices(keeper) == ["no_water"]


def test_low_water_is_a_notice_and_nothing_else():
    home = Home("2026-12-04 08:30")
    home.put(CLEAN_TANK, "low_water")
    keeper = home.keeper()
    run(keeper.check())
    assert home.services() == ["vacuum.start"]
    assert notices(keeper) == ["low_water"]
    assert home.told == []


def test_its_own_clean_stopped_over_water_goes_on_without_mopping():
    home = Home("2026-12-04 08:00", SCHEDULE)
    keeper = home.keeper()
    run(keeper.check())
    home.go("2026-12-04 08:10")
    home.water = False
    home.start([10, 2, 8])  # the robot's own timetable, and the tank is dry
    assert home.state() == "paused"
    run(keeper.check())
    assert home.calls == []  # a moment for whoever is next to it
    home.go("2026-12-04 08:12")
    run(keeper.check())
    assert home.services() == [
        "button.press",
        "vacuum.stop",
        "select.select_option",
        "dreame_vacuum.vacuum_clean_segment",
    ]
    assert home.calls[-1][1] == {"segments": [10, 2, 8]}
    assert home.state() == "cleaning"
    assert keeper.describe()["robot"]["dry"] is True
    assert len(home.told) == 1


# -- a run left half way ------------------------------------------------------------------


def test_a_robot_paused_half_an_hour_is_told_to_go_on():
    home = Home("2026-12-04 08:10")
    home.start()
    keeper = home.keeper()
    home.go("2026-12-04 08:50")
    home.put(ROBOT, "paused", {"paused": True})
    run(keeper.check())
    assert home.calls == []
    home.go("2026-12-04 09:21")
    run(keeper.check())
    assert home.services() == ["vacuum.start"]
    assert home.state() == "cleaning"


def test_a_robot_that_keeps_stopping_is_sent_home_and_it_is_a_notice():
    home = Home("2026-12-04 08:10")
    home.start()
    home.starts = False  # whatever it is told, it stays paused
    keeper = home.keeper()
    home.go("2026-12-04 08:50")
    home.put(ROBOT, "paused", {"paused": True})
    for moment in ("09:21", "09:52", "10:23"):
        home.go(f"2026-12-04 {moment}")
        run(keeper.check())
    assert home.services() == ["vacuum.start", "vacuum.start", "vacuum.stop", "vacuum.return_to_base"]
    assert home.state() == "docked"
    assert "stuck" in notices(keeper)
    assert "a medias" in home.told[0][0]


def test_yesterdays_paused_task_is_cleared_and_today_it_cleans():
    # What happened on the day this was written: paused over water in the afternoon, the tank
    # filled at night, and the next morning's clean never started.
    home = Home("2026-12-03 16:22", SCHEDULE)
    home.water = False
    home.start(ROOMS)
    home.water = True
    home.put(ERROR, "no_error")
    keeper = home.keeper()
    keeper.watches.setdefault("robot", robot_keeper.Watch()).rescued = True  # its rescue was already spent
    home.go("2026-12-04 07:30")
    run(keeper.check())
    assert home.calls == []  # not in the quiet hours
    home.go("2026-12-04 08:00")
    run(keeper.check())
    assert home.services() == ["vacuum.stop", "vacuum.return_to_base"]
    home.go("2026-12-04 08:30")
    run(keeper.check())
    assert home.services()[-1] == "dreame_vacuum.vacuum_clean_segment"
    assert home.state() == "cleaning"


def test_nothing_is_touched_at_night():
    home = Home("2026-12-04 20:00")
    home.start()
    home.go("2026-12-04 21:00")
    home.put(ROBOT, "paused", {"paused": True})
    keeper = home.keeper()
    home.go("2026-12-04 23:30")
    run(keeper.check())
    assert home.calls == []


def test_an_error_gets_its_warning_cleared_and_one_more_go():
    home = Home("2026-12-04 08:10")
    home.start()
    keeper = home.keeper()
    home.go("2026-12-04 08:40")
    home.put(ERROR, "robot_stuck")
    home.put(ROBOT, "error", {"paused": True})
    run(keeper.check())
    assert home.calls == []
    assert keeper.describe()["robot"]["notices"] == [{"kind": "error", "detail": "robot_stuck"}]
    home.go("2026-12-04 08:46")
    run(keeper.check())
    assert home.services() == ["button.press", "vacuum.start"]
    home.put(ERROR, "robot_stuck")
    home.put(ROBOT, "error", {"paused": True})
    home.go("2026-12-04 08:56")
    run(keeper.check())
    assert home.services() == ["button.press", "vacuum.start"]  # once a run


# -- when it cannot ---------------------------------------------------------------------


def test_a_robot_that_will_not_start_is_tried_three_times_and_then_told():
    home = Home("2026-12-04 08:30")
    home.starts = False
    keeper = home.keeper()
    for _ in range(40):
        run(keeper.check())
        run(home.sleep(60))
    assert home.services() == ["vacuum.start"] * 3
    assert notices(keeper) == ["not_started"]
    assert len(home.told) == 1
    assert "3 veces" in home.told[0][1]
    assert keeper.describe()["robot"]["due"] is None


def test_an_offline_robot_is_waited_for_and_told_once():
    home = Home("2026-12-04 08:30")
    home.put(ROBOT, "unavailable")
    keeper = home.keeper()
    run(keeper.check())
    assert notices(keeper) == []
    home.go("2026-12-04 09:05")
    run(keeper.check())
    run(keeper.check())
    assert notices(keeper) == ["offline"]
    assert len(home.told) == 1
    assert home.calls == []
    home.put(ROBOT, "docked")
    run(keeper.check())
    assert home.services() == ["vacuum.start"]
    assert notices(keeper) == []


def test_without_history_only_a_robot_still_since_yesterday_is_sent_out():
    home = Home("2026-12-04 08:30")
    home.broken_history = True
    run(home.keeper().check())
    assert home.services() == ["vacuum.start"]

    moved = Home("2026-12-04 08:10")
    moved.start()
    moved.go("2026-12-04 08:20")
    moved.finish()
    moved.go("2026-12-04 08:30")
    moved.broken_history = True
    run(moved.keeper().check())
    assert moved.calls == []


def test_a_refused_call_does_not_stop_the_keeper():
    home = Home("2026-12-04 08:30")

    async def refuse(*_args: Any) -> None:
        raise RuntimeError("no")

    keeper = home.keeper()
    keeper.call_service = refuse
    run(keeper.check())
    assert keeper.watches["robot"].day.attempts == 1
    assert keeper.watches["robot"].day.done is False


def test_nothing_is_done_while_home_assistant_is_away():
    home = Home("2026-12-04 08:30")
    keeper = home.keeper()
    keeper.ready = lambda: False
    run(keeper.check())
    assert home.calls == [] and home.sent == []
    assert keeper.watches == {}


def test_a_time_inside_the_robots_quiet_hours_waits_for_them_to_end():
    home = Home("2026-12-04 07:00")
    keeper = home.keeper()
    keeper.work_time = time(7, 0)
    run(keeper.check())
    assert home.calls == []
    home.go("2026-12-04 08:00")
    run(keeper.check())
    assert home.services() == ["vacuum.start"]


# -- memory and the page ------------------------------------------------------------------


def test_what_it_did_today_survives_a_restart(tmp_path):
    home = Home("2026-12-04 08:00", SCHEDULE)
    path = tmp_path / "keeper.json"
    keeper = home.keeper(path)
    run(keeper.check())
    home.go("2026-12-04 08:30")
    home.water = False
    run(keeper.check())
    again = home.keeper(path)
    watch = again.watches["robot"]
    assert watch.day.done and watch.day.dry
    assert watch.rooms == ROOMS
    assert watch.restore == "sweeping_and_mopping"
    assert watch.sweep == "sweeping"
    assert watch.day.told == ["dry"]


def test_a_new_day_starts_clean(tmp_path):
    home = Home("2026-12-04 08:30")
    keeper = home.keeper(tmp_path / "keeper.json")
    run(keeper.check())
    home.finish()
    home.go("2026-12-05 09:00")
    run(keeper.check())
    described = keeper.describe()["robot"]
    assert described["done"] is False
    assert described["due"] == round(at("2026-12-05 10:30").timestamp())


def test_the_page_is_told_only_when_something_changes():
    home = Home("2026-12-04 08:00")
    keeper = home.keeper()
    run(keeper.check())
    run(keeper.check())
    assert len(home.sent) == 1
    assert home.sent[0]["robot_keeper"]["robot"]["due"] == round(at("2026-12-04 08:30").timestamp())
    home.put(CLEAN_TANK, "low_water")
    run(keeper.check())
    assert len(home.sent) == 2


def test_a_broken_file_is_no_memory(tmp_path):
    path = tmp_path / "keeper.json"
    path.write_text("{not json")
    assert Home().keeper(path).watches == {}


@pytest.mark.parametrize("language, word", [("es", "sin fregar"), ("en", "without mopping"), ("ca", "without mopping")])
def test_it_speaks_the_houses_language(language: str, word: str):
    home = Home("2026-12-04 08:30")
    home.water = False
    home.put(WARNING, "no_water_left")
    keeper = home.keeper()
    keeper.texts = robot_keeper.TEXTS.get(language, robot_keeper.TEXTS["en"])
    run(keeper.check())
    assert word in home.told[0][0]
