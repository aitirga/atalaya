"""Private work expenses, deliberately outside the shared Split group and WebSocket."""

import asyncio
import base64
import hashlib
import json
import re
import secrets
from copy import deepcopy
from datetime import date
from pathlib import Path

from aiohttp import web
from PIL import Image

from . import expense_reader as reader
from .ai import AssistantError, BudgetError
from .assistant_routes import _body, _owner_only, _same_origin
from .expense_excel import COLUMNS, export

PROJECT = ("number", "project", "director")
HEADER = ("title", "name", "manager", "direction", "payment", "date", *PROJECT)
PRIVATE = {"Cache-Control": "no-store"}


def clean(value):
    return " ".join(re.sub(r"[\x00-\x1f\ud800-\udfff\ufffe\uffff]", " ", str(value or "")).split())[:120]


def valid_day(value):
    try:
        return date.fromisoformat(clean(value)).isoformat()
    except ValueError:
        return ""


def number(value):
    try:
        n = float(value)
        return n if 0 < n < 1e10 else 0
    except (ValueError, TypeError, OverflowError):
        return 0


def fields(body):
    currency = clean(body.get("currency")).upper()
    return dict(
        concept=clean(body.get("concept")),
        date=valid_day(body.get("date")),
        currency=currency if re.fullmatch("[A-Z]{3}", currency) else "",
        rate=1 if currency == "EUR" else round(number(body.get("rate")), 10),
        amount=round(number(body.get("amount")), 2),
        category=body["category"] if body.get("category") in list(COLUMNS) else "Otros",
    )


def complete(item):
    return all(item.get(k) for k in ("concept", "date", "amount", "currency", "rate"))


def allocation(data):
    project = {k: clean(data.get(k)) for k in PROJECT}
    if any(project.values()) and not all(project.values()):
        raise web.HTTPBadRequest(text="Completa el número, el acrónimo y el director de proyecto")
    return project


def edited(body):
    data = fields(body)
    if not complete(data):
        raise web.HTTPBadRequest(text="Faltan datos del gasto")
    return dict(data, **allocation(body), review=False, warning="")


def find(rows, key):
    for row in rows:
        if row["id"] == key:
            return row
    raise web.HTTPNotFound()


def answer(**data):
    return web.json_response(data, headers=PRIVATE)


def install_profile(folder, payload):
    """First install only. The client cannot choose paths or replace drafts."""
    profile = folder / "profile.json"
    if profile.exists():
        raise web.HTTPConflict(text="Perfil ya instalado")
    try:
        config = payload["profile"]
        files = payload["files"]
        names = {"template.xlsx", "signature.png"}
        for row in config["archive"]:
            if not row["archive"] or not re.fullmatch("[0-9a-f]{20}", row["id"]):
                raise ValueError
            if row["payment"] not in ("", "VISA", "EFECTIU"):
                raise ValueError
            names.add(row["id"] + ".xlsx")
        if set(files) != names or not isinstance(config["projects"], list):
            raise ValueError
        parts = {k: base64.b64decode(files[k], validate=True) for k in names}
        # Only the supported v3 template is ever unpacked server-side.
        if hashlib.sha256(parts["template.xlsx"]).hexdigest() != TEMPLATE_SHA:
            raise ValueError
        if not parts["signature.png"].startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError
    except (ValueError, KeyError, TypeError) as exc:
        raise web.HTTPBadRequest(text="Perfil de gastos no válido") from exc
    for name, raw in parts.items():
        (folder / name).write_bytes(raw)
    tmp = folder / "profile.tmp"
    tmp.write_text(json.dumps(config))
    tmp.replace(profile)


TEMPLATE_SHA = "2cd6ca8d51d5bca8172fce636d8c23a6f07444971c5925802446135baff3eac6"


