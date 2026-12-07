"""tado° in the cloud: its day reports, its quota and the heaters it is matched to."""

import time
from datetime import UTC, date, datetime
from zoneinfo import ZoneInfo

from atalaya_server.demo import DemoHub
from atalaya_server.spending import Spending
from atalaya_server.tado import (
    HIGH,
    LOW,
    MEDIUM,
    RESERVE,
    Tado,
    match_rooms,
    pace,
    parse_day_report,
    parse_rate_limit,
    power_level,
    samples_to_segments,
)
from atalaya_server.tools import Toolbox

MADRID = ZoneInfo("Europe/Madrid")


def ts(text: str) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=UTC).timestamp()


def test_a_day_report_gives_when_it_called_for_heat_and_how_hard():
    report = {
        "callForHeat": {
            "timeSeriesType": "dataIntervals",
            "valueType": "callForHeat",
            "dataIntervals": [
                {"from": "2026-12-02T05:00:00.000Z", "to": "2026-12-02T05:40:00.000Z", "value": "NONE"},
                {"from": "2026-12-02T05:40:00.000Z", "to": "2026-12-02T06:10:00.000Z", "value": "HIGH"},
                {"from": "2026-12-02T06:10:00.000Z", "to": "2026-12-02T06:20:00.000Z", "value": "HIGH"},
                {"from": "2026-12-02T06:20:00.000Z", "to": "2026-12-02T07:30:00.000Z", "value": "MEDIUM"},
                {"from": "2026-12-02T07:30:00.000Z", "to": "2026-12-02T08:15:00.000Z", "value": "LOW"},
                {"from": "2026-12-02T08:15:00.000Z", "value": "LOW"},  # broken: left out
            ],
        }
    }
    assert parse_day_report(report) == [
        [ts("2026-12-02T05:40:00"), ts("2026-12-02T06:20:00"), HIGH],  # the two HIGH ones, joined
        [ts("2026-12-02T06:20:00"), ts("2026-12-02T07:30:00"), MEDIUM],
        [ts("2026-12-02T07:30:00"), ts("2026-12-02T08:15:00"), LOW],
    ]
    assert parse_day_report({}) == []


def test_the_heating_power_is_one_of_three_strengths():
    assert [power_level(p) for p in (None, 0, 5, 33, 34, 66, 67, 100)] == [0, 0, LOW, LOW, MEDIUM, MEDIUM, HIGH, HIGH]


def test_samples_hold_until_the_next_one_but_not_across_a_gap():
    samples = [[0.0, LOW], [600.0, LOW], [1200.0, 0.0], [1800.0, HIGH], [9000.0, MEDIUM]]
    assert samples_to_segments(samples, 0.0, 10000.0, gap=900.0) == [
        [0.0, 1200.0, LOW],
        [1800.0, 2700.0, HIGH],  # tado was not asked for two hours: not drawn
        [9000.0, 9900.0, MEDIUM],
    ]


def test_the_quota_is_spread_over_what_is_left_of_the_day():
    assert parse_rate_limit('"perday";r=57;t=1301') == (57, 1301)
    assert parse_rate_limit(None) == (None, None)
    assert pace(None, None, 1) == 20 * 60  # before tado has said
    assert pace(RESERVE + 72, 86400, 1) == 1200  # 72 requests for a day: one every 20 minutes
    assert pace(20000, 86400, 1) == 60  # Auto-Assist: every minute, as often as is worth it
    assert pace(RESERVE + 1, 600, 2) == 660  # too few for a round: wait until they are renewed


def test_a_heater_is_matched_to_its_tado_room():
    assert match_rooms({"climate.calefaccion": ["living_room"]}, {"1": "Salón"}) == {"climate.calefaccion": "1"}
    heaters = {"climate.salon": ["Salón", "Termostato"], "climate.cuarto": ["Dormitorio"]}
    rooms = {"1": "Salon", "2": "Dormitorio", "3": "Baño"}
    assert match_rooms(heaters, rooms) == {"climate.salon": "1", "climate.cuarto": "2"}


