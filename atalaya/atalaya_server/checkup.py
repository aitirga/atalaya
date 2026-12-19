"""The home's checkup: everything that should be working, asked at once, and what is wrong with it.

One button on the Sistema page runs it. It reads what Home Assistant already knows (states, the
registries, the integrations, its repairs, the automations and their last runs), asks the Supervisor
about the machine (disk, apps, backups, its own health checks), and adds what Atalaya's guards see
(the Zigbee network, the robot). Nothing is changed: it only looks.

`evaluate` turns all that into findings by area, each with a level (bad, warn, info) and the things
it is about. The page words them (strings-checkup.js): the server only gives codes and names, so
the same report reads in either language. A finding can be silenced item by item ("ignore"), for
the things that are off on purpose; what is silenced is kept in `ignored.json`.

Noise is the enemy of a checkup, so it judges devices, not entities: a device is offline when all of
its main entities are unavailable. A cloud appliance that is switched off (an oven, a washing
machine) is only "off"; a Zigbee device that stops answering is the real thing to fix (the entrance
sensor that lost the network on 2026-12-05 is why this exists).
"""

from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from . import card_design
from .ai import AssistantError, BudgetError
from .assistant_routes import _body, _fail, _same_origin
from .hub import Hub, HubError, log
from .viewer import normalize_address

LEVELS = ("ok", "info", "warn", "bad")
AREAS = ("ha", "system", "zigbee", "devices", "automations", "atalaya")
PENALTY = {"bad": 20, "warn": 5, "info": 0}

ZIGBEE_PLATFORMS = {"mqtt", "zha"}
FAILED_ENTRY_STATES = {"setup_error", "setup_retry", "migration_error", "failed_unload"}
LOW_BATTERY, EMPTY_BATTERY = 20, 10
STALE_SECONDS = 12 * 3600  # a 0.1° thermometer that has not changed in this long has stopped talking
ZIGBEE_SILENT_SECONDS = 600
TRACE_SECONDS = 48 * 3600
BACKUP_OLD, BACKUP_ANCIENT = 3 * 86400, 7 * 86400
DISK_WARN, DISK_BAD = 0.8, 0.9
CACHE_SECONDS = 30
ITEMS_KEPT = 40
# What a stored automation names that looks like an entity: "light.salon" in a target or a template.
_ENTITY_REF = re.compile(r"\b([a-z_]+)\.([a-z0-9_]+)\b")
_SKIPPED_KEYS = {"action", "service", "platform", "domain", "device_id", "id", "alias", "description"}
ENTITY_DOMAINS = {
    "alarm_control_panel", "automation", "binary_sensor", "button", "calendar", "camera", "climate",
    "counter", "cover", "device_tracker", "event", "fan", "humidifier", "image", "input_boolean",
    "input_button", "input_datetime", "input_number", "input_select", "input_text", "lawn_mower", "light",
    "lock", "media_player", "number", "person", "remote", "scene", "schedule", "script", "select",
    "sensor", "siren", "sun", "switch", "text", "timer", "todo", "update", "vacuum", "valve",
    "water_heater", "weather", "zone",
}  # fmt: skip


