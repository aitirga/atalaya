"""atalaya-mac run | pair --server URL --code CODE | enhanced [--tag TAG] | status."""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import platform
import subprocess
import sys
import urllib.error
import urllib.request
from logging.handlers import RotatingFileHandler

from . import __version__
from .agent import UPDATING_EXIT, Agent
from .config import Config, data_dir, log_file
from .enhanced import Enhanced
from .moonlight import EnhancedSystem, MacSystem, Player
from .video import MacChrome, Video


def computer_name() -> str:
    """The Mac's name as its owner gave it, or the network's."""
    try:
        said = subprocess.run(  # noqa: S603 - fixed arguments
            ["/usr/sbin/scutil", "--get", "ComputerName"], capture_output=True, text=True, timeout=5, check=False
        ).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        said = ""
    return said or platform.node()


def pair(server: str, code: str, name: str) -> int:
    """Swap the one-time code Atalaya showed for this Mac's own key, and keep it."""
    server = server.rstrip("/")
    body = json.dumps({"code": code.strip(), "name": name}).encode()
    request = urllib.request.Request(  # noqa: S310 - Atalaya's address, given by its own install line
        f"{server}/api/mac/pair", data=body, headers={"Content-Type": "application/json"}, method="POST"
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
    log_file().parent.mkdir(parents=True, exist_ok=True)
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        handlers=[RotatingFileHandler(log_file(), maxBytes=1_000_000, backupCount=2)],
    )
    config = Config.load()
    if config is None:
        logging.error("not paired: run «atalaya-mac pair --server URL --code CODE» first")
        return 2
    player = Player([MacSystem(), EnhancedSystem()], data_dir() / "moonlight.json")
    video = Video(MacChrome(data_dir() / "chrome"), player.busy)
    agent = Agent(config, player, Enhanced(player, data_dir()), video)
    logging.info("atalaya-mac %s starting", __version__)
    asyncio.run(agent.run())
    return UPDATING_EXIT if agent.updating else 0


def build_enhanced(tag: str | None) -> int:
    """Build Moonlight Enhanced with the options Atalaya opens it with, and put it in place."""
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    player = Player([MacSystem(), EnhancedSystem()], data_dir() / "moonlight.json")
    enhanced = Enhanced(player, data_dir())
    asyncio.run(enhanced.update(tag))
    if enhanced.kept["problem"]:
        print(f"It could not be built: see {enhanced.work / 'build.log'}", file=sys.stderr)
        return 1
    print(f"Moonlight Enhanced here: {enhanced.version() or 'none that Atalaya can open'}")
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(prog="atalaya-mac", description="Lets Atalaya open a PC's game on this Mac.")
    sub = parser.add_subparsers(dest="command")
    sub.add_parser("run", help="connect to Atalaya and follow its orders (what the LaunchAgent runs)")
    paired = sub.add_parser("pair", help="pair this Mac with Atalaya using the code it shows")
    paired.add_argument("--server", required=True, help="Atalaya's address, e.g. http://homeassistant.local:8099")
    paired.add_argument("--code", required=True)
    paired.add_argument("--name", default=None)
    built = sub.add_parser("enhanced", help="build Moonlight Enhanced here, or bring it up to date")
    built.add_argument("--tag", default=None, help="a release of its repository, e.g. v2026.1214.74432")
    sub.add_parser("status", help="say whether this Mac is paired, and with which Atalaya")
    args = parser.parse_args()
    if args.command == "pair":
        sys.exit(pair(args.server, args.code, args.name or computer_name()))
    if args.command == "enhanced":
        sys.exit(build_enhanced(args.tag))
    if args.command == "status":
        config = Config.load()
        print(f"atalaya-mac {__version__}")
        print(f"paired with {config.server} as «{config.name}»" if config else "not paired")
        sys.exit(0 if config else 1)
    sys.exit(run())


if __name__ == "__main__":
    main()
