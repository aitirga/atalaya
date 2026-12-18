// The amount control of an ingredient, shaped like the food: a stepper for eggs, glasses for
// drinks, a slider whose marks are plates for rice or pieces for fish, spoons for oil. Every
// control writes grams; the card's header says how much that is.

import { html, useState } from "../../vendor/preact-htm.js";
import { ico, fmt } from "./common.js";
import { portionOf, units, amount, bump, chosen, stepOf, scale } from "./portions.js";

const unitOf = (u, n) => (n > 0 && n <= 1 ? u.one : u.many);

/** Dots for what is counted: ● ● ◐, up to a dozen. */
function Pips({ n }) {
  if (!(n > 0) || n > 12) return null;
  const whole = Math.floor(n),
    half = n - whole >= 0.5;
  return html`<span class="nu-pips" aria-hidden="true">${Array.from({ length: whole }, () => html`<i></i>`)}${half && html`<i class="half"></i>`}</span>`;
}

function Stepper({ grams, unit: u, set, label }) {
  const n = units(grams, u);
  return html`<div class="nu-stepper" role="group" aria-label=${label || "Cantidad"}>
    <button type="button" aria-label=${"Menos " + u.many} disabled=${n <= stepOf(u)} onClick=${() => set(bump(grams, u, -1))}>${ico("minus")}</button>
    <output><span class="nu-count"><b>${amount(n, u).split(" ")[0]}</b><span>${unitOf(u, n)}</span></span><${Pips} n=${n}/></output>
    <button type="button" aria-label=${"Más " + u.many} onClick=${() => set(bump(grams, u, 1))}>${ico("plus")}</button>
  </div>`;
}

// Small drawings of each choice. Liquids and food use the accent colour.
const GLASS = {
  cup: html`<path class="nu-art-line" d="M11 16h20v14a8 8 0 0 1-8 8h-4a8 8 0 0 1-8-8z M31 20h3a4 4 0 0 1 0 8h-3"/><path class="nu-art-fill" d="M13 22h16v8a6 6 0 0 1-6 6h-4a6 6 0 0 1-6-6z"/>`,
  glass: html`<path class="nu-art-line" d="M13 10h22l-3 30H16z"/><path class="nu-art-fill" d="M14.6 20h18.8l-2.2 18H16.8z"/>`,
  wine: html`<path class="nu-art-line" d="M15 8h18c0 10-3 16-9 16s-9-6-9-16z M24 24v14 M18 40h12"/><path class="nu-art-fill" d="M15.6 14h16.8c-.8 6-3.4 8.6-8.4 8.6s-7.6-2.6-8.4-8.6z"/>`,
  beer: html`<path class="nu-art-line" d="M14 12h18v26a2 2 0 0 1-2 2H16a2 2 0 0 1-2-2z M32 17h4v14h-4"/><path class="nu-art-fill" d="M16 18h14v20H16z"/><path class="nu-art-foam" d="M14 12h18v6H14z"/>`,
  can: html`<path class="nu-art-line" d="M15 10h18v30H15z M17 8h14"/><path class="nu-art-fill" d="M17 18h14v16H17z"/>`,
  bottle: html`<path class="nu-art-line" d="M21 6h6v7l4 6v21H17V19l4-6z"/><path class="nu-art-fill" d="M19 22h10v16H19z"/>`,
};
const plateArt = (fill) => html`<ellipse class="nu-art-line" cx="24" cy="27" rx="21" ry="12"/>
  <ellipse class="nu-art-line" cx="24" cy="26" rx="14" ry="7.5"/>
  <path class="nu-art-fill" d=${`M${24 - 15 * fill} 26.5q${15 * fill} ${-18 * fill} ${30 * fill} 0q${-15 * fill} ${6 * fill} ${-30 * fill} 0z`}/>`;
const bowlArt = (fill) => html`<path class="nu-art-line" d="M6 22h36a18 16 0 0 1-36 0z M18 38h12"/>
  <path class="nu-art-fill" d=${`M${24 - 17 * fill} 22q${17 * fill} ${-16 * fill} ${34 * fill} 0z`}/>`;
const pieceArt = (size) => html`<g transform=${`translate(24 25) scale(${size}) translate(-24 -25)`}>
  <path class="nu-art-fill" d="M8 22c2-8 12-11 21-9s13 7 11 13-10 9-19 8-15-5-13-12z"/>
  <path class="nu-art-line" d="M14 21c5-3 12-3 18 0 M15 27c5 2 11 2 16-1"/></g>`;

/**
 * One slider for the amount. Its marks, drawn above the track, are evenly spaced whatever their
 * grams; dragging near one settles on it, and tapping one jumps there.
 */
