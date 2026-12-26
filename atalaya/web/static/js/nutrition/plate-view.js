import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { buildPlate, projection, renderPlate } from "./plate-3d.js";
import { Composition, percent, setShare } from "./plate-composition.js";
import { bits } from "./precision.js";
import { Surface } from "./surfaces.js";

const colors = [
  "#ff9769",
  "#89cfff",
  "#bafa7b",
  "#d0a6ff",
  "#ffcb59",
  "#57e7d0",
  "#ff7fb6",
  "#9fa8ff",
  "#e8f27a",
  "#ffb08a",
];
const format = (n) => n.toLocaleString("es-ES", { maximumFractionDigits: 1 });
const still = () => globalThis.matchMedia?.("(prefers-reduced-motion: reduce)").matches;

// A centroid can be outside an irregular mask. Use its deepest interior pixel instead.
export function regionGeometry(mask) {
  const at = bits(mask);
  if (!at) return null;
  const d = new Uint16Array(258 * 258);
  let left = 256,
    top = 256,
    right = 0,
    bottom = 0;
  for (let y = 0; y < 256; y++)
    for (let x = 0; x < 256; x++) {
      if (!at(x / 256, y / 256)) continue;
      const i = (y + 1) * 258 + x + 1;
      d[i] = 1 + Math.min(d[i - 1], d[i - 258]);
      left = Math.min(x, left);
      right = Math.max(x + 1, right);
      top = Math.min(y, top);
      bottom = Math.max(y + 1, bottom);
    }
  if (!right) return null;
  let best = -1,
    center;
  for (let y = 255; y >= 0; y--)
    for (let x = 255; x >= 0; x--) {
      const i = (y + 1) * 258 + x + 1;
      if (!d[i]) continue;
      d[i] = Math.min(d[i], d[i + 1] + 1, d[i + 258] + 1);
      const score = d[i] - 0.001 * Math.hypot(x - (left + right) / 2, y - (top + bottom) / 2);
      if (score > best) {
        best = score;
        center = [(x + 0.5) / 256, (y + 0.5) / 256];
      }
    }
  const distance = (x, y) => d[(Math.floor(y * 256) + 1) * 258 + Math.floor(x * 256) + 1];
  return { at, distance, center, left: left / 256, right: right / 256, top: top / 256, bottom: bottom / 256 };
}

// A food nobody could outline: its share of the plate is known, its shape is not.
const shapeless = (point) => ({ at: () => 0, distance: () => 0, center: point || null, left: 0, right: 0, top: 0, bottom: 0 });

export function previewOf(result, src, diameter) {
  const regions = [];
  for (const [i, part] of result.draft.parts.entries()) {
    const zone = result.zones?.[i];
    const geometry = regionGeometry(result.masks?.[i]) || (zone?.estimated ? shapeless(zone.point) : null);
    if (!geometry) continue;
    regions.push({
      ...geometry,
      item: i,
      name: part.name,
      ...result.zones?.[i],
      group: result.groups?.[i] || null,
      color: colors[regions.length % colors.length],
    });
  }
  if (!regions.length && !result.relief) return null;
  // Older results have no share: derive it from the areas, which share one plate.
  const area = regions.reduce((a, r) => a + (r.area || 0), 0);
  if (regions.length && regions.every((r) => r.share == null) && regions.every((r) => r.area > 0))
    for (const r of regions) r.share = r.area / area;
  return {
    src,
    diameter,
    regions,
    // The camera's rim when it was confirmed, else the round plate the PC found.
    rim: result.rim || result.plate?.rim,
    plate: result.plate || null,
    aspect: result.aspect,
    grid: result.relief,
    depthModel: result.depthModel,
    pc: result.pc || null,
  };
}

/** Where to put each label: near its point, without overlapping the others, inside the photo.
 * Positions and sizes are in pixels of a `width` × `height` box. */
