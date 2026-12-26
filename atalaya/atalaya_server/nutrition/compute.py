"""Private, bounded Nutrition queue. Only the paired worker can read the forwarded images."""

import asyncio
import base64
import io
import json
import logging
import time
from dataclasses import dataclass

from aiohttp import web
from nacl.exceptions import CryptoError
from nacl.public import Box, PrivateKey, PublicKey
from PIL import Image, ImageOps

from ..hub import HubError
from .records import capture_key, number, require
from .vision import GROUPS, volume_disputed

log = logging.getLogger("atalaya")

# Why Aitor-PC gave no answer, in the words of the page. The rest of the analysis goes on without it.
WHY = {
    "memory": "Aitor-PC no tiene memoria libre en la tarjeta gráfica. Cierra el juego o programa que la ocupa.",
    "asleep": "Aitor-PC está apagado o dormido y no se ha despertado.",
    "silent": "Aitor-PC no ha respondido a tiempo.",
    "failed": "El detector de Aitor-PC ha fallado con esta foto.",
}


def reason(error):
    """The closest of WHY for what went wrong on the way to the PC."""
    said = str(error)
    if "wake" in said or "not connected" in said:
        return "asleep"
    return "silent" if isinstance(error, TimeoutError) or "did not answer" in said else "failed"


def encode(public_key, job):
    sender = PrivateKey.generate()
    box = Box(sender, PublicKey(bytes.fromhex(public_key)))
    message = box.encrypt(json.dumps({**job, "time": time.time()}).encode())
    return box, {"sender": bytes(sender.public_key).hex(), "message": base64.b64encode(message).decode()}


def clean_frames(frames):
    require(isinstance(frames, list) and 1 <= len(frames) <= 8)
    clean = []
    for frame in frames:
        require(isinstance(frame, str) and len(frame) <= 4_000_000)
        with Image.open(io.BytesIO(base64.b64decode(frame, validate=True)), formats=("JPEG", "PNG", "WEBP")) as img:
            require(min(img.size) >= 160 and img.width * img.height <= 16_000_000)
            rgb = ImageOps.exif_transpose(img).convert("RGB")
        rgb.thumbnail((1152, 1152))
        buf = io.BytesIO()
        rgb.save(buf, format="JPEG", quality=86)
        clean.append(base64.b64encode(buf.getvalue()).decode())
    require(sum(map(len, clean)) < 8_100_000)
    return clean


def body_job(body):
    frames = clean_frames(body["frames"])
    groups = body["points"]
    require(isinstance(groups, list) and len(groups) == len(frames))
    prompts = []
    for group in groups:
        require(isinstance(group, list) and 1 <= len(group) <= 6)
        prompts.append([[number(x, 0.001, 0.999), number(y, 0.001, 0.999), 1] for x, y in group])
    return {"kind": "body", "frames": frames, "points": prompts, "preview": body.get("preview") is True}


@dataclass
class Job:
    stage: str = "queued"
    result: dict | None = None
    task: asyncio.Task | None = None

    def progress(self, stage):
        self.stage = stage


class Queue:
    def __init__(self, box):
        self.box = box
        self.jobs = {}
        self.slot = asyncio.Lock()

    def available(self):
        pcs = getattr(self.box, "pcs", None)
        return bool(pcs and pcs.vision_target())

    async def compute(self, job, progress):
        progress("queued")
        try:
            async with asyncio.timeout(235), self.slot:
                pcs = self.box.pcs
                target = pcs.vision_target()
                if target is None:
                    return {}
                box, payload = await asyncio.to_thread(encode, target.vision_key, job)
                sealed = await pcs.compute(target, payload, progress)
                result = json.loads(box.decrypt(base64.b64decode(sealed, validate=True)))["result"]
                return result if isinstance(result, dict) else {}
        except (HubError, OSError, ValueError, TimeoutError, CryptoError, TypeError, KeyError) as error:
            why = reason(error)
            log.warning("Aitor-PC gave no vision result (%s): %s %s", why, type(error).__name__, error)
            return {"busy": True, "why": why}

    def submit(self, key, work):
        require(capture_key(key))
        if key in self.jobs:
            return self.status(key)
        if sum(job.result is None for job in self.jobs.values()) >= 3 or len(self.jobs) >= 20:
            raise web.HTTPTooManyRequests(text="Hay varios análisis pendientes. Prueba en un momento.")
        job = self.jobs[key] = Job()

        async def run():
            try:
                async with asyncio.timeout(335):
                    result = await work(job.progress)
                job.result = result
                job.stage = "done"
            except Exception as exc:
                logging.getLogger("atalaya").warning("Nutrition analysis failed (%s)", type(exc).__name__)
                job.result = {}
                job.stage = "failed"
            finally:
                asyncio.get_running_loop().call_later(180, self.jobs.pop, key, None)

        job.task = asyncio.create_task(run())
        return self.status(key)

    def status(self, key):
        require(capture_key(key))
        if key not in self.jobs:
            raise web.HTTPNotFound(text="Análisis caducado. Vuelve a intentarlo.")
        job = self.jobs[key]
        return {"stage": job.stage, **(job.result or {})}

    async def close(self, _app):
        tasks = [job.task for job in self.jobs.values()]
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self.jobs.clear()


