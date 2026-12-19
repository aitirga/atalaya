"""Optional local Meta models. Only numeric cross-checks and ingredient masks leave the worker."""

import base64
import os
import sys
from pathlib import Path

import numpy as np
import torch

os.environ["TORCH_FORCE_WEIGHTS_ONLY_LOAD"] = "1"
sys.path.extend(["code/sam3", "code/sam-3d-body"])


def detector():
    """Only materialize the SAM 3.1 detector. The tracking decoder is not needed for a key frame."""
    from sam3 import model_builder as builder
    from sam3.model.sam3_image_processor import Sam3Processor
    from sam3.model.sam3_multiplex_detector import Sam3MultiplexDetector

    weights = torch.load("advanced/sam3.1/sam3.1_multiplex.pt", map_location="cpu", weights_only=True, mmap=True)
    state = weights.get("model", weights)
    prefix = "detector."
    params = {name.removeprefix(prefix): t for name, t in state.items() if name.startswith(prefix)}
    vision = builder._create_multiplex_tri_backbone(compile_mode=None, use_fa3=False, use_rope_real=False)
    text = builder._create_text_encoder("code/sam3/sam3/assets/bpe_simple_vocab_16e6.txt.gz")
    model = Sam3MultiplexDetector(
        backbone=builder.SAM3VLBackboneTri(scalp=0, visual=vision, text=text),
        transformer=builder._create_sam3_transformer(use_fa3=False),
        segmentation_head=builder._create_segmentation_head(use_fa3=False),
        input_geometry_encoder=builder._create_geometry_encoder(),
        dot_prod_scoring=builder._create_dot_product_scoring(),
        num_feature_levels=1,
        semantic_segmentation_head=None,
        use_early_fusion=True,
        use_dot_prod_scoring=True,
        supervise_joint_box_scores=True,
        is_multiplex=True,
    )
    model.load_state_dict(params, strict=True)
    return Sam3Processor(model.eval().cuda(), confidence_threshold=0.45)


def merge_instances(candidates, mask, points, index, expected):
    if not len(candidates):
        return None
    h, w = candidates.shape[1:]
    other = [(int(y * h), int(x * w)) for j, (x, y) in enumerate(points) if j != index]
    valid = [m for m in candidates if not any(m[y, x] for y, x in other)]
    if not valid:
        return None
    group = np.logical_or.reduce(valid)
    x, y = points[index]
    if not group[int(y * h), int(x * w)] or not 0.55 <= group.mean() / expected <= 1.65:
        return None
    if mask is not None and (group & mask).sum() < 0.72 * mask.sum():
        return None
    return group


def improve(image, masks, points, labels, expected=None):
    """Use SAM 2 point prompts as proposals. Verify a new mask against the other ingredients."""
    result = list(masks)
    used = [False] * len(masks)
    processor = detector()
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        state = processor.set_image(image)
        w, h = image.size
        for i, mask in enumerate(masks):
            processor.reset_all_prompts(state)
            if labels and labels[i]:
                processor.set_text_prompt(labels[i], state)
                # A point can land on one floret or one grain. Gather the high-scoring instances
                # of a unique concept only when their union agrees with independent plate coverage.
                if expected and expected[i] and labels.count(labels[i]) == 1:
                    candidates = state["masks"][state["scores"] > 0.58, 0].cpu().numpy()
                    group = merge_instances(candidates, mask, points, i, expected[i])
                    if group is not None:
                        result[i] = group
                        used[i] = True
                        continue
            if mask is not None:
                rows, cols = np.nonzero(mask)
                box = [
                    (cols.min() + cols.max() + 1) / (2 * w),
                    (rows.min() + rows.max() + 1) / (2 * h),
                    (np.ptp(cols) + 1) / w,
                    (np.ptp(rows) + 1) / h,
                ]
                processor.add_geometric_prompt(box, True, state)
            elif not labels or not labels[i]:
                continue
            for idx in state["scores"].argsort(descending=True).tolist():
                m = state["masks"][idx, 0].cpu().numpy()
                if not 0.001 < m.mean() < 0.85 or any(
                    bool(m[int(y * h), int(x * w)]) != (j == i) for j, (x, y) in enumerate(points)
                ):
                    continue
                if mask is not None and (m & mask).sum() < 0.58 * (m | mask).sum():
                    continue
                result[i] = m
                used[i] = True
                break
    return result, used


def estimator():
    from sam_3d_body import SAM3DBodyEstimator, load_sam_3d_body

    root = Path("advanced/sam-3d-body-dinov3")
    model, cfg = load_sam_3d_body(str(root / "model.ckpt"), mhr_path=str(root / "assets/mhr_model.pt"))
    return SAM3DBodyEstimator(model, cfg)


def torso_preview(vertices, faces, joints):
    """Unsigned 16-bit indices and signed 16-bit coordinates. Keep only the torso band."""
    shoulders, hips = joints[:2].mean(0), joints[2:].mean(0)
    axis = hips - shoulders
    length = np.linalg.norm(axis)
    if not np.isfinite(length) or length <= 0 or axis[1] < length * 0.75:
        return None
    down = axis / length
    across = np.cross(down, np.array([0.0, 0.0, 1.0]))
    across /= np.linalg.norm(across)
    local = (vertices - shoulders) @ np.stack((across, down, np.cross(across, down))).T / length
    # Crop before serializing. No head, texture, joint parameters or full-body model.
    ok = (local[:, 1] >= 0) & (local[:, 1] <= 1.25) & (np.abs(local[:, 0]) < 0.79) & (np.abs(local[:, 2]) < 0.65)
    faces = np.asarray(faces, dtype=np.int64).reshape(-1, 3)
    keys, triangles = np.unique(faces[ok[faces].all(axis=1)], return_inverse=True)
    if not 200 <= len(keys) <= 12000 or triangles.size > 72000:
        return None
    return {
        "xyz": base64.b64encode(np.rint(local[keys] * 1000).astype("<i2")).decode(),
        "tri": base64.b64encode(triangles.astype("<u2")).decode(),
    }


def body_view(est, image, mask, preview):
    if mask is None:
        return None
    y, x = np.nonzero(mask)
    w, h = image.size
    if np.ptp(y) < h * 0.36 or np.ptp(x) < w * 0.10:
        return None
    bounds = np.array([[x.min(), y.min(), x.max() + 1, y.max() + 1]], dtype=np.float32)
    result = est.process_one_image(np.array(image), bboxes=bounds, masks=mask[None], inference_type="body")[0]
    # MHR70 shoulders and hips.
    joints = [5, 6, 9, 10]
    xy = result["pred_keypoints_2d"][joints, :2] / [w, h]
    xyz = result["pred_keypoints_3d"][joints]
    if not np.isfinite(xy).all() or not np.isfinite(xyz).all() or not ((xy >= 0) & (xy <= 1)).all():
        return None
    axis = xyz[::2] - xyz[1::2]
    yaw = np.arctan2(np.abs(axis[:, 2]), np.linalg.norm(axis[:, :2], axis=1))
    view = {"xy": xy.round(4).tolist(), "yaw": yaw.round(4).tolist()}
    if preview and max(yaw) < 0.48:
        view["torso"] = torso_preview(result["pred_vertices"], est.faces, xyz)
    return view


def orientations(images, masks, preview=False, progress=None):
    est = estimator()
    views = []
    for image, mask in zip(images, masks, strict=True):
        if progress:
            progress(f"mesh-{len(views) + 1}-{len(images)}")
        view = body_view(est, image, mask, preview)
        views.append(view)
        if view and view.get("torso"):
            preview = False
    return views
