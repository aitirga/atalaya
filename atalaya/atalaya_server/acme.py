"""A certificate that browsers trust for the public name, from Let's Encrypt, kept renewed.

Let's Encrypt gives a certificate for a name to whoever answers for it: it asks
for a file at ``http://<name>/.well-known/acme-challenge/<token>`` (port 80,
which the router forwards to `public_http_port`) and signs once it finds what it
expected there. Certificates last 90 days; this one is renewed a month before
it ends. Until the first one arrives the public port answers with a self-signed
certificate, which browsers warn about.

The protocol (RFC 8555) is small enough to speak here with `openssl` for the
keys and signatures, as tls.py already does, rather than bring a library and a
client along. Asking for a certificate tells Let's Encrypt the name, and the
name ends up in the public certificate logs: assume it is known.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import json
import shutil
import ssl
import subprocess
import time
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import aiohttp
from aiohttp import web

from .hub import log

DIRECTORY = "https://acme-v02.api.letsencrypt.org/directory"
RENEW_SECONDS = 30 * 24 * 3600
CHECK_SECONDS = 12 * 3600
RETRY_SECONDS = 3600  # Let's Encrypt allows five failed validations of a name per hour
POLL_SECONDS = 2.0
POLL_TRIES = 45
PLACEHOLDER_DAYS = 30
CHALLENGE_PATH = "/.well-known/acme-challenge/"


class AcmeError(Exception):
    """The certificate could not be had; the message says where it stopped."""


def b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode()


def _openssl(openssl: str, *args: str, data: bytes | None = None) -> bytes:
    result = subprocess.run(  # noqa: S603 - fixed arguments, no shell
        [openssl, *args], input=data, capture_output=True, timeout=60, check=False
    )
    if result.returncode != 0:
        raise AcmeError(f"openssl {args[0]}: {result.stderr.decode(errors='replace').strip()[:200]}")
    return result.stdout


class Account:
    """The key that speaks to Let's Encrypt for this house, made on first use and kept."""

    def __init__(self, path: Path, openssl: str) -> None:
        self.path = path
        self.openssl = openssl
        if not path.is_file():
            _openssl(openssl, "genrsa", "-out", str(path), "2048")
            path.chmod(0o600)
        modulus = _openssl(openssl, "rsa", "-in", str(path), "-noout", "-modulus").decode().strip()
        number = bytes.fromhex(modulus.partition("=")[2])
        self.jwk = {"e": "AQAB", "kty": "RSA", "n": b64(number.lstrip(b"\0"))}
        canonical = json.dumps(self.jwk, sort_keys=True, separators=(",", ":"))
        self.thumbprint = b64(hashlib.sha256(canonical.encode()).digest())

    def sign(self, data: bytes) -> bytes:
        return _openssl(self.openssl, "dgst", "-sha256", "-sign", str(self.path), data=data)