def zone_info(region):
    """Expose the geometric estimates separately from editable nutrition or weighed mass."""
    if not region:
        return None
    info = {"area": region.get("area"), "model": region.get("model")}
    for key in ("pieces", "partial", "share", "outside"):
        if region.get(key):
            info[key] = region[key]
    first, second = region.get("ml"), region.get("otherMl")
    if first:
        info["volume"] = first
        if second:
            info["other"] = second
            info["disputed"] = volume_disputed(region)
    return info


def plate_info(plate):
    """The plate the PC found when the camera had no rim: kind, outline and, if round, its ellipse."""
    if not isinstance(plate, dict) or plate.get("kind") not in ("plate", "bowl", "tray"):
        return None
    info = {"kind": plate["kind"]}
    rim = plate.get("rim")
    bounds = {"x": (0, 100), "y": (0, 100), "width": (1, 300), "ratio": (1, 100), "angle": (-90, 90)}
    if isinstance(rim, dict) and all(isinstance(rim.get(k), (int, float)) for k in bounds):
        info["rim"] = {k: round(min(max(float(rim[k]), lo), hi), 2) for k, (lo, hi) in bounds.items()}
    outline = plate.get("outline")
    if isinstance(outline, list) and 8 <= len(outline) <= 64:
        points = [p for p in outline if isinstance(p, list) and len(p) == 2]
        if len(points) == len(outline) and all(isinstance(v, (int, float)) and 0 <= v <= 1 for p in points for v in p):
            info["outline"] = [[round(float(x), 4), round(float(y), 4)] for x, y in points]
    return info


def piece_points(item):
    """One anchor per distinct visible piece in the first view, in image coordinates."""
    points = []
    extras = item.get("pieces")
    for piece in [item, *(extras[:15] if isinstance(extras, list) else [])]:
        if not isinstance(piece, dict):
            continue
        x, y = piece.get("x"), piece.get("y")
        if not all(type(v) in (float, int) and 0 < v < 100 for v in (x, y)):
            continue
        if all((x / 100 - u) ** 2 + (y / 100 - v) ** 2 > 0.0001 for u, v in points):
            points.append([x / 100, y / 100])
    return points


def surface_shares(items):
    """The model's own reading of how much of the visible food each ingredient covers, 0 to 1."""
    values = [item.get("share") if isinstance(item, dict) else 0 for item in items]
    values = [float(v) if type(v) in (float, int) and 0 < v <= 100 else 0.0 for v in values]
    total = sum(values)
    return [v / total for v in values] if total else [0.0] * len(values)


def item_box(item):
    """The rectangle holding every piece of a food, as photo fractions, or None when it cannot be one."""
    box = item.get("box")
    if not isinstance(box, dict):
        return None
    sides = [box.get(k) for k in ("left", "top", "right", "bottom")]
    if not all(type(v) in (float, int) and 0 <= v <= 100 for v in sides):
        return None
    left, top, right, bottom = (v / 100 for v in sides)
    return [left, top, right, bottom] if right - left >= 0.01 and bottom - top >= 0.01 else None


