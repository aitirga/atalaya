from datetime import UTC, datetime

from atalaya_server.checkup import Checkup, Sources, evaluate
from atalaya_server.hub import Hub

NOW = 1_800_000_000.0


def iso(seconds_ago: float) -> str:
    return datetime.fromtimestamp(NOW - seconds_ago, UTC).isoformat()


def house(**extra) -> Sources:
    """Two Zigbee devices, a cloud oven, a template sensor and a phone, all well."""
    entities = {
        "binary_sensor.entrada_occupancy": {"device": "sensor_entrada", "platform": "mqtt"},
        "sensor.entrada_illuminance": {"device": "sensor_entrada", "platform": "mqtt"},
        "sensor.entrada_battery": {"device": "sensor_entrada", "platform": "mqtt", "category": "diagnostic"},
        "sensor.termometro_temperature": {"device": "termometro", "platform": "mqtt"},
        "sensor.termometro_battery": {"device": "termometro", "platform": "mqtt", "category": "diagnostic"},
        "sensor.horno_program": {"device": "Horno", "platform": "home_connect"},
        "sensor.horno_door": {"device": "Horno", "platform": "home_connect"},
        "sensor.media_casa": {"device": None, "platform": "template"},
        "sensor.iphone_battery": {"device": "iPhone", "platform": "mobile_app", "category": "diagnostic"},
        "automation.luces": {"device": None, "platform": "automation"},
    }
    states = {
        "binary_sensor.entrada_occupancy": {"s": "off", "a": {}, "lc": iso(60)},
        "sensor.entrada_illuminance": {"s": "30", "a": {}, "lc": iso(60)},
        "sensor.entrada_battery": {"s": "100", "a": {"device_class": "battery"}, "lc": iso(60)},
        "sensor.termometro_temperature": {"s": "21.3", "a": {"device_class": "temperature"}, "lc": iso(300)},
        "sensor.termometro_battery": {"s": "90", "a": {"device_class": "battery"}, "lc": iso(300)},
        "sensor.horno_program": {"s": "none", "a": {}, "lc": iso(3600)},
        "sensor.horno_door": {"s": "closed", "a": {}, "lc": iso(3600)},
        "sensor.media_casa": {"s": "21", "a": {}, "lc": iso(60)},
        "sensor.iphone_battery": {"s": "8", "a": {"device_class": "battery"}, "lc": iso(60)},
        "automation.luces": {"s": "on", "a": {"id": "luces", "friendly_name": "Luces"}, "lc": iso(60)},
    }
    sources = Sources(
        connected=True,
        version="2026.11.3",
        states=states,
        entities=entities,
        integrations=[
            {"domain": "mqtt", "iot_class": "local_push", "state": "loaded"},
            {"domain": "home_connect", "iot_class": "cloud_push", "state": "loaded"},
        ],
        repairs=[],
        host={"disk_total": 100, "disk_used": 20},
        addons=[{"slug": "z2m", "name": "Zigbee2MQTT", "state": "started", "boot": "auto"}],
        resolution={"unhealthy": [], "unsupported": [], "issues": []},
        automations={"automation.luces": {"triggers": [{"entity_id": "binary_sensor.entrada_occupancy"}]}},
        traces=[],
        now=NOW,
    )
    for key, value in extra.items():
        setattr(sources, key, value)
    return sources


def findings(report) -> dict[str, dict]:
    return {f["code"]: f for area in report["areas"] for f in area["findings"]}


def test_a_healthy_house_scores_full_marks():
    report = evaluate(house())
    assert report["level"] == "ok"
    assert report["score"] == 100
    assert findings(report) == {}


def test_a_zigbee_device_that_stopped_answering_is_the_worst_kind_of_offline():
    sources = house()
    for entity_id in ("binary_sensor.entrada_occupancy", "sensor.entrada_illuminance", "sensor.entrada_battery"):
        sources.states[entity_id] = {**sources.states[entity_id], "s": "unavailable", "lc": iso(7200)}
    report = evaluate(sources)
    found = findings(report)
    assert found["zigbee_offline"]["level"] == "bad"
    assert found["zigbee_offline"]["items"][0]["name"] == "sensor_entrada"
    assert found["zigbee_offline"]["items"][0]["since"] == round(NOW - 7200)
    assert report["level"] == "bad"
    assert "battery_low" not in found  # a dead device's battery says nothing


