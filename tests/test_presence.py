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


def test_a_phone_the_router_saw_leave_after_its_last_fix_is_away():
    # The app last spoke at home ten hours ago; the router saw the phone go three hours ago.
    data = states(wifi="not_home", fix="home", fix_age=10 * 3600, fix_lat=40.4168)
    data["device_tracker.iphone"]["lc"] = stamp(3 * 3600)
    reading = read_person("person.aitor", data, set(), set(), NOW)
    assert reading["where"] == "away" and reading["via"] == "left"


def test_a_phone_that_left_before_its_last_fix_keeps_home_assistants_word():
    data = states(wifi="not_home", fix="home", fix_age=10 * 3600, fix_lat=40.4168)
    data["device_tracker.iphone"]["lc"] = stamp(12 * 3600)
    reading = read_person("person.aitor", data, set(), set(), NOW)
    assert reading["where"] == "home" and reading["via"] == "ha"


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


def test_a_laptop_left_at_home_does_not_keep_its_owner_home():
    # The MacBook is listed as Aitor's (to know who looks at Atalaya) and stays on the Wi-Fi.
    data = states(wifi="not_home")
    data["person.aitor"]["s"] = "not_home"
    sweep = Sweep()
    sweep.seen = {"ae:2b:ef:63:55:4e": time.monotonic()}
    devices = {"ae:2b:ef:63:55:4e": "person.aitor"}
    names = {"ae:2b:ef:63:55:4e": "macbookpro"}
    presence = Presence(lambda: data, lambda: devices, lambda: names, set, lambda _m: None, sweep=sweep)
    now = presence.compute(NOW)
    assert now["people"]["person.aitor"]["where"] == "away"
    assert now["household"] == {"people": 0, "visitors": 0, "total": 0}


def test_a_phone_under_a_new_address_is_still_its_owners():
    # Gerard's Redmi made up a new address after a power cut: the router lists it as a new
    # device with the same name, which only the sweep sees (its tracker is disabled).
    data = states()
    data["person.gerard"] = {"s": "not_home", "a": {"device_trackers": ["device_tracker.redmi"]}}
    data["device_tracker.redmi"] = {
        "s": "not_home",
        "a": {"source_type": "router", "mac": "ea:ea:f5:00:75:da", "host_name": "Redmi-Note-13-Pro-5G"},
    }
    lan = {"ea:ea:f5:00:75:da": "Redmi-Note-13-Pro-5G", "4e:e9:4a:87:9c:17": "Redmi-Note-13-Pro-5G"}
    sweep = Sweep()
    sweep.seen = {"4e:e9:4a:87:9c:17": time.monotonic()}
    presence = Presence(lambda: data, dict, lambda: lan, set, lambda _m: None, sweep=sweep)
    now = presence.compute(NOW)
    assert now["people"]["person.gerard"]["where"] == "home" and now["people"]["person.gerard"]["via"] == "wifi"
    assert now["household"] == {"people": 2, "visitors": 0, "total": 2}


@pytest.mark.parametrize(
    ("name", "mac"),
    [
        ("iPhone", "4e:e9:4a:87:9c:17"),  # a name every iPhone has: a visitor's, maybe
        ("Redmi-Note-13-Pro-5G", "4c:e9:4a:87:9c:17"),  # a real (factory) address: another device
        ("Redmi-Note-13-Pro", "4e:e9:4a:87:9c:17"),  # another name
    ],
)
def test_a_phone_is_not_taken_for_somebodys_by_a_shared_name_or_a_real_address(name, mac):
    data = states(wifi="not_home")
    data["person.aitor"]["s"] = "not_home"
    data["device_tracker.iphone"]["a"]["host_name"] = "iPhone"
    data["person.gerard"] = {"s": "not_home", "a": {"device_trackers": ["device_tracker.redmi"]}}
    data["device_tracker.redmi"] = {
        "s": "not_home",
        "a": {"source_type": "router", "mac": "ea:ea:f5:00:75:da", "host_name": "Redmi-Note-13-Pro-5G"},
    }
    sweep = Sweep()
    sweep.seen = {mac: time.monotonic()}
    presence = Presence(lambda: data, dict, lambda: {mac: name}, set, lambda _m: None, sweep=sweep)
    people = presence.compute(NOW)["people"]
    assert people["person.aitor"]["where"] == "away" and people["person.gerard"]["where"] == "away"


