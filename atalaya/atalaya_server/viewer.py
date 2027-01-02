"""Who is looking at the page, and whose presence they may see.

Atalaya has no login, so a visitor is recognised by the device in their hand:
its address is matched against the phones Home Assistant already follows for
each person (the router's device trackers carry an IP and a MAC address), and
against the devices listed in the app's `people_devices` option, which is how a
laptop or a tailnet address is tied to somebody.

A visitor sees whether they themselves are detected at home. The person linked
to Home Assistant's owner account sees everybody. A device nobody recognises
sees no one. The server enforces this: the presence of other people is never
sent to a browser that may not see it.
"""

from __future__ import annotations

import asyncio
import ipaddress
import re
import time
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

# What tells where somebody is: the person, the devices that locate them, and the zones that count them.
PRESENCE_DOMAINS = ("person.", "device_tracker.", "zone.")
# The entities Atalaya itself writes about who is home and who is coming (export.py).
EXPORTED = ("sensor.atalaya_distancia_", "sensor.atalaya_llegada", "binary_sensor.atalaya_alguien_en_casa")
EXPORTED_DISTANCE = "sensor.atalaya_distancia_"
# What a party guest's page hears of the house besides its snapshot (guests.py).
GUEST_MESSAGES = frozenset({"states", "status", "weather", "floorplan"})

NEIGHBOUR_CACHE_SECONDS = 5.0
NEIGHBOUR_TIMEOUT = 2.0

_MAC = re.compile(r"^[0-9a-f]{2}([:-][0-9a-f]{2}){5}$")
_NEIGHBOUR = re.compile(r"^(\S+)\s.*\blladdr\s+(\S+)")
_OBJECT_ID = re.compile(r"^[a-z0-9_]+$")


@dataclass(frozen=True)
class Viewer:
    """The visitor on one connection."""

    address: str = ""
    person: str | None = None  # their person entity, when the device is recognised
    everyone: bool = False  # whether they see where the others are
    # A party guest (guests.py) sees only `visible` and works only `operable`.
    guest: bool = False
    visible: frozenset[str] = frozenset()
    operable: frozenset[str] = frozenset()

    def may_see(self, entity_id: str) -> bool:
        if self.guest:
            return entity_id in self.visible
        if self.everyone:
            return True
        if entity_id.startswith(EXPORTED):
            # What Atalaya writes into Home Assistant about people (export.py): one's own distance only.
            return self.person is not None and entity_id == f"{EXPORTED_DISTANCE}{self.person[7:]}"
        if not entity_id.startswith(PRESENCE_DOMAINS):
            return True
        return entity_id == self.person

    def describe(self) -> dict[str, Any]:
        described = {"address": self.address, "person": self.person, "everyone": self.everyone}
        if tailnet_address(self.address):
            described["tailnet"] = True
        return {**described, "guest": True} if self.guest else described


def sees_channel(channel: Mapping[str, Any], person: str | None) -> bool:
    """A followed channel (creators.py) is the house's, which everybody sees, or its followers' own."""
    return bool(channel.get("house")) or (person is not None and person in (channel.get("people") or []))


def channels_seen(described: Mapping[str, Any], viewer: Viewer) -> dict[str, Any]:
    """The followed channels a visitor is sent: the house's, their own and the ones shared with them.

    Another person's own channels never reach this browser, whoever it is (the owner included): following
    a creator is one's own business until it is shared.
    """
    channels = [channel for channel in described.get("channels") or [] if sees_channel(channel, viewer.person)]
    return {**described, "channels": channels, "me": viewer.person}


def own_tools_seen(items: Iterable[dict[str, Any]], viewer: Viewer) -> list[dict[str, Any]]:
    """What a visitor is sent of everybody's own links and webs (own_tools.py): theirs, and what the others share.

    Who sees where everybody is does not see these either, and a device that is nobody's is sent none.
    """
    if viewer.person is None or viewer.guest:
        return []
    return [item for item in items if item["person"] == viewer.person or item["shared"]]


def pc_seen(described: Mapping[str, Any] | None, person: str | None) -> Mapping[str, Any] | None:
    """The PCs as a visitor is sent them: the Macs, and what is played on them, reach only the person they are of.

    Nobody else's page is told that there is a Mac (macs.py). A PC with a game being played on one is, for them,
    a PC with nothing on: what would take it from the game is refused by the server (pc.py).
    """
    if not described:
        return described
    mac = described.get("mac")
    if mac and person is not None and mac.get("person") == person:
        return described
    return {**described, "mac": None, "pcs": [_without_mac(item) for item in described.get("pcs") or []]}


