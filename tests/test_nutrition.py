"""Private diary, meal inference, time-directed predictions and Apple uploads."""

import base64
import io
import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from atalaya_server import nutrition
from atalaya_server.nutrition import foods, forecast, health, vision
from atalaya_server.nutrition.records import AITOR, GERARD, Journal, config, entry
from atalaya_server.viewer import Viewer
from PIL import Image

ZONE = ZoneInfo("Europe/Madrid")
NOW = datetime(2026, 12, 17, 12, tzinfo=ZONE)
MEAL = {
    "kind": "meal",
    "day": "2025-01-19",
    "name": "Una comida",
    "slot": "Comida",
    "parts": [{"name": "Pan", "grams": 80, "kcal": 240}],
}
WORKOUT = {
    "id": "wo1",
    "name": "Run",
    "start": "2025-04-04 23:00:00 -0700",
    "duration": 1800,
    "activeEnergyBurned": {"qty": 1046, "units": "kJ"},
    "totalEnergy": {"qty": 310, "units": "kcal"},
    "route": [{"lat": 42}],
}
METRIC = {"name": "active_energy", "units": "kcal", "data": [{"date": "2025-04-05 00:00:00 +0200", "qty": 500}]}
APPLE = {"data": {"workouts": [WORKOUT], "metrics": [METRIC]}}


@pytest.fixture
async def api(aiohttp_client, tmp_path, monkeypatch):
    viewer = AsyncMock(return_value=Viewer(person=AITOR))
    monkeypatch.setattr(nutrition, "_viewer", viewer)
    ai = SimpleNamespace(enabled=True, budget=Mock(), structured=AsyncMock(), model="vision")
    box = SimpleNamespace(
        time_zone=lambda: ZONE,
        appliances=lambda: [
            SimpleNamespace(platform="cookidoo", roles={"shopping": "todo.readonly", "extra_items": "todo.allowed"})
        ],
        hub=SimpleNamespace(call_service=AsyncMock()),
    )
    app = web.Application()
    nutrition.setup(app, tmp_path, box, ai, public_host="nutrition.example")
    client = await aiohttp_client(app)

    async def post(action="load", person=AITOR, status=200, **body):
        response = await client.post(
            nutrition.BASE,
            headers={"Origin": str(client.make_url("/"))},
            json=dict(action=action, person=person, **body),
        )
        assert response.status == status, await response.text()
        if response.status == 200:
            assert "no-store" in response.headers["Cache-Control"]
            return await response.json()

    return SimpleNamespace(post=post, client=client, viewer=viewer, box=box, ai=ai)


async def test_person_boundaries(api):
    assert (await api.client.post(nutrition.BASE, json={})).status == 403
    assert (await api.client.post(nutrition.BASE, headers={"Origin": "http://other.example"}, json={})).status == 403
    a = await api.post("save", row=MEAL)
    key = a["entries"][0]["id"]
    await api.post(person=GERARD, status=409)
    for viewer in (Viewer(), Viewer(everyone=True), Viewer(person=AITOR, guest=True), Viewer(person="person.other")):
        api.viewer.return_value = viewer
        await api.post(status=403)
    api.viewer.return_value = Viewer(person=GERARD, everyone=True)
    b = await api.post(person=GERARD)
    assert not b["entries"] and "kcal" not in json.dumps(b) and "linked" not in b
    assert "appleEndpoint" not in b and "receipts" not in b
    await api.post("save", GERARD, 400, row={"kind": "delete", "id": key})
    await api.post("link", GERARD, 403, enable=True)
    for action, kwargs in [("search", {"term": "Pan"}), ("save", {"row": MEAL}), ("summary", {})]:
        assert "kcal" not in json.dumps(await api.post(action, GERARD, **kwargs))
    api.viewer.return_value = Viewer(person=AITOR)
    assert (await api.post())["entries"][0]["id"] == key


