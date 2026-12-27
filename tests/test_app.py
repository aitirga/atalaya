from pathlib import Path

import pytest
from atalaya_server import __version__
from atalaya_server.__main__ import read_options
from atalaya_server.app import HUB, create_app, is_private_name, parse_room_groups
from atalaya_server.demo import DemoHub
from atalaya_server.hub import buckets_for, notification, resample, slim_state

WEB = Path(__file__).resolve().parent.parent / "atalaya" / "web"


@pytest.fixture
async def client(aiohttp_client):
    return await aiohttp_client(create_app(DemoHub(), static_dir=WEB, language="es", room_groups=["Salón + Cocina"]))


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
    policy = response.headers["Content-Security-Policy"]
    assert "frame-ancestors 'none'" in policy
    assert "https://tile.openstreetmap.org" in policy.split("img-src ")[1].split(";")[0]
    # Only YouTube's and Twitch's players may be framed (what Esports plays on the phone, views/player.js).
    assert (
        "frame-src 'self' https://www.youtube-nocookie.com https://player.twitch.tv https://player.kick.com;" in policy
    )
    assert (await client.get("/static/js/main.js")).status == 200
    manifest = await client.get("/static/manifest.json")
    assert manifest.status == 200
    for icon in [icon["src"] for icon in (await manifest.json())["icons"]] + ["icons/touch-180.png"]:
        assert (await client.get(f"/static/{icon}")).status == 200, icon
    assert (await client.get("/static/../../pyproject.toml")).status in (403, 404)


@pytest.mark.parametrize("base", ["/static", f"/assets-{__version__}"])
async def test_only_model_workers_enable_wasm(client, base):
    for name in ("live-worker", "pose-worker", "live-guide"):
        response = await client.get(f"{base}/js/nutrition/{name}.js")
        assert response.status == 200
        assert ("'wasm-unsafe-eval'" in response.headers["Content-Security-Policy"]) == name.endswith("-worker")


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
    history = await request(
        ws, id=1, type="history", entity_ids=["sensor.salon_temperatura", "climate.aire_salon"], hours=24
    )
    for series in history["data"].values():
        assert len(series) == 289  # every five minutes, and the reading now
        assert series[-1][0] - series[0][0] > 23.5 * 3600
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


def test_resample_weights_each_value_by_how_long_it_held():
    # 10 for 90 s and 20 for 10 s: the first half is all 10, the second mostly 10.
    assert resample([(0.0, 10.0), (90.0, 20.0)], 0, 100, buckets=2) == [[25, 10.0], [75, 12.0], [100, 20.0]]
    # A value from before the window still counts, and holds until the end.
    assert resample([(-50.0, 18.0)], 0, 100, buckets=2) == [[25, 18.0], [75, 18.0], [100, 18.0]]
    # Unavailable leaves a gap rather than a made-up value.
    assert resample([(0.0, 10.0), (50.0, None), (100.0, 12.0)], 0, 100, buckets=2) == [[25, 10.0]]
    assert resample([], 0, 100) == []


def test_buckets_follow_the_window():
    assert (buckets_for(24), buckets_for(48), buckets_for(168)) == (288, 576, 336)


def test_notification_keeps_what_the_page_shows():
    raw = {"notification_id": "n1", "title": "Hola", "message": "x" * 5000, "created_at": "t", "extra": 1}
    assert notification(raw) == {"id": "n1", "title": "Hola", "message": "x" * 4000, "created": "t"}


async def test_notifications_arrive_with_the_snapshot_and_can_be_dismissed(client):
    ws = await connect(client)
    snapshot = await ws.receive_json()
    ids = [item["id"] for item in snapshot["notifications"]]
    assert ids == ["nuevo_dispositivo", "persiana_bateria"]  # newest first
    answer = await request(ws, id=1, type="dismiss", notification_id="nuevo_dispositivo")
    assert answer["ok"] is True
    pushed = await ws.receive_json(timeout=2)
    assert pushed["type"] == "notifications"
    assert [item["id"] for item in pushed["notifications"]] == ["persiana_bateria"]
    assert (await request(ws, id=2, type="dismiss", notification_id=""))["ok"] is False
    assert (await request(ws, id=3, type="dismiss", notification_id="nuevo_dispositivo"))["ok"] is False


