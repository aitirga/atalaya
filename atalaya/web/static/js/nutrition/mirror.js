// Search long, nearly straight edges in a small luminance image. Each line is
// the offset from its image edge at the midpoint plus a slope along that edge.
function border(gray, w, h, vertical, reverse) {
  const size = vertical ? w : h,
    length = vertical ? h : w;
  const stride = vertical ? 1 : w;
  const gradients = new Float32Array(w * h);
  for (let t = 2; t < length - 2; t++) {
    for (let d = 2; d < size * 0.44; d++) {
      const n = reverse ? size - 1 - d : d;
      const i = vertical ? t * w + n : n * w + t;
      const near = Math.abs(gray[i + stride] - gray[i - stride]);
      const far = Math.abs(gray[i + 2 * stride] - gray[i - 2 * stride]);
      const contrast = Math.max(near, Math.min(38, 0.8 * far));
      gradients[t * size + d] = Math.min(1, Math.max(0, (contrast - 7) / 44));
    }
  }
  let best = null,
    score = 0.24;
  for (let rise = -Math.floor(length * 0.3); rise <= length * 0.3; rise += 2) {
    const slope = rise / length;
    for (let offset = 2; offset < size * 0.34; offset++) {
      let early = 0,
        late = 0,
        sum = 0,
        hits = 0;
      for (let t = 0; t < 80; t++) {
        const along = Math.floor(length * (0.1 + t * 0.01));
        const d = Math.round(offset + (along - length / 2) * slope);
        if (d < 2 || d >= size * 0.44) continue;
        const i = along * size + d;
        const g = Math.max(gradients[i], 0.74 * gradients[i - 1], 0.74 * gradients[i + 1]);
        sum += g;
        if (g > 0.18) {
          hits++;
          if (t < 26) early++;
          if (t >= 54) late++;
        }
      }
      const quality = sum / 80 - (0.16 * offset) / size - 0.12 * Math.abs(slope);
      if (hits < 39 || early < 6 || late < 6 || quality <= score) continue;
      score = quality;
      best = { m: reverse ? -slope : slope, c: reverse ? size - offset + rise / 2 : offset - rise / 2 };
    }
  }
  return best;
}

export function validFrame(points, w, h) {
  return (
    points?.length === 4 &&
    points.every(([x, y], i) => {
      const [u, v] = points[(i + 1) % 4],
        [a, b] = points[(i + 2) % 4];
      return x >= 0 && x <= w && y >= 0 && y <= h && (u - x) * (b - y) - (v - y) * (a - x) > w * h * 0.08;
    })
  );
}

export function findFrame(gray, w, h) {
  const [left, right, top, bottom] = [0, 1, 2, 3].map((i) => border(gray, w, h, i < 2, i % 2));
  if (!left || !right || !top || !bottom) return null;
  const cross = (a, b) => {
    const x = (a.c + a.m * b.c) / (1 - a.m * b.m);
    return [x, b.m * x + b.c];
  };
  const corners = [cross(left, top), cross(right, top), cross(right, bottom), cross(left, bottom)];
  return validFrame(corners, w, h) ? corners : null;
}

export function detectMirror(canvas) {
  const small = document.createElement("canvas");
  const scale = 256 / Math.max(canvas.width, canvas.height);
  const w = (small.width = Math.round(canvas.width * scale));
  const h = (small.height = Math.round(canvas.height * scale));
  const ctx = small.getContext("2d");
  ctx.drawImage(canvas, 0, 0, w, h);
  const rgba = ctx.getImageData(0, 0, w, h).data;
  const gray = Float32Array.from(
    { length: w * h },
    (_, i) => 0.299 * rgba[4 * i] + 0.587 * rgba[4 * i + 1] + 0.114 * rgba[4 * i + 2],
  );
  return findFrame(gray, w, h)?.map(([x, y]) => [(x * canvas.width) / w, (y * canvas.height) / h]) || null;
}

