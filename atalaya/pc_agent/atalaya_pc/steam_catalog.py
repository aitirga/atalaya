"""Read the Steam client's local product metadata. Steam itself checks entitlement at install."""

from __future__ import annotations

import contextlib
import struct
from pathlib import Path
from typing import Any

_BAD = (OSError, ValueError, IndexError, KeyError, struct.error)
_PACKAGE = 0x06565528
_SHARD = 0x0756442A


class _Keys:
    """Binary KeyValues. Package keys are strings, app keys index a per-shard dictionary."""

    def __init__(self, data: bytes, keys: list[bytes] | None = None):
        self.data = data
        self.keys = keys
        self.pos = 0

    def number(self) -> int:
        value = struct.unpack_from("<I", self.data, self.pos)[0]
        self.pos += 4
        return value

    def string(self) -> bytes:
        end = self.data.index(0, self.pos)
        word = self.data[self.pos : end]
        self.pos = end + 1
        return word

    def read(self, depth: int = 0) -> dict[bytes, Any]:
        if depth > 48:
            raise ValueError("Steam metadata nesting")
        result = {}
        while True:
            kind = self.data[self.pos]
            self.pos += 1
            if kind == 8:
                return result
            name = self.string() if self.keys is None else self.keys[self.number()]
            if kind == 0:
                value: Any = self.read(depth + 1)
            elif kind == 1:
                value = self.string()
            elif kind in (2, 3, 4, 6):
                value = self.number()
            elif kind in (7, 10):
                self.pos += 8
                value = None
            else:
                raise ValueError("Steam metadata type")
            result[name.lower()] = value


def _packages(data: bytes) -> set[int]:
    reader = _Keys(data)
    if reader.number() != _PACKAGE:
        return set()
    reader.pos = 8
    apps = set()
    while (package := reader.number()) != 0xFFFFFFFF:
        reader.pos += 32
        node = reader.read().get(str(package).encode())
        # Package zero contains tools distributed to everyone, not personal purchases.
        if package and isinstance(node, dict) and not node.get(b"status"):
            ids = node.get(b"appids")
            if isinstance(ids, dict):
                apps.update(i for i in ids.values() if isinstance(i, int) and 0 < i < 2**31)
    return apps


def _shard(data: bytes, apps: set[int], games: dict[int, str]) -> None:
    magic, _, _, _, count, table, _, strings, size = struct.unpack_from("<9I", data)
    start = 44 + table
    body = start + strings
    if magic != _SHARD or table != count * 80 or body + size > len(data):
        return
    keys = data[start:body].split(b"\0")
    for pos in range(44, start, 80):
        appid, offset, length = struct.unpack_from("<III", data, pos)
        if appid not in apps or offset + length > size:
            continue
        with contextlib.suppress(*_BAD, AttributeError):
            # Each record starts with a 20-byte digest.
            reader = _Keys(data[body + offset + 20 : body + offset + length], keys)
            common = reader.read()[b"appinfo"].get(b"common", {})
            if common.get(b"type", b"").lower() != b"game":
                continue
            if b"windows" not in common.get(b"oslist", b"windows").lower().split(b","):
                continue
            if common.get(b"releasestate", b"released").lower() != b"released":
                continue
            name = common.get(b"name", b"").decode().strip()
            if name:
                games[appid] = name


def catalog(root: Path) -> dict[int, str]:
    cache = root / "appcache"
    games: dict[int, str] = {}
    with contextlib.suppress(*_BAD):
        apps = _packages((cache / "packageinfo.vdf").read_bytes())
        if apps:
            for shard in (cache / "appinfo").glob("appinfo_*.vdf"):
                with contextlib.suppress(*_BAD):
                    _shard(shard.read_bytes(), apps, games)
    return games