export function placeLabels(points, sizes, width, height, gap = 4) {
  const placed = [];
  const order = points.map((p, i) => i).sort((a, b) => points[a][1] - points[b][1] || points[a][0] - points[b][0]);
  const at = [];
  for (const i of order) {
    const [w, h] = sizes[i];
    const clampX = (x) => Math.max(w / 2 + gap, Math.min(width - w / 2 - gap, x));
    const clampY = (y) => Math.max(h / 2 + gap, Math.min(height - h / 2 - gap, y));
    const [px, py] = points[i];
    const free = (x, y) =>
      placed.every((q) => Math.abs(q.x - x) >= (q.w + w) / 2 + gap || Math.abs(q.y - y) >= (q.h + h) / 2 + gap);
    let best = null;
    // Try the point itself, then rings of growing offsets, preferring small moves.
    for (let ring = 0; ring <= 8 && !best; ring++) {
      const step = ring * (h + gap) * 0.75;
      const options = ring
        ? [
            [0, -step],
            [0, step],
            [-step * 1.6, 0],
            [step * 1.6, 0],
            [-step, -step],
            [step, -step],
            [-step, step],
            [step, step],
          ]
        : [[0, 0]];
      for (const [ox, oy] of options) {
        const x = clampX(px + ox),
          y = clampY(py + oy);
        if (free(x, y)) {
          best = { x, y };
          break;
        }
      }
    }
    best ||= { x: clampX(px), y: clampY(py) };
    placed.push({ ...best, w, h });
    at[i] = { x: best.x, y: best.y, moved: Math.hypot(best.x - px, best.y - py) > h * 0.9 };
  }
  return at;
}

function layer(region) {
  const mask = document.createElement("canvas");
  mask.width = mask.height = 256;
  const g = mask.getContext("2d"),
    rgba = g.createImageData(256, 256);
  const c = parseInt(region.color.slice(1), 16);
  for (let i = 0; i < 65536; i++) {
    const x = (i % 256) / 256,
      y = (i >> 8) / 256;
    if (region.at(x, y)) rgba.data.set([c >> 16, (c >> 8) & 255, c & 255, 255], 4 * i);
  }
  g.putImageData(rgba, 0, 0);
  return mask;
}

function coveredArea(regions) {
  if (!regions.every((r) => r.area > 0)) return 0;
  const total = regions.reduce((a, r) => a + r.area, 0);
  return total <= 1 ? total : 0;
}

/** How much of the plate the food on it covers, from the foods that lie on it. */
function plateCover(regions) {
  const on = regions.filter((r) => r.area > 0);
  const total = on.reduce((a, r) => a + r.area, 0);
  return on.length && total <= 1 ? total : 0;
}

// Everything that does not change while the photo is shown: masks at the photo's size and their rims.
function stage(aspect, layers) {
  const w = Math.round(896 * Math.min(1, aspect));
  const h = Math.round(896 * Math.min(1, 1 / aspect));
  const make = () => {
    const c = document.createElement("canvas");
    c.width = w;
    c.height = h;
    return c;
  };
  const o = Math.max(1.5, Math.max(w, h) / 330);
  const steps = [0, 45, 90, 135, 180, 225, 270, 315].map((a) => [
    o * Math.cos((a * Math.PI) / 180),
    o * Math.sin((a * Math.PI) / 180),
  ]);
  const parts = layers.map((mask) => {
    const cut = make();
    cut.getContext("2d").drawImage(mask, 0, 0, w, h);
    const edge = make(),
      e = edge.getContext("2d");
    for (const [x, y] of steps) e.drawImage(cut, x, y);
    e.globalCompositeOperation = "destination-out";
    e.drawImage(cut, 0, 0);
    return { cut, edge };
  });
  return { w, h, o, parts, shade: make() };
}

// The plate's ellipse, or the visible part of its outline: segments along the photo's border are the crop.
function tracePlate(ctx, preview, w, h) {
  const { rim, plate } = preview;
  if (rim?.width > 0) {
    const a = rim.width * w * 0.005;
    ctx.beginPath();
    ctx.ellipse((rim.x * w) / 100, (rim.y * h) / 100, a, (a * rim.ratio) / 100, (rim.angle * Math.PI) / 180, 0, 2 * Math.PI);
    return true;
  }
  const points = plate?.outline;
  if (!points?.length) return false;
  const border = ([x, y]) => x < 0.006 || x > 0.994 || y < 0.006 || y > 0.994;
  ctx.beginPath();
  for (const [i, p] of points.entries()) {
    const q = points[(i + 1) % points.length];
    if (border(p) && border(q)) continue;
    ctx.moveTo(p[0] * w, p[1] * h);
    ctx.lineTo(q[0] * w, q[1] * h);
  }
  return true;
}

