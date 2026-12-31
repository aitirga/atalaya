"""The songs, the book made of them and the link to share it, kept in one file (data/songs/songs.json)."""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import random
import secrets
import shutil
import time
from collections.abc import Callable
from datetime import datetime
from pathlib import Path
from typing import Any, Self

from . import batches
from .covers import NAMES as COVERS
from .demo import demo_songs
from .music import NOTATIONS, as_sung, by_title, clean_song, plain, respell, shift_chord, sounds, transpose, words
from .pdf import LAYOUTS, STYLES
from .sources import source_of

SHARE_SECONDS = 24 * 3600
MAX_SONGS = 300
TRASH_SECONDS = 30 * 24 * 3600  # how long a song deleted can be brought back
MAX_TRASH = 40
COPIES = 10  # days of which a copy of everything is kept
AS_IT_WAS = ("title", "author", "key", "capo", "trans", "sections", "doubts", "guess", "rough", "source")
BOOK: dict[str, Any] = {
    "title": "Kantutegia",
    "subtitle": None,  # nobody has written one: "Gabonak" and the year of this Christmas
    "songs": [],
    "sort": "hand",  # as they were put; or by itself, also the ones that come later (SORTS)
    "layout": "one",
    "style": "navidad",
    "notation": "english",
    "chords": True,
    "mine": False,  # with the chords, the player's own version: the other ones they can play, and the piano's transpose
    "again": True,  # with the chords, what is sung again is written out each time; if not, only named
    "cover": True,
    "cover_art": "alaia",
    "cover_color": True,
    "index": True,
    "index_az": False,  # the index by title, whatever the order of the songs
}
SORTS = ("hand", "title", "author", "sheets", "random")


# The defaults that changed since a book was first kept: it takes them once, and keeps what is chosen later.
VERSION = 4
CHANGED = ("notation", "cover_art")


def christmas(now: float) -> str:
    """The subtitle of a book without one of its own. In January it is still the Christmas of the year before."""
    day = datetime.fromtimestamp(now)
    return f"Gabonak {day.year - (day.month == 1)}"


log = logging.getLogger("atalaya")


class Stale(Exception):
    """The song was changed on another device after this one read it."""


def first_words(song: dict[str, Any]) -> str:
    return next((line["text"] for section in song["sections"] for line in section["lines"] if line["text"]), "")[:80]


def runs(song: dict[str, Any], length: int = 6) -> set[str]:
    """Every six letters in a row of its words: the same song has most of them, even written in another spelling."""
    found = set()
    for section in song["sections"]:
        text = "".join(one for line in section["lines"] for one in plain(line["text"]) if one.isalnum())
        found.update(text[i : i + length] for i in range(len(text) - length + 1))
    return found


ASKED = "Pedidas en directo"


def alike(one: set[str], other: set[str]) -> bool:
    """Of 57 real songs the repeated ones shared from 71 % up, and the rest 10 % at most."""
    least = min(len(one), len(other))
    return least >= 30 and len(one & other) >= 0.45 * least


