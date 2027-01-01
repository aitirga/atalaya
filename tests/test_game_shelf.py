"""The shelf of physical games: what a photo becomes, which prices count and what a year's briefing says."""

import asyncio
import io
import json
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from aiohttp import web
from atalaya_server import assistant_routes, game_prices, game_shelf
from atalaya_server.ai import AssistantError
from atalaya_server.game_prices import DAY
from atalaya_server.viewer import Viewer
from PIL import Image

NOW = 1_798_459_200.0  # 2026-12-28 at noon, UTC
API = game_shelf.API


def picture(size=(400, 300)):
    out = io.BytesIO()
    Image.new("RGB", size, "blue").save(out, "JPEG")
    return out.getvalue()


def game(title="Ico", platform="PlayStation 2", **more):
    box = {"left": 0.1, "top": 0.1, "width": 0.3, "height": 0.8}
    basic = {"title": title, "platform": platform, "region": "PAL", "edition": "", "year": 2002, "state": "complete"}
    return {**basic, "sure": True, "doubt": "", "box": box, **more}


def offer(price, kind="sold", **more):
    basic = {"site": "eBay", "title": f"Ico {price}", "price": price, "currency": "EUR", "kind": kind}
    return {**basic, "url": "https://www.ebay.es/itm/1", "date": "2026-12-20", **more}


def point(value, at=NOW, basis="sold", n=5):
    return {"at": at, "value": value, "low": value, "high": value, "n": n, "basis": basis}


class Model:
    """Answers photos and prices from what the test leaves in it."""

    enabled, model = True, "main"

    def __init__(self):
        self.games, self.offers, self.more, self.asked = [game()], [offer(40), offer(50), offer(60)], False, []

    async def structured(self, instructions, text, _schema, **how):
        photo = instructions == game_prices.IDENTIFY
        self.asked.append((photo, text, how))
        answer = {"games": self.games, "more": self.more} if photo else {"offers": self.offers, "note": "Con manual."}
        if isinstance(answer.get("games", answer.get("offers")), Exception):
            raise self.games if photo else self.offers
        return answer


@pytest.fixture
def shelf(tmp_path):
    clock = SimpleNamespace(now=NOW)
    made = game_shelf.Shelf(tmp_path, Model(), lambda: clock.now)
    made.time, made.zone, made.tell = clock, lambda: UTC, AsyncMock()
    return made


# -- the sums ----------------------------------------------------------------------------------------


def test_only_prices_that_can_be_trusted_count():
    raw = [
        offer(20, currency="USD"),
        offer(20, currency="USD"),  # the same one twice
        offer(30, currency="???"),
        offer(30, url="javascript:alert(1)"),
        offer(30, date="2020-01-01"),  # an old sale
        offer(0),
        offer(30, "shop_pays"),
        offer(45, "asking", date="ayer"),
    ]
    found = game_prices.offers_of({"offers": raw}, NOW)
    assert [(one["price"], one["kind"]) for one in found] == [(18.7, "sold"), (30, "shop_pays"), (45, "asking")]
    # One sale is not enough to go by the sales alone, and what a shop pays never counts.
    assert game_prices.reading(found, NOW)["basis"] == "asking"
    assert game_prices.reading(found, NOW)["value"] == 31.85
    sales = game_prices.reading(
        game_prices.offers_of({"offers": [offer(40), offer(50), offer(99, "asking")]}, NOW), NOW
    )
    assert (sales["basis"], sales["value"], sales["n"]) == ("sold", 45, 2)
    assert game_prices.reading([one for one in found if one["kind"] == "shop_pays"], NOW) is None


def followed(title, *points, **more):
    return {**game_shelf.blank("", points[0]["at"] if points else NOW), "title": title, "status": "ok", **more} | {
        "history": list(points)
    }


