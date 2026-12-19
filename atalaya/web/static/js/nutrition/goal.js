import { html, useState } from "../../vendor/preact-htm.js";
import { CRITERIA, DEFAULT_LEVEL, evaluate, gap, goalsOf, scans } from "./canon.js";
import { Field, fmt, dateLabel, delta } from "./common.js";
import { Torso, FrontSections } from "./physique.js";

// Plain words, not encouragement: what the number means and what it takes.
function verdict(score) {
  if (score == null) return "";
  if (score < 5) return "Lejos de tu meta. Con lo que haces ahora, esto no se mueve: hace falta un cambio real.";
  if (score < 7) return "A medio camino. Lo fácil ya está; lo que falta exige constancia de verdad.";
  if (score < 9) return "Cerca, pero aún no. Lo último es lo más difícil de conseguir.";
  if (score < 10) return "Casi en tu meta. No aflojes ahora.";
  return "En tu meta. Sube el listón.";
}

const tone = (score) => (score == null ? "none" : score >= 8 ? "good" : score >= 5.5 ? "still" : "bad");
const show = (c, v) => (v == null ? "—" : fmt(v, c.digits));

function Sparkline({ points }) {
  if (points.length < 2) return null;
  const x = (i) => 4 + (i * 192) / (points.length - 1),
    y = (v) => 40 - v * 3.6;
  const line = points.map((p, i) => x(i) + "," + y(p.score)).join(" ");
  return html`<svg class="nu-goal-trend" viewBox="-4 -4 208 52" role="img" aria-label="Puntuación de cada escaneo">
    <path d=${"M4 " + y(10) + "H196"} stroke="currentColor" opacity=".25" stroke-dasharray="3 4"/>
    <polygon points=${`4,44 ${line} 196,44`} fill="currentColor" opacity=".1"/>
    <polyline points=${line} fill="none" stroke="currentColor" stroke-width="2.5" stroke-linejoin="round"/>
    ${points.length < 24 && points.slice(0, -1).map((p, i) => html`<circle cx=${x(i)} cy=${y(p.score)} r="2.5" fill="currentColor"/>`)}
    <circle cx="196" cy=${y(points.at(-1).score)} r="7" fill="currentColor" opacity=".2"/>
    <circle cx="196" cy=${y(points.at(-1).score)} r="4" fill="currentColor"/>
  </svg>`;
}

export function Ideal({ row, ideal }) {
  if (row.paired && row.depths?.every(Boolean) && row.sections?.every(Boolean))
    return html`<${Torso} row=${row} ideal=${ideal}/>`;
  if (!row.sections?.every(Boolean)) return null;
  return html`<div class="nu-torso">
    <${FrontSections} samples=${row.sections} comparison=${ideal?.sections} goal/>
    <small>Verde · medición actual. Violeta discontinuo · proyección con tus metas. Añade el perfil para verlo en 3D.</small></div>`;
}

function Goals({ physique, latest, cfg, save, busy }) {
  const [values, set] = useState(() => ({ ...goalsOf(physique), level: physique?.level ?? DEFAULT_LEVEL }));
  const keep = (start) => {
    const goals = Object.fromEntries(CRITERIA.map((c) => [c.key, values[c.key]]).filter(([, v]) => v != null));
    const base = start
      ? Object.fromEntries(CRITERIA.map((c) => [c.key, c.read(latest)]).filter(([, v]) => v != null))
      : physique?.base || {};
    save({
      ...cfg,
      kind: "config",
      physique: { goals, level: values.level ?? DEFAULT_LEVEL, base, since: start ? latest.day : physique?.since || latest.day },
    });
  };
  return html`<details class="nu-goal-edit"><summary>Ajustar metas y punto de partida</summary>
    <div class="nu-fields">
      ${CRITERIA.map(
        (c) => html`<${Field} label=${c.name + " · " + c.detail} value=${values[c.key]} placeholder=${fmt(c.canon, c.digits)}
          inputmode=${c.min < 0 ? "text" : "decimal"} onChange=${(v) => set({ ...values, [c.key]: v })}/>`,
      )}
      <${Field} label="Nivel de partida · 1 a 9" value=${values.level} onChange=${(v) => set({ ...values, level: v })}/>
    </div>
    <small>Vacío = canon clásico (${CRITERIA.map((c) => c.name.toLowerCase() + " " + fmt(c.canon, c.digits)).join(" · ")}). El nivel es dónde te pones hoy respecto a tus metas; 10 es llegar a ellas.</small>
    <div class="nu-line">
      <button class="nu-btn primary" disabled=${busy} onClick=${() => keep(false)}>Guardar metas</button>
      <button class="nu-btn" disabled=${busy} onClick=${() => keep(true)}>Empezar desde el ${dateLabel(latest.day)}</button>
    </div>
  </details>`;
}

