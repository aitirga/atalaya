import { html, useState } from "../../vendor/preact-htm.js";
import { dateLabel, fmt, ico } from "./common.js";
import { history } from "./model.js";

const labels = {
  party: "Fiesta",
  feast: "Comida abundante",
  drinks: "Alcohol",
  late: "Cena tardía",
  other: "Otro exceso",
};

export function EventButton({ stats, show }) {
  const event = stats.today.event;
  return html`<button class="nu-item" onClick=${() => show("event", "Excesos del día", event || {})}>
    <span class="nu-badge">${ico(event ? "pen" : "plus")}</span>
    <span
      ><strong>${event ? event.tags.map((k) => labels[k]).join(" · ") : "Marcar un exceso"}</strong>
      <small
        >${event?.note || (event ? "Editar o quitar la marca" : "Fiesta, comida abundante, alcohol…")}</small
      ></span
    >
    ${ico("chevron")}
  </button>`;
}

export function EventEditor({ day, row, busy, save }) {
  const [tags, setTags] = useState(row.tags || []);
  const [note, setNote] = useState(row.note || "");
  function toggle(key) {
    setTags(tags.includes(key) ? tags.filter((tag) => tag !== key) : [...tags, key]);
  }
  return html`<div class="nu-stack">
    <strong>¿Qué pasó el ${dateLabel(day)}?</strong>
    <small
      >Marca una o varias opciones en el día en que empezó la salida. Registra la comida y la bebida aparte si
      quieres contar sus calorías.</small
    >
    ${Object.entries(labels).map(
      ([key, title]) =>
        html`<label class="nu-check">
          <input type="checkbox" checked=${tags.includes(key)} onChange=${() => toggle(key)} />${title}</label
        >`,
    )}
    <label class="nu-field"
      >Nota privada opcional
      <input
        type="text"
        maxlength="250"
        placeholder="Cumpleaños, cena fuera…"
        value=${note}
        onInput=${(e) => setNote(e.target.value)}
    /></label>
    <small>La previsión aprende de las marcas y los pesajes. La nota queda fuera del cálculo.</small>
    <button
      class="nu-btn primary"
      disabled=${busy || !tags.length}
      onClick=${() => save({ kind: "event", id: row.id, day, tags, note: note.trim() })}
    >
      Guardar
    </button>
    ${row.id &&
    html`<button
      class="nu-btn nu-delete"
      disabled=${busy}
      onClick=${() => save({ kind: "delete", id: row.id }, row)}
    >
      Quitar marca
    </button>`}
  </div>`;
}

const median = (values) => {
  const sorted = [...values].sort((a, b) => a - b);
  const mid = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
};

export function eventPatterns(days, end) {
  const window = history(days, end, 91);
  const groups = new Map(),
    ordinary = [];
  for (const [i, d] of window.entries()) {
    const next = window[i + 1];
    const change = next?.weight != null && d.weight != null ? next.weight - d.weight : null;
    if (!d.event) {
      if (change != null) ordinary.push(change);
      continue;
    }
    for (const tag of d.event.tags) {
      if (!groups.has(tag)) groups.set(tag, { tag, count: 0, changes: [] });
      const group = groups.get(tag);
      group.count++;
      if (change != null) group.changes.push(change);
    }
  }
  return [...groups.values()].map(({ tag, count, changes }) => ({
    tag,
    count,
    pairs: changes.length,
    controls: ordinary.length,
    difference: changes.length >= 3 && ordinary.length >= 7 ? median(changes) - median(ordinary) : null,
  }));
}

export function EventPatterns({ days, day }) {
  const groups = eventPatterns(days, day);
  if (!groups.length) return null;
  return html`<div class="nu-card nu-stack">
    <h3>Peso después de un exceso</h3>
    <small
      >Cambio de peso al día siguiente frente a días sin marca. Comparamos las medianas de los últimos 90 días con
      pesajes consecutivos.</small
    >
    ${groups.map(
      (g) =>
        html`<div class="nu-line nu-space">
          <span
            ><strong>${labels[g.tag]}</strong><br /><small>${g.pairs} de ${g.count} con ambos pesajes</small></span
          >
          <b
            >${g.difference == null
              ? "Faltan datos"
              : (g.difference > 0 ? "+" : "") + fmt(g.difference, 2) + " kg"}</b
          >
        </div>`,
    )}
    <small
      >Se necesitan tres pares por tipo y siete sin marca. Hay ${groups[0].controls} sin marca. Varias marcas
      pueden coincidir. La diferencia no demuestra causalidad ni representa grasa ganada.</small
    >
  </div>`;
}
