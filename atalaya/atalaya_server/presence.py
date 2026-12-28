"""Who is at home: each person, read from their Wi-Fi and their phone's location, and how many people that makes.

Home Assistant already has a person entity, but it trusts whichever tracker spoke
last, so a phone whose app stopped sending its location leaves its owner "away"
for hours while they sit on the sofa. Here each person is read from two sources:

- **Wi-Fi.** The router's trackers of their devices, and a sweep of the home
  network that Atalaya makes itself every couple of minutes: one empty UDP packet
  to each address makes the kernel ask who has it (ARP), and the devices that
  answer are on the network now. A phone counts as here for a while after it was
  last seen, because a sleeping phone sometimes misses a sweep.
- **Location.** The Home Assistant app on their phone, and the phone itself when
  it has Atalaya open from outside (over the tailnet, on the HTTPS page) and lets
  the browser share where it is. A fix is trusted while it is fresh; an older one
  is shown with its age. When the owner's phone has an old fix and the Wi-Fi does
  not see it, the phone is asked for a new one (a silent push of the app), at most
  every half hour.

A tailnet connection is identity only. A phone on the home Wi-Fi normally wins,
unless a recent precise phone fix rules out a return. Otherwise the newest fresh
fix decides. Without either, a phone the
router saw leave after its last fix is away (its app may not reach Home Assistant
from outside, and so never says it left); otherwise, Home Assistant's word.

**Coming home.** Each person's distance from home is followed over time, from
every fix that arrives (the app's and the browser's). When it shrinks by more than
the fixes are wide, they are coming home, at the speed it shrank, and their arrival
is the soonest of: that distance at that speed (a car), the journey home by public
transport from where they are (routing.py, Transitous) and walking it. Home
Assistant gets it as sensors (export.py) so its
automations can, say, start the heating in time; passive zones around home (rings
a few kilometres wide) make the phone's app send a fix as it crosses them.

The distance from home is a straight line from the fix to the centre of the
home zone, never finer than the fix is accurate: a fix a couple of kilometres
wide (a phone located by its cell tower) is given in whole kilometres, and one
wider than its own distance gives none.

Only phones count: a person's laptop, tablet or watch (listed so Atalaya knows
who is looking at it) stays at home when they go out.

**A phone under a new address.** Phones make up their Wi-Fi address, and some
make up a new one now and then (after a power cut, a reset of the network, every
few days). The router then lists it as a new device under the same name. A
device with a made-up address and the name of somebody's phone is that phone,
unless the name is one that many phones share ("iPhone", "android-…") or two
people's phones share it.

The number of people at home is the people found at home plus the phones on the
Wi-Fi that belong to nobody Home Assistant knows (visitors). A device is a phone
when its name says so, or when it uses a private (random) address, as phones do,
and its name is not that of a computer, a watch, a tablet, a TV or a speaker.
The count and the visitors are only for those who see everybody (viewer.py).
"""

from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import logging
import math
import re
import socket
import time
from collections.abc import Awaitable, Callable, Iterable, Mapping
from datetime import datetime
from typing import Any

from .routing import TransitRouter, walking_minutes
from .viewer import TAILNET_V4, normalize_mac, tailnet_address

log = logging.getLogger(__name__)

SWEEP_SECONDS = 120.0  # how often the home network is swept
STATES_WAIT = 1.0  # at the start, Home Assistant's states are looked for this often
SWEEP_SETTLE = 7.0  # the kernel waits 5 s before re-asking a known neighbour
PRESENT_FOR = 600.0  # a device seen this recently is still here
FRESH_FIX = 15 * 60.0  # a location newer than this decides
REFRESH_AFTER = 20 * 60.0  # an owner's phone with an older fix is asked for a new one...
REFRESH_EVERY = 30 * 60.0  # ...at most this often
FINE_ACCURACY = 250.0  # a fix this accurate (metres) gives the distance to a tenth of a kilometre
MAX_ACCURACY = 1_500.0  # a browser's fix wider than this is a guess (by IP, or "approximate location"): ignored
BROWSER_EVERY = 20.0  # a browser's fixes closer together than this are one
BROWSER_KEEP = 24 * 3600.0  # a browser's last fix is forgotten after this
TRACK_KEEP = 90 * 60.0  # the fixes kept to tell whether somebody is coming home
TRACK_FRESH = 20 * 60.0  # a trend older than this says nothing about now
TRACK_MIN_GAP = 90.0  # two fixes closer in time than this cannot tell a trend
TRACK_NOISE = 200.0  # metres a distance may wander by without anybody moving
MIN_SPEED = 0.8  # m/s: slower than a walk is not coming home
MAX_SPEED = 70.0  # m/s: faster than a car on a motorway is a bad fix
ROUTE_AGAIN = 4 * 60.0  # a journey home is asked again after this...
ROUTE_MOVED = 300.0  # ...or once they have moved this far from where it was asked
ROUTE_FRESH = 10 * 60.0  # an older journey is not used (they may have taken another way)
MAX_HOSTS = 1024  # a /22 at most: bigger networks are not a home
ROUTER_SOURCES = {"router", "bluetooth", "bluetooth_le"}

