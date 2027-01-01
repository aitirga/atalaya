import { html, useState } from "../../vendor/preact-htm.js";
import { Remove, ico, fmt, dateLabel, delta } from "./common.js";
import { Physique, comparable } from "./physique.js";
import { labels } from "./geometry.js";
import { Evolution, colorOf, order, series, useShown } from "./evolution.js";
import { MeasurePhotos } from "./album.js";
import { Goal, Ideal } from "./goal.js";
import { BodyIcon, ThemeIcon } from "./bodyicon.js";
import { evaluate, idealRow, scans } from "./canon.js";

// The body measures: on the page, a short summary that opens them; in their sheet, five themes,
// one at a time: the goal, the evolution, every measure, the shape in 3D and the sessions with their photos.

export const metrics = {
  weight: "Peso",
  shoulderSpan: "Entre hombros",
  definition: "Definición visual",
  ...Object.fromEntries(Object.entries(labels).map(([k, v]) => [k, v + " · contorno"])),
  volume: "Volumen del tronco",
  ...Object.fromEntries(Object.entries(labels).map(([k, v]) => [k + "Width", v + " · ancho"])),
};
export const unit = (k) => (k === "definition" ? " / 10" : k === "weight" ? " kg" : k === "volume" ? " l" : " cm");
export const fields = (row) => Object.keys(metrics).filter((k) => row[k] != null);
export const summary = (row, hiddenWeight = false) => fields(row).filter(k => !hiddenWeight || k !== "weight").map((k) => metrics[k] + " " + fmt(row[k], 1) + unit(k)).join(" · ");

const measures = (entries, day) =>
  entries.filter((r) => r.day <= day && r.kind === "measure").sort((a, b) => a.day.localeCompare(b.day));
const measuredKeys = (rows) => order(Object.keys(metrics).filter((k) => rows.some((r) => r[k] != null)));

/** A measure's latest value and its change since the comparable reading before it. */
function latestOf(rows, k) {
  const values = rows.filter((r) => r[k] != null);
  const last = values.at(-1);
  if (!last) return null;
  const prev = values
    .slice(0, -1)
    .filter((r) => comparable(last, r))
    .at(-1);
  return { value: last[k], change: prev ? last[k] - prev[k] : null, day: last.day };
}

export const THEMES = [
  { key: "goal", name: "Objetivo", hint: "Nota y metas" },
  { key: "evolution", name: "Evolución", hint: "Todas en una gráfica" },
  { key: "zones", name: "Medidas", hint: "Cada zona" },
  { key: "shape", name: "Forma 3D", hint: "Tronco y canon" },
  { key: "history", name: "Historial", hint: "Sesiones y fotos" },
];

/** The measures on the page: the score and three key zones, and a way into the rest. */
export function MeasuresSummary({ entries, day, cfg, show }) {
  const rows = measures(entries, day);
  const all = scans(rows);
  const latest = all.at(-1);
  const score = latest ? evaluate(latest, cfg.physique, all, latest).score : null;
  const open = (block) => show("measures", "Medidas", { block });
  const keys = measuredKeys(rows).filter((k) => k !== "weight");
  const pick = ["waist", "waistWidth", "chest", "chestWidth", "shoulderSpan", "armWidth", "arm"]
    .filter((k) => keys.includes(k))
    .filter((k, i, list) => !list.slice(0, i).some((o) => series(o)?.zone === series(k)?.zone))
    .slice(0, 3);
  return html`<section class="nu-msum" aria-label="Medidas">
    <button type="button" class="nu-msum-head" onClick=${() => open("goal")}>
      <${ThemeIcon} name="zones"/><span><strong>Medidas</strong>
      <small>${latest ? "Último escaneo · " + dateLabel(latest.day) : keys.length ? "Manuales" : "Sin medidas aún"}</small></span>
      ${ico("chevron")}</button>
    ${
      keys.length || latest
        ? html`<div class="nu-mgrid">
      ${score != null && html`<button type="button" class="nu-mtile" onClick=${() => open("goal")}>
        <${ThemeIcon} name="goal"/><span><b>${fmt(score, 1)}<small> / 10</small></b><small>Objetivo</small></span></button>`}
      ${pick.map((k) => {
        const s = series(k),
          last = latestOf(rows, k);
        return html`<button type="button" class="nu-mtile" onClick=${() => open("zones")}>
          <${BodyIcon} k=${k} color=${colorOf(k)}/><span><b>${fmt(last.value, 1)}<small>${unit(k)}</small></b>
          <small>${s.label}${last.change != null ? " · " + delta(last.change) : ""}</small></span></button>`;
      })}
    </div>`
        : html`<p>Toca «+ Medidas» y haz una foto de frente y otra de perfil.</p>`
    }
  </section>`;
}

