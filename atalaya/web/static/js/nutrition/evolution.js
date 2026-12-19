import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { fmt, dateLabel } from "./common.js";
import { history } from "./model.js";
import { BodyIcon, partOf } from "./bodyicon.js";

// Every body measurement but the weight, drawn together as the change since the first value of the range,
// so centimetres, litres and the 0–10 definition share one axis. One colour per zone (contour solid,
// front width dashed), in a fixed order checked for colour-blind separation on the dark card.
const ZONE = {
  shoulder: { name: "Hombros", color: "#469cff" },
  chest: { name: "Pecho", color: "#ff883d" },
  waist: { name: "Cintura", color: "#15c5a6" },
  belly: { name: "Abdomen", color: "#f6b932" },
  hip: { name: "Cadera", color: "#f366ae" },
  arm: { name: "Bíceps", color: "#65c851" },
  thigh: { name: "Muslo", color: "#5ecfe9" },
  volume: { name: "Volumen", color: "#ae94ff" },
  definition: { name: "Definición", color: "#ff6d74" },
};

const DETAIL = { span: "entre centros", width: "ancho", contour: "contorno", volume: "del tronco", definition: "visual" };

/** Use the same zone and measurement method for the icon, chart and legend. */
export function series(key) {
  const part = partOf(key);
  if (!part) return null;
  const { part: zone, kind } = part;
  const unit = kind === "volume" ? "l" : kind === "definition" ? "/10" : "cm";
  return { key, zone, kind, label: ZONE[zone].name, detail: DETAIL[kind], unit };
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

/** The body with the part a measure reads coloured (bodyicon.js). */
export const MeasureIcon = ({ k }) => html`<${BodyIcon} k=${k}/>`;

/** A grid of the measures, each with its body picture: the part of the ones on the chart takes its line's colour. */
export function MeasureToggles({ keys, shown, toggle }) {
  return html`<div class="nu-mgrid nu-mtoggles" role="group" aria-label="Medidas en la gráfica">
    ${keys.map((k) => {
      const s = series(k),
        on = shown.includes(k);
      return html`<button type="button" class="nu-mtile" style=${{ "--part": colorOf(k) }} aria-pressed=${on} onClick=${() => toggle(k)}
        aria-label=${(on ? "Ocultar " : "Mostrar ") + s.label + " · " + s.detail}>
        <${BodyIcon} k=${k}/><span><b>${s.label}</b><small>${s.detail}</small></span></button>`;
    })}
  </div>`;
}

/** Which measures the chart shows, remembered on this device for this person; the best of each zone at first. */
export function useShown(person, keys) {
  const store = "nu-measures-" + person;
  const [chosen, choose] = useState(() => {
    try {
      return JSON.parse(localStorage.getItem(store));
    } catch {
      return null;
    }
  });
  const shown = Array.isArray(chosen) ? chosen : defaults(keys);
  const toggle = (k) => {
    const next = shown.includes(k) ? shown.filter((x) => x !== k) : [...shown, k];
    choose(next);
    try {
      localStorage.setItem(store, JSON.stringify(next));
    } catch {
      // A private window keeps the choice for this visit only.
    }
  };
  const only = (k) => {
    if (!shown.includes(k)) toggle(k);
  };
  return { shown, toggle, only };
}

// Render the same stroke in the chart and its key, including when a
// circumference and width share a colour.
export const dashOf = (key) => ({ width: "9 7", span: "14 6 2 6", definition: "2 6" })[series(key)?.kind];

const LEFT = 84,
  RIGHT = 584,
  TOP = 18,
  BOTTOM = 248;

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
  return html`<div class="nu-stack nu-evolution">
    ${
      keys.length
        ? html`<div class="nu-graph nu-evo-plot">
    <div class="nu-line nu-space"><small>Cambio relativo</small>
      <div class="nu-range">${[30, 90, 365].map(
        (n) => html`<button aria-pressed=${count === n} onClick=${() => range(n)}>${n === 365 ? "1 a" : n + "d"}</button>`,
      )}</div>
    </div>
    ${
      lines.length
        ? html`<svg class="nu-plot" viewBox="0 0 600 286" role="img" aria-label="Cambio de cada medida desde su primer valor del periodo"
      onPointerDown=${(e) => {
        const box = e.currentTarget.getBoundingClientRect();
        const i = Math.round(((((e.clientX - box.left) * 600) / box.width - LEFT) * (count - 1)) / (RIGHT - LEFT));
        const near = measured.reduce((a, b) => (Math.abs(b - i) < Math.abs(a - i) ? b : a), measured[0]);
        pick(near);
      }}>
      ${[top / 1.15, 0, -top / 1.15].map(
        (v) => html`<path d=${"M" + (LEFT - 4) + " " + y(v) + "H" + RIGHT} stroke=${v ? "#ffffff35" : "#ffffff75"} stroke-dasharray=${v ? "5 6" : undefined} stroke-width="1.5"/>
        <text x="0" y=${y(v) + 5}>${(v > 0 ? "+" : "") + fmt(v, 1)}%</text>`,
      )}
      ${at != null && html`<path d=${"M" + x(at) + " " + TOP + "V" + BOTTOM} stroke="#ffffff7a" stroke-width="2" stroke-dasharray="4 6"/>`}
      ${lines.map((s) => {
        const color = colorOf(s.key);
        return html`<g>
          ${s.points.length > 1 && html`<polyline points=${s.points.map((p) => x(p.i) + "," + y(p.change)).join(" ")} fill="none"
            stroke=${color} stroke-width="3.6" stroke-linejoin="round" stroke-linecap="round"
            stroke-dasharray=${dashOf(s.key)}/>`}
          ${s.points.filter((p) => p.i === at || s.points.length < 24).map(
            (p) => html`<circle cx=${x(p.i)} cy=${y(p.change)} r=${p.i === at ? 7 : 3.5}
              fill=${color} stroke="#0f2a3b" stroke-width=${p.i === at ? 2 : 1}/>`,
          )}
        </g>`;
      })}
      <text x=${LEFT - 4} y="278">${dateLabel(period[0].day)}</text><text x=${RIGHT} text-anchor="end" y="278">${dateLabel(day)}</text>
    </svg>
    ${
      readings.length > 0 &&
      html`<div class="nu-mreadings">
      <small>${at != null ? dateLabel(period[at].day) : ""} · cambio desde el primer valor del periodo</small>
      ${readings.map((s) => {
        const s2 = series(s.key);
        return html`<div class="nu-line nu-space"><span class="nu-line"><svg viewBox="0 0 32 8" aria-hidden="true"><path d="M2 4H30" stroke=${colorOf(s.key)}
          stroke-width="4" stroke-linecap="round" stroke-dasharray=${dashOf(s.key)}/></svg>${s2.label} · ${s2.detail}</span>
          <span><b>${fmt(s.point.value, 1)} ${s2.unit}</b> <small>${(s.point.change > 0 ? "+" : "") + fmt(s.point.change, 1)} %${s.point.day !== period[at].day ? " · " + dateLabel(s.point.day) : ""}</small></span></div>`;
      })}
    </div>`
    }
    <small>Toca la gráfica para consultar otra fecha.</small>`
        : html`<p>${shown.length ? "Sin medidas en este periodo." : "Elige una medida para verla."}</p>`
    }</div>
    <${MeasureToggles} keys=${keys} shown=${shown} toggle=${toggle}/>`
        : html`<p>Toca «+ Medidas» y haz una foto de frente y otra de perfil para empezar.</p>`
    }
  </div>`;
}
