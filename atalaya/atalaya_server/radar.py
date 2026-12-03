"""Presence radars: Aqara FP400 sensors paired with Zigbee2MQTT.

The sensor tracks people on a floor grid and keeps up to eight zones of its own,
each one reported to Home Assistant as its own occupancy entity. Atalaya shows
where people are, live, and lets the owner paint the zones (and the areas to
ignore) in a configure mode; the zones live on the sensor, so they keep working
without Atalaya, and their occupancy entities are named after them so
automations can use them.

Everything goes through Zigbee2MQTT over MQTT (via Home Assistant's own MQTT
connection): the device list on ``<base>/bridge/devices``, each radar's state on
``<base>/<name>`` and its settings on ``<base>/<name>/set``. Positions are only
sent while the device option ``tracking`` is on, which costs radio time (several
frames a second on a mesh that already struggles), so it is on only while
someone has the live view open (``watch``) and for a short while after.

The grid: 20 rows of 16 columns of 50 cm cells, 8 m wide and 10 m deep, row 0
nearest the sensor and column 0 on its left, one bit per cell, most significant
bit first, as 80 hexadecimal characters.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import math
import re
import time
from collections.abc import Awaitable, Callable
from pathlib import Path
from typing import Any

from aiohttp import web

log = logging.getLogger("atalaya")

BASE_TOPIC = "zigbee2mqtt"
MODELS = frozenset({"FP400"})
COLUMNS, ROWS, CELL_CM = 16, 20, 50
MASK_HEX = COLUMNS * ROWS // 4
EMPTY_MASK = "0" * MASK_HEX
MAX_ZONES = 8
MAX_NAME = 40
# The areas the sensor can be told about, and the Zigbee2MQTT property of each.
MASKS = {"edge": "edge_mask_hex", "interference": "interference_mask_hex", "entry_exit": "entry_exit_mask_hex"}
# A browser renews its watch every WATCH_RENEW seconds; tracking stays on WATCH_SECONDS after the last one.
WATCH_SECONDS = 75
WATCH_RENEW = 30
# Positions older than this are not drawn. The sensor sends a frame when someone moves or the
# number of people changes (an empty list when the room empties), so a still person can go
# several seconds without one; only a silence this long means tracking stopped.
TARGETS_FRESH_SECONDS = 30
# Zigbee2MQTT asks the sensor for positions once a minute while tracking is on; Atalaya asks at
# once, this long after turning it on (the option must be in place for the positions to publish).
SUBSCRIBE_DELAY_SECONDS = 1.5
OPTION_GAP_SECONDS = 5
# When Zigbee2MQTT drops while tracking is on, tracking stays off this long. The coordinator in
# this house resets its link under heavy traffic (2026-12-03: every minute while positions flowed),
# and a Zigbee2MQTT that restarts every minute never runs the polls that keep the zones reporting.
PAUSE_SECONDS = 600
# Zigbee2MQTT's generic command: the sensor sends positions for the next 3 minutes.
SUBSCRIBE = {
    "command": {"cluster": "aqaraFp400Location", "command": "subscribeLocationData", "payload": {"timeout": 180}}
}

_HEX = re.compile(r"^[0-9a-fA-F]{80}$")
_ZONE_ENDPOINT = re.compile(r"^zone_id_(\d+)$")


class RadarError(ValueError):
    """A request about a radar that cannot be done; the message is safe to show."""


def clean_mask(value: Any) -> str:
    if not isinstance(value, str) or not _HEX.match(value):
        raise RadarError("a mask is 80 hexadecimal characters")
    return value.lower()


def mask_cells(mask: str) -> int:
    """How many cells a mask marks."""
    return bin(int(mask, 16)).count("1") if mask else 0


class Radar:
    """One sensor as Zigbee2MQTT reports it."""

    def __init__(self, ieee: str, name: str, model: str) -> None:
        self.ieee = ieee
        self.name = name  # Zigbee2MQTT's friendly name, which is also its topic
        self.model = model
        self.state: dict[str, Any] = {}
        self.targets: list[dict[str, Any]] = []
        self.targets_at = 0.0
        # The device option as Atalaya last set it; None until then (Zigbee2MQTT's device list leaves options out).
        self.tracking: bool | None = None
        self.tracking_sent = 0.0  # when Atalaya last set it

    def zone_endpoints(self) -> dict[int, int]:
        """Zone id -> the endpoint that reports it (zone_id_3: 1 means endpoint 3 carries zone 1)."""
        endpoints = {}
        for key, value in self.state.items():
            match = _ZONE_ENDPOINT.match(key)
            if match and isinstance(value, int) and value > 0:
                endpoints[value] = int(match.group(1))
        return endpoints


class Radars:
    """Every presence radar in the house, and what the page may do with them."""

    def __init__(
        self,
        publish: Callable[[str, dict[str, Any]], Awaitable[None]],
        broadcast: Callable[[dict[str, Any]], None],
        *,
        path: Path | None = None,
        entities: Callable[[], dict[str, dict[str, Any]]] = dict,
        rename_entity: Callable[[str, str], Awaitable[None]] | None = None,
        base: str = BASE_TOPIC,
    ) -> None:
        self.publish = publish
        self.broadcast = broadcast
        self.path = path
        self.entities = entities
        self.rename_entity = rename_entity
        self.base = base
        self.radars: dict[str, Radar] = {}  # by IEEE address, which survives a rename
        self.names: dict[str, dict[str, str]] = {}  # IEEE -> zone id (as text) -> the owner's name for it
        self.watched: dict[str, float] = {}  # IEEE -> when a browser last asked to watch it
        self.demo: DemoRadar | None = None  # the invented sensor of the demo house
        self._ask_state: set[str] = set()  # radars whose state Zigbee2MQTT has not sent yet (it is not retained)
        self.paused_until = 0.0  # no tracking before this (see PAUSE_SECONDS)
        self._wake = asyncio.Event()
        self._load()

    # -- what MQTT says ---------------------------------------------------------

    @property
    def topics(self) -> list[str]:
        """What to subscribe to: the device list, whether Zigbee2MQTT runs, and every device's state."""
        return [f"{self.base}/bridge/devices", f"{self.base}/bridge/state", f"{self.base}/+"]

    def feed(self, topic: str, payload: str) -> None:
        """A message from Zigbee2MQTT."""
        if topic == f"{self.base}/bridge/devices":
            self._devices(payload)
            return
        if topic == f"{self.base}/bridge/state":
            self._bridge(payload)
            return
        name = topic.removeprefix(f"{self.base}/")
        radar = next((radar for radar in self.radars.values() if radar.name == name), None)
        if radar is None or "/" in name:
            return
        try:
            state = json.loads(payload)
        except ValueError:
            return
        if not isinstance(state, dict):
            return
        targets = state.pop("targets", None)
        changed = any(radar.state.get(key) != value for key, value in state.items() if key != "last_seen")
        radar.state.update(state)
        if isinstance(targets, list):
            radar.targets = [
                {"id": t.get("id"), "x": t.get("x"), "y": t.get("y"), "zone": t.get("zone") or 0}
                for t in targets
                if isinstance(t, dict) and isinstance(t.get("x"), (int, float)) and isinstance(t.get("y"), (int, float))
            ]
            radar.targets_at = time.time()
            changed = True
        if changed:
            self.broadcast({"type": "radar", "radar": self.describe_one(radar)})

    def _devices(self, payload: str) -> None:
        try:
            devices = json.loads(payload)
        except ValueError:
            return
        found: dict[str, Radar] = {}
        for device in devices if isinstance(devices, list) else []:
            definition = device.get("definition") or {}
            if not isinstance(definition, dict) or definition.get("model") not in MODELS:
                continue
            ieee, name = device.get("ieee_address"), device.get("friendly_name")
            if not isinstance(ieee, str) or not isinstance(name, str):
                continue
            known = self.radars.get(ieee)
            radar = known or Radar(ieee, name, definition["model"])
            if known is None or known.name != name:
                self._ask_state.add(ieee)
            radar.name = name
            found[ieee] = radar
        renamed = any(r.name != self.radars[i].name for i, r in found.items() if i in self.radars)
        if set(found) != set(self.radars) or renamed:
            log.info("Presence radars: %s", ", ".join(r.name for r in found.values()) or "none")
        self.radars = found
        self.broadcast({"type": "radars", "radars": self.describe()})
        self._wake.set()

    # -- what the page sees -----------------------------------------------------

    def _area(self, radar: Radar) -> str | None:
        for entity in self.entities().values():
            if entity.get("device") == radar.name and entity.get("area"):
                return entity["area"]
        return None

    def zone_entity(self, radar: Radar, zone_id: int) -> str | None:
        """The Home Assistant occupancy entity of one of the sensor's zones."""
        endpoint = radar.zone_endpoints().get(zone_id)
        if endpoint is None:
            return None
        suffix = f"_occupancy_{endpoint}"
        return next(
            (
                entity_id
                for entity_id, entity in self.entities().items()
                if entity_id.startswith("binary_sensor.")
                and entity_id.endswith(suffix)
                and entity.get("device") == radar.name
            ),
            None,
        )

    def describe_one(self, radar: Radar) -> dict[str, Any]:
        state = radar.state
        names = self.names.get(radar.ieee, {})
        endpoints = radar.zone_endpoints()
        zones = []
        for zone in state.get("native_zones") or []:
            if not isinstance(zone, dict) or not isinstance(zone.get("zone_id"), int):
                continue
            zone_id = zone["zone_id"]
            endpoint = endpoints.get(zone_id)
            zones.append(
                {
                    "id": zone_id,
                    "name": names.get(str(zone_id)) or "",
                    "mask": str(zone.get("mask_hex") or EMPTY_MASK).lower().ljust(MASK_HEX, "0")[:MASK_HEX],
                    "enabled": zone.get("enabled", True) is not False,
                    "occupied": bool(state.get(f"occupancy_{endpoint}")) if endpoint else False,
                    "count": state.get(f"human_count_{endpoint}") if endpoint else None,
                    "entity": self.zone_entity(radar, zone_id),
                }
            )
        fresh = time.time() - radar.targets_at < TARGETS_FRESH_SECONDS
        return {
            "id": radar.ieee,
            "name": radar.name,
            "model": radar.model,
            "area": self._area(radar),
            "occupied": bool(state.get("occupancy_1")),
            "count": state.get("human_count"),
            "activity": state.get("activity_state"),
            "lux": state.get("illuminance_2"),
            "targets": radar.targets if fresh else [],
            "targets_at": radar.targets_at or None,
            "tracking": bool(radar.tracking),
            "paused_until": self.paused_until if self.paused_until > time.time() else None,
            "zones": sorted(zones, key=lambda zone: zone["id"]),
            "masks": {key: str(state.get(prop) or EMPTY_MASK).lower() for key, prop in MASKS.items()},
            "install": {
                "mode": state.get("installation_mode"),
                "side": state.get("side_installation"),
                "height": state.get("installation_height"),
                "status": state.get("installation_status"),
            },
            "grid": {"columns": COLUMNS, "rows": ROWS, "cell": CELL_CM},
            "last_seen": state.get("last_seen"),
        }

    def describe(self) -> list[dict[str, Any]]:
        return [self.describe_one(radar) for radar in sorted(self.radars.values(), key=lambda r: r.name)]

    # -- what the page may do ---------------------------------------------------

    def _radar(self, ieee: Any) -> Radar:
        radar = self.radars.get(ieee) if isinstance(ieee, str) else None
        if radar is None:
            raise RadarError("no such radar")
        return radar

    def _bridge(self, payload: str) -> None:
        """Zigbee2MQTT went offline or came back."""
        try:
            state = json.loads(payload)
        except ValueError:
            state = payload
        online = (state.get("state") if isinstance(state, dict) else state) == "online"
        if online:
            # A restarted Zigbee2MQTT keeps the option it had, which may not be what Atalaya last asked for.
            for radar in self.radars.values():
                radar.tracking = None
                radar.tracking_sent = 0.0
            self._wake.set()
            return
        if any(radar.tracking for radar in self.radars.values()):
            self.paused_until = time.time() + PAUSE_SECONDS
            log.warning("Zigbee2MQTT went offline while tracking: no tracking for %d min", PAUSE_SECONDS // 60)
        for radar in self.radars.values():
            radar.targets = []
            self.broadcast({"type": "radar", "radar": self.describe_one(radar)})

    def watch(self, ieee: Any) -> dict[str, Any]:
        """A browser is showing this radar live: keep its positions coming."""
        radar = self._radar(ieee)
        self.watched[radar.ieee] = time.time()
        self._wake.set()
        return {"renew": WATCH_RENEW, "paused_until": self.paused_until if self.paused_until > time.time() else None}

    async def set_zone(self, ieee: Any, zone_id: Any, mask: Any, name: Any = None, enabled: Any = True) -> None:
        """Create or change a zone on the sensor; an empty mask removes it."""
        radar = self._radar(ieee)
        if not isinstance(zone_id, int) or isinstance(zone_id, bool) or not 1 <= zone_id <= MAX_ZONES:
            raise RadarError(f"a zone is numbered 1 to {MAX_ZONES}")
        mask = clean_mask(mask)
        if mask_cells(mask) == 0:
            await self.remove_zone(ieee, zone_id)
            return
        await self.publish(
            f"{self.base}/{radar.name}/set",
            {"native_zone": {"zone_id": zone_id, "mask_hex": mask, "enabled": enabled is not False}},
        )
        if name is not None:
            await self.name_zone(ieee, zone_id, name)

    async def remove_zone(self, ieee: Any, zone_id: Any) -> None:
        radar = self._radar(ieee)
        if not isinstance(zone_id, int) or isinstance(zone_id, bool) or not 1 <= zone_id <= MAX_ZONES:
            raise RadarError(f"a zone is numbered 1 to {MAX_ZONES}")
        await self.publish(f"{self.base}/{radar.name}/set", {"native_zone_remove": zone_id})
        self.names.get(radar.ieee, {}).pop(str(zone_id), None)
        self._save()

    async def name_zone(self, ieee: Any, zone_id: Any, name: Any) -> None:
        """Name a zone, here and on its occupancy entity in Home Assistant ("Salón · Sofá")."""
        radar = self._radar(ieee)
        if not isinstance(name, str) or len(name.strip()) > MAX_NAME:
            raise RadarError(f"a zone's name has at most {MAX_NAME} characters")
        name = " ".join(name.split())
        zones = self.names.setdefault(radar.ieee, {})
        if zones.get(str(zone_id)) == name:
            return
        if name:
            zones[str(zone_id)] = name
        else:
            zones.pop(str(zone_id), None)
        self._save()
        self.broadcast({"type": "radar", "radar": self.describe_one(radar)})
        await self._name_entity(radar, zone_id)

    async def _name_entity(self, radar: Radar, zone_id: int) -> None:
        entity_id = self.zone_entity(radar, zone_id)
        name = self.names.get(radar.ieee, {}).get(str(zone_id))
        if entity_id is None or self.rename_entity is None or not name:
            return
        # Home Assistant puts the device's name before it: "Presencia salón Sofá".
        try:
            await self.rename_entity(entity_id, name)
        except Exception as error:  # noqa: BLE001 - the zone works without the name
            log.warning("Could not name %s: %s", entity_id, error)

    async def set_mask(self, ieee: Any, kind: Any, mask: Any) -> None:
        """The cells to ignore (edge), interference sources, or doorways (entry_exit)."""
        radar = self._radar(ieee)
        if kind not in MASKS:
            raise RadarError("unknown area kind")
        await self.publish(f"{self.base}/{radar.name}/set", {MASKS[kind]: clean_mask(mask)})

    async def learn(self, ieee: Any) -> None:
        """Have the sensor learn the empty room (everyone out)."""
        radar = self._radar(ieee)
        await self.publish(f"{self.base}/{radar.name}/set", {"spatial_learning": "start"})

    async def handle(self, request: dict[str, Any]) -> Any:
        """A request from the page: {action, radar, ...}."""
        action, ieee = request.get("action"), request.get("radar")
        if action == "watch":
            return self.watch(ieee)
        if action == "zone":
            zone, mask, enabled = request.get("zone"), request.get("mask"), request.get("enabled", True)
            await self.set_zone(ieee, zone, mask, request.get("name"), enabled)
        elif action == "remove":
            await self.remove_zone(ieee, request.get("zone"))
        elif action == "name":
            await self.name_zone(ieee, request.get("zone"), request.get("name"))
        elif action == "mask":
            await self.set_mask(ieee, request.get("kind"), request.get("mask"))
        elif action == "learn":
            await self.learn(ieee)
        else:
            raise RadarError("unknown radar request")
        return None

    # -- tracking only while watched --------------------------------------------

    async def run(self) -> None:
        """Turn each radar's tracking on while someone watches it, and off once nobody does."""
        while True:
            now = time.time()
            for ieee in list(self._ask_state):
                radar = self.radars.get(ieee)
                self._ask_state.discard(ieee)
                if radar is not None:
                    # Zigbee2MQTT answers a get with the whole state it keeps (zones, areas, settings).
                    with contextlib.suppress(Exception):
                        await self.publish(f"{self.base}/{radar.name}/get", {"native_zones": ""})
            for radar in list(self.radars.values()):
                wanted = now - self.watched.get(radar.ieee, 0) < WATCH_SECONDS and now >= self.paused_until
                # Each change rewrites Zigbee2MQTT's configuration: never more than one every few seconds.
                if wanted != radar.tracking and now - radar.tracking_sent >= OPTION_GAP_SECONDS:
                    radar.tracking_sent = now
                    try:
                        await self.publish(
                            f"{self.base}/bridge/request/device/options",
                            {"id": radar.name, "options": {"tracking": wanted}},
                        )
                        radar.tracking = wanted
                        log.info("Tracking on %s %s", radar.name, "on" if wanted else "off")
                        if wanted:
                            await asyncio.sleep(SUBSCRIBE_DELAY_SECONDS)
                            await self.publish(f"{self.base}/{radar.name}/set", SUBSCRIBE)
                        else:
                            radar.targets = []
                    except Exception as error:  # noqa: BLE001 - tried again on the next round
                        log.warning("Could not set tracking on %s: %s", radar.name, error)
            self._wake.clear()
            with contextlib.suppress(TimeoutError):
                await asyncio.wait_for(self._wake.wait(), 10)

    # -- the zones' names -------------------------------------------------------

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.warning("Could not read %s: %s", self.path, error)
            return
        if isinstance(raw, dict):
            self.names = {
                str(ieee): {str(k): str(v) for k, v in zones.items()}
                for ieee, zones in (raw.get("names") or {}).items()
                if isinstance(zones, dict)
            }

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps({"names": self.names}, ensure_ascii=False, indent=1))
        temporary.replace(self.path)


