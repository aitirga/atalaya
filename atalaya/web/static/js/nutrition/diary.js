import { EventButton } from "./events.js";
import { Fasting } from "./fasting.js";
import { html, useState } from "../../vendor/preact-htm.js";
import { Shortcuts, ico, fmt, primeKeyboard, SLOTS, SLOT_ICON } from "./common.js";
import { Menu } from "./menu-card.js";
import { activityWeek, calorieBalance, nutrients, shift, sum, workoutCut } from "./model.js";

// Draw gross intake behind net intake. Only the recovered stretch stays violet.
function Ring({ value, max, credit, estimated, preview, children }) {
  const C = 2 * Math.PI * 67;
  const net = max ? Math.min(Math.max(value, 0) / max, 1) : 0;
  const angle = 2 * Math.PI * net;
  const color = value > max ? "#ffc380" : "#aff691";
  const gross = max && credit > 0 ? Math.min((value + credit) / max, 1) : 0;
  return html`<div class="nu-ring"><svg viewBox="0 0 160 160" aria-hidden="true">
    <circle cx="80" cy="80" r="67" fill="none" stroke="#ffffff22" stroke-width="12"/>
    <circle cx="80" cy="80" r="55" fill="none" stroke="#ffffff42" stroke-width="5" stroke-dasharray="1 6"/>
    ${gross > net && html`<circle class="nu-credit-arc" cx="80" cy="80" r="67" fill="none" stroke="#bcadff" stroke-width="12"
      stroke-dasharray=${C * (gross - net) + " " + (C + 1)} stroke-dashoffset=${-C * net} transform="rotate(-90 80 80)"/>`}
    ${net > 0 && html`<circle class="nu-net-arc" cx="80" cy="80" r="67" fill="none" stroke=${color}
      stroke-width="12" stroke-linecap="round" stroke-dasharray=${C * net + " " + (C + 1)} transform="rotate(-90 80 80)"/>`}
    ${
      max > 0 &&
      html`<path d="M80 2v12" stroke="white" stroke-width="2.5" stroke-linecap="round"/>
      <circle cx=${80 + 67 * Math.sin(angle)} cy=${80 - 67 * Math.cos(angle)} r="6.5" fill="#10343c" stroke=${color} stroke-width="3"/>
      <circle cx=${80 + 67 * Math.sin(angle)} cy=${80 - 67 * Math.cos(angle)} r="2.8" fill="white"/>`
    }
    </svg><div aria-live="polite">
      ${preview ? html`<b class="nu-scenario">Simulación</b>`
        : max > 0 && html`<b style=${{ color }}>${fmt((Math.max(value, 0) / max) * 100, 1)} %</b>`}
      ${children}
      ${credit != null && html`<b class="nu-ring-credit" aria-label=${"Entrenamientos descontados, " + fmt(credit) + " kcal"}>${credit ? (estimated ? "≈ −" : "−") : ""}${fmt(credit)} kcal</b>`}
    </div></div>`;
}

function PlanMeal({ margin, plan, setPlan }) {
  const update = (e, key) => {
    const input = e.currentTarget;
    const value = input.value.trim().split(/[.,]/)[0];
    input.value = /^\d{0,5}$/.test(value) ? value : "";
    setPlan({ ...plan, [key]: input.value });
  };
  const field = (label, key) => html`<label>${label}
    <input type="text" inputmode="numeric" placeholder="0" value=${plan[key]}
      onInput=${(e) => update(e, key)}/></label>`;
  return html`<details class="nu-plan-meal" onToggle=${(e) => {
    const open = e.currentTarget.open;
    setPlan((current) => ({ ...current, open }));
  }}>
    <summary>Simular una comida</summary>
    <div class="nu-plan-fields">
      ${field("Comida · kcal", "meal")}
      ${field("Entreno extra · kcal", "workout")}
    </div>
    <div class="nu-line nu-space"><output aria-live="polite">${fmt(Math.abs(margin))} kcal ${margin < 0 ? "sobre la meta" : "libres después"}</output>
      <button type="button" onClick=${() => setPlan({ ...plan, meal: "", workout: "" })}>Limpiar</button></div>
    <small>El círculo muestra la simulación. Ciérrala para volver al saldo real.</small>
  </details>`;
}

/**
 * A workout the iPhone sent only in part, above everything else: today shows yesterday's, a past day its own.
 * One still going today is not a gap, its card says so.
 */