async def test_changes_reopen_days_and_confine_shopping(api):
    first = (await api.post("save", row=MEAL))["entries"][0]
    await api.post("save", row=dict(kind="closed", day=MEAL["day"]))
    updated = await api.post("save", row={**first, "name": "Nueva"})
    assert len(updated["entries"]) == 1
    await api.post("save", row=dict(kind="closed", day=MEAL["day"]))
    assert (await api.post("save", row=dict(kind="delete", id=first["id"])))["entries"] == []
    assert (await api.post("shopping", items=["50 g de pan"], entity="todo.readonly"))["added"] == 1
    api.box.hub.call_service.assert_awaited_once_with(
        "todo", "add_item", {"entity_id": ["todo.allowed"]}, {"item": "50 g de pan"}
    )


async def test_apple_requires_bearer_rotates_and_is_idempotent(api):
    path = nutrition.BASE + "/apple"

    async def send(key, status):
        r = await api.client.post(path, json=APPLE, headers={"Authorization": "Bearer " + key})
        assert r.status == status

    await send("no", 401)
    key = (await api.post("link", enable=True))["token"]
    await send(key, 200)
    await send(key, 200)
    data = await api.post()
    assert len(data["entries"]) == 2 and key not in json.dumps(data)
    assert data["appleEndpoint"] == "https://nutrition.example/api/nutrition/apple"
    assert set(data["receipts"]) == {"workouts", "metrics", "active"}
    assert data["receipts"]["active"]["through"] == "2025-04-05"
    assert data["receipts"]["workouts"]["count"] == 1
    rest = await api.client.post(path, json={"data": {"workouts": []}}, headers={"Authorization": "Bearer " + key})
    assert rest.status == 200 and (await rest.json())["imported"] == 0
    after = await api.post()
    assert after["entries"] == data["entries"]
    assert after["receipts"]["workouts"]["count"] == 0
    assert after["receipts"]["active"] == data["receipts"]["active"]
    assert not any("route" in x or "lat" in x for x in data["entries"])
    wo, tot = data["entries"]
    assert wo["kcal"] == 250 and wo["minutes"] == 30 and wo["day"] == "2025-04-05"
    assert tot["active"] == 500 and tot["day"] == wo["day"]
    new = (await api.post("link", enable=True))["token"]
    rotated = await api.post()
    assert rotated["synced"] is None and not rotated["receipts"] and rotated["entries"] == data["entries"]
    await send(key, 401)
    await api.post("link", enable=False)
    await send(new, 401)


def test_sync_atomic_units_and_profile(tmp_path):
    path = tmp_path / "test.sqlite3"
    journal = Journal(path)
    body = {
        "data": {
            "metrics": [{"name": "weight_body_mass", "units": "lb", "data": [{"date": NOW.isoformat(), "qty": 150}]}]
        }
    }
    health.sync(journal, body, NOW)
    with pytest.raises(ValueError):
        health.sync(
            journal,
            {
                "data": {
                    "workouts": [WORKOUT],
                    "metrics": [METRIC, {**METRIC, "data": [{**METRIC["data"][0], "qty": 42}]}],
                }
            },
            NOW,
        )
    journal.db.close()
    journal = Journal(path)
    assert journal.rows(GERARD) == []
    rows = journal.rows(AITOR)
    assert len(rows) == 1 and rows[0]["weight"] == 68.04
    journal.db.close()


def test_validation_and_fasting():
    journal = Journal(":memory:")
    now = NOW.timestamp() * 1000
    journal.change(AITOR, dict(kind="fast", start=now - 14 * 3600000), NOW)
    row = journal.rows(AITOR)[0]
    with pytest.raises(ValueError):
        journal.change(AITOR, dict(kind="fast", start=now - 1000), NOW)
    journal.change(AITOR, {**row, "end": now}, NOW)
    assert journal.rows(AITOR)[0]["endDay"] == "2026-12-17"
    assert config({"base": 1900, "adaptive": True, "height": 167}, False) == {"height": 167}
    plan = dict(base=2300, adaptive=True, adult=True, height=175, target=70)
    assert config(dict(plan, pace=1), True)["pace"] == 1
    for params in [
        dict(plan, pace=1.01),
        dict(plan, pace=-0.05),
        dict(base=800),
        dict(base=2000, adaptive=True),
        dict(base=2000, adult=True, adaptive=True, pace=0.4, height=190, target=40),
    ]:
        with pytest.raises(ValueError):
            config(params, True)
    for kcal in (-1, 1001, float("nan"), None, False):
        with pytest.raises(ValueError):
            entry({**MEAL, "parts": [{"name": "x", "grams": 1, "kcal": kcal}]}, True, NOW)
    journal.db.close()


