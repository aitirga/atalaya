"""The self-signed certificate: names, lifetime and the names it learns from browsers."""

from __future__ import annotations

import shutil
import ssl
import subprocess
from pathlib import Path

import pytest
from atalaya_server.tls import MAX_NAMES, VALID_DAYS, SelfSigned, certificate

pytestmark = pytest.mark.skipif(shutil.which("openssl") is None, reason="needs openssl")


def _openssl(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["openssl", *args], capture_output=True, text=True, check=False)  # noqa: S603, S607


def _alt_names(cert: Path) -> str:
    return _openssl("x509", "-noout", "-ext", "subjectAltName", "-in", str(cert)).stdout


def _handshake(server: ssl.SSLContext, name: str) -> str:
    """Run a TLS handshake in memory, as a browser asking for ``name``; returns the names on the certificate it got."""
    client_ctx = ssl.create_default_context()
    client_ctx.check_hostname = False
    client_ctx.verify_mode = ssl.CERT_NONE
    c_in, c_out, s_in, s_out = ssl.MemoryBIO(), ssl.MemoryBIO(), ssl.MemoryBIO(), ssl.MemoryBIO()
    client = client_ctx.wrap_bio(c_in, c_out, server_hostname=name)
    srv = server.wrap_bio(s_in, s_out, server_side=True)
    for _ in range(10):
        done = 0
        for side in (client, srv):
            try:
                side.do_handshake()
                done += 1
            except ssl.SSLWantReadError:
                pass
        s_in.write(c_out.read())
        c_in.write(s_out.read())
        if done == 2:
            break
    received = client.getpeercert(binary_form=True)
    assert received is not None
    pem = ssl.DER_cert_to_PEM_cert(received)
    return subprocess.run(  # noqa: S603
        ["openssl", "x509", "-noout", "-ext", "subjectAltName"],  # noqa: S607
        input=pem,
        capture_output=True,
        text=True,
        check=False,
    ).stdout


def test_names_the_default_and_allowed_hosts_and_lasts_less_than_825_days(tmp_path: Path) -> None:
    signed = SelfSigned(tmp_path, ["casa.example.org", "192.168.50.10"])
    assert signed.prepare()
    alt = _alt_names(signed.cert)
    assert "DNS:homeassistant.local" in alt
    assert "DNS:casa.example.org" in alt
    assert "IP Address:192.168.50.10" in alt
    assert VALID_DAYS <= 825
    assert _openssl("x509", "-checkend", str(826 * 86400), "-noout", "-in", str(signed.cert)).returncode != 0


def test_keeps_a_current_certificate_and_remakes_it_for_a_new_allowed_host(tmp_path: Path) -> None:
    assert SelfSigned(tmp_path).prepare()
    first = (tmp_path / "atalaya.crt").read_bytes()
    assert SelfSigned(tmp_path).prepare()
    assert (tmp_path / "atalaya.crt").read_bytes() == first
    assert SelfSigned(tmp_path, ["nuevo.lan"]).prepare()
    assert "DNS:nuevo.lan" in _alt_names(tmp_path / "atalaya.crt")


def test_learns_the_tailnet_name_from_the_browser(tmp_path: Path) -> None:
    signed = SelfSigned(tmp_path)
    assert signed.prepare()
    listening = signed.context()  # the socket keeps this one for good
    tailnet = "homeassistant.tail1234.ts.net"
    assert f"DNS:{tailnet}" in _handshake(listening, tailnet)
    assert tailnet in signed.names
    assert f"DNS:{tailnet}" in _alt_names(signed.cert)
    # Later connections, by that name or another, get the new certificate too.
    assert f"DNS:{tailnet}" in _handshake(listening, tailnet)
    assert f"DNS:{tailnet}" in _handshake(listening, "homeassistant.local")
    # And it remembers it after a restart.
    again = SelfSigned(tmp_path)
    assert again.prepare()
    assert "homeassistant.tail1234.ts.net" in again.names


def test_does_not_learn_public_names_or_grow_forever(tmp_path: Path) -> None:
    signed = SelfSigned(tmp_path)
    assert signed.prepare()
    assert signed.learn("evil.example.com") is None
    assert signed.learn("homeassistant.local") is None  # already there
    for index in range(MAX_NAMES + 5):
        signed.learn(f"host{index}.local")
    assert len(signed.names) == MAX_NAMES


def test_prefers_a_certificate_in_ssl(tmp_path: Path) -> None:
    ssl_dir = tmp_path / "ssl"
    signed = SelfSigned(ssl_dir)
    assert signed.prepare()
    (ssl_dir / "atalaya.crt").rename(ssl_dir / "fullchain.pem")
    (ssl_dir / "atalaya.key").rename(ssl_dir / "privkey.pem")
    context = certificate(ssl_dir, {}, tmp_path / "tls")
    assert context is not None
    assert context.sni_callback is None
    assert not (tmp_path / "tls").exists()
