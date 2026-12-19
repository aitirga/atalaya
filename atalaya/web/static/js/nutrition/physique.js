import { html, useState } from "../../vendor/preact-htm.js";
import { sectionModel } from "./sections.js";
import { fmt, delta, dateLabel } from "./common.js";
import { evaluateZones, zonesSummary } from "./zones.js";

export function comparable(a, b) {
  return (
    a.torsoCm === b.torsoCm &&
    a.manualScale === b.manualScale &&
    a.scene === b.scene &&
    a.stature === b.stature &&
    a.rectified === b.rectified &&
    a.paired === b.paired
  );
}

// Relative shape from segmented sections. Describe the external contour, not body composition.
export function describeShape(row, previous) {
  const messages = [];
  const { chestWidth: chest, waistWidth: waist, bellyWidth: belly, hipWidth: hip } = row;
  if (chest && waist && hip) {
    const difference = 100 * (chest / hip - 1);
    messages.push(
      Math.abs(difference) < 5
        ? "Pecho y cadera tienen un ancho frontal similar."
        : (difference > 0 ? "El pecho es un " : "La cadera es un ") +
            fmt(100 * (Math.max(chest, hip) / Math.min(chest, hip) - 1)) +
            " % más " +
            (difference > 0 ? "ancho que la cadera." : "ancha que el pecho."),
    );
    const taper = 100 * (1 - waist / ((chest + hip) / 2));
    messages.push(
      Math.abs(taper) < 4
        ? "El torso mantiene una anchura bastante uniforme."
        : "La cintura es un " +
            fmt(Math.abs(taper)) +
            " % más " +
            (taper > 0 ? "estrecha" : "ancha") +
            " que la media de pecho y cadera.",
    );
  }
  if (waist && belly) {
    const d = belly - waist;
    messages.push(
      Math.abs(d) < 1
        ? "El abdomen y la cintura tienen anchuras próximas."
        : "El abdomen mide " + fmt(Math.abs(d), 1) + " cm " + (d > 0 ? "más" : "menos") + " de ancho que la cintura.",
    );
  }
  if (previous) {
    const changes = [
      ["chestWidth", "pecho"],
      ["waistWidth", "cintura"],
      ["bellyWidth", "abdomen"],
      ["hipWidth", "cadera"],
    ]
      .filter(([k]) => row[k] && previous[k])
      .map(([k, label]) => ({ label, cm: row[k] - previous[k] }))
      .sort((a, b) => Math.abs(b.cm) - Math.abs(a.cm));
    if (changes.length) {
      const max = changes[0];
      messages.push(
        "Desde el " +
          dateLabel(previous.day) +
          ", la mayor diferencia frontal está en " +
          max.label +
          " (" +
          delta(max.cm, " cm") +
          "). Comprueba si se repite con la misma postura.",
      );
    }
  }
  return messages;
}

export function silhouette(samples) {
  const points = samples.map((v, i) => [v, i]).filter(([v]) => v);
  const coords = (sign) => points.map(([v, i]) => [85 + sign * v * 1.6, 12 + i * 4.9].join(","));
  return [...coords(-1), ...coords(1).reverse()].join(" ");
}

