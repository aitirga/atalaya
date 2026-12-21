import { yawOf } from "./best-view.js";
import { levels, measure, scan, torsoEstimate } from "./geometry.js";

const round = (v) => Math.round(v * 10) / 10;
const median = (a) => {
  const b = [...a].sort((x, y) => x - y);
  return (b[Math.floor(b.length / 2)] + b[Math.floor((b.length - 1) / 2)]) / 2;
};
const clamp = (x) => Math.max(0, Math.min(1, x));

// Projected separation relative to torso length. World points are predictions,
// used only to cross-check the rotation, never as ground-truth depth.
// Reject the 3D fit if its projected shoulders or hips land away from this person's landmarks.
export function matchMesh({ points, w, h }, mesh) {
  if (
    mesh?.xy?.length !== 4 ||
    mesh.yaw?.length !== 2 ||
    !mesh.yaw.every((a) => Number.isFinite(a) && a >= 0 && a <= Math.PI / 2 + 0.001)
  )
    return null;
  const joints = [11, 12, 23, 24].map((i) => points[i]);
  const distance = (a, b) => Math.hypot((a.x - b.x) * w, (a.y - b.y) * h);
  const mid = (a, b) => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
  const length = distance(mid(joints[0], joints[1]), mid(joints[2], joints[3]));
  const errors = joints.map((p, i) => distance(p, { x: mesh.xy[i]?.[0], y: mesh.xy[i]?.[1] }) / length);
  return Math.max(...errors) < 0.24 && median(errors) < 0.15 ? mesh.yaw : null;
}

function landmarks({ points, w, h, world, mesh }) {
  const a = points[11],
    b = points[12],
    c = points[23],
    d = points[24];
  const dx = ((c.x + d.x - a.x - b.x) * w) / 2,
    dy = ((c.y + d.y - a.y - b.y) * h) / 2;
  const length = Math.hypot(dx, dy);
  const gap = (i) => {
    const l = points[i],
      r = points[i + 1];
    if (Math.min(l.visibility, r.visibility) < 0.45 || !length) return null;
    const projected = Math.abs((r.x - l.x) * w * dy - (r.y - l.y) * h * dx) / length ** 2;
    const u = world?.[i],
      v = world?.[i + 1];
    const yaw = u && v ? Math.atan2(Math.abs(u.z - v.z), Math.hypot(u.x - v.x, u.y - v.y)) : null;
    return { projected, yaw, learned: mesh?.[i === 11 ? 0 : 1] };
  };
  return [gap(11), gap(23)];
}

function rotation(front, view) {
  const angles = front.map((a, i) => {
    const b = view[i];
    if (!a || !b || a.projected < 0.18 || a.yaw > 0.48) return null;
    const angle = Math.acos(clamp(b.projected / a.projected));
    if (b.yaw != null && Number.isFinite(b.yaw) && Math.abs(angle - b.yaw) > 0.52) return null;
    if (b.learned != null && a.learned != null && a.learned < 0.4 && Math.abs(angle - b.learned) < 0.35) {
      return 0.6 * angle + 0.4 * b.learned;
    }
    return angle;
  });
  const [shoulder, hip] = angles;
  if (angles.every((a) => a == null) || (angles.every(Number.isFinite) && Math.abs(shoulder - hip) > 0.42))
    return null;
  const top = shoulder ?? hip,
    bottom = hip ?? shoulder;
  return (f) => top * (1 - clamp(f)) + bottom * clamp(f);
}

export function fitDepth(width, samples) {
  if (!width) return null;
  const candidates = [];
  for (const { angle, cm, spread = 0 } of samples) {
    const s = Math.sin(angle) ** 2;
    if (s < 0.35 || !cm || spread > cm * 0.12) continue;
    const depth = Math.sqrt((cm ** 2 - (1 - s) * width ** 2) / s);
    if (depth >= width * 0.38 && depth <= width * 1.35)
      candidates.push({ depth, weight: s ** 2 / (1 + spread ** 2), s });
  }
  if (!candidates.length) return null;
  const center = median(candidates.map((c) => c.depth));
  const kept = candidates.filter((c) => Math.abs(c.depth - center) < center * 0.1);
  if (!kept.some((c) => c.s >= 0.72) || kept.length * 2 < candidates.length) return null;
  if (kept.length === 1 && kept[0].s < 0.82) return null;
  const depth = kept.reduce((sum, c) => sum + c.depth * c.weight, 0) / kept.reduce((s, c) => s + c.weight, 0);
  return {
    cm: round(depth),
    count: kept.length,
    spread: round(Math.max(...kept.map((c) => Math.abs(c.depth - depth)))),
  };
}

