"""Run an encrypted smoke test on Aitor-PC with synthetic inputs only."""

import asyncio
import base64
import io
import json
import time

from atalaya_server.nutrition.compute import encode
from PIL import Image, ImageDraw


async def remote(command, data=b""):
    proc = await asyncio.create_subprocess_exec(
        "ssh",
        "-o",
        "BatchMode=yes",
        "aitor-pc",
        command,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
    )
    out, _ = await proc.communicate(data)
    if proc.returncode:
        raise RuntimeError("WSL execution failed")
    return out.strip()


def side_dish():
    """Eight detached pieces beside one larger portion. No expected area hint."""
    centers = [(x, y) for x in (216, 282) for y in (144, 208, 272, 336)]
    image = Image.new("RGB", (640, 480), "#484444")
    draw = ImageDraw.Draw(image)
    draw.ellipse((115, 35, 525, 445), "white")
    for x, y in centers:
        draw.ellipse((x - 24, y - 22, x + 24, y + 22), "#e8ac36")
    draw.ellipse((335, 130, 435, 350), "#4a792f")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG")
    pieces = [[x / 640, y / 480] for x, y in centers]
    other = [385 / 640, 0.5]
    return {
        "kind": "meal",
        "frames": [base64.b64encode(buffer.getvalue()).decode()],
        "points": [pieces[0], other],
        "pieces": [pieces, [other]],
        "labels": ["potato", "vegetable"],
        "rim": {"x": 50, "y": 50, "width": 64, "ratio": 100, "angle": 0},
    }


def check_pieces(result):
    side, main = result["regions"]
    if not side or not main or side.get("pieces") != 8 or side.get("partial"):
        raise RuntimeError("The side dish must include all eight pieces")
    # Eight ellipses cover about 10% of the plate, without their gaps.
    if not 0.09 < side.get("area", 0) < 0.115:
        raise RuntimeError("Unexpected side dish area")
    first, second = (base64.b64decode(r["mask"]) for r in (side, main))
    if any(a & b for a, b in zip(first, second, strict=True)):
        raise RuntimeError("Overlapping ingredients")


async def main():
    key = (await remote("cat /mnt/c/Users/aitor/AppData/Local/atalaya-pc/vision.pub")).decode()
    frames = []
    for ry in [205, 132, 186, 168, 150]:
        image = Image.new("RGB", (640, 480), "#484444")
        draw = ImageDraw.Draw(image)
        draw.ellipse((115, 240 - ry, 525, 240 + ry), "white")
        draw.ellipse((210, 170, 315, 310), "orange")
        draw.ellipse((325, 170, 430, 310), "green")
        buffer = io.BytesIO()
        image.save(buffer, format="JPEG")
        frames.append(base64.b64encode(buffer.getvalue()).decode())
    for job in [
        side_dish(),
        {"kind": "body", "frames": (frames * 2)[:8], "points": [[[0.42, 0.5, 1], [0.42, 0.53, 1]]] * 8},
        {
            "kind": "meal",
            "frames": frames,
            "points": [[0.42, 0.5], [0.59, 0.5]],
            "base": 0,
            "rim": {"x": 50, "y": 50, "width": 64, "ratio": 100, "angle": 0},
            "diameter": 26,
        },
    ]:
        started = time.monotonic()
        box, payload = encode(key, job)
        raw = await remote(
            "cd ~/atalaya-vision && /mnt/c/Users/aitor/AppData/Roaming/uv/tools/atalaya-pc/Scripts/python.exe "
            "-c 'import asyncio, json, sys, importlib.util;"
            'spec=importlib.util.spec_from_file_location("atalaya_pc.vision","vision_bridge.py");'
            "v=importlib.util.module_from_spec(spec);spec.loader.exec_module(v);"
            "print(asyncio.run(v.compute(json.load(sys.stdin))))'",
            json.dumps(payload).encode(),
        )
        result = json.loads(box.decrypt(base64.b64decode(raw, validate=True)))["result"]
        if "pieces" in job:
            check_pieces(result)
        masks = result.get("masks") or [r["mask"] for r in result["regions"]]
        if len(masks) != (8 if job["kind"] == "body" else 2) or not all(
            m and len(base64.b64decode(m)) == 8192 for m in masks
        ):
            raise RuntimeError("Unexpected segmentation")
        print(
            job["kind"],
            round(time.monotonic() - started, 1),
            f"s · {len(masks)} masks",
            [r.get("area") for r in result.get("regions", [])],
        )


if __name__ == "__main__":
    asyncio.run(main())
