"""Fixed local GPU worker. Only sealed payloads pass through the Windows agent."""

import asyncio
import json
import re
import subprocess

from .config import data_dir

_lock = asyncio.Lock()


def public_key():
    try:
        value = (data_dir() / "vision.pub").read_text(encoding="ascii").strip()
    except (OSError, UnicodeError):
        return None
    return value if re.fullmatch("[0-9a-f]{64}", value) else None


async def compute(payload):
    if not public_key() or not isinstance(payload, dict) or set(payload) != {"sender", "message"}:
        raise ValueError("Vision worker unavailable")
    raw = json.dumps(payload).encode()
    if len(raw) > 11_900_000 or _lock.locked():
        raise ValueError("Vision worker busy")
    async with _lock:
        process = await asyncio.create_subprocess_exec(
            "wsl.exe",
            "-d",
            "Ubuntu",
            "--cd",
            "~/atalaya-vision",
            "--exec",
            ".venv/bin/python",
            "worker.py",
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            stdout, _ = await asyncio.wait_for(process.communicate(raw), 105)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
        if process.returncode or not 1 <= len(stdout) <= 900_000:
            raise ValueError("Vision worker failed")
        return stdout.decode("ascii").strip()
