import { EventButton } from "./events.js";
import { useAutosave } from "./autosave.js";
import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { Shortcuts, ico, fmt, Remove, primeKeyboard, SLOTS, SLOT_ICON } from "./common.js";
import { calorieBalance, nutrients, shift, sum } from "./model.js";

// Independent tracks keep the activity credit visible before eating and over budget.
function Ring({ value, max, credit, active, preview, children }) {
  const C = 2 * Math.PI * 67;
  const net = max ? Math.min(Math.max(value, 0) / max, 1) : 0;
  const angle = 2 * Math.PI * net;
  const color = value > max ? "#ffc380" : "#aff691";
  const arc = max && credit > 0 ? 2 * Math.PI * 55 * credit / max : 0;
  return html`<div class="nu-ring"><svg viewBox="0 0 160 160" aria-hidden="true">
    <circle cx="80" cy="80" r="67" fill="none" stroke="#ffffff22" stroke-width="12"/>
    <circle cx="80" cy="80" r="55" fill="none" stroke="#ffffff42" stroke-width="5" stroke-dasharray="1 6"/>
    ${arc > 0 && html`<circle class="nu-credit-arc" cx="80" cy="80" r="55" fill="none" stroke="#c6b7ff" stroke-width="6"
      stroke-linecap="round" stroke-dasharray=${arc + " 346"} transform="rotate(-90 80 80)"/>`}
    ${
      net > 0 &&
      html`<circle cx="80" cy="80" r="67" fill="none" stroke=${color}
      stroke-width="12" stroke-linecap="round" stroke-dasharray=${C * net + " " + (C + 1)} transform="rotate(-90 80 80)"/>`
    }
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
      ${credit == null && active > 0 && html`<b class="nu-ring-credit">${fmt(active)} activas</b>`}
      ${credit != null && html`<b class="nu-ring-credit" aria-label=${"Margen por actividad, " + fmt(credit) + " kcal"}>+${fmt(credit)} kcal</b>`}
    </div></div>`;
}

