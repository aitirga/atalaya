"""The book on paper: the Canon PIXMA of the house (MG6100 series), found on the network and printed on from here.

It is too old for AirPrint, and no phone at home can print on it. It answers who it is to a broadcast of Canon's own
protocol (BJNP) and takes jobs through LPD, the plainest way there is of sending a file to a printer. What it
understands is made by the free driver in the image (Gutenprint, with the filters of CUPS and no CUPS running).

One book at a time. A copy is one job; if anything fails once it has begun, it is not sent again by itself: that
would spend paper twice.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
import shutil
import socket
import subprocess
import tempfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

MODEL = "MG6100"
NAME = "Canon MG6150"
PPD = Path("/app/canon.ppd")  # written when the image is built (Dockerfile)
FILTERS = Path("/usr/lib/cups/filter")
DRIVER = "rastertogutenprint.5.3"
BJNP, LPD = 8611, 515
MAX_COPIES = 20
PIECE = 32_768
PATIENCE = 30 * 60  # it takes what it can print, and waits when there is no paper
_WHO = b"BJNP" + bytes([1, 0x30, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0])
_ANYBODY = b"BJNP" + bytes([1, 0x01, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0])


class PrintError(Exception):
    """What went wrong, for whoever is printing."""


def _ask(address: str, message: bytes, seconds: float) -> list[tuple[str, bytes]]:
    found = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as line:
        line.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        line.settimeout(seconds)
        with contextlib.suppress(OSError):
            line.sendto(message, (address, BJNP))
            while True:
                data, (host, _) = line.recvfrom(1024)
                if data[:4] == b"BJNP":
                    found.append((host, data[16:]))
                    if address == host:
                        break
    return found


def is_there(address: str) -> bool:
    return any(MODEL.encode() in told for _, told in _ask(address, _WHO, 2))


def look() -> str | None:
    """The printer's address now: it may get another one any day."""
    return next((host for host, _ in _ask("255.255.255.255", _ANYBODY, 1.5) if is_there(host)), None)


def ready() -> bool:
    """Whether this server knows how to speak to it."""
    return PPD.exists() and (FILTERS / DRIVER).exists()


def cut(document: bytes, first: int, last: int) -> bytes:
    """Only those pages of a PDF."""
    tools = shutil.which("pdfseparate"), shutil.which("pdfunite")
    if not all(tools):
        raise PrintError("Faltan las herramientas de PDF")
    with tempfile.TemporaryDirectory() as folder:
        whole, made = Path(folder) / "book.pdf", Path(folder) / "part.pdf"
        whole.write_bytes(document)
        subprocess.run(  # noqa: S603
            [tools[0], "-f", str(first), "-l", str(last), whole, Path(folder) / "p%04d.pdf"], check=True, timeout=60
        )
        pages = sorted(Path(folder).glob("p0*.pdf"))
        subprocess.run([tools[1], *pages, made], check=True, timeout=60)  # noqa: S603
        return made.read_bytes()


def options(*, wide: bool, duplex: bool, color: bool) -> str:
    # A lying page is turned as a book is by its short edge; a standing one by its long edge.
    turn = ("DuplexTumble" if wide else "DuplexNoTumble") if duplex else "None"
    return f"PageSize=A4 MediaType=Plain StpQuality=Standard Duplex={turn} ColorModel={'RGB' if color else 'Gray'}"


def translate(document: bytes, how: str) -> bytes:
    """The PDF in the printer's own language."""
    env = {**os.environ, "PPD": str(PPD), "CONTENT_TYPE": "application/pdf"}
    who = ["1", "atalaya", "Kantutegia", "1", how]
    with tempfile.TemporaryDirectory() as folder:
        env["TMPDIR"] = folder
        book, turned, made = (Path(folder) / name for name in ("book.pdf", "turned.pdf", "job"))
        book.write_bytes(document)
        with turned.open("wb") as out, (Path(folder) / "log").open("wb") as said:
            first = subprocess.run(  # noqa: S603
                [FILTERS / "pdftopdf", *who, book], stdout=out, stderr=said, env=env, timeout=120
            )
        # A page drawn is 35 MB, or 100 in colour: from one to the other, and never all of them on the disk.
        with made.open("wb") as out, (Path(folder) / "log").open("ab") as said:
            drawn = subprocess.Popen(  # noqa: S603
                [FILTERS / "gstoraster", *who, turned], stdout=subprocess.PIPE, stderr=said, env=env
            )
            try:
                last = subprocess.run(  # noqa: S603
                    [FILTERS / DRIVER, *who], stdin=drawn.stdout, stdout=out, stderr=said, env=env, timeout=1200
                )
            finally:
                if drawn.stdout:
                    drawn.stdout.close()
                try:
                    drawn.wait(20)
                except subprocess.TimeoutExpired:
                    drawn.kill()
                    drawn.wait()
        if first.returncode or drawn.returncode or last.returncode or not made.stat().st_size:
            told = (Path(folder) / "log").read_text("utf-8", "replace")
            log.warning("the pages could not be made: %s", [x for x in told.splitlines() if "ERROR" in x][-5:])
            raise PrintError("No se pudieron preparar las páginas para la impresora")
        return made.read_bytes()


