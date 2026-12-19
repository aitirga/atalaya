// All coordinates are in the segmentation mask's frame. The measurements contain no pixels.
const mix = (a, b, f) => a.map((v, i) => v + (b[i] - v) * f);
const distance = (a, b) => Math.hypot(a[0] - b[0], a[1] - b[1]);
const round = (x) => Math.round(x * 10) / 10;
const median = (xs) => xs.sort((a, b) => a - b)[Math.floor(xs.length / 2)];
const check = (v, msg) => {
  if (!v) throw new Error(msg);
};

// Solve a homography from four corners to a metric rectangle (TL, TR, BR, BL).
// The reflected person is NOT on the mirror plane. Rescale by shoulder-to-hip length in each view.
export function plane(corners, width, height) {
  if (!corners?.length) return (p) => p;
  const fail = "Revisa los bordes del espejo o desactiva el marco.";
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
export const labels = {
  shoulder: "Hombros",
  chest: "Pecho",
  waist: "Cintura",
  belly: "Abdomen",
  hip: "Cadera",
  arm: "Bíceps",
  thigh: "Muslo",
};
// Pose Landmarker world coordinates are model predictions, not a depth sensor.
// Use the midpoint distance, independent of shoulder rotation, as an initial
// estimate. Reuse the same reference for both views and subsequent sessions.
export function torsoEstimate({ world }) {
  const axis = ["x", "y", "z"].map((k) => (world[11][k] + world[12][k] - world[23][k] - world[24][k]) / 2);
  const cm = round(100 * Math.hypot(...axis));
  check(cm >= 25 && cm <= 85, "No se pudo estimar el torso. Repite la toma o indica su longitud en ajustes.");
  return cm;
}

export function scan({ w, h, pixels, points }, torsoCm, side = false, calibration = {}) {
  const at = (x, y) => (x >= 0 && y >= 0 && x < w && y < h ? pixels[Math.floor(y) * w + Math.floor(x)] : 0);
  const pt = (i) => [points[i].x * w, points[i].y * h];
  const visible = (i) => points[i].visibility > 0.52;
  // In profile the far joint may be a low-confidence guess behind the near one.
  const mid = (i) => {
    if (side && visible(i) !== visible(i + 1)) return pt(visible(i) ? i : i + 1);
    return mix(pt(i), pt(i + 1), 0.5);
  };
  const shoulder = mid(11),
    hip = mid(23);
  const axisLength = distance(shoulder, hip);
  check(torsoCm >= 25 && torsoCm <= 85, "Revisa la longitud del torso.");
  check(
    axisLength > 0.18 * h &&
      shoulder[1] > 0.025 * h &&
      hip[1] + 0.06 * axisLength < h &&
      shoulder[1] < hip[1] &&
      (visible(11) || visible(12)) &&
      (visible(23) || visible(24)) &&
      at(...shoulder) > 0.5 &&
      at(...hip) > 0.5,
    "Deja a la vista ambos extremos del torso, con margen bajo la cadera.",
  );
  // Measure separation and shoulder tilt in the torso's coordinate system, independent of phone roll.
  const dx = hip[0]-shoulder[0], dy = hip[1]-shoulder[1];
  const component = (i, u, v) => Math.abs((pt(i)[0]-pt(i+1)[0])*u + (pt(i)[1]-pt(i+1)[1])*v) / axisLength ** 2;
  const gap = (i) => component(i, dy, -dx);
  const level = component(11, dx, dy);
  const both = (i) => visible(i) && visible(i + 1);
  if (side && !calibration.turn) {
    // At least one pair must support the turn. Ignore a hidden joint only when
    // the other pair confirms it, or both estimated pairs are close together.
    const shoulders = gap(11), hips = gap(23);
    const trustShoulders = both(11) || !both(23);
    const trustHips = both(23) || !both(11);
    check(
      (!trustShoulders || shoulders < 0.4) &&
        (!trustHips || hips < 0.27) &&
        ((trustShoulders && shoulders < 0.31) || (trustHips && hips < 0.19)),
      "Gira también la cadera hasta superponer los dos costados.",
    );
  } else if (!side) {
    check(gap(11) > 0.46 && both(11), "Mira de frente y deja un hueco entre el brazo libre y la cintura.");
  }
  check(
    Math.abs(hip[0] - shoulder[0]) < axisLength * (calibration.upright ? .38 : .25) && (side || level < .18),
    "Ponte recto, sin inclinarte. Nivela la cámara a media altura.",
  );
  const project = plane(calibration.corners, calibration.width, calibration.height);
  if (calibration.corners?.length) {
    // A partial frame can look like a complete mirror. Do not silently let a
    // mismatched aspect ratio stretch every width in a near-frontal photo.
    const [a, b, c, d] = calibration.corners;
    const aspect = (distance(a, b) + distance(d, c)) / (distance(a, d) + distance(b, c));
    const stretch = (aspect * calibration.height) / calibration.width;
    check(
      stretch > 0.78 && stretch < 1.28,
      "El marco no coincide con las proporciones del espejo. Revisa las esquinas o usa «Sin marco».",
    );
  }
  const scale = torsoCm / distance(project(shoulder), project(hip));
  check(Number.isFinite(scale) && scale > 0, "Comprueba los bordes del espejo.");
  function section(center, axis, limit) {
    const len = Math.hypot(...axis),
      dx = axis[0] / len,
      dy = axis[1] / len;
    if (!len || at(...center) < 0.55) return null;
    const edge = (sign, threshold, shift) => {
      for (let d = 0; d < axisLength * 1.15; d++) {
        const x = center[0] + sign * d * dx - shift * dy,
          y = center[1] + sign * d * dy + shift * dx;
        if (x < 1 || y < 1 || x >= w - 1 || y >= h - 1) return null;
        if (at(x, y) < threshold) return [x, y];
      }
      return null;
    };
    const bands = [];
    for (const shift of [0, -axisLength * 0.016, axisLength * 0.016])
      for (const t of [0.4, 0.55, 0.7]) {
        const a = edge(-1, t, shift),
          b = edge(1, t, shift);
        if (a && b) bands.push({ a, b, cm: distance(project(a), project(b)) * scale });
      }
    if (bands.length < 6) return null;
    const cm = median(bands.map((s) => s.cm));
    if (cm < torsoCm * 0.08 || cm > torsoCm * limit || bands.filter((s) => Math.abs(s.cm / cm - 1) < 0.09).length < 6)
      return null;
    // Range of the central cuts when changing mask threshold and sample level.
    // This tests local stability only, never agreement with an actual tape.
    const spans = bands.map((b) => b.cm).sort((a, b) => a - b);
    const spread = spans.at(-2) - spans[1];
    return { ...bands.find((s) => s.cm === cm), cm: round(cm), spread: round(spread) };
  }
  // A reflection can swap left/right. Use the actual bend and wrist height,
  // not a hard-coded image side. Never fall back to the raised arm.
  const arms = [11, 12]
    .filter((j) => visible(j) && visible(j + 2))
    .map((j) => {
      const a = pt(j),
        elbow = pt(j + 2),
        wrist = visible(j + 4) ? pt(j + 4) : null;
      const raised = !!wrist && wrist[1] < elbow[1] - 0.07 * axisLength;
      const down = !!wrist && wrist[1] > elbow[1] + 0.12 * axisLength && elbow[1] > a[1] + 0.16 * axisLength;
      return { a, elbow, wrist, raised, down };
    });
  const held = arms.some((arm) => arm.raised);
  // Only an arm joined to an outer boundary affects a silhouette width.
  // A hand in front of the centre of the shirt can leave both edges intact.
  function overlaps(line) {
    const left = line.a[0],
      right = line.b[0],
      y = (line.a[1] + line.b[1]) / 2;
    const touches = (x, radius) => x >= left && x <= right && Math.min(x - left, right - x) < radius * axisLength;
    function segment(a, b) {
      const slope = (line.b[1] - line.a[1]) / (right - left || 1);
      const offset = (p) => p[1] - line.a[1] - (p[0] - left) * slope;
      const t = Math.max(0, Math.min(1, -offset(a) / (offset(b) - offset(a) || 0.001)));
      const [x, v] = mix(a, b, t);
      return Math.abs(offset([x, v])) < 0.055 * axisLength && touches(x, side ? 0.135 : 0.235);
    }
    return arms.some(
      ({ a, elbow, wrist, raised }) =>
        segment(a, elbow) ||
        (wrist &&
          (segment(elbow, wrist) ||
            (raised &&
              y >= wrist[1] - 0.34 * axisLength &&
              y <= wrist[1] + 0.06 * axisLength &&
              touches(wrist[0], 0.18)))),
    );
  }
  const blocked = [];
  const cross = calibration.upright ? [hip[1] - shoulder[1], shoulder[0] - hip[0]] : [1, 0];
  function torso(f, key) {
    const line = section(mix(shoulder, hip, f), cross, side ? 0.83 : 1.03);
    if (!line || !overlaps(line)) return line;
    if (key) blocked.push(key);
    return null;
  }
  const lines = Object.fromEntries(Object.entries(levels).map(([k, f]) => [k, torso(f, k)]));
  check(Object.values(lines).some(Boolean), side
    ? "Adelanta los brazos para despejar el perfil del torso."
    : "No hay contornos claros. Sube el móvil y separa un poco el brazo libre.");
  // A bent or foreshortened arm is not a comparable resting measurement.
  const candidates = arms
    .filter((arm) => arm.down)
    .map(({ a, elbow }) => section(mix(a, elbow, 0.65), [a[1] - elbow[1], elbow[0] - a[0]], 0.35))
    .filter(Boolean);
  lines.arm = candidates.sort((a, b) => a.spread - b.spread)[0] || null;
  // A separate field keeps the old deltoid silhouette and ellipse out of this series.
  // Never extrapolate a hidden joint or use a profile for the shoulder span.
  if (!side) {
    const a = pt(11), b = pt(12);
    const depth = Math.abs(points[11].z - points[12].z) * w;
    const square = !Number.isFinite(depth) || depth < 0.35 * Math.abs(a[0] - b[0]);
    const cm = distance(project(a), project(b)) * scale;
    lines.shoulder = level < 0.085 && square && [11, 12].every((i) => points[i].visibility >= 0.72 && at(...pt(i)) > 0.5)
      && cm > torsoCm * 0.46 && cm < torsoCm * 1.12 ? { a, b, cm: round(cm) } : null;
  }
  const bands = Array.from({ length: 25 }, (_, i) => torso(0.39 + (i * 0.65) / 24));
  const slices = bands.map((b) => b?.cm ?? null);
  const length = distance(project(mix(shoulder, hip, 0.39)), project(mix(shoulder, hip, 1.04))) * scale;
  check(
    length > torsoCm * 0.48 && length < torsoCm * 0.82,
    "La escala no es coherente. Revisa la postura y las esquinas del espejo.",
  );
  const covered = arms.some(({ elbow, wrist }) => [elbow, wrist].some((p) => p &&
    p[1] > shoulder[1] + 0.28 * axisLength && p[1] < hip[1] &&
    Math.abs(p[0] - shoulder[0]) < 0.24 * axisLength));
  return { lines, slices, bands, length, w, h, held, blocked, covered };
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
    if (k === "shoulder") {
      result.shoulderSpan = line.cm;
      continue;
    }
    result[k + "Width"] = line.cm;
    // A mirror selfie cannot establish the same relaxed arm in both views.
    if (k === "arm" && (front.held || side?.held)) continue;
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
