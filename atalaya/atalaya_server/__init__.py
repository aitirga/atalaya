"""Atalaya: a home dashboard served next to Home Assistant."""

import re
from pathlib import Path


def _read_version() -> str:
    # The app manifest is the one place the version is written (see tools/bump_version.py).
    manifest = Path(__file__).resolve().parent.parent / "config.yaml"
    try:
        match = re.search(r'^version: "([^"]+)"$', manifest.read_text(), re.MULTILINE)
    except OSError:
        return "unknown"
    return match.group(1) if match else "unknown"


__version__ = _read_version()
