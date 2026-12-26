"""Vision lab: run Nutrition's meal pipeline on a folder of photos and write a visual report.

Each photo goes through what the app does with it: the camera's rim fit (plate.js), the same identification
prompt and model (OpenAI, cached per photo), the server's job for Aitor-PC (compute.portions), the worker's
SAM 2.1 / SAM 3.1 code on Aitor-PC with the models loaded once, and the server's estimates. The report shows
each mask and area. A `<name>_gt.png` beside a photo (FoodSeg103 class ids) adds IoU and share errors.

Development only: photos travel to the PC as plain JSON over SSH, so use test pictures, never the diary.
"""

import argparse
import asyncio
import base64
import html
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import numpy as np
from atalaya_server.ai import Assistant
from atalaya_server.nutrition import compute, vision
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).parent
REMOTE = "atalaya-vision-lab"
COLORS = ["#ff9769", "#89cfff", "#bafa7b", "#d0a6ff", "#ffcb59", "#57e7d0", "#ff7aa8", "#9fb4ff"]


def photos(folder, only):
    for path in sorted(folder.glob("*.jpg")):
        if not only or path.stem in only:
            yield path


def rims(paths):
    """The camera fits the rim on a frame at most 320 px wide (inspectPlate)."""
    lines = []
    for path in paths:
        with Image.open(path) as img:
            frame = img.convert("RGBA")
        scale = min(1, 320 / max(frame.size))
        frame = frame.resize((round(frame.width * scale), round(frame.height * scale)), Image.Resampling.BILINEAR)
        rgba = base64.b64encode(frame.tobytes()).decode()
        lines.append(json.dumps({"name": path.stem, "width": frame.width, "height": frame.height, "rgba": rgba}))
    out = subprocess.run(  # noqa: S603 - fixed program, our own files
        ["node", str(HERE / "rim.mjs")],  # noqa: S607
        input="\n".join(lines),
        capture_output=True,
        text=True,
        check=True,
    )
    found = {}
    for line in out.stdout.splitlines():
        item = json.loads(line)
        r = item["rim"]
        found[item["name"]] = r and {
            "x": round(100 * r["x"] / r["w"]),
            "y": round(100 * r["y"] / r["h"]),
            "width": round(200 * r["rx"] / r["w"]),
            "ratio": round(100 * r["ry"] / r["rx"]),
            "angle": round(r["angle"]),
            "support": r["support"],
            "contrast": r.get("contrast"),
        }
    return found


async def identify(assistant, path, rim, cache):
    if cache.exists():
        return json.loads(cache.read_text())
    photo = base64.b64encode(path.read_bytes()).decode()
    image, warnings, count = vision.prepare([photo])
    rims, _ = vision.reference([rim], count)
    instructions, shape = vision.prompt(True, True)
    started = time.monotonic()
    raw = await assistant.structured(
        instructions,
        f"Vistas: {count}. Diámetro en cm: None. Elipses: {rims}. Peso neto total en g: None. "
        "El total no equivale a gramos pesados por ingrediente. Descripción: ",
        shape,
        image=image,
        model=assistant.model,
        effort="medium",
        seconds=120,
    )
    raw["_seconds"] = round(time.monotonic() - started, 1)
    raw["_prepare"] = warnings
    cache.write_text(json.dumps(raw, ensure_ascii=False, indent=1))
    return raw


class Capture:
    """Stands in for the PC queue: first records each job, then replays the worker's answer."""

    def __init__(self, answers=None):
        self.answers = answers
        self.job = None

    async def compute(self, job, progress):
        self.job = job
        return self.answers or {}


async def server_side(raw, photo, rim, answer=None):
    """compute.portions and vision.estimates exactly as the server runs them, for one top view."""
    body = {"photos": [photo]}
    rims, pair = vision.reference([rim], 1)
    warnings = []
    queue = Capture(answer)
    matches, visual = await compute.portions(queue, lambda stage: None, raw, body, rims, pair, None, warnings)
    draft = vision.estimates(raw, True, None, pair, warnings, None, matches)
    masks = [matches.get(i, {}).get("mask") for i in range(len(raw["items"]))] if matches else []
    visual.update(compute.composition(raw["items"], matches))
    return queue.job, {"draft": draft, **visual, "masks": masks}


