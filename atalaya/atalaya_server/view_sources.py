"""Public tabular sources for the assistant's pages. Only the server connects.

A frame can read a saved snapshot, never choose an address or send a request body. Each refresh
checks the addresses (including redirects), size and shape again before replacing the old snapshot.
"""

from __future__ import annotations

import asyncio
import csv
import io
import json
import math
import os
import re
import secrets
import time
from collections import Counter
from collections.abc import Callable
from html.parser import HTMLParser
from pathlib import Path
from typing import Any
from urllib.parse import urljoin

import aiohttp
from defusedxml import ElementTree as ET
from yarl import URL

from .catalog import fold
from .esports_links import CATALOGUE, dataset
from .esports_research import PublicResolver, page_address

MAX_SOURCES = 40
MAX_BYTES = 2 * 1024 * 1024
MAX_ROWS, MAX_FIELDS, MAX_CELL = 2000, 40, 1000
PAGE_BYTES = 96 * 1024
FORMATS = ("json", "csv", "rss", "table", "sc2links")
_KEY = re.compile(r"[0-9a-f]{12}")
_SECRET = re.compile(
    r"key|secret|token|password|passphrase|signature|authorization|credential|^sig$|^auth$|^code$", re.I
)


class SourceError(ValueError):
    """Only messages safe to show in a view or over MCP."""


def address(raw: Any) -> str:
    """One canonical URL, checked as the HTTP client will actually see it."""
    if (
        not isinstance(raw, str)
        or not raw
        or len(raw) > 1024
        or any(c.isspace() or ord(c) < 32 or c == "\\" for c in raw)
    ):
        raise SourceError("Use a public HTTPS address without credentials")
    try:
        url = URL(page_address(raw))
        host = url.raw_host or ""
        if (
            url.user is not None
            or url.password is not None
            or url.fragment
            or not re.fullmatch(r"[a-z0-9.-]+\.[a-z][a-z0-9-]+", host)
            or host.endswith((".localhost", ".home.arpa"))
        ):
            raise ValueError
        if any(_SECRET.search(key) for key in url.query):
            raise ValueError
        return page_address(str(url))
    except (ValueError, TypeError, UnicodeError):
        raise SourceError("Use a public HTTPS address without credentials. For video use the esports tools.") from None


async def download(url: str) -> tuple[str, str, str]:
    timeout = aiohttp.ClientTimeout(total=15)
    connector = aiohttp.TCPConnector(resolver=PublicResolver(), use_dns_cache=False)
    async with aiohttp.ClientSession(
        connector=connector,
        timeout=timeout,
        cookie_jar=aiohttp.DummyCookieJar(),
        auto_decompress=False,
        headers={"User-Agent": "Atalaya", "Accept-Encoding": "identity"},
    ) as http:
        for _ in range(4):
            url = address(url)
            async with http.get(url, allow_redirects=False) as response:
                if response.status in (301, 302, 303, 307, 308):
                    url = urljoin(url, response.headers.get("Location", ""))
                    continue
                if response.status != 200:
                    raise SourceError(f"Source answered HTTP {response.status}")
                if (response.content_length or 0) > MAX_BYTES or response.headers.get(
                    "Content-Encoding", "identity"
                ).lower() != "identity":
                    raise SourceError("Expected uncompressed data up to 2 MiB")
                if not (
                    response.content_type.startswith("text/") or response.content_type.endswith(("json", "xml", "csv"))
                ):
                    raise SourceError("Expected public JSON, CSV, RSS, Atom or an HTML table")
                raw = bytearray()
                async for part in response.content.iter_chunked(65536):
                    raw.extend(part)
                    if len(raw) > MAX_BYTES:
                        raise SourceError("Source exceeds 2 MiB")
                charset = response.charset or "utf-8-sig"
                if not re.fullmatch(
                    r"(?:utf[-_]?(?:8|16|32)(?:-sig|[bl]e)?|iso[-_]?8859[-_]?[0-9]{1,2}|windows-125[0-8]|cp125[0-8]|us-ascii|ascii|latin-?1)",
                    charset,
                    re.I,
                ):
                    raise SourceError("Unsupported text encoding")
                return bytes(raw).decode(charset).lstrip("\ufeff"), response.content_type, url
    raise SourceError("Too many redirects")


