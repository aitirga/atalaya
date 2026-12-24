"""The songs, the book made of them and the link to share it, kept in one file (data/songs/songs.json)."""

from __future__ import annotations

import hashlib
import json
import secrets
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any

from .covers import NAMES as COVERS
from .demo import demo_songs
from .music import NOTATIONS, as_sung, clean_song, transpose, words
from .pdf import LAYOUTS, STYLES

SHARE_SECONDS = 24 * 3600
MAX_SONGS = 300
BOOK: dict[str, Any] = {
    "title": "Kantutegia",
    "subtitle": None,  # nobody has written one: "Gabonak" and the year of this Christmas
    "songs": [],
    "layout": "one",
    "style": "navidad",
    "notation": "english",
    "chords": True,
    "mine": False,  # with the chords, the player's own version: the other ones they can play, and the piano's transpose
    "cover": True,
    "cover_art": "alaia",
    "cover_color": True,
    "index": True,
}


# The defaults that changed since a book was first kept: it takes them once, and keeps what is chosen later.
VERSION = 2
CHANGED = ("notation", "cover_art")


def christmas(now: float) -> str:
    """The subtitle of a book without one of its own. In January it is still the Christmas of the year before."""
    day = datetime.fromtimestamp(now)
    return f"Gabonak {day.year - (day.month == 1)}"


class Stale(Exception):
    """The song was changed on another device after this one read it."""


