"""«Avísame»: reminders of a match to come, on the phone of who asked or said by Alexa."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from atalaya_server.reminders import Reminder, ReminderError, Reminders, person_phones

START = 1_800_000_000.0  # a match at this moment, ending two hours later


class Clock:
    def __init__(self, t: float) -> None:
        self.t = t

    def __call__(self) -> float:
        return self.t


def make(path: Path | None = None, t: float = START - 3600) -> tuple[Reminders, Clock, list[Any], list[str]]:
    clock, told, said = Clock(t), [], []

    async def tell(person: str | None, title: str, message: str) -> None:
        told.append((person, title, message))

    async def say(words: str) -> None:
        said.append(words)

    return Reminders(path, tell=tell, say=say, language="es", clock=clock), clock, told, said


def match(**extra: Any) -> dict[str, Any]:
    return {"key": "m1", "title": "T1 vs GEN", "line": "LCK", "start": START, "end": START + 7200, **extra}


async def test_the_phone_is_told_five_minutes_before_and_only_once() -> None:
    reminders, clock, told, said = make()
    reminders.set(match(lead=5), "person.ana")
    await reminders.tick()
    assert told == []
    clock.t = START - 5 * 60
    await reminders.tick()
    await reminders.tick()
    assert told == [("person.ana", "T1 vs GEN", "Empieza en 5 minutos · LCK")]
    assert said == []
    assert reminders.items["m1"].done


async def test_alexa_says_it_in_words_when_it_starts() -> None:
    reminders, clock, told, said = make()
    reminders.set(match(lead=0, phone=False, voice=True), None)
    clock.t = START + 20
    await reminders.tick()
    assert told == []
    assert said == ["Empieza T1 contra GEN."]


async def test_a_moment_missed_while_atalaya_was_down_is_not_given_late() -> None:
    reminders, clock, told, _ = make()
    reminders.set(match(lead=0), None)
    clock.t = START + 30 * 60
    await reminders.tick()
    assert told == []
    assert reminders.items["m1"].done


async def test_asked_inside_its_lead_it_is_given_at_once() -> None:
    reminders, clock, told, _ = make(t=START - 3 * 60)
    reminders.set(match(lead=15), None)
    await reminders.tick()
    assert told == [(None, "T1 vs GEN", "Empieza en 3 minutos · LCK")]


async def test_it_is_forgotten_once_the_match_ends_and_kept_across_restarts(tmp_path: Path) -> None:
    path = tmp_path / "reminders.json"
    reminders, clock, _, _ = make(path)
    reminders.set(match(start=START * 1000, end=(START + 7200) * 1000), "person.leo")  # the page's ms
    again, _, _, _ = make(path)
    assert again.items["m1"].start == START and again.items["m1"].by == "person.leo"
    clock.t = START + 7200
    await reminders.tick()
    assert reminders.items == {}
    assert Reminders(path).items == {}


def test_what_cannot_be_kept() -> None:
    reminders, clock, _, _ = make()
    with pytest.raises(ReminderError):
        reminders.set(match(phone=False, voice=False), None)
    with pytest.raises(ReminderError):
        reminders.set(match(lead=7), None)
    with pytest.raises(ReminderError):
        reminders.set({"key": "m1", "start": START}, None)
    clock.t = START + 9000
    with pytest.raises(ReminderError):
        reminders.set(match(), None)
    assert reminders.items == {}


def test_changed_and_dropped() -> None:
    reminders, _, _, _ = make()
    changes: list[int] = []
    reminders.on_change = lambda: changes.append(1)
    reminders.set(match(lead=5), None)
    reminders.set(match(lead=15, voice=True, url="javascript:alert(1)"), None)
    item = reminders.items["m1"]
    assert (item.lead, item.voice, item.url) == (15, True, None)
    assert [row["key"] for row in reminders.describe()["items"]] == ["m1"]
    assert reminders.drop("m1") and not reminders.drop("m1")
    assert len(changes) == 3


def test_a_persons_phones_are_the_apps_of_their_trackers() -> None:
    states = {
        "person.ana": {
            "s": "home",
            "a": {"device_trackers": ["device_tracker.iphone_ana", "device_tracker.router_ana"]},
        }
    }
    services = ["notify.mobile_app_iphone_ana", "notify.notify"]
    assert person_phones("person.ana", states, services) == ["mobile_app_iphone_ana"]
    assert person_phones("person.leo", states, services) == []
    assert person_phones(None, states, services) == []


def test_an_event_without_an_end_is_kept_three_hours() -> None:
    assert Reminder(key="x", title="x", start=START).over == START + 3 * 3600