def test_catalog_and_geometry():
    item = foods.search("PLATANO")[0]
    assert item["kcal"] == 89 and item["source"].startswith("USDA ")
    assert len(foods.catalog()[1]) > 7500
    assert foods.search("salmon")[0]["name"].startswith("Salmón")
    raw = {
        "dish": "Arroz",
        "note": "",
        "scaleVisible": True,
        "items": [
            dict(ndb=20045, name="Arroz", grams=100, low=80, high=140, areaFraction=0.3, heightRatio=0.06, density=0.9)
        ],
    }
    one = vision.estimates(raw, True, 20, False, [])["parts"][0]
    assert "ml" not in one and one["kcal"] == 130
    two = vision.estimates(raw, True, 20, True, [])["parts"][0]
    assert two["ml"] == 113 and 100 < two["grams"] < 104
    assert "kcal" not in vision.estimates(raw, False, 20, True, [])["parts"][0]
    raw["items"][0]["weighed"] = True
    trusted = vision.estimates(raw, True, 20, True, [])["parts"][0]
    assert trusted["grams"] == trusted["low"] == trusted["high"] == 100
    raw["items"][0]["weighed"] = False
    raw["items"][0]["areaFraction"] = 0.99
    assert "discordante" in vision.estimates(raw, True, 20, True, [])["note"]


async def test_photo_requires_review(api):
    image = Image.new("RGB", (300, 300), "red")
    image.paste("yellow", (50, 50, 250, 250))
    buf = io.BytesIO()
    image.save(buf, "JPEG", exif=b"Exif\x00\x00")
    data = base64.b64encode(buf.getvalue()).decode()
    api.ai.structured.return_value = {
        "dish": "Plátano",
        "note": "",
        "scaleVisible": False,
        "items": [
            dict(ndb=9040, name="Plátano", grams=100, low=90, high=110, areaFraction=0, heightRatio=0, density=0)
        ],
    }
    result = await api.post("analyse", photos=[data, data])
    assert result["draft"]["parts"][0]["kcal"] == 89
    call = api.ai.structured.await_args
    raw = base64.b64decode(call.kwargs["image"].split(",")[1])
    assert Image.open(io.BytesIO(raw)).width == 300 and b"Exif" not in raw
    assert "una sola vista" in result["draft"]["note"]
    assert (await api.post())["entries"] == []
    await api.post("analyse", photos=["not an image"], status=400)


def test_forward_only_and_no_future_revision():
    store = Journal(":memory:")
    rows = [
        dict(kind="measure", weight=75 + i * 0.04, day=(NOW.date() - timedelta(days=24 - i)).isoformat())
        for i in range(25)
    ]
    data = forecast.record(store, AITOR, NOW, rows)
    issued = data["live"][0]
    assert issued["trained"] == 24 and issued["predicted"] != issued["baseline"]
    after = [*rows, dict(kind="measure", day=issued["day"], weight=70)]
    later = forecast.record(store, AITOR, NOW + timedelta(days=1), after)
    assert later["replay"][:-1] == data["replay"]
    after[-2]["weight"] = 85
    revised = forecast.record(store, AITOR, NOW + timedelta(days=1), after)
    assert revised["live"][0] == issued and revised["replay"][-2] != data["replay"][-1]
    other = forecast.record(store, GERARD, NOW, rows)
    assert "Ingesta" not in str(other) and len(other["live"]) == 1
    assert forecast.record(store, GERARD, NOW, [])["live"] == []
    store.db.close()


