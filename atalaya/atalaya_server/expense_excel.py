"""Expense template v3. Patch only the input cells and cached totals, keeping the in-cell signature,
logo, validation, comments and print settings. Adapted from the local hoja-gastos exporter.
"""

import io
import re
import zipfile
from datetime import date
from pathlib import Path
from xml.sax.saxutils import escape

from PIL import Image

COLUMNS = dict(
    zip(
        ("Combustible", "Transporte", "Parking", "Peajes", "Hotel", "Comidas", "Material", "Otros"),
        "IJKLMNOP",
        strict=True,
    )
)
EPOCH = date(1899, 12, 30)


def _num(v: float) -> str:
    v = round(float(v), 10)
    return str(int(v)) if v.is_integer() else repr(v)


class Hoja:
    def __init__(self, xml: str):
        self.xml = xml

    def _buscar(self, ref: str) -> re.Match:
        m = re.search(rf'<c r="{ref}"(?P<attrs>[^>]*?)(?:/>|>(?P<body>.*?)</c>)', self.xml, re.S)
        if not m:
            raise KeyError(f"celda {ref} no existe en la plantilla")
        return m

    def _estilo(self, m: re.Match) -> str:
        s = re.search(r'\ss="(\d+)"', m.group("attrs"))
        return f' s="{s.group(1)}"' if s else ""

    def _reemplazar(self, m: re.Match, nuevo: str) -> None:
        self.xml = self.xml[: m.start()] + nuevo + self.xml[m.end() :]

    def vaciar(self, ref: str) -> None:
        m = self._buscar(ref)
        self._reemplazar(m, f'<c r="{ref}"{self._estilo(m)}/>')

    def texto(self, ref: str, valor: str | None) -> None:
        if valor in (None, ""):
            return self.vaciar(ref)
        m = self._buscar(ref)
        self._reemplazar(
            m,
            f'<c r="{ref}"{self._estilo(m)} t="inlineStr"><is><t xml:space="preserve">'
            f"{escape(str(valor))}</t></is></c>",
        )

    def numero(self, ref: str, valor: float | None, estilo: int | None = None) -> None:
        if valor is None:
            return self.vaciar(ref)
        m = self._buscar(ref)
        s = f' s="{estilo}"' if estilo is not None else self._estilo(m)
        self._reemplazar(m, f'<c r="{ref}"{s}><v>{_num(valor)}</v></c>')

    def formula(self, ref: str, f: str, valor: float) -> None:
        m = self._buscar(ref)
        self._reemplazar(m, f'<c r="{ref}"{self._estilo(m)}><f>{f}</f><v>{_num(valor)}</v></c>')

    def cache(self, ref: str, valor: float) -> None:
        """Actualiza solo el valor calculado (respeta fórmulas compartidas)."""
        m = self._buscar(ref)
        body = m.group("body") or ""
        body = re.sub(r"<v>.*?</v>", "", body, flags=re.S) + f"<v>{_num(valor)}</v>"
        attrs = re.sub(r'\st="[^"]*"', "", m.group("attrs"))
        self._reemplazar(m, f'<c r="{ref}"{attrs}>{body}</c>')

    def estilo_de(self, ref: str) -> int:
        s = re.search(r'\ss="(\d+)"', self._buscar(ref).group("attrs"))
        return int(s.group(1)) if s else 0


