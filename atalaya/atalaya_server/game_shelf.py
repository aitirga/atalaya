"""The physical games Aitor owns: archived from photos, priced on the resale sites and followed from then on.

A photo is kept at once and read after, so he can go on taking them; each game in it becomes one of the shelf. The
ones the AI is not sure of, and the ones he already had, wait for him before anything is spent on their price.
Every few days (game_prices.CADENCE) a price is looked up again, a few a day at most. Nothing rings when one moves: he
asked for one briefing a year instead, kept here and told on his phone once. His alone: only the owner's devices get it.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import io
import json
import re
import secrets
import time
from collections.abc import Callable
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any

from aiohttp import web
from PIL import Image, ImageOps

from . import game_prices as prices
from .access import ACCESS
from .ai import AssistantError
from .assistant_routes import _body, _owner_only, _same_origin
from .hub import log
from .nutrition.records import AITOR
from .reminders import person_phones

API = "/api/shelf"
PRIVATE = {"Cache-Control": "no-store"}
MAX_PHOTO = 15 * 1024 * 1024
MAX_WAITING = 80  # photos not read yet
MAX_GAMES = 3000
KEPT_READINGS = 400
AT_ONCE = 3
A_DAY = 6  # prices looked up again by itself; the first one of each game, and those he asks for, are apart
HOURS = range(9, 22)
BRIEFING_HOUR = 10  # of the 1st of January
ENOUGH_MONTHS = 6  # followed in a year for it to have a briefing
CHECK_SECONDS = 600
RETRY_SECONDS = 6 * 3600
_NAME = re.compile(r"[0-9a-f]{20}\.jpg")
FIELDS = {"title": 120, "platform": 40, "region": 30, "edition": 60}


def plain(text: str) -> str:
    return "".join(re.findall(r"\w+", text.casefold()))


def alike(one: dict[str, Any], other: dict[str, Any]) -> bool:
    return all(plain(one[key]) == plain(other[key]) for key in ("title", "platform", "edition"))


def shrink(raw: bytes) -> bytes:
    """The photo upright, without its place or its camera, and no larger than what is read of it."""
    with Image.open(io.BytesIO(raw), formats=["JPEG", "PNG", "WEBP"]) as image:
        if image.width * image.height > 60_000_000:
            raise ValueError("too large")
        image.draft("RGB", (2000, 2000))
        photo = ImageOps.exif_transpose(image).convert("RGB")
        photo.thumbnail((2000, 2000))
        out = io.BytesIO()
        photo.save(out, "JPEG", quality=86)
        return out.getvalue()


def cut(photo: bytes, part: list[float] | None) -> bytes:
    with Image.open(io.BytesIO(photo)) as image:
        if part:
            image = image.crop(
                tuple(round(at * side) for at, side in zip(part, (image.width, image.height) * 2, strict=True))
            )
        image.thumbnail((520, 520))
        out = io.BytesIO()
        image.save(out, "JPEG", quality=84)
        return out.getvalue()


def blank(photo: str, now: float) -> dict[str, Any]:
    return {
        "id": secrets.token_hex(10),
        "added": int(now),
        "photo": photo,
        "cover": photo,
        "status": "reading",
        **dict.fromkeys(FIELDS, ""),
        "year": 0,
        "state": "complete",
        "doubt": "",
        "twin": "",
        "keep": False,
        "sold": None,
        "history": [],
        "offers": [],
        "note": "",
        "next": 0,
        "looking": False,
        "failed": False,
        "misses": 0,
    }


class Shelf:
    def __init__(self, folder: Path | None, assistant: Any, clock: Callable[[], float] = time.time) -> None:
        self.folder, self.assistant, self.clock = folder, assistant, clock
        self.games: list[dict[str, Any]] = []
        self.day: list[Any] = ["", 0]  # the day, and how many prices it looked up again by itself
        self.unread = False  # the last photo had games that could not be read
        self.briefings: list[dict[str, Any]] = []  # one a year, as it was that day; the newest first
        self.tell: Callable[[dict[str, Any]], Any] | None = None
        self.zone: Callable[[], tzinfo | None] = lambda: None
        self.photos_wait, self.prices_wait = asyncio.Event(), asyncio.Event()
        if folder and (folder / "games.json").exists():
            kept = json.loads((folder / "games.json").read_text())
            self.games, self.day = kept["games"], kept.get("day") or self.day
            self.briefings = kept.get("briefings") or []
            for game in self.games:
                game["looking"] = False
                game.pop("marks", None)  # of the notices there were until 0.10.198

    def save(self) -> None:
        if self.folder is None:
            return
        tmp = self.folder / "games.tmp"
        kept = {"games": self.games, "day": self.day, "briefings": self.briefings}
        tmp.write_text(json.dumps(kept, ensure_ascii=False, allow_nan=False))
        tmp.replace(self.folder / "games.json")

    def find(self, ident: str) -> dict[str, Any]:
        for game in self.games:
            if game["id"] == ident:
                return game
        raise web.HTTPNotFound(text="Ese juego ya no está")

    def describe(self) -> dict[str, Any]:
        now = self.clock()
        return {
            "ai": bool(self.assistant and self.assistant.enabled),
            "unread": self.unread and bool(self.games),
            "year": self.year(datetime.fromtimestamp(now, self.zone()).year, now),
            "briefings": self.briefings,
            "briefing_due": self.briefing_due(),
            "games": [
                {
                    **{key: value for key, value in game.items() if key not in ("failed", "misses")},
                    "worth": prices.worth(game["history"]),
                    "change": prices.change(game["history"], now),
                    "score": prices.score(game, now),
                }
                for game in self.games
            ],
        }

    # -- photos ------------------------------------------------------------------------------------

    def _write(self, picture: bytes) -> str:
        name = f"{secrets.token_hex(10)}.jpg"
        (self.folder / name).write_bytes(picture)
        return name

    def add(self, picture: bytes) -> str:
        if sum(game["status"] == "reading" for game in self.games) >= MAX_WAITING or len(self.games) >= MAX_GAMES:
            raise web.HTTPTooManyRequests(text="Hay muchas fotos en cola. Espera a que se lean.")
        game = blank(self._write(picture), self.clock())
        self.games.insert(0, game)
        self.unread = False
        self.save()
        self.photos_wait.set()
        return game["id"]

    def tidy(self, *names: str) -> None:
        """Delete the pictures no game shows any more."""
        used = {game[key] for game in self.games for key in ("photo", "cover")}
        for name in set(names) - used:
            if _NAME.fullmatch(name):
                (self.folder / name).unlink(missing_ok=True)

    async def read(self, game: dict[str, Any]) -> None:
        """A photo that waits becomes the games in it."""
        try:
            photo = await asyncio.to_thread((self.folder / game["photo"]).read_bytes)
            image = "data:image/jpeg;base64," + base64.b64encode(photo).decode()
            found, more = await prices.identify(self.assistant, image)
        except (AssistantError, OSError, ValueError, KeyError, TypeError) as error:
            log.warning("a photo of games was not read: %s", error)
            found, more = None, False
        if game not in self.games:  # deleted meanwhile
            return
        if not found:
            why = "No se pudo leer la foto." if found is None else "No se ve ningún juego en la foto."
            game.update(status="review", doubt=f"{why} Escribe cuál es.")
            self.save()
            return
        rows = []
        for one in found:
            row = {**blank(game["photo"], game["added"]), **{key: one[key] for key in (*FIELDS, "year", "state")}}
            if len(found) > 1 and one["part"]:
                with contextlib.suppress(OSError, ValueError):
                    row["cover"] = self._write(await asyncio.to_thread(cut, photo, one["part"]))
            twin = next((other for other in [*self.games, *rows] if other["title"] and alike(other, row)), None)
            row["status"] = "ok" if one["sure"] and not twin else "review"
            row["doubt"] = "" if one["sure"] else one["doubt"] or "Comprueba si es este juego."
            row["twin"] = twin["id"] if twin else ""
            rows.append(row)
        if game not in self.games:  # it was deleted while its covers were being cut
            self.tidy(*(row["cover"] for row in rows))
            return
        rows[0]["id"] = game["id"]
        at = self.games.index(game)
        self.games[at : at + 1] = rows
        self.unread = self.unread or more
        self.save()
        self.prices_wait.set()

    async def read_waiting(self) -> None:
        while waiting := [game for game in self.games if game["status"] == "reading"][-AT_ONCE:]:
            await asyncio.gather(*(self.read(game) for game in waiting))

    # -- prices ------------------------------------------------------------------------------------

    async def look(self, game: dict[str, Any], *, patient: bool = False) -> None:
        asked = prices.said({**game, "offers": []})
        game["looking"] = True
        try:
            offers, note = await prices.look_up(self.assistant, game, patient=patient, now=self.clock())
        except (AssistantError, ValueError, KeyError, TypeError) as error:
            log.warning("the price of %s was not found: %s", game["title"], error)
            game.update(looking=False, failed=True, next=self.clock() + RETRY_SECONDS)
            self.save()
            return
        game["looking"] = False
        if asked != prices.said({**game, "offers": []}):  # he put it right meanwhile: these are of another game
            return
        now = self.clock()
        game["failed"] = False
        point = prices.reading(offers, now)
        game["misses"] = 0 if point else game.get("misses", 0) + 1
        if point:
            game["offers"], game["note"] = offers, note or game["note"]
            game["history"] = [*game["history"], point][-KEPT_READINGS:]
        game["next"] = prices.again(game, now)
        self.save()

    def _due(self) -> tuple[list[dict[str, Any]], bool]:
        """The next prices to look up, and whether somebody waits for them."""
        ready = [game for game in self.games if game["status"] == "ok" and not game["sold"] and not game["looking"]]
        if first := [game for game in ready if not game["next"]]:
            return first[-AT_ONCE:], True
        now = self.clock()
        here = datetime.fromtimestamp(now, self.zone())
        if self.day[0] != here.date().isoformat():
            self.day = [here.date().isoformat(), 0]
        late = sorted((game for game in ready if game["next"] <= now), key=lambda game: game["next"])
        if here.hour not in HOURS or self.day[1] >= A_DAY:
            return [], False
        return late[:1], False

    async def look_due(self) -> None:
        while self.assistant.enabled:
            games, waited = self._due()
            if not games:
                return
            if not waited:
                self.day[1] += 1
            await asyncio.gather(*(self.look(game, patient=not waited) for game in games))

    # -- the year ----------------------------------------------------------------------------------

    def _new_year(self, year: int) -> float:
        return datetime(year, 1, 1, tzinfo=self.zone()).timestamp()

    def year(self, year: int, until: float | None = None) -> dict[str, Any]:
        end = self._new_year(year + 1) if until is None else until
        return {"year": year, **prices.briefing(self.games, self._new_year(year), end)}

    def briefing_due(self) -> int | None:
        """The year of the next briefing: the first one with enough of it followed that has none yet."""
        first = min((game["history"][0]["at"] for game in self.games if game["history"]), default=None)
        if first is None:
            return None
        day = datetime.fromtimestamp(first, self.zone())
        year = day.year + (day.month > 12 - ENOUGH_MONTHS)
        return max([year, *(kept["year"] + 1 for kept in self.briefings)])

    async def close_year(self) -> None:
        here = datetime.fromtimestamp(self.clock(), self.zone())
        due = self.briefing_due()
        if due is None or due >= here.year or (here.month == here.day == 1 and here.hour < BRIEFING_HOUR):
            return
        made = self.year(here.year - 1)  # Atalaya may have been off for longer: only the last year matters
        self.briefings.insert(0, made)
        self.save()  # before telling: told twice is worse than not told
        if self.tell:
            await self.tell(made)

    async def each_year(self) -> None:
        while True:
            try:
                await self.close_year()
            except Exception:  # noqa: BLE001 - keep going
                log.exception("the year's briefing of the games")
            await asyncio.sleep(CHECK_SECONDS)

    async def keep_on(self, wake: asyncio.Event, work: Callable[[], Any]) -> None:
        while True:
            wake.clear()
            try:
                if self.assistant.enabled:
                    await work()
            except Exception:  # noqa: BLE001 - keep going
                log.exception("the shelf of games")
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(wake.wait(), CHECK_SECONDS)

    # -- what he changes ---------------------------------------------------------------------------

    def change(self, game: dict[str, Any], body: dict[str, Any]) -> None:
        if game["status"] == "reading":
            raise web.HTTPConflict(text="Se está leyendo la foto")
        before = prices.said({**game, "offers": []})
        after = {key: " ".join(str(body.get(key, game[key]) or "").split())[:size] for key, size in FIELDS.items()}
        after["state"] = body.get("state", game["state"])
        if not after["title"] or not after["platform"] or after["state"] not in prices.STATES:
            raise web.HTTPBadRequest(text="Pon el título y la consola")
        if isinstance(body.get("keep"), bool):
            after["keep"] = body["keep"]
        if "sold" in body:
            after["sold"] = self._sale(body["sold"])
        game.update(after, status="ok", doubt="", twin="")
        if before != prices.said({**game, "offers": []}):  # another game, or another state of it: other prices
            game.update(history=[], offers=[], note="", next=0, misses=0)
        self.save()
        self.prices_wait.set()

    def _sale(self, sold: Any) -> dict[str, Any] | None:
        if not sold:
            return None
        try:
            price = round(float(sold["price"]), 2)
        except (KeyError, TypeError, ValueError):
            price = -1
        if not 0 <= price <= 50_000:
            raise web.HTTPBadRequest(text="Revisa por cuánto lo vendiste")
        return {"price": price, "at": int(self.clock())}

    def ask(self, game: dict[str, Any]) -> None:
        if game["status"] != "ok" or game["looking"]:
            raise web.HTTPConflict(text="Ya se está mirando")
        game["next"] = 0
        self.save()
        self.prices_wait.set()

    def drop(self, game: dict[str, Any]) -> None:
        self.games.remove(game)
        self.save()
        self.tidy(game["photo"], game["cover"])


def euros(value: float) -> str:
    return f"{value:.0f} €"


def told(briefing: dict[str, Any]) -> str:
    """The briefing in the two lines of a notice."""
    moved, sold = briefing["moved"], briefing["sold"]
    text = f"Tus {briefing['games']} juegos valen unos {euros(briefing['worth'])}"
    if abs(moved) >= 1:
        text += f", {euros(abs(moved))} {'más' if moved > 0 else 'menos'} que hace un año"
    text += "."
    if sold["games"]:
        text += f" Has vendido {sold['games']} por {euros(sold['euros'])}."
    if briefing["best"]:
        text += f" El mejor para vender: {briefing['best'][0]['title']}."
    return text


def setup(
    app: web.Application,
    folder: Path | None,
    assistant: Any,
    hub: Any,
    zone: Callable[[], tzinfo | None] = lambda: None,
    *,
    demo: list[dict[str, Any]] | None = None,
) -> Shelf:
    shelf = Shelf(folder, assistant)
    shelf.zone = zone
    if demo is not None:
        shelf.games = demo
    tasks: list[asyncio.Task[None]] = []

    async def tell(briefing: dict[str, Any]) -> None:
        access = app.get(ACCESS)
        more: dict[str, Any] = {"tag": "juegos-briefing", "group": "juegos"}
        if access:
            more["url"] = more["clickAction"] = f"https://{access.host}/#/casa/tools/juegos"
        words = {
            "title": f"Tu briefing de juegos de {briefing['year']}",
            "message": told(briefing),
            "data": more,
        }
        try:
            for phone in person_phones(AITOR, hub.states, await hub.notify_services()):
                await hub.call_service("notify", phone, {}, words)
        except Exception as error:  # noqa: BLE001 - it is on the shelf all the same
            log.warning("nobody could be told of the briefing of the games: %s", error)

    shelf.tell = tell

    async def start(_app: web.Application) -> None:
        tasks.append(asyncio.create_task(shelf.keep_on(shelf.photos_wait, shelf.read_waiting)))
        tasks.append(asyncio.create_task(shelf.keep_on(shelf.prices_wait, shelf.look_due)))
        tasks.append(asyncio.create_task(shelf.each_year()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    if demo is None:
        app.on_startup.append(start)
        app.on_cleanup.append(stop)

    async def his(request: web.Request) -> None:
        if demo is None:
            await _owner_only(request)
            return
        _same_origin(request)
        if request.method != "GET":
            raise web.HTTPForbidden(text="La casa de demostración no guarda cambios")

    def answer() -> web.Response:
        return web.json_response(shelf.describe(), headers=PRIVATE)

    async def show(request: web.Request) -> web.Response:
        await his(request)
        return answer()

    async def take(request: web.Request) -> web.Response:
        await his(request)
        raw = bytearray()
        async for chunk in request.content.iter_chunked(65536):
            raw += chunk
            if len(raw) > MAX_PHOTO:
                raise web.HTTPRequestEntityTooLarge(max_size=MAX_PHOTO, actual_size=len(raw))
        try:
            picture = await asyncio.to_thread(shrink, bytes(raw))
        except (OSError, ValueError, Image.DecompressionBombError) as error:
            raise web.HTTPBadRequest(text="No es una foto que se pueda leer") from error
        shelf.add(picture)
        return answer()

    async def photo(request: web.Request) -> web.StreamResponse:
        await his(request)
        name = request.match_info["name"]
        if shelf.folder is None or not _NAME.fullmatch(name) or not (shelf.folder / name).is_file():
            raise web.HTTPNotFound()
        return web.FileResponse(shelf.folder / name, headers={"Cache-Control": "private, max-age=31536000, immutable"})

    async def change(request: web.Request) -> web.Response:
        await his(request)
        shelf.change(shelf.find(request.match_info["id"]), await _body(request))
        return answer()

    async def ask(request: web.Request) -> web.Response:
        await his(request)
        shelf.ask(shelf.find(request.match_info["id"]))
        return answer()

    async def drop(request: web.Request) -> web.Response:
        await his(request)
        shelf.drop(shelf.find(request.match_info["id"]))
        return answer()

    app.add_routes(
        [
            web.get(API, show, allow_head=False),
            web.post(API + "/photos", take),
            web.get(API + "/photos/{name}", photo, allow_head=False),
            web.put(API + "/{id}", change),
            web.post(API + "/{id}/price", ask),
            web.delete(API + "/{id}", drop),
        ]
    )
    return shelf


def demo_games(now: float | None = None) -> list[dict[str, Any]]:
    """An invented shelf for the demo house."""
    now = now or time.time()
    rows = [
        ("Pokémon Edición Oro HeartGold", "Nintendo DS", "PAL España", "complete", [118, 121, 133, 139, 152]),
        ("Castlevania: Symphony of the Night", "PlayStation", "PAL", "complete", [146, 148, 144, 141, 143]),
        ("Metroid Prime Trilogy", "Wii", "PAL", "box", [62, 66, 71, 74]),
        ("The Legend of Zelda: Breath of the Wild", "Nintendo Switch", "PAL España", "complete", [38, 37, 36, 34]),
        ("Gran Turismo 4", "PlayStation 2", "PAL España", "complete", [9, 9]),
        ("Grand Theft Auto: San Andreas", "PlayStation 2", "PAL España", "loose", [7]),
    ]
    games = []
    for index, (title, platform, region, state, values) in enumerate(rows):
        game = blank("", now - 80 * prices.DAY)
        game.update(title=title, platform=platform, region=region, state=state, status="ok", next=now + 86400)
        game["id"] = f"{index:020x}"
        first = len(values) - 1
        game["history"] = [
            {
                "at": int(now - (first - i) * 14 * prices.DAY),
                "value": float(value),
                "low": value * 0.8,
                "high": value * 1.3,
                "n": 7 if index < 5 else 2,
                "basis": "sold",
            }
            for i, value in enumerate(values)
        ]
        game["offers"] = [
            {
                "site": site,
                "title": f"{title} {platform}",
                "price": round(values[-1] * times, 2),
                "kind": kind,
                "url": "https://example.com/",
                "date": "",
            }
            for site, times, kind in (("eBay", 1, "sold"), ("Wallapop", 1.2, "asking"), ("CeX", 0.5, "shop_pays"))
        ]
        games.append(game)
    games[0]["note"] = "Con el Pokéwalker y la caja exterior vale bastante más."
    games[4]["keep"] = True
    return games
