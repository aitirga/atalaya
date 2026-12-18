"""HAHub against a stand-in Home Assistant that speaks the same WebSocket protocol."""

import asyncio
import contextlib
import time

import pytest
from aiohttp import web
from atalaya_server.ha import HAHub
from atalaya_server.hub import HubError, buckets_for

AREAS = [{"area_id": "salon", "name": "Salón", "floor_id": "casa"}]
FLOORS = [{"floor_id": "casa", "name": "Casa", "level": 0}]
DEVICES = [{"id": "dev1", "area_id": "salon", "name": "Lámpara", "name_by_user": None, "config_entries": ["e1"]}]
ENTITIES = [
    dict(
        entity_id="sensor.renamed", platform="mobile_app", config_entry_id="mobile", unique_id="prefix_health_body_mass"
    ),
    {
        "entity_id": "light.sofa",
        "area_id": None,
        "device_id": "dev1",
        "name": None,
        "original_name": "Sofá",
        "hidden_by": None,
        "disabled_by": None,
        "entity_category": None,
        "platform": "lifx",
        "config_entry_id": "e1",
    },
    {
        "entity_id": "sensor.rssi",
        "area_id": None,
        "device_id": "dev1",
        "name": None,
        "original_name": "RSSI",
        "hidden_by": "user",
        "disabled_by": None,
        "entity_category": "diagnostic",
        "platform": "lifx",
        "config_entry_id": "e1",
    },
    {
        "entity_id": "light.gone",
        "area_id": None,
        "device_id": None,
        "name": None,
        "original_name": "Gone",
        "hidden_by": None,
        "disabled_by": "user",
        "entity_category": None,
        "platform": "lifx",
        "config_entry_id": "e1",
    },
]
STATES = [
    {"entity_id": "sensor.renamed", "state": "70", "attributes": {}, "last_changed": "t0"},
    {
        "entity_id": "light.sofa",
        "state": "on",
        "attributes": {"friendly_name": "Sofá", "effect_list": ["a"] * 50},
        "last_changed": "t0",
    },
    {"entity_id": "weather.casa", "state": "sunny", "attributes": {"temperature": 12}, "last_changed": "t0"},
    {"entity_id": "person.ana", "state": "home", "attributes": {"user_id": "u-ana"}, "last_changed": "t0"},
    {"entity_id": "person.leo", "state": "not_home", "attributes": {"user_id": "u-leo"}, "last_changed": "t0"},
    {"entity_id": "person.guest", "state": "home", "attributes": {"user_id": None}, "last_changed": "t0"},
]
USERS = [
    {"id": "u-ana", "name": "Ana", "is_owner": True},
    {"id": "u-leo", "name": "Leo", "is_owner": False},
    {"id": "u-system", "name": "Supervisor", "is_owner": False, "system_generated": True},
]