def test_two_peoples_phones_with_one_name_are_told_apart_by_nobody():
    data = states(wifi="not_home")
    data["person.aitor"]["s"] = "not_home"
    data["device_tracker.iphone"]["a"]["host_name"] = "Pixel-8"
    data["person.gerard"] = {"s": "not_home", "a": {"device_trackers": ["device_tracker.pixel"]}}
    data["device_tracker.pixel"] = {
        "s": "not_home",
        "a": {"source_type": "router", "mac": "ea:ea:f5:00:75:da", "host_name": "Pixel-8"},
    }
    sweep = Sweep()
    sweep.seen = {"4e:e9:4a:87:9c:17": time.monotonic()}
    presence = Presence(lambda: data, dict, lambda: {"4e:e9:4a:87:9c:17": "Pixel-8"}, set, lambda _m: None, sweep=sweep)
    people = presence.compute(NOW)["people"]
    assert people["person.aitor"]["where"] == "away" and people["person.gerard"]["where"] == "away"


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


def test_coming_home_at_a_steady_speed_gives_the_arrival():
    from atalaya_server.presence import approach

    # 20 km away, then 15 km five minutes later: 1 km a minute, 15 minutes to go.
    track = [(NOW - 600, 20_000.0, 20.0), (NOW - 300, 15_000.0, 20.0)]
    assert approach(track, NOW - 300) == {"trend": "approaching", "eta_minutes": 15, "trip_km": 20.0}
    assert approach(track, NOW) == {"trend": "approaching", "eta_minutes": 10, "trip_km": 20.0}  # five minutes on


def test_a_wandering_fix_is_not_a_trip():
    from atalaya_server.presence import approach

    assert approach([(NOW - 600, 3_000.0, 150.0), (NOW, 2_850.0, 120.0)], NOW)["trend"] == "still"
    assert approach([(NOW - 600, 3_000.0, 20.0), (NOW, 6_000.0, 20.0)], NOW)["trend"] == "leaving"
    assert approach([(NOW - 120, 40_000.0, 20.0), (NOW, 2_000.0, 20.0)], NOW)["trend"] is None  # 300 m/s: a bad fix
    assert approach([(NOW - 3000, 20_000.0, 20.0), (NOW - 2400, 15_000.0, 20.0)], NOW)["trend"] is None  # too old
    assert approach([(NOW, 15_000.0, 20.0)], NOW)["trend"] is None  # one fix tells nothing


def test_the_newest_movement_decides_not_the_first_fix_of_the_day():
    from atalaya_server.presence import approach

    # At work all morning (40 km), then on the motorway: the speed is the motorway's.
    track = [
        (NOW - 5000, 40_000.0, 20.0),
        (NOW - 900, 40_000.0, 20.0),
        (NOW - 300, 31_000.0, 20.0),
        (NOW, 26_500.0, 20.0),
    ]
    assert approach(track, NOW) == {"trend": "approaching", "eta_minutes": 30, "trip_km": 40.0}  # 54 km/h, 26.5 km


def test_presence_follows_the_app_fixes_and_says_when_somebody_arrives():
    data = {**states(wifi="not_home", fix_age=0, fix_lat=40.6000), **ZONES}  # ~20 km north
    data["device_tracker.app"]["a"]["gps_accuracy"] = 20
    presence = Presence(lambda: data, dict, dict, set, lambda _m: None)
    presence.refresh(NOW)
    assert presence.current["people"]["person.aitor"]["trend"] is None
    data["device_tracker.app"]["a"]["latitude"] = 40.5550  # ~15 km, five minutes later
    data["device_tracker.app"]["lu"] = stamp(-300)
    presence.refresh(NOW + 300)
    reading = presence.current["people"]["person.aitor"]
    assert reading["trend"] == "approaching" and reading["eta_minutes"] == pytest.approx(16, abs=1)
    assert presence.changed.is_set()


