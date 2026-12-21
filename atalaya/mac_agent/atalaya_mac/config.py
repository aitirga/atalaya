"""Where atalaya-mac keeps its key and what it was doing."""

from __future__ import annotations

import json
import os
from dataclasses import asdict, dataclass
from pathlib import Path


def data_dir() -> Path:
    return Path.home() / "Library" / "Application Support" / "atalaya-mac"


def log_file() -> Path:
    return Path.home() / "Library" / "Logs" / "atalaya-mac.log"


@dataclass
class Config:
    server: str  # Atalaya's address, as the install line had it
    token: str  # this Mac's key, given when it paired
    name: str = ""

    @classmethod
    def load(cls, path: Path | None = None) -> Config | None:
        try:
            raw = json.loads((path or data_dir() / "config.json").read_text())
        except (OSError, ValueError):
            return None
        if not isinstance(raw, dict) or not raw.get("server") or not raw.get("token"):
            return None
        return cls(str(raw["server"]).rstrip("/"), str(raw["token"]), str(raw.get("name") or ""))

    def save(self, path: Path | None = None) -> Path:
        path = path or data_dir() / "config.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        # Written closed to others from the start: it holds the key.
        with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as handle:
            json.dump(asdict(self), handle, indent=2)
        path.chmod(0o600)
        return path