def test_the_link_lives_in_its_folder_and_goes_away_with_it(tmp_path):
    tado = Tado(tmp_path)
    assert not tado.linked and tado.describe()["linked"] is False
    tado._took({"access_token": "a", "refresh_token": "r1", "expires_in": 600})
    tado.home_id, tado.rooms = 7, {"1": "Salón"}
    tado._save_account()
    again = Tado(tmp_path)
    assert again.linked and again.refresh_token == "r1" and again.rooms == {"1": "Salón"}
    assert (tmp_path / "account.json").stat().st_mode & 0o077 == 0  # only Atalaya reads it
    again.unlink()
    assert not Tado(tmp_path).linked and not (tmp_path / "account.json").exists()


async def test_a_past_day_is_asked_once_and_kept(tmp_path):
    tado = Tado(tmp_path, MADRID)
    tado.refresh_token, tado.home_id, tado.rooms = "r", 7, {"1": "Salón"}
    asked = []

    async def report(room, day):
        asked.append((room, day))
        return [[1.0, 2.0, HIGH]]

    tado._report = report
    yesterday = date.fromtimestamp(time.time() - 86400)
    assert await tado.day("1", yesterday) == [[1.0, 2.0, HIGH]]
    assert await tado.day("1", yesterday) == [[1.0, 2.0, HIGH]]
    assert len(asked) == 1 and Tado(tmp_path, MADRID).days  # and it is on disk


async def test_spending_takes_the_heating_from_tado_for_the_days_it_has(tmp_path):
    hub = DemoHub()
    toolbox = Toolbox(hub)
    tado = Tado(tmp_path, MADRID)
    tado.refresh_token, tado.home_id, tado.rooms = "r", 7, {"1": "Salón"}
    tado.day_report = False  # yesterday, when the window starts before midnight, is not asked for
    now = time.time()
    # An hour of heating earlier today; in the small hours, squeezed in after midnight (yesterday is not asked for).
    today = datetime.fromtimestamp(now, toolbox.time_zone())
    midnight = today.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    start = max(now - 3 * 3600, midnight)
    told = [[start, max(now - 2 * 3600, (start + now) / 2), MEDIUM]]
    tado.today["1"] = (now, today.date().isoformat(), told)
    spending = Spending(toolbox, tado)
    since = max(now - 4 * 3600, midnight)  # in the small hours yesterday's part would be estimated: keep to today
    [heater] = await spending.heating(since, now)
    assert heater["method"] == "tado" and heater["segments"] == told
    [estimated] = await Spending(toolbox).heating(since, now)
    assert estimated["method"] == "estimated"


async def test_the_page_sees_and_drops_the_link(aiohttp_client, tmp_path):
    from pathlib import Path

    from atalaya_server import assistant_routes
    from atalaya_server.ai import Assistant
    from atalaya_server.app import create_app
    from atalaya_server.mcp import MCPServer

    toolbox = Toolbox(DemoHub())
    tado = Tado(tmp_path)
    tado._took({"access_token": "a", "refresh_token": "r", "expires_in": 600})
    tado.home_name, tado.rooms = "Casa", {"1": "Salón"}
    tado.blocked_until = time.time() + 3600  # the round on start-up asks tado for nothing
    app = create_app(toolbox.hub, static_dir=Path(__file__).resolve().parent.parent / "atalaya" / "web")
    assistant_routes.setup(app, toolbox, Assistant(toolbox, None), MCPServer(toolbox, "token"), tado)
    client = await aiohttp_client(app)
    origin = {"Origin": f"http://{client.host}:{client.port}"}
    answer = await (await client.get("/api/tado", headers=origin)).json()
    assert answer["linked"] and answer["rooms"] == ["Salón"] and "refresh_token" not in answer
    heating = await (await client.get("/api/heating?start=0&end=1", headers=origin)).json()
    assert heating["tado"]["linked"]  # a window it cannot have falls back to the last day
    refused = await client.delete("/api/tado", headers={"Origin": "http://elsewhere.example"})
    assert refused.status == 403 and tado.linked
    answer = await (await client.delete("/api/tado", headers=origin)).json()
    assert not answer["linked"] and not (tmp_path / "account.json").exists()
