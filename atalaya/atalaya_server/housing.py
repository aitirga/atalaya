"""A private two-person Settle Up statement, separate from the household's running Split.

The CSV has exact shares, including zeros, but no stable transaction IDs. Replace the
whole statement on confirmation so corrections and repeat exports never accumulate.
"""

import csv
import hashlib
import io
import json
import re
from datetime import datetime
from pathlib import Path
from tempfile import TemporaryDirectory

from aiohttp import web

from .assistant_routes import _body, _fail, _owner_only, _same_origin
from .split import MAX_TRANSACTIONS

LIMIT = 1024 * 1024


def _cents(value: str) -> int:
    if not re.fullmatch(r"\d{1,8}([.,]\d{1,2})?", value):
        raise ValueError
    whole, _, fraction = value.replace(",", ".").partition(".")
    return int(whole) * 100 + int(fraction.ljust(2, "0"))


def statement(raw: bytes) -> dict:
    encoding = "utf-16" if raw.startswith((b"\xff\xfe", b"\xfe\xff")) else "utf-8-sig"
    try:
        text = raw.decode(encoding)
    except UnicodeError:
        raise ValueError("CSV de Settle Up ilegible") from None
    reader = csv.DictReader(io.StringIO(text), strict=True)
    rows = []
    people = set()
    try:
        for record in reader:
            if None in record or None in record.values() or len(rows) >= MAX_TRANSACTIONS:
                raise ValueError
            kind = record["Type"].strip()
            if record["Currency"] != "EUR" or kind not in ("expense", "transfer"):
                raise ValueError
            when = datetime.strptime(record["Date & time"], "%Y-%m-%d %H:%M:%S")
            payer = record["Who paid"].strip()
            names = [name.strip() for name in record["For whom"].split(";")]
            parts = [_cents(part.strip()) for part in record["Split amounts"].split(";")]
            shares = dict(zip(names, parts, strict=True))
            amount = _cents(record["Amount"])
            people.update([payer, *names])
            if not all(people) or len(people) > 2 or ";" in payer or len(names) != len(shares):
                raise ValueError
            if sum(parts) != amount or (kind == "transfer" and (len(names) != 1 or payer in shares)):
                raise ValueError
            rows.append(
                dict(
                    date=when.isoformat(),
                    purpose=record["Purpose"].strip(),
                    payer=payer,
                    amount=amount,
                    shares=shares,
                    type=kind,
                )
            )
    except (csv.Error, KeyError, ValueError):
        raise ValueError(
            f"Fila {reader.line_num} no válida. Revisa las personas, la fecha y el reparto en euros."
        ) from None
    if len(people) != 2:
        raise ValueError("Elige el CSV completo de Settle Up de dos personas")

    return _totals(rows, sorted(people))


def _totals(rows: list[dict], people: list[str]) -> dict:
    # Use the local date printed by Settle Up, even when the export omits the UTC offset.
    rows.sort(key=lambda row: row["date"], reverse=True)
    members = []
    for name in people:
        paid = share = transfers = 0
        for row in rows:
            out = row["amount"] if row["payer"] == name else 0
            own = row["shares"].get(name, 0)
            if row["type"] == "transfer":
                transfers += out - own
            else:
                paid += out
                share += own
        members.append(dict(name=name, paid=paid, share=share, transfers=transfers, balance=paid + transfers - share))
    return {"members": members, "rows": rows}


