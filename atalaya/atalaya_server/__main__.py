"""Start Atalaya.

The backend is chosen from the environment:

* inside Home Assistant (``SUPERVISOR_TOKEN`` is set) it talks to Core through
  the Supervisor and serves the home network and the tailnet on port 8099;
* with ``HA_URL`` and ``HA_TOKEN`` it talks to that Home Assistant directly;
* otherwise, or with ``ATALAYA_DEMO=1``, it serves an invented house.

``ATALAYA_PEOPLE_DEVICES`` ties devices to people outside Home Assistant, as
``person=device`` pairs separated by commas (see viewer.py).

Outside Home Assistant it listens on this computer only, unless ATALAYA_HOST
says otherwise.
"""

from __future__ import annotations

import json
import logging
import os
import socket
from pathlib import Path
from typing import Any

from aiohttp import web

from .app import create_app
from .demo import DemoHub
from .ha import HAHub
from .hub import Hub, log
from .viewer import read_people_devices

STATIC_DIR = Path(__file__).resolve().parent.parent / "web"
APP_OPTIONS = Path("/data/options.json")
UNPRIVILEGED = 65534  # nobody
SUPERVISOR_ADDRESS = "172.30.32.2"  # fixed on every installation
LANGUAGES = {"es", "en"}


def _truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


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


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    supervisor_token = os.environ.get("SUPERVISOR_TOKEN")
    ha_url, ha_token = os.environ.get("HA_URL", "").rstrip("/"), os.environ.get("HA_TOKEN")
    options = read_options() if supervisor_token else {}
    drop_privileges()

    hub: Hub
    hosts: list[str] = [os.environ.get("ATALAYA_HOST", "127.0.0.1")]
    if _truthy("ATALAYA_DEMO"):
        hub = DemoHub()
    elif supervisor_token:
        hub = HAHub(f"ws://{supervisor_host()}/core/websocket", supervisor_token, "supervisor")
        hosts = every_interface()  # the home network and the tailnet, on purpose
    elif ha_url and ha_token:
        hub = HAHub(ha_url.replace("http", "ws", 1) + "/api/websocket", ha_token, "direct")
    else:
        log.info("No Home Assistant configured (HA_URL and HA_TOKEN): serving the demo house")
        hub = DemoHub()

    people_devices = [entry.strip() for entry in os.environ.get("ATALAYA_PEOPLE_DEVICES", "").split(",")]
    hub.people_devices = read_people_devices(people_devices + (options.get("people_devices") or []))

    language = str(options.get("language") or os.environ.get("ATALAYA_LANGUAGE") or "auto")
    room_groups = [str(entry) for entry in options.get("room_groups") or []]
    room_groups += [entry for entry in os.environ.get("ATALAYA_ROOM_GROUPS", "").split(";") if entry.strip()]
    if not room_groups and hub.mode == "demo":
        room_groups = ["Salón + Cocina"]  # the demo shows what a wide block looks like
    extra_hosts = [str(name) for name in options.get("allowed_hosts") or []]
    extra_hosts += [name.strip() for name in os.environ.get("ATALAYA_ALLOWED_HOSTS", "").split(",") if name.strip()]
    app = create_app(
        hub,
        static_dir=STATIC_DIR,
        extra_hosts=extra_hosts,
        language=language if language in LANGUAGES else None,
        room_groups=room_groups,
    )
    port = int(os.environ.get("ATALAYA_PORT", "8099"))
    log.info("Atalaya (%s) on %s, port %d", hub.mode, " and ".join(hosts), port)
    web.run_app(app, host=hosts, port=port, print=None, access_log=None)


if __name__ == "__main__":
    main()