def composition(items, regions):
    """How much of the visible food each ingredient covers: its outline, or the model's reading without one.

    On 40 plates with reference masks the outlines misplace 5 % of the surface and the model's eye 9 %, so
    an outline always wins. A food without one keeps its share instead of handing it to the others.
    """
    seen = surface_shares(items)
    drawn = {i: region["share"] for i, region in regions.items() if region.get("share")}
    missing = sum(share for i, share in enumerate(seen) if i not in drawn)
    if not drawn and not missing:
        return {}
    # What the outlined foods share: all but the foods without outline. If the reading left them nothing, half.
    room = 0 if not drawn else 1 - missing if missing < 1 else 0.5
    total = sum(drawn.values()) or 1
    rest = (1 - room) / missing if missing else 0
    zones = []
    for i, item in enumerate(items):
        if i in drawn:
            zones.append({**zone_info(regions[i]), "share": round(drawn[i] / total * room, 4)})
        elif seen[i]:
            anchors = piece_points(item)
            point = {"point": [round(v, 4) for v in anchors[0]]} if anchors else {}
            zones.append({"share": round(seen[i] * rest, 4), "estimated": True, **point})
        else:
            zones.append(zone_info(regions.get(i)))
    return {
        "zones": zones,
        "groups": [item.get("group") if item.get("group") in GROUPS else None for item in items],
    }


async def portions(queue, progress, raw, body, rims, pair, diameter, warnings):
    """Match the first image's VLM point prompts to disjoint SAM masks, preserving item order."""
    points = {}
    for idx, item in enumerate(raw["items"][:40]):
        if anchors := piece_points(item):
            points[idx] = anchors
    if not 1 <= len(points) <= 12:
        warnings.append("Sin referencias claras para segmentar. Se usa la estimación visual.")
        return {}, {}
    seen = surface_shares(raw["items"])
    rim = rims[0] if rims and rims[0] and rims[0]["ratio"] >= 82 and rims[0]["support"] >= 69 else None
    scale = diameter if pair and raw.get("scaleVisible") and raw.get("flatPlate") else None
    frames = body["photos"][:2] + body.get("extra", []) if scale else body["photos"][:1]
    result = await queue.compute(
        {
            "kind": "meal",
            "points": [group[0] for group in points.values()],
            "pieces": list(points.values()),
            "areas": [max(0, min(1, raw["items"][i].get("areaFraction", 0))) for i in points],
            "shares": [seen[i] for i in points],
            "boxes": [item_box(raw["items"][i]) for i in points],
            "labels": [str(raw["items"][i].get("label") or "")[:64] for i in points],
            "frames": await asyncio.to_thread(clean_frames, frames),
            "rim": rim,
            "diameter": scale,
            "base": number(body.get("base") or 0, 0, 4),
        },
        progress,
    )
    if result.get("busy") or not result:
        why = WHY.get(result.get("why"), "Aitor-PC no está disponible.")
        warnings.insert(0, why + " Las proporciones son una estimación visual.")
        return {}, {"pc": why}
    regions = result.get("regions", [])
    matches = {idx: region for idx, region in zip(points, regions, strict=True) if region}
    if not matches:
        warnings.append("No se pudieron aislar las porciones. Se conserva la estimación visual.")
    else:
        count = sum(region.get("model") == "SAM 3.1" for region in matches.values())
        note = f" SAM 3.1 confirmó {count}." if count else " SAM 2.1."
        warnings.append(f"Aitor-PC · {len(matches)} zonas separadas." + note)
    grid = result.get("relief")
    visual = {"aspect": result["aspect"]} if result.get("aspect") else {}
    if rim:
        visual["rim"] = rim
    elif plate := plate_info(result.get("plate")):
        visual["plate"] = plate
    if scale and isinstance(grid, str) and len(grid) == 27648:
        visual["relief"] = grid
        if result.get("depthModel") in ("DA3-GIANT-1.1", "DA3-LARGE-1.1"):
            visual["depthModel"] = result["depthModel"]
    if diameter:
        visual["diameter"] = diameter
    if matches:
        zones = [zone_info(region) for region in matches.values()]
        if any(z.get("partial") for z in zones):
            warnings.append("Hay piezas sin confirmar. Revisa las zonas marcadas y los gramos del conjunto.")
        if any(z.get("disputed") for z in zones):
            warnings.append(
                "Los dos modelos de profundidad discrepan. Revisa las porciones señaladas antes de usar los gramos."
            )
    return matches, visual