function Zones({ rows, onPick }) {
  const keys = measuredKeys(rows).filter((k) => k !== "weight");
  if (!keys.length) return html`<p>Sin medidas todavía.</p>`;
  return html`<div class="nu-stack">
    <div class="nu-mgrid">
      ${keys.map((k) => {
        const s = series(k),
          last = latestOf(rows, k);
        return html`<button type="button" class="nu-mtile" onClick=${() => onPick(k)} aria-label=${s.label + " · " + s.detail + ", " + fmt(last.value, 1) + unit(k) + ". Ver evolución"}>
          <${BodyIcon} k=${k} color=${colorOf(k)}/><span><b>${fmt(last.value, 1)}<small>${unit(k)}</small></b>
          <small class="nu-mlabel">${s.label}<span>${s.detail}</span></small>
          <small class="nu-mchange">${last.change != null ? delta(last.change) + unit(k) : dateLabel(last.day)}</small></span></button>`;
      })}
    </div>
    <small>Último valor de cada medida y su cambio desde la medición comparable anterior. Toca una para verla en la evolución.</small>
  </div>`;
}

function Shape({ rows, cfg }) {
  const all = rows.filter((r) => r.scene);
  const photo = all.at(-1);
  if (!photo) return html`<p>Haz un escaneo con «+ Medidas» para ver la forma del tronco.</p>`;
  const earlier = all.filter((r) => r !== photo && comparable(photo, r));
  const latest = scans(rows).at(-1);
  return html`<div class="nu-stack">
    ${latest && html`<div class="nu-shape-ideal"><div class="nu-line nu-space"><strong>Tú y tu canon</strong><small>${dateLabel(latest.day)}</small></div>
      <${Ideal} row=${latest} ideal=${idealRow(latest, cfg.physique)}/></div>`}
    <${Physique} row=${photo} previous=${earlier.at(-1)} history=${earlier}/>
  </div>`;
}

function History({ hiddenWeight, rows, data, save, busy }) {
  const [all, expand] = useState(false),
    [opened, see] = useState(() => new Set());
  const blocks = rows.filter((r) => fields(r).some((k) => k !== "weight")).reverse();
  if (!blocks.length) return html`<p>Sin sesiones de medidas todavía.</p>`;
  return html`<div class="nu-stack nu-sessions">
    ${blocks.slice(0, all ? blocks.length : 8).map(
      (r, i) => html`<div class="nu-session" key=${r.id}>
      <details onToggle=${(e) => e.currentTarget.open && !opened.has(r.id) && see(new Set([...opened, r.id]))}>
        <summary>${dateLabel(r.day)} · ${r.scene ? (r.paired ? "Frente y perfil" : "Frente") : "Manual"} · #${blocks.length - i}</summary>
        ${data.album && r.scene && opened.has(r.id) && html`<${MeasurePhotos} row=${r}/>`}
        <p>${summary(r, hiddenWeight)}</p>
        ${r.scene && opened.has(r.id) && html`<${Physique} row=${r} previous=${rows.slice(0, rows.indexOf(r)).filter((x) => comparable(r, x)).at(-1)}/>`}
      </details>
      <${Remove} row=${r} save=${save} busy=${busy}/>
    </div>`,
    )}
    ${blocks.length > 8 && html`<button class="nu-link" onClick=${() => expand(!all)}>${all ? "Ver menos" : "Ver todas"}</button>`}
  </div>`;
}

/** The measures sheet: the themes as a grid of small pictures, and the one chosen below. */
export function Measures(props) {
  const { row, entries, day, data, days, cfg } = props;
  const [block, choose] = useState(row?.block || "goal");
  const rows = measures(entries, day);
  const keys = measuredKeys(rows).filter((k) => k !== "weight");
  const { shown, toggle, only } = useShown(data.person, keys);
  const sessions = rows.filter((r) => fields(r).some((k) => k !== "weight")).length;
  const note = {
    goal: (() => {
      const all = scans(rows);
      const s = all.length ? evaluate(all.at(-1), cfg.physique, all, all.at(-1)).score : null;
      return s != null ? fmt(s, 1) + " / 10" : "Sin escaneo";
    })(),
    evolution: shown.filter((k) => keys.includes(k)).length + " en la gráfica",
    zones: keys.length + " medidas",
    shape: rows.some((r) => r.paired) ? "Con perfil" : "Solo frente",
    history: sessions + (sessions === 1 ? " sesión" : " sesiones"),
  };
  return html`<div class="nu-stack nu-measures">
    <nav class="nu-themes" aria-label="Temas de medidas">
      ${THEMES.map(
        (t) => html`<button type="button" aria-pressed=${block === t.key} onClick=${() => choose(t.key)}>
        <${ThemeIcon} name=${t.key}/><b>${t.name}</b><small>${note[t.key] || t.hint}</small></button>`,
      )}
    </nav>
    <section class="nu-theme">
      ${block === "goal" && html`<${Goal} ...${props}/>`}
      ${block === "evolution" && html`<${Evolution} days=${days} day=${day} keys=${keys} shown=${shown} toggle=${toggle}/>`}
      ${block === "zones" && html`<${Zones} rows=${rows} onPick=${(k) => {
        only(k);
        choose("evolution");
      }}/>`}
      ${block === "shape" && html`<${Shape} rows=${rows} cfg=${cfg}/>`}
      ${block === "history" && html`<${History} rows=${rows} ...${props}/>`}
    </section>
  </div>`;
}
