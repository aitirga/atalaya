"""Singing together: whoever leads picks the song, and every device with the book open goes to it.

The state is a part of the open link (store.py), so it ends with it and outlives a restart. Each page keeps one
question open and is answered when there is something new (or after a while, to be asked again): nothing to
reconnect when a phone wakes up, and the link's token stays in the body, out of every log. What the guests ask
for with a heart stays in memory. They can also add a song of the house that is not in the book: it is sung with
the rest while this lasts, and the book stays as it was. The chords are only for who leads.

What they ask for waits (`wanted`) until whoever leads says yes, and it goes to the `queue`, or `no`. A song that had
to be looked for, or given chords, `arrives` when it can be played: whoever leads is told on the page or, when they
are not looking at it, on their phone.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import secrets
import time
from collections.abc import Callable, Iterator
from typing import Any

from .store import Songs

WAIT_SECONDS = 25.0
LOOK_SECONDS = 5.0  # how often the house looks again at how many follow
GONE_SECONDS = 12.0  # without asking again, a phone is no longer here
SUNG_SECONDS = 45  # less than this and the song was only passed by
MAX_WAITING = 400
MAX_DEVICES = 500
MAX_STEPS = 11
MAX_ADDED = 8  # songs one phone can add
MAX_SOUGHT = 4  # songs one phone can have looked for outside, which costs a little
MAX_SOUGHT_ALL = 30
MAX_TRAIL = 30  # songs one can go back through
GLANCE_SECONDS = 3.0  # between one question and the next, whoever leads is still looking
MARKS_PARTS = False  # nobody taps the part being sung for now: the screens show the whole song
DEVICE = re.compile(r"[0-9a-f]{16}")

# What is kept of a session. Its lists are never changed, but put anew.
FRESH: dict[str, Any] = {
    "session": "",  # its name, so that a phone forgets what it asked for in another
    "song": None,
    "section": None,
    "since": 0,
    "tones": {},
    "sung": [],
    "added": [],  # songs that are not of the book
    "wanted": [],  # asked for, with nothing said yet
    "queue": [],  # what comes next, in its order
    "no": [],  # not today
    "trail": [],  # the songs before this one
    "place": None,  # how far the book has gone, whatever the queue has put in between
}


class Live:
    def __init__(self, songs: Songs, ticks: Callable[[], float] = time.monotonic) -> None:
        self.songs = songs
        self.ticks = ticks
        self.tv = ""  # "opening", "on", or what went wrong
        self.closing = False
        self.waiting = 0
        self.asks: dict[str, set[str]] = {}  # song -> the devices that would like it
        self._adders: dict[str, str] = {}  # song added -> the device that did
        self._sought: list[str] = []  # who had a song looked for outside, once for each
        self.playing: list[str] = []  # songs whose chords are being thought of
        self.tell: Callable[[str], None] = lambda _ident: None  # that a song has arrived, to who is not looking
        self._arrived: list[str] = []
        self._eyes: list[Callable[[], bool]] = []  # the pages of who leads that wait for news: whether each is gone
        self._looked = float("-inf")
        self._here: dict[str, tuple[float, bool]] = {}  # device -> until when it counts, and whether it follows
        self._born = secrets.token_hex(3)
        self._turn = 0  # what everybody sees
        self._own_turn = 0  # what only the house sees at once
        self._news = asyncio.Event()
        songs.watchers.append(self.wake)
        self._remember()

    # ---- who waits for what ----------------------------------------------------------------------

    def wake(self) -> None:
        self._news.set()
        self._news = asyncio.Event()

    def close(self) -> None:
        """The server is stopping: nobody is kept waiting, and what was asked for is still asked for when it is back."""
        self.closing = True
        if (share := self.songs.shared()) and share.get("live"):
            share["party"] = {
                "asks": {ident: sorted(fans) for ident, fans in self.asks.items() if fans},
                "adders": self._adders,
                "sought": self._sought,
                "arrived": self._arrived,
            }
            self.songs.write()
        self.wake()

    def _remember(self) -> None:
        party = (self.songs.share or {}).pop("party", None)
        if party and self.state:
            self.asks = {ident: set(fans) for ident, fans in party["asks"].items()}
            self._adders, self._sought, self._arrived = party["adders"], party["sought"], party["arrived"]

    def version(self) -> str:
        return f"{self._born}.{self._turn}.{self.songs.mark()}"

    def own_version(self) -> str:
        return f"{self.version()}.{self._own_turn}.{self.people()}"

    async def wait(self, seen: str, version: Callable[[], str], step: float = WAIT_SECONDS) -> None:
        """Until there is something newer than `seen`, or it is time to ask again."""
        end = self.ticks() + WAIT_SECONDS
        self.waiting += 1
        try:
            while not self.closing and version() == seen and (left := end - self.ticks()) > 0:
                with contextlib.suppress(TimeoutError):
                    async with asyncio.timeout(min(left, step)):
                        await self._news.wait()
        finally:
            self.waiting -= 1

    def here(self, device: Any, follows: bool, seconds: float) -> None:
        if not isinstance(device, str) or not DEVICE.fullmatch(device):
            return
        now = self.ticks()
        if len(self._here) >= MAX_DEVICES:
            self._here = {one: kept for one, kept in self._here.items() if kept[0] > now}
        if device in self._here or len(self._here) < MAX_DEVICES:
            self._here[device] = (now + seconds, follows)

    def people(self) -> int:
        now = self.ticks()
        return sum(1 for until, follows in self._here.values() if follows and until > now)

    @contextlib.contextmanager
    def watching(self, gone: Callable[[], bool]) -> Iterator[None]:
        """Whoever leads has the page in front of them, until it is `gone`."""
        self._eyes.append(gone)
        try:
            yield
        finally:
            self._eyes.remove(gone)
            if not gone():
                self._looked = self.ticks()

    def watched(self) -> bool:
        return self.ticks() - self._looked < GLANCE_SECONDS or any(not gone() for gone in self._eyes)

    # ---- what is sung ------------------------------------------------------------------------------

    @property
    def state(self) -> dict[str, Any] | None:
        share = self.songs.shared()
        if not share or not (live := share.get("live")):
            return None
        for name, value in FRESH.items():  # one begun before there was a queue
            live.setdefault(name, value)
        return live

    def begin(self, person: str, name: str) -> None:
        """`person` leads, from the start or from where somebody else was."""
        share = self.songs.shared()
        if share is None:
            raise ValueError("Falta el enlace del cancionero")
        if not share.get("live"):
            self.asks.clear()
            self._adders.clear()
            self._sought.clear()
            self._arrived.clear()
        share["live"] = {
            **FRESH,
            "session": secrets.token_hex(3),
            **(share.get("live") or {}),
            "by": person,
            "name": name,
        }
        self._changed()

    def end(self) -> None:
        if share := self.songs.shared():
            share.pop("live", None)
        self._changed()

    def lead(self, change: dict[str, Any]) -> None:
        """Any of them: {song} sings one, or none, and {back} the one before. {section, steps} are of the song being
        sung. {yes} puts a song in the queue, `first` or the last; {no} is not today; {out} only takes it from the
        queue and {order} puts it in another. {fresh} forgets what has been sung and refused."""
        live = self.state
        if live is None:
            raise ValueError("No hay nadie dirigiendo")
        if "song" in change:
            self._choose(live, change["song"])
        elif change.get("back") is True:
            self._back(live)
        song = self.songs.find(live["song"]) if live["song"] else None
        if "section" in change:
            section = change["section"]
            known = MARKS_PARTS and song is not None and _whole(section) and 0 <= section < len(song["sections"])
            live["section"] = section if known else None
        if song and _whole(change.get("steps")):
            steps = max(-MAX_STEPS, min(MAX_STEPS, change["steps"]))
            live["tones"] = {**live["tones"], song["id"]: steps}
        if "yes" in change:
            self._accept(live, change["yes"], change.get("first") is True)
        if "no" in change:
            self._refuse(live, change["no"])
        if "out" in change:
            live["queue"] = _without(live["queue"], change["out"])
        if isinstance(change.get("order"), list):
            order = [ident for ident in dict.fromkeys(map(str, change["order"])) if ident in live["queue"]]
            live["queue"] = [*order, *(ident for ident in live["queue"] if ident not in order)]
        if change.get("fresh") is True:
            live.update(sung=[], no=[])
        self._changed(keep=set(change) != {"section"})  # where they are in it is gone in a moment anyway

    def _choose(self, live: dict[str, Any], ident: Any) -> None:
        if ident is not None:
            self._bring(live, ident)
        before = live["song"]
        if ident == before:
            return
        if ident not in live["queue"] and ident in self.songs.book["songs"]:
            live["place"] = ident
        if before:
            live["trail"] = [*live["trail"], before][-MAX_TRAIL:]
        self._sing(live, ident)

    def _back(self, live: dict[str, Any]) -> None:
        """To the song before; the one left waits its turn again, unless it was sung."""
        listed = {song["id"] for song in self.songs.listed()}
        trail = [ident for ident in live["trail"] if ident in listed and ident != live["song"]]
        if not trail:
            return
        left = live["song"]
        live["trail"] = trail[:-1]
        self._sing(live, trail[-1])
        if left and left not in live["sung"]:
            live["queue"] = [left, *live["queue"]]

    def _bring(self, live: dict[str, Any], ident: Any) -> None:
        """A song of the house, whether it was in the list or not."""
        if ident not in {song["id"] for song in self.songs.listed()}:
            if ident not in {song["id"] for song in self.songs.ready()}:
                raise ValueError("Esa canción no está en el cancionero")
            live["added"] = [*live["added"], ident]

    def _sing(self, live: dict[str, Any], ident: str | None) -> None:
        before, now = live["song"], self.songs.clock()
        if before and now - live["since"] >= SUNG_SECONDS:
            live["sung"] = [*(one for one in live["sung"] if one != before), before]
            self.asks.pop(before, None)
        self._settle(live, ident)
        live.update(song=ident, section=None, since=int(now))

    def _settle(self, live: dict[str, Any], ident: Any) -> None:
        """Something is said of a song: it no longer waits for it."""
        for name in ("wanted", "queue", "no"):
            live[name] = _without(live[name], ident)

    def _accept(self, live: dict[str, Any], ident: Any, first: bool) -> None:
        self._bring(live, ident)
        self._settle(live, ident)
        if ident != live["song"]:
            live["queue"] = [ident, *live["queue"]] if first else [*live["queue"], ident]

    def _refuse(self, live: dict[str, Any], ident: Any) -> None:
        """Not today: one that is not of the book also leaves the list."""
        if self.songs.find(ident) is None:
            return
        self._settle(live, ident)
        if ident != live["song"]:
            live["no"] = [*live["no"], ident]
            self._drop(live, ident)

    def _next(self, live: dict[str, Any], listed: set[str]) -> str | None:
        """The queue goes first, but for a song whose chords are not here yet; then the book, from where it was."""
        for ident in live["queue"]:
            if ident in listed and ident not in self.playing:
                return ident
        book = [song["id"] for song in self.songs.chosen()]
        start = book.index(live["place"]) + 1 if live["place"] in book else 0
        done = {live["song"], *live["sung"], *live["no"]}
        return next((ident for ident in (*book[start:], *book[:start]) if ident not in done), None)

    def ask(self, device: Any, ident: Any, on: bool) -> None:
        """Somebody would like a song, or no longer."""
        if not isinstance(device, str) or not DEVICE.fullmatch(device):
            return
        if ident not in {song["id"] for song in self.songs.listed()}:
            return
        live = self.state
        fans = self.asks.setdefault(ident, set())
        if not on:
            fans.discard(device)
            if live and not fans and ident in live["wanted"]:
                live["wanted"] = _without(live["wanted"], ident)
                if self._adders.get(ident) == device:
                    self._drop(live, ident)  # who added it thought better of it, and nobody else wants it
                self._changed()
        elif len(fans) < MAX_DEVICES:
            fans.add(device)
            if live and ident not in (live["song"], *live["wanted"], *live["queue"], *live["no"]):
                live["wanted"] = [*live["wanted"], ident]
                self.songs.write()
        self._own_turn += 1  # the other phones hear of it when they next ask: a party of hearts is a lot of asking
        self.wake()

    def add(self, device: Any, ident: Any) -> None:
        """Somebody adds a song that was not in the list, which is also asking for it. Guests are told in Basque."""
        live = self.state
        if live is None:
            raise ValueError("Zuzeneko saioa amaitu da")
        if not isinstance(device, str) or not DEVICE.fullmatch(device):
            raise ValueError("Ezin izan da gehitu")
        if ident not in {song["id"] for song in self.songs.ready()}:
            raise ValueError("Kantu hori ez dago jada")
        if ident in live["no"]:
            raise ValueError("Kantu hori oraingoz ez da abestuko.")
        if ident not in {song["id"] for song in self.songs.listed()}:
            if sum(1 for one in self._adders.values() if one == device) >= MAX_ADDED:
                raise ValueError(f"Dagoeneko {MAX_ADDED} kantu gehitu dituzu. Utzi baten bat besteentzat.")
            live["added"] = [*live["added"], ident]
            self._adders[ident] = device
            self._changed()
            self.ask(device, ident, True)
            self.arrive(ident)
        else:
            self.ask(device, ident, True)

    def bring(self, ident: str) -> None:
        """Whoever leads looked for a song: it is to sing it."""
        live = self.state
        if live is not None and ident not in (live["song"], *live["queue"]):
            self._accept(live, ident, first=False)
            self._changed()

    def arrive(self, ident: str) -> None:
        """A song that was not in the list can be played now, if nothing of it is on its way."""
        live = self.state
        if live is None or ident in self._arrived or ident in self.playing:
            return
        if ident not in live["added"] or ident not in (*live["wanted"], *live["queue"]):
            return
        self._arrived.append(ident)
        self._changed(keep=False)
        if not self.watched():
            self.tell(ident)

    def seek(self, device: Any) -> None:
        """Whether one more song may be looked for outside; a phone or, None, whoever leads."""
        if self.state is None:
            raise ValueError("Ya no se está cantando en directo" if device is None else "Zuzeneko saioa amaitu da")
        if device is not None:
            if not isinstance(device, str) or not DEVICE.fullmatch(device):
                raise ValueError("Ezin izan da bilatu")
            if sum(1 for one in self._adders.values() if one == device) >= MAX_ADDED:  # it could not be added
                raise ValueError(f"Dagoeneko {MAX_ADDED} kantu gehitu dituzu. Utzi baten bat besteentzat.")
            if self._sought.count(device) >= MAX_SOUGHT:
                raise ValueError(f"Dagoeneko {MAX_SOUGHT} kantu bilatu dituzu kanpoan. Utzi baten bat besteentzat.")
        if len(self._sought) >= MAX_SOUGHT_ALL:
            raise ValueError(
                "Ya se han buscado muchas canciones fuera en este directo."
                if device is None
                else "Saio honetan kantu asko bilatu dira kanpoan."
            )
        self._sought.append(device or "")

    def unseek(self, device: Any) -> None:
        """It could not be looked for: it does not count."""
        if (device or "") in self._sought:
            self._sought.remove(device or "")

    def think(self, ident: str, on: bool) -> None:
        """The chords of a song are being thought of, or no longer."""
        was = ident in self.playing
        self.playing = [*_without(self.playing, ident), *([ident] if on else [])]
        self._own_turn += 1
        self.wake()
        if was and not on:
            self.arrive(ident)

    def _drop(self, live: dict[str, Any], ident: Any) -> None:
        live["added"] = _without(live["added"], ident)
        self._adders.pop(ident, None)
        self.asks.pop(ident, None)

    def put_on_tv(self, state: str) -> None:
        self.tv = state
        self._own_turn += 1
        self.wake()

    def _changed(self, keep: bool = True) -> None:
        self._turn += 1
        if keep:
            self.songs.remark()
            self.songs.write()
        self.wake()

    # ---- as it is told -----------------------------------------------------------------------------

    def _hearts(self) -> dict[str, int]:
        return {ident: len(fans) for ident, fans in self.asks.items() if fans and self.songs.find(ident)}

    def _told(self, live: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any] | None]:
        listed = {one["id"]: one for one in self.songs.listed()}
        song = listed.get(live["song"])
        waiting = {*live["wanted"], *live["queue"]}
        return {
            "session": live["session"],
            "by": live["name"],
            "song": song and song["id"],
            "steps": live["tones"].get(song["id"], 0) if song else 0,
            "sung": live["sung"],
            "asks": self._hearts(),
            "queue": [ident for ident in live["queue"] if ident in listed],
            "no": live["no"],
            "making": [ident for ident in self.playing if ident in waiting],
            "next": self._next(live, set(listed)),
        }, song

    def public(self) -> dict[str, Any] | None:
        """For whoever holds the link: the section by its place among those they are given."""
        if (live := self.state) is None:
            return None
        told, song = self._told(live)
        shown = self.songs.shown_sections(song, self.songs.gives_chords()) if song else []
        return {**told, "section": shown.index(live["section"]) if MARKS_PARTS and live["section"] in shown else None}

    def screen(self) -> dict[str, Any] | None:
        """For the big screen, which also says how many follow."""
        told = self.public()
        return told and {**told, "people": self.people()}

    def own(self, person: str | None) -> dict[str, Any] | None:
        """For the house: the section by its place in the song."""
        if (live := self.state) is None:
            return None
        told, song = self._told(live)
        section = live["section"] if MARKS_PARTS and song and (live["section"] or 0) < len(song["sections"]) else None
        return {
            **told,
            "section": section,
            "mine": live["by"] == person,
            "people": self.people(),
            "added": live["added"],
            "tones": live["tones"],
            "wanted": live["wanted"],
            "trail": live["trail"],
            "arrived": self._arrived,
            "playing": self.playing,
        }


def _without(idents: list[str], ident: Any) -> list[str]:
    return [one for one in idents if one != ident]


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
