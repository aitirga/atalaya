import { html, useState } from "../../vendor/preact-htm.js";
import { fmt, dateLabel } from "./common.js";
import { dayIndex, shift } from "./model.js";
import { at, project } from "./outlook.js";
import { arrival } from "./weight.js";

const DIGESTION = 0.1;

/** Basal, movement and digestion: what the equations and the watch say a normal day burns. */
export function spending(energy) {
  if (!energy) return null;
  const active = energy.active ?? 0;
  const digestion = Math.round(((energy.basal + active) * DIGESTION) / (1 - DIGESTION));
  return { basal: energy.basal, active, digestion, total: energy.basal + active + digestion };
}

function Trace({ upkeep, today }) {
  const points = Object.entries(upkeep || {})
    .map(([day, [kcal, margin]]) => ({ t: dayIndex(day), day, kcal, margin }))
    // The first weeks only knew the equations.
    .filter((p, i) => i >= 21 && p.day > shift(today, -181));
  const [picked, pick] = useState(null);
  if (points.length < 28) return null;
  const values = points.flatMap((p) => [p.kcal - p.margin, p.kcal + p.margin]);
  const middle = (Math.min(...values) + Math.max(...values)) / 2;
  const half = Math.max(250, (Math.max(...values) - Math.min(...values)) / 2);
  const [lo, hi] = [middle - half, middle + half];
  const x = (p) => 4 + (512 * (p.t - points[0].t)) / (points.at(-1).t - points[0].t),
    y = (v) => 8 + (84 * (hi - v)) / (hi - lo);
  const line = (list, value) => list.map((p, i) => (i ? "L" : "M") + x(p).toFixed(1) + " " + y(value(p)).toFixed(1)).join("");
  const current = points.find((p) => p.day === picked) || points.at(-1);
  const focus = (e) => {
    const matrix = e.currentTarget.getScreenCTM();
    if (!matrix) return;
    const px = new DOMPoint(e.clientX, e.clientY).matrixTransform(matrix.inverse()).x;
    pick(points.reduce((a, b) => (Math.abs(x(b) - px) < Math.abs(x(a) - px) ? b : a)).day);
  };
  return html`<div class="nu-upkeep">
    <svg viewBox="0 0 520 100" role="img" aria-label="Mantenimiento estimado cada día, con su margen"
      onPointerDown=${focus} onPointerMove=${(e) => { if (e.pointerType === "mouse" || e.buttons === 1) focus(e); }} onPointerLeave=${() => pick(null)}>
      <path d=${line(points, (p) => p.kcal + p.margin) + line([...points].reverse(), (p) => p.kcal - p.margin).replace("M", "L") + "Z"} fill="#0f9f80" opacity=".16"/>
      <path d=${line(points, (p) => p.kcal)} fill="none" stroke="#0f9f80" stroke-width="2.5" stroke-linejoin="round"/>
      <circle cx=${x(current)} cy=${y(current.kcal)} r="5" fill="#0f9f80" stroke="var(--surface-solid)" stroke-width="2"/>
    </svg>
    <div class="nu-line nu-space"><small>${dateLabel(points[0].day)}</small>
      <small aria-live="polite">${dateLabel(current.day)} · <b>${fmt(current.kcal)}</b> ± ${fmt(current.margin)} kcal</small></div>
  </div>`;
}