def setup(app, folder: Path, assistant, *, local_demo=False):
    profile = folder / "profile.json"
    db = folder / "drafts.json"
    state = json.loads(db.read_text()) if db.exists() else {"reports": [], "projects": []}
    reports = state["reports"]
    jobs = set()
    pool = asyncio.Semaphore(2)
    for report in reports:
        for item in report["items"]:
            if item.pop("pending", False):
                item.update(review=True, warning="Lectura interrumpida")

    def save():
        tmp = db.with_suffix(".tmp")
        tmp.write_text(json.dumps(state, ensure_ascii=False, allow_nan=False))
        tmp.replace(db)

    def remember(row):
        if row["number"] and row["project"]:
            state["projects"] = [p for p in state["projects"] if p["number"] != row["number"]]
            state["projects"].insert(0, {k: row[k] for k in PROJECT})

    async def read(item, raw, text, today):
        first = folder / item["pages"][0] if raw else None
        try:
            async with pool:
                if assistant.enabled:
                    result = await reader.extract(assistant, raw, first, text, today)
                else:
                    result = await asyncio.to_thread(reader.offline, first, text, today)
                if not isinstance(result, dict):
                    raise ValueError
                item.update(fields(result))
                item["review"] = bool(result.get("review")) or not complete(item)
        except (ValueError, AssistantError, OSError, OverflowError):
            item.update(review=True, warning="No se pudo leer. Completa los datos a mano.")
        finally:
            item.pop("pending", None)
            save()

    async def close(_app):
        for task in jobs:
            task.cancel()
        await asyncio.gather(*jobs, return_exceptions=True)

    app.on_cleanup.append(close)

    async def initialise(req):
        await _owner_only(req)
        if not req.secure or local_demo:
            raise web.HTTPForbidden()
        if profile.exists():
            raise web.HTTPConflict(text="Perfil ya instalado")
        try:
            payload = await req.json()
        except ValueError as exc:
            raise web.HTTPBadRequest() from exc
        install_profile(folder, payload)
        return answer(ok=True)

    async def handle(req):
        if local_demo:
            _same_origin(req)
            if req.remote not in ("127.0.0.1", "::1") or req.host.split(":")[0] not in ("localhost", "127.0.0.1"):
                raise web.HTTPForbidden()
        else:
            await _owner_only(req)
        if not profile.exists():
            return answer(configured=False)
        config = json.loads(profile.read_text())
        key = req.match_info.get("report")
        method = req.method
        if key is None and method == "GET":
            projects = {p["number"]: p for p in [*config["projects"], *reversed(state["projects"])]}
            return answer(
                **config,
                configured=True,
                reports=reports,
                ai=assistant.enabled,
                categories=list(COLUMNS),
                choices=list(projects.values()),
            )
        if key is None or (method == "PUT" and "item" not in req.match_info):
            return await save_header(req, key)
        if method == "GET" and "page" not in req.match_info:
            return await download(key, config)
        if method == "POST":
            return await capture(req, key)
        return await change(req, key)

    async def save_header(req, key):
        body = await _body(req)
        data = {k: clean(body.get(k)) for k in HEADER}
        data["date"] = valid_day(data["date"])
        allocation(data)
        if not all(data[k] for k in ("title", "name", "date", "manager")) or data["payment"] not in (
            "EFECTIU",
            "VISA",
        ):
            raise web.HTTPBadRequest(text="Revisa los datos de la hoja")
        if key is None:
            report = dict(id=secrets.token_hex(10), items=[], **data)
            reports.insert(0, report)
        else:
            report = find(reports, key)
            report.update(data)
        remember(data)
        save()
        return answer(id=report["id"])

    async def download(key, config):
        report = find(reports + config["archive"], key)
        if report.get("archive"):
            content = (folder / f"{key}.xlsx").read_bytes()
        else:
            if not report["items"] or any(
                x.get("review") or x.get("pending") or not complete(x) or not all(x[k] or report[k] for k in PROJECT)
                for x in report["items"]
            ):
                raise web.HTTPConflict(text="Revisa los gastos y el proyecto antes de descargar")
            content = await asyncio.to_thread(export, folder, deepcopy(report))
        title = re.sub("[^A-Za-z0-9_-]", "_", report["title"])
        return web.Response(
            body=content,
            content_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                **PRIVATE,
                "Content-Disposition": f'attachment; filename="HOJA_DE_GASTOS_{title}_{report["payment"]}.xlsx"',
            },
        )

    async def capture(req, key):
        manual = None
        raw = bytearray()
        text = ""
        if req.content_type == "application/json":
            body = await _body(req)
            text = clean(body.get("text"))
            if not text:
                manual = edited(body)
        else:
            async for chunk in req.content.iter_chunked(65536):
                raw.extend(chunk)
                if len(raw) > reader.LIMIT:
                    raise web.HTTPRequestEntityTooLarge(max_size=reader.LIMIT, actual_size=len(raw))
            if not raw:
                raise web.HTTPBadRequest(text="Archivo vacío")
        report = find(reports, key)
        item_id = secrets.token_hex(12)
        pages = []
        if text or raw:
            if len(jobs) >= 15:
                raise web.HTTPTooManyRequests(text="Hay varios tickets en curso. Espera un momento.")
            try:
                assistant.budget.take("quick", req.remote or "")
                if raw:
                    async with pool:
                        pages = await asyncio.to_thread(reader.images, bytes(raw), folder, item_id)
            except BudgetError as exc:
                raise web.HTTPTooManyRequests(text="Límite de lecturas alcanzado") from exc
            except (ValueError, OSError, Image.DecompressionBombError) as exc:
                raise web.HTTPBadRequest(
                    text="Revisa el archivo. Usa JPG, PNG, WebP o PDF de hasta 8 páginas."
                ) from exc
        if len(report["items"]) >= 15 or report not in reports:
            for page in pages:
                (folder / page).unlink(missing_ok=True)
            raise web.HTTPConflict(text="La plantilla admite 15 gastos. Crea otra hoja para continuar.")
        today = valid_day(req.query.get("today")) or date.today().isoformat()
        item = dict(
            id=item_id,
            pages=pages,
            review=True,
            number="",
            project="",
            director="",
            **fields({"concept": text, "date": today if not raw else "", "currency": "EUR" if not raw else ""}),
        )
        if manual:
            item.update(manual)
            remember(item)
        report["items"].append(item)
        if text or raw:
            item["pending"] = True
            task = asyncio.create_task(read(item, bytes(raw), text, today))
            jobs.add(task)
            task.add_done_callback(jobs.discard)
        save()
        return answer(id=item_id)

    async def change(req, key):
        method = req.method
        body = await _body(req) if method == "PUT" else {}
        report = find(reports, key)
        if "item" not in req.match_info:
            if any(x.get("pending") for x in report["items"]):
                raise web.HTTPConflict(text="Espera a que termine la lectura")
            reports.remove(report)
            removed = report["items"]
        else:
            item = find(report["items"], req.match_info["item"])
            if method == "GET":
                page = int(req.match_info["page"])
                if page >= len(item["pages"]):
                    raise web.HTTPNotFound()
                return web.FileResponse(folder / item["pages"][page], headers=PRIVATE)
            if item.get("pending"):
                raise web.HTTPConflict(text="Lectura en curso")
            if method == "PUT":
                item.update(edited(body))
                remember(item)
                save()
                return answer(ok=True)
            report["items"].remove(item)
            removed = [item]
        save()
        for item in removed:
            for page in item["pages"]:
                (folder / page).unlink(missing_ok=True)
        return answer(ok=True)

    base = "/api/expenses"
    sheet = base + "/{report}"
    line = sheet + "/items/{item}"
    app.add_routes(
        [
            web.get(base, handle, allow_head=False),
            web.post(base, handle),
            web.post(base + "/initialise", initialise),
            web.put(sheet, handle),
            web.delete(sheet, handle),
            web.get(sheet + "/excel", handle, allow_head=False),
            web.post(sheet + "/items", handle),
            web.put(line, handle),
            web.delete(line, handle),
            web.get(line + "/{page:[0-7]}", handle, allow_head=False),
        ]
    )
