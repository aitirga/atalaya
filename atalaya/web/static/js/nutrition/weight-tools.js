import { html, useState } from "../../vendor/preact-htm.js";
import { dateLabel, DecimalInput, Field, fmt, ico, Photo, picture, Remove } from "./common.js";
import { direction, effect, occasions, weightTrend } from "./occasions.js";

export function Trends({ days, day }) {
  return html`<div class="nu-card">
    <h3>Tendencia del peso</h3>
    ${[14, 30, 90].map(n => html`<div class="nu-line nu-space">
      <span>Últimos ${n} días</span><strong>${weightTrend(days, day, n)}</strong>
    </div>`)}
    <small>Hasta el ${dateLabel(day)}. Se necesitan cuatro pesajes que abarquen al menos una semana y uno reciente.</small>
  </div>`;
}

export function Scale({ api, data, day, hiddenWeight, busy, task, save, days }) {
  const [weight, set] = useState(null);
  const previous = Object.keys(days).filter(d => d <= day && days[d].weight).sort().at(-1);
  const latest = days[previous]?.weight;
  const check = latest && weight > 0 && Math.abs(weight - latest) > Math.max(3, latest * 0.1);
  const read = file => {
    set(null);
    return task(async () => {
      const canvas = await picture(file, 1152);
      return api("scale", { photo: canvas.toDataURL("image/jpeg", 0.92).split(",")[1] });
    }, result => set(result.weight));
  };
  return html`<div class="nu-stack">
    <small>Encuadra solo la pantalla con los dígitos y la unidad kg. La foto se envía a la IA de Atalaya para leerla y no se guarda en el álbum.</small>
    ${data.demo ? html`<small>La demo no consulta a la IA. La lectura está disponible en la casa real.</small>`
      : data.ai ? html`<${Photo} capture="environment" title=${weight ? "Repetir foto" : "Fotografiar báscula"} busy=${busy} onPick=${read}/>`
      : html`<p>Activa la IA de Atalaya para leer la báscula.</p>`}
    ${weight != null && html`${hiddenWeight
      ? html`<strong role="status">Lectura obtenida · peso oculto</strong>`
      : html`<label class="nu-field nu-weight">Comprueba la lectura · kg
        <${DecimalInput} value=${weight} onValue=${v => set(v ?? 0)}/></label>`}
      ${check && html`<small role="alert">La lectura difiere mucho del último pesaje. Repite la foto para comprobarla.</small>`}
      <button class="nu-btn primary" disabled=${busy || weight < 1 || weight > 500}
        onClick=${() => save({ kind: "measure", day, weight, source: "Foto de báscula" })}>Guardar pesaje · ${dateLabel(day)}</button>`}
    <small>La lectura puede fallar. Solo se añade al diario cuando pulsas Guardar.</small>
  </div>`;
}

export function OccasionEditor({ row, save, busy, data }) {
  const [name, rename] = useState(row.name || "");
  const [from, start] = useState(row.from);
  const [to, end] = useState(row.to);
  return html`<div class="nu-stack">
    <${Field} type="text" label="Nombre" placeholder="Vacaciones, cumpleaños…" maxlength="60" value=${name} onChange=${rename}/>
    <${Field} type="date" label="Desde" min="2000-01-01" max=${data.today} value=${from}
      onChange=${v => { start(v); if (from === to || v > to) end(v); }}/>
    <${Field} type="date" label="Hasta" min=${from} value=${to} onChange=${end}/>
    <small>Para un solo día, deja la misma fecha en ambos campos.</small>
    <button class="nu-btn primary" disabled=${busy || !name.trim() || !from || !to || from > data.today || from > to}
      onClick=${() => save({ kind: "occasion", id: row.id, name, from, to })}>Guardar fechas</button>
    <${Remove} row=${row} busy=${busy} save=${save}/>
  </div>`;
}

export function Occasions({ entries, day, data, days, show, hiddenWeight, occasionYear, chooseYear }) {
  const current = +data.today.slice(0, 4);
  // Keep the Christmas interval visible through its follow-up week.
  const year = occasionYear ?? Math.max(2000, Number(day.slice(0, 4)) - Number(day.slice(5) <= "01-13"));
  const rows = occasions(year, entries).filter(r => r.from <= data.today);
  return html`<div class="nu-card">
    <div class="nu-line nu-space"><h3>Fechas clave</h3>
      <button class="nu-link" onClick=${() => show("occasion", "Añadir fechas", { from: day, to: day })}>${ico("plus")} Añadir</button>
    </div>
    <div class="nu-line nu-space">
      <button class="nu-icon" aria-label="Año anterior" disabled=${year <= 2000} onClick=${() => chooseYear(year - 1)}>${ico("back")}</button>
      <strong>${year}</strong>
      <button class="nu-icon" aria-label="Año siguiente" disabled=${year >= current} onClick=${() => chooseYear(year + 1)}>${ico("chevron")}</button>
    </div>
    <small>Comparamos la mediana de los siete días anteriores con la de los siete posteriores. Si sigue en curso, comparamos con los últimos siete días del periodo. Mínimo tres días con peso a cada lado. El cambio puede tener otras causas.</small>
    ${!rows.length && html`<p>Aún no hay fechas este año. Añade tus vacaciones o consulta el año anterior.</p>`}
    ${rows.map(r => {
      const { before, after, change, partial, pending, ongoing } = effect(days, data.today, r);
      const value = pending || (change == null || hiddenWeight ? direction(change) : (change > 0 ? "+" : "") + fmt(change, 2) + " kg");
      return html`<div class="nu-occasion">
        <div>${r.id ? html`<button class="nu-link" onClick=${() => show("occasion", "Editar fechas", r)}>${ico("pen")}${r.name}</button>` : html`<strong>${r.name}</strong>`}
          <small>${dateLabel(r.from)}${r.to !== r.from ? " – " + dateLabel(r.to) : ""}</small>
        </div>
        <div><strong>${value}</strong><small>${before} antes · ${after} ${ongoing ? "durante" : "después"}${partial && !pending ? " · parcial" : ""}</small></div>
      </div>`;
    })}
  </div>`;
}
