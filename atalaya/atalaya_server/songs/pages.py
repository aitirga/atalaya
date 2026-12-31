"""The chords of a page of the web, for a song whose words are already here.

A catalogue or the agent (agent.py) says where a song is written with its chords; the page is opened here, once and
only where its site lets programs read (robots.txt), and just the chords are kept, over the house's own words. A page
of the web is never a way into the house: names are resolved to public addresses only (esports_research.py).
"""

from __future__ import annotations

import asyncio
import html
import logging
import re
import subprocess
import time
from typing import Any
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import aiohttp

from ..esports_research import PublicResolver
from .music import from_text, plain, words
from .sources import Found, _capo, _found, _may_open, _said

log = logging.getLogger(__name__)

AGENT = "songbook/1.0"
SECONDS = 15
MAX_BYTES = 6_000_000
MAX_BOOK = 40_000_000  # a songbook in PDF
DAY = 86400
AT_ONCE = 4
MAX_KEPT = 40  # pages remembered: whoever looks again a moment later does not ask the site twice
_OUT = re.compile(r"(?is)<(script|style|noscript|svg|template|head)\b.*?</\1\s*>|<!--.*?-->")
_TAB = re.compile(r"-{4,}|\|-|-\|")


class PageError(Exception):
    """Why a page gives no chords, said for the agent that asked for it."""


def sheet_in(page: str) -> tuple[list[dict[str, Any]], int]:
    """The words with their chords of any page: its block of plain text with the most of them, and its capo."""
    bare = _OUT.sub("", page)
    best: list[dict[str, Any]] = []
    capo, most = 0, 0
    for block in re.findall(r"(?is)<pre\b[^>]*>(.*?)</pre>", bare) or [bare]:
        text = _said(block)
        sections = from_text(text)
        for part in sections:  # a tablature is not words
            part["lines"] = [line for line in part["lines"] if not _TAB.search(line["text"])]
        chords = sum(len(line["chords"]) for part in sections for line in part["lines"] if line["text"])
        if chords > most:
            best, most, capo = [part for part in sections if part["lines"]], chords, _capo(text)
    return best, capo or _capo(_said(bare)[:6000])


def _pdf_pages(data: bytes) -> list[str]:
    done = subprocess.run(  # noqa: S603
        ["pdftotext", "-layout", "-l", "600", "-", "-"],  # noqa: S607
        input=data,
        capture_output=True,
        timeout=60,
        check=False,
    )
    return done.stdout.decode("utf-8", "replace").split("\f")


def _runs(text: str) -> set[str]:
    """Its words three by three, as they are said."""
    said = re.findall(r"[^\W\d_]+", plain(text))
    return {" ".join(said[at : at + 3]) for at in range(len(said) - 2)}


def _in_book(leaves: list[str], song: dict[str, Any] | None) -> str:
    """Of a songbook, the pages with the words of this song, which may go on in the next one."""
    if song is None or len(leaves) <= 2:
        return "\n\n".join(leaves[:12])
    mine = set().union(*(_runs(line["text"]) for part in song["sections"] for line in part["lines"]), set())
    shared = [len(mine & _runs(leaf)) for leaf in leaves]
    best = max(range(len(leaves)), key=shared.__getitem__)
    if shared[best] < 3:
        raise PageError("this song is not in it, or only as a picture")
    return "\n\n".join(
        leaves[at] for at in range(max(0, best - 1), best + 2) if at in range(len(leaves)) and shared[at] >= 2
    )


Read = list[str] | str  # what was opened: the pages of a PDF, or the page itself


def opened(data: bytes, charset: str | None) -> Read:
    if data.startswith(b"%PDF"):
        return _pdf_pages(data)
    try:
        return data.decode(charset or "utf-8", "replace")
    except LookupError:  # a charset nobody knows
        return data.decode("utf-8", "replace")


def read(
    url: str, page: Read, song: dict[str, Any] | None = None, *, source: str = "", title: str = "", artist: str = ""
) -> Found:
    """What a page that has been opened says of a song; PageError when it has no chords over words."""
    name = source or (urlsplit(url).hostname or "").removeprefix("www.")
    if isinstance(page, list):
        text = _in_book(page, song)
        sections, capo, title = from_text(text), _capo(text), title or (song or {}).get("title", "")
    else:
        if not title and (said := re.search(r"(?is)<title[^>]*>(.*?)</title>", page)):
            title = words(html.unescape(said[1]), 120)
        sections, capo = sheet_in(page)
    if not (found := _found(name, url, title, artist, sections, capo)):
        raise PageError("it has no chords over the words that can be read")
    return found


