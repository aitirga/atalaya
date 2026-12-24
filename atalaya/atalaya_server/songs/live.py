"""Singing together: whoever leads picks the song, and every device with the book open goes to it.

The state is a part of the open link (store.py), so it ends with it and outlives a restart. Each page keeps one
question open and is answered when there is something new (or after a while, to be asked again): nothing to
reconnect when a phone wakes up, and the link's token stays in the body, out of every log. What the guests ask
for with a heart stays in memory. They can also add a song of the house that is not in the book: it is sung with
the rest while this lasts, and the book stays as it was. The chords are only for who leads.
"""

from __future__ import annotations

import asyncio
import contextlib
import re
import secrets
import time
from collections.abc import Callable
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
DEVICE = re.compile(r"[0-9a-f]{16}")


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
        self._here: dict[str, tuple[float, bool]] = {}  # device -> until when it counts, and whether it follows
        self._born = secrets.token_hex(3)
        self._turn = 0  # what everybody sees
        self._own_turn = 0  # what only the house sees at once
        self._news = asyncio.Event()
        songs.watchers.append(self.wake)

    # ---- who waits for what ----------------------------------------------------------------------

    def wake(self) -> None:
        self._news.set()
        self._news = asyncio.Event()

    def close(self) -> None:
        """The server is stopping: nobody is kept waiting."""
        self.closing = True
        self.wake()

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

    # ---- what is sung ------------------------------------------------------------------------------

    @property
    def state(self) -> dict[str, Any] | None:
        share = self.songs.shared()
        return share.get("live") if share else None

    def begin(self, person: str, name: str) -> None:
        """`person` leads, from the start or from where somebody else was."""
        share = self.songs.shared()
        if share is None:
            raise ValueError("Falta el enlace del cancionero")
        fresh = {"song": None, "section": None, "since": 0, "tones": {}, "sung": [], "added": []}
        if not share.get("live"):
            self.asks.clear()
            self._adders.clear()
            self._sought.clear()
        share["live"] = {**fresh, **(share.get("live") or {}), "by": person, "name": name}
        self._changed()

    def end(self) -> None:
        if share := self.songs.shared():
            share.pop("live", None)
        self._changed()

    def lead(self, change: dict[str, Any]) -> None:
        """{song, section, steps, drop, fresh}: any of them. A section or a tone is of the song being sung. A song
        that was not in the list is added to it; `drop` takes one of those out."""
        live = self.state
        if live is None:
            raise ValueError("No hay nadie dirigiendo")
        if "song" in change:
            self._choose(live, change["song"])
        song = self.songs.find(live["song"]) if live["song"] else None
        if "section" in change:
            section = change["section"]
            known = song is not None and _whole(section) and 0 <= section < len(song["sections"])
            live["section"] = section if known else None
        if song and _whole(change.get("steps")):
            steps = max(-MAX_STEPS, min(MAX_STEPS, change["steps"]))
            live["tones"] = {**live["tones"], song["id"]: steps}
        if "drop" in change and change["drop"] != live["song"]:
            self._drop(live, change["drop"])
        if change.get("fresh") is True:
            live["sung"] = []
        self._changed(keep=set(change) != {"section"})  # where they are in it is gone in a moment anyway

    def _choose(self, live: dict[str, Any], ident: Any) -> None:
        if ident is not None and ident not in {song["id"] for song in self.songs.listed()}:
            if ident not in {song["id"] for song in self.songs.ready()}:
                raise ValueError("Esa canción no está en el cancionero")
            live["added"] = [*live.get("added", []), ident]
        before, now = live["song"], self.songs.clock()
        if ident == before:
            return
        if before and now - live["since"] >= SUNG_SECONDS:
            live["sung"] = [*(one for one in live["sung"] if one != before), before]
            self.asks.pop(before, None)
        live.update(song=ident, section=None, since=int(now))

    def ask(self, device: Any, ident: Any, on: bool) -> None:
        """Somebody would like a song, or no longer."""
        if not isinstance(device, str) or not DEVICE.fullmatch(device):
            return
        if ident not in {song["id"] for song in self.songs.listed()}:
            return
        fans = self.asks.setdefault(ident, set())
        if not on:
            fans.discard(device)
            live = self.state
            if live and not fans and self._adders.get(ident) == device and ident not in (live["song"], *live["sung"]):
                self._drop(live, ident)  # who added it thought better of it, and nobody else wants it
                self._changed()
        elif len(fans) < MAX_DEVICES:
            fans.add(device)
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
        if ident not in {song["id"] for song in self.songs.listed()}:
            if sum(1 for one in self._adders.values() if one == device) >= MAX_ADDED:
                raise ValueError(f"Dagoeneko {MAX_ADDED} kantu gehitu dituzu. Utzi baten bat besteentzat.")
            live["added"] = [*live.get("added", []), ident]
            self._adders[ident] = device
            self._changed()
        self.ask(device, ident, True)

    def bring(self, ident: str) -> None:
        """Whoever leads adds a song."""
        live = self.state
        if live is not None and ident not in {song["id"] for song in self.songs.listed()}:
            live["added"] = [*live.get("added", []), ident]
            self._changed()

    def seek(self, device: Any) -> None:
        """Whether one more song may be looked for outside; a phone or, None, whoever leads."""
        if self.state is None:
            raise ValueError("Ya no se está cantando en directo" if device is None else "Zuzeneko saioa amaitu da")
        if device is not None:
            if not isinstance(device, str) or not DEVICE.fullmatch(device):
                raise ValueError("Ezin izan da bilatu")
            if self._sought.count(device) >= MAX_SOUGHT:
                raise ValueError(f"Dagoeneko {MAX_SOUGHT} kantu bilatu dituzu kanpoan. Utzi baten bat besteentzat.")
        if len(self._sought) >= MAX_SOUGHT_ALL:
            raise ValueError(
                "Ya se han buscado muchas canciones fuera en este directo."
                if device is None
                else "Saio honetan kantu asko bilatu dira kanpoan."
            )
        self._sought.append(device or "")

    def think(self, ident: str, on: bool) -> None:
        """The chords of a song are being thought of, or no longer."""
        self.playing = [*(one for one in self.playing if one != ident), *([ident] if on else [])]
        self._own_turn += 1
        self.wake()

    def _drop(self, live: dict[str, Any], ident: Any) -> None:
        live["added"] = [one for one in live.get("added", []) if one != ident]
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
        song = next((one for one in self.songs.listed() if one["id"] == live["song"]), None)
        return {
            "by": live["name"],
            "song": song and song["id"],
            "steps": live["tones"].get(song["id"], 0) if song else 0,
            "sung": live["sung"],
            "asks": self._hearts(),
        }, song

    def public(self) -> dict[str, Any] | None:
        """For whoever holds the link: the section by its place among those they are given."""
        if (live := self.state) is None:
            return None
        told, song = self._told(live)
        shown = self.songs.shown_sections(song, self.songs.gives_chords()) if song else []
        return {**told, "section": shown.index(live["section"]) if live["section"] in shown else None}

    def screen(self) -> dict[str, Any] | None:
        """For the big screen, which also says how many follow."""
        told = self.public()
        return told and {**told, "people": self.people()}

    def own(self, person: str | None) -> dict[str, Any] | None:
        """For the house: the section by its place in the song."""
        if (live := self.state) is None:
            return None
        told, song = self._told(live)
        section = live["section"] if song and (live["section"] or 0) < len(song["sections"]) else None
        return {
            **told,
            "section": section,
            "mine": live["by"] == person,
            "people": self.people(),
            "added": live.get("added", []),
            "playing": self.playing,
        }


def _whole(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)
