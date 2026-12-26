import { html, useState } from "../../vendor/preact-htm.js";
import { fmt, delta, dateLabel, ico } from "./common.js";
import { dayIndex, shift } from "./model.js";
const kg = (n) => fmt(n, 2) + " kg";
const grams = (n) => fmt(Math.abs(Math.round(n * 1000))) + " g";

export function Factors({ row }) {
  const effects = Object.entries(row.factors).sort((a, b) => Math.abs(b[1]) - Math.abs(a[1]));
  const max = Math.max(0.001, ...effects.map(([, v]) => Math.abs(v)));
  return html`<div class="nu-stack">
    <small>Peso de partida · ${kg(row.baseline)}${row.since && row.since !== shift(row.day, -1) ? " del " + dateLabel(row.since) : ""}${row.issued ? " · Emitida " + new Date(row.issued).toLocaleString("es-ES") : ""} · Modelo ${row.version || 1}</small>
    ${effects
      .filter(([, v]) => Math.abs(v) >= 0.005)
      .slice(0, 7)
      .map(
        ([k, v]) => html`<div class="nu-effect">
      <span>${k}</span><div><i style=${{ width: (Math.abs(v) / max) * 50 + "%", left: v > 0 ? "50%" : 50 + (v / max) * 50 + "%", background: v > 0 ? "#9472e5" : "#1ba987" }} /></div>
      <b>${delta(Math.round(v * 1000), " g")}</b>
    </div>`,
      )}
    ${!effects.some(([, v]) => Math.abs(v) >= 0.005) && html`<small>Sin ajuste sobre el último pesaje.</small>`}
    ${
      row.adjustmentShare != null &&
      row.trained >= 7 &&
      (row.version || 1) < 4 &&
      html`<small>Se aplicó el ${fmt(row.adjustmentShare * 100)} % de la corrección según el error reciente.
    ${row.weeklyShare > 0 ? "El modelo con ciclo semanal aportó un " + fmt(row.weeklyShare * 100) + " % de esa corrección." : ""}</small>`
    }
    ${row.version >= 4 && html`<small>Pesan más los cálculos que mejor aciertan contigo: modelo del cuerpo ${fmt((row.adjustmentShare - row.learnedShare) * 100)} %, con corrección aprendida ${fmt(row.learnedShare * 100)} %, repetir el último peso ${fmt((1 - row.adjustmentShare) * 100)} %.</small>`}
    <small>Contribuciones estadísticas. No implican causalidad. La hidratación y el momento del pesaje pueden mover la báscula.</small>
  </div>`;
}

function ForecastPlot({ values, current, select }) {
  const extent = values.flatMap((p) => [p.actual, p.predicted - (p.band ?? 0), p.predicted + (p.band ?? 0)]);
  const lo = Math.min(...extent),
    hi = Math.max(...extent);
  const x = (t) => 10 + (500 * (t - start)) / Math.max(1, end - start);
  const start = dayIndex(values[0].day),
    end = dayIndex(values.at(-1).day);
  const y = (kg) => 128 - (114 * (kg - lo)) / Math.max(hi - lo, 0.1);
  const xx = (p) => x(dayIndex(p.day));
  const trace = (key) =>
    values
      .map((p, i) => (i && dayIndex(p.day) - dayIndex(values[i - 1].day) === 1 ? "L" : "M") + xx(p) + " " + y(p[key]))
      .join("");
  function focus(e) {
    const svg = e.currentTarget,
      matrix = svg.getScreenCTM();
    if (!matrix) return;
    const px = new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse()).x;
    const p = values.reduce((best, p) => (Math.abs(xx(p) - px) < Math.abs(xx(best) - px) ? p : best));
    select(p.day);
  }
  return html`<div class="nu-fit-graph">
    <svg viewBox="0 0 520 140" aria-label="Pesajes y previsiones por día con su margen histórico" role="img"
      onPointerDown=${focus} onPointerMove=${(e) => {
        if (e.buttons === 1) focus(e);
      }}>
      ${[14, 71, 128].map((v) => html`<path d=${"M10 " + v + "H510"} stroke="var(--line)" stroke-dasharray="4 4"/>`)}
      ${values
        .filter((p) => p.band != null)
        .map(
          (p) => html`<path d=${"M" + xx(p) + " " + y(p.predicted - p.band) + " V" + y(p.predicted + p.band)}
        stroke="#9871ef" stroke-opacity=".15" stroke-linecap="round" stroke-width=${Math.min(14, 330 / (end - start))}/>`,
        )}
      <path d=${"M" + xx(current) + " 6V135"} stroke="var(--text-2)" stroke-opacity=".55" stroke-dasharray="3 3"/>
      ${["actual", "predicted"].map((key, i) => {
        const color = i ? "#9871ef" : "#18a380";
        return html`<path d=${trace(key)} stroke=${color} stroke-dasharray=${i ? "6 4" : null} fill="none" stroke-width="2.7" stroke-linejoin="round"/>
        ${values.map(
          (p) => html`<circle cx=${xx(p)} cy=${y(p[key])} r=${p === current ? 5.8 : 2.5} fill=${color}
         stroke=${p === current ? "var(--surface-solid)" : "none"} stroke-width="1.5"/>`,
        )}`;
      })}
    </svg>
    <div class="nu-line nu-space"><small>${dateLabel(values[0].day)}</small><small>${dateLabel(values.at(-1).day)}</small></div>
  </div>`;
}