/** Where the body stands against its goals, how it moved since the start, and the shape it is aiming at. */
export function Goal({ entries, cfg, day, save, busy }) {
  const rows = scans(entries).filter((r) => r.day <= day);
  const latest = rows.at(-1);
  const physique = cfg.physique;
  if (!latest)
    return html`<div class="nu-goal"><h3>Objetivo físico</h3>
      <p>Haz un escaneo con «+ Medidas» (frente y, mejor, perfil) para medirte contra el canon y fijar tus metas.</p></div>`;
  const now = evaluate(latest, physique, rows, latest);
  const since = physique?.since;
  const path = rows
    .filter((r) => !since || r.day >= since)
    .map((r) => ({ day: r.day, score: evaluate(r, physique, rows, latest).score }))
    .filter((p) => p.score != null);
  const first = path[0];
  return html`<div class="nu-goal">
    <div class="nu-line nu-space"><h3>Objetivo físico</h3><small>${dateLabel(latest.day)}</small></div>
    <div class="nu-line nu-space">
      <strong class="nu-big">${fmt(now.score, 1)}<small> / 10</small></strong>
      ${first && path.length > 1 && html`<span class="nu-person">${delta(now.score - first.score)} desde el ${dateLabel(first.day)}</span>`}
    </div>
    <p class="nu-goal-verdict">${verdict(now.score)}</p>
    <${Sparkline} points=${path}/>
    ${
      !since &&
      html`<small>Sin punto de partida fijado: este escaneo cuenta como ${fmt(now.level, 1)}. Fíjalo abajo para medir tu progreso desde hoy.</small>`
    }
    <div class="nu-goal-items">
      ${now.items.map(
        (i) => html`<div class=${"nu-goal-item " + tone(i.score)}>
        <div class="nu-line nu-space"><span><strong>${i.name}</strong> <small>${i.detail}</small></span>
          <b>${i.score == null ? "—" : fmt(i.score, 1)}</b></div>
        <meter min="0" max="10" low="5" high="8" optimum="10" value=${i.score ?? 0} aria-label=${i.name}></meter>
        <small>${i.value == null
          ? i.key === "definition" ? "Sin lectura con el nuevo cálculo. Mide con luz frontal uniforme." : "Sin dato en este escaneo."
          : "Ahora " + show(i, i.value) + " · meta " + show(i, i.goal) + (i.base != null ? " · inicio " + show(i, i.base) : "")}</small>
        ${gap(i, latest) && html`<small class="nu-goal-gap">${gap(i, latest)}</small>`}
      </div>`,
      )}
    </div>
    <${Goals} key=${JSON.stringify(physique || {})} physique=${physique} latest=${latest} cfg=${cfg} save=${save} busy=${busy}/>
    <small>Escala personal: tu punto de partida vale ${fmt(now.level, 1)} y tus metas 10. El canon clásico es exigente a propósito. Se mide en ancho frontal, así que compara siempre con el mismo espejo, luz y postura.</small>
  </div>`;
}