def estilo_cambio(styles: str, base_xf: int) -> tuple[str, int]:
    """Clona el estilo `base_xf` con 6 decimales (el original «0.00» muestra 0,00 para CLP)."""
    fmt_id = 300
    if f'numFmtId="{fmt_id}"' not in styles:
        styles = re.sub(
            r'<numFmts count="(\d+)">',
            lambda m: f'<numFmts count="{int(m.group(1)) + 1}"><numFmt numFmtId="{fmt_id}" formatCode="0.000000"/>',
            styles,
            count=1,
        )
    m = re.search(r'<cellXfs count="(\d+)">(.*?)</cellXfs>', styles, re.S)
    xfs = re.findall(r"<xf [^>]*?(?:/>|>.*?</xf>)", m.group(2), re.S)
    nuevo = re.sub(r'numFmtId="\d+"', f'numFmtId="{fmt_id}"', xfs[base_xf], count=1)
    if "applyNumberFormat" in nuevo:
        nuevo = re.sub(r'applyNumberFormat="\d"', 'applyNumberFormat="1"', nuevo)
    else:
        nuevo = nuevo.replace("<xf ", '<xf applyNumberFormat="1" ', 1)
    idx = len(xfs)
    cuerpo = m.group(2) + nuevo
    styles = styles[: m.start()] + f'<cellXfs count="{idx + 1}">{cuerpo}</cellXfs>' + styles[m.end() :]
    return styles, idx


def _receipts(parts, pages):
    """Use the original blank second tab for the numbered receipts."""
    if not pages:
        return
    root = "http://schemas.openxmlformats.org"
    rel = f"{root}/officeDocument/2006/relationships"
    package = f"{root}/package/2006/relationships"
    drawing = f"{root}/drawingml/2006"
    parts["xl/workbook.xml"] = parts["xl/workbook.xml"].replace(b'name="Hoja1"', b'name="Justificantes"')
    parts["[Content_Types].xml"] = parts["[Content_Types].xml"].replace(
        b"</Types>",
        b'<Override PartName="/xl/drawings/drawing2.xml" '
        b'ContentType="application/vnd.openxmlformats-officedocument.drawing+xml"/></Types>',
    )
    parts["xl/worksheets/_rels/sheet2.xml.rels"] = (
        f'<Relationships xmlns="{package}"><Relationship Id="rId1" Type="{rel}/drawing" '
        'Target="../drawings/drawing2.xml"/></Relationships>'
    ).encode()
    rows, shapes, links = [], [], []
    breaks = []
    row = 1
    for i, (label, path) in enumerate(pages, 1):
        with Image.open(path) as im:
            w, h = im.size
        scale = min(640 / w, 890 / h, 1)
        cx, cy = int(w * scale * 9525), int(h * scale * 9525)
        parts[f"xl/media/receipt{i}.jpeg"] = path.read_bytes()
        rows.append(f'<row r="{row}"><c r="A{row}" t="inlineStr"><is><t>{escape(label)}</t></is></c></row>')
        links.append(f'<Relationship Id="rId{i}" Type="{rel}/image" Target="../media/receipt{i}.jpeg"/>')
        shapes.append(f"""<xdr:oneCellAnchor><xdr:from><xdr:col>0</xdr:col><xdr:colOff>0</xdr:colOff>
        <xdr:row>{row}</xdr:row><xdr:rowOff>0</xdr:rowOff></xdr:from><xdr:ext cx="{cx}" cy="{cy}"/>
        <xdr:pic><xdr:nvPicPr><xdr:cNvPr id="{i}" name="Ticket {i}"/><xdr:cNvPicPr/></xdr:nvPicPr>
        <xdr:blipFill><a:blip r:embed="rId{i}"/><a:stretch><a:fillRect/></a:stretch></xdr:blipFill>
        <xdr:spPr><a:xfrm><a:off x="0" y="{row * 20 * 9525}"/><a:ext cx="{cx}" cy="{cy}"/></a:xfrm>
        <a:prstGeom prst="rect"><a:avLst/></a:prstGeom></xdr:spPr></xdr:pic>
        <xdr:clientData/></xdr:oneCellAnchor>""")
        row += int(h * scale / 20) + 4
        if i < len(pages):
            breaks.append(f'<brk id="{row - 1}" max="16383" man="1"/>')
    page_breaks = (
        f'<rowBreaks count="{len(breaks)}" manualBreakCount="{len(breaks)}">{"".join(breaks)}</rowBreaks>'
        if breaks
        else ""
    )
    parts["xl/worksheets/sheet2.xml"] = (
        f'<worksheet xmlns="{root}/spreadsheetml/2006/main" xmlns:r="{rel}">'
        '<sheetViews><sheetView showGridLines="0" workbookViewId="0"/></sheetViews>'
        f'<sheetFormatPr defaultRowHeight="15"/><sheetData>{"".join(rows)}</sheetData>'
        '<pageMargins left="0.35" right="0.35" top="0.4" bottom="0.4" header="0.2" footer="0.2"/>'
        f'<pageSetup paperSize="9" orientation="portrait"/>{page_breaks}<drawing r:id="rId1"/></worksheet>'
    ).encode()
    parts["xl/drawings/drawing2.xml"] = (
        f'<xdr:wsDr xmlns:xdr="{drawing}/spreadsheetDrawing" xmlns:a="{drawing}/main" xmlns:r="{rel}">'
        f"{''.join(shapes)}</xdr:wsDr>"
    ).encode()
    parts["xl/drawings/_rels/drawing2.xml.rels"] = (
        f'<Relationships xmlns="{package}">{"".join(links)}</Relationships>'
    ).encode()


