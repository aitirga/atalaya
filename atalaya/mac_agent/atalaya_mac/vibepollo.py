"""The PC's Vibepollo asked to let go of whoever is connected to it, whatever device they are on.

It is what «Quit» does in Moonlight, asked with the pairing that Moonlight, or Moonlight Enhanced, already keeps on
this Mac. Nothing is written down: the PC is the one they know, checked by the certificate it gave when they paired.
"""

from __future__ import annotations

import contextlib
import http.client
import logging
import plistlib
import re
import sqlite3
import ssl
import tempfile
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

log = logging.getLogger("atalaya-mac")

HTTPS_BELOW = 5  # its HTTPS port, counted down from the plain one that Moonlight keeps (47989 -> 47984)
PLAIN_PORT = 47989
CONNECT_SECONDS = 4.0  # an address of another network
ANSWER_SECONDS = 20.0  # it answers once everybody is out
CLIENT = "0123456789ABCDEF"  # what every Moonlight says it is: the certificate is what counts


@dataclass(frozen=True)
class Door:
    """One pairing with a PC: where it answers, how it is known, and the key that opens it."""

    name: str
    addresses: tuple[tuple[str, int], ...]  # with its HTTPS port
    server: bytes  # its certificate, DER
    cert: bytes  # ours, PEM
    key: bytes


def _der(pem: bytes) -> bytes:
    return ssl.PEM_cert_to_DER_cert(pem.decode("ascii").strip())


def moonlight_doors(preferences: bytes) -> list[Door]:
    """Moonlight's, from its preferences as `defaults export` gives them."""
    try:
        kept = plistlib.loads(preferences)
        cert, key = kept.get("certificate"), kept.get("key")
    except (plistlib.InvalidFileException, ValueError, AttributeError):
        return []
    doors = []
    for name, value in kept.items():
        if not (found := re.fullmatch(r"(hosts\.\d+\.)hostname", name)):
            continue
        one = found[1]
        addresses = tuple(
            (str(kept[f"{one}{kind}address"]), int(kept.get(f"{one}{kind}port") or PLAIN_PORT) - HTTPS_BELOW)
            for kind in ("local", "manual", "remote", "ipv6")
            if kept.get(f"{one}{kind}address")
        )
        with contextlib.suppress(ValueError, AttributeError):  # not paired with this one
            doors.append(Door(str(value), addresses, _der(kept.get(f"{one}srvcert")), bytes(cert), bytes(key)))
    return doors


def enhanced_doors(folder: Path) -> list[Door]:
    """Moonlight Enhanced's, from its folder in Application Support."""
    base = folder / "Moonlight_macOS.sqlite"
    ask = "select ZNAME, ZLOCALADDRESS, ZADDRESS, ZEXTERNALADDRESS, ZSERVERCERT from ZHOST where ZPAIRSTATE = 2"
    try:
        cert, key = ((folder / "Identity" / f"client.{kind}").read_bytes() for kind in ("crt", "key"))
        with contextlib.closing(sqlite3.connect(f"{base.as_uri()}?mode=ro", uri=True, timeout=2)) as kept:
            rows = kept.execute(ask).fetchall()
    except (OSError, sqlite3.Error):
        return []
    doors = []
    for name, *places, server in rows:
        addresses = tuple(dict.fromkeys(_place(place) for place in places if place))
        with contextlib.suppress(ValueError, TypeError):
            pem = bytes(server).startswith(b"-----")
            doors.append(Door(str(name), addresses, _der(bytes(server)) if pem else bytes(server), cert, key))
    return doors


def _place(address: str) -> tuple[str, int]:
    """«192.168.1.20», with a port of its own or not."""
    host, colon, port = address.rpartition(":")
    if colon and port.isdigit() and ":" not in host:
        return host, int(port) - HTTPS_BELOW
    return address.strip("[]"), PLAIN_PORT - HTTPS_BELOW


@contextlib.contextmanager
def _known(door: Door) -> Iterator[ssl.SSLContext]:
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    # Signed by itself, with no name in it: it is compared whole in `ask`, before anything is said.
    context.check_hostname, context.verify_mode = False, ssl.CERT_NONE
    with tempfile.TemporaryDirectory(prefix="atalaya-mac-") as folder:  # only its owner can read it
        both = Path(folder) / "client.pem"
        both.touch(0o600)
        both.write_bytes(door.cert.strip() + b"\n" + door.key.strip() + b"\n")
        context.load_cert_chain(both)
    yield context


def ask(door: Door, what: str) -> str | None:
    """What the PC answers to one of Moonlight's questions; None when it is at none of its addresses."""
    with _known(door) as context:
        for address, port in door.addresses:
            line = http.client.HTTPSConnection(address, port, timeout=CONNECT_SECONDS, context=context)
            try:
                line.connect()
                if line.sock.getpeercert(binary_form=True) != door.server:
                    log.warning("what answers at %s is not %s", address, door.name)
                    continue
                line.sock.settimeout(ANSWER_SECONDS)
                line.request("GET", f"/{what}?uniqueid={CLIENT}&uuid={uuid.uuid4().hex}")
                return line.getresponse().read(1_000_000).decode("utf-8", "replace")
            except (OSError, http.client.HTTPException) as error:
                log.info("%s does not answer at %s: %s", door.name, address, error)
            finally:
                line.close()
    return None


def let_go(doors: list[Door]) -> bool:
    """Everybody out of the PC; False when it could not be asked, or did not want to."""
    for door in doors:
        try:
            said = ask(door, "cancel")
        except (OSError, ValueError) as error:  # a key that cannot be read
            log.warning("the pairing with %s is no good: %s", door.name, error)
            continue
        if said and re.search(r'status_code="200"', said) and re.search(r"<cancel>\s*1\s*</cancel>", said):
            return True
        if said:
            log.warning("%s did not let go: %s", door.name, said[:200])
    return False