def test_a_player_that_went_away_is_only_off_not_a_warning():
    sources = house()
    sources.entities["media_player.macbook"] = {"device": "MacBook", "platform": "music_assistant"}
    sources.states["media_player.macbook"] = {"s": "unavailable", "a": {}, "lc": iso(86400)}
    sources.entities["button.macbook_favorite_current_song"] = {"device": "MacBook", "platform": "music_assistant"}
    sources.states["button.macbook_favorite_current_song"] = {"s": "unavailable", "a": {}, "lc": iso(86400)}
    report = evaluate(sources)
    found = findings(report)
    assert "device_offline" not in found
    assert found["device_off"]["level"] == "info"
    assert report["level"] == "ok"
    assert report["score"] == 100


def test_a_cloud_appliance_switched_off_is_only_off_and_half_a_device_is_info():
    sources = house()
    sources.states["sensor.horno_program"]["s"] = "unavailable"
    sources.states["sensor.horno_door"]["s"] = "unavailable"
    found = findings(evaluate(sources))
    assert found["device_off"]["level"] == "info"
    sources.states["sensor.horno_door"]["s"] = "closed"
    found = findings(evaluate(sources))
    assert "device_off" not in found
    assert found["entities_down"]["items"][0] == {
        "id": "Horno",
        "name": "Horno",
        "since": round(NOW - 3600),
        "detail": "home_connect",
        "n": 1,
        "of": 2,
        "key": "entities_down:Horno",
    }


def test_low_batteries_of_the_house_count_but_not_the_phones():
    sources = house()
    sources.states["sensor.termometro_battery"]["s"] = "15"
    found = findings(evaluate(sources))
    assert [i["name"] for i in found["battery_low"]["items"]] == ["termometro"]
    assert found["battery_low"]["level"] == "warn"


def test_a_coordinator_off_the_network_is_named_rather_than_zigbee2mqtt():
    guard = {"enabled": True, "online": False, "channel": 20, "devices": 11, "silence": 900, "incidents": []}
    found = findings(evaluate(house(zigbee=guard)))
    assert found["z2m_offline"]["level"] == "bad" and "coordinator_lost" not in found
    found = findings(evaluate(house(zigbee=guard | {"condition": "lost", "address": "192.168.50.12:6638"})))
    assert found["coordinator_lost"]["level"] == "bad" and "z2m_offline" not in found
    assert found["coordinator_lost"]["items"][0]["id"] == "192.168.50.12:6638"


def test_a_zigbee_thermometer_that_has_not_changed_for_half_a_day_has_stopped():
    sources = house()
    sources.states["sensor.termometro_temperature"]["lc"] = iso(13 * 3600)
    assert findings(evaluate(sources))["sensor_stale"]["items"][0]["id"] == "sensor.termometro_temperature"


def test_automations_naming_entities_that_do_not_exist_but_not_names_built_or_scenes_made():
    sources = house()
    sources.automations = {
        "automation.luces": {
            "triggers": [{"entity_id": "binary_sensor.pasillo_movimiento"}],
            "actions": [
                {"action": "scene.create", "data": {"scene_id": "antes_de_luces", "snapshot_entities": []}},
                {"action": "scene.turn_on", "target": {"entity_id": "scene.antes_de_luces"}},
                {"action": "notify.mobile_app_iphone", "data": {"message": "{{ states('sensor.termometro_' ~ r) }}"}},
            ],
        }
    }
    found = findings(evaluate(sources))
    assert found["automation_missing"]["items"][0]["detail"] == "binary_sensor.pasillo_movimiento"


def test_an_automation_that_failed_recently_is_flagged_once_with_its_latest_error():
    sources = house(
        traces=[
            {"item_id": "luces", "script_execution": "error", "error": "old", "timestamp": {"start": iso(7200)}},
            {"item_id": "luces", "script_execution": "error", "error": "new", "timestamp": {"start": iso(600)}},
            {"item_id": "luces", "script_execution": "finished", "timestamp": {"start": iso(60)}},
            {"item_id": "luces", "error": "ancient", "timestamp": {"start": iso(5 * 86400)}},
        ]
    )
    items = findings(evaluate(sources))["automation_error"]["items"]
    assert [(i["id"], i["detail"]) for i in items] == [("automation.luces", "new")]


def test_the_machine_a_stopped_app_that_should_run_a_full_disk_and_an_old_backup():
    sources = house(
        host={"disk_total": 100, "disk_used": 92},
        addons=[
            {"slug": "z2m", "name": "Zigbee2MQTT", "state": "stopped", "boot": "auto"},
            {"slug": "hacs", "name": "Get HACS", "state": "error", "boot": "manual"},
            {"slug": "samba", "name": "Samba", "state": "stopped", "boot": "manual"},
        ],
        resolution={"unhealthy": [], "unsupported": [], "issues": [{"type": "no_current_backup", "uuid": "u1"}]},
    )
    sources.states["sensor.backup_last_successful_automatic_backup"] = {"s": iso(4 * 86400)}
    found = findings(evaluate(sources))
    assert [i["name"] for i in found["addon_stopped"]["items"]] == ["Zigbee2MQTT"]
    assert found["addon_error"]["level"] == "info"
    assert found["disk"]["level"] == "bad"
    assert found["backup_old"]["level"] == "warn"
    assert "supervisor_issue" in found  # the Supervisor is right: the last backup is old