def export(folder: Path, report: dict) -> bytes:
    with zipfile.ZipFile(folder / "template.xlsx") as z:
        parts = {n: z.read(n) for n in z.namelist()}
    h = Hoja(parts["xl/worksheets/sheet1.xml"].decode())
    styles, fx = estilo_cambio(parts["xl/styles.xml"].decode(), h.estilo_de("S10"))
    parts["xl/styles.xml"] = styles.encode()
    h.texto("C6", report["name"])
    h.texto("V4", report["payment"])
    h.texto("U29", report["manager"])
    h.texto("W29", report["direction"])
    h.numero("R29", (date.fromisoformat(report["date"]) - EPOCH).days)
    totals = dict.fromkeys("IJKLMNOPQT", 0.0)
    pages = []
    items = report["items"]
    for i in range(15):
        r = i + 9
        for col in "BCFGHIJKLMNOPUVW":
            h.vaciar(f"{col}{r}")
        item = items[i] if i < len(items) else None
        amount, rate, currency = 0, 1, "EUR"
        if item:
            amount, rate, currency = item["amount"], item["rate"], item["currency"]
            label = f"({i + 1}) {item['concept']}"
            h.numero(f"B{r}", (date.fromisoformat(item["date"]) - EPOCH).days)
            h.texto(f"C{r}", label)
            col = COLUMNS[item["category"]]
            h.numero(f"{col}{r}", amount)
            totals[col] += amount
            for col, key in zip("UVW", ("number", "project", "director"), strict=True):
                h.texto(f"{col}{r}", item[key] or report[key])
            for page in item["pages"]:
                pages.append((label, folder / page))
        h.formula(f"Q{r}", f"SUM(I{r}:P{r})", amount)
        h.texto(f"R{r}", currency)
        h.numero(f"S{r}", rate, fx if currency != "EUR" else None)
        h.cache(f"T{r}", amount * rate)
        totals["Q"] += amount
        totals["T"] += amount * rate
    for col, value in totals.items():
        h.cache(col + "24", value)
    for cell in ("K29", "K30"):
        h.cache(cell, totals["T"])
    parts["xl/worksheets/sheet1.xml"] = h.xml.encode()
    parts["xl/media/image1.png"] = (folder / "signature.png").read_bytes()
    parts.pop("xl/calcChain.xml", None)
    for n in ("xl/_rels/workbook.xml.rels", "[Content_Types].xml"):
        parts[n] = re.sub(rb"<(Relationship|Override)[^>]*calcChain[^>]*/>", b"", parts[n])
    _receipts(parts, pages)
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for name, content in parts.items():
            z.writestr(name, content)
    return out.getvalue()
