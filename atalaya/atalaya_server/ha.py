"""A hub fed by a real Home Assistant over its WebSocket API."""

from __future__ import annotations

import asyncio
import json
import math
import time
from collections import Counter
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import aiohttp

from .hub import Hub, HubError, HubTimeout, buckets_for, log, notification, resample, slim_state
from .viewer import normalize_mac

COMMAND_TIMEOUT = 30
SPEECH_TIMEOUT = 60  # a long message from a cloud voice
ANNOUNCE_EVENT = "atalaya_announce"
ALEXA_EVENT = "atalaya_alexa"
HISTORY_CACHE_SECONDS = 60
PAST_HISTORY_CACHE_SECONDS = 3600
MAX_HISTORY_CACHE = 400
# Domains whose chart follows an attribute rather than the state.
_HISTORY_ATTRIBUTE = {"climate": "current_temperature", "weather": "temperature"}
_REGISTRY_EVENTS = (
    "area_registry_updated",
    "floor_registry_updated",
    "device_registry_updated",
    "entity_registry_updated",
)


class HAHub(Hub):
    def __init__(self, ws_url: str, token: str, mode: str) -> None:
        super().__init__()
        self.mode = mode
        self._ws_url = ws_url
        self._token = token
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._next_id = 0
        self._results: dict[int, asyncio.Future[Any]] = {}
        self._handlers: dict[int, Callable[[dict[str, Any]], None]] = {}
        self._registry_reload: asyncio.Task[None] | None = None
        # HealthKit readings stay out of shared states, snapshots and assistant tools.
        self.health_sensors: dict[str, tuple[str, str]] = {}
        self.health_states: dict[str, dict] = {}
        self._new_sensors: dict[str, dict] = {}
        self._entry_entities: Counter[str] = Counter()
        self._entry_devices: Counter[str] = Counter()
        self._history_cache: dict[tuple[str, int, int | None], tuple[float, list[list[float]]]] = {}
        # Home Assistant's REST API, for what its WebSocket API does not offer (saving automations).
        self.rest_url: str | None = None

    # -- connection --------------------------------------------------------

    async def run(self) -> None:
        delay = 1.0
        async with aiohttp.ClientSession() as http:
            while True:
                started = time.monotonic()
                try:
                    await self._session(http)
                except asyncio.CancelledError:
                    raise
                except Exception as error:  # noqa: BLE001 - any failure means "reconnect"
                    log.warning("Home Assistant connection lost: %s", error)
                finally:
                    self._disconnected()
                delay = 1.0 if time.monotonic() - started > 60 else min(delay * 2, 30.0)
                await asyncio.sleep(delay)

    def _disconnected(self) -> None:
        self._ws = None
        if self._registry_reload is not None:
            self._registry_reload.cancel()
            self._registry_reload = None
        for future in self._results.values():
            if not future.done():
                future.set_exception(HubError("Home Assistant is not connected"))
        self._results.clear()
        self._handlers.clear()
        self._new_sensors.clear()
        if self.connected:
            self.connected = False
            self.broadcast({"type": "status", "connected": False})

    async def _session(self, http: aiohttp.ClientSession) -> None:
        async with http.ws_connect(self._ws_url, heartbeat=30, max_msg_size=0) as ws:
            hello = await ws.receive_json(timeout=COMMAND_TIMEOUT)
            if hello.get("type") != "auth_required":
                raise HubError(f"unexpected greeting: {hello.get('type')}")
            await ws.send_json({"type": "auth", "access_token": self._token})
            answer = await ws.receive_json(timeout=COMMAND_TIMEOUT)
            if answer.get("type") != "auth_ok":
                raise HubError(f"authentication refused: {answer.get('message', answer.get('type'))}")

            self._ws = ws
            reader = asyncio.create_task(self._read(ws))
            try:
                await self._bootstrap()
                log.info(
                    "Connected to Home Assistant %s: %d entities in %d areas",
                    self.home.get("version"),
                    len(self.states),
                    len(self.areas),
                )
                await reader
            finally:
                reader.cancel()
                await asyncio.gather(reader, return_exceptions=True)

    async def _read(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        async for message in ws:
            if message.type is not aiohttp.WSMsgType.TEXT:
                continue
            payload = message.json()
            kind, ident = payload.get("type"), payload.get("id")
            if kind == "result":
                future = self._results.pop(ident, None)
                if future is None or future.done():
                    continue
                if payload.get("success"):
                    future.set_result(payload.get("result"))
                else:
                    error = payload.get("error") or {}
                    future.set_exception(HubError(str(error.get("message") or error.get("code") or "failed")))
            elif kind == "event":
                handler = self._handlers.get(ident)
                if handler is not None:
                    try:
                        handler(payload.get("event") or {})
                    except Exception:  # noqa: BLE001 - one bad event must not end the session
                        log.exception("event handler failed")

    async def _command(self, type_: str, **fields: Any) -> Any:
        if self._ws is None or self._ws.closed:
            raise HubError("Home Assistant is not connected")
        self._next_id += 1
        ident = self._next_id
        future: asyncio.Future[Any] = asyncio.get_running_loop().create_future()
        self._results[ident] = future
        try:
            async with asyncio.timeout(COMMAND_TIMEOUT):
                await self._ws.send_json({"id": ident, "type": type_, **fields})
                return await future
        except TimeoutError:
            raise HubTimeout(f"{type_} timed out") from None
        except (aiohttp.ClientError, ConnectionError) as error:
            raise HubError("Home Assistant is not connected") from error
        finally:
            self._results.pop(ident, None)

    async def _subscribe(self, handler: Callable[[dict[str, Any]], None], type_: str, **fields: Any) -> None:
        # The id is known before the command is sent, so no event can slip past.
        ident = self._next_id + 1
        self._handlers[ident] = handler
        try:
            await self._command(type_, **fields)
        except (Exception, asyncio.CancelledError):
            self._handlers.pop(ident, None)
            raise

    # -- loading -----------------------------------------------------------

    async def _bootstrap(self) -> None:
        config = await self._command("get_config")
        self.home = {
            "name": config.get("location_name"),
            "version": config.get("version"),
            "time_zone": config.get("time_zone"),
            "language": config.get("language"),
            "temperature_unit": (config.get("unit_system") or {}).get("temperature", "°C"),
            # Where a browser on the home network finds Home Assistant itself, when it is set.
            "url": (config.get("internal_url") or config.get("external_url") or "").rstrip("/") or None,
            # Where the sun is seen from, for the 3D model's replay of the day: the town, not the house.
            "sun_at": _town(config.get("latitude"), config.get("longitude")),
        }
        await self._subscribe(self._on_state_changed, "subscribe_events", event_type="state_changed")
        await self._subscribe(self._on_announce_event, "subscribe_events", event_type=ANNOUNCE_EVENT)
        await self._subscribe(self._on_alexa_event, "subscribe_events", event_type=ALEXA_EVENT)
        for event_type in _REGISTRY_EVENTS:
            await self._subscribe(self._on_registry_updated, "subscribe_events", event_type=event_type)
        await self._load_registries()
        states = {s["entity_id"]: slim_state(s) for s in await self._command("get_states")}
        self.health_states = {key: states.pop(key) for key in self.health_sensors if key in states}
        self.states = states
        self.sees_everyone = await self._owner_people()
        await self._subscribe_weather()
        await self._subscribe_notifications()
        await self._subscribe_mqtt()
        self.connected = True
        self.broadcast_snapshot()

    async def _owner_people(self) -> set[str]:
        """The people linked to Home Assistant's owner account: they see where everybody is."""
        try:
            users = await self._command("config/auth/list")
        except HubError as error:  # the token is not an administrator's
            log.info("cannot tell who owns this Home Assistant (%s): nobody sees the others' presence", error)
            return set()
        owners = {user.get("id") for user in users or [] if user.get("is_owner")}
        return {
            entity_id
            for entity_id, state in self.states.items()
            if entity_id.startswith("person.") and state["a"].get("user_id") in owners
        }

    async def _load_registries(self) -> None:
        pending = set(self._new_sensors)
        areas, devices, entities = await asyncio.gather(
            self._command("config/area_registry/list"),
            self._command("config/device_registry/list"),
            self._command("config/entity_registry/list"),
        )
        try:
            floors = await self._command("config/floor_registry/list")
        except HubError:
            floors = []
        self.floors = [{"id": f["floor_id"], "name": f["name"], "level": f.get("level")} for f in floors]
        self.areas = [{"id": a["area_id"], "name": a["name"], "floor": a.get("floor_id")} for a in areas]

        by_device = {d["id"]: d for d in devices}
        self._entry_devices = Counter(entry for d in devices for entry in d.get("config_entries") or [])
        self._entry_entities = Counter(e["config_entry_id"] for e in entities if e.get("config_entry_id"))
        # Every device the router has ever seen, disabled trackers included: its MAC is the unique id.
        # The router names the device (its own name on the network), not the tracker.
        self.lan_names = {
            mac: _lan_name(entity, by_device.get(entity.get("device_id") or "", {}))
            for entity in entities
            if entity["entity_id"].startswith("device_tracker.") and (mac := normalize_mac(entity.get("unique_id")))
        }
        registry: dict[str, dict[str, Any]] = {}
        health = {}
        for entity in entities:
            if entity["entity_id"].startswith("sensor.") and entity.get("platform") == "mobile_app":
                # The prefix is a private webhook ID. Never expose or persist it.
                _, marker, metric = (entity.get("unique_id") or "").rpartition("_health_")
                if marker:
                    health[entity["entity_id"]] = (entity.get("config_entry_id"), metric)
                    continue
            if entity.get("disabled_by"):
                continue
            device = by_device.get(entity.get("device_id") or "", {})
            registry[entity["entity_id"]] = {
                "area": entity.get("area_id") or device.get("area_id"),
                "name": entity.get("name") or entity.get("original_name"),
                "device": device.get("name_by_user") or device.get("name"),
                "model": device.get("model"),
                "hidden": bool(entity.get("hidden_by")),
                "category": entity.get("entity_category"),
                "platform": entity.get("platform"),
                "entry": entity.get("config_entry_id"),
            }
            if entity["entity_id"] in self.always_on:  # a plug's switch kept on (Hub.keep_on): hidden too
                registry[entity["entity_id"]].update(hidden=True, hidden_by_registry=bool(entity.get("hidden_by")))
        for key in pending:
            if key in self._new_sensors:
                self.states[key] = self._new_sensors.pop(key)
        self.health_sensors = health
        self.health_states = {k: v for k, v in self.health_states.items() if k in health}
        for key in health:
            if key in self.states:
                self.health_states[key] = self.states.pop(key)
            self._pending.pop(key, None)
        self.entities = registry

    def _on_state_changed(self, event: dict[str, Any]) -> None:
        data = event.get("data") or {}
        entity_id, new_state = data.get("entity_id"), data.get("new_state")
        if entity_id in self.health_sensors:
            if new_state:
                self.health_states[entity_id] = slim_state(new_state)
            else:
                self.health_states.pop(entity_id, None)
        elif (
            entity_id
            and entity_id.startswith("sensor.")
            and entity_id not in self.entities
            and entity_id not in self.states
        ):
            # Newly enabled HealthKit sensors can arrive before the registry refresh.
            if new_state:
                self._new_sensors[entity_id] = slim_state(new_state)
                self._on_registry_updated({})
            else:
                self._new_sensors.pop(entity_id, None)
        elif entity_id:
            self.set_state(entity_id, slim_state(new_state) if new_state else None)

    def _on_announce_event(self, event: dict[str, Any]) -> None:
        if self.on_announce is not None:
            self.on_announce(event.get("data") or {})

    def _on_alexa_event(self, event: dict[str, Any]) -> None:
        if self.on_alexa is not None:
            self.on_alexa(event.get("data") or {})

    def _on_registry_updated(self, _event: dict[str, Any]) -> None:
        if self._registry_reload is None or self._registry_reload.done():
            self._registry_reload = asyncio.create_task(self._reload_registries_soon())

    async def _reload_registries_soon(self) -> None:
        await asyncio.sleep(2)  # registry edits arrive in bursts
        try:
            await self._load_registries()
        except HubError as error:
            log.warning("could not reload the registries: %s", error)
            return
        self.broadcast_snapshot()
        if self._new_sensors:
            self._registry_reload = asyncio.create_task(self._reload_registries_soon())

    async def _subscribe_weather(self) -> None:
        entity_id = next((e for e in sorted(self.states) if e.startswith("weather.")), None)
        if entity_id is None:
            self.weather = None
            return
        self.weather = {"entity_id": entity_id, "daily": []}

        def on_forecast(event: dict[str, Any]) -> None:
            daily = [
                {
                    "datetime": day.get("datetime"),
                    "condition": day.get("condition"),
                    "high": day.get("temperature"),
                    "low": day.get("templow"),
                    "precipitation": day.get("precipitation"),
                }
                for day in (event.get("forecast") or [])[:6]
            ]
            self.weather = {"entity_id": entity_id, "daily": daily}
            self.broadcast({"type": "weather", "weather": self.weather})

        try:
            await self._subscribe(on_forecast, "weather/subscribe_forecast", entity_id=entity_id, forecast_type="daily")
        except HubError as error:
            log.info("no daily forecast for %s: %s", entity_id, error)

    async def _subscribe_mqtt(self) -> None:
        """Follow the MQTT topics the radars need; a Home Assistant without MQTT simply has none."""

        def on_message(event: dict[str, Any]) -> None:
            if self.on_mqtt is not None and isinstance(event.get("topic"), str):
                self.on_mqtt(event["topic"], str(event.get("payload") or ""))

        for topic in self.mqtt_topics:
            try:
                await self._subscribe(on_message, "mqtt/subscribe", topic=topic)
            except HubError as error:
                log.info("Not following MQTT %s: %s", topic, error)
                return

    async def _subscribe_notifications(self) -> None:
        self.notifications = {}
        try:
            await self._subscribe(self._on_notifications, "persistent_notification/subscribe")
        except HubError as error:
            log.info("no persistent notifications: %s", error)

    def _on_notifications(self, event: dict[str, Any]) -> None:
        kind = event.get("type")
        items = {key: notification(raw) for key, raw in (event.get("notifications") or {}).items()}
        if kind == "current":
            self.notifications = items
        elif kind == "removed":
            for key in items:
                self.notifications.pop(key, None)
        else:  # added, updated
            self.notifications.update(items)
        self.broadcast_notifications()

    # -- requests from browsers -------------------------------------------

    async def _call_service(
        self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]
    ) -> None:
        if domain == "webostv" and service == "select_sound_output":
            # The webOS action takes one entity in its service schema, not a list of targets.
            (media,) = target["entity_id"]
            await self._command(
                "call_service", domain=domain, service=service, service_data={**data, "entity_id": media}
            )
            return
        await self._command("call_service", domain=domain, service=service, target=target, service_data=data)

    async def type_text(self, entity_id: str, text: str) -> None:
        # apple_tv's keyboard services take the integration's entry, not an entity. They fail
        # when no text field has the focus on the Apple TV.
        entry = (self.entities.get(entity_id) or {}).get("entry")
        if not entry or (self.entities.get(entity_id) or {}).get("platform") != "apple_tv":
            raise HubError("not an Apple TV")
        data: dict[str, Any] = {"config_entry_id": entry}
        if text:
            data["text"] = text
        service = "set_keyboard_text" if text else "clear_keyboard_text"
        await self._command("call_service", domain="apple_tv", service=service, service_data=data)

    async def history(self, entity_ids: list[str], start: float, end: float) -> dict[str, list[list[float]]]:
        now = time.time()
        end = min(end, now)
        past = end < now - 300  # a window that is over does not change: it is kept for longer
        key_end = int(end // 60) if past else None
        result: dict[str, list[list[float]]] = {}
        missing: list[str] = []
        for entity_id in entity_ids:
            cached = self._history_cache.get((entity_id, int(start // 60), key_end))
            if cached and now - cached[0] < (PAST_HISTORY_CACHE_SECONDS if past else HISTORY_CACHE_SECONDS):
                result[entity_id] = cached[1]
            else:
                missing.append(entity_id)
        if not missing:
            return result
        if len(self._history_cache) > MAX_HISTORY_CACHE:
            self._history_cache.clear()

        hours = max(1, math.ceil((end - start) / 3600))
        window = {
            "start_time": datetime.fromtimestamp(start, UTC).isoformat(),
            "end_time": datetime.fromtimestamp(end, UTC).isoformat(),
            "significant_changes_only": False,
        }
        plain = [e for e in missing if _domain(e) not in _HISTORY_ATTRIBUTE]
        rich = [e for e in missing if _domain(e) in _HISTORY_ATTRIBUTE]
        raw: dict[str, list[dict[str, Any]]] = {}
        if plain:
            raw.update(
                await self._command(
                    "history/history_during_period",
                    entity_ids=plain,
                    minimal_response=True,
                    no_attributes=True,
                    **window,
                )
                or {}
            )
        if rich:
            raw.update(
                await self._command(
                    "history/history_during_period",
                    entity_ids=rich,
                    minimal_response=False,
                    no_attributes=False,
                    **window,
                )
                or {}
            )
        for entity_id in missing:
            attribute = _HISTORY_ATTRIBUTE.get(_domain(entity_id))
            changes: list[tuple[float, float | None]] = []
            for row in raw.get(entity_id) or []:
                when = row.get("lu") or row.get("lc")
                if when is None:
                    continue
                value = (row.get("a") or {}).get(attribute) if attribute else row.get("s")
                changes.append((float(when), _number(value)))
            series = resample(changes, start, end, buckets_for(hours))
            self._history_cache[(entity_id, int(start // 60), key_end)] = (now, series)
            result[entity_id] = series
        return result

    async def dismiss(self, notification_id: str) -> None:
        await self._command(
            "call_service",
            domain="persistent_notification",
            service="dismiss",
            service_data={"notification_id": notification_id},
        )

    async def integrations(self) -> dict[str, Any]:
        entries, flows = await asyncio.gather(
            self._command("config_entries/get"), self._command("config_entries/flow/progress")
        )
        domains = sorted({e["domain"] for e in entries} | {f["handler"] for f in flows})
        try:
            manifests = {m["domain"]: m for m in await self._command("manifest/list", integrations=domains)}
        except HubError:
            manifests = {}

        def described(domain: str) -> dict[str, Any]:
            manifest = manifests.get(domain, {})
            return {
                "domain": domain,
                "name": manifest.get("name") or domain,
                "iot_class": manifest.get("iot_class"),
                "type": manifest.get("integration_type"),
                "built_in": manifest.get("is_built_in", True),
                "docs": manifest.get("documentation"),
            }

        installed = [
            {
                **described(entry["domain"]),
                "title": entry.get("title") or "",
                "state": entry.get("state"),
                "disabled": bool(entry.get("disabled_by")),
                "devices": self._entry_devices.get(entry["entry_id"], 0),
                "entities": self._entry_entities.get(entry["entry_id"], 0),
            }
            for entry in entries
        ]
        discovered = [
            {
                **described(flow["handler"]),
                "title": ((flow.get("context") or {}).get("title_placeholders") or {}).get("name") or "",
                "source": (flow.get("context") or {}).get("source"),
            }
            for flow in flows
            if (flow.get("context") or {}).get("source") not in ("user", "reconfigure")
        ]
        return {"installed": installed, "discovered": discovered}

    async def state_changes(self, entity_ids: list[str], hours: float) -> dict[str, list[tuple[float, str]]]:
        end = datetime.now(UTC)
        start = end - timedelta(hours=hours)
        raw = await self._command(
            "history/history_during_period",
            start_time=start.isoformat(),
            end_time=end.isoformat(),
            entity_ids=entity_ids,
            minimal_response=True,
            no_attributes=True,
            significant_changes_only=False,
        )
        result: dict[str, list[tuple[float, str]]] = {}
        for entity_id in entity_ids:
            changes: list[tuple[float, str]] = []
            for row in (raw or {}).get(entity_id, []):
                try:
                    changes.append((float(row.get("lu") or row.get("lc")), str(row["s"])))
                except (KeyError, TypeError, ValueError):
                    continue
            result[entity_id] = changes
        return result

    async def statistics(
        self, entity_ids: list[str], start: float, end: float, period: str = "hour"
    ) -> dict[str, list[tuple[float, float, float]]]:
        if not entity_ids or end <= start:
            return {}
        raw = await self._command(
            "recorder/statistics_during_period",
            start_time=datetime.fromtimestamp(start, UTC).isoformat(),
            end_time=datetime.fromtimestamp(end, UTC).isoformat(),
            statistic_ids=entity_ids,
            period=period,
            types=["mean"],
            units={"power": "W"},
        )
        result: dict[str, list[tuple[float, float, float]]] = {}
        for entity_id, rows in (raw or {}).items():
            found = []
            for row in rows or []:
                try:
                    found.append((float(row["start"]) / 1000, float(row["end"]) / 1000, float(row["mean"])))
                except (KeyError, TypeError, ValueError):
                    continue
            result[entity_id] = found
        return result

    async def attribute_changes(
        self, entity_id: str, attribute: str, start: float, end: float
    ) -> list[tuple[float, str, Any]]:
        raw = await self._command(
            "history/history_during_period",
            start_time=datetime.fromtimestamp(start, UTC).isoformat(),
            end_time=datetime.fromtimestamp(min(end, time.time()), UTC).isoformat(),
            entity_ids=[entity_id],
            minimal_response=False,
            no_attributes=False,
            significant_changes_only=False,
        )
        rows: list[tuple[float, str, Any]] = []
        attributes: dict[str, Any] = {}
        for row in (raw or {}).get(entity_id) or []:
            when = row.get("lu") or row.get("lc")
            if when is None:
                continue
            attributes = row.get("a") or attributes  # a row whose attributes did not change may leave them out
            value = attributes.get(attribute)
            if rows and rows[-1][1] == str(row.get("s")) and rows[-1][2] == value:
                continue
            rows.append((float(when), str(row.get("s")), value))
        return rows

    async def climate_history(
        self, entity_id: str, start: float, end: float
    ) -> list[tuple[float, str, float | None, float | None, str | None]]:
        raw = await self._command(
            "history/history_during_period",
            start_time=datetime.fromtimestamp(start, UTC).isoformat(),
            end_time=datetime.fromtimestamp(min(end, time.time()), UTC).isoformat(),
            entity_ids=[entity_id],
            minimal_response=False,
            no_attributes=False,
            significant_changes_only=False,
        )
        rows = []
        attributes: dict[str, Any] = {}
        for row in (raw or {}).get(entity_id) or []:
            when = row.get("lu") or row.get("lc")
            if when is None:
                continue
            attributes = row.get("a") or attributes  # a row whose attributes did not change may leave them out
            action = attributes.get("hvac_action")
            rows.append(
                (
                    float(when),
                    str(row.get("s")),
                    _number(attributes.get("current_temperature")),
                    _number(attributes.get("temperature")),
                    str(action) if action else None,
                )
            )
        return rows

    async def ask(self, type_: str, **fields: Any) -> Any:
        return await self._command(type_, **fields)

    async def get_config(self, kind: str, entity_id: str) -> dict[str, Any]:
        answer = await self._command(f"{kind}/config", entity_id=entity_id)
        return (answer or {}).get("config") or {}

    async def save_config(self, kind: str, object_id: str, config: dict[str, Any]) -> None:
        if not self.rest_url:
            raise HubError("saving automations needs Home Assistant's REST API, which is not configured")
        url = f"{self.rest_url}/config/{kind}/config/{object_id}"
        headers = {"Authorization": f"Bearer {self._token}"}
        timeout = aiohttp.ClientTimeout(total=COMMAND_TIMEOUT)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as http,
                http.post(url, json=config, headers=headers) as response,
            ):
                if response.status >= 400:
                    detail = (await response.text())[:300]
                    raise HubError(f"Home Assistant refused the {kind} ({response.status}): {detail}")
        except aiohttp.ClientError as error:
            raise HubError(f"could not reach Home Assistant: {error}") from None

    async def delete_config(self, kind: str, object_id: str) -> None:
        if not self.rest_url:
            raise HubError("deleting automations needs Home Assistant's REST API, which is not configured")
        url = f"{self.rest_url}/config/{kind}/config/{object_id}"
        headers = {"Authorization": f"Bearer {self._token}"}
        timeout = aiohttp.ClientTimeout(total=COMMAND_TIMEOUT)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as http,
                http.delete(url, headers=headers) as response,
            ):
                if response.status >= 400 and response.status != 404:  # 404: somebody deleted it already
                    detail = (await response.text())[:300]
                    raise HubError(f"Home Assistant did not delete the {kind} ({response.status}): {detail}")
        except aiohttp.ClientError as error:
            raise HubError(f"could not reach Home Assistant: {error}") from None

    async def mqtt_publish(self, topic: str, payload: dict[str, Any]) -> None:
        message = {"topic": topic, "payload": json.dumps(payload)}
        await self._command("call_service", domain="mqtt", service="publish", service_data=message)

    async def rename_entity(self, entity_id: str, name: str) -> None:
        await self._command("config/entity_registry/update", entity_id=entity_id, name=name)

    async def rename_person(self, person: str, name: str | None) -> None:
        # The entity's name, not the person's: Home Assistant's own name for them stays, and None brings it back.
        await self._command("config/entity_registry/update", entity_id=person, name=name)

    async def add_person(self, name: str) -> str:
        created = await self._command("person/create", name=name)
        ident = (created or {}).get("id")
        for _ in range(50):  # its entity arrives a moment later, with the person's id among its attributes
            found = next(
                (e for e, s in self.states.items() if e.startswith("person.") and s["a"].get("id") == ident), None
            )
            if found:
                return found
            await asyncio.sleep(0.1)
        raise HubError("the new person did not appear")

    async def write_state(self, entity_id: str, state: str, attributes: dict[str, Any]) -> None:
        if not self.rest_url:
            raise HubError("writing entities needs Home Assistant's REST API, which is not configured")
        url = f"{self.rest_url}/states/{entity_id}"
        headers = {"Authorization": f"Bearer {self._token}"}
        timeout = aiohttp.ClientTimeout(total=COMMAND_TIMEOUT)
        try:
            async with (
                aiohttp.ClientSession(timeout=timeout) as http,
                http.post(url, json={"state": state, "attributes": attributes}, headers=headers) as response,
            ):
                if response.status >= 400:
                    raise HubError(f"Home Assistant refused {entity_id} ({response.status})")
        except aiohttp.ClientError as error:
            raise HubError(f"could not reach Home Assistant: {error}") from None

    async def camera_image(self, entity_id: str) -> tuple[bytes, str]:
        return await self._picture("camera_proxy", entity_id)

    async def media_image(self, entity_id: str) -> tuple[bytes, str]:
        return await self._picture("media_player_proxy", entity_id)

    async def _picture(self, proxy: str, entity_id: str) -> tuple[bytes, str]:
        if not self.rest_url:
            raise HubError("pictures need Home Assistant's REST API, which is not configured")
        url = f"{self.rest_url}/{proxy}/{entity_id}"
        headers = {"Authorization": f"Bearer {self._token}"}
        timeout = aiohttp.ClientTimeout(total=COMMAND_TIMEOUT)
        try:
            async with aiohttp.ClientSession(timeout=timeout) as http, http.get(url, headers=headers) as response:
                if response.status >= 400:
                    raise HubError(f"Home Assistant has no picture for {entity_id} ({response.status})")
                body = await response.read()
                kind = response.headers.get("Content-Type", "image/png").split(";", 1)[0]
        except aiohttp.ClientError as error:
            raise HubError(f"could not reach Home Assistant: {error}") from None
        if not kind.startswith("image/") or kind == "image/svg+xml":
            raise HubError(f"{entity_id} did not answer with a picture")
        return body, kind

    async def save_speech(self, content_id: str, folder: str, stem: str) -> str:
        if not self.rest_url:
            raise HubError("keeping speech in a file needs Home Assistant's REST API, which is not configured")
        resolved = await self._command("media_source/resolve_media", media_content_id=content_id)
        address = str((resolved or {}).get("url") or "")
        suffix = address.split("?", 1)[0].rsplit(".", 1)[-1].lower()
        name = f"{stem}.{suffix if suffix.isalnum() and len(suffix) <= 4 else 'mp3'}"
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=SPEECH_TIMEOUT)) as http:
                audio = await self._download(http, address)
                return await self._upload(http, audio, folder, name, resolved.get("mime_type") or "audio/mpeg")
        except aiohttp.ClientError as error:
            raise HubError(f"could not reach Home Assistant: {error}") from None

    async def fetch_media(self, content_id: str) -> bytes:
        if not self.rest_url:
            raise HubError("fetching media needs Home Assistant's REST API, which is not configured")
        resolved = await self._command("media_source/resolve_media", media_content_id=content_id)
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=SPEECH_TIMEOUT)) as http:
                return await self._download(http, str((resolved or {}).get("url") or ""))
        except aiohttp.ClientError as error:
            raise HubError(f"could not reach Home Assistant: {error}") from None

    async def _download(self, http: aiohttp.ClientSession, address: str) -> bytes:
        """A file Home Assistant serves under its API (speech is /api/tts_proxy/...)."""
        if not address.startswith("/api/"):
            raise HubError(f"Home Assistant serves {address!r} outside its API, where it cannot be fetched")
        headers = {"Authorization": f"Bearer {self._token}"}
        async with http.get(self.rest_url + address.removeprefix("/api"), headers=headers) as response:
            if response.status >= 400:
                raise HubError(f"Home Assistant could not give {address.split('?', 1)[0]} ({response.status})")
            return await response.read()

    async def save_audio(self, audio: bytes, folder: str, name: str, content_type: str) -> str:
        if not self.rest_url:
            raise HubError("keeping audio in a file needs Home Assistant's REST API, which is not configured")
        try:
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=SPEECH_TIMEOUT)) as http:
                return await self._upload(http, audio, folder, name, content_type)
        except aiohttp.ClientError as error:
            raise HubError(f"could not reach Home Assistant: {error}") from None

    async def _upload(self, http: aiohttp.ClientSession, audio: bytes, folder: str, name: str, kind: str) -> str:
        """Put a file in a local media folder (which must exist) and return its media id."""
        form = aiohttp.FormData()
        form.add_field("media_content_id", folder)
        form.add_field("file", audio, filename=name, content_type=kind)
        upload = f"{self.rest_url}/media_source/local_source/upload"
        headers = {"Authorization": f"Bearer {self._token}"}
        async with http.post(upload, data=form, headers=headers) as response:
            if response.status >= 400:
                raise HubError(f"could not keep {name} in {folder} ({response.status})")
            saved = await response.json()
        return str(saved["media_content_id"])

    async def remove_media(self, content_id: str) -> None:
        try:
            await self._command("media_source/local_source/remove", media_content_id=content_id)
        except HubError as error:
            if "not_found" not in str(error) and "not found" not in str(error).lower():
                raise

    async def browse_media(self, content_id: str) -> list[dict[str, Any]]:
        try:
            folder = await self._command("media_source/browse_media", media_content_id=content_id)
        except HubError:
            return []  # no such folder (yet)
        return [
            {
                "id": child.get("media_content_id"),
                "title": child.get("title"),
                "folder": bool(child.get("can_expand")),
            }
            for child in (folder or {}).get("children") or []
        ]

    async def notify_services(self) -> list[str]:
        services = await self._command("get_services")
        return sorted(f"notify.{name}" for name in (services or {}).get("notify", {}))


def _domain(entity_id: str) -> str:
    return entity_id.split(".", 1)[0]


def _number(value: Any) -> float | None:
    """A reading, or None for "unavailable", "unknown" and anything else that is not a number."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if number == number and abs(number) != float("inf") else None


def _lan_name(entity: dict[str, Any], device: dict[str, Any]) -> str:
    """What a router's tracker is called: as renamed in Home Assistant, else the device's name on the network."""
    return str(
        entity.get("name")
        or device.get("name_by_user")
        or device.get("name")
        or entity.get("original_name")
        or entity["entity_id"].split(".", 1)[1]
    )


def _town(latitude: Any, longitude: Any) -> dict[str, float] | None:
    """A place rounded to a tenth of a degree (about ten kilometres): enough for the sun's path, not an address."""
    if not all(isinstance(value, int | float) and not isinstance(value, bool) for value in (latitude, longitude)):
        return None
    return {"latitude": round(float(latitude), 1), "longitude": round(float(longitude), 1)}
