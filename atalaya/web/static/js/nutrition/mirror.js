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
      const contrast = Math.abs(gray[i + stride] - gray[i - stride]);
      gradients[t * size + d] = Math.min(1, Math.max(0, (contrast - 12) / 55));
    }
  }
  let best = null,
    score = 0.24;
  for (let rise = -Math.floor(length * 0.22); rise <= length * 0.22; rise += 2) {
    const slope = rise / length;
    for (let offset = 2; offset < size * 0.34; offset++) {
      let sum = 0,
        hits = 0;
      for (let t = 0; t < 80; t++) {
        const along = Math.floor(length * (0.1 + t * 0.01));
        const d = Math.round(offset + (along - length / 2) * slope);
        if (d < 2 || d >= size * 0.44) continue;
        const i = along * size + d;
        const g = Math.max(gradients[i], 0.74 * gradients[i - 1], 0.74 * gradients[i + 1]);
        sum += g;
        if (g > 0.18) hits++;
      }
      const quality = sum / 80 - (0.16 * offset) / size - 0.12 * Math.abs(slope);
      if (hits < 43 || quality <= score) continue;
      score = quality;
      best = { m: reverse ? -slope : slope, c: reverse ? size - offset + rise / 2 : offset - rise / 2 };
    }
  }
  return best;
}

export function validFrame(points, w, h) {
  return points.every(([x, y], i) => {
    const [u, v] = points[(i + 1) % 4],
      [a, b] = points[(i + 2) % 4];
    return x >= 0 && x <= w && y >= 0 && y <= h && (u - x) * (b - y) - (v - y) * (a - x) > w * h * 0.08;
  });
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