class Links(HTMLParser):
    """Only point to data files, feeds and tables. Do not follow links or inspect forms."""

    def __init__(self, base: str) -> None:
        super().__init__()
        self.base, self.tables = base, 0
        self.found: dict[tuple[str, str], dict[str, str]] = {}

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if len(self.found) >= 30:
            return
        info = dict(attrs)
        if tag == "table":
            self.tables += 1
            if self.tables < 100:
                self.found[(self.base, str(self.tables))] = {
                    "url": self.base,
                    "format": "table",
                    "path": str(self.tables),
                }
            return
        if tag not in ("link", "a") or not info.get("href"):
            return
        try:
            url = address(urljoin(self.base, info["href"] or ""))
        except ValueError:
            return
        mime = info.get("type") or ""
        path = URL(url).path.lower()
        if mime in ("application/atom+xml", "application/rss+xml") or path.endswith((".rss", ".atom", "/feed", "/rss")):
            kind = "rss"
        elif mime == "text/csv" or path.endswith(".csv"):
            kind = "csv"
        elif mime == "application/json" or path.endswith(".json"):
            kind = "json"
        else:
            return
        self.found[(url, "")] = {"url": url, "format": kind, "title": (info.get("title") or "")[:70]}


async def discover(raw: Any) -> dict[str, Any]:
    url = address(raw)
    try:
        async with asyncio.timeout(22):
            text, mime, final = await download(url)
            if final == CATALOGUE and "html" in mime:
                listing = await asyncio.to_thread(parse, text, mime, "sc2links")
                return {"candidates": [{"url": final, "title": "SC2Links", **Sources.describe(listing)}]}
            if "html" in mime:
                links = Links(final)
                await asyncio.to_thread(links.feed, text)
                return {"candidates": list(links.found.values())}
            found = await asyncio.to_thread(parse, text, mime)
            return {"candidates": [{"url": url, **Sources.describe(found)}]}
    except SourceError:
        raise
    except (
        aiohttp.ClientError,
        TimeoutError,
        OSError,
        LookupError,
        ValueError,
        RecursionError,
        csv.Error,
        ET.ParseError,
    ):
        raise SourceError("Could not discover data on that public page") from None


class Table(HTMLParser):
    """The selected table's text only. Never keep markup, scripts or form fields."""

    def __init__(self, number: int) -> None:
        super().__init__()
        self.number, self.depth = number, 0
        self.rows: list[list[str]] = []
        self.current: list[str] | None = None
        self.cell: list[str] | None = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        if tag == "table":
            if not self.depth:
                self.number -= 1
            self.depth += 1
        if self.number != 0 or self.depth != 1:
            return
        if tag == "tr":
            self.current = []
        if tag in ("td", "th"):
            self.cell = []

    def handle_data(self, data: str) -> None:
        if self.depth == 1 and self.cell is not None and not self.cdata_elem:
            self.cell.append(data)

    def handle_endtag(self, tag: str) -> None:
        if self.number == 0 and self.depth == 1:
            if tag in ("td", "th") and self.cell is not None and self.current is not None:
                self.current.append(" ".join(" ".join(self.cell).split()))
                self.cell = None
            if tag == "tr" and self.current:
                self.rows.append(self.current)
                self.current = None
        if tag == "table":
            self.depth = max(0, self.depth - 1)


def _records(lines: Any) -> list[dict[str, Any]]:
    names = [s.strip() for s in next(lines, [])]
    if len(names) > MAX_FIELDS:
        raise SourceError(f"Use at most {MAX_FIELDS} columns")
    if not names or not all(names) or len(names) != len(set(names)):
        raise SourceError("The table needs distinct, non-empty column names")
    rows = []
    for line in lines:
        if not line:
            continue
        if len(line) != len(names):
            raise SourceError("A row does not match the column names")
        rows.append(dict(zip(names, line, strict=True)))
        if len(rows) > MAX_ROWS:
            break
    return rows