class Pages:
    """Opens each page once in a while, a few at a time, and remembers what every site allows."""

    def __init__(self, connector: Any = None) -> None:
        self.kept: dict[str, tuple[float, Read | PageError]] = {}  # by address: what it is, or why it is not
        self.robots: dict[str, tuple[float, RobotFileParser | None]] = {}  # None: the site says nothing
        self.slots = asyncio.Semaphore(AT_ONCE)
        self.connector = connector or (lambda: aiohttp.TCPConnector(resolver=PublicResolver(), use_dns_cache=False))

    def _session(self) -> aiohttp.ClientSession:
        timeout = aiohttp.ClientTimeout(total=SECONDS)
        return aiohttp.ClientSession(timeout=timeout, connector=self.connector(), headers={"User-Agent": AGENT})

    async def allowed(self, session: aiohttp.ClientSession, url: str) -> bool:
        """What the site's robots.txt says of this page. One that refuses to show it, or does not answer, says no."""
        parts = urlsplit(url)
        site = f"{parts.scheme}://{parts.netloc}"
        until, rules = self.robots.get(site, (0.0, None))
        if until < time.monotonic():
            rules, rest = RobotFileParser(), DAY
            try:
                async with session.get(f"{site}/robots.txt") as answer:
                    if answer.status in (404, 410):
                        rules = None
                    elif answer.status == 200 and "html" not in answer.content_type:
                        rules.parse((await answer.content.read(200_000)).decode("utf-8", "replace").splitlines())
                    elif answer.status == 200:
                        rules = None  # its front page, for want of a file of rules
                    else:
                        rules.disallow_all, rest = True, 3600
            except (aiohttp.ClientError, TimeoutError, OSError):
                rules.disallow_all, rest = True, 600
            self.robots[site] = (time.monotonic() + rest, rules)
        return rules is None or rules.can_fetch(AGENT, url)

    async def _fetch(self, session: aiohttp.ClientSession, url: str) -> tuple[bytes, str | None]:
        for _ in range(4):
            if not _may_open(url):
                raise PageError("it is not an address of the web")
            if not await self.allowed(session, url):
                raise PageError("its site does not let programs read it")
            async with session.get(url, allow_redirects=False) as answer:
                if answer.status in (301, 302, 303, 307, 308):
                    url = urljoin(url, answer.headers.get("Location", ""))
                    continue
                if answer.status != 200:
                    raise PageError(f"it answered {answer.status}")
                data, most = bytearray(), MAX_BOOK if "pdf" in answer.content_type else MAX_BYTES
                async for piece in answer.content.iter_chunked(65536):
                    data += piece
                    if len(data) > most:
                        raise PageError("it is too large")
                return bytes(data), answer.charset
        raise PageError("it goes from one page to another")

    async def _page(self, url: str) -> Read:
        until, kept = self.kept.get(url, (0.0, ""))
        if until < time.monotonic():
            async with self.slots, self._session() as session:
                try:
                    kept = await asyncio.to_thread(opened, *await self._fetch(session, url))
                except PageError as error:
                    kept = error
                except (aiohttp.ClientError, TimeoutError, OSError, ValueError, subprocess.SubprocessError) as error:
                    log.info("a page with chords could not be read: %s", type(error).__name__)
                    kept = PageError("it did not answer")
            for old in list(self.kept)[:-MAX_KEPT]:
                del self.kept[old]
            self.kept[url] = (time.monotonic() + (600 if isinstance(kept, PageError) else 3600), kept)
        if isinstance(kept, PageError):
            raise PageError(str(kept))
        return kept

    async def open(
        self, url: str, song: dict[str, Any] | None = None, *, source: str = "", title: str = "", artist: str = ""
    ) -> Found:
        """The sheet a page has of a song, or PageError with why there is none."""
        page = await self._page(url.split("#", 1)[0])
        return await asyncio.to_thread(read, url, page, song, source=source, title=title, artist=artist)

    async def sheets(self, links: list[dict[str, str]], song: dict[str, Any]) -> list[Found]:
        """Those of these links (catalog.py) that have one."""

        async def one(link: dict[str, str]) -> Found | None:
            try:
                return await self.open(
                    link["url"], song, source=link["name"], title=link["title"], artist=link["artist"]
                )
            except PageError as error:
                log.info("no chords in %s: %s", urlsplit(link["url"]).hostname, error)
                return None

        return [found for found in await asyncio.gather(*(one(link) for link in links)) if found]
