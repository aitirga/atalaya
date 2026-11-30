"""The state every browser shares, whichever backend feeds it.

A hub keeps one copy of the home (areas, entities, states) and fans changes out
to the connected browsers. `HAHub` fills it from a real Home Assistant and
`DemoHub` from an invented house.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from .viewer import Neighbours, Viewer, needs_mac, person_of

log = logging.getLogger("atalaya")

# Attributes that are large, or that carry short-lived access tokens.
_DROPPED_ATTRIBUTES = frozenset({"effect_list", "forecast", "access_token", "entity_picture", "entity_picture_local"})

FLUSH_SECONDS = 0.15
CLIENT_QUEUE_SIZE = 256


def slim_state(state: dict[str, Any]) -> dict[str, Any]:
    """Reduce a Home Assistant state object to what the dashboard draws."""
    attributes = state.get("attributes") or {}
    return {
        "s": state.get("state"),
        "a": {k: v for k, v in attributes.items() if k not in _DROPPED_ATTRIBUTES},
        "lc": state.get("last_changed"),
    }


def downsample(points: list[tuple[float, float]], start: float, end: float, buckets: int = 72) -> list[list[float]]:
    """Average (time, value) points into at most `buckets` evenly spaced ones."""
    if not points or end <= start:
        return []
    width = (end - start) / buckets
    sums = [0.0] * buckets
    counts = [0] * buckets
    for when, value in points:
        index = min(buckets - 1, max(0, int((when - start) / width)))
        sums[index] += value
        counts[index] += 1
    return [[round(start + (i + 0.5) * width), round(sums[i] / counts[i], 2)] for i in range(buckets) if counts[i]]


class HubError(RuntimeError):
    """A request to the backend failed; the message is safe to show."""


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
        self._clients: set[asyncio.Queue[dict[str, Any]]] = set()
        self._pending: dict[str, dict[str, Any] | None] = {}
        self._flush_handle: asyncio.TimerHandle | None = None

    # -- backend interface -------------------------------------------------

    async def run(self) -> None:
        raise NotImplementedError

    async def call_service(self, domain: str, service: str, target: dict[str, list[str]], data: dict[str, Any]) -> None:
        raise NotImplementedError

    async def history(self, entity_ids: list[str], hours: int) -> dict[str, list[list[float]]]:
        raise NotImplementedError

    async def integrations(self) -> dict[str, Any]:
        raise NotImplementedError

    # -- browsers ----------------------------------------------------------

    def snapshot(self, viewer: Viewer | None = None) -> dict[str, Any]:
        """The whole home, as much of it as this visitor may see (nobody's presence when there is no visitor)."""
        viewer = viewer or Viewer()
        return {
            "type": "snapshot",
            "mode": self.mode,
            "connected": self.connected,
            "home": self.home,
            "floors": self.floors,
            "areas": self.areas,
            "entities": self.entities,
            "states": {e: s for e, s in self.states.items() if viewer.may_see(e)},
            "weather": self.weather,
            "viewer": viewer.describe(),
        }

    async def identify(self, address: str) -> Viewer:
        """Recognise the visitor at this address by the device they hold."""
        person = person_of(self.states, self.people_devices, [address])
        if person is None and needs_mac(address):
            person = person_of(self.states, self.people_devices, [await self._neighbours.mac_of(address)])
        person = person or self.unrecognised_person
        if person is not None and person not in self.states:
            person = None
        return Viewer(address=address, person=person, everyone=person in self.sees_everyone)

    @staticmethod
    def view(message: dict[str, Any], viewer: Viewer) -> dict[str, Any] | None:
        """A broadcast as this visitor may see it; None when nothing of it is for them."""
        if viewer.everyone or message.get("type") != "states":
            return message
        changed = message["changed"]
        if all(viewer.may_see(entity_id) for entity_id in changed):
            return message
        visible = {entity_id: state for entity_id, state in changed.items() if viewer.may_see(entity_id)}
        return {**message, "changed": visible} if visible else None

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
        self.broadcast(self.snapshot())

    def set_state(self, entity_id: str, state: dict[str, Any] | None) -> None:
        """Record a state (None removes it) and queue it for the browsers."""
        if state is None:
            self.states.pop(entity_id, None)
        else:
            self.states[entity_id] = state
        self._pending[entity_id] = state
        if self._flush_handle is None:
            self._flush_handle = asyncio.get_running_loop().call_later(FLUSH_SECONDS, self._flush)

    def _flush(self) -> None:
        self._flush_handle = None
        if self._pending:
            changed, self._pending = self._pending, {}
            self.broadcast({"type": "states", "changed": changed})