def _epoch(value: Any) -> float | None:
    if not isinstance(value, str) or not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def _number(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@dataclass
class Sources:
    """Everything the checkup looked at. None means it could not be asked (and says so)."""

    connected: bool
    version: str
    states: dict[str, dict[str, Any]]
    entities: dict[str, dict[str, Any]]
    integrations: list[dict[str, Any]] | None = None
    repairs: list[dict[str, Any]] | None = None
    host: dict[str, Any] | None = None
    addons: list[dict[str, Any]] | None = None
    resolution: dict[str, Any] | None = None
    automations: dict[str, dict[str, Any]] | None = None
    traces: list[dict[str, Any]] | None = None
    zigbee: dict[str, Any] | None = None
    robots: dict[str, dict[str, Any]] | None = None
    atalaya: str = ""
    now: float = field(default_factory=time.time)


@dataclass
class Finding:
    area: str
    code: str
    level: str
    items: list[dict[str, Any]] = field(default_factory=list)
    n: int | None = None  # how many, when it is not the number of items

    def keyed(self) -> Finding:
        for item in self.items:
            item.setdefault("key", f"{self.code}:{item.get('id', '')}")
        return self


def _name(entity_id: str, sources: Sources) -> str:
    state = sources.states.get(entity_id) or {}
    entry = sources.entities.get(entity_id) or {}
    return str((state.get("a") or {}).get("friendly_name") or entry.get("name") or entity_id)


# -- Home Assistant ----------------------------------------------------------------------------


def _ha(sources: Sources) -> list[Finding]:
    found: list[Finding] = []
    severity = {"critical": "bad", "error": "bad", "warning": "warn"}
    repairs = [r for r in sources.repairs or [] if not r.get("ignored") and not r.get("dismissed_version")]
    for level in ("bad", "warn"):
        items = [
            {
                "id": f"{r.get('domain')}.{r.get('issue_id')}",
                "name": str(r.get("domain") or ""),
                "detail": str(r.get("translation_key") or r.get("issue_id") or ""),
                "url": r.get("learn_more_url"),
            }
            for r in repairs
            if severity.get(str(r.get("severity")), "warn") == level
        ]
        if items:
            found.append(Finding("ha", "repair", level, items))
    failed = [
        {"id": e.get("domain"), "name": e.get("title") or e.get("name") or e.get("domain"), "detail": e.get("state")}
        for e in sources.integrations or []
        if e.get("state") in FAILED_ENTRY_STATES and not e.get("disabled")
    ]
    if failed:
        found.append(Finding("ha", "integration_failed", "bad", failed))
    updates = []
    for entity_id, state in sorted(sources.states.items()):
        if entity_id.startswith("update.") and state.get("s") == "on":
            attributes = state.get("a") or {}
            versions = f"{attributes.get('installed_version') or '?'} → {attributes.get('latest_version') or '?'}"
            name = str(attributes.get("title") or _name(entity_id, sources))
            updates.append({"id": entity_id, "name": name, "detail": versions})
    if updates:
        found.append(Finding("ha", "updates", "info", updates))
    return found


# -- the machine -------------------------------------------------------------------------------


def _system(sources: Sources) -> list[Finding]:
    found: list[Finding] = []
    host = sources.host or {}
    total, used = _number(host.get("disk_total")), _number(host.get("disk_used"))
    if total and used is not None:
        share = used / total
        if share >= DISK_WARN:
            level = "bad" if share >= DISK_BAD else "warn"
            found.append(Finding("system", "disk", level, [{"id": "disk", "detail": f"{share:.0%}"}]))

    stopped = [
        {"id": a.get("slug"), "name": a.get("name") or a.get("slug"), "detail": a.get("state")}
        for a in sources.addons or []
        if a.get("state") != "started" and a.get("boot") == "auto"
    ]
    if stopped:
        found.append(Finding("system", "addon_stopped", "bad", stopped))
    failed = [
        {"id": a.get("slug"), "name": a.get("name") or a.get("slug"), "detail": a.get("state")}
        for a in sources.addons or []
        if a.get("state") == "error" and a.get("boot") != "auto"
    ]
    if failed:
        found.append(Finding("system", "addon_error", "info", failed))

    # Backups: Home Assistant's own sensors say when the last automatic one worked.
    last = _epoch((sources.states.get("sensor.backup_last_successful_automatic_backup") or {}).get("s"))
    tried = _epoch((sources.states.get("sensor.backup_last_attempted_automatic_backup") or {}).get("s"))
    fresh_backup = last is not None and sources.now - last < BACKUP_OLD
    if last is not None and not fresh_backup:
        level = "bad" if sources.now - last >= BACKUP_ANCIENT else "warn"
        found.append(Finding("system", "backup_old", level, [{"id": "backup", "since": round(last)}]))
    if tried is not None and (last is None or tried - last > 3600):
        found.append(Finding("system", "backup_failed", "warn", [{"id": "backup", "since": round(tried)}]))

    resolution = sources.resolution or {}
    if resolution.get("unhealthy"):
        items = [{"id": str(r), "detail": str(r)} for r in resolution["unhealthy"]]
        found.append(Finding("system", "unhealthy", "bad", items))
    if resolution.get("unsupported"):
        items = [{"id": str(r), "detail": str(r)} for r in resolution["unsupported"]]
        found.append(Finding("system", "unsupported", "warn", items))
    issues = [
        {"id": i.get("uuid") or i.get("type"), "detail": str(i.get("type")), "name": i.get("reference") or ""}
        for i in resolution.get("issues") or []
        # The Supervisor only counts its own full backups: Home Assistant's automatic ones are enough.
        if not (i.get("type") == "no_current_backup" and fresh_backup)
    ]
    if issues:
        found.append(Finding("system", "supervisor_issue", "warn", issues))
    return found


# -- devices -----------------------------------------------------------------------------------


def _devices(sources: Sources) -> tuple[list[Finding], set[str]]:
    """Offline devices (judged by their main entities), entities without data, batteries, stale sensors."""
    iot = {i.get("domain"): str(i.get("iot_class") or "") for i in sources.integrations or []}
    by_device: dict[str, list[str]] = {}
    everything: dict[str, list[str]] = {}  # with the diagnostic ones: a battery of a dead device says nothing
    loose_down: list[str] = []
    for entity_id, entry in sources.entities.items():
        if entry.get("device"):
            everything.setdefault(str(entry["device"]), []).append(entity_id)
        if entry.get("category") or entity_id not in sources.states:
            continue
        if entry.get("device"):
            by_device.setdefault(str(entry["device"]), []).append(entity_id)
        elif sources.states[entity_id].get("s") == "unavailable" and not entry.get("hidden"):
            loose_down.append(entity_id)

    found: list[Finding] = []
    offline: dict[str, list[dict[str, Any]]] = {"zigbee": [], "local": [], "cloud": []}
    partial: list[dict[str, Any]] = []
    quiet: set[str] = set()  # entities of offline devices: not judged again (stale, batteries)
    for device, members in sorted(by_device.items()):
        down = [e for e in members if sources.states[e].get("s") == "unavailable"]
        if not down:
            continue
        platform = str(sources.entities[members[0]].get("platform") or "")
        since = min((t for e in down if (t := _epoch(sources.states[e].get("lc"))) is not None), default=None)
        item = {"id": device, "name": device, "since": round(since) if since else None, "detail": platform}
        if len(down) == len(members):
            kind = (
                "zigbee"
                if platform in ZIGBEE_PLATFORMS
                else "cloud"
                # A player is a speaker or a computer that comes and goes (a Mac asleep, an AirPlay
                # receiver switched off): Music Assistant keeps one, with its buttons, for each it has seen.
                if iot.get(platform, "").startswith("cloud") or any(e.startswith("media_player.") for e in members)
                else "local"
            )
            offline[kind].append(item)
            quiet.update(everything.get(device, members))
        else:
            partial.append({**item, "n": len(down), "of": len(members)})
    if offline["zigbee"]:
        found.append(Finding("zigbee", "zigbee_offline", "bad", offline["zigbee"]))
    if offline["local"]:
        found.append(Finding("devices", "device_offline", "warn", offline["local"]))
    if offline["cloud"]:
        found.append(Finding("devices", "device_off", "info", offline["cloud"]))
    loose = [{"id": e, "name": _name(e, sources), "n": 1, "of": 1} for e in sorted(loose_down)]
    if partial or loose:
        items = sorted(partial, key=lambda i: -i["n"]) + loose
        found.append(Finding("devices", "entities_down", "info", items, n=sum(i["n"] for i in items)))

    # Batteries: phones look after themselves, the house's sensors do not.
    low: dict[str, list[dict[str, Any]]] = {"bad": [], "warn": []}
    for entity_id, state in sorted(sources.states.items()):
        entry = sources.entities.get(entity_id) or {}
        attributes = state.get("a") or {}
        if attributes.get("device_class") != "battery" or entry.get("platform") == "mobile_app" or entity_id in quiet:
            continue
        device = str(entry.get("device") or _name(entity_id, sources))
        if entity_id.startswith("binary_sensor.") and state.get("s") == "on":
            low["warn"].append({"id": entity_id, "name": device})
        elif entity_id.startswith("sensor.") and (level := _number(state.get("s"))) is not None and level < LOW_BATTERY:
            bucket = "bad" if level < EMPTY_BATTERY else "warn"
            low[bucket].append({"id": entity_id, "name": device, "detail": f"{level:.0f} %"})
    for level in ("bad", "warn"):
        if low[level]:
            found.append(Finding("devices", "battery_low", level, low[level]))

    # Thermometers that stopped: a Zigbee one changes every few minutes, by a tenth of a degree.
    stale = []
    for entity_id, state in sorted(sources.states.items()):
        entry = sources.entities.get(entity_id) or {}
        attributes = state.get("a") or {}
        if (
            not entity_id.startswith("sensor.")
            or entry.get("platform") not in ZIGBEE_PLATFORMS
            or attributes.get("device_class") not in ("temperature", "humidity")
            or entity_id in quiet
            or entry.get("category")
            or state.get("s") in ("unavailable", "unknown")
        ):
            continue
        changed = _epoch(state.get("lc"))
        if changed is not None and sources.now - changed > STALE_SECONDS:
            stale.append({"id": entity_id, "name": _name(entity_id, sources), "since": round(changed)})
    if stale:
        found.append(Finding("devices", "sensor_stale", "warn", stale))
    return found, quiet


# -- the Zigbee network ------------------------------------------------------------------------


def _zigbee(sources: Sources) -> list[Finding]:
    guard = sources.zigbee
    if not guard or not guard.get("enabled"):
        return []
    found: list[Finding] = []
    if guard.get("condition") == "lost":  # not Zigbee2MQTT's fault: its coordinator is off the network
        found.append(Finding("zigbee", "coordinator_lost", "bad", [{"id": guard.get("address") or "coordinator"}]))
    elif not guard.get("online"):
        found.append(Finding("zigbee", "z2m_offline", "bad", [{"id": "bridge"}]))
    elif (guard.get("silence") or 0) >= ZIGBEE_SILENT_SECONDS:
        found.append(Finding("zigbee", "zigbee_silent", "bad", [{"id": "silence", "n": guard["silence"]}]))
    day_ago = sources.now - 86400
    recent = [i for i in guard.get("incidents") or [] if (_number(i.get("at")) or 0) >= day_ago]
    if recent:
        found.append(Finding("zigbee", "zigbee_incidents", "info", [{"id": "incidents", "n": len(recent)}]))
    return found


# -- automations -------------------------------------------------------------------------------


def _references(config: Any, skip: bool = False) -> set[str]:
    """The entity ids a stored automation names, in targets, conditions and templates alike."""
    if isinstance(config, dict):
        return set().union(*(_references(value, key in _SKIPPED_KEYS) for key, value in config.items()))
    if isinstance(config, list):
        return set().union(*(_references(value, skip) for value in config))
    if isinstance(config, str) and not skip:
        # "sensor.termometro_" ~ room is the start of a name built in a template, not a name.
        return {f"{d}.{o}" for d, o in _ENTITY_REF.findall(config) if d in ENTITY_DOMAINS and not o.endswith("_")}
    return set()


def _created(config: Any) -> set[str]:
    """The scenes an automation makes itself (scene.create), which only exist once it has run."""
    if isinstance(config, dict):
        made = {f"scene.{config['scene_id']}"} if isinstance(config.get("scene_id"), str) else set()
        return made.union(*(_created(value) for value in config.values()))
    if isinstance(config, list):
        return set().union(*(_created(value) for value in config))
    return set()


def _automations(sources: Sources) -> list[Finding]:
    found: list[Finding] = []
    autos = {e: s for e, s in sources.states.items() if e.startswith("automation.")}
    broken = [{"id": e, "name": _name(e, sources)} for e, s in sorted(autos.items()) if s.get("s") == "unavailable"]
    if broken:
        found.append(Finding("automations", "automation_broken", "bad", broken))

    by_config_id = {str((s.get("a") or {}).get("id")): e for e, s in autos.items() if (s.get("a") or {}).get("id")}
    errors: dict[str, dict[str, Any]] = {}
    for trace in sources.traces or []:
        started = _epoch((trace.get("timestamp") or {}).get("start"))
        if started is None or sources.now - started > TRACE_SECONDS:
            continue
        if not trace.get("error") and trace.get("script_execution") != "error":
            continue
        entity_id = by_config_id.get(str(trace.get("item_id")))
        if entity_id is None:
            continue
        kept = errors.get(entity_id)
        if kept is None or started > kept["since"]:
            errors[entity_id] = {
                "id": entity_id,
                "name": _name(entity_id, sources),
                "since": round(started),
                "detail": str(trace.get("error") or "")[:200],
            }
    if errors:
        found.append(
            Finding("automations", "automation_error", "warn", sorted(errors.values(), key=lambda i: -i["since"]))
        )

    missing = []
    for entity_id, config in sorted((sources.automations or {}).items()):
        if autos.get(entity_id, {}).get("s") == "off":
            continue
        gone = sorted(_references(config) - _created(config) - sources.states.keys())
        if gone:
            missing.append({"id": entity_id, "name": _name(entity_id, sources), "detail": ", ".join(gone[:6])})
    if missing:
        found.append(Finding("automations", "automation_missing", "warn", missing))

    off = [{"id": e, "name": _name(e, sources)} for e, s in sorted(autos.items()) if s.get("s") == "off"]
    if off:
        found.append(Finding("automations", "automation_off", "info", off))
    return found


# -- Atalaya's own -----------------------------------------------------------------------------


def _atalaya(sources: Sources) -> list[Finding]:
    found: list[Finding] = []
    notices = [
        {"id": f"{robot}:{notice.get('kind')}", "name": info.get("name") or robot, "detail": str(notice.get("kind"))}
        for robot, info in (sources.robots or {}).items()
        for notice in info.get("notices") or []
    ]
    if notices:
        found.append(Finding("atalaya", "robot", "warn", notices))
    unasked = [
        name
        for name, value in (
            ("integrations", sources.integrations),
            ("repairs", sources.repairs),
            ("supervisor", sources.addons),
            ("automations", sources.automations),
            ("traces", sources.traces),
        )
        if value is None
    ]
    if unasked:
        found.append(Finding("atalaya", "unasked", "info", [{"id": name, "detail": name} for name in unasked]))
    return found


# -- the report --------------------------------------------------------------------------------


def _facts(sources: Sources) -> dict[str, Any]:
    host = sources.host or {}
    devices = {str(e["device"]) for e in sources.entities.values() if e.get("device")}
    autos = [e for e in sources.states if e.startswith("automation.")]
    backup = _epoch((sources.states.get("sensor.backup_last_successful_automatic_backup") or {}).get("s"))
    return {
        "ha": {"version": sources.version, "integrations": len(sources.integrations or []) or None},
        "system": {
            "disk_used": _number(host.get("disk_used")),
            "disk_total": _number(host.get("disk_total")),
            "addons": len(sources.addons) if sources.addons is not None else None,
            "backup": round(backup) if backup else None,
        },
        "zigbee": {
            "enabled": bool((sources.zigbee or {}).get("enabled")),
            "channel": (sources.zigbee or {}).get("channel"),
            "devices": (sources.zigbee or {}).get("devices"),
        },
        "devices": {"devices": len(devices), "entities": len(sources.states)},
        "automations": {"automations": len(autos)},
        "atalaya": {"version": sources.atalaya, "robots": len(sources.robots or {})},
    }


def evaluate(sources: Sources, ignored: Iterable[str] = ()) -> dict[str, Any]:
    """The report: findings by area, worst first, with a score out of 100 and what was silenced."""
    silenced = set(ignored)
    if not sources.connected:
        findings = [Finding("ha", "ha_down", "bad", [{"id": "ha"}])]
    else:
        device_findings, _ = _devices(sources)
        findings = [
            *_ha(sources),
            *_system(sources),
            *_zigbee(sources),
            *device_findings,
            *_automations(sources),
            *_atalaya(sources),
        ]

    kept: list[Finding] = []
    hidden = 0
    for finding in findings:
        finding.keyed()
        visible = [i for i in finding.items if i["key"] not in silenced]
        hidden += len(finding.items) - len(visible)
        if finding.items and not visible:
            continue
        finding.items = visible
        kept.append(finding)

    rank = {level: index for index, level in enumerate(LEVELS)}
    areas = []
    for area in AREAS:
        mine = sorted((f for f in kept if f.area == area), key=lambda f: -rank[f.level])
        level = mine[0].level if mine and mine[0].level != "info" else "ok"
        areas.append(
            {
                "id": area,
                "level": level,
                "findings": [
                    {
                        "code": f.code,
                        "level": f.level,
                        "n": f.n if f.n is not None else len(f.items),
                        "items": f.items[:ITEMS_KEPT],
                    }
                    for f in mine
                ],
            }
        )
    score = max(0, 100 - sum(PENALTY[f.level] for f in kept))
    worst = max((rank[f.level] for f in kept if f.level != "info"), default=0)
    return {
        "at": round(sources.now),
        "level": LEVELS[worst],
        "score": score,
        "counts": {level: sum(1 for f in kept if f.level == level) for level in ("bad", "warn", "info")},
        "areas": areas,
        "ignored": hidden,
        "facts": _facts(sources),
    }


# -- asking ------------------------------------------------------------------------------------


async def _try(label: str, work: Any) -> Any:
    try:
        return await work
    except (
        HubError,
        aiohttp.ClientError,
        NotImplementedError,
        OSError,
        TimeoutError,
        KeyError,
        TypeError,
        ValueError,
    ) as error:
        log.info("Checkup could not ask for %s: %s", label, error)
        return None


Reader = Callable[[str], Awaitable[Any]]  # a Supervisor endpoint's data, read


def through_core(hub: Hub) -> Reader:
    """The Supervisor through Home Assistant's WebSocket: only with an administrator's token (outside the app)."""

    async def read(endpoint: str) -> Any:
        return await hub.ask("supervisor/api", endpoint=endpoint, method="get")

    return read


def from_inside(token: str, base: str = "http://supervisor") -> Reader:
    """The Supervisor straight from inside the app (hassio_api, default role: only its /info endpoints)."""

    async def read(endpoint: str) -> Any:
        timeout = aiohttp.ClientTimeout(total=15)
        headers = {"Authorization": f"Bearer {token}"}
        async with aiohttp.ClientSession(timeout=timeout) as http, http.get(base + endpoint, headers=headers) as answer:
            body = await answer.json(content_type=None)
            if answer.status != 200 or not isinstance(body, dict) or body.get("result") != "ok":
                message = body.get("message") if isinstance(body, dict) else None
                raise HubError(f"Supervisor {endpoint}: {message or answer.status}")
            return body.get("data")

    return read


async def _supervisor(ask: Reader) -> tuple[dict[str, Any] | None, list[dict[str, Any]] | None, dict[str, Any] | None]:
    # /supervisor/info lists the apps with their state, and the default role may read it.
    host, info, resolution = await asyncio.gather(
        _try("host", ask("/host/info")),
        _try("apps", ask("/supervisor/info")),
        _try("resolution", ask("/resolution/info")),
    )
    listed = info if isinstance(info, dict) else None
    addons = None
    if isinstance(listed, dict):
        addons = [dict(a) for a in listed.get("addons") or [] if isinstance(a, dict)]
        # Only the stopped ones need their details: should they be running?
        infos = await asyncio.gather(
            *(_try(a["slug"], ask(f"/addons/{a['slug']}/info")) for a in addons if a.get("state") != "started")
        )
        boots = {str(i.get("slug")): i.get("boot") for i in infos if isinstance(i, dict)}
        for addon in addons:
            addon["boot"] = boots.get(str(addon.get("slug")), "auto" if addon.get("state") == "started" else None)
    return (host if isinstance(host, dict) else None), addons, (resolution if isinstance(resolution, dict) else None)


async def gather(
    hub: Hub,
    *,
    zigbee: dict[str, Any] | None,
    robots: dict[str, dict[str, Any]] | None,
    atalaya: str,
    supervisor: Reader | None = None,
) -> Sources:
    sources = Sources(
        connected=hub.connected,
        version=str(hub.home.get("version") or ""),
        states=dict(hub.states),
        entities=dict(hub.entities),
        zigbee=zigbee,
        robots=robots,
        atalaya=atalaya,
    )
    if not hub.connected:
        return sources
    automation_ids = [e for e in sources.states if e.startswith("automation.")]

    async def configs() -> dict[str, dict[str, Any]]:
        found = await asyncio.gather(*(_try(e, hub.get_config("automation", e)) for e in automation_ids))
        return {e: c for e, c in zip(automation_ids, found, strict=True) if c}

    async def traces() -> list[dict[str, Any]]:
        return list(await hub.ask("trace/list", domain="automation") or [])

    async def repairs() -> list[dict[str, Any]]:
        return list((await hub.ask("repairs/list_issues") or {}).get("issues") or [])

    async def integrations() -> list[dict[str, Any]]:
        return list((await hub.integrations()).get("installed") or [])

    (
        sources.integrations,
        sources.repairs,
        sources.automations,
        sources.traces,
        (sources.host, sources.addons, sources.resolution),
    ) = await asyncio.gather(
        _try("integrations", integrations()),
        _try("repairs", repairs()),
        _try("automations", configs()),
        _try("traces", traces()),
        _supervisor(supervisor or through_core(hub)),
    )
    return sources


class Checkup:
    """Runs the checkup (at most every CACHE_SECONDS) and remembers what the owner silenced."""

    def __init__(
        self, hub: Hub, path: Path | None, extras: Callable[[], dict[str, Any]], clock: Callable[[], float] = time.time
    ) -> None:
        self.hub = hub
        self.path = path
        self.extras = extras  # zigbee, robots and atalaya: what Atalaya's own guards see
        self.clock = clock
        self.ignored: set[str] = set()
        self.last: dict[str, Any] | None = None
        self._sources: Sources | None = None
        self._lock = asyncio.Lock()
        self._load()

    async def run(self, fresh: bool = False) -> dict[str, Any]:
        async with self._lock:
            if fresh or self._sources is None or self.clock() - self._sources.now > CACHE_SECONDS:
                sources = await gather(self.hub, **self.extras())
                self._sources = demo_sources(sources) if self.hub.mode == "demo" else sources
            self.last = evaluate(self._sources, self.ignored)
            return self.last

    def ignore(self, key: str, ignore: bool) -> dict[str, Any] | None:
        if not key or len(key) > 300:
            raise ValueError("bad key")
        (self.ignored.add if ignore else self.ignored.discard)(key)
        self._save()
        if self._sources is not None:
            self.last = evaluate(self._sources, self.ignored)
        return self.last

    def forgive_all(self) -> dict[str, Any] | None:
        self.ignored.clear()
        self._save()
        if self._sources is not None:
            self.last = evaluate(self._sources, self.ignored)
        return self.last

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.warning("Could not read %s: %s", self.path, error)
            return
        if isinstance(raw, list):
            self.ignored = {str(key) for key in raw}

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        temporary.write_text(json.dumps(sorted(self.ignored), ensure_ascii=False, indent=1))
        temporary.replace(self.path)


def summary_text(report: dict[str, Any]) -> str:
    """The report in plain lines, for the model that explains it."""
    lines = [f"score {report['score']}/100, level {report['level']}"]
    for area in report["areas"]:
        for finding in area["findings"]:
            things = "; ".join(
                " ".join(str(part) for part in (item.get("name"), item.get("detail")) if part) or str(item.get("id"))
                for item in finding["items"][:12]
            )
            lines.append(f"[{finding['level']}] {area['id']}/{finding['code']} ({finding['n']}): {things}")
    return "\n".join(lines)


# -- the demo ----------------------------------------------------------------------------------


def demo_sources(sources: Sources) -> Sources:
    """What the demo house's machine says: a full disk is far, a backup is late, an app has stopped."""
    now = sources.now
    sources.host = {"disk_total": 116.7, "disk_used": 41.2}
    sources.addons = [
        {"slug": "core_mosquitto", "name": "Mosquitto broker", "state": "started", "boot": "auto"},
        {"slug": "zigbee2mqtt", "name": "Zigbee2MQTT", "state": "started", "boot": "auto"},
        {"slug": "core_samba", "name": "Samba share", "state": "stopped", "boot": "auto"},
    ]
    sources.resolution = {"unhealthy": [], "unsupported": [], "issues": []}
    sources.repairs = [
        {"domain": "tado", "issue_id": "deprecated_yaml", "severity": "warning", "translation_key": "deprecated_yaml"}
    ]
    sources.states = {
        **sources.states,
        "sensor.backup_last_successful_automatic_backup": {"s": datetime.fromtimestamp(now - 4.2 * 86400).isoformat()},
        "sensor.backup_last_attempted_automatic_backup": {"s": datetime.fromtimestamp(now - 4.2 * 86400).isoformat()},
    }
    first = next((e for e in sorted(sources.states) if e.startswith("automation.")), None)
    if first:
        sources.automations = {
            first: {"triggers": [{"trigger": "state", "entity_id": "binary_sensor.pasillo_movimiento"}]}
        }
        config_id = (sources.states[first].get("a") or {}).get("id") or "demo"
        sources.states[first] = {
            **sources.states[first],
            "a": {**(sources.states[first].get("a") or {}), "id": config_id},
        }
        sources.traces = [
            {
                "item_id": config_id,
                "script_execution": "error",
                "error": "Unable to find referenced entities light.pasillo",
                "timestamp": {"start": datetime.fromtimestamp(now - 3 * 3600).isoformat()},
            }
        ]
    else:
        sources.automations, sources.traces = {}, []
    sources.zigbee = {"enabled": True, "online": True, "channel": 20, "devices": 14, "silence": 12, "incidents": []}
    return sources


# -- the routes --------------------------------------------------------------------------------

CHECKUP = web.AppKey("checkup", Checkup)
EXPLAIN_SCHEMA = {
    "type": "object",
    "properties": {
        "summary": {"type": "string"},
        "steps": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"title": {"type": "string"}, "why": {"type": "string"}},
                "required": ["title", "why"],
                "additionalProperties": False,
            },
        },
    },
    "required": ["summary", "steps"],
    "additionalProperties": False,
}
EXPLAIN_INSTRUCTIONS = (
    "You look after a smart home run by Home Assistant, Zigbee2MQTT and the Atalaya dashboard. "
    "You get the result of an automatic checkup: one line per finding, with its level (bad, warn, info), "
    "its area and code, and the things it is about. Write for the owner, in {lang}, warmly and briefly: "
    "`summary` is two or three sentences on how the house is and what matters most; `steps` are at most "
    "five concrete things to do, most urgent first, each with a short title and why it matters. "
    "Info findings are usually fine (an appliance switched off, an update waiting): mention them only if "
    "worth it. Never invent problems that are not in the report. If all is well, say so and give no steps."
)


