"""A guard for the Zigbee network: when the coordinator stops hearing every device, find out why and fix it.

The fault it is made for: Zigbee2MQTT stays "online" and its coordinator keeps sending, but nothing any
device says arrives, because something transmits all the time on the network's channel right next to the
coordinator. Restarting does not help; moving the network to a quiet channel does, and the devices follow
because they still hear the coordinator announce the move.

The guard listens to what Zigbee2MQTT publishes (through the hub's MQTT connection). After a few minutes
without a single message, and once the mains-powered devices do not answer when asked, it:

1. stops Zigbee2MQTT for under a minute and asks the coordinator itself how much energy it hears on
   each channel (only a Z-Stack coordinator reached over the network can be asked);
2. restarts the coordinator's radio and Zigbee2MQTT, which cures a stuck radio;
3. only as a last resort, when the network's channel has stayed busy all the time for hours through
   several radio resets and another is clearly quiet, moves the network there and checks that devices
   are heard again.

It never moves on a guess: without a measurement that shows the channel jammed it only tells the owner.

A different fault looks the same from Zigbee2MQTT: the coordinator leaves the network (it lost power, its
cable or its own firmware hung), so Zigbee2MQTT cannot even start. Restarting it then is useless, so when
Zigbee2MQTT is offline the guard looks for the coordinator on its port instead, and while it is gone:

* restarts it through its own "Core restart" button, when Home Assistant still reaches it;
* switches it off and on through the plug it hangs from (`zigbee_power_switch`), a few times a day at most;
* otherwise tells the owner to check its power and cable, and starts Zigbee2MQTT as soon as it answers again.

Every step is told to the phones in `zigbee_notify` (or left as a notification in Home Assistant), and what
the guard is doing is broadcast to the page, which shows it in Settings.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import re
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from datetime import datetime, tzinfo
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from aiohttp import web

log = logging.getLogger(__name__)

BASE_TOPIC = "zigbee2mqtt"
ADDON = "45df7312_zigbee2mqtt"  # the Zigbee2MQTT app of the official repository

CHECK_SECONDS = 20
SILENCE_SECONDS = 180  # without a word for this long, the mains-powered devices are asked
PROBE_SECONDS = 25  # how long the devices asked get to answer
RADIO_BOOT_SECONDS = 10
ONLINE_SECONDS = 240  # for Zigbee2MQTT to come back after a restart (a channel change adds some 15 s)
HEAR_SECONDS = 120  # for a device to be heard after a restart: Zigbee2MQTT asks the mains-powered ones at once
MOVED_HEAR_SECONDS = 300  # ... and after a move, which the devices follow a little later
REST_SECONDS = 1800  # after an incident nothing fixed: wait this, then twice this, up to REST_MAX_SECONDS
REST_MAX_SECONDS = 6 * 3600
# Moving is the last resort: battery devices may miss the announcement and stay behind on the old channel
# until someone pairs them again by hand (an Aqara E1 blind did on 2026-12-04). So the network moves only
# when the coordinator has been deaf for MOVE_AFTER_SECONDS on a jammed channel and MOVE_AFTER_TRIES
# radio resets did not help; a jam that clears by itself (the usual case) never moves it.
MOVE_AFTER_SECONDS = 3 * 3600
MOVE_AFTER_TRIES = 3
MOVES_PER_DAY = 1
HISTORY = 30  # incidents kept

# A coordinator that left the network: Zigbee2MQTT cannot start without it.
OFFLINE_SECONDS = 90  # Zigbee2MQTT offline this long: is its coordinator still there?
LOOK_SECONDS = 60  # how often to look for a coordinator that is gone
REACH_SECONDS = 5  # for the coordinator's port to take a connection
CORE_BOOT_SECONDS = 45  # for a coordinator to be back on the network after its own restart
POWER_OFF_SECONDS = 15
POWER_BOOT_SECONDS = 120  # for a coordinator switched on again to join the network
POWER_GAP_SECONDS = 1800  # between two power cycles
POWER_CYCLES_PER_DAY = 3

CHANNELS = tuple(range(11, 27))
PREFERRED = (15, 20, 25)  # between the usual Wi-Fi channels 1, 6 and 11, and known to every device
AVOIDED = (26,)  # weak or missing on many devices
SCAN_ROUNDS = 40  # about half a minute for the sixteen channels
JAM_LEVEL = 128  # of 255: a channel whose quietest quarter of samples is above this never falls silent
BETTER_BY = 60  # how much lower the new channel's median must be

RADIO_BUTTON = re.compile(r"^button\..*zigbee_restart$")  # SMLIGHT's "Zigbee restart": resets the radio chip
CORE_BUTTON = re.compile(r"^button\..*core_restart$")  # SMLIGHT's "Core restart": reboots the whole coordinator


class ZnpError(Exception):
    """The coordinator did not answer as a Z-Stack coordinator with a running network does."""


class Unreachable(ZnpError):
    """Nothing answers on the coordinator's port: it is not on the network."""


async def reachable(host: str, port: int, seconds: float = REACH_SECONDS) -> bool:
    """Whether the coordinator's port takes a connection, which is closed at once.

    Only while Zigbee2MQTT does not hold that port: a network coordinator serves one client at a time.
    """
    try:
        _reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), seconds)
    except (TimeoutError, OSError):
        return False
    writer.close()
    with contextlib.suppress(Exception):
        await asyncio.wait_for(writer.wait_closed(), 2)
    return True


# -- asking the coordinator ---------------------------------------------------------


