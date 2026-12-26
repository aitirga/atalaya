import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { delta, dateLabel, fmt } from "./common.js";
import { Pills } from "../pills.js";
import { history, dayIndex, shift } from "./model.js";
import { at, levels, project, reach, steady } from "./outlook.js";

const RANGES = [
  { value: 30, label: "30 días", look: 14 },
  { value: 90, label: "90 días", look: 42 },
  { value: 365, label: "1 año", look: 182 },
];
const [LEFT, RIGHT, TOP, FLOOR] = [44, 592, 16, 176];

// The next eleven months need no year.
const month = (today, n) =>
  new Date(shift(today, Math.round(n)) + "T12:00").toLocaleDateString("es-ES", { month: "long", ...(n > 330 && { year: "numeric" }) });

/** When the target arrives, in words: a month for the far ones, with the span the margin allows. */
export function arrival(today, points, target) {
  const goal = reach(points, target);
  if (!goal) return null;
  const when = (n) => (n == null ? null : month(today, n));
  if (goal.days == null) return "dentro de más de un año";
  if (goal.days < 45) return "hacia el " + dateLabel(shift(today, Math.round(goal.days)));
  const [early, mid, late] = [when(goal.early), when(goal.days), when(goal.late)];
  return "hacia " + mid + (early === late ? "" : late ? " (entre " + early + " y " + late + ")" : " (no antes de " + early + ")");
}