def test_a_guessed_browser_location_is_ignored():
    presence = Presence(lambda: states(wifi="not_home"), dict, dict, set, lambda _m: None)
    assert not presence.report_location("person.aitor", 41.3874, 2.1686, 4_000.0, now=NOW)  # by IP: a city centre
    assert presence.browser_fixes == {}


def test_home_assistant_is_told_who_is_home_and_who_is_coming():
    from atalaya_server.export import entities

    presence = {
        "people": {
            "person.aitor": {
                "where": "away",
                "km": 15.0,
                "trend": "approaching",
                "eta_minutes": 16,
                "trip_km": 40.0,
                "via": "gps",
                "fix_minutes": 0,
            },
            "person.ana": {
                "where": "home",
                "km": None,
                "trend": None,
                "eta_minutes": None,
                "via": "wifi",
                "fix_minutes": None,
            },
        }
    }
    data = {"person.aitor": {"a": {"friendly_name": "Aitor"}}, "person.ana": {"a": {"friendly_name": "Ana"}}}
    found = entities(presence, data)
    assert found["binary_sensor.atalaya_alguien_en_casa"][0] == "on"
    assert found["binary_sensor.atalaya_alguien_en_casa"][1]["personas"] == ["Ana"]
    assert found["sensor.atalaya_llegada"][0] == "16" and found["sensor.atalaya_llegada"][1]["persona"] == "Aitor"
    assert found["sensor.atalaya_distancia_aitor"][0] == "15.0"
    assert found["sensor.atalaya_distancia_aitor"][1]["tendencia"] == "acercandose"
    assert found["sensor.atalaya_distancia_ana"][0] == "0"
    presence["people"]["person.aitor"].update(trend="leaving", eta_minutes=None)
    assert entities(presence, data)["sensor.atalaya_llegada"][0] == "unknown"


async def test_the_exporter_writes_only_what_changed():
    import asyncio

    from atalaya_server.export import Exporter

    written: list[str] = []

    async def write(entity_id, state, attributes):
        written.append(entity_id)

    current = {"people": {"person.ana": {"where": "home"}}}
    exporter = Exporter(lambda: current, dict, write, asyncio.Event())
    assert len(await exporter.once()) == 3
    assert await exporter.once() == []
    current["people"]["person.ana"] = {"where": "away", "km": 2.0}
    assert set(await exporter.once()) == {"binary_sensor.atalaya_alguien_en_casa", "sensor.atalaya_distancia_ana"}
    assert len(await exporter.once(everything=True)) == 3


def test_a_short_trip_counts_only_in_the_last_kilometre():
    from atalaya_server.export import is_coming

    errand = {"eta_minutes": 4, "km": 1.8, "trip_km": 2.6}  # back from the shops, 2 km away
    assert not is_coming(errand)
    assert is_coming({**errand, "km": 0.9})  # the last kilometre
    assert is_coming({"eta_minutes": 25, "km": 22.0, "trip_km": 41.0})  # from Barcelona: from the start
    assert not is_coming({"eta_minutes": None, "km": 0.5, "trip_km": 0.6})  # not on the way
    across_town = {"eta_minutes": 20, "km": 5.5, "trip_km": 7.0}  # from the other end of the city
    assert not is_coming(across_town)
    assert is_coming({**across_town, "km": 1.0})


async def test_the_exporter_writes_everything_as_soon_as_it_starts():
    import asyncio

    from atalaya_server.export import Exporter

    written: list[str] = []

    async def write(entity_id, state, attributes):
        written.append(entity_id)

    exporter = Exporter(lambda: {"people": {"person.ana": {"where": "home"}}}, dict, write, asyncio.Event())
    task = asyncio.create_task(exporter.run())
    await asyncio.sleep(0.05)
    task.cancel()
    assert len(written) == 3  # without waiting for any change


