"""Presence radars paired with Zigbee2MQTT: Aqara FP400 maps and SONOFF SNZB-06P24 distance bands.

Two kinds of sensor, each shown as a tab of its room's presence block:

- **map** (Aqara FP400): positions on a floor grid and zones painted on it, below.
- **bands** (SONOFF SNZB-06P24): one occupied or clear, for the distance bands
  switched on (0-1 m, then every 50 cm up to 4 m). It says nothing of where someone
  is: the bands switched on are the zone it watches (the dining table, say), and
  the page shows what it detects there, with the last changes.

Each one has a label, the name of its tab ("Comedor"), kept here with the zones'
names; by default its Zigbee2MQTT name without "presencia_".

The FP400 tracks people on a floor grid and keeps up to eight zones of its own,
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

from .dining import DiningLight

log = logging.getLogger("atalaya")

BASE_TOPIC = "zigbee2mqtt"
# The kind of each model Atalaya knows: a map of positions, or distance bands.
KINDS = {"FP400": "map", "SNZB-06P24": "bands"}
MODELS = frozenset(KINDS)
# The SNZB-06P24's bands, as Zigbee2MQTT labels its enable_occupancy_zone_N switches: (from, to) in cm.
BANDS = ((0, 100), (100, 150), (150, 200), (200, 250), (250, 300), (300, 350), (350, 400))
BAND_PROP = "enable_occupancy_zone_{}"
BANDS_GET = {"pir_o_to_u_delay": "", "radar_sensitivity": ""}  # what an SNZB-06P24 answers a get for
# Seconds clear before it says nobody (pir_o_to_u_delay): the sensor takes up to 65535, nobody wants that.
DELAY_RANGE = (15, 3600)
SENSITIVITY_RANGE = (-6, 6)
MAX_LABEL = 24
CONFIRM_SECONDS = 8  # how long a band's write may take to come back from Zigbee2MQTT
# The last changes between occupied and clear, kept in memory for the page: this long, and at most this many.
HISTORY_SECONDS = 2 * 3600
HISTORY_MAX = 200
_LABEL_PREFIXES = ("presencia_", "presence_", "radar_", "sensor_")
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
# While tracking, Atalaya asks again this often. Zigbee2MQTT's own poll is meant to do it every minute,
# but it did not (2026-12-13: positions stopped 3 minutes after the first ask, with the map still open).
RESUBSCRIBE_SECONDS = 60
SUBSCRIPTION_SECONDS = 180  # how long one ask lasts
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
        self.kind = KINDS.get(model, "map")
        self.state: dict[str, Any] = {}
        self.history: list[tuple[float, bool]] = []  # (when, occupied) at each change, oldest first
        self.targets: list[dict[str, Any]] = []
        self.targets_at = 0.0
        # The positions in the last message, shown or not. Zigbee2MQTT repeats the last ones it had in every
        # message of the sensor (a zone that empties, a new count), long after the sensor stopped sending them:
        # once Atalaya's last ask has run out, only a list that differs from this one is news. While it lasts,
        # the same list is too: people sitting still keep the same positions.
        self.seen: list[dict[str, Any]] | None = None
        self.subscribed_at = 0.0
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

    @property
    def occupied(self) -> bool | None:
        """Whether it sees someone; None before it has said."""
        value = self.state.get("occupancy" if self.kind == "bands" else "occupancy_1")
        return value if isinstance(value, bool) else None

    def note(self, now: float) -> None:
        """Keep a change between occupied and clear, and forget the old ones."""
        occupied = self.occupied
        if occupied is None or (self.history and self.history[-1][1] == occupied):
            return
        self.history.append((now, occupied))
        while len(self.history) > HISTORY_MAX or (len(self.history) > 1 and self.history[1][0] < now - HISTORY_SECONDS):
            self.history.pop(0)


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
        self.labels: dict[str, str] = {}  # IEEE -> the name of its tab ("Comedor")
        # IEEE -> the zones Atalaya wrote that Zigbee2MQTT's list does not show yet: {"base": the list
        # (_listed) when the first of them was written, "zones": zone id (as text) -> [mask, enabled], or
        # None once removed}.
        self.written: dict[str, dict[str, Any]] = {}
        self.watched: dict[str, float] = {}  # IEEE -> when a browser last asked to watch it
        self.demo: DemoRadar | None = None  # the invented sensor of the demo house
        self.dining: DiningLight | None = None  # the lamp each bands sensor may lead (dining.py)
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
        if "native_zones" in state:
            self._settle(radar)
        radar.note(time.time())
        if isinstance(targets, list):
            fresh = [
                {"id": t.get("id"), "x": t.get("x"), "y": t.get("y"), "zone": t.get("zone") or 0}
                for t in targets
                if isinstance(t, dict) and isinstance(t.get("x"), (int, float)) and isinstance(t.get("y"), (int, float))
            ]
            if fresh != radar.seen or time.time() - radar.subscribed_at < SUBSCRIPTION_SECONDS:
                radar.targets = fresh
                radar.targets_at = time.time()
                changed = True
            radar.seen = fresh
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

    def label(self, radar: Radar) -> str:
        """The name of its tab: the owner's, or its Zigbee2MQTT name without "presencia_" ("Comedor")."""
        if radar.ieee in self.labels:
            return self.labels[radar.ieee]
        name = radar.name
        for prefix in _LABEL_PREFIXES:
            name = name.removeprefix(prefix)
        name = name.replace("_", " ").strip()
        return name[:1].upper() + name[1:] if name else radar.name

    def describe_one(self, radar: Radar) -> dict[str, Any]:
        common = {
            "id": radar.ieee,
            "name": radar.name,
            "label": self.label(radar),
            "model": radar.model,
            "kind": radar.kind,
            "area": self._area(radar),
            "history": [[round(at, 1), occupied] for at, occupied in radar.history],
            "last_seen": radar.state.get("last_seen"),
        }
        if radar.kind == "bands":
            bands = common | self._describe_bands(radar)
            if self.dining is not None:
                bands["lamp"] = self.dining.describe(radar, common["area"])
            return bands
        return common | self._describe_map(radar)

    def changed(self, ieee: str) -> None:
        """Something about a radar changed outside its messages (its lamp): tell the pages."""
        radar = self.radars.get(ieee)
        if radar is not None:
            self.broadcast({"type": "radar", "radar": self.describe_one(radar)})

    def _describe_bands(self, radar: Radar) -> dict[str, Any]:
        state = radar.state
        return {
            "occupied": bool(state.get("occupancy")),
            "lux": state.get("illuminance"),
            "bands": [
                {"id": index, "from": start, "to": end, "enabled": state.get(BAND_PROP.format(index)) is not False}
                for index, (start, end) in enumerate(BANDS, start=1)
            ],
            "delay": state.get("pir_o_to_u_delay"),
            "sensitivity": state.get("radar_sensitivity"),
            "learning": state.get("spatial_learning_state") or None,
            "entity": self._entity(radar, "binary_sensor.", "_occupancy"),
            "targets": [],
            "zones": [],
        }

    def _entity(self, radar: Radar, prefix: str, suffix: str) -> str | None:
        return next(
            (
                entity_id
                for entity_id, entity in self.entities().items()
                if entity_id.startswith(prefix) and entity_id.endswith(suffix) and entity.get("device") == radar.name
            ),
            None,
        )

    def _listed(self, radar: Radar) -> dict[str, list[Any]]:
        """Zigbee2MQTT's list of the sensor's zones: zone id (as text) -> [mask, enabled]."""
        listed = {}
        for zone in radar.state.get("native_zones") or []:
            if isinstance(zone, dict) and isinstance(zone.get("zone_id"), int):
                mask = str(zone.get("mask_hex") or EMPTY_MASK).lower().ljust(MASK_HEX, "0")[:MASK_HEX]
                listed[str(zone["zone_id"])] = [mask, zone.get("enabled", True) is not False]
        return listed

    def _shown(self, radar: Radar) -> dict[str, list[Any]]:
        """The zones as the page should see them: Zigbee2MQTT's list with Atalaya's writes over it.

        After a change Zigbee2MQTT reads the list back from the sensor, but from two zones on the list
        takes several frames and an Ember coordinator (the SLZB-06U) passes on only the first
        (Koenkk/zigbee-herdsman#1886): the read fails, and Zigbee2MQTT keeps the list from before.
        The sensor has the change all the same, so the page is shown what was written."""
        shown = self._listed(radar)
        for zone_id, zone in self.written.get(radar.ieee, {}).get("zones", {}).items():
            if zone is None:
                shown.pop(zone_id, None)
            else:
                shown[zone_id] = zone
        return shown

    def _remember(self, radar: Radar, zone_id: int, mask: str | None, enabled: bool = True) -> None:
        """A zone written to the sensor (mask None: removed), shown until Zigbee2MQTT's list changes."""
        written = self.written.setdefault(radar.ieee, {"base": self._listed(radar), "zones": {}})
        written["zones"][str(zone_id)] = None if mask is None else [mask, enabled]
        self._save()
        self.broadcast({"type": "radar", "radar": self.describe_one(radar)})

    def _settle(self, radar: Radar) -> None:
        """Zigbee2MQTT's list once it differs from the one the writes were made over: it was read again."""
        written = self.written.get(radar.ieee)
        if written is not None and self._listed(radar) != written["base"]:
            del self.written[radar.ieee]
            self._save()

    def _describe_map(self, radar: Radar) -> dict[str, Any]:
        state = radar.state
        names = self.names.get(radar.ieee, {})
        endpoints = radar.zone_endpoints()
        zones = []
        for key, (mask, enabled) in self._shown(radar).items():
            zone_id = int(key)
            endpoint = endpoints.get(zone_id)
            zones.append(
                {
                    "id": zone_id,
                    "name": names.get(key) or "",
                    "mask": mask,
                    "enabled": enabled,
                    "occupied": bool(state.get(f"occupancy_{endpoint}")) if endpoint else False,
                    "count": state.get(f"human_count_{endpoint}") if endpoint else None,
                    "entity": self.zone_entity(radar, zone_id),
                }
            )
        fresh = time.time() - radar.targets_at < TARGETS_FRESH_SECONDS
        return {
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
        }

    def describe(self) -> list[dict[str, Any]]:
        # The maps first: in a room with both, the map is its first tab.
        ordered = sorted(self.radars.values(), key=lambda r: (r.kind != "map", r.name))
        return [self.describe_one(radar) for radar in ordered]

    # -- what the page may do ---------------------------------------------------

    def _radar(self, ieee: Any, kind: str | None = None) -> Radar:
        radar = self.radars.get(ieee) if isinstance(ieee, str) else None
        if radar is None:
            raise RadarError("no such radar")
        if kind is not None and radar.kind != kind:
            raise RadarError("this sensor does not do that")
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
        if radar.kind != "map":
            return {"renew": WATCH_RENEW, "paused_until": None}  # it has no positions to ask for
        self.watched[radar.ieee] = time.time()
        self._wake.set()
        return {"renew": WATCH_RENEW, "paused_until": self.paused_until if self.paused_until > time.time() else None}

    async def set_zone(self, ieee: Any, zone_id: Any, mask: Any, name: Any = None, enabled: Any = True) -> None:
        """Create or change a zone on the sensor; an empty mask removes it."""
        radar = self._radar(ieee, "map")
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
        self._remember(radar, zone_id, mask, enabled is not False)
        if name is not None:
            await self.name_zone(ieee, zone_id, name)

    async def remove_zone(self, ieee: Any, zone_id: Any) -> None:
        radar = self._radar(ieee, "map")
        if not isinstance(zone_id, int) or isinstance(zone_id, bool) or not 1 <= zone_id <= MAX_ZONES:
            raise RadarError(f"a zone is numbered 1 to {MAX_ZONES}")
        await self.publish(f"{self.base}/{radar.name}/set", {"native_zone_remove": zone_id})
        self.names.get(radar.ieee, {}).pop(str(zone_id), None)
        self._remember(radar, zone_id, None)

    async def name_zone(self, ieee: Any, zone_id: Any, name: Any) -> None:
        """Name a zone, here and on its occupancy entity in Home Assistant ("Salón · Sofá")."""
        radar = self._radar(ieee, "map")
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
        radar = self._radar(ieee, "map")
        if kind not in MASKS:
            raise RadarError("unknown area kind")
        await self.publish(f"{self.base}/{radar.name}/set", {MASKS[kind]: clean_mask(mask)})

    async def learn(self, ieee: Any) -> None:
        """Have the sensor learn the empty room (everyone out)."""
        radar = self._radar(ieee)
        value = "start_learning" if radar.kind == "bands" else "start"
        await self.publish(f"{self.base}/{radar.name}/set", {"spatial_learning": value})

    async def set_bands(self, ieee: Any, bands: Any) -> None:
        """Which distance bands the SNZB-06P24 watches (numbered from 1, nearest first); at least one."""
        radar = self._radar(ieee, "bands")
        valid = range(1, len(BANDS) + 1)
        if (
            not isinstance(bands, list)
            or not bands
            or any(not isinstance(band, int) or isinstance(band, bool) or band not in valid for band in bands)
        ):
            raise RadarError(f"choose at least one band, numbered 1 to {len(BANDS)}")
        # One band per message, each once the last one is confirmed. Zigbee2MQTT runs a converter only
        # once per message, and the seven switches share one: in a single message only the first applied.
        # Each write rebuilds the whole bitmap from the state Zigbee2MQTT keeps, so two at once would undo
        # each other. The ones switched on go first, so the sensor never watches no band at all.
        changes = [
            (band, band in bands) for band in valid if radar.state.get(BAND_PROP.format(band)) is not (band in bands)
        ]
        for band, on in sorted(changes, key=lambda change: not change[1]):
            key = BAND_PROP.format(band)
            await self.publish(f"{self.base}/{radar.name}/set", {key: on})
            if not await self._confirmed(radar, key, on):
                raise RadarError(f"the sensor did not confirm band {band}: try again")

    async def _confirmed(self, radar: Radar, key: str, value: Any) -> bool:
        """Wait for Zigbee2MQTT to publish the new value of a setting."""
        deadline = time.monotonic() + CONFIRM_SECONDS
        while radar.state.get(key) != value:
            if time.monotonic() > deadline:
                return False
            await asyncio.sleep(0.1)
        return True

    async def set_settings(self, ieee: Any, delay: Any = None, sensitivity: Any = None) -> None:
        """How long it waits before saying nobody, and how sensitive it is (SNZB-06P24)."""
        radar = self._radar(ieee, "bands")
        payload: dict[str, int] = {}
        for value, (low, high), prop in (
            (delay, DELAY_RANGE, "pir_o_to_u_delay"),
            (sensitivity, SENSITIVITY_RANGE, "radar_sensitivity"),
        ):
            if value is None:
                continue
            if not isinstance(value, int) or isinstance(value, bool) or not low <= value <= high:
                raise RadarError(f"{prop} goes from {low} to {high}")
            payload[prop] = value
        if payload:
            await self.publish(f"{self.base}/{radar.name}/set", payload)

    def set_label(self, ieee: Any, label: Any) -> None:
        """The name of its tab; empty goes back to the one made from its Zigbee2MQTT name."""
        radar = self._radar(ieee)
        if not isinstance(label, str) or len(label.strip()) > MAX_LABEL:
            raise RadarError(f"a tab's name has at most {MAX_LABEL} characters")
        label = " ".join(label.split())
        if label:
            self.labels[radar.ieee] = label
        else:
            self.labels.pop(radar.ieee, None)
        self._save()
        self.broadcast({"type": "radar", "radar": self.describe_one(radar)})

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
        elif action == "bands":
            await self.set_bands(ieee, request.get("bands"))
        elif action == "settings":
            await self.set_settings(ieee, request.get("delay"), request.get("sensitivity"))
        elif action == "label":
            self.set_label(ieee, request.get("label"))
        elif action == "lamp":
            radar = self._radar(ieee, "bands")
            if self.dining is None:
                raise RadarError("the dining light is off in this house")
            try:
                self.dining.configure(radar, request.get("light"), request.get("enabled"))
            except ValueError as error:
                raise RadarError(str(error)) from error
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
                # Zigbee2MQTT answers a get with the whole state it keeps (zones, areas, settings). The
                # SNZB-06P24's bands have no get (Zigbee2MQTT 2.14 only logs an error), but its delay and
                # sensitivity do, and the answer carries the bands it keeps too.
                ask = {"native_zones": ""} if radar is not None and radar.kind == "map" else BANDS_GET
                if radar is not None:
                    with contextlib.suppress(Exception):
                        await self.publish(f"{self.base}/{radar.name}/get", ask)
            for radar in list(self.radars.values()):
                if radar.kind != "map":
                    continue  # only the maps track positions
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
                            radar.subscribed_at = time.time()
                        else:
                            radar.targets = []
                    except Exception as error:  # noqa: BLE001 - tried again on the next round
                        log.warning("Could not set tracking on %s: %s", radar.name, error)
                elif wanted and radar.tracking and now - radar.subscribed_at >= RESUBSCRIBE_SECONDS:
                    # Each ask lasts 3 minutes: ask again before it runs out, for as long as someone watches.
                    radar.subscribed_at = now
                    with contextlib.suppress(Exception):
                        await self.publish(f"{self.base}/{radar.name}/set", SUBSCRIBE)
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
            labels = raw.get("labels")
            self.labels = {str(k): str(v) for k, v in labels.items()} if isinstance(labels, dict) else {}
            written = raw.get("written")
            self.written = {
                str(ieee): entry
                for ieee, entry in (written if isinstance(written, dict) else {}).items()
                if isinstance(entry, dict)
                and isinstance(entry.get("base"), dict)
                and isinstance(entry.get("zones"), dict)
            }

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        data: dict[str, Any] = {"names": self.names}
        if self.labels:
            data["labels"] = self.labels
        if self.written:
            data["written"] = self.written
        temporary.write_text(json.dumps(data, ensure_ascii=False, indent=1))
        temporary.replace(self.path)