def remote(jobs, out):
    """Copy the worker code to the lab folder on Aitor-PC and run every job with the models loaded once."""
    files = [HERE / "worker.py", HERE / "advanced.py", HERE / "lab_worker.py"]
    subprocess.run(["scp", "-q", *map(str, files), f"aitor-pc:{REMOTE}/"], check=True)  # noqa: S603, S607
    started = time.monotonic()
    run = subprocess.run(  # noqa: S603 - fixed host and command
        [  # noqa: S607
            "ssh",
            "-o",
            "BatchMode=yes",
            "aitor-pc",
            f"cd ~/{REMOTE} && ../atalaya-vision/.venv/bin/python lab_worker.py",
        ],
        input=json.dumps(jobs).encode(),
        capture_output=True,
    )
    (out / "worker.log").write_bytes(run.stderr)
    if run.returncode:
        sys.exit("Worker failed, see " + str(out / "worker.log"))
    print(f"Aitor-PC: {len(jobs)} jobs in {time.monotonic() - started:.0f} s")
    return json.loads(run.stdout)


def unpack(mask, size=256):
    if not mask:
        return None
    bits = np.unpackbits(np.frombuffer(base64.b64decode(mask), dtype=np.uint8))[: 256 * 256].reshape(256, 256)
    if size != 256:
        bits = np.asarray(Image.fromarray(bits * 255).resize(size, Image.Resampling.NEAREST)) > 0
    return bits.astype(bool)


def ground_truth(path, classes):
    gt_path = path.with_name(path.stem + "_gt.png")
    if not gt_path.exists():
        return None
    with Image.open(gt_path) as img:
        label = np.asarray(img.resize((256, 256), Image.Resampling.NEAREST))
    if label.ndim == 3:
        label = label[..., 0]
    return {int(c): label == c for c in np.unique(label) if c}, {
        int(c): classes.get(str(int(c)), str(c)) for c in np.unique(label) if c
    }


def metrics(result, gt):
    """Label-free scores: food coverage, best-overlap IoU per mask and image-plane area shares."""
    regions, names = gt
    masks = [unpack(m) for m in result["masks"]] if result["masks"] else []
    food = np.logical_or.reduce(list(regions.values()))
    predicted = [m for m in masks if m is not None]
    union = np.logical_or.reduce(predicted) if predicted else np.zeros_like(food)
    gt_total = sum(r.sum() for r in regions.values())
    pred_total = sum(m.sum() for m in predicted) or 1
    items = []
    for mask in masks:
        if mask is None:
            items.append(None)
            continue
        best = max(regions, key=lambda c: (mask & regions[c]).sum())
        iou = (mask & regions[best]).sum() / max(1, (mask | regions[best]).sum())
        items.append(
            {
                "class": names[best],
                "iou": round(float(iou), 3),
                "share": round(float(mask.sum() / pred_total), 3),
                "gtShare": round(float(regions[best].sum() / gt_total), 3),
            }
        )
    return {
        "foodIoU": round(float((union & food).sum() / max(1, (union | food).sum())), 3),
        "recall": round(float((union & food).sum() / max(1, food.sum())), 3),
        "items": items,
        "gt": {names[c]: round(float(r.sum() / gt_total), 3) for c, r in regions.items()},
    }


