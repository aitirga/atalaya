import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { ico, fmt, Remove, primeKeyboard } from "./common.js";
import { nutrients, sum } from "./model.js";

function Ring({ value, max, children }) {
  const progress = max ? Math.min(value / max, 1) : 0;
  const angle = 2 * Math.PI * progress;
  const color = value > max ? "#ffc380" : "#aff691";
  return html`<div class="nu-ring"><svg viewBox="0 0 160 160" aria-hidden="true">
    <circle cx="80" cy="80" r="67" fill="none" stroke="#ffffff22" stroke-width="12"/>
    <circle cx="80" cy="80" r="53" fill="none" stroke="#ffffff42" stroke-width="5" stroke-dasharray="1 6"/>
    ${
      progress > 0 &&
      html`<circle cx="80" cy="80" r="67" fill="none" stroke=${color}
      stroke-width="12" stroke-linecap="round" stroke-dasharray=${421 * progress + " 422"} transform="rotate(-90 80 80)"/>`
    }
    ${
      max > 0 &&
      html`<path d="M80 2v12" stroke="white" stroke-width="2.5" stroke-linecap="round"/>
      <circle cx=${80 + 67 * Math.sin(angle)} cy=${80 - 67 * Math.cos(angle)} r="6.5" fill="#10343c" stroke=${color} stroke-width="3"/>
      <circle cx=${80 + 67 * Math.sin(angle)} cy=${80 - 67 * Math.cos(angle)} r="2.8" fill="white"/>`
    }
    </svg><div>${max > 0 && html`<b style=${{ color }}>${fmt((value / max) * 100, 1)} %</b>`}${children}</div></div>`;
}