/** How much this body burns: the resting part, the rest, and what the scale and the meals say of it all. */
export function Metabolism({ data, show, cfg }) {
  const e = data.body?.energy;
  const parts = spending(e);
  if (!parts) return null;
  const list = [
    ["En reposo", parts.basal, "#e07b39"],
    ["Moverte", parts.active, "#0f9f80"],
    ["Digerir", parts.digestion, "#7a6bf0"],
  ].filter(([, v]) => v > 0);
  const gap = Math.round((parts.total - e.total) / 10) * 10;
  return html`<div class="nu-card nu-metabolism">
    <div class="nu-line nu-space"><h3>Tu metabolismo</h3><span class="nu-person">Hoy</span></div>
    <div class="nu-line nu-space"><strong class="nu-big">${fmt(e.total)}<small> kcal al día</small></strong><small>± ${fmt(e.margin)}</small></div>
    <p>Comiendo esto en tu diario, tu peso se mantiene.</p>
    <${Trace} upkeep=${data.body.upkeep} today=${data.today}/>
    <div class="nu-spend" role="img" aria-label=${list.map(([k, v]) => k + " " + fmt(v) + " kcal").join(", ")}>
      ${list.map(([, v, color]) => html`<i style=${{ flexGrow: v, background: color }}/>`)}</div>
    <div class="nu-spend-keys">${list.map(([k, v, color]) => html`<span style=${"--c:" + color}><small>${k}</small><b>${fmt(v)}</b></span>`)}</div>
    ${Math.abs(gap) >= 100 && html`<small>Por ecuaciones y reloj gastarías ${fmt(parts.total)}. Tus comidas y tu báscula dicen ${fmt(Math.abs(gap))} ${gap > 0 ? "menos, lo normal cuando algo se queda sin apuntar" : "más"}.</small>`}
    <details><summary>De dónde sale</summary>
      <div class="nu-sources">${e.sources.map((s) => html`<div><span>${s.name[0].toUpperCase() + s.name.slice(1)}</span><progress max="1" value=${s.share}/><b>${fmt(s.value)}</b></div>`)}</div>
      <p>Tu basal, ${fmt(e.basal)} ± ${fmt(e.basalMargin)} kcal, combina ecuaciones publicadas con lo que mide el reloj. Pesa más lo que suele equivocarse menos. El total se corrige cada día con ${fmt(e.closed)} días que parecen apuntados del todo y tus pesajes. Los demás se estiman con tus hábitos y tu peso posterior, y cuentan menos.</p>
      ${!(cfg.born && cfg.sex) && html`<button class="nu-link" onClick=${() => show("settings", "Mis objetivos", cfg)}>Añade año de nacimiento y sexo para afinarlo</button>`}
    </details>
  </div>`;
}

/** What eating this much every day would do. */
export function WhatIf({ data, stats, cfg }) {
  const e = data.body?.energy;
  const floor = Math.ceil(Math.max(1200, stats.floor ?? 0.8 * (e?.total ?? 0)) / 50) * 50;
  // The goal of the ring plus the workouts of a usual day. Without a goal, the maintenance.
  const planned = e && Math.round((stats.startingGoal ? stats.startingGoal + stats.usualCredit : e.total) / 50) * 50;
  const [chosen, choose] = useState(null);
  if (!e) return null;
  const top = Math.max(floor + 500, Math.round((e.total + 600) / 50) * 50);
  const kcal = Math.min(top, Math.max(floor, chosen ?? planned));
  const points = project(data.body, kcal);
  const goal = arrival(data.today, points, cfg.target);
  return html`<div class="nu-card nu-whatif">
    <div class="nu-line nu-space"><h3>¿Y si como…?</h3>${chosen != null && chosen !== planned && html`<button class="nu-link" onClick=${() => choose(null)}>Volver a mi meta</button>`}</div>
    <div class="nu-line nu-space"><strong class="nu-big">${fmt(kcal)}<small> kcal al día</small></strong></div>
    <input type="range" min=${floor} max=${top} step="50" value=${kcal} aria-label="Kcal de media al día" onInput=${(ev) => choose(Number(ev.target.value))}/>
    <div class="nu-data" aria-live="polite">${[30, 90, 180].map((n) => {
      const p = at(points, n);
      return html`<div><small>${n === 30 ? "1 mes" : n / 30 + " meses"}</small><b>${fmt(p.kg, 1)} kg</b><small>± ${fmt(p.margin, 1)}</small></div>`;
    })}</div>
    <small>${goal ? "Llegarías a " + fmt(cfg.target, 1) + " kg " + goal + ". " : ""}Es la media de todos los días, con tu actividad de siempre.</small>
  </div>`;
}