# -- the demo house ---------------------------------------------------------------


class DemoRadar:
    """An invented FP400 in the demo living room: two people wander, one sits on the sofa.

    Next to it an invented SNZB-06P24 over the dining table, its first five bands on, that
    sees someone for a while and then nobody, over and over."""

    IEEE = "0x54ef4410demo0001"
    NAME = "presencia_salon"
    BANDS_IEEE = "0xa4c13820demo0002"
    BANDS_NAME = "presencia_comedor"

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
        radars.labels.setdefault(self.IEEE, "Sala de estar")
        self.bands: dict[str, Any] = {
            "occupancy": True,
            "illuminance": 85,
            "pir_o_to_u_delay": 60,
            "radar_sensitivity": 0,
            "spatial_learning_state": "Clear",
            **{BAND_PROP.format(band): band <= 5 for band in range(1, len(BANDS) + 1)},
        }

    def start(self) -> None:
        self._send_devices()
        self._send_state()
        self._send_bands()

    def _send_devices(self) -> None:
        device = {
            "ieee_address": self.IEEE,
            "friendly_name": self.NAME,
            "definition": {"model": "FP400"},
            "options": {"tracking": self.tracking},
        }
        bands = {
            "ieee_address": self.BANDS_IEEE,
            "friendly_name": self.BANDS_NAME,
            "definition": {"model": "SNZB-06P24"},
        }
        self.radars.feed(f"{self.radars.base}/bridge/devices", json.dumps([device, bands]))

    def _send_bands(self) -> None:
        self.radars.feed(f"{self.radars.base}/{self.BANDS_NAME}", json.dumps(self.bands))

    def _send_state(self, **extra: Any) -> None:
        self.radars.feed(f"{self.radars.base}/{self.NAME}", json.dumps({**self.state, **extra}))

    async def publish(self, topic: str, payload: dict[str, Any]) -> None:
        if topic.endswith("/bridge/request/device/options"):
            self.tracking = bool(payload["options"].get("tracking"))
            return
        if topic.startswith(f"{self.radars.base}/{self.BANDS_NAME}/"):
            if topic.endswith("/set"):
                self.bands.update({key: value for key, value in payload.items() if key in self.bands})
                if payload.get("spatial_learning"):
                    self.bands["spatial_learning_state"] = "Learning"
            self._send_bands()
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
            # Someone at the table for 50 s of every 80, as if they came and went.
            at_table = time.time() % 80 < 50
            if at_table != self.bands["occupancy"]:
                self.bands["occupancy"] = at_table
                self.bands["spatial_learning_state"] = "Clear"
                self._send_bands()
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
        name = DemoRadar.BANDS_NAME
        entity_id = f"binary_sensor.{name}_occupancy"
        hub._put(entity_id, "on", "Comedor", "salon", _device=name, _platform="mqtt", device_class="occupancy")
    else:
        hub.mqtt_topics.extend(radars.topics)
        hub.on_mqtt = radars.feed
    radars.demo = demo[0] if demo else None
    radars.dining = DiningLight(
        hub,
        lambda: [radar for radar in radars.radars.values() if radar.kind == "bands"],
        path=None if hub.mode == "demo" or path is None else path.with_name("dining.json"),
    )
    radars.dining.on_change = radars.changed
    if demo:
        radars.dining.settings[DemoRadar.BANDS_IEEE] = {"enabled": True}
    return radars


def setup(app: web.Application, radars: Radars) -> None:
    """Keep the radars where the page's socket finds them, and run their tracking while the app runs."""
    app[RADARS] = radars
    tasks: list[asyncio.Task[None]] = []

    async def start(_app: web.Application) -> None:
        tasks.append(asyncio.create_task(radars.run()))
        if radars.dining is not None:
            tasks.append(asyncio.create_task(radars.dining.run()))
        if radars.demo is not None:
            radars.demo.start()
            tasks.append(asyncio.create_task(radars.demo.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()

    app.on_startup.append(start)
    app.on_cleanup.append(stop)
