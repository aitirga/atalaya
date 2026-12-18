// All coordinates are in the segmentation mask's frame. No camera data or pixels are persisted.
const mix = (a, b, f) => a.map((v, i) => v + (b[i] - v) * f);
const distance = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const round = (x) => Math.round(x * 10) / 10;
const median = (xs) => xs.sort((a, b) => a - b)[Math.floor(xs.length / 2)];
const check = (v, msg) => {
  if (!v) throw new Error(msg);
};

// Solve a homography from four corners to a metric rectangle (TL, TR, BR, BL).
// The reflected person is NOT on the mirror plane. Rescale by known stature in each view.
export function plane(corners, width, height) {
  if (!corners?.length) return (p) => p;
  const fail = "Marca las cuatro esquinas del espejo en orden, empezando arriba a la izquierda.";
  check(corners.length === 4 && width && height, fail);
  const a = [];
  corners.forEach(([x, y], i) => {
    const u = [0, width, width, 0][i],
      v = [0, 0, height, height][i];
    const [x2, y2] = corners[(i + 1) % 4],
      [x3, y3] = corners[(i + 2) % 4];
    check((x2 - x) * (y3 - y) - (y2 - y) * (x3 - x) > 1, fail);
    a.push([x, y, 1, 0, 0, 0, -u * x, -u * y, u], [0, 0, 0, x, y, 1, -v * x, -v * y, v]);
  });
  for (let k = 0; k < 8; k++) {
    let best = k;
    for (let i = k + 1; i < 8; i++) if (Math.abs(a[i][k]) > Math.abs(a[best][k])) best = i;
    [a[k], a[best]] = [a[best], a[k]];
    check(Math.abs(a[k][k]) > 1e-8, fail);
    a[k] = a[k].map((v) => v / a[k][k]);
    for (let i = 0; i < 8; i++) if (i !== k) a[i] = a[i].map((v, j) => v - a[i][k] * a[k][j]);
  }
  const [b, c, d, e, f, g, h, j] = a.map((row) => row[8]);
  return ([x, y]) => [(b * x + c * y + d) / (h * x + j * y + 1), (e * x + f * y + g) / (h * x + j * y + 1)];
}

export function sceneOf(fp, records) {
  const best = [1, 2]
    .map((scene) => ({
      scene,
      score: Math.min(
        Infinity,
        ...records
          .filter((r) => r.scene === scene && r.fingerprint)
          .slice(-5)
          .map((r) => fp.reduce((s, v, i) => s + Math.abs(v - r.fingerprint[i]), 0) / fp.length),
      ),
    }))
    .sort((a, b) => a.score - b.score);
  return best[0].score < 18 && best[1].score - best[0].score > 5 ? best[0].scene : null;
}

