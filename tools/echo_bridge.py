"""Run a Sendspin player on the computer connected to the Echo Studio by Bluetooth."""

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit


def output_index(devices, name):
    matches = [
        index
        for index, device in enumerate(devices)
        if device["max_output_channels"] >= 2 and device["name"].casefold() == name.casefold()
    ]
    if len(matches) != 1:
        raise ValueError(f"No hay una salida estéreo única «{name}». Comprueba Bluetooth y ejecuta just echo-outputs.")
    return matches[0]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("device")
    parser.add_argument("--delay", type=int, default=0)
    args = parser.parse_args()
    import sounddevice
    from sendspin.cli import main as sendspin

    try:
        index = output_index(sounddevice.query_devices(), args.device)
    except ValueError as error:
        parser.error(str(error))
    host = urlsplit(os.getenv("HA_URL", "")).hostname
    url = os.getenv("SENDSPIN_URL") or (f"ws://{host}:8927/sendspin" if host else "")
    if not url:
        parser.error("Define SENDSPIN_URL o HA_URL.")
    sys.argv = [
        "sendspin",
        "daemon",
        "--url",
        url,
        "--name",
        "Atalaya Echo Studio",
        "--audio-device",
        str(index),
        "--output-delay-ms",
        str(args.delay),
        "--settings-dir",
        str(Path.home() / ".config" / "atalaya-echo"),
        "--hardware-volume",
        "false",
    ]
    return sendspin()


if __name__ == "__main__":
    raise SystemExit(main())