def _feed(text: str) -> list[dict[str, Any]]:
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)", text, re.I):
        raise SourceError("Feed declarations are not supported")
    root = ET.fromstring(text, forbid_dtd=True)
    rows = []
    for item in root.iter():
        if item.tag.split("}")[-1] not in ("item", "entry"):
            continue
        row = {}
        for child in item:
            name = child.tag.split("}")[-1]
            if name in ("title", "link", "pubDate", "published", "updated", "description", "summary", "category"):
                row[name] = (
                    child.get("href") if name == "link" and child.get("href") else "".join(child.itertext()).strip()
                )
        if row:
            rows.append(row)
        if len(rows) > MAX_ROWS:
            break
    return rows


def _object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result = dict(pairs)
    if len(pairs) != len(result):
        raise SourceError("JSON keys must be distinct")
    return result


def parse(text: str, mime: str, kind: str = "", path: str = "") -> dict[str, Any]:
    if not kind:
        kind = (
            "json"
            if mime.endswith("json") or text.lstrip().startswith(("[", "{"))
            else "table"
            if "html" in mime
            else "rss"
            if mime.endswith("xml") or text.lstrip().startswith("<")
            else "csv"
        )
    if kind == "json":
        data = json.loads(text, object_pairs_hook=_object)
        for part in path.split(".") if path else []:
            data = data.get(part) if isinstance(data, dict) else None
        if isinstance(data, dict):
            lists = [(key, value) for key, value in data.items() if isinstance(value, list)]
            if (
                not path
                and len(lists) == 1
                and lists[0][0]
                and "." not in lists[0][0]
                and len(lists[0][0]) <= 160
                and all(isinstance(row, dict) for row in lists[0][1])
            ):
                path, data = lists[0]
            else:
                data = [data]
        if not isinstance(data, list) or not all(isinstance(row, dict) for row in data):
            raise SourceError("Select an array of objects with the JSON path")
        rows = data
    elif kind == "sc2links":
        rows = dataset(text)
    elif kind == "csv":
        try:
            dialect = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|")
        except csv.Error:
            dialect = csv.excel
        rows = _records(csv.reader(io.StringIO(text), dialect, strict=True))
    elif kind == "rss":
        rows = _feed(text)
    elif kind == "table" and re.fullmatch("[1-9][0-9]?", path or "1"):
        table = Table(int(path or 1))
        table.feed(text)
        table.close()
        rows = _records(iter(table.rows))
    else:
        raise SourceError("Unknown format or table number")
    if not rows:
        raise SourceError("No rows found. The previous data is unchanged.")
    if len(rows) > MAX_ROWS:
        raise SourceError(f"Use a smaller source (maximum {MAX_ROWS} rows)")
    fields: dict[str, None] = {}
    clipped = False
    clean = []
    for row in rows:
        record = {}
        for key, value in row.items():
            if isinstance(value, (dict, list)):
                value = json.dumps(value, ensure_ascii=False, allow_nan=False)
            if isinstance(value, str) and len(value) > MAX_CELL:
                clipped = True
                value = value[:MAX_CELL]
            if (
                not key.strip()
                or len(key) > 100
                or any(ord(c) < 32 for c in key)
                or key in ("__proto__", "constructor", "prototype")
            ):
                raise SourceError("Invalid column name")
            fields[key] = None
            if len(fields) > MAX_FIELDS:
                raise SourceError(f"Use at most {MAX_FIELDS} columns")
            record[key] = value
        clean.append(record)
    if not fields or len(json.dumps(clean, ensure_ascii=False, allow_nan=False).encode()) > MAX_BYTES:
        raise SourceError("No columns or too much data to save")
    return {"format": kind, "path": path, "fields": list(fields), "clipped": clipped, "rows": clean}


