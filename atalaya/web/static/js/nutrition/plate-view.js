import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { bits } from "./precision.js";
import { Surface } from "./surfaces.js";

const colors = ["#ff9769", "#89cfff", "#bafa7b", "#d0a6ff", "#ffcb59", "#57e7d0"];
const format = (n) => n.toLocaleString("es-ES", { maximumFractionDigits: 1 });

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
  return { at, center, left: left / 256, right: right / 256, top: top / 256, bottom: bottom / 256 };
}

export function previewOf(result, src, diameter) {
  const regions = [];
  for (const [i, mask] of (result.masks || []).entries()) {
    const geometry = regionGeometry(mask);
    if (!geometry || !result.draft.parts[i]) continue;
    regions.push({
      ...geometry,
      name: result.draft.parts[i].name,
      ...result.zones?.[i],
      color: colors[regions.length % colors.length],
    });
  }
  if (!regions.length && !result.relief) return null;
  return { src, diameter, regions, grid: result.relief, depthModel: result.depthModel };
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

// Preserve the actual portions and their relative placement. Rebuild only the plate and background.
function scene(regions, image, reconstructed) {
  const aspect = image ? image.width / image.height : 1;
  if (!reconstructed) return { aspect, x: 0, y: 0, w: 1, h: 1 };
  const bounds = (key, fn) => fn(...regions.map((r) => r[key]));
  const x = (bounds("left", Math.min) + bounds("right", Math.max)) / 2;
  const y = (bounds("top", Math.min) + bounds("bottom", Math.max)) / 2;
  let radius = 0;
  for (const r of regions)
    for (let u = r.left; u < r.right; u += 1 / 256)
      for (let v = r.top; v < r.bottom; v += 1 / 256)
        if (r.at(u, v)) radius = Math.max(radius, Math.hypot((u - x) * aspect, v - y));
  const h = 0.36 / Math.max(radius, 0.01),
    w = h * aspect;
  return { aspect: 1, x: 0.5 - x * w, y: 0.5 - y * h, w, h };
}

function coveredArea(regions) {
  if (!regions.every((r) => r.area > 0)) return 0;
  const total = regions.reduce((a, r) => a + r.area, 0);
  return total <= 1 ? total : 0;
}

function paint(canvas, image, layout, layers, selected, mode, overlay, regions) {
  const w = (canvas.width = Math.round(896 * Math.min(1, layout.aspect)));
  const h = (canvas.height = Math.round(896 * Math.min(1, 1 / layout.aspect)));
  const ctx = canvas.getContext("2d");
  const rect = [layout.x * w, layout.y * h, layout.w * w, layout.h * h];
  if (mode === "dish") {
    const grad = ctx.createRadialGradient(w * 0.5, h * 0.45, 0, w * 0.5, h * 0.5, w * 0.43);
    for (const [p, c] of [
      [0, "#fffdf9"],
      [0.83, "#e4ded5"],
      [0.895, "#cdcac6"],
      [0.96, "#fffef7"],
      [1, "#e0dbd6"],
    ])
      grad.addColorStop(p, c);
    ctx.fillStyle = grad;
    ctx.beginPath();
    ctx.arc(w / 2, h / 2, w * 0.43, 0, 2 * Math.PI);
    ctx.shadowColor = "#0009";
    ctx.shadowBlur = 24;
    ctx.shadowOffsetY = 14;
    ctx.fill();
    ctx.shadowColor = "transparent";
    const area = coveredArea(regions);
    if (area > 0) {
      let start = -Math.PI / 2;
      function arc(end, color) {
        ctx.beginPath();
        ctx.arc(w / 2, h / 2, w * 0.466, start, end);
        ctx.strokeStyle = color;
        ctx.lineWidth = w * 0.015;
        ctx.stroke();
      }
      arc(start + 2 * Math.PI, "#ffffff24");
      regions.forEach((r, i) => {
        if (!r.area) return;
        const length = r.area * 2 * Math.PI;
        ctx.globalAlpha = selected < 0 || selected === i ? 1 : 0.22;
        arc(start + length - Math.min(0.015, length / 4), r.color);
        start += length;
      });
      ctx.globalAlpha = 1;
    }
  } else if (image) ctx.drawImage(image, ...rect);
  if (mode === "photo" || (mode === "map" && overlay === "clean" && selected < 0)) return;
  if (mode === "map" && (selected >= 0 || overlay === "areas")) {
    ctx.fillStyle = selected >= 0 ? "#050b1199" : "#050b114d";
    ctx.fillRect(0, 0, w, h);
  }
  const cut = document.createElement("canvas");
  cut.width = w;
  cut.height = h;
  const g = cut.getContext("2d");
  for (const [i, mask] of layers.entries()) {
    g.clearRect(0, 0, w, h);
    g.drawImage(mask, ...rect);
    if (mode === "dish" && image) {
      g.globalCompositeOperation = "source-in";
      g.drawImage(image, ...rect);
      g.globalCompositeOperation = "source-over";
    }
    const focus = selected < 0 || selected === i;
    ctx.save();
    if (mode === "dish") {
      ctx.shadowColor = "#140d0766";
      ctx.shadowBlur = 14;
      ctx.shadowOffsetY = 9;
      ctx.globalAlpha = focus ? 1 : 0.27;
      ctx.drawImage(cut, 0, 0);
    } else if (focus) {
      const offset = Math.max(w, h) / 300;
      for (const [x, y] of [
        [offset, 0],
        [-offset, 0],
        [0, offset],
        [0, -offset],
      ])
        ctx.drawImage(cut, x, y);
      ctx.globalCompositeOperation = "destination-out";
      ctx.drawImage(cut, 0, 0);
      ctx.globalCompositeOperation = "destination-over";
      if (image) ctx.drawImage(image, ...rect);
      ctx.globalCompositeOperation = "source-over";
      ctx.globalAlpha = overlay === "areas" ? 0.48 : 0.035;
      ctx.drawImage(cut, 0, 0);
    }
    ctx.restore();
  }
}

const origin = { scale: 1, x: 0, y: 0 };
export function plateZoom(view, scale, from = [0, 0], to = from) {
  scale = Math.max(1, Math.min(4, scale));
  if (scale === 1) return origin;
  const limit = (scale - 1) / 2;
  const shift = (v, i) => Math.max(-limit, Math.min(limit, to[i] + ((v - from[i]) * scale) / view.scale));
  return { scale, x: shift(view.x, 0), y: shift(view.y, 1) };
}

export function PlateView({ preview }) {
  const canvas = useRef(),
    [image, load] = useState(null),
    [selected, select] = useState(-1);
  const { regions, src, grid, depthModel, diameter } = preview;
  const initial = !regions.length ? "height" : src ? "map" : "dish";
  const [mode, show] = useState(initial);
  const [overlay, shade] = useState("outline"),
    [labels, label] = useState({ map: true, dish: false });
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
  }, [preview]);
  const layers = useMemo(() => regions.map(layer), [regions]);
  useEffect(() => {
    if (!src) return;
    const img = new Image();
    img.onload = () => load(img);
    img.src = src;
    return () => {
      img.onload = null;
    };
  }, [src, preview]);
  const layout = useMemo(() => scene(regions, image, mode === "dish" && regions.length), [image, mode, regions]);
  useEffect(() => {
    if (canvas.current && (!src || image))
      paint(canvas.current, image, layout, layers, selected, mode, overlay, regions);
  }, [image, mode, selected, preview, layout, overlay]);
  const available = [
    ["map", "Mapa", src && regions.length],
    ["dish", "Plato", regions.length],
    ["height", "Relieve 3D", grid],
    ["photo", "Foto", src],
  ];
  const marked = regions.map(({ center: [x, y] }) => [layout.x + x * layout.w, layout.y + y * layout.h]);
  const numbered =
    marked.length > 5 ||
    marked.some(([x, y], i) =>
      marked.some(([u, v], j) => j !== i && Math.abs(u - x) < 0.29 && Math.abs(v - y) < 0.12),
    );
  const summary = regions.length > 0 && regions.every((r) => r.volume);
  const total = regions.reduce((a, r) => a + (r.volume || 0), 0);
  const alt = regions.reduce((a, r) => a + (r.other || r.volume || 0), 0);
  const range = (a, b) =>
    b && Math.abs(a - b) > 0.1 ? format(Math.min(a, b)) + "–" + format(Math.max(a, b)) : format(a);
  function toggle(i) {
    const next = i === selected ? -1 : i;
    select(next);
    if (next >= 0 && scale > 1) {
      const [x, y] = marked[next];
      set(plateZoom(origin, scale, [x - 0.5, y - 0.5], [0, 0]));
    }
  }
  const area = coveredArea(regions);
  const focus = regions[selected];
  function gesture(box) {
    const [a, b = a] = points.current.values();
    return {
      center: [((a.x + b.x) / 2 - box.left) / box.width - 0.5, ((a.y + b.y) / 2 - box.top) / box.height - 0.5],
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
    const box = e.currentTarget.getBoundingClientRect(),
      before = gesture(box);
    points.current.set(e.pointerId, { x: e.clientX, y: e.clientY });
    const after = gesture(box);
    const ratio = before.distance ? after.distance / before.distance : 1;
    set((v) => plateZoom(v, v.scale * ratio, before.center, after.center));
  }
  function up(e) {
    if (!points.current.delete(e.pointerId) || moved.current || mode === "photo") return;
    const box = canvas.current.getBoundingClientRect();
    const x = ((e.clientX - box.left) / box.width - layout.x) / layout.w;
    const y = ((e.clientY - box.top) / box.height - layout.y) / layout.h;
    toggle(regions.findIndex((r) => r.at(x, y)));
  }
  function zoom(factor) {
    const center = marked[selected];
    const anchor = center ? [(center[0] - 0.5) * scale + dx, (center[1] - 0.5) * scale + dy] : [0, 0];
    set(plateZoom(view, scale * factor, anchor, [0, 0]));
  }
  return html`<section class="nu-vision">
    <div class="nu-line nu-space">
      <b>Análisis del plato</b
      ><small>${diameter ? "Ø " + format(diameter) + " cm" : "Sin escala confirmada"}</small>
    </div>
    <div class="nu-vision-tabs">
      ${available.map(([k, label, yes]) =>
        yes
          ? html` <button type="button" aria-pressed=${mode === k} onClick=${() => show(k)}>${label}</button>`
          : null,
      )}
    </div>
    ${mode === "height"
      ? html`<${Surface} grid=${grid} depthModel=${depthModel} />`
      : html` <div class="nu-dish" data-mode=${mode}>
          <div
            class="nu-viewport"
            onPointerDown=${down}
            onPointerMove=${move}
            onPointerUp=${up}
            onLostPointerCapture=${(e) => points.current.delete(e.pointerId)}
            onPointerCancel=${(e) => points.current.delete(e.pointerId)}
            style=${{
              touchAction: scale > 1 ? "none" : "pan-y",
              aspectRatio: String(layout.aspect),
              width: "min(100%, " + 44 * layout.aspect + "svh)",
            }}
          >
            <canvas
              ref=${canvas}
              style=${{ transform: "translate(" + dx * 100 + "%," + dy * 100 + "%) scale(" + scale + ")" }}
              aria-label="Distribución de los ingredientes"
            />
            ${labels[mode] &&
            marked.map(([x, y], i) => {
              x = 0.5 + (x - 0.5) * scale + dx;
              y = 0.5 + (y - 0.5) * scale + dy;
              if (x < 0 || x > 1 || y < 0 || y > 1) return null;
              const compact = numbered && selected < 0;
              const r = regions[i];
              if (selected >= 0 && selected !== i) return null;
              return html`<button
                type="button"
                class="nu-pin"
                onPointerDown=${(e) => e.stopPropagation()}
                aria-label=${"Destacar " + r.name}
                style=${{
                  left: "clamp(" + (compact ? 7 : 18) + "%, " + 100 * x + "%, " + (compact ? 93 : 82) + "%)",
                  top: "clamp(16px, " + 100 * y + "%, 100% - 16px)",
                  "--zone": r.color,
                }}
                onClick=${() => toggle(i)}
              >
                <i /><span>${compact ? i + 1 : r.name}</span>
              </button>`;
            })}
          </div>
          <div class="nu-zoom">
            <button type="button" aria-label="Alejar" disabled=${scale <= 1} onClick=${() => zoom(1 / 1.5)}>
              −
            </button>
            <button type="button" aria-label="Restablecer zoom" onClick=${() => set(origin)}>
              ${Math.round(scale * 100)}%
            </button>
            <button type="button" aria-label="Acercar" disabled=${scale >= 4} onClick=${() => zoom(1.5)}>+</button>
          </div>
        </div>`}
    ${(mode === "map" || mode === "dish") &&
    html`<div class="nu-layers">
      ${mode === "map"
        ? [
            ["clean", "Base"],
            ["outline", "Bordes"],
            ["areas", "Áreas"],
          ].map(
            ([key, title]) =>
              html`<button type="button" aria-pressed=${overlay === key} onClick=${() => shade(key)}>
                ${title}
              </button>`,
          )
        : html`<small>${area > 0 ? format(area * 100) + " % del plato detectado" : "Plato ilustrativo"}</small>`}
      <button
        type="button"
        class="nu-label-toggle"
        aria-pressed=${labels[mode]}
        onClick=${() => label({ ...labels, [mode]: !labels[mode] })}
      >
        <span aria-hidden="true">Aa</span> Nombres
      </button>
    </div>`}
    ${focus &&
    (mode === "map" || mode === "dish") &&
    html`<button
      type="button"
      class="nu-focus"
      style=${{ "--zone": focus.color }}
      onClick=${() => {
        select(-1);
        set(origin);
      }}
    >
      <strong>${focus.name}</strong> ${focus.area ? format(focus.area * 100) + " %" : ""}<span>Ver todo ×</span>
    </button>`}
    ${summary
      ? html`<div class="nu-total"><small>Volumen estimado</small><b>${range(total, alt)} ml</b></div>`
      : null}
    ${regions.map(
      (r, i) =>
        html`<button
          type="button"
          class="nu-region"
          aria-pressed=${selected === i}
          style=${{ "--zone": r.color }}
          onClick=${() => {
            if (mode === "height" || mode === "photo") {
              show(src ? "map" : "dish");
              select(i);
              return;
            }
            toggle(i);
          }}
        >
          <i /><span
            >${numbered ? i + 1 + ". " : ""}${r.name}
            <small>${r.area ? format(r.area * 100) + " % del plato" : "Zona visual"}</small></span
          >
          <b>${r.volume ? range(r.volume, r.other) + " ml" : "—"}${r.disputed && html`<small>Revisar</small>`}</b>
        </button>`,
    )}
    <small
      >${mode === "dish" ? "Vajilla ilustrativa. " : ""}${regions.some((r) => r.other)
        ? "El intervalo compara DA3 Giant y Large. "
        : ""}${regions.some((r) => r.disputed) ? "Revisar indica que difieren más del 25 %. " : ""}Los
      ajustes de gramos se guardan aparte.</small
    >
  </section>`;
}
