"""Who is at home: Wi-Fi and location fused per person, visitors' phones, and who may see what."""

import ipaddress
import time
from datetime import UTC, datetime

import pytest
from atalaya_server.demo import DemoHub
from atalaya_server.presence import (
    Presence,
    Sweep,
    distance_km,
    distance_m,
    is_phone,
    parse_networks,
    parse_reachable,
    read_person,
    visible_presence,
    zone_of,
)
from atalaya_server.viewer import Viewer

NOW = 1_800_000_000.0


def stamp(seconds_ago: float) -> str:
    return datetime.fromtimestamp(NOW - seconds_ago, UTC).isoformat()


def states(*, wifi="home", fix="not_home", fix_age=6 * 3600, fix_lat=40.75):
    return {
        "zone.home": {"s": "1", "a": {"latitude": 40.4168, "longitude": -3.7038, "radius": 100}},
        "person.aitor": {"s": "home", "a": {"device_trackers": ["device_tracker.iphone", "device_tracker.app"]}},
        "device_tracker.iphone": {"s": wifi, "a": {"source_type": "router", "mac": "BA:F9:76:9D:66:8D"}},
        "device_tracker.app": {
            "s": fix,
            "a": {"source_type": "gps", "latitude": fix_lat, "longitude": -3.7038},
            "lc": stamp(fix_age),
            "lu": stamp(fix_age),
        },
    }


def test_the_wifi_wins_over_an_old_fix_that_says_away():
    reading = read_person("person.aitor", states(), set(), set(), NOW)
    assert reading == {"where": "home", "zone": None, "via": "wifi", "fix_minutes": 360, "km": None}


def test_a_fresh_fix_decides_when_the_wifi_does_not_see_the_phone():
    reading = read_person("person.aitor", states(wifi="not_home", fix_age=120), set(), set(), NOW)
    assert reading["where"] == "away" and reading["via"] == "gps"
    assert reading["km"] == pytest.approx(37, abs=1)


def test_without_wifi_or_a_fresh_fix_home_assistant_has_the_word():
    data = states(wifi="not_home")
    data["person.aitor"]["s"] = "not_home"
    reading = read_person("person.aitor", data, set(), set(), NOW)
    assert reading["where"] == "away" and reading["via"] == "ha" and reading["fix_minutes"] == 360


def test_the_sweep_finds_a_phone_the_router_tracker_lost():
    reading = read_person("person.aitor", states(wifi="not_home"), {"ba:f9:76:9d:66:8d"}, {"ba:f9:76:9d:66:8d"}, NOW)
    assert reading["where"] == "home" and reading["via"] == "wifi"


@pytest.mark.parametrize(
    ("mac", "name", "phone"),
    [
        ("ba:f9:76:9d:66:8d", "iPhone", True),
        ("ea:ea:f5:00:75:da", "Redmi-Note-13-Pro-5G", True),
        ("00:11:22:33:44:55", "Aitor Iraola Galarza’s iPhone", True),
        ("3c:6d:66:06:67:0e", "android_dhcp_11", False),  # an Android TV box: its real address
        ("de:6d:66:06:67:0e", "android-5f2a", True),  # an Android phone: a private address
        ("ca:83:d4:c5:f0:38", "Watch", False),
        ("ae:2b:ef:63:55:4e", "macbookpro", False),
        ("5a:7e:93:22:88:ef", "mac", False),
        ("9e:13:9e:34:4b:f4", "slzb_06u", False),
        ("d0:73:d5:2d:38:8b", "lifx_2d388b", False),
        ("da:00:00:00:00:01", "", True),  # nameless with a private address: most likely a phone
        ("08:27:a8:5a:34:c8", "", False),
    ],
)
def test_what_counts_as_a_phone(mac, name, phone):
    assert is_phone(mac, name) is phone


def test_the_household_counts_people_and_visitors_but_not_their_own_devices():
    data = states()
    data["person.gerard"] = {"s": "home", "a": {"device_trackers": ["device_tracker.redmi"]}}
    data["device_tracker.redmi"] = {"s": "home", "a": {"source_type": "router", "mac": "ea:ea:f5:00:75:da"}}
    data["device_tracker.watch"] = {
        "s": "home",
        "a": {"source_type": "router", "mac": "ca:83:d4:c5:f0:38", "host_name": "Watch"},
    }
    sweep = Sweep()
    sweep.seen = {"ba:f9:76:9d:66:8d": time.monotonic(), "da:00:00:00:00:01": time.monotonic()}  # mine + a visitor
    presence = Presence(
        lambda: data, dict, lambda: {"3c:6d:66:06:67:0e": "android_dhcp_11"}, set, lambda _m: None, sweep=sweep
    )
    assert presence.compute(NOW)["household"] == {"people": 2, "visitors": 1, "total": 3}


