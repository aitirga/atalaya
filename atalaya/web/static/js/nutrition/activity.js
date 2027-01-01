import { Trends, Occasions } from "./weight-tools.js";
import { EventPatterns } from "./events.js";
import { names } from "./places.js";
import { useAutosave } from "./autosave.js";
import { html, useState, useRef, useEffect } from "../../vendor/preact-htm.js";
import { Shortcuts, takeFocus, Field, Remove, DecimalInput, ico, fmt, dateLabel, delta } from "./common.js";
import { Forecast } from "./brief.js";
import { Physique, comparable } from "./physique.js";
import { activityWeek, workoutCut } from "./model.js";
import { Changes, Graph } from "./weight.js";
import { Metabolism, WhatIf } from "./metabolism.js";
import { MeasurePhotos } from "./album.js";
import { MeasuresSummary, metrics, fields, summary } from "./measures.js";

export function Log({ show, hiddenWeight, row, kind, day, energy, busy, save, entries = [], api, editor, data }) {
  const [values, set] = useState({ ...row });
  const input = useRef();
  const weight = kind === "measure";
  const readOnly = (weight && hiddenWeight && row.id) || row.scene || row.source === "Apple" || (weight && row.id && row.weight == null);
  const valid = weight ? values.weight >= 1 && values.weight <= 500 : values.name?.trim() && values.minutes > 0;
  const record = { ...values, day: row.day || day, kind };
  const auto = useAutosave({ api, editor, id: row.id, draft: !readOnly && valid ? record : null });
  useEffect(() => { if (input.current) takeFocus(input.current); }, []);
  const index = entries.findIndex((r) => r.id === row.id);
  const earlier = row.scene ? entries.filter((x, i) => x.kind === "measure" && comparable(row, x) &&
    (x.day < row.day || (x.day === row.day && i < index)))
    .sort((a, b) => a.day.localeCompare(b.day)) : [];
  const field = (k, label, type = "number") =>
    html`<${Field} label=${label} type=${type} value=${values[k]} onChange=${(v) => set({ ...values, [k]: v })}/>`;
  return html`<div class="nu-stack">
    ${row.scene
      ? html`${data?.album && html`<${MeasurePhotos} row=${row}/>`}<${Physique} row=${row} previous=${earlier.at(-1)} history=${earlier}/>`
      : row.source === "Apple"
        ? html`<p>${weight ? "Dato sincronizado con Apple." : "Entrenamiento de Salud · " + fmt(row.minutes) + " min" + (row.kcal != null ? " · " + fmt(row.kcal) + " kcal activas" : "") + "."} Si se vuelve a importar tras borrarlo, aparecerá de nuevo.</p>`
        : weight
          ? html`${row.id && fields(row).some((k) => k !== "weight") && html`<p>${summary(row, hiddenWeight)}</p>`}
            ${hiddenWeight && row.weight && html`<p>Pesaje registrado · peso oculto</p>`}
            ${!readOnly && html`<label class="nu-field nu-weight">Peso · kg
              <${DecimalInput} inputRef=${input} type=${hiddenWeight ? "password" : "text"} placeholder="0,0" enterkeyhint="done"
                onKeyDown=${(e) => { if (e.key === "Enter" && valid) e.currentTarget.closest(".panel").querySelector(".panel-head button.round")?.click(); }}
                value=${values.weight} onValue=${(weight) => set({ ...values, weight })}/></label>`}`
          : html`<div class="nu-fields">${field("name", "Actividad", "text")}${field("minutes", "Minutos")}${energy && field("kcal", "Kcal del entreno (opcional)")}</div>`}
    ${!readOnly && (weight && !values.weight && !auto.error ? html`<small>Se guarda automáticamente al escribir.</small>` : auto.status)}
    ${weight && !row.id && !values.weight && !auto.id && !auto.saving && html`<button class="nu-btn" onClick=${() => show("scale", "Foto de báscula")}>${ico("camera")} Foto de báscula</button>`}
    <${Remove} row=${{ ...record, id: auto.id }} busy=${busy || auto.saving || !!auto.error} save=${save}/>
  </div>`;
}