def _without_mac(item: Mapping[str, Any]) -> dict[str, Any]:
    state = dict(item.get("state") or {})
    mac = state.pop("mac", None)
    if isinstance(mac, dict) and (mac.get("session") or mac.get("clients")) and isinstance(state.get("steam"), dict):
        state["steam"] = {**state["steam"], "game": None, "name": None, "closing": False}
    return {**item, "state": state}


def normalize_address(remote: str | None) -> str:
    """An address as trackers and options write it: no IPv6 zone, IPv4 out of its IPv6 wrapping."""
    text = (remote or "").strip().strip("[]").split("%", 1)[0]
    try:
        address = ipaddress.ip_address(text)
    except ValueError:
        return text.lower()
    mapped = getattr(address, "ipv4_mapped", None)
    return str(mapped or address)


def normalize_mac(value: Any) -> str | None:
    text = str(value or "").strip().lower()
    return text.replace("-", ":") if _MAC.match(text) else None


def normalize_device(value: Any) -> str | None:
    """A device in `people_devices`: a MAC address or an IP address."""
    mac = normalize_mac(value)
    if mac:
        return mac
    text = normalize_address(str(value or ""))
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return None
    return text


def person_id(value: Any) -> str | None:
    """`ana` and `person.ana` both name the person entity."""
    text = str(value or "").strip().lower().removeprefix("person.")
    return f"person.{text}" if _OBJECT_ID.match(text) else None


def read_people_devices(entries: Any) -> dict[str, str]:
    """The `people_devices` option as {device: person entity}; entries that make no sense are skipped."""
    devices: dict[str, str] = {}
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, str):
            person, _, device = entry.partition("=")
        elif isinstance(entry, dict):
            person, device = entry.get("person"), entry.get("device")
        else:
            continue
        who, what = person_id(person), normalize_device(device)
        if who and what:
            devices[what] = who
    return devices


def parse_neighbours(text: str) -> dict[str, str]:
    """`ip neigh show` as {address: MAC}."""
    table: dict[str, str] = {}
    for line in text.splitlines():
        match = _NEIGHBOUR.match(line.strip())
        mac = normalize_mac(match.group(2)) if match else None
        if match and mac:
            table[normalize_address(match.group(1))] = mac
    return table


class Neighbours:
    """The MAC address behind an address on the home network, from the kernel's neighbour table.

    A browser on the home network usually arrives over IPv6, where the router's
    trackers (IPv4 only) cannot recognise it; its MAC address is the same either way.
    """

    def __init__(self) -> None:
        self._table: dict[str, str] = {}
        self._read_at = 0.0
        self._lock = asyncio.Lock()

    async def mac_of(self, address: str) -> str | None:
        async with self._lock:
            if time.monotonic() - self._read_at > NEIGHBOUR_CACHE_SECONDS or address not in self._table:
                self._table = await self._read()
                self._read_at = time.monotonic()
        return self._table.get(address)

    async def _read(self) -> dict[str, str]:
        try:
            process = await asyncio.create_subprocess_exec(
                "ip",
                "neigh",
                "show",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL,
            )
            output, _ = await asyncio.wait_for(process.communicate(), NEIGHBOUR_TIMEOUT)
        except (OSError, TimeoutError):
            return {}  # no `ip` here (a Mac, Windows): only addresses can be matched
        return parse_neighbours(output.decode(errors="replace"))


def person_of(
    states: Mapping[str, Mapping[str, Any]],
    people_devices: Mapping[str, str],
    keys: Iterable[str | None],
) -> str | None:
    """The person a device belongs to, by any of its keys (address, MAC)."""
    wanted = [key for key in keys if key]
    for key in wanted:
        if key in people_devices:
            return people_devices[key]
    for entity_id, state in states.items():
        if not entity_id.startswith("person."):
            continue
        for tracker in (state.get("a") or {}).get("device_trackers") or []:
            attributes = (states.get(tracker) or {}).get("a") or {}
            known = {normalize_address(str(attributes.get("ip") or "")), normalize_mac(attributes.get("mac"))}
            if known.intersection(wanted):
                return entity_id
    return None


TAILNET_V4 = ipaddress.IPv4Network("100.64.0.0/10")
TAILNET_V6 = ipaddress.IPv6Network("fd7a:115c:a1e0::/48")


def tailnet_address(address: str) -> bool:
    """A tailnet address identifies a device anywhere, including over IPv4-mapped IPv6."""
    try:
        parsed = ipaddress.ip_address(normalize_address(address))
    except ValueError:
        return False
    return parsed in TAILNET_V4 or parsed in TAILNET_V6


def needs_mac(address: str) -> bool:
    """Only a device on the home network has a MAC address we can look up."""
    try:
        parsed = ipaddress.ip_address(address)
    except ValueError:
        return False
    return not parsed.is_loopback and not tailnet_address(address)