# Network interfaces that are not the home network.
_SKIP_INTERFACES = re.compile(r"^(lo|docker|hassio|veth|br-|tailscale|ts\d|wg|tun|zt|virbr)")
_ADDRESS_LINE = re.compile(r"^\d+:\s+(\S+)\s+inet\s+(\S+)")
_NEIGHBOUR_LINE = re.compile(
    r"^(\S+)\s+dev\s+(?P<interface>\S+)\s+.*?\blladdr\s+(?P<mac>\S+)\s+(?:\S+\s+)*?(?P<status>[A-Z]+)\s*$"
)

# A phone model in the name is a phone. A generic name ("android", "phone") only with a private
# address: Android TV boxes call themselves android-<n> too, with their real address.
PHONE_MODEL = re.compile(
    r"iphone|galaxy|redmi|xiaomi|poco|pixel|oneplus|huawei|honor|oppo|realme|vivo|motorola|moto[-_ ]|"
    r"nokia|xperia|\bsm[-_][a-z]\d",
    re.IGNORECASE,
)
PHONE_WORD = re.compile(r"android|phone|movil|m[oó]vil", re.IGNORECASE)
NOT_PHONE_NAME = re.compile(
    r"watch|ipad|tablet|\btab\b|mac|imac|book|laptop|portatil|port[aá]til|\bpc\b|_pc|pc_|desktop|windows|"
    r"tv|chromecast|fire[-_ ]?stick|roku|homepod|echo|alexa|amazon|kindle|sonos|speaker|printer|brw|epson|hp[-_]|"
    r"playstation|ps[45]|xbox|switch|nintendo|router|repeater|extender|nas|synology|raspberry|esp|shelly|"
    r"tasmota|lifx|hue|tuya|slzb|homeassistant|camera|cam[-_]|vacuum|robot|dreame|roborock|bosch|lg[-_]|"
    r"samsung[-_]?(tv|fridge)|thermo|plug|bulb|light|sensor|hub|bridge",
    re.IGNORECASE,
)
# Names that many phones share, or none at all (an address): they tell no phone from another.
SHARED_NAME = re.compile(
    r"(iphone|android|androiddhcp|phone|smartphone|galaxy|mobile|movil|móvil)[0-9a-f]*|[0-9a-f]{12}"
)


# -- the home network -----------------------------------------------------------


def parse_networks(text: str) -> list[tuple[str, ipaddress.IPv4Network]]:
    """`ip -4 -o addr show` as [(our address, its network)] for the networks worth sweeping."""
    found: list[tuple[str, ipaddress.IPv4Network]] = []
    for line in text.splitlines():
        match = _ADDRESS_LINE.match(line.strip())
        if not match or _SKIP_INTERFACES.match(match.group(1)):
            continue
        try:
            interface = ipaddress.IPv4Interface(match.group(2))
        except ValueError:
            continue
        network = interface.network
        if not network.is_private or network.overlaps(TAILNET_V4):
            continue  # public, or a tailnet
        if network.num_addresses > MAX_HOSTS or network.prefixlen > 30:
            continue
        found.append((str(interface.ip), network))
    return found


def parse_reachable(text: str, networks: Iterable[ipaddress.IPv4Network]) -> set[str]:
    """The MAC addresses that `ip neigh show` lists as answering now (REACHABLE) on the home networks.

    The table also holds the containers of Home Assistant's apps (hassio, docker bridges), whose
    made-up MAC addresses look private like a phone's: only addresses in the swept networks count.
    """
    networks = list(networks)
    macs: set[str] = set()
    for line in text.splitlines():
        match = _NEIGHBOUR_LINE.match(line.strip())
        try:
            address = ipaddress.ip_address(match.group(1)) if match else None
        except ValueError:
            continue
        if address is None or address.version != 4 or not any(address in network for network in networks):
            continue
        if match["status"] == "REACHABLE" and not _SKIP_INTERFACES.match(match["interface"]):
            mac = normalize_mac(match["mac"])
            if mac:
                macs.add(mac)
    return macs