async def test_a_blind_travels_to_its_position(client):
    ws = await connect(client)
    await ws.receive_json()
    await request(
        ws,
        id=1,
        type="call",
        domain="cover",
        service="set_cover_position",
        target={"entity_id": "cover.salon_persiana"},
        data={"position": 75},
    )
    seen = []
    while not seen or seen[-1] != ("open", 75):
        changed = (await ws.receive_json(timeout=3))["changed"]
        if "cover.salon_persiana" in changed:
            state = changed["cover.salon_persiana"]
            seen.append((state["s"], state["a"]["current_position"]))
    assert seen[0] == ("opening", 65) and ("opening", 70) in seen


def test_room_groups_are_read_from_the_option():
    assert parse_room_groups(["Sala de estar + Cocina", " solo ", "a+b+ +c"]) == [
        ["Sala de estar", "Cocina"],
        ["a", "b", "c"],
    ]


async def test_the_snapshot_carries_the_room_groups(client):
    ws = await connect(client)
    assert (await ws.receive_json())["room_groups"] == [["Salón", "Cocina"]]


async def test_a_recognised_browser_shares_where_its_device_is(client):
    hub = client.app[HUB]
    ws = await connect(client)
    await ws.receive_json(timeout=2)  # the snapshot
    answer = await request(ws, id=1, type="location", latitude=40.5, longitude=-3.6, accuracy=12, age=3)
    assert answer["ok"] and answer["data"] == {"kept": True}
    assert hub.presence.browser_fixes["person.ana"]["latitude"] == 40.5
    bad = await request(ws, id=2, type="location", latitude=140, longitude=-3.6)
    assert not bad["ok"] and "latitude" in bad["error"]
    await ws.close()


async def test_a_browser_nobody_recognises_locates_no_one(aiohttp_client):
    hub = DemoHub()
    hub.unrecognised_person = None
    client = await aiohttp_client(create_app(hub, static_dir=WEB))
    ws = await connect(client)
    await ws.receive_json(timeout=2)
    answer = await request(ws, id=1, type="location", latitude=40.5, longitude=-3.6)
    assert not answer["ok"] and hub.presence.browser_fixes == {}
    await ws.close()


async def test_disconnect_during_initial_snapshot_detaches_browser(client, monkeypatch):
    from aiohttp import web

    async def disconnected(self, data):
        raise ConnectionResetError

    hub = client.app[HUB]
    monkeypatch.setattr(web.WebSocketResponse, "send_json", disconnected)
    ws = await connect(client)
    await ws.receive(timeout=2)
    assert not hub._clients
    await ws.close()


async def test_connected_page_receives_fresh_snapshot_after_reload(client):
    ws = await connect(client)
    assert (await ws.receive_json())["type"] == "snapshot"
    client.app[HUB].broadcast_snapshot()
    assert (await ws.receive_json(timeout=2))["type"] == "snapshot"
    await ws.close()


@pytest.mark.parametrize("path", ["/gastos", "/foto-comida"])
async def test_direct_link_loads_current_modules_even_with_an_old_offline_shell(client, path):
    from atalaya_server import __version__

    page = await client.get(path)
    assert page.status == 200 and page.headers["Cache-Control"] == "no-store"
    html = await page.text()
    root = f"/assets-{__version__}"
    assert f".{root}/js/main.js" in html and f".{root}/css/expenses.css" in html
    assert "./static/js/" not in html and "./static/manifest.json" in html
    for path in ["js/main.js", "js/views/expenses.js", "vendor/preact-htm.js", "css/expenses.css"]:
        assert (await client.get(root + "/" + path)).status == 200


async def test_page_worker_and_resume_check_share_build(client):
    page = await client.get("/")
    build = page.headers["X-App-Build"]
    assert f'name="app-build" content="{build}"' in await page.text()
    assert (await client.head("/")).headers["X-App-Build"] == build
    assert (await client.head("/gastos")).headers["X-App-Build"] == build
    assert f'const BUILD = "{build}"' in await (await client.get("/sw.js")).text()
