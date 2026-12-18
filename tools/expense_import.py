"""Read the trusted local v3 files. Never rewrite originals or put personal data in web/."""

import hashlib
import json
import shutil
import sys
import zipfile
from collections import Counter
from datetime import datetime, timedelta
from pathlib import Path
from xml.etree import ElementTree

from PIL import Image, ImageOps

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "atalaya"))
from atalaya_server.expense_excel import COLUMNS, EPOCH  # noqa: E402


def cells(path):
    # Only trusted local archives from Desktop, never uploaded receipts.
    with zipfile.ZipFile(path) as book:
        strings = [
            "".join(t.text or "" for t in s.findall(".//{*}t"))
            for s in ElementTree.fromstring(book.read("xl/sharedStrings.xml"))  # noqa: S314
        ]
        result = {}
        for cell in ElementTree.fromstring(book.read("xl/worksheets/sheet1.xml")).findall(".//{*}c"):  # noqa: S314
            v = cell.findtext("{*}v") or cell.findtext("{*}is/{*}t")
            if v:
                result[cell.get("r")] = strings[int(v)] if cell.get("t") == "s" else v
        return result


def day(value):
    if value.isdigit():
        return (EPOCH + timedelta(days=int(value))).isoformat()
    if "/" in value:
        return datetime.strptime(value, "%d/%m/%Y" if len(value.split("/")[-1]) == 4 else "%d/%m/%y").date().isoformat()
    return value


def read(path):
    c = cells(path)
    items = []
    for i in range(9, 24):
        row = {k: c.get(f"{k}{i}", "") for k in "BCIJKLMNOPQRSTUVW"}
        if not row["C"] or not row["B"]:
            continue
        category = next((k for k, col in COLUMNS.items() if float(row[col] or 0)), "Otros")
        items.append(
            dict(
                date=day(row["B"]),
                concept=row["C"],
                amount=float(row["Q"] or 0),
                currency=row["R"] or "EUR",
                rate=float(row["S"] or 1),
                category=category,
                number=row["U"],
                project=row["V"],
                director=row["W"],
                pages=[],
            )
        )
    return dict(
        total=float(c.get("K29") or sum(float(c.get(f"T{i}", 0)) for i in range(9, 24))),
        name=c.get("C6", ""),
        manager=c.get("U29", ""),
        direction=c.get("W29", ""),
        payment=c.get("V4", ""),
        items=items,
        date=day(c.get("R29", "")),
    )


def prepare(work, folder):
    folder.mkdir(exist_ok=True, parents=True, mode=0o700)
    template = work / "templates"
    shutil.copyfile(template / "HOJA_DE_GASTOS_v3.xlsx", folder / "template.xlsx")
    signatures = list(work.glob("*-signature.png"))
    if len(signatures) != 1:
        raise ValueError("Se necesita una única firma *-signature.png")
    img = Image.open(signatures[0]).convert("RGBA")
    mask = ImageOps.grayscale(img).point(lambda p: 0 if p > 235 else 255)
    img.putalpha(Image.composite(mask, Image.new("L", img.size, 0), img.getchannel("A")))
    img = img.crop(img.getbbox())
    img.thumbnail((400, 160))
    img.save(folder / "signature.png")
    projects = {}
    reports = []
    for root in (template, work / "docs/facturas", work / "gastos"):
        for path in sorted(root.rglob("HOJA_DE_GASTOS_A*.xlsx")):
            report = read(path)
            for item in report["items"]:
                if item["number"]:
                    projects[item["number"]] = {k: item[k] for k in ("number", "project", "director")}
            if root == template or not report["items"]:
                continue
            key = hashlib.sha256(path.name.encode()).hexdigest()[:20]
            shutil.copyfile(path, folder / f"{key}.xlsx")
            title = path.parent.parent.name if root.name == "gastos" else path.parent.name.replace("facturas_", "")
            reports.append(dict(report, id=key, title=title, archive=True))
    reports.sort(key=lambda r: r["title"], reverse=True)
    managers = Counter(r["manager"] for r in reports if r["manager"])
    if not managers:
        raise ValueError("No hay hojas con responsable")
    data = dict(
        archive=reports,
        projects=list(projects.values()),
        name=reports[0]["name"],
        manager=managers.most_common(1)[0][0],
    )
    (folder / "profile.json").write_text(json.dumps(data, ensure_ascii=False))
    print(f"{len(reports)} hojas · {len(projects)} proyectos · {sum(len(r['items']) for r in reports)} líneas")


if __name__ == "__main__":
    prepare(Path.home() / "Desktop/work", Path(".data/expenses"))
