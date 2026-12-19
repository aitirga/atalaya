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
  const h = 0.412 / Math.max(radius, 0.01),
    w = h * aspect;
  return { aspect: 1, x: 0.5 - x * w, y: 0.5 - y * h, w, h };
}

function paint(canvas, image, layout, layers, selected, mode) {
  const w = (canvas.width = Math.round(896 * Math.min(1, layout.aspect)));
  const h = (canvas.height = Math.round(896 * Math.min(1, 1 / layout.aspect)));
  const ctx = canvas.getContext("2d");
  const rect = [layout.x * w, layout.y * h, layout.w * w, layout.h * h];
  if (mode === "dish") {
    const grad = ctx.createRadialGradient(w * 0.5, h * 0.45, 0, w * 0.5, h * 0.5, w * 0.47);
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
    ctx.arc(w / 2, h / 2, w * 0.47, 0, 2 * Math.PI);
    ctx.fill();
  } else if (image) ctx.drawImage(image, ...rect);
  if (mode === "photo") return;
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
      ctx.globalAlpha = selected === i ? 0.5 : 0.23;
      ctx.drawImage(cut, 0, 0);
    }
    ctx.restore();
  }
}

export function PlateView({ preview }) {
  const canvas = useRef(),
    [image, load] = useState(null),
    [selected, select] = useState(-1);
  const { regions, src, grid, depthModel, diameter } = preview;
  const initial = !regions.length ? "height" : src ? "map" : "dish";
  const [mode, show] = useState(initial);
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
    if (canvas.current && (!src || image)) paint(canvas.current, image, layout, layers, selected, mode);
  }, [image, mode, selected, preview, layout]);
  const available = [
    ["map", "Mapa", src && regions.length],
    ["dish", "Recreación", regions.length],
    ["height", "Relieve 3D", grid],
    ["photo", "Foto", src],
  ];
  const marked = regions.map(({ center: [x, y] }) => [layout.x + x * layout.w, layout.y + y * layout.h]);
  const numbered =
    marked.length > 5 ||
    marked.some(([x, y], i) =>
      marked.some(([u, v], j) => j !== i && Math.abs(u - x) < 0.29 && Math.abs(v - y) < 0.12),
    );
  const summary = regions.every((r) => r.volume) && regions.length;
  const total = regions.reduce((a, r) => a + (r.volume || 0), 0);
  const alt = regions.reduce((a, r) => a + (r.other || r.volume || 0), 0);
  const range = (a, b) =>
    b && Math.abs(a - b) > 0.1 ? format(Math.min(a, b)) + "–" + format(Math.max(a, b)) : format(a);
  function toggle(i) {
    select(i === selected ? -1 : i);
  }
  function hit(e) {
    const box = e.currentTarget.getBoundingClientRect();
    const x = ((e.clientX - box.x) / box.width - layout.x) / layout.w,
      y = ((e.clientY - box.y) / box.height - layout.y) / layout.h;
    toggle(regions.findIndex((r) => r.at(x, y)));
  }
  return html`<section class="nu-vision">
    <div class="nu-line nu-space">
      <b>Mapa del plato</b><small>${diameter ? "Ø " + format(diameter) + " cm" : "Sin escala confirmada"}</small>
    </div>
    <div class="nu-vision-tabs">
      ${available.map(([k, label, yes]) =>
        yes
          ? html` <button type="button" aria-pressed=${mode === k} onClick=${() => show(k)}>${label}</button>`
          : null,
      )}
    </div>
    ${
      mode === "height"
        ? html`<${Surface} grid=${grid} depthModel=${depthModel} />`
        : html` <div class="nu-dish">
            <div style=${{ aspectRatio: layout.aspect, width: "min(100%, " + 44 * layout.aspect + "svh)" }}>
              <canvas
                ref=${canvas}
                onClick=${mode === "photo" ? null : hit}
                aria-label="Distribución de los ingredientes"
              />
              ${
                mode !== "photo" &&
                marked.map(([x, y], i) => {
                  const compact = numbered && selected < 0;
                  const r = regions[i];
                  if (selected >= 0 && selected !== i) return null;
                  return html`<button
                    type="button"
                    class="nu-pin"
                    aria-label=${"Destacar " + r.name}
                    style=${{ left: "clamp(" + (compact ? 7 : 18) + "%, " + 100 * x + "%, " + (compact ? 93 : 82) + "%)", top: "clamp(16px, " + 100 * y + "%, 100% - 16px)", "--zone": r.color }}
                    onClick=${() => toggle(i)}
                  >
                    <i /><span>${compact ? i + 1 : r.name}</span>
                  </button>`;
                })
              }
            </div>
          </div>`
    }
    ${mode === "dish" && html`<small>Recreación con ${image ? "recortes de tu foto" : "las siluetas del análisis"}. La vajilla es ilustrativa.</small>`}
    ${summary ? html`<div class="nu-total"><small>Volumen de las zonas</small><b>${range(total, alt)} ml</b></div>` : null}
    ${regions.map(
      (r, i) =>
        html`<button
          type="button"
          class="nu-region"
          aria-pressed=${selected === i}
          style=${{ "--zone": r.color }}
          onClick=${() => {
            if (mode === "height" || mode === "photo") show(src ? "map" : "dish");
            toggle(i);
          }}
        >
          <i /><span
            >${numbered ? i + 1 + ". " : ""}${r.name}
            <small
              >${r.model || "Zona visual"}${r.area ? " · " + format(r.area * 100) + " % del plato" : ""}</small
            ></span
          >
          <b>${r.volume ? range(r.volume, r.other) + " ml" : "—"}${r.disputed && html`<small>Revisar</small>`}</b>
        </button>`,
    )}
    <small
      >Estimación inicial${regions.some((r) => r.other) ? " · Intervalo entre DA3 Giant y Large" : ""}. Los ajustes
      de gramos se guardan aparte.</small
    >
  </section>`;
}