export function WorkoutGap({ days, day, data, show, visit }) {
  const target = day === data.today ? shift(day, -1) : day;
  const cut = workoutCut(days[target]);
  if (!cut) return null;
  const { minutes, kcal } = days[target].appleWorkouts;
  // How long it really was is not known: the session opens without minutes.
  const complete = () => {
    if (target !== day) visit(target);
    show("workout", "Completar el entreno", { name: "Entreno" });
  };
  return html`<div class="nu-card nu-gap" role="status">
    <div class="nu-line"><span class="nu-badge">${ico("walk")}</span>
      <h3>${target === shift(data.today, -1) ? "El entreno de ayer está incompleto" : "El entreno está incompleto"}</h3></div>
    <p>El iPhone dejó de enviar datos a las ${cut} y solo llegaron ${fmt(minutes)} min, ≈ ${fmt(kcal)} kcal. Pon los minutos y las kcal del reloj.</p>
    <div class="nu-line nu-gap-actions"><button class="nu-btn primary" onClick=${complete}>Completar a mano</button>
      <button class="nu-btn" onClick=${() => show("apple", "Salud de Apple", { importDay: target })}>Importar de Salud</button></div>
  </div>`;
}

function WorkoutSummary({ today, estimated, preview, actual, show, live }) {
  const missing = today.workouts.some((r) => r.kcal == null);
  const apple = today.appleWorkouts;
  // The detected minutes seed a session. Its kcal stay empty for the watch's own figure.
  const adjust = () => show("workout", "Entrenamiento", { name: "Entreno", minutes: apple.minutes });
  const cut = workoutCut(today);
  return html`<div class="nu-motion">
    ${preview ? html`<small>Saldo real · ${fmt(Math.abs(actual.remaining))} kcal ${actual.remaining < 0 ? "sobre la meta" : "libres"}</small>`
      : !today.workouts.length && estimated ? html`<small>Entreno detectado en el Apple Watch · ${fmt(apple.minutes)} min · ≈ ${fmt(apple.kcal)} kcal. Es una estimación a partir de los totales del día.</small>
        ${cut && live && html`<small>Seguía en marcha en el último envío del iPhone, a las ${cut}. El resto se suma cuando llegue.</small>`}
        ${(!cut || live) && html`<div class="nu-line nu-space">
          <button class="nu-link" onClick=${adjust}>Poner las kcal del reloj</button>
        </div>`}`
      : !today.workouts.length ? html`<small>Sin entrenamientos. Los que detecta el Apple Watch se descuentan solos.</small>`
      : html`<small>${today.workouts.map((r) => r.name + (r.kcal == null ? " · sin kcal" : " · " + fmt(r.kcal) + " kcal")).join(" / ")}</small>
        ${estimated ? html`<small>Sin kcal en las sesiones. Se descuenta lo detectado en el Apple Watch · ≈ ${fmt(apple.kcal)} kcal.</small>`
          : missing && html`<small>Solo se descuentan las sesiones con kcal registradas.</small>`}`}
  </div>`;
}