async def _run(*command: str, timeout: float = 3.0) -> str:
    try:
        process = await asyncio.create_subprocess_exec(
            *command, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL
        )
        output, _ = await asyncio.wait_for(process.communicate(), timeout)
    except (OSError, TimeoutError):
        return ""  # no `ip` here (a Mac, Windows): there is no sweep
    return output.decode(errors="replace")


class Sweep:
    """The devices on the home network, found by asking every address for its owner."""

    def __init__(self) -> None:
        self.seen: dict[str, float] = {}  # MAC -> when it last answered (monotonic)
        self.available = True

    def present(self, now: float | None = None) -> set[str]:
        now = time.monotonic() if now is None else now
        return {mac for mac, when in self.seen.items() if now - when <= PRESENT_FOR}

    async def once(self) -> set[str]:
        networks = parse_networks(await _run("ip", "-4", "-o", "addr", "show", "scope", "global"))
        if not networks:
            self.available = False
            return set()
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as udp:
            udp.setblocking(False)
            for own, network in networks:
                for host in network.hosts():
                    if str(host) == own:
                        continue
                    with contextlib.suppress(OSError):  # discard port: nothing answers, the ARP is what counts
                        udp.sendto(b"", (str(host), 9))
        await asyncio.sleep(SWEEP_SETTLE)
        answered = parse_reachable(await _run("ip", "neigh", "show"), [network for _, network in networks])
        now = time.monotonic()
        for mac in answered:
            self.seen[mac] = now
        for mac in [mac for mac, when in self.seen.items() if now - when > 4 * PRESENT_FOR]:
            del self.seen[mac]
        return answered


# -- reading people ----------------------------------------------------------------


def is_private_mac(mac: str) -> bool:
    """A locally administered address: what phones use on Wi-Fi to stay private."""
    try:
        return bool(int(mac.split(":")[0], 16) & 0x02)
    except ValueError:
        return False


def is_phone(mac: str, name: str | None) -> bool:
    """Whether a device on the Wi-Fi is somebody's phone, by its name and its kind of address."""
    name = (name or "").replace("’", "'")
    if re.search(r"watch|ipad|tablet", name, re.IGNORECASE):
        return False
    if PHONE_MODEL.search(name):
        return True
    if NOT_PHONE_NAME.search(name):
        return False
    return is_private_mac(mac)  # unnamed, or a generic name like android-dhcp-11


def name_key(name: str | None) -> str | None:
    """A device's name as it is compared with another's; None when the name could be any phone's."""
    key = re.sub(r"[\W_]+", "", (name or "").replace("’", "'").lower())
    return None if not key or SHARED_NAME.fullmatch(key) else key


def readdressed_phones(owned: Mapping[str, set[str]], on_wifi: set[str], names: Mapping[str, str]) -> dict[str, str]:
    """The phones on the Wi-Fi under a new made-up address, as {new address: its owner}.

    A device nobody owns, with a private address and the name of exactly one person's device.
    """
    people_by_name: dict[str, set[str]] = {}
    for person, macs in owned.items():
        for mac in macs:
            key = name_key(names.get(mac))
            if key:
                people_by_name.setdefault(key, set()).add(person)
    theirs = set().union(*owned.values()) if owned else set()
    found: dict[str, str] = {}
    for mac in on_wifi - theirs:
        people = people_by_name.get(name_key(names.get(mac)) or "")
        if people and len(people) == 1 and is_private_mac(mac):
            found[mac] = next(iter(people))
    return found


def distance_m(a: Mapping[str, Any], b: Mapping[str, Any]) -> float | None:
    """Metres between two things with latitude and longitude."""
    try:
        lat1, lon1 = math.radians(float(a["latitude"])), math.radians(float(a["longitude"]))
        lat2, lon2 = math.radians(float(b["latitude"])), math.radians(float(b["longitude"]))
    except (KeyError, TypeError, ValueError):
        return None
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * 6_371_000 * math.asin(math.sqrt(h))


