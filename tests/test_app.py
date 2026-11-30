from pathlib import Path

import pytest
from atalaya_server.app import create_app
from atalaya_server.demo import DemoHub
from atalaya_server.hub import downsample, slim_state

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"


@pytest.fixture
async def client(aiohttp_client):
    return await aiohttp_client(create_app(DemoHub(), static_dir=WEB, require_same_origin=False))


async def request(ws, **message):
    await ws.send_json(message)
    while True:
        answer = await ws.receive_json(timeout=2)
        if answer["type"] == "result":
            return answer


async def test_serves_the_page_with_security_headers(client):
    response = await client.get("/")
    assert response.status == 200
    assert "frame-ancestors 'self'" in response.headers["Content-Security-Policy"]
    assert (await client.get("/static/js/main.js")).status == 200
    assert (await client.get("/static/../../pyproject.toml")).status in (403, 404)


async def test_snapshot_then_a_light_change_is_pushed(client):
    ws = await client.ws_connect("/api/ws")
    snapshot = await ws.receive_json()
    assert snapshot["type"] == "snapshot" and snapshot["mode"] == "demo"
    assert snapshot["states"]["light.salon_lectura"]["s"] == "off"

    answer = await request(
        ws,
        id=1,
        type="call",
        domain="light",
        service="turn_on",
        target={"entity_id": "light.salon_lectura"},
        data={"brightness_pct": 50},
    )
    assert answer == {"type": "result", "id": 1, "ok": True, "data": None}
    pushed = await ws.receive_json(timeout=2)
    assert pushed["type"] == "states"
    assert pushed["changed"]["light.salon_lectura"]["s"] == "on"
    assert pushed["changed"]["light.salon_lectura"]["a"]["brightness"] == 128


async def test_an_area_call_reaches_every_light_in_the_room(client):
    ws = await client.ws_connect("/api/ws")
    await ws.receive_json()
    await request(ws, id=1, type="call", domain="light", service="turn_off", target={"area_id": "salon"})
    pushed = await ws.receive_json(timeout=2)
    salon = {e: s["s"] for e, s in pushed["changed"].items() if e.startswith("light.salon_")}
    assert len(salon) == 4 and set(salon.values()) == {"off"}


async def test_refused_and_malformed_requests_get_an_error(client):
    ws = await client.ws_connect("/api/ws")
    await ws.receive_json()
    refused = await request(
        ws, id=7, type="call", domain="homeassistant", service="restart", target={"entity_id": "light.x"}
    )
    assert refused["ok"] is False and refused["id"] == 7
    assert (await request(ws, id=8, type="nonsense"))["ok"] is False
    await ws.send_str("not json")
    assert (await ws.receive_json(timeout=2))["ok"] is False


async def test_history_and_integrations(client):
    ws = await client.ws_connect("/api/ws")
    await ws.receive_json()
    history = await request(ws, id=1, type="history", entity_ids=["sensor.salon_temperatura"], hours=24)
    assert len(history["data"]["sensor.salon_temperatura"]) == 72
    integrations = await request(ws, id=2, type="integrations")
    assert {"installed", "discovered"} <= set(integrations["data"])


async def test_only_the_trusted_peer_is_served(aiohttp_client):
    client = await aiohttp_client(create_app(DemoHub(), static_dir=WEB, trusted_ip="172.30.32.2"))
    assert (await client.get("/")).status == 403
    assert (await client.get("/api/health")).status == 403


async def test_cross_origin_websockets_are_refused(aiohttp_client):
    client = await aiohttp_client(create_app(DemoHub(), static_dir=WEB))
    with pytest.raises(Exception):  # noqa: B017, PT011 - the handshake fails with 403
        await client.ws_connect("/api/ws", headers={"Origin": "https://evil.example"})
    host = f"{client.host}:{client.port}"
    ws = await client.ws_connect("/api/ws", headers={"Origin": f"http://{host}"})
    assert (await ws.receive_json())["type"] == "snapshot"


def test_slim_state_drops_tokens_and_heavy_attributes():
    slim = slim_state(
        {
            "state": "on",
            "attributes": {"friendly_name": "x", "access_token": "t", "effect_list": [1]},
            "last_changed": "now",
        }
    )
    assert slim == {"s": "on", "a": {"friendly_name": "x"}, "lc": "now"}


def test_downsample_averages_into_buckets():
    points = [(0.0, 10.0), (1.0, 20.0), (99.0, 30.0)]
    assert downsample(points, 0, 100, buckets=2) == [[25, 15.0], [75, 30.0]]
    assert downsample([], 0, 100) == []