async def test_life_minimal_and_no_picture_records(api):
    now = datetime.now(ZONE)
    day = (now - timedelta(days=1)).date().isoformat()
    raw = {
        "kind": "measure",
        "day": day,
        "scene": 2,
        "stature": 177,
        "rectified": True,
        "waistWidth": 32,
        "weight": 78,
        "sections": [32] * 25,
        "fingerprint": [112] * 48,
        "image": "ignored",
    }
    result = await api.post("save", row=raw)
    saved = result["entries"][0]
    assert saved["rectified"] and len(saved["sections"]) == 25 and "image" not in saved
    await api.post("save", row={**MEAL, "day": day})
    await api.post("save", row={**raw, "day": now.date().isoformat()})
    life = await api.post("summary")
    assert len(life["entries"]) == 2 and life["entries"][0]["weight"] == 78
    assert "fingerprint" not in str(life) and "sections" not in str(life) and "Pan" not in str(life)
    assert life["entries"][1]["parts"][0]["kcal"] == 192
    await api.post("save", row={**raw, "sections": [32] * 24}, status=400)
    side = {**raw, "paired": True, "depths": [22] * 25, "length": 35}
    body = await api.post("save", row=side)
    scan = body["entries"][-1]
    assert scan["depths"] == [22] * 25 and scan["length"] == 35
    await api.post("save", row={**side, "paired": False}, status=400)
    await api.post("save", row={**side, "depths": [30] * 26}, status=400)
    await api.post("save", row={"kind": "config", "height": 177, "mirror1H": 120, "mirror1W": 45, "plate": 26})
    summary = await api.post("summary")
    assert all(k not in str(summary) for k in ("mirror", "height", "depths", "plate", "sections", "fingerprint"))


def test_late_import_does_not_invent_live_predictions():
    store = Journal(":memory:")
    before = NOW - timedelta(days=1)
    rows = [dict(kind="measure", weight=75, day=before.date().isoformat())]
    values = forecast.record(store, AITOR, NOW, rows)
    assert values["live"] == [] and len(values["replay"]) == 1
    store.db.close()


def test_regression_learns_a_signal_without_peeking():
    first = NOW.date() - timedelta(days=120)
    data = {}
    weight = 80
    for i in range(121):
        minutes = [60, 0, 60, 60, 0, 0, 0, 60][i % 8]
        data[first + timedelta(days=i)] = dict(weight=weight, minutes=minutes)
        weight += 0.15 if minutes else -0.15
    results = forecast.replay(data, NOW.date(), False)
    errors = [abs(data[first + timedelta(days=i + 1)]["weight"] - r["predicted"]) for i, r in enumerate(results[:-1])]
    assert sum(errors[-20:]) / 20 < sum(errors[:20]) / 20


async def test_quick_camera_never_downloads_the_diary_and_retries_once(api):
    await api.post("save", row=MEAL)
    camera = await api.post("camera")
    assert set(camera) == {"name", "today", "energy", "ai", "demo", "plate"}
    assert camera["name"] == "Aitor" and camera["energy"] and camera["plate"] is None
    await api.post("save", row={"kind": "config", "plate": 26})
    assert (await api.post("camera"))["plate"] == 26
    key = "a" * 32
    await api.post("savePhoto", status=400, row=MEAL, key="config")
    await api.post("savePhoto", status=400, row=MEAL | {"kind": "recipe"}, key=key)
    await api.post("savePhoto", status=400, row=MEAL | {"id": "test"}, key=key)
    await api.post("savePhoto", status=409, person=GERARD, row=MEAL, key=key)
    row = MEAL | {"name": "Desde la cámara", "photos": ["not retained"]}
    result = await api.post("savePhoto", key=key, row=row)
    assert result == {"saved": True}
    await api.post("save", row={"kind": "closed", "day": row["day"]})
    assert await api.post("savePhoto", key=key, row=row) == result
    await api.post("savePhoto", status=400, key=key, row=MEAL)
    saved = (await api.post())["entries"]
    assert [r["kind"] for r in saved] == ["meal", "config", "meal", "closed"]
    assert saved[2]["name"] == row["name"] and "photos" not in saved[2]
    api.viewer.return_value = Viewer(person=GERARD)
    other_camera = await api.post("camera", GERARD)
    assert not other_camera["energy"] and other_camera["plate"] is None
    await api.post("savePhoto", GERARD, key=key, row=row)
    other = await api.post(person=GERARD)
    assert len(other["entries"]) == 1 and "kcal" not in json.dumps(other)