def test_the_supervisors_no_backup_is_dropped_when_home_assistant_made_one_today():
    sources = house(resolution={"issues": [{"type": "no_current_backup", "uuid": "u1"}]})
    sources.states["sensor.backup_last_successful_automatic_backup"] = {"s": iso(5 * 3600)}
    sources.states["sensor.backup_last_attempted_automatic_backup"] = {"s": iso(5 * 3600 + 5)}
    assert findings(evaluate(sources)) == {}


def test_what_could_not_be_asked_is_said():
    found = findings(evaluate(house(addons=None, traces=None)))
    assert [i["id"] for i in found["unasked"]["items"]] == ["supervisor", "traces"]


def test_without_home_assistant_there_is_only_that():
    report = evaluate(house(connected=False))
    assert [f["code"] for a in report["areas"] for f in a["findings"]] == ["ha_down"]
    assert report["level"] == "bad"


def test_silenced_things_disappear_and_count():
    sources = house()
    sources.states["sensor.termometro_battery"]["s"] = "15"
    sources.states["sensor.entrada_battery"]["s"] = "12"
    report = evaluate(sources, ignored={"battery_low:sensor.termometro_battery"})
    assert [i["id"] for i in findings(report)["battery_low"]["items"]] == ["sensor.entrada_battery"]
    assert report["ignored"] == 1
    report = evaluate(sources, ignored={"battery_low:sensor.termometro_battery", "battery_low:sensor.entrada_battery"})
    assert "battery_low" not in findings(report)
    assert report["score"] == 100


class FakeHub(Hub):
    mode = "test"

    def __init__(self) -> None:
        super().__init__()
        self.connected = True
        self.asked: list[str] = []

    async def integrations(self):
        return {"installed": []}

    async def ask(self, type_, **fields):
        self.asked.append(fields.get("endpoint") or type_)
        if type_ == "supervisor/api" and fields["endpoint"] == "/supervisor/info":
            return {"addons": [{"slug": "samba", "name": "Samba", "state": "stopped"}]}
        if type_ == "supervisor/api" and fields["endpoint"] == "/addons/samba/info":
            return {"slug": "samba", "boot": "auto"}
        if type_ == "repairs/list_issues":
            return {"issues": []}
        return {} if type_ == "supervisor/api" else []

    async def get_config(self, kind, entity_id):
        return {}


async def test_the_checkup_asks_the_supervisor_about_stopped_apps_and_keeps_what_was_silenced(tmp_path):
    hub = FakeHub()
    path = tmp_path / "ignored.json"
    checkup = Checkup(hub, path, lambda: {"zigbee": None, "robots": None, "atalaya": "1"})
    report = await checkup.run()
    assert "/addons/samba/info" in hub.asked
    assert findings(report)["addon_stopped"]["items"][0]["key"] == "addon_stopped:samba"
    report = checkup.ignore("addon_stopped:samba", True)
    assert "addon_stopped" not in findings(report)
    assert Checkup(hub, path, dict).ignored == {"addon_stopped:samba"}
    report = checkup.forgive_all()
    assert "addon_stopped" in findings(report)


async def test_inside_the_app_the_supervisor_is_read_over_http_with_the_apps_token():
    from aiohttp import web
    from aiohttp.test_utils import TestServer
    from atalaya_server.checkup import from_inside

    seen = []

    async def info(request):
        seen.append((request.path, request.headers.get("Authorization")))
        if request.path == "/resolution/info":
            return web.json_response({"result": "error", "message": "forbidden"}, status=403)
        return web.json_response({"result": "ok", "data": {"addons": []}})

    app = web.Application()
    app.router.add_get("/{tail:.*}", info)
    async with TestServer(app) as server:
        read = from_inside("secret", str(server.make_url("")).rstrip("/"))
        assert await read("/supervisor/info") == {"addons": []}
        try:
            await read("/resolution/info")
        except Exception as error:  # noqa: BLE001
            assert "forbidden" in str(error)
        else:
            raise AssertionError("a refusal must raise")
    assert seen[0] == ("/supervisor/info", "Bearer secret")