# -- the demo house ---------------------------------------------------------------


class DemoRadar:
    """An invented FP400 in the demo living room: two people wander, one sits on the sofa."""

    IEEE = "0x54ef4410demo0001"
    NAME = "presencia_salon"

    def __init__(self, radars: Radars) -> None:
        self.radars = radars
        self.state: dict[str, Any] = {
            "occupancy_1": True,
            "human_count": 2,
            "activity_state": "active",
            "illuminance_2": 140,
            "installation_mode": "wall",
            "side_installation": "wall",
            "installation_height": 2000,
            "installation_status": "normal",
            # Columns count from the right of the map: 8-10 sit just left of the sensor, where the sofa is.
            "native_zones": [{"zone_id": 1, "mask_hex": _demo_mask(range(8, 11), range(3, 9)), "enabled": True}],
            **{f"zone_id_{endpoint}": endpoint - 2 for endpoint in range(3, 11)},
            **{f"occupancy_{endpoint}": False for endpoint in range(3, 11)},
            **{prop: EMPTY_MASK for prop in MASKS.values()},
        }
        self.tracking = False
        radars.names.setdefault(self.IEEE, {}).setdefault("1", "Sofá")

    def start(self) -> None:
        self._send_devices()
        self._send_state()

    def _send_devices(self) -> None:
        device = {
            "ieee_address": self.IEEE,
            "friendly_name": self.NAME,
            "definition": {"model": "FP400"},
            "options": {"tracking": self.tracking},
        }
        self.radars.feed(f"{self.radars.base}/bridge/devices", json.dumps([device]))

    def _send_state(self, **extra: Any) -> None:
        self.radars.feed(f"{self.radars.base}/{self.NAME}", json.dumps({**self.state, **extra}))

    async def publish(self, topic: str, payload: dict[str, Any]) -> None:
        if topic.endswith("/bridge/request/device/options"):
            self.tracking = bool(payload["options"].get("tracking"))
            return
        zones = [zone for zone in self.state["native_zones"]]
        if "native_zone" in payload:
            zone = payload["native_zone"]
            zones = [z for z in zones if z["zone_id"] != zone["zone_id"]] + [zone]
        if "native_zone_remove" in payload:
            zones = [z for z in zones if z["zone_id"] != payload["native_zone_remove"]]
        self.state["native_zones"] = sorted(zones, key=lambda z: z["zone_id"])
        for prop in MASKS.values():
            if prop in payload:
                self.state[prop] = payload[prop]
        self._send_state()

    async def run(self) -> None:
        while True:
            await asyncio.sleep(1)
            if not self.tracking:
                continue
            now = time.time()
            walker = {"id": 1, "x": round(220 * math.sin(now / 9)), "y": round(420 + 180 * math.sin(now / 5))}
            walker["zone"] = 0
            sitter = {"id": 2, "x": -110 + round(8 * math.sin(now)), "y": 320, "zone": 1}
            self.state["occupancy_3"] = True
            self._send_state(targets=[walker, sitter])