function Balance({ hiddenWeight, stats, energy, cfg, show, data }) {
  const { today: d } = stats;
  const [plan, setPlan] = useState({ open: false, meal: "", workout: "" });
  const { open, meal, workout } = plan;
  const goal = stats.goal || 0;
  const extra = goal && open ? Number(workout) : 0;
  const preview = !!(energy && goal && open && (Number(meal) || extra));
  const actual = energy ? calorieBalance(stats) : null;
  const balance = preview ? calorieBalance(stats, Number(meal), extra) : actual;
  const kcal = balance?.eaten;
  const diff = balance?.remaining;
  const grams = sum(
    d.meals.flatMap((m) => m.parts),
    "grams",
  );
  const macros = [
    ["Proteína", d.protein, 4],
    ["Hidratos", d.carbs, 4],
    ["Grasa", d.fat, 9],
  ];
  return html`<div class="nu-card nu-hero">
    <div class="nu-line nu-space"><span class="nu-kicker">${ico("sun")}${energy ? "Balance diario" : "Mi diario"}</span>
      <button onClick=${() => show("settings", "Mis objetivos", cfg)}>${energy ? (goal ? "Meta · " + fmt(actual.base) + " kcal" : "Fijar meta") : "Mis objetivos"} ${ico("pen")}</button></div>
    <div class="nu-balance">
      <${Ring} value=${energy ? balance.net : d.meals.length} credit=${balance?.credit} estimated=${stats.estimated} preview=${preview} max=${energy ? balance?.base : cfg.meals}>
      <strong>${energy ? fmt(goal ? Math.abs(diff) : balance.net) : d.meals.length}</strong><small>${energy ? (goal ? (diff >= 0 ? "kcal libres" : "kcal de más") : "kcal netas") : "comidas"}</small></${Ring}>
      <div class="nu-stack">
      ${
        energy
          ? html`<div class="nu-sum">
          <span><b>${fmt(kcal)}</b> comidas</span>
          <span><i class="burn"></i><b>${balance.credit ? "−" : ""}${fmt(balance.credit)}</b> entrenos</span>
          <span class="net"><i class="eat"></i><b>${fmt(balance.net)}</b> kcal netas</span></div>
        <div class="nu-macros">${macros.map(
          ([
            label,
            g,
            f,
          ]) => html`<div><i style=${{ width: Math.min(100, (((g || 0) * f) / Math.max(1, d.kcal || 0)) * 100) + "%" }}/>
          <span>${label}</span><b>${fmt(g)} g</b></div>`,
        )}</div>
        ${macros.some((m) => m[1] == null) && html`<small>Faltan datos de la etiqueta.</small>`}`
          : html`<h3>${fmt(grams)} g registrados</h3><span>${[...new Set(d.meals.map((m) => m.slot))].join(" · ") || "Añade tu primera comida"}</span>`
      }
      </div>
    </div>
    ${energy && html`<${WorkoutSummary} today=${d} estimated=${stats.estimated} preview=${preview} actual=${actual} show=${show} live=${d.day === data.today}/>`}
    ${energy && !!goal && html`<${PlanMeal} margin=${diff} plan=${plan} setPlan=${setPlan}/>`}
    ${energy && cfg.adaptive && cfg.autoBase && html`<small>${stats.total
      ? "Mantenimiento habitual estimado · " + fmt(stats.total) + " kcal/día"
      : "Calculando el mantenimiento · añade tu basal en Mis objetivos o espera a tener más datos"}</small>`}
    ${!hiddenWeight && energy && stats.desiredPace > 0 && html`<small>${stats.relaxed ? "Objetivo relajado" : "Objetivo"} · ${fmt(stats.desiredPace, 2)} kg/semana · ${stats.deficit ? "Déficit equivalente a ≈ " + fmt(stats.appliedPace, 2) + " kg/semana" : "Déficit en pausa"}</small>`}
  </div>`;
}

/** Total movement is informational and can include activity outside workouts. */
function Moving({ stats, days, data, cfg, energy, show }) {
  const d = stats.today;
  const week = activityWeek(days, data.today).week.minutes;
  const goal = cfg.minutes || 0;
  return html`<div class="nu-card nu-moving nu-half">
    <div class="nu-line nu-space"><div class="nu-kicker">${ico("bolt")} Actividad</div>
      <button class="nu-mini" aria-label="Registrar deporte" onClick=${() => show("workout", "Entrenamiento")}>${ico("plus")}</button></div>
    <div class="nu-fasttime">${energy && d.motion != null ? fmt(d.motion) : fmt(d.minutes || 0)}<small>${energy && d.motion != null ? (d.active != null ? " kcal activas" : " kcal de entreno") : " min"}</small></div>
    ${energy && d.exercise != null && html`<button class="nu-link" onClick=${() => show("apple", "Salud de Apple")}>
      Apple · ${fmt(d.exercise)} min de ejercicio</button>`}
    ${!!d.workouts.length && html`<small>${d.workouts.map((r) => r.name + " " + fmt(r.minutes) + " min").join(" · ")}</small>`}
    <small>${energy && d.motion != null ? (d.minutes ? fmt(d.minutes) + " min de deporte" : "Activas hoy") : "Deporte hoy"}${d.steps ? " · " + fmt(d.steps) + " pasos" : ""}</small>
    ${goal > 0 && html`<progress value=${Math.min(week, goal)} max=${goal}/>`}
    <small>${goal ? fmt(week) + " / " + fmt(goal) + " min en 7 días" : fmt(week) + " min en 7 días"}</small>
  </div>`;
}


