"""One private job over stdin/stdout in Ubuntu on WSL. No web service, files or telemetry for frames."""

import base64
import contextlib
import gc
import io
import json
import os
import sys
import time
from pathlib import Path

from nacl.public import Box, PrivateKey, PublicKey

os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
KEY = Path("worker.key")
SAM = "facebook/sam2.1-hiera-large"
DEPTH = "depth-anything/DA3-LARGE-1.1"
GIANT = "depth-anything/DA3-GIANT-1.1"


def progress(stage):
    # Only fixed codes leave the worker. Keep model logs on stderr.
    if "--progress" in sys.argv:
        print("!" + stage, file=sys.__stdout__, flush=True)


def provision():
    if not KEY.exists():
        with KEY.open("xb") as f:
            os.fchmod(f.fileno(), 0o600)
            f.write(bytes(PrivateKey.generate()))
    print(bytes(PrivateKey(KEY.read_bytes()).public_key).hex())


def segment(image, groups, processor, model, torch, floor=0.65, boxes=None):
    """Groups contain one or more positive points and optional competing negative points.

    Yields (mask, score). Rice, curry or pasta get low IoU estimates even when the mask is right, so a
    caller may accept a lower `floor`. A mask scoring under 0.65 is then only a proposal (weak).
    """
    import numpy as np

    points = [[[x * image.width, y * image.height] for x, y, _ in group] for group in groups]
    labels = [[label for _, _, label in group] for group in groups]
    size = [image.width, image.height] * 2
    extra = {"input_boxes": [[[v * s for v, s in zip(box, size, strict=True)] for box in boxes]]} if boxes else {}
    batch = processor(images=image, input_points=[points], input_labels=[labels], return_tensors="pt", **extra)
    batch = batch.to("cuda")
    with torch.inference_mode():
        out = model(**batch)
    masks = processor.post_process_masks(out.pred_masks.cpu(), batch["original_sizes"].cpu())[0].numpy()
    for options, scores, group in zip(masks, out.iou_scores[0].cpu().numpy(), groups, strict=True):

        def hit(mask, x, y):
            return mask[int(y * image.height), int(x * image.width)]

        valid = [
            i
            for i in np.argsort(-scores)
            if all(hit(options[i], x, y) == label for x, y, label in group) and 0.001 < options[i].mean() < 0.92
        ]
        best = next((i for i in valid if scores[i] >= floor), None)
        yield (None, 0.0) if best is None else (options[best], float(scores[best]))


def pack(mask):
    import numpy as np
    from PIL import Image

    if mask is None:
        return None
    small = Image.fromarray(mask).resize((256, 256), Image.Resampling.NEAREST)
    return base64.b64encode(np.packbits(np.asarray(small))).decode()


def plate_coordinates(shape, rim):
    import numpy as np

    h, w = shape
    y, x = np.indices(shape)
    x = x - w * rim["x"] / 100
    y = y - h * rim["y"] / 100
    a = np.radians(rim["angle"])
    radius = w * rim["width"] / 200
    u = (x * np.cos(a) + y * np.sin(a)) / radius
    v = (y * np.cos(a) - x * np.sin(a)) / (radius * rim["ratio"] / 100)
    return np.hypot(u, v)


def surface(prediction, rim, diameter, base):
    """Back-project top view, robustly fit the reference annulus. Return cell heights in cm."""
    import numpy as np

    z = prediction.depth[0].astype(float)
    k = prediction.intrinsics[0]
    h, w = z.shape
    y, x = np.indices(z.shape)
    xyz = np.stack(((x - k[0, 2]) * z / k[0, 0], (y - k[1, 2]) * z / k[1, 1], z), axis=-1)
    r = plate_coordinates(z.shape, rim)
    ring = xyz[(r > 0.88) & (r < 0.97) & np.isfinite(z) & (z > 0)]
    if len(ring) < 200 or not np.isfinite(xyz).all():
        return None
    kept = ring
    for _ in range(3):
        center = kept.mean(axis=0)
        normal = np.linalg.svd(kept - center, full_matrices=False)[2][-1]
        if normal[2] < 0:
            normal *= -1
        residual = np.abs((ring - center) @ normal)
        kept = ring[residual <= np.quantile(residual, 0.80)]
    if normal[2] < 0.75 or center[2] <= 0:
        return None
    scale = diameter * k[0, 0] / (rim["width"] * w / 100 * center[2])
    if np.median(residual) * scale > diameter * 0.018:
        return None
    # Rim to interior drop is supplied by the user. Zero is a flat plate approximation.
    return (center - xyz) @ normal * scale + base


