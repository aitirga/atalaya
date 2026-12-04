"""The public name's certificate, asked of a certificate authority that runs inside the test."""

from __future__ import annotations

import asyncio
import base64
import contextlib
import json
import shutil
import ssl
import subprocess
import time
from pathlib import Path

import aiohttp
import pytest
from aiohttp import web
from atalaya_server import acme
from atalaya_server.acme import AcmeError, PublicCertificate, challenge_app

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")

NAME = "casa.example.com"


def _openssl(*args: str, data: bytes | None = None) -> bytes:
    result = subprocess.run(["openssl", *args], input=data, capture_output=True, check=False)  # noqa: S603, S607
    assert result.returncode == 0, result.stderr.decode()
    return result.stdout


def _unb64(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class Authority:
    """Enough of Let's Encrypt to give a certificate: it checks every signature, nonce and challenge."""

    def __init__(self, folder: Path, challenge_port: int) -> None:
        self.folder = folder
        self.challenge_port = challenge_port
        self.nonces: set[str] = set()
        self.count = 0
        self.spoil_nonce = False  # refuse one request as Let's Encrypt does when a nonce went stale
        self.validated = False
        self.finalized = False
        self.account_key: Path | None = None
        self.requests: list[str] = []
        _openssl("req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "5", "-subj", "/CN=Test Authority",
                 "-keyout", str(folder / "ca.key"), "-out", str(folder / "ca.crt"))  # fmt: skip

    def nonce(self) -> str:
        self.count += 1
        self.nonces.add(f"nonce-{self.count}")
        return f"nonce-{self.count}"

    def reply(self, body, status: int = 200, **headers: str) -> web.Response:
        headers["Replay-Nonce"] = self.nonce()
        if isinstance(body, bytes):
            return web.Response(body=body, status=status, headers=headers)
        return web.json_response(body, status=status, headers=headers)

    async def read(self, request: web.Request):
        """The payload of a signed request, once its signature, nonce and address have been checked."""
        assert request.content_type == "application/jose+json"
        message = await request.json()
        header = json.loads(_unb64(message["protected"]))
        assert header["alg"] == "RS256" and header["url"] == str(request.url)
        if self.spoil_nonce:
            self.spoil_nonce = False
            self.nonces.discard(header["nonce"])
            problem = {"type": "urn:ietf:params:acme:error:badNonce", "detail": "stale nonce"}
            raise web.HTTPBadRequest(text=json.dumps(problem), headers={"Replay-Nonce": self.nonce()})
        assert header["nonce"] in self.nonces, "a nonce is used once"
        self.nonces.discard(header["nonce"])
        assert ("jwk" in header) != ("kid" in header)
        if "jwk" in header:
            assert request.path == "/account"
        else:
            assert header["kid"] == self.url(request, "/account/1")
        signed = f"{message['protected']}.{message['payload']}".encode()
        signature, public = self.folder / "signature", self.folder / "account.pub"
        signature.write_bytes(_unb64(message["signature"]))
        public.write_bytes(_openssl("rsa", "-in", str(self.account_key), "-pubout"))
        _openssl("dgst", "-sha256", "-verify", str(public), "-signature", str(signature), data=signed)
        self.requests.append(request.path)
        return json.loads(_unb64(message["payload"])) if message["payload"] else None

    @staticmethod
    def url(request: web.Request, path: str) -> str:
        return f"{request.scheme}://{request.host}{path}"

    def app(self) -> web.Application:
        url = self.url

        async def directory(request):
            return web.json_response(
                {
                    "newNonce": url(request, "/nonce"),
                    "newAccount": url(request, "/account"),
                    "newOrder": url(request, "/order"),
                }
            )

        async def nonce(_request):
            return web.Response(headers={"Replay-Nonce": self.nonce()})

        async def account(request):
            assert (await self.read(request)) == {"termsOfServiceAgreed": True}  # no e-mail, nothing else
            return self.reply({"status": "valid"}, 201, Location=url(request, "/account/1"))

        async def order(request):
            assert (await self.read(request)) == {"identifiers": [{"type": "dns", "value": NAME}]}
            return self.reply(self.order(request), 201, Location=url(request, "/order/1"))

        async def order_state(request):
            assert await self.read(request) is None
            return self.reply(self.order(request))

        async def authorization(request):
            assert await self.read(request) is None
            challenge = {"type": "http-01", "url": url(request, "/challenge/1"), "token": "tok-123"}
            other = {"type": "dns-01", "url": url(request, "/challenge/2"), "token": "tok-dns"}
            if self.validated is None:
                challenge["error"] = {"detail": f"{NAME}: connection refused"}
            status = {True: "valid", False: "pending", None: "invalid"}[self.validated]
            return self.reply({"status": status, "challenges": [other, challenge]})

        async def challenge(request):
            assert (await self.read(request)) == {}
            # As Let's Encrypt does: fetch the file over plain HTTP at the name (here, at the port it is forwarded to).
            async with aiohttp.ClientSession() as session:
                try:
                    address = f"http://127.0.0.1:{self.challenge_port}/.well-known/acme-challenge/tok-123"
                    async with session.get(address, headers={"Host": NAME}) as response:
                        found = await response.text() if response.status == 200 else ""
                except aiohttp.ClientError:
                    found = ""
            token, _, thumbprint = found.partition(".")
            self.validated = True if token == "tok-123" and len(_unb64(thumbprint)) == 32 else None
            return self.reply({"status": "processing"})

        async def finalize(request):
            assert self.validated is True
            csr = _unb64((await self.read(request))["csr"])
            text = _openssl("req", "-inform", "DER", "-noout", "-subject", data=csr).decode()
            assert NAME in text
            (self.folder / "request.pem").write_bytes(_openssl("req", "-inform", "DER", data=csr))
            _openssl("x509", "-req", "-in", str(self.folder / "request.pem"), "-CA", str(self.folder / "ca.crt"),
                     "-CAkey", str(self.folder / "ca.key"), "-CAcreateserial", "-days", "90",
                     "-out", str(self.folder / "issued.pem"))  # fmt: skip
            self.finalized = True
            return self.reply(self.order(request))

        async def certificate(request):
            assert await self.read(request) is None
            return self.reply((self.folder / "issued.pem").read_bytes() + (self.folder / "ca.crt").read_bytes())

        app = web.Application()
        app.router.add_get("/directory", directory)
        app.router.add_route("HEAD", "/nonce", nonce)
        app.router.add_post("/account", account)
        app.router.add_post("/order", order)
        app.router.add_post("/order/1", order_state)
        app.router.add_post("/authz/1", authorization)
        app.router.add_post("/challenge/1", challenge)
        app.router.add_post("/finalize/1", finalize)
        app.router.add_post("/certificate/1", certificate)
        return app

    def order(self, request: web.Request) -> dict:
        order = {
            "status": "valid" if self.finalized else "pending",
            "authorizations": [self.url(request, "/authz/1")],
            "finalize": self.url(request, "/finalize/1"),
        }
        if self.finalized:
            order["certificate"] = self.url(request, "/certificate/1")
        return order


def _served(context: ssl.SSLContext) -> bytes:
    """The certificate a browser gets from a server listening with `context`, after a handshake in memory."""
    client_context = ssl.create_default_context()
    client_context.check_hostname = False
    client_context.verify_mode = ssl.CERT_NONE
    c_in, c_out, s_in, s_out = ssl.MemoryBIO(), ssl.MemoryBIO(), ssl.MemoryBIO(), ssl.MemoryBIO()
    client = client_context.wrap_bio(c_in, c_out, server_hostname=NAME)
    server = context.wrap_bio(s_in, s_out, server_side=True)
    for _ in range(10):
        for side in (client, server):
            with contextlib.suppress(ssl.SSLWantReadError):
                side.do_handshake()
        s_in.write(c_out.read())
        c_in.write(s_out.read())
    return client.getpeercert(binary_form=True)


def _der(pem: Path) -> bytes:
    return ssl.PEM_cert_to_DER_cert(
        pem.read_text().split("-----END CERTIFICATE-----")[0] + "-----END CERTIFICATE-----\n"
    )


@pytest.fixture
async def world(tmp_path, aiohttp_server, monkeypatch):
    """Our certificate, the plain-HTTP port that answers for the name, and an authority that checks it."""
    monkeypatch.setattr(acme, "POLL_SECONDS", 0.01)
    (tmp_path / "authority").mkdir()
    (tmp_path / "ours").mkdir()
    certificate = PublicCertificate(tmp_path / "ours", NAME)
    plain = await aiohttp_server(challenge_app(certificate))
    authority = Authority(tmp_path / "authority", plain.port)
    authority.account_key = tmp_path / "ours" / "account.key"
    server = await aiohttp_server(authority.app())
    certificate.directory = f"http://127.0.0.1:{server.port}/directory"
    return certificate, authority, plain


async def test_a_self_signed_certificate_until_the_trusted_one_arrives(world):
    certificate, authority, _ = world
    context = certificate.prepare()
    assert context is not None
    assert certificate.describe() == {"trusted": False, "until": None, "error": ""}
    assert certificate.due()
    assert _served(context) == _der(certificate.placeholder)
    assert (certificate.key.stat().st_mode & 0o777) == 0o600

    authority.spoil_nonce = True  # the first signed request is refused for its nonce and sent again
    await certificate.renew()

    assert authority.requests[0] == "/account" and "/finalize/1" in authority.requests
    assert certificate.challenges == {}  # the answer is served only while it is being checked
    described = certificate.describe()
    assert described["trusted"] is True and described["error"] == ""
    assert 88 * 86400 < described["until"] - time.time() < 91 * 86400
    assert not certificate.due()
    # Connections on the socket that started with the self-signed certificate now get the new one.
    assert _served(context) == _der(certificate.chain)
    assert (certificate.key.parent / "account.key").stat().st_mode & 0o777 == 0o600

    # After a restart the certificate on disk is used as it is, and nothing is asked again.
    again = PublicCertificate(certificate.folder, NAME, certificate.directory)
    assert _served(again.prepare()) == _der(certificate.chain)
    assert not again.due()


async def test_it_is_renewed_a_month_before_it_ends(world):
    certificate, _, _ = world
    certificate.prepare()
    await certificate.renew()
    until = certificate.until
    certificate.clock = lambda: until - acme.RENEW_SECONDS - 60
    assert not certificate.due()
    certificate.clock = lambda: until - acme.RENEW_SECONDS + 60
    assert certificate.due()


async def test_without_the_port_forwarded_it_says_why_and_tries_again_later(world):
    certificate, authority, plain = world
    context = certificate.prepare()
    await plain.close()  # port 80 does not reach us

    waits = []

    async def sleep(seconds):
        waits.append(seconds)
        raise asyncio.CancelledError

    certificate.sleep = sleep
    with pytest.raises(asyncio.CancelledError):
        await certificate.run()

    assert waits == [acme.RETRY_SECONDS]
    assert "connection refused" in certificate.error
    assert certificate.describe()["trusted"] is False
    assert certificate.challenges == {}
    assert _served(context) == _der(certificate.placeholder)  # still answering, with the one it had
    assert not certificate.chain.exists()
    with pytest.raises(AcmeError):
        await certificate.renew()


async def test_plain_http_answers_the_checks_and_sends_everything_else_to_https(world, aiohttp_client):
    certificate, _, _ = world
    client = await aiohttp_client(challenge_app(certificate))
    certificate.challenges["tok"] = "tok.print"
    response = await client.get("/.well-known/acme-challenge/tok")
    assert response.status == 200 and await response.text() == "tok.print"
    assert (await client.get("/.well-known/acme-challenge/other")).status == 404
    response = await client.get("/api/health?x=1", headers={"Host": NAME}, allow_redirects=False)
    assert response.status == 301 and response.headers["Location"] == f"https://{NAME}/"
    # Whatever the internet calls us besides our name gets nothing, not even a hint of what is here.
    assert (await client.get("/", headers={"Host": "203.0.113.9"}, allow_redirects=False)).status == 404
    assert (await client.post("/", headers={"Host": NAME}, allow_redirects=False)).status == 301