export function Torso({ row, previous, ideal }) {
  const [angle, turn] = useState(35);
  const stack = sectionModel(row, angle);
  const earlier = sectionModel(previous, angle);
  const goal = sectionModel(ideal, angle);
  if (!stack) return null;
  const full = [...stack.outline, ...(earlier?.outline || []), ...(goal?.outline || [])];
  const unit = Math.min(
    115 / Math.max(...full.map(([x]) => Math.abs(x))),
    82 / Math.max(...full.map(([, y]) => Math.abs(y))),
  );
  const screen = (points) =>
    points.map(([x, y]) => [(150 + x * unit).toFixed(1), (115 + y * unit).toFixed(1)].join(",")).join(" ");
  const { levels } = stack;
  return html`<div class="nu-torso">
    <div class="nu-line nu-space"><span>Del pecho a la cadera</span><strong>≈ ${fmt(row.volume, 1)} l</strong></div>
    <svg viewBox="0 0 300 230" role="img" aria-label="Modelo elíptico del tronco construido con 25 cortes del frente y el perfil">
      <path d="M25 55H275 M25 115H275 M25 175H275 M150 8V222" stroke="#aadce0" opacity=".27" stroke-dasharray="2 5"/>
      <polygon points=${screen(stack.outline)} fill="#36e5bf" opacity=".07"/>
      ${levels.map((l, i) => html`<polyline points=${screen(l.back)} fill="none" stroke="#85d4d7" opacity=${i === 0 ? ".95" : ".21"} stroke-width="1"/>`)}
      ${levels.map(
        (l, i) => html`<polyline points=${screen(l.front)} fill="none"
        stroke=${i % 8 === 0 ? "#baff94" : "#43e4c0"} stroke-width=${i % 8 === 0 ? 1.9 : 1.05} opacity=".92"/>`,
      )}
      ${[0, 4, 8, 12, 16, 20, 24].map(
        (i) => html`<polyline points=${screen(levels.map((l) => l.front[i]))}
        fill="none" stroke="#bffff9" opacity=${i === 0 || i === 24 ? ".9" : ".36"} stroke-width="1.1"/>`,
      )}
      ${
        earlier &&
        [-1, 1].map(
          (s) => html`<polyline points=${screen(earlier.levels.map((l) => (s === 1 ? l.right : l.left)))}
        stroke="#ffbf70" stroke-width="2" fill="none" stroke-dasharray="4 3"/>`,
        )
      }
      ${goal && html`<polygon points=${screen(goal.outline)} fill="#c9a8ff" opacity=".1"/>
        ${[0, 8, 16, 24].map((i) => html`<polyline points=${screen(goal.levels[i].front)} fill="none" stroke="#d9c2ff" stroke-width="1.4" opacity=".75"/>`)}
        ${[-1, 1].map((s) => html`<polyline points=${screen(goal.levels.map((l) => (s === 1 ? l.right : l.left)))}
          stroke="#d9c2ff" stroke-width="2.6" fill="none" stroke-dasharray="7 4"/>`)}`}
    </svg>
    <input type="range" min="0" max="90" value=${angle} onInput=${(e) => turn(Number(e.target.value))} aria-label="Girar las secciones del tronco" aria-valuetext=${angle + " grados"}/>
    <div class="nu-line nu-space"><button type="button" onClick=${() => turn(0)}>Frente</button>
    <span>${angle}°</span><button type="button" onClick=${() => turn(90)}>Perfil</button></div>
    ${earlier && html`<small>Ámbar · ${dateLabel(previous.day)} · Cambio ${delta(row.volume - previous.volume, " l")}</small>`}
    ${goal && html`<small>Violeta · tu cuerpo con las metas: misma cadera y hombros, cintura y abdomen recortados, pecho al canon.</small>`}
  </div>
  <small>Forma aproximada con secciones elípticas centradas. Desliza para girar entre las dos vistas.</small>`;
}

/** A small line of the last sessions, the newest point marked. */
function Trend({ values, tone }) {
  if (values.length < 2) return null;
  const lo = Math.min(...values),
    hi = Math.max(...values),
    span = hi - lo || 1;
  const pts = values.map((v, i) => [(i * 64) / (values.length - 1), 22 - ((v - lo) / span) * 18]);
  const [x, y] = pts.at(-1);
  return html`<svg class=${"nu-zone-trend " + tone} viewBox="-3 0 70 26" aria-hidden="true">
    <polyline points=${pts.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ")} fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx=${x} cy=${y} r="3"/></svg>`;
}