def relief(heights, rim, diameter):
    """Sample the fitted disk in plate coordinates for the transient depth preview."""
    import cv2
    import numpy as np

    h, w = heights.shape
    y, x = np.indices((144, 144), dtype=np.float32)
    u, v = (x - 71.5) / 72, (y - 71.5) / 72
    a = np.radians(rim["angle"])
    radius = w * rim["width"] / 200
    dx = (u * np.cos(a) + v * np.sin(a)) * radius
    dy = (v * np.cos(a) - u * np.sin(a)) * radius * rim["ratio"] / 100
    sx = w * rim["x"] / 100 + dx * np.cos(a) - dy * np.sin(a)
    sy = h * rim["y"] / 100 + dx * np.sin(a) + dy * np.cos(a)
    z = cv2.remap(heights.astype(np.float32), sx.astype(np.float32), sy.astype(np.float32), cv2.INTER_LINEAR)
    z[u * u + v * v > 1] = 0
    return base64.b64encode(np.rint(np.clip(z / diameter, 0, 0.45) * 500).astype(np.uint8)).decode()


def depth_view(version, images, rim, diameter, base):
    from depth_anything_3.api import DepthAnything3

    depth = DepthAnything3.from_pretrained(version).to("cuda").eval()
    return surface(depth.inference(images, process_res=504), rim, diameter, base)


def portion_volume(patch, heights, diameter, fraction):
    import numpy as np
    from PIL import Image

    small = patch.resize(heights.shape[::-1], Image.Resampling.NEAREST)
    cells = heights[np.asarray(small)]
    if cells.size > 30 and (cells > 0).mean() >= 0.7 and np.quantile(cells, 0.95) < diameter * 0.45:
        average = np.clip(cells, 0, np.quantile(cells, 0.98)).mean()
        return round(float(np.pi * (diameter / 2) ** 2 * fraction * average), 1)
    return None


def piece_masks(image, groups, processor, model, torch, disk, strict=True):
    """Segment independent pieces in bounded batches. Return the masks and which ones are weak.

    `disk` is the plate. With the camera's rim or a round plate (`strict`), pieces must lie on it; an
    outline found on a cropped photo is rougher, so it only has to hold half of each piece.
    """
    # Keep one prompt per ingredient even on a crowded plate. Each batch has equal prompt lengths.
    requests = [(i, group[k]) for k in range(16) for i, group in enumerate(groups) if k < len(group)][:40]
    masks = [None] * len(groups)
    weak = [False] * len(groups)
    for start in range(0, len(requests), 10):
        batch = requests[start : start + 10]
        prompts = [[[x, y, 1]] + [[*other[0], 0] for j, other in enumerate(groups) if i != j] for i, (x, y) in batch]
        answers = segment(image, prompts, processor, model, torch, floor=0.3)
        for (i, _), (mask, score) in zip(batch, answers, strict=True):
            if mask is None:
                continue
            # Carrot slices may lie on the rice: only another food's main point means the mask spilled over.
            if any(hits(mask, other[:1]) for j, other in enumerate(groups) if i != j):
                continue
            if disk is not None:
                inside = disk[mask].mean()
                if len(groups[i]) > 1 and (inside < (0.8 if strict else 0.5) or mask.sum() > disk.sum() * 0.85):
                    continue
                # An unsure mask that is mostly the plate itself is the plate, not a portion.
                if score < 0.65 and (mask & disk).sum() >= 0.7 * (mask | disk).sum():
                    continue
            masks[i] = mask if masks[i] is None else masks[i] | mask
            weak[i] = weak[i] or score < 0.65
    return masks, weak


