import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { fmt, dateLabel } from "./common.js";
import { history } from "./model.js";

// Every body measurement but the weight, drawn together as the change since the first value of the range,
// so centimetres, litres and the 0–10 definition share one axis. One colour per zone (contour solid,
// front width dashed), in a fixed order checked for colour-blind separation on the dark card.
const ZONE = {
  shoulder: { name: "Hombros", color: "#338ced", y: 9 },
  chest: { name: "Pecho", color: "#e76624", y: 12.5 },
  waist: { name: "Cintura", color: "#00a888", y: 17 },
  belly: { name: "Abdomen", color: "#d28e05", y: 20 },
  hip: { name: "Cadera", color: "#e24d8b", y: 23 },
  arm: { name: "Bíceps", color: "#0aac23", y: 14 },
  thigh: { name: "Muslo", color: "#9c9c9c", y: 28 },
  volume: { name: "Volumen", color: "#9887ef" },
  definition: { name: "Definición", color: "#eb6263" },
};

/** The series a measure key belongs to: its zone, how it was measured and its unit. */
export function series(key) {
  if (key === "shoulderSpan") return { key, zone: "shoulder", kind: "span", label: "Hombros", detail: "entre centros", unit: "cm" };
  if (key === "volume") return { key, zone: "volume", kind: "volume", label: "Volumen", detail: "del tronco", unit: "l" };
  if (key === "definition") return { key, zone: "definition", kind: "definition", label: "Definición", detail: "visual", unit: "/10" };
  const width = key.endsWith("Width");
  const zone = width ? key.slice(0, -5) : key;
  if (!ZONE[zone]) return null;
  return { key, zone, kind: width ? "width" : "contour", label: ZONE[zone].name, detail: width ? "ancho" : "contorno", unit: "cm" };
}
export const colorOf = (key) => ZONE[series(key)?.zone]?.color || "#9c9c9c";

const KINDS = ["span", "contour", "width", "volume", "definition"];
/** Measure keys from the top of the body down: zone order, then how each was measured. */
export const order = (keys) =>
  keys
    .filter((k) => series(k))
    .sort((a, b) => {
      const zones = Object.keys(ZONE),
        [x, y] = [series(a), series(b)];
      return zones.indexOf(x.zone) - zones.indexOf(y.zone) || KINDS.indexOf(x.kind) - KINDS.indexOf(y.kind);
    });

/** The keys shown when nothing was chosen yet: per zone the best one measured (as zones.js reads them). */
export function defaults(keys) {
  const chosen = [];
  for (const zone of Object.keys(ZONE)) {
    const own = keys.filter((k) => series(k)?.zone === zone);
    const best = ["shoulderSpan", zone, zone + "Width"].find((k) => own.includes(k)) || own[0];
    if (best) chosen.push(best);
  }
  return chosen;
}

/** Each key's values in the range (last of each day) as % change from its first one. */
export function indexed(period, keys) {
  return keys
    .map((key) => {
      const points = period
        .map((d, i) => ({ i, day: d.day, value: d.measures.filter((m) => m[key] != null).at(-1)?.[key] }))
        .filter((p) => p.value != null);
      const base = points[0]?.value;
      return { key, base, points: points.map((p) => ({ ...p, change: base ? (100 * (p.value - base)) / base : 0 })) };
    })
    .filter((s) => s.points.length);
}

const BODY = "M10.2 9.4Q16 7.6 21.8 9.4L22.6 15.5Q21.3 19.5 22.4 25H9.6Q10.7 19.5 9.4 15.5Z";

/** A small round picture of what a measure is: the zone on a torso, ringed (contour) or spanned (width). */
export function MeasureIcon({ k }) {
  const s = series(k);
  if (!s) return null;
  const z = ZONE[s.zone];
  const mark = (() => {
    if (s.kind === "volume")
      return html`<path d=${BODY} fill="currentColor" opacity=".55"/><path d="M10 13.5Q16 16 22 13.5M9.8 19Q16 21.5 22.2 19" fill="none" stroke="currentColor" stroke-width="1.2"/>`;
    if (s.kind === "definition")
      return html`${[13, 16.5, 20].map((y) => html`<rect x="12.6" y=${y} width="3" height="2.6" rx="1" fill="currentColor"/><rect x="16.4" y=${y} width="3" height="2.6" rx="1" fill="currentColor"/>`)}`;
    if (s.kind === "span") return html`<path d="M10.5 9.6H21.5" stroke="currentColor" stroke-width="2"/><circle cx="10.5" cy="9.6" r="1.8" fill="currentColor"/><circle cx="21.5" cy="9.6" r="1.8" fill="currentColor"/>`;
    const arm = s.zone === "arm";
    const [x1, x2] = arm ? [5.2, 10.4] : s.zone === "shoulder" ? [8, 24] : s.zone === "thigh" ? [9.5, 15.6] : [9.3, 22.7];
    const y = z.y;
    if (s.kind === "contour")
      return html`<ellipse cx=${(x1 + x2) / 2} cy=${y} rx=${(x2 - x1) / 2} ry="2" fill="none" stroke="currentColor" stroke-width="1.9"/>`;
    return html`<path d=${"M" + x1 + " " + y + "H" + x2 + "M" + x1 + " " + (y - 1.8) + "V" + (y + 1.8) + "M" + x2 + " " + (y - 1.8) + "V" + (y + 1.8)}
      stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>`;
  })();
  return html`<svg class="nu-micon" viewBox="0 0 32 32" aria-hidden="true">
    <g opacity=".42" fill="none" stroke="currentColor" stroke-width="1.1">
      <circle cx="16" cy="5" r="2.6"/><path d=${BODY}/><path d="M10.2 9.6L6.6 19M21.8 9.6L25.4 19M12.8 25L12.4 30M19.2 25L19.6 30"/>
    </g>${mark}</svg>`;
}