class Songs:
    """`folder` holds songs.json and the photos; without one (the demo) nothing outlives the server."""

    def __init__(self, folder: Path | None, clock: Callable[[], float] = time.time) -> None:
        self.path = folder / "songs.json" if folder else None
        self.clock = clock
        kept = json.loads(self.path.read_text()) if self.path and self.path.exists() else {}
        self.songs: list[dict[str, Any]] = kept.get("songs", [])
        self.book: dict[str, Any] = {**BOOK, "songs": [], **kept.get("book", {})}
        if kept.get("version", 1) < VERSION:
            self.book.update({name: BOOK[name] for name in CHANGED})
        self.share: dict[str, Any] | None = kept.get("share")
        self.watchers: list[Callable[[], None]] = []  # told when anything is saved
        self._marked: str | None = None
        for song in self.songs:
            if song.get("trans"):
                song["trans"] = transpose(song["trans"])
            if song.pop("pending", False):  # the server stopped while it was being read
                song["failed"] = "La lectura se interrumpió. Vuelve a leer la foto."

    @classmethod
    def demo(cls) -> Songs:
        store = cls(None)
        for song in reversed(demo_songs()):
            store.add(song)
        store.songs[2]["doubts"] = ["Segunda estrofa: comprueba el acorde marcado sobre «aita»."]
        store.book["songs"] = [song["id"] for song in store.songs]
        return store

    def save(self) -> None:
        self._marked = None
        self.write()
        for tell in self.watchers:
            tell()

    def write(self) -> None:
        if self.path is None:
            return
        temporary = self.path.with_suffix(".tmp")
        temporary.touch(mode=0o600)
        temporary.write_text(
            json.dumps(
                {"version": VERSION, "songs": self.songs, "book": self.book, "share": self.share}, ensure_ascii=False
            )
        )
        temporary.replace(self.path)

    # ---- songs ---------------------------------------------------------------------------------

    def find(self, ident: str) -> dict[str, Any] | None:
        return next((song for song in self.songs if song["id"] == ident), None)

    def add(
        self, song: Any, *, photos: list[str] | None = None, after: str | None = None, **state: Any
    ) -> dict[str, Any]:
        """A new song, the newest first or right after another from the same photo; it goes into the book too."""
        kept = {
            "id": secrets.token_hex(6),
            "rev": 1,
            "changed": int(self.clock()),
            "photos": photos or [],
            "doubts": [],
            **clean_song(song),
            **state,
        }
        place = next((i + 1 for i, other in enumerate(self.songs) if other["id"] == after), 0)
        self.songs.insert(place, kept)
        if kept["id"] not in self.book["songs"]:
            self.book["songs"] = [*self.book["songs"], kept["id"]]
        self.save()
        return kept

    def change(self, song: dict[str, Any], raw: Any, rev: Any, save: Any = None) -> dict[str, Any]:
        """What the editor sends; refused when the song changed elsewhere since that editor read it. `save` names
        this one, so that an editor whose answer got lost knows its own change when it is refused."""
        if rev != song["rev"]:
            raise Stale
        song.update(clean_song(raw), rev=song["rev"] + 1, changed=int(self.clock()))
        if isinstance(raw, dict) and isinstance(raw.get("doubts"), list):
            song["doubts"] = [text for doubt in raw["doubts"][:8] if (text := words(doubt, 200))]
        song["save"] = words(save, 40)
        song.pop("failed", None)
        self.save()
        return song

    def remove(self, song: dict[str, Any]) -> list[str]:
        """Take a song away; returns the photos no other song uses."""
        self.songs.remove(song)
        self.book["songs"] = [ident for ident in self.book["songs"] if ident != song["id"]]
        self.save()
        return [photo for photo in song["photos"] if photo not in self.used_photos()]

    def used_photos(self) -> set[str]:
        return {photo for song in self.songs for photo in song["photos"]}

    # ---- the book ------------------------------------------------------------------------------

    def set_book(self, raw: dict[str, Any]) -> None:
        book = dict(self.book)
        for name, choices in (("layout", LAYOUTS), ("style", STYLES), ("notation", NOTATIONS), ("cover_art", COVERS)):
            if raw.get(name) in choices:
                book[name] = raw[name]
        for name in ("chords", "mine", "cover", "cover_color", "index"):
            if isinstance(raw.get(name), bool):
                book[name] = raw[name]
        if "title" in raw:
            book["title"] = words(raw["title"], 80) or BOOK["title"]
        if "subtitle" in raw:
            subtitle = words(raw["subtitle"], 100)  # emptied, it has none; back to the usual one, its year moves on
            book["subtitle"] = None if subtitle == christmas(self.clock()) else subtitle
        if isinstance(raw.get("songs"), list):
            known = {song["id"] for song in self.songs}
            book["songs"] = [ident for ident in dict.fromkeys(map(str, raw["songs"])) if ident in known]
        # What the page changes, one thing at a time: it may not know yet of a song still being read.
        if isinstance(raw.get("order"), list):
            order = [ident for ident in dict.fromkeys(map(str, raw["order"])) if ident in book["songs"]]
            book["songs"] = [*order, *(ident for ident in book["songs"] if ident not in order)]
        if isinstance(raw.get("add"), list):
            more = [ident for ident in dict.fromkeys(map(str, raw["add"])) if self.find(ident)]
            book["songs"] = [*book["songs"], *(ident for ident in more if ident not in book["songs"])]
        if isinstance(raw.get("drop"), str):
            book["songs"] = [ident for ident in book["songs"] if ident != raw["drop"]]
        self.book = book
        self.save()

    def current(self) -> dict[str, Any]:
        """The book as it is shown and printed, with the subtitle it has today."""
        subtitle = self.book["subtitle"]
        return {**self.book, "subtitle": christmas(self.clock()) if subtitle is None else subtitle}

    def chosen(self) -> list[dict[str, Any]]:
        """The book's songs in its order, those that can be printed."""
        found = [self.find(ident) for ident in self.book["songs"]]
        return [song for song in found if song and not song.get("pending") and song["sections"]]

    # ---- the link ------------------------------------------------------------------------------

    def open_share(self, chords: bool) -> None:
        """A new link for a day; the one before stops working. Whoever was leading still leads."""
        now = int(self.clock())
        live = (self.share or {}).get("live")
        self.share = {"token": secrets.token_urlsafe(24), "end": now + SHARE_SECONDS, "chords": chords}
        if live:
            self.share["live"] = live
        self.save()

    def close_share(self) -> None:
        self.share = None
        self.save()

    def shared(self) -> dict[str, Any] | None:
        """The link that works now; one whose day is over is forgotten."""
        if self.share and self.clock() >= self.share["end"]:
            self.close_share()
        return self.share

    def opens(self, token: Any) -> bool:
        """Whether this is the token of the link that works now."""
        share = self.shared()
        return (
            bool(share) and isinstance(token, str) and token.isascii() and secrets.compare_digest(share["token"], token)
        )

    def shown_sections(self, song: dict[str, Any], chords: bool) -> list[int]:
        """Which of its sections somebody outside is given."""
        return [i for i, section in enumerate(song["sections"]) if as_sung(section, chords)]

    def mark(self) -> str:
        """A name for exactly what the link shows now: it changes when any of it does."""
        share = self.shared()
        if self._marked is None:
            told = json.dumps(self.read_shared(), sort_keys=True) if share else ""
            self._marked = hashlib.sha256(told.encode()).hexdigest()[:12]
        return self._marked

    def read_shared(self) -> dict[str, Any] | None:
        """The book as whoever holds the link sees it, as it is now: no photos, no notes, nothing else."""
        share = self.shared()
        if share is None:
            return None
        songs = [
            {"key": song.get("key", ""), **{name: song[name] for name in ("id", "title", "author", "sections")}}
            for song in self.chosen()
        ]
        for song in songs:
            sections = [as_sung(section, share["chords"]) for section in song["sections"]]
            song["sections"] = [section for section in sections if section]
        return {
            "title": self.book["title"],
            "subtitle": self.current()["subtitle"],
            "art": self.book["cover_art"],
            "notation": self.book["notation"],
            "chords": share["chords"],
            "end": share["end"],
            "songs": songs,
        }
