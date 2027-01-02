"""The state every browser shares, whichever backend feeds it.

A hub keeps one copy of the home (areas, entities, states) and fans changes out
to the connected browsers. `HAHub` fills it from a real Home Assistant and
`DemoHub` from an invented house.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from collections.abc import Callable
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .presence import Presence, presence_for, visible_presence
from .viewer import (
    GUEST_MESSAGES,
    PRESENCE_DOMAINS,
    Neighbours,
    Viewer,
    channels_seen,
    needs_mac,
    normalize_mac,
    own_tools_seen,
    pc_seen,
    person_of,
)
from .volume import Stepper, steps_only

log = logging.getLogger("atalaya")

# Attributes that are large, or that carry short-lived access tokens.
_DROPPED_ATTRIBUTES = frozenset({"effect_list", "forecast", "access_token", "entity_picture", "entity_picture_local"})

FLUSH_SECONDS = 0.05
CLIENT_QUEUE_SIZE = 256


def slim_state(state: dict[str, Any]) -> dict[str, Any]:
    """Reduce a Home Assistant state object to what the dashboard draws."""
    attributes = state.get("attributes") or {}
    slim = {
        "s": state.get("state"),
        "a": {k: v for k, v in attributes.items() if k not in _DROPPED_ATTRIBUTES},
        "lc": state.get("last_changed"),
    }
    entity_id = str(state.get("entity_id") or "")
    if entity_id.startswith(("device_tracker.", "cover.")):
        # a new location, or a blind moved to another position, changes the attributes, not the state
        slim["lu"] = state.get("last_updated")
    if entity_id.startswith("media_player.") and (picture := attributes.get("entity_picture")):
        slim["a"]["picture"] = picture_version(str(picture))
    return slim


def picture_version(address: str) -> str:
    """Which cover art a player shows, without its access token: the page fetches it through /api/tv/art."""
    parts = urlsplit(address)
    cache = parse_qs(parts.query).get("cache")
    if cache:
        return cache[0][:40]
    return hashlib.sha256(parts._replace(query="").geturl().encode()).hexdigest()[:16]


def buckets_for(hours: int) -> int:
    """Five minutes for a day or two, half hours beyond that (a week).

    The sensors change every minute or few (tado's every minute), so slots of five
    minutes still hold a reading or more each and draw the curve as it went.
    """
    return min(hours * 12, 576) if hours <= 48 else min(hours * 2, 360)


def resample(
    changes: list[tuple[float, float | None]], start: float, end: float, buckets: int = 96
) -> list[list[float]]:
    """Turn state changes into evenly spaced points, each the time-weighted mean of its slot.

    Home Assistant records a sensor only when its value changes, so a value
    holds until the next change. Averaging the changes that happen to fall in a
    slot would skip quiet stretches and overweight noisy ones; weighting each
    value by how long it held keeps every slot honest. A change to None
    (unavailable) leaves a gap. The last value holds until `end`, which is
    also where the series ends, so a chart reaches "now".
    """
    if not changes or end <= start:
        return []
    width = (end - start) / buckets
    totals = [0.0] * buckets
    covered = [0.0] * buckets
    ordered = sorted(changes, key=lambda change: change[0])
    for index, (when, value) in enumerate(ordered):
        until = ordered[index + 1][0] if index + 1 < len(ordered) else end
        if value is None:
            continue
        begin, finish = max(when, start), min(until, end)
        if finish <= begin:
            continue
        first = int((begin - start) // width)
        last = min(buckets - 1, int((finish - start) // width))
        for slot in range(max(0, first), last + 1):
            low = max(begin, start + slot * width)
            high = min(finish, start + (slot + 1) * width)
            if high > low:
                totals[slot] += value * (high - low)
                covered[slot] += high - low
    points = [
        [round(start + (slot + 0.5) * width), round(totals[slot] / covered[slot], 2)]
        for slot in range(buckets)
        if covered[slot] > 0
    ]
    last_value = ordered[-1][1]
    if points and last_value is not None and ordered[-1][0] < end:
        points.append([round(end), round(last_value, 2)])
    return points


def notification(raw: dict[str, Any]) -> dict[str, Any]:
    """What a browser needs from a Home Assistant persistent notification."""
    return {
        "id": str(raw.get("notification_id") or ""),
        "title": str(raw.get("title") or ""),
        "message": str(raw.get("message") or "")[:4000],
        "created": raw.get("created_at"),
    }


class HubError(RuntimeError):
    """A request to the backend failed; the message is safe to show."""


class HubTimeout(HubError):
    """The backend did not answer in time: what was asked may still be done, or come to be."""


class Hub:
    mode = "base"

    def __init__(self) -> None:
        self.connected = False
        self.home: dict[str, Any] = {}
        self.floors: list[dict[str, Any]] = []
        self.areas: list[dict[str, Any]] = []
        self.entities: dict[str, dict[str, Any]] = {}
        self.states: dict[str, dict[str, Any]] = {}
        self.weather: dict[str, Any] | None = None
        # Who sees whose presence: see viewer.py.
        self.people_devices: dict[str, str] = {}
        self.sees_everyone: set[str] = set()
        self.unrecognised_person: str | None = None
        self._neighbours = Neighbours()
        # Who is at home (presence.py): the router's devices by MAC address, named, and whether
        # the owner's phone may be asked for a new location when its last one is old.
        self.lan_names: dict[str, str] = {}
        self.ask_locations = True
        self.presence = Presence(
            states=lambda: self.states,
            people_devices=lambda: self.people_devices,
            lan_names=lambda: self.lan_names,
            platform=lambda tracker: self.entities.get(tracker, {}).get("platform"),
            owners=lambda: self.sees_everyone,
            publish=self.broadcast,
            ask_location=self._ask_location,
        )
        self.notifications: dict[str, dict[str, Any]] = {}
        # Switches that are always on (a plug that is only there to measure: plug_blocks.py): hidden, and
        # never turned off or toggled, whoever asks.
        self.always_on: set[str] = set()
        self._clients: set[asyncio.Queue[dict[str, Any]]] = set()
        self._pending: dict[str, dict[str, Any] | None] = {}
        self._flush_handle: asyncio.TimerHandle | None = None
        self._waiting: dict[str, set[asyncio.Future[None]]] = {}
        # Called with the data of each "atalaya_announce" event fired in Home Assistant (see announce.py).
        self.on_source_choice: Callable[[str], None] | None = None
        self.on_announce: Callable[[dict[str, Any]], None] | None = None
        # Called with the data of each "atalaya_alexa" event: what Alexa asks of Atalaya (see alexa_bridge.py).
        self.on_voice_event: Callable[[str, dict[str, Any]], None] | None = None
        self.on_alexa: Callable[[dict[str, Any]], None] | None = None
        # MQTT topics to follow through Home Assistant, and who gets their messages (topic, payload): radar.py.
        self.mqtt_topics: list[str] = []
        self.on_mqtt: Callable[[str, str], None] | None = None
        # A lambda, not self.states.get: the states are replaced when Home Assistant reconnects.
        self._volume = Stepper(lambda entity_id: self.states.get(entity_id), self._volume_step, self.wait_for_update)

    # -- backend interface -------------------------------------------------

    async def run(self) -> None:
        raise NotImplementedError

    async def call_service(self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]) -> None:
        """Call a Home Assistant service. A volume level for a TV that only takes steps is
        reached step by step in the background (see volume.py). An always-on switch is never
        turned off: it is left out of the call, and a call only for it is refused."""
        target = self._spare_always_on(domain, service, target)
        if (domain, service) in {
            ("webostv", "select_sound_output"),
            ("media_player", "volume_up"),
            ("media_player", "volume_down"),
        }:
            for entity_id in target.get("entity_id", []):
                self._volume.cancel(entity_id)
        if domain == "media_player" and service == "volume_set" and isinstance(data.get("volume_level"), (int, float)):
            stepped = [e for e in target.get("entity_id", []) if steps_only(self.states.get(e))]
            for entity_id in stepped:
                self._volume.start(entity_id, float(data["volume_level"]))
            if stepped:
                rest = {**target, "entity_id": [e for e in target["entity_id"] if e not in stepped]}
                target = {key: ids for key, ids in rest.items() if ids}
                if not target:
                    return
        await self._call_service(domain, service, target, data)

    async def _call_service(
        self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]
    ) -> None:
        raise NotImplementedError

    def _spare_always_on(self, domain: str, service: str, target: dict[str, list[str]]) -> dict[str, list[str]]:
        if not self.always_on or service not in ("turn_off", "toggle") or domain not in ("switch", "homeassistant"):
            return target
        kept = [e for e in target.get("entity_id", []) if e not in self.always_on]
        areas = target.get("area_id", [])
        guarded = {(self.entities.get(e) or {}).get("area") for e in self.always_on}
        # A room with an always-on switch in it: its other things, one by one.
        if any(area in guarded for area in areas):
            domains = (
                ("switch",) if domain == "switch" else ("switch", "light", "fan", "cover", "climate", "media_player")
            )
            for entity_id, info in self.entities.items():
                if (
                    info.get("area") in areas
                    and entity_id.split(".", 1)[0] in domains
                    and entity_id not in self.always_on
                    and entity_id not in kept
                ):
                    kept.append(entity_id)
            areas = [area for area in areas if area not in guarded]
        spared = {key: ids for key, ids in {**target, "entity_id": kept, "area_id": areas}.items() if ids}
        if not spared:
            names = ", ".join(sorted(e for e in target.get("entity_id", []) if e in self.always_on)) or "that room"
            raise HubError(f"{names} is always on: it measures what is plugged in, it is not turned off")
        return spared

    def keep_on(self, entity_ids: set[str]) -> None:
        """These switches are always on from now: hidden from the pages and spared from turning off."""
        if entity_ids == self.always_on:
            return
        self.always_on = set(entity_ids)
        changed = False
        for entity_id, info in self.entities.items():
            hidden = info.get("hidden_by_registry", info.get("hidden", False))
            should = bool(hidden) or entity_id in self.always_on
            if info.get("hidden") != should:
                info.setdefault("hidden_by_registry", hidden)
                info["hidden"] = should
                changed = True
        if changed and self.connected:
            self.broadcast_snapshot()

    async def attribute_changes(
        self, entity_id: str, attribute: str, start: float, end: float
    ) -> list[tuple[float, str, Any]]:
        """Every (when, state, attribute) of an entity over [start, end], the first being then. Empty when unknown."""
        return []

    async def type_text(self, entity_id: str, text: str) -> None:
        """Put `text` in the text field an Apple TV has on screen (its search box); "" empties it."""
        raise HubError("typing on the Apple TV needs Home Assistant")

    async def _volume_step(self, entity_id: str, service: str) -> None:
        await self._call_service("media_player", service, {"entity_id": [entity_id]}, {})

    async def history(self, entity_ids: list[str], start: float, end: float) -> dict[str, list[list[float]]]:
        """Each entity's readings over [start, end] (end no later than now), resampled: [[when, value]]."""
        raise NotImplementedError

    async def integrations(self) -> dict[str, Any]:
        raise NotImplementedError

    async def dismiss(self, notification_id: str) -> None:
        raise NotImplementedError

    async def state_changes(self, entity_ids: list[str], hours: float) -> dict[str, list[tuple[float, str]]]:
        """Every (timestamp, state) of these entities over the last hours, the first one being the state then."""
        raise NotImplementedError

    async def statistics(
        self, entity_ids: list[str], start: float, end: float, period: str = "hour"
    ) -> dict[str, list[tuple[float, float, float]]]:
        """The recorder's mean of each power sensor in W per period ("hour" or "5minute") over [start, end):
        [(from, to, mean)]. Nothing when there is no recorder to ask."""
        return {}

    async def climate_history(
        self, entity_id: str, start: float, end: float
    ) -> list[tuple[float, str, float | None, float | None, str | None]]:
        """A climate's (when, state, temperature, set point, hvac_action) over [start, end], the first being then."""
        raise NotImplementedError

    async def ask(self, type_: str, **fields: Any) -> Any:
        """A read-only question to Home Assistant's WebSocket API (checkup.py: repairs, traces, the Supervisor)."""
        raise HubError("not connected to Home Assistant")

    async def get_config(self, kind: str, entity_id: str) -> dict[str, Any]:
        """The stored configuration of an automation or a script ("automation" or "script")."""
        raise NotImplementedError

    async def save_config(self, kind: str, object_id: str, config: dict[str, Any]) -> None:
        """Create or replace an automation or a script; Home Assistant reloads it."""
        raise NotImplementedError

    async def delete_config(self, kind: str, object_id: str) -> None:
        """Remove an automation or a script from Home Assistant; one that is already gone is no error."""
        raise NotImplementedError

    async def mqtt_publish(self, topic: str, payload: dict[str, Any]) -> None:
        """Publish a JSON message through Home Assistant's MQTT connection (Zigbee2MQTT: radar.py)."""
        raise HubError("this backend has no MQTT")

    async def rename_entity(self, entity_id: str, name: str) -> None:
        """Give an entity a name of its own in Home Assistant (a radar zone's occupancy: radar.py)."""
        raise HubError("this backend cannot rename entities")

    async def notify_services(self) -> list[str]:
        """The notify services there are (notify.mobile_app_<phone>...), for automations to send messages."""
        return []

    async def _ask_location(self, tracker: str) -> bool:
        """Ask the phone behind a Home Assistant app tracker for its location now (a silent push)."""
        if not self.ask_locations:
            return False
        service = "mobile_app_" + tracker.removeprefix("device_tracker.")
        if f"notify.{service}" not in await self.notify_services():
            return False
        await self.call_service("notify", service, {}, {"message": "request_location_update"})
        return True

    async def write_state(self, entity_id: str, state: str, attributes: dict[str, Any]) -> None:
        """Write an entity of Atalaya's own into Home Assistant (who is home, who is coming: export.py)."""
        raise HubError("this backend cannot write entities")

    async def camera_image(self, entity_id: str) -> tuple[bytes, str]:
        """A camera's current picture and its content type (a robot's map)."""
        raise HubError("this backend has no cameras")

    async def media_image(self, entity_id: str) -> tuple[bytes, str]:
        """The cover art a media player shows now (a series on the Apple TV) and its content type."""
        raise HubError("this backend has no cover art")

    async def browse_media(self, content_id: str) -> list[dict[str, Any]]:
        """What a media source folder holds: [{id, title, folder}], empty when it does not exist."""
        return []

    async def save_speech(self, content_id: str, folder: str, stem: str) -> str:
        """Have Home Assistant say something into a file of a local media folder and return the file's media id.

        AirPlay speakers (pyatv) decode a URL as it arrives and cannot start on
        speech that is still being generated, so announcements play a whole file.
        """
        raise HubError("this backend cannot keep speech in a file")

    async def fetch_media(self, content_id: str) -> bytes:
        """What a media source id plays (a text-to-speech one waits for the speech to be made)."""
        raise HubError("this backend cannot fetch media")

    async def save_audio(self, audio: bytes, folder: str, name: str, content_type: str) -> str:
        """Keep an audio file (a recorded message) in a local media folder and return its media id."""
        raise HubError("this backend cannot keep audio files")

    async def remove_media(self, content_id: str) -> None:
        """Delete a file of a local media folder; one that is already gone is no error."""
        raise HubError("this backend cannot delete media")

    async def rename_person(self, person: str, name: str | None) -> None:
        """Call a person by another name in Home Assistant (its entity's own name), or by theirs again with None."""
        raise HubError("this backend cannot rename people")

    async def add_person(self, name: str) -> str:
        """A new person in Home Assistant, without an account of their own: their entity id."""
        raise HubError("this backend cannot add people")

    # -- browsers ----------------------------------------------------------

    def snapshot(self, viewer: Viewer | None = None) -> dict[str, Any]:
        """The whole home, as much of it as this visitor may see (nobody's presence when there is no visitor)."""
        viewer = viewer or Viewer()
        guest = viewer.guest  # a party guest (guests.py): not even the names of what they may not see
        return {
            "type": "snapshot",
            "mode": self.mode,
            "connected": self.connected,
            "home": {key: value for key, value in self.home.items() if key != "url"} if guest else self.home,
            "floors": self.floors,
            "areas": self.areas,
            "entities": {e: v for e, v in self.entities.items() if viewer.may_see(e)} if guest else self.entities,
            "states": {e: s for e, s in self.states.items() if viewer.may_see(e)},
            "weather": self.weather,
            "viewer": viewer.describe(),
            "notifications": [] if guest else self.notification_list(),
            "presence": visible_presence(self.presence.current, viewer.may_see, viewer.everyone),
        }

    async def identify(self, address: str) -> Viewer:
        """Recognise the visitor at this address by the device they hold."""
        person = person_of(self.states, self.people_devices, [address])
        if person is None and needs_mac(address):
            mac = normalize_mac(await self._neighbours.mac_of(address))
            # A phone that made up a new Wi-Fi address is still its owner's: presence.py has worked out whose.
            person = person_of(self.states, self.people_devices, [mac])
            if person is None and mac:
                person = self.presence.readdressed.get(mac)
        person = person or self.unrecognised_person
        if person is not None and person not in self.states:
            person = None
        return Viewer(address=address, person=person, everyone=person in self.sees_everyone)

    @staticmethod
    def view(message: dict[str, Any], viewer: Viewer) -> dict[str, Any] | None:
        """A broadcast as this visitor may see it; None when nothing of it is for them."""
        if viewer.guest and message.get("type") not in GUEST_MESSAGES:
            return None
        if message.get("type") == "presence":
            return presence_for(message, viewer.may_see, viewer.everyone)
        if message.get("type") == "creators":  # each person's own channels go to them alone (creators.py)
            return {**message, "creators": channels_seen(message["creators"], viewer)}
        if message.get("type") == "own_tools":  # each person's own, and what the others share (own_tools.py)
            return {**message, "items": own_tools_seen(message["items"], viewer)}
        if message.get("type") == "pc":  # the Macs are one person's (macs.py)
            return {**message, "pc": pc_seen(message["pc"], viewer.person)}
        if viewer.everyone or message.get("type") != "states":
            return message
        changed = message["changed"]
        if all(viewer.may_see(entity_id) for entity_id in changed):
            return message
        visible = {entity_id: state for entity_id, state in changed.items() if viewer.may_see(entity_id)}
        return {**message, "changed": visible} if visible else None

    def notification_list(self) -> list[dict[str, Any]]:
        return sorted(self.notifications.values(), key=lambda item: item.get("created") or "", reverse=True)

    def broadcast_notifications(self) -> None:
        self.broadcast({"type": "notifications", "notifications": self.notification_list()})

    def attach(self) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=CLIENT_QUEUE_SIZE)
        self._clients.add(queue)
        return queue

    def detach(self, queue: asyncio.Queue[dict[str, Any]]) -> None:
        self._clients.discard(queue)

    def broadcast(self, message: dict[str, Any]) -> None:
        for queue in list(self._clients):
            try:
                queue.put_nowait(message)
            except asyncio.QueueFull:
                # A browser that stopped reading: drop it, it reconnects and resyncs.
                self._clients.discard(queue)
                while not queue.empty():
                    queue.get_nowait()
                queue.put_nowait({"type": "bye"})

    def broadcast_snapshot(self) -> None:
        self._pending.clear()
        for entity_id in list(self._waiting):
            self._notify_change(entity_id)
        self.presence.current = self.presence.compute()  # the snapshot carries it: no separate message
        self.presence.changed.set()  # but Home Assistant is told (export.py)
        self.broadcast(self.snapshot())

    async def wait_for_update(self, entity_id: str, seconds: float) -> None:
        """Wake all readers of this entity as soon as HA reports, before the next browser batch.

        Check the state immediately before awaiting this and again on return. A reconnect
        replaces all states and the timeout also lets a reader recheck its own deadline.
        """
        future = asyncio.get_running_loop().create_future()
        readers = self._waiting.setdefault(entity_id, set())
        readers.add(future)
        try:
            async with asyncio.timeout(seconds):
                await future
        except TimeoutError:
            pass
        finally:
            readers.discard(future)
            if not readers:
                del self._waiting[entity_id]

    def _notify_change(self, entity_id: str) -> None:
        for future in self._waiting.get(entity_id, ()):
            if not future.done():
                future.set_result(None)

    def set_state(self, entity_id: str, state: dict[str, Any] | None) -> None:
        """Record a state (None removes it) and queue it for the browsers."""
        if state is None:
            self.states.pop(entity_id, None)
        else:
            self.states[entity_id] = state
            if self.on_voice_event and entity_id.startswith("event.") and entity_id.endswith("_voice_event"):
                self.on_voice_event(entity_id, state)
        self._notify_change(entity_id)
        self._pending[entity_id] = state
        # Show playback, power, source and volume in the next frame. Still batch
        # a burst of reports, and keep the slower cadence for sensors.
        if entity_id.startswith("media_player."):
            if self._flush_handle is not None:
                self._flush_handle.cancel()
            self._flush_handle = asyncio.get_running_loop().call_later(0, self._flush)
        if self._flush_handle is None:
            self._flush_handle = asyncio.get_running_loop().call_later(FLUSH_SECONDS, self._flush)

    def _flush(self) -> None:
        self._flush_handle = None
        if self._pending:
            changed, self._pending = self._pending, {}
            self.broadcast({"type": "states", "changed": changed})
            if any(entity_id.startswith(PRESENCE_DOMAINS) for entity_id in changed):
                self.presence.refresh()
