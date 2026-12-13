import asyncio
import json

import pytest
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.radar import (
    EMPTY_MASK,
    PAUSE_SECONDS,
    RADARS,
    RESUBSCRIBE_SECONDS,
    SUBSCRIBE,
    RadarError,
    Radars,
    _demo_mask,
    create,
    mask_cells,
    setup,
)
from test_app import WEB, connect, request

IEEE = "0x54ef44100185cdeb"
DEVICES = [
    {"ieee_address": IEEE, "friendly_name": "presencia_salon", "definition": {"model": "FP400"}, "options": {}},
    {"ieee_address": "0x1", "friendly_name": "enchufe", "definition": {"model": "S60ZBTPF"}},
]


def radars_with(published, broadcasts=None, tmp_path=None, renamed=None):
    async def publish(topic, payload):
        published.append((topic, payload))

    async def rename(entity_id, name):
        renamed.append((entity_id, name))

    entities = {
        "binary_sensor.presencia_salon_occupancy_3": {"device": "presencia_salon", "area": "living_room"},
        "binary_sensor.presencia_salon_occupancy_1": {"device": "presencia_salon", "area": "living_room"},
    }
    radars = Radars(
        publish,
        (broadcasts if broadcasts is not None else []).append,
        path=tmp_path / "zones.json" if tmp_path else None,
        entities=lambda: entities,
        rename_entity=rename if renamed is not None else None,
    )
    radars.feed("zigbee2mqtt/bridge/devices", json.dumps(DEVICES))
    return radars


def test_finds_only_the_fp400_and_reads_its_state():
    broadcasts = []
    radars = radars_with([], broadcasts)
    assert list(radars.radars) == [IEEE]
    mask = _demo_mask(range(2, 4), range(1, 3))
    radars.feed(
        "zigbee2mqtt/presencia_salon",
        json.dumps(
            {
                "occupancy_1": True,
                "human_count": 1,
                "native_zones": [{"zone_id": 1, "mask_hex": mask, "enabled": True}],
                "zone_id_3": 1,
                "occupancy_3": True,
                "targets": [{"id": 4, "x": -120, "y": 310, "zone": 1}],
            }
        ),
    )
    radar = radars.describe()[0]
    assert radar["area"] == "living_room" and radar["occupied"] and radar["count"] == 1
    assert radar["targets"] == [{"id": 4, "x": -120, "y": 310, "zone": 1}]
    assert radar["zones"][0] | {"mask": None} == {
        "id": 1,
        "name": "",
        "mask": None,
        "enabled": True,
        "occupied": True,
        "count": None,
        "entity": "binary_sensor.presencia_salon_occupancy_3",
    }
    assert radar["masks"]["edge"] == EMPTY_MASK
    assert broadcasts[-1]["type"] == "radar"
    radars.feed("zigbee2mqtt/enchufe", json.dumps({"power": 3}))  # not a radar: ignored
    radars.feed("zigbee2mqtt/presencia_salon", "not json")


def test_masks_count_cells_most_significant_bit_first():
    assert mask_cells(_demo_mask(range(0, 1), range(0, 1))) == 1
    assert _demo_mask(range(0, 1), range(0, 1)).startswith("8")
    assert _demo_mask(range(15, 16), range(19, 20)).endswith("1")


