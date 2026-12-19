import { names, samePlace } from "./places.js";
import { html, useState } from "../../vendor/preact-htm.js";
import { AT } from "./canon.js";
import { labels } from "./geometry.js";
import { sectionModel } from "./sections.js";
import { fmt, delta, dateLabel } from "./common.js";
import { evaluateZones, zonesSummary } from "./zones.js";

export function comparable(a, b) {
  return (
    a.scanV === b.scanV &&
    a.torsoCm === b.torsoCm &&
    a.manualScale === b.manualScale &&
    a.scene === b.scene &&
    samePlace(a,b.place || "home") &&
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

// The same landmarks as the canon, snapped to the nearest measured slice.
const landmarks = Object.entries(AT).map(([key, index]) => [labels[key], Math.round(index)]);

function Guides({ left }) {
  return landmarks.map(([name, i]) => {
    const point = left(i);
    if (!point) return null;
    const [x, y] = point;
    return html`<g>
      <text x="0" y=${y + 4} font-size="12" fill="#d4e7ef">${name}</text>
      <path d=${`M62 ${y}H${x}`} stroke="#bce2ef" opacity=".55" stroke-dasharray="2 3"/>
      <circle cx=${x} cy=${y} r="2.6" fill="#adffe6"/>
    </g>`;
  });
}

// Scale both readings together. A missing slice stays open rather than
// drawing a contour through an area the camera could not measure.
export function FrontSections({ samples, comparison, goal = false }) {
  const other = comparison?.length === 25 && comparison.every(Boolean) ? comparison : null;
  const scale = 106 / Math.max(55, ...samples.filter(Boolean), ...(other || []));
  const x = (w) => 191 - w * scale;
  const y = (i) => 20 + i * 7.5;
  const outline = (values) => {
    const side = (sign) => values.map((w, i) => [191 + sign * w * scale, y(i)].join(","));
    return [...side(-1), ...side(1).reverse()].join(" ");
  };
  return html`<svg class="nu-front" viewBox="0 0 310 220" role="img"
    aria-label=${goal ? "Tu silueta frontal y la de tus metas" : "Secciones frontales del pecho a la cadera"}>
    <path d="M191 6V214" stroke="#aadce0" opacity=".4" stroke-dasharray="3 5"/>
    ${samples.every(Boolean) && html`<polygon points=${outline(samples)} fill="#36e5bf22" stroke="#43e4c0" stroke-width="2"/>`}
    ${samples.map((w, i) => w && html`<path d=${`M${x(w)} ${y(i)}h${w * scale * 2}`} stroke="#43e4c0" opacity=".46"/>`)}
    ${other && html`<polygon points=${outline(other)} stroke=${goal ? "#d9c2ff" : "#ffbf70"} fill="none" stroke-width="2.4" stroke-dasharray="6 4"/>`}
    <${Guides} left=${(i) => samples[i] && [x(samples[i]), y(i)]}/>
  </svg>`;
}

export function Torso({ row, previous, ideal }) {
  const [angle, turn] = useState(35);
  const stack = sectionModel(row, angle);
  const earlier = sectionModel(previous, angle);
  const goal = sectionModel(ideal, angle);
  if (!stack) return null;
  // Fit the full end caps, including the near edge in profile.
  const full = [stack, earlier, goal].filter(Boolean).flatMap((model) =>
    model.levels.flatMap((l) => [...l.front, ...l.back]),
  );
  const unit = Math.min(
    108 / Math.max(...full.map(([x]) => Math.abs(x))),
    96 / Math.max(...full.map(([, y]) => Math.abs(y))),
  );
  const project = ([x, y]) => [191 + x * unit, 115 + y * unit];
  const screen = (points) => points.map((p) => project(p).map((v) => v.toFixed(1)).join(",")).join(" ");
  const { levels } = stack;
  const column = (j) => levels.map((l) => l.front[j]);
  const rim = (l) => screen([...l.front, ...l.back.slice().reverse()]);
  return html`<div class="nu-torso">
    <div class="nu-line nu-space"><span>Del pecho a la cadera</span><strong>≈ ${fmt(row.volume, 1)} l</strong></div>
    <svg viewBox="0 0 310 230" role="img" aria-label="Modelo elíptico del tronco construido con 25 cortes del frente y el perfil">
      <path d="M191 4V226" stroke="#aadce0" opacity=".4" stroke-dasharray="3 5"/>
      <polygon points=${rim(levels.at(-1))} fill="#36e5bf" opacity=".12"/>
      ${levels.map((l) => html`<polyline points=${screen(l.back)} fill="none" stroke="#85d4d7" opacity=".14"/>`)}
      ${[0, 4, 8, 12, 16, 20].map((j, i) => html`<polygon
        points=${screen([...column(j), ...column(j + 4).reverse()])} fill="#43e4c0"
        opacity=${[.08, .18, .32, .24, .16, .08][i]}/>`)}
      ${levels.map((l, i) => {
        const major = landmarks.some(([, at]) => at === i);
        return html`<polyline points=${screen(l.front)} fill="none"
          stroke=${major ? "#adffe6" : "#43e4c0"} stroke-width=${major ? 2 : 1} opacity=${major ? 1 : .55}/>`;
      })}
      ${[0, 4, 8, 12, 16, 20, 24].map((i) => html`<polyline points=${screen(column(i))}
        fill="none" stroke="#bffff9" opacity=${i === 0 || i === 24 ? ".9" : ".34"}/>`)}
      <polygon points=${rim(levels[0])} fill="#43e4c033" stroke="#adffe6" stroke-width="1.5"/>
      ${[earlier, goal].map((model) => model && html`<g stroke=${model === goal ? "#d9c2ff" : "#ffbf70"} fill="none">
        ${landmarks.map(([, i]) => html`<polyline points=${screen(model.levels[i].front)} stroke-width="1.5" stroke-dasharray="5 4"/>`)}
        ${["right", "left"].map((side) => html`<polyline points=${screen(model.levels.map((l) => l[side]))}
          stroke-width="2.6" stroke-dasharray="7 4"/>`)}
      </g>`)}
      <${Guides} left=${(i) => project(levels[i].left)}/>
    </svg>
    <input type="range" min="0" max="90" value=${angle} onInput=${(e) => turn(Number(e.target.value))} aria-label="Girar las secciones del tronco" aria-valuetext=${angle + " grados"}/>
    <div class="nu-line nu-space"><button type="button" onClick=${() => turn(0)}>Frente</button>
    <span>${angle}°</span><button type="button" onClick=${() => turn(90)}>Perfil</button></div>
    ${earlier && html`<small class="nu-earlier">Ámbar · ${dateLabel(previous.day)} · Cambio ${delta(row.volume - previous.volume, " l")}</small>`}
    ${goal && html`<small>Verde · medición actual. Violeta discontinuo · proyección con tus metas.</small>`}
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
  const line = pts.map((p) => p.map((n) => n.toFixed(1)).join(",")).join(" ");
  return html`<svg class=${"nu-zone-trend " + tone} viewBox="-4 -1 74 29" aria-hidden="true">
    <polygon points=${`0,26 ${line} 64,26`} opacity=".1" stroke="none"/>
    <polyline points=${line} fill="none" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"/>
    <circle cx=${x} cy=${y} r="5" stroke="none" opacity=".18"/><circle cx=${x} cy=${y} r="2.5"/></svg>`;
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
    <strong>Lectura del físico · ${names[row.place || "home"]}${row.place==="away" ? "" : " · Espejo "+row.scene}</strong>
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
          html`<div class="nu-torso"><${FrontSections} samples=${row.sections} comparison=${previous?.sections}/></div>`
    }
    <small>${samples} de 25 secciones frontales · ${row.torsoCm ? (row.manualScale ? "Torso medido" : "Torso estimado") + " · " + fmt(row.torsoCm, 1) + " cm" : "Escala por altura"}${row.rectified ? " · Perspectiva corregida" : ""}${previous && !row.depths && previous.sections ? " · Anterior en ámbar" : ""}</small>
    ${messages.map((msg) => html`<p>${msg}</p>`)}
    ${row.waist && row.hip && html`<small>Relación cintura / cadera · ${fmt(row.waist / row.hip, 2)} por perímetro</small>`}
    <small>${!previous ? "Primera referencia comparable. " : ""}La ropa, el giro y la respiración cambian el contorno. Una foto no mide fuerza, grasa ni masa muscular.</small>
  </div>`;
}