const clamp = (x) => Math.max(0, Math.min(1, x));
/** Visibility of each region `elapsed` ms after the photo appears: one after another, from the largest share. */
export function revealOf(regions, elapsed) {
  const order = regions.map((r, i) => i).sort((a, b) => (regions[b].share || 0) - (regions[a].share || 0));
  const alphas = [];
  for (const [rank, i] of order.entries()) alphas[i] = clamp((elapsed - 260 - rank * 120) / 420);
  return { intro: clamp(elapsed / 380), alphas };
}

function paint(canvas, image, scene, preview, { selected, mode, overlay, intro, alphas }) {
  const { w, h, o, parts } = scene;
  if (canvas.width !== w) canvas.width = w;
  if (canvas.height !== h) canvas.height = h;
  const ctx = canvas.getContext("2d");
  ctx.globalAlpha = 1;
  ctx.drawImage(image, 0, 0, w, h);
  const focus = selected >= 0;
  if (mode === "photo" || (overlay === "clean" && !focus)) return;
  const shown = (i) => !focus || i === selected;
  // Spotlight: the photo dims except where there is food.
  const shade = scene.shade.getContext("2d");
  shade.globalCompositeOperation = "source-over";
  shade.globalAlpha = 1;
  shade.clearRect(0, 0, w, h);
  shade.fillStyle = "#03080d";
  shade.fillRect(0, 0, w, h);
  shade.globalCompositeOperation = "destination-out";
  for (const [i, part] of parts.entries())
    if (shown(i)) {
      shade.globalAlpha = alphas[i];
      shade.drawImage(part.cut, 0, 0);
    }
  ctx.globalAlpha = intro * (focus ? 0.66 : overlay === "areas" ? 0.5 : 0.38);
  ctx.drawImage(scene.shade, 0, 0);
  if (!focus && tracePlate(ctx, preview, w, h)) {
    ctx.save();
    ctx.globalAlpha = 0.75 * intro;
    ctx.setLineDash([o * 4, o * 3]);
    ctx.lineWidth = o * 0.9;
    ctx.strokeStyle = "#e9fff4";
    ctx.shadowColor = "#bafa7b";
    ctx.shadowBlur = o * 4;
    ctx.stroke();
    ctx.restore();
  }
  for (const [i, part] of parts.entries()) {
    if (!shown(i) || !alphas[i]) continue;
    const color = preview.regions[i].color;
    ctx.globalAlpha = alphas[i] * (overlay === "areas" ? 0.5 : 0.1);
    ctx.drawImage(part.cut, 0, 0);
    ctx.save();
    ctx.globalAlpha = alphas[i];
    ctx.shadowColor = color;
    ctx.shadowBlur = o * 6;
    ctx.drawImage(part.edge, 0, 0);
    ctx.shadowBlur = 0;
    ctx.drawImage(part.edge, 0, 0);
    ctx.restore();
  }
  ctx.globalAlpha = 1;
}