def boxed_masks(image, groups, boxes, processor, model, torch):
    """A second proposal per food: everything of it inside the rectangle that holds all its pieces."""
    found = [None] * len(groups)
    if not boxes:
        return found
    # Batches need prompts of equal length: at most three points of the food and one of each other food.
    ready = [i for i, box in enumerate(boxes) if box]
    for i in ready:
        own = [[x, y, 1] for x, y in groups[i][:3]]
        others = [[*other[0], 0] for j, other in enumerate(groups) if i != j]
        mask, _ = next(segment(image, [own + others], processor, model, torch, floor=0.2, boxes=[boxes[i]]))
        found[i] = mask
    return found


def inside_box(mask, box):
    """Share of a mask that lies in the food's rectangle, with a little slack."""
    h, w = mask.shape
    pad = 0.015
    left, right = max(0, int((box[0] - pad) * w)), int((box[2] + pad) * w) + 1
    top, bottom = max(0, int((box[1] - pad) * h)), int((box[3] + pad) * h) + 1
    return float(mask[top:bottom, left:right].sum() / max(1, mask.sum()))


def fit_of(mask, group, box, expected):
    """How well a proposal agrees with what the reader of the photo saw: size, place and pieces. 0 to 1."""
    import math

    if mask is None or not mask.any():
        return 0.0
    size = math.exp(-abs(math.log(mask.mean() / expected))) if expected else 0.5
    place = inside_box(mask, box) if box else 0.8
    return size**0.5 * place * (0.4 + 0.6 * hits(mask, group) / len(group))


def choose(proposals, groups, boxes, shares):
    """Pick one mask per food among several proposals, given in order of trust.

    The reader's shares have no scale of their own: the food's total area comes from the proposals
    themselves (the median of area over share), so one runaway mask cannot set it.
    """
    count = len(groups)
    boxes = boxes or [None] * count
    if not shares or not any(shares):
        return [next((p[i] for p in proposals if p[i] is not None), None) for i in range(count)], [None] * count
    pairs = []
    for i, share in enumerate(shares):
        for options in proposals:
            if share > 0 and options[i] is not None:
                place = inside_box(options[i], boxes[i]) if boxes[i] else 1
                if place > 0.6:
                    pairs.append((options[i].mean() / share, share))
    if not pairs:
        return [next((p[i] for p in proposals if p[i] is not None), None) for i in range(count)], [None] * count
    pairs.sort()
    half, reached, total = sum(s for _, s in pairs) / 2, 0.0, pairs[-1][0]
    for ratio, share in pairs:
        reached += share
        if reached >= half:
            total = ratio
            break
    picked, fits = [], []
    for i in range(count):
        expected = shares[i] * total if shares[i] else None
        # An earlier proposal is more trusted: a later one has to be clearly better.
        scored = [(fit_of(p[i], groups[i], boxes[i], expected) - 0.04 * k, k) for k, p in enumerate(proposals)]
        best, k = max(scored)
        picked.append(proposals[k][i] if best > 0.12 else None)
        fits.append(round(max(best, 0), 3))
    return picked, fits


def layered(masks, groups):
    """Resolve overlaps as layers: a smaller mask lies on top (sauce on pasta, carrots on rice).

    Pixels are never counted twice. A mask that loses its main point or most of its area was a duplicate.
    """
    import numpy as np

    order = sorted((i for i, m in enumerate(masks) if m is not None), key=lambda i: masks[i].sum())
    result = [None] * len(masks)
    claimed = None
    for i in order:
        mask = masks[i] if claimed is None else masks[i] & ~claimed
        anchored = hits(mask, groups[i][:1]) or hits(mask, groups[i]) >= max(2, len(groups[i]) / 2)
        if anchored and mask.sum() >= 0.3 * masks[i].sum():
            result[i] = mask
        claimed = masks[i].copy() if claimed is None else claimed | masks[i]
    return [m if m is None else np.asarray(m, dtype=bool) for m in result]


def hits(mask, anchors):
    h, w = mask.shape
    return sum(bool(mask[int(y * h), int(x * w)]) for x, y in anchors)


def piece_count(mask):
    """Connected visible regions, ignoring crumbs and isolated mask noise."""
    import cv2
    import numpy as np

    _, _, stats, _ = cv2.connectedComponentsWithStats(mask.astype(np.uint8))
    return int(np.count_nonzero(stats[1:, cv2.CC_STAT_AREA] >= max(6, mask.size * 0.0003)))