/** The day's meals under the moment they were for, each moment with its total and a quick add. */
function Meals({ d, energy, show, add, busy, save, day }) {
  const groups = SLOTS.map((s) => [s, d.meals.filter((m) => (SLOTS.includes(m.slot) ? m.slot : "Otro") === s)]).filter(
    ([, list]) => list.length,
  );
  const total = (list) => (energy ? fmt(nutrients(list.flatMap((m) => m.parts)).kcal) + " kcal" : fmt(sum(list.flatMap((m) => m.parts), "grams")) + " g");
  return html`<div class="nu-card nu-log">
    <div class="nu-line nu-space"><h3>Comidas</h3>
      <div class="nu-line nu-wide-actions"><button class="nu-btn primary" onClick=${() => add("search")}>${ico("plus")} Añadir</button></div></div>
    ${!d.meals.length && html`<p>Busca un alimento, escanea un código o describe lo que has comido.</p>`}
    ${groups.map(
      ([name, list]) => html`<section class="nu-slot">
        <div class="nu-slot-head"><span class="nu-badge">${ico(SLOT_ICON[name])}</span><strong>${name}</strong><b>${total(list)}</b>
          <button class="nu-mini" aria-label=${"Añadir a " + name} onClick=${() => add("search", name)}>${ico("plus")}</button></div>
        ${list.map(
          (m) => html`<button class="nu-item" onClick=${() => show("meal", "Editar comida", m)}>
          ${m.mealPhotos?.length > 0 && html`<img class="nu-meal-thumb" loading="lazy" alt=""
            src=${"api/nutrition/meal-photos/" + encodeURIComponent(m.mealPhotos[0])}/>`}
          <span><strong>${m.name}</strong><small>${m.parts.map((p) => p.name).join(" · ")}</small></span>
          <b>${energy ? fmt(nutrients(m.parts).kcal) + " kcal" : fmt(sum(m.parts, "grams")) + " g"}</b>${ico("chevron")}</button>`,
        )}
      </section>`,
    )}
    ${
      energy &&
      d.meals.length > 0 &&
      html`<button class="nu-link" disabled=${busy}
     onClick=${() => save(d.closed ? { kind: "delete", id: d.closed.id } : { kind: "closed", day })}>${ico(d.closed ? "check" : "calendar")}
     ${d.closed ? "Diario completo · Reabrir" : "Marcar día completo para calibrar"}</button>`
    }
  </div>`;
}

export function Diary(props) {
  const { entries, energy, show, data, stats, busy, save, day } = props;
  const d = stats.today;
  const dishes = [...entries.filter((x) => x.kind === "recipe").reverse(), ...data.recipes];
  const add = (mode, slot) => {
    if (mode === "search") primeKeyboard();
    show("meal", "Añadir comida", slot ? { mode, slot } : { mode });
  };
  const camera =
    day === data.today
      ? html`<a class="nu-btn" href="#/foto-comida">${ico("camera")} Foto</a>`
      : html`<button class="nu-btn" onClick=${() => add("photo")}>${ico("camera")} Foto</button>`;
  return html`<div class="nu-grid">
    <div class="nu-stack"><${Balance} key=${day} ...${props}/><${Shortcuts} hiddenWeight=${props.hiddenWeight} show=${show} evolution=${props.evolution}/><${EventButton} ...${props}/></div>
    <div class="nu-line nu-mobile-actions"><button class="nu-btn primary" onClick=${() => add("search")}>${ico("plus")} Añadir comida</button>
    ${camera}</div>
    <${Menu} ...${props}/>
    <${Meals} d=${d} energy=${energy} show=${show} add=${add} busy=${busy} save=${save} day=${day}/>
    <div class="nu-pair"><${Fasting} ...${props}/><${Moving} ...${props}/></div>
    ${props.children}
    <div class="nu-card nu-recipes"><div class="nu-line nu-space"><h3>Mis platos</h3>
      <button class="nu-link" onClick=${() => show("meal", "Crear plato", { kind: "recipe" })}>${ico("plus")} Crear</button></div>
      ${dishes.map(
        (
          m,
          i,
        ) => html`<button class="nu-item" onClick=${() => show("meal", m.name, { ...m, kind: "recipe", mode: "view" })}>
        <span class="nu-badge">${ico(["plant", "pot", "sun", "layers"][i % 4])}</span>
        <span><strong>${m.name}</strong><small>${m.parts.length} ingredientes${energy ? " · " + fmt(nutrients(m.parts).kcal) + " kcal" : ""}</small></span>${ico("chevron")}</button>`,
      )}
    </div>
  </div>`;
}
