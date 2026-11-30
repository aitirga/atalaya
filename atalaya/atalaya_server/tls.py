"""The self-signed certificate for HTTPS, made for every name the page is reached by.

Browsers only lend the microphone to a secure page, and without a certificate of
its own in /ssl Atalaya signs one itself. A browser refuses it outright, with no
"visit anyway", when it does not name the address in the bar or lasts longer
than Apple's limit of 825 days. So the certificate lasts 820 days, is renewed a
month before it ends, and learns names: when a browser asks (through SNI) for a
private name it does not cover yet, such as the tailnet's
``homeassistant.<tailnet>.ts.net``, it is remade with that name added and the
browser asks once more to trust it.
"""

from __future__ import annotations

import ipaddress
import shutil
import ssl
import subprocess
from collections.abc import Collection
from pathlib import Path

from .app import is_private_name
from .hub import log

DEFAULT_NAMES = ("homeassistant.local", "homeassistant", "localhost", "127.0.0.1")
VALID_DAYS = 820  # Apple refuses TLS certificates valid for more than 825 days
RENEW_SECONDS = 30 * 24 * 3600
MAX_NAMES = 24  # names learned from browsers stop here, so a noisy device cannot grow it forever


def _is_ip(name: str) -> bool:
    try:
        ipaddress.ip_address(name.strip("[]"))
    except ValueError:
        return False
    return True


def _clean(name: str) -> str:
    return name.strip().lower().rstrip(".").strip("[]")


class SelfSigned:
    """A self-signed certificate kept in ``folder``, remade when a name is missing or it is about to end."""

    def __init__(self, folder: Path, extra_hosts: Collection[str] = (), openssl: str | None = None) -> None:
        self.folder = folder
        self.extra_hosts = [_clean(name) for name in extra_hosts if _clean(name)]
        self.openssl = openssl or shutil.which("openssl") or ""
        self.cert = folder / "atalaya.crt"
        self.key = folder / "atalaya.key"
        self.names_file = folder / "names"
        self.names: list[str] = []
        self.current: ssl.SSLContext | None = None

    def _stored_names(self) -> list[str]:
        try:
            return [line for line in self.names_file.read_text().split() if line]
        except OSError:
            return []

    def _ends_soon(self) -> bool:
        result = subprocess.run(  # noqa: S603 - fixed arguments, no shell
            [self.openssl, "x509", "-checkend", str(RENEW_SECONDS), "-noout", "-in", str(self.cert)],
            capture_output=True,
            timeout=30,
            check=False,
        )
        return result.returncode != 0

    def _make(self, names: list[str]) -> None:
        alt = ",".join(f"IP:{name}" if _is_ip(name) else f"DNS:{name}" for name in names)
        subprocess.run(  # noqa: S603 - fixed arguments, no shell
            [
                self.openssl,
                "req",
                "-x509",
                "-newkey",
                "ec",
                "-pkeyopt",
                "ec_paramgen_curve:prime256v1",
                "-nodes",
                "-days",
                str(VALID_DAYS),
                "-subj",
                "/CN=Atalaya",
                "-addext",
                f"subjectAltName={alt}",
                "-addext",
                "extendedKeyUsage=serverAuth",
                "-keyout",
                str(self.key),
                "-out",
                str(self.cert),
            ],
            check=True,
            capture_output=True,
            timeout=60,
        )
        self.key.chmod(0o600)
        self.names_file.write_text("\n".join(names) + "\n")
        self.names = names
        log.info("made a self-signed certificate for %s; browsers ask once to trust it", ", ".join(names))

    def prepare(self) -> bool:
        """Make sure there is a current certificate for the default, allowed and learned names; False when it cannot."""
        if not self.openssl:
            log.warning("no certificate and no openssl to make one: HTTPS (and the voice) is off")
            return False
        stored = self._stored_names()
        wanted = list(dict.fromkeys([*DEFAULT_NAMES, *self.extra_hosts, *stored]))
        try:
            self.folder.mkdir(parents=True, exist_ok=True)
            fresh = self.cert.is_file() and self.key.is_file() and set(wanted) <= set(stored)
            if fresh and not self._ends_soon():
                self.names = stored
                return True
            self._make(wanted)
        except (OSError, subprocess.SubprocessError) as error:
            log.warning("could not make a self-signed certificate (%s): HTTPS is off", error)
            return False
        return True

    def context(self) -> ssl.SSLContext:
        """A context for the certificate on disk; it also becomes the one every later connection gets."""
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(self.cert, self.key)
        context.sni_callback = self._on_server_name
        self.current = context
        return context

    def learn(self, server_name: str | None) -> ssl.SSLContext | None:
        """A new context when ``server_name`` is a private name the certificate lacks, else None."""
        name = _clean(server_name or "")
        if not name or name in self.names or len(self.names) >= MAX_NAMES:
            return None
        if _is_ip(name) or not is_private_name(name, self.extra_hosts):
            return None
        try:
            self._make([*self.names, name])
        except (OSError, subprocess.SubprocessError) as error:
            log.warning("could not add %s to the certificate (%s)", name, error)
            return None
        return self.context()

    def _on_server_name(self, connection: ssl.SSLObject, server_name: str | None, _: ssl.SSLContext) -> None:
        # The listening socket keeps the context it started with, so every connection
        # is moved to the newest one, not just the one that taught it a name.
        self.learn(server_name)
        if self.current is not None and connection.context is not self.current:
            connection.context = self.current


def certificate(ssl_dir: Path, options: dict, folder: Path, extra_hosts: Collection[str] = ()) -> ssl.SSLContext | None:
    """The certificate in /ssl when the options name one that exists, else a self-signed one; None turns HTTPS off."""
    cert = ssl_dir / str(options.get("certfile") or "fullchain.pem")
    key = ssl_dir / str(options.get("keyfile") or "privkey.pem")
    if cert.is_file() and key.is_file():
        context = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
        context.load_cert_chain(cert, key)
        return context
    signed = SelfSigned(folder, extra_hosts)
    return signed.context() if signed.prepare() else None