class Acme:
    """One conversation with an ACME server, enough to get a certificate for one name over HTTP."""

    def __init__(self, session: aiohttp.ClientSession, account: Account, directory: str = DIRECTORY) -> None:
        self.session = session
        self.account = account
        self.directory = directory
        self.urls: dict[str, str] = {}
        self.nonce = ""
        self.kid = ""
        self.poll_seconds = POLL_SECONDS

    async def _post(self, url: str, payload: Any, retry: bool = True) -> tuple[aiohttp.ClientResponse, bytes]:
        if not self.nonce:
            async with self.session.head(self.urls["newNonce"]) as response:
                self.nonce = response.headers.get("Replay-Nonce", "")
        header = {"alg": "RS256", "nonce": self.nonce, "url": url}
        header.update({"kid": self.kid} if self.kid else {"jwk": self.account.jwk})
        protected = b64(json.dumps(header).encode())
        body = "" if payload is None else b64(json.dumps(payload).encode())
        signature = await asyncio.to_thread(self.account.sign, f"{protected}.{body}".encode())
        message = {"protected": protected, "payload": body, "signature": b64(signature)}
        async with self.session.post(
            url, data=json.dumps(message), headers={"Content-Type": "application/jose+json"}
        ) as response:
            self.nonce = response.headers.get("Replay-Nonce", "")
            content = await response.read()
        if response.status >= 400:
            problem = _problem(content)
            if retry and problem.get("type", "").endswith(":badNonce"):
                return await self._post(url, payload, retry=False)
            raise AcmeError(f"{problem.get('detail') or problem.get('type') or response.status}"[:300])
        return response, content

    async def _poll(self, url: str, wanted: tuple[str, ...]) -> dict[str, Any]:
        for _ in range(POLL_TRIES):
            _, content = await self._post(url, None)
            thing = json.loads(content)
            if thing.get("status") in wanted:
                return thing
            if thing.get("status") == "invalid":
                raise AcmeError(_why(thing))
            await asyncio.sleep(self.poll_seconds)
        raise AcmeError("the certificate authority took too long")

    async def certificate(self, host: str, csr: bytes, challenges: dict[str, str]) -> bytes:
        """The certificate chain for `host`, as PEM. `challenges` is where the answers it asks for are served."""
        async with self.session.get(self.directory) as response:
            if response.status != 200:
                raise AcmeError(f"the certificate authority answered {response.status}")
            self.urls = await response.json(content_type=None)
        response, _ = await self._post(self.urls["newAccount"], {"termsOfServiceAgreed": True})
        self.kid = response.headers["Location"]
        response, content = await self._post(self.urls["newOrder"], {"identifiers": [{"type": "dns", "value": host}]})
        order_url, order = response.headers["Location"], json.loads(content)
        tokens: list[str] = []
        try:
            for url in order["authorizations"]:
                _, content = await self._post(url, None)
                authorization = json.loads(content)
                if authorization.get("status") == "valid":
                    continue
                challenge = next((c for c in authorization["challenges"] if c["type"] == "http-01"), None)
                if challenge is None:
                    raise AcmeError("the certificate authority offers no check over HTTP")
                challenges[challenge["token"]] = f"{challenge['token']}.{self.account.thumbprint}"
                tokens.append(challenge["token"])
                await self._post(challenge["url"], {})
                await self._poll(url, ("valid",))
            await self._post(order["finalize"], {"csr": b64(csr)})
            order = await self._poll(order_url, ("valid",))
        finally:
            for token in tokens:
                challenges.pop(token, None)
        _, chain = await self._post(order["certificate"], None)
        return chain


def _problem(content: bytes) -> dict[str, Any]:
    try:
        problem = json.loads(content)
    except ValueError:
        return {}
    return problem if isinstance(problem, dict) else {}


def _why(thing: dict[str, Any]) -> str:
    """Why an authorization or an order went invalid, in the authority's words."""
    for challenge in thing.get("challenges") or []:
        detail = (challenge.get("error") or {}).get("detail")
        if detail:
            return str(detail)[:300]
    return str((thing.get("error") or {}).get("detail") or "the certificate authority refused")[:300]


