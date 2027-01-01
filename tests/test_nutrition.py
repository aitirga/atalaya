"""Private diary, meal inference, time-directed predictions and Home Assistant."""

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
from atalaya_server.nutrition import compute, foods, forecast, vision
from atalaya_server.nutrition.compute import piece_points, plate_info, zone_info
from atalaya_server.nutrition.records import AITOR, GERARD, Journal, config, entry, weekly_review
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
    nutrition.setup(app, tmp_path, box, ai)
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
    await api.post("companion", GERARD, 403, phone=None)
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


async def test_only_companion_can_sync(api):
    await api.post("link", status=400, enable=True)
    response = await api.client.post(nutrition.BASE + "/apple", json={}, headers={"Authorization": "Bearer retired"})
    assert response.status == 404
    data = await api.post()
    assert "companion" in data
    assert not {"token", "linked", "synced", "receipts", "appleEndpoint"}.intersection(data)


def test_retire_upload_preserves_diary_and_phone(tmp_path):
    path = tmp_path / "journal.db"
    journal = Journal(path)
    journal.db.executescript("CREATE TABLE link (digest TEXT); CREATE TABLE receipts (stream TEXT);")
    journal.db.execute("INSERT INTO companion VALUES (?, 'mine', NULL)", (AITOR,))
    journal.put(AITOR, "apple-active-2025-01-19", "active", dict(day="2025-01-19", active=250, source="Apple"))
    journal.db.commit()
    before = journal.rows(AITOR)
    journal.db.close()
    reopened = Journal(path)
    assert before and reopened.rows(AITOR) == before
    assert reopened.db.execute("SELECT phone FROM companion").fetchone()[0] == "mine"
    assert not reopened.db.execute("SELECT name FROM sqlite_master WHERE name IN ('link','receipts')").fetchall()
    reopened.db.close()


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
    assert config(dict(plan, pace=1.25), True)["pace"] == 1.25
    for params in [
        dict(plan, pace=1.26),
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


def test_adaptive_review_uses_completed_weeks_and_never_raises_pace_after_a_miss():
    store = Journal(":memory:")
    plan = dict(kind="config", base=3600, height=180, target=70, adult=True, adaptive=True, pace=1.25)
    store.change(AITOR, plan, NOW)
    store.change(AITOR, plan | {"plate": 26}, NOW + timedelta(days=2))
    cfg = store.rows(AITOR)[0]
    assert cfg["paceSince"] == NOW.date().isoformat()
    rows = [cfg]
    for week, weight in enumerate([86, 84.75, 83.5, 83.8], start=-1):
        for day in (0, 2, 4):
            stamp = (NOW + timedelta(weeks=week, days=day)).date().isoformat()
            rows.append(dict(kind="measure", day=stamp, weight=weight))
            rows.append(dict(kind="measure", day=stamp, weight=95, source="Apple"))
    weekly_review(rows, NOW.date() + timedelta(days=13))
    assert "relaxedOn" not in cfg["review"]
    weekly_review(rows, NOW.date() + timedelta(days=21))
    assert cfg["review"]["loss"] == -0.3
    assert cfg["review"]["relaxedOn"] == (NOW.date() + timedelta(days=14)).isoformat()
    weekly_review(rows[:7] + rows[9:], NOW.date() + timedelta(days=21))
    assert "relaxedOn" not in cfg["review"]
    store.change(AITOR, plan | {"pace": 1.1}, NOW + timedelta(days=21))
    assert store.rows(AITOR)[0]["paceSince"] == (NOW.date() + timedelta(days=21)).isoformat()


async def test_guided_plan_validation_and_summary(api):
    plan = dict(
        kind="config",
        base=3600,
        height=180,
        target=80,
        adult=True,
        adaptive=True,
        pace=1.25,
        guided=True,
        intakeFloor=2200,
        deficitLimit=1400,
    )
    for invalid in [
        dict(intakeFloor=1199),
        dict(deficitLimit=-1),
        dict(intakeFloor=3601),
        dict(deficitLimit=None),
        dict(adult=False),
        dict(pace=1.251),
    ]:
        await api.post("save", row=plan | invalid, status=400)
    await api.post("autosave", key="d" * 32, row=plan)
    summary = (await api.post("summary"))["entries"][0]
    assert summary["pace"] == 1.25 and summary["guided"]
    assert summary["deficitLimit"] == 1400 and summary["intakeFloor"] == 2200
    assert "height" not in summary
    for disabled in [dict(adaptive=False), dict(guided=False)]:
        assert not {"guided", "intakeFloor", "deficitLimit"}.intersection(config(plan | disabled, True))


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
    torso = {**side, "torsoCm": 51.5, "manualScale": True}
    del torso["stature"]
    saved = (await api.post("save", row=torso))["entries"][-1]
    assert saved["torsoCm"] == 51.5 and saved["manualScale"] and "image" not in saved
    await api.post("save", row={**torso, "torsoCm": 0}, status=400)
    assert config({"torsoCm": 50}, False) == {"torsoCm": 50}
    summary = await api.post("summary")
    assert all(
        k not in str(summary) for k in ("torsoCm", "mirror", "height", "depths", "plate", "sections", "fingerprint")
    )


def test_late_import_does_not_invent_live_predictions():
    store = Journal(":memory:")
    before = NOW - timedelta(days=1)
    rows = [dict(kind="measure", weight=75, day=before.date().isoformat())]
    values = forecast.record(store, AITOR, NOW, rows)
    # Tomorrow can be forecast without today's weigh-in. Today was never announced, so it stays a replay.
    assert [r["day"] for r in values["live"]] == [(NOW + timedelta(days=1)).date().isoformat()]
    assert values["live"][0]["since"] == before.date().isoformat() and len(values["replay"]) == 2
    store.db.close()


def test_regression_learns_a_signal_without_peeking():
    first = NOW.date() - timedelta(days=120)
    data = {}
    weight = 80
    for i in range(121):
        minutes = [60, 0, 60, 60, 0, 0, 0, 60][i % 8]
        data[first + timedelta(days=i)] = dict(weight=weight, minutes=minutes)
        weight += 0.15 if minutes else -0.15
    results = forecast.replay(data, NOW.date())[0]
    errors = [abs(data[first + timedelta(days=i + 1)]["weight"] - r["predicted"]) for i, r in enumerate(results[:-1])]
    assert sum(errors[-20:]) / 20 < sum(errors[:20]) / 20


async def test_quick_camera_never_downloads_the_diary_and_retries_once(api):
    await api.post("save", row=MEAL)
    camera = await api.post("camera")
    assert set(camera) == {"name", "today", "energy", "ai", "demo", "plate", "place"}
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


def test_forecast_learns_one_kg_per_week():
    days = {NOW.date() - timedelta(days=i): {"weight": 75 + i / 7} for i in range(57)}
    last = forecast.replay(days, NOW.date())[0][-1]
    # Nobody weighs a straight line, so the filter holds back a little, less than what a scale errs.
    assert last["predicted"] == pytest.approx(75 - 1 / 7, abs=0.2)


def test_forecast_does_not_peek_when_mixing_weekly_signals():
    import math

    first = NOW.date() - timedelta(days=120)
    days = {first + timedelta(days=i): {"weight": 78 + 0.4 * math.sin(i * math.tau / 7)} for i in range(121)}
    before = forecast.replay(days, first + timedelta(days=70))[0]
    after = forecast.replay(days, NOW.date())[0]
    assert before == after[: len(before)]
    errors = {
        key: sum(abs(days[first + timedelta(days=i + 1)]["weight"] - after[i][key]) for i in range(90, 120))
        for key in ("predicted", "baseline")
    }
    assert errors["predicted"] < 0.5 * errors["baseline"]
    for r in after:
        assert 0 <= r["adjustmentShare"] <= 1
        assert abs(r["predicted"] - r["baseline"]) <= 0.701
        assert abs(sum(r["factors"].values()) - (r["predicted"] - r["baseline"])) <= 0.006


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


def test_companion_keeps_new_sleep_and_body_composition():
    hub = SimpleNamespace()
    mobile(hub, NOW)
    for key, metric, value, unit in [
        ("sensor.grasa", "body_fat_percentage", "21.4", "%"),
        ("sensor.sueno", "sleep_duration", "412", "min"),
    ]:
        hub.health_sensors[key] = ("mine", metric)
        hub.health_states[key] = {"s": value, "lc": NOW.isoformat(), "a": {"unit_of_measurement": unit}}
    journal = Journal(":memory:")
    nutrition.companion.sync(journal, hub, NOW)
    # The first reading can be an old one repeated.
    assert not any(k in row for row in journal.rows(AITOR) for k in ("fat", "sleep"))
    later = NOW + timedelta(minutes=5)
    for key, value in (("sensor.grasa", "21.1"), ("sensor.sueno", "430")):
        hub.health_states[key] |= {"s": value, "lc": later.isoformat()}
    nutrition.companion.sync(journal, hub, later)
    day = forecast.aggregate(journal.rows(AITOR), True)[NOW.date()]
    assert day["fat"] == 21.1 and day["sleep"] == pytest.approx(430 / 60)
    assert "fat" not in forecast.aggregate(journal.rows(AITOR), False).get(NOW.date(), {})
    journal.db.close()


async def test_body_estimates_reach_the_page_and_only_a_day_reaches_the_summary(api):
    today = datetime.now(ZONE).date()
    for n in (2, 1, 0):
        await api.post(
            "save", row=dict(kind="measure", weight=80 + n / 10, day=(today - timedelta(days=n)).isoformat())
        )
    loaded = await api.post()
    assert loaded["body"]["now"]["level"] == pytest.approx(80, abs=0.6)
    assert loaded["body"]["energy"]["total"] > 1200 and len(loaded["body"]["ahead"]) == 52
    summary = await api.post("summary")
    assert list(summary["body"]) == ["upkeep"]
    assert list(summary["body"]["upkeep"]) == [(today - timedelta(days=1)).isoformat()]
    api.viewer.return_value = Viewer(person=GERARD)
    other = await api.post("save", person=GERARD, row=dict(kind="measure", weight=70, day=today.isoformat()))
    assert "energy" not in other["body"] and "kcal" not in str(other["body"])


async def test_dish_ideas_have_kcal_and_a_moment_and_need_the_calories(api):
    ideas = (await api.post())["ideas"]
    assert len({d["name"] for d in ideas}) == len(ideas)
    for d in ideas:
        assert set(d["slots"]) <= {"Desayuno", "Comida", "Merienda", "Cena"} and d["steps"]
        assert 150 < sum(p["kcal"] * p["grams"] for p in d["parts"]) / 100 < 900
    # Every meal has a choice even with an empty diary.
    for slot in ("Desayuno", "Comida", "Merienda", "Cena"):
        assert sum(slot in d["slots"] for d in ideas) >= 3
    api.viewer.return_value = Viewer(person=GERARD)
    assert (await api.post(person=GERARD))["ideas"] == []


def test_profile_for_the_equations_is_optional_and_checked():
    assert config({"born": 1988, "sex": "female"}, True) == {"born": 1988, "sex": "female"}
    for wrong in ({"born": 1700}, {"sex": "x"}):
        with pytest.raises(ValueError):
            config(wrong, True)
    on = forecast.profile({"born": 1988, "sex": "male", "height": 178, "target": 70})
    assert on(NOW.date()) == {"height": 178, "age": NOW.year - 1988, "male": True}
    assert forecast.profile({})(NOW.date()) == {}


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
    assert forecast.aggregate(rows, True)[NOW.date()] == {"active": 200, "minutes": 32, "weight": 79}
    tomorrow = NOW + timedelta(days=1)
    hub.health_states["sensor.peso"]["lc"] = tomorrow.isoformat()
    hub.health_states["sensor.exercise"]["s"] = "unavailable"
    readings, updated = sync(journal, hub, tomorrow)
    assert list(readings["readings"]) == ["weight"]
    assert readings["stale"] == {"active": NOW.date().isoformat()}
    assert not updated
    journal.db.close()


def test_workouts_are_the_jumps_in_apple_exercise_minutes_not_the_day_movement():
    sessions = nutrition.companion.sessions
    midnight = NOW.replace(hour=0).timestamp()

    def at(hour, minute=0):
        return midnight + hour * 3600 + minute * 60

    # Quiet day at 0.3 kcal/min, then 45 exercise minutes between the 17:00 and 19:00 syncs.
    active = [(at(9), 30), (at(11), 66), (at(13), 102), (at(15), 138), (at(17), 174), (at(19), 474)]
    exercise = [(at(19), 45)]
    assert sessions(active, exercise, midnight) == (300 - round(0.3 * 75), 45)
    # Brisk minutes scattered through the day are not a workout. A walk adds no exercise at all.
    assert sessions(active, [(at(13), 6), (at(17), 12)], midnight) == (0, 0)
    assert sessions(active, [], midnight) == (0, 0)
    # The phone sends the two totals a few seconds apart: still one sync.
    assert sessions(active, [(at(19) + 20, 45)], midnight)[1] == 45


def test_a_workout_cut_by_a_sync_counts_whole():
    sessions = nutrition.companion.sessions
    midnight = datetime(2026, 12, 22).timestamp()

    def at(hour, minute=0):
        return midnight + hour * 3600 + minute * 60

    # The real 22 December: 14 minutes until the first sync of the workout and 17 more until the second.
    before = [(at(8, 5), 52), (at(15, 34), 220), (at(18, 4), 265), (at(19, 40), 327)]
    active = [*before, (at(20), 428), (at(20, 17), 561)]
    kcal, minutes = sessions(active, [(at(8, 5), 1), (at(20), 15), (at(20, 17), 32)], midnight)
    assert minutes == 31 and 225 <= kcal <= 234
    # Two halves that alone would be too short, and the end of it sent an hour later.
    assert sessions(active, [(at(20), 10), (at(20, 17), 22)], midnight)[1] == 22
    later = [*active, (at(21, 20), 640)]
    assert sessions(later, [(at(20), 14), (at(20, 17), 31), (at(21, 20), 38)], midnight)[1] == 38
    # Short walks through the day do not add up to one, nor does one apart from the workout join it.
    assert sessions(active, [(at(15, 34), 7), (at(18, 4), 14), (at(19, 40), 21)], midnight) == (0, 0)
    assert sessions(active, [(at(15, 34), 8), (at(20), 8), (at(20, 17), 25)], midnight)[1] == 17


async def test_detected_workouts_are_kept_per_day_from_the_phone_history():
    moment = NOW.replace(hour=20)
    hub = SimpleNamespace()
    mobile(hub, moment)
    midnight = moment.replace(hour=0).timestamp()
    history = {
        # The first row is the state at midnight: yesterday's totals, never today's.
        "sensor.activa": [(midnight, "900"), (midnight + 9 * 3600, "30"), (midnight + 17 * 3600, "200")],
        "sensor.exercise": [(midnight, "60"), (midnight + 19 * 3600, "45")],
    }
    hub.state_changes = AsyncMock(return_value=history)
    hub.health_states["sensor.activa"].update(
        s="500", lc=moment.replace(hour=19).isoformat(), a={"unit_of_measurement": "kcal"}
    )
    journal = Journal(":memory:")
    workouts = nutrition.companion.workouts
    assert not await workouts(journal, hub, moment)
    nutrition.companion.sync(journal, hub, moment)
    assert await workouts(journal, hub, moment)
    assert not await workouts(journal, hub, moment)
    (row,) = [r for r in journal.rows(AITOR) if "workoutKcal" in r]
    assert row["day"] == moment.date().isoformat() and row["workoutMinutes"] == 45
    assert 200 < row["workoutKcal"] < 300
    hub.connected = False
    assert not await workouts(journal, hub, moment)
    journal.db.close()


async def test_yesterdays_totals_repeated_after_a_restart_are_not_a_workout_today():
    moment = NOW.replace(hour=9)
    hub = SimpleNamespace()
    mobile(hub, moment)
    midnight = moment.replace(hour=0).timestamp()
    # Home Assistant restarts at 07:00, before the phone sends anything of today.
    restart = midnight + 7 * 3600
    history = {
        "sensor.activa": [(midnight, "498"), (restart, "unavailable"), (restart + 20, "498")],
        "sensor.exercise": [(midnight, "46"), (restart, "unavailable"), (restart + 20, "46")],
    }
    hub.state_changes = AsyncMock(return_value=history)
    for entity, value in (("sensor.activa", "498"), ("sensor.exercise", "46")):
        hub.health_states[entity].update(s=value, lc=moment.replace(hour=7, minute=0, second=20).isoformat())
    journal = Journal(":memory:")
    nutrition.companion.sync(journal, hub, moment)
    assert not await nutrition.companion.workouts(journal, hub, moment)
    assert not [r for r in journal.rows(AITOR) if "workoutKcal" in r]
    # The phone's first totals of today replace them, and a real workout still counts.
    for entity, first, later in (("sensor.activa", "20", "320"), ("sensor.exercise", "0", "40")):
        history[entity] += [(midnight + 7.5 * 3600, first), (midnight + 8.75 * 3600, later)]
        hub.health_states[entity].update(s=later, lc=moment.replace(hour=8, minute=45).isoformat())
    assert await nutrition.companion.workouts(journal, hub, moment)
    (row,) = [r for r in journal.rows(AITOR) if "workoutKcal" in r]
    assert row["workoutMinutes"] == 40
    journal.db.close()


async def test_a_workout_the_phone_sent_only_in_part_is_asked_for_and_told():
    """The real 27 December: the last sync came 26 minutes into the workout, the next one after midnight."""
    companion = nutrition.companion
    moment = NOW.replace(hour=23, minute=39)
    midnight = moment.replace(hour=0, minute=0)
    hub = SimpleNamespace()
    mobile(hub, moment)
    phone = next(iter(hub.states[AITOR]["a"]["device_trackers"])).removeprefix("device_tracker.")
    hub.notify_services = AsyncMock(return_value=[f"notify.mobile_app_{phone}"])
    hub.call_service = AsyncMock()

    def sent(*rows):
        return [((midnight + timedelta(hours=h, minutes=m)).timestamp(), str(v)) for h, m, v in rows]

    active = [(0, 0, 403), (1, 11, 16), (9, 30, 49), (10, 42, 56), (12, 21, 76), (13, 52, 99), (21, 55, 100)]
    history = {
        "sensor.activa": sent(*active, (22, 27, 273)),
        "sensor.exercise": sent((0, 0, 23), (13, 52, 1), (22, 27, 27)),
    }
    hub.state_changes = AsyncMock(return_value=history)
    for entity, value in (("sensor.activa", "273"), ("sensor.exercise", "27")):
        hub.health_states[entity].update(s=value, lc=moment.replace(hour=22, minute=27).isoformat())
    hub.health_states["sensor.activa"]["a"] = {"unit_of_measurement": "kcal"}
    journal = Journal(":memory:")
    companion.sync(journal, hub, moment)
    assert await companion.workouts(journal, hub, moment)

    def kept():
        (row,) = [r for r in journal.rows(AITOR) if "workoutKcal" in r]
        return row

    assert (kept()["workoutMinutes"], kept()["workoutCut"]) == (26, "22:27")
    assert not await companion.remind(journal, hub, moment)
    assert await companion.remind(journal, hub, moment + timedelta(minutes=1))
    assert hub.call_service.await_args.args[:2] == ("notify", f"mobile_app_{phone}")
    # The forecast knows nothing of that day's movement until the session is written by hand.
    day = moment.date()
    moved = dict(kind="energy", day=day.isoformat(), active=273)
    assert "active" not in forecast.aggregate([*journal.rows(AITOR), moved], True)[day]
    session = dict(kind="workout", day=day.isoformat(), minutes=80, kcal=kept()["workoutKcal"] + 300)
    assert forecast.aggregate([*journal.rows(AITOR), moved, session], True)[day]["active"] == 573

    # After midnight the new day's totals say nothing of yesterday, which stays marked. Lost history takes nothing away.
    late = moment + timedelta(hours=2)
    history["sensor.activa"] += sent((25, 25, 2))
    for entity, value in (("sensor.activa", "2"), ("sensor.exercise", "27")):
        hub.health_states[entity].update(s=value)
    hub.health_states["sensor.activa"].update(lc=late.isoformat())
    before = kept()
    assert not await companion.workouts(journal, hub, late, back=1)
    hub.state_changes = AsyncMock(return_value={})
    assert not await companion.workouts(journal, hub, late, back=1)
    assert kept() == before

    # Had the rest arrived in time, there would be nothing to ask.
    history["sensor.activa"] = sent(*active, (22, 27, 273), (23, 30, 700), (23, 38, 705))
    history["sensor.exercise"] = sent((0, 0, 23), (13, 52, 1), (22, 27, 27), (23, 30, 85))
    hub.state_changes = AsyncMock(return_value=history)
    assert await companion.workouts(journal, hub, late, back=1)
    assert kept()["workoutMinutes"] == 84 and "workoutCut" not in kept()
    assert not await companion.remind(journal, hub, moment + timedelta(minutes=5))
    journal.db.close()


def test_label_serving_becomes_the_default_amount():
    serving_grams = foods.serving_grams
    assert serving_grams("33") == 33
    assert serving_grams(12.25) == 12.2
    assert serving_grams(None) is None
    assert serving_grams("1 bar") is None
    assert serving_grams(0) is None
    assert serving_grams(5000) is None


def mirror_scan(image, front="d" * 32, side="e" * 32):
    return {
        "kind": "measure",
        "day": MEAL["day"],
        "scene": 1,
        "paired": bool(side),
        "waistWidth": 30,
        "photos": [front, side] if side else [front],
        "images": [image, image] if side else [image],
        "photoLines": [{"waist": [0.2, 0.6, 0.8, 0.6, 30]}, {"waist": [0.3, 0.6, 0.7, 0.6, 20]}][: 2 if side else 1],
    }


async def test_mirror_photos_are_kept_privately_for_their_owner_only(api, tmp_path):
    picture = io.BytesIO()
    Image.new("RGB", (480, 640), "gray").save(picture, "JPEG")
    image = "data:image/jpeg;base64," + base64.b64encode(picture.getvalue()).decode()
    assert (await api.post())["album"]
    await api.post("keepPhysique", image=image, side="frente", status=400)
    assert not (tmp_path / "physique").exists()
    row = mirror_scan(image)
    key = "a" * 32
    await api.post("autosave", key=key, row=row)
    await api.post("autosave", key=key, row=row)
    album = tmp_path / "physique" / "geraitor"
    names = sorted(p.name for p in album.iterdir())
    assert len(names) == 2 and all(n.startswith(MEAL["day"]) and n.endswith(".jpg") for n in names)
    assert sum("_frente" in n for n in names) == 1 and sum("_perfil" in n for n in names) == 1
    assert {p.stat().st_mode & 0o777 for p in album.iterdir()} == {0o600}
    assert album.stat().st_mode & 0o777 == 0o700
    assert (album / names[0]).read_bytes() == picture.getvalue()
    assert "physique" not in json.dumps(await api.post())
    png = io.BytesIO()
    Image.new("RGB", (480, 640)).save(png, "PNG")
    fake = "data:image/jpeg;base64," + base64.b64encode(png.getvalue()).decode()
    for bad in [
        {"images": [image, fake], "photos": ["f" * 32, "1" * 32]},
        {"images": [image, "x"]},
        {"images": [image]},
        {"paired": False},
        {"photos": ["d" * 32, "d" * 32]},
        {"photos": ["../", "e" * 32]},
        {"photoLines": []},
        {"photoLines": [{"waist": [0, 0, 2, 1, 25]}, row["photoLines"][1]]},
        {"waistWidth": 0},
        {"waistWidth": 45},
        {"kind": "meal"},
    ]:
        await api.post("autosave", key=key, row=row | bad, status=400)
    assert sorted(p.name for p in album.iterdir()) == names
    saved = (await api.post())["entries"][0]
    assert saved["photoLines"] == row["photoLines"] and "images" not in saved
    api.viewer.return_value = Viewer(person=GERARD)
    assert not (await api.post(person=GERARD))["album"]
    await api.post("autosave", GERARD, status=403, key=key, row=row)
    assert not (tmp_path / "physique" / "gerard").exists()


async def test_autosave_updates_one_personal_block_and_never_returns_the_diary(api):
    key = "c" * 32
    first = await api.post("autosave", key=key, row=MEAL)
    assert first == {"id": "draft-" + key}
    assert await api.post("autosave", key=key, row=MEAL) == first
    changed = MEAL | {"slot": "Cena", "name": "Cena"}
    assert await api.post("autosave", key=key, row=changed) == first
    assert (await api.post())["entries"][0]["slot"] == "Cena"
    await api.post("autosave", key=key, row=changed | first | {"parts": []}, status=400)
    await api.post("autosave", key=key, row={"kind": "delete", **first}, status=400)
    await api.post("autosave", key="bad", row=MEAL, status=400)
    await api.post("autosave", key=key, row={"kind": "measure", "weight": 70, "day": MEAL["day"]}, status=400)
    api.viewer.return_value = Viewer(person=GERARD)
    await api.post("autosave", GERARD, key=key, row=changed | first, status=400)
    api.viewer.return_value = Viewer(person=AITOR)
    assert len((await api.post())["entries"]) == 1
    assert await api.post("removePhotoMeal", **first) == {"deleted": True}
    assert (await api.post())["entries"] == []


async def test_same_day_scan_retake_and_deletion_leave_other_sessions_and_both_photos(api, tmp_path):
    picture = io.BytesIO()
    Image.new("RGB", (240, 320), "gray").save(picture, "JPEG")
    image = "data:image/jpeg;base64," + base64.b64encode(picture.getvalue()).decode()
    key = "a" * 32
    row = mirror_scan(image) | {"shoulderSpan": 40, "definition": 0}
    first = await api.post("autosave", key=key, row=row)
    row = mirror_scan(image, front="f" * 32, side=None) | {"shoulderSpan": 40, "definition": 5.2}
    await api.post("autosave", key=key, row=row | first)
    await api.post("autosave", key=key, row=row | first | {"definition": 11}, status=400)
    other = mirror_scan(image, front="1" * 32, side=None) | {"definition": 0}
    await api.post("autosave", key="b" * 32, row=other)
    files = list((tmp_path / "physique" / "geraitor").glob("*.jpg"))
    assert {p.stem.split("-")[-1] for p in files} == {"f" * 32, "1" * 32}
    entries = (await api.post())["entries"]
    assert [r["definition"] for r in entries] == [5.2, 0]
    assert entries[0]["shoulderSpan"] == 40
    await api.post("removePhotoMeal", **first, status=400)
    result = await api.post("save", row={"kind": "delete", **first})
    assert result["entries"] == entries[1:]
    assert len(list((tmp_path / "physique" / "geraitor").glob("*.jpg"))) == 2


async def test_replacing_only_the_profile_keeps_the_front_and_rolls_back_a_failed_update(api, tmp_path):
    picture = io.BytesIO()
    Image.new("RGB", (240, 320), "gray").save(picture, "JPEG")
    image = "data:image/jpeg;base64," + base64.b64encode(picture.getvalue()).decode()
    key = "a" * 32
    first = await api.post("autosave", key=key, row=mirror_scan(image))
    album = tmp_path / "physique" / "geraitor"
    front = next(album.glob("*_frente-*.jpg"))
    old = next(album.glob("*_perfil-*.jpg"))
    newer = mirror_scan(image, side="b" * 32) | first
    await api.post("autosave", key=key, row=newer | {"images": [image, "broken"]}, status=400)
    assert set(album.iterdir()) == {front, old}
    await api.post("autosave", key=key, row=newer)
    assert set(album.iterdir()) == {front, next(album.glob("*_perfil-" + "b" * 32 + ".jpg"))}
    assert (await api.post())["entries"][0]["photos"] == newer["photos"]


async def test_measure_photos_are_linked_listed_and_served_only_to_their_owner(api, tmp_path):
    picture = io.BytesIO()
    Image.new("RGB", (480, 640), "gray").save(picture, "JPEG")
    image = "data:image/jpeg;base64," + base64.b64encode(picture.getvalue()).decode()
    front, side = "d" * 32, "e" * 32
    today = datetime.now(ZONE).date().isoformat()
    scan = mirror_scan(image, front, side) | {"day": today, "definition": 4.2, "definitionV": 2}
    await api.post("autosave", key="a" * 32, row=scan)
    origin = {"Origin": str(api.client.make_url("/"))}
    response = await api.client.get(nutrition.BASE + "/photos", params={"day": today}, headers=origin)
    listed = (await response.json())["photos"]
    assert "no-store" in response.headers["Cache-Control"]
    assert [p["side"] for p in listed] == ["frente", "perfil"] and {p["key"] for p in listed} == {front, side}
    served = await api.client.get(nutrition.BASE + "/photos/" + listed[0]["name"], headers=origin)
    assert served.status == 200 and await served.read() == picture.getvalue()
    for name in ["../nutrition.sqlite3", "x.jpg", listed[0]["name"].replace("frente", "perfil", 1) + "x"]:
        bad = await api.client.get(nutrition.BASE + "/photos/" + name, headers=origin)
        assert bad.status in (400, 404)
    missing = await api.client.get(nutrition.BASE + "/photos/2026-01-01_120000_frente.jpg", headers=origin)
    assert missing.status == 404
    assert (await api.client.get(nutrition.BASE + "/photos", params={"day": "nope"}, headers=origin)).status == 400
    cross = await api.client.get(
        nutrition.BASE + "/photos/" + listed[0]["name"], headers={"Origin": "https://elsewhere.example"}
    )
    assert cross.status == 403
    saved = (await api.post())["entries"][-1]
    assert saved["photos"] == [front, side] and saved["definitionV"] == 2
    for photos in [["x"], [front] * 3, "abc"]:
        await api.post("save", row=scan | {"photos": photos}, status=400)
    goal = {
        "kind": "config",
        "physique": {"goals": {"vtaper": 1.6, "belly": -0.5}, "level": 4.5, "since": today, "base": {"vtaper": 1.3}},
    }
    stored = next(r for r in (await api.post("save", row=goal))["entries"] if r["kind"] == "config")
    assert stored["physique"] == {
        "level": 4.5,
        "goals": {"vtaper": 1.6, "belly": -0.5},
        "base": {"vtaper": 1.3},
        "since": today,
    }
    await api.post("save", row={"kind": "config", "physique": {"goals": {"vtaper": 9}}}, status=400)
    await api.post("save", row={"kind": "config", "physique": {"level": 10}}, status=400)
    api.viewer.return_value = Viewer(person=GERARD)
    other = await api.client.get(nutrition.BASE + "/photos/" + listed[0]["name"], headers=origin)
    assert other.status == 403
    assert (await api.client.get(nutrition.BASE + "/photos", params={"day": today}, headers=origin)).status == 403


async def test_precision_queue_encrypted_isolated_idempotent_and_serial(api):
    import asyncio

    from nacl.public import Box, PrivateKey, PublicKey

    secret = PrivateKey.generate()
    target = SimpleNamespace(vision_key=bytes(secret.public_key).hex())
    go = asyncio.Event()
    entered = asyncio.Event()
    jobs = []

    async def compute(worker, envelope, progress):
        assert worker is target
        assert set(envelope) == {"sender", "message"}
        box = Box(secret, PublicKey(bytes.fromhex(envelope["sender"])))
        job = json.loads(box.decrypt(base64.b64decode(envelope["message"])))
        assert b"Exif" not in base64.b64decode(job["frames"][0])
        assert job["kind"] == "body" and "person" not in job
        jobs.append(job)
        progress("gpu")
        entered.set()
        await go.wait()
        return base64.b64encode(box.encrypt(b'{"result":{"masks":[null]}}')).decode()

    api.box.pcs = SimpleNamespace(vision_target=lambda: target, compute=compute)
    assert (await api.post("camera"))["worker"]
    image = io.BytesIO()
    Image.new("RGB", (240, 240), "blue").save(image, "JPEG", exif=b"Exif\0\0")
    data = {"kind": "body", "points": [[[0.45, 0.65]]], "frames": [base64.b64encode(image.getvalue()).decode()]}
    key = "a" * 32
    await api.post("precision", key=key, **data)
    await asyncio.wait_for(entered.wait(), 1)
    assert (await api.post("precision", key=key, **data))["stage"] == "gpu"
    assert (await api.post("precision", key="b" * 32, preview=True, **data))["stage"] == "queued"
    assert len(jobs) == 1
    api.viewer.return_value = Viewer(person=GERARD)
    await api.post("progress", GERARD, key=key, status=403)
    await api.post("precision", GERARD, key=key, status=403, **data)
    assert "worker" not in await api.post("camera", GERARD)
    api.viewer.return_value = Viewer(person=AITOR)
    go.set()
    for _ in range(30):
        await asyncio.sleep(0.01)
        if (await api.post("progress", key="b" * 32))["stage"] == "done":
            break
    assert len(jobs) == 2
    assert [job["preview"] for job in jobs] == [False, True]
    assert await api.post("progress", key=key) == {"stage": "done", "masks": [None]}
    assert not api.ai.structured.called
    assert (await api.post())["entries"] == []


def test_one_bounded_prompt_group_for_all_visible_pieces():
    props = vision.prompt(True, True)[1]["properties"]["items"]["items"]["properties"]
    assert props["pieces"]["maxItems"] == 15
    parts = [{"x": n * 5, "y": 45} for n in range(1, 9)]
    anchors = piece_points(parts[0] | {"pieces": [None, {"x": 100}, {"x": 5.2, "y": 45}, *parts]})
    assert anchors == [[n * 5 / 100, 0.45] for n in range(1, 9)]
    assert not piece_points(dict(x=0, y=0, pieces=[]))
    assert piece_points(dict(x=50, y=33)) == [[0.5, 0.33]]
    # Percentages are bounded in the schema itself, so a model thinking in pixels cannot send them.
    assert props["x"] == {"type": "number", "minimum": 0, "maximum": 100}
    assert props["pieces"]["items"]["properties"]["y"]["maximum"] == 100
    assert props["group"]["enum"] == list(vision.GROUPS)
    assert "group" not in vision.prompt(True)[1]["properties"]["items"]["items"]["properties"]


def test_a_food_without_an_outline_keeps_its_share_of_the_plate():
    items = [
        {"share": 40, "group": "proteina", "x": 20, "y": 30},
        {"share": 40, "group": "hidratos", "x": 60, "y": 30},
        {"share": 20, "group": "verdura", "x": 40, "y": 70},
        {"share": 0, "group": "grasa", "x": 0, "y": 0},
    ]
    drawn = {0: {"share": 0.75, "area": 0.3, "model": "SAM 3.1"}, 1: {"share": 0.25, "model": "SAM 2.1"}}
    found = compute.composition(items, drawn)
    assert [zone and zone["share"] for zone in found["zones"]] == [0.6, 0.2, 0.2, None]
    assert found["zones"][2] == {"share": 0.2, "estimated": True, "point": [0.4, 0.7]}
    assert found["groups"] == ["proteina", "hidratos", "verdura", "grasa"]
    # Without the PC every share is the model's reading; an older answer has outlines only.
    assert [z and z["share"] for z in compute.composition(items, {})["zones"]] == [0.4, 0.4, 0.2, None]
    bare = [{"share": 0, "group": "x"}, {}]
    assert [z["share"] for z in compute.composition(bare, drawn)["zones"]] == [0.75, 0.25]
    assert compute.composition(bare, {}) == {}


def test_what_the_reader_saw_is_bounded_before_it_reaches_the_pc():
    assert compute.surface_shares([{"share": 30}, {"share": 10}, {"share": -4}, {"share": True}, None]) == [
        0.75,
        0.25,
        0,
        0,
        0,
    ]
    assert compute.item_box({"box": {"left": 10, "top": 20, "right": 60, "bottom": 80}}) == [0.1, 0.2, 0.6, 0.8]
    for box in (None, {}, {"left": 60, "top": 0, "right": 10, "bottom": 50}, dict.fromkeys(["left"], 5)):
        assert compute.item_box({"box": box}) is None
    assert compute.reason(TimeoutError()) == "silent"
    assert compute.reason(ValueError("the PC did not wake up")) == "asleep"
    assert compute.reason(ValueError("bad")) == "failed"


def test_found_plate_and_shares_reach_the_browser_only_when_well_formed():
    region = {"area": 0.2, "share": 0.42, "pieces": 2, "outside": True, "mask": "private"}
    assert zone_info(region) == {"area": 0.2, "model": None, "share": 0.42, "pieces": 2, "outside": True}
    outline = [[i / 10, 0.5] for i in range(10)]
    rim = {"x": 50, "y": 140, "width": 80, "ratio": 91.234, "angle": -120}
    assert plate_info({"kind": "bowl", "rim": rim, "outline": outline, "cover": 0.4}) == {
        "kind": "bowl",
        "rim": {"x": 50, "y": 100, "width": 80, "ratio": 91.23, "angle": -90},
        "outline": outline,
    }
    assert plate_info({"kind": "table"}) is None and plate_info(None) is None
    assert plate_info({"kind": "plate", "rim": {"x": 1}, "outline": outline[:4]}) == {"kind": "plate"}
    assert "outline" not in plate_info({"kind": "tray", "outline": [[1.5, 0.2]] * 10})


def test_segmented_volume_respects_net_and_fixed_mass():
    item = dict(ndb=9040, name="Plátano", grams=100, low=55, high=160, areaFraction=0.3, heightRatio=0.05, density=1)
    raw = {"items": [item, dict(item, weighed=True)], "scaleVisible": True, "note": "", "dish": "Fruta"}
    regions = {0: {"area": 0.31, "ml": 120}, 1: {"area": 0.32, "ml": 123}}
    free, fixed = vision.estimates(raw, True, 20, True, [], regions=regions)["parts"]
    assert free["ml"] == 120 and "DA3" in free["method"] and free["grams"] > 100
    assert fixed["grams"] == 100 and "ml" not in fixed
    assert "disputed" not in zone_info(regions[0])
    assert not zone_info(regions[0] | {"otherMl": 110})["disputed"]
    disputed = regions[0] | {"otherMl": 80, "mask": "private"}
    assert zone_info(disputed) == {"area": 0.31, "volume": 120, "other": 80, "disputed": True, "model": None}
    partial = regions[0] | {"pieces": 4, "partial": True}
    assert zone_info(partial)["pieces"] == 4 and zone_info(partial)["partial"]
    assert vision.estimates(raw, True, 20, True, [], regions={0: partial}) == vision.estimates(raw, True, 20, True, [])
    fallback = vision.estimates(raw, True, 20, True, [], regions={0: disputed})
    assert fallback["parts"] == vision.estimates(raw, True, 20, True, [])["parts"]
    free, fixed = vision.estimates(raw, True, 20, True, [], 207, regions)["parts"]
    assert (free["grams"], fixed["grams"]) == (107, 100)
    assert "ml" not in vision.estimates(raw, True, None, True, [], regions=regions)["parts"][0]


@pytest.mark.parametrize("available", [True, False])
async def test_real_queue_meal_uses_only_two_cloud_views_and_falls_back_when_pc_busy(api, available):
    import asyncio

    from nacl.public import Box, PrivateKey, PublicKey

    secret = PrivateKey.generate()
    target = SimpleNamespace(vision_key=bytes(secret.public_key).hex())
    jobs = []

    async def compute(worker, envelope, progress):
        box = Box(secret, PublicKey(bytes.fromhex(envelope["sender"])))
        job = json.loads(box.decrypt(base64.b64decode(envelope["message"])))
        jobs.append(job)
        value = (
            {"regions": [{"area": 0.31, "ml": 120, "model": "SAM 3.1", "mask": "sample"}], "relief": "A" * 27648}
            if available
            else {"busy": True, "why": "memory"}
        )
        return base64.b64encode(box.encrypt(json.dumps({"result": value}).encode())).decode()

    api.box.pcs = SimpleNamespace(vision_target=lambda: target, compute=compute)
    photos = []
    for i in range(5):
        buf = io.BytesIO()
        frame = Image.new("RGB", (300, 300), "yellow")
        frame.paste("red", (40, 30 + 20 * i, 260, 240))
        frame.save(buf, "JPEG")
        photos.append(base64.b64encode(buf.getvalue()).decode())
    api.ai.structured.return_value = {
        "dish": "Fruta",
        "note": "",
        "scaleVisible": True,
        "flatPlate": True,
        "items": [
            dict(
                ndb=9040,
                name="Plátano",
                grams=100,
                low=55,
                high=160,
                areaFraction=0.3,
                heightRatio=0.05,
                density=1,
                x=43,
                y=52,
                pieces=[dict(x=60, y=52)],
            )
        ],
    }
    key = "e" * 32
    rims = [dict(x=50, y=50, ratio=ratio, width=95, angle=0, support=95) for ratio in [99, 57]]
    await api.post("precision", kind="meal", key=key, photos=photos[:2], extra=photos[2:], diameter=20, rims=rims)
    for _ in range(50):
        state = await api.post("progress", key=key)
        if state["stage"] == "done":
            break
        await asyncio.sleep(0.01)
    assert state["stage"] == "done"
    cloud = api.ai.structured.await_args.kwargs["image"].split(",")[1]
    assert Image.open(io.BytesIO(base64.b64decode(cloud))).size == (600, 300)
    assert len(jobs) == 1 and len(jobs[0]["frames"]) == 5 and jobs[0]["points"] == [[0.43, 0.52]]
    if available:
        assert jobs[0]["pieces"] == [[[0.43, 0.52], [0.6, 0.52]]]
        assert state["rim"]["width"] == 95 and "rim" not in state["draft"]
        assert len(state["relief"]) == 27648 and "relief" not in state["draft"]
        assert state["draft"]["parts"][0]["method"] == "SAM 3.1 + DA3"
        assert state["draft"]["parts"][0]["ml"] == 120 and state["masks"] == ["sample"]
    else:
        assert "memoria libre" in state["draft"]["note"] and "memoria libre" in state["pc"] and state["masks"] == []
    assert (await api.post())["entries"] == []


async def test_profiles_for_calibration_are_private_and_independent(api):
    row = dict(
        kind="config",
        plate=26,
        plate2=19,
        mirror1W=50,
        mirror1H=118,
        handCm=18.4,
        alegia=dict(plate=28, plate3=13, mirror2W=60, mirror2H=153, handCm=15, other="ignored"),
    )
    await api.post("save", row=row)
    camera = await api.post("camera")
    assert camera["place"] == "away" and camera["plate"] == 26 and camera["plates"] == [19]
    assert camera["alegia"] == dict(plate=28, plates=[13]) and camera["handCm"] == 18.4
    assert "mirror" not in str(camera)
    saved = (await api.post())["entries"][0]
    assert saved["mirror1W"] == 50 and saved["alegia"]["mirror2H"] == 153
    assert "handCm" not in saved["alegia"]
    assert "alegia" not in str(await api.post("summary"))
    for bad in [{"mirror1H": 120}, {"plate3": 500}, False]:
        await api.post("save", row=row | {"alegia": bad}, status=400)
    await api.post("save", row=row | {"handCm": -1}, status=400)
    api.viewer.return_value = Viewer(person=GERARD)
    other = await api.post("camera", GERARD)
    assert "alegia" not in other and "handCm" not in other


def test_suggest_profile_uses_fresh_owner_only_without_disclosing_a_location(monkeypatch):
    from atalaya_server.nutrition import places

    now = NOW.timestamp()
    monkeypatch.setattr(places.time, "time", lambda: now)
    current = {"people": {AITOR: {"where": "away", "via": "gps"}, GERARD: {"where": "home", "via": "wifi"}}}
    fix = dict(**places.ALEGIA, accuracy=35, at=now)
    hub = SimpleNamespace(states={}, presence=SimpleNamespace(current=current, browser_fixes={GERARD: fix}))
    assert places.suggest(hub, AITOR) == "away"
    hub.presence.browser_fixes[AITOR] = fix
    assert places.suggest(hub, AITOR) == "alegia"
    for change in ({"accuracy": 900}, {"at": now - 1000}, {"longitude": -2.28}):
        hub.presence.browser_fixes[AITOR] = fix | change
        assert places.suggest(hub, AITOR) == "away"
    current["people"][AITOR] = {"where": "home", "via": "wifi"}
    assert places.suggest(hub, AITOR) == "home"
    hub.presence.browser_fixes.clear()
    current["people"][AITOR] = {"where": "home", "via": "ha"}
    assert places.suggest(hub, AITOR) == "away"
    hub.states = {
        AITOR: {"a": {"device_trackers": ["device_tracker.phone"]}},
        "device_tracker.phone": {
            "s": "not_home",
            "lu": NOW.isoformat(),
            "a": dict(**places.ALEGIA, source_type="gps", gps_accuracy=25),
        },
    }
    assert places.suggest(hub, AITOR) == "alegia"
    assert (
        entry(dict(kind="measure", day="2025-01-19", scene=2, place="alegia", waist=82), True, NOW)["place"] == "alegia"
    )


async def test_meal_images_compressed_linked_private_retried_and_removed(api, tmp_path):
    photos = []
    for color in ("red", "green"):
        img = Image.new("RGB", (1500, 1000), color)
        img.paste("yellow", (320, 200, 1200, 850))
        buf = io.BytesIO()
        img.save(buf, "JPEG", exif=b"Exif\0\0")
        photos.append(base64.b64encode(buf.getvalue()).decode())
    api.ai.structured.return_value = {
        "dish": "Fruta",
        "note": "",
        "scaleVisible": False,
        "items": [
            dict(ndb=9040, name="Plátano", grams=100, low=90, high=110, areaFraction=0, heightRatio=0, density=0)
        ],
    }
    metadata = dict(source="file", taken="2023-04-05T13:15:16+02:00", latitude=43.10025, longitude=-2.09931)
    result = await api.post("analyse", photos=photos, photoInfo=[metadata, dict(source="file")])
    assert "43.10025" not in repr(api.ai.structured.await_args)
    ids = result["draft"]["mealPhotos"]
    assert len(set(ids)) == 2
    url = nutrition.BASE + "/meal-photos/" + ids[0]
    assert (await api.client.get(url)).status == 404
    row = MEAL | result["draft"]
    key = "f" * 32
    saved = await api.post("autosave", key=key, row=row)
    assert await api.post("autosave", key=key, row=row) == saved
    assert (await api.post("save", row=MEAL | saved))["entries"][0]["mealPhotos"] == ids
    assert "mealPhotos" not in str(await api.post("summary"))
    assert "43.10025" not in str(await api.post())
    info = await api.client.get(url + "/info")
    assert info.status == 200 and "no-store" in info.headers["Cache-Control"]
    details = await info.json()
    assert details["taken"] == metadata["taken"] and details["latitude"] == metadata["latitude"]
    assert details["locationSource"] == "exif"
    other = await (await api.client.get(nutrition.BASE + "/meal-photos/" + ids[1] + "/info")).json()
    assert "registered" in other and "latitude" not in other and "taken" not in other
    for photo in ids:
        response = await api.client.get(nutrition.BASE + "/meal-photos/" + photo)
        assert response.status == 200 and "no-store" in response.headers["Cache-Control"]
        raw = await response.read()
        assert len(raw) <= 96 * 1024 and b"Exif" not in raw
        assert Image.open(io.BytesIO(raw)).size == (768, 512)
    with Journal(tmp_path / "nutrition.sqlite3").db as db:
        assert db.execute("SELECT COUNT(*) FROM meal_photos").fetchone()[0] == 2
    assert (await api.client.get(url, headers={"Sec-Fetch-Site": "cross-site"})).status == 403
    api.viewer.return_value = Viewer(person=GERARD)
    assert (await api.client.get(url)).status == 403
    assert (await api.client.get(url + "/info")).status == 403
    api.viewer.return_value = Viewer(person=AITOR)
    await api.post("save", row=MEAL | {"mealPhotos": ["a" * 32]}, status=400)
    await api.post("save", row={"kind": "delete", **saved})
    assert (await api.client.get(url)).status == 404
    await api.post("save", row=row)
    assert (await api.client.get(url)).status == 200
    assert (await (await api.client.get(url + "/info")).json())["taken"] == metadata["taken"]


def test_catalogue_size_cap_for_detailed_meal_photos():
    noise = Image.effect_noise((1152, 1152), 120).convert("RGB")
    assert len(vision.compact(noise)) <= 96 * 1024


def test_live_metadata_does_not_assign_current_gps_to_imports_or_stale_captures(monkeypatch):
    from atalaya_server.nutrition import places

    now = NOW.timestamp()
    monkeypatch.setattr(places.time, "time", lambda: now)
    fix = dict(**places.ALEGIA, accuracy=33, at=now - 20)
    presence = SimpleNamespace(current={"people": {}}, browser_fixes={AITOR: fix})
    hub = SimpleNamespace(states={}, presence=presence)
    fresh = {"source": "camera", "taken": NOW.isoformat()}
    live, imported = places.photo_information(hub, AITOR, [fresh, {"source": "file", "taken": "invalid"}], NOW)
    assert live["locationSource"] == "presence" and live["place"] == "alegia" and live["accuracy"] == 33
    assert "taken" not in imported and "latitude" not in imported
    older = dict(fresh, taken=(NOW - timedelta(days=1)).isoformat())
    stale, invalid = places.photo_information(
        hub, AITOR, [older, {"source": "file", "latitude": 91, "longitude": 3}], NOW
    )
    assert "latitude" not in stale and "place" not in stale and "latitude" not in invalid


async def test_auto_maintenance_and_day_tags(api):
    plan = dict(kind="config", adaptive=True, autoBase=True, adult=True, height=180, target=75, pace=0.25)
    await api.post("autosave", key="c" * 32, row=plan)
    await api.post("save", row=plan | {"adult": False}, status=400)
    day = (datetime.now(ZONE) - timedelta(days=1)).date().isoformat()
    event = dict(kind="event", day=day, tags=["party", "drinks", "party"], note="Cena privada")
    result = await api.post("save", row=event)
    saved = next(x for x in result["entries"] if x["kind"] == "event")
    assert saved["tags"] == ["party", "drinks"]
    summary = await api.post("summary")
    assert summary["entries"][0]["autoBase"] and "base" not in summary["entries"][0]
    assert "Cena privada" not in str(summary) and "party" not in str(summary)
    for bad in [{"tags": []}, {"tags": ["bogus"]}, {"note": "x" * 251}]:
        await api.post("save", row=event | bad, status=400)
    changed = await api.post("save", row=event | {"tags": ["late"]})
    assert [r["tags"] for r in changed["entries"] if r["kind"] == "event"] == [["late"]]
    removed = await api.post("save", row={"kind": "delete", "id": saved["id"]})
    assert not any(r["kind"] == "event" for r in removed["entries"])


def test_forecast_learns_from_repeated_events_without_using_notes():
    rows = []
    for n in range(50):
        day = (NOW.date() - timedelta(days=49 - n)).isoformat()
        rows.append(dict(kind="measure", day=day, weight=80.5 if n % 4 == 2 else 80))
        if n % 4 == 1:
            rows.append(dict(kind="event", day=day, tags=["party"], note="private"))
    daily = forecast.aggregate(rows, True)
    result = forecast.replay(daily, NOW.date())[0]
    assert "private" not in str(daily)
    assert result[-1]["factors"]["Fiesta"] > 0
    assert result[-2]["factors"]["Fiesta"] == 0
    assert result[:-1] == forecast.replay(daily, NOW.date() - timedelta(days=1))[0]


async def test_scan_with_both_profiles_keeps_three_distinct_photos_and_lines(api, tmp_path):
    picture = io.BytesIO()
    Image.new("RGB", (240, 320), "gray").save(picture, "JPEG")
    image = "data:image/jpeg;base64," + base64.b64encode(picture.getvalue()).decode()
    row = mirror_scan(image)
    row["photos"].append("c" * 32)
    row["images"].append(image)
    row["photoLines"].append({"waist": [0.3, 0.6, 0.7, 0.6, 21]})
    key = "a" * 32
    await api.post("autosave", key=key, row=row)
    saved = (await api.post())["entries"][0]
    assert saved["photos"] == row["photos"] and saved["photoLines"] == row["photoLines"]
    album = tmp_path / "physique" / "geraitor"
    assert len(list(album.glob("*_perfil-*.jpg"))) == 2
    await api.post("autosave", key=key, row=row | {"images": [image] * 2}, status=400)
    await api.post("autosave", key=key, row=mirror_scan(image))
    assert len(list(album.glob("*_perfil-*.jpg"))) == 1


async def test_optional_basal_saved_and_cleared(api):
    row = dict(kind="config", adult=True, adaptive=True, autoBase=True, basal=1850)
    await api.post("autosave", key="c" * 32, row=row)
    assert (await api.post("summary"))["entries"][0]["basal"] == 1850
    await api.post("save", row={**row, "basal": 999}, status=400)
    assert "basal" not in (await api.post("save", row={**row, "basal": None}))["entries"][0]
    assert "basal" not in config(row, False)


async def test_apple_workouts_import_atomic_private_and_repeatable(api):
    start = int(datetime(2025, 1, 13, 0, 10, tzinfo=ZONE).timestamp() * 1000)
    row = dict(start=start, name="Carrera", minutes=39, kcal=230, route="private", day="2025-01-12")
    await api.post("importWorkouts", workouts=[row, {**row, "minutes": -5}], status=400)
    assert not (await api.post())["entries"]
    result = await api.post("importWorkouts", workouts=[row, row])
    assert result["imported"] == 1
    (record,) = result["entries"]
    assert record["day"] == "2025-01-13" and record["source"] == "Apple"
    assert record["kind"] == "workout" and record["minutes"] == 39 and record["kcal"] == 230
    assert "route" not in record
    assert (await api.post("importWorkouts", workouts=[row]))["imported"] == 0
    api.viewer.return_value = Viewer(person=GERARD)
    await api.post("importWorkouts", person=GERARD, workouts=[row], status=403)


def test_rest_hour_and_daily_apple_activity():
    hub = SimpleNamespace()
    mobile(hub, NOW)
    journal = Journal(":memory:")
    for metric, value, unit in [
        ("distance_walking_running", 2600, "m"),
        ("flights_climbed", 12, "floors"),
        ("apple_stand_hours", 7, "hours"),
        ("basal_energy_burned", 1400, "kcal"),
    ]:
        hub.health_sensors[metric] = ("mine", metric)
        hub.health_states[metric] = {"s": value, "lc": NOW.isoformat(), "a": {"unit_of_measurement": unit}}
    nutrition.companion.sync(journal, hub, NOW)
    rows = {k: v for row in journal.rows(AITOR) for k, v in row.items()}
    assert (rows["distanceKm"], rows["floors"], rows["standHours"], rows["restingHour"]) == (2.6, 12, 7, 12)
    tomorrow = NOW + timedelta(days=1)
    hub.health_states["distance_walking_running"]["lc"] = tomorrow.isoformat()
    result, _ = nutrition.companion.sync(journal, hub, tomorrow)
    assert result["stale"]["exercise"] == NOW.date().isoformat()
    current = [r for r in journal.rows(AITOR) if r["day"] == tomorrow.date().isoformat()]
    assert len(current) == 1 and current[0]["distanceKm"] == 2.6 and "exercise" not in current[0]
    journal.db.close()


async def test_scale_draft_private_no_automatic_save(api):
    image = Image.new("RGB", (480, 300), "black")
    image.paste("white", (50, 50, 430, 250))
    buf = io.BytesIO()
    image.save(buf, "JPEG", exif=b"Exif\x00\x00private")
    photo = base64.b64encode(buf.getvalue()).decode()
    api.ai.structured.return_value = {"reading": "74,85"}
    await api.post("scale", person=GERARD, photo=photo, status=409)
    assert not api.ai.structured.called
    assert await api.post("scale", photo=photo) == {"weight": 74.85}
    sent = api.ai.structured.await_args.kwargs["image"]
    assert b"private" not in base64.b64decode(sent.split(",")[1])
    assert not (await api.post())["entries"]
    for bad in ("", "74.8 lb", "650", "-50", "75 64", None):
        api.ai.structured.return_value = {"reading": bad}
        await api.post("scale", photo=photo, status=400)
    assert not (await api.post())["entries"]


async def test_weight_privacy_and_vacations(api):
    pref = {"kind": "weightPrivacy", "hidden": True}
    await api.post("save", row=pref)
    await api.post("save", row={**pref, "hidden": "false"}, status=400)
    trip = {"kind": "occasion", "name": "Vacaciones", "from": "2025-08-01", "to": "2025-08-10"}
    await api.post("save", row={**trip, "to": "2025-07-31"}, status=400)
    data = await api.post("save", row=trip)
    saved = data["entries"][1]
    assert saved == {**trip, "id": saved["id"]}
    assert (await api.post("summary"))["entries"] == [data["entries"][0]]
    assert (await api.post())["entries"][0]["hidden"]
    await api.post("save", row={**saved, "name": "Viaje"})
    await api.post("save", row={"kind": "delete", "id": saved["id"]})
    data = await api.post("save", row={**pref, "hidden": False})
    assert len(data["entries"]) == 1 and not data["entries"][0]["hidden"]
    api.viewer.return_value = Viewer(person=GERARD)
    assert not (await api.post(person=GERARD))["entries"]
