"""atalaya-pc run | pair --server URL --code CODE | status."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import platform
import sys
import urllib.error
import urllib.request
from logging.handlers import RotatingFileHandler

from . import __version__, desktop, pointer, steam, virtualhere
from .agent import UPDATING_EXIT, Agent
from .chrome import Chrome
from .config import Config, config_dir, data_dir


def _logging(to_console: bool) -> None:
    data_dir().mkdir(parents=True, exist_ok=True)
    handlers: list[logging.Handler] = [RotatingFileHandler(data_dir() / "agent.log", maxBytes=1_000_000, backupCount=2)]
    if to_console and sys.stderr is not None:  # pythonw has no console
        handlers.append(logging.StreamHandler())
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", handlers=handlers)


def pair(server: str, code: str, name: str) -> int:
    """Swap the one-time code Atalaya showed for this PC's own key, and keep it."""
    server = server.rstrip("/")
    body = json.dumps({"code": code.strip(), "name": name}).encode()
    request = urllib.request.Request(  # noqa: S310 - Atalaya's address, given by its own install line
        f"{server}/api/pc/pair", data=body, headers={"Content-Type": "application/json"}, method="POST"
    )
    try:
        with urllib.request.urlopen(request, timeout=15) as response:  # noqa: S310
            answer = json.loads(response.read())
    except urllib.error.HTTPError as error:
        print(f"Atalaya refused the code: {error.read().decode(errors='replace')}", file=sys.stderr)
        return 1
    except (urllib.error.URLError, OSError) as error:
        print(f"Could not reach Atalaya at {server}: {error}", file=sys.stderr)
        return 1
    path = Config(server, answer["token"], name).save()
    print(f"Paired with Atalaya as «{name}» (key kept in {path}).")
    return 0


def run() -> int:
    config = Config.load()
    if config is None:
        logging.error("not paired: run «atalaya-pc pair --server URL --code CODE» first")
        return 2
    try:
        api = desktop.api()
    except OSError:
        api = None
    stash_file = desktop.StashFile(data_dir() / "stash.json")
    usb = virtualhere.system(data_dir() / "virtualhere.txt")
    agent = Agent(config, Chrome(data_dir() / "chrome"), api, stash_file, pointer.api(), steam.system(), usb)
    logging.info("atalaya-pc %s starting", __version__)
    asyncio.run(agent.run())
    if agent.updating:
        logging.info("leaving to be updated")
        return UPDATING_EXIT
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="atalaya-pc", description="Lets Atalaya drive this PC on the TV.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="connect to Atalaya and follow its orders (what the scheduled task runs)")
    paired = sub.add_parser("pair", help="pair this PC with Atalaya using the code it shows")
    paired.add_argument("--server", required=True, help="Atalaya's address, e.g. http://homeassistant.local:8099")
    paired.add_argument("--code", required=True)
    paired.add_argument("--name", default=platform.node())
    sub.add_parser("status", help="say whether this PC is paired, and with which Atalaya")
    args = parser.parse_args()
    if args.command == "pair":
        sys.exit(pair(args.server, args.code, args.name))
    if args.command == "status":
        config = Config.load()
        print(f"atalaya-pc {__version__}")
        print(f"paired with {config.server} as «{config.name}»" if config else "not paired")
        print(f"config: {config_dir()}  data: {data_dir()}")
        sys.exit(0 if config else 1)
    _logging(to_console=True)
    sys.exit(run())


if __name__ == "__main__":
    main()
