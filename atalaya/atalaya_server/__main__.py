"""Start Atalaya.

The backend is chosen from the environment:

* inside Home Assistant (``SUPERVISOR_TOKEN`` is set) it talks to Core through
  the Supervisor and serves the home network and the tailnet on port 8099;
* with ``HA_URL`` and ``HA_TOKEN`` it talks to that Home Assistant directly;
* otherwise, or with ``ATALAYA_DEMO=1``, it serves an invented house.

The assistant uses the ``openai_api_key`` option, or ``OPENAI_API_KEY``; the
shopping list reads free text with the cheaper ``quick_model``. The MCP
server at /mcp takes the ``mcp_token`` option, or a token generated on first
start and kept in the data folder (/data inside Home Assistant).

Inside Home Assistant it also serves HTTPS on ``https_port`` (8443), because a
browser only lends its microphone to a secure page: with the certificate in
/ssl when there is one, or a self-signed one made on first start.

With ``public_host`` (or ``ATALAYA_PUBLIC_HOST``) it also answers the internet
at that name, on ports of their own that the router forwards to: HTTPS on
``public_port`` with a certificate from Let's Encrypt, only for devices that
were let in (access.py, acme.py).

``ATALAYA_PEOPLE_DEVICES`` ties devices to people outside Home Assistant, as
``person=device`` pairs separated by commas (see viewer.py).

Outside Home Assistant it listens on this computer only, unless ATALAYA_HOST
says otherwise.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import signal
import socket
import ssl
from pathlib import Path
from typing import Any

from aiohttp import web

from . import (
    __version__,
    ai_usage,
    alexa_bridge,
    alexa_orders,
    alexa_remote,
    alexa_skill,
    alexa_vocabulary,
    announce,
    assistant_routes,
    autopilot,
    bill_sources,
    bills,
    boost,
    checkup,
    chess_tutor,
    cinema,
    creators,
    episodes,
    esports_brief,
    estimates,
    expenses,
    floorplan,
    game_shelf,
    housing,
    live_matches,
    mac_play,
    macs,
    made,
    now_brief,
    nutrition,
    own_tools,
    pc,
    plug_blocks,
    podcasts,
    radar,
    reminders,
    reports,
    robot_keeper,
    shopping_routes,
    songs,
    split_routes,
    voice_notices,
    zigbee,
)
from .access import NOTICE, Access, QuietStrangers, clean_host
from .acme import DIRECTORY, PublicCertificate, challenge_app
from .agents import Agents
from .agents import routes as agent_routes
from .agents.demo import demo_agents
from .ai import Assistant
from .app import create_app
from .bill_mail import Mailbox
from .boost import Booster
from .catalog import Catalog
from .creations import Creations, demo_creations
from .datadis import Datadis
from .demo import DemoHub
from .energy_ledger import Ledger, keep
from .energy_model import HouseModel
from .esports import DemoEsports, Esports
from .floorplan import FloorPlan, demo_plan
from .gas import Gas, demo_gas
from .guide import Guide
from .ha import HAHub
from .hub import Hub, log
from .mcp import MCPServer, load_token
from .music_routes import MODERATORS
from .pandascore import PandaScore
from .router import Jev, Router
from .routing import TransitRouter
from .shopping import Shopping, demo_shopping
from .split import Split, demo_split
from .tado import Tado
from .tls import certificate
from .tools import Settings, Toolbox
from .tv import Sleep, keep_inputs
from .viewer import read_people_devices
from .watching import Watching, demo_watching
from .webapps import WebApps

STATIC_DIR = Path(__file__).resolve().parent.parent / "web"
APP_OPTIONS = Path("/data/options.json")
APP_DATA = Path("/data")
LOCAL_DATA = Path(__file__).resolve().parent.parent.parent / ".data"
SSL_DIR = Path("/ssl")
UNPRIVILEGED = 65534  # nobody
SUPERVISOR_ADDRESS = "172.30.32.2"  # fixed on every installation
LANGUAGES = {"es", "en"}


def _falsy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"0", "false", "no", "off"}


def _truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def pandascore_token(options: dict[str, Any]) -> str:
    """The PandaScore token for the esports' official schedule (pandascore.py), or ""."""
    return str(options.get("pandascore_token") or os.environ.get("PANDASCORE_TOKEN") or "").strip()


def read_options(path: Path = APP_OPTIONS) -> dict[str, Any]:
    """The options set on the app's Configuration tab; empty outside Home Assistant."""
    try:
        options = json.loads(path.read_text())
    except (OSError, ValueError):
        return {}
    return options if isinstance(options, dict) else {}


