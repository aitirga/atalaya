"""«Cancionero»: song sheets turned into digital songs, put together in a book to print or to follow on a phone.

A photo of a sheet is read by the assistant's main model (reader.py): the words, and the chords written over
them. Whoever is at home checks and moves the chords in the page's editor, chooses the songs of the book, and
gets it as a PDF (pdf.py), the words alone or with the chords. A link with its QR lets anybody read the book on
their own device for a day: a page of its own (/cancionero) that hands in the token of the link and is given
the songs' words and chords, and nothing else of the house. While the link is open somebody of the house can
lead (live.py): the song they pick opens on every one of those devices and on the TV (/cancionero#tv). A song
that nobody has here is looked for outside when they ask for it (finder.py), and one that has no chords is given
only chords from an attributed sheet (sources.py). The chords a
song already has are put beside those too, and what theirs says is offered, never done (beside.py). Each song has a
recording to hear how it goes (audio.py).
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import secrets
import shutil
import subprocess
import tempfile
import unicodedata
from collections.abc import Awaitable, Callable
from contextlib import nullcontext, suppress
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from typing import Any

import segno
from aiohttp import web

from .. import ai
from ..access import ACCESS
from ..agents import accounts
from ..agents.clients import AgentError
from ..assistant_routes import TOOLBOX, _same_origin, _viewer
from ..hub import HubError, log
from ..pc import PCS, PcError
from ..reminders import person_phones
from ..viewer import normalize_address
from . import agent, arrangement, art, audio, batches, catalog, finder, pages, pdf, printer, reader, sources
from .beside import Beside, compare
from .live import GONE_SECONDS, LOOK_SECONDS, MAX_WAITING, WAIT_SECONDS, Live
from .music import clean_song, from_text, sounds, words
from .store import MAX_SONGS, Songs, Stale, first_words, plain

BASE = "/api/songs"
PRIVATE = {"Cache-Control": "private, no-store"}
MAX_JSON = 400_000
MAX_OFFERS = 80  # songs found outside, kept until somebody takes one
WAITING = "Leyendo la foto…"
CALM_SECONDS = 5.0  # after a change, before looking for the chords and the recording of the songs that need them
PAUSE_SECONDS = 4.0  # between a song and the next one, for those who give the chords
HEAR_SECONDS = 25.0  # and for YouTube
REST_SECONDS = 1800.0  # when they do not answer
AGENT_SECONDS = 20.0  # between two songs the agent looks for
DRAW_SECONDS = 90.0  # and between two pictures
DRAWN_A_DAY = 5  # without anybody asking
MOST_PAGES = 4  # of the chord sites, opened for one song
SCREEN = "/cancionero#tv"
SCREEN_SECONDS = 50.0  # how often the TV's picture is kept from going off
DAYS = ("astelehena", "asteartea", "asteazkena", "osteguna", "ostirala", "larunbata", "igandea")
MONTHS = (
    *("urtarrilak", "otsailak", "martxoak", "apirilak", "maiatzak", "ekainak"),
    *("uztailak", "abuztuak", "irailak", "urriak", "azaroak", "abenduak"),
)


def until(end: float, zone: Any) -> str:
    moment = datetime.fromtimestamp(end, zone)
    return f"{DAYS[moment.weekday()].capitalize()}, {MONTHS[moment.month - 1]} {moment.day}, {moment:%H:%M} arte"


def page_picture(document: bytes, page: int) -> bytes:
    """One page of the PDF as a PNG, for the preview: the same paper on every device."""
    tool = shutil.which("pdftoppm")
    if not tool:
        raise ValueError("pdftoppm is not installed")
    with tempfile.TemporaryDirectory() as folder:
        source = Path(folder) / "book.pdf"
        source.write_bytes(document)
        command = [
            tool,
            "-png",
            "-r",
            "80",
            "-f",
            str(page),
            "-l",
            str(page),
            "-singlefile",
            source,
            Path(folder) / "p",
        ]
        try:
            subprocess.run(command, capture_output=True, check=True, timeout=30)  # noqa: S603
            return (Path(folder) / "p.png").read_bytes()
        except (subprocess.SubprocessError, OSError) as error:
            raise ValueError("no such page") from error


def count_pages(document: bytes) -> int:
    return len(re.findall(rb"/Type\s*/Page\b", document))


def which(song: dict[str, Any], found: list[dict[str, Any]], beside: list[dict[str, Any]]) -> int | None:
    """Which of the songs found on its sheet is this one, read again: by its title or by where it was."""

    def plain(title: str) -> str:
        letters = unicodedata.normalize("NFD", title.casefold())
        return "".join(letter for letter in letters if letter.isalnum())

    titles = [plain(one["song"]["title"]) for one in found]
    if (mine := plain(song["title"])) in titles:
        return titles.index(mine)
    if len(found) == 1 and not beside:
        return 0
    place = song.get("place")
    taken = {plain(one["title"]) for one in beside}
    return place if isinstance(place, int) and place < len(found) and titles[place] not in taken else None


async def _raw(request: web.Request, limit: int) -> bytes:
    data = bytearray()
    async for chunk in request.content.iter_chunked(65536):
        data.extend(chunk)
        if len(data) > limit:
            raise web.HTTPRequestEntityTooLarge(max_size=limit, actual_size=len(data))
    return bytes(data)


async def _object(request: web.Request, limit: int = MAX_JSON) -> dict[str, Any]:
    try:
        body = json.loads(await _raw(request, limit))
    except ValueError:
        body = None
    if not isinstance(body, dict):
        raise web.HTTPBadRequest(text="Petición no válida")
    return body


def guests_page(static_dir: Path) -> tuple[str, str]:
    """The page of the link, with the name of this exact set of its files: every answer carries it too, so that a
    phone or the TV left open changes to a new version by itself (songbook/follow.js)."""
    page = (static_dir / "songbook.html").read_text()
    digest = hashlib.sha256(page.encode())
    for path in sorted((static_dir / "static" / "songbook").glob("*.*s")):
        digest.update(path.name.encode() + path.read_bytes())
    build = digest.hexdigest()[:16]
    return build, page.replace("</head>", f'<meta name="songbook-build" content="{build}" /></head>')


def setup(
    app: web.Application,
    folder: Path,
    assistant: Any,
    zone: Any,
    static_dir: Path,
    *,
    demo: bool | Songs = False,
    outside: bool = False,
) -> Songs:
    """`zone` gives the house's time zone. In the demo the songs are invented and the photos go to a passing folder.
    With `outside`, the chords and the recordings of the songs are looked for by themselves."""
    if isinstance(demo, Songs):
        songs, demo = demo, True  # A local workshop still follows all the demo restrictions.
    else:
        songs = Songs.demo() if demo else Songs(folder)
    if access := app.get(ACCESS):
        songs.clock = access.clock
    scratch = tempfile.TemporaryDirectory(prefix="atalaya-songs-") if demo else None
    photos = Path(scratch.name) if scratch else folder / "photos"
    photos.mkdir(exist_ok=True)
    drawings = Path(scratch.name) / "art" if scratch else folder / "art"
    build, page = guests_page(static_dir)
    for left in photos.glob("*.jpg"):  # sent, and never read into a song
        if left.name not in songs.used_photos():
            left.unlink(missing_ok=True)
    for left in drawings.glob("*.webp"):  # of a song that is no longer here
        if left.stem.removesuffix("-s") not in songs.used_art():
            left.unlink(missing_ok=True)
    jobs: set[asyncio.Task[None]] = set()
    reading = asyncio.Semaphore(3)
    arranging = asyncio.Semaphore(3)
    printing = asyncio.Lock()
    searching = asyncio.Semaphore(3)
    printed: dict[str, bytes] = {}  # the last books made, by what they hold
    live = Live(songs)
    paper = printer.Printer()
    library = sources.Library(folder / "chords" if outside else None)
    beside = Beside(None if demo else folder)
    recordings = audio.Audio()
    directory = catalog.Catalog()
    web_pages = pages.Pages()
    sent = asyncio.Semaphore(1)  # one run of the agent at a time
    screens: set[asyncio.Task[None]] = set()  # the one that looks after the TV, if any

    async def stop(_app: web.Application) -> None:
        live.close()

    app.on_shutdown.append(stop)

    async def close(_app: web.Application) -> None:
        await paper.close()
        await library.close()
        for job in (*jobs, *screens):
            job.cancel()
        await asyncio.gather(*jobs, *screens, return_exceptions=True)
        if scratch:
            scratch.cleanup()

    app.on_cleanup.append(close)

    for song in songs.songs:  # from before their batches were told apart: the photo says when it came
        if "came" not in song:
            files = [photos / name for name in song["photos"][:1] if (photos / name).exists()]
            song["came"] = int(files[0].stat().st_mtime) if files else song["changed"]

    async def look_back(_app: web.Application) -> None:
        async def look() -> None:
            for song in list(songs.songs):
                if "signs" in song or not song["photos"] or not song["sections"] or song.get("pending"):
                    continue
                try:
                    picture = await asyncio.to_thread((photos / song["photos"][0]).read_bytes)
                    song["signs"] = await asyncio.to_thread(batches.signs, song, picture)
                except (OSError, ValueError) as error:
                    log.warning("a song's photo could not be looked at: %s", error)
            songs.save()

        if any("signs" not in song and song["photos"] for song in songs.songs):
            job = asyncio.create_task(look())
            jobs.add(job)
            job.add_done_callback(jobs.discard)

    app.on_startup.append(look_back)

    # ---- chords for the songs that have none -----------------------------------------------------

    changed, unheard, discover = asyncio.Event(), asyncio.Event(), asyncio.Event()
    unsung, undrawn = asyncio.Event(), asyncio.Event()

    def on_stage(song: dict[str, Any]) -> bool:
        return (live.state or {}).get("song") == song["id"]

    def give(song: dict[str, Any], found: list[dict[str, Any]], *, explicit: bool = False) -> None:
        """A song without chords gets the best of what was found, if it is surely its own."""
        if sounds(song) or on_stage(song) or (song.get("offered") and not explicit):
            return
        if best := sources.best_of(found):
            songs.play(song, best)

    async def over_links(song: dict[str, Any], links: list[catalog.Link]) -> list[dict[str, Any]]:
        sheets = await web_pages.sheets([one for one in links if "via" not in one][:MOST_PAGES], song)
        return await asyncio.to_thread(sources.over, song, sheets)

    async def published(song: dict[str, Any], title: str = "") -> tuple[list[dict[str, Any]], list[catalog.Link], bool]:
        """What the chord sites have of a song: the sheets over its words, all the links, and whether all answered."""
        links, complete = await directory.find(title or song["title"], song["author"])
        return await over_links(song, links), links, complete

    async def look_online(song: dict[str, Any], *, explicit: bool = False) -> None:
        """Compare a snapshot with what is published: an edit or a deletion meanwhile wins the race."""
        rev, named = song["rev"], (song["title"], song["author"])
        found, links, complete = await published(deepcopy(song))
        if songs.find(song["id"]) is not song or named != (song["title"], song["author"]):
            return
        beside.record(song, links, complete)
        if song["rev"] == rev:
            beside.put(song, found, "web")
            give(song, found, explicit=explicit)

    async def play(song: dict[str, Any], *, explicit: bool = False) -> None:
        """Compare a snapshot. An edit, a deletion or a song starting on stage wins the race."""
        rev = song["rev"]
        notify = song["id"] in live.playing
        try:
            async with searching:
                found = await sources.search(library, deepcopy(song), others=list(songs.songs))
                if song["rev"] != rev or songs.find(song["id"]) is not song:
                    return
                if on_stage(song) and not sounds(song):
                    return
                beside.put(song, found)
                give(song, found, explicit=explicit)
                if not sounds(song) and (notify or explicit):  # somebody waits for them
                    await look_online(song, explicit=explicit)
        except (OSError, ValueError, subprocess.SubprocessError) as error:
            log.warning("a song could not be matched: %s", error)
        finally:
            if notify:
                live.think(song["id"], False)

    def offer(found: list[dict[str, Any]], *, explicit: bool = False) -> None:
        if not outside:
            return
        for song in found:
            if song["id"] in live.playing or on_stage(song):
                continue
            live.think(song["id"], True)
            job = asyncio.create_task(play(song, explicit=explicit))
            jobs.add(job)
            job.add_done_callback(jobs.discard)

    async def awakened(event: asyncio.Event) -> None:
        with suppress(TimeoutError):
            await asyncio.wait_for(event.wait(), timeout=REST_SECONDS)
        await asyncio.sleep(CALM_SECONDS)
        event.clear()

    async def look_around() -> None:
        """No open session or missing volume should block the rest of the library."""
        while True:
            await awakened(changed)
            beside.only({song["id"] for song in songs.songs})
            for song in sorted(songs.ready(), key=sounds):
                if (
                    song["id"] in live.playing
                    or not songs.find(song["id"])
                    or not beside.due(song)
                    or (on_stage(song) and not sounds(song))
                ):
                    continue
                await play(song)
                await asyncio.sleep(0.15)

    async def find_links() -> None:
        """Look up titles in the background, independently of local sheets and of the paid web search."""
        while True:
            await awakened(discover)
            await directory.refresh()
            for song in sorted(songs.ready(), key=sounds):
                if not beside.needs_links(song) or song["title"] == "Sin título" or not songs.find(song["id"]):
                    continue
                await look_online(song)
                await asyncio.sleep(PAUSE_SECONDS)

    def merged(*found: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Sheets from several places, each page once, the one that covers most first."""
        every = {(one["url"] or one["source"], one["count"]): one for some in reversed(found) for one in some}
        return sorted(every.values(), key=lambda one: -one["fit"])[: sources.MOST + 2]

    async def seek_sheets(
        song: dict[str, Any], title: str = ""
    ) -> tuple[list[dict[str, Any]], list[catalog.Link], str]:
        """The agent looks for a song all over the web: the sheets over its words, other pages and what it says."""
        async with sent:
            sheets, links, note = await agent.chords(assistant, directory, web_pages, song, title)
        return await asyncio.to_thread(sources.over, song, sheets), links, note

    async def send_agent() -> None:
        """For the songs no site gives chords of, the agent goes further: one at a time, once, and only with what a
        plan has to spare."""
        accounts.sparing.set(True)  # of this task alone
        missed: set[str] = set()  # they go last: one that cannot be looked for must not keep the rest waiting
        while True:
            await awakened(unsung)
            await asyncio.sleep(AGENT_SECONDS)
            for song in sorted(songs.ready(), key=lambda one: one["id"] in missed):
                if sounds(song) or song.get("offered") or on_stage(song) or song["title"] == "Sin título":
                    continue
                if beside.needs_links(song) or not beside.unsought(song):
                    continue
                rev = song["rev"]
                try:
                    found, _, note = await seek_sheets(deepcopy(song))
                except (ai.AssistantError, TimeoutError) as error:
                    log.info("the agent cannot look for songs now: %s", error)
                    missed.add(song["id"])
                    break
                if songs.find(song["id"]) is not song or song["rev"] != rev:
                    continue
                log.info("the agent looked for a song: %d sheets. %s", len(found), note)
                beside.sought(song)
                if found:
                    beside.put(song, found, "web")
                    give(song, found)
                await asyncio.sleep(AGENT_SECONDS)

    # ---- a picture for each song -----------------------------------------------------------------

    drawing: set[str] = set()  # the songs whose picture is being made
    undrawable: dict[str, str] = {}  # why one that was asked for could not be

    async def picture(song: dict[str, Any]) -> None:
        drawing.add(song["id"])
        try:
            async with sent:
                raw = await art.draw(assistant.agents, song)
            name = await asyncio.to_thread(art.keep, raw, drawings)
            if songs.find(song["id"]) is not song:
                art.remove(name, drawings)
                return
            if old := song.get("art"):
                art.remove(old, drawings)
            song["art"] = name
            songs.save()
        finally:
            drawing.discard(song["id"])

    async def draw_around() -> None:
        """The songs of the book, a few a day: a picture takes some of the plan's week. The rest are drawn when somebody
        asks for it, and whoever takes a picture out wants none."""
        accounts.sparing.set(True)
        missed: set[str] = set()
        while True:
            await awakened(undrawn)
            for song in sorted(songs.chosen(), key=lambda one: one["id"] in missed):
                if "art" in song or songs.find(song["id"]) is not song:
                    continue
                await asyncio.sleep(DRAW_SECONDS)
                if not art.able(assistant) or art.lately(drawings) >= DRAWN_A_DAY:
                    break
                try:
                    await picture(song)
                except (AgentError, OSError, ValueError) as error:
                    log.info("no picture for the songbook now: %s", error)
                    missed.add(song["id"])
                    break

    async def hear_around() -> None:
        """A recording for each song that never had one. Whoever takes it out wants none."""
        while True:
            await unheard.wait()
            await asyncio.sleep(CALM_SECONDS)
            unheard.clear()
            while song := next((one for one in songs.ready() if "audio" not in one), None):
                try:
                    found = await recordings.pick(song)
                except audio.AudioError as error:
                    log.warning("no recordings for the songbook: %s", error)
                    await asyncio.sleep(REST_SECONDS)
                    continue
                if "audio" not in song and songs.find(song["id"]):
                    song["audio"] = found
                    songs.save()
                await asyncio.sleep(HEAR_SECONDS)

    async def keep_on(work: Callable[[], Awaitable[None]]) -> None:
        while True:
            try:
                await work()
            except Exception:
                log.exception("the songbook could not look outside")
                await asyncio.sleep(REST_SECONDS)

    async def go_out(_app: web.Application) -> None:
        for event in (changed, unheard, discover, unsung, undrawn):
            songs.watchers.append(event.set)
            event.set()
        works = (look_around, find_links, hear_around, send_agent, draw_around)
        screens.update(asyncio.create_task(keep_on(work)) for work in works)

    if outside and not demo:
        app.on_startup.append(go_out)

    # ---- a song that arrives while nobody looks --------------------------------------------------

    async def tell(ident: str) -> None:
        """Whoever leads is told on their own phones, through Home Assistant."""
        now, song = live.state, songs.find(ident)
        if now is None or song is None:
            return
        hub, access = app[TOOLBOX].hub, app.get(ACCESS)
        if not sounds(song):
            how = "Sin acordes todavía."
        elif song.get("source"):
            how = f"Acordes de {song['source']['name']}."
        else:
            how = "Con letra y acordes."
        where = "Está en la cola." if ident in now["queue"] else "La piden: decide si va a la cola."
        more: dict[str, Any] = {"tag": f"cancionero-{ident}", "group": "cancionero"}
        if access:
            more["url"] = more["clickAction"] = f"https://{access.host}/#/casa/tools/canciones/directo"
        try:
            phones = person_phones(now["by"], hub.states, await hub.notify_services())
            if not phones:
                log.warning("whoever leads the songbook has no phone to be told that a song is ready")
            for phone in phones:
                said = {"title": f"Lista: {song['title']}", "message": f"{how} {where}", "data": more}
                await hub.call_service("notify", phone, {}, said)
        except HubError as error:
            log.warning("nobody could be told of a song: %s", error)

    def tell_soon(ident: str) -> None:
        job = asyncio.create_task(tell(ident))
        jobs.add(job)
        job.add_done_callback(jobs.discard)

    live.tell = tell_soon

    def base(request: web.Request) -> str:
        access = request.app.get(ACCESS)
        return f"https://{access.host}" if access else str(request.url.origin())

    def link(request: web.Request) -> str:
        return f"{base(request)}/cancionero#{songs.share['token']}" if songs.shared() else ""

    def tips_of(song: dict[str, Any]) -> int:
        """How many suggestions are ready for review."""
        return 0 if song.get("pending") else beside.count(song, sources.ENOUGH)

    async def look_over(_app: web.Application) -> None:
        async def look() -> None:  # it is slow the first time: whoever opens the list first does not wait for it
            for song in list(songs.songs):
                await asyncio.to_thread(tips_of, song)

        job = asyncio.create_task(look())
        jobs.add(job)
        job.add_done_callback(jobs.discard)

    app.on_startup.append(look_over)

    def references(song: dict[str, Any]) -> list[dict[str, str]]:
        return beside.links(song) or directory.indexed(song["title"], song["author"])

    def describe(request: web.Request) -> dict[str, Any]:
        share = songs.shared()
        return {
            "songs": songs.songs,
            "book": songs.current(),
            "repeated": songs.repeated(),
            "batches": songs.batches(zone()),
            "ai": assistant.enabled,
            "tips": {song["id"]: count for song in songs.songs if (count := tips_of(song))},
            "playing": live.playing,
            "drawing": sorted(drawing),
            "undrawn": undrawable,
            "draws": art.able(assistant),
            "references": {s["id"]: len(links) for s in songs.songs if (links := references(s))},
            "public": request.app.get(ACCESS) is not None,  # without a public name the link works on the Wi-Fi only
            "share": {
                "end": share["end"],
                "chords": share["chords"],
                "url": link(request),
                "qr": segno.make_qr(link(request), error="m").svg_data_uri(scale=8, light="white", border=2),
            }
            if share
            else None,
            "live": live.state and live.state["name"],
            "before": {ident: was["at"] for ident, was in songs.before.items()},
            "trash": [
                {"id": one["song"]["id"], "title": one["song"]["title"], "gone": one["gone"]} for one in songs.trash
            ],
        }

    def reply(request: web.Request, seen: str = "", **more: Any) -> web.Response:
        """Everything, unless it is what somebody has `seen`: the page asks often and it is a lot."""
        told = json.dumps(describe(request))
        mark = hashlib.sha256(told.encode()).hexdigest()[:16]
        if seen == mark:
            return web.json_response({"ok": True, "same": True}, headers=PRIVATE)
        rest = "".join(f", {json.dumps(name)}: {json.dumps(value)}" for name, value in {"seen": mark, **more}.items())
        return web.json_response(text=f'{{"ok": true, {told[1:-1]}{rest}}}', headers=PRIVATE)

    def need(request: web.Request) -> dict[str, Any]:
        song = songs.find(request.match_info["song"])
        if song is None:
            raise web.HTTPNotFound(text="Esa canción ya no está")
        return song

    # ---- reading photos ----------------------------------------------------------------------

    def stand_up(song: dict[str, Any], pages: list[bytes], turns: list[int]) -> None:
        """Keep a photo taken sideways as it is read, under another name: browsers keep the old one."""
        for i, turn in enumerate(turns):
            if turn:
                old, name = song["photos"][i], f"{secrets.token_hex(12)}.jpg"
                (photos / name).write_bytes(reader.turned(pages[i], turn))
                song["photos"][i] = name
                if old not in songs.used_photos():
                    (photos / old).unlink(missing_ok=True)

    async def read(song: dict[str, Any]) -> None:
        come: set[str] = set()
        again = bool(song["sections"])  # not the first time, unless that one failed
        try:
            async with reading:
                pages = [await asyncio.to_thread((photos / name).read_bytes) for name in song["photos"]]
                found, turns = await reader.read(assistant, pages)
            if song not in songs.songs:
                return  # deleted meanwhile
            if not found:
                song["failed"] = "No se ve ninguna canción en la foto. Prueba con otra más cerca y con luz."
                return
            if again:  # the other songs of the sheet are here already
                beside = [one for one in songs.songs if one is not song and one["photos"] == song["photos"]]
                if (mine := which(song, found, beside)) is None:
                    song["failed"] = "Esta canción no se encuentra en la foto. Se queda como estaba."
                    return
                places, others = [mine], []
                songs.keep_before(song)
                for section in found[mine]["song"]["sections"] if any(turns) else []:
                    for line in section["lines"]:
                        line.pop("box", None)  # the photo stays as the other songs know it
            else:
                await asyncio.to_thread(stand_up, song, pages, turns)
                places, others = [0], found[1:]
            first = found[places[0]]
            song.update(first["song"], doubts=first["doubts"], rev=song["rev"] + 1, changed=int(songs.clock()))
            song["place"] = places[0]
            for name in ("failed", "guess", "rough", "offered", "source", "save"):
                song.pop(name, None)
            if not again:
                song["signs"] = await asyncio.to_thread(batches.signs, song, pages[0])
            last = song["id"]
            come.add(last)
            for place, other in enumerate(others, 1):  # several songs on one sheet
                last = songs.add(
                    other["song"],
                    photos=[*song["photos"]],
                    after=last,
                    doubts=other["doubts"],
                    place=place,
                    came=song["came"],
                    signs=song["signs"],
                )["id"]
                come.add(last)
        except (ai.AssistantError, OSError) as error:
            log.warning("a song sheet could not be read: %s", error)
            song["failed"] = "No se pudo leer la foto. Vuelve a intentarlo."
        except Exception:
            log.exception("a song sheet could not be read")
            song["failed"] = "No se pudo leer la foto. Vuelve a intentarlo."
        finally:
            song.pop("pending", None)
            if song["title"] == WAITING:
                song["title"] = "Sin título"
            if not again:
                songs.keep_best(come)
            songs.save()
            offer([one for one in songs.bare() if one["id"] in come])

    def start(song: dict[str, Any]) -> None:
        job = asyncio.create_task(read(song))
        jobs.add(job)
        job.add_done_callback(jobs.discard)

    def spend(request: web.Request, *, music: bool = False) -> None:
        if not assistant.enabled:
            raise web.HTTPServiceUnavailable(text="Configura la IA de Atalaya para poder usarla.")
        if not music and len(jobs) >= 40:
            raise web.HTTPTooManyRequests(text="Hay muchas fotos en curso. Espera un momento.")
        try:
            assistant.budget.take("quick", request.remote or "")
        except ai.BudgetError as error:
            raise web.HTTPTooManyRequests(text="Se ha llegado al límite de peticiones. Espera unos minutos.") from error

    async def add_photo(request: web.Request) -> web.Response:
        _same_origin(request)
        try:
            picture = await asyncio.to_thread(reader.prepare, await _raw(request, reader.LIMIT))
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        name = f"{secrets.token_hex(12)}.jpg"
        await asyncio.to_thread((photos / name).write_bytes, picture)
        return web.json_response({"ok": True, "photo": name}, headers=PRIVATE)

    async def read_photos(request: web.Request) -> web.Response:
        """{photos: [...]}: the pages of one song (or a sheet with several), read into a new song."""
        _same_origin(request)
        names = (await _object(request)).get("photos")
        if not isinstance(names, list) or not 1 <= len(names) <= reader.MAX_PHOTOS:
            raise web.HTTPBadRequest(text=f"Entre 1 y {reader.MAX_PHOTOS} fotos por canción")
        if not all(re.fullmatch(r"[0-9a-f]{24}\.jpg", str(name)) and (photos / name).exists() for name in names):
            raise web.HTTPBadRequest(text="Esa foto ya no está. Vuelve a subirla.")
        full()
        spend(request)
        song = songs.add({"title": WAITING}, photos=names, pending=True)
        start(song)
        return reply(request, id=song["id"])

    async def read_again(request: web.Request) -> web.Response:
        _same_origin(request)
        song = need(request)
        if not song["photos"] or song.get("pending"):
            raise web.HTTPConflict(text="No hay ninguna foto que leer")
        spend(request)
        song["pending"] = True
        song.pop("failed", None)
        start(song)
        return reply(request)

    async def go_back(request: web.Request) -> web.Response:
        """A song as it was before its photo was read again."""
        _same_origin(request)
        song = need(request)
        if song.get("pending") or not songs.go_back(song):
            raise web.HTTPConflict(text="No queda nada de antes a lo que volver")
        return reply(request)

    async def photo(request: web.Request) -> web.StreamResponse:
        _same_origin(request)
        path = photos / request.match_info["photo"]
        if not path.exists():
            raise web.HTTPNotFound()
        headers = {"Cache-Control": "private, max-age=604800"}
        if "small" in request.query:  # for the list of songs
            picture = await asyncio.to_thread(lambda: reader.small(path.read_bytes()))
            return web.Response(body=picture, content_type="image/jpeg", headers=headers)
        return web.FileResponse(path, headers=headers)

    # ---- songs ---------------------------------------------------------------------------------

    def full() -> None:
        if len(songs.songs) >= MAX_SONGS:
            raise web.HTTPConflict(text=f"El cancionero admite {MAX_SONGS} canciones")

    async def listing(request: web.Request) -> web.Response:
        _same_origin(request)
        return reply(request, seen=request.query.get("seen", ""))

    async def create(request: web.Request) -> web.Response:
        """{title, text}: a song typed or pasted, its chords over the words or in [brackets]."""
        _same_origin(request)
        body = await _object(request)
        full()
        sections = from_text(str(body.get("text") or "")) or [{"kind": "verse", "lines": [{"text": "", "chords": []}]}]
        song = songs.add({"title": body.get("title"), "sections": sections})
        if not song["sections"]:
            song["sections"] = [{"kind": "verse", "lines": []}]
        offer([one for one in songs.bare() if one is song])
        return reply(request, id=song["id"])

    offers: dict[str, dict[str, Any]] = {}  # the songs found outside, until somebody takes one

    async def seek_new(request: web.Request) -> web.Response:
        """{words, deep}: the songs outside that it may be, to choose one. {take}: one of them, for the songbook.
        Only `deep` spends: the model then says which song has those words. With `live`, it is to sing it now: it
        goes in the queue, and not in the book."""
        _same_origin(request)
        body = await _object(request, 2048)
        if (key := body.get("take")) is not None:
            if (found := offers.get(str(key))) is None:
                raise web.HTTPGone(text="Ha pasado un rato. Vuelve a buscarla.")
            singing = body.get("live") is True
            if singing:
                await _household(request)
            if here := songs.like(found):
                if singing:
                    live.bring(here["id"])
                return reply(request, id=here["id"], here=True)
            full()
            source = {"source": found["source"]} if found.get("source") else {}
            song = songs.add(found, book=not singing, **source, **({"asked": True} if singing else {}))
            offer([one for one in songs.bare() if one is song])
            if singing:
                live.bring(song["id"])
            return reply(request, id=song["id"])
        asked = words(body.get("words"), 80)
        if len(plain(asked)) < 3:
            raise web.HTTPBadRequest(text="Escribe el título o algo de la letra")
        deep = body.get("deep") is True
        if deep:
            spend(request)
        try:
            found = [] if deep or not outside else await sources.songs_named(library, asked)
            try:
                found += await finder.offered(assistant, asked, deep=deep)
            except finder.SilentError as error:
                if not found:
                    raise web.HTTPServiceUnavailable(
                        text="La biblioteca de letras no contesta ahora. Prueba otra vez en un momento."
                    ) from error
        except (ai.AssistantError, TimeoutError) as error:
            log.warning("a song could not be looked for: %s", error)
            raise web.HTTPServiceUnavailable(text="No se pudo buscar ahora. Prueba otra vez.") from error
        told = []
        for song in found:
            if not song["sections"]:
                continue
            key = secrets.token_hex(6)
            offers[key] = song
            here = songs.like(song)
            told.append(
                {
                    "key": key,
                    "title": song["title"],
                    "author": song["author"],
                    "verses": [[line["text"] for line in part["lines"]] for part in song["sections"]],
                    "source": song["source"]["name"] if song.get("source") and sounds(song) else "",
                    "here": here["id"] if here else None,
                }
            )
        for old in list(offers)[:-MAX_OFFERS]:
            del offers[old]
        return web.json_response({"ok": True, "found": told}, headers=PRIVATE)

    async def think_again(request: web.Request) -> web.Response:
        """Chords for a song that has none, when somebody asks for them."""
        _same_origin(request)
        song = need(request)
        if song.get("pending") or sounds(song) or not first_words(song):
            raise web.HTTPConflict(text="Solo se buscan acordes para una canción con letra y sin acordes")
        if song["id"] not in live.playing:
            offer([song], explicit=True)
        return reply(request)

    async def change(request: web.Request) -> web.Response:
        _same_origin(request)
        song = need(request)
        body = await _object(request)
        if song.get("pending"):
            raise web.HTTPConflict(text="Se está leyendo la foto")
        try:
            songs.change(song, body.get("song"), body.get("rev"), body.get("save"))
        except Stale:
            return web.json_response({"ok": False, "stale": True, "song": song}, status=409, headers=PRIVATE)
        return web.json_response({"ok": True, "rev": song["rev"], "changed": song["changed"]}, headers=PRIVATE)

    async def rehearsal(request: web.Request) -> web.Response:
        _same_origin(request)
        kept = songs.rehearsal(need(request)["id"])
        return web.json_response({"ok": True, **kept, "ai": assistant.enabled and not demo}, headers=PRIVATE)

    async def save_rehearsal(request: web.Request) -> web.Response:
        _same_origin(request)
        body = await _object(request)
        ident = need(request)["id"]
        rev = body.get("rev")
        if type(rev) is not int or rev < 0:
            raise web.HTTPBadRequest(text="Falta la versión del arreglo.")
        try:
            kept = songs.rehearse(ident, rev, arrangement.clean(body.get("arrangement")))
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        except Stale:
            return web.json_response(
                {"ok": False, "stale": True, **songs.rehearsal(ident)}, status=409, headers=PRIVATE
            )
        return web.json_response({"ok": True, **kept}, headers=PRIVATE)

    async def generate_rehearsal(request: web.Request) -> web.Response:
        _same_origin(request)
        need(request)
        if demo:
            raise web.HTTPServiceUnavailable(text="En la demo puedes usar el generador local.")
        try:
            data = arrangement.brief(await _object(request, 4096))
        except ValueError as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        if arranging.locked():
            raise web.HTTPTooManyRequests(text="Hay varios arreglos en curso. Espera un momento.")
        spend(request, music=True)
        async with arranging:
            try:
                choices = await arrangement.generate(assistant, data)
            except (ai.AssistantError, TimeoutError, ValueError) as error:
                raise web.HTTPBadGateway(
                    text="La IA no ha devuelto dos variaciones utilizables. Prueba de nuevo o usa el generador local."
                ) from error
        return web.json_response({"ok": True, "choices": choices}, headers=PRIVATE)

    async def remove(request: web.Request) -> web.Response:
        _same_origin(request)
        song = need(request)
        if song.get("pending"):
            raise web.HTTPConflict(text="Se está leyendo la foto")
        for name in songs.remove(song):
            (photos / name).unlink(missing_ok=True)
        return reply(request)

    async def bring_back(request: web.Request) -> web.Response:
        """A song that was deleted, as it was."""
        _same_origin(request)
        full()
        if songs.bring_back(request.match_info["song"]) is None:
            raise web.HTTPNotFound(text="Esa canción ya no se puede recuperar")
        return reply(request)

    # ---- its chords beside others', and how it sounds --------------------------------------------

    def as_edited(song: dict[str, Any], body: dict[str, Any]) -> dict[str, Any]:
        """The song as it is in the editor, which may not have saved it yet."""
        now = {**song, **clean_song(body["song"])} if isinstance(body.get("song"), dict) else song
        if song.get("pending") or not first_words(now):
            raise web.HTTPConflict(text="Escribe primero la letra")
        return now

    async def look_for_chords(request: web.Request) -> web.Response:
        """{song, words?, web?} or {text, url?}: what others have written for a song, over its words as they are being
        edited; with `web`, the agent looks further. The pages that could not be read here are given as links."""
        _same_origin(request)
        song, body = need(request), await _object(request)
        now, asked = as_edited(song, body), words(body.get("words"), 120)
        title = asked or now["title"]
        links = references(now) if not asked else []
        complete, note = beside.complete(now), ""
        if body.get("web") is True:
            spend(request)
        async with searching:
            text = str(body.get("text") or "")[:20_000]
            url = str(body.get("url") or "").strip()
            if url and (len(url) > 300 or not sources._may_open(url)):
                raise web.HTTPBadRequest(text="Indica un enlace web válido para la fuente.")
            if text:
                page = sources.pasted(text, url)
                if page:
                    page["title"] = now["title"]
                    if matched := next((item for item in links if item["url"] == url), None):
                        page.update(source=matched["name"], artist=matched["artist"], title=matched["title"])
                found = await asyncio.to_thread(sources.over, now, [page] if page else [])
            elif url:
                raise web.HTTPBadRequest(text="Pega también el texto con tus acordes para asociar la fuente.")
            else:
                found = await sources.search(library, deepcopy(now), asked, others=list(songs.songs))
                if outside and (asked or body.get("refresh") or beside.needs_links(now)):
                    fresh, links, complete = await published(deepcopy(now), title)
                    found = merged(found, fresh)
                    if (title, now["author"]) == (song["title"], song["author"]) and songs.find(song["id"]):
                        beside.record(song, links, complete)
                elif outside:  # they were looked for not long ago
                    found = merged(found, await over_links(deepcopy(now), links))
        if body.get("web") is True:  # its own turn: it takes a while, and the rest must not wait for it
            try:
                fresh, more, note = await seek_sheets(deepcopy(now), title)
                found = merged(found, fresh)
                links = list({one["url"]: one for one in [*links, *more]}.values())
            except (ai.AssistantError, TimeoutError) as error:
                log.warning("the agent could not look for a song: %s", error)
                complete = False
        read = {one["url"] for one in found}
        links = [one for one in links if one["url"] not in read]
        for one in found:
            told = compare(now, one["sections"])
            one["same"] = told["same"] if told["seen"] else None
        told = {"ok": True, "found": found, "links": links, "complete": complete, "note": note}
        return web.json_response(told, headers=PRIVATE)

    async def set_picture(request: web.Request) -> web.Response:
        """{draw: true}: a picture for a song, another if it has one; {draw: false}: none. An image: that one."""
        _same_origin(request)
        song = need(request)
        if request.content_type.startswith("image/"):
            try:
                name = await asyncio.to_thread(art.keep, await _raw(request, reader.LIMIT), drawings)
            except (OSError, ValueError) as error:
                raise web.HTTPBadRequest(text="No se puede abrir esa imagen") from error
            if old := song.get("art"):
                art.remove(old, drawings)
            song["art"] = name
            songs.save()
            return reply(request)
        body = await _object(request)
        if body.get("draw") is not True:
            if old := song.get("art"):
                art.remove(old, drawings)
            song["art"] = None
            songs.save()
            return reply(request)
        if not song["sections"] or song.get("pending"):
            raise web.HTTPConflict(text="Escribe primero la letra")
        if song["id"] not in drawing:
            drawing.add(song["id"])
            undrawable.pop(song["id"], None)

            async def work() -> None:
                try:
                    await picture(song)
                except (AgentError, OSError, ValueError) as error:
                    log.info("a song could not be drawn: %s", error)
                    undrawable[song["id"]] = "No se pudo dibujar ahora. Hace falta tu cuenta de ChatGPT con sitio."

            job = asyncio.create_task(work())
            jobs.add(job)
            job.add_done_callback(jobs.discard)
        return reply(request)

    async def show_picture(request: web.Request) -> web.StreamResponse:
        """Outside the house, only while the link is open."""
        name, _, small = request.match_info["name"].partition("-")
        inside = (access := request.app.get(ACCESS)) is None or not access.outside(request)
        path = drawings / f"{name}{'-s' if small else ''}.webp"
        if not (inside or songs.shared()) or not path.exists():
            raise web.HTTPNotFound()
        headers = {"Cache-Control": "private, max-age=2592000, immutable", "Content-Type": "image/webp"}
        return web.FileResponse(path, headers=headers)

    async def look_at_tips(request: web.Request) -> web.Response:
        """{song, no?}: what others' chords say of the ones a song has now; `no` are the marks of what whoever
        plays does not want to be told again."""
        _same_origin(request)
        song, body = need(request), await _object(request)
        now = as_edited(song, body)
        if isinstance(body.get("no"), list):
            beside.refuse(song, [str(mark)[:16] for mark in body["no"][:200]])
        told = beside.tips(now, sources.ENOUGH)
        return web.json_response({"ok": True, "told": told, "looked": beside.looked(now)}, headers=PRIVATE)

    async def look_for_audio(request: web.Request) -> web.Response:
        """{words?}: recordings of a song, by its title or by what is written."""
        _same_origin(request)
        song, body = need(request), await _object(request)
        async with searching:
            try:
                found = await recordings.search(song, words(body.get("words"), 120))
            except audio.AudioError as error:
                log.info("no recordings for a song: %s", error)
                raise web.HTTPServiceUnavailable(text="YouTube no contesta ahora. Prueba otra vez.") from error
        return web.json_response({"ok": True, "found": found}, headers=PRIVATE)

    async def set_audio(request: web.Request) -> web.Response:
        """{audio}: one of those, the address of a video or of an audio file, or null for none."""
        _same_origin(request)
        song, raw = need(request), (await _object(request)).get("audio")
        found = audio.chosen(raw) if raw is not None else None
        if raw is not None and found is None:
            raise web.HTTPBadRequest(text="Pega un enlace de YouTube o de un archivo de audio")
        if found:
            with suppress(audio.AudioError):  # it is played all the same
                found = await recordings.about(found)
            if found is None:
                raise web.HTTPConflict(text="Ese vídeo no se deja oír fuera de YouTube. Prueba con otro.")
        song["audio"] = found
        songs.save()
        return reply(request)

    # ---- the book ------------------------------------------------------------------------------

    async def set_book(request: web.Request) -> web.Response:
        _same_origin(request)
        songs.set_book(await _object(request))
        return reply(request)

    async def printed_book() -> tuple[str, bytes]:
        """The book's PDF and a name for exactly that book, which changes with anything in it."""
        chosen = songs.chosen()
        if not chosen:
            raise web.HTTPConflict(text="Elige al menos una canción")
        book = songs.current()
        key = hashlib.sha256(json.dumps([book, chosen], sort_keys=True).encode()).hexdigest()[:16]
        async with printing:  # one at a time: they share the fonts' ruler, and two may ask for the same book
            if key not in printed:
                made = await asyncio.to_thread(pdf.book_pdf, deepcopy(chosen), book)
                while len(printed) >= 2:
                    printed.pop(next(iter(printed)))
                printed[key] = made
            return key, printed[key]

    async def book_pages(request: web.Request) -> web.Response:
        """How many pages the book has now, and the key the preview asks for them with."""
        _same_origin(request)
        key, document = await printed_book()
        return web.json_response({"ok": True, "key": key, "pages": count_pages(document)}, headers=PRIVATE)

    async def book_file(request: web.Request) -> web.Response:
        _same_origin(request)
        _, document = await printed_book()
        name = re.sub(r"[^A-Za-z0-9]+", "-", songs.book["title"]).strip("-") or "Cancionero"
        name += ("-piano" if songs.book["mine"] else "-akordeak") if songs.book["chords"] else "-hitzak"
        headers = {**PRIVATE, "Content-Disposition": f'inline; filename="{name}.pdf"'}
        return web.Response(body=document, content_type="application/pdf", headers=headers)

    async def printer_state(request: web.Request) -> web.Response:
        """Whether the printer of the house is there, and what it is doing."""
        await _household(request)
        there = not demo and await paper.find()
        return web.json_response({"ok": True, "there": there, **paper.describe()}, headers=PRIVATE)

    async def print_book(request: web.Request) -> web.Response:
        """{copies, duplex, color, first, last}: the book, or some of its sheets, on the printer of the house."""
        await _household(request)
        body = await _object(request, 1024)
        copies = body.get("copies", 1)
        if type(copies) is not int or not 1 <= copies <= printer.MAX_COPIES:
            raise web.HTTPBadRequest(text=f"Entre 1 y {printer.MAX_COPIES} copias")
        _, document = await printed_book()
        duplex = body.get("duplex") is not False or songs.book["layout"] == "booklet"
        sides = 2 if duplex else 1
        pages = count_pages(document)
        if demo or not await paper.find():
            raise web.HTTPConflict(text="No encuentro la impresora. ¿Está encendida y en el Wi‑Fi de casa?")
        if paper.busy:
            raise web.HTTPConflict(text="Ya se está imprimiendo un cancionero")
        try:
            first, last = printer.sheets_of(body, -(-pages // sides))
            wide = printer.is_wide(document)
            if (first, last) != (1, -(-pages // sides)):
                start, end = (first - 1) * sides + 1, min(pages, last * sides)
                document = await asyncio.to_thread(printer.cut, document, start, end)
        except printer.PrintError as error:
            raise web.HTTPBadRequest(text=str(error)) from error
        if paper.busy:  # two at once
            raise web.HTTPConflict(text="Ya se está imprimiendo un cancionero")
        how = printer.options(wide=wide, duplex=duplex, color=body.get("color") is True)
        paper.start(document, last - first + 1, copies, how)
        log.info(
            "%s prints the songbook: %d sheets, %d copies", normalize_address(request.remote), last - first + 1, copies
        )
        return web.json_response({"ok": True, "there": True, **paper.describe()}, headers=PRIVATE)

    async def stop_printing(request: web.Request) -> web.Response:
        await _household(request)
        paper.stop()
        return web.json_response({"ok": True, "there": True, **paper.describe()}, headers=PRIVATE)

    async def preview(request: web.Request) -> web.Response:
        _same_origin(request)
        _, document = await printed_book()
        page = int(request.match_info["page"])
        if not 1 <= page <= count_pages(document):
            raise web.HTTPNotFound()
        try:
            picture = await asyncio.to_thread(page_picture, document, page)
        except ValueError as error:
            raise web.HTTPServiceUnavailable(text=str(error)) from error
        return web.Response(body=picture, content_type="image/png", headers=PRIVATE)

    # ---- the link for a day --------------------------------------------------------------------

    async def _household(request: web.Request) -> None:
        """The link opens a page to the internet: only somebody the house recognises makes it or ends it."""
        _same_origin(request)
        if (await _viewer(request)).person is None:
            raise web.HTTPForbidden(text="Hazlo desde un dispositivo de alguien de la casa")

    async def share(request: web.Request) -> web.Response:
        """{open: true, chords, same?}: a link for a day, a new one or the `same` for longer; {open: false}: none."""
        await _household(request)
        body = await _object(request)
        if body.get("open"):
            if not songs.chosen():
                raise web.HTTPConflict(text="Elige al menos una canción")
            songs.open_share(body.get("chords") is not False, body.get("same") is True)
            log.info("%s opened the songbook's link for a day", normalize_address(request.remote))
        else:
            songs.close_share()
            log.info("%s closed the songbook's link", normalize_address(request.remote))
        return reply(request)

    async def poster(request: web.Request) -> web.Response:
        await _household(request)
        if not (current := songs.shared()):
            raise web.HTTPNotFound(text="No hay ningún enlace abierto")
        when = until(current["end"], zone())
        book = songs.book
        async with printing:
            document = await asyncio.to_thread(
                pdf.poster_pdf, book["title"], link(request), when, book["cover_art"], book["cover_color"]
            )
        headers = {**PRIVATE, "Content-Disposition": 'inline; filename="Cancionero-QR.pdf"'}
        return web.Response(body=document, content_type="application/pdf", headers=headers)

    async def batch(request: web.Request) -> web.Response:
        """{song, and name | join | split | to}: what somebody puts right of the batch a song is in (batches.py)."""
        _same_origin(request)
        body = await _object(request, 2048)
        if not any(body.get("song") in one["songs"] for one in songs.batches(zone())):
            raise web.HTTPNotFound(text="Esa canción ya no está")
        songs.mark_batch(zone(), body["song"], body)
        return reply(request)

    async def public_page(_request: web.Request) -> web.StreamResponse:
        return web.Response(text=page, content_type="text/html", headers={"Cache-Control": "no-store"})

    async def public_book(request: web.Request) -> web.Response:
        """The songs for whoever holds the link. The token comes in the body, so no log keeps it."""
        _same_origin(request)
        if not songs.opens((await _object(request, 2048)).get("token")):
            return closed()
        return web.json_response(told(live.public()), headers=PRIVATE)

    # ---- singing together ------------------------------------------------------------------------

    def closed() -> web.Response:
        return web.json_response({"ok": False, "error": "closed"}, status=410, headers=PRIVATE)

    def told(now: dict[str, Any] | None) -> dict[str, Any]:
        seek = assistant.enabled and now is not None  # whether a song can be looked for outside
        return {
            "ok": True,
            **songs.read_shared(),
            "build": build,
            "seek": seek,
            "seen": live.version(),
            "mark": songs.mark(),
            "live": now,
        }

    def busy() -> None:
        if live.waiting >= MAX_WAITING:
            raise web.HTTPServiceUnavailable(text="Hay demasiada gente a la vez")

    async def public_live(request: web.Request) -> web.Response:
        """What is sung now, for whoever holds the link; answered when it is no longer what they have `seen`."""
        _same_origin(request)
        body = await _object(request, 2048)
        if not songs.opens(body.get("token")):
            return closed()
        busy()
        device, follows = body.get("device"), body.get("follows") is True
        live.here(device, follows, WAIT_SECONDS + GONE_SECONDS)
        await live.wait(str(body.get("seen") or ""), live.version)
        live.here(device, follows, GONE_SECONDS)
        if not songs.opens(body.get("token")):  # closed meanwhile
            return closed()
        return web.json_response(
            {"ok": True, "build": build, "seen": live.version(), "mark": songs.mark(), "live": live.public()},
            headers=PRIVATE,
        )

    async def public_ask(request: web.Request) -> web.Response:
        """{token, device, song, on}: a heart for a song they would like, or taken back."""
        _same_origin(request)
        body = await _object(request, 2048)
        if not songs.opens(body.get("token")):
            return closed()
        live.ask(body.get("device"), body.get("song"), body.get("on") is True)
        return web.json_response({"ok": True, "live": live.public()}, headers=PRIVATE)

    async def public_add(request: web.Request) -> web.Response:
        """{token, device, song}: a song that was not in the list, to sing it too."""
        _same_origin(request)
        body = await _object(request, 2048)
        if not songs.opens(body.get("token")):
            return closed()
        try:
            live.add(body.get("device"), body.get("song"))
        except ValueError as error:
            raise web.HTTPConflict(text=str(error)) from error
        return web.json_response(told(live.public()), headers=PRIVATE)

    seeking: dict[str, asyncio.Task[dict[str, Any] | None]] = {}  # what is being looked for outside, by its words

    async def arrive(song: dict[str, Any]) -> None:
        """It came with its chords; whoever leads is told once it is in its place."""
        await asyncio.sleep(1)
        live.think(song["id"], False)

    async def look_outside(asked: str) -> dict[str, Any] | None:
        found = await sources.song_named(library, asked) if outside else None
        found = found or await finder.find(assistant, asked)
        if not found or not found["sections"]:
            return None
        if here := songs.like(found):  # by another title, and it has its own chords
            return here
        source = {"source": found["source"]} if found.get("source") else {}
        song = songs.add(found, book=False, asked=True, **source)
        live.think(song["id"], True)  # before anybody is given it: it has not arrived yet
        job = asyncio.create_task(
            arrive(song) if sounds(song) or not outside else play(song)
        )  # whoever plays gets them while the rest already have the words
        jobs.add(job)
        job.add_done_callback(jobs.discard)
        return song

    async def seek(request: web.Request, body: dict[str, Any], device: Any) -> dict[str, Any]:
        """The song somebody asks for by what they remember of it, wherever it is. It goes on if they leave.
        A guest (`device`) is told in Basque, as the page they see."""

        def say(spanish: str, basque: str) -> str:
            return spanish if device is None else basque

        asked = words(body.get("words"), 80)
        if len(plain(asked)) < 3:
            raise web.HTTPBadRequest(
                text=say("Escribe el título o algo de la letra", "Idatzi izenburua edo letraren zati bat")
            )
        if device is not None and (len(songs.songs) >= MAX_SONGS or not assistant.enabled):
            raise web.HTTPServiceUnavailable(text="Orain ezin da bilatu.")
        full()
        if (task := seeking.get(plain(asked))) is None:
            try:
                live.seek(device)
            except ValueError as error:
                raise web.HTTPConflict(text=str(error)) from error
            try:
                spend(request)
            except web.HTTPTooManyRequests as error:
                live.unseek(device)
                raise web.HTTPTooManyRequests(
                    text=say(error.text, "Orain ezin da bilatu. Saiatu geroxeago.")
                ) from error
            task = seeking[plain(asked)] = asyncio.create_task(look_outside(asked))
            jobs.add(task)
            task.add_done_callback(lambda done: (jobs.discard(done), seeking.pop(plain(asked), None)))
        try:
            song = await asyncio.shield(task)
        except (ai.AssistantError, TimeoutError) as error:
            log.warning("a song could not be looked for: %s", error)
            live.unseek(device)
            raise web.HTTPServiceUnavailable(
                text=say("No se pudo buscar ahora. Prueba otra vez.", "Orain ezin izan da bilatu. Saiatu berriro.")
            ) from error
        if song is None:
            raise web.HTTPNotFound(
                text=say(
                    f"No encuentro «{asked}». Prueba con el título o con quien la canta.",
                    f"Ez dut «{asked}» aurkitzen. Saiatu izenburuarekin edo abeslariarekin.",
                )
            )
        return song

    async def public_seek(request: web.Request) -> web.Response:
        """{token, device, words}: a song that is not here, looked for outside and added to sing it."""
        _same_origin(request)
        body = await _object(request, 2048)
        if not songs.opens(body.get("token")):
            return closed()
        song = await seek(request, body, str(body.get("device")))
        if not songs.opens(body.get("token")):  # closed meanwhile
            return closed()
        try:
            live.add(body.get("device"), song["id"])
        except ValueError as error:
            raise web.HTTPConflict(text=str(error)) from error
        found = {"id": song["id"], "title": song["title"]}
        return web.json_response({**told(live.public()), "found": found}, headers=PRIVATE)

    async def lead_seek(request: web.Request) -> web.Response:
        """{words}: the same, for whoever leads."""
        await _household(request)
        song = await seek(request, await _object(request, 2048), None)
        live.bring(song["id"])
        found = {"id": song["id"], "title": song["title"]}
        return web.json_response({**leading((await _viewer(request)).person), "found": found}, headers=PRIVATE)

    async def screen(request: web.Request) -> web.Response:
        """The book for a big screen of the house, which needs no token; with the QR for whoever comes in."""
        _same_origin(request)
        if not songs.shared():
            return closed()
        code = segno.make_qr(link(request), error="m").svg_data_uri(scale=8, light="white", border=2)
        return web.json_response({**told(live.screen()), "seen": live.own_version(), "qr": code}, headers=PRIVATE)

    async def screen_live(request: web.Request) -> web.Response:
        _same_origin(request)
        seen = str((await _object(request, 2048)).get("seen") or "")
        busy()
        look_after_tv()
        await live.wait(seen, live.own_version, LOOK_SECONDS)
        if not songs.shared():
            return closed()
        return web.json_response(
            {"ok": True, "build": build, "seen": live.own_version(), "mark": songs.mark(), "live": live.screen()},
            headers=PRIVATE,
        )

    def leading(person: str | None) -> dict[str, Any]:
        pcs = app.get(PCS)
        return {
            "ok": True,
            "seen": live.own_version(),
            "mark": songs.mark(),
            "live": live.own(person),
            "tv": live.tv if pcs is not None and pcs.first() else None,
        }

    async def lead_watch(request: web.Request) -> web.Response:
        """The same for whoever leads, with how many follow and what they ask for."""
        _same_origin(request)
        seen = str((await _object(request, 2048)).get("seen") or "")
        person = (await _viewer(request)).person
        busy()
        leads = (now := live.state) is not None and now["by"] == person
        with (
            live.watching(lambda: request.transport is None or request.transport.is_closing())
            if leads
            else nullcontext()
        ):
            await live.wait(seen, live.own_version, LOOK_SECONDS)
        return web.json_response(leading(person), headers=PRIVATE)

    async def lead(request: web.Request) -> web.Response:
        """{on: true}: lead from now on, opening the link if there is none (`chords`, for once it is over);
        {on: false}: stop. Anything else (live.py) is of who leads: one at a time, so that nobody pulls the song
        from under the rest."""
        await _household(request)
        person = (await _viewer(request)).person
        body = await _object(request, 4096)
        if body.get("on") is True:
            if not songs.chosen():
                raise web.HTTPConflict(text="Elige al menos una canción")
            if not songs.shared():
                songs.open_share(body.get("chords") is True)
                log.info("%s opened the songbook's link for a day", normalize_address(request.remote))
            known = request.app[TOOLBOX].hub.states.get(person) or {}
            name = str((known.get("a") or {}).get("friendly_name") or person.partition(".")[2]).split()[0]
            live.begin(person, name)
            return web.json_response(leading(person), headers=PRIVATE)
        now = live.state
        if now is None:
            raise web.HTTPConflict(text="Ya no se está cantando en directo")
        if now["by"] != person:
            raise web.HTTPForbidden(text=f"Ahora dirige {now['name']}")
        if body.get("on") is False:
            live.end()
        else:
            try:
                live.lead(body)
            except ValueError as error:
                raise web.HTTPConflict(text=str(error)) from error
        return web.json_response(leading(person), headers=PRIVATE)

    def look_after_tv(first: str | None = None, actor: str = "") -> None:
        """Keep the lyrics' picture on the TV for as long as they are there; `first`, the PC to put them on."""
        pcs = app.get(PCS)
        if screens or pcs is None or not (ident := first or pcs.first()):
            return

        async def keep() -> None:
            try:
                if first:
                    live.put_on_tv("opening")
                    await pcs.show_page(ident, SCREEN, actor)
                    live.put_on_tv("on")
                    await asyncio.sleep(SCREEN_SECONDS)
                while await pcs.keep_page(ident, SCREEN):
                    if live.tv != "on":
                        live.put_on_tv("on")
                    await asyncio.sleep(SCREEN_SECONDS)
                if live.tv:
                    live.put_on_tv("")
            except (PcError, HubError) as error:
                log.warning("the songbook could not be put on the TV: %s", error)
                live.put_on_tv("No se pudo abrir en la tele. ¿Está encendido el PC?")

        job = asyncio.create_task(keep())
        screens.add(job)
        job.add_done_callback(screens.discard)

    async def tv(request: web.Request) -> web.Response:
        """{on}: the lyrics on the TV, through its PC, or the TV as it was."""
        await _household(request)
        on = (await _object(request, 1024)).get("on") is not False
        pcs = request.app.get(PCS)
        ident = pcs.first() if pcs is not None else None
        if ident is None:
            raise web.HTTPConflict(text="No hay ningún PC en la tele")
        if on and not songs.shared():
            raise web.HTTPConflict(text="Empieza antes a cantar en directo")
        for job in screens:
            job.cancel()
        await asyncio.gather(*screens, return_exceptions=True)
        screens.clear()
        if on:
            look_after_tv(ident, normalize_address(request.remote))
            await asyncio.sleep(0)  # it says at once that it is on its way
        else:
            live.put_on_tv("")
            try:
                await pcs.back(ident)
            except (PcError, HubError) as error:
                raise web.HTTPConflict(text="No se pudo devolver la tele a como estaba") from error
        return web.json_response(leading((await _viewer(request)).person), headers=PRIVATE)

    app.add_routes(
        [
            web.get(BASE, listing, allow_head=False),
            web.post(BASE, create),
            web.post(f"{BASE}/photos", add_photo),
            web.get(BASE + r"/photos/{photo:[0-9a-f]{24}\.jpg}", photo, allow_head=False),
            web.post(f"{BASE}/read", read_photos),
            web.post(f"{BASE}/seek", seek_new),
            web.get(f"{BASE}/book", book_pages, allow_head=False),
            web.put(f"{BASE}/batches", batch),
            web.put(f"{BASE}/book", set_book),
            web.get(f"{BASE}/book.pdf", book_file, allow_head=False),
            web.get(BASE + r"/book/{page:\d{1,3}}.png", preview, allow_head=False),
            web.get(f"{BASE}/printer", printer_state, allow_head=False),
            web.post(f"{BASE}/printer", print_book),
            web.delete(f"{BASE}/printer", stop_printing),
            web.post(f"{BASE}/share", share),
            web.get(f"{BASE}/share.pdf", poster, allow_head=False),
            web.put(BASE + "/{song:[0-9a-f]{12}}", change),
            web.delete(BASE + "/{song:[0-9a-f]{12}}", remove),
            web.get(BASE + "/{song:[0-9a-f]{12}}/arrangement", rehearsal, allow_head=False),
            web.put(BASE + "/{song:[0-9a-f]{12}}/arrangement", save_rehearsal),
            web.post(BASE + "/{song:[0-9a-f]{12}}/arrangement/generate", generate_rehearsal),
            web.post(BASE + "/{song:[0-9a-f]{12}}/back", bring_back),
            web.post(BASE + "/{song:[0-9a-f]{12}}/read", read_again),
            web.post(BASE + "/{song:[0-9a-f]{12}}/before", go_back),
            web.post(BASE + "/{song:[0-9a-f]{12}}/play", think_again),
            web.post(BASE + "/{song:[0-9a-f]{12}}/chords", look_for_chords),
            web.post(BASE + "/{song:[0-9a-f]{12}}/tips", look_at_tips),
            web.post(BASE + "/{song:[0-9a-f]{12}}/art", set_picture),
            web.post(BASE + "/{song:[0-9a-f]{12}}/audio", look_for_audio),
            web.put(BASE + "/{song:[0-9a-f]{12}}/audio", set_audio),
            web.get("/cancionero", public_page),
            web.get("/cancionero/art/{name:[0-9a-f]{24}(-s)?}.webp", show_picture),
            web.post("/api/songbook", public_book),
            web.post("/api/songbook/live", public_live),
            web.post("/api/songbook/ask", public_ask),
            web.post("/api/songbook/add", public_add),
            web.post("/api/songbook/seek", public_seek),
            web.post(f"{BASE}/screen", screen),
            web.post(f"{BASE}/screen/live", screen_live),
            web.post(f"{BASE}/live", lead),
            web.post(f"{BASE}/live/watch", lead_watch),
            web.post(f"{BASE}/live/tv", tv),
            web.post(f"{BASE}/live/seek", lead_seek),
        ]
    )
    return songs