class FakeHA:
    def __init__(self):
        self.calls = []
        self.subscriptions = {}
        self.socket = None

    async def handler(self, request):
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.socket = ws
        await ws.send_json({"type": "auth_required"})
        auth = await ws.receive_json()
        if auth.get("access_token") != "good":
            await ws.send_json({"type": "auth_invalid", "message": "Invalid access token"})
            return ws
        await ws.send_json({"type": "auth_ok"})
        async for message in ws:
            data = message.json()
            await ws.send_json({"id": data["id"], "type": "result", **self.answer(data)})
            if data["type"] == "persistent_notification/subscribe":
                current = {"n1": {"notification_id": "n1", "title": "Hola", "message": "**Ojo**", "created_at": "t1"}}
                await ws.send_json(
                    {"id": data["id"], "type": "event", "event": {"type": "current", "notifications": current}}
                )
            if data["type"] == "weather/subscribe_forecast":
                forecast = [
                    {"datetime": "2026-12-01T11:00:00+00:00", "condition": "sunny", "temperature": 15, "templow": 6}
                ]
                await ws.send_json(
                    {"id": data["id"], "type": "event", "event": {"type": "forecast", "forecast": forecast}}
                )
        return ws

    def answer(self, data):
        kind = data["type"]
        now = time.time()
        results = {
            "get_config": {
                "location_name": "Casa",
                "version": "2026.11.3",
                "time_zone": "Europe/Madrid",
                "language": "es",
                "unit_system": {"temperature": "°C"},
                "internal_url": "http://192.168.1.10:8123/",
                "latitude": 41.40321,
                "longitude": 2.18677,
                "external_url": None,
            },
            "config/area_registry/list": AREAS,
            "config/floor_registry/list": FLOORS,
            "config/device_registry/list": DEVICES,
            "config/entity_registry/list": ENTITIES,
            "get_states": STATES,
            "config/auth/list": USERS,
            "config_entries/get": [
                {"entry_id": "e1", "domain": "lifx", "title": "Sofá", "state": "loaded", "disabled_by": None},
                {"entry_id": "e2", "domain": "tado", "title": "Casa", "state": "not_loaded", "disabled_by": "user"},
            ],
            "config_entries/flow/progress": [
                {"handler": "cast", "context": {"source": "zeroconf", "title_placeholders": {"name": "Tele"}}},
                {"handler": "lifx", "context": {"source": "user"}},
            ],
            "manifest/list": [{"domain": "lifx", "name": "LIFX", "iot_class": "local_polling", "is_built_in": True}],
            "history/history_during_period": {
                "sensor.t": [
                    {"s": "20.0", "lu": now - 7000},
                    {"s": "unavailable", "lu": now - 5300},  # off slot boundaries, so timing cannot matter
                    {"s": "22.0", "lu": now - 60},
                ],
                "climate.c": [
                    {"s": "heat", "a": {"current_temperature": 19.5}, "lu": now - 7200},
                    {"s": "heat", "a": {"current_temperature": 20.5}, "lu": now - 600},
                ],
            },
        }
        if kind in ("subscribe_events", "weather/subscribe_forecast", "persistent_notification/subscribe"):
            self.subscriptions[data.get("event_type", kind)] = data["id"]
            return {"success": True, "result": None}
        if kind == "call_service":
            self.calls.append(data)
            if data["service"] == "explode":
                return {"success": False, "error": {"code": "home_assistant_error", "message": "boom"}}
            return {"success": True, "result": {"context": {}}}
        if kind in ("config/entity_registry/update", "person/create"):
            self.calls.append(data)
            return {"success": True, "result": {"id": "p1", "name": data.get("name")}}
        if kind in results:
            return {"success": True, "result": results[kind]}
        return {"success": False, "error": {"code": "unknown_command", "message": "Unknown command."}}

    async def push_state(self, entity_id, new_state):
        await self.socket.send_json(
            {
                "id": self.subscriptions["state_changed"],
                "type": "event",
                "event": {"event_type": "state_changed", "data": {"entity_id": entity_id, "new_state": new_state}},
            }
        )


async def eventually(check, timeout=2.0):
    deadline = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < deadline, "condition not met in time"
        await asyncio.sleep(0.01)


@pytest.fixture
async def connected(aiohttp_server):
    fake = FakeHA()
    app = web.Application()
    app.router.add_get("/api/websocket", fake.handler)
    server = await aiohttp_server(app)
    hub = HAHub(f"ws://127.0.0.1:{server.port}/api/websocket", "good", "direct")
    task = asyncio.create_task(hub.run())
    await eventually(lambda: hub.connected)
    yield hub, fake
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


async def test_loads_the_home(connected):
    hub, _ = connected
    assert hub.home == {
        "name": "Casa",
        "version": "2026.11.3",
        "time_zone": "Europe/Madrid",
        "language": "es",
        "temperature_unit": "°C",
        "url": "http://192.168.1.10:8123",
        "sun_at": {"latitude": 41.4, "longitude": 2.2},  # the town, not the house
    }
    assert hub.areas == [{"id": "salon", "name": "Salón", "floor": "casa"}]
    assert hub.floors == [{"id": "casa", "name": "Casa", "level": 0}]
    # The light takes its area and name from its device; disabled entities are left out.
    assert hub.entities["light.sofa"] == {
        "area": "salon",
        "name": "Sofá",
        "device": "Lámpara",
        "model": None,
        "hidden": False,
        "category": None,
        "platform": "lifx",
        "entry": "e1",
    }
    assert hub.entities["sensor.rssi"]["hidden"] is True
    assert "light.gone" not in hub.entities
    assert hub.states["light.sofa"] == {"s": "on", "a": {"friendly_name": "Sofá"}, "lc": "t0"}


