"""The PC asked by the Mac to put everybody out, with the pairing its Moonlights keep."""

import http.server
import plistlib
import sqlite3
import ssl
import subprocess
import sys
import threading
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "atalaya" / "mac_agent"))
from atalaya_mac import vibepollo  # noqa: E402


def pair(folder, name):
    cert, key = folder / f"{name}.crt", folder / f"{name}.key"
    command = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", f"/CN={name}"]
    subprocess.run(  # noqa: S603 - fixed arguments
        [*command, "-keyout", str(key), "-out", str(cert)], check=True, capture_output=True
    )
    return cert, key


@pytest.fixture
def pc(tmp_path):
    """A Vibepollo that lets in only the client it knows."""
    server, client = pair(tmp_path, "server"), pair(tmp_path, "client")
    asked = []

    class Answer(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            self.send_response(200)
            self.end_headers()
            self.wfile.write(answers["said"].encode())

        def log_message(self, *_args):
            pass

    answers = {"said": '<?xml version="1.0"?><root status_code="200"><cancel>1</cancel></root>'}
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(*server)
    context.load_verify_locations(client[0])
    context.verify_mode = ssl.CERT_REQUIRED
    web = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Answer)
    web.socket = context.wrap_socket(web.socket, server_side=True)
    threading.Thread(target=web.serve_forever, daemon=True).start()
    yield web.server_port, server, client, asked, answers
    web.shutdown()
    web.server_close()


def kept(port, server, client):
    plain = port + vibepollo.HTTPS_BELOW
    return plistlib.dumps(
        {
            **{"certificate": client[0].read_bytes(), "key": client[1].read_bytes()},
            **{"hosts.1.hostname": "Salon-PC", "hosts.1.srvcert": server[0].read_bytes()},
            **{"hosts.1.localaddress": "127.0.0.1", "hosts.1.localport": plain, "hosts.1.ipv6address": ""},
            **{"hosts.2.hostname": "Visto", "hosts.2.srvcert": b"", "hosts.size": 2},
        }
    )


def test_it_puts_everybody_out_and_only_of_the_pc_it_knows(pc):
    port, server, client, asked, answers = pc
    (door,) = vibepollo.moonlight_doors(kept(port, server, client))  # the one not paired is no door
    assert door.addresses == (("127.0.0.1", port),)
    assert vibepollo.let_go([door]) is True and asked[0].startswith("/cancel?uniqueid=")
    answers["said"] = '<root status_code="403" status_message="Permission denied"><resume>0</resume></root>'
    assert vibepollo.let_go([door]) is False and len(asked) == 2
    (other,) = vibepollo.moonlight_doors(kept(port, client, client))  # something else answers there
    assert vibepollo.let_go([other]) is False and len(asked) == 2
    (stranger,) = vibepollo.moonlight_doors(kept(port, server, server))
    assert vibepollo.let_go([stranger]) is False and vibepollo.let_go([]) is False


def test_the_pairing_of_enhanced_is_as_good(pc, tmp_path):
    port, server, client, asked, _answers = pc
    folder = tmp_path / "Moonlight"
    (folder / "Identity").mkdir(parents=True)
    for source, name in zip(client, ("client.crt", "client.key"), strict=True):
        (folder / "Identity" / name).write_bytes(source.read_bytes())
    assert vibepollo.enhanced_doors(folder) == []
    columns = "ZNAME text, ZLOCALADDRESS text, ZADDRESS text, ZEXTERNALADDRESS text, ZSERVERCERT blob, ZPAIRSTATE int"
    here = f"127.0.0.1:{port + vibepollo.HTTPS_BELOW}"
    with sqlite3.connect(folder / "Moonlight_macOS.sqlite") as base:
        base.execute(f"create table ZHOST ({columns})")
        row = ("Salon-PC", here, here, None, server[0].read_bytes(), 2)
        base.execute("insert into ZHOST values (?, ?, ?, ?, ?, ?)", row)
    (door,) = vibepollo.enhanced_doors(folder)
    assert door.addresses == (("127.0.0.1", port),) and vibepollo.let_go([door]) is True and len(asked) == 1
    assert vibepollo._place("fe80::1") == ("fe80::1", 47984) and vibepollo._place("10.0.0.2") == ("10.0.0.2", 47984)


def test_preferences_that_cannot_be_read_are_no_pairing():
    assert vibepollo.moonlight_doors(b"") == [] and vibepollo.moonlight_doors(plistlib.dumps({"x": 1})) == []
