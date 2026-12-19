"""Resolve the DINOv3 encoder locally instead of contacting Torch Hub on every image."""

from pathlib import Path

path = Path("code/sam-3d-body/sam_3d_body/models/backbones/dinov3.py")
source = path.read_text()
updated = source.replace('"facebookresearch/dinov3"', '"code/dinov3"').replace('source="github"', 'source="local"')
if 'source="local"' not in updated or '"code/dinov3"' not in updated:
    raise RuntimeError("Unknown DINOv3 loader")
path.write_text(updated)