function Week({ days, day, cfg, visit, data, energy, refresh, busy }) {
  const [metric, choose] = useState("minutes");
  const [refreshing, setRefreshing] = useState(false);
  const { values, week, before } = activityWeek(days, data.today);
  const minutes = metric === "minutes";
  const labels = { minutes: "min", motion: "kcal activas", steps: "pasos" };
  const max = Math.max(1, ...values.map((d) => d[metric] || 0));
  const pending = cfg.minutes ? Math.max(0, cfg.minutes - week.minutes) : null;
  const stale = data.companion?.stale?.exercise;
  const known = (d, key) => key === "minutes" ? d.exercise != null || d.workouts.length > 0 : d[key] != null;
  const coverage = values.filter((d) => known(d, metric)).length;
  const reload = async () => {
    setRefreshing(true);
    try { await refresh(); } finally { setRefreshing(false); }
  };
  return html`<div class="nu-stack">
    <div class="nu-line nu-space"><h3>Últimos 7 días</h3>
      <button class="nu-icon" aria-label="Actualizar actividad" disabled=${busy || refreshing} onClick=${reload}>${ico("refresh")}</button>
    </div>
    <small>${dateLabel(values[0].day)} – Hoy · ${dateLabel(data.today)}${refreshing ? " · Actualizando…" : ""}</small>
    ${energy ? html`<div class="nu-week-totals" role="group" aria-label="Actividad de los últimos 7 días">
      ${Object.entries(labels).map(([key, label]) => html`<button aria-pressed=${metric === key} onClick=${() => choose(key)}>
        <b>${values.some((d) => known(d, key)) ? fmt(week[key]) : "—"}</b>${label}</button>`)}
    </div>` : html`<div class="nu-big">${fmt(week.minutes)} <small>min</small></div>`}
    <div class="nu-week">
      ${values.map((d) => {
        const measured = known(d, metric);
        const label = measured ? fmt(d[metric]) + " " + labels[metric] : "Sin datos";
        return html`<button key=${d.day} onClick=${() => visit(d.day)} aria-pressed=${d.day === day}
          aria-label=${dateLabel(d.day) + " · " + label} title=${label}>
          <b>${measured ? fmt(d[metric]) : "—"}</b>
          <span><i style=${{ height: ((d[metric] || 0) * 100) / max + "%" }}/></span>
          <small>${d.day === data.today ? "Hoy" : new Date(d.day + "T12:00").toLocaleDateString("es-ES", { weekday: "short", day: "numeric" })}</small>
        </button>`;
      })}
    </div>
    ${minutes && pending != null && (!energy || coverage > 0) && html`<progress aria-label="Minutos de la semana" max=${cfg.minutes} value=${week.minutes}/>
      <small>${fmt(week.minutes)} / ${fmt(cfg.minutes)} min · ${pending > 0 ? fmt(pending) + " min para alcanzar la meta semanal." : "Meta semanal cumplida."}</small>`}
    <small>${coverage} de 7 días con datos${coverage < 7 ? " · — indica que falta la lectura" : ""}</small>
    ${minutes && html`<small>${week.sessions} sesiones registradas · ${week.days} días con ejercicio${coverage ? " · " + delta(week.minutes - before.minutes, " min") + " frente a los 7 anteriores" : ""}</small>`}
    ${energy && stale && html`<small>Últimos minutos de Apple · ${dateLabel(stale)}. Los pasos y las kcal se actualizan por separado.</small>`}
  </div>`;
}