function PlanMeal({ adjustable, margin, plan, setPlan }) {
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
      ${adjustable && field("Actividad extra · kcal", "activity")}
    </div>
    <div class="nu-line nu-space"><output aria-live="polite">${fmt(Math.abs(margin))} kcal ${margin < 0 ? "sobre la meta" : "libres después"}</output>
      <button type="button" onClick=${() => setPlan({ ...plan, meal: "", activity: "" })}>Limpiar</button></div>
    <small>El círculo muestra la simulación. Ciérrala para volver al saldo real.</small>
  </details>`;
}

function Movement({ stats, balance, active, preview, actual }) {
  const { today } = stats;
  const { credit, limit } = balance;
  const source = today.active != null ? "Salud de Apple" : "Entrenamientos";
  const covered = credit == null ? 0 : active - credit;
  return html`<div class="nu-motion">
    ${credit == null ? html`<small>${today.motion == null && today.active == null
      ? "Sin lectura de actividad. Se muestra la meta habitual."
      : "La meta incluye la actividad habitual. El margen se separa tras 7 días comparables o al indicar tu basal."}</small>`
    : html`<div><span>Base <b>${fmt(limit - credit)}</b></span><b>${ico("bolt")} +${fmt(credit)} por actividad</b></div>
      <div class="nu-motion-bar" aria-hidden="true"><i style=${{ width: 100 * credit / limit + "%" }}/></div>
      ${covered > 0 && html`<small>El mínimo de ${fmt(Math.ceil(stats.floor))} kcal ya cubre ${fmt(covered)} de las ${fmt(active)} kcal activas.</small>`}
      ${!preview && html`<small>${today.motion == null && today.active == null ? "Sin actividad registrada."
        : source + " · " + fmt(active) + " kcal activas. El margen ya está incluido en el círculo."}</small>`}`}
    ${preview && html`<small>Saldo real · ${fmt(Math.abs(actual.remaining))} kcal ${actual.remaining < 0 ? "sobre la meta" : "libres"}</small>`}
  </div>`;
}

function Balance({ stats, energy, cfg, show }) {
  const { today: d } = stats;
  const [plan, setPlan] = useState({ open: false, meal: "", activity: "" });
  const { open, meal, activity } = plan;
  const goal = stats.goal || 0;
  const adjustable = stats.live || stats.total == null;
  const extra = goal && open && adjustable ? Number(activity) : 0;
  const preview = !!(energy && goal && open && (Number(meal) || extra));
  const active = energy ? Math.round(d.active ?? d.motion ?? 0) + extra : 0;
  const actual = energy && goal ? calorieBalance(stats) : null;
  const balance = preview ? calorieBalance(stats, Number(meal), extra) : actual;
  const kcal = balance?.eaten ?? Math.round(d.kcal || 0);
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
      <button onClick=${() => show("settings", "Mis objetivos", cfg)}>${energy ? (goal ? (preview ? "Meta real · " : "Meta · ") + fmt(actual.limit) + " kcal" : "Fijar meta") : "Mis objetivos"} ${ico("pen")}</button></div>
    <div class="nu-balance">
      <${Ring} value=${energy ? kcal : d.meals.length} active=${active} credit=${balance?.credit} preview=${preview} max=${energy ? balance?.limit : cfg.meals}>
      <strong>${energy ? fmt(goal ? Math.abs(diff) : kcal - active) : d.meals.length}</strong><small>${energy ? (goal ? (diff >= 0 ? "kcal libres" : "kcal de más") : "kcal netas") : "comidas"}</small></${Ring}>
      <div class="nu-stack">
      ${
        energy
          ? html`<div class="nu-sum">
          <span><i class="eat"></i><b>${fmt(kcal)}</b> comidas</span>
          <span><i class="burn"></i><b>${fmt(active)}</b> activas</span>
          ${balance ? html`<span class="net"><b>${fmt(balance.limit)}</b> kcal de meta</span>`
            : html`<span class="net"><b>${fmt(kcal - active)}</b> kcal netas</span>`}</div>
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
    ${balance && html`<${Movement} stats=${stats} balance=${balance} active=${active} preview=${preview} actual=${actual}/>
      <${PlanMeal} adjustable=${adjustable} margin=${diff} plan=${plan} setPlan=${setPlan}/>`}
    ${energy && !balance && html`<div class="nu-hero-foot">${ico("bolt")}${d.motion != null ? fmt(active) + " kcal activas, restadas de lo comido" : "Sin actividad registrada"}</div>`}
    ${energy && cfg.adaptive && cfg.autoBase && html`<small>${stats.total
      ? "Mantenimiento habitual estimado · " + fmt(stats.total) + " kcal/día"
      : "Calculando el mantenimiento · añade tu basal en Mis objetivos o espera a tener más datos"}</small>`}
    ${energy && stats.desiredPace > 0 && html`<small>${stats.relaxed ? "Objetivo relajado" : "Objetivo"} · ${fmt(stats.desiredPace, 2)} kg/semana · ${stats.deficit ? "Déficit equivalente a ≈ " + fmt(stats.appliedPace, 2) + " kg/semana" : "Déficit en pausa"}</small>`}
  </div>`;
}
const duration = (ms) =>
  Math.floor(ms / 3600000) + " h " + String(Math.floor(ms / 60000) % 60).padStart(2, "0") + " min";
const time = (ms) => new Date(ms).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
const local = (ms) => new Date(ms - new Date(ms).getTimezoneOffset() * 60000).toISOString().slice(0, 16);
export function Fast({ row, save, busy, day, data, api, editor }) {
  const [start, setStart] = useState(
    row.start ? local(row.start) : day === data.today ? local(Date.now()) : day + "T20:00",
  );
  const [end, setEnd] = useState(row.end ? local(row.end) : "");
  const draft = { kind: "fast", start: Date.parse(start), end: end ? Date.parse(end) : null };
  const auto = useAutosave({ api, editor, id: row.id,
    draft: start && (!end || end > start) && (draft.end || draft.start) <= Date.now() ? draft : null });
  return html`<label class="nu-field">Inicio<input type="datetime-local" value=${start} max=${local(Date.now())} onInput=${(e) => setStart(e.target.value)}/></label>
    <label class="nu-field">Fin · vacío si está activo<input type="datetime-local" value=${end} min=${start} max=${local(Date.now())} onInput=${(e) => setEnd(e.target.value)}/></label>
    ${auto.status}
    <${Remove} row=${{ ...draft, id: auto.id }} save=${save} busy=${busy || auto.saving}/>`;
}
function Fasting({ entries, stats, show, cfg, save, busy, day }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 10000);
    return () => clearInterval(id);
  }, []);
  const active = entries.find((x) => x.kind === "fast" && !x.end);
  const recent = entries.filter((x) => x.kind === "fast" && x.end && x.day <= day).sort((a, b) => b.end - a.end)[0];
  const goal = cfg.fastHours,
    elapsed = active ? Math.max(0, now - active.start) : 0;
  const done = stats.today.fasts.filter((f) => f.end);
  return html`<div class="nu-card nu-fasting nu-half">
    <div class="nu-line nu-space"><div class="nu-kicker">${ico("moon")} Ayuno</div>
      <button class="nu-mini" aria-label="Registrar ayuno a mano" onClick=${() => show("fast", "Registrar ayuno")}>${ico("plus")}</button></div>
    <div class="nu-fasttime">${active ? duration(elapsed) : recent ? duration(recent.end - recent.start) : "—"}</div>
    <small>${active ? "Desde las " + time(active.start) : recent ? "Último ayuno" : "Sin ayuno activo"}${goal ? " · meta " + goal + "\u00a0h" : ""}</small>
    ${goal && html`<progress value=${active ? elapsed / 3600000 : 0} max=${goal}/>`}
    <button disabled=${busy} class="nu-btn" onClick=${() => save(active ? { ...active, end: Date.now() } : { kind: "fast", start: Date.now() })}>
      ${ico(active ? "stop" : "play")}${active ? "Terminar" : "Empezar"}</button>
    ${active && html`<button class="nu-link" onClick=${() => show("fast", "Editar ayuno", active)}>Corregir inicio</button>`}
    ${done.slice(-1).map((f) => html`<button class="nu-link" onClick=${() => show("fast", "Editar ayuno", f)}>${time(f.start)} → ${time(f.end)}</button>`)}
  </div>`;
}

/** Beside the fast: what the day moved, the same violet the ring takes off what was eaten. */
function Moving({ stats, days, day, cfg, energy, show }) {
  const d = stats.today;
  let week = 0;
  for (let i = 0; i < 7; i++) week += days[shift(day, -i)]?.minutes || 0;
  const goal = cfg.minutes || 0;
  return html`<div class="nu-card nu-moving nu-half">
    <div class="nu-line nu-space"><div class="nu-kicker">${ico("bolt")} Actividad</div>
      <button class="nu-mini" aria-label="Registrar deporte" onClick=${() => show("workout", "Entrenamiento")}>${ico("plus")}</button></div>
    <div class="nu-fasttime">${energy && d.motion != null ? fmt(d.motion) : fmt(d.minutes || 0)}<small>${energy && d.motion != null ? " kcal" : " min"}</small></div>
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
    <div class="nu-stack"><${Balance} key=${day} ...${props}/><${Shortcuts} show=${show} evolution=${props.evolution}/><${EventButton} ...${props}/></div>
    <div class="nu-line nu-mobile-actions"><button class="nu-btn primary" onClick=${() => add("search")}>${ico("plus")} Añadir comida</button>
    ${camera}</div>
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