def send(address: str, data: bytes, told: Callable[[int], None]) -> None:
    """One job through LPD; `told` hears how much of it the printer has taken."""
    try:
        line = socket.create_connection((address, LPD), 15)
    except OSError as error:
        raise PrintError("La impresora no responde. ¿Está encendida?") from error
    with line:
        line.settimeout(60)

        def step(message: bytes) -> None:
            line.sendall(message)
            if line.recv(1) != b"\0":
                raise PrintError("La impresora está ocupada o no acepta el trabajo")

        try:
            step(b"\x02auto\n")
            order = b"Hatalaya\nPatalaya\nJKantutegia\nldfA001atalaya\nUdfA001atalaya\nNKantutegia\n"
            step(b"\x02%d cfA001atalaya\n" % len(order))
            step(order + b"\0")
            step(b"\x03%d dfA001atalaya\n" % len(data))
            line.settimeout(PATIENCE)
            for at in range(0, len(data), PIECE):
                line.sendall(data[at : at + PIECE])
                told(min(len(data), at + PIECE))
            step(b"\0")
        except OSError as error:
            raise PrintError(
                "Se cortó la conexión con la impresora. Mira qué hojas han salido antes de repetir."
            ) from error


class Printer:
    """The one of the house, and what is being printed on it."""

    def __init__(self) -> None:
        self.address: str | None = None
        self.job: dict[str, Any] | None = None  # { state, copies, copy, sheets, part, error }
        self._work: asyncio.Task[None] | None = None
        self._stop = False

    @property
    def busy(self) -> bool:
        return self._work is not None and not self._work.done()

    async def find(self) -> bool:
        if not ready():
            return False
        if self.busy:
            return True
        if not (self.address and await asyncio.to_thread(is_there, self.address)):
            self.address = await asyncio.to_thread(look)
        return self.address is not None

    def describe(self) -> dict[str, Any]:
        return {"name": NAME, "job": self.job, "busy": self.busy}

    def start(self, document: bytes, sheets: int, copies: int, how: str) -> None:
        self._stop = False
        self.job = {"state": "making", "copies": copies, "copy": 1, "sheets": sheets, "part": 0, "error": ""}
        self._work = asyncio.create_task(self._run(self.job, document, copies, how))

    async def _run(self, job: dict[str, Any], document: bytes, copies: int, how: str) -> None:
        try:
            data = await asyncio.to_thread(translate, document, how)
            for copy in range(1, copies + 1):
                if self._stop:
                    job["state"] = "stopped"
                    return
                job.update(state="sending", copy=copy, part=0)

                def told(taken: int) -> None:
                    job["part"] = round(taken / len(data), 3)

                await asyncio.to_thread(send, self.address or "", data, told)
            job.update(state="sent", part=1)
        except PrintError as error:
            job.update(state="failed", error=str(error))
        except (OSError, subprocess.SubprocessError):
            log.exception("the book could not be printed")
            job.update(state="failed", error="No se pudo imprimir")

    def stop(self) -> None:
        """What the printer has been given it prints; what comes after is not sent."""
        self._stop = True

    async def close(self) -> None:
        self.stop()
        if self.busy and self._work:
            self._work.cancel()
            await asyncio.gather(self._work, return_exceptions=True)


def sheets_of(raw: Any, sheets: int) -> tuple[int, int]:
    """{first, last}: which sheets of paper; all of them if nothing is said."""
    first, last = (raw.get(name) for name in ("first", "last"))
    first = first if type(first) is int else 1
    last = last if type(last) is int else sheets
    if not 1 <= first <= last <= sheets:
        raise PrintError(f"Elige hojas entre la 1 y la {sheets}")
    return first, last


def is_wide(document: bytes) -> bool:
    """Whether its pages lie."""
    box = re.search(rb"/MediaBox \[0 0 ([\d.]+) ([\d.]+)\]", document)
    return bool(box) and float(box[1]) > float(box[2])