function Balance({ stats, energy, cfg, show }) {
  const { today: d, goal } = stats;
  const kcal = Math.round(d.kcal || 0),
    diff = (goal || 0) - kcal;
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
      <button onClick=${() => show("settings", "Mis objetivos", cfg)}>${energy ? (goal ? "Meta · " + fmt(goal) + " kcal" : "Fijar meta") : "Mis objetivos"} ${ico("pen")}</button></div>
    <div class="nu-balance">
      <${Ring} value=${energy ? kcal : d.meals.length} max=${energy ? goal : cfg.meals}>
      <strong>${energy ? fmt(goal ? Math.abs(diff) : kcal) : d.meals.length}</strong><small>${energy ? (goal ? (diff >= 0 ? "kcal libres" : "kcal sobre meta") : "kcal tomadas") : "comidas"}</small></${Ring}>
      <div class="nu-stack">
      ${
        energy
          ? html`<div><b>${fmt(kcal)}</b> kcal consumidas</div>
        <div class="nu-macros">${macros.map(
          ([
            label,
            g,
            f,
          ]) => html`<div><i style=${{ width: Math.min(100, (((g || 0) * f) / Math.max(1, kcal)) * 100) + "%" }}/>
          <span>${label}</span><b>${fmt(g)} g</b></div>`,
        )}</div>
        ${macros.some((m) => m[1] == null) && html`<small>Faltan datos de la etiqueta.</small>`}`
          : html`<h3>${fmt(grams)} g registrados</h3><span>${[...new Set(d.meals.map((m) => m.slot))].join(" · ") || "Añade tu primera comida"}</span>`
      }
      </div>
    </div>
    ${
      energy &&
      html`<div class="nu-hero-foot">${ico("bolt")}${d.motion != null ? fmt(d.motion) + " kcal activas" : "Sin actividad registrada"}
      ${stats.credit > 0 ? " · +" + fmt(stats.credit) + " en la meta" : ""}</div>`
    }
  </div>`;
}
const duration = (ms) =>
  Math.floor(ms / 3600000) + " h " + String(Math.floor(ms / 60000) % 60).padStart(2, "0") + " min";
const time = (ms) => new Date(ms).toLocaleTimeString("es-ES", { hour: "2-digit", minute: "2-digit" });
const local = (ms) => new Date(ms - new Date(ms).getTimezoneOffset() * 60000).toISOString().slice(0, 16);
export function Fast({ row, save, busy, day, data }) {
  const [start, setStart] = useState(
    row.start ? local(row.start) : day === data.today ? local(Date.now()) : day + "T20:00",
  );
  const [end, setEnd] = useState(row.end ? local(row.end) : "");
  return html`<label class="nu-field">Inicio<input type="datetime-local" value=${start} max=${local(Date.now())} onInput=${(e) => setStart(e.target.value)}/></label>
    <label class="nu-field">Fin · vacío si está activo<input type="datetime-local" value=${end} min=${start} max=${local(Date.now())} onInput=${(e) => setEnd(e.target.value)}/></label>
    <button class="nu-btn primary" disabled=${busy || !start || !!(end && end <= start)}
      onClick=${() => save({ kind: "fast", id: row.id, start: Date.parse(start), end: end ? Date.parse(end) : null })}>Guardar ayuno</button>
    <${Remove} row=${row} save=${save} busy=${busy}/>`;
}
function Fasting({ entries, stats, show, cfg, save, busy, data, day }) {
  const [now, setNow] = useState(Date.now());
  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 10000);
    return () => clearInterval(id);
  }, []);
  const active = entries.find((x) => x.kind === "fast" && !x.end);
  const recent = entries.filter((x) => x.kind === "fast" && x.end && x.day <= day).sort((a, b) => b.end - a.end)[0];
  const goal = cfg.fastHours,
    elapsed = active ? Math.max(0, now - active.start) : 0;
  return html`<div class="nu-card nu-fasting">
    <div class="nu-line nu-space"><div class="nu-kicker">${ico("moon")} Ayuno</div>
      <button class="nu-link" onClick=${() => show("fast", "Registrar ayuno")}>${ico("plus")} Manual</button></div>
    <div class="nu-fasttime">${active ? duration(elapsed) : "Sin ayuno activo"}</div>
    <small>${active ? "Desde las " + time(active.start) : recent ? "Último · " + duration(recent.end - recent.start) : "El temporizador sigue aunque cierres Atalaya."}
      ${goal ? " · Meta " + goal + " h" : ""}</small>
    ${goal && active && html`<progress value=${elapsed / 3600000} max=${goal}/>`}
    <button disabled=${busy} class="nu-btn" onClick=${() => save(active ? { ...active, end: Date.now() } : { kind: "fast", start: Date.now() })}>
      ${ico(active ? "stop" : "play")}${active ? "Finalizar ahora" : "Empezar ahora"}</button>
    ${active && html`<button class="nu-link" onClick=${() => show("fast", "Editar ayuno", active)}>Corregir inicio</button>`}
    ${stats.today.fasts.filter((f) => f.end).map((f) => html`<button class="nu-link" onClick=${() => show("fast", "Editar ayuno", f)}>${time(f.start)} → ${time(f.end)} · ${duration(f.end - f.start)}</button>`)}
  </div>`;
}
export function Diary(props) {
  const { entries, energy, show, data, stats, busy, save, day } = props;
  const d = stats.today;
  const dishes = [...entries.filter((x) => x.kind === "recipe").reverse(), ...data.recipes];
  const add = (mode) => {
    if (mode === "search") primeKeyboard();
    show("meal", "Añadir comida", { mode });
  };
  const camera =
    day === data.today
      ? html`<a class="nu-btn" href="#/foto-comida">${ico("camera")} Foto</a>`
      : html`<button class="nu-btn" onClick=${() => add("photo")}>${ico("camera")} Foto</button>`;
  return html`<div class="nu-grid">
    <${Balance} ...${props}/>
    <div class="nu-line nu-mobile-actions"><button class="nu-btn primary" onClick=${() => add("search")}>${ico("plus")} Añadir comida</button>
    ${camera}</div>
    <${Fasting} ...${props}/>
    ${props.children}
    <div class="nu-card nu-log">
      <div class="nu-line nu-space"><h3>Comidas</h3>
        <div class="nu-line nu-wide-actions">${camera}
        <button class="nu-btn primary" onClick=${() => add("search")}>${ico("plus")} Añadir</button></div></div>
      ${!d.meals.length && html`<p>Busca un alimento, usa un plato guardado o apunta una comida a mano.</p>`}
      ${d.meals.map(
        (m) => html`<button class="nu-item" onClick=${() => show("meal", "Editar comida", m)}>
        <span class="nu-badge">${ico({ Desayuno: "sun", Comida: "pot", Cena: "moon" }[m.slot] || "plant")}</span>
        <span><small>${m.slot}</small><strong>${m.name}</strong><small>${m.parts.map((p) => p.name).join(" · ")}</small></span>
        <b>${energy ? fmt(nutrients(m.parts).kcal) + " kcal" : fmt(sum(m.parts, "grams")) + " g"}</b>${ico("chevron")}</button>`,
      )}
      ${
        energy &&
        d.meals.length > 0 &&
        html`<button class="nu-link" disabled=${busy}
       onClick=${() => save(d.closed ? { kind: "delete", id: d.closed.id } : { kind: "closed", day })}>${ico(d.closed ? "check" : "calendar")}
       ${d.closed ? "Diario completo · Reabrir" : "Marcar día completo para calibrar"}</button>`
      }
    </div>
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