async def test_nothing_is_written_before_the_first_real_reading():
    """At the start Atalaya knows nobody yet: a moment's «off» would turn the house off («Casa · salir»)."""
    import asyncio

    from atalaya_server.export import Exporter

    written: list[tuple[str, str]] = []

    async def write(entity_id, state, attributes):
        written.append((entity_id, state))

    current = {"people": {}, "household": None}
    ready = [False]
    changed = asyncio.Event()
    exporter = Exporter(lambda: current, dict, write, changed, ready=lambda: ready[0])
    task = asyncio.create_task(exporter.run())
    await asyncio.sleep(0.05)
    assert written == []
    current = {"people": {"person.ana": {"where": "home"}}, "household": {"total": 1}}
    ready[0] = True
    changed.set()
    await asyncio.sleep(0.05)
    task.cancel()
    assert ("binary_sensor.atalaya_alguien_en_casa", "on") in written
    assert ("binary_sensor.atalaya_alguien_en_casa", "off") not in written


async def test_presence_is_ready_only_once_home_assistant_states_are_read():
    import asyncio

    from atalaya_server import presence as presence_module

    data: dict = {}
    sweep = presence_module.Sweep()
    sweep.available = False
    presence = Presence(lambda: data, dict, dict, set, lambda _m: None, sweep=sweep)
    original = presence_module.STATES_WAIT
    presence_module.STATES_WAIT = 0.01
    try:
        task = asyncio.create_task(presence.run())
        await asyncio.sleep(0.05)
        assert not presence.ready
        data["person.ana"] = {"s": "home", "a": {}}
        await asyncio.sleep(0.05)
        task.cancel()
    finally:
        presence_module.STATES_WAIT = original
    assert presence.ready and presence.changed.is_set()


def test_a_new_snapshot_of_the_house_is_told_to_home_assistant():
    hub = DemoHub()
    hub.presence.changed.clear()
    hub.broadcast_snapshot()
    assert hub.presence.changed.is_set()


def test_the_soonest_arrival_of_a_plan_counts_the_wait():
    from atalaya_server.routing import soonest_arrival, walking_minutes

    plan = {
        "itineraries": [{"endTime": "2026-12-01T11:27:00Z"}, {"endTime": "2026-12-01T11:24:00Z"}],
        "direct": [{"endTime": "bad"}],
    }
    assert soonest_arrival(plan) == datetime(2026, 12, 1, 11, 24, tzinfo=UTC).timestamp()
    assert soonest_arrival({"itineraries": []}) is None
    assert walking_minutes(1_000) == 16  # 1.3 km of streets at 5 km/h


class FakeRouter:
    def __init__(self, minutes):
        self.minutes, self.asked = minutes, []

    def ready(self, now=None):
        return True

    async def minutes_home(self, origin, home):
        self.asked.append((round(origin["latitude"], 4), round(origin["longitude"], 4)))
        return self.minutes


async def test_on_the_metro_the_journey_home_beats_the_speed():
    # Two fixes 6 minutes apart that close only 1 km: by speed, 20 minutes for 6 km.
    data = {**states(wifi="not_home", fix_age=0, fix_lat=40.4708), **ZONES}  # ~6 km north
    data["device_tracker.app"]["a"]["gps_accuracy"] = 20
    presence = Presence(lambda: data, dict, dict, set, lambda _m: None)
    presence.router = FakeRouter(12)
    presence.refresh(NOW)
    data["device_tracker.app"]["a"]["latitude"] = 40.4618  # ~5 km
    data["device_tracker.app"]["lu"] = stamp(-360)
    presence.refresh(NOW + 360)
    by_speed = presence.current["people"]["person.aitor"]["eta_minutes"]
    assert presence.current["people"]["person.aitor"]["trend"] == "approaching" and by_speed >= 25

    assert await presence.route_once(NOW + 360) == ["person.aitor"]
    assert presence.current["people"]["person.aitor"]["eta_minutes"] == 12  # the metro's
    assert await presence.route_once(NOW + 400) == []  # same place, a minute later: not asked again
    presence.refresh(NOW + 360 + 11 * 60)  # too old to trust: back to the speed or walking
    assert presence.current["people"]["person.aitor"]["eta_minutes"] != 1


