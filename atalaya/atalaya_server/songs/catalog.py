"""Public catalogue metadata. A link is a lead to review, never a playable arrangement."""

from __future__ import annotations

import asyncio
import html
import logging
import re
import time
from typing import Any
from urllib.parse import quote, urlsplit

import aiohttp

from .music import plain, words
from .sources import WHERE, WHERE_SCHEMA, _known, _may_open, _named, _said, _tokens

log = logging.getLogger(__name__)
Link = dict[str, str]
ACORDS = "https://www.acordscatala.cat"
TAB = "https://euskaltab.blogspot.com"
MAX_BYTES = 2_000_000
DAY = 86400
ALIASES = (
    ("zuberoa", "xiberua"),
    ("isil isilik", "ixil ixilik"),
    ("nere", "nire"),
    ("loiolan", "loyolan"),
    ("iparragirre", "iparraguirre"),
    ("atharratze", "atharratz"),
    ("isil isilik", "ixil ixilik dago"),
    ("iturengo", "itturengo"),
    ("goizean", "goizian"),
    ("xoria", "txoria"),
)
ANCHORS = re.compile(r"""(?is)<a\b[^>]*?\bhref\s*=\s*["']([^"']+)["'][^>]*>(.*?)</a>""")


def variants(title: str) -> list[str]:
    """The main title first, then alternative titles and spellings."""
    main = re.sub(r"\([^)]*\)", "", title)
    names = [main, *re.findall(r"\(([^)]+)\)", title)]
    result = []
    for name in names:
        name = " ".join(re.findall(r"\w+", plain(name)))
        if not name or name in {"live", "directo", "bis", "zuzenean"}:
            continue
        result.append(name)
        for a, b in ALIASES:
            for before, after in ((a, b), (b, a)):
                if (changed := re.sub(rf"\b{before}\b", after, name)) != name:
                    result.append(changed)
    return list(dict.fromkeys(result))[:4]


def link(source: str, url: str, title: str, artist: str = "") -> Link:
    return {"name": source, "url": url, "title": words(title, 120), "artist": words(artist, 120)}


def acordesweb(page: str) -> list[Link]:
    out = []
    for url, card in ANCHORS.findall(page):
        if not re.fullmatch(r"(?:https://acordesweb\.com)?/cancion/[\w-]+/[\w-]+/?", url):
            continue
        lines = [text.strip() for text in _said(card).splitlines() if text.strip()]
        if lines:
            address = "https://acordesweb.com" + url if url.startswith("/") else url
            out.append(link("AcordesWeb", address, lines[0], lines[1] if len(lines) > 1 else ""))
    return out


def lacuerda(page: str) -> list[Link]:
    """LaCuerda gives the files of its results in a list apart, now in their order and now backwards: of the two a
    song may have, the one that is named like it."""
    match = re.search(r"\bfns\s*=\s*\[([^\]]*)\]", page)
    files = re.findall(r"""['"]([^'"]*)['"]""", match[1]) if match else []
    out = []
    for artist, name, songs in re.findall(
        r"(?is)<a href=[\"']/(\w+)/[\"']>(.*?)</a>\s*</td>\s*<td>\s*<ul(.*?)</ul>", page
    ):
        for number, kind, text in re.findall(
            r"""(?is)<li\b[^>]*id=['"]r(\d+)['"][^>]*lcd=['"]([^'"]+)['"][^>]*>(.*?)</li>""", songs
        ):
            title, i = _said(text).strip(), int(number)
            if i >= len(files) or "R" not in kind:
                continue
            slug = max(
                (files[i], files[-1 - i]), key=lambda file: _named(title, re.sub(r"_\d+$", "", file).replace("_", " "))
            )
            if re.fullmatch(r"[\w-]+", slug) and _named(title, slug.replace("_", " ")) >= 0.5:
                out.append(
                    link("LaCuerda", f"https://acordes.lacuerda.net/{artist}/{slug}", title, _said(name).strip())
                )
    return out


def index_links(url: str, page: str) -> list[Link]:
    out = []
    if url.startswith(ACORDS):
        for artist, slug in re.findall(r"https://www\.acordscatala\.cat/ca/([\w-]+)/([\w-]+)/?</loc>", page):
            out.append(
                link(
                    "Acords Català",
                    f"{ACORDS}/ca/{artist}/{slug}",
                    slug.replace("-", " ").capitalize(),
                    artist.replace("-", " ").title(),
                )
            )
    else:
        for target, text in ANCHORS.findall(page):
            target = html.unescape(target)
            label = _said(text).strip()
            title = re.sub(r"(?:_\d+|\s*\(\d+\. or\.?\))$", "", label)
            if not title or len(title) > 120 or not _may_open(target):
                continue
            host = urlsplit(target).hostname
            if host not in {
                "kitarrazkantuak.weebly.com",
                "eu.musikazblai.com",
                "www.kantuan.eus",
                "www.euskalnet.net",
                "www.geocities.ws",
                "ahobetekanta.arteola.com",
                "www.iruzun.es",
                "euskaltab.blogspot.com",
                "drive.google.com",
            }:
                continue
            if host == "euskaltab.blogspot.com" and not re.search(r"/\d{4}/\d{2}/(?!euskal-kanten-estekak-)", target):
                continue
            # Many historical links are HTTP-only or dead. Go to the named entry in the index.
            entry = link("EuskalTab", f"{url}#:~:text={quote(label, safe='')}", title)
            entry["via"] = host.removeprefix("www.")
            out.append(entry)
    return out