def change(saved: dict, body: dict) -> dict:
    """The If-Match revision pins the row index even when another device edits the ledger."""
    rows = list(saved["rows"])
    names = [m["name"] for m in saved["members"]]
    index = body.get("index")
    if index is not None and (type(index) is not int or not 0 <= index < len(rows)):
        raise ValueError("Movimiento desconocido")
    if body.get("delete") is True:
        if index is None or len(rows) == 1:
            raise ValueError("La cuenta necesita al menos un movimiento")
        rows.pop(index)
    else:
        if index is None and len(rows) >= MAX_TRANSACTIONS:
            raise ValueError("Demasiados movimientos")
        kind = body.get("type")
        payer = body.get("payer")
        purpose = body.get("purpose", "")
        if kind not in ("expense", "transfer") or payer not in names:
            raise ValueError("Revisa el tipo y quién pagó")
        if not isinstance(purpose, str) or len(purpose) > 200:
            raise ValueError("Revisa el concepto")
        amount = body.get("amount")
        if type(amount) is not int or not 0 < amount < 10**10:
            raise ValueError("El importe debe ser positivo")
        if kind == "transfer":
            shares = {name: amount for name in names if name != payer}
        else:
            first = body.get("firstShare")
            if type(first) is not int or not 0 <= first <= amount:
                raise ValueError("El reparto debe sumar el importe")
            shares = {names[0]: first, names[1]: amount - first}
        try:
            day = datetime.strptime(str(body.get("day")), "%Y-%m-%d").date().isoformat()
        except ValueError:
            raise ValueError("Fecha incorrecta") from None
        clock = rows[index]["date"][11:] if index is not None else datetime.now().strftime("%H:%M:%S")
        row = dict(date=f"{day}T{clock}", purpose=purpose.strip(), payer=payer, amount=amount, shares=shares, type=kind)
        if index is None:
            rows.insert(0, row)
        else:
            rows[index] = row
    return {**_totals(rows, names), "edited": True}


def setup(app: web.Application, folder: Path, *, local_demo: bool = False) -> None:
    path = folder / "housing.json"

    async def handle(request: web.Request) -> web.Response:
        if local_demo:
            _same_origin(request)
            if request.remote not in ("127.0.0.1", "::1") or request.host.split(":")[0] not in (
                "localhost",
                "127.0.0.1",
            ):
                raise web.HTTPForbidden()
        else:
            await _owner_only(request)

        candidate = None
        edit = await _body(request) if request.method == "PATCH" else None
        if request.method in ("POST", "PUT"):
            raw = await request.read()
            if len(raw) > LIMIT:
                raise web.HTTPRequestEntityTooLarge(max_size=LIMIT, actual_size=len(raw))
            try:
                candidate = statement(raw)
            except ValueError as error:
                return _fail(str(error))

        current = path.read_bytes() if path.exists() else b""
        revision = hashlib.sha256(current).hexdigest()
        saved = json.loads(current) if current else None
        if candidate and saved and [m["name"] for m in candidate["members"]] != [m["name"] for m in saved["members"]]:
            return _fail("Las personas no coinciden con la cuenta de vivienda")
        if request.method in ("PUT", "PATCH"):
            if request.headers.get("If-Match") != f'"{revision}"':
                return _fail("El saldo ha cambiado. Vuelve a abrir Gastos.", 409)
            if edit is not None:
                if not saved:
                    return _fail("Primero importa la cuenta de vivienda")
                try:
                    candidate = change(saved, edit)
                except ValueError as error:
                    return _fail(str(error))
            elif saved and saved.get("edited") and request.query.get("replace") != "yes":
                return _fail("Confirma la sustitución de los cambios de Atalaya", 409)
            data = json.dumps(candidate, ensure_ascii=False).encode()
            if data != current:
                with TemporaryDirectory(dir=folder) as staging:
                    temp = Path(staging) / path.name
                    temp.touch(mode=0o600)
                    temp.write_bytes(data)
                    if saved and saved.get("edited") and edit is None:
                        backup = Path(staging) / "previous.json"
                        backup.touch(mode=0o600)
                        backup.write_bytes(current)
                        backup.replace(folder / "housing.previous.json")
                    temp.replace(path)
                revision = hashlib.sha256(data).hexdigest()
        return web.json_response(
            {"statement": candidate or saved, "revision": revision}, headers={"Cache-Control": "no-store"}
        )

    for method in ("GET", "POST", "PUT", "PATCH"):
        app.router.add_route(method, "/api/split/housing", handle)