// A short name for a label on the photo: the dish's core before its details.
export function shortName(name) {
  const core = name.split(/,|\(|\s+(?:con|y|en|al|a la|sobre|para)\s+/i)[0].trim();
  return core.length >= 3 ? core : name;
}

const kinds = { plate: "Plato", bowl: "Cuenco", tray: "Bandeja" };

const origin = { scale: 1, x: 0, y: 0 };
export function plateZoom(view, scale, from = [0, 0], to = from) {
  scale = Math.max(1, Math.min(4, scale));
  if (scale === 1) return origin;
  const limit = (scale - 1) / 2;
  const shift = (v, i) => Math.max(-limit, Math.min(limit, to[i] + ((v - from[i]) * scale) / view.scale));
  return { scale, x: shift(view.x, 0), y: shift(view.y, 1) };
}

/** `change(shares, regions)` receives the shares set by hand; `grams[i]` is what part i weighs now. */
export function PlateView({ preview, change, grams }) {
  const canvas = useRef(),
    port = useRef(),
    born = useRef(0),
    [image, load] = useState(null),
    [selected, select] = useState(-1),
    [box, measure] = useState([0, 0]);
  const { src, grid, depthModel, diameter } = preview;
  const [shares, share] = useState(null),
    [adjusting, adjust] = useState(false),
    held = useRef([]);
  // What was detected, with the shares set by hand on top. Surfaces and volumes follow them.
  const regions = useMemo(
    () =>
      !shares
        ? preview.regions
        : preview.regions.map((r, i) => {
            const k = r.share > 0 ? shares[i] / r.share : 1;
            const scaled = (v) => (v ? v * k : v);
            return { ...r, share: shares[i], area: scaled(r.area), volume: scaled(r.volume), other: scaled(r.other) };
          }),
    [preview, shares],
  );
  const editable = !!change && regions.filter((r) => r.share > 0).length > 1;
  // `touched` foods were set by hand: later corrections move the others first.
  const update = (next, touched) => {
    held.current = [...new Set([...held.current, ...touched])];
    share(next);
    change(next, preview.regions);
  };
  const outlined = preview.regions.some((r) => r.right > r.left);
  const initial = !regions.length ? "height" : src || !outlined ? "map" : "dish";
  const [mode, show] = useState(initial);
  const [overlay, shade] = useState("outline"),
    [labels, label] = useState({ map: true, dish: false });
  const [angle, turn] = useState(0),
    [tilt, incline] = useState(43);
  const pick = useRef(null);
  const [view, set] = useState(origin),
    points = useRef(new Map()),
    moved = useRef(false);
  const { scale, x: dx, y: dy } = view;
  useEffect(() => {
    set(origin);
    points.current.clear();
  }, [mode, preview]);
  useEffect(() => {
    select(-1);
    show(initial);
    load(null);
    share(null);
    adjust(false);
    held.current = [];
  }, [preview]);
  const layers = useMemo(() => preview.regions.map(layer), [preview]);
  useEffect(() => {
    if (!src) return;
    const img = new Image();
    img.onload = () => {
      born.current = still() ? -1e6 : performance.now();
      load(img);
    };
    img.src = src;
    return () => {
      img.onload = null;
    };
  }, [src, preview]);
  const dish = mode === "dish";
  const aspect = dish || !image ? 1 : image.width / image.height;
  const scene = useMemo(() => (image ? stage(image.width / image.height, layers) : null), [image, layers]);
  const plate = useMemo(
    () => (dish && outlined && (!src || image) ? buildPlate(preview, image) : null),
    [dish, image, preview],
  );
  const camera = useMemo(() => plate && projection(plate, angle, tilt), [plate, angle, tilt]);
  const area = coveredArea(regions);
  const aligned = plate?.frame.calibrated && !plate.mismatch;
  useEffect(() => {
    if (!port.current || typeof ResizeObserver === "undefined") return;
    const watch = new ResizeObserver(([entry]) =>
      measure([entry.contentRect.width, entry.contentRect.height]),
    );
    watch.observe(port.current);
    return () => watch.disconnect();
  }, [mode === "height"]);
  useEffect(() => {
    if (!canvas.current) return;
    let id;
    const frame = () => {
      if (!canvas.current) return;
      if (plate) {
        pick.current = renderPlate(canvas.current, plate, camera, regions, selected, aligned && area > 0);
        return;
      }
      if (dish || !image || !scene) return;
      const reveal = revealOf(regions, performance.now() - born.current);
      paint(canvas.current, image, scene, preview, { selected, mode, overlay, ...reveal });
      if (reveal.intro < 1 || reveal.alphas.some((a) => a < 1)) id = requestAnimationFrame(frame);
    };
    id = requestAnimationFrame(frame);
    return () => cancelAnimationFrame(id);
  }, [image, scene, mode, selected, preview, plate, camera, overlay]);
  const available = [
    ["map", "Mapa", src && regions.length],
    ["dish", "Plato 3D", outlined],
    ["height", "Relieve 3D", grid],
    ["photo", "Foto", src],
  ];
  const marked = regions.map(({ center }) => (center && camera ? camera.project(...center) : center || [-1, -1]));
  const crowded = regions.length > 6 || (box[0] && box[0] < 300 && regions.length > 4);
  const value = (r) => r.share ?? r.area;
  const pins = useMemo(() => {
    const [width, height] = box;
    if (!width || !labels[mode] || mode === "height" || mode === "photo") return [];
    const at = marked.map(([x, y]) => [
      (0.5 + (x - 0.5) * scale + dx) * width,
      (0.5 + (y - 0.5) * scale + dy) * height,
    ]);
    const limit = width * 0.52;
    const items = regions.map((r, i) => {
      const name = selected === i ? r.name : crowded ? "" : shortName(r.name);
      const amount = value(r) > 0 ? percent(value(r)) : "";
      const w = Math.min(limit, 28 + name.length * 6.7 + amount.length * 7.4 + (name && amount ? 6 : 0));
      return { i, name, amount, size: [w, 28] };
    });
    const visible = items.filter(
      ({ i }) =>
        (selected < 0 || selected === i) &&
        (regions[i].at === undefined || regions[i].center) &&
        !(dish && regions[i].estimated) &&
        at[i][0] >= 0 &&
        at[i][0] <= width &&
        at[i][1] >= 0 &&
        at[i][1] <= height,
    );
    const placed = placeLabels(
      visible.map(({ i }) => at[i]),
      visible.map((v) => v.size),
      width,
      height,
    );
    return visible.map((v, k) => ({ ...v, anchor: at[v.i], ...placed[k], limit }));
  }, [box, labels, mode, marked.flat().join(), scale, dx, dy, selected, crowded, regions]);
  const summary = regions.length > 0 && regions.every((r) => r.volume);
  const total = regions.reduce((a, r) => a + (r.volume || 0), 0);
  const alt = regions.reduce((a, r) => a + (r.other || r.volume || 0), 0);
  const range = (a, b) =>
    b && Math.abs(a - b) > 0.1 ? format(Math.min(a, b)) + "–" + format(Math.max(a, b)) : format(a);
  function toggle(i) {
    const next = i === selected ? -1 : i;
    select(next);
    if (next >= 0 && scale > 1 && regions[next].center) {
      const [x, y] = marked[next];
      set(plateZoom(origin, scale, [x - 0.5, y - 0.5], [0, 0]));
    }
  }
  function choose(i) {
    if (mode === "height" || mode === "photo") {
      show(src ? "map" : "dish");
      select(i);
      return;
    }
    toggle(i);
  }
  const focus = regions[selected];
  function gesture(rect) {
    const [a, b = a] = points.current.values();
    return {
      center: [
        ((a.x + b.x) / 2 - rect.left) / rect.width - 0.5,
        ((a.y + b.y) / 2 - rect.top) / rect.height - 0.5,
      ],
      distance: Math.hypot(a.x - b.x, a.y - b.y),
    };
  }
  function down(e) {
    if (e.button !== 0 || points.current.size >= 2) return;
    moved.current = !!points.current.size;
    e.currentTarget.setPointerCapture(e.pointerId);
    points.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
  }
  function move(e) {
    const p = points.current.get(e.pointerId);
    if (!p || (!moved.current && Math.hypot(e.clientX - p.x, e.clientY - p.y) < 5)) return;
    moved.current = true;
    const rect = e.currentTarget.getBoundingClientRect(),
      before = gesture(rect);
    points.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    if (dish && scale === 1 && points.current.size === 1) {
      turn((a) => a + ((e.clientX - p.x) / rect.width) * 280);
      return;
    }
    const after = gesture(rect);
    const ratio = before.distance ? after.distance / before.distance : 1;
    set((v) => plateZoom(v, v.scale * ratio, before.center, after.center));
  }
  function up(e) {
    if (!points.current.delete(e.pointerId) || moved.current || mode === "photo") return;
    const rect = canvas.current.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width;
    const y = (e.clientY - rect.top) / rect.height;
    toggle(dish ? (pick.current?.(x, y) ?? -1) : regions.findIndex((r) => r.at(x, y)));
  }
  function zoom(factor) {
    const center = regions[selected]?.center && marked[selected];
    const anchor = center ? [(center[0] - 0.5) * scale + dx, (center[1] - 0.5) * scale + dy] : [0, 0];
    set(plateZoom(view, scale * factor, anchor, [0, 0]));
  }
  const cover = plateCover(regions);
  const scaleNote = diameter
    ? "Ø " + format(diameter) + " cm"
    : preview.plate
      ? (kinds[preview.plate.kind] || "Plato") + " detectado"
      : "Sin plato detectado";
  const detail = (r) =>
    [
      r.pieces > 1 ? r.pieces + " piezas" : "",
      r.estimated ? "Sin contorno · a ojo" : "",
      r.area ? percent(r.area) + " del plato" : r.outside ? "Fuera del plato" : r.share == null && !r.estimated ? "Zona visual" : "",
      r.volume ? "≈ " + range(r.volume, r.other) + " ml" : "",
    ]
      .filter(Boolean)
      .join(" · ");
  return html`<section class="nu-vision">
    <div class="nu-vision-head">
      <div>
        <b>Análisis del plato</b>
        <small>${regions.length} ${regions.length === 1 ? "alimento" : "alimentos"}${outlined ? (regions.length === 1 ? " separado" : " separados") : ""}</small>
      </div>
      <span class="nu-vision-chip" data-on=${!!(diameter || preview.plate)}>${scaleNote}</span>
    </div>
    ${preview.pc ? html`<small class="nu-vision-pc" role="status">${preview.pc} Los porcentajes son una estimación a ojo.</small>` : null}
    <div class="nu-vision-tabs">
      ${available.map(([k, title, yes]) =>
        yes
          ? html` <button type="button" aria-pressed=${mode === k} onClick=${() => show(k)}>${title}</button>`
          : null,
      )}
    </div>
    ${
      mode === "height"
        ? html`<${Surface} grid=${grid} depthModel=${depthModel} />`
        : html` <div class="nu-dish" data-mode=${mode}>
            <div
              class="nu-viewport"
              ref=${port}
              onPointerDown=${down}
              onPointerMove=${move}
              onPointerUp=${up}
              onLostPointerCapture=${(e) => points.current.delete(e.pointerId)}
              onPointerCancel=${(e) => points.current.delete(e.pointerId)}
              style=${{
                touchAction: scale > 1 ? "none" : "pan-y",
                aspectRatio: String(aspect),
                width: "min(100%, " + 48 * aspect + "svh)",
              }}
            >
              <canvas
                ref=${canvas}
                style=${{ transform: "translate(" + dx * 100 + "%," + dy * 100 + "%) scale(" + scale + ")" }}
                aria-label=${dish ? "Plato en 3D. Arrastra para girar" : "Distribución de los ingredientes"}
              />
              ${
                pins.some((p) => p.moved) &&
                html`<svg class="nu-leaders" viewBox=${"0 0 " + box[0] + " " + box[1]} aria-hidden="true">
                  ${pins
                    .filter((p) => p.moved)
                    .map(
                      (p) =>
                        html`<g style=${{ "--zone": regions[p.i].color, "--i": p.i }}>
                          <line x1=${p.anchor[0]} y1=${p.anchor[1]} x2=${p.x} y2=${p.y} />
                          <circle cx=${p.anchor[0]} cy=${p.anchor[1]} r="3.5" />
                        </g>`,
                    )}
                </svg>`
              }
              ${pins.map(
                (p) =>
                  html`<button
                    type="button"
                    key=${preview.src + p.i}
                    class="nu-pin"
                    data-compact=${!p.name}
                    onPointerDown=${(e) => e.stopPropagation()}
                    aria-label=${"Destacar " + regions[p.i].name}
                    aria-pressed=${selected === p.i}
                    style=${{
                      left: p.x + "px",
                      top: p.y + "px",
                      maxWidth: p.limit + "px",
                      "--zone": regions[p.i].color,
                      "--i": [...regions.keys()]
                        .sort((a, b) => (value(regions[b]) || 0) - (value(regions[a]) || 0))
                        .indexOf(p.i),
                    }}
                    onClick=${() => toggle(p.i)}
                  >
                    <i />${p.name ? html`<span>${p.name}</span>` : null}${p.amount ? html`<b>${p.amount}</b>` : null}
                  </button>`,
              )}
            </div>
            ${
              dish &&
              html`<div class="nu-angle">
                <button type="button" aria-label="Girar 30 grados" onClick=${() => turn((a) => a + 30)}>
                  ↻ Girar
                </button>
                <input
                  aria-label="Inclinación del plato"
                  type="range"
                  min="0"
                  max="68"
                  value=${tilt}
                  onInput=${(e) => incline(Number(e.target.value))}
                />
                <button
                  type="button"
                  onClick=${() => {
                    turn(0);
                    incline(tilt ? 0 : 43);
                    set(origin);
                  }}
                >
                  ${tilt ? "Desde arriba" : "En perspectiva"}
                </button>
              </div>`
            }
            <div class="nu-zoom">
              <button type="button" aria-label="Alejar" disabled=${scale <= 1} onClick=${() => zoom(1 / 1.5)}>
                −
              </button>
              <button type="button" aria-label="Restablecer zoom" onClick=${() => set(origin)}>
                ${Math.round(scale * 100)}%
              </button>
              <button type="button" aria-label="Acercar" disabled=${scale >= 4} onClick=${() => zoom(1.5)}>
                +
              </button>
            </div>
          </div>`
    }
    ${
      (mode === "map" || mode === "dish") &&
      html`<div class="nu-layers">
        ${
          mode === "map"
            ? [
                ["clean", "Foto"],
                ["outline", "Contornos"],
                ["areas", "Áreas"],
              ].map(
                ([key, title]) =>
                  html`<button type="button" aria-pressed=${overlay === key} onClick=${() => shade(key)}>
                    ${title}
                  </button>`,
              )
            : html`<small
                >${plate?.mismatch ? "Revisar proporciones" : aligned && area > 0 ? format(area * 100) + " % del plato" : "Sin escala fiable"}</small
              >`
        }
        <button
          type="button"
          class="nu-label-toggle"
          aria-pressed=${labels[mode]}
          onClick=${() => label({ ...labels, [mode]: !labels[mode] })}
        >
          <span aria-hidden="true">Aa</span> Nombres
        </button>
      </div>`
    }
    ${
      focus &&
      (mode === "map" || mode === "dish") &&
      html`<button
        type="button"
        class="nu-plate-focus"
        style=${{ "--zone": focus.color }}
        onClick=${() => {
          select(-1);
          set(origin);
        }}
      >
        <span
          ><strong>${focus.name}</strong
          ><small
            >${[focus.share != null ? percent(focus.share) + " de la comida" : "", detail(focus)]
              .filter(Boolean)
              .join(" · ")}</small
          ></span
        ><span>Ver todo ×</span>
      </button>`
    }
    ${
      regions.length > 1 && regions.some((r) => r.share > 0)
        ? html`<${Composition}
            regions=${regions}
            selected=${selected}
            select=${choose}
            cover=${cover}
            change=${editable ? update : null}
            adjusting=${adjusting}
            adjust=${adjust}
            edited=${!!shares}
            reset=${() => {
              held.current = [];
              share(null);
              change(preview.regions.map((r) => r.share || 0), preview.regions);
            }}
          />`
        : null
    }
    ${
      summary
        ? html`<div class="nu-total"><small>Volumen estimado</small><b>${range(total, alt)} ml</b></div>`
        : null
    }
    <div class="nu-regions">
      ${regions.map(
        (r, i) =>
          adjusting && editable && r.share > 0
            ? html`<label class="nu-region nu-region-adjust" key=${"adjust" + i} style=${{ "--zone": r.color, "--share": r.share, "--i": 0 }}>
                <i /><span>${r.name}</span>
                <b>${percent(r.share)}${grams?.[r.item] != null ? html`<small>${format(grams[r.item])} g</small>` : null}</b>
                <input
                  type="range"
                  min="1"
                  max="99"
                  step="1"
                  value=${Math.round(r.share * 100)}
                  aria-label=${"Proporción de " + r.name}
                  aria-valuetext=${percent(r.share)}
                  onInput=${(e) => {
                    const now = regions.map((x) => x.share || 0);
                    update(setShare(now, i, Number(e.target.value) / 100, held.current), [i]);
                  }}
                />
              </label>`
            : html`<button
            type="button"
            key=${"row" + i}
            class="nu-region"
            aria-pressed=${selected === i}
            style=${{ "--zone": r.color, "--share": r.share ?? 0, "--i": i }}
            onClick=${() => choose(i)}
          >
            <i /><span>${r.name}<small>${detail(r)}</small></span>
            <b
              >${r.share != null ? percent(r.share) : "—"}${
                r.partial
                  ? html`<small>Faltan piezas</small>`
                  : r.disputed
                    ? html`<small>Revisar</small>`
                    : null
              }</b
            >
          </button>`,
      )}
    </div>
    <small class="nu-vision-note"
      >${regions.some((r) => r.share != null) ? "Los % de la derecha son de la superficie con comida. " : ""}${
        plate
          ? plate.measured.every(Boolean)
            ? "Altura estimada con DA3. "
            : plate.measured.some(Boolean)
              ? "Altura ilustrativa en zonas sin volumen fiable. "
              : "Altura ilustrativa. "
          : ""
      }${regions.some((r) => r.other) ? "El intervalo compara DA3 Giant y Large. " : ""}${
        regions.some((r) => r.disputed) ? "Revisar indica que difieren más del 25 %. " : ""
      }${editable ? "Si corriges una proporción, los gramos de ese alimento cambian en la misma medida." : "Los ajustes de gramos se guardan aparte."}</small
    >
  </section>`;
}
