"""Who a visitor is recognised as, and whose presence reaches their browser."""

from pathlib import Path

import pytest
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.viewer import (
    Viewer,
    normalize_address,
    normalize_device,
    parse_neighbours,
    person_of,
    read_people_devices,
)

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"

STATES = {
    "person.ana": {"s": "home", "a": {"device_trackers": ["device_tracker.ana_gps", "device_tracker.ana_wifi"]}},
    "person.leo": {"s": "not_home", "a": {"device_trackers": ["device_tracker.leo_wifi"]}},
    "device_tracker.ana_gps": {"s": "home", "a": {"source_type": "gps"}},
    "device_tracker.ana_wifi": {"s": "home", "a": {"ip": "192.168.1.20", "mac": "AA:BB:CC:00:00:01"}},
    "device_tracker.leo_wifi": {"s": "not_home", "a": {"ip": "192.168.1.21", "mac": "aa:bb:cc:00:00:02"}},
    "device_tracker.tv": {"s": "home", "a": {"ip": "192.168.1.30", "mac": "aa:bb:cc:00:00:03"}},
}


@pytest.mark.parametrize(
    ("remote", "address"),
    [
        ("192.168.1.20", "192.168.1.20"),
        ("::ffff:192.168.1.20", "192.168.1.20"),
        ("fe80::1C2B:3aff:fe4d:5e6f%enp1s0", "fe80::1c2b:3aff:fe4d:5e6f"),
        ("[2001:DB8::1]", "2001:db8::1"),
        (None, ""),
    ],
)
def test_addresses_are_written_one_way(remote, address):
    assert normalize_address(remote) == address


def test_a_device_is_a_mac_or_an_ip_address():
    assert normalize_device("AA-BB-CC-00-00-01") == "aa:bb:cc:00:00:01"
    assert normalize_device(" 100.64.0.7 ") == "100.64.0.7"
    assert normalize_device("my-laptop") is None
    assert normalize_device(None) is None


def test_reads_the_people_devices_option():
    devices = read_people_devices(
        [
            {"person": "ana", "device": "100.64.0.7"},
            {"person": "person.leo", "device": "AA:BB:CC:00:00:09"},
            "ana=fd7a:115c:a1e0::7",
            {"person": "ana", "device": "not an address"},
            {"person": "No Such Person!", "device": "100.64.0.8"},
            "",
            7,
        ]
    )
    assert devices == {
        "100.64.0.7": "person.ana",
        "aa:bb:cc:00:00:09": "person.leo",
        "fd7a:115c:a1e0::7": "person.ana",
    }
    assert read_people_devices(None) == {}


def test_reads_the_neighbour_table():
    table = parse_neighbours(
        "192.168.1.20 dev enp1s0 lladdr aa:bb:cc:00:00:01 REACHABLE\n"
        "fe80::1 dev enp1s0 lladdr AA:BB:CC:00:00:02 router STALE\n"
        "192.168.1.99 dev enp1s0  FAILED\n"
        "\n"
    )
    assert table == {"192.168.1.20": "aa:bb:cc:00:00:01", "fe80::1": "aa:bb:cc:00:00:02"}


def test_a_device_belongs_to_the_person_whose_tracker_it_is():
    assert person_of(STATES, {}, ["192.168.1.20"]) == "person.ana"
    assert person_of(STATES, {}, ["fe80::9", "aa:bb:cc:00:00:02"]) == "person.leo"
    assert person_of(STATES, {}, ["192.168.1.30"]) is None  # a tracker that is nobody's
    assert person_of(STATES, {}, [None, ""]) is None
    # The option wins over what the trackers say.
    assert person_of(STATES, {"192.168.1.20": "person.leo"}, ["192.168.1.20"]) == "person.leo"


def test_what_each_visitor_may_see():
    stranger, leo, ana = Viewer(), Viewer(person="person.leo"), Viewer(person="person.ana", everyone=True)
    for viewer in (stranger, leo, ana):
        assert viewer.may_see("light.sofa")
    assert [stranger.may_see(e) for e in ("person.leo", "device_tracker.leo_wifi", "zone.home")] == [False] * 3
    assert leo.may_see("person.leo")
    assert [leo.may_see(e) for e in ("person.ana", "device_tracker.leo_wifi", "zone.home")] == [False] * 3
    assert all(ana.may_see(e) for e in ("person.leo", "device_tracker.leo_wifi", "zone.home"))


async def open_page(aiohttp_client, hub):
    client = await aiohttp_client(create_app(hub, static_dir=WEB))
    ws = await client.ws_connect("/api/ws", headers={"Origin": f"http://{client.host}:{client.port}"})
    return ws, await ws.receive_json()


def people(snapshot):
    return sorted(e for e in snapshot["states"] if e.startswith("person."))


