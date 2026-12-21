import { mirrorTilt } from "./mirror.js";

// One picker per angle. Reuse two canvases: the best frame so far and the
// next sample. Never let a later camera frame inherit an earlier pose score.
export function bestView(target = 0) {
  const oblique = new Map();
  let best, first, last, count = 0, finished = false;
  return {
    target,
    buffer: undefined,
    consider(frame, data, steady, detail) {
      const { time, ready, shapes, alignment } = data;
      if (finished) return;
      this.buffer = frame;
      const { side, yaw } = data;
      const sign = profileSign(yaw);
      // Retain at most two intermediate angles per direction. The final model
      // checks their pose and mask independently before fitting any depths.
      if (side && Math.abs(yaw) >= 0.67 && !sign && (!target || target === Math.sign(yaw))) {
        const bin = Math.sign(yaw) * (Math.abs(yaw) < 0.9 ? 1 : 2);
        const previous = oblique.get(bin);
        if (!previous || detail > previous.detail) {
          this.buffer = previous?.frame;
          oblique.set(bin, { frame, detail });
        }
        return;
      }
      if (side && (!sign || (target && sign !== target))) return;
      if (!side && Math.abs(yaw) > 0.48) return;
      if (!ready || !steady || !Number.isFinite(alignment)) return;
      const zones = ["chest", "waist", "belly", "hip"].filter((k) => shapes["cut" + k]);
      if (zones.length < 2) return;
      if (!best || time - last > 850 || best.sign !== sign) {
        best = null;
        first = time;
        count = 0;
      }
      last = time;
      count++;
      // Prefer unobstructed sections, then alignment, shoulders and sharpness.
      const tilt = mirrorTilt(shapes);
      const level = tilt == null ? 0 : 0.25 * (1 - Math.min(1, Math.abs(tilt) / 0.16));
      const score = zones.length * 4 + level + alignment + Number(!!shapes.cutshoulder)
        + Number(!!shapes.cutwaist && !!shapes.cutbelly) + detail / (detail + 10);
      if (!best || score > best.score) {
        this.buffer = best?.frame;
        best = { frame, data, sign, score, zones: zones.length };
      }
      // Allow extra time to improve partial views. A brief loss during the
      // search never triggers a shot, even when the overlay stays green.
      if (count < 4 || time - first < (best.zones === 4 ? 750 : 1800)) return;
      finished = true;
      best.extra = sign ? [sign, 2 * sign].map((k) => oblique.get(k)?.frame).filter(Boolean) : [];
      return best;
    },
  };
}

// Signed yaw from the shoulder and hip pairs. With a mirror the names may
// swap, but the sign must reverse for the other profile.
export function yawOf({ world, points, w, h }) {
  const angle = (i) => {
    const source = world?.[i] && world?.[i + 1] ? world : points;
    const a = source[i], b = source[i + 1];
    if (!a || !b || !Number.isFinite(a.z - b.z)) return null;
    const aspect = source === world ? 1 : h / w;
    return Math.atan2(b.z - a.z, Math.hypot(a.x - b.x, (a.y - b.y) * aspect));
  };
  const top = angle(11), hips = angle(23);
  if (top == null || hips == null || Math.abs(top - hips) > 0.65) return null;
  return (top + hips) / 2;
}

export function profileSign(yaw) {
  return Math.abs(yaw) >= 1.12 ? Math.sign(yaw) : 0;
}