def overlay(path, result, out):
    with Image.open(path) as img:
        base = img.convert("RGB")
    base.thumbnail((640, 640))
    size = base.size
    layer = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    font = ImageFont.load_default(16)
    for i, mask in enumerate(result["masks"] or []):
        bits = unpack(mask, size)
        if bits is None:
            continue
        color = COLORS[i % len(COLORS)]
        rgb = tuple(int(color[k : k + 2], 16) for k in (1, 3, 5))
        fill = Image.new("RGBA", size, (*rgb, 115))
        layer.paste(fill, mask=Image.fromarray(bits.astype(np.uint8) * 255))
        edge = bits ^ np.asarray(Image.fromarray(bits.astype(np.uint8) * 255).resize(size)).astype(bool)
        ys, xs = np.nonzero(bits)
        draw.text((xs.mean(), ys.mean()), str(i + 1), fill="white", font=font, stroke_width=3, stroke_fill="black")
        del edge
    plate = result.get("plate") or {}
    if plate.get("outline"):
        w, h = size
        trace = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(trace).polygon(
            [(x * w, y * h) for x, y in plate["outline"]], outline=(255, 214, 102, 230), width=2
        )
        layer = Image.alpha_composite(layer, trace)
    rim = result.get("rim") or plate.get("rim")
    if rim:
        w, h = size
        cx, cy, rx = w * rim["x"] / 100, h * rim["y"] / 100, w * rim["width"] / 200
        ry = rx * rim["ratio"] / 100
        ellipse = Image.new("RGBA", size, (0, 0, 0, 0))
        ImageDraw.Draw(ellipse).ellipse((cx - rx, cy - ry, cx + rx, cy + ry), outline=(255, 255, 255, 220), width=3)
        ellipse = ellipse.rotate(-rim["angle"], center=(cx, cy))
        layer = Image.alpha_composite(layer, ellipse)
    Image.alpha_composite(base.convert("RGBA"), layer).convert("RGB").save(out, quality=88)


def report(out, cases):
    rows = []
    for case in cases:
        result, raw, m = case["result"], case["raw"], case.get("metrics")
        parts = result["draft"]["parts"]
        zones = result.get("zones") or []
        plate_summary = {k: v for k, v in (result.get("plate") or {}).items() if k != "outline"}
        items = []
        for i, item in enumerate(raw["items"]):
            zone = zones[i] if i < len(zones) else None
            score = m["items"][i] if m and i < len(m["items"]) else None
            items.append(
                "<tr>"
                f"<td style='color:{COLORS[i % len(COLORS)]}'>{i + 1}</td>"
                f"<td>{html.escape(parts[i]['name'])}<br><small>{html.escape(item.get('label', ''))}</small></td>"
                f"<td>{parts[i]['grams']:g} g</td>"
                f"<td>{item.get('areaFraction', 0):.2f}</td>"
                f"<td>{len(item.get('pieces') or []) + (1 if item.get('x') else 0)}</td>"
                f"<td>{'—' if not zone else html.escape(str(zone.get('model')))}</td>"
                f"<td>{'' if not zone or not zone.get('area') else f'{zone["area"]:.3f}'}</td>"
                f"<td>{'' if not zone or not zone.get('share') else f'{zone["share"]:.2f}'}</td>"
                f"<td>{'' if not zone else zone.get('pieces', '')}"
                f"{' parcial' if zone and zone.get('partial') else ''}</td>"
                + (
                    f"<td>{html.escape(score['class'])}</td><td>{score['iou']:.2f}</td>"
                    f"<td>{score['share']:.2f} / {score['gtShare']:.2f}</td>"
                    if score
                    else "<td></td><td></td><td></td>"
                )
                + "</tr>"
            )
        summary = (
            f"food IoU {m['foodIoU']:.2f} · recall {m['recall']:.2f} · GT {html.escape(json.dumps(m['gt']))}"
            if m
            else ""
        )
        rows.append(
            f"<section><h2>{case['name']}</h2><div class=row><img src='{case['name']}.overlay.jpg'>"
            f"<div><p><b>{html.escape(raw.get('dish', ''))}</b> · borde cámara {html.escape(json.dumps(case['rim']))}"
            f" · plato PC {html.escape(json.dumps(plate_summary))}"
            f" · VLM {raw.get('_seconds')} s · PC {case.get('seconds', '—')} s</p><p>{summary}</p>"
            "<table><tr><th>#</th><th>Ingrediente</th><th>g</th><th>VLM área</th><th>puntos</th><th>modelo</th>"
            "<th>área plato</th><th>reparto</th><th>piezas</th><th>GT</th><th>IoU</th><th>reparto / GT</th></tr>"
            + "".join(items)
            + f"</table><p class=note>{html.escape(result['draft']['note'])}</p></div></div></section>"
        )
    scored = [c["metrics"] for c in cases if c.get("metrics")]
    ious = [i["iou"] for s in scored for i in s["items"] if i]
    shares = [abs(i["share"] - i["gtShare"]) for s in scored for i in s["items"] if i]
    totals = (
        f"<p>{len(cases)} fotos · food IoU medio {np.mean([s['foodIoU'] for s in scored]):.3f} · "
        f"recall {np.mean([s['recall'] for s in scored]):.3f} · IoU por máscara {np.mean(ious):.3f} · "
        f"error de reparto {np.mean(shares):.3f} · máscaras {len(ious)} de "
        f"{sum(len(c['raw']['items']) for c in cases)} ingredientes</p>"
        if scored and ious
        else ""
    )
    page = (
        "<!doctype html><meta charset=utf-8><title>Nutrition vision lab</title><style>"
        "body{font:14px system-ui;background:#0d1117;color:#e6edf3;margin:24px}"
        ".row{display:flex;gap:18px;align-items:flex-start}img{max-width:46vw;border-radius:10px}"
        "table{border-collapse:collapse}td,th{padding:3px 7px;border-bottom:1px solid #30363d;text-align:left}"
        "small,.note{color:#8b949e}section{margin-bottom:34px}</style><h1>Nutrition vision lab</h1>"
        + totals
        + "".join(rows)
    )
    (out / "index.html").write_text(page)
    return totals


