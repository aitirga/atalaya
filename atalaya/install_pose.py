"""Install the pinned MediaPipe browser runtime and Nutrition models, verified before extraction."""

import hashlib
import io
import tarfile
import urllib.request
from pathlib import Path

PACKAGE = "https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-0.10.22-rc.20250304.tgz"
BASE = "https://storage.googleapis.com/mediapipe-models/"
MODELS = {
    "pose.task": (
        "pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task",
        "5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1",
    ),
    "pose-lite.task": (
        "pose_landmarker/pose_landmarker_lite/float16/1/pose_landmarker_lite.task",
        "59929e1d1ee95287735ddd833b19cf4ac46d29bc7afddbbf6753c459690d574a",
    ),
    "objects.tflite": (
        "object_detector/efficientdet_lite0/int8/1/efficientdet_lite0.tflite",
        "0720bf247bd76e6594ea28fa9c6f7c5242be774818997dbbeffc4da460c723bb",
    ),
}
DEST = Path(__file__).parent / "pose"


def fetch(url, sha):
    with urllib.request.urlopen(url, timeout=90) as response:  # noqa: S310 - fixed, hashed assets
        content = response.read(32_000_000)
    if hashlib.sha256(content).hexdigest() != sha:
        raise ValueError(f"Bad checksum for {url}")
    return content


def main():
    archive = fetch(PACKAGE, "22394f64b4ad92d1e97a586ea08002d73735a390b726af40beac9bb3b0cc6563")
    DEST.mkdir(exist_ok=True)
    with tarfile.open(fileobj=io.BytesIO(archive)) as bundle:
        for name in (
            "vision_bundle.cjs",
            "wasm/vision_wasm_internal.js",
            "wasm/vision_wasm_internal.wasm",
            "wasm/vision_wasm_nosimd_internal.js",
            "wasm/vision_wasm_nosimd_internal.wasm",
        ):
            data = bundle.extractfile("package/" + name).read()
            (DEST / Path(name).name.replace(".cjs", ".js")).write_bytes(data)
    for filename, (path, sha) in MODELS.items():
        (DEST / filename).write_bytes(fetch(BASE + path, sha))


if __name__ == "__main__":
    main()
