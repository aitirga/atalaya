"""mpv: the experimental player for YouTube and Twitch, with a neural upscaler (see player.py for its install).

It is started with its JSON IPC on a named pipe of this user's (\\\\.\\pipe\\atalaya-mpv; a Unix socket
elsewhere, for the tests), which is how it is driven: each command is one connection that sends one
line {"command": [...], "request_id": n} and reads lines until the answer with that id (mpv also
sends events on it, which are skipped). Commands are blocking file I/O, run in a thread.

Like Chrome's, the state it reports never says how long a video is or how much is left (only
whether it is live), and mpv is started without its on-screen controller or messages, so neither
does the screen.
"""

from __future__ import annotations

import asyncio
import contextlib
import itertools
import json
import logging
import os
import subprocess
import sys
from pathlib import Path
from typing import Any

log = logging.getLogger("atalaya-pc")

PIPE = r"\\.\pipe\atalaya-mpv"
CALL_SECONDS = 5.0
START_SECONDS = 30.0  # mpv answers on its pipe at once; the video takes longer (yt-dlp, the upscaler's engine)
MAX_JUMP = 3600
QUIT_SECONDS = 3.0  # how long mpv has to close when asked before it is ended
RATES = (1.0, 1.25, 1.5, 2.0, 4.0)


class MpvError(Exception):
    pass


def is_channel(url: str) -> bool:
    """A Twitch channel's page (its live stream), not one of its videos."""
    from urllib.parse import urlsplit  # noqa: PLC0415

    parts = urlsplit(url)
    path = [part for part in parts.path.split("/") if part]
    host = (parts.hostname or "").removeprefix("www.").removeprefix("m.")
    return host == "twitch.tv" and len(path) == 1


# The longest line mpv may answer with (a property's value); a longer one is a broken answer.
LINE_LIMIT = 4 * 1024 * 1024


async def _connect(path: str) -> tuple[asyncio.StreamReader, Any]:
    """mpv's IPC as a stream: its named pipe on Windows, its Unix socket elsewhere.

    Both are asynchronous, so a call that takes too long is cancelled whole. A blocking read in a
    thread (what this was) stayed stuck while mpv did not answer (busy opening a video), one more
    thread with every question, taken from the pool the rest of the agent runs on too.
    """
    if sys.platform == "win32":
        loop = asyncio.get_running_loop()
        reader = asyncio.StreamReader(limit=LINE_LIMIT)
        protocol = asyncio.StreamReaderProtocol(reader)
        transport, _ = await loop.create_pipe_connection(lambda: protocol, path)  # type: ignore[attr-defined]
        return reader, transport
    reader, writer = await asyncio.open_unix_connection(path, limit=LINE_LIMIT)
    return reader, writer


async def _ask(path: str, line: bytes, request: int) -> dict[str, Any]:
    """Send one command and wait for its answer (mpv also sends events on the same pipe)."""
    reader, writer = await _connect(path)
    try:
        writer.write(line)
        while True:
            raw = await reader.readline()
            if not raw:
                raise MpvError("mpv closed its pipe")
            answer = _answer(raw.strip(), request)
            if answer is not None:
                return answer
    finally:
        writer.close()


def _answer(raw: bytes, request: int) -> dict[str, Any] | None:
    try:
        message = json.loads(raw)
    except ValueError:
        return None
    return message if isinstance(message, dict) and message.get("request_id") == request else None


