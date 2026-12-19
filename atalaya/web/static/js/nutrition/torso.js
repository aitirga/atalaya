import { levels } from "./geometry.js";

export const bands = Object.entries(levels);
export const palette = ["#ff9769", "#89cfff", "#bafa7b", "#c5a0ff"];

function words(encoded, max, signed) {
  if (typeof encoded !== "string" || encoded.length > (max * 8) / 3) return null;
  let str;
  try {
    str = atob(encoded);
  } catch {
    return null;
  }
  if (!str.length || str.length % 6) return null;
  const data = signed ? new Int16Array(str.length / 2) : new Uint16Array(str.length / 2);
  for (let i = 0; i < data.length; i++) data[i] = str.charCodeAt(2 * i) | (str.charCodeAt(2 * i + 1) << 8);
  return data;
}

export function parseTorso(value) {
  if (!value) return null;
  const xyz = words(value.xyz, 36000, true),
    tri = words(value.tri, 72000, false);
  if (!xyz || !tri || tri.some((n) => n >= xyz.length / 3)) return null;
  for (let i = 0; i < xyz.length; i += 3) {
    if (Math.abs(xyz[i]) > 790 || xyz[i + 1] < 0 || xyz[i + 1] > 1250 || Math.abs(xyz[i + 2]) > 650) return null;
  }
  return { xyz, tri, contours: bands.map(([, level]) => trunk(xyz, tri, level * 1000)) };
}

// Connected triangles at a given height form separate loops for the trunk
// and arms. Follow the component nearest the centre line before rotating it.
function trunk(xyz, tri, level) {
  const adjacent = new Map(),
    selected = new Set();
  let start,
    closest = Infinity;
  for (let i = 0; i < tri.length; i += 3) {
    const a = tri[i],
      b = tri[i + 1],
      c = tri[i + 2];
    const y = xyz[3 * a + 1],
      v = xyz[3 * b + 1],
      w = xyz[3 * c + 1];
    if (level < Math.min(y, v, w) || level >= Math.max(y, v, w)) continue;
    for (const n of [a, b, c]) {
      if (!adjacent.has(n)) adjacent.set(n, []);
      adjacent.get(n).push(i);
      if (Math.abs(xyz[3 * n]) < closest) {
        closest = Math.abs(xyz[3 * n]);
        start = i;
      }
    }
  }
  if (start == null) return selected;
  const stack = [start];
  while (stack.length) {
    const i = stack.pop();
    if (selected.has(i / 3)) continue;
    selected.add(i / 3);
    for (let k = i; k < i + 3; k++) {
      const n = tri[k];
      if (adjacent.has(n)) {
        stack.push(...adjacent.get(n));
        adjacent.delete(n);
      }
    }
  }
  return selected;
}

// Coordinates in thousandths of the shoulder-to-hip span. Keep the rendering separate
// from the silhouette-derived dimensions, and only mark the anatomical levels.
export function drawTorso(ctx, { xyz, tri, contours }, angle, active) {
  const c = Math.cos(angle),
    s = Math.sin(angle),
    pts = new Float32Array(xyz.length);
  for (let i = 0; i < xyz.length; i += 3) {
    pts[i] = 320 + 0.3 * (c * xyz[i] + s * xyz[i + 2]);
    pts[i + 1] = 20 + 0.3 * xyz[i + 1];
    pts[i + 2] = 0.3 * (c * xyz[i + 2] - s * xyz[i]);
  }
  const order = new Uint16Array(tri.length / 3),
    depths = new Float32Array(order.length);
  for (let i = 0; i < order.length; i++) {
    order[i] = i;
    depths[i] = pts[3 * tri[3 * i] + 2] + pts[3 * tri[3 * i + 1] + 2] + pts[3 * tri[3 * i + 2] + 2];
  }
  order.sort((a, b) => depths[b] - depths[a]);
  const shades = Array.from({ length: 65 }, (_, i) => "hsl(" + (192 - 0.26 * i) + " 47% " + (10 + i * 0.78) + "%)");
  ctx.lineWidth = 0.68;
  ctx.lineJoin = "round";
  const cuts = bands.map(([, level]) => 20 + 300 * level);
  ctx.lineCap = "round";
  for (const id of order) {
    const a = 3 * tri[3 * id],
      b = 3 * tri[3 * id + 1],
      d = 3 * tri[3 * id + 2];
    const x = pts[a],
      y = pts[a + 1],
      z = pts[a + 2];
    const u = pts[b] - x,
      v = pts[b + 1] - y,
      f = pts[b + 2] - z;
    const l = pts[d] - x,
      m = pts[d + 1] - y,
      n = pts[d + 2] - z;
    const nx = v * n - f * m,
      ny = f * l - u * n,
      nz = u * m - v * l;
    const light = Math.abs((nx * 0.37 + ny * 0.36 + nz * 0.8) / (Math.sqrt(nx * nx + ny * ny + nz * nz) || 1));
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x + u, y + v);
    ctx.lineTo(x + l, y + m);
    ctx.closePath();
    ctx.fillStyle = shades[Math.floor(64 * light)];
    ctx.fill();
    ctx.strokeStyle = "#102b2d8a";
    ctx.stroke();
    // Intersect each triangle with the anatomical planes. The next nearer
    // triangles then occlude hidden pieces of the contour as the torso rotates.
    const lo = y + Math.min(0, v, m),
      hi = y + Math.max(0, v, m);
    for (let i = 0; i < cuts.length; i++) {
      const cut = cuts[i];
      if ((active !== -1 && active !== i) || cut < lo || cut >= hi || !contours[i].has(id)) continue;
      const t = cut - y;
      const crossAB = t < 0 !== t < v,
        crossAC = t < 0 !== t < m;
      const bc = () => x + u + ((t - v) * (l - u)) / (m - v);
      const start = crossAB ? x + (t * u) / v : bc();
      const end = crossAC ? x + (t * l) / m : bc();
      ctx.beginPath();
      ctx.moveTo(start, cut);
      ctx.lineTo(end, cut);
      ctx.strokeStyle = palette[i];
      ctx.lineWidth = active === i ? 5 : 3;
      ctx.stroke();
      ctx.lineWidth = 0.68;
    }
  }
}