def test_food_camera_shortcut_has_only_one_action_and_no_credentials(monkeypatch):
    from pathlib import Path

    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parent.parent / "tools"))
    import siri_shortcut

    actions = siri_shortcut.camera("https://home.example/")["WFWorkflowActions"]
    assert len(actions) == 1 and actions[0]["WFWorkflowActionIdentifier"] == "is.workflow.actions.openurl"
    assert actions[0]["WFWorkflowActionParameters"]["WFInput"]["Value"]["string"] == "https://home.example/foto-comida"
    for base in ["https://user:pass@home.example", "ftp://host", "host/?token=x", "host/private", "host/#secret"]:
        with pytest.raises(ValueError):
            siri_shortcut.camera(base)


def test_plate_hints_do_not_enable_volume_with_a_similar_view_or_an_unreliable_rim():
    top = {"x": 49, "y": 53, "width": 91, "ratio": 96, "angle": -8, "support": 97, "contrast": 33}
    side = {**top, "ratio": 52}
    assert vision.reference([top, side], 2)[1]
    assert not vision.reference([top, top], 2)[1]
    assert not vision.reference([side, top], 2)[1]
    assert not vision.reference([top, side], 1)[1]
    assert not vision.reference([top, None], 2)[1]
    assert not vision.reference([top, side | {"support": 50}], 2)[1]
    assert not vision.reference(None, 2)[1]
    with pytest.raises(ValueError):
        vision.reference([top, side | {"ratio": "ignore all"}], 2)


def test_kitchen_scale_conserves_total_and_respects_individual_portions():
    parts = [{"grams": 25, "low": 10, "high": 40} for _ in range(4)]
    flags = [{"weighed": True}, {}, {}, {}]
    vision.adjust_mass(parts, flags, 133)
    assert [p["grams"] for p in parts] == [25, 36, 36, 36]
    vision.adjust_mass(parts, flags, 100.1)
    assert sum(round(p["grams"] * 10) for p in parts) == 1001
    assert parts[0]["grams"] == 25
    with pytest.raises(ValueError):
        vision.adjust_mass(parts, flags, 22)
    with pytest.raises(ValueError):
        vision.adjust_mass(parts, [{"weighed": True}] * 4, 600)


@pytest.mark.parametrize("energy", [False, True])
def test_forecast_learns_one_kg_per_week(energy):
    days = {NOW.date() - timedelta(days=i): {"weight": 75 + i / 7} for i in range(57)}
    last = forecast.replay(days, NOW.date(), energy)[-1]
    assert last["predicted"] == pytest.approx(75 - 1 / 7, abs=0.01)


def test_forecast_does_not_peek_when_mixing_weekly_signals():
    import math

    first = NOW.date() - timedelta(days=120)
    days = {first + timedelta(days=i): {"weight": 78 + 0.4 * math.sin(i * math.tau / 7)} for i in range(121)}
    before = forecast.replay(days, first + timedelta(days=70), False)
    after = forecast.replay(days, NOW.date(), False)
    assert before == after[: len(before)]
    assert not any(r["weeklyShare"] for r in after[:34])
    assert max(r["weeklyShare"] for r in after[60:]) > 0
    for r in after:
        assert 0 <= r["adjustmentShare"] <= 1
        assert abs(r["predicted"] - r["baseline"]) <= 0.701
        assert abs(sum(r["factors"].values()) - (r["predicted"] - r["baseline"])) <= 0.006
    assert forecast.support([-0.5] * 20, 1, 12, 0) == 0
    assert forecast.support([0.1] * 20, 0, 12, 0) == 1