async def test_the_owners_phone_is_asked_for_a_fix_when_it_is_old_and_off_the_wifi():
    asked: list[str] = []

    async def ask(tracker: str) -> bool:
        asked.append(tracker)
        return True

    data = states(wifi="not_home")
    presence = Presence(lambda: data, dict, dict, lambda: {"person.aitor"}, lambda _m: None, ask_location=ask)
    presence.current = presence.compute(NOW)
    assert await presence.ask_for_fixes(NOW) == ["device_tracker.app"]
    assert await presence.ask_for_fixes(NOW + 60) == []  # not again for half an hour
    assert await presence.ask_for_fixes(NOW + 31 * 60) == ["device_tracker.app"]

    data["device_tracker.iphone"]["s"] = "home"  # back on the Wi-Fi: no need
    presence.current = presence.compute(NOW + 62 * 60)
    assert await presence.ask_for_fixes(NOW + 62 * 60) == []


async def test_only_the_owners_phones_are_asked():
    asked: list[str] = []

    async def ask(tracker: str) -> bool:
        asked.append(tracker)
        return True

    presence = Presence(lambda: states(wifi="not_home"), dict, dict, set, lambda _m: None, ask_location=ask)
    presence.current = presence.compute(NOW)
    assert await presence.ask_for_fixes(NOW) == [] and asked == []


def test_a_visitor_sees_only_themselves_and_no_count():
    presence = {"people": {"person.ana": {"where": "home"}, "person.leo": {"where": "away"}}, "household": {"total": 2}}
    leo = Viewer(person="person.leo")
    assert visible_presence(presence, leo.may_see, leo.everyone) == {
        "people": {"person.leo": {"where": "away"}},
        "household": None,
    }
    owner = Viewer(person="person.ana", everyone=True)
    assert visible_presence(presence, owner.may_see, owner.everyone) == presence


def test_presence_broadcasts_are_filtered_per_visitor():
    message = {
        "type": "presence",
        "people": {"person.ana": {"where": "home"}},
        "household": {"total": 1},
        "changed": ["person.ana"],
    }
    assert DemoHub.view(message, Viewer()) is None  # nobody they may see changed
    assert DemoHub.view(message, Viewer(person="person.ana")) == {
        "type": "presence",
        "people": {"person.ana": {"where": "home"}},
        "household": None,
    }
    owner = DemoHub.view(message, Viewer(person="person.ana", everyone=True))
    assert owner == {"type": "presence", "people": {"person.ana": {"where": "home"}}, "household": {"total": 1}}


def test_the_demo_house_reads_its_people():
    hub = DemoHub()
    hub.presence.refresh()
    people = hub.presence.current["people"]
    assert people["person.ana"]["where"] == "home" and people["person.ana"]["via"].startswith("wifi")
    assert people["person.leo"]["where"] == "away" and people["person.leo"]["km"] == pytest.approx(12, abs=0.5)
    assert hub.presence.current["household"] == {"people": 1, "visitors": 1, "total": 2}
    assert hub.snapshot(Viewer(person="person.leo"))["presence"]["household"] is None


def test_networks_worth_sweeping():
    text = """1: lo    inet 127.0.0.1/8 scope host lo
2: enp1s0    inet 192.168.50.20/24 brd 192.168.50.255 scope global dynamic enp1s0
3: hassio    inet 172.30.32.1/23 brd 172.30.33.255 scope global hassio
4: docker0    inet 172.17.0.1/16 brd 172.17.255.255 scope global docker0
5: tailscale0    inet 100.101.1.2/32 scope global tailscale0
6: wlan0    inet 10.0.0.5/8 scope global wlan0"""
    assert [(own, str(net)) for own, net in parse_networks(text)] == [("192.168.50.20", "192.168.50.0/24")]


def test_only_neighbours_on_the_home_network_that_answer_are_here():
    text = """192.168.50.1 dev enp1s0 lladdr 04:42:1a:00:00:01 router REACHABLE
192.168.50.30 dev enp1s0 lladdr BA:F9:76:9D:66:8D REACHABLE
192.168.50.31 dev enp1s0 lladdr ea:ea:f5:00:75:da STALE
192.168.50.32 dev enp1s0  FAILED
172.30.33.4 dev hassio lladdr 02:42:ac:1e:21:04 REACHABLE
172.17.0.2 dev docker0 lladdr 02:42:ac:11:00:02 REACHABLE
fe80::1 dev enp1s0 lladdr 06:42:1a:00:00:09 router REACHABLE"""
    home = [ipaddress.IPv4Network("192.168.50.0/24")]
    assert parse_reachable(text, home) == {"04:42:1a:00:00:01", "ba:f9:76:9d:66:8d"}