class PublicCertificate:
    """The certificate of the public port: Let's Encrypt's when there is one, a self-signed one meanwhile."""

    def __init__(
        self,
        folder: Path,
        host: str,
        directory: str = DIRECTORY,
        openssl: str | None = None,
        clock: Callable[[], float] = time.time,
    ) -> None:
        self.folder = folder
        self.host = host
        self.directory = directory
        self.openssl = openssl or shutil.which("openssl") or ""
        self.clock = clock
        self.key = folder / "host.key"
        self.chain = folder / "fullchain.pem"
        self.placeholder = folder / "placeholder.crt"
        self.challenges: dict[str, str] = {}  # token -> what Let's Encrypt must find there
        self.current: ssl.SSLContext | None = None
        self.until: float | None = None  # when the trusted certificate ends
        self.error = ""
        self.session: Callable[[], aiohttp.ClientSession] = aiohttp.ClientSession
        self.sleep: Callable[[float], Awaitable[None]] = asyncio.sleep

    # ---- files ------------------------------------------------------------------------------

    def _ends(self, path: Path) -> float | None:
        try:
            text = _openssl(self.openssl, "x509", "-enddate", "-noout", "-in", str(path)).decode()
            when = datetime.strptime(text.strip().partition("=")[2], "%b %d %H:%M:%S %Y %Z")
        except (AcmeError, ValueError, OSError):
            return None
        return when.replace(tzinfo=UTC).timestamp()

    def _load(self, certificate: Path) -> ssl.SSLContext:
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(certificate, self.key)
        context.sni_callback = self._on_connection
        self.current = context
        return context

    def _on_connection(self, connection: ssl.SSLObject, _name: str | None, _context: ssl.SSLContext) -> None:
        # The listening socket keeps the context it started with: move each connection to the newest.
        if self.current is not None and connection.context is not self.current:
            connection.context = self.current

    def prepare(self) -> ssl.SSLContext | None:
        """A context to listen with now: the trusted certificate if it is here, else one signed by ourselves."""
        if not self.openssl:
            log.warning("no openssl: the public port stays closed")
            return None
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            if not self.key.is_file():
                curve = ("-algorithm", "EC", "-pkeyopt", "ec_paramgen_curve:P-256")
                _openssl(self.openssl, "genpkey", *curve, "-out", str(self.key))
                self.key.chmod(0o600)
            ends = self._ends(self.chain) if self.chain.is_file() else None
            if ends is not None and ends > self.clock():
                with contextlib.suppress(ssl.SSLError):  # a chain for another key: start again
                    self.until = ends
                    return self._load(self.chain)
                self.until = None
            name = ("-subj", f"/CN={self.host}", "-addext", f"subjectAltName=DNS:{self.host}")
            _openssl(
                self.openssl, "req", "-x509", "-new", "-key", str(self.key), "-days", str(PLACEHOLDER_DAYS),
                *name, "-out", str(self.placeholder),
            )  # fmt: skip
            return self._load(self.placeholder)
        except (AcmeError, OSError, ssl.SSLError, subprocess.SubprocessError) as error:
            log.warning("could not prepare a certificate for %s (%s): the public port stays closed", self.host, error)
            return None

    # ---- renewal ------------------------------------------------------------------------------

    def due(self) -> bool:
        return self.until is None or self.until - self.clock() < RENEW_SECONDS

    async def renew(self) -> None:
        """Ask for a certificate and start using it."""
        account = await asyncio.to_thread(Account, self.folder / "account.key", self.openssl)
        csr = await asyncio.to_thread(
            _openssl, self.openssl, "req", "-new", "-key", str(self.key), "-subj", f"/CN={self.host}",
            "-addext", f"subjectAltName=DNS:{self.host}", "-outform", "DER",
        )  # fmt: skip
        async with self.session() as session:
            chain = await Acme(session, account, self.directory).certificate(self.host, csr, self.challenges)
        fresh = self.folder / "fullchain.new"
        fresh.write_bytes(chain)
        ends = self._ends(fresh)
        if ends is None:
            raise AcmeError("the certificate received cannot be read")
        fresh.replace(self.chain)
        self._load(self.chain)
        self.until, self.error = ends, ""
        log.info("certificate for %s valid until %s", self.host, datetime.fromtimestamp(ends, UTC).date())

    async def run(self) -> None:
        """Keep the certificate current: check twice a day, try again in an hour when it could not be had."""
        while True:
            wait = CHECK_SECONDS
            if self.due():
                try:
                    await self.renew()
                except (
                    AcmeError,
                    aiohttp.ClientError,
                    OSError,
                    TimeoutError,
                    KeyError,
                    ValueError,
                    ssl.SSLError,
                ) as error:
                    self.error = str(error) or type(error).__name__
                    wait = RETRY_SECONDS
                    log.warning(
                        "no certificate for %s yet (%s). Is port 80 of the router forwarded to this app's "
                        "public_http_port? Trying again in an hour.",
                        self.host,
                        self.error,
                    )
            await self.sleep(wait)

    def describe(self) -> dict[str, Any]:
        trusted = self.until is not None and self.until > self.clock()
        return {"trusted": trusted, "until": self.until if trusted else None, "error": self.error}


def challenge_app(certificate: PublicCertificate, https_port: int = 443) -> web.Application:
    """What plain HTTP on the public name answers: Let's Encrypt's checks, and the way to the secure page."""

    async def challenge(request: web.Request) -> web.Response:
        answer = certificate.challenges.get(request.match_info["token"])
        if answer is None:
            raise web.HTTPNotFound()
        return web.Response(text=answer, content_type="application/octet-stream")

    async def elsewhere(request: web.Request) -> web.Response:
        name = (request.host or "").rsplit(":", 1)[0].lower()
        if name != certificate.host:
            raise web.HTTPNotFound()
        port = "" if https_port == 443 else f":{https_port}"
        raise web.HTTPMovedPermanently(f"https://{certificate.host}{port}/")

    app = web.Application()
    app.router.add_get(CHALLENGE_PATH + "{token}", challenge)
    app.router.add_route("*", "/{anything:.*}", elsewhere)
    return app
