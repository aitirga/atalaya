// The food's envelope for the live guide: a shape to follow on screen, not a measurement.
// Inside the plate (its rim) or the detector's box, what differs from the plate or the table is food.
// That mask is cleaned (majority filter, small specks dropped) and its outline is read as the farthest
// food along POINTS rays from its centre: always the same number of points in the same directions, so
// the tracker can smooth one frame into the next point by point, without the shape jumping.

export const POINTS = 64;
const STEP = 3; // pixels per mask cell on the ~352 px frame the worker gets

const median = (xs) => {
  const s = xs.slice().sort((a, b) => a - b);
  return s[Math.floor(s.length / 2)] ?? 0;
};
const far = (data, i, rgb) => Math.max(Math.abs(data[i] - rgb[0]), Math.abs(data[i + 1] - rgb[1]), Math.abs(data[i + 2] - rgb[2]));

/** Where to look and what «not food» looks like there: the plate's own colour, or the table's around the box. */
function region(frame, rim, box) {
  const { data, width: w, height: h } = frame;
  const px = (x, y) => 4 * (Math.min(h - 1, Math.max(0, Math.round(y))) * w + Math.min(w - 1, Math.max(0, Math.round(x))));
  if (rim) {
    const r = (rim.angle * Math.PI) / 180,
      cos = Math.cos(r),
      sin = Math.sin(r);
    const ring = [];
    for (let k = 0; k < 96; k++) {
      const a = (2 * Math.PI * k) / 96;
      for (const t of [0.8, 0.84, 0.88]) {
        const u = Math.cos(a) * t,
          v = Math.sin(a) * t;
        ring.push(px(rim.x + cos * rim.rx * u - sin * rim.ry * v, rim.y + sin * rim.rx * u + cos * rim.ry * v));
      }
    }
    const rgb = [0, 1, 2].map((k) => median(ring.map((i) => data[i + k])));
    const noise = median(ring.map((i) => far(data, i, rgb)));
    // A patterned plate: its print would read as food.
    if (noise > 18 || ring.filter((i) => far(data, i, rgb) > 36).length > ring.length * 0.18) return null;
    return {
      palette: [rgb],
      threshold: Math.max(30, noise * 4),
      inside: (x, y) => {
        const dx = x - rim.x,
          dy = y - rim.y;
        const u = (dx * cos + dy * sin) / rim.rx,
          v = (dy * cos - dx * sin) / rim.ry;
        return u * u + v * v < 0.74; // inside the rim's band
      },
      area: Math.PI * rim.rx * rim.ry * 0.74,
    };
  }
  if (!box) return null;
  const [bx, by, bw, bh] = box;
  const pad = 0.08,
    x0 = Math.max(0, bx - bw * pad),
    y0 = Math.max(0, by - bh * pad),
    x1 = Math.min(w - 1, bx + bw * (1 + pad)),
    y1 = Math.min(h - 1, by + bh * (1 + pad));
  // The table: a sample on each side, just outside the box. Each side keeps its own colour.
  const side = (points) => [0, 1, 2].map((k) => median(points.map((i) => data[i + k])));
  const out = Math.max(4, 0.06 * Math.max(bw, bh));
  const sides = [[], [], [], []];
  for (let k = 0; k <= 24; k++) {
    const f = k / 24;
    sides[0].push(px(x0 + (x1 - x0) * f, y0 - out));
    sides[1].push(px(x0 + (x1 - x0) * f, y1 + out));
    sides[2].push(px(x0 - out, y0 + (y1 - y0) * f));
    sides[3].push(px(x1 + out, y0 + (y1 - y0) * f));
  }
  const palette = sides.map(side);
  const ring = sides.flat();
  const noise = median(ring.map((i) => Math.min(...palette.map((rgb) => far(data, i, rgb)))));
  return {
    palette,
    threshold: Math.max(34, noise * 3.5),
    inside: (x, y) => x >= x0 && x <= x1 && y >= y0 && y <= y1,
    area: (x1 - x0) * (y1 - y0),
  };
}

