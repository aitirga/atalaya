import { infoFor } from "./photo-info.js";
// A round plate projects to an ellipse. Work at low resolution, in coordinates
// centred on the frame. The fitted rim is only a scale check, never a depth map.
const rays = Array.from({ length: 96 }, (_, i) => {
  const angle = (2 * Math.PI * i) / 96;
  return [Math.cos(angle), Math.sin(angle)];
});

function edges({ data, width: w, height: h }, scale) {
  function offset(x, y) {
    return (Math.floor(h / 2 + y) * w + Math.floor(w / 2 + x)) * 4;
  }
  return rays.map(([u, v]) => {
    const end = Math.min((w / 2 - 3) / Math.abs(u), (h / 2 - 3) / Math.abs(v));
    const peaks = [];
    for (let d = Math.ceil(scale * 0.06); d < end; d++) {
      const i = offset((d - 1.6) * u, (d - 1.6) * v);
      const j = offset((d + 1.6) * u, (d + 1.6) * v);
      const r = data[i] - data[j],
        g = data[i + 1] - data[j + 1],
        b = data[i + 2] - data[j + 2];
      const strength = Math.sqrt((r * r + g * g + b * b) / 3);
      if (strength < 24) continue;
      const last = peaks.at(-1);
      const peak = { d, x: (u * d) / scale, y: (v * d) / scale, strength, light: Math.sign(r + g + b) };
      if (!last || d - last.d >= 6) peaks.push(peak);
      else if (strength > last.strength) peaks[peaks.length - 1] = peak;
    }
    // Keep several candidates to tolerate food, patterns and a shadow at the rim.
    return peaks.sort((a, b) => b.strength * (1 + b.d / scale) - a.strength * (1 + a.d / scale)).slice(0, 5);
  });
}

// Least squares fit to Ax² + 2Bxy + Cy² + 2Dx + 2Ey = 1. The camera guide
// asks the user to keep the optical centre inside the plate.
function conic(points) {
  const m = Array.from({ length: 5 }, () => new Float64Array(6));
  for (const { x, y } of points) {
    const v = [x * x, 2 * x * y, y * y, 2 * x, 2 * y, 1];
    for (let i = 0; i < 5; i++) for (let j = 0; j < 6; j++) m[i][j] += v[i] * v[j];
  }
  for (let i = 0; i < 5; i++) {
    for (let k = i + 1; k < 5; k++) if (Math.abs(m[k][i]) > Math.abs(m[i][i])) [m[k], m[i]] = [m[i], m[k]];
    const denom = m[i][i];
    if (Math.abs(denom) < 1e-8) return null;
    for (let j = i; j < 6; j++) m[i][j] /= denom;
    for (let k = 0; k < 5; k++)
      if (i !== k) {
        const factor = m[k][i];
        for (let j = i; j < 6; j++) m[k][j] -= factor * m[i][j];
      }
  }
  return m.map((row) => row[5]);
}

function ellipse([a, b, c, d, e], w, h, s) {
  const det = a * c - b * b;
  if (det <= 0 || a <= 0 || c <= 0) return null;
  const x = (b * e - c * d) / det,
    y = (b * d - a * e) / det;
  const k = 1 - d * x - e * y;
  const radius = Math.hypot(a - c, 2 * b);
  const major = Math.sqrt((2 * k) / (a + c - radius)),
    minor = Math.sqrt((2 * k) / (a + c + radius));
  if (major < 0.45 || minor < 0.1 || major > 3 || Math.hypot(x, y) > 0.43) return null;
  const angle = 0.5 * Math.atan2(-2 * b, c - a);
  const dx = Math.sqrt((k * c) / det),
    dy = Math.sqrt((k * a) / det);
  if ((Math.abs(x) + dx) * s > w / 2 - 2 || (Math.abs(y) + dy) * s > h / 2 - 2) return null;
  return { x: w / 2 + s * x, y: h / 2 + s * y, rx: major * s, ry: minor * s, angle: (angle * 180) / Math.PI };
}

function support(model, peaks, s) {
  const [a, b, c, d, e] = model;
  const points = [],
    sectors = [0, 0, 0, 0];
  let contrast = 0,
    polarity = 0;
  for (let i = 0; i < rays.length; i++) {
    const [u, v] = rays[i];
    const qa = a * u * u + 2 * b * u * v + c * v * v,
      qb = d * u + e * v;
    const distance = (s * (Math.sqrt(qb * qb + qa) - qb)) / qa;
    const p = peaks[i].find((p) => Math.abs(p.d - distance) <= 2.4);
    if (!p) continue;
    sectors[Math.floor(i / 24)]++;
    contrast += Math.min(p.strength / 85, 1);
    polarity += p.light;
    points.push(p);
  }
  return { points, min: Math.min(...sectors), polarity: Math.abs(polarity), contrast };
}