async def test_health_changes_are_private(connected):
    hub, fake = connected
    key = "sensor.renamed"
    assert hub.health_sensors[key] == ("mobile", "body_mass")
    assert hub.health_states[key]["s"] == "70"
    assert key not in hub.snapshot()["states"] and key not in hub.entities
    queue = hub.attach()
    await fake.push_state(key, {"entity_id": key, "state": "71", "attributes": {}, "last_changed": "t1"})
    await fake.push_state("light.sofa", None)
    assert (await asyncio.wait_for(queue.get(), 2))["changed"] == {"light.sofa": None}
    assert hub.health_states[key]["s"] == "71"


async def test_the_owner_of_home_assistant_sees_everyone(connected):
    hub, _ = connected
    assert hub.sees_everyone == {"person.ana"}


async def test_state_changes_reach_the_browsers(connected):
    hub, fake = connected
    queue = hub.attach()
    await fake.push_state(
        "light.sofa", {"entity_id": "light.sofa", "state": "off", "attributes": {}, "last_changed": "t1"}
    )
    message = await asyncio.wait_for(queue.get(), 2)
    assert message == {"type": "states", "changed": {"light.sofa": {"s": "off", "a": {}, "lc": "t1"}}}
    await fake.push_state("light.sofa", None)
    assert (await asyncio.wait_for(queue.get(), 2))["changed"] == {"light.sofa": None}
    assert "light.sofa" not in hub.states


async def test_service_calls_are_forwarded_and_errors_surface(connected):
    hub, fake = connected
    await hub.call_service("light", "turn_on", {"entity_id": ["light.sofa"]}, {"brightness_pct": 40})
    sent = fake.calls[-1]
    assert (sent["domain"], sent["service"], sent["target"], sent["service_data"]) == (
        "light",
        "turn_on",
        {"entity_id": ["light.sofa"]},
        {"brightness_pct": 40},
    )
    with pytest.raises(HubError, match="boom"):
        await hub.call_service("light", "explode", {"entity_id": ["light.sofa"]}, {})


async def test_people_are_renamed_through_their_entity_and_added_without_an_account(connected):
    hub, fake = connected
    await hub.rename_person("person.ana", "Anita")
    await hub.rename_person("person.ana", None)
    assert [(c["type"], c["entity_id"], c["name"]) for c in fake.calls] == [
        ("config/entity_registry/update", "person.ana", "Anita"),
        ("config/entity_registry/update", "person.ana", None),
    ]
    adding = asyncio.create_task(hub.add_person("Mari"))
    await eventually(lambda: any(c["type"] == "person/create" for c in fake.calls))
    state = {"entity_id": "person.mari", "state": "unknown", "attributes": {"id": "p1", "friendly_name": "Mari"}}
    await fake.push_state("person.mari", {**state, "last_changed": "t1"})
    assert await asyncio.wait_for(adding, 3) == "person.mari"
    assert fake.calls[-1]["name"] == "Mari"


async def test_history_skips_non_numeric_states(connected):
    hub, _ = connected
    series = (await hub.history(["sensor.t"], time.time() - 86400, time.time()))["sensor.t"]
    assert all(20.0 <= value <= 22.0 for _, value in series)  # a slot where it changed holds a weighted mix
    assert series[0][1] == 20.0 and series[-1][1] == 22.0
    assert abs(series[-1][0] - time.time()) < 5  # the line reaches now
    half = 24 * 3600 / buckets_for(24) / 2
    unavailable = [when for when, _ in series if time.time() - 5300 <= when - half and when + half <= time.time() - 60]
    assert unavailable == [], "no values for a slot the sensor spent unavailable"
    assert await hub.history(["sensor.t"], time.time() - 86400, time.time()) == {
        "sensor.t": series
    }  # served from the cache


