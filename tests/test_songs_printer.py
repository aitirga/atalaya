"""The songbook on the house's printer (songs/printer.py), with a printer made of sockets."""

import asyncio
import socket
import threading
from types import SimpleNamespace

import pytest
from atalaya_server.songs import pdf, printer
from atalaya_server.songs.demo import demo_songs
from atalaya_server.songs.store import BOOK


@pytest.fixture
def lpd(monkeypatch):
    """A printer that takes jobs, or refuses them when `answer` says so."""
    door = socket.create_server(("127.0.0.1", 0))
    server = SimpleNamespace(jobs=[], answer=b"\0", close=door.close)
    monkeypatch.setattr(printer, "LPD", door.getsockname()[1])

    def take():
        while True:
            try:
                line, _ = door.accept()
            except OSError:
                return
            with line, line.makefile("rb") as said:
                assert said.readline() == b"\x02auto\n"
                line.sendall(server.answer)
                files = []
                while head := said.readline():
                    line.sendall(b"\0")
                    size = int(head[1:].split()[0])
                    files.append(said.read(size))
                    assert said.read(1) == b"\0"
                    line.sendall(b"\0")
                if files:
                    server.jobs.append(files)

    threading.Thread(target=take, daemon=True).start()
    yield server
    door.close()


async def finished(paper):
    async with asyncio.timeout(5):
        while paper.busy:
            await asyncio.sleep(0.01)
    return paper.job


async def test_each_copy_is_a_job(lpd, monkeypatch):
    monkeypatch.setattr(printer, "translate", lambda document, how: document * 9000 + how.encode())
    paper = printer.Printer()
    paper.address = "127.0.0.1"
    paper.start(b"%PDF-book", 12, 2, "how")
    assert paper.busy and paper.job["state"] == "making"
    job = await finished(paper)
    assert job == {"state": "sent", "copies": 2, "copy": 2, "sheets": 12, "part": 1, "error": ""}
    await asyncio.sleep(0.05)
    assert [data for _, data in lpd.jobs] == [b"%PDF-book" * 9000 + b"how"] * 2
    assert b"ldfA001atalaya\n" in lpd.jobs[0][0]


async def test_what_goes_wrong_is_told_and_not_tried_again(lpd, monkeypatch):
    monkeypatch.setattr(printer, "translate", lambda document, how: document)
    paper = printer.Printer()
    paper.address = "127.0.0.1"
    lpd.answer = b"\1"
    paper.start(b"x", 1, 3, "")
    job = await finished(paper)
    assert job["state"] == "failed" and "ocupada" in job["error"] and job["copy"] == 1 and lpd.jobs == []
    with socket.create_server(("127.0.0.1", 0)) as off:  # a door that nobody opens any more
        monkeypatch.setattr(printer, "LPD", off.getsockname()[1])
    paper.start(b"x", 1, 1, "")
    assert "responde" in (await finished(paper))["error"]


async def test_no_more_copies_once_it_is_stopped(lpd, monkeypatch):
    monkeypatch.setattr(printer, "translate", lambda document, how: document)
    paper = printer.Printer()
    paper.address = "127.0.0.1"
    paper.start(b"x", 1, 5, "")
    paper.stop()
    assert (await finished(paper))["state"] == "stopped" and lpd.jobs == []


def test_the_paper_is_turned_as_its_pages_lie():
    for layout, wide in (("two", True), ("booklet", True), ("one", False), ("four", False)):
        assert printer.is_wide(pdf.book_pdf(demo_songs(), {**BOOK, "subtitle": "", "layout": layout})) is wide
    assert "Duplex=DuplexTumble" in printer.options(wide=True, duplex=True, color=False)
    assert "Duplex=DuplexNoTumble ColorModel=RGB" in printer.options(wide=False, duplex=True, color=True)
    assert "Duplex=None ColorModel=Gray" in printer.options(wide=True, duplex=False, color=False)


def test_which_sheets():
    assert printer.sheets_of({}, 12) == (1, 12) and printer.sheets_of({"first": 3, "last": 5}, 12) == (3, 5)
    for raw in ({"first": 0}, {"last": 13}, {"first": 5, "last": 4}):
        with pytest.raises(printer.PrintError):
            printer.sheets_of(raw, 12)


def test_only_canons_own_answers_count(monkeypatch):
    monkeypatch.setattr(printer, "_ask", lambda address, message, seconds: [("10.0.0.7", b"MDL:MG6100 series;")])
    assert printer.look() == "10.0.0.7"
    monkeypatch.setattr(printer, "_ask", lambda address, message, seconds: [("10.0.0.7", b"MDL:TS5000 series;")])
    assert printer.look() is None