def setup(app: web.Application, checkup: Checkup, assistant: Any = None) -> None:
    app[CHECKUP] = checkup
    app.router.add_get("/api/checkup", _get)
    app.router.add_post("/api/checkup/ignore", _ignore)
    if assistant is not None and assistant.enabled:
        app[_EXPLAINER] = assistant
        app.router.add_post("/api/checkup/explain", _explain)


_EXPLAINER = web.AppKey("checkup_explainer", object)


async def _get(request: web.Request) -> web.Response:
    """Run the checkup (fresh with ?fresh=1, else at most every half minute)."""
    _same_origin(request)
    report = await request.app[CHECKUP].run(fresh=request.query.get("fresh") == "1")
    return web.json_response({"ok": True, **report, "explains": _EXPLAINER in request.app})


async def _ignore(request: web.Request) -> web.Response:
    """Silence one thing ({"key", "ignore": true}), hear it again (false), or hear everything ({"all": true})."""
    body = await _body(request)
    checkup = request.app[CHECKUP]
    try:
        report = (
            checkup.forgive_all()
            if body.get("all")
            else checkup.ignore(str(body.get("key") or ""), body.get("ignore") is not False)
        )
    except ValueError as error:
        return _fail(str(error))
    if report is None:
        report = await checkup.run()
    return web.json_response({"ok": True, **report, "explains": _EXPLAINER in request.app})


async def _explain(request: web.Request) -> web.Response:
    """The last report, read by the cheap model: how the house is and what to do first."""
    body = await _body(request)
    lang = "English" if body.get("lang") == "en" else "Spanish (Spain)"
    assistant = request.app[_EXPLAINER]
    checkup = request.app[CHECKUP]
    report = checkup.last or await checkup.run()
    try:
        assistant.budget.take("quick", normalize_address(request.remote))
        answer = await assistant.structured(
            EXPLAIN_INSTRUCTIONS.format(lang=lang), summary_text(report), EXPLAIN_SCHEMA, card=True
        )
    except BudgetError as error:
        return _fail(str(error), 429)
    except AssistantError as error:
        return _fail(str(error), 502)
    return web.json_response(
        {
            "ok": True,
            **card_design.fields(answer),
            "summary": answer.get("summary", ""),
            "steps": answer.get("steps", [])[:5],
        }
    )