async def local_file(args: dict[str, Any]) -> dict[str, Any]:
    """Parse text supplied in a file or pasted into chat. Do not fetch any of its links."""
    content = args.get("content")
    if not isinstance(content, str) or not content.strip() or len(content.encode()) > 128 * 1024 or "\x00" in content:
        raise SourceError("Use CSV or JSON text up to 128 KiB")
    text = content.lstrip("\ufeff")
    kind = args.get("format") or ("json" if text.lstrip().startswith(("[", "{")) else "csv")
    path = args.get("path") or ""
    if kind not in ("json", "csv") or not isinstance(path, str) or len(path) > 160 or (path and kind != "json"):
        raise SourceError("Use CSV or JSON and an optional JSON path")
    try:
        data = await asyncio.to_thread(parse, text, "text/plain", kind, path)
    except SourceError:
        raise
    except (ValueError, TypeError, csv.Error, RecursionError):
        raise SourceError("Check the structure of the CSV or JSON file") from None
    if data["clipped"]:
        raise SourceError("Use up to 1000 characters per cell")
    return data


class Sources:
    def __init__(self, folder: Path | None, clock: Any = time.time) -> None:
        self.folder, self.clock = folder, clock
        self.kept: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()
        self._search_lock = asyncio.Lock()
        for file in folder.glob("*.json") if folder else []:
            try:
                entry = json.loads(file.read_text())
                if (
                    isinstance(entry, dict)
                    and _KEY.fullmatch(file.stem)
                    and file.stem == entry.get("id")
                    and isinstance(entry.get("rows"), list)
                    and entry.get("format") in (*FORMATS, "local")
                ):
                    if entry["format"] != "local":
                        address(entry.get("url"))
                    entry.setdefault("revision", 1)
                    self.kept[file.stem] = entry
            except (OSError, ValueError):
                continue

    def need(self, key: Any) -> dict[str, Any]:
        if not isinstance(key, str) or key not in self.kept:
            raise SourceError("Unknown data source")
        return self.kept[key]

    @staticmethod
    def describe(entry: dict[str, Any]) -> dict[str, Any]:
        return {k: v for k, v in entry.items() if k != "rows"} | {"count": len(entry["rows"])}

    def find(self, query: str = "") -> list[dict[str, Any]]:
        matches = []
        for entry in self.kept.values():
            label = fold(
                " ".join([entry["title"], entry["url"], entry.get("reference", ""), entry["format"], *entry["fields"]])
            )
            if all(word in label for word in fold(query).split()):
                matches.append(self.describe(entry))
        return matches

    async def add(self, title: Any, url: Any, kind: Any = None, path: Any = None) -> dict[str, Any]:
        url = address(url)
        title = " ".join(title.split())[:70] if isinstance(title, str) else ""
        if (
            not title
            or kind not in (None, "", *FORMATS)
            or (path is not None and (not isinstance(path, str) or len(path) > 160 or any(ord(c) < 32 for c in path)))
        ):
            raise SourceError("Choose a title, format and an optional JSON path or table number")
        async with self._lock:
            for entry in self.kept.values():
                if (
                    entry["url"] == url
                    and entry.get("selector", "") == (path or "")
                    and (not kind or kind == entry["format"])
                ):
                    return self.describe(entry)
            if len(self.kept) >= MAX_SOURCES:
                raise SourceError("There are already 40 saved sources")
            return await self._replace(
                {
                    "id": secrets.token_hex(6),
                    "title": title,
                    "url": url,
                    "format": kind or "",
                    "selector": path or "",
                    "path": path or "",
                }
            )

    async def refresh(self, key: Any) -> dict[str, Any]:
        async with self._lock:
            entry = self.need(key)
            if entry["format"] == "local" or self.clock() - entry["at"] < 60:
                return self.describe(entry)
            return await self._replace(entry)

    @staticmethod
    def _check_revision(entry: dict[str, Any], args: dict[str, Any]) -> None:
        if type(args.get("revision")) is not int or args["revision"] != entry["revision"]:
            raise SourceError("Read the source again and use its current revision")

    async def store(self, args: dict[str, Any], *, preview: bool = False) -> dict[str, Any]:
        """A dataset supplied directly in a conversation or over MCP. No network access."""
        async with self._lock:
            rows, action = args.get("rows"), args.get("action") or "create"
            if not isinstance(rows, list) or not rows or len(rows) > MAX_ROWS:
                raise SourceError("Provide 1 to 2000 rows as JSON objects")
            if action == "create" and not args.get("id"):
                name = args.get("title")
                if not isinstance(name, str) or not name.strip() or len(self.kept) >= MAX_SOURCES:
                    raise SourceError("Give the new source a name. The limit is 40 sources.")
                entry = {"id": secrets.token_hex(6), "title": " ".join(name.split())[:70], "url": ""}
                if args.get("reference"):
                    entry["reference"] = address(args["reference"])
            elif action in ("append", "replace"):
                entry = self.need(args.get("id"))
                if entry["format"] != "local":
                    raise SourceError("Use source_refresh for public sources")
                self._check_revision(entry, args)
                if action == "append":
                    rows = [*entry["rows"], *rows]
            else:
                raise SourceError("Choose create, append or replace")
            try:
                parsed = await asyncio.to_thread(
                    parse, json.dumps(rows, ensure_ascii=False, allow_nan=False), "application/json"
                )
            except (TypeError, ValueError, RecursionError):
                raise SourceError("Provide valid rows with 1 to 40 columns and up to 2 MiB") from None
            if parsed["clipped"]:
                raise SourceError("Use up to 1000 characters per cell")
            if preview:
                return self.describe({**entry, **parsed, "format": "local"})
            return self._save({**entry, **parsed, "format": "local", "at": int(self.clock())})

    async def manage(
        self, args: dict[str, Any], pages: dict[str, dict[str, Any]], *, in_use: Callable[[str], bool] | None = None
    ) -> dict[str, Any]:
        async with self._lock:
            entry = self.need(args.get("id"))
            self._check_revision(entry, args)
            key = entry["id"]
            title = args.get("title")
            if args.get("action") == "rename" and isinstance(title, str) and title.strip():
                return {"source": self._save({**entry, "title": " ".join(title.split())[:70]})}
            if args.get("action") != "remove" or title != entry["title"]:
                raise SourceError("To remove an unused source, supply its exact current title")
            if in_use and in_use(key):
                raise SourceError("A championship uses this source")
            if any(
                key in version.get("sources", [])
                for page in pages.values()
                for version in [page, *page.get("older", [])]
            ):
                raise SourceError("This source is still linked to a view or one of its saved versions")
            if self.folder:
                try:
                    (self.folder / f"{key}.json").unlink(missing_ok=True)
                except OSError:
                    raise SourceError("Could not remove this source") from None
            del self.kept[key]
            return {"removed": key}

    async def _replace(self, entry: dict[str, Any]) -> dict[str, Any]:
        try:
            async with asyncio.timeout(22):
                text, mime, final = await download(entry["url"])
                kind = entry["format"] or ("sc2links" if final == CATALOGUE else "")
                if kind == "sc2links" and (final != CATALOGUE or entry["path"]):
                    raise SourceError("Use the SC2Links public catalogue")
                parsed = await asyncio.to_thread(parse, text, mime, kind, entry["path"])
                if entry.get("fields") and set(entry["fields"]).isdisjoint(parsed["fields"]):
                    raise SourceError("All columns changed. The previous data is unchanged.")
        except SourceError:
            raise
        except (
            aiohttp.ClientError,
            TimeoutError,
            OSError,
            LookupError,
            ValueError,
            RecursionError,
            csv.Error,
            ET.ParseError,
        ):
            raise SourceError("Could not read the public source. The previous data is unchanged.") from None
        return self._save({**entry, **parsed, "at": int(self.clock())})

    def _save(self, entry: dict[str, Any]) -> dict[str, Any]:
        saved = {**entry, "revision": entry.get("revision", 0) + 1}
        if self.folder:
            try:
                self.folder.mkdir(parents=True, exist_ok=True)
                file = self.folder / f"{entry['id']}.json"
                temp = file.with_suffix(".tmp")
                temp.write_text(json.dumps(saved, ensure_ascii=False, allow_nan=False))
                os.replace(temp, file)
            except OSError:
                raise SourceError("Could not save this source") from None
        self.kept[saved["id"]] = saved
        return self.describe(saved)

    def _rows(self, entry: dict[str, Any], query: str) -> list[dict[str, Any]]:
        terms = fold(query).split()
        rows = entry["rows"]
        if not terms:
            return rows
        matches = []
        for row in rows:
            label = fold(" ".join(str(s) for s in row.values()))
            if all(word in label for word in terms):
                matches.append(row)
        return matches

    async def search(self, query: str, keys: Any = None) -> list[dict[str, Any]]:
        """Find matching snapshots without returning their contents or visiting their origins."""
        if not fold(query):
            raise SourceError("Use words or numbers to search the connected data")
        if keys is not None and (
            not isinstance(keys, list) or not 1 <= len(keys) <= 8 or not all(isinstance(k, str) for k in keys)
        ):
            raise SourceError("Choose 1 to 8 source ids or omit sources to search them all")
        async with self._search_lock:
            # Refreshes replace entire entries. Hold the versions that were selected at the start of this search.
            entries = [self.need(key) for key in dict.fromkeys(keys)] if keys is not None else list(self.kept.values())

            def scan() -> list[dict[str, Any]]:
                found = []
                for entry in entries:
                    hits = len(self._rows(entry, query))
                    if hits:
                        found.append({**self.describe(entry), "matches": hits})
                return sorted(found, key=lambda source: -source["matches"])

            return await asyncio.to_thread(scan)

    def read(
        self, key: Any, query: str = "", offset: int = 0, limit: int = 20, sort: str = "", descending: bool = False
    ) -> dict[str, Any]:
        entry = self.need(key)
        if type(offset) is not int or offset < 0 or type(limit) is not int or not 1 <= limit <= 100:
            raise SourceError("Use a nonnegative offset and a limit of 1 to 100")
        rows = self._rows(entry, query)
        if sort:
            if sort not in entry["fields"]:
                raise SourceError("Unknown sort column")

            def sort_key(row: dict[str, Any]) -> tuple[int, Any]:
                number = _number(row.get(sort))
                return (0, number) if number is not None else (1, fold(str(row.get(sort) or "")))

            rows = sorted(rows, key=sort_key, reverse=descending)
        page = []
        size = 0
        for row in rows[offset : offset + limit]:
            size += len(json.dumps(row, ensure_ascii=False).encode())
            if page and size > PAGE_BYTES:
                break
            page.append(row)
        return {
            "source": self.describe(entry),
            "total": len(rows),
            "offset": offset,
            "next": offset + len(page) if len(rows) > offset + len(page) else None,
            "rows": page,
        }

    def summary(self, key: Any, field: str, query: str = "") -> dict[str, Any]:
        """Count values across the entire filtered snapshot, independent of pagination."""
        entry = self.need(key)
        if field not in entry["fields"]:
            raise SourceError("Unknown column")
        rows = self._rows(entry, query)
        values = [row[field] for row in rows if row.get(field) not in (None, "")]
        counts = Counter((type(v), v) for v in values)
        data = {
            "field": field,
            "total": len(rows),
            "missing": len(rows) - len(values),
            "distinct": len(counts),
            "frequent": [{"value": v, "count": n} for (_, v), n in counts.most_common(10)],
        }
        numbers = [number for v in values if (number := _number(v)) is not None]
        if numbers and len(numbers) == len(values) and math.isfinite(total := sum(numbers)):
            data["numeric"] = {"min": min(numbers), "max": max(numbers), "sum": total, "mean": total / len(numbers)}
        return data


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        return None
    return number if math.isfinite(number) else None