async def test_without_a_router_nothing_is_asked():
    presence = Presence(lambda: states(), dict, dict, set, lambda _m: None)
    assert await presence.route_once(NOW) == []


@pytest.mark.parametrize(
    "attrs",
    [
        {"ip": "100.100.40.2"},
        {"ip_address": "fd7a:115c:a1e0::3"},
        {"ip": "::ffff:100.110.0.4"},
        {"host_name": "MacBookPro"},
        {"friendly_name": "Aitor-PC"},
    ],
)
def test_remote_and_computer_trackers_do_not_locate_a_person(attrs):
    data = states(fix_age=90)
    data["device_tracker.iphone"]["a"].update(attrs)
    data["person.aitor"]["a"]["source"] = "device_tracker.iphone"
    presence = Presence(lambda: data, dict, dict, set, lambda _: None)
    reading = presence.compute(NOW)
    assert reading["people"]["person.aitor"]["where"] == "away"
    assert reading["household"]["total"] == 0
    # When the GPS expires, don't fall back to the same virtual tracker's HA home state.
    assert presence.compute(NOW + 1800)["people"]["person.aitor"]["where"] == "unknown"


def test_tailnet_platform_does_not_count_as_a_visitor_or_hide_a_real_arrival():
    data = states(wifi="not_home")
    data["person.aitor"]["s"] = "not_home"
    data["device_tracker.extra"] = {"s": "home", "a": {"source_type": "router", "mac": "ea:00:00:00:00:01"}}
    presence = Presence(
        lambda: data,
        lambda: {"100.100.1.1": "person.aitor"},
        dict,
        set,
        lambda _: None,
        platform=lambda t: "tailscale" if t == "device_tracker.extra" else "asuswrt",
    )
    assert presence.compute(NOW)["household"]["total"] == 0
    data["device_tracker.iphone"]["s"] = "home"
    assert presence.compute(NOW)["people"]["person.aitor"]["where"] == "home"


def test_a_distant_phone_cannot_arrive_via_a_pc_or_a_stale_router():
    data = states(fix_age=30 * 60, fix_lat=44.0)
    data["device_tracker.app"]["a"].update(gps_accuracy=28, ip="100.100.1.2")
    browser = {"latitude": 40.4168, "longitude": -3.7038, "accuracy": 35, "at": NOW}
    for wifi in ("home", "not_home"):
        data["device_tracker.iphone"]["s"] = wifi
        reading = read_person("person.aitor", data, set(), set(), NOW, browser)
        assert reading["where"] == "away" and reading["km"] > 390
        assert reading["via"] == "gps" and reading["fix_minutes"] == 30
    data["device_tracker.iphone"]["s"] = "home"
    assert read_person("person.aitor", data, set(), set(), NOW + 3600)["where"] == "home"
    data["device_tracker.app"]["a"]["latitude"] = 40.420
    assert read_person("person.aitor", data, set(), set(), NOW)["via"] == "wifi"


def test_a_browser_ip_estimate_cannot_put_someone_home():
    data = states(wifi="not_home", fix_age=60)
    browser = {"latitude": 40.4168, "longitude": -3.7038, "accuracy": 1200, "at": NOW}
    assert read_person("person.aitor", data, set(), set(), NOW, browser)["where"] == "away"
    browser["accuracy"] = 12
    assert read_person("person.aitor", data, set(), set(), NOW, browser)["where"] == "home"


def test_neighbour_on_vpn_with_overlapping_lan_address_is_ignored():
    assert not parse_reachable(
        "192.168.1.7 dev tailscale0 lladdr ea:ea:f5:00:75:da REACHABLE", [ipaddress.IPv4Network("192.168.1.0/24")]
    )