def test_a_briefing_compares_each_game_with_itself():
    start, end = NOW, NOW + 365 * DAY
    late = NOW + 200 * DAY
    games = [
        followed("Sube", point(50, NOW - DAY), point(80, late), point(80, late)),
        followed("Baja", point(40, NOW - DAY), point(20, late), point(20, late), keep=True),
        followed("Nuevo", point(100, late)),  # its arrival is not a rise
        followed("Otra base", point(90, NOW - DAY, basis="asking"), point(30, late)),
        followed("Vendido", point(70, NOW - DAY), sold={"price": 65, "at": late}),
        followed("Vendido después", point(10, NOW - DAY), sold={"price": 9, "at": end + DAY}),
        followed("Sin precio"),
        followed("Posterior", point(500, end + DAY)),
    ]
    made = game_prices.briefing(games, start, end)
    assert (made["games"], made["worth"], made["moved"], made["added"]) == (6, 240, 10, 2)
    assert [row["title"] for row in made["up"]] == ["Sube"] and made["up"][0]["before"] == 50
    assert [row["title"] for row in made["down"]] == ["Baja"] and made["sold"] == {"games": 1, "euros": 65}
    assert [row["title"] for row in made["best"]] == ["Nuevo", "Sube", "Otra base", "Vendido después"]
    assert game_prices.briefing([], start, end)["worth"] == 0


def test_dearer_games_are_looked_at_more_often():
    def days(*values):
        history = [point(value) for value in values]
        return (game_prices.again({"history": history}, NOW) - NOW) / DAY

    assert [days(60), days(20), days(5), days()] == [7, 14, 30, 1]
    given_up = {"history": [], "misses": game_prices.MISSES}
    assert game_prices.again(given_up, NOW) == NOW + game_prices.NOT_FOUND_DAYS * DAY


def test_the_ranking_prefers_dear_rising_and_well_backed_games():
    def row(*values, n=5, **more):
        history = [point(value, NOW - (len(values) - i) * DAY, n=n) for i, value in enumerate(values)]
        return {"history": history, "keep": False, "sold": None, "status": "ok", **more}

    still, rising, thin = row(50, 50, 50), row(40, 50, 50), row(50, 50, 50, n=1)
    scores = [game_prices.score(one, NOW) for one in (rising, still, thin)]
    assert scores == sorted(scores, reverse=True) and len(set(scores)) == 3
    for out in (row(), row(50, keep=True), row(50, sold={"price": 1}), row(50, status="review")):
        assert game_prices.score(out, NOW) == 0


# -- photos ------------------------------------------------------------------------------------------


async def test_a_photo_of_several_games_becomes_one_each(shelf, tmp_path):
    shelf.assistant.games = [game(), game("Rez"), game("Rez"), game("¿Okami?", sure=False, doubt="Mira el lomo.")]
    shelf.assistant.more = True
    first = shelf.add(picture())
    assert shelf.describe()["games"][0]["status"] == "reading"
    await shelf.read_waiting()
    assert [(one["title"], one["status"]) for one in shelf.games] == [
        ("Ico", "ok"),
        ("Rez", "ok"),
        ("Rez", "review"),  # another copy, or the same one twice: he says
        ("¿Okami?", "review"),
    ]
    assert shelf.games[0]["id"] == first and shelf.games[2]["twin"] == shelf.games[1]["id"]
    assert shelf.games[3]["doubt"] == "Mira el lomo." and shelf.describe()["unread"]
    assert len({one["photo"] for one in shelf.games}) == 1 and len({one["cover"] for one in shelf.games}) == 4
    with Image.open(tmp_path / shelf.games[0]["cover"]) as cover:
        assert cover.height > cover.width
    # The photo stays while a game shows it.
    for left, one in reversed(list(enumerate(list(shelf.games)))):
        shelf.drop(one)
        assert (tmp_path / one["photo"]).exists() == bool(left)
    assert not list(tmp_path.glob("*.jpg"))
    shelf.games.clear()
    assert not shelf.describe()["unread"]


async def test_a_photo_that_cannot_be_read_waits_for_him(shelf):
    shelf.assistant.games = AssistantError("no")
    shelf.add(picture())
    await shelf.read_waiting()
    assert shelf.games[0]["status"] == "review" and not shelf.games[0]["title"]
    await shelf.look_due()
    assert len(shelf.assistant.asked) == 1  # nothing is spent on its price
    shelf.change(shelf.games[0], {"title": "Ico", "platform": "PlayStation 2"})
    await shelf.look_due()
    assert game_prices.worth(shelf.games[0]["history"]) == 50