def supervisor_host() -> str:
    """The Supervisor's name, or its fixed address when the name does not resolve."""
    try:
        socket.getaddrinfo("supervisor", 80)
    except OSError:
        return SUPERVISOR_ADDRESS
    return "supervisor"


def every_interface() -> list[str]:
    """IPv4, plus IPv6 when this machine has it (binding "::" fails where it does not)."""
    try:
        with socket.socket(socket.AF_INET6, socket.SOCK_STREAM) as probe:
            probe.bind(("::", 0))
    except OSError:
        return ["0.0.0.0"]  # noqa: S104
    return ["0.0.0.0", "::"]  # noqa: S104


def drop_privileges() -> None:
    """The container starts as root so it can read its options; nothing after that needs root."""
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        os.setgroups([])
        os.setgid(UNPRIVILEGED)
        os.setuid(UNPRIVILEGED)


def _make_readable(*paths: Path) -> None:
    """Files made as root that the server reads, or for the certificate rewrites, after dropping to nobody."""
    for path in paths:
        if path.exists() and hasattr(os, "chown") and os.geteuid() == 0:
            os.chown(path, UNPRIVILEGED, UNPRIVILEGED)


async def serve(
    app: web.Application,
    hosts: list[str],
    port: int,
    https_port: int,
    tls: ssl.SSLContext | None,
    public: tuple[PublicCertificate, int, int] | None = None,
) -> None:
    runner = web.AppRunner(app, access_log=None)
    await runner.setup()
    for host in hosts:
        await web.TCPSite(runner, host, port).start()
        if tls is not None and https_port:
            await web.TCPSite(runner, host, https_port, ssl_context=tls).start()
    renewal = None
    if public is not None:
        # The internet's way in: its own ports on every interface, whatever the page itself listens on.
        certificate, public_port, public_http_port = public
        context = certificate.prepare()
        if context is not None:
            plain = web.AppRunner(challenge_app(certificate), access_log=None)
            await plain.setup()
            for host in every_interface():
                await web.TCPSite(runner, host, public_port, ssl_context=context).start()
                await web.TCPSite(plain, host, public_http_port).start()
            renewal = asyncio.create_task(certificate.run())
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for signum in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(signum, stop.set)
    try:
        await stop.wait()
    finally:
        if renewal is not None:
            renewal.cancel()
        await runner.cleanup()


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    logging.getLogger("aiohttp.server").addFilter(QuietStrangers())
    supervisor_token = os.environ.get("SUPERVISOR_TOKEN")
    ha_url, ha_token = os.environ.get("HA_URL", "").rstrip("/"), os.environ.get("HA_TOKEN")
    options = read_options() if supervisor_token else {}

    # What needs root (the data folder belongs to it) happens before dropping privileges.
    data = APP_DATA if supervisor_token else LOCAL_DATA
    data.mkdir(parents=True, exist_ok=True)
    mcp_token = load_token(
        str(options.get("mcp_token") or os.environ.get("ATALAYA_MCP_TOKEN") or ""), data / "mcp_token"
    )
    extra_hosts = [str(name) for name in options.get("allowed_hosts") or []]
    extra_hosts += [name.strip() for name in os.environ.get("ATALAYA_ALLOWED_HOSTS", "").split(",") if name.strip()]
    https_port = int(options.get("https_port", 8443) if supervisor_token else os.environ.get("ATALAYA_HTTPS_PORT", "0"))
    tls_dir = data / "tls"
    tls = certificate(SSL_DIR, options, tls_dir, extra_hosts) if https_port else None
    # The shopping list is written after dropping privileges: its folder must belong to nobody.
    shopping_dir = data / "shopping"
    shopping_dir.mkdir(exist_ok=True)
    # The floor plan of the house, for the 3D view: the owner's, so here and not in the repository.
    casa_dir = data / "casa"
    casa_dir.mkdir(exist_ok=True)
    # The link to the owner's tado account (tado.py): its token and the heating it reported.
    tado_dir = data / "tado"
    tado_dir.mkdir(exist_ok=True)
    # The electricity and gas bills (bills.py), typed or read from their PDFs.
    bills_dir = data / "bills"
    bills_dir.mkdir(exist_ok=True)
    # The PCs paired with Atalaya and their keys (pc.py).
    pc_dir = data / "pc"
    pc_dir.mkdir(exist_ok=True)
    # The day's esports briefing and what the house follows (esports_brief.py).
    esports_dir = data / "esports"
    esports_dir.mkdir(exist_ok=True)
    # The YouTube and Twitch channels each person follows, and the house's (creators.py).
    creators_dir = data / "creators"
    creators_dir.mkdir(exist_ok=True)
    # The podcasts each person follows on Podimo, and the account's token (podcasts.py, podimo.py).
    podimo_dir = data / "podimo"
    podimo_dir.mkdir(exist_ok=True)
    # The gas meter's readings (gas.py), typed or read from photos.
    gas_dir = data / "gas"
    gas_dir.mkdir(exist_ok=True)
    # The household's shared expenses, in Settle Up's shape (split.py).
    split_dir = data / "split"
    split_dir.mkdir(exist_ok=True)
    nutrition_dir = data / "nutrition"
    nutrition_dir.mkdir(exist_ok=True, mode=0o700)
    expenses_dir = data / "expenses"
    expenses_dir.mkdir(exist_ok=True, mode=0o700)
    # The physical games Aitor owns, their photos and what they have sold for (game_shelf.py).
    shelf_dir = data / "shelf"
    shelf_dir.mkdir(exist_ok=True, mode=0o700)
    # The songbook: its songs, the photos they were read from and the link to share it (songs/).
    songs_dir = data / "songs"
    songs_dir.mkdir(exist_ok=True)
    (songs_dir / "photos").mkdir(exist_ok=True)
    # The rooms whose climate is pushed for an hour (boost.py), so a restart still undoes them.
    boost_dir = data / "boost"
    boost_dir.mkdir(exist_ok=True)
    # What the assistant wrote and whose each thing is (creations.py).
    assistant_dir = data / "assistant"
    assistant_dir.mkdir(exist_ok=True)
    # The small pages it made, one file each (made.py).
    made_dir = assistant_dir / "pages"
    made_dir.mkdir(exist_ok=True)
    # The owner's Claude and ChatGPT plans: each client keeps its own sign-in here (agents/).
    agents_dir = data / "agents"
    agents_dir.mkdir(exist_ok=True, mode=0o700)
    # What is watched on the TV's Apple TV and the covers (watching.py).
    tv_dir = data / "tv"
    tv_dir.mkdir(exist_ok=True)
    (tv_dir / "posters").mkdir(exist_ok=True)  # and the posters of the series looked up (catalog.py)
    # The names of the presence radars' zones (radar.py); the zones themselves live on the sensors.
    radar_dir = data / "radar"
    radar_dir.mkdir(exist_ok=True)
    # What the Zigbee guard did and measured (zigbee.py).
    zigbee_dir = data / "zigbee"
    zigbee_dir.mkdir(exist_ok=True)
    # What the robot's keeper did today and the rooms it learnt (robot_keeper.py).
    robot_dir = data / "robot"
    robot_dir.mkdir(exist_ok=True)
    # The washes under way and the spoken notices still waiting for somebody (voice_notices.py).
    voice_dir = data / "voice"
    voice_dir.mkdir(exist_ok=True)
    # Whether the cinema mode of each TV is on, so a restart does not put it on again (cinema.py).
    cinema_dir = data / "cinema"
    cinema_dir.mkdir(exist_ok=True)
    # What the lights and small devices used each day, looked at each minute (estimates.py).
    estimates_dir = data / "estimates"
    estimates_dir.mkdir(exist_ok=True)
    # The distributor's hourly curve of the house's meter (datadis.py).
    energy_dir = data / "energy"
    energy_dir.mkdir(exist_ok=True)
    # What the owner silenced in the home's checkup (checkup.py).
    checkup_dir = data / "checkup"
    checkup_dir.mkdir(exist_ok=True)
    # The devices let in from the internet and the public name's certificate (access.py, acme.py).
    access_dir = data / "access"
    access_dir.mkdir(exist_ok=True)
    # What the agents publish for Aitor to read from anywhere, and the token they do it with (reports.py).
    reports_dir = data / "informes"
    reports_dir.mkdir(exist_ok=True, mode=0o700)
    # Each person's own links and webs in Casa › Tools (own_tools.py).
    own_tools_dir = data / "own_tools"
    own_tools_dir.mkdir(exist_ok=True)
    # Every folder of the data and what is in it: the server writes there as nobody. All of them, so a
    # new folder cannot be forgotten (the PC's was, and its pairing was lost at the next restart).
    folders = [folder for folder in data.iterdir() if folder.is_dir()]
    _make_readable(data / "mcp_token", *folders, *(item for folder in folders for item in folder.iterdir()))
    drop_privileges()

    hub: Hub
    hosts: list[str] = [os.environ.get("ATALAYA_HOST", "127.0.0.1")]
    if _truthy("ATALAYA_DEMO"):
        hub = DemoHub()
    elif supervisor_token:
        hub = HAHub(f"ws://{supervisor_host()}/core/websocket", supervisor_token, "supervisor")
        hub.rest_url = f"http://{supervisor_host()}/core/api"
        hosts = every_interface()  # the home network and the tailnet, on purpose
    elif ha_url and ha_token:
        hub = HAHub(ha_url.replace("http", "ws", 1) + "/api/websocket", ha_token, "direct")
        hub.rest_url = f"{ha_url}/api"
    else:
        log.info("No Home Assistant configured (HA_URL and HA_TOKEN): serving the demo house")
        hub = DemoHub()

    people_devices = [entry.strip() for entry in os.environ.get("ATALAYA_PEOPLE_DEVICES", "").split(",")]
    hub.people_devices = read_people_devices(people_devices + (options.get("people_devices") or []))
    # Whether the owner's phone may be asked for its location when the last one is old (presence.py).
    hub.ask_locations = bool(options.get("ask_location", True)) and not _falsy("ATALAYA_ASK_LOCATION")
    # Journeys home by public transport (routing.py): on unless turned off; never in the demo house.
    if bool(options.get("transit_eta", True)) and not _falsy("ATALAYA_TRANSIT_ETA") and hub.mode != "demo":
        hub.presence.router = TransitRouter()

    language = str(options.get("language") or os.environ.get("ATALAYA_LANGUAGE") or "auto")
    room_groups = [str(entry) for entry in options.get("room_groups") or []]
    room_groups += [entry for entry in os.environ.get("ATALAYA_ROOM_GROUPS", "").split(";") if entry.strip()]
    if not room_groups and hub.mode == "demo":
        room_groups = ["Salón + Cocina"]  # the demo shows what a wide block looks like
    # Published on the internet: a name, and the ports the router forwards 443 and 80 to.
    asked_host = str(options.get("public_host") or os.environ.get("ATALAYA_PUBLIC_HOST") or "").strip()
    public_host = clean_host(asked_host)
    public_port = int(options.get("public_port") or os.environ.get("ATALAYA_PUBLIC_PORT") or 8444)
    public_http_port = int(options.get("public_http_port") or os.environ.get("ATALAYA_PUBLIC_HTTP_PORT") or 8098)
    access = None
    public = None
    if asked_host and not public_host:
        log.warning("public_host %r is not a host name (like casa.asuscomm.com): not published", asked_host)
    elif public_host and hub.mode == "demo" and not _truthy("ATALAYA_PUBLIC_DEMO"):
        log.warning("the demo house is not published")
    elif public_host:
        access = Access(hub, access_dir / "devices.json", public_host, public_port)
        directory = os.environ.get("ATALAYA_ACME_DIRECTORY") or DIRECTORY
        access.certificate = PublicCertificate(access_dir, public_host, directory)
        public = (access.certificate, public_port, public_http_port)
        access.words = NOTICE.get(language, NOTICE["es"])

        async def tell_owners(title: str, message: str) -> None:
            """The phones of who sees everyone, which is who can take any key back."""
            services = await hub.notify_services()
            for person in sorted(hub.sees_everyone):
                for service in reminders.person_phones(person, hub.states, services):
                    await hub.call_service("notify", service, {}, {"title": title, "message": message})

        access.tell = tell_owners
    published = options.get("public_webapps") or []
    webapps = None
    if isinstance(published, list) and published and supervisor_token:
        webapps = WebApps(published, checkup.from_inside(supervisor_token, f"http://{supervisor_host()}"))
    app = create_app(
        hub,
        webapps=webapps,
        static_dir=STATIC_DIR,
        extra_hosts=extra_hosts,
        language=language if language in LANGUAGES else None,
        room_groups=room_groups,
        access=access,
        music_dir=access_dir if hub.mode != "demo" else None,
        spotify_player=str(options.get("spotify_player") or os.environ.get("ATALAYA_SPOTIFY_PLAYER") or ""),
        spotify_moderators=tuple(options.get("spotify_moderators") or MODERATORS),
    )
    settings = Settings(
        price_per_kwh=float(options.get("energy_price") or os.environ.get("ATALAYA_ENERGY_PRICE") or 0.15)
    )
    for entry in options.get("appliance_power") or []:
        if isinstance(entry, dict) and entry.get("appliance") and entry.get("kw"):
            settings.power_kw[str(entry["appliance"])] = float(entry["kw"])
    toolbox = Toolbox(hub, settings)
    toolbox.shopping = demo_shopping() if hub.mode == "demo" else Shopping(shopping_dir / "list.json")
    toolbox.made = made.demo_made() if hub.mode == "demo" else made.Made(made_dir)
    toolbox.creations = demo_creations() if hub.mode == "demo" else Creations(assistant_dir / "creations.json")
    toolbox.watching = (
        demo_watching(hub, toolbox.appliances) if hub.mode == "demo" else Watching(hub, toolbox.appliances, tv_dir)
    )
    assistant = Assistant(
        toolbox,
        str(options.get("openai_api_key") or os.environ.get("OPENAI_API_KEY") or ""),
        model=str(options.get("ai_model") or os.environ.get("ATALAYA_AI_MODEL") or "") or None,
        voice_model=str(options.get("voice_model") or os.environ.get("ATALAYA_VOICE_MODEL") or "") or None,
        voice=str(options.get("voice") or os.environ.get("ATALAYA_VOICE") or "") or None,
        quick_model=str(options.get("quick_model") or os.environ.get("ATALAYA_QUICK_MODEL") or "") or None,
    )
    assistant.https_port = https_port if tls else 0
    # What each part of Atalaya asks of the model, per day: to follow the spend (ai_usage.py).
    assistant.usage = ai_usage.Usage(assistant_dir / "usage.json" if hub.mode != "demo" else None)
    ai_usage.setup(app, assistant.usage)
    assistant.agents = demo_agents() if hub.mode == "demo" else Agents(agents_dir)
    agent_routes.setup(app, assistant.agents, assistant_routes._viewer, assistant_routes._same_origin)  # noqa: SLF001
    # The reviews of Aijune's chess tutor, written with those plans (chess_tutor.py).
    chess = webapps if webapps and chess_tutor.APP in webapps.names else None
    tutor = chess_tutor.ChessTutor(assistant, chess.target if chess else None, agents_dir / "chess.json")
    if chess:
        chess.heard = tutor.heard
    chess_tutor.setup(app, tutor, assistant_routes._viewer, assistant_routes._same_origin)  # noqa: SLF001
    # What to watch: the model recommends, public catalogs bring the facts (guide.py).
    if hub.mode != "demo":
        toolbox.guide = Guide(Catalog(tv_dir), assistant)
        toolbox.watching.identify = toolbox.guide.identify
        toolbox.watching.locate = toolbox.guide.locate
        toolbox.watching.refer = toolbox.guide.page_of
        toolbox.sleep = Sleep(hub, toolbox.appliances, tv_dir)
        keep_inputs(tv_dir / "inputs.json")  # which input of each TV its Apple TV is on (tv.py)
    toolbox.watching.news = toolbox.guide.news
    toolbox.watching.latest = toolbox.guide.latest
    typesafe_key = str(options.get("typesafe_api_key") or os.environ.get("TYPESAFE_API_KEY") or "").strip()
    if typesafe_key:
        jev_model = str(options.get("jev_model") or os.environ.get("ATALAYA_JEV_MODEL") or "jev-latest")
        assistant.router = Router(Jev(typesafe_key, jev_model), toolbox)
    tado = None if hub.mode == "demo" else Tado(tado_dir)
    gas = demo_gas() if hub.mode == "demo" else Gas(gas_dir / "gas.json")
    assistant_routes.setup(app, toolbox, assistant, MCPServer(toolbox, mcp_token), tado, gas)
    spending = app[assistant_routes.SPENDING]
    if hub.mode != "demo":
        spending.estimates = estimates.Estimates(hub, spending.devices, toolbox.time_zone, estimates_dir / "days.json")
        # The devices behind the plugs and the house's base (plug_blocks.py).
        spending.blocks = plug_blocks.Blocks(estimates_dir / "blocks.json")
    plug_blocks.setup(app, spending.protect)
    estimates.setup(app, spending.estimates)
    demo = hub.mode == "demo"
    house_bills = bills.demo_bills() if demo else bills.Bills(bills_dir / "bills.json")

    def secret(name: str) -> str:
        return str(options.get(name) or os.environ.get(f"ATALAYA_{name.upper()}") or "")

    # The bills that come by e-mail and the meter's hourly curve: looked for on their own (bill_sources.py).
    mailbox = Mailbox(
        secret("bills_mail_host"),
        secret("bills_mail_user"),
        secret("bills_mail_password"),
        secret("bills_mail_folder"),
        bills_dir / "mail.json",
    )
    datadis = Datadis(secret("datadis_user"), secret("datadis_password"), energy_dir / "datadis.json")
    datadis.on_change = spending.forget
    sources = bill_sources.Sources(None if demo else mailbox, None if demo else datadis, assistant)
    bills.setup(
        app,
        house_bills,
        gas=gas,
        spending=spending,
        assistant=assistant,
        zone=toolbox.time_zone,
        sources=sources.describe,
    )
    # What was counted each day, kept for good, and the model that explains the bills with it. The demo's
    # history is whole, so all of it counts.
    spending.ledger = Ledger(None, fresh_days=70) if demo else Ledger(estimates_dir / "ledger.json")
    spending.model = HouseModel(
        spending.ledger, house_bills, gas, curve=lambda: {} if demo else datadis.kwh(), night=datadis.night_w
    )
    model = spending.model
    bill_sources.setup(app, sources, *([] if demo else [lambda: keep(spending.ledger, spending, model.needed)]))
    notify = [str(name) for name in options.get("shopping_notify") or []]
    notify += [name.strip() for name in os.environ.get("ATALAYA_SHOPPING_NOTIFY", "").split(",") if name.strip()]
    shopping_routes.setup(app, toolbox, assistant, language=language if language in LANGUAGES else None, notify=notify)
    announce.setup(app, toolbox.announcer)
    made.setup(app, toolbox.made, hub)
    split_routes.setup(app, demo_split() if hub.mode == "demo" else Split(split_dir / "split.json"), hub, assistant)
    nutrition.setup(app, nutrition_dir, toolbox, assistant, demo=hub.mode == "demo")
    if hub.mode != "demo":
        reports.setup(app, reports.Reports(reports_dir), hub)
    own = own_tools.demo_own_tools() if hub.mode == "demo" else own_tools.OwnTools(own_tools_dir / "items.json")
    own_tools.setup(app, own, hub)
    housing.setup(app, split_dir, local_demo=hub.mode == "demo" and not supervisor_token)
    expenses.setup(app, expenses_dir, assistant, local_demo=hub.mode == "demo" and not supervisor_token)
    game_shelf.setup(
        app,
        shelf_dir if hub.mode != "demo" else None,
        assistant,
        hub,
        toolbox.time_zone,
        demo=game_shelf.demo_games() if hub.mode == "demo" else None,
    )
    songs.setup(
        app, songs_dir, assistant, toolbox.time_zone, STATIC_DIR, demo=hub.mode == "demo", outside=hub.mode != "demo"
    )
    if hub.mode != "demo":
        toolbox.booster = Booster(hub, boost_dir / "boosts.json")
    boost.setup(app, toolbox.booster)
    radar.setup(app, radar.create(hub, radar_dir / "zones.json"))
    # After the radars, which listen to the same MQTT messages: the guard adds itself next to them.
    guard = None
    if hub.mode != "demo" and (bool(options.get("zigbee_guard")) or _truthy("ATALAYA_ZIGBEE_GUARD")):
        zigbee_notify = [str(name) for name in options.get("zigbee_notify") or []]
        zigbee_notify += [n.strip() for n in os.environ.get("ATALAYA_ZIGBEE_NOTIFY", "").split(",") if n.strip()]
        guard = zigbee.create(
            hub,
            zigbee_dir / "guard.json",
            notify=zigbee_notify,
            language=language if language in LANGUAGES else None,
            power_switch=str(
                options.get("zigbee_power_switch") or os.environ.get("ATALAYA_ZIGBEE_POWER_SWITCH") or ""
            ).strip()
            or None,
        )
    zigbee.setup(app, guard)
    keeper = None
    if hub.mode != "demo" and (bool(options.get("robot_keeper")) or _truthy("ATALAYA_ROBOT_KEEPER")):
        robot_notify = [str(name) for name in options.get("robot_notify") or []]
        robot_notify += [n.strip() for n in os.environ.get("ATALAYA_ROBOT_NOTIFY", "").split(",") if n.strip()]
        keeper = robot_keeper.create(
            hub,
            robot_dir / "keeper.json",
            notify=robot_notify,
            language=language if language in LANGUAGES else None,
            work_time=str(options.get("robot_time") or os.environ.get("ATALAYA_ROBOT_TIME") or ""),
            free_time=str(options.get("robot_time_free") or os.environ.get("ATALAYA_ROBOT_TIME_FREE") or ""),
        )
    robot_keeper.setup(app, keeper)
    notices = None
    if hub.mode != "demo" and options.get("voice_notices", not _falsy("ATALAYA_VOICE_NOTICES")):
        notices = voice_notices.create(
            hub,
            toolbox.announcer,
            voice_dir / "notices.json",
            language=language if language in LANGUAGES else None,
        )
    voice_notices.setup(app, notices)
    # Something on the TV and somebody on the sofa: the sofa's light low, the room's others off (cinema.py).
    cinema_mode = None
    if hub.mode != "demo" and options.get("cinema_mode", not _falsy("ATALAYA_CINEMA_MODE")):
        cinema_mode = cinema.create(hub, cinema_dir / "state.json")
    cinema.setup(app, cinema_mode)
    # What somebody took over by hand (climate pause, lights, blind, pushes), and the button that gives it back.
    toolbox.autopilot = autopilot.create(hub, booster=toolbox.booster, cinema=cinema_mode)
    autopilot.setup(app, toolbox.autopilot)
    # A Windows PC on the TV, driven from the TV's own block (pc.py, and its agent in pc_agent/).
    pcs = pc.demo_pcs(hub, toolbox.appliances) if hub.mode == "demo" else pc.create(hub, toolbox, pc_dir)
    pc.setup(app, pcs)
    # Its Steam games played on a Mac (mac_play.py), and the Macs paired for it (macs.py, its agent in mac_agent/).
    on_mac = mac_play.demo(pcs) if hub.mode == "demo" else mac_play.create(pcs, pc_dir)
    macs.setup(app, on_mac.macs)
    toolbox.macs = on_mac.macs
    mac_play.setup(app, on_mac)
    # The phones told about esports: the morning's briefing, and the reminders of who has no phone of their own.
    esports_notify = [str(name) for name in options.get("esports_notify") or []]
    esports_notify += [n.strip() for n in os.environ.get("ATALAYA_ESPORTS_NOTIFY", "").split(",") if n.strip()]
    phones = [name.removeprefix("notify.") for name in esports_notify if name.strip()]
    # The TV's «Esports»: what is live now (esports.py) and the day's briefing, made each morning by the
    # assistant's model with a look at the web (esports_brief.py).
    if hub.mode == "demo":
        esports: Esports = DemoEsports()
        briefing = esports_brief.demo_briefing(toolbox.time_zone)
    else:
        esports = Esports(
            str(options.get("twitch_client_id") or os.environ.get("TWITCH_CLIENT_ID") or ""),
            str(options.get("twitch_client_secret") or os.environ.get("TWITCH_CLIENT_SECRET") or ""),
        )

        async def tell_phones(title: str, message: str) -> None:
            for service in phones:
                await hub.call_service("notify", service, {}, {"title": title, "message": message})

        briefing = esports_brief.Briefing(
            assistant,
            esports_dir,
            toolbox.time_zone,
            language=language if language in LANGUAGES else None,
            at=str(options.get("esports_time") or os.environ.get("ATALAYA_ESPORTS_TIME") or esports_brief.DEFAULT_TIME),
            auto=bool(options.get("esports_briefing", not _falsy("ATALAYA_ESPORTS_BRIEFING"))),
            send=tell_phones if phones else None,
            esports=esports,
            pandascore=PandaScore(token) if (token := pandascore_token(options)) else None,
        )
    briefing.on_change = lambda: hub.broadcast({"type": "esports", "esports": briefing.describe()})
    esports_brief.setup(app, esports, briefing)
    toolbox.pcs, toolbox.esports, toolbox.briefing = pcs, esports, briefing
    # The channels each person follows (creators on YouTube and Twitch): what they have live and new,
    # found with or without the AI, shared with the house or somebody, «Para ti» and the alerts (creators.py).
    # What was watched and where it was left (the house's), and what each person liked, starred and wrote of
    # their taste: it scores their channels' items (episodes.py). The PC says where its video is.
    house_episodes = episodes.create(
        hub,
        esports,
        creators_dir / "episodes.json",
        assistant=assistant,
        briefing=briefing,
        language=language if language in LANGUAGES else None,
        zone=toolbox.time_zone,
    )
    episodes.setup(app, house_episodes, hub)
    pcs.on_state.append(house_episodes.pc_state)
    pcs.on_open.append(lambda url, person: house_episodes.opened(person, url))
    on_mac.macs.on_page.append(house_episodes.pc_state)
    on_mac.macs.on_open.append(lambda url, person: house_episodes.opened(person, url))
    toolbox.creators = creators.create(
        hub,
        esports,
        creators_dir / "channels.json",
        assistant=assistant,
        briefing=briefing,
        language=language if language in LANGUAGES else None,
        zone=toolbox.time_zone,
        rank=house_episodes.rank,
        taste=house_episodes.taste,
    )
    creators.setup(app, toolbox.creators, hub)
    house_episodes.channels = lambda person: {c.id: c.describe() for c in toolbox.creators.visible(person)}
    # The podcasts of Podimo each person follows: their newest episodes, played here or on the music's
    # speaker, where each was left kept with the videos' (podcasts.py).
    toolbox.podcasts = podcasts.create(
        hub,
        podimo_dir,
        email=str(options.get("podimo_email") or os.environ.get("ATALAYA_PODIMO_EMAIL") or ""),
        password=str(options.get("podimo_password") or os.environ.get("ATALAYA_PODIMO_PASSWORD") or ""),
        player=str(options.get("spotify_player") or os.environ.get("ATALAYA_SPOTIFY_PLAYER") or ""),
        report=house_episodes.report,
    )
    podcasts.setup(app, toolbox.podcasts, hub)
    # «Hoy»: what is on (the PC's page or the Apple TV's show) summed up, and today's matches (now_brief.py).
    now = now_brief.NowBrief(briefing, esports_dir if hub.mode != "demo" else None)
    now_brief.setup(app, now, toolbox)
    pcs.boards = now.answer  # what the TV's layer shows: the standings, «Hoy»
    # The matches inside the long broadcast on the PC's TV, found by the PC's scout and the cheap model.
    live_matches.setup(app, live_matches.LiveMatches(pcs, assistant, esports_dir if hub.mode != "demo" else None))
    # «Avísame» on a match to come: on the phone of who asked, or said by Alexa (reminders.py).
    reminders.setup(
        app,
        reminders.create(
            hub,
            toolbox.announcer,
            esports_dir / "reminders.json",
            phones=phones,
            occupied=lambda: voice_notices.occupied_areas(hub.entities, hub.states),
            language=language if language in LANGUAGES else None,
        ),
        hub,
    )

    # Inside Home Assistant the app reads the Supervisor itself; outside, an administrator's token does.
    supervisor_reader = checkup.from_inside(supervisor_token) if supervisor_token else None

    def checkup_extras() -> dict[str, object]:
        """What Atalaya's own guards see, for the checkup: the Zigbee network and the robots."""
        robots = None
        if keeper is not None:
            names = {robot.id: robot.name for robot in keeper._robots()}  # noqa: SLF001
            robots = {robot: {**info, "name": names.get(robot, robot)} for robot, info in keeper.describe().items()}
        return {
            "zigbee": {"enabled": guard is not None, **(guard.describe() if guard else {})},
            "robots": robots,
            "atalaya": __version__,
            "supervisor": supervisor_reader,
        }

    house_checkup = checkup.Checkup(hub, checkup_dir / "ignored.json", checkup_extras)
    checkup.setup(app, house_checkup, assistant)
    # What Alexa asks through Home Assistant (the event atalaya_alexa), answered aloud on the Echo.
    bridge = alexa_bridge.Bridge(
        hub,
        toolbox,
        checkup=house_checkup,
        spending=app[assistant_routes.SPENDING],
        pcs=pcs,
        esports=esports,
        briefing=briefing,
        autopilot=toolbox.autopilot,
    )
    # «Alexa, pausa» said to an Echo, done on what plays in its room (the Echo's voice events).
    remote = None
    if hub.mode != "demo" and options.get("alexa_remote", not _falsy("ATALAYA_ALEXA_REMOTE")):
        remote = alexa_remote.create(hub, toolbox.watching, assistant)
        remote.series_request = lambda words, area: alexa_orders.video_request(bridge, words, area)
    alexa_remote.setup(app, remote)
    # «Alexa, dile a Atalaya que…»: the house's own skill hands the words over (it needs the public name).
    skill = None
    if hub.mode != "demo" and access is not None:
        skill = alexa_skill.Skill(
            hub, assistant, access_dir / "alexa_skill.json", bridge=bridge, series=bool(options.get("alexa_series"))
        )
        if skill.series and hub.mode != "demo":
            skill.daily = alexa_vocabulary.Vocabulary(toolbox, briefing, briefing.clock)
            briefing.voice_update = skill.daily.update
            bridge.daily = skill.daily
    alexa_skill.setup(app, skill, access, bridge=bridge)
    if remote is not None and skill is not None:
        remote.skill_ready = lambda: skill.skill_id is not None
        remote.skill_handled = skill.handled
        remote.missing_title = skill.missing_title
    floorplan.setup(app, hub, FloorPlan(casa_dir / "plano.json", demo_plan() if hub.mode == "demo" else None))

    port = int(os.environ.get("ATALAYA_PORT", "8099"))
    log.info(
        "Atalaya (%s) on %s, port %d%s%s; assistant %s; MCP at /mcp; shopping list at /api/shopping/siri",
        hub.mode,
        " and ".join(hosts),
        port,
        f" and HTTPS {https_port}" if tls else "",
        f"; https://{public_host} from outside (ports {public_port} and {public_http_port})" if public else "",
        (f"on ({assistant.model}, voice {assistant.voice_model}" + (", Jev first" if assistant.router else "") + ")")
        if assistant.enabled
        else "off (no OpenAI key)",
    )
    asyncio.run(serve(app, hosts, port, https_port, tls, public))


if __name__ == "__main__":
    main()
