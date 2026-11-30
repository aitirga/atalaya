"""A MOVA robot for the demo house, shaped like the Dreame Vacuum integration's entities.

It cleans the rooms it is sent to one after another, goes back to its base,
charges, and draws its map as an SVG with the rooms it has already done.
"""

from __future__ import annotations

import asyncio
import contextlib
from collections.abc import Callable
from typing import Any

DEVICE = "MOVA P50 Ultra"
SLUG = "mova_p50_ultra"
ENTITY = f"vacuum.{SLUG}"
MAP_NAME = "Planta principal"
TICK_SECONDS = 2.0
ROOM_STEP = 0.14  # share of a room cleaned per tick

# id: (name, Dreame room type, (x, y, width, height) on a 100 x 64 plan, colour)
ROOMS: dict[int, tuple[str, int, tuple[int, int, int, int], str]] = {
    1: ("Salón", 1, (0, 0, 44, 34), "#8fb4ff"),
    2: ("Cocina", 4, (44, 0, 30, 22), "#ffcf73"),
    3: ("Baño", 6, (74, 0, 26, 22), "#8fdccb"),
    4: ("Pasillo", 8, (44, 22, 56, 12), "#c6bff5"),
    5: ("Estudio", 3, (0, 34, 36, 30), "#ffab9e"),
    6: ("Dormitorio", 2, (36, 34, 64, 30), "#a9d98b"),
}
_ICONS = {1: "mdi:sofa-outline", 2: "mdi:bed-king-outline", 3: "mdi:bookshelf", 4: "mdi:chef-hat", 6: "mdi:toilet"}
DOCK = (6, 30)

SUCTION = ["quiet", "standard", "strong", "turbo"]
MODES = ["sweeping", "mopping", "sweeping_and_mopping", "mopping_after_sweeping"]
HUMIDITY = ["slightly_dry", "moist", "wet"]