def distance_km(metres: float, accuracy: float | None) -> float | None:
    """A distance as worth showing: tenths only for a close, accurate fix, none when the fix is wider than it."""
    accuracy = accuracy if accuracy is not None and accuracy >= 0 else 0.0
    if accuracy > metres:
        return None  # "somewhere within 3 km of a point 2 km away" says nothing
    if metres < 10_000 and accuracy <= FINE_ACCURACY:
        return round(metres / 1000, 1)
    return float(max(1, round(metres / 1000)))


def zone_of(point: Mapping[str, Any], accuracy: float | None, states: Mapping[str, Mapping[str, Any]]) -> str:
    """The zone a point is in, as Home Assistant would say it: "home", a zone's name, or "not_home".

    As Home Assistant does: a zone holds the point when it is within the zone's radius plus the
    fix's accuracy; of several, the closest (then the smallest) wins, and passive zones count no one.
    """
    best: tuple[float, float, str] | None = None
    for entity_id, state in states.items():
        if not entity_id.startswith("zone."):
            continue
        attributes = state.get("a") or {}
        if attributes.get("passive"):
            continue
        metres = distance_m(point, attributes)
        try:
            radius = float(attributes.get("radius") or 0)
        except (TypeError, ValueError):
            continue
        if metres is None or metres >= radius + max(accuracy or 0.0, 0.0):
            continue
        name = "home" if entity_id == "zone.home" else str(attributes.get("friendly_name") or entity_id[5:])
        if best is None or (metres, radius) < best[:2]:
            best = (metres, radius, name)
    return best[2] if best else "not_home"


def _seconds_since(stamp: Any, now: float) -> float | None:
    try:
        return max(0.0, now - datetime.fromisoformat(str(stamp).replace("Z", "+00:00")).timestamp())
    except ValueError:
        return None


def _accuracy(attributes: Mapping[str, Any]) -> float | None:
    try:
        return float(attributes["gps_accuracy"])
    except (KeyError, TypeError, ValueError):
        return None


def _remote_or_computer(tracker: str, attributes: Mapping[str, Any], platform: str | None) -> bool:
    """A virtual tracker or a computer can identify a viewer without locating the owner."""
    if platform == "tailscale" or tracker.startswith("device_tracker.tailscale_"):
        return True
    if attributes.get("source_type") not in ROUTER_SOURCES:
        return False  # a phone may supply real GPS while using a VPN
    if any(tailnet_address(str(attributes[k])) for k in ("ip", "ip_address") if attributes.get(k)):
        return True
    name = str(
        attributes.get("host_name") or attributes.get("friendly_name") or tracker.removeprefix("device_tracker.")
    )
    return bool(NOT_PHONE_NAME.search(name) and not PHONE_MODEL.search(name))