function Scale({ grams, set, marks, max, art, unit = "g" }) {
  const s = scale(
    marks.map((m) => m.grams),
    max,
  );
  const p = s.position(grams);
  const at = chosen(grams, marks);
  const left = (x) => `calc(18px + (100% - 36px) * ${x})`;
  return html`<div class=${"nu-scale" + (art ? "" : " plain")} style=${{ "--p": p }}>
    <div class="nu-marks">${marks.map(
      (m, i) => html`<button type="button" style=${{ left: left(s.marks[i].p) }} aria-pressed=${i === at} onClick=${() => set(m.grams)}>
        ${art && html`<svg class="nu-art" viewBox="0 0 48 48" aria-hidden="true">${art(m, i)}</svg>`}
        <span>${m.label}</span>${art && html`<small>${fmt(m.grams)} ${unit}</small>`}</button>`,
    )}</div>
    <div class="nu-rail">
      ${s.marks.map((k) => html`<i class=${k.p <= p + 0.001 ? "on" : ""} style=${{ left: left(k.p) }}></i>`)}
      <input type="range" min="0" max="1000" step="1" value=${Math.round(p * 1000)} aria-label="Cantidad"
        aria-valuetext=${fmt(grams) + " " + unit} onInput=${(e) => {
          const g = s.grams(Number(e.target.value) / 1000);
          if (g !== grams) {
            if (marks.some((m) => m.grams === g)) navigator.vibrate?.(8);
            set(g);
          }
        }}/>
    </div>
  </div>`;
}

function Drink({ spec, grams, set }) {
  const initial = spec.glasses.find((g) => grams % g.ml === 0) || spec.glasses[0];
  const [key, pick] = useState(initial.key);
  const glass = spec.glasses.find((g) => g.key === key) || spec.glasses[0];
  const u = { one: glass.label.toLowerCase(), many: glass.many, grams: glass.ml };
  const n = Math.round((grams / glass.ml) * 10) / 10;
  return html`<div class="nu-choices" role="group" aria-label="Recipiente">${spec.glasses.map(
    (g) => html`<button type="button" aria-pressed=${g.key === key} onClick=${() => {
      pick(g.key);
      set(g.ml * Math.max(1, Math.round(grams / g.ml)));
    }}>
      <svg class="nu-art" viewBox="0 0 48 48" aria-hidden="true">${GLASS[g.shape]}</svg>
      <span>${g.label}</span><small>${g.ml} ml</small></button>`,
  )}</div>
  <div class="nu-stepper" role="group" aria-label="Cantidad">
    <button type="button" aria-label="Menos" disabled=${grams <= glass.ml} onClick=${() => set(Math.max(glass.ml, grams - glass.ml))}>${ico("minus")}</button>
    <output><span class="nu-count"><b>${fmt(n, 1)}</b><span>${unitOf(u, n)}</span></span><${Pips} n=${n}/></output>
    <button type="button" aria-label="Más" onClick=${() => set(grams + glass.ml)}>${ico("plus")}</button>
  </div>`;
}

/** What the header shows for the amount: millilitres for drinks, grams otherwise. */
export const measure = (food) => (portionOf(food).kind === "drink" ? "ml" : "g");

/** The amount control for `food`, editing `food.grams` through `set`. */
export function Portion({ food, set }) {
  // The marks come from the amount the food arrived with, so they stay put while the slider moves.
  const [start] = useState(food.grams);
  const spec = portionOf({ ...food, grams: start }),
    grams = food.grams || 0;
  const [unitIndex, pickUnit] = useState(1);
  switch (spec.kind) {
    case "count":
    case "handful":
      return html`<div class="nu-portion"><${Stepper} grams=${grams} unit=${spec.unit} set=${set}/></div>`;
    case "spoon": {
      const u = spec.units[unitIndex];
      return html`<div class="nu-portion">
        <div class="nu-segment" role="group" aria-label="Medida">${spec.units.map(
          (x, i) => html`<button type="button" aria-pressed=${i === unitIndex} onClick=${() => {
            pickUnit(i);
            set(x.grams * Math.max(1, units(grams, x)));
          }}>${x.one}</button>`,
        )}</div>
        <${Stepper} grams=${grams} unit=${u} set=${set}/></div>`;
    }
    case "drink":
      return html`<div class="nu-portion"><${Drink} spec=${spec} grams=${grams} set=${set}/></div>`;
    case "plate":
      return html`<div class="nu-portion"><${Scale} grams=${grams} set=${set} marks=${spec.sizes}
        max=${Math.round(spec.sizes[2].grams * 1.4)} art=${(m) => plateArt(m.fill)}/></div>`;
    case "bowl":
      return html`<div class="nu-portion"><${Scale} grams=${grams} set=${set} marks=${spec.sizes}
        max=${Math.round(spec.sizes[2].grams * 1.5)} art=${(_, i) => bowlArt([0.45, 0.7, 0.95][i])}/></div>`;
    case "piece":
      return html`<div class="nu-portion"><${Scale} grams=${grams} set=${set} marks=${spec.sizes}
        max=${350} art=${(_, i) => pieceArt([0.7, 0.85, 1][i])}/></div>`;
    default:
      return html`<div class="nu-portion"><${Scale} grams=${grams} set=${set} max=${500}
        marks=${[50, 100, 200].map((g) => ({ label: g + " g", grams: g }))}/></div>`;
  }
}