/** The weight without its noise: the level with its margin, every weigh-in, and where it is heading. */
export function Graph({ days, day, cfg, energy, data }) {
  const [picked, range] = useState(30),
    [selection, pick] = useState(null);
  useEffect(() => pick(null), [day]);
  const { body, today } = data;
  // A short diary fills the graph instead of leaving most of a year empty.
  const oldest = Object.keys(days).reduce((a, d) => (days[d].weight && d < a ? d : a), day);
  const count = Math.max(30, Math.min(picked, dayIndex(day) - dayIndex(oldest) + 1));
  const items = history(days, day, count);
  const known = levels(body, day, count);
  // A past day shows its past. Only today knows where it is going.
  const look = day === today && body ? RANGES.find((r) => r.value === picked).look : 0;
  const future = look ? project(body).filter((p) => p.days < look).concat(at(project(body), look)) : [];
  const weights = items.map((d, i) => ({ ...d, i })).filter((d) => d.weight);
  const target = cfg.target;
  const values = [
    ...weights.map((d) => d.weight),
    ...known.flatMap((p) => [p.kg - p.margin, p.kg + p.margin]),
    ...future.flatMap((p) => [p.kg - p.margin, p.kg + p.margin]),
  ];
  if (target && values.length && Math.min(...values.map((v) => Math.abs(v - target))) < 4) values.push(target);
  const lo = Math.min(...values) - 0.3,
    hi = Math.max(...values) + 0.3;
  const x = (i) => LEFT + ((RIGHT - LEFT) * i) / (count - 1 + look),
    y = (v) => TOP + ((FLOOR - TOP) * (hi - v)) / (hi - lo);
  const start = dayIndex(items[0].day);
  const line = (list, px, value) => list.map((p, i) => (i ? "L" : "M") + px(p).toFixed(1) + " " + y(value(p)).toFixed(1)).join("");
  const ribbon = (list, px) =>
    line(list, px, (p) => p.kg + p.margin) + line([...list].reverse(), px, (p) => p.kg - p.margin).replace("M", "L") + "Z";
  const past = (p) => x(p.i),
    next = (p) => x(count - 1 + p.days);
  const index = selection ?? weights.at(-1)?.i ?? count - 1;
  const ahead = index > count - 1 ? at(project(body), index - count + 1) : null;
  const current = ahead ? null : items[index];
  const level = current && body?.days?.[current.day];
  const chosen = shift(items[0].day, index);
  const bars = count <= 90;
  // Days nobody wrote down, or only in part: an estimate from the habits and the later weigh-ins.
  const guesses = (energy && body?.unwritten) || {};
  const maxFood = Math.max(1, ...items.map((d) => Math.max(d.kcal || 0, guesses[d.day]?.[0] || 0))),
    maxSport = Math.max(1, ...items.map((d) => d.minutes || 0));
  const bar = Math.max(1, (0.36 * (RIGHT - LEFT)) / (count + look));
  const goal = look && arrival(today, steady(body), target);
  const focus = (e) => {
    const matrix = e.currentTarget.getScreenCTM();
    if (!matrix) return;
    const px = new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse()).x;
    pick(Math.max(0, Math.min(count - 1 + look, Math.round(((px - LEFT) * (count - 1 + look)) / (RIGHT - LEFT)))));
  };
  return html`<div class="nu-card nu-graph">
    <div class="nu-line nu-space nu-graph-head"><h3>Evolución del peso</h3>
      <${Pills} label="Periodo" value=${picked} options=${RANGES} onChange=${(n) => { range(n); pick(null); }}/></div>
    <div class="nu-line nu-space" aria-live="polite">
      <strong class=${"nu-big" + (ahead ? " nu-ahead" : "")}>${ahead ? "≈ " + fmt(ahead.kg, 1) : fmt(level?.[0] ?? current?.weight, 1)}<small> kg${ahead ? " ± " + fmt(ahead.margin, 1) : ""}</small></strong>
      <span class="nu-person">${dateLabel(chosen)}${current?.weight ? " · báscula " + fmt(current.weight, 1) : ""}</span></div>
    ${
      values.length
        ? html`<svg class="nu-plot" viewBox=${"0 0 600 " + (bars ? 250 : 206)} role="img"
      aria-label="Tu nivel de peso con su margen, los pesajes y la proyección"
      onPointerDown=${focus} onPointerMove=${(e) => { if (e.pointerType === "mouse" || e.buttons === 1) focus(e); }}>
      ${[0.12, 0.5, 0.88].map((k) => lo + k * (hi - lo)).map((v) => html`<path d=${"M" + LEFT + " " + y(v) + "H" + RIGHT} stroke="#ffffff1c"/>
        <text x="0" y=${y(v) + 5}>${fmt(v, 1)}</text>`)}
      ${target && target >= lo && target <= hi && html`<path d=${"M" + LEFT + " " + y(target) + "H" + RIGHT} stroke="#baf786" stroke-dasharray="3 6"/>
        <text x=${LEFT + 4} y=${y(target) - 6}>Objetivo</text>`}
      ${future.length > 1 && html`<path d=${ribbon(future, next)} fill="#baf786" opacity=".16"/>
        <path d=${line(future, next, (p) => p.kg)} fill="none" stroke="#baf786" stroke-width="2.5" stroke-dasharray="6 6"/>`}
      ${known.length > 1 && html`<path d=${ribbon(known, past)} fill="#52e3be" opacity=".2"/>
        <path d=${line(known, past, (p) => p.kg)} fill="none" stroke="#52e3be" stroke-width="3" stroke-linejoin="round" stroke-linecap="round"/>`}
      ${weights.map((d) => html`<circle cx=${x(d.i)} cy=${y(d.weight)} r=${d.i === index ? 6 : count > 90 ? 1.6 : 3} fill="#fff" opacity=${d.i === index ? 1 : 0.55}/>`)}
      ${bars && items.map((d, i) => html`${guesses[d.day] && html`<rect x=${x(i) - bar - 0.5} y=${222 - (guesses[d.day][0] / maxFood) * 30} width=${bar} height=${(guesses[d.day][0] / maxFood) * 30} rx="2" fill="#ffb57122" stroke="#ffb571" stroke-width="1" stroke-dasharray="2 2"/>`}${energy && d.kcal > 0 && html`<rect x=${x(i) - bar - 0.5} y=${222 - (d.kcal / maxFood) * 30} width=${bar} height=${(d.kcal / maxFood) * 30} rx="2" fill="#ffb571" opacity=${d.closed ? 1 : 0.45}/>`}
        ${d.minutes > 0 && html`<rect x=${x(i) + 0.5} y=${222 - (d.minutes / maxSport) * 30} width=${bar} height=${(d.minutes / maxSport) * 30} rx="2" fill="#88baff"/>`}`)}
      <path d=${"M" + x(index) + " 10V" + (bars ? 224 : 180)} stroke="#ffffff66" stroke-dasharray="3 4"/>
      <text x=${LEFT} y=${bars ? 246 : 202}>${dateLabel(items[0].day)}</text>
      ${look > 0 && html`<text x=${x(count - 1)} text-anchor="middle" y=${bars ? 246 : 202}>Hoy</text>`}
      <text x=${RIGHT} text-anchor="end" y=${bars ? 246 : 202}>${dateLabel(shift(day, look))}</text>
    </svg>
    <div class="nu-legend nu-keys"><span style="--c:#52e3be">Tu nivel</span><span style="--c:#fff">Báscula</span>
      ${look > 0 && html`<span style="--c:#baf786">Proyección</span>`}
      ${bars && energy && html`<span style="--c:#ffb571">Comidas${items.some((d) => guesses[d.day]) ? " (a trazos, estimadas)" : ""}</span>`}${bars && html`<span style="--c:#88baff">Deporte</span>`}</div>
    <small>${
      ahead
        ? "Lo más probable, con un margen que acierta cuatro de cada cinco veces."
        : selection != null && guesses[current.day]
          ? (current.kcal > 0 ? fmt(current.kcal) + " kcal apuntadas. " : "Sin comidas apuntadas. ") + "Estimación: unas " + fmt(guesses[current.day][0]) + " ± " + fmt(guesses[current.day][1]) + " kcal en todo el día, por tus hábitos y tu peso posterior. No se añade al diario."
        : selection != null && (current.minutes || current.kcal)
          ? [current.minutes && fmt(current.minutes) + " min de deporte", energy && current.kcal > 0 && fmt(current.kcal) + " kcal"].filter(Boolean).join(" · ")
          : goal
            ? "Al ritmo del último mes, " + fmt(target, 1) + " kg " + goal + "."
            : "Toca la curva para ver cada día."
    }</small>`
        : html`<p>Sin mediciones en este periodo. Registra una para empezar la curva.</p>`
    }
  </div>`;
}

