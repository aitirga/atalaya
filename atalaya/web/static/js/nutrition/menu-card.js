import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { ico, fmt, SLOT_ICON } from "./common.js";
import { amount, portionOf, units } from "./portions.js";
import { menu } from "./menu.js";
import { project } from "./outlook.js";
import { arrival } from "./weight.js";

const ten = (kcal) => fmt(Math.round(kcal / 10) * 10);
/** «2 plátanos», «2 × huevo cocido», «150 g de arroz blanco cocido». */
function portion(p) {
  const { kind, unit } = portionOf(p);
  const name = p.name[0].toLowerCase() + p.name.slice(1);
  if (kind !== "count") return fmt(p.grams) + " g de " + name;
  const n = units(p.grams, unit);
  if (Math.abs(n * unit.grams - p.grams) >= 1 || !name.startsWith(unit.one)) return fmt(p.grams) + " g de " + name;
  // The rest of the name has no plural of its own.
  const rest = name.slice(unit.one.length);
  return n > 1 && rest ? fmt(n, 1) + " × " + name : amount(n, unit) + rest;
}

/** The dishes that would close today on the goal, one tap from being written down. */
export function Menu({ hiddenWeight, data, entries, days, stats, cfg, energy, day, show, save, busy }) {
  const [swaps, swap] = useState({}),
    [opened, unfold] = useState(null),
    [, tick] = useState(0);
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), 60000);
    return () => clearInterval(id);
  }, []);
  if (!energy || day !== data.today) return null;
  const plan = menu({ entries, ideas: data.ideas, days, stats, cfg, today: day, hour: new Date().getHours(), swaps });
  if (!plan) return null;
  const usual = stats.startingGoal ? stats.startingGoal + stats.usualCredit : null;
  const when = !hiddenWeight && usual && stats.desiredPace > 0 && usual < data.body?.energy?.total ? arrival(day, project(data.body, usual), cfg.target) : null;
  const over = -plan.free;
  // A phone shows the next meal whole and the later ones in a line. A tap opens them.
  const next = plan.meals.some((m) => m.slot === opened) ? opened : plan.meals[0].slot;
  const open = (m) =>
    m.slot !== next && matchMedia("(max-width:760px)").matches
      ? unfold(m.slot)
      : show("meal", m.name, { kind: "recipe", mode: "view", name: m.name, slot: m.slot, parts: m.parts, steps: m.steps });
  return html`<div class="nu-card nu-menu">
    <div class="nu-line nu-space"><h3>Lo que queda de hoy</h3>
      <span class="nu-person">${plan.left > 0 ? ten(plan.left) + " kcal" : "Meta cubierta"}</span></div>
    <div class="nu-menu-list">${plan.meals.map(
      (m) => html`<section key=${m.slot} class=${"nu-menu-meal" + (m.slot === next ? " next" : "")}>
        <button class="nu-menu-dish" onClick=${() => open(m)}>
          <span class="nu-badge">${ico(SLOT_ICON[m.slot])}</span>
          <span><small>${m.slot}</small><strong>${m.name}</strong><em>${ten(m.kcal)} kcal · ${fmt(m.protein)} g de proteína</em></span></button>
        <p>${m.parts.map(portion).join(", ")}</p>
        <div class="nu-line">
          <button class="nu-btn primary" disabled=${busy} aria-label=${"Registrar " + m.name + " en " + m.slot}
            onClick=${() => save({ kind: "meal", name: m.name, slot: m.slot, day, parts: m.parts })}>${ico("check")} Registrar</button>
          ${m.more && html`<button class="nu-btn" aria-label=${"Otra propuesta para " + m.slot}
            onClick=${() => swap({ ...swaps, [m.slot]: (swaps[m.slot] || 0) + 1 })}>${ico("refresh")} Otra</button>`}
        </div>
      </section>`,
    )}</div>
    ${plan.missing.map((m) => html`<div class="nu-line nu-space nu-menu-missing"><small>${m.slot} sin apuntar. Le reservo ${ten(m.kcal)} kcal.</small>
      <button class="nu-link" onClick=${() => show("meal", "Añadir comida", { mode: "search", slot: m.slot })}>Apuntar</button></div>`)}
    <p class="nu-menu-end">${over > 100
      ? "Hoy irás unas " + ten(over) + " kcal por encima de la meta. No hace falta compensarlo: come normal y mañana seguimos."
      : "Cierras el día con " + ten(plan.day.kcal) + " kcal" + (plan.goal ? " y " + fmt(plan.day.protein) + " g de proteína" : "") + "." +
        (plan.free > 150 ? " Te quedarían " + ten(plan.free) + " kcal libres." : "") +
        (when ? " Con esta meta cada día, " + fmt(cfg.target, 1) + " kg " + when + "." : "")}</p>
    ${plan.goal && html`<div class="nu-menu-protein"><span>Proteína</span><progress max=${plan.goal} value=${plan.day.protein}/><b>${fmt(plan.day.protein)} / ${fmt(plan.goal)} g</b></div>`}
    <details><summary>Cómo lo elijo</summary><small>Reparto lo que falta para tu meta como sueles repartirlo tú entre las comidas. Primero busco en tus platos y en lo que comes a menudo, sin repetir lo de ayer, y ajusto la ración. ${plan.goal ? "La proteína apunta a " + fmt(plan.goal) + " g, para conservar músculo. Si tienes una enfermedad renal u otra indicación médica, sigue la de tu médico. " : ""}No conozco tus alergias: revisa los ingredientes.</small></details>
  </div>`;
}