def test_distance():
    madrid, toledo = {"latitude": 40.4168, "longitude": -3.7038}, {"latitude": 39.8628, "longitude": -4.0273}
    assert distance_m(madrid, toledo) == pytest.approx(67_600, rel=0.02)
    assert distance_m({}, toledo) is None


def test_the_distance_is_never_finer_than_the_fix():
    assert distance_km(3_240, 20) == 3.2  # a GPS fix: to the tenth
    assert distance_km(3_240, 900) == 3.0  # located by the cell tower: whole kilometres
    assert distance_km(3_240, None) == 3.2
    assert distance_km(37_400, 10) == 37.0
    assert distance_km(1_800, 2_500) is None  # wider than the distance itself: no distance at all
    assert distance_km(1_200, 1_100) == 1.0


def test_a_vague_fix_shows_no_distance():
    data = states(wifi="not_home", fix_age=120, fix_lat=40.4300)  # about 1.5 km north
    data["device_tracker.app"]["a"]["gps_accuracy"] = 3_000
    reading = read_person("person.aitor", data, set(), set(), NOW)
    assert reading["where"] == "away" and reading["km"] is None


ZONES = {
    "zone.home": {"s": "1", "a": {"latitude": 40.4168, "longitude": -3.7038, "radius": 100}},
    "zone.work": {
        "s": "0",
        "a": {"latitude": 40.4500, "longitude": -3.6900, "radius": 200, "friendly_name": "Trabajo"},
    },
    "zone.quiet": {"s": "0", "a": {"latitude": 40.4500, "longitude": -3.6900, "radius": 900, "passive": True}},
}


def test_a_point_falls_in_a_zone_as_home_assistant_says():
    assert zone_of({"latitude": 40.4169, "longitude": -3.7038}, 10, ZONES) == "home"
    assert zone_of({"latitude": 40.4180, "longitude": -3.7038}, 10, ZONES) == "not_home"  # 130 m away
    assert zone_of({"latitude": 40.4180, "longitude": -3.7038}, 50, ZONES) == "home"  # within reach of its accuracy
    assert zone_of({"latitude": 40.4505, "longitude": -3.6900}, 20, ZONES) == "Trabajo"
    assert zone_of({"latitude": 40.4550, "longitude": -3.6900}, 20, ZONES) == "not_home"  # only a passive zone


def test_the_browser_of_somebody_out_decides_with_its_fresh_fix():
    data = {**states(wifi="not_home"), **ZONES}
    browser = {"latitude": 40.4505, "longitude": -3.6900, "accuracy": 15.0, "at": NOW - 30}
    reading = read_person("person.aitor", data, set(), set(), NOW, browser)
    assert reading == {"where": "zone", "zone": "Trabajo", "via": "browser", "fix_minutes": 0, "km": 3.9}

    browser = {"latitude": 40.4300, "longitude": -3.7038, "accuracy": 15.0, "at": NOW - 30}
    reading = read_person("person.aitor", data, set(), set(), NOW, browser)
    assert reading["where"] == "away" and reading["via"] == "browser" and reading["km"] == 1.5


def test_the_wifi_still_wins_over_the_browser():
    browser = {"latitude": 40.75, "longitude": -3.7038, "accuracy": 15.0, "at": NOW - 30}
    reading = read_person("person.aitor", states(), set(), set(), NOW, browser)
    assert reading["where"] == "home" and reading["via"] == "wifi" and reading["km"] is None


def test_an_old_browser_fix_loses_to_a_newer_one_from_the_app():
    browser = {"latitude": 40.4505, "longitude": -3.6900, "accuracy": 15.0, "at": NOW - 3600}
    reading = read_person("person.aitor", states(wifi="not_home", fix_age=60), set(), set(), NOW, browser)
    assert reading["via"] == "gps" and reading["km"] == pytest.approx(37, abs=1)


async def test_a_browser_that_shares_its_location_spares_the_app_a_push():
    asked: list[str] = []

    async def ask(tracker: str) -> bool:
        asked.append(tracker)
        return True

    published: list[dict] = []
    data = {**states(wifi="not_home"), **ZONES}
    presence = Presence(lambda: data, dict, dict, lambda: {"person.aitor"}, published.append, ask_location=ask)
    assert presence.report_location("person.aitor", 40.4300, -3.7038, 15.0, age=5, now=NOW)
    assert presence.current["people"]["person.aitor"]["via"] == "browser"
    assert published and published[-1]["changed"] == ["person.aitor"]
    assert await presence.ask_for_fixes(NOW) == [] and asked == []

    assert not presence.report_location("person.aitor", 40.4301, -3.7038, 15.0, now=NOW + 5)  # too soon
    assert not presence.report_location("person.aitor", 40.4301, -3.7038, 50_000.0, now=NOW + 60)  # too vague
    presence.refresh(NOW + 25 * 3600)  # a day later the browser's word is forgotten
    assert presence.browser_fixes == {}