export function ForecastFit({ result, count, setCount }) {
  const [picked, select] = useState(null);
  const { mae, base, values, bias, gain, change, bands, hits, missing } = result;
  const current = values.find((p) => p.day === picked) || values.at(-1);
  const i = values.indexOf(current);
  return html`<div class="nu-line nu-space">
    <strong>Ajuste a tus pesajes</strong>
    <div class="nu-range">${[7, 30, 90].map(
      (n) =>
        html`<button aria-pressed=${n === count} onClick=${() => {
          select(null);
          setCount(n);
        }}>${n}d</button>`,
    )}</div>
  </div>
  ${
    current &&
    html`<div class="nu-data"><div><small>Error medio absoluto</small><b>${grams(mae)}</b></div>
    <div><small>Repetir último peso</small><b>${grams(base)}</b></div>
    <div><small>Sesgo</small><b>${delta(Math.round(1000 * bias), " g")}</b></div></div>
    <p>${
      Math.abs(gain) < 0.0005
        ? "Igual error medio que al repetir el último peso."
        : grams(gain) + (gain > 0 ? " menos" : " más") + " de error medio que al repetir el último peso."
    }
    ${" " + values.length} comparaciones${missing ? " · " + missing + " sin pesaje" : ""}.</p>
    ${values.length > 1 && html`<${ForecastPlot} values=${values} current=${current} select=${select}/>`}
    <div class="nu-line nu-space nu-focus">
      <button class="nu-icon" aria-label="Predicción anterior" disabled=${!i} onClick=${() => select(values[i - 1].day)}>${ico("back")}</button>
      <div aria-live="polite"><b>${dateLabel(current.day)}</b>
        <span><i/>Real ${kg(current.actual)}</span><span><i/>Previsto ${kg(current.predicted)}</span>
      </div>
      <button class="nu-icon" aria-label="Predicción siguiente" disabled=${i === values.length - 1} onClick=${() => select(values[i + 1].day)}>${ico("chevron")}</button>
    </div>
    <small>${Math.abs(current.error) < 0.0005 ? "Coincide con la báscula" : "Predicción " + grams(current.error) + (current.error > 0 ? " por encima" : " por debajo")}
    ${current.hit == null ? "" : " · " + (current.hit ? "Dentro" : "Fuera") + " del margen de ±" + grams(current.band)}.</small>
    <details><summary>Cómo se calculó para el ${dateLabel(current.day)}</summary><${Factors} row=${current}/></details>
    ${
      bands > 0 &&
      html`<div class="nu-inset nu-stack">
      <div class="nu-line nu-space"><strong>Dentro del margen</strong><b>${hits} de ${bands} · ${fmt((hits * 100) / bands)} %</b></div>
      <progress aria-label="Pesajes dentro del margen" max=${bands} value=${hits}/>
      <small>Las bandas violetas se ajustan solas para acertar cuatro de cada cinco pesajes: se ensanchan al fallar y se estrechan al acertar.</small>
    </div>`
    }
    ${change != null && html`<small>${Math.abs(change) < 0.0005 ? "Error estable" : (change < 0 ? "El error bajó " : "El error subió ") + grams(change)} entre las dos mitades de la muestra.</small>`}`
  }`;
}