def ranked(links: list[Link], titles: list[str], author: str) -> list[Link]:
    tokens = _tokens(author) - {"de", "la", "el", "eta", "musika", "hitzak", "herrikoia", "tradicional"}
    scores = []
    for item in links:
        name = item["title"]
        same = max((1 if _known(t) == _known(name) else _named(t, name) for t in titles), default=0)
        if same < 0.85:
            continue
        score = same + 0.5 * bool(tokens & _tokens(item["artist"])) + 0.1 * bool(item["artist"])
        scores.append((score, item))
    unique: dict[str, Link] = {}
    counts: dict[str, int] = {}
    for _, item in sorted(scores, key=lambda x: -x[0]):
        source = item["name"]
        if item.get("via") and any(one.get("via") == item["via"] for one in unique.values()):
            continue
        if item["url"] not in unique and counts.get(source, 0) < 3:
            unique[item["url"]] = item
            counts[source] = counts.get(source, 0) + 1
    return list(unique.values())[:8]


async def page_of(session: aiohttp.ClientSession, url: str) -> str:
    async with session.get(url, allow_redirects=False) as response:
        if response.status == 500 and response.url.path == "/busca.php" and not await response.read():
            return ""  # what LaCuerda answers when it has no song with that title
        if response.status != 200:
            raise ValueError(f"status {response.status}")
        data = bytearray()
        async for chunk in response.content.iter_chunked(65536):
            data.extend(chunk)
            if len(data) > MAX_BYTES:
                raise ValueError("catalogue too large")
        return data.decode(response.charset or "utf-8", "replace")


class Catalog:
    """Share alphabetic indexes between requests. A failed provider never cancels the rest."""

    def __init__(self) -> None:
        self.index: dict[str, list[Link]] = {}
        self.complete = False
        self.until = 0.0
        self.lock = asyncio.Lock()
        self.slots = asyncio.Semaphore(3)

    async def _read(self, session: aiohttp.ClientSession, url: str) -> str | None:
        async with self.slots:
            try:
                return await page_of(session, url)
            except (TimeoutError, aiohttp.ClientError, ValueError, LookupError) as error:
                log.info("catalogue %s unavailable: %s", urlsplit(url).hostname, type(error).__name__)
                return None

    async def refresh(self) -> None:
        async with self.lock:
            if self.until > time.monotonic():
                return
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=7)) as session:
                maps = await asyncio.gather(*(self._read(session, root + "/sitemap.xml") for root in (ACORDS, TAB)))
                urls = list(
                    dict.fromkeys(
                        re.findall(
                            r"https://(?:www\.acordscatala\.cat/sitemap/cancons/\d+\.xml|euskaltab\.blogspot\.com/\d{4}/\d{2}/euskal-kanten-estekak-[a-z-]+\.html)",
                            " ".join(p or "" for p in maps),
                        )
                    )
                )[:36]
                pages = await asyncio.gather(*(self._read(session, url) for url in urls))
            fresh = await asyncio.to_thread(self._group, urls, pages)
            self.complete = bool(fresh and all(maps) and all(pages))
            if fresh:
                self.index = fresh if self.complete else {**self.index, **fresh}
            self.until = time.monotonic() + (DAY if self.complete else 3600)

    @staticmethod
    def _group(urls: list[str], pages: list[str | None]) -> dict[str, list[Link]]:
        index: dict[str, list[Link]] = {}
        for url, page in zip(urls, pages, strict=True):
            for item in index_links(url, page or ""):
                for name in item["title"].split(" / "):
                    index.setdefault(_known(name), []).append({**item, "title": name})
        return index

    @staticmethod
    def _results(web: str | None, cuerda: str | None, name: str, author: str) -> list[Link]:
        return ranked(acordesweb(web or "") + lacuerda(cuerda or ""), [name], author)

    def indexed(self, title: str, author: str) -> list[Link]:
        """Immediately available for every song, even while the online search queue is busy."""
        if not self.index:
            return []
        names = variants(title)
        return ranked([one for t in names for one in self.index.get(_known(t), [])], names, author)

    async def find(self, title: str, author: str) -> tuple[list[Link], bool]:
        names = variants(title)
        if not names:
            return [], True
        found = self.indexed(title, author)
        complete = self.complete
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=7)) as session:
            for name in names[:2]:
                web, cuerda = await asyncio.gather(
                    self._read(session, "https://acordesweb.com/buscar/" + quote(name.replace(" ", "-"))),
                    self._read(session, "https://acordes.lacuerda.net/busca.php?canc=1&exp=" + quote(name)),
                )
                complete &= web is not None and cuerda is not None
                hits = await asyncio.to_thread(self._results, web, cuerda, name, author)
                found.extend(hits)
                if hits:
                    break
        return ranked(found, names, author), complete


async def web_links(assistant: Any, title: str, author: str) -> list[Link]:
    told = await assistant.structured(
        WHERE, f"{title}\n{author}", WHERE_SCHEMA, effort="low", web="required", seconds=60
    )
    return [
        link(urlsplit(url).hostname or "", url, title)
        for url in dict.fromkeys(told["pages"][:5])
        if len(url) <= 300 and _may_open(url)
    ]
