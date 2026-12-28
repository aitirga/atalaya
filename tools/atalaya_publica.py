#!/usr/bin/env python3
"""atalaya-publica: publica informes, mediciones y previsualizaciones en Atalaya, privados para Aitor.

  atalaya-publica add <ruta> [--title T] [--group G] [--note N] [--project P] [--key K]
        un archivo (HTML, PDF, imagen, vídeo, CSV…) o una carpeta entera; imprime su enlace.
        Con el mismo proyecto y la misma clave sustituye al anterior y conserva el enlace.
  atalaya-publica list [--json]      lo que hay publicado
  atalaya-publica check <id>         comprueba que lo publicado se lee desde internet
  atalaya-publica rm <id>            lo retira
  atalaya-publica setup <dirección>  guarda el token en este Mac (una vez, desde casa o por Tailscale)

El token está en ~/.config/atalaya/publica.json (600) y no se imprime nunca.
El proyecto es el nombre del repositorio git; la clave, el nombre del archivo o de la carpeta.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

CONFIG = Path(os.environ.get("ATALAYA_PUBLICA_CONFIG") or Path.home() / ".config/atalaya/publica.json")
SKIPPED = {"node_modules", "__pycache__"}


def config() -> dict[str, str]:
    try:
        return json.loads(CONFIG.read_text())
    except (OSError, ValueError):
        sys.exit("Falta el token en este Mac: ejecuta «atalaya-publica setup <dirección>» desde casa o con Tailscale.")


def send(request: urllib.request.Request, timeout: float = 30) -> bytes:
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - the configured address
            return response.read()
    except urllib.error.HTTPError as error:
        said = error.read().decode(errors="replace")[:300]
        with contextlib.suppress(ValueError, KeyError, TypeError):
            said = json.loads(said)["error"]
        sys.exit(f"Atalaya responde {error.code}: {said}")
    except (urllib.error.URLError, TimeoutError) as error:
        sys.exit(f"No se llega a Atalaya: {getattr(error, 'reason', error)}")


def call(method: str, path: str, data=None, size: int = 0, timeout: float = 30) -> bytes:
    own = config()
    headers = {"Authorization": f"Bearer {own['token']}", "User-Agent": "atalaya-publica"}
    if data is not None:
        headers |= {"Content-Type": "application/octet-stream", "Content-Length": str(size)}
    return send(
        urllib.request.Request(own["url"] + "/api/informes" + path, data=data, method=method, headers=headers),  # noqa: S310
        timeout,
    )


def project_name() -> str:
    try:
        found = subprocess.run(
            ["git", "rev-parse", "--path-format=absolute", "--git-common-dir"],  # noqa: S607
            capture_output=True,
            text=True,
            check=True,
        )
        return Path(found.stdout.strip()).parent.name
    except (subprocess.CalledProcessError, FileNotFoundError):
        return Path.cwd().name


def packed(folder: Path, out) -> list[str]:
    """Zip a folder without its hidden files. A link that leaves the folder stops everything."""
    names = []
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as archive:
        for file in sorted(folder.rglob("*")):
            inside = file.relative_to(folder)
            if any(part.startswith(".") or part in SKIPPED for part in inside.parts) or not file.is_file():
                continue
            if not file.resolve().is_relative_to(folder.resolve()):
                sys.exit(f"{inside} es un enlace a algo de fuera de la carpeta: no se publica.")
            archive.write(file, inside.as_posix())
            names.append(inside.as_posix())
    return names


def add(args: argparse.Namespace) -> None:
    path = Path(args.path).expanduser().resolve()
    if not path.exists():
        sys.exit(f"No existe: {path}")
    if path.name.startswith("."):
        sys.exit("Los archivos ocultos no se publican.")
    query = {
        "name": f"{path.name}.zip" if path.is_dir() else path.name,
        "project": args.project or project_name(),
        "key": args.key or (path.name if path.is_dir() else path.stem),
        "title": args.title or path.stem,
        "group": args.group or "",
        "note": args.note or "",
    }
    with tempfile.TemporaryFile() as whole:
        if path.is_dir():
            names = packed(path, whole)
            if not names:
                sys.exit("La carpeta no tiene nada que publicar.")
            source = whole
        else:
            source = path.open("rb")
        with source:
            size = source.seek(0, os.SEEK_END)
            source.seek(0)
            answer = call("POST", "?" + urllib.parse.urlencode(query), source, size, 900)
    item = json.loads(answer)["item"]
    print(json.dumps(item, ensure_ascii=False) if args.json else f"{item['url']}  ({item['id']}: {item['title']})")


def listing(args: argparse.Namespace) -> None:
    items = json.loads(call("GET", ""))["items"]
    if args.json:
        print(json.dumps(items, ensure_ascii=False))
        return
    for item in items:
        when = time.strftime("%d/%m %H:%M", time.localtime(item["updated"]))
        print(f"{item['id']}  {when}  {item['project']} / {item['group'] or '-'}  {item['title']}  {item['url']}")


def check(args: argparse.Namespace) -> None:
    item = json.loads(call("GET", f"/{args.id}"))["item"]
    body = call("GET", f"/{args.id}/{urllib.parse.quote(item['entry'])}", timeout=300)
    print(f"Se lee: {item['entry']}, {len(body)} bytes, sha256 {hashlib.sha256(body).hexdigest()}")
    print(f"{item['files']} archivos, {item['bytes']} bytes en total. {item['url']}")


def remove(args: argparse.Namespace) -> None:
    call("DELETE", f"/{args.id}")
    print("Retirado.")


def setup(args: argparse.Namespace) -> None:
    home = args.address.rstrip("/")
    request = urllib.request.Request(home + "/api/informes/clave", data=b"", method="POST", headers={"Origin": home})  # noqa: S310
    answer = json.loads(send(request))
    CONFIG.parent.mkdir(parents=True, exist_ok=True)
    fresh = CONFIG.with_suffix(".tmp")
    fresh.unlink(missing_ok=True)
    with os.fdopen(os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as out:
        json.dump({"url": args.url or answer["url"], "token": answer["token"]}, out)
    fresh.replace(CONFIG)
    print(f"Listo: publica en {args.url or answer['url']}. El token queda en {CONFIG}.")


def main() -> None:
    about, more = (__doc__ or "").split("\n\n", 1)
    parser = argparse.ArgumentParser(
        prog="atalaya-publica",
        description=about,
        epilog=more,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("add", help="publica un archivo o una carpeta")
    one.add_argument("path")
    for name in ("title", "group", "note", "project", "key"):
        one.add_argument(f"--{name}")
    one.add_argument("--json", action="store_true")
    one.set_defaults(run=add)
    one = sub.add_parser("list", help="lo que hay publicado")
    one.add_argument("--json", action="store_true")
    one.set_defaults(run=listing)
    for name, run, text in (("check", check, "comprueba que se lee"), ("rm", remove, "retira uno")):
        one = sub.add_parser(name, help=text)
        one.add_argument("id")
        one.set_defaults(run=run)
    one = sub.add_parser("setup", help="guarda el token en este Mac")
    one.add_argument("address", help="la de casa o la de Tailscale, como http://homeassistant.local:8099")
    one.add_argument("--url", help="publicar por otra dirección que la de internet")
    one.set_defaults(run=setup)
    args = parser.parse_args()
    args.run(args)


if __name__ == "__main__":
    main()