def _demo_mask(columns: range, rows: range) -> str:
    bits = 0
    for row in rows:
        for column in columns:
            bits |= 1 << (COLUMNS * ROWS - 1 - (row * COLUMNS + column))
    return f"{bits:080x}"


# -- wiring -----------------------------------------------------------------------

RADARS = web.AppKey("radars", Radars)


def create(hub: Any, path: Path | None) -> Radars:
    """The radars of this house: through the hub's MQTT, or an invented one in the demo house."""
    demo: list[DemoRadar] = []

    async def publish(topic: str, payload: dict[str, Any]) -> None:
        if demo:
            await demo[0].publish(topic, payload)
        else:
            await hub.mqtt_publish(topic, payload)

    radars = Radars(
        publish,
        hub.broadcast,
        path=None if hub.mode == "demo" else path,
        entities=lambda: hub.entities,
        rename_entity=hub.rename_entity,
    )
    if hub.mode == "demo":
        demo.append(DemoRadar(radars))
        # Its occupancy entities, the way Zigbee2MQTT's discovery makes them: the room and a zone.
        for endpoint, name in ((1, "Ocupación"), (3, "Sofá")):
            entity_id = f"binary_sensor.{DemoRadar.NAME}_occupancy_{endpoint}"
            hub._put(entity_id, "on", name, "salon", _device=DemoRadar.NAME, _platform="mqtt", device_class="occupancy")
    else:
        hub.mqtt_topics.extend(radars.topics)
        hub.on_mqtt = radars.feed
    radars.demo = demo[0] if demo else None
    return radars


def setup(app: web.Application, radars: Radars) -> None:
    """Keep the radars where the page's socket finds them, and run their tracking while the app runs."""
    app[RADARS] = radars
    tasks: list[asyncio.Task[None]] = []

    async def start(_app: web.Application) -> None:
        tasks.append(asyncio.create_task(radars.run()))
        if radars.demo is not None:
            radars.demo.start()
            tasks.append(asyncio.create_task(radars.demo.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()

    app.on_startup.append(start)
    app.on_cleanup.append(stop)