/** Shoulders, chest, biceps and abdomen, each read on its own: value, proportion, change and trend. */
export function Zones({ row, previous, history = [] }) {
  const zones = evaluateZones(row, previous, history);
  if (!zones.some((z) => z.cm != null)) return null;
  const summary = zonesSummary(zones);
  return html`<div class="nu-zones">
    <div class="nu-line nu-space"><strong>Evaluación por zonas</strong>${previous && html`<small>Frente al ${dateLabel(previous.day)}</small>`}</div>
    <div class="nu-zone-grid">
      ${zones.map(
        (z) => html`<div class=${"nu-zone " + z.tone}>
        <div class="nu-line nu-space"><small>${z.name}</small><em>${z.status}</em></div>
        ${
          z.cm == null
            ? html`<b class="nu-zone-none">—</b><small>${z.key === "shoulder" ? "Relaja y nivela los hombros" : "Repite con el torso despejado"}</small>`
            : html`<b>${fmt(z.cm, 1)}<small> cm</small></b>
          <small>${z.kind}${z.change != null ? " · " + delta(z.change, " cm") : ""}</small>
          ${z.proportion && html`<small class="nu-zone-ratio">${z.proportion}</small>`}
          <${Trend} values=${z.trend} tone=${z.tone}/>`
        }
      </div>`,
      )}
    </div>
    ${row.shoulderSpan && html`<small>Distancia frontal entre los centros estimados de los hombros. Un cambio puede deberse al giro o a cómo sujetas el móvil.</small>`}
    ${!row.shoulderSpan && (row.shoulder || row.shoulderWidth) && html`<small>Medición antigua de hombros por silueta. Se conserva en una serie aparte.</small>`}
    ${summary && html`<p class="nu-zone-summary">${summary}</p>`}
  </div>`;
}

export function Physique({ row, previous, history = [], ideal = null }) {
  if (!row?.scene) return null;
  const messages = describeShape(row, previous);
  const samples = row.sections?.filter(Boolean).length || 0;
  return html`<div class="nu-inset nu-stack">
    <strong>Lectura del físico · Espejo ${row.scene}</strong>
    <${Zones} row=${row} previous=${previous} history=${history}/>
    ${row.definition != null && html`<div class="nu-zone first">
      <div class="nu-line nu-space"><strong>Definición visual</strong><b>${fmt(row.definition, 1)}<small> / 10</small></b></div>
      <meter min="0" max="10" value=${row.definition} aria-label="Contraste del torso"></meter>
      <small>${previous?.definition != null ? delta(row.definition - previous.definition, " puntos") + " · " : ""}
        Estimación experimental del contraste de luces y sombras entre pecho y abdomen. Compara con la misma luz y postura.</small>
    </div>`}
    ${
      row.volume && row.depths?.every(Boolean) && row.sections?.every(Boolean)
        ? html`<${Torso} row=${row} previous=${previous} ideal=${ideal}/>`
        : samples >= 20 &&
          html`<svg viewBox="0 0 170 142" style="height:156px;width:100%" role="img" aria-label="Secciones frontales del pecho a la cadera">
      ${samples === 25 && html`<polygon points=${silhouette(row.sections)} fill="#3ec69b24" stroke="var(--ok)" stroke-width="1.5"/>`}
      ${row.sections.map((v, i) => v && html`<path d=${"M" + (85 - v * 1.6) + " " + (12 + i * 4.9) + "h" + v * 3.2} stroke="var(--ok)" opacity=".34"/>`)}
      ${previous?.sections?.every(Boolean) && html`<polygon points=${silhouette(previous.sections)} fill="none" stroke="#dc9232" stroke-width="1.5" stroke-dasharray="4 2"/>`}
    </svg>`
    }
    <small>${samples} de 25 secciones frontales · ${row.torsoCm ? (row.manualScale ? "Torso medido" : "Torso estimado") + " · " + fmt(row.torsoCm, 1) + " cm" : "Escala por altura"}${row.rectified ? " · Perspectiva corregida" : ""}${previous && !row.depths && previous.sections ? " · Anterior en ámbar" : ""}</small>
    ${messages.map((msg) => html`<p>${msg}</p>`)}
    ${row.waist && row.hip && html`<small>Relación cintura / cadera · ${fmt(row.waist / row.hip, 2)} por perímetro</small>`}
    <small>${!previous ? "Primera referencia comparable. " : ""}La ropa, el giro y la respiración cambian el contorno. Una foto no mide fuerza, grasa ni masa muscular.</small>
  </div>`;
}
