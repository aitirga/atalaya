import asyncio
import json
import re
from zoneinfo import ZoneInfo

import pytest
from aiohttp import web
from atalaya_server.zigbee import (
    ADDON,
    LOOK_SECONDS,
    MOVE_AFTER_SECONDS,
    MOVE_AFTER_TRIES,
    MOVES_PER_DAY,
    OFFLINE_SECONDS,
    POWER_CYCLES_PER_DAY,
    REST_MAX_SECONDS,
    REST_SECONDS,
    SILENCE_SECONDS,
    Guard,
    Load,
    Unreachable,
    ZnpError,
    _energies,
    choose,
    create,
    loads,
    reachable,
    scan_energy,
    setup,
    znp_frame,
)

BASE = "zigbee2mqtt"
PLUG = {
    "friendly_name": "enchufe",
    "type": "Router",
    "definition": {"exposes": [{"type": "switch", "features": [{"property": "state", "access": 7}]}]},
}
BUTTON = {
    "friendly_name": "boton",
    "type": "EndDevice",
    "definition": {"exposes": [{"property": "action", "access": 1}]},
}
# What the coordinator measured on 2026-12-04 with channel 15 jammed: (quiet, median, loud).
MEASURED = {11: (51, 61, 91), 15: (189, 196, 207), 16: (29, 54, 80), 20: (18, 25, 91), 25: (153, 156, 156)}


def info(channel, port="tcp://192.168.50.12:6638"):
    return {"network": {"channel": channel}, "coordinator": {"type": "zStack3x0"}, "config": {"serial": {"port": port}}}


