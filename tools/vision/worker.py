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


def segment(image, groups, processor, model, torch):
    """Groups contain one or more positive points and optional competing negative points."""
    import numpy as np

    points = [[[x * image.width, y * image.height] for x, y, _ in group] for group in groups]
    labels = [[label for _, _, label in group] for group in groups]
    batch = processor(images=image, input_points=[points], input_labels=[labels], return_tensors="pt").to("cuda")
    with torch.inference_mode():
        out = model(**batch)
    masks = processor.post_process_masks(out.pred_masks.cpu(), batch["original_sizes"].cpu())[0].numpy()
    for options, scores, group in zip(masks, out.iou_scores[0].cpu().numpy(), groups, strict=True):

        def hit(mask, x, y):
            return mask[int(y * image.height), int(x * image.width)]

        best = next(
            (
                i
                for i in np.argsort(-scores)
                if scores[i] >= 0.65
                and all(hit(options[i], x, y) == label for x, y, label in group)
                and 0.001 < options[i].mean() < 0.92
            ),
            None,
        )
        yield None if best is None else options[best]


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


def portions(images, job, processor, model, torch):
    from PIL import Image

    points = job["points"]
    if not 1 <= len(points) <= 12:
        raise ValueError
    groups = [[[x, y, int(i == j)] for j, (x, y) in enumerate(points)] for i in range(len(points))]
    masks = list(segment(images[0], groups, processor, model, torch))
    enhanced = [False] * len(points)
    if Path("advanced/.ready").exists() and torch.cuda.mem_get_info()[0] >= 6 * 1024**3:
        try:
            progress("sam31")
            from advanced import improve

            expected = None
            if job.get("rim") and job.get("areas"):
                w, h = images[0].size
                disk = plate_coordinates((h, w), job["rim"]) <= 1
                expected = [area * disk.mean() for area in job["areas"]]
            masks, enhanced = improve(images[0], masks, points, job.get("labels"), expected)
        except Exception as exc:
            print("SAM 3.1 unavailable", type(exc).__name__, file=sys.stderr)
        gc.collect()
        torch.cuda.empty_cache()
    rim = job.get("rim")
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
    overlap = sum((m.astype(int) for m in masks if m is not None), start=0)
    disk = plate_coordinates((images[0].height, images[0].width), rim) <= 1 if rim else None
    for mask, upgraded in zip(masks, enhanced, strict=True):
        if mask is None or (overlap[mask] > 1).mean() > 0.12:
            results.append(None)
            continue
        mask = mask & (overlap == 1)
        result = {"mask": pack(mask), "model": "SAM 3.1" if upgraded else "SAM 2.1"}
        if disk is not None and disk.any() and disk[mask].mean() >= 0.95:
            fraction = float((mask & disk).sum() / disk.sum())
            if 0.003 <= fraction <= 0.85:
                result["area"] = fraction
                if heights is not None:
                    patch = Image.fromarray(mask & disk)
                    volume = portion_volume(patch, heights, diameter, fraction)
                    if volume:
                        result["ml"] = volume
                        if alternate is not None:
                            check = portion_volume(patch, alternate, diameter, fraction)
                            if check:
                                result["otherMl"] = check
        results.append(result)
    output = {"regions": results}
    if heights is not None and any(r and r.get("ml") for r in results):
        output["depthModel"] = Path(version).name
        output["relief"] = relief(heights, rim, diameter)
    return output


def infer(job):
    import torch
    from PIL import Image
    from transformers import Sam2Model, Sam2Processor

    if not torch.cuda.is_available() or torch.cuda.mem_get_info()[0] < 5 * 1024**3:
        return {"busy": True}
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
        masks.append(next(segment(image, [group], processor, model, torch)))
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
