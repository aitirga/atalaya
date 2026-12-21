import { timestamp } from "./photo-info.js";
// Only the selected stills survive the sweep. The video stream never leaves the browser.
export function snapshot(player, limit, canvas = document.createElement("canvas")) {
  const scale = Math.min(1, limit / Math.max(player.videoWidth, player.videoHeight));
  const width = Math.round((player.videoWidth * scale) / 16) * 16;
  const height = Math.round((player.videoHeight * scale) / 16) * 16;
  if (canvas.width !== width) canvas.width = width;
  if (canvas.height !== height) canvas.height = height;
  canvas.getContext("2d").drawImage(player, 0, 0, canvas.width, canvas.height);
  timestamp(canvas);
  return canvas;
}

export function mealSweep(frames, prepare) {
  const photos = frames.map(prepare);
  const ratio = (p) => (p.rim ? p.rim.ry / p.rim.rx : null);
  const ranked = photos.filter((p) => p.rim).sort((a, b) => ratio(b) - ratio(a));
  const top = ranked[0] || photos[0];
  const side = ranked.length > 1 ? ranked.at(-1) : photos.findLast((p) => p !== top);
  if (photos.length > 2) top.extra = photos.filter((p) => p !== top && p !== side).map((p) => p.src.split(",")[1]);
  return [top, side];
}

// Compare neighbours from the same time slot, never trade a new angle for a sharper duplicate.
export function detail({ data, width, height }) {
  let total = 0;
  const stride = 4 * width;
  for (let y = 2; y < height - 2; y++) {
    for (let x = 2; x < width - 2; x++) {
      const i = y * stride + 4 * x + 1;
      const laplacian = 4 * data[i] - data[i - 4] - data[i + 4] - data[i - stride] - data[i + stride];
      total += Math.min(120, Math.abs(laplacian));
    }
  }
  return total / (width * height);
}

export function burstSample(player, limit, previous) {
  const scale = 152 / Math.max(player.videoWidth, player.videoHeight);
  const c = document.createElement("canvas");
  c.width = Math.max(8, Math.round(player.videoWidth * scale));
  c.height = Math.max(8, Math.round(player.videoHeight * scale));
  const ctx = c.getContext("2d");
  ctx.drawImage(player, 0, 0, c.width, c.height);
  const quality = detail(ctx.getImageData(0, 0, c.width, c.height));
  if (previous && quality < previous.quality) return previous;
  if (previous) previous.frame.width = 1;
  return { quality, frame: snapshot(player, limit) };
}

// A retake replaces only the chosen angle. Intermediate sweep frames become stale.
export function replaceView(photos, index, photo) {
  const next = photos.slice();
  next[index] = photo;
  if (next[0]?.extra) {
    next[0] = { ...next[0] };
    delete next[0].extra;
  }
  return next;
}