def fullest_first(group: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """By their chords, which count double unless the AI thought of them, and their words; the one that was here
    before if it is a tie."""
    lines = {song["id"]: [line for section in song["sections"] for line in section["lines"]] for song in group}
    chords = {ident: sum(len(line["chords"]) for line in found) for ident, found in lines.items()}
    chords.update({song["id"]: 0 for song in group if song.get("guess")})
    letters = {ident: sum(len(line["text"]) for line in found) for ident, found in lines.items()}
    most, longest = max(chords.values()) or 1, max(letters.values()) or 1

    def full(song: dict[str, Any]) -> float:
        return round(2 * chords[song["id"]] / most + letters[song["id"]] / longest, 1)

    return sorted(group, key=lambda song: (-full(song), group.index(song) * -1))  # the newest are first in the list


class Songs:
    """`folder` holds songs.json and the photos; without one (the demo) nothing outlives the server."""

    def __init__(self, folder: Path | None, clock: Callable[[], float] = time.time) -> None:
        self.path = folder / "songs.json" if folder else None
        self.clock = clock
        self._copied = ""  # the day of the last copy
        kept = self._read()
        self.songs: list[dict[str, Any]] = kept.get("songs", [])
        self.trash: list[dict[str, Any]] = kept.get("trash", [])  # { song, gone, place, book }, the last one first
        # Rehearsals have their own revisions. They never enter a sheet, the printed book or a public QR.
        self.arrangements: dict[str, Any] = kept.get("arrangements", {})
        self.before: dict[str, Any] = kept.get("before", {})  # song -> { at, song }: as it was when read again
        self.book: dict[str, Any] = {**BOOK, "songs": [], **kept.get("book", {})}
        if kept.get("version", 1) < 2:
            self.book.update({name: BOOK[name] for name in CHANGED})
        self.share: dict[str, Any] | None = kept.get("share")
        self.marks: dict[str, Any] = kept.get("batches", {})  # what somebody put right of them (batches.py)
        self._batches: tuple[Any, list[dict[str, Any]]] = (None, [])
        self.watchers: list[Callable[[], None]] = []  # told when anything is saved
        self._marked: str | None = None
        for song in (*self.songs, *(one["song"] for one in self.trash)):
            if song.get("trans"):
                song["trans"] = transpose(song["trans"])
            if song.pop("pending", False):  # the server stopped while it was being read
                song["failed"] = "La lectura se interrumpió. Vuelve a leer la foto."
        for song in (*self.songs, *(one["song"] for one in self.trash), *(one["song"] for one in self.before.values())):
            respell(song)
        for one in self.arrangements.values():
            for part in (one.get("arrangement") or {}).get("parts", ()):
                part["bars"] = [[shift_chord(chord, 0) for chord in bar] for bar in part["bars"]]
        self._runs: dict[str, tuple[int, set[str]]] = {}  # song -> its letters as they were at a revision
        self._twins: tuple[Any, list[list[dict[str, Any]]]] = (None, [])
        removed = 0
        for song in (*self.songs, *(one["song"] for one in self.trash)):
            if self._remove_guess(song):
                song["rev"] += 1
                removed += 1
        for entry in self.before.values():
            removed += self._remove_guess(entry["song"])
        if kept.get("version", VERSION) < 3:
            self.keep_best()
        if removed:
            self.write()  # also makes the daily safety copy
            log.info("Removed %d unreviewed chord proposals", removed)

    @staticmethod
    def _remove_guess(song: dict[str, Any]) -> bool:
        """Only unreviewed generated arrangements carry guess. A user save already clears it."""
        if not song.get("guess"):
            return False
        for name in ("guess", "rough", "save", "offered"):
            song.pop(name, None)
        if not song.get("source"):
            song["key"] = ""
            for part in song["sections"]:
                for line in part["lines"]:
                    line["chords"] = [one for one in line["chords"] if one.get("mine")]
                    line.pop("rep", None)
        return True

    @classmethod
    def demo(cls) -> Self:
        store = cls(None)
        for song in reversed(demo_songs()):
            store.add(song)
        store.songs[2]["doubts"] = ["Segunda estrofa: comprueba el acorde marcado sobre «aita»."]
        store.book["songs"] = [song["id"] for song in store.songs]
        return store

    def save(self) -> None:
        self._marked = None
        self.arrange()
        self.write()
        for tell in self.watchers:
            tell()

    def arrange(self) -> None:
        """The book's songs in the order it keeps by itself. At random they were shuffled once: they stay so."""
        keys: dict[str, Callable[[dict[str, Any]], Any]] = {
            "title": by_title,
            "author": lambda song: (not song["author"], plain(song["author"]), by_title(song)),
            "sheets": lambda song: (song.get("came", 0), song.get("place") or 0, -places[song["id"]]),
        }
        if key := keys.get(self.book["sort"]):
            places = {song["id"]: i for i, song in enumerate(self.songs)}
            found = [song for ident in self.book["songs"] if (song := self.find(ident))]
            self.book["songs"] = [song["id"] for song in sorted(found, key=key)]

    def _read(self) -> dict[str, Any]:
        """What was kept. If it cannot be read, the last copy that can: a songbook is hours of somebody's work, and
        the rest of the house has to start all the same."""
        if self.path is None or not self.path.exists():
            return {}
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError) as error:
            log.error("the songbook cannot be read, its last copy is used: %s", error)
        with contextlib.suppress(OSError):
            self.path.replace(self.path.with_suffix(".broken"))
        for copy in sorted(self.path.parent.glob("copies/songs-*.json"), reverse=True):
            with contextlib.suppress(OSError, ValueError):
                return json.loads(copy.read_text())
        return {}

    def _copy(self) -> None:
        """Once a day, everything as it was before its first change."""
        day = datetime.fromtimestamp(self.clock()).strftime("%Y-%m-%d")
        if self.path is None or self._copied == day or not self.path.exists():
            return
        self._copied = day
        folder = self.path.parent / "copies"
        copy = folder / f"songs-{day}.json"
        try:
            folder.mkdir(exist_ok=True)
            if not copy.exists():
                shutil.copy2(self.path, copy)
            for old in sorted(folder.glob("songs-*.json"))[:-COPIES]:
                old.unlink()
        except OSError as error:
            log.warning("the songbook could not be copied: %s", error)

    def write(self) -> None:
        if self.path is None:
            return
        self._copy()
        temporary = self.path.with_suffix(".tmp")
        temporary.touch(mode=0o600)
        temporary.write_text(
            json.dumps(
                {
                    "version": VERSION,
                    "songs": self.songs,
                    "book": self.book,
                    "share": self.share,
                    "batches": self.marks,
                    "trash": self.trash,
                    "before": self.before,
                    "arrangements": self.arrangements,
                },
                ensure_ascii=False,
            )
        )
        temporary.replace(self.path)

    # ---- songs ---------------------------------------------------------------------------------

    def find(self, ident: str) -> dict[str, Any] | None:
        return next((song for song in self.songs if song["id"] == ident), None)

    def rehearsal(self, ident: str) -> dict[str, Any]:
        return self.arrangements.get(ident, {"rev": 0, "arrangement": None})

    def rehearse(self, ident: str, rev: int, edition: dict[str, Any]) -> dict[str, Any]:
        previous = self.rehearsal(ident)
        if previous["arrangement"] == edition:
            return previous  # an answer may have been lost
        if previous["rev"] != rev:
            raise Stale
        self.arrangements[ident] = {"rev": rev + 1, "arrangement": edition}
        try:
            self.write()  # the public book and its listeners have not changed
        except OSError:
            if rev:
                self.arrangements[ident] = previous
            else:
                del self.arrangements[ident]
            raise
        return self.arrangements[ident]

    def add(
        self,
        song: Any,
        *,
        photos: list[str] | None = None,
        after: str | None = None,
        book: bool = True,
        **state: Any,
    ) -> dict[str, Any]:
        """A new song, the newest first or right after another from the same photo; it goes into the `book` too."""
        kept = {
            "id": secrets.token_hex(6),
            "rev": 1,
            "changed": int(self.clock()),
            "came": int(self.clock()),
            "photos": photos or [],
            "doubts": [],
            **clean_song(song),
            **state,
        }
        place = next((i + 1 for i, other in enumerate(self.songs) if other["id"] == after), 0)
        self.songs.insert(place, kept)
        if book:
            self.book["songs"] = [*self.book["songs"], kept["id"]]
        self.save()
        return kept

    def change(self, song: dict[str, Any], raw: Any, rev: Any, save: Any = None) -> dict[str, Any]:
        """What the editor sends; refused when the song changed elsewhere since that editor read it. `save` names
        this one, so that an editor whose answer got lost knows its own change when it is refused."""
        if rev != song["rev"]:
            raise Stale
        had_chords = sounds(song)
        song.update(clean_song(raw), rev=song["rev"] + 1, changed=int(self.clock()))
        if isinstance(raw, dict) and isinstance(raw.get("doubts"), list):
            song["doubts"] = [text for doubt in raw["doubts"][:8] if (text := words(doubt, 200))]
        song["save"] = words(save, 40)
        song.pop("failed", None)
        for name in ("guess", "rough"):  # its chords are somebody's now
            song.pop(name, None)
        if isinstance(raw, dict) and "source" in raw:  # an editor of before says nothing of it
            self.credit(song, raw["source"])
        if not sounds(song):
            song.pop("source", None)
            if had_chords:
                song["offered"] = True  # deliberate removal survives automatic searches
        self.save()
        return song

    @staticmethod
    def credit(song: dict[str, Any], source: Any) -> None:
        """Whose its chords are, when somebody else wrote them (sources.py)."""
        if source := source_of(source):
            song["source"] = source
        else:
            song.pop("source", None)

    def like(self, song: dict[str, Any]) -> dict[str, Any] | None:
        """The one of the house that is this same song, if it is here: the most complete."""
        mine = runs(song)
        same = [one for one in self.ready() if alike(mine, runs(one))]
        return fullest_first(same)[0] if same else None

    def play(self, song: dict[str, Any], found: dict[str, Any]) -> None:
        """Apply an attributed sheet. A delayed response must not be mistaken for an editor save."""
        if not (source := source_of(found.get("source"))):
            raise ValueError("Chords need a source")
        song.update(key=found["key"], sections=found["sections"], rev=song["rev"] + 1, capo=0, source=source)
        song.pop("save", None)
        self.save()

    def keep_before(self, song: dict[str, Any]) -> None:
        """What a song says is about to be changed for something else: it can go back to it."""
        was = {name: song[name] for name in AS_IT_WAS if name in song}
        self.before[song["id"]] = {"at": int(self.clock()), "song": was}

    def go_back(self, song: dict[str, Any]) -> bool:
        """The song as it was before it was read again; doing it once more undoes it."""
        if (kept := self.before.get(song["id"])) is None:
            return False
        self.keep_before(song)
        for name in (*AS_IT_WAS, "failed", "save"):
            song.pop(name, None)
        song.update(kept["song"], rev=song["rev"] + 1, changed=int(self.clock()))
        self.save()
        return True

    def bare(self) -> list[dict[str, Any]]:
        """The songs with no chords that nobody has thought of yet (`offered`); of one that is here twice, only
        the most complete."""
        repeated = self.repeated()
        return [
            song for song in self.ready() if not song.get("offered") and not sounds(song) and song["id"] not in repeated
        ]

    def remove(self, song: dict[str, Any]) -> list[str]:
        """Take a song away. It can be brought back for some days; returns the photos no song uses any more, of those
        whose days are over."""
        batches.forget(self.marks, self.batches(None), song["id"])
        ids = self.book["songs"]
        place = ids.index(song["id"]) if song["id"] in ids else None
        now = int(self.clock())
        self.trash.insert(0, {"song": song, "gone": now, "place": self.songs.index(song), "book": place})
        kept = [one for one in self.trash if one["gone"] > now - TRASH_SECONDS][:MAX_TRASH]
        photos = {photo for one in self.trash if one not in kept for photo in one["song"]["photos"]}
        self.trash = kept
        self.songs.remove(song)
        here = {one["id"] for one in (*self.songs, *(one["song"] for one in self.trash))}
        self.arrangements = {ident: edition for ident, edition in self.arrangements.items() if ident in here}
        self.before = {
            ident: was for ident, was in self.before.items() if ident in here and was["at"] > now - TRASH_SECONDS
        }
        self.book["songs"] = [ident for ident in ids if ident != song["id"]]
        self.save()
        return sorted(photos - self.used_photos())

    def bring_back(self, ident: str) -> dict[str, Any] | None:
        """A song deleted, where it was; None if its days are over."""
        found = next((one for one in self.trash if one["song"]["id"] == ident), None)
        if found is None:
            return None
        song = found["song"]
        self.trash.remove(found)
        self.songs.insert(min(found["place"], len(self.songs)), song)
        if found["book"] is not None:
            ids = [*self.book["songs"]]
            ids.insert(min(found["book"], len(ids)), song["id"])
            self.book["songs"] = ids
        self.save()
        return song

    def used_photos(self) -> set[str]:
        return {photo for song in (*self.songs, *(one["song"] for one in self.trash)) for photo in song["photos"]}

    def used_art(self) -> set[str]:
        return {name for song in (*self.songs, *(one["song"] for one in self.trash)) if (name := song.get("art"))}

    # ---- the songbooks they came from ----------------------------------------------------------

    def batches(self, zone: Any) -> list[dict[str, Any]]:
        """The songs by the songbook they were photographed from, the oldest first."""
        ready = [(i, song) for i, song in enumerate(self.songs) if not song.get("pending") and song["sections"]]
        known = [(song["id"], song["rev"], "signs" in song, song.get("came")) for _, song in ready]
        key = (known, json.dumps(self.marks), str(zone))
        if self._batches[0] != key:
            # The newest are first in the list, but those of one sheet go in their order.
            ready.sort(key=lambda one: (one[1].get("came", 0), one[1].get("place") or 0, -one[0]))
            songs = [{**song, "came": song.get("came", 0)} for _, song in ready]
            told = batches.group([song for song in songs if not song.get("asked")], self.marks, zone, plain)
            if asked := [song for song in songs if song.get("asked")]:  # these came from no songbook
                times = {"from": asked[0]["came"], "to": asked[-1]["came"]}
                ids = [song["id"] for song in asked]
                told.append(
                    {"id": "asked", "name": ASKED, "named": True, "fixed": True, "why": [], "songs": ids, **times}
                )
            self._batches = (key, told)
        return self._batches[1]

    def mark_batch(self, zone: Any, ident: str, change: dict[str, Any]) -> None:
        batches.mark(self.marks, self.batches(zone), ident, change)
        self.save()

    # ---- the same song twice -------------------------------------------------------------------

    def twins(self) -> list[list[dict[str, Any]]]:
        """The songs that are here more than once, told by their words whatever their title: the most complete
        of each first."""
        ready = [song for song in self.songs if not song.get("pending") and song["sections"]]
        key = [(song["id"], song["rev"]) for song in ready]
        if self._twins[0] == key:
            return self._twins[1]
        kept = self._runs
        self._runs = {
            song["id"]: old if (old := kept.get(song["id"])) and old[0] == song["rev"] else (song["rev"], runs(song))
            for song in ready
        }
        groups: list[list[dict[str, Any]]] = []
        for song in ready:
            mine = self._runs[song["id"]][1]
            same = [group for group in groups if any(alike(mine, self._runs[one["id"]][1]) for one in group)]
            groups = [group for group in groups if group not in same] + [
                [*(one for group in same for one in group), song]
            ]
        self._twins = (key, [fullest_first(group) for group in groups if len(group) > 1])
        return self._twins[1]

    def repeated(self) -> dict[str, str]:
        """The songs there is a more complete one of: { its id: that one's }."""
        return {song["id"]: best["id"] for best, *rest in self.twins() for song in rest}

    def keep_best(self, idents: set[str] | None = None) -> None:
        """Of a song that is here twice only the most complete stays in the book, where the first was. Nothing is
        deleted. Only done as a song comes (`idents`): what somebody puts in the book later stays there."""
        for group in self.twins():
            ids = [song["id"] for song in group]
            places = [i for i, ident in enumerate(self.book["songs"]) if ident in ids]
            if not places or (idents is not None and not idents & set(ids)):
                continue
            songs: list[str | None] = [None if ident in ids else ident for ident in self.book["songs"]]
            songs[places[0]] = ids[0]
            self.book["songs"] = [ident for ident in songs if ident]

    # ---- the book ------------------------------------------------------------------------------

    def set_book(self, raw: dict[str, Any]) -> None:
        book = dict(self.book)
        for name, choices in (("layout", LAYOUTS), ("style", STYLES), ("notation", NOTATIONS), ("cover_art", COVERS)):
            if raw.get(name) in choices:
                book[name] = raw[name]
        for name in ("chords", "mine", "again", "cover", "cover_color", "index", "index_az"):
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
            book["sort"] = "hand"  # somebody moved one
        if isinstance(raw.get("add"), list):
            more = [ident for ident in dict.fromkeys(map(str, raw["add"])) if self.find(ident)]
            book["songs"] = [*book["songs"], *(ident for ident in more if ident not in book["songs"])]
        if raw.get("sort") in SORTS:
            book["sort"] = raw["sort"]
            if raw["sort"] == "random":  # another order each time it is asked for
                random.shuffle(shuffled := [*book["songs"]])
                book["songs"] = shuffled
        if isinstance(drop := raw.get("drop"), str | list):
            out = {drop} if isinstance(drop, str) else set(map(str, drop))
            book["songs"] = [ident for ident in book["songs"] if ident not in out]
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

    def ready(self) -> list[dict[str, Any]]:
        """Every song that can be sung, by its title."""
        return sorted(
            (song for song in self.songs if not song.get("pending") and first_words(song)),
            key=lambda song: plain(song["title"]),
        )

    def listed(self) -> list[dict[str, Any]]:
        """What the link shows: the book's songs and, while somebody leads, those added to sing them now."""
        book = self.chosen()
        added = ((self.share or {}).get("live") or {}).get("added", [])
        known = {song["id"]: song for song in self.ready()}
        inside = {song["id"] for song in book}
        return book + [known[ident] for ident in added if ident in known and ident not in inside]

    def gives_chords(self) -> bool:
        """Whether the link shows the chords: while somebody leads they are only for who plays."""
        return bool(self.share) and self.share["chords"] and not self.share.get("live")

    # ---- the link ------------------------------------------------------------------------------

    def open_share(self, chords: bool, same: bool = False) -> None:
        """A link for a day from now. The one before stops working, unless it is to be the `same`: then the phones
        and the QR already printed go on with it. Whoever was leading still leads."""
        now = int(self.clock())
        before = self.shared() if same else None
        live = (self.share or {}).get("live")
        token = before["token"] if before else secrets.token_urlsafe(24)
        self.share = {"token": token, "end": now + SHARE_SECONDS, "chords": chords}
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

    def remark(self) -> None:
        """What the link shows may be another thing now."""
        self._marked = None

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
        chords = self.gives_chords()
        inside = {song["id"] for song in self.listed()}
        # Of one that is here twice, one is enough.
        hidden = {
            one["id"]
            for best, *rest in self.twins()
            for one in ([best, *rest] if inside & {best["id"], *(x["id"] for x in rest)} else rest)
        }
        songs = [
            {
                "key": song.get("key", "") if chords else "",
                **{name: song[name] for name in ("id", "title", "author", "sections")},
                "art": song.get("art"),
            }
            for song in self.listed()
        ]
        for song in songs:
            sections = [as_sung(section, chords) for section in song["sections"]]
            song["sections"] = [section for section in sections if section]
        return {
            "title": self.book["title"],
            "subtitle": self.current()["subtitle"],
            "art": self.book["cover_art"],
            "notation": self.book["notation"],
            "chords": chords,
            "end": share["end"],
            "songs": songs,
            # The rest of the house's songs, by their name and first words, to ask for one while it is sung live.
            "more": [
                {
                    **{name: song[name] for name in ("id", "title", "author")},
                    "first": first_words(song),
                    "art": song.get("art"),
                }
                for song in self.ready()
                if song["id"] not in inside | hidden
            ]
            if share.get("live")
            else [],
        }
