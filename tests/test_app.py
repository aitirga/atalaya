from pathlib import Path

import pytest
from atalaya_server.__main__ import read_options
from atalaya_server.app import create_app, is_private_name
from atalaya_server.demo import DemoHub
from atalaya_server.hub import downsample, slim_state

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"


@pytest.fixture
async def client(aiohttp_client):
    return await aiohttp_client(create_app(DemoHub(), static_dir=WEB, language="es"))


async def connect(client):
    """Open the socket the way our own page does, from the same origin."""
    return await client.ws_connect("/api/ws", headers={"Origin": f"http://{client.host}:{client.port}"})


async def request(ws, **message):
    await ws.send_json(message)
    while True:
        answer = await ws.receive_json(timeout=2)
        if answer["type"] == "result":
            return answer


async def test_serves_the_page_with_security_headers(client):
    response = await client.get("/")
    assert response.status == 200
    assert "frame-ancestors 'none'" in response.headers["Content-Security-Policy"]
    assert (await client.get("/static/js/main.js")).status == 200
    manifest = await client.get("/static/manifest.json")
    assert manifest.status == 200
    for icon in [icon["src"] for icon in (await manifest.json())["icons"]] + ["icons/touch-180.png"]:
        assert (await client.get(f"/static/{icon}")).status == 200, icon
    assert (await client.get("/static/../../pyproject.toml")).status in (403, 404)


async def test_snapshot_then_a_light_change_is_pushed(client):
    ws = await connect(client)
    snapshot = await ws.receive_json()
    assert snapshot["type"] == "snapshot" and snapshot["mode"] == "demo"
    assert snapshot["language"] == "es"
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
    ws = await connect(client)
    await ws.receive_json()
    await request(ws, id=1, type="call", domain="light", service="turn_off", target={"area_id": "salon"})
    pushed = await ws.receive_json(timeout=2)
    salon = {e: s["s"] for e, s in pushed["changed"].items() if e.startswith("light.salon_")}
    assert len(salon) == 4 and set(salon.values()) == {"off"}


async def test_refused_and_malformed_requests_get_an_error(client):
    ws = await connect(client)
    await ws.receive_json()
    refused = await request(
        ws, id=7, type="call", domain="homeassistant", service="restart", target={"entity_id": "light.x"}
    )
    assert refused["ok"] is False and refused["id"] == 7
    assert (await request(ws, id=8, type="nonsense"))["ok"] is False
    await ws.send_str("not json")
    assert (await ws.receive_json(timeout=2))["ok"] is False


async def test_history_and_integrations(client):
    ws = await connect(client)
    await ws.receive_json()
    history = await request(ws, id=1, type="history", entity_ids=["sensor.salon_temperatura"], hours=24)
    assert len(history["data"]["sensor.salon_temperatura"]) == 72
    integrations = await request(ws, id=2, type="integrations")
    assert {"installed", "discovered"} <= set(integrations["data"])


@pytest.mark.parametrize(
    ("host", "allowed"),
    [
        ("192.168.50.224:8099", True),
        ("100.101.102.103:8099", True),  # a Tailscale address
        ("[fd7a:115c:a1e0::1]:8099", True),
        ("homeassistant.local:8099", True),
        ("homeassistant:8099", True),  # a bare name, as MagicDNS resolves it
        ("homeassistant.tail9a0593.ts.net:8099", True),
        ("evil.example:8099", False),
        ("homeassistant.local.evil.example:8099", False),
    ],
)
async def test_answers_only_to_home_and_tailnet_names(client, host, allowed):
    response = await client.get("/", headers={"Host": host})
    assert response.status == (200 if allowed else 403)


async def test_extra_names_can_be_allowed(aiohttp_client):
    client = await aiohttp_client(create_app(DemoHub(), static_dir=WEB, extra_hosts=["casa.example.org"]))
    assert (await client.get("/", headers={"Host": "casa.example.org"})).status == 200
    assert (await client.get("/", headers={"Host": "other.example.org"})).status == 403


def test_private_names():
    assert is_private_name("HOMEASSISTANT.LOCAL.")
    assert not is_private_name("")
    assert not is_private_name("ts.net.evil.example")


async def test_cross_origin_websockets_are_refused(client):
    for headers in ({"Origin": "https://evil.example"}, {}):
        with pytest.raises(Exception):  # noqa: B017, PT011 - the handshake fails with 403
            await client.ws_connect("/api/ws", headers=headers)
    ws = await connect(client)
    assert (await ws.receive_json())["type"] == "snapshot"


def test_reads_the_app_options(tmp_path):
    options = tmp_path / "options.json"
    assert read_options(options) == {}
    options.write_text('{"language": "es", "allowed_hosts": ["casa.example.org"]}')
    assert read_options(options) == {"language": "es", "allowed_hosts": ["casa.example.org"]}
    options.write_text("not json")
    assert read_options(options) == {}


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