async def test_what_was_waiting_survives_a_restart(shelf, tmp_path):
    shelf.add(picture())
    again = game_shelf.Shelf(tmp_path, Model(), lambda: NOW)
    await again.read_waiting()
    assert again.games[0]["title"] == "Ico"


# -- prices ------------------------------------------------------------------------------------------


async def archived(shelf, **more):
    shelf.assistant.games = [game(**more)]
    shelf.add(picture())
    await shelf.read_waiting()
    await shelf.look_due()
    return shelf.games[0]


async def test_a_rise_rings_nowhere_and_the_year_is_told_once(shelf):
    one = await archived(shelf)
    assert one["note"] == "Con manual." and one["next"] == NOW + 7 * DAY
    shelf.assistant.offers = [offer(79), offer(80), offer(81)]
    for _ in range(2):
        shelf.time.now = one["next"]
        await shelf.look_due()
    assert game_prices.worth(one["history"]) == 80 and one["next"] == shelf.time.now + 7 * DAY
    assert "ebay.es/itm/1" in shelf.assistant.asked[-1][1] and shelf.assistant.asked[-1][2]["patient"]
    # Followed since December: that year is too short, so the first briefing is the next year's.
    assert shelf.briefing_due() == 2027

    def at(*day):
        return datetime(*day, tzinfo=UTC).timestamp()

    for now in (at(2027, 1, 1, 12), at(2027, 6, 1), at(2028, 1, 1, 9)):
        shelf.time.now = now
        await shelf.close_year()
    shelf.tell.assert_not_awaited()
    shelf.time.now = at(2028, 1, 1, 10)
    for _ in range(2):
        await shelf.close_year()
    shelf.tell.assert_awaited_once_with(shelf.briefings[0])
    assert (shelf.briefings[0]["year"], shelf.briefings[0]["worth"], shelf.briefing_due()) == (2027, 80, 2028)
    again = game_shelf.Shelf(shelf.folder, shelf.assistant, shelf.clock)
    assert again.describe()["briefings"] == shelf.briefings


async def test_it_looks_up_few_a_day_and_not_at_night(shelf):
    one = await archived(shelf)
    shelf.games = [{**json.loads(json.dumps(one)), "id": f"{i:020x}"} for i in range(10)]
    before = len(shelf.assistant.asked)
    shelf.time.now = NOW + 40 * DAY + 14 * 3600  # two in the morning
    await shelf.look_due()
    assert len(shelf.assistant.asked) == before
    shelf.time.now += 9 * 3600
    await shelf.look_due()
    await shelf.look_due()
    assert len(shelf.assistant.asked) == before + game_shelf.A_DAY
    shelf.ask(shelf.games[0])  # one he asks for is apart
    await shelf.look_due()
    assert len(shelf.assistant.asked) == before + game_shelf.A_DAY + 1


async def test_a_failed_search_keeps_what_was_known(shelf):
    one = await archived(shelf)
    shelf.assistant.offers = AssistantError("busy")
    shelf.ask(one)
    await shelf.look_due()
    assert game_prices.worth(one["history"]) == 50 and one["next"] == NOW + game_shelf.RETRY_SECONDS
    shelf.assistant.offers = []
    shelf.ask(one)
    await shelf.look_due()
    assert len(one["history"]) == 1 and one["offers"]


async def test_prices_are_asked_twice_when_none_is_found(shelf):
    shelf.assistant.offers = [offer(20, "shop_pays")]
    one = await archived(shelf)
    _, *searches = [how for _, _, how in shelf.assistant.asked]
    assert [how["effort"] for how in searches] == ["low", "medium"]
    assert not one["history"] and one["next"] == NOW + DAY


