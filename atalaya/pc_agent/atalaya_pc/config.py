"""Where atalaya-pc keeps things: its key in %APPDATA%, its log, stash and Chrome profile in %LOCALAPPDATA%."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


def config_dir() -> Path:
    return Path(os.environ.get("APPDATA") or Path.home() / ".config") / "atalaya-pc"


def data_dir() -> Path:
    return Path(os.environ.get("LOCALAPPDATA") or Path.home() / ".local" / "share") / "atalaya-pc"


@dataclass
class Config:
    server: str  # Atalaya's address, as the install line had it: http://homeassistant.local:8099
    token: str  # this PC's key, given when it paired
    name: str = ""

    @classmethod
    def load(cls, path: Path | None = None) -> Config | None:
        try:
            raw = json.loads((path or config_dir() / "config.json").read_text())
        except (OSError, ValueError):
            return None
        if not raw.get("server") or not raw.get("token"):
            return None
        return cls(str(raw["server"]).rstrip("/"), str(raw["token"]), str(raw.get("name") or ""))

    def save(self, path: Path | None = None) -> Path:
        path = path or config_dir() / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(asdict(self), indent=2))
        return path