export function Activity(props) {
  const { energy, stats: s, show, data, hiddenWeight, save, busy } = props;
  const d = s.today;
  const lastExercise = d.day === data.today && data.companion?.stale?.exercise;
  const details = [
    d.distanceKm != null && fmt(d.distanceKm, 2) + " km andando o corriendo",
    d.floors != null && fmt(d.floors) + " pisos",
    d.standHours != null && fmt(d.standHours) + " h de pie",
  ].filter(Boolean).join(" · ");
  const activity = energy && (d.exercise != null || details || lastExercise);
  return html`<div class="nu-grid">
    <div class="nu-stack">
      <div class="nu-line nu-space">
        <label class="nu-check"><input type="checkbox" checked=${hiddenWeight} disabled=${busy}
          onChange=${() => save({ kind: "weightPrivacy", hidden: !hiddenWeight })}/>Modo oculto</label>
        <button class="nu-btn" onClick=${() => show("scale", "Foto de báscula")}>${ico("camera")} Foto de báscula</button>
      </div>
      <${hiddenWeight ? Trends : Graph} ...${props}/>
      <${Shortcuts} show=${show} hiddenWeight=${hiddenWeight}/>
      <${MeasuresSummary} ...${props}/>
      ${!hiddenWeight && html`<${EventPatterns} ...${props}/>`}
    </div>
    <div class="nu-card nu-training">
      <${Week} ...${props}/>
      ${
        energy &&
        html`<button class="nu-item" onClick=${() => show("apple", "Salud de Apple")}><span class="nu-badge">${ico("phone")}</span>
        <span><strong>Salud de Apple</strong><small>${data.companion?.phone ? (data.companion.available ? "Home Assistant · " + Object.keys(data.companion.readings).length + " lecturas" : "Home Assistant · Sin conexión") : data.companion?.phones?.length ? "Home Assistant · En pausa" : "Conectar con Home Assistant"}</small></span>${ico("chevron")}</button>
        <small>${fmt(d.motion)} kcal activas · ${fmt(d.resting)} en reposo${d.steps != null ? " · " + fmt(d.steps) + " pasos" : ""} el día seleccionado</small>`
      }
      <div class="nu-line"><button class="nu-btn primary" onClick=${() => show("workout", "Entrenamiento")}>${ico("plus")} Deporte</button>
      </div>
    </div>
    <${Occasions} ...${props}/>
    ${energy && data.body && html`<${Metabolism} ...${props}/>`}
    ${!hiddenWeight && data.body && (energy
      ? html`<div class="nu-tiles"><${Changes} ...${props}/><${WhatIf} ...${props}/></div>`
      : html`<${Changes} ...${props}/>`)}
    ${props.children}
    <div class="nu-card nu-log"><h3>Registro del día</h3>
      ${!!activity && html`<div class="nu-inset nu-stack">
        <strong>Salud de Apple · ${d.exercise != null ? fmt(d.exercise) + " min de ejercicio" : "Sin lectura de ejercicio del día"}</strong>
        ${d.exercise == null && lastExercise && html`<small>Última lectura de ejercicio · ${dateLabel(lastExercise)}. No se cuenta hoy.</small>`}
        ${details && html`<small>${details}</small>`}
        ${d.appleWorkouts?.minutes > 0 && html`<small>Entreno detectado · ${fmt(d.appleWorkouts.minutes)} min · ≈ ${fmt(d.appleWorkouts.kcal)} kcal${workoutCut(d) ? " · Datos hasta las " + workoutCut(d) : ""}</small>`}
        ${!!d.workouts.length && d.exercise != null && html`<small>Sesiones · ${fmt(d.sessionMinutes)} min. Se cuenta el mayor de los dos totales.</small>`}
      </div>`}
      ${!d.workouts.length && !d.measures.length && !activity && html`<p>Sin entrenamientos ni medidas.</p>`}
      ${[...d.workouts, ...d.measures].map(
        (r) => html`<button class="nu-item" onClick=${() => show(r.kind, r.name || (r.scene || !r.weight ? "Medidas" : "Peso"), r)}>
       <span class="nu-badge">${ico(r.name ? "walk" : "user")}</span>
       <span><strong>${r.name || [r.weight ? (hiddenWeight ? "Pesaje registrado" : fmt(r.weight, 1) + " kg") : "Medidas", r.scene ? names[r.place || "home"] + (r.place==="away" ? "" : " · Espejo " + r.scene) : ""].join(" ")}</strong>
       <small>${r.source || (r.scene ? "Foto" : "Manual")} · ${
         r.name
           ? fmt(r.minutes) + " min" + (r.start ? " · " + new Date(r.start).toLocaleTimeString("es-ES", { timeZone: "Europe/Madrid", hour: "2-digit", minute: "2-digit" }) : "")
           : Object.keys(metrics)
               .filter((k) => r[k] != null && k !== "weight")
               .map((k) => metrics[k])
               .join(", ") || "Peso"
       }</small></span>
       ${energy && r.kcal != null && html`<b>${fmt(r.kcal)} kcal</b>`}${ico("chevron")}</button>`,
      )}
      ${
        energy &&
        html`<details><summary>Balance y tendencias · 42 días</summary>
      <p>Mantenimiento estimado · ${fmt(s.total ?? s.observed)} kcal/día. Reposo típico de Apple · ${fmt(s.resting)} kcal/día.</p>
      ${s.remainder != null && html`<p>Al descontar las kcal activas de Apple quedan unas ${fmt(s.remainder)} kcal diarias. Incluyen digestión y actividad no registrada. Tu basal está en «Tu metabolismo».</p>`}
      ${s.correlations.map((p, i) => html`<p>${i ? "Ingesta menos actividad y cambio de peso semanal" : "Minutos de deporte e ingesta diaria"} · ${p ? "ρ " + fmt(p.r, 2) + " (" + p.n + " pares)" : "faltan datos"}</p>`)}
      <small>Correlaciones de Spearman con al menos diez pares y variación. Las ventanas semanales se solapan. Una asociación no demuestra la causa.</small></details>`
      }
    </div>
    ${!hiddenWeight && html`<${Forecast} ...${props}/>`}
  </div>`;
}
