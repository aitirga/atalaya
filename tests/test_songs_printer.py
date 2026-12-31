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
    """A printer that takes jobs, or refuses them when `answer` says so, and also as many times as `slow` after each."""
    door = socket.create_server(("127.0.0.1", 0))
    server = SimpleNamespace(jobs=[], answer=b"\0", slow=0, busy=0, close=door.close)
    monkeypatch.setattr(printer, "LPD", door.getsockname()[1])

    def take():
        while True:
            try:
                line, _ = door.accept()
            except OSError:
                return
            with line, line.makefile("rb") as said:
                assert said.readline() == b"\x02auto\n"
                line.sendall(b"\1" if server.busy else server.answer)
                server.busy = max(0, server.busy - 1)
                files = []
                while head := said.readline():
                    line.sendall(b"\0")
                    size = int(head[1:].split()[0])
                    files.append(said.read(size))
                    assert said.read(1) == b"\0"
                    line.sendall(b"\0")
                if files:
                    server.jobs.append(files)
                    server.busy = server.slow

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


async def test_the_next_copy_waits_for_the_one_before(lpd, monkeypatch):
    monkeypatch.setattr(printer, "translate", lambda document, how: document)
    monkeypatch.setattr(printer, "AGAIN", 0.02)
    lpd.slow, seen = 3, set()
    paper = printer.Printer()
    paper.address = "127.0.0.1"
    paper.start(b"x" * 90_000, 1, 3, "")
    async with asyncio.timeout(5):
        while paper.busy:
            seen.add(paper.job["state"])
            await asyncio.sleep(0.002)
        while len(lpd.jobs) < 3:  # it notes the last one once it is all sent
            await asyncio.sleep(0.002)
    assert paper.job["state"] == "sent" and len(lpd.jobs) == 3 and "waiting" in seen
    monkeypatch.setattr(printer, "BUSY", 0.05)
    lpd.slow = 1000
    paper.start(b"x", 1, 2, "")
    lpd.busy = 0
    job = await finished(paper)
    assert job["state"] == "failed" and "ocupada" in job["error"] and job["copy"] == 2, "it does not wait for ever"


async def test_stopping_does_not_wait_for_a_busy_printer(lpd, monkeypatch):
    monkeypatch.setattr(printer, "translate", lambda document, how: document)
    monkeypatch.setattr(printer, "AGAIN", 60)
    lpd.slow = 1000
    paper = printer.Printer()
    paper.address = "127.0.0.1"
    paper.start(b"x", 1, 2, "")
    async with asyncio.timeout(5):
        while paper.job["state"] != "waiting":
            await asyncio.sleep(0.002)
    paper.stop()
    assert (await finished(paper))["state"] == "stopped" and len(lpd.jobs) == 1


async def test_a_job_left_half_way_is_not_sent_again(monkeypatch):
    """It takes some of it and nothing more: with no paper it is waited for, but not once it is told to stop."""
    monkeypatch.setattr(printer, "translate", lambda document, how: document)
    monkeypatch.setattr(printer, "STILL", 0.1)
    asked = []

    def take(door):
        line, _ = door.accept()
        with line:
            for _ in range(4):
                asked.append(line.recv(4096))
                line.sendall(b"\0")
            stuck.wait(5)

    stuck = threading.Event()
    with socket.create_server(("127.0.0.1", 0)) as door:
        monkeypatch.setattr(printer, "LPD", door.getsockname()[1])
        threading.Thread(target=take, args=(door,), daemon=True).start()
        paper = printer.Printer()
        paper.address = "127.0.0.1"
        paper.start(b"x" * 30_000_000, 1, 2, "")
        await asyncio.sleep(0.3)
        assert paper.busy and paper.job["state"] == "sending" and 0 < paper.job["part"] < 1
        paper.stop()
        assert (await finished(paper))["state"] == "stopped" and len(asked) == 4
        stuck.set()