async def test_another_state_is_another_price(shelf):
    one = await archived(shelf)
    shelf.change(one, {"keep": True})
    assert one["history"] and one["keep"]
    shelf.change(one, {"sold": {"price": "45,5".replace(",", ".")}})
    assert one["sold"]["price"] == 45.5 and one["history"]
    shelf.change(one, {"state": "loose", "sold": None})
    assert not one["history"] and not one["next"]
    for wrong in ({"title": " "}, {"state": "nuevo"}, {"sold": {"price": "nan"}}, {"sold": {}, "platform": ""}):
        with pytest.raises(web.HTTPBadRequest):
            shelf.change(one, wrong)


async def test_an_answer_for_what_it_was_before_is_dropped(shelf):
    one = await archived(shelf)
    wait, ready = asyncio.Event(), asyncio.Event()
    answer = shelf.assistant.structured

    async def slow(*args, **how):
        ready.set()
        await wait.wait()
        return await answer(*args, **how)

    shelf.assistant.structured = slow
    looking = asyncio.create_task(shelf.look(one))
    await ready.wait()
    shelf.change(one, {"platform": "PlayStation 3"})
    wait.set()
    await looking
    assert not one["history"] and not one["next"] and not one["looking"]


# -- the page's calls --------------------------------------------------------------------------------


async def test_his_alone_and_the_briefing_on_his_phone(aiohttp_client, monkeypatch, tmp_path):
    hub = SimpleNamespace(
        states={"person.geraitor": {"a": {"device_trackers": ["device_tracker.iphone"]}}},
        notify_services=AsyncMock(return_value=["notify.mobile_app_iphone", "notify.mobile_app_other"]),
        call_service=AsyncMock(),
    )
    app = web.Application()
    made = game_shelf.setup(app, tmp_path, Model(), hub, lambda: UTC)
    made.clock = lambda: NOW  # The photo belongs to the 2026 briefing, regardless of the run date.
    who = AsyncMock(return_value=Viewer(person="person.other"))
    monkeypatch.setattr(assistant_routes, "_viewer", who)
    client = await aiohttp_client(app)
    origin = {"Origin": str(client.make_url("/")).rstrip("/")}
    assert (await client.get(API)).status == 403
    assert (await client.post(API + "/photos", data=picture(), headers=origin)).status == 403
    who.return_value = Viewer(person="person.geraitor", everyone=True)
    assert (await client.post(API + "/photos", data=picture())).status == 403  # not from our page
    assert (await client.post(API + "/photos", data=b"%PDF-", headers=origin)).status == 400
    assert (await client.post(API + "/photos", data=picture(), headers=origin)).status == 200
    for _ in range(100):
        said = (await (await client.get(API)).json())["games"][0]
        if said["worth"]:
            break
        await asyncio.sleep(0.02)
    assert said["worth"] == 50 and said["score"] > 0 and "marks" not in said
    assert (await client.get(f"{API}/photos/{said['photo']}")).content_type == "image/jpeg"
    assert (await client.get(f"{API}/photos/games.json")).status == 404
    await made.tell({**made.year(2026), "moved": 12, "sold": {"games": 2, "euros": 60}})
    (_, phone, _, words), _ = hub.call_service.await_args
    assert hub.call_service.await_count == 1 and phone == "mobile_app_iphone"
    assert words["title"] == "Tu briefing de juegos de 2026" and "50 €, 12 € más que hace un año." in words["message"]
    assert "Has vendido 2 por 60 €. El mejor para vender: Ico." in words["message"]
    assert (await client.put(f"{API}/{said['id']}", json={"keep": True}, headers=origin)).status == 200
    assert (await client.delete(f"{API}/{said['id']}", headers=origin)).status == 200
    assert (await client.delete(f"{API}/{said['id']}", headers=origin)).status == 404


async def test_the_demo_house_shows_a_shelf_and_keeps_nothing(aiohttp_client):
    app = web.Application()
    game_shelf.setup(app, None, SimpleNamespace(enabled=False), None, demo=game_shelf.demo_games())
    client = await aiohttp_client(app)
    origin = {"Origin": str(client.make_url("/")).rstrip("/")}
    games = (await (await client.get(API)).json())["games"]
    assert len(games) == 6 and sum(one["score"] > 0 for one in games) == 5
    assert (await client.post(API + "/photos", data=picture(), headers=origin)).status == 403