export const levels = { chest: 0.39, waist: 0.6, belly: 0.78, hip: 1.04 };
export const labels = { chest: "Pecho", waist: "Cintura", belly: "Abdomen", hip: "Cadera", arm: "Brazo", thigh: "Muslo" };
export function scan({ w, h, pixels, points }, height, side = false, calibration = {}) {
  const at = (x, y) => (x >= 0 && y >= 0 && x < w && y < h ? pixels[Math.floor(y) * w + Math.floor(x)] : 0);
  const pt = (i) => [points[i].x * w, points[i].y * h];
  const mid = (i) => mix(pt(i), pt(i + 1), 0.5);
  const shoulder = mid(11),
    hip = mid(23);
  const visible = (i) => points[i].visibility > 0.52;
  const topBottom = [];
  for (let y = 0; y < h; y++) {
    let n = 0;
    for (let x = 0; x < w; x += 2) if (at(x, y) > 0.55) n++;
    if (n > Math.max(3, 0.006 * h)) topBottom.push(y);
  }
  const top = topBottom[0],
    bottom = topBottom.at(-1),
    span = bottom - top;
  check(height >= 100 && height <= 240, "Guarda tu altura en ajustes para calibrar la escala.");
  check(
    top > h * 0.006 &&
      bottom < h * 0.994 &&
      span > h * 0.5 &&
      visible(0) &&
      (visible(27) || visible(28)) &&
      shoulder[1] < hip[1] &&
      hip[1] < mid(27)[1],
    "Aléjate del borde. Deben verse cabeza y pies y ocupar más de media foto.",
  );
  const baseline = distance(pt(11), pt(12)) / span;
  check(
    side ? baseline < 0.12 : baseline > 0.14 && visible(11) && visible(12),
    side
      ? "En el perfil, gira 90° y extiende los brazos al frente."
      : "En la primera foto, mira de frente y separa los brazos.",
  );
  check(
    Math.abs(hip[0] - shoulder[0]) < span * 0.08 && Math.abs(pt(11)[1] - pt(12)[1]) < span * 0.055,
    "Ponte recto, sin inclinarte. Nivela la cámara a media altura.",
  );
  const project = plane(calibration.corners, calibration.width, calibration.height);
  const scale = height / distance(project([shoulder[0], top]), project([hip[0], bottom]));
  function section(center, axis, limit) {
    const len = Math.hypot(...axis),
      dx = axis[0] / len,
      dy = axis[1] / len;
    if (!len || at(...center) < 0.55) return null;
    const edge = (sign, threshold, shift) => {
      for (let d = 0; d < span * 0.36; d++) {
        const x = center[0] + sign * d * dx - shift * dy,
          y = center[1] + sign * d * dy + shift * dx;
        if (x < 1 || y < 1 || x >= w - 1 || y >= h - 1) return null;
        if (at(x, y) < threshold) return [x, y];
      }
      return null;
    };
    const bands = [];
    for (const shift of [0, -span * 0.005, span * 0.005])
      for (const t of [0.4, 0.55, 0.7]) {
        const a = edge(-1, t, shift),
          b = edge(1, t, shift);
        if (a && b) bands.push({ a, b, cm: distance(project(a), project(b)) * scale });
      }
    if (bands.length < 6) return null;
    const cm = median(bands.map((s) => s.cm));
    if (cm < height * 0.027 || cm > height * limit || bands.filter((s) => Math.abs(s.cm / cm - 1) < 0.09).length < 6)
      return null;
    // Range of the central cuts when changing mask threshold and sample level.
    // This tests local stability only, never agreement with an actual tape.
    const spans = bands.map((b) => b.cm).sort((a, b) => a - b);
    const spread = spans.at(-2) - spans[1];
    return { ...bands.find((s) => s.cm === cm), cm: round(cm), spread: round(spread) };
  }
  const torso = (f) => section(mix(shoulder, hip, f), [1, 0], side ? 0.25 : 0.31);
  const lines = Object.fromEntries(Object.entries(levels).map(([k, f]) => [k, torso(f)]));
  // Isolate limbs by following a normal to the bone. Reject merged silhouettes.
  for (const [name, i, f, max] of [
    ["arm", 11, 0.82, 0.105],
    ["thigh", 23, 0.64, 0.165],
  ]) {
    const candidates = [i, i + 1]
      .filter((j) => visible(j) && visible(j + 2))
      .map((j) => {
        const a = pt(j),
          b = pt(j + 2);
        return section(mix(a, b, f), [a[1] - b[1], b[0] - a[0]], max);
      })
      .filter(Boolean);
    lines[name] = candidates.sort((a, b) => a.cm - b.cm)[0] || null;
  }
  check(lines.waist && lines.belly, "La cintura queda oculta. Separa los brazos y usa ropa ajustada.");
  const bands = Array.from({ length: 25 }, (_, i) => torso(0.39 + (i * 0.65) / 24));
  const slices = bands.map((b) => b?.cm ?? null);
  const length = distance(project(mix(shoulder, hip, 0.39)), project(mix(shoulder, hip, 1.04))) * scale;
  check(
    Number.isFinite(scale) && scale > 0 && length > height * 0.06 && length < height * 0.36,
    "La escala no es coherente. Revisa la postura y las esquinas del espejo.",
  );
  return { lines, slices, bands, length, w, h, top, bottom };
}

export function ellipse(width, depth) {
  const a = width / 2,
    b = depth / 2,
    q = ((a - b) / (a + b)) ** 2;
  return Math.PI * (a + b) * (1 + (3 * q) / (10 + Math.sqrt(4 - 3 * q)));
}

export function measure(front, side) {
  const result = {};
  if (side)
    check(
      Math.abs(front.length / side.length - 1) < 0.18,
      "Las posturas difieren demasiado. Repite el perfil a la misma altura.",
    );
  for (const [k, line] of Object.entries(front.lines)) {
    if (!line) continue;
    result[k + "Width"] = line.cm;
    const depth = side?.lines[k]?.cm;
    if (depth) result[k] = round(ellipse(line.cm, depth));
  }
  // Trapezoidal integral from chest to hip, litres. No extrapolation across gaps.
  if (
    side &&
    front.slices.length === 25 &&
    side.slices.length === 25 &&
    front.slices.every(Boolean) &&
    side.slices.every(Boolean)
  ) {
    const areas = front.slices.map((width, i) => (Math.PI * width * side.slices[i]) / 4);
    const step = (front.length + side.length) / 2 / (areas.length - 1);
    result.volume = round(areas.slice(1).reduce((sum, a, i) => sum + ((areas[i] + a) * step) / 2, 0) / 1000);
  }
  return result;
}