def read_person(
    person_id: str,
    states: Mapping[str, Mapping[str, Any]],
    person_macs: set[str],
    present: set[str],
    now: float,
    browser_fix: Mapping[str, Any] | None = None,
    excluded: set[str] | None = None,
) -> dict[str, Any]:
    """Where one person is, from their Wi-Fi, their phone's location and what their browser shared."""
    person = states.get(person_id) or {}
    attributes = person.get("a") or {}
    ids = attributes.get("device_trackers") or []
    if excluded is None:
        excluded = {t for t in ids if _remote_or_computer(t, (states.get(t) or {}).get("a") or {}, None)}
    trackers = [(t, states.get(t) or {}) for t in ids if t not in excluded]
    source = attributes.get("source")
    unreliable = source in excluded or (not source and any(t in excluded for t in ids))
    wifi = bool(person_macs & present) or any(
        (state.get("a") or {}).get("source_type") in ROUTER_SOURCES and state.get("s") == "home"
        for _, state in trackers
    )
    fix = freshest_fix(trackers, states, now, browser_fix)
    fresh = fix is not None and fix[3] <= FRESH_FIX
    # The router saw their phone leave after their last fix: a fix from before says nothing about now.
    left_since = [
        age
        for _, state in trackers
        if (state.get("a") or {}).get("source_type") in ROUTER_SOURCES and state.get("s") == "not_home"
        if (age := _seconds_since(state.get("lc"), now)) is not None and (fix is None or age < fix[3])
    ]
    home_zone = (states.get("zone.home") or {}).get("a") or {}

    reading: dict[str, Any] = {"where": None, "zone": None, "via": "ha", "fix_minutes": None, "km": None}
    if fix is not None:
        reading["fix_minutes"] = int(fix[3] // 60)  # whole minutes: the browsers hear of it once a minute at most
        metres = distance_m(fix[1], home_zone)
        if metres is not None and fix[0] != "home":
            reading["km"] = distance_km(metres, fix[2])
    if fix and _still_far(fix, home_zone) and (wifi or person.get("s") == "home"):
        reading.update(where=_where(fix[0]), zone=_zone(fix[0]), via=fix[4])
    elif wifi:
        reading.update(where="home", via="wifi+gps" if fresh and fix[0] == "home" else "wifi")
    elif fresh:
        reading.update(where=_where(fix[0]), zone=_zone(fix[0]), via=fix[4])
    elif left_since and _where(person.get("s")) == "home":
        reading.update(where="away", via="left")
    elif unreliable and person.get("s") == "home":
        # HA may have copied the very same virtual tracker's "home" into person.*.
        reading.update(where="unknown", km=None)
    else:
        reading.update(where=_where(person.get("s")), zone=_zone(person.get("s")))
    if reading["where"] == "home":
        reading["km"] = None
    return reading


Fix = tuple[Any, Mapping[str, Any], float | None, float, str]


def _still_far(fix: Fix, home: Mapping[str, Any]) -> bool:
    """A recent, precise phone fix can rule out a return even after the normal freshness window."""
    zone, point, accuracy, age, source = fix
    if source != "gps" or _where(zone) not in ("away", "zone") or age > 3600:
        return False
    if accuracy is None or not 0 <= accuracy <= FINE_ACCURACY:
        return False
    metres = distance_m(point, home)
    # Allow for GPS drift, delayed reports and the zone's extent. Nearby arrivals still use the Wi-Fi.
    return metres is not None and metres > max(10_000, MAX_SPEED * (age + 60)) + accuracy


def freshest_fix(
    trackers: list[tuple[str, Mapping[str, Any]]],
    states: Mapping[str, Mapping[str, Any]],
    now: float,
    browser_fix: Mapping[str, Any] | None = None,
) -> Fix | None:
    """The newest location of somebody: (where it says, its point, how wide in metres, how old in seconds, source)."""
    fixes: list[Fix] = []
    for _, state in trackers:
        attributes = state.get("a") or {}
        if attributes.get("source_type") != "gps" or attributes.get("latitude") is None:
            continue
        age = _seconds_since(state.get("lu") or state.get("lc"), now)
        if age is not None:
            fixes.append((state.get("s"), attributes, _accuracy(attributes), age, "gps"))
    if browser_fix is not None:
        age = max(0.0, now - float(browser_fix["at"]))
        accuracy = browser_fix.get("accuracy")
        zone = zone_of(browser_fix, accuracy, states)
        home = (states.get("zone.home") or {}).get("a") or {}
        # A PC may be geolocated at its VPN exit. A broad uncertainty circle merely touching
        # home, or a jump home from a distant phone fix, cannot establish an arrival.
        phone = min(fixes, key=lambda fix: fix[3], default=None)
        if zone != "home" or (
            accuracy is not None and 0 <= accuracy <= FINE_ACCURACY and not (phone and _still_far(phone, home))
        ):
            fixes.append((zone, browser_fix, accuracy, age, "browser"))
    fixes.sort(key=lambda fix: fix[3])
    return fixes[0] if fixes else None


def approach(track: list[tuple[float, float, float]], now: float) -> dict[str, Any]:
    """Whether somebody is coming home, from their distances over time [(when, metres, accuracy)], oldest first.

    The newest distance is compared with older ones, the most recent first, until one differs
    by more than both fixes are wide: the first that does gives the direction and the speed.
    A fix that would mean an impossible speed is skipped. The arrival is the distance left at
    that speed, counting the time since the newest fix.
    """
    result: dict[str, Any] = {"trend": None, "eta_minutes": None, "trip_km": None}
    if not track or now - track[-1][0] > TRACK_FRESH:
        return result
    # How far from home the trip began: the farthest they have been lately (see export.py).
    result["trip_km"] = round(max(sample[1] for sample in track) / 1000, 1)
    at, metres, accuracy = track[-1]
    for before_at, before_metres, before_accuracy in reversed(track[:-1]):
        gap = at - before_at
        if gap < TRACK_MIN_GAP:
            continue
        moved = before_metres - metres
        if abs(moved) <= max(TRACK_NOISE, accuracy + before_accuracy):
            result["trend"] = "still"
            continue
        speed = abs(moved) / gap
        if speed > MAX_SPEED:
            continue
        if moved < 0:
            result["trend"] = "leaving"
        elif speed >= MIN_SPEED:
            result["trend"] = "approaching"
            left = max(0.0, metres - speed * (now - at))
            result["eta_minutes"] = math.ceil(left / speed / 60)
        break
    return result


def _where(state: Any) -> str:
    if state == "home":
        return "home"
    if state == "not_home":
        return "away"
    if state in (None, "unknown", "unavailable"):
        return "unknown"
    return "zone"


def _zone(state: Any) -> str | None:
    return str(state) if _where(state) == "zone" else None


# -- the engine --------------------------------------------------------------------


class Presence:
    """Keeps `hub.presence` up to date and tells the browsers when it changes."""

    def __init__(
        self,
        states: Callable[[], Mapping[str, Mapping[str, Any]]],
        people_devices: Callable[[], Mapping[str, str]],
        lan_names: Callable[[], Mapping[str, str]],
        owners: Callable[[], Iterable[str]],
        publish: Callable[[dict[str, Any]], None],
        ask_location: Callable[[str], Awaitable[bool]] | None = None,
        sweep: Sweep | None = None,
        platform: Callable[[str], str | None] | None = None,
    ) -> None:
        self._states, self._people_devices, self._lan_names, self._owners = states, people_devices, lan_names, owners
        self._platform = platform or (lambda _tracker: None)
        self._publish = publish
        self._ask_location = ask_location
        self.sweep = sweep if sweep is not None else Sweep()
        self.current: dict[str, Any] = {"people": {}, "household": None}
        # A reading made from Home Assistant's states and a finished sweep: until then `current` says
        # nobody is home only because nothing has been read yet (export.py waits for it).
        self.ready = False
        self._asked: dict[str, float] = {}  # tracker -> when its phone was last asked for a fix
        self.browser_fixes: dict[str, dict[str, Any]] = {}  # person -> what their browser last shared
        self.tracks: dict[str, list[tuple[float, float, float]]] = {}  # person -> [(when, metres from home, accuracy)]
        self.changed = asyncio.Event()  # set when what Home Assistant is told may have changed (export.py)
        self.router: TransitRouter | None = None  # journeys home by public transport (routing.py)
        self.routes: dict[str, dict[str, Any]] = {}  # person -> {"from": point, "at": when, "minutes": int}
        self._want_route: dict[str, dict[str, float]] = {}  # person on their way -> where they are
        self._points: dict[str, dict[str, float]] = {}  # person -> their newest point
        self.visitor_names: list[str] = []  # for the log: what was taken for visitors' phones
        self.readdressed: dict[str, str] = {}  # for the log: phones found under a new address

    def compute(self, now: float | None = None) -> dict[str, Any]:
        now = time.time() if now is None else now
        states = self._states()
        present = self.sweep.present()
        owned: dict[str, set[str]] = {}
        for device, person in self._people_devices().items():
            if normalize_mac(device):
                owned.setdefault(person, set()).add(device)
        for person_id, state in states.items():
            if not person_id.startswith("person."):
                continue
            for tracker in (state.get("a") or {}).get("device_trackers") or []:
                mac = normalize_mac(((states.get(tracker) or {}).get("a") or {}).get("mac"))
                if mac:
                    owned.setdefault(person_id, set()).add(mac)
        on_wifi = set(present)
        names: dict[str, str] = dict(self._lan_names())
        excluded = set()
        for entity_id, state in states.items():
            if not entity_id.startswith("device_tracker."):
                continue
            attributes = state.get("a") or {}
            mac = normalize_mac(attributes.get("mac"))
            if _remote_or_computer(entity_id, attributes, self._platform(entity_id)):
                excluded.add(entity_id)
                if mac:
                    present.discard(mac)
                    on_wifi.discard(mac)
                continue
            if mac:
                names.setdefault(mac, attributes.get("host_name") or attributes.get("friendly_name") or "")
                if state.get("s") == "home" and attributes.get("source_type") in ROUTER_SOURCES:
                    on_wifi.add(mac)
        readdressed = readdressed_phones(owned, on_wifi, names)
        for mac, person_id in readdressed.items():
            owned[person_id].add(mac)
            if self.readdressed.get(mac) != person_id:
                log.info("%s is %s's phone under a new address (%s)", names.get(mac), person_id, mac)
        self.readdressed = readdressed

        for person_id in [p for p, fix in self.browser_fixes.items() if now - fix["at"] > BROWSER_KEEP]:
            del self.browser_fixes[person_id]
        people = {}
        for person_id in [p for p in states if p.startswith("person.")]:
            browser_fix = self.browser_fixes.get(person_id)
            # Only a phone goes where its owner goes: a laptop left at home says nothing about them.
            phones = {mac for mac in owned.get(person_id, set()) if is_phone(mac, names.get(mac))}
            reading = read_person(person_id, states, phones, present, now, browser_fix, excluded)
            reading.update(trend=None, eta_minutes=None, trip_km=None)
            if reading["where"] != "home":
                track = self._track(person_id, states, now, browser_fix)
                reading.update(approach(track, now))
                if reading["trend"] == "approaching":
                    reading["eta_minutes"] = self._arrival(person_id, track[-1][1], reading["eta_minutes"], now)
            people[person_id] = reading
        theirs = set().union(*owned.values()) if owned else set()
        visitors = sorted(mac for mac in on_wifi - theirs if is_phone(mac, names.get(mac)))
        self.visitor_names = [names.get(mac) or mac[:8] + "…" for mac in visitors]
        at_home = sum(1 for reading in people.values() if reading["where"] == "home")
        household = {"people": at_home, "visitors": len(visitors), "total": at_home + len(visitors)}
        return {"people": people, "household": household}

    def _track(
        self, person_id: str, states: Mapping[str, Mapping[str, Any]], now: float, browser_fix: Mapping[str, Any] | None
    ) -> list[tuple[float, float, float]]:
        """Add the person's newest fix to their distances over time, and return them."""
        track = self.tracks.setdefault(person_id, [])
        trackers = [
            (t, states.get(t) or {})
            for t in ((states.get(person_id) or {}).get("a") or {}).get("device_trackers") or []
            if not _remote_or_computer(t, (states.get(t) or {}).get("a") or {}, self._platform(t))
        ]
        fix = freshest_fix(trackers, states, now, browser_fix)
        home_zone = (states.get("zone.home") or {}).get("a") or {}
        metres = distance_m(fix[1], home_zone) if fix is not None else None
        if fix is not None and metres is not None:
            self._points[person_id] = {"latitude": float(fix[1]["latitude"]), "longitude": float(fix[1]["longitude"])}
            at = now - fix[3]
            if not track or at - track[-1][0] > 1.0:
                track.append((at, metres, fix[2] or 0.0))
                track.sort(key=lambda sample: sample[0])
        while track and now - track[0][0] > TRACK_KEEP:
            track.pop(0)
        return track

    def _arrival(self, person_id: str, metres: float, by_speed: int | None, now: float) -> int:
        """The soonest way home: at the speed they have been going, by public transport, or walking."""
        point = self._points.get(person_id)
        if point is not None:
            self._want_route[person_id] = point
        options = [walking_minutes(metres)] + ([by_speed] if by_speed is not None else [])
        route = self.routes.get(person_id)
        usable = route is not None and point is not None and now - route["at"] <= ROUTE_FRESH
        if usable and (distance_m(route["from"], point) or 0.0) <= ROUTE_MOVED:
            options.append(max(0, math.ceil(route["minutes"] - (now - route["at"]) / 60)))
        return min(options)

    async def route_once(self, now: float | None = None) -> list[str]:
        """Ask for the journeys home of those on their way that need one; the people asked for."""
        if self.router is None:
            return []
        now = time.time() if now is None else now
        home = ((self._states().get("zone.home") or {}).get("a")) or {}
        if home.get("latitude") is None:
            return []
        wanted, self._want_route = self._want_route, {}
        asked: list[str] = []
        for person_id, point in wanted.items():
            route = self.routes.get(person_id)
            fresh = route is not None and now - route["at"] < ROUTE_AGAIN
            if fresh and (distance_m(route["from"], point) or 0.0) <= ROUTE_MOVED:
                continue
            if not self.router.ready():
                break
            minutes = await self.router.minutes_home(point, home)
            if minutes is not None:
                self.routes[person_id] = {"from": point, "at": now, "minutes": minutes}
                asked.append(person_id)
        if asked:
            self.refresh(now)
        return asked

    async def run_routes(self) -> None:
        """Journeys home for those on their way, for as long as the app runs."""
        while True:
            try:
                await self.route_once()
            except Exception:  # noqa: BLE001 - a failed journey must not stop presence
                log.exception("could not work out a journey home")
            await asyncio.sleep(20)

    def refresh(self, now: float | None = None) -> None:
        """Recompute, and tell the browsers if anything they show changed."""
        new = self.compute(now)
        if new != self.current:
            old, self.current = self.current, new
            if new["household"] != old.get("household"):
                household = new["household"]
                log.info(
                    "at home: %d (%d people, %d visitors' phones%s)",
                    household["total"],
                    household["people"],
                    household["visitors"],
                    f": {', '.join(self.visitor_names)}" if self.visitor_names else "",
                )
            changed = sorted(
                p for p in new["people"].keys() | old["people"].keys() if new["people"].get(p) != old["people"].get(p)
            )
            self._publish({"type": "presence", **new, "changed": changed})
            self.changed.set()

    def report_location(
        self,
        person_id: str,
        latitude: float,
        longitude: float,
        accuracy: float | None,
        age: float = 0.0,
        now: float | None = None,
    ) -> bool:
        """Keep where a person's own browser says it is; False when it was ignored (too soon, too vague)."""
        now = time.time() if now is None else now
        if accuracy is not None and accuracy > MAX_ACCURACY:
            return False
        at = now - max(0.0, age)
        last = self.browser_fixes.get(person_id)
        if last is not None and at - last["at"] < BROWSER_EVERY:
            return False
        self.browser_fixes[person_id] = {"latitude": latitude, "longitude": longitude, "accuracy": accuracy, "at": at}
        self.refresh(now)
        return True

    async def ask_for_fixes(self, now: float | None = None) -> list[str]:
        """Ask the owners' phones for a new location when it is old and the Wi-Fi does not see them."""
        if self._ask_location is None:
            return []
        now = time.time() if now is None else now
        states = self._states()
        asked: list[str] = []
        for person_id in self._owners():
            reading = self.current["people"].get(person_id)
            if not reading or reading["via"].startswith("wifi") or reading["via"] == "browser":
                continue  # on the Wi-Fi, or the browser has just said where
            for tracker in ((states.get(person_id) or {}).get("a") or {}).get("device_trackers") or []:
                state = states.get(tracker) or {}
                if (state.get("a") or {}).get("source_type") != "gps":
                    continue
                age = _seconds_since(state.get("lu") or state.get("lc"), now)
                if age is None or age < REFRESH_AFTER or now - self._asked.get(tracker, 0) < REFRESH_EVERY:
                    continue
                self._asked[tracker] = now
                if await self._ask_location(tracker):
                    asked.append(tracker)
        return asked

    async def run(self) -> None:
        """Sweep the network and ask for old fixes, for as long as the app runs."""
        while not self._states():  # Home Assistant's states (and registries) not loaded yet
            await asyncio.sleep(STATES_WAIT)
        while True:
            if self.sweep.available:
                try:
                    await self.sweep.once()
                except Exception:  # noqa: BLE001 - a failed sweep must not stop presence
                    log.exception("the home network sweep failed")
            self.refresh()
            if not self.ready:
                self.ready = True
                self.changed.set()  # the first real reading: Home Assistant may be told now
            try:
                for tracker in await self.ask_for_fixes():
                    log.info("asked %s for a new location", tracker)
            except Exception:  # noqa: BLE001
                log.exception("could not ask a phone for its location")
            await asyncio.sleep(SWEEP_SECONDS if self.sweep.available else 60)


def presence_for(message: Mapping[str, Any], may_see: Callable[[str], bool], everyone: bool) -> dict[str, Any] | None:
    """A presence broadcast as one visitor may see it; None when nobody they may see changed."""
    if not everyone and not any(may_see(person) for person in message.get("changed") or []):
        return None
    return {"type": "presence", **visible_presence(message, may_see, everyone)}


def visible_presence(presence: Mapping[str, Any], may_see: Callable[[str], bool], everyone: bool) -> dict[str, Any]:
    """Presence as one visitor may see it: the people they may see, the count only if they see everybody."""
    return {
        "people": {p: r for p, r in (presence.get("people") or {}).items() if may_see(p)},
        "household": presence.get("household") if everyone else None,
    }
