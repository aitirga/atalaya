"""Reports, measurements and previews that Aitor's agents publish, read from anywhere by Aitor alone.

They are published with a token of their own (`Authorization: Bearer`), from home or from the internet, and
read at /assets/ (also /informes) with one of Aitor's devices: recognised at home or admitted outside
(access.py). `tools/atalaya_publica.py` is the command that publishes them.

A report is a page somebody else wrote, so it never gets the house's origin. It is sent with a sandbox
that takes its origin away: no cookies, no storage, no call to Atalaya that would count as our own page's.
Browsers then send no cookie for its pictures and scripts either, so opening a report leads to an address
with a ticket: it lasts some hours, belongs to that one report, and gives its files. The page itself still
asks for the device's key, so a copied address opens nothing on somebody else's browser.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import html
import json
import mimetypes
import re
import secrets
import shutil
import stat
import tempfile
import time
import unicodedata
import zipfile
from pathlib import Path, PurePosixPath
from typing import IO, Any
from urllib.parse import quote

from aiohttp import web

from . import __version__
from .access import ACCESS, DEVICE, same_origin
from .hub import log
from .nutrition.records import AITOR
from .viewer import normalize_address

API = "/api/informes"
PAGE = "/informes"
TICKETS = f"{PAGE}/v/"
MAX_UPLOAD = 200_000_000
MAX_FILES = 5000
MAX_TOTAL = 5_000_000_000  # everything published, unpacked
TICKET_SECONDS = 12 * 3600
WRONG_TOKENS = (20, 600)  # per address
FIELDS = {"project": 60, "key": 80, "title": 120, "group": 40, "note": 400}
_IDENT = re.compile(r"[a-z0-9]{16}")
# Straight to the browser's own viewer, which a sandbox would stop.
_BARE = ("application/pdf",)

mimetypes.add_type("text/markdown", ".md")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("image/webp", ".webp")


class ReportError(ValueError):
    """What is wrong with something published; the message is for who published it."""


def _clean(value: Any, size: int) -> str:
    text = "".join(c for c in str(value or "") if unicodedata.category(c)[0] != "C")
    return " ".join(text.split())[:size]


def _file_name(value: str) -> str:
    name = _clean(PurePosixPath(value.replace("\\", "/")).name, 120)
    if not name or name.startswith("."):
        raise ReportError("falta el nombre del archivo")
    return name


def unpack(archive: Path, folder: Path, most: int) -> None:
    """Unpack a zip of plain files inside `folder`, counting what really comes out of it."""
    try:
        with zipfile.ZipFile(archive) as packed:
            entries = [entry for entry in packed.infolist() if not entry.is_dir()]
            if not 1 <= len(entries) <= MAX_FILES:
                raise ReportError(f"el zip debe tener entre 1 y {MAX_FILES} archivos")
            left = most
            for entry in entries:
                parts = entry.filename.split("/")
                mode = entry.external_attr >> 16
                if (
                    "\\" in entry.filename
                    or any(p in ("", ".", "..") or p.startswith(".") or "\0" in p for p in parts)
                    or (stat.S_IFMT(mode) and not stat.S_ISREG(mode))
                ):
                    raise ReportError(f"el zip tiene una ruta no permitida: {_clean(entry.filename, 80)}")
                target = folder.joinpath(*parts)
                target.parent.mkdir(parents=True, exist_ok=True)
                with packed.open(entry) as source, target.open("xb") as out:
                    while chunk := source.read(1 << 20):
                        left -= len(chunk)
                        if left < 0:
                            raise ReportError("el contenido descomprimido es demasiado grande")
                        out.write(chunk)
    except (zipfile.BadZipFile, OSError, RuntimeError, NotImplementedError) as error:
        raise ReportError(f"no se pudo descomprimir el zip ({type(error).__name__})") from error


def _contents(title: str, files: list[str]) -> str:
    """The page of a folder that came without an index.html."""
    rows = []
    for name in files:
        link, shown = html.escape(quote(name)), html.escape(name)
        kind = mimetypes.guess_type(name)[0] or ""
        picture = f'<img loading="lazy" src="{link}" alt="">' if kind.startswith("image/") else ""
        rows.append(f'<li><a href="{link}">{picture}{shown}</a></li>')
    return _document(title, f"<h1>{html.escape(title)}</h1><ul>{''.join(rows)}</ul>")


STYLE = """
:root { color-scheme: light dark; --card: #fff; --back: #eef2f9; --ink: #141824; --soft: #5b6478; --line: #d9e0ec;
  --go: #2160e8 }
@media (prefers-color-scheme: dark) { :root { --card: #1a2130; --back: #0f141f; --ink: #eef2fa; --soft: #a3adc2;
  --line: #2b3447; --go: #8fb4ff } }
* { box-sizing: border-box }
body { margin: 0; background: var(--back); color: var(--ink); font: 16px/1.45 system-ui, sans-serif }
main { max-width: 760px; margin: auto;
  padding: max(20px, env(safe-area-inset-top)) 16px calc(40px + env(safe-area-inset-bottom)) }
h1 { font-size: 28px; margin: 12px 0 20px }
h2 { font-size: 15px; color: var(--soft); margin: 26px 4px 8px }
a { color: var(--go) }
ul { list-style: none; margin: 0; padding: 0 }
li { display: flex; align-items: center; margin: 8px 0; overflow: hidden; background: var(--card);
  border: 1px solid var(--line); border-radius: 18px }
li a { flex: 1; min-width: 0; padding: 14px 16px; color: inherit; text-decoration: none; overflow-wrap: anywhere }
li small { display: block; color: var(--soft) }
li img { display: block; max-width: 100%; border-radius: 10px; margin-bottom: 8px }
button { width: 48px; height: 48px; border: 0; background: none; color: var(--soft); font-size: 22px }
"""


def _document(title: str, body: str, script: str = "") -> str:
    return (
        '<!doctype html><html lang="es"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">'
        f"<title>{html.escape(title)}</title><style>{STYLE}</style>{script}</head>"
        f"<body><main>{body}</main></body></html>"
    )


class Reports:
    """What is published, a folder each: `item.json` and its `files`."""

    def __init__(self, folder: Path, clock: Any = time.time) -> None:
        self.folder = folder
        self.clock = clock
        self.lock = asyncio.Lock()
        self.token = self._secret("token")
        self._signing = self._secret("signing").encode()
        self.items: dict[str, dict[str, Any]] = {}
        for left in folder.glob(".new-*"):  # an upload cut by a restart
            shutil.rmtree(left, ignore_errors=True)
        for path in folder.glob("*/item.json"):
            with contextlib.suppress(OSError, ValueError, KeyError):
                item = json.loads(path.read_text())
                if item["id"] == path.parent.name and _IDENT.fullmatch(item["id"]):
                    self.items[item["id"]] = item

    def _secret(self, name: str) -> str:
        path = self.folder / name
        with contextlib.suppress(OSError):
            if kept := path.read_text().strip():
                return kept
        made = secrets.token_urlsafe(32)
        path.touch(mode=0o600)
        path.write_text(made)
        return made

    def allows(self, header: str | None) -> bool:
        scheme, _, given = (header or "").partition(" ")
        return scheme.lower() == "bearer" and hmac.compare_digest(given.strip().encode(), self.token.encode())

    # ---- tickets -------------------------------------------------------------------------------

    def _sign(self, ident: str, until: int) -> str:
        # The edition counts too: a replaced report leaves no old address open.
        text = f"{ident}.{until}.{self.items[ident]['sha256']}"
        return hmac.new(self._signing, text.encode(), hashlib.sha256).hexdigest()[:40]

    def ticket(self, ident: str) -> str:
        until = int(self.clock()) + TICKET_SECONDS
        return f"{ident}.{until}.{self._sign(ident, until)}"

    def holder(self, ticket: str) -> dict[str, Any] | None:
        ident, _, rest = ticket.partition(".")
        until, _, signature = rest.partition(".")
        if ident not in self.items or not re.fullmatch(r"\d{1,12}", until) or int(until) < self.clock():
            return None
        right = hmac.compare_digest(signature.encode(), self._sign(ident, int(until)).encode())
        return self.items[ident] if right else None

    # ---- what is kept ----------------------------------------------------------------------------

    def file(self, item: dict[str, Any], path: str) -> Path | None:
        """One file of a report, never anything outside its folder."""
        base = (self.folder / item["id"] / "files").resolve()
        target = (base / path).resolve()
        return target if target.is_relative_to(base) and target.is_file() else None

    def _keep(self, upload: Path, staged: Path, name: str, fields: dict[str, str], digest: str) -> dict[str, Any]:
        files = staged / "files"
        files.mkdir()
        used = sum(item["bytes"] for item in self.items.values())
        room = MAX_TOTAL - used
        if name.lower().endswith(".zip"):
            unpack(upload, files, min(room, 2 * MAX_UPLOAD))
        else:
            if upload.stat().st_size > room:
                raise ReportError("no queda sitio: retira antes alguna publicación")
            upload.replace(files / name)
        upload.unlink(missing_ok=True)
        found = sorted(p.relative_to(files).as_posix() for p in files.rglob("*") if p.is_file())
        title = fields["title"] or name
        entry = "index.html" if "index.html" in found else found[0]
        if len(found) > 1 and entry != "index.html":
            (files / "index.html").write_text(_contents(title, found))
            entry = "index.html"
        now = self.clock()
        key = fields["key"] or PurePosixPath(name).stem
        old = next((i for i in self.items.values() if (i["project"], i["key"]) == (fields["project"], key)), None)
        item = {
            **fields,
            "id": old["id"] if old else "".join(secrets.choice("abcdefghijkmnpqrstuvwxyz23456789") for _ in range(16)),
            "key": key,
            "title": title,
            "entry": entry,
            "files": len(found),
            "bytes": sum((files / f).stat().st_size for f in found),
            "sha256": digest,
            "created": old["created"] if old else now,
            "updated": now,
        }
        (staged / "item.json").write_text(json.dumps(item, ensure_ascii=False))
        place, aside = self.folder / item["id"], self.folder / f".new-{item['id']}-old"
        if place.exists():
            place.replace(aside)
        staged.replace(place)
        shutil.rmtree(aside, ignore_errors=True)
        self.items[item["id"]] = item
        return item

    async def publish(self, stream: Any, name: str, fields: dict[str, str]) -> dict[str, Any]:
        """Keep what comes in `stream` whole, or nothing of it. The same project and key replace what was there."""
        name = _file_name(name)
        if not fields["project"]:
            raise ReportError("falta el proyecto")
        staged = self.folder / f".new-{secrets.token_hex(8)}"
        staged.mkdir()
        try:
            digest, size = hashlib.sha256(), 0
            with (staged / "upload").open("wb") as out:
                async for chunk in stream.iter_chunked(1 << 18):
                    size += len(chunk)
                    if size > MAX_UPLOAD:
                        raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=size)
                    digest.update(chunk)
                    out.write(chunk)
            if not size:
                raise ReportError("no ha llegado ningún contenido")
            async with self.lock:
                return await asyncio.to_thread(self._keep, staged / "upload", staged, name, fields, digest.hexdigest())
        finally:
            await asyncio.to_thread(shutil.rmtree, staged, True)

    def _current(self, ident: str, expected: str | None) -> dict[str, Any]:
        item = self.items.get(ident)
        if item is None:
            raise web.HTTPNotFound(text="no existe esa publicación")
        if expected and expected != f'"{item["updated"]}"':
            raise web.HTTPPreconditionFailed(text="la publicación ha cambiado")
        return item

    async def edit(self, ident: str, expected: str | None, fields: dict[str, str]) -> dict[str, Any]:
        async with self.lock:
            item = {**self._current(ident, expected), **fields, "updated": self.clock()}
            folder = self.folder / ident
            pending = folder / "item.tmp"
            pending.write_text(json.dumps(item, ensure_ascii=False))
            pending.replace(folder / "item.json")
            self.items[ident] = item
            return item

    async def remove(self, ident: str, expected: str | None = None) -> None:
        async with self.lock:
            self._current(ident, expected)
            # A restart must not bring back a removed item, even if cleanup was interrupted.
            trash = self.folder / f".new-{ident}-deleted"
            (self.folder / ident).replace(trash)
            del self.items[ident]
            await asyncio.to_thread(shutil.rmtree, trash, True)

    def download(self, item: dict[str, Any]) -> tuple[str, IO[bytes]]:
        """Open a snapshot under the publication lock. aiohttp closes it after streaming."""
        folder = self.folder / item["id"] / "files"
        if item["files"] == 1 and "/" not in item["entry"]:
            return item["entry"], (folder / item["entry"]).open("rb")
        out = tempfile.TemporaryFile()  # noqa: SIM115 - ownership passes to the response
        try:
            with zipfile.ZipFile(out, "w") as archive:
                for path in sorted(folder.rglob("*")):
                    if path.is_file():
                        archive.write(path, path.relative_to(folder).as_posix())
            out.seek(0)
            return f"{item['id']}.zip", out
        except BaseException:
            out.close()
            raise


REPORTS: web.AppKey[Reports] = web.AppKey("reports")


def _policy(request: web.Request, base: str) -> str:
    """No origin, and nothing to load or call but the report's own files."""
    own = f"{request.scheme}://{request.host}{base}"
    return (
        "sandbox allow-scripts allow-popups allow-popups-to-escape-sandbox allow-downloads allow-modals; "
        f"default-src {own} data: blob:; script-src {own} 'unsafe-inline' 'unsafe-eval' blob:; "
        f"style-src {own} 'unsafe-inline'; connect-src {own} data: blob:; worker-src {own} blob:; "
        "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'"
    )


def setup(app: web.Application, reports: Reports, hub: Any, *, demo: bool = False) -> None:
    """The publisher's calls under /api/informes and Aitor's pages under /informes."""
    app[REPORTS] = reports
    web_dir = Path(__file__).resolve().parent.parent / "web"
    template = (web_dir / "assets.html").read_text()
    digest = hashlib.sha256((__version__ + template).encode())
    for resource in ("js/informes.js", "css/assets.css"):
        digest.update((web_dir / "static" / resource).read_bytes())
    build = digest.hexdigest()[:16]
    template = template.replace("__BUILD__", build)

    def outside(request: web.Request) -> bool:
        access = request.app.get(ACCESS)
        return access is not None and access.outside(request)

    async def is_aitor(request: web.Request) -> bool:
        if demo:
            return request.remote in ("127.0.0.1", "::1")
        access = request.app.get(ACCESS)
        if access is None:
            viewer = await hub.identify(normalize_address(request.remote))
        else:
            if access.outside(request) and DEVICE not in request:
                device = access.device_of(request)
                if device is None:
                    return False
                request[DEVICE] = device
            viewer = await access.viewer(request)
        return viewer.person == AITOR and not viewer.guest

    async def reader(request: web.Request) -> None:
        if not await is_aitor(request):
            raise web.HTTPForbidden(text="Los informes solo se abren desde un dispositivo de Aitor.")

    def publisher(request: web.Request) -> bool:
        """Whether it carries the token. A wrong one is turned away, and too many wrong ones from an address too."""
        given = request.headers.get("Authorization")
        if given is None:
            return False
        if reports.allows(given):
            return True
        access = request.app.get(ACCESS)
        if access and not access.limiter.allow(
            "publish", normalize_address(request.remote), *WRONG_TOKENS, access.clock()
        ):
            raise web.HTTPTooManyRequests(text="too many requests")
        raise web.HTTPUnauthorized(text="token no válido")

    async def either(request: web.Request) -> None:
        if not publisher(request):
            if request.method != "GET" and not same_origin(request):
                raise web.HTTPForbidden(text="cross-origin request refused")
            if not await is_aitor(request):
                raise web.HTTPUnauthorized(text="falta el token")

    def base(request: web.Request) -> str:
        access = request.app.get(ACCESS)
        return f"https://{access.host}" if access else str(request.url.origin())

    def told(request: web.Request, item: dict[str, Any]) -> dict[str, Any]:
        return {**item, "revision": str(item["updated"]), "url": f"{base(request)}{PAGE}/{item['id']}/"}

    def newest() -> list[dict[str, Any]]:
        return sorted(reports.items.values(), key=lambda item: -item["updated"])

    def one(request: web.Request) -> dict[str, Any]:
        item = reports.items.get(request.match_info["ident"])
        if item is None:
            raise web.HTTPNotFound(text="no existe esa publicación")
        return item

    async def publish(request: web.Request) -> web.Response:
        if not publisher(request):
            raise web.HTTPUnauthorized(text="falta el token")
        if request.headers.get("Content-Encoding"):
            raise web.HTTPUnsupportedMediaType()
        if (request.content_length or 0) > MAX_UPLOAD:
            raise web.HTTPRequestEntityTooLarge(max_size=MAX_UPLOAD, actual_size=request.content_length or 0)
        fields = {name: _clean(request.query.get(name), size) for name, size in FIELDS.items()}
        try:
            item = await reports.publish(request.content, request.query.get("name", ""), fields)
        except ReportError as error:
            return web.json_response({"ok": False, "error": str(error)}, status=400)
        log.info("published %s (%d files, %d bytes)", item["id"], item["files"], item["bytes"])
        return web.json_response({"ok": True, "item": told(request, item)})

    async def listing(request: web.Request) -> web.Response:
        await either(request)
        return web.json_response(
            {"ok": True, "items": [told(request, item) for item in newest()], "build": build},
            headers={"Cache-Control": "no-store"},
        )

    async def describe(request: web.Request) -> web.Response:
        await either(request)
        return web.json_response({"ok": True, "item": told(request, one(request))})

    async def content(request: web.Request) -> web.StreamResponse:
        """A file as it was kept, for who published it to check it: never as a page of this origin."""
        if not publisher(request):
            raise web.HTTPUnauthorized(text="falta el token")
        item = one(request)
        path = reports.file(item, request.match_info["path"] or item["entry"])
        if path is None:
            raise web.HTTPNotFound()
        return web.FileResponse(path, headers={"Content-Type": "application/octet-stream", "Cache-Control": "no-store"})

    async def remove(request: web.Request) -> web.Response:
        await either(request)
        await reports.remove(request.match_info["ident"], request.headers.get("If-Match"))
        return web.json_response({"ok": True})

    async def key(request: web.Request) -> web.Response:
        """The publisher's token, to Aitor's own devices on the home network or the tailnet. Never to the internet."""
        if outside(request) or not same_origin(request):
            raise web.HTTPForbidden(text="solo desde casa")
        await reader(request)
        return web.json_response(
            {"ok": True, "token": reports.token, "url": base(request)}, headers={"Cache-Control": "no-store"}
        )

    async def edit(request: web.Request) -> web.Response:
        await either(request)
        try:
            data = await request.json()
        except ValueError as exc:
            raise web.HTTPBadRequest() from exc
        if not isinstance(data, dict) or not data or data.keys() - {"title", "group", "note"}:
            raise web.HTTPBadRequest()
        fields = {k: _clean(v, FIELDS[k]) for k, v in data.items() if isinstance(v, str)}
        if len(fields) != len(data) or fields.get("title") == "":
            raise web.HTTPBadRequest()
        item = await reports.edit(request.match_info["ident"], request.headers.get("If-Match"), fields)
        return web.json_response({"ok": True, "item": told(request, item)})

    async def download(request: web.Request) -> web.Response:
        await reader(request)
        async with reports.lock:
            name, stream = await asyncio.to_thread(reports.download, one(request))
        return web.Response(
            body=stream,
            content_type="application/octet-stream",
            headers={
                "Cache-Control": "private, no-store",
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(name, safe='')}",
            },
        )

    async def shelf(request: web.Request) -> web.Response:
        await reader(request)
        items = [told(request, item) for item in newest()]
        return web.Response(
            text=template.replace("__ITEMS__", html.escape(json.dumps(items, ensure_ascii=False), quote=False)),
            content_type="text/html",
            headers={"Cache-Control": "private, no-store"},
        )

    async def enter(request: web.Request) -> web.Response:
        await reader(request)
        item = one(request)
        where = f"{TICKETS}{reports.ticket(item['id'])}/{quote(item['entry'])}"
        return web.Response(status=302, headers={"Location": where, "Cache-Control": "no-store"})

    async def view(request: web.Request) -> web.StreamResponse:
        item = reports.holder(request.match_info["ticket"])
        if item is None:
            access = request.app.get(ACCESS)
            if access and outside(request):
                access.knock(request)
            ident = request.match_info["ticket"].partition(".")[0]
            if ident in reports.items and await is_aitor(request):  # an old address of his: a new ticket
                return web.Response(status=302, headers={"Location": f"{PAGE}/{ident}/", "Cache-Control": "no-store"})
            raise web.HTTPNotFound()
        # What is opened as a page needs the device's key; only its pictures, scripts and data go with the ticket.
        # A browser that does not say what it wants it for is asked for the key too.
        if request.headers.get("Sec-Fetch-Dest", "document") in ("document", "iframe", "frame", "embed", "object"):
            await reader(request)
        path = reports.file(item, request.match_info["path"] or item["entry"])
        if path is None:
            raise web.HTTPNotFound()
        kind = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        if kind.startswith("text/") or kind in ("application/json", "image/svg+xml"):
            kind += "; charset=utf-8"
        headers = {
            "Content-Type": kind,
            "Cache-Control": "private, no-cache",
            "Access-Control-Allow-Origin": "*",  # the page has no origin; the ticket is what gives the file
        }
        if kind not in _BARE:
            headers["Content-Security-Policy"] = _policy(request, f"{TICKETS}{request.match_info['ticket']}/")
        return web.FileResponse(path, headers=headers)

    app.router.add_post(API, publish)
    app.router.add_get(API, listing)
    app.router.add_post(f"{API}/clave", key)
    app.router.add_get(f"{API}/{{ident}}", describe)
    app.router.add_get(f"{API}/{{ident}}/{{path:.*}}", content)
    app.router.add_delete(f"{API}/{{ident}}", remove)
    app.router.add_patch(f"{API}/{{ident}}", edit)
    for route in ("/assets", "/assets/", PAGE, f"{PAGE}/"):
        app.router.add_get(route, shelf)
    app.router.add_get("/assets/{ident}/download", download)
    app.router.add_get(f"{TICKETS}{{ticket}}/{{path:.*}}", view)
    app.router.add_get(f"{PAGE}/{{ident}}/", enter)