/** The food cells, cleaned: a majority filter, then only the pieces big enough to be food. */
function mask(frame, look) {
  const { data, width: w, height: h } = frame;
  const cols = Math.floor(w / STEP),
    rows = Math.floor(h / STEP);
  const raw = new Uint8Array(cols * rows),
    roi = new Uint8Array(cols * rows);
  let cells = 0;
  for (let r = 0; r < rows; r++)
    for (let c = 0; c < cols; c++) {
      const x = c * STEP + 1,
        y = r * STEP + 1;
      if (!look.inside(x, y)) continue;
      roi[r * cols + c] = 1;
      cells++;
      const i = 4 * (y * w + x);
      if (Math.min(...look.palette.map((rgb) => far(data, i, rgb))) > look.threshold) raw[r * cols + c] = 1;
    }
  const clean = new Uint8Array(cols * rows);
  for (let r = 1; r < rows - 1; r++)
    for (let c = 1; c < cols - 1; c++) {
      if (!roi[r * cols + c]) continue;
      let n = 0;
      for (let dr = -1; dr <= 1; dr++) for (let dc = -1; dc <= 1; dc++) n += raw[(r + dr) * cols + c + dc];
      clean[r * cols + c] = n >= 5 ? 1 : 0;
    }
  // Connected pieces (4-neighbours). Rice grains and crumbs far from the rest are dropped.
  const label = new Int32Array(cols * rows),
    sizes = [0];
  for (let start = 0; start < clean.length; start++) {
    if (!clean[start] || label[start]) continue;
    const id = sizes.length;
    let size = 0;
    const stack = [start];
    label[start] = id;
    while (stack.length) {
      const k = stack.pop();
      size++;
      const r = Math.floor(k / cols),
        c = k % cols;
      for (const [nr, nc] of [
        [r - 1, c],
        [r + 1, c],
        [r, c - 1],
        [r, c + 1],
      ]) {
        if (nr < 0 || nc < 0 || nr >= rows || nc >= cols) continue;
        const n = nr * cols + nc;
        if (clean[n] && !label[n]) {
          label[n] = id;
          stack.push(n);
        }
      }
    }
    sizes.push(size);
  }
  const largest = Math.max(0, ...sizes);
  // A main course can dwarf each piece of a side. Cap the crumb cutoff by the visible plate area.
  const keep = sizes.map((s) => s >= Math.max(6, Math.min(0.12 * largest, 0.003 * cells)));
  const kept = [];
  for (let k = 0; k < label.length; k++) if (label[k] && keep[label[k]]) kept.push(k);
  return { kept, cols, cells, pieces: keep.filter(Boolean).length };
}

/** The farthest food along each ray from the centre, gaps filled and spikes smoothed away. */
function envelope(points, cx, cy) {
  const reach = new Float64Array(POINTS).fill(-1);
  for (const [x, y] of points) {
    const a = Math.atan2(y - cy, x - cx);
    const bin = Math.floor(((a + Math.PI) / (2 * Math.PI)) * POINTS) % POINTS;
    const d = Math.hypot(x - cx, y - cy) + STEP * 1.4;
    if (d > reach[bin]) reach[bin] = d;
  }
  const known = [...reach.keys()].filter((i) => reach[i] >= 0);
  if (known.length < 3) return null;
  for (let i = 0; i < POINTS; i++) {
    if (reach[i] >= 0) continue;
    let a = i,
      b = i;
    do a = (a - 1 + POINTS) % POINTS;
    while (reach[a] < 0);
    do b = (b + 1) % POINTS;
    while (reach[b] < 0);
    const da = (i - a + POINTS) % POINTS,
      db = (b - i + POINTS) % POINTS;
    reach[i] = (reach[a] * db + reach[b] * da) / (da + db);
  }
  const at = (xs, i) => xs[(i + POINTS) % POINTS];
  // A lone spike (one stray cell) goes; then a light blur. Corners keep most of their reach: the smooth
  // curve never cuts into the food by more than a cell.
  const spikeless = Array.from(reach, (_, i) => median([-1, 0, 1].map((k) => at(reach, i + k))));
  const blurred = spikeless.map((_, i) => (at(spikeless, i - 1) + 2 * spikeless[i] + at(spikeless, i + 1)) / 4);
  const r = blurred.map((v, i) => Math.max(v, spikeless[i] - STEP));
  const hull = [];
  for (let i = 0; i < POINTS; i++) {
    const a = -Math.PI + ((i + 0.5) * 2 * Math.PI) / POINTS;
    hull.push(cx + Math.cos(a) * r[i], cy + Math.sin(a) * r[i]);
  }
  return hull;
}

/**
 * The outline of the food in a frame, given the plate's rim or the detector's box (or both: the rim wins).
 * Returns { hull: [x0, y0, x1, y1, …] (POINTS points), center, box, cover, pieces }, or null when there is
 * no food to outline there (an empty plate, a patterned one, or a box that is all food or all table).
 */
export function foodOutline(frame, { rim = null, box = null } = {}) {
  const look = region(frame, rim, box) || (rim && box ? region(frame, null, box) : null);
  if (!look) return null;
  const { kept, cols, cells, pieces } = mask(frame, look);
  if (!cells || kept.length < 8) return null;
  const cover = kept.length / cells;
  if (cover < 0.012 || cover > 0.93) return null;
  const points = kept.map((k) => [(k % cols) * STEP + 1, Math.floor(k / cols) * STEP + 1]);
  let cx = 0,
    cy = 0;
  for (const [x, y] of points) {
    cx += x;
    cy += y;
  }
  cx /= points.length;
  cy /= points.length;
  const hull = envelope(points, cx, cy);
  if (!hull) return null;
  const xs = points.map((p) => p[0]),
    ys = points.map((p) => p[1]);
  const x0 = Math.min(...xs),
    y0 = Math.min(...ys);
  return {
    hull,
    center: [cx, cy],
    box: [x0, y0, Math.max(...xs) - x0, Math.max(...ys) - y0],
    cover: Math.round(cover * 100),
    pieces,
  };
}
