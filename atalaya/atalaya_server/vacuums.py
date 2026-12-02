"""Robot vacuums: the robot, the entities around it, and the rooms it knows.

Any ``vacuum.*`` entity is a robot: start, pause, send it home and find it work
for every integration. The Dreame Vacuum integration (Tasshack's, which also
signs in to MOVAhome and Mi Home accounts) adds much more on the same device:
the map as a camera, the rooms of each map in the vacuum's attributes, a
service to clean chosen rooms, the suction and mopping as selects, and how much
life each brush, filter and pad has left. Those are found by the suffix the
integration gives each entity, so a model with fewer of them still works.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# Integrations whose robot accepts room cleaning and whose selects Atalaya may change.
PLATFORMS = frozenset({"dreame_vacuum"})

# Their service for cleaning chosen rooms, as (domain, service).
ROOM_SERVICE: dict[str, tuple[str, str]] = {"dreame_vacuum": ("dreame_vacuum", "vacuum_clean_segment")}

# role: (domain, suffixes). The first suffix that matches wins.
_ROLES: dict[str, tuple[str, tuple[str, ...]]] = {
    "battery": ("sensor", ("_battery_level", "_battery")),
    "state": ("sensor", ("_state",)),
    "progress": ("sensor", ("_cleaning_progress",)),
    "area": ("sensor", ("_cleaned_area",)),
    "time": ("sensor", ("_cleaning_time",)),
    "room": ("sensor", ("_current_room",)),
    "error": ("sensor", ("_error",)),
    "charging": ("sensor", ("_charging_status",)),
    "total_area": ("sensor", ("_total_cleaned_area",)),
    "total_time": ("sensor", ("_total_cleaning_time",)),
    "count": ("sensor", ("_cleaning_count",)),
    "suction": ("select", ("_suction_level",)),
    "mode": ("select", ("_cleaning_mode",)),
    "mop": ("select", ("_mop_pad_humidity", "_water_volume")),
    "map": ("camera", ("_map",)),
}

# Suffixes too common to look for on any entity but the robot's own name ("_state" is also "_tank_state").
_EXACT_ONLY = frozenset({"state", "error"})

# The base's tanks and bags, in the order they are worth looking at.
_STATION = ("_clean_water_tank_status", "_dirty_water_tank_status", "_dust_bag_status", "_detergent_status")


@dataclass
class Vacuum:
    id: str
    entity: str
    name: str
    platform: str | None
    area: str | None
    roles: dict[str, str] = field(default_factory=dict)
    # Brushes, filters, pads...: sensors of the percentage of life left, best known first.
    consumables: list[str] = field(default_factory=list)
    station: list[str] = field(default_factory=list)

    @property
    def rooms_service(self) -> tuple[str, str] | None:
        return ROOM_SERVICE.get(self.platform or "")

    def describe(self) -> dict[str, Any]:
        service = self.rooms_service
        return {
            "id": self.id,
            "entity": self.entity,
            "name": self.name,
            "platform": self.platform,
            "area": self.area,
            "roles": self.roles,
            "consumables": self.consumables,
            "station": self.station,
            "rooms_service": f"{service[0]}.{service[1]}" if service else None,
        }


_CONSUMABLE_ORDER = (
    "_main_brush_left",
    "_side_brush_left",
    "_filter_left",
    "_mop_pad_left",
    "_sensor_dirty_left",
    "_tank_filter_left",
    "_silver_ion_left",
    "_detergent_left",
    "_squeegee_left",
    "_dirty_water_channel_dirty_left",
    "_deodorizer_left",
    "_wheel_dirty_left",
    "_scale_inhibitor_left",
)


def _consumable_rank(entity_id: str) -> int:
    for index, suffix in enumerate(_CONSUMABLE_ORDER):
        if entity_id.endswith(suffix):
            return index
    return len(_CONSUMABLE_ORDER)


def find_vacuums(entities: dict[str, dict[str, Any]], states: dict[str, dict[str, Any]]) -> list[Vacuum]:
    """One Vacuum per ``vacuum.*`` entity, with the entities of its device sorted into roles."""
    by_device: dict[tuple[str | None, str], list[str]] = {}
    for entity_id, entry in entities.items():
        if entity_id in states and entry.get("device"):
            by_device.setdefault((entry.get("platform"), entry["device"]), []).append(entity_id)

    found: list[Vacuum] = []
    for entity_id in sorted(e for e in states if e.startswith("vacuum.")):
        entry = entities.get(entity_id) or {}
        if entry.get("hidden"):
            continue
        platform = entry.get("platform")
        device = entry.get("device")
        siblings = sorted(by_device.get((platform, device), [])) if device else []
        name = device or states[entity_id]["a"].get("friendly_name") or entity_id.split(".", 1)[1]
        robot = Vacuum(
            id=entity_id.split(".", 1)[1],
            entity=entity_id,
            name=str(name),
            platform=platform,
            area=entry.get("area"),
        )
        for role, (domain, suffixes) in _ROLES.items():
            for suffix in suffixes:
                # The robot's own name first: "_status" must not pick "_task_status".
                exact = f"{domain}.{robot.id}{suffix}"
                match = exact if exact in siblings else None
                if match is None and role not in _EXACT_ONLY:  # renamed entities: the shortest is the least qualified
                    others = [e for e in siblings if e.startswith(f"{domain}.") and e.endswith(suffix)]
                    match = min(others, key=len) if others else None
                if match and match not in robot.roles.values():
                    robot.roles[role] = match
                    break
        robot.consumables = sorted(
            (
                e
                for e in siblings
                if e.startswith("sensor.")
                and e.endswith("_left")
                and not e.endswith("_time_left")
                and states[e]["a"].get("unit_of_measurement") == "%"
            ),
            key=lambda e: (_consumable_rank(e), e),
        )
        robot.station = [e for suffix in _STATION for e in siblings if e.startswith("sensor.") and e.endswith(suffix)]
        found.append(robot)
    return found


def map_camera(vacuums: list[Vacuum], entity_id: str) -> bool:
    """Whether a camera is one of the robots' maps, the only cameras Atalaya shows."""
    return any(robot.roles.get("map") == entity_id for robot in vacuums)


# ---- the last clean -----------------------------------------------------------------------

# A robot out of its base: cleaning, paused in the middle, or on its way back.
BUSY = frozenset({"cleaning", "paused", "returning"})
# States that say nothing about the run (the robot dropped off the network for a while).
_SILENT = frozenset({"unavailable", "unknown"})
# Shorter than this cleaning, it was only washing its mops or trying a button.
MIN_RUN_SECONDS = 120
# How far back to look: what Home Assistant's recorder keeps by default.
LAST_RUN_DAYS = 10


def last_run(changes: list[tuple[float, str]]) -> dict[str, float] | None:
    """The last clean that ended, from the robot's state changes: {start, end, minutes} cleaning.

    A run starts when the robot starts cleaning and ends when it is back (docked, idle, or in
    error); pauses and the way home are part of it but not of its minutes.
    """
    found: dict[str, float] | None = None
    start: float | None = None
    cleaning_since: float | None = None
    cleaned = 0.0
    for when, state in changes:
        if state in _SILENT:
            continue
        if cleaning_since is not None:
            cleaned += when - cleaning_since
            cleaning_since = None
        if state == "cleaning":
            if start is None:
                start, cleaned = when, 0.0
            cleaning_since = when
        elif state not in BUSY and start is not None:
            if cleaned >= MIN_RUN_SECONDS:
                found = {"start": round(start), "end": round(when), "minutes": round(cleaned / 60)}
            start = None
    return found