class DemoRobot:
    def __init__(
        self,
        put: Callable[..., None],
        update: Callable[..., None],
        states: dict[str, dict[str, Any]],
    ) -> None:
        self._put = put
        self._update = update
        self._states = states
        self._task: asyncio.Task[None] | None = None
        self.phase = "docked"  # docked | cleaning | paused | returning
        self.queue: list[int] = []
        self.done: list[int] = []
        self.room_share = 0.0
        self.total = 0
        self.battery = 100.0
        self.position = DOCK

    # -- the entities ------------------------------------------------------

    def build(self) -> None:
        def put(entity_id: str, state: str, name: str, **attributes: Any) -> None:
            self._put(entity_id, state, name, None, _platform="dreame_vacuum", _device=DEVICE, **attributes)

        rooms = [
            {"id": rid, "name": name, "icon": _ICONS.get(kind, "mdi:home-outline"), "type": kind, "index": i}
            for i, (rid, (name, kind, _, _)) in enumerate(ROOMS.items())
        ]
        put(
            ENTITY,
            "docked",
            DEVICE,
            fan_speed="standard",
            fan_speed_list=["silent", "standard", "strong", "turbo"],
            status="charging_completed",
            cleaning_mode="sweeping_and_mopping",
            rooms={MAP_NAME: rooms},
            selected_map=MAP_NAME,
            current_segment=0,
            active_segments=[],
            completed_segments=[],
            supported_features=14204,
        )
        put(
            f"sensor.{SLUG}_battery_level",
            "100",
            "Batería",
            device_class="battery",
            unit_of_measurement="%",
            state_class="measurement",
        )
        put(f"sensor.{SLUG}_state", "charging_completed", "Estado", device_class="enum")
        put(f"sensor.{SLUG}_cleaning_progress", "0", "Progreso", unit_of_measurement="%")
        put(f"sensor.{SLUG}_cleaned_area", "38", "Superficie limpiada", unit_of_measurement="m²")
        put(f"sensor.{SLUG}_cleaning_time", "46", "Tiempo de limpieza", unit_of_measurement="min")
        put(f"sensor.{SLUG}_current_room", "Salón", "Estancia actual")
        put(f"sensor.{SLUG}_error", "no_error", "Error", device_class="enum")
        put(f"sensor.{SLUG}_total_cleaned_area", "1284", "Superficie total", unit_of_measurement="m²")
        put(f"sensor.{SLUG}_cleaning_count", "96", "Limpiezas")
        put(f"select.{SLUG}_suction_level", "standard", "Potencia de aspiración", options=SUCTION)
        put(f"select.{SLUG}_cleaning_mode", "sweeping_and_mopping", "Modo de limpieza", options=MODES)
        put(f"select.{SLUG}_mop_pad_humidity", "moist", "Humedad de la mopa", options=HUMIDITY)
        put(f"camera.{SLUG}_map", "idle", "Mapa")
        for suffix, name, left in (
            ("main_brush_left", "Cepillo principal", 72),
            ("side_brush_left", "Cepillo lateral", 41),
            ("filter_left", "Filtro", 63),
            ("mop_pad_left", "Mopas", 18),
            ("sensor_dirty_left", "Sensores", 6),
        ):
            put(f"sensor.{SLUG}_{suffix}", str(left), name, unit_of_measurement="%")
            put(f"sensor.{SLUG}_{suffix.removesuffix('_left')}_time_left", str(left * 3), name, unit_of_measurement="h")
        put(f"sensor.{SLUG}_clean_water_tank_status", "installed", "Depósito de agua limpia")
        put(f"sensor.{SLUG}_dirty_water_tank_status", "installed", "Depósito de agua sucia")
        put(f"sensor.{SLUG}_dust_bag_status", "installed", "Bolsa de polvo")

    # -- services ----------------------------------------------------------

    def call(self, domain: str, service: str, data: dict[str, Any]) -> None:
        if domain == "dreame_vacuum" and service == "vacuum_clean_segment":
            segments = data.get("segments")
            wanted = [int(s) for s in (segments if isinstance(segments, list) else [segments]) if int(s) in ROOMS]
            if wanted:
                self._start(wanted)
        elif service == "start":
            if self.phase == "paused":
                self.phase = "cleaning"
                self._publish()
            elif self.phase != "cleaning":
                self._start(list(ROOMS))
        elif service == "pause" and self.phase in ("cleaning", "returning"):
            self.phase = "paused"
            self._publish()
        elif service in ("return_to_base", "stop") and self.phase != "docked":
            self.queue = []
            self.phase = "returning"
            self._publish()
            self._run()
        elif service == "set_fan_speed":
            speed = str(data.get("fan_speed", "standard"))
            self._update(ENTITY, None, fan_speed=speed)
            if speed.replace("silent", "quiet") in SUCTION:
                self._update(f"select.{SLUG}_suction_level", speed.replace("silent", "quiet"))

    def _start(self, rooms: list[int]) -> None:
        self.queue, self.done, self.total, self.room_share = list(rooms), [], len(rooms), 0.0
        self.phase = "cleaning"
        self._update(f"sensor.{SLUG}_cleaned_area", "0")
        self._update(f"sensor.{SLUG}_cleaning_time", "0")
        self._publish()
        self._run()

    def _run(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.get_running_loop().create_task(self._loop())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await self._task

    async def _loop(self) -> None:
        returning_ticks = 0
        while True:
            await asyncio.sleep(TICK_SECONDS)
            if self.phase == "cleaning" and self.queue:
                room = self.queue[0]
                self.room_share = min(1.0, self.room_share + ROOM_STEP)
                x, y, w, h = ROOMS[room][2]
                sweep = self.room_share * 3 % 1  # back and forth across the room as it goes
                self.position = (x + w * (0.2 + 0.6 * self.room_share), y + h * (0.25 + 0.5 * sweep))
                self.battery = max(5.0, self.battery - 0.8)
                area = float(self._states[f"sensor.{SLUG}_cleaned_area"]["s"]) + w * h / 40 * ROOM_STEP
                minutes = int(self._states[f"sensor.{SLUG}_cleaning_time"]["s"]) + 1
                self._update(f"sensor.{SLUG}_cleaned_area", f"{area:.0f}")
                self._update(f"sensor.{SLUG}_cleaning_time", str(minutes))
                if self.room_share >= 1.0:
                    self.done.append(self.queue.pop(0))
                    self.room_share = 0.0
                    if not self.queue:
                        self.phase = "returning"
                self._publish()
            elif self.phase == "returning":
                returning_ticks += 1
                self.position = (
                    (self.position[0] + DOCK[0]) / 2,
                    (self.position[1] + DOCK[1]) / 2,
                )
                if returning_ticks >= 3:
                    self.phase, self.position, returning_ticks = "docked", DOCK, 0
                self._publish()
            elif self.phase == "docked" and self.battery < 100:
                self.battery = min(100.0, self.battery + 4)
                self._publish()
            elif self.phase in ("docked", "paused"):
                return

    # -- what Home Assistant would show -----------------------------------

    def _publish(self) -> None:
        mode = self._states[f"select.{SLUG}_cleaning_mode"]["s"]
        charging = self.battery < 100
        detail = {
            "cleaning": mode if mode in ("sweeping", "mopping") else "sweeping_and_mopping",
            "paused": "paused",
            "returning": "returning",
            "docked": "charging" if charging else "charging_completed",
        }[self.phase]
        state = {"cleaning": "cleaning", "paused": "paused", "returning": "returning", "docked": "docked"}[self.phase]
        current = self.queue[0] if self.queue and self.phase in ("cleaning", "paused") else 0
        progress = (len(self.done) + self.room_share) / self.total * 100 if self.total else 0
        self._update(
            ENTITY,
            state,
            status=detail,
            current_segment=current,
            active_segments=list(self.done) + list(self.queue),
            completed_segments=list(self.done),
        )
        self._update(f"sensor.{SLUG}_state", detail)
        self._update(f"sensor.{SLUG}_battery_level", f"{self.battery:.0f}")
        self._update(f"sensor.{SLUG}_cleaning_progress", f"{progress:.0f}")
        if current:
            self._update(f"sensor.{SLUG}_current_room", ROOMS[current][0])

    def map_svg(self) -> bytes:
        """The plan, the rooms done in a stripe, the room being done half striped, and the robot."""
        current = self.queue[0] if self.queue and self.phase in ("cleaning", "paused") else None
        parts = [
            '<svg xmlns="http://www.w3.org/2000/svg" viewBox="-2 -2 104 68" font-family="system-ui,sans-serif">',
            "<defs>",
            '<pattern id="done" width="3" height="3" patternUnits="userSpaceOnUse" patternTransform="rotate(35)">',
            '<rect width="1.4" height="3" fill="#ffffff" fill-opacity="0.55"/></pattern>',
            "</defs>",
        ]
        for rid, (name, _kind, (x, y, w, h), colour) in ROOMS.items():
            parts.append(
                f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="1.6" fill="{colour}" '
                f'fill-opacity="0.9" stroke="#2b3550" stroke-opacity="0.55" stroke-width="0.7"/>'
            )
            share = 1.0 if rid in self.done else self.room_share if rid == current else 0.0
            if share:
                parts.append(f'<rect x="{x}" y="{y}" width="{w * share:.2f}" height="{h}" rx="1.6" fill="url(#done)"/>')
            parts.append(
                f'<text x="{x + w / 2}" y="{y + h / 2 + 1.2}" text-anchor="middle" font-size="3.4" '
                f'font-weight="600" fill="#1d2640" fill-opacity="0.8">{name}</text>'
            )
        dx, dy = DOCK
        parts.append(f'<rect x="{dx - 2.6}" y="{dy + 1.2}" width="5.2" height="2.2" rx="0.8" fill="#1d2640"/>')
        rx, ry = self.position
        parts.append(
            f'<circle cx="{rx:.2f}" cy="{ry:.2f}" r="2.6" fill="#ffffff" stroke="#1d2640" stroke-width="0.7"/>'
        )
        parts.append(f'<circle cx="{rx:.2f}" cy="{ry - 0.9:.2f}" r="0.9" fill="#2563eb"/>')
        parts.append("</svg>")
        return "".join(parts).encode()