async def test_climate_history_follows_the_room_temperature(connected):
    hub, _ = connected
    series = (await hub.history(["climate.c"], time.time() - 86400, time.time()))["climate.c"]
    assert series[0][1] == 19.5 and series[-1][1] == 20.5
    assert all(19.5 <= value <= 20.5 for _, value in series)


async def test_notifications_are_followed_and_dismissed(connected):
    hub, fake = connected
    await eventually(lambda: "n1" in hub.notifications)
    assert hub.notifications["n1"] == {"id": "n1", "title": "Hola", "message": "**Ojo**", "created": "t1"}
    queue = hub.attach()
    await fake.socket.send_json(
        {
            "id": fake.subscriptions["persistent_notification/subscribe"],
            "type": "event",
            "event": {"type": "removed", "notifications": {"n1": {"notification_id": "n1"}}},
        }
    )
    assert (await asyncio.wait_for(queue.get(), 2)) == {"type": "notifications", "notifications": []}
    await hub.dismiss("n1")
    sent = fake.calls[-1]
    assert (sent["domain"], sent["service"], sent["service_data"]) == (
        "persistent_notification",
        "dismiss",
        {"notification_id": "n1"},
    )


async def test_integrations_are_described_and_counted(connected):
    hub, _ = connected
    result = await hub.integrations()
    lifx, tado = result["installed"]
    assert (lifx["name"], lifx["iot_class"], lifx["devices"], lifx["entities"], lifx["disabled"]) == (
        "LIFX",
        "local_polling",
        1,
        3,
        False,
    )
    assert (tado["name"], tado["disabled"], tado["state"]) == ("tado", True, "not_loaded")
    assert [(d["domain"], d["title"]) for d in result["discovered"]] == [("cast", "Tele")]


async def test_daily_forecast_is_kept(connected):
    hub, _ = connected
    await eventually(lambda: hub.weather and hub.weather["daily"])
    assert hub.weather == {
        "entity_id": "weather.casa",
        "daily": [
            {"datetime": "2026-12-01T11:00:00+00:00", "condition": "sunny", "high": 15, "low": 6, "precipitation": None}
        ],
    }


async def test_a_bad_token_never_connects(aiohttp_server):
    fake = FakeHA()
    app = web.Application()
    app.router.add_get("/api/websocket", fake.handler)
    server = await aiohttp_server(app)
    hub = HAHub(f"ws://127.0.0.1:{server.port}/api/websocket", "bad", "direct")
    task = asyncio.create_task(hub.run())
    await asyncio.sleep(0.2)
    assert hub.connected is False and hub.states == {}
    task.cancel()
    with contextlib.suppress(asyncio.CancelledError):
        await task


@pytest.mark.parametrize("failure", ["reset", "timeout", "cancel"])
async def test_interrupted_subscription_releases_pending_work(monkeypatch, failure):
    started = asyncio.Event()

    class Socket:
        closed = False

        async def send_json(self, message):
            started.set()
            if failure == "reset":
                raise ConnectionResetError
            if failure == "timeout":
                await asyncio.Event().wait()

    hub = HAHub("ws://localhost", "good", "direct")
    hub._ws = Socket()
    monkeypatch.setattr("atalaya_server.ha.COMMAND_TIMEOUT", 0.1)
    task = asyncio.create_task(hub._subscribe(lambda event: None, "subscribe_events"))
    async with asyncio.timeout(2):
        await started.wait()
        if failure == "cancel":
            task.cancel()
            with pytest.raises(asyncio.CancelledError):
                await task
        else:
            with pytest.raises(HubError, match="timed out" if failure == "timeout" else "not connected"):
                await task
    assert not hub._results and not hub._handlers


async def test_webos_output_addresses_one_tv(monkeypatch):
    from unittest.mock import AsyncMock

    hub = HAHub("ws://test", "", "test")
    command = AsyncMock()
    monkeypatch.setattr(hub, "_command", command)
    await hub.call_service(
        "webostv", "select_sound_output", {"entity_id": ["media_player.lg"]}, {"sound_output": "tv_speaker"}
    )
    command.assert_awaited_once_with(
        "call_service",
        domain="webostv",
        service="select_sound_output",
        service_data={"entity_id": "media_player.lg", "sound_output": "tv_speaker"},
    )