async def test_the_demo_visitor_owns_the_house_and_sees_everyone(aiohttp_client):
    _, snapshot = await open_page(aiohttp_client, DemoHub())
    assert snapshot["viewer"] == {"address": "127.0.0.1", "person": "person.ana", "everyone": True}
    assert people(snapshot) == ["person.ana", "person.leo"]


async def test_a_device_nobody_recognises_sees_no_one(aiohttp_client):
    hub = DemoHub()
    hub.unrecognised_person = None
    ws, snapshot = await open_page(aiohttp_client, hub)
    assert snapshot["viewer"] == {"address": "127.0.0.1", "person": None, "everyone": False}
    assert people(snapshot) == []
    assert "light.salon_sofa" in snapshot["states"]

    hub.set_state("person.leo", {"s": "home", "a": {}, "lc": "now"})
    hub.set_state("light.salon_sofa", {"s": "off", "a": {}, "lc": "now"})
    pushed = await ws.receive_json(timeout=2)
    assert set(pushed["changed"]) == {"light.salon_sofa"}


async def test_everyone_else_sees_only_themselves(aiohttp_client):
    hub = DemoHub()
    hub.people_devices = {"127.0.0.1": "person.leo"}
    ws, snapshot = await open_page(aiohttp_client, hub)
    assert snapshot["viewer"] == {"address": "127.0.0.1", "person": "person.leo", "everyone": False}
    assert people(snapshot) == ["person.leo"]

    # Ana coming home is not his to see; nothing is sent. His own arrival is.
    hub.set_state("person.ana", {"s": "not_home", "a": {}, "lc": "now"})
    hub._flush()
    hub.set_state("person.leo", {"s": "home", "a": {}, "lc": "now"})
    changed: dict = {}
    while "person.leo" not in changed:  # Atalaya's own entities may come in a batch of their own first
        pushed = await ws.receive_json(timeout=2)
        if pushed["type"] == "states":
            changed.update(pushed["changed"])
    assert changed["person.leo"] == {"s": "home", "a": {}, "lc": "now"}
    # Besides, at most his own distance as Atalaya tells Home Assistant (export.py); never Ana's.
    assert set(changed) <= {"person.leo", "sensor.atalaya_distancia_leo"}


def test_what_atalaya_tells_home_assistant_about_people_is_filtered_too():
    leo = Viewer(person="person.leo")
    assert leo.may_see("sensor.atalaya_distancia_leo")
    assert not leo.may_see("sensor.atalaya_distancia_ana")
    assert not leo.may_see("sensor.atalaya_llegada")
    assert not leo.may_see("binary_sensor.atalaya_alguien_en_casa")
    assert not Viewer().may_see("sensor.atalaya_distancia_leo")
    assert Viewer(person="person.ana", everyone=True).may_see("sensor.atalaya_llegada")


async def test_a_visitor_is_recognised_again_when_the_home_is_reloaded(aiohttp_client):
    hub = DemoHub()
    hub.unrecognised_person = None
    ws, snapshot = await open_page(aiohttp_client, hub)
    assert snapshot["viewer"]["person"] is None

    hub.people_devices = {"127.0.0.1": "person.ana"}
    hub.broadcast_snapshot()
    again = await ws.receive_json(timeout=2)
    assert again["type"] == "snapshot" and again["viewer"]["person"] == "person.ana"
    assert people(again) == ["person.ana", "person.leo"]
    assert again["app_version"]


async def test_a_phone_under_a_new_wifi_address_is_still_its_owner():
    # Phones make up their Wi-Fi address; presence.py ties the new one to its owner, and so does the page.
    hub = DemoHub()
    hub.unrecognised_person = None

    async def mac_of(address):
        return "4E:E9:4A:87:9C:17" if address == "192.168.50.77" else None

    hub._neighbours.mac_of = mac_of
    assert (await hub.identify("192.168.50.77")).person is None
    hub.presence.readdressed = {"4e:e9:4a:87:9c:17": "person.leo"}
    assert (await hub.identify("192.168.50.77")).person == "person.leo"
    assert (await hub.identify("192.168.50.78")).person is None


@pytest.mark.parametrize("address", ["100.64.0.10", "fd7a:115c:a1e0::10", "::ffff:100.64.0.10"])
async def test_tailnet_keeps_explicit_identity_without_lan_neighbour_lookup(address, monkeypatch):
    hub = DemoHub()
    hub.unrecognised_person = None

    async def no_lookup(_address):
        pytest.fail("tailnet addresses have no local MAC")

    monkeypatch.setattr(hub._neighbours, "mac_of", no_lookup)
    key = normalize_address(address)
    assert (await hub.identify(key)).person is None
    hub.people_devices[key] = "person.leo"
    viewer = await hub.identify(key)
    assert viewer.person == "person.leo"
    assert viewer.describe()["tailnet"] is True
    assert hub.presence.compute()["people"]["person.leo"]["where"] == "away"
