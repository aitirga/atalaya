"""Opt-in public paths for trusted local apps running on the Supervisor bridge."""

from __future__ import annotations

import asyncio
import ipaddress
import re
from collections.abc import Awaitable, Callable, Collection
from typing import Any

import aiohttp
from aiohttp import web
from yarl import URL

from .access import HSTS
from .hub import HubError

_RESERVED = {"api", "static", "mcp", "gastos", "foto-comida", "evento", "cancionero", "spotify", "assets", "informes"}
_POLICY = (
    "default-src 'self'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'; object-src 'none'; "
    "style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self' data:; "
    "worker-src 'self' blob:; media-src 'self' blob: data:; connect-src {base} blob: data:"
)
Reader = Callable[[str], Awaitable[Any]]


class WebApps:
    """Never use a client-supplied address or dispatch an app path to Atalaya's own routes."""

    def __init__(self, names: Collection[str], read: Reader) -> None:
        self.names = {
            name for name in names if isinstance(name, str) and re.fullmatch("[a-z][a-z0-9_]{0,40}", name)
        } - _RESERVED
        self.read = read
        self.locks = {name: asyncio.Lock() for name in self.names}
        self.targets: dict[str, tuple[float, URL]] = {}
        # Told the app, method and path of each change an app accepted, never what it carried.
        self.heard: Callable[[str, str, str], None] | None = None

    async def target(self, name: str) -> URL:
        # Resolve the current container, including after a Supervisor restart. Group the
        # service worker's simultaneous requests into one lookup.
        async with self.locks[name]:
            now = asyncio.get_running_loop().time()
            entry = self.targets.get(name)
            if entry and entry[0] > now:
                return entry[1]
            slug = f"local_{name}"
            info = await self.read(f"/addons/{slug}/info")
            if (
                not isinstance(info, dict)
                or info.get("slug") != slug
                or info.get("state") != "started"
                or info.get("host_network")
            ):
                raise HubError("App unavailable")
            address = ipaddress.IPv4Address(info["ip_address"])
            if address not in ipaddress.ip_network("172.30.33.0/24"):
                raise HubError("Not a Supervisor app address")
            target = URL.build(scheme="http", host=str(address), port=8080)
            self.targets[name] = (now + 5, target)
            return target

    def matches(self, request: web.Request) -> bool:
        return request.path.startswith("/") and request.path.split("/", 2)[1] in self.names

    async def serve(self, request: web.Request) -> web.StreamResponse:
        name, slash, path = request.path[1:].partition("/")
        # Packaged Electron uses file:// (serialized as null). Only Cosecre's
        # bearer API accepts it. Never grant credentialed CORS or pass cookies.
        api = name == "cosecre" and path.startswith("api/v1/")
        origin = request.headers.get("Origin")
        desktop = api and origin in ("null", "file://")
        methods = ("GET", "HEAD", "POST", "PUT", "DELETE", "PATCH")
        extra = {}
        if desktop:
            extra = {
                "Access-Control-Allow-Origin": origin,
                "Access-Control-Expose-Headers": "Content-Disposition, Content-Range",
                "Vary": "Origin",
            }
            if request.method == "OPTIONS" and request.headers.get("Access-Control-Request-Method") in methods:
                return web.Response(
                    status=204,
                    headers={
                        **extra,
                        "Access-Control-Allow-Methods": ", ".join(methods),
                        "Access-Control-Allow-Headers": "Authorization, Content-Type, Accept, Range, X-Sha256",
                    },
                )
        if request.method not in methods:
            raise web.HTTPForbidden()
        if request.method not in {"GET", "HEAD"} and not desktop and origin not in (None, f"https://{request.host}"):
            raise web.HTTPForbidden()
        if not slash:
            return web.Response(status=308, headers={"Location": f"/{name}/"})
        if path.startswith("/") or "\\" in path or any(p in (".", "..") for p in path.split("/")):
            raise web.HTTPBadRequest()
        # Explicit allowlists both ways. In particular no cookies, Set-Cookie, redirects,
        # proxy headers, scope overrides, or Supervisor credentials cross this boundary.
        headers = {
            k: request.headers[k]
            for k in ("Authorization", "Content-Type", "Accept", "X-Sha256")
            if k in request.headers
        }
        if api:
            headers["Accept-Encoding"] = "identity"
            if "Range" in request.headers:
                headers["Range"] = request.headers["Range"]
        headers["X-Real-IP"] = request.remote or "unknown"
        # Relay large uploads without buffering them in the dashboard.
        size = request.content_length
        if request.headers.get("Content-Encoding"):
            raise web.HTTPUnsupportedMediaType()
        if size and size > 40_000_000:
            raise web.HTTPRequestEntityTooLarge(max_size=40_000_000, actual_size=size)
        if size:
            headers["Content-Length"] = str(size)
            body = request.content
        else:
            body = await request.read()
        timeout = aiohttp.ClientTimeout(total=600 if api else 45, sock_connect=3)
        try:
            target = await self.target(name)
            url = target.with_path("/" + path).with_query(request.query)
            async with (
                aiohttp.ClientSession(timeout=timeout, cookie_jar=aiohttp.DummyCookieJar()) as client,
                client.request(request.method, url, data=body, headers=headers, allow_redirects=False) as r,
            ):
                if 300 <= r.status < 400:
                    return web.Response(status=502)
                if self.heard and r.status < 300 and request.method not in {"GET", "HEAD"}:
                    self.heard(name, request.method, path)
                if api:
                    # Do not buffer installers, large exports or streamed answers in the panel.
                    for key in (
                        "Content-Type",
                        "Content-Length",
                        "Content-Range",
                        "Accept-Ranges",
                        "Content-Disposition",
                    ):
                        if key in r.headers:
                            extra[key] = r.headers[key]
                    extra.update(
                        {
                            "Cache-Control": "no-store",
                            "Content-Security-Policy": "default-src 'none'; sandbox",
                            "X-Content-Type-Options": "nosniff",
                            "Strict-Transport-Security": HSTS,
                            "Referrer-Policy": "no-referrer",
                        }
                    )
                    response = web.StreamResponse(status=r.status, headers=extra)
                    await response.prepare(request)
                    async for chunk in r.content.iter_chunked(65536):
                        await response.write(chunk)
                    await response.write_eof()
                    return response
                return web.Response(
                    status=r.status,
                    body=await r.read(),
                    headers={
                        "Content-Type": r.headers.get("Content-Type", "application/octet-stream"),
                        "Content-Security-Policy": _POLICY.format(base=f"https://{request.url.host}/{name}/"),
                        "Cache-Control": "no-store"
                        if path.startswith("api/") or path in ("", "index.html", "sw.js")
                        else "no-cache",
                    },
                )
        except (HubError, aiohttp.ClientError, TimeoutError, ValueError, KeyError):
            self.targets.pop(name, None)
            return web.Response(status=503, text="Application temporarily unavailable")