def portions(images, job, processor, model, torch):
    from PIL import Image

    points = job["points"]
    if not 1 <= len(points) <= 12:
        raise ValueError
    groups = job.get("pieces") or [[point] for point in points]
    if len(groups) != len(points) or any(not 1 <= len(group) <= 16 for group in groups):
        raise ValueError
    shape = (images[0].height, images[0].width)
    rim = job.get("rim")
    scene = plate = None
    if Path("advanced/.ready").exists() and torch.cuda.mem_get_info()[0] >= 6 * 1024**3:
        try:
            progress("sam31")
            from advanced import find_plate, open_scene

            scene = open_scene(images[0])
            # Without the camera's rim, find the plate ourselves: areas then read as a share of the plate.
            if not rim:
                plate = find_plate(*scene, [group[0] for group in groups], shape)
        except Exception as exc:
            print("SAM 3.1 unavailable", type(exc).__name__, file=sys.stderr)
            scene = None
    if rim:
        disk = plate_coordinates(shape, rim) <= 1
        surface_area = float(disk.sum())
    elif plate:
        disk, surface_area = plate["region"], plate["area"]
    else:
        disk = surface_area = None
    strict = bool(rim or (plate and plate.get("rim")))
    masks, weak = piece_masks(images[0], groups, processor, model, torch, disk, strict)
    enhanced = [False] * len(points)
    boxes = job.get("boxes")
    proposals = [masks, boxed_masks(images[0], groups, boxes, processor, model, torch)] if boxes else [masks]
    if scene:
        try:
            from advanced import improve, pieces_in_boxes

            expected = None
            if disk is not None and job.get("areas"):
                expected = [area * surface_area / disk.size for area in job["areas"]]
            masks, enhanced = improve(*scene, images[0], masks, weak, groups, job.get("labels"), expected, disk, strict)
            if boxes:
                proposals.insert(0, masks)
                proposals.append(pieces_in_boxes(*scene, job.get("labels"), boxes))
        except Exception as exc:
            print("SAM 3.1 unavailable", type(exc).__name__, file=sys.stderr)
        scene = None
        gc.collect()
        torch.cuda.empty_cache()
    if boxes:
        masks, _ = choose(proposals, groups, boxes, job.get("shares"))
        if len(proposals) > 2:  # which model drew the chosen mask
            enhanced = [
                m is not None and ((m is proposals[0][i] and enhanced[i]) or m is proposals[-1][i])
                for i, m in enumerate(masks)
            ]
    masks = layered(masks, groups)
    diameter = job.get("diameter")
    heights = alternate = None
    if rim and diameter and len(images) > 1:
        choices = [DEPTH]
        if Path(GIANT, ".ready").exists() and torch.cuda.mem_get_info()[0] >= 9 * 1024**3:
            choices.insert(0, GIANT)
        for version in choices:
            try:
                progress("giant" if version == GIANT else "large")
                heights = depth_view(version, images, rim, diameter, job["base"])
            except (OSError, ValueError, RuntimeError, ImportError) as exc:
                print("Depth unavailable", version, type(exc).__name__, file=sys.stderr)
            if heights is not None:
                if version == GIANT:
                    # Same calibration, second checkpoint. Release the previous VRAM before loading it.
                    gc.collect()
                    torch.cuda.empty_cache()
                    try:
                        progress("large")
                        alternate = depth_view(DEPTH, images, rim, diameter, job["base"])
                    except (OSError, ValueError, RuntimeError, ImportError) as exc:
                        print("Cross-check unavailable", type(exc).__name__, file=sys.stderr)
                break
            gc.collect()
            torch.cuda.empty_cache()
    results = []
    food = sum(int(m.sum()) for m in masks if m is not None)
    for mask, upgraded, group in zip(masks, enhanced, groups, strict=True):
        if mask is None:
            results.append(None)
            continue
        result = {"mask": pack(mask), "model": "SAM 3.1" if upgraded else "SAM 2.1"}
        result["pieces"] = piece_count(mask)
        result["share"] = round(mask.sum() / food, 4)
        if hits(mask, group) < len(group):
            result["partial"] = True
        # The camera's rim needs the whole portion on the plate. A found plate allows some overhang, and an
        # outline cut by the photo's edge more.
        inside = disk[mask].mean() if disk is not None and disk.any() else None
        if inside is not None and inside < 0.3:
            result["outside"] = True
        if inside is not None and inside >= (0.95 if rim else 0.8 if strict else 0.5):
            fraction = float((mask & disk).sum() / surface_area)
            if 0.003 <= fraction <= 0.85:
                result["area"] = round(fraction, 4)
                if rim and heights is not None and not result.get("partial"):
                    patch = Image.fromarray(mask & disk)
                    volume = portion_volume(patch, heights, diameter, fraction)
                    if volume:
                        result["ml"] = volume
                        if alternate is not None:
                            check = portion_volume(patch, alternate, diameter, fraction)
                            if check:
                                result["otherMl"] = check
        results.append(result)
    output = {"regions": results, "aspect": images[0].width / images[0].height}
    if plate:
        output["plate"] = {"kind": plate["kind"], "cover": round(float(disk.sum()) / disk.size, 4)}
        if plate.get("rim"):
            output["plate"]["rim"] = plate["rim"]
        output["plate"]["outline"] = outline(plate["region"])
    if heights is not None and any(r and r.get("ml") for r in results):
        output["depthModel"] = Path(version).name
        output["relief"] = relief(heights, rim, diameter)
    return output