export function reference(poses, manual, prior) {
  if (manual) return manual;
  const samples = [];
  for (const pose of poses) {
    try {
      samples.push(torsoEstimate(pose));
    } catch {
      /* use other frames */
    }
  }
  if (!samples.length && !prior) throw new Error("Indica la distancia del hombro a la cadera en ajustes.");
  const center = samples.length ? median(samples) : prior;
  if (prior && Math.abs(prior - center) < 0.06 * center) return prior;
  return round(center);
}

export function measureTurn(frames, cm, captured = Math.max(...frames.map((f) => f.index)) + 1, bilateral = false) {
  // A sweep starts with two front candidates. Detection failures leave gaps
  // in the original indices, so the surviving frame count cannot tell us this.
  const fronts = !bilateral && captured > 2 ? 2 : 1;
  const good = [];
  for (const frame of frames) {
    if (frame.index >= fronts) continue;
    try {
      const front = scan(frame.pose, cm, false, { ...frame.calibration, upright: true });
      const marks = landmarks(frame.pose);
      if (marks[0]?.yaw > 0.48) continue;
      const score = Object.values(front.lines).filter(Boolean).length + (marks[0]?.projected || 0);
      good.push({ frame, front, marks, score });
    } catch (error) {
      if (fronts === 1) throw error;
    }
  }
  const chosen = good.sort((a, b) => b.score - a.score)[0];
  if (!chosen) throw new Error("Empieza de frente, con hombros y cadera visibles durante dos segundos.");
  const { front, marks } = chosen;
  const candidates = [];
  for (const frame of frames) {
    if (frame === chosen.frame) continue;
    const angle = rotation(marks, landmarks(frame.pose));
    if (!angle || angle(0.6) < 0.62) continue;
    try {
      const side = scan(frame.pose, cm, true, { ...frame.calibration, upright: true, turn: true });
      if (Math.abs(front.length / side.length - 1) >= 0.18) continue;
      const visible = Object.keys(levels).filter((k) => side.lines[k]).length;
      const yaw = yawOf(frame.pose);
      const direction = Math.abs(yaw) > 0.6 ? Math.sign(yaw) : 0;
      candidates.push({ frame, side, angle, direction, score: visible + 4 * Math.sin(angle(0.6)) ** 2 });
    } catch {
      /* Occluded frames do not invalidate the sweep. */
    }
  }
  // A paused turn can yield several sharp copies of one view. Keep the clearest
  // one within three degrees so those copies cannot corroborate an oblique cut.
  const views = [];
  for (const candidate of candidates.sort((a, b) => b.score - a.score)) {
    if (!views.some((v) => v.direction * candidate.direction >= 0 &&
      Math.abs(candidate.angle(0.6) - v.angle(0.6)) < Math.PI / 60)) views.push(candidate);
  }
  const main = views.find((v) => v.angle(0.6) >= 1.01);
  const base = { scans: [front], used: [chosen.frame.index], dimensions: measure(front) };
  if (!main) return base;
  const fit = (f, line) =>
    fitDepth(
      line(front)?.cm,
      views.map((v) => ({
        ...line(v.side),
        angle: v.angle(f),
      })),
    );
  const lines = {};
  for (const [k, f] of Object.entries(levels)) lines[k] = fit(f, (s) => s.lines[k]);
  const depths = front.bands.map((_, i) => fit(0.39 + (i * 0.65) / 24, (s) => s.bands[i])?.cm ?? null);
  const fitted = Object.values(lines).filter(Boolean);
  if (!fitted.length) return base;
  // Keep the clearest actual profile on either side. Obliques only support the fit.
  const opposite = views.find((v) => v.direction * main.direction < 0 && v.angle(0.6) >= 1.01);
  const profiles = opposite ? [main, opposite].sort((a, b) => a.frame.index - b.frame.index) : [main];
  const length = profiles.reduce((sum, v) => sum + v.side.length, 0) / profiles.length;
  if (main.angle(0.4) >= 1.35) lines.arm = main.side.lines.arm;
  const dimensions = measure(front, { ...main.side, length, lines, slices: depths });
  return {
    scans: [front, ...profiles.map((v) => v.side)],
    length: (front.length + length) / 2,
    used: [chosen.frame.index, ...profiles.map((v) => v.frame.index)],
    dimensions,
    depths,
    views: views.length + 1,
    spread: Math.max(...fitted.map((v) => v.spread)),
    single: Object.keys(levels).filter((k) => lines[k]?.count === 1),
    repeated: fitted.some((v) => v.count > 1),
  };
}
