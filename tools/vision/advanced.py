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


def open_scene(image):
    """Encode the top view once. The plate and every ingredient prompt reuse the same features."""
    processor = detector()
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        state = processor.set_image(image)
    return processor, state


PREPARATION = {
    "cooked",
    "grilled",
    "roasted",
    "boiled",
    "baked",
    "steamed",
    "sauteed",
    "sautéed",
    "fresh",
    "raw",
    "plain",
    "toasted",
    "seasoned",
    "blackened",
    "pan",
    "seared",
    "stewed",
    "braised",
    "warm",
    "hot",
}


def simpler(label):
    """SAM 3.1 finds "carrot slices" where "cooked carrot slices" finds nothing. Keep the visual noun."""
    words = [w for w in label.split() if w not in PREPARATION]
    return " ".join(words) if words and len(words) < len(label.split()) else None


def prompt_masks(processor, state, text):
    processor.reset_all_prompts(state)
    processor.set_text_prompt(text, state)
    return state["masks"][:, 0].cpu().numpy().astype(bool), state["scores"].flatten().float().cpu().numpy()


def ellipse_of(region):
    """Fit the outline of a filled region, ignoring where the photo crops it. Same units as the camera's rim."""
    import cv2

    h, w = region.shape
    contours, _ = cv2.findContours(region.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    if not contours:
        return None
    outline = max(contours, key=cv2.contourArea)[:, 0, :]
    inside = (outline[:, 0] > 2) & (outline[:, 0] < w - 3) & (outline[:, 1] > 2) & (outline[:, 1] < h - 3)
    if inside.sum() < max(24, 0.45 * len(outline)):
        return None
    (cx, cy), (d1, d2), angle = cv2.fitEllipse(outline[inside].astype(np.float32))
    major, minor = max(d1, d2), min(d1, d2)
    if d2 > d1:
        angle += 90
    angle = (angle + 90) % 180 - 90
    if minor <= 0 or not 0 <= cx < w or not 0 <= cy < h:
        return None
    return {
        "x": 100 * cx / w,
        "y": 100 * cy / h,
        "width": 100 * major / w,
        "ratio": 100 * minor / major,
        "angle": angle,
    }


def find_plate(processor, state, anchors, shape):
    """The plate, bowl or tray holding most of the food: its filled outline and, if round, its ellipse."""
    import cv2

    h, w = shape
    points = [(min(h - 1, int(y * h)), min(w - 1, int(x * w))) for x, y in anchors]
    best = None
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for text in ("plate", "bowl", "tray"):
            masks, scores = prompt_masks(processor, state, text)
            for mask, score in zip(masks, scores, strict=True):
                if score < 0.4 or not 0.04 < mask.mean() < 0.97:
                    continue
                hull = np.zeros((h, w), np.uint8)
                contours, _ = cv2.findContours(mask.astype(np.uint8), cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
                cv2.fillPoly(hull, [cv2.convexHull(np.concatenate(contours))], 1)
                hull = hull.astype(bool)
                held = sum(hull[p] for p in points)
                key = (held, float(score) > 0.6, hull.sum())
                if held and (best is None or key > best[0]):
                    best = (key, hull, text)
            if best and best[0][0] >= max(1, len(points) / 2):
                break
    if best is None:
        return None
    hull = best[1]
    plate = {"region": hull, "area": float(hull.sum()), "kind": best[2]}
    rim = ellipse_of(hull)
    if rim and rim["ratio"] >= 30:
        from worker import plate_coordinates

        disk = plate_coordinates(shape, rim) <= 1
        # A square plate or a serving board is not a disk: keep its outline for areas, without a rim.
        if (disk & hull).sum() >= 0.9 * (disk | hull).sum():
            plate["rim"] = {k: round(v, 2) for k, v in rim.items()}
            plate["region"] = disk
            plate["area"] = float(np.pi * (w * rim["width"] / 200) ** 2 * rim["ratio"] / 100)
    return plate


def spills(candidate, mains, sizes):
    """Whether a candidate covers foods it should not: one whose mask is not clearly smaller (it would not
    lie on top), or more than one food that has no mask at all (gravy on meat may stay with the meat)."""
    area = candidate.sum()
    unmasked = 0
    for j, p in mains:
        if not candidate[p]:
            continue
        if not sizes[j]:
            unmasked += 1
        elif sizes[j] >= 0.6 * area:
            return True
    return unmasked > 1


def merge_instances(candidates, scores, mask, weak, groups, sizes, index, expected, disk, strict=True):
    """Expand a unique label without losing independently located pieces or absorbing another food.

    A candidate may cover another food's main point only when that food has a mask small enough to
    lie on top of it (layered later). Without SAM 2 and without an area prior, one anchored, confident
    instance is accepted on its own.
    """
    if not len(candidates):
        return None
    h, w = candidates.shape[1:]
    own = [(int(y * h), int(x * w)) for x, y in groups[index]]
    mains = [(j, (int(points[0][1] * h), int(points[0][0] * w))) for j, points in enumerate(groups) if j != index]
    group = np.zeros((h, w), dtype=bool)
    strong = np.zeros_like(group)
    best = 0.0
    for candidate, score in zip(candidates, scores, strict=True):
        if not 0.0003 < candidate.mean() < 0.85:
            continue
        if spills(candidate, mains, sizes):
            continue
        if disk is not None and disk[candidate].mean() < (0.8 if strict else 0.5):
            continue
        anchored = any(candidate[p] for p in own)
        if anchored:
            best = max(best, float(score))
        if anchored or score >= 0.75:
            strong |= candidate
        if anchored or score >= 0.58:
            group |= candidate
    for union in (group, strong):
        if not any(union[p] for p in own):
            continue
        if mask is not None and (union & mask).sum() < (0.5 if weak else 0.72) * mask.sum():
            continue
        plausible_area = expected and 0.55 <= union.mean() / expected <= 1.65
        if not plausible_area:
            if mask is None:
                if best < 0.5 or union.mean() > 0.5:
                    continue
            elif (
                (union is not strong and not weak)
                or (len(own) == 1 and union.sum() > mask.sum() * 16)
                or (len(own) > 1 and not all(union[p] for p in own))
            ):
                continue
        if mask is not None and any(mask[p] and not union[p] for p in own):
            union = union | mask
        if union.mean() < 0.85 and (disk is None or union.sum() <= disk.sum() * 0.85):
            return union
    return None


def pieces_in_boxes(processor, state, labels, boxes):
    """Every instance SAM 3.1 finds for a food's name inside its rectangle: a bunch, not one spear."""
    found = []
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for label, box in zip(labels or [], boxes, strict=True):
            union = None
            for text in dict.fromkeys(t for t in (label.strip().casefold(), simpler(label.strip().casefold())) if t):
                if not box:
                    break
                masks, scores = prompt_masks(processor, state, text)
                for mask, score in zip(masks, scores, strict=True):
                    from worker import inside_box

                    if score >= 0.45 and 0.0003 < mask.mean() < 0.85 and inside_box(mask, box) >= 0.7:
                        union = mask.copy() if union is None else union | mask
                if union is not None:
                    break
            found.append(union)
    return found


def improve(processor, state, image, masks, weak, groups, labels, expected=None, disk=None, strict=True):
    """Use SAM 2 point prompts as proposals. Verify a new mask against the other ingredients."""
    result = list(masks)
    used = [False] * len(masks)
    labels = [label.strip().casefold() for label in labels] if labels else [""] * len(groups)
    w, h = image.size
    sizes = [0 if m is None else int(m.sum()) for m in masks]
    mains = [(j, (int(points[0][1] * h), int(points[0][0] * w))) for j, points in enumerate(groups)]
    with torch.inference_mode(), torch.autocast("cuda", dtype=torch.bfloat16):
        for i, mask in enumerate(masks):
            processor.reset_all_prompts(state)
            if labels[i]:
                processor.set_text_prompt(labels[i], state)
                own = [(int(y * h), int(x * w)) for x, y in groups[i]]
                if (retry := simpler(labels[i])) and not any(
                    m[p] for m in state["masks"][:, 0].cpu().numpy() for p in own
                ):
                    processor.reset_all_prompts(state)
                    processor.set_text_prompt(retry, state)
                if labels.count(labels[i]) == 1:
                    scores = state["scores"].flatten()
                    keep = scores >= 0.45
                    group = merge_instances(
                        state["masks"][keep, 0].cpu().numpy(),
                        scores[keep].float().cpu().numpy(),
                        mask,
                        weak[i],
                        groups,
                        sizes,
                        i,
                        expected[i] if expected else None,
                        disk,
                        strict,
                    )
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
            elif not labels[i]:
                continue
            for idx in state["scores"].argsort(descending=True).tolist():
                m = state["masks"][idx, 0].cpu().numpy()
                if not 0.001 < m.mean() < 0.85 or not m[mains[i][1]]:
                    continue
                if spills(m, [(j, p) for j, p in mains if j != i], sizes):
                    continue
                if mask is not None and (m & mask).sum() < 0.58 * (m | mask).sum():
                    continue
                if mask is None and float(state["scores"][idx]) < 0.5:
                    break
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
