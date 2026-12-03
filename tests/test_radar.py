import asyncio
import json

import pytest
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.radar import (
    EMPTY_MASK,
    PAUSE_SECONDS,
    RADARS,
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
    assert json.loads((tmp_path / "zones.json").read_text()) == {"names": {IEEE: {"1": "Sofá"}}}
    # An empty mask removes the zone, and its name.
    await radars.handle({"action": "zone", "radar": IEEE, "zone": 1, "mask": EMPTY_MASK})
    assert published[-1] == ("zigbee2mqtt/presencia_salon/set", {"native_zone_remove": 1})
    assert radars.names[IEEE] == {}
    await radars.handle({"action": "mask", "radar": IEEE, "kind": "interference", "mask": mask})
    assert published[-1] == ("zigbee2mqtt/presencia_salon/set", {"interference_mask_hex": mask})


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