async def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("folder", type=Path)
    parser.add_argument("out", type=Path)
    parser.add_argument("--only", nargs="*")
    parser.add_argument("--classes", type=Path, help="FoodSeg103 id → name JSON")
    parser.add_argument("--no-pc", action="store_true", help="reuse the last worker answers")
    parser.add_argument("--vlm-from", type=Path, help="reuse the identification of an earlier run")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)
    paths = list(photos(args.folder, args.only))
    if args.vlm_from:
        for path in paths:
            cached = args.vlm_from / f"{path.stem}.vlm.json"
            if cached.exists() and not (args.out / cached.name).exists():
                (args.out / cached.name).write_bytes(cached.read_bytes())
    found = rims(paths)
    assistant = Assistant(None, os.environ.get("OPENAI_API_KEY"), model=os.environ.get("ATALAYA_AI_MODEL"))
    try:
        raws = await asyncio.gather(
            *(identify(assistant, p, found[p.stem], args.out / f"{p.stem}.vlm.json") for p in paths)
        )
    finally:
        await assistant.close()
    encoded = {p.stem: base64.b64encode(p.read_bytes()).decode() for p in paths}
    jobs = {}
    for path, raw in zip(paths, raws, strict=True):
        job, _ = await server_side(raw, encoded[path.stem], found[path.stem])
        if job:
            jobs[path.stem] = job
    (args.out / "jobs.json").write_text(json.dumps(jobs))
    saved = args.out / "answers.json"
    if args.no_pc and saved.exists():
        answers = json.loads(saved.read_text())
    else:
        answers = remote(jobs, args.out) if jobs else {}
        saved.write_text(json.dumps(answers))
    classes = json.loads(args.classes.read_text()) if args.classes else {}
    cases = []
    for path, raw in zip(paths, raws, strict=True):
        answer = answers.get(path.stem)
        _, result = await server_side(raw, encoded[path.stem], found[path.stem], answer)
        result["rim"] = found[path.stem]
        case = {"name": path.stem, "raw": raw, "result": result, "rim": found[path.stem]}
        case["seconds"] = answer and answer.get("seconds")
        gt = ground_truth(path, classes)
        if gt:
            case["metrics"] = metrics(result, gt)
        (args.out / f"{path.stem}.result.json").write_text(json.dumps(result))
        overlay(path, result, args.out / f"{path.stem}.overlay.jpg")
        cases.append(case)
    for path in paths:
        (args.out / path.name).write_bytes(path.read_bytes())
    (args.out / "cases.json").write_text(json.dumps([{"name": p.stem, "photo": p.name} for p in paths]))
    print(report(args.out, cases) or "Report written")
    print(args.out / "index.html")


if __name__ == "__main__":
    asyncio.run(main())