async def test_zones_are_written_to_the_sensor_and_named_in_home_assistant(tmp_path):
    published, renamed = [], []
    radars = radars_with(published, tmp_path=tmp_path, renamed=renamed)
    radars.feed("zigbee2mqtt/presencia_salon", json.dumps({"zone_id_3": 1}))
    mask = _demo_mask(range(5, 8), range(3, 6))
    await radars.handle({"action": "zone", "radar": IEEE, "zone": 1, "mask": mask.upper(), "name": "  Sofá  "})
    assert published[-1] == (
        "zigbee2mqtt/presencia_salon/set",
        {"native_zone": {"zone_id": 1, "mask_hex": mask, "enabled": True}},
    )
    assert renamed == [("binary_sensor.presencia_salon_occupancy_3", "Sofá")]
    assert json.loads((tmp_path / "zones.json").read_text())["names"] == {IEEE: {"1": "Sofá"}}
    # An empty mask removes the zone, and its name.
    await radars.handle({"action": "zone", "radar": IEEE, "zone": 1, "mask": EMPTY_MASK})
    assert published[-1] == ("zigbee2mqtt/presencia_salon/set", {"native_zone_remove": 1})
    assert radars.names[IEEE] == {}
    await radars.handle({"action": "mask", "radar": IEEE, "kind": "interference", "mask": mask})
    assert published[-1] == ("zigbee2mqtt/presencia_salon/set", {"interference_mask_hex": mask})


async def test_a_written_zone_shows_until_zigbee2mqtt_lists_one(tmp_path):
    # Zigbee2MQTT cannot read a list of several zones back through an Ember coordinator
    # (Koenkk/zigbee-herdsman#1886): after a change it keeps repeating the list from before.
    broadcasts = []
    radars = radars_with([], broadcasts, tmp_path=tmp_path)
    old, new = _demo_mask(range(5, 8), range(3, 6)), _demo_mask(range(5, 9), range(3, 6))
    other = _demo_mask(range(0, 2), range(0, 2))
    listed = [{"zone_id": 1, "mask_hex": old, "enabled": True}, {"zone_id": 2, "mask_hex": other, "enabled": True}]
    radars.feed("zigbee2mqtt/presencia_salon", json.dumps({"native_zones": listed}))

    def zones(radars=radars):
        return {zone["id"]: zone["mask"] for zone in radars.describe_one(radars.radars[IEEE])["zones"]}

    await radars.handle({"action": "zone", "radar": IEEE, "zone": 1, "mask": new})
    await radars.handle({"action": "remove", "radar": IEEE, "zone": 2})
    assert zones() == {1: new}
    assert broadcasts[-1]["radar"]["zones"][0]["mask"] == new
    # The stale list again, and after a restart of Atalaya: still what was written.
    radars.feed("zigbee2mqtt/presencia_salon", json.dumps({"native_zones": listed, "occupancy_1": True}))
    assert zones() == {1: new}
    again = radars_with([], tmp_path=tmp_path)
    again.feed("zigbee2mqtt/presencia_salon", json.dumps({"native_zones": listed}))
    assert zones(again) == {1: new}
    # A new list, read from the sensor, wins from then on (here zone 2 was not removed after all).
    again.feed("zigbee2mqtt/presencia_salon", json.dumps({"native_zones": [listed[0] | {"mask_hex": new}, listed[1]]}))
    assert zones(again) == {1: new, 2: other}
    assert "written" not in json.loads((tmp_path / "zones.json").read_text())


@pytest.mark.parametrize(
    "bad",
    [
        {"action": "zone", "radar": IEEE, "zone": 9, "mask": EMPTY_MASK},
        {"action": "zone", "radar": IEEE, "zone": True, "mask": EMPTY_MASK},
        {"action": "zone", "radar": IEEE, "zone": 1, "mask": "zz"},
        {"action": "zone", "radar": "0xnope", "zone": 1, "mask": EMPTY_MASK},
        {"action": "mask", "radar": IEEE, "kind": "everything", "mask": EMPTY_MASK},
        {"action": "name", "radar": IEEE, "zone": 1, "name": "x" * 41},
        {"action": "explode", "radar": IEEE},
    ],
)
async def test_refuses_what_the_sensor_would_not_take(bad):
    published = []
    radars = radars_with(published)
    with pytest.raises(RadarError):
        await radars.handle(bad)
    assert published == []


