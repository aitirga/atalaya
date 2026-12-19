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


async def exchange(process, raw, notify):
    process.stdin.write(raw)
    await process.stdin.drain()
    process.stdin.close()
    while True:
        line = await process.stdout.readline()
        if not line or len(line) > 900_000:
            raise ValueError("Vision worker failed")
        if not line.startswith(b"!"):
            if await process.wait():
                raise ValueError("Vision worker failed")
            return line.decode("ascii").strip()
        stage = line[1:].strip().decode("ascii")
        if notify and re.fullmatch(r"loading|sam2|sam31|giant|large|body3d|packing|(?:mask|mesh)-[1-8]-[1-8]", stage):
            await notify(stage)


async def compute(payload, notify=None):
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
            "--progress",
            limit=900_000,
            stdin=asyncio.subprocess.PIPE,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            creationflags=subprocess.CREATE_NO_WINDOW,
        )
        try:
            return await asyncio.wait_for(exchange(process, raw, notify), 165)
        finally:
            if process.returncode is None:
                process.kill()
                await process.wait()
