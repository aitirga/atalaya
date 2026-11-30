"""Start Atalaya.

The backend is chosen from the environment:

* inside Home Assistant (``SUPERVISOR_TOKEN`` is set) it talks to Core through
  the Supervisor and only answers the ingress gateway;
* with ``HA_URL`` and ``HA_TOKEN`` it talks to that Home Assistant directly;
* otherwise, or with ``ATALAYA_DEMO=1``, it serves an invented house.
"""

from __future__ import annotations

import logging
import os
from pathlib import Path

from aiohttp import web

from .app import create_app
from .demo import DemoHub
from .ha import HAHub
from .hub import Hub, log

INGRESS_GATEWAY = "172.30.32.2"
STATIC_DIR = Path(__file__).resolve().parent.parent / "web"


def _truthy(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in {"1", "true", "yes", "on"}


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", datefmt="%H:%M:%S")
    supervisor_token = os.environ.get("SUPERVISOR_TOKEN")
    ha_url, ha_token = os.environ.get("HA_URL", "").rstrip("/"), os.environ.get("HA_TOKEN")

    hub: Hub
    trusted_ip: str | None = None
    host = os.environ.get("ATALAYA_HOST", "127.0.0.1")
    if _truthy("ATALAYA_DEMO"):
        hub = DemoHub()
    elif supervisor_token:
        hub = HAHub("ws://supervisor/core/websocket", supervisor_token, "supervisor")
        trusted_ip, host = INGRESS_GATEWAY, "0.0.0.0"  # noqa: S104 - reachable only inside the app network
    elif ha_url and ha_token:
        hub = HAHub(ha_url.replace("http", "ws", 1) + "/api/websocket", ha_token, "direct")
    else:
        log.info("No Home Assistant configured (HA_URL and HA_TOKEN): serving the demo house")
        hub = DemoHub()

    app = create_app(
        hub,
        static_dir=STATIC_DIR,
        trusted_ip=trusted_ip,
        # Ingress rewrites the Host header, and has already authenticated the user.
        require_same_origin=trusted_ip is None,
    )
    port = int(os.environ.get("ATALAYA_PORT", "8099"))
    log.info("Atalaya (%s) on http://%s:%d", hub.mode, host, port)
    web.run_app(app, host=host, port=port, print=None, access_log=None)


if __name__ == "__main__":
    main()