const PARTS = [
  ["fat", "Grasa", "#e07b39"],
  ["lean", "Masa magra", "#0f9f80"],
  ["water", "Agua y digestión", "#7a6bf0"],
];

function told(c, energy) {
  const moved = Math.abs(c.tissue) < c.margin ? null : c.tissue;
  const water = Math.abs(c.water) >= 0.4 && Math.abs(c.water) > Math.abs(c.tissue);
  const first =
    moved == null
      ? "Tu peso de fondo apenas ha cambiado: lo que marca la báscula entra en el margen."
      : "Has " + (moved < 0 ? "perdido" : "ganado") + " alrededor de " + fmt(Math.abs(moved), 1) + " kg de peso real" + (water ? ". Otros " + fmt(Math.abs(c.water), 1) + " kg de la báscula son agua." : ", sin contar el agua.");
  if (!energy || c.intake == null) return first;
  const gap = Math.round((c.intake - c.upkeep) / 10) * 10;
  const guessed = c.guessed ? " Cuenta " + (c.guessed === 1 ? "un día" : c.guessed + " días") + " sin apuntar, con lo que se estima que comiste." : "";
  return first + " Comiste de media " + (Math.abs(gap) < 50 ? "lo que gastas" : fmt(Math.abs(gap)) + " kcal al día por " + (gap < 0 ? "debajo" : "encima") + " de lo que gastas") + "." + guessed;
}

/** What the scale's change was made of. */
export function Changes({ data, energy }) {
  const changes = data.body?.changes || [];
  const [days, pick] = useState(30);
  const c = changes.find((x) => x.days === days) || changes.at(-1);
  if (!c) return null;
  const values = { fat: c.fat, lean: c.tissue - c.fat, water: c.water };
  const max = Math.max(0.5, ...Object.values(values).map(Math.abs));
  return html`<div class="nu-card nu-changes">
    <div class="nu-line nu-space"><h3>Qué ha cambiado</h3>
      <${Pills} label="Periodo" value=${c.days} options=${changes.map((x) => ({ value: x.days, label: x.days + " días" }))} onChange=${pick}/></div>
    <div class="nu-parts">
      ${PARTS.map(([key, label, color]) => {
        const v = values[key],
          size = (Math.abs(v) / max) * 50;
        return html`<div class="nu-part"><span>${label}</span>
          <div><i style=${{ background: color, width: Math.max(0.6, size) + "%", left: v < 0 ? 50 - size + "%" : "50%" }}/></div>
          <b>${delta(Math.round(10 * v) / 10, " kg")}</b></div>`;
      })}
    </div>
    <p>${told(c, energy)}</p>
    <small>Estimación con margen de ±${fmt(c.margin, 1)} kg en el peso de fondo. El reparto entre grasa y masa magra es el habitual para tu cuerpo, no una medición.</small>
  </div>`;
}
