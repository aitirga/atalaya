"""The house's floor plan, for the 3D model of the home (web/static/js/views/house.js).

A plan is a grid of cells, each about `cell` metres wide, drawn as text rows:

    #  wall            W  window          G  glass door (to a balcony)
    .  floor           +  inner door      D  front door
    o  furniture       =  railing         (space) outside

Rooms are rectangles of floor cells, each tied to a Home Assistant area when it
has one (a hallway or a bathroom without devices may have none). Lights and other
things (an air conditioner, a TV, a blind, the robot) sit at cell coordinates,
fractions allowed, and follow their entity's state live. `furniture`, when a plan
lists it, draws each piece as what it is (a sofa, a bed, a wardrobe) instead of
the grid's `o` blocks, which then only mark where the robot cannot go. `bearing` is the compass
direction the top of the grid faces (0 when north is up), so the sun lights the
rooms from where it really is.

The plan is the owner's, not the app's: it is kept in the data folder (which Home
Assistant backs up with the app) and never in the repository, which is public.
The demo house brings its own.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

from aiohttp import web

from .assistant_routes import _same_origin
from .hub import Hub, log
from .viewer import normalize_address

MAX_PLAN_BYTES = 64 * 1024
MAX_SIDE = 80  # cells on a side
MAX_ITEMS = 80  # rooms, lights or things
GLYPHS = frozenset("#.o+DWG= ")
FLOORS = ("wood", "tile", "terracotta", "stone", "deck", "grass")
LIGHT_KINDS = ("ceiling", "pendant", "lamp", "wall", "table", "oval", "arc")
THING_KINDS = ("ac", "tv", "blind", "robot", "speaker", "presence", "door", "sensor")
FURNITURE_KINDS = (
    "sofa", "bed", "wardrobe", "table", "round_table", "desk", "chair", "counter", "fridge", "cabinet",
    "shelf", "drawers", "tv_unit", "bath", "toilet", "vanity", "washer", "plant", "rug", "piano", "bench",
    "rack", "box",
)  # fmt: skip
FACINGS = ("north", "south", "east", "west")
_ENTITY = re.compile(r"^[a-z_]+\.[a-z0-9_]+$")
_AREA = re.compile(r"^[a-z0-9_]+$")


class FloorPlanError(ValueError):
    pass


def _number(value: Any, what: str, low: float, high: float) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise FloorPlanError(f"{what} must be a number")
    if not low <= value <= high:
        raise FloorPlanError(f"{what} must be between {low:g} and {high:g}")
    return round(float(value), 3)


def _text(value: Any, what: str, limit: int = 60) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise FloorPlanError(f"{what} must be a short text")
    return value.strip()


def _entity(value: Any, what: str) -> str:
    if not isinstance(value, str) or not _ENTITY.match(value) or len(value) > 120:
        raise FloorPlanError(f"{what} must be an entity id (light.kitchen)")
    return value


def _items(raw: dict[str, Any], key: str) -> list[dict[str, Any]]:
    items = raw.get(key) or []
    if not isinstance(items, list) or len(items) > MAX_ITEMS:
        raise FloorPlanError(f"{key} must be a list of at most {MAX_ITEMS}")
    if not all(isinstance(item, dict) for item in items):
        raise FloorPlanError(f"each of {key} must be an object")
    return items


def validate(raw: Any) -> dict[str, Any]:
    """Check a plan and return it in its canonical form; FloorPlanError says what is wrong."""
    if not isinstance(raw, dict):
        raise FloorPlanError("the plan must be an object")
    grid = raw.get("grid")
    if not isinstance(grid, list) or not grid or len(grid) > MAX_SIDE:
        raise FloorPlanError(f"grid must be a list of 1 to {MAX_SIDE} rows")
    if not all(isinstance(row, str) and len(row) <= MAX_SIDE for row in grid):
        raise FloorPlanError(f"each grid row must be a text of at most {MAX_SIDE} cells")
    width = max(len(row) for row in grid)
    rows = [row.ljust(width) for row in grid]
    unknown = {glyph for row in rows for glyph in row} - GLYPHS
    if unknown:
        raise FloorPlanError(f"unknown cells in the grid: {''.join(sorted(unknown))!r}")
    depth = len(rows)

    def x_of(item: dict[str, Any], what: str) -> float:
        return _number(item.get("x"), f"{what} x", -1, width)

    def z_of(item: dict[str, Any], what: str) -> float:
        return _number(item.get("z"), f"{what} z", -1, depth)

    rooms = []
    for index, item in enumerate(_items(raw, "rooms")):
        what = f"room {index + 1}"
        room = {
            "name": _text(item.get("name"), f"{what} name"),
            "x": int(_number(item.get("x"), f"{what} x", 0, width - 1)),
            "z": int(_number(item.get("z"), f"{what} z", 0, depth - 1)),
            "w": int(_number(item.get("w"), f"{what} w", 1, width)),
            "d": int(_number(item.get("d"), f"{what} d", 1, depth)),
            "floor": item.get("floor") if item.get("floor") in FLOORS else "wood",
        }
        area = item.get("area")
        if area is not None:
            if not isinstance(area, str) or not _AREA.match(area):
                raise FloorPlanError(f"{what} area must be a Home Assistant area id (living_room)")
            room["area"] = area
        rooms.append(room)

    lights = []
    for index, item in enumerate(_items(raw, "lights")):
        what = f"light {index + 1}"
        light = {
            "entity": _entity(item.get("entity"), f"{what} entity"),
            "x": x_of(item, what),
            "z": z_of(item, what),
            "kind": item.get("kind") if item.get("kind") in LIGHT_KINDS else "ceiling",
        }
        if item.get("y") is not None:
            light["y"] = _number(item.get("y"), f"{what} y", 0, 4)
        # An oval ceiling light's size, in cells; where an arc lamp stands, its head reaching over (x, z).
        for key in ("w", "d"):
            if item.get(key) is not None:
                light[key] = _number(item.get(key), f"{what} {key}", 0.1, 4)
        if item.get("bx") is not None or item.get("bz") is not None:
            light["bx"] = x_of({"x": item.get("bx")}, f"{what} base")
            light["bz"] = z_of({"z": item.get("bz")}, f"{what} base")
        lights.append(light)

    things = []
    for index, item in enumerate(_items(raw, "things")):
        what = f"thing {index + 1}"
        kind = item.get("kind")
        if kind not in THING_KINDS:
            raise FloorPlanError(f"{what} kind must be one of {', '.join(THING_KINDS)}")
        thing = {
            "entity": _entity(item.get("entity"), f"{what} entity"),
            "kind": kind,
            "x": x_of(item, what),
            "z": z_of(item, what),
        }
        if item.get("facing") in FACINGS:
            thing["facing"] = item["facing"]
        if item.get("w") is not None:
            thing["w"] = _number(item.get("w"), f"{what} w", 0.2, MAX_SIDE)
        things.append(thing)

    furniture = []
    for index, item in enumerate(_items(raw, "furniture")):
        what = f"furniture {index + 1}"
        kind = item.get("kind")
        if kind not in FURNITURE_KINDS:
            raise FloorPlanError(f"{what} kind must be one of {', '.join(FURNITURE_KINDS)}")
        # (x, z): its centre in cells; w across its front and d from front to back, in cells.
        piece = {
            "kind": kind,
            "x": x_of(item, what),
            "z": z_of(item, what),
            "w": _number(item.get("w", 1), f"{what} w", 0.1, MAX_SIDE),
            "d": _number(item.get("d", 1), f"{what} d", 0.1, MAX_SIDE),
        }
        if item.get("facing") in FACINGS:
            piece["facing"] = item["facing"]
        # Its height and lift in metres; where a counter's sink and hob are, in cells from its middle.
        bounds = (("h", 0.02, 3), ("y", 0, 3), ("sink", -MAX_SIDE, MAX_SIDE), ("hob", -MAX_SIDE, MAX_SIDE))
        for key, low, high in bounds:
            if item.get(key) is not None:
                piece[key] = _number(item.get(key), f"{what} {key}", low, high)
        if item.get("n") is not None:
            piece["n"] = int(_number(item.get("n"), f"{what} n", 1, 12))
        furniture.append(piece)

    plan = {
        "cell": _number(raw.get("cell", 0.8), "cell", 0.2, 2),
        "grid": rows,
        "rooms": rooms,
        "lights": lights,
        "things": things,
    }
    if furniture:
        plan["furniture"] = furniture
    # The sides of the grid (north: its top) the sun can come in from; the others give onto light wells or party walls.
    sides = raw.get("sun_sides")
    if sides is not None:
        if not isinstance(sides, list) or not sides or any(side not in FACINGS for side in sides):
            raise FloorPlanError(f"sun_sides must list some of {', '.join(FACINGS)}")
        plan["sun_sides"] = [side for side in FACINGS if side in sides]
    # The compass bearing the top of the grid points to (0: north is up), so the sun comes in where it does.
    plan["bearing"] = _number(raw.get("bearing", 0), "bearing", 0, 360)
    # Minutes the model's sun runs ahead of the real one (behind, when negative), live and replayed.
    if raw.get("sun_ahead") is not None and (ahead := _number(raw["sun_ahead"], "sun_ahead", -180, 180)):
        plan["sun_ahead"] = ahead
    if raw.get("opposite") is not None:
        opposite = raw["opposite"]
        if not isinstance(opposite, dict):
            raise FloorPlanError("opposite must be an object with distance and height")
        plan["opposite"] = {
            "distance": _number(opposite.get("distance"), "opposite distance", 1, 500),
            "height": _number(opposite.get("height"), "opposite height", 0, 300),
        }
    if isinstance(raw.get("name"), str) and raw["name"].strip():
        plan["name"] = raw["name"].strip()[:60]
    if len(json.dumps(plan)) > MAX_PLAN_BYTES:
        raise FloorPlanError("the plan is too large")
    return plan


class FloorPlan:
    """The plan on disk (None: no plan, unless there is a default one, as in the demo)."""

    def __init__(self, path: Path | None, default: dict[str, Any] | None = None) -> None:
        self.path = path
        self.default = default
        self.saved: dict[str, Any] | None = None
        self.on_change: Callable[[], None] = lambda: None
        if path is not None and path.exists():
            try:
                self.saved = validate(json.loads(path.read_text(encoding="utf-8")))
            except (OSError, ValueError) as error:
                log.warning("ignoring the floor plan in %s: %s", path, error)

    @property
    def plan(self) -> dict[str, Any] | None:
        return self.saved or self.default

    def describe(self) -> dict[str, Any]:
        return {"plan": self.plan, "custom": self.saved is not None}

    def save(self, raw: Any) -> dict[str, Any]:
        plan = validate(raw)
        if self.path is not None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
            temporary.replace(self.path)
        self.saved = plan
        self.on_change()
        return plan

    def clear(self) -> None:
        if self.path is not None:
            self.path.unlink(missing_ok=True)
        self.saved = None
        self.on_change()


FLOORPLAN = web.AppKey("floorplan", FloorPlan)


def setup(app: web.Application, hub: Hub, floorplan: FloorPlan) -> None:
    app[FLOORPLAN] = floorplan
    floorplan.on_change = lambda: hub.broadcast({"type": "floorplan", "floorplan": floorplan.describe()})
    app.router.add_get("/api/floorplan", _read)
    app.router.add_put("/api/floorplan", _write)
    app.router.add_delete("/api/floorplan", _remove)


async def _read(request: web.Request) -> web.Response:
    _same_origin(request)
    return web.json_response(request.app[FLOORPLAN].describe())


async def _write(request: web.Request) -> web.Response:
    _same_origin(request)
    if request.content_length is not None and request.content_length > MAX_PLAN_BYTES * 2:
        raise web.HTTPRequestEntityTooLarge(max_size=MAX_PLAN_BYTES * 2, actual_size=request.content_length)
    try:
        raw = json.loads(await request.text())
        plan = request.app[FLOORPLAN].save(raw)
    except ValueError as error:  # FloorPlanError, or JSON that does not parse
        return web.json_response({"ok": False, "error": str(error)}, status=400)
    log.info("%s saved the floor plan (%d rooms)", normalize_address(request.remote) or "unknown", len(plan["rooms"]))
    return web.json_response({"ok": True, **request.app[FLOORPLAN].describe()})


async def _remove(request: web.Request) -> web.Response:
    _same_origin(request)
    request.app[FLOORPLAN].clear()
    log.info("%s removed the floor plan", normalize_address(request.remote) or "unknown")
    return web.json_response({"ok": True, **request.app[FLOORPLAN].describe()})


# -- the demo house ---------------------------------------------------------


def demo_plan() -> dict[str, Any]:
    """An invented flat for the demo house: living room open to the kitchen, a terrace, two rooms and a bath."""
    width, depth = 23, 17
    grid = [[" "] * width for _ in range(depth)]
    rooms = [
        ("Salón", "salon", 1, 1, 9, 6, "wood"),
        ("Cocina", "cocina", 11, 1, 6, 6, "tile"),
        ("Terraza", "terraza", 18, 1, 4, 6, "deck"),
        ("Pasillo", None, 1, 8, 16, 2, "wood"),
        ("Dormitorio", "dormitorio", 1, 11, 6, 5, "wood"),
        ("Baño", None, 8, 11, 3, 5, "tile"),
        ("Estudio", "estudio", 12, 11, 4, 5, "wood"),
        ("Lavadero", "lavadero", 18, 8, 4, 3, "tile"),
    ]
    for _, _, x, z, w, d, _ in rooms:
        for pz in range(z - 1, z + d + 1):
            for px in range(x - 1, x + w + 1):
                inside = x <= px < x + w and z <= pz < z + d
                if inside:
                    grid[pz][px] = "."
                elif grid[pz][px] == " ":
                    grid[pz][px] = "#"

    def put(glyph: str, *cells: tuple[int, int]) -> None:
        for px, pz in cells:
            grid[pz][px] = glyph

    put(".", *[(10, z) for z in range(1, 7)])  # the living room opens onto the kitchen
    put("W", (3, 0), (4, 0), (6, 0), (7, 0), (13, 0), (0, 3), (0, 4), (3, 16), (4, 16), (14, 16), (22, 9))
    put("=", *[(x, 0) for x in range(18, 22)], *[(22, z) for z in range(1, 7)], *[(x, 7) for x in range(18, 22)])
    put("G", (17, 2), (17, 3), (17, 4))
    put("+", (4, 7), (13, 7), (3, 10), (9, 10), (14, 10), (17, 9))
    put("D", (0, 8))
    furniture = [
        (2, 2),
        (3, 2),
        (4, 2),
        (5, 2),  # sofa
        (3, 4),
        (4, 4),  # coffee table
        (8, 1),
        (8, 2),  # TV stand
        (7, 5),
        (8, 5),
        (7, 6),
        (8, 6),  # dining table
        (11, 1),
        (12, 1),
        (13, 1),
        (14, 1),
        (15, 1),
        (16, 1),
        (16, 2),
        (16, 3),  # counters
        (13, 4),
        (14, 4),  # island
        (19, 2),
        (20, 2),  # terrace table
        (2, 13),
        (3, 13),
        (4, 13),
        (2, 14),
        (3, 14),
        (4, 14),
        (2, 15),
        (3, 15),
        (4, 15),  # bed
        (6, 11),
        (6, 12),  # wardrobe
        (8, 15),
        (10, 11),
        (10, 12),  # bath
        (14, 15),
        (15, 15),
        (15, 14),  # desk
        (18, 9),
        (19, 9),  # washer
    ]
    put("o", *furniture)

    return validate(
        {
            "name": "Casa Demo",
            "cell": 0.8,
            "bearing": 20,
            "grid": ["".join(row) for row in grid],
            "rooms": [
                {"name": name, "x": x, "z": z, "w": w, "d": d, "floor": floor, **({"area": area} if area else {})}
                for name, area, x, z, w, d, floor in rooms
            ],
            "lights": [
                {"entity": "light.salon_sofa", "x": 3.5, "z": 3, "kind": "ceiling"},
                {"entity": "light.salon_mesa", "x": 7.5, "z": 5.5, "kind": "pendant"},
                {"entity": "light.salon_lectura", "x": 1.4, "z": 1.4, "y": 1.5, "kind": "lamp"},
                {"entity": "light.salon_ambiente", "x": 5.8, "z": 1.3, "y": 0.6, "kind": "lamp"},
                {"entity": "light.cocina_techo", "x": 13.5, "z": 3.5, "kind": "ceiling"},
                {"entity": "light.cocina_encimera", "x": 13, "z": 1.3, "y": 1.2, "kind": "wall"},
                {"entity": "light.dormitorio_cama", "x": 3, "z": 13.5, "kind": "pendant"},
                {"entity": "light.dormitorio_armario", "x": 5.5, "z": 11.5, "kind": "ceiling"},
                {"entity": "light.estudio_escritorio", "x": 14.6, "z": 14.4, "y": 1.1, "kind": "lamp"},
                {"entity": "light.estudio_estanteria", "x": 12.3, "z": 11.4, "y": 1.4, "kind": "wall"},
                {"entity": "light.terraza_farol", "x": 18.3, "z": 4.5, "y": 1.6, "kind": "wall"},
            ],
            "things": [
                {"entity": "climate.aire_salon", "kind": "ac", "x": 1.2, "z": 5.5, "facing": "east"},
                {"entity": "climate.aire_dormitorio", "kind": "ac", "x": 6.8, "z": 14.5, "facing": "west"},
                {"entity": "climate.aire_estudio", "kind": "ac", "x": 12.2, "z": 13.5, "facing": "east"},
                {"entity": "media_player.tv_salon", "kind": "tv", "x": 8.4, "z": 1.5, "facing": "west"},
                {"entity": "cover.salon_persiana", "kind": "blind", "x": 5, "z": 0, "w": 5.5},
                {"entity": "cover.dormitorio_estor", "kind": "blind", "x": 3.5, "z": 16, "w": 2},
                {"entity": "vacuum.mova_p50_ultra", "kind": "robot", "x": 15, "z": 9},
            ],
        }
    )
