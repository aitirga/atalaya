"""Install the pinned MediaPipe browser runtime and pose weights, verified before extraction."""

import hashlib
import io
import tarfile
import urllib.request
from pathlib import Path

PACKAGE = "https://registry.npmjs.org/@mediapipe/tasks-vision/-/tasks-vision-0.10.22-rc.20250304.tgz"
MODEL = "https://storage.googleapis.com/mediapipe-models/pose_landmarker/pose_landmarker_full/float16/1/pose_landmarker_full.task"
DEST = Path(__file__).parent / "pose"


def fetch(url, sha):
    with urllib.request.urlopen(url, timeout=90) as response:  # noqa: S310 - two fixed, hashed assets
        content = response.read(32_000_000)
    if hashlib.sha256(content).hexdigest() != sha:
        raise ValueError(f"Bad checksum for {url}")
    return content


def main():
    archive = fetch(PACKAGE, "22394f64b4ad92d1e97a586ea08002d73735a390b726af40beac9bb3b0cc6563")
    weights = fetch(MODEL, "5134a3aad27a58b93da0088d431f366da362b44e3ccfbe3462b3827a839011b1")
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
    (DEST / "pose.task").write_bytes(weights)


if __name__ == "__main__":
    main()