// Deterministic robust sampling. A straight edge, a clipped rim or fragments
// visible on just one side should never be enough to accept a scale.
export function fitRim(frame) {
  const { width: w, height: h } = frame;
  const s = Math.min(w, h) / 2;
  if (s < 52) return null;
  const peaks = edges(frame, s);
  if (peaks.filter((p) => p.length).length < 66) return null;
  let seed = 127;
  const random = () => (seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0) / 4294967296;
  let best = null,
    score = 0;
  function candidate(points, refine) {
    if (points.length < 5) return;
    const model = conic(points);
    if (!model) return;
    const rim = ellipse(model, w, h, s);
    if (!rim || rim.ry / rim.rx < 0.13) return;
    const match = support(model, peaks, s);
    const count = match.points.length;
    if (count < 50) return;
    if (refine && count > score * 0.58) candidate(match.points, false);
    if (count < 66 || match.min < 10 || match.polarity < count * 0.47) return;
    const quality = count + match.contrast * 0.25 + match.polarity * 0.18 + (rim.rx / s) * 4;
    if (quality > score) {
      score = quality;
      best = { ...rim, w, h, support: Math.round((100 * count) / rays.length) };
    }
  }
  for (let k = 0; k < 400; k++) {
    const start = random() * 96,
      points = [];
    for (let n = 0; n < 5; n++) {
      const group = peaks[Math.floor(start + n * 19.2 + random() * 5) % 96];
      if (!group.length) break;
      const p =
        k % 4 === 0
          ? group.reduce((a, b) => (a.d > b.d ? a : b))
          : k % 4 === 1
            ? group[0]
            : group[Math.floor(random() ** 2 * group.length)];
      points.push(p);
    }
    candidate(points, true);
  }
  return best;
}

export function inspectPlate(canvas) {
  const small = document.createElement("canvas");
  const scale = Math.min(1, 320 / Math.max(canvas.width, canvas.height));
  small.width = Math.round(canvas.width * scale);
  small.height = Math.round(canvas.height * scale);
  const ctx = small.getContext("2d");
  ctx.drawImage(canvas, 0, 0, small.width, small.height);
  const frame = ctx.getImageData(0, 0, small.width, small.height);
  const rim = fitRim(frame);
  if (rim && rim.ry / rim.rx >= 0.82) rim.contrast = contrast(frame, rim);
  return rim;
}

// Solid-colour plates only. The annulus supplies a robust reference colour.
// Return a visible contrast fraction, NOT a segmentation: rice, shadows, sauces
// and printed plates can all hide or mimic food.
export function contrast(frame, rim, region = null) {
  const { data, width: w } = frame;
  const r = (rim.angle * Math.PI) / 180,
    cos = Math.cos(r),
    sin = Math.sin(r);
  const at = (u, v) => {
    const x = Math.floor(rim.x + cos * rim.rx * u - sin * rim.ry * v);
    const y = Math.floor(rim.y + sin * rim.rx * u + cos * rim.ry * v);
    return 4 * (y * w + x);
  };
  const border = [];
  for (const [u, v] of rays) for (const t of [0.79, 0.83, 0.87]) border.push(at(u * t, v * t));
  const median = (xs) => xs.sort((a, b) => a - b)[Math.floor(xs.length / 2)];
  const rgb = [0, 1, 2].map((k) => median(border.map((i) => data[i + k])));
  const diff = (i) => Math.max(...rgb.map((v, k) => Math.abs(data[i + k] - v)));
  const noise = median(border.map(diff));
  if (noise > 15 || border.filter((i) => diff(i) > 36).length > border.length * 0.18) return null;
  const xs = [],
    ys = [];
  let ink = 0,
    total = 0;
  for (let i = -64; i <= 64; i++)
    for (let j = -64; j <= 64; j++) {
      const d = i * i + j * j;
      if (d > 4096) continue;
      total++;
      if (d >= 3300) continue;
      const pixel = at(i / 64, j / 64);
      if (diff(pixel) <= Math.max(32, noise * 4)) continue;
      ink++;
      if (region) {
        xs.push((pixel / 4) % w);
        ys.push(Math.floor(pixel / 4 / w));
      }
    }
  const fraction = ink / total;
  if (fraction <= 0.03 || fraction >= 0.76) return null;
  if (region) {
    // Drop isolated specks when outlining the contrasting area in the preview.
    const trim = Math.floor(ink * 0.015);
    xs.sort((a, b) => a - b);
    ys.sort((a, b) => a - b);
    region.box = [xs[trim], ys[trim], xs[ink - 1 - trim] - xs[trim], ys[ink - 1 - trim] - ys[trim]];
  }
  return Math.round(fraction * 100);
}

export function mealPhoto(canvas) {
  const rim = inspectPlate(canvas);
  const src = canvas.toDataURL("image/jpeg", 0.91);
  if (!src.startsWith("data:image/jpeg;base64,")) throw new Error("No se pudo preparar la foto. Prueba otra vez.");
  return { src, rim, info: infoFor(canvas) };
}

export function photoRequest(photos, text, diameter, archive = false) {
  return {
    ...(photos[1] && photos[0].extra ? { extra: photos[0].extra } : {}),
    photos: photos.map((p) => p.src.split(",")[1]),
    ...(archive ? { photoInfo: photos.map((p) => p.info) } : {}),
    text: text.trim(),
    diameter,
    rims: photos.map(({ rim: r }) =>
      r
        ? {
            x: Math.round((100 * r.x) / r.w),
            y: Math.round((100 * r.y) / r.h),
            width: Math.round((200 * r.rx) / r.w),
            ratio: Math.round((100 * r.ry) / r.rx),
            angle: Math.round(r.angle),
            support: r.support,
            contrast: r.contrast ?? null,
          }
        : null,
    ),
  };
}
