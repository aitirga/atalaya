import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { fmt, dateLabel } from "./common.js";
import { labels } from "./geometry.js";
import { colorOf } from "./evolution.js";

// Store only the accepted views, in scan order. Coordinates refer to the
// unwarped image, independent of the segmentation mask and display sizes.
export function photoLines({ lines, w, h }) {
  return Object.fromEntries(Object.entries(lines).filter(([, line]) => line).map(([zone, { a, b, cm }]) =>
    [zone, [a[0] / w, a[1] / h, b[0] / w, b[1] / h, cm]],
  ));
}

export function scanPhotos(views, scans) {
  if (!views[0]?.key || !scans.length) return {};
  const used = views.slice(0, scans.length);
  return { photos: used.map((v) => v.key), images: used.map((v) => v.image), photoLines: scans.map(photoLines) };
}

export function linkedPhotos(row, list) {
  return (row.photos || []).map((key, i) =>
    list.find((p) => p.key === key && p.side === (i ? "perfil" : "frente")),
  ).filter(Boolean);
}

function Lines({ lines, width, height, contours }) {
  const size = Math.min(width / 29, height / 17);
  const cuts = Object.entries(lines)
    .filter(([zone]) => !contours || contours[zone] != null)
    .map(([zone, [ax, ay, bx, by, cm]]) => ({
      zone, cm, a: [ax * width, ay * height], b: [bx * width, by * height],
    }))
    .sort((p, q) => p.a[1] + p.b[1] - q.a[1] - q.b[1]);
  // Keep the labels apart even when two cuts are very close together.
  let bottom = 0;
  return html`<svg viewBox=${`0 0 ${width} ${height}`} role="img" aria-label="Medidas de la foto en centímetros">
    ${cuts.map(({ zone, cm, a, b }, i) => {
      const color = colorOf(zone);
      const half = (labels[zone].length * .29 + 2.4) * size;
      const center = (a[0] + b[0]) / 2;
      const mid = zone === "arm" ? center + Math.sign(center - width / 2) * size * 2.5 : center;
      const x = Math.max(half + size / 3, Math.min(width - half - size / 3, mid));
      const above = Math.min(a[1], b[1]) - 1.45 * size;
      const y = Math.min(height - (cuts.length - i) * 2 * size, Math.max(bottom + size, above));
      bottom = y + size;
      return html`<g stroke=${color} stroke-width=${size * .18}>
        ${contours
          ? html`<path d=${`M${a.join(" ")}Q${center} ${Math.max(a[1], b[1]) + size * .85} ${b.join(" ")}`}
              stroke-width=${size * .4} fill="none" stroke-linecap="round"/>`
          : html`<path d=${`M${a.join(" ")}L${b.join(" ")}`} stroke="#0a182e" stroke-width=${size * .34}/>
        <path d=${`M${a.join(" ")}L${b.join(" ")}`}/>
        ${[a, b].map(([cx, cy]) => html`<circle cx=${cx} cy=${cy} r=${size * .24} fill="#071729"/>`)}`}
        <rect x=${x - half} y=${y - .86 * size} width=${half * 2} height=${1.72 * size}
          rx=${.65 * size} fill="#081729" fill-opacity=".94" stroke-width=${size * .1}/>
        <text x=${x} y=${y + size * .34} fill="white" stroke="none" text-anchor="middle" font-size=${size}
          font-weight="650">${labels[zone]} <tspan fill=${color} font-weight="800">${fmt(contours ? contours[zone] : cm, 1)}</tspan></text>
      </g>`;
    })}
  </svg>`;
}

// Older linked photos have values but no coordinates. Never guess where a cut was taken.
function Summary({ row }) {
  return html`<div class="nu-photo-summary">
    ${Object.entries(labels).map(([zone, name]) => {
      const width = zone === "shoulder" ? row.shoulderSpan ?? row.shoulderWidth : row[zone + "Width"];
      const value = row[zone] ?? width;
      return value != null && html`<span>${name} · ${row[zone] ? "contorno" : zone === "shoulder" && row.shoulderSpan ? "entre centros" : "ancho"} ${fmt(value, 1)} cm</span>`;
    })}
  </div>`;
}