class Mpv:
    """One mpv at a time, started at full screen on a link and driven through its IPC."""

    def __init__(self, ipc: str | None = None) -> None:
        self.ipc = ipc or (PIPE if sys.platform == "win32" else str(Path.home() / ".atalaya-mpv.sock"))
        self.url: str | None = None  # what it was asked to play
        self.process: subprocess.Popen[bytes] | None = None
        self._ids = itertools.count(1)

    # --- talking to it ---------------------------------------------------------------------------

    async def call(self, *command: Any, seconds: float = CALL_SECONDS) -> Any:
        request = next(self._ids)
        line = json.dumps({"command": list(command), "request_id": request}).encode() + b"\n"
        try:
            answer = await asyncio.wait_for(_ask(self.ipc, line, request), seconds)
        except (OSError, TimeoutError, ValueError) as error:  # ValueError: a line over LINE_LIMIT
            raise MpvError(f"mpv is not answering: {error or 'it took too long'}") from error
        if answer.get("error") not in (None, "success"):
            raise MpvError(f"mpv: {answer['error']}")
        return answer.get("data")

    async def get(self, name: str) -> Any:
        """A property, None when mpv has none now (no video yet, a live stream's length)."""
        try:
            return await self.call("get_property", name)
        except MpvError:
            return None

    async def running(self) -> bool:
        if self.process is not None and self.process.poll() is not None:
            self.process = None
        try:
            await self.call("get_property", "pid", seconds=1.5)
            return True
        except MpvError:
            return False

    # --- starting and stopping -------------------------------------------------------------------

    def start(self, exe: Path, args: list[str], url: str) -> None:
        """Start mpv on `url` with `args` (the upscaler's), at full screen, with nothing drawn over the video."""
        command = [
            str(exe),
            f"--input-ipc-server={self.ipc}",
            "--fs",
            "--force-window=immediate",
            "--keep-open=yes",  # a video that ends stays on its last frame: nothing else starts
            "--osc=no",  # no on-screen controller: nothing on screen says how long the video is
            "--osd-level=0",
            "--cursor-autohide=always",  # never a pointer over the video, moved or not (pointer.py puts it away too)
            "--no-terminal",
            "--idle=no",
            *args,
            "--",
            url,
        ]
        flags = 0
        if sys.platform == "win32":
            flags = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        self.process = subprocess.Popen(  # noqa: S603 - mpv, with fixed arguments and a checked link
            command, creationflags=flags, close_fds=True, cwd=str(exe.parent), env={**os.environ}
        )
        self.url = url
        log.info("mpv started on %s", url)

    async def wait_ready(self) -> bool:
        loop = asyncio.get_running_loop()
        end = loop.time() + START_SECONDS
        while loop.time() < end:
            if self.process is not None and self.process.poll() is not None:
                return False
            if await self.running():
                return True
            await asyncio.sleep(0.5)
        return False

    async def quit(self) -> bool:
        """Close it, and make sure it goes: an mpv busy upscaling may not answer on its pipe in time
        (that left it playing behind Chrome, both heard at once), so the one started here is ended then."""
        process = self.process
        alive = process is not None and process.poll() is None
        if not await self.running() and not alive:
            self.url = None
            return False
        with contextlib.suppress(MpvError):
            await self.call("quit", seconds=QUIT_SECONDS)
        if process is not None:
            for _ in range(int(QUIT_SECONDS / 0.25)):
                if process.poll() is not None:
                    break
                await asyncio.sleep(0.25)
            else:
                log.warning("mpv did not close when asked: ended")
                with contextlib.suppress(OSError):
                    process.kill()
            self.process = None
        self.url = None
        return True

    # --- what it shows and the remote ------------------------------------------------------------

    async def state(self) -> dict[str, Any] | None:
        """Like Chrome's page: its title and address, and the video's state (never its length); None when closed."""
        if not await self.running():
            return None
        height = await self.get("video-params/h")
        duration = await self.get("duration")
        video = None
        if height is not None:
            video = {
                "paused": bool(await self.get("pause")),
                "muted": bool(await self.get("mute")),
                "volume": await self.get("volume"),
                "time": await self.get("time-pos") or 0,
                # A live stream has no length (or a moving window of one): a Twitch channel is always live.
                "live": not isinstance(duration, int | float) or duration <= 0 or is_channel(self.url or ""),
                "rate": await self.get("speed") or 1.0,
                "ended": bool(await self.get("eof-reached")),
                "height": height,
                "screen": await self.get("display-height"),
                "ad": False,
            }
        return {
            "title": str(await self.get("media-title") or "")[:200],
            "url": self.url or "",
            "video": video,
            "shield": False,
            "blocked": None,
            "player": "mpv",
        }

    async def media(self, action: str) -> dict[str, Any] | None:
        if action == "play_pause":
            await self.call("cycle", "pause")
        elif action == "play":
            await self.call("set_property", "pause", False)
        elif action == "pause":
            await self.call("set_property", "pause", True)
        elif action == "full_volume":
            await self.call("set_property", "volume", 100)
        elif action == "mute":
            await self.call("cycle", "mute")
        elif action in ("back10", "fwd10"):
            return await self.seek(-10 if action == "back10" else 10)
        elif action == "live":
            with contextlib.suppress(MpvError):
                await self.call("seek", 100, "absolute-percent")
            await self.call("set_property", "pause", False)
        elif action == "fullscreen":
            await self.call("cycle", "fullscreen")
        elif action != "state":
            raise ValueError(f"unknown media action {action!r}")
        page = await self.state()
        return page["video"] if page else None

    async def seek(self, seconds: int) -> dict[str, Any] | None:
        if isinstance(seconds, bool) or not isinstance(seconds, int) or not -MAX_JUMP <= seconds <= MAX_JUMP:
            raise ValueError("a jump is a whole number of seconds, at most an hour either way")
        await self.call("seek", seconds, "relative+exact")
        page = await self.state()
        return page["video"] if page else None

    async def resume(self, seconds: float) -> None:
        await self.call("seek", round(float(seconds), 1), "absolute")

    async def speed(self, rate: float) -> dict[str, Any] | None:
        if isinstance(rate, bool) or rate not in RATES:
            raise ValueError(f"the speed is one of {RATES}")
        await self.call("set_property", "speed", rate)
        page = await self.state()
        return page["video"] if page else None