def outline(region, points=48):
    """A light polygon of the plate in photo fractions, for drawing it without sending its mask."""
    import cv2
    import numpy as np

    contours, _ = cv2.findContours(region.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return []
    contour = max(contours, key=cv2.contourArea)[:, 0, :]
    h, w = region.shape
    step = max(1, len(contour) // points)
    return [[round(float(x) / w, 4), round(float(y) / h, 4)] for x, y in contour[::step][:points]]


def infer(job):
    import torch
    from PIL import Image
    from transformers import Sam2Model, Sam2Processor

    if not torch.cuda.is_available() or torch.cuda.mem_get_info()[0] < 5 * 1024**3:
        return {"busy": True, "why": "memory"}
    images = []
    if not 1 <= len(job["frames"]) <= 8:
        raise ValueError
    for frame in job["frames"]:
        with Image.open(io.BytesIO(base64.b64decode(frame, validate=True)), formats=("JPEG",)) as image:
            if max(image.size) > 1536:
                raise ValueError
            images.append(image.convert("RGB"))
    progress("sam2")
    processor = Sam2Processor.from_pretrained(SAM)
    model = Sam2Model.from_pretrained(SAM).to("cuda").eval()
    if job["kind"] == "meal":
        return portions(images, job, processor, model, torch)
    if job["kind"] != "body":
        raise ValueError
    masks = []
    for i, (image, group) in enumerate(zip(images, job["points"], strict=True)):
        progress(f"mask-{i + 1}-{len(images)}")
        masks.append(next(segment(image, [group], processor, model, torch))[0])
    del model, processor
    torch.cuda.empty_cache()
    result = {"masks": [pack(mask) for mask in masks]}
    if Path("advanced/.ready").exists() and torch.cuda.mem_get_info()[0] >= 5 * 1024**3:
        try:
            progress("body3d")
            from advanced import orientations

            result["mesh"] = orientations(images, masks, job.get("preview") is True, progress)
        except Exception as exc:
            print("SAM 3D Body unavailable", type(exc).__name__, file=sys.stderr)
    return result


def main():
    if sys.argv[1:] == ["--provision"]:
        return provision()
    envelope = json.loads(sys.stdin.buffer.read(12_000_000))
    box = Box(PrivateKey(KEY.read_bytes()), PublicKey(bytes.fromhex(envelope["sender"])))
    job = json.loads(box.decrypt(base64.b64decode(envelope["message"], validate=True)))
    if abs(time.time() - job["time"]) > 180:
        raise ValueError
    progress("loading")
    with contextlib.redirect_stdout(sys.stderr):
        result = infer(job)
    progress("packing")
    print(base64.b64encode(box.encrypt(json.dumps({"result": result}).encode())).decode())


if __name__ == "__main__":
    main()