/** Round toggles, one per measure: the colour ring is the series' legend. */
export function MeasureToggles({ keys, shown, toggle }) {
  return html`<div class="nu-mtoggles" role="group" aria-label="Medidas en la gráfica">
    ${keys.map((k) => {
      const s = series(k),
        on = shown.includes(k);
      return html`<button type="button" aria-pressed=${on} style=${{ "--c": colorOf(k) }} onClick=${() => toggle(k)}
        aria-label=${(on ? "Ocultar " : "Mostrar ") + s.label + " · " + s.detail}>
        <span class=${"nu-mdot " + s.kind}><${MeasureIcon} k=${k}/></span>
        <small>${s.label}</small><small>${s.detail}</small></button>`;
    })}
  </div>`;
}

const LEFT = 52,
  RIGHT = 584,
  TOP = 18,
  BOTTOM = 196;

export function Evolution({ days, day, keys, shown, toggle }) {
  const [count, range] = useState(90),
    [selection, pick] = useState(null);
  useEffect(() => pick(null), [day, count]);
  const period = history(days, day, count);
  const lines = indexed(period, keys.filter((k) => shown.includes(k)));
  const changes = lines.flatMap((s) => s.points.map((p) => p.change));
  const top = Math.max(2, ...changes.map(Math.abs)) * 1.15;
  const x = (i) => LEFT + ((RIGHT - LEFT) * i) / Math.max(1, count - 1),
    y = (v) => TOP + ((BOTTOM - TOP) * (top - v)) / (2 * top);
  const measured = [...new Set(lines.flatMap((s) => s.points.map((p) => p.i)))].sort((a, b) => a - b);
  const at = selection != null ? selection : measured.at(-1);
  const readings = lines
    .map((s) => ({ ...s, point: s.points.filter((p) => p.i <= at).at(-1) }))
    .filter((s) => s.point);
  return html`<div class="nu-card nu-graph nu-evolution">
    <div class="nu-line nu-space"><h3>Evolución de medidas</h3>
      <div class="nu-range">${[30, 90, 365].map(
        (n) => html`<button aria-pressed=${count === n} onClick=${() => range(n)}>${n === 365 ? "1 a" : n + "d"}</button>`,
      )}</div>
    </div>
    ${
      keys.length
        ? html`<${MeasureToggles} keys=${keys} shown=${shown} toggle=${toggle}/>
    ${
      lines.length
        ? html`<svg class="nu-plot" viewBox="0 0 600 230" role="img" aria-label="Cambio de cada medida desde su primer valor del periodo"
      onPointerDown=${(e) => {
        const box = e.currentTarget.getBoundingClientRect();
        const i = Math.round(((((e.clientX - box.left) * 600) / box.width - LEFT) * (count - 1)) / (RIGHT - LEFT));
        const near = measured.reduce((a, b) => (Math.abs(b - i) < Math.abs(a - i) ? b : a), measured[0]);
        pick(near);
      }}>
      ${[top / 1.15, 0, -top / 1.15].map(
        (v) => html`<path d=${"M" + (LEFT - 4) + " " + y(v) + "H" + RIGHT} stroke=${v ? "#ffffff1c" : "#ffffff55"}/>
        <text x="0" y=${y(v) + 5}>${(v > 0 ? "+" : "") + fmt(v, 1)}%</text>`,
      )}
      ${at != null && html`<path d=${"M" + x(at) + " " + TOP + "V" + BOTTOM} stroke="#ffffff66" stroke-dasharray="3 4"/>`}
      ${lines.map((s) => {
        const s2 = series(s.key),
          color = colorOf(s.key);
        return html`<g>
          ${s.points.length > 1 && html`<polyline points=${s.points.map((p) => x(p.i) + "," + y(p.change)).join(" ")} fill="none"
            stroke=${color} stroke-width="3" stroke-linejoin="round" stroke-linecap="round"
            stroke-dasharray=${s2.kind === "width" ? "7 6" : s2.kind === "definition" ? "2 6" : undefined}/>`}
          ${s.points.map(
            (p) => html`<circle cx=${x(p.i)} cy=${y(p.change)} r=${p.i === at ? 6.5 : 4.5} fill=${color} stroke="#0f2a3b" stroke-width="2"/>`,
          )}
        </g>`;
      })}
      <text x=${LEFT - 4} y="224">${dateLabel(period[0].day)}</text><text x=${RIGHT} text-anchor="end" y="224">${dateLabel(day)}</text>
    </svg>
    ${
      readings.length > 0 &&
      html`<div class="nu-mreadings">
      <small>${at != null ? dateLabel(period[at].day) : ""} · cambio desde el primer valor del periodo</small>
      ${readings.map((s) => {
        const s2 = series(s.key);
        return html`<div class="nu-line nu-space"><span class="nu-line"><i style=${{ background: colorOf(s.key) }}/>${s2.label} · ${s2.detail}</span>
          <span><b>${fmt(s.point.value, 1)} ${s2.unit}</b> <small>${(s.point.change > 0 ? "+" : "") + fmt(s.point.change, 1)} %${s.point.day !== period[at].day ? " · " + dateLabel(s.point.day) : ""}</small></span></div>`;
      })}
    </div>`
    }
    <small>Toca la gráfica para ver un día. Línea continua: contorno · discontinua: ancho frontal.</small>`
        : html`<p>${shown.length ? "Sin medidas en este periodo." : "Elige una medida para verla."}</p>`
    }`
        : html`<p>Toca «+ Medidas» y haz una foto de frente y otra de perfil para empezar.</p>`
    }
  </div>`;
}