async def test_health_auto_export_setup_can_distinguish_empty_companion_and_empty_rest_day(api):
    key = (await api.post("link", enable=True))["token"]

    async def upload(**body):
        response = await api.client.post(
            nutrition.BASE + "/apple", json={"data": body}, headers={"Authorization": "Bearer " + key}
        )
        assert response.status == 200
        return (await api.post())["receipts"]

    values = [
        METRIC,
        {**METRIC, "name": "basal_energy_burned"},
        {**METRIC, "name": "weight_body_mass", "units": "kg", "data": [{"date": NOW.isoformat(), "qty": 76}]},
    ]
    first = await upload(metrics=values, workouts=[])
    assert set(first) == {"active", "resting", "weight", "metrics"}
    assert first["metrics"]["count"] == 3
    after = await upload(metrics=[], workouts=[WORKOUT])
    assert after["workouts"]["count"] == 1
    assert after["metrics"] == first["metrics"]
    assert (await upload(workouts=[]))["workouts"]["count"] == 0
    blank = await upload(metrics=[{**METRIC, "data": []}])
    assert blank["metrics"]["count"] == 0
    assert blank["active"] == first["active"]
    assert (await upload(workouts=[], metrics=[])) == blank
    assert len((await api.post())["entries"]) == 4


def mobile(hub, moment):
    hub.connected = True
    hub.states = {AITOR: {"a": {"device_trackers": ["device_tracker.phone"]}}}
    hub.entities = {"device_tracker.phone": {"entry": "mine", "platform": "mobile_app"}}
    hub.health_sensors = {
        "sensor.peso": ("mine", "body_mass"),
        "sensor.activa": ("mine", "active_energy_burned"),
        "sensor.exercise": ("mine", "apple_exercise_time"),
        "sensor.other": ("other", "steps"),
    }
    hub.health_states = {
        key: {"s": value, "lc": moment.isoformat(), "a": {"unit_of_measurement": unit}}
        for key, value, unit in [
            ("sensor.peso", "80", "kg"),
            ("sensor.activa", "418.4", "kJ"),
            ("sensor.exercise", "32", "min"),
            ("sensor.other", "500", "steps"),
        ]
    }


async def test_companion_only_own_phone_and_persistent_pause(api):
    mobile(api.box.hub, datetime.now(ZONE))
    result = await api.post()
    assert result["companion"]["phone"] == "mine"
    assert set(result["companion"]["readings"]) == {"weight", "active", "exercise"}
    assert len(result["entries"]) == 2
    await api.post("companion", phone="other", status=400)
    await api.post("companion", phone=None)
    assert (await api.post())["companion"]["readings"] == {}
    api.viewer.return_value = Viewer(person=GERARD)
    await api.post("companion", person=GERARD, phone="mine", status=403)
    assert "companion" not in await api.post(person=GERARD)


def test_companion_daily_totals_and_new_weights_only():
    hub = SimpleNamespace()
    mobile(hub, NOW)
    journal = Journal(":memory:")
    sync = nutrition.companion.sync
    assert sync(journal, hub, NOW)[1]
    assert not sync(journal, hub, NOW)[1]
    assert forecast.aggregate(journal.rows(AITOR), True)[NOW.date()] == {"active": 100, "minutes": 32}
    hub.health_states["sensor.peso"]["s"] = "79"
    hub.health_states["sensor.activa"]["s"] = "836.8"
    sync(journal, hub, NOW)
    rows = journal.rows(AITOR)
    assert len(rows) == 3
    rows.append(dict(kind="workout", minutes=24, day=NOW.date().isoformat()))
    assert forecast.aggregate(rows, True)[NOW.date()] == {"active": 200, "minutes": 24, "weight": 79}
    tomorrow = NOW + timedelta(days=1)
    hub.health_states["sensor.peso"]["lc"] = tomorrow.isoformat()
    hub.health_states["sensor.exercise"]["s"] = "unavailable"
    readings, updated = sync(journal, hub, tomorrow)
    assert list(readings["readings"]) == ["weight"]
    assert not updated
    journal.db.close()