async def test_tracking_is_on_only_while_someone_watches(monkeypatch):
    published = []
    radars = radars_with(published)
    clock = [1000.0]
    monkeypatch.setattr("atalaya_server.radar.time.time", lambda: clock[0])
    monkeypatch.setattr("atalaya_server.radar.SUBSCRIBE_DELAY_SECONDS", 0)
    options = "zigbee2mqtt/bridge/request/device/options"
    task = asyncio.create_task(radars.run())
    await asyncio.sleep(0.01)
    # On start: the state Zigbee2MQTT keeps is asked for (it is not retained), and tracking set off once.
    assert published == [
        ("zigbee2mqtt/presencia_salon/get", {"native_zones": ""}),
        (options, {"id": "presencia_salon", "options": {"tracking": False}}),
    ]
    clock[0] += 10
    radars.watch(IEEE)
    await asyncio.sleep(0.01)
    assert published[-2] == (options, {"id": "presencia_salon", "options": {"tracking": True}})
    # Positions are asked for at once, not at Zigbee2MQTT's next poll a minute later.
    assert published[-1] == ("zigbee2mqtt/presencia_salon/set", SUBSCRIBE)
    # Setting an option makes Zigbee2MQTT publish its device list again, without the options: no new write.
    for _ in range(5):
        radars.feed("zigbee2mqtt/bridge/devices", json.dumps(DEVICES))
        await asyncio.sleep(0.01)
    assert len(published) == 4
    clock[0] += 120
    radars._wake.set()
    await asyncio.sleep(0.01)
    assert published[-1] == (options, {"id": "presencia_salon", "options": {"tracking": False}})
    assert len(published) == 5
    task.cancel()


async def test_the_demo_radar_answers_over_the_socket(aiohttp_client):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB)
    setup(app, create(hub, None))
    client = await aiohttp_client(app)
    ws = await connect(client)
    snapshot = await ws.receive_json()
    assert snapshot["radars"][0]["name"] == "presencia_salon"
    radar_id = snapshot["radars"][0]["id"]
    answer = await request(ws, id=1, type="radar", action="watch", radar=radar_id)
    assert answer["ok"] and answer["data"]["renew"] > 0
    mask = _demo_mask(range(0, 2), range(0, 2))
    answer = await request(ws, id=2, type="radar", action="zone", radar=radar_id, zone=2, mask=mask, name="Puerta")
    assert answer["ok"]
    zones = app[RADARS].describe()[0]["zones"]
    assert [(zone["id"], zone["name"]) for zone in zones] == [(1, "Sofá"), (2, "Puerta")]
    answer = await request(ws, id=3, type="radar", action="zone", radar=radar_id, zone=0, mask=mask)
    assert not answer["ok"]


async def test_a_zigbee2mqtt_drop_while_tracking_pauses_it(monkeypatch):
    published = []
    radars = radars_with(published)
    clock = [1000.0]
    monkeypatch.setattr("atalaya_server.radar.time.time", lambda: clock[0])
    monkeypatch.setattr("atalaya_server.radar.SUBSCRIBE_DELAY_SECONDS", 0)
    options = "zigbee2mqtt/bridge/request/device/options"
    radars.watch(IEEE)
    task = asyncio.create_task(radars.run())
    await asyncio.sleep(0.01)
    assert published[-1] == ("zigbee2mqtt/presencia_salon/set", SUBSCRIBE)
    # The coordinator drops the link: Zigbee2MQTT stops, then comes back with tracking still on.
    radars.feed("zigbee2mqtt/bridge/state", json.dumps({"state": "offline"}))
    assert radars.describe()[0]["paused_until"] == 1000 + PAUSE_SECONDS
    clock[0] += 10
    radars.feed("zigbee2mqtt/bridge/state", json.dumps({"state": "online"}))
    radars.watch(IEEE)  # the page still shows the map
    await asyncio.sleep(0.01)
    assert published[-1] == (options, {"id": "presencia_salon", "options": {"tracking": False}})
    # Once the pause is over, watching turns it on again.
    clock[0] += PAUSE_SECONDS
    radars.watch(IEEE)
    await asyncio.sleep(0.01)
    assert published[-2] == (options, {"id": "presencia_salon", "options": {"tracking": True}})
    task.cancel()