class House:
    """A Zigbee2MQTT with a coordinator that hears its devices or not, on a clock the test moves."""

    def __init__(self, tmp_path=None, devices=(PLUG, BUTTON), port="tcp://192.168.50.12:6638", power_switch=None):
        self.now = 1_000_000.0
        self.channel = 15
        self.jammed = set()  # channels on which the coordinator hears nobody
        self.stuck = False  # a radio that hears nobody until it is reset
        self.plugged = True
        self.quiet = False  # devices that only speak when asked
        self.scan_error = None
        self.published, self.calls, self.told, self.scans = [], [], [], 0
        self.port = port
        self.running = True
        self.pending_channel = None
        self.on_network = True  # the coordinator, on its port
        self.reached = 0
        self.ha_reaches = False  # Home Assistant still reaches the coordinator's web page (its buttons work)
        self.core_cures = False  # its own restart brings it back
        self.power_cures = False  # switching it off and on does
        self.pages = []  # what the page was told
        self.guard = Guard(
            self.publish,
            self.call,
            self.tell,
            scan=self.scan,
            entities=lambda: ["light.salon", "button.slzb_06u_zigbee_restart", "button.slzb_06u_core_restart"],
            state=lambda entity: "unknown" if self.ha_reaches else "unavailable",
            reach=self.reach,
            power_switch=power_switch,
            changed=self.pages.append,
            path=tmp_path / "guard.json" if tmp_path else None,
            clock=lambda: self.now,
            sleep=self.sleep,
        )
        self.feed("bridge/devices", list(devices))
        self.feed("bridge/info", info(self.channel, port))
        self.feed("bridge/state", {"state": "online"})
        self.feed("enchufe", {"state": "ON", "last_seen": "start"})

    def feed(self, name, message):
        self.guard.feed(f"{BASE}/{name}", json.dumps(message))

    @property
    def hears(self):
        return self.running and self.on_network and self.plugged and not self.stuck and self.channel not in self.jammed

    async def reach(self, host, port):
        assert (host, port) == ("192.168.50.12", 6638)
        assert not self.running, "Zigbee2MQTT holds the coordinator's port"
        self.reached += 1
        return self.on_network

    async def sleep(self, seconds):
        self.now += seconds
        if self.hears and not self.quiet:
            self.feed("enchufe", {"state": "ON", "last_seen": str(self.now)})
        await asyncio.sleep(0)

    async def publish(self, topic, payload):
        self.published.append((topic, payload))
        if topic.endswith("/bridge/request/options"):
            self.pending_channel = payload["options"]["advanced"]["channel"]
        if topic.endswith("/get") and self.hears:
            self.now += 2
            self.feed("enchufe", {"state": "ON", "last_seen": str(self.now)})

    async def call(self, domain, service, target, data):
        self.calls.append(f"{domain}.{service}")
        if (domain, service) == ("button", "press") and target == {"entity_id": ["button.slzb_06u_core_restart"]}:
            assert self.ha_reaches, "pressed while Home Assistant cannot reach it"
            self.on_network = self.on_network or self.core_cures
        elif (domain, service) == ("button", "press"):
            assert target == {"entity_id": ["button.slzb_06u_zigbee_restart"]}
            self.stuck = False
        if domain == "homeassistant":
            assert target == {"entity_id": [self.guard.power_switch]}
            if service == "turn_on":
                self.on_network = self.on_network or self.power_cures
        if domain == "hassio":
            assert data == {"addon": ADDON}
            if service in ("addon_stop", "addon_restart"):
                self.running = False
                self.feed("bridge/state", {"state": "offline"})
            if service in ("addon_start", "addon_restart") and not self.on_network:
                self.now += 5  # it starts, cannot reach the coordinator and exits
                self.running = False
                self.feed("bridge/state", {"state": "offline"})
            elif service in ("addon_start", "addon_restart"):
                self.now += 10
                self.running = True
                if self.pending_channel:
                    self.channel, self.pending_channel = self.pending_channel, None
                self.feed("bridge/info", info(self.channel, self.port))
                self.feed("bridge/state", {"state": "online"})
                self.feed("enchufe", {"state": "ON", "last_seen": self.guard.devices["enchufe"].last_seen})

    async def tell(self, title, message):
        self.told.append(message)

    async def scan(self, host, port):
        assert (host, port) == ("192.168.50.12", 6638)
        assert not self.running, "Zigbee2MQTT holds the coordinator's port"
        self.scans += 1
        if not self.on_network:
            raise Unreachable(f"could not connect to the coordinator at {host}:{port}: OSError(113)")
        if self.scan_error:
            raise self.scan_error
        return {c: [190] * 8 if c in self.jammed else [20, 30, 40, 90] * 2 for c in range(11, 27)}

    async def pass_time(self, seconds):
        for _ in range(int(seconds // 20)):
            await self.sleep(20)
            await self.guard.check()


# -- the coordinator's protocol ---------------------------------------------------


def test_a_frame_carries_its_length_and_checksum():
    assert znp_frame(0x21, 0x01) == bytes([0xFE, 0x00, 0x21, 0x01, 0x20])
    assert znp_frame(0x25, 0x37, b"\x01\x02")[-1] == 0x02 ^ 0x25 ^ 0x37 ^ 0x01 ^ 0x02


def _report(energies, first=11):
    mask = sum(1 << (first + i) for i in range(len(energies)))
    return b"\x00" + mask.to_bytes(4, "little") + b"\x00\x00\x00\x00" + bytes([len(energies)]) + bytes(energies)


def test_both_shapes_of_a_scan_report_are_read():
    assert _energies(0x45, 0xB8, b"\x00\x00" + _report([7, 9])) == {11: 7, 12: 9}
    incoming = b"\x00\x00\x00\x38\x80\x00\x05\x00\x00" + _report([7, 9])
    assert _energies(0x45, 0xFF, incoming) == {11: 7, 12: 9}
    assert _energies(0x45, 0xFF, b"\x00\x00\x00\x31\x80\x00\x05\x00\x00" + _report([7])) is None
    assert _energies(0x45, 0xB8, b"\x00\x00\x01" + _report([7])[1:]) is None, "a failed scan"
    assert _energies(0x45, 0xC1, b"") is None


async def coordinator(replies):
    """A pretend Z-Stack coordinator on a local port: `replies` maps a request's command to frames."""

    async def serve(reader, writer):
        try:
            while True:
                head = await reader.readexactly(4)
                await reader.readexactly(head[1] + 1)
                for frame in replies.get((head[2], head[3]), []):
                    writer.write(frame)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    return server, server.sockets[0].getsockname()[1]


def running(state=9):
    return znp_frame(0x67, 0x00, b"\x00" + bytes(8) + b"\x00\x00\x07" + bytes([state]) + b"\x00")


async def test_the_coordinator_is_asked_for_the_energy_of_each_channel():
    noise = znp_frame(0x44, 0x81, b"\x01\x02\x03")  # a device's message in between
    replies = {
        (0x21, 0x01): [znp_frame(0x61, 0x01, b"\x59\x06")],
        (0x27, 0x00): [running()],
        (0x25, 0x37): [
            znp_frame(0x65, 0x37, b"\x00"),
            noise,
            b"\xfe\x01",  # rubbish on the line
            znp_frame(0x45, 0xB8, b"\x00\x00" + _report(list(range(100, 116)))),
        ],
    }
    server, port = await coordinator(replies)
    async with server:
        samples = await scan_energy("127.0.0.1", port, rounds=3)
    assert samples[11] == [100, 100, 100]
    assert samples[26] == [115, 115, 115]
    assert sorted(samples) == list(range(11, 27))


async def test_a_coordinator_without_a_running_network_is_not_scanned():
    server, port = await coordinator({(0x21, 0x01): [znp_frame(0x61, 0x01, b"\x59\x06")], (0x27, 0x00): [running(0)]})
    async with server:
        with pytest.raises(ZnpError, match="not running"):
            await scan_energy("127.0.0.1", port, rounds=1)


async def test_a_refused_scan_and_a_closed_port_are_errors():
    replies = {
        (0x21, 0x01): [znp_frame(0x61, 0x01, b"\x59\x06")],
        (0x27, 0x00): [running()],
        (0x25, 0x37): [znp_frame(0x65, 0x37, b"\x02")],
    }
    server, port = await coordinator(replies)
    async with server:
        with pytest.raises(ZnpError, match="refused"):
            await scan_energy("127.0.0.1", port, rounds=1)
    with pytest.raises(ZnpError, match="could not connect"):
        await scan_energy("127.0.0.1", port, rounds=1)


# -- deciding ---------------------------------------------------------------------


def test_a_load_is_the_quartiles_of_its_samples():
    measured = loads({15: [178, 189, 196, 207, 233], 20: [10, 18, 25, 91, 145], 21: []})
    assert measured == {15: Load(15, 189, 196, 207), 20: Load(20, 18, 25, 91)}
    assert measured[15].jammed and not measured[20].jammed


def test_a_jammed_channel_is_left_for_the_quietest_usual_one():
    measured = {channel: Load(channel, *levels) for channel, levels in MEASURED.items()}
    assert choose(15, measured) == 20, "not 25, as busy as 15; nor 11 or 16, which are not among the usual three"
    assert choose(25, measured) == 20
    assert choose(20, measured) is None, "nothing wrong with it"
    assert choose(12, measured) is None, "not measured"


def test_other_channels_serve_when_the_usual_ones_are_busy():
    measured = {c: Load(c, 150, 190, 200) for c in (15, 20, 25, 26)} | {
        17: Load(17, 30, 90, 120),
        26: Load(26, 5, 9, 9),
    }
    assert choose(15, measured) == 17, "26 is never chosen"
    assert choose(15, {15: Load(15, 150, 190, 200), 20: Load(20, 60, 140, 200)}) is None, "not clearly better"


# -- the guard --------------------------------------------------------------------


async def test_a_network_that_talks_is_left_alone():
    house = House()
    await house.pass_time(3 * SILENCE_SECONDS)
    assert house.calls == [] and house.told == [] and house.published == []


async def test_silence_with_devices_that_answer_is_not_a_fault():
    house = House()
    house.quiet = True
    await house.pass_time(SILENCE_SECONDS - 20)
    assert house.published == []
    await house.pass_time(3 * SILENCE_SECONDS)
    assert house.published.count((f"{BASE}/enchufe/get", {"state": ""})) == 3, "asked once per silence"
    assert house.calls == [] and house.told == []


async def test_a_stuck_radio_on_a_clean_channel_is_reset():
    house = House()
    house.stuck = True
    await house.pass_time(SILENCE_SECONDS + 60)
    assert house.calls == ["hassio.addon_stop", "hassio.addon_start", "button.press", "hassio.addon_restart"]
    assert house.scans == 1 and house.channel == 15, "measured, found clean, not moved"
    assert len(house.told) == 2 and "Compruebo el coordinador" in house.told[0] and "vuelven a llegar" in house.told[1]
    assert house.guard.incidents[-1]["result"] == "restart"
    await house.pass_time(3 * SILENCE_SECONDS)
    assert len(house.told) == 2


async def test_the_time_it_tells_is_the_houses():
    # The app's container runs on UTC: "since 10:27" would be an hour off in Madrid.
    told = []
    for zone in ("UTC", "Europe/Madrid"):
        house = House()
        house.guard.zone = lambda zone=zone: ZoneInfo(zone)
        house.stuck = True
        await house.pass_time(SILENCE_SECONDS + 60)
        told.append(re.search(r"\b(\d\d):(\d\d)\b", house.told[0]).groups())
    assert (int(told[1][0]) - int(told[0][0])) % 24 == 1 and told[1][1] == told[0][1]


LAST_RESORT = MOVE_AFTER_SECONDS + 2 * 3600  # long enough for the guard to give up on the radio and move


def moved(house):
    return any(topic.endswith("/bridge/request/options") for topic, _ in house.published)


async def test_a_jammed_channel_is_left_only_as_a_last_resort(tmp_path):
    house = House(tmp_path)
    house.jammed = {15, 25}
    await house.pass_time(SILENCE_SECONDS + 60)
    assert house.calls == ["hassio.addon_stop", "hassio.addon_start", "button.press", "hassio.addon_restart"]
    assert not moved(house) and house.channel == 15, "first the radio, not the channel"
    assert (
        house.guard.incidents[-1]["result"] == "jammed" and house.guard.incidents[-1]["energy"]["15"]["median"] == 190
    )
    assert "último recurso" in house.told[-1] and f"más de {MOVE_AFTER_SECONDS // 3600} h" in house.told[-1]
    await house.pass_time(MOVE_AFTER_SECONDS - 3600)
    assert not moved(house) and len(house.told) == 2, "still trying, in silence"
    await house.pass_time(2 * 3600)
    assert house.calls.count("button.press") == MOVE_AFTER_TRIES, "a few radio resets before moving"
    assert (f"{BASE}/bridge/request/options", {"options": {"advanced": {"channel": 20}}}) in house.published
    assert house.channel == 20 and house.guard.channel == 20
    assert "canal 15 estaba ocupado" in house.told[-1] and "canal 20" in house.told[-1] and "190/255" in house.told[-1]
    assert "emparejarlo de nuevo" in house.told[-1]
    saved = json.loads((tmp_path / "guard.json").read_text())["incidents"][-1]
    assert saved["result"] == "moved" and saved["moved_to"] == 20
    again = Guard(house.publish, house.call, house.tell, path=tmp_path / "guard.json")
    assert again.incidents[-1]["moved_to"] == 20
    restarts = house.calls.count("hassio.addon_restart")
    await house.pass_time(3 * SILENCE_SECONDS)
    assert house.calls.count("hassio.addon_restart") == restarts, "healthy again: nothing more"
    assert house.guard.jam_tries == 0 and house.guard.deaf_since is None


async def test_a_jam_that_clears_by_itself_never_moves_the_network():
    house = House()
    house.jammed = {15}
    await house.pass_time(MOVE_AFTER_SECONDS / 2)
    assert house.guard.jam_tries >= 1
    house.jammed = set()  # the jam goes, as the ones of 2026-11-30 and 2026-12-02 did
    await house.pass_time(REST_MAX_SECONDS)
    assert house.guard.unsolved == 0 and house.guard.jam_tries == 0
    house.jammed = {15}  # and comes back: the count starts again
    await house.pass_time(MOVE_AFTER_SECONDS / 2)
    assert not moved(house) and house.channel == 15


async def test_what_zigbee2mqtt_repeats_on_start_is_not_a_device_speaking():
    house = House()
    house.plugged = False
    for _ in range(40):
        house.now += 20
        house.feed("enchufe", {"state": "ON", "last_seen": "start"})  # the remembered state, again and again
    await house.guard.check()
    assert "hassio.addon_restart" in house.calls


async def test_silence_on_a_clean_channel_moves_nothing_and_is_told_once():
    house = House()
    house.plugged = False  # every mains-powered device unplugged
    await house.pass_time(SILENCE_SECONDS + 60)
    assert house.scans == 1 and house.channel == 15
    assert not any(topic.endswith("/options") for topic, _ in house.published)
    assert len(house.told) == 2 and "no está saturado" in house.told[1]
    assert house.guard.incidents[-1]["result"] == "clean"
    restarts = house.calls.count("hassio.addon_restart")
    await house.pass_time(REST_SECONDS - 400)
    assert house.calls.count("hassio.addon_restart") == restarts, "resting"
    await house.pass_time(1000)
    assert house.calls.count("hassio.addon_restart") == restarts + 1 and len(house.told) == 2, "again, in silence"
    rest = house.guard.rest_until - house.now
    assert REST_SECONDS < rest <= 2 * REST_SECONDS, "each time a longer rest"
    house.plugged = True
    await house.pass_time(2 * REST_SECONDS + 400)
    assert house.guard.unsolved == 0


async def test_a_jammed_channel_with_nowhere_to_go_stays():
    house = House()
    house.jammed = set(range(11, 27))
    await house.pass_time(SILENCE_SECONDS + 60)
    assert house.channel == 15 and "no hay otro claramente mejor" in house.told[-1]
    assert house.guard.incidents[-1]["result"] == "stuck"


async def test_a_move_after_which_nobody_is_heard_is_not_undone():
    house = House()
    house.jammed = {15}
    house.plugged = False
    await house.pass_time(LAST_RESORT)
    assert house.channel == 20 and "sigo sin oír" in house.told[-1]
    assert house.guard.incidents[-1]["result"] == "moved_deaf"
    assert house.guard.rest_until > house.now


async def test_the_channel_does_not_change_more_than_once_a_day(tmp_path):
    house = House(tmp_path)
    house.guard.incidents = [{"at": house.now - 3600 * (n + 1), "moved_to": 25} for n in range(MOVES_PER_DAY)]
    house.jammed = {15}
    await house.pass_time(SILENCE_SECONDS + 60)
    assert house.channel == 15 and "en las últimas 24 h" in house.told[-1]
    assert house.guard.incidents[-1]["result"] == "limit"


async def test_a_coordinator_on_a_usb_port_cannot_be_measured():
    house = House(port="/dev/ttyUSB0")
    house.jammed = {15}
    await house.pass_time(SILENCE_SECONDS + 60)
    assert "hassio.addon_stop" not in house.calls and house.scans == 0
    assert "no he podido medir" in house.told[-1]


async def test_zigbee2mqtt_starts_again_when_the_measurement_fails():
    house = House()
    house.jammed = {15}
    house.scan_error = ZnpError("no answer from the coordinator")
    await house.pass_time(SILENCE_SECONDS + 60)
    assert house.calls[:2] == ["hassio.addon_stop", "hassio.addon_start"] and house.running
    assert house.calls[2:] == ["button.press", "hassio.addon_restart"], "then the radio, the only thing left to try"
    assert "no answer from the coordinator" in house.told[-1]


async def test_nothing_is_done_without_mains_devices_or_with_zigbee2mqtt_down():
    house = House(devices=(BUTTON,))
    await house.pass_time(4 * SILENCE_SECONDS)
    assert house.calls == [] and house.published == []
    house = House()
    house.plugged = False
    house.running = False
    house.feed("bridge/state", {"state": "offline"})
    await house.pass_time(4 * SILENCE_SECONDS)
    assert house.calls == [] and house.published == [] and house.reached > 0, "its coordinator is there"


async def test_nothing_is_done_when_the_devices_cannot_be_asked():
    house = House()
    house.plugged = False

    async def broken(*_args):
        raise RuntimeError("no MQTT in Home Assistant")

    house.guard.publish = broken
    await house.pass_time(4 * SILENCE_SECONDS)
    assert house.calls == [] and house.told == []


async def test_zigbee2mqtt_is_started_again_when_it_does_not_come_back():
    house = House()
    house.jammed = {15}
    call, failed = house.call, []

    async def flaky(domain, service, target, data):
        if service == "addon_start" and not failed:
            failed.append(service)
            raise RuntimeError("the Supervisor did not answer")
        await call(domain, service, target, data)

    house.guard.call_service = flaky
    await house.pass_time(LAST_RESORT)
    assert failed and house.running and house.channel == 20


async def test_a_change_that_zigbee2mqtt_does_not_make_is_told():
    house = House()
    house.jammed = {15}
    publish = house.publish

    async def ignored(topic, payload):
        if not topic.endswith("/options"):
            await publish(topic, payload)

    house.guard.publish = ignored
    await house.pass_time(LAST_RESORT)
    assert house.channel == 15 and "no ha cambiado al 20" in house.told[-1]
    assert house.guard.incidents[-1]["result"] == "refused" and "moved_to" not in house.guard.incidents[-1]


async def test_a_failure_of_the_guard_does_not_stop_it():
    house = House()
    house.stuck = True

    async def broken(*_args):
        raise RuntimeError("no Home Assistant")

    house.guard.call_service = broken
    house.guard.notify = broken
    await house.pass_time(SILENCE_SECONDS + 60)
    assert house.guard.incidents[-1]["result"] == "blind" and not house.guard.working
    assert house.guard.rest_until > house.now


# -- wiring -----------------------------------------------------------------------


class Hub:
    def __init__(self):
        self.mqtt_topics = [f"{BASE}/bridge/devices", f"{BASE}/+"]
        self.heard, self.calls, self.sent = [], [], []
        self.on_mqtt = lambda topic, payload: self.heard.append(topic)
        self.broadcast = self.sent.append
        self.states = {"button.slzb_06u_zigbee_restart": {}}
        self.home = {"language": "en"}

    async def mqtt_publish(self, topic, payload):
        pass

    async def call_service(self, domain, service, target, data):
        self.calls.append((domain, service, data))


async def test_the_guard_listens_next_to_the_radars_and_tells_the_phones():
    hub = Hub()
    guard = create(hub, None, notify=["mobile_app_phone", "notify.mobile_app_other"])
    assert hub.mqtt_topics == [f"{BASE}/bridge/devices", f"{BASE}/+", f"{BASE}/bridge/info", f"{BASE}/bridge/state"]
    hub.on_mqtt(f"{BASE}/bridge/info", json.dumps(info(20)))
    assert hub.heard == [f"{BASE}/bridge/info"] and guard.channel == 20 and guard.coordinator == ("192.168.50.12", 6638)
    hub.on_mqtt(f"{BASE}/bridge/state", json.dumps({"state": "online"}))
    assert hub.sent[-1]["type"] == "zigbee" and hub.sent[-1]["zigbee"]["condition"] == "ok", "the page is told"
    assert hub.sent[-1]["zigbee"]["address"] == "192.168.50.12:6638"
    assert guard.texts["back"].startswith("After")
    await guard.notify("Title", "Message")
    assert [(domain, service) for domain, service, _ in hub.calls] == [
        ("notify", "mobile_app_phone"),
        ("notify", "mobile_app_other"),
    ]
    assert hub.calls[0][2]["message"] == "Message"

    hub = Hub()
    await create(hub, None, notify=[], language="es").notify("Title", "Message")
    assert hub.calls == [("persistent_notification", "create", {"title": "Title", "message": "Message"})]


async def test_the_page_can_ask_what_the_guard_sees(aiohttp_client):
    house = House()
    app = web.Application()
    setup(app, house.guard)
    client = await aiohttp_client(app)
    seen = await (await client.get("/api/zigbee")).json()
    assert seen["enabled"] and seen["channel"] == 15 and seen["routers"] == 1 and seen["can_measure"]

    app = web.Application()
    setup(app, None)
    client = await aiohttp_client(app)
    assert await (await client.get("/api/zigbee")).json() == {"enabled": False}


# -- a coordinator off the network ------------------------------------------------


def lost(house):
    """The coordinator drops off the network, as the SLZB-06U did on 2026-12-07: Zigbee2MQTT stays online a
    while, deaf, and then exits."""
    house.on_network = False
    house.calls.clear()


async def test_a_coordinator_off_the_network_is_told_and_zigbee2mqtt_started_when_it_is_back(tmp_path):
    house = House(tmp_path)
    lost(house)
    await house.pass_time(SILENCE_SECONDS + 60)
    assert house.calls == ["hassio.addon_stop", "hassio.addon_start"], "no radio reset nor restarts: useless"
    assert "Compruebo el coordinador" in house.told[0]
    assert "no está en la red desde las" in house.told[1] and "192.168.50.12" in house.told[1]
    assert "Comprueba que tiene corriente" in house.told[1] and "Lo apago" not in house.told[1]
    assert house.guard.incidents[-1]["result"] == "unreachable" and house.guard.condition() == "lost"
    assert house.pages[-1]["condition"] == "lost" and house.pages[-1]["lost_since"] is not None
    assert json.loads((tmp_path / "guard.json").read_text())["lost_since"] == house.guard.lost_since

    await house.pass_time(3600)
    assert house.calls == ["hassio.addon_stop", "hassio.addon_start"], "only looking, while it is gone"
    assert house.reached >= 3600 // LOOK_SECONDS - 2 and len(house.told) == 2, "told once"

    house.on_network = True  # somebody plugged it in again
    await house.pass_time(LOOK_SECONDS + 40)
    assert house.calls[-1] == "hassio.addon_start" and house.running
    assert "vuelve a estar en la red tras 6" in house.told[-1], "about an hour"
    assert house.guard.incidents[-1]["result"] == "returned" and house.guard.incidents[-1]["back_after"] > 3600
    assert house.guard.lost_since is None and house.guard.condition() == "ok" and house.pages[-1]["condition"] == "ok"
    told = len(house.told)
    await house.pass_time(3 * SILENCE_SECONDS)
    assert len(house.told) == told and house.calls[-1] == "hassio.addon_start", "healthy again: nothing more"


async def test_zigbee2mqtt_that_exits_on_its_own_is_noticed_too():
    house = House()
    lost(house)
    house.running = False
    house.feed("bridge/state", {"state": "offline"})
    await house.pass_time(OFFLINE_SECONDS - 20)
    assert house.reached == 0, "it may be restarting"
    await house.pass_time(40)
    assert house.reached == 1 and "no está en la red" in house.told[-1]
    assert house.guard.incidents[-1]["result"] == "unreachable" and house.calls == []


async def test_a_coordinator_home_assistant_still_reaches_is_restarted_once():
    house = House()
    lost(house)
    house.ha_reaches, house.core_cures = True, True
    await house.pass_time(SILENCE_SECONDS + 60)
    assert "Lo reinicio." in house.told[1]
    await house.pass_time(OFFLINE_SECONDS + LOOK_SECONDS)
    assert "button.press" in house.calls and house.running
    assert "He reiniciado el coordinador" in house.told[-1]
    assert house.guard.incidents[-1]["result"] == "returned_core"

    house = House()
    lost(house)
    house.ha_reaches = True  # its restart does not help
    await house.pass_time(SILENCE_SECONDS + 3600)
    assert house.calls.count("button.press") == 1 and house.guard.condition() == "lost"


async def test_a_coordinator_is_switched_off_and_on_through_its_plug():
    house = House(power_switch="switch.enchufe_coordinador")
    lost(house)
    house.power_cures = True
    await house.pass_time(SILENCE_SECONDS + 60)
    assert "Lo apago y lo enciendo con switch.enchufe_coordinador." in house.told[1]
    await house.pass_time(OFFLINE_SECONDS + LOOK_SECONDS)
    assert house.calls[2:] == ["homeassistant.turn_off", "homeassistant.turn_on", "hassio.addon_start"]
    assert house.running and "He apagado y encendido el coordinador" in house.told[-1]
    assert house.guard.incidents[-1]["result"] == "returned_power" and house.guard.incidents[-1]["power_cycles"] == 1


async def test_a_plug_that_does_not_help_is_not_switched_all_day(tmp_path):
    house = House(tmp_path, power_switch="switch.enchufe_coordinador")
    lost(house)
    await house.pass_time(SILENCE_SECONDS + 86400 - 3600)
    assert house.calls.count("homeassistant.turn_off") == POWER_CYCLES_PER_DAY
    assert house.calls.count("homeassistant.turn_on") == POWER_CYCLES_PER_DAY
    assert sum("sigue sin aparecer en la red" in told for told in house.told) == 1, "told once"
    again = Guard(house.publish, house.call, house.tell, path=tmp_path / "guard.json")
    assert len(again.power_cycles) == POWER_CYCLES_PER_DAY and again.lost_since == house.guard.lost_since


async def test_zigbee2mqtt_stopped_by_hand_is_left_stopped():
    house = House()
    await house.call("hassio", "addon_stop", {}, {"addon": ADDON})
    await house.pass_time(3600)
    assert house.calls == ["hassio.addon_stop"] and house.told == [] and house.guard.condition() == "offline"


async def test_a_coordinator_that_comes_back_with_zigbee2mqtt_on_its_own_is_told(tmp_path):
    house = House(tmp_path)
    lost(house)
    await house.pass_time(SILENCE_SECONDS + 60)
    # Atalaya restarts meanwhile; then the coordinator is back and Zigbee2MQTT's own watchdog starts it.
    house.guard = Guard(house.publish, house.call, house.tell, reach=house.reach, path=tmp_path / "guard.json")
    house.feed("bridge/devices", [PLUG, BUTTON])  # what the broker keeps for whoever subscribes
    house.feed("bridge/info", info(house.channel))
    house.feed("bridge/state", {"state": "offline"})
    assert house.guard.condition() == "lost", "remembered"
    house.on_network = True
    await house.call("hassio", "addon_start", {}, {"addon": ADDON})
    await house.pass_time(40)
    assert house.guard.lost_since is None and "vuelve a estar en la red" in house.told[-1]


async def test_the_page_is_told_what_the_guard_is_doing():
    house = House()
    house.stuck = True
    await house.pass_time(SILENCE_SECONDS + 60)
    steps = [page["step"] for page in house.pages]
    assert [step for i, step in enumerate(steps) if step and step != steps[i - 1]] == [
        "asking",
        "measuring",
        "restarting",
    ]
    assert house.pages[-1]["condition"] == "ok" and not house.pages[-1]["working"]


async def test_a_coordinators_port_is_reachable_or_not():
    server = await asyncio.start_server(lambda _reader, writer: writer.close(), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        assert await reachable("127.0.0.1", port)
    assert not await reachable("127.0.0.1", port, 1)