export function MeasuredPhoto({ src, side, lines, row, children }) {
  const [visible, toggle] = useState(true);
  const [size, resize] = useState(null);
  const [around, switchMode] = useState(false);
  const paired = lines && row?.paired && Object.keys(lines).some((zone) => row[zone] != null);
  const contour = paired && around;
  const dimension = side ? "Profundidad" : "Ancho";
  return html`<div class="nu-measured-photo">
    <div class="nu-overlay">
      <img src=${src} alt=${side ? "Perfil" : "Frente"} onLoad=${(e) => {
        const { naturalWidth: width, naturalHeight: height } = e.currentTarget;
        resize({ width, height });
      }}/>
      ${visible && !contour && children}
      ${visible && size && (lines ? html`<${Lines} lines=${lines} contours=${contour ? row : null} ...${size}/>` : html`<${Summary} row=${row}/>`)}
    </div>
    <div class="nu-photo-tools">
      ${visible && paired
        ? html`<div class="nu-photo-mode" role="group" aria-label="Medida en centímetros">
          <button type="button" aria-pressed=${!contour} onClick=${() => switchMode(false)}>${dimension}</button>
          <button type="button" aria-pressed=${contour} onClick=${() => switchMode(true)}>Contorno</button></div>`
        : html`<span>${!visible ? "Original" : lines ? dimension + " · cm" : "Resumen de la sesión"}</span>`}
      <button type="button" aria-pressed=${visible} onClick=${() => toggle(!visible)}>
        ${visible ? "Ocultar medidas" : "Mostrar medidas"}</button>
    </div>
    ${paired && html`<small>${!visible ? "Foto sin anotaciones" : contour ? "Contornos estimados con las dos vistas · cm" : dimension + " · cm"}</small>`}
  </div>`;
}

export function MeasurePhotos({ row }) {
  const [photos, setPhotos] = useState(null),
    [open, show] = useState(null),
    dialog = useRef();
  useEffect(() => {
    const d = dialog.current;
    if (open && d && !d.open) d.showModal();
    if (!open && d?.open) d.close();
  }, [open]);
  useEffect(() => {
    if (!row.photos?.length) return;
    let live = true;
    setPhotos(null);
    show(null);
    fetch("api/nutrition/photos?day=" + encodeURIComponent(row.day), { cache: "no-store" })
      .then((r) => (r.ok ? r.json() : { photos: [] }))
      .then(({ photos: list }) => { if (live) setPhotos(linkedPhotos(row, list)); })
      .catch(() => live && setPhotos([]));
    return () => { live = false; };
  }, [row.day, (row.photos || []).join()]);
  if (!row.photos?.length) return null;
  if (!photos?.length) return photos ? null : html`<small>Cargando fotos…</small>`;
  const viewLabel = (p) => p.side !== "perfil" ? "Frente" :
    row.photos.length === 3 ? "Perfil " + row.photos.indexOf(p.key) : "Perfil";
  const src = (p) => "api/nutrition/photos/" + encodeURIComponent(p.name);
  return html`<div class="nu-mphotos">
    ${photos.map(
      (p) => html`<button type="button" onClick=${() => show(p)} aria-label=${"Ver la foto de " + p.side + " de las " + p.time}>
      <img src=${src(p)} alt="" loading="lazy" decoding="async"/><small>${viewLabel(p)} · ${p.time}</small></button>`,
    )}
    <dialog ref=${dialog} class="nu-photo-full" aria-label="Foto de la medición" onClose=${() => show(null)}>
      ${open && html`<header><strong>${viewLabel(open)} · ${dateLabel(row.day)} · ${open.time}</strong>
        <button type="button" onClick=${() => show(null)}>Cerrar</button></header>
        <${MeasuredPhoto} src=${src(open)} side=${open.side === "perfil"} row=${row}
          lines=${row.photoLines?.[row.photos.indexOf(open.key)]}/>`}
    </dialog>
  </div>`;
}