// Keep adjustments in image coordinates, even when the preview resizes.
export function moveFrame(points, handle, dx, dy, w, h) {
  const ids = handle < 4 ? [handle] : [handle - 4, (handle - 3) % 4];
  if (handle >= 4) {
    if (handle % 2) dy = 0;
    else dx = 0;
  }
  const moved = points.map(([x, y], i) =>
    ids.includes(i) ? [Math.max(0, Math.min(w, x + dx)), Math.max(0, Math.min(h, y + dy))] : [x, y],
  );
  return validFrame(moved, w, h) ? moved : points;
}

// Live edges can be useful with an incomplete frame. Never project through inferred corners.
export function mirrorHints(bitmap, points, canvas, mask) {
  const scale = 168 / Math.max(bitmap.width, bitmap.height);
  const w = (canvas.width = Math.round(bitmap.width * scale));
  const h = (canvas.height = Math.round(bitmap.height * scale));
  const ctx = canvas.getContext("2d", { willReadFrequently: true });
  ctx.drawImage(bitmap, 0, 0, w, h);
  const { data } = ctx.getImageData(0, 0, w, h);
  const gray = Float32Array.from(
    { length: w * h },
    (_, i) => (data[i * 4] + 2 * data[i * 4 + 1] + data[i * 4 + 2]) / 4,
  );
  const result = {};
  for (const i of [0, 1, 2, 3]) {
    const vertical = i < 2;
    const edge = border(gray, w, h, vertical, i % 2);
    if (!edge) continue;
    const coord = (t) => edge.m * t + edge.c;
    // Ignore edges through the detected torso, including the sides of a dark T-shirt.
    const clear = [11, 12, 23, 24].every((n) => {
      const p = points[n];
      if (!p || p.visibility < 0.5) return true;
      const gap = vertical ? p.x - coord(p.y * h) / w : p.y - coord(p.x * w) / h;
      return (i % 2 ? -gap : gap) > 0.05;
    });
    if (!clear) continue;
    // A long sleeve or the side of a shirt can be straighter than the mirror.
    // Exclude lines touching the segmentation mask on multiple scanlines.
    if (mask) {
      let touches = 0;
      for (let j = 1; j < 20; j++) {
        const t = j / 20;
        const axis = vertical ? coord(t * h) / w : coord(t * w) / h;
        for (const delta of [-0.035, 0, 0.035]) {
          const x = Math.floor((vertical ? axis + delta : t) * mask.w);
          const y = Math.floor((vertical ? t : axis + delta) * mask.h);
          if (x >= 0 && x < mask.w && y >= 0 && y < mask.h && mask.pixels[y * mask.w + x] > 0.38) {
            touches++;
            break;
          }
        }
      }
      if (touches >= 4) continue;
    }
    result["mirror" + i] = [0.07, 0.93].flatMap((t) =>
      vertical
        ? [(coord(t * h) * bitmap.width) / w, t * bitmap.height]
        : [t * bitmap.width, (coord(t * w) * bitmap.height) / h],
    );
  }
  return result;
}

export function plausibleFrame(corners, width, height) {
  if (!width || !height || corners?.length !== 4) return false;
  const [a, b, c, d] = corners;
  const distance = (u, v) => Math.hypot(u[0] - v[0], u[1] - v[1]);
  const top = distance(a, b),
    base = distance(d, c),
    left = distance(a, d),
    right = distance(b, c);
  const stretch = ((top + base) * height) / ((left + right) * width);
  return (
    stretch > 0.78 &&
    stretch < 1.28 &&
    Math.abs(Math.log(top / base)) < 0.42 &&
    Math.abs(Math.log(left / right)) < 0.42
  );
}

// A single line can guide phone roll. It cannot determine scale or perspective.
// Ignore contradictory edges rather than inferring the missing corners.
export function mirrorTilt(shapes) {
  const angles = [];
  for (let i = 0; i < 4; i++) {
    const line = shapes["mirror" + i];
    if (!line) continue;
    const [x, y, a, b] = line;
    const tilt = i < 2 ? Math.atan2(x - a, b - y) : Math.atan2(b - y, a - x);
    if (Number.isFinite(tilt) && Math.abs(tilt) <= 0.32) angles.push(tilt);
  }
  if (!angles.length || Math.max(...angles) - Math.min(...angles) > 0.16) return null;
  return angles.reduce((sum, angle) => sum + angle, 0) / angles.length;
}