BANDS_IEEE = "0xa4c138206a47ffff"
WITH_BANDS = [
    *DEVICES,
    {"ieee_address": BANDS_IEEE, "friendly_name": "presencia_comedor", "definition": {"model": "SNZB-06P24"}},
]


def bands_radars(published, broadcasts=None, tmp_path=None, echo=True):
    radars = radars_with(published, broadcasts, tmp_path)
    radars.feed("zigbee2mqtt/bridge/devices", json.dumps(WITH_BANDS))
    if echo:
        # Zigbee2MQTT answers each write with the device's state.
        async def publish(topic, payload):
            published.append((topic, payload))
            if topic == "zigbee2mqtt/presencia_comedor/set":
                radars.feed("zigbee2mqtt/presencia_comedor", json.dumps(payload))

        radars.publish = publish
    return radars


def test_a_snzb_06p24_is_a_tab_of_distance_bands_after_the_map(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("atalaya_server.radar.time.time", lambda: clock[0])
    radars = bands_radars([])
    state = {
        "occupancy": True,
        "illuminance": 7,
        "pir_o_to_u_delay": 60,
        "radar_sensitivity": 0,
        **{f"enable_occupancy_zone_{n}": n <= 3 for n in range(1, 8)},
        "enable_occupancy_zone_8": False,
    }
    radars.feed("zigbee2mqtt/presencia_comedor", json.dumps(state))
    clock[0] += 30
    radars.feed("zigbee2mqtt/presencia_comedor", json.dumps({"occupancy": False}))
    clock[0] += 5
    radars.feed("zigbee2mqtt/presencia_comedor", json.dumps({"occupancy": False, "illuminance": 9}))
    salon, comedor = radars.describe()
    assert (salon["kind"], salon["label"]) == ("map", "Salon")
    assert comedor["kind"] == "bands" and comedor["label"] == "Comedor"
    assert comedor["history"] == [[1000.0, True], [1030.0, False]]  # changes only
    assert not comedor["occupied"] and comedor["lux"] == 9 and comedor["delay"] == 60
    assert [(b["from"], b["to"], b["enabled"]) for b in comedor["bands"][:4]] == [
        (0, 100, True),
        (100, 150, True),
        (150, 200, True),
        (200, 250, False),
    ]
    assert len(comedor["bands"]) == 7 and comedor["bands"][-1]["to"] == 400


def test_the_history_keeps_two_hours_and_what_was_before_them(monkeypatch):
    clock = [0.0]
    monkeypatch.setattr("atalaya_server.radar.time.time", lambda: clock[0])
    radars = bands_radars([])
    for minute in range(0, 300, 10):
        clock[0] = minute * 60.0
        radars.feed("zigbee2mqtt/presencia_comedor", json.dumps({"occupancy": minute % 20 == 0}))
    history = radars.describe()[1]["history"]
    assert history[0][0] < clock[0] - 2 * 3600 <= history[1][0]


async def test_bands_settings_learning_and_labels_go_to_the_sensor(tmp_path):
    published, broadcasts = [], []
    radars = bands_radars(published, broadcasts, tmp_path)
    radars.feed("zigbee2mqtt/presencia_comedor", json.dumps({f"enable_occupancy_zone_{n}": True for n in range(1, 8)}))
    await radars.handle({"action": "bands", "radar": BANDS_IEEE, "bands": [2, 1, 3]})
    # Only the bands that change, one message each.
    assert published == [
        ("zigbee2mqtt/presencia_comedor/set", {f"enable_occupancy_zone_{n}": False}) for n in range(4, 8)
    ]
    published.clear()
    await radars.handle({"action": "bands", "radar": BANDS_IEEE, "bands": [5]})
    # Those switched on first: the sensor never watches nothing.
    assert [list(payload.items())[0] for _, payload in published] == [
        ("enable_occupancy_zone_5", True),
        ("enable_occupancy_zone_1", False),
        ("enable_occupancy_zone_2", False),
        ("enable_occupancy_zone_3", False),
    ]
    assert [band["enabled"] for band in radars.describe()[1]["bands"]] == [False] * 4 + [True, False, False]
    await radars.handle({"action": "settings", "radar": BANDS_IEEE, "delay": 30, "sensitivity": -2})
    assert published[-1] == ("zigbee2mqtt/presencia_comedor/set", {"pir_o_to_u_delay": 30, "radar_sensitivity": -2})
    await radars.handle({"action": "learn", "radar": BANDS_IEEE})
    assert published[-1] == ("zigbee2mqtt/presencia_comedor/set", {"spatial_learning": "start_learning"})
    await radars.handle({"action": "learn", "radar": IEEE})
    assert published[-1] == ("zigbee2mqtt/presencia_salon/set", {"spatial_learning": "start"})
    await radars.handle({"action": "label", "radar": IEEE, "label": "  Sala   de estar "})
    assert radars.describe()[0]["label"] == "Sala de estar" and broadcasts[-1]["radar"]["label"] == "Sala de estar"
    assert json.loads((tmp_path / "zones.json").read_text())["labels"] == {IEEE: "Sala de estar"}
    # It survives a restart, and an empty label goes back to the made-up one.
    again = bands_radars([], tmp_path=tmp_path)
    assert again.describe()[0]["label"] == "Sala de estar"
    await again.handle({"action": "label", "radar": IEEE, "label": ""})
    assert again.describe()[0]["label"] == "Salon"


@pytest.mark.parametrize(
    "bad",
    [
        {"action": "bands", "radar": BANDS_IEEE, "bands": []},
        {"action": "bands", "radar": BANDS_IEEE, "bands": [8]},
        {"action": "bands", "radar": BANDS_IEEE, "bands": [True]},
        {"action": "bands", "radar": BANDS_IEEE, "bands": "1,2"},
        {"action": "bands", "radar": IEEE, "bands": [1]},  # the FP400 has no bands
        {"action": "settings", "radar": BANDS_IEEE, "delay": 5},
        {"action": "settings", "radar": BANDS_IEEE, "sensitivity": 7},
        {"action": "settings", "radar": IEEE, "delay": 30},
        {"action": "zone", "radar": BANDS_IEEE, "zone": 1, "mask": EMPTY_MASK},  # nor the SNZB a grid
        {"action": "label", "radar": BANDS_IEEE, "label": "x" * 25},
    ],
)
async def test_refuses_band_requests_the_sensor_would_not_take(bad):
    published = []
    radars = bands_radars(published)
    with pytest.raises(RadarError):
        await radars.handle(bad)
    assert published == []


async def test_bands_sensors_are_asked_only_for_what_has_a_get_and_never_tracked(monkeypatch):
    published = []
    radars = bands_radars(published)
    monkeypatch.setattr("atalaya_server.radar.SUBSCRIBE_DELAY_SECONDS", 0)
    assert radars.watch(BANDS_IEEE)["renew"] > 0
    task = asyncio.create_task(radars.run())
    await asyncio.sleep(0.01)
    task.cancel()
    assert ("zigbee2mqtt/presencia_salon/get", {"native_zones": ""}) in published
    # Never its bands, which have no get: its delay and sensitivity, whose answer carries the whole state.
    assert ("zigbee2mqtt/presencia_comedor/get", {"pir_o_to_u_delay": "", "radar_sensitivity": ""}) in published
    assert all(payload.get("id") != "presencia_comedor" for _, payload in published)


async def test_the_demo_house_has_a_dining_room_sensor(aiohttp_client):
    hub = DemoHub()
    app = create_app(hub, static_dir=WEB)
    setup(app, create(hub, None))
    client = await aiohttp_client(app)
    ws = await connect(client)
    snapshot = await ws.receive_json()
    comedor = snapshot["radars"][1]
    assert (comedor["label"], comedor["kind"], comedor["area"]) == ("Comedor", "bands", "salon")
    answer = await request(ws, id=1, type="radar", action="bands", radar=comedor["id"], bands=[1, 2])
    assert answer["ok"]
    assert [band["enabled"] for band in app[RADARS].describe()[1]["bands"]] == [True, True] + [False] * 5


async def test_a_band_the_sensor_does_not_confirm_is_an_error(monkeypatch):
    monkeypatch.setattr("atalaya_server.radar.CONFIRM_SECONDS", 0.05)
    published = []
    radars = bands_radars(published, echo=False)
    radars.feed("zigbee2mqtt/presencia_comedor", json.dumps({f"enable_occupancy_zone_{n}": True for n in range(1, 8)}))
    with pytest.raises(RadarError):
        await radars.handle({"action": "bands", "radar": BANDS_IEEE, "bands": [1]})
    assert len(published) == 1  # it stops at the first one


async def test_positions_are_asked_for_again_while_someone_watches(monkeypatch):
    published = []
    radars = radars_with(published)
    clock = [1000.0]
    monkeypatch.setattr("atalaya_server.radar.time.time", lambda: clock[0])
    monkeypatch.setattr("atalaya_server.radar.SUBSCRIBE_DELAY_SECONDS", 0)
    subscribe = ("zigbee2mqtt/presencia_salon/set", SUBSCRIBE)
    radars.watch(IEEE)
    task = asyncio.create_task(radars.run())
    await asyncio.sleep(0.01)
    assert published.count(subscribe) == 1
    for _ in range(3):  # the map stays open, renewing its watch: each ask lasts 3 minutes, so it is repeated
        clock[0] += RESUBSCRIBE_SECONDS
        radars.watch(IEEE)
        await asyncio.sleep(0.01)
    assert published.count(subscribe) == 4
    clock[0] += 200  # nobody watches any more: tracking goes off and the asking stops
    radars._wake.set()
    await asyncio.sleep(0.01)
    clock[0] += RESUBSCRIBE_SECONDS
    radars._wake.set()
    await asyncio.sleep(0.01)
    assert published.count(subscribe) == 4
    task.cancel()


def test_positions_zigbee2mqtt_repeats_are_not_shown_as_live(monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr("atalaya_server.radar.time.time", lambda: clock[0])
    radars = radars_with([])
    frozen = [{"id": 1, "x": -11, "y": 448, "zone": 1}]
    radars.feed("zigbee2mqtt/presencia_salon", json.dumps({"occupancy_1": True, "targets": frozen}))
    assert radars.describe()[0]["targets"] == frozen
    # The sensor stopped sending positions; Zigbee2MQTT keeps repeating the last ones with each zone change.
    for seconds in range(10, 70, 10):
        clock[0] = 1000.0 + seconds
        radars.feed("zigbee2mqtt/presencia_salon", json.dumps({"occupancy_3": seconds % 20 == 0, "targets": frozen}))
    assert radars.describe()[0]["targets"] == []
    moved = [{"id": 1, "x": -14, "y": 450, "zone": 1}]
    radars.feed("zigbee2mqtt/presencia_salon", json.dumps({"targets": moved}))
    assert radars.describe()[0]["targets"] == moved
    # While an ask lasts, the same positions are live: someone sitting still.
    radars.radars[IEEE].subscribed_at = clock[0]
    for _ in range(6):
        clock[0] += 10
        radars.feed("zigbee2mqtt/presencia_salon", json.dumps({"targets": moved}))
    assert radars.describe()[0]["targets"] == moved