def znp_frame(cmd0: int, cmd1: int, data: bytes = b"") -> bytes:
    """One frame of TI's serial protocol: start byte, length, command, data and an XOR checksum."""
    body = bytes([len(data), cmd0, cmd1]) + data
    checksum = 0
    for byte in body:
        checksum ^= byte
    return b"\xfe" + body + bytes([checksum])


class Znp:
    """Just enough of the Z-Stack serial protocol to ask for an energy scan."""

    def __init__(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        self.reader = reader
        self.writer = writer
        self.buffer = bytearray()

    def _take(self) -> tuple[int, int, bytes] | None:
        """The first whole frame with a good checksum in what has arrived, dropping what is not one."""
        buffer = self.buffer
        while True:
            start = buffer.find(0xFE)
            if start < 0:
                buffer.clear()
                return None
            del buffer[:start]
            if len(buffer) < 2:
                return None
            end = buffer[1] + 5
            if buffer[1] <= 250:  # the longest data a frame carries
                if len(buffer) < end:
                    return None
                checksum = 0
                for byte in buffer[1 : end - 1]:
                    checksum ^= byte
                if checksum == buffer[end - 1]:
                    frame = buffer[2], buffer[3], bytes(buffer[4 : end - 1])
                    del buffer[:end]
                    return frame
            del buffer[:1]  # not the start of a frame after all

    async def read(self) -> tuple[int, int, bytes]:
        """The next frame."""
        while True:
            frame = self._take()
            if frame is not None:
                return frame
            received = await self.reader.read(4096)
            if not received:
                raise asyncio.IncompleteReadError(b"", None)
            self.buffer += received

    async def wait(self, match: Callable[[int, int, bytes], Any], seconds: float) -> Any:
        """What `match` makes of the first frame it accepts."""
        try:
            async with asyncio.timeout(seconds):
                while True:
                    found = match(*await self.read())
                    if found is not None:
                        return found
        except (TimeoutError, asyncio.IncompleteReadError, OSError) as error:
            raise ZnpError(f"no answer from the coordinator ({type(error).__name__})") from None

    async def request(self, cmd0: int, cmd1: int, data: bytes = b"") -> bytes:
        """Send a synchronous request and return its answer's data."""
        self.writer.write(znp_frame(cmd0, cmd1, data))
        await self.writer.drain()
        answer = (cmd0 & 0x1F) | 0x60
        return await self.wait(lambda c0, c1, d: d if (c0, c1) == (answer, cmd1) else None, 6)


def _energies(cmd0: int, cmd1: int, data: bytes) -> dict[int, int] | None:
    """The energy per channel in a scan report, which Z-Stack sends in one of two shapes."""
    if (cmd0, cmd1) == (0x45, 0xB8):  # ZDO_MGMT_NWK_UPDATE_NOTIFY: source, then the report
        report = data[2:]
    elif (cmd0, cmd1) == (0x45, 0xFF) and data[3:5] == b"\x38\x80":  # ZDO_MSG_CB_INCOMING of that cluster
        report = data[9:]
    else:
        return None
    if len(report) < 10 or report[0] != 0:
        return None
    scanned = int.from_bytes(report[1:5], "little")
    channels = [channel for channel in range(32) if scanned >> channel & 1]
    values = report[10 : 10 + report[9]]
    return dict(zip(channels, values, strict=False)) if len(values) == len(channels) else None


async def scan_energy(
    host: str, port: int, *, rounds: int = SCAN_ROUNDS, channels: Iterable[int] = CHANNELS
) -> dict[int, list[int]]:
    """Ask a Z-Stack coordinator `rounds` times how much energy (0-255) it hears on each channel.

    Each sample is the loudest moment of some 30 ms, so a channel in use now and then gives a mix of low
    and high samples, and one that something fills all the time gives only high ones. Nothing may hold the
    coordinator's port meanwhile (stop Zigbee2MQTT first), and its network must be running: it is left as is.
    """
    try:
        reader, writer = await asyncio.wait_for(asyncio.open_connection(host, port), 10)
    except (TimeoutError, OSError) as error:
        raise Unreachable(f"could not connect to the coordinator at {host}:{port}: {error!r}") from None
    znp = Znp(reader, writer)
    samples: dict[int, list[int]] = {channel: [] for channel in channels}
    mask = sum(1 << channel for channel in samples)
    # To the coordinator itself (0x0000, a 16-bit address): scan this mask once, at the shortest duration.
    ask = b"\x00\x00\x02" + mask.to_bytes(4, "little") + b"\x00\x01\x00\x00"
    try:
        await znp.request(0x21, 0x01)  # SYS_PING
        info = await znp.request(0x27, 0x00)  # UTIL_GET_DEVICE_INFO
        if len(info) < 13 or info[12] != 9:
            raise ZnpError("the coordinator's network is not running")
        for _ in range(rounds):
            if (await znp.request(0x25, 0x37, ask))[:1] != b"\x00":  # ZDO_MGMT_NWK_UPDATE_REQ
                raise ZnpError("the coordinator refused the energy scan")
            for channel, energy in (await znp.wait(_energies, 15)).items():
                if channel in samples:
                    samples[channel].append(energy)
    finally:
        writer.close()
        with contextlib.suppress(Exception):
            await asyncio.wait_for(writer.wait_closed(), 5)
    return samples


# -- deciding -----------------------------------------------------------------------


@dataclass(frozen=True)
class Load:
    """How busy the coordinator hears a channel (energies of 0-255)."""

    channel: int
    quiet: int  # the quietest quarter of the samples is at or below this
    median: int
    loud: int  # the loudest quarter is at or above this

    @property
    def jammed(self) -> bool:
        return self.quiet >= JAM_LEVEL

    def describe(self) -> dict[str, int]:
        return {"quiet": self.quiet, "median": self.median, "loud": self.loud}


def loads(samples: dict[int, list[int]]) -> dict[int, Load]:
    result = {}
    for channel, values in samples.items():
        if values:
            ordered = sorted(values)
            last = len(ordered) - 1
            result[channel] = Load(channel, ordered[last // 4], ordered[last // 2], ordered[last - last // 4])
    return result


def choose(current: int, measured: dict[int, Load]) -> int | None:
    """The channel to move to, or None when the measurement gives no reason to move.

    Only away from a channel that is busy all the time, and only to one that is not and is clearly
    quieter; first among the channels every device supports.
    """
    here = measured.get(current)
    if here is None or not here.jammed:
        return None

    def candidates(channels: Iterable[int]) -> list[Load]:
        found = [measured[c] for c in channels if c != current and c in measured]
        return [load for load in found if not load.jammed and load.median <= here.median - BETTER_BY]

    for group in (PREFERRED, [c for c in CHANNELS if c not in PREFERRED + AVOIDED]):
        options = candidates(group)
        if options:
            return min(options, key=lambda load: (load.median + load.loud, load.channel)).channel
    return None


# -- the guard ----------------------------------------------------------------------

TEXTS = {
    "es": {
        "silent_title": "⚠️ Zigbee en silencio",
        "silent": "Ningún dispositivo Zigbee responde desde las {since}. Compruebo el coordinador y sus canales.",
        "back_title": "✅ Zigbee recuperado",
        "back": "Tras reiniciar la radio del coordinador vuelven a llegar mensajes de los dispositivos.",
        "moved_title": "✅ Zigbee cambiado de canal",
        "moved": (
            "El canal {old} estaba ocupado todo el tiempo junto al coordinador (energía {old_level}/255) y el "
            "{new} está limpio ({new_level}/255), y tras {hours} h sin oír a nadie y varios reinicios de la radio "
            "he pasado la red al canal {new}. Los dispositivos ya responden; los de pila pueden tardar unos minutos. "
            "Si alguno no vuelve, mantén su botón hasta que parpadee para emparejarlo de nuevo."
        ),
        "jammed": (
            "El canal {old} está ocupado todo el tiempo junto al coordinador (energía {old_level}/255) y reiniciar "
            "la radio no ha bastado. Lo sigo intentando: solo pasaré la red al canal {new} como último recurso, si "
            "sigue así más de {hours} h, porque los dispositivos de pila pueden no seguir el cambio."
        ),
        "moved_deaf_title": "🚨 Zigbee sigue sin responder",
        "moved_deaf": (
            "He pasado la red del canal {old} (ocupado, {old_level}/255) al {new} ({new_level}/255), pero sigo sin "
            "oír a ningún dispositivo. Revisa el coordinador y lo que tenga cerca."
        ),
        "clean_title": "🚨 Zigbee no responde",
        "clean": (
            "Ningún dispositivo responde y el canal {old} no está saturado (energía {old_level}/255), así que no "
            "es una interferencia: revisa el coordinador (alimentación, antena, cable) y los enchufes."
        ),
        "stuck": (
            "El canal {old} está ocupado todo el tiempo (energía {old_level}/255) pero no hay otro claramente "
            "mejor. Aleja el coordinador de la tele, el router y otros aparatos."
        ),
        "limit": (
            "El canal {old} está ocupado (energía {old_level}/255) y el {new} limpio, pero ya he cambiado de canal "
            "en las últimas 24 h. No lo muevo más: hay algo junto al coordinador que hay que apartar."
        ),
        "blind": "Ningún dispositivo responde y no he podido medir los canales desde el coordinador ({why}).",
        "refused": "El canal {old} está ocupado (energía {old_level}/255) pero Zigbee2MQTT no ha cambiado al {new}.",
        "lost_title": "🔌 Coordinador Zigbee desconectado",
        "lost": (
            "El coordinador Zigbee ({address}) no está en la red desde las {since}, así que Zigbee2MQTT no puede "
            "arrancar y ningún dispositivo Zigbee funciona. {plan}"
        ),
        "plan_core": "Lo reinicio.",
        "plan_power": "Lo apago y lo enciendo con {switch}.",
        "plan_hands": (
            "Comprueba que tiene corriente y que su cable de red está bien, o desenchúfalo y vuelve a enchufarlo. "
            "En cuanto responda arranco Zigbee2MQTT."
        ),
        "power_failed": (
            "He apagado y encendido el coordinador con {switch} y sigue sin aparecer en la red. Comprueba su cable "
            "de red; en cuanto responda arranco Zigbee2MQTT."
        ),
        "returned": "El coordinador vuelve a estar en la red tras {minutes} min y Zigbee2MQTT ha arrancado de nuevo.",
        "returned_core": "He reiniciado el coordinador, vuelve a responder y Zigbee2MQTT ha arrancado de nuevo.",
        "returned_power": (
            "He apagado y encendido el coordinador con {switch}, vuelve a estar en la red y Zigbee2MQTT ha "
            "arrancado de nuevo."
        ),
        "no_start": "El coordinador vuelve a responder pero Zigbee2MQTT no arranca: mira su registro.",
    },
    "en": {
        "silent_title": "⚠️ Zigbee is silent",
        "silent": "No Zigbee device has answered since {since}. Checking the coordinator and its channels.",
        "back_title": "✅ Zigbee is back",
        "back": "After restarting the coordinator's radio the devices' messages arrive again.",
        "moved_title": "✅ Zigbee moved to another channel",
        "moved": (
            "Channel {old} was busy all the time next to the coordinator (energy {old_level}/255) and {new} is "
            "quiet ({new_level}/255), and after {hours} h hearing nobody and several radio restarts the network "
            "is now on channel {new}. Devices answer again; battery devices may take a few minutes. "
            "If one does not return, hold its button until it blinks to pair it again."
        ),
        "jammed": (
            "Channel {old} is busy all the time next to the coordinator (energy {old_level}/255) and restarting "
            "the radio did not help. Still trying: the network moves to channel {new} only as a last resort, if "
            "this lasts over {hours} h, because battery devices may not follow the change."
        ),
        "moved_deaf_title": "🚨 Zigbee still does not answer",
        "moved_deaf": (
            "The network went from channel {old} (busy, {old_level}/255) to {new} ({new_level}/255), but still no "
            "device is heard. Check the coordinator and what sits next to it."
        ),
        "clean_title": "🚨 Zigbee does not answer",
        "clean": (
            "No device answers and channel {old} is not jammed (energy {old_level}/255), so this is not "
            "interference: check the coordinator (power, antenna, cable) and the plugs."
        ),
        "stuck": (
            "Channel {old} is busy all the time (energy {old_level}/255) but no other is clearly better. "
            "Move the coordinator away from the TV, the router and other devices."
        ),
        "limit": (
            "Channel {old} is busy (energy {old_level}/255) and {new} is quiet, but the channel already changed "
            "in the last 24 h. Not moving again: something next to the coordinator has to go."
        ),
        "blind": "No device answers and the channels could not be measured from the coordinator ({why}).",
        "refused": "Channel {old} is busy (energy {old_level}/255) but Zigbee2MQTT did not change to {new}.",
        "lost_title": "🔌 Zigbee coordinator disconnected",
        "lost": (
            "The Zigbee coordinator ({address}) has been off the network since {since}, so Zigbee2MQTT cannot "
            "start and no Zigbee device works. {plan}"
        ),
        "plan_core": "Restarting it.",
        "plan_power": "Switching it off and on with {switch}.",
        "plan_hands": (
            "Check that it has power and that its network cable is fine, or unplug it and plug it in again. "
            "Zigbee2MQTT starts as soon as it answers."
        ),
        "power_failed": (
            "The coordinator was switched off and on with {switch} and is still not on the network. Check its "
            "network cable; Zigbee2MQTT starts as soon as it answers."
        ),
        "returned": "The coordinator is back on the network after {minutes} min and Zigbee2MQTT started again.",
        "returned_core": "The coordinator was restarted, answers again and Zigbee2MQTT started again.",
        "returned_power": (
            "The coordinator was switched off and on with {switch}, is back on the network and Zigbee2MQTT "
            "started again."
        ),
        "no_start": "The coordinator answers again but Zigbee2MQTT does not start: look at its log.",
    },
}


@dataclass
class Device:
    name: str
    probe: str | None  # a property a mains-powered device can be asked for, None for the rest
    last_seen: Any = None


def _gettable(exposes: Any) -> str | None:
    """The first property of a device that Zigbee2MQTT can ask it for (access bit 4)."""
    for expose in exposes if isinstance(exposes, list) else []:
        if not isinstance(expose, dict):
            continue
        if isinstance(expose.get("access"), int) and expose["access"] & 4 and expose.get("property"):
            return str(expose["property"])
        found = _gettable(expose.get("features"))
        if found:
            return found
    return None


class Guard:
    """Watches Zigbee2MQTT's messages and repairs a network whose coordinator hears nobody or is gone."""

    def __init__(
        self,
        publish: Callable[[str, dict[str, Any]], Awaitable[None]],
        call_service: Callable[[str, str, dict[str, list[str]], dict[str, Any]], Awaitable[None]],
        notify: Callable[[str, str], Awaitable[None]],
        *,
        scan: Callable[[str, int], Awaitable[dict[int, list[int]]]] = scan_energy,
        entities: Callable[[], Iterable[str]] = tuple,
        state: Callable[[str], str | None] = lambda _entity: None,
        reach: Callable[[str, int], Awaitable[bool]] = reachable,
        power_switch: str | None = None,
        changed: Callable[[dict[str, Any]], None] = lambda _described: None,
        zone: Callable[[], tzinfo] = lambda: ZoneInfo("UTC"),
        path: Path | None = None,
        language: str = "es",
        addon: str = ADDON,
        base: str = BASE_TOPIC,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
    ) -> None:
        self.publish = publish
        self.call_service = call_service
        self.notify = notify
        self.scan = scan
        self.entities = entities
        self.state = state  # an entity's state in Home Assistant, None when it has none
        self.reach = reach
        self.power_switch = power_switch or None  # the plug the coordinator hangs from (never a Zigbee one)
        self.changed = changed  # told what describe() says whenever that changes
        self.zone = zone  # the house's, for the times it tells: the app's container runs on UTC
        self.path = path
        self.texts = TEXTS.get(language, TEXTS["en"])
        self.addon = addon
        self.base = base
        self.clock = clock
        self.sleep = sleep
        self.devices: dict[str, Device] = {}
        self.online = False
        self.online_at = 0.0  # when Zigbee2MQTT last said it is online
        self.heard_at = clock()  # when a device was last heard; starting counts, to give the network time
        self.channel: int | None = None
        self.coordinator: tuple[str, int] | None = None  # where to measure, when it can be done
        self.rest_until = 0.0
        self.unsolved = 0  # incidents in a row that nothing fixed
        self.deaf_since: float | None = None  # when the current run of unsolved incidents began
        self.jam_tries = 0  # radio resets in that run that did not help on a jammed channel
        self.offline_at = clock()  # when Zigbee2MQTT went offline; starting counts, to give it time
        self.lost_since: float | None = None  # when the coordinator left the network, while it is gone
        self.look_at = 0.0  # when to look for it next
        self.power_cycles: list[float] = []  # when it was switched off and on
        self.step: str | None = None  # what the guard is doing now
        self.incidents: list[dict[str, Any]] = []
        self._load()

    @property
    def working(self) -> bool:
        return self.step is not None

    def _doing(self, step: str | None) -> None:
        self.step = step
        self._changed()

    def _changed(self) -> None:
        try:
            self.changed(self.describe())
        except Exception:  # noqa: BLE001 - the page is told what it can be told
            log.exception("Zigbee: could not tell the page")

    # -- what MQTT says ---------------------------------------------------------

    @property
    def topics(self) -> list[str]:
        return [f"{self.base}/bridge/{name}" for name in ("info", "devices", "state")] + [f"{self.base}/+"]

    def feed(self, topic: str, payload: str) -> None:
        """A message from Zigbee2MQTT."""
        name = topic.removeprefix(f"{self.base}/")
        try:
            message = json.loads(payload)
        except ValueError:
            message = payload
        if name == "bridge/state":
            online = (message.get("state") if isinstance(message, dict) else message) == "online"
            if online:
                self.online_at = self.clock()
            elif self.online:
                self.offline_at = self.clock()
            if online != self.online:
                self.online = online
                self._changed()
        elif name == "bridge/info" and isinstance(message, dict):
            self._info(message)
        elif name == "bridge/devices" and isinstance(message, list):
            self._devices(message)
        elif "/" not in name and name in self.devices and isinstance(message, dict):
            self._said(self.devices[name], message)

    def _info(self, info: dict[str, Any]) -> None:
        channel = (info.get("network") or {}).get("channel")
        self.channel = channel if isinstance(channel, int) else None
        serial = (info.get("config") or {}).get("serial") or {}
        kind = str((info.get("coordinator") or {}).get("type") or serial.get("adapter") or "").lower()
        where = re.fullmatch(r"tcp://([^:/]+):(\d+)", str(serial.get("port") or ""))
        self.coordinator = (where[1], int(where[2])) if where and kind.startswith("zstack") else None

    def _devices(self, devices: list[Any]) -> None:
        known = self.devices
        self.devices = {}
        for device in devices:
            if not isinstance(device, dict) or device.get("type") == "Coordinator" or device.get("disabled"):
                continue
            name = str(device.get("friendly_name") or "")
            if not name:
                continue
            router = device.get("type") == "Router"
            probe = _gettable((device.get("definition") or {}).get("exposes")) if router else None
            before = known.get(name)
            self.devices[name] = Device(name, probe, before.last_seen if before else None)

    def _said(self, device: Device, state: dict[str, Any]) -> None:
        """A device's state. On start Zigbee2MQTT repeats the states it remembers: only a `last_seen`
        that changed (or, without that option, a message well after the start) means the device spoke."""
        now = self.clock()
        if "last_seen" not in state:
            if now - self.online_at > 60:
                self.heard_at = now
            return
        if device.last_seen is not None and state["last_seen"] != device.last_seen:
            self.heard_at = now
        device.last_seen = state["last_seen"]

    # -- watching ---------------------------------------------------------------

    def condition(self) -> str:
        """In a word: ok, working (on a repair: see step), lost (the coordinator is gone), offline
        (Zigbee2MQTT is, for some other reason) or trouble (a repair that did not work, to be tried again)."""
        if self.working:
            return "working"
        if self.lost_since is not None:
            return "lost"
        if not self.online:
            return "offline"
        return "trouble" if self.unsolved else "ok"

    def describe(self) -> dict[str, Any]:
        now = self.clock()
        return {
            "condition": self.condition(),
            "step": self.step,
            "online": self.online,
            "channel": self.channel,
            "can_measure": self.coordinator is not None,
            "address": ":".join(map(str, self.coordinator)) if self.coordinator else None,
            "lost_since": round(self.lost_since) if self.lost_since is not None else None,
            "power_switch": self.power_switch,
            "devices": len(self.devices),
            "routers": sum(1 for device in self.devices.values() if device.probe),
            "heard_at": round(self.heard_at),
            "silence": round(now - max(self.heard_at, self.online_at)),
            "resting": max(0, round(self.rest_until - now)),
            "working": self.working,
            "incidents": self.incidents[-5:],
        }

    async def run(self) -> None:
        while True:
            await self.sleep(CHECK_SECONDS)
            try:
                await self.check()
            except Exception:  # noqa: BLE001 - whatever fails, keep watching
                log.exception("The Zigbee guard failed; it keeps watching")
                self.rest_until = self.clock() + REST_SECONDS

    async def check(self) -> None:
        """One look: when Zigbee2MQTT is offline, whether its coordinator is still on the network; when it is
        online, act once nobody has spoken for a while and nobody answers."""
        now = self.clock()
        if not self.online:
            if self.coordinator is not None and now >= self.look_at and now - self.offline_at >= OFFLINE_SECONDS:
                self.look_at = now + LOOK_SECONDS
                await self._work(lambda: self._offline(self.coordinator or ("", 0)))
            return
        if self.lost_since is not None:  # Zigbee2MQTT came back with it, on its own or by somebody's hand
            await self._returned("returned")
        probes = [device for device in self.devices.values() if device.probe]
        # Without a mains-powered device to ask, silence proves nothing: battery devices sleep for hours.
        if not probes or now < self.rest_until:
            return
        silent_since = max(self.heard_at, self.online_at)
        if now - silent_since < SILENCE_SECONDS:
            if self.unsolved and self.heard_at > self.online_at:
                self._healed()
                self._changed()
            return
        self._doing("asking")
        try:
            answered = await self._answers(probes)
        finally:
            self._doing(None)
        if answered:
            self._healed()
            return
        await self._work(lambda: self._recover(silent_since))

    async def _work(self, job: Callable[[], Awaitable[None]]) -> None:
        try:
            await job()
        finally:
            self.step = None
            self._save()
            self._changed()

    def _healed(self) -> None:
        """Devices are heard again: whatever comes next starts from scratch, far from a channel change."""
        self.unsolved = 0
        self.deaf_since = None
        self.jam_tries = 0

    async def _answers(self, probes: list[Device]) -> bool:
        asked = self.clock()
        sent = 0
        for device in probes[:4]:
            try:
                await self.publish(f"{self.base}/{device.name}/get", {str(device.probe): ""})
                sent += 1
            except Exception as error:  # noqa: BLE001 - counted below
                log.warning("Zigbee: could not ask %s: %s", device.name, error)
        # Unable to ask (Home Assistant's MQTT is down): the silence may be ours, not the network's.
        return sent == 0 or await self._heard_after(asked, PROBE_SECONDS)

    async def _heard_after(self, moment: float, seconds: float) -> bool:
        waited = 0.0
        while waited < seconds:
            if self.heard_at > moment:
                return True
            await self.sleep(1)
            waited += 1
        return self.heard_at > moment

    async def _online_after(self, moment: float, seconds: float = ONLINE_SECONDS) -> bool:
        waited = 0.0
        while waited < seconds:
            if self.online and self.online_at > moment:
                return True
            await self.sleep(1)
            waited += 1
        return self.online and self.online_at > moment

    async def _addon(self, action: str) -> None:
        # The Supervisor answers when the app has stopped or started, which can take longer than the hub waits.
        try:
            await self.call_service("hassio", f"addon_{action}", {}, {"addon": self.addon})
        except Exception as error:  # noqa: BLE001 - what matters is whether Zigbee2MQTT comes back
            log.warning("Zigbee2MQTT %s: %s", action, error)

    async def _start(self, action: str, since: float, *, wait: bool = True) -> float:
        """Start or restart Zigbee2MQTT and wait for it, insisting once: it must not stay stopped.
        Returns the moment from which a device counts as heard."""
        await self._addon(action)
        if wait and not await self._online_after(since):
            log.warning("Zigbee2MQTT did not come back; starting it again")
            await self._addon("start")
            await self._online_after(since)
        return self.clock()

    # -- repairing --------------------------------------------------------------

    async def _recover(self, silent_since: float) -> None:
        texts = self.texts
        old = self.channel
        incident: dict[str, Any] = {"at": round(self.clock()), "channel": old, "result": "silent"}
        self.incidents = [*self.incidents, incident][-HISTORY:]
        first = self.unsolved == 0
        if first or self.deaf_since is None:
            self.deaf_since = silent_since
        log.warning("Zigbee: no device heard for %d s on channel %s", self.clock() - silent_since, old)
        if first:
            await self._tell(texts["silent_title"], texts["silent"].format(since=self._since(silent_since)))

        # 1. Measure, with Zigbee2MQTT out of the way.
        measured, why, gone = await self._measure()
        if gone:
            # Not deaf: gone. Restarting Zigbee2MQTT is useless until it is back; look after it while it is offline.
            await self._lose(incident, silent_since)
            return
        if measured:
            incident["energy"] = {str(channel): load.describe() for channel, load in sorted(measured.items())}
        here = measured.get(old) if old is not None else None
        new = choose(old, measured) if old is not None else None
        words: dict[str, Any] = {
            "old": old,
            "old_level": here.median if here else "?",
            "why": why or "?",
            "hours": MOVE_AFTER_SECONDS // 3600,
        }
        failure = "blind" if here is None else "stuck" if here.jammed else "clean"
        if new is not None:
            words |= {"new": new, "new_level": measured[new].median}
            day_ago = self.clock() - 86400
            moves = sum(1 for past in self.incidents if past.get("moved_to") and past["at"] > day_ago)
            deaf_for = self.clock() - (self.deaf_since or silent_since)
            if moves >= MOVES_PER_DAY:
                failure = "limit"
            elif self.jam_tries < MOVE_AFTER_TRIES or deaf_for < MOVE_AFTER_SECONDS:
                failure = "jammed"  # not yet: reset the radio and wait, the jam usually clears by itself
            else:
                # 3. The last resort: move. The devices hear the announcement on the old channel and follow,
                # except battery devices that sleep through it.
                log.warning("Zigbee: channel %s is jammed, moving to %s", old, new)
                self._doing("moving")
                options = {"options": {"advanced": {"channel": new}}}
                await self.publish(f"{self.base}/bridge/request/options", options)
                await self.sleep(3)
                heard = await self._heard_after(await self._start("restart", self.clock()), MOVED_HEAR_SECONDS)
                if self.channel != new:
                    failure = "refused"
                elif heard:
                    incident |= {"result": "moved", "moved_to": new}
                    self._healed()
                    await self._tell(texts["moved_title"], texts["moved"].format(**words))
                    return
                else:
                    # Not back to the old channel: whoever followed the move would be left behind on the new one.
                    incident |= {"result": "moved_deaf", "moved_to": new}
                    await self._give_up(True, texts["moved_deaf_title"], texts["moved_deaf"].format(**words))
                    return

        # 2. Reset the radio's chip (when Home Assistant has the button for it) and Zigbee2MQTT, which cures
        # a stuck radio and, on a jammed channel, is what is tried before moving.
        self._doing("restarting")
        button = self._button(RADIO_BUTTON)
        if button:
            with contextlib.suppress(Exception):
                await self.call_service("button", "press", {"entity_id": [button]}, {})
            await self.sleep(RADIO_BOOT_SECONDS)
        if await self._heard_after(await self._start("restart", self.clock()), HEAR_SECONDS):
            incident["result"] = "restart"
            self._healed()
            await self._tell(texts["back_title"], texts["back"])
            return
        if here is not None and here.jammed:
            self.jam_tries += 1
        incident["result"] = failure
        # A move that Zigbee2MQTT did not make is news whenever it happens: it was the last resort.
        await self._give_up(first or failure == "refused", texts["clean_title"], texts[failure].format(**words))

    async def _measure(self) -> tuple[dict[int, Load], str, bool]:
        """The load of each channel as the coordinator hears it, why not when it cannot be measured, and
        whether that is because the coordinator is not on the network."""
        if self.coordinator is None:
            return {}, "coordinator not reachable over the network, or not Z-Stack", False
        self._doing("measuring")
        stopped = self.clock()
        await self._addon("stop")
        await self.sleep(5)
        why, gone = "", False
        samples: dict[int, list[int]] = {}
        try:
            samples = await self.scan(*self.coordinator)
        except Exception as error:  # noqa: BLE001 - Zigbee2MQTT must start again whatever happened
            why, gone = str(error), isinstance(error, Unreachable)
            log.warning("Zigbee: could not measure the channels: %s", error)
        finally:
            # Started again in any case, but without waiting for what cannot happen without the coordinator.
            await self._start("start", stopped, wait=not gone)
        return loads(samples), why, gone

    def _button(self, pattern: re.Pattern[str], *, working: bool = False) -> str | None:
        """The first entity matching `pattern`; with `working`, only one Home Assistant can reach now."""
        for entity in sorted(self.entities()):
            if pattern.match(entity) and (not working or self.state(entity) not in (None, "unavailable")):
                return entity
        return None

    # -- a coordinator off the network ------------------------------------------

    def _since(self, moment: float) -> str:
        return datetime.fromtimestamp(moment, self.zone()).strftime("%H:%M")

    async def _lose(self, incident: dict[str, Any] | None, since: float) -> None:
        """The coordinator is not on the network: say so once, with what will be done about it."""
        if self.lost_since is not None:
            return
        self.lost_since = since
        host, port = self.coordinator or ("?", 0)
        if incident is None:
            incident = {"at": round(self.clock()), "channel": self.channel}
            self.incidents = [*self.incidents, incident][-HISTORY:]
        incident |= {"result": "unreachable", "address": f"{host}:{port}"}
        log.warning("Zigbee: the coordinator at %s:%s is not on the network", host, port)
        texts = self.texts
        plans = []
        if self._button(CORE_BUTTON, working=True):
            plans.append(texts["plan_core"])
        if self.power_switch:
            plans.append(texts["plan_power"].format(switch=self.power_switch))
        plans.append(texts["plan_hands"])
        await self._tell(
            texts["lost_title"], texts["lost"].format(address=host, since=self._since(since), plan=" ".join(plans))
        )

    async def _offline(self, coordinator: tuple[str, int]) -> None:
        """Zigbee2MQTT is offline: when its coordinator left the network, get it back and start Zigbee2MQTT."""
        if await self.reach(*coordinator):
            if self.lost_since is not None:
                await self._restart_after("returned")
            return  # stopped by hand, or failing for another reason: not the guard's business
        await self._lose(None, self.offline_at)
        # 1. Its own restart, once, when Home Assistant still reaches it: its web page answers, not its Zigbee port.
        core = self._button(CORE_BUTTON, working=True)
        latest = next((past for past in reversed(self.incidents) if past.get("result") == "unreachable"), {})
        if core and not latest.get("core_restarted"):
            self._doing("core_restart")
            latest["core_restarted"] = True
            with contextlib.suppress(Exception):
                await self.call_service("button", "press", {"entity_id": [core]}, {})
            if await self._reached_within(coordinator, CORE_BOOT_SECONDS):
                await self._restart_after("returned_core")
                return
        # 2. Off and on, through the plug it hangs from: what somebody at home would do.
        if self.power_switch and self._may_cycle():
            self._doing("power_cycle")
            self.power_cycles = [*self.power_cycles, self.clock()][-10:]
            latest["power_cycles"] = latest.get("power_cycles", 0) + 1
            target = {"entity_id": [self.power_switch]}
            try:
                await self.call_service("homeassistant", "turn_off", target, {})
                await self.sleep(POWER_OFF_SECONDS)
            finally:
                with contextlib.suppress(Exception):
                    await self.call_service("homeassistant", "turn_on", target, {})
            if await self._reached_within(coordinator, POWER_BOOT_SECONDS):
                await self._restart_after("returned_power")
                return
            if latest["power_cycles"] == 1:
                await self._tell(self.texts["lost_title"], self.texts["power_failed"].format(switch=self.power_switch))

    def _may_cycle(self) -> bool:
        now = self.clock()
        recent = [moment for moment in self.power_cycles if moment > now - 86400]
        return len(recent) < POWER_CYCLES_PER_DAY and (not recent or now - recent[-1] >= POWER_GAP_SECONDS)

    async def _reached_within(self, coordinator: tuple[str, int], seconds: float) -> bool:
        waited = 0.0
        while waited < seconds:
            await self.sleep(5)
            waited += 5
            if await self.reach(*coordinator):
                return True
        return False

    async def _restart_after(self, how: str) -> None:
        """The coordinator is back: start Zigbee2MQTT, which may have given up on it."""
        self._doing("starting")
        await self._start("start", self.clock())
        if self.online:
            await self._returned(how)
            return
        latest = next((past for past in reversed(self.incidents) if past.get("result") == "unreachable"), {})
        if not latest.get("no_start"):
            latest["no_start"] = True
            await self._tell(self.texts["lost_title"], self.texts["no_start"])
        self.look_at = self.clock() + REST_SECONDS

    async def _returned(self, how: str) -> None:
        """The coordinator and Zigbee2MQTT are back: close the incident and say so."""
        lost_since, self.lost_since = self.lost_since, None
        minutes = round((self.clock() - (lost_since or self.clock())) / 60)
        latest = next((past for past in reversed(self.incidents) if past.get("result") == "unreachable"), None)
        if latest is not None:
            latest |= {"result": how, "back_after": minutes * 60}
        self._healed()
        self.rest_until = 0.0
        self.heard_at = max(self.heard_at, self.clock())  # give the devices time to be heard again
        log.warning("Zigbee: the coordinator is back after %d min", minutes)
        self._save()
        self._changed()
        await self._tell(
            self.texts["back_title"], self.texts[how].format(minutes=minutes, switch=self.power_switch or "")
        )

    async def _give_up(self, tell: bool, title: str, message: str) -> None:
        """Nothing fixed it: say so once, and look again later, each time after a longer rest."""
        self.rest_until = self.clock() + min(REST_SECONDS * 2**self.unsolved, REST_MAX_SECONDS)
        self.unsolved += 1
        self._changed()
        log.warning("Zigbee: %s", message)
        if tell:
            await self._tell(title, message)

    async def _tell(self, title: str, message: str) -> None:
        try:
            await self.notify(title, message)
        except Exception as error:  # noqa: BLE001 - a notification must not stop a repair
            log.warning("Zigbee: could not notify: %s", error)

    # -- memory -----------------------------------------------------------------

    def _load(self) -> None:
        if self.path is None or not self.path.exists():
            return
        try:
            raw = json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.warning("Could not read %s: %s", self.path, error)
            return
        if not isinstance(raw, dict):
            return
        if isinstance(raw.get("incidents"), list):
            self.incidents = [entry for entry in raw["incidents"] if isinstance(entry, dict) and "at" in entry]
        if isinstance(raw.get("lost_since"), int | float):
            self.lost_since = float(raw["lost_since"])
        if isinstance(raw.get("power_cycles"), list):
            self.power_cycles = [float(moment) for moment in raw["power_cycles"] if isinstance(moment, int | float)]

    def _save(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        memory = {"incidents": self.incidents, "lost_since": self.lost_since, "power_cycles": self.power_cycles}
        temporary.write_text(json.dumps(memory, ensure_ascii=False, indent=1))
        temporary.replace(self.path)


# -- wiring -------------------------------------------------------------------------

GUARD: web.AppKey[Guard | None] = web.AppKey("zigbee_guard")


def create(
    hub: Any, path: Path | None, *, notify: list[str], language: str | None = None, power_switch: str | None = None
) -> Guard:
    """The guard of this house, fed by the hub's MQTT next to whoever already listens to it."""

    async def tell(title: str, message: str) -> None:
        for name in notify:
            data = {"title": title, "message": message, "data": {"push": {"interruption-level": "time-sensitive"}}}
            await hub.call_service("notify", name.removeprefix("notify."), {}, data)
        if not notify:
            await hub.call_service("persistent_notification", "create", {}, {"title": title, "message": message})

    guard = Guard(
        hub.mqtt_publish,
        hub.call_service,
        tell,
        entities=lambda: hub.states.keys(),
        state=lambda entity: (hub.states.get(entity) or {}).get("s"),
        power_switch=power_switch,
        changed=lambda described: hub.broadcast({"type": "zigbee", "zigbee": described}),
        zone=lambda: ZoneInfo(hub.home.get("time_zone") or "UTC"),
        path=path,
        language=language or str(hub.home.get("language") or "es"),
    )
    hub.mqtt_topics.extend(topic for topic in guard.topics if topic not in hub.mqtt_topics)
    others = hub.on_mqtt

    def on_mqtt(topic: str, payload: str) -> None:
        if others is not None:
            others(topic, payload)
        guard.feed(topic, payload)

    hub.on_mqtt = on_mqtt
    return guard


def setup(app: web.Application, guard: Guard | None) -> None:
    """Run the guard while the app runs, and let `/api/zigbee` say what it sees."""
    app[GUARD] = guard
    tasks: list[asyncio.Task[None]] = []

    async def status(_request: web.Request) -> web.Response:
        return web.json_response({"enabled": guard is not None, **(guard.describe() if guard else {})})

    async def start(_app: web.Application) -> None:
        if guard is not None:
            tasks.append(asyncio.create_task(guard.run()))

    async def stop(_app: web.Application) -> None:
        for task in tasks:
            task.cancel()

    app.router.add_get("/api/zigbee", status)
    app.on_startup.append(start)
    app.on_cleanup.append(stop)
