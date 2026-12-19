import { html, useState } from "../../vendor/preact-htm.js";
import { Field, Remove, ico, fmt, dateLabel, delta } from "./common.js";
import { Pills } from "../pills.js";
import { Forecast } from "./brief.js";
import { Physique, comparable } from "./physique.js";
import { labels } from "./geometry.js";
import { history, trend, dayIndex, shift } from "./model.js";

const metrics = {
  weight: "Peso",
  ...labels,
  volume: "Volumen del tronco",
  ...Object.fromEntries(Object.entries(labels).map(([k, v]) => [k + "Width", v + " · ancho"])),
};
const unit = (k) => (k === "weight" ? " kg" : k === "volume" ? " l" : " cm");

export function Log({ row, kind, day, energy, busy, save, entries = [] }) {
  const [values, set] = useState({ ...row });
  // A mirror session is read against the comparable ones before it, as right after the photos.
  const earlier = row.scene
    ? entries
        .filter((x) => x.kind === "measure" && x.id !== row.id && x.day < row.day && comparable(row, x))
        .sort((a, b) => a.day.localeCompare(b.day))
    : [];
  const field = (k, label, type = "number") =>
    html`<${Field} label=${label} type=${type} value=${values[k]} onChange=${(v) => set({ ...values, [k]: v })}/>`;
  const isApple = row.source === "Apple";
  return html`<form class="nu-stack" onSubmit=${(e) => {
    e.preventDefault();
    save({ ...values, day, kind });
  }}>
   ${
     row.scene
       ? html`<${Physique} row=${row} previous=${earlier.at(-1)} history=${earlier}/>`
       : isApple
         ? html`<p>Dato sincronizado con Apple. Si se vuelve a importar tras borrarlo, aparecerá de nuevo.</p>`
         : html`<div class="nu-fields">${
             kind === "workout"
               ? html`${field("name", "Actividad", "text")}${field("minutes", "Minutos")}${energy && field("kcal", "Kcal activas (opcional)")}`
               : Object.keys(metrics)
                   .filter((k) => (!k.endsWith("Width") && k !== "volume") || row[k] != null)
                   .map((k) => field(k, metrics[k] + " ·" + unit(k)))
           }</div>
       ${kind === "measure" && html`<small>Registra solo lo que hayas medido. Usa perímetros para las medidas con cinta.</small>`}
       <button class="nu-btn primary" disabled=${busy}>Guardar registro</button>`
   }
   <${Remove} row=${row} busy=${busy} save=${save}/>
   </form>`;
}

function Graph({ days, day, cfg, energy }) {
  const [count, range] = useState(30),
    [selection, pick] = useState(null),
    [metric, select] = useState("weight");
  const period = history(days, day, count);
  const items = period.map((d) => ({
    ...d,
    weight: metric === "weight" ? d.weight : d.measures.filter((x) => x[metric]).at(-1)?.[metric],
  }));
  const { latest, slope, points, estimate, spread } = trend(items);
  const forecast =
    metric === "weight" && estimate != null && latest.day >= shift(day, -3) && Math.abs(slope) < 0.16 && spread < 1.6;
  const look = forecast ? 7 : 0;
  const target = metric === "weight" ? cfg.target : null;
  const values = points.map((p) => p.weight);
  if (forecast) values.push(estimate + slope * 7 - spread, estimate + slope * 7 + spread);
  if (target && latest && Math.abs(target - latest.weight) < 6) values.push(target);
  const lo = Math.floor(Math.min(...values) - 0.4),
    hi = Math.ceil(Math.max(...values) + 0.4);
  const start = dayIndex(items[0].day);
  const x = (i) => 48 + (520 * i) / (count - 1 + look),
    y = (v) => 22 + (145 * (hi - v)) / (hi - lo);
  const coords = points.map((p) => [x(p.time - start), y(p.smooth)]);
  const line = coords.map((p) => p.join(",")).join(" ");
  const current = items.find((r) => r.day === selection) || latest || items.at(-1);
  const maxFood = Math.max(1, ...items.map((d) => d.kcal || 0)),
    maxSport = Math.max(1, ...items.map((d) => d.minutes || 0));
  const bar = 300 / (count + look);
  return html`<div class="nu-card nu-graph">
    <div class="nu-line nu-space nu-graph-head"><${Pills} label="Medida en la curva" value=${metric} onChange=${(k) => {
      select(k);
      pick(null);
    }} options=${Object.keys(metrics)
      .filter((k) => k === "weight" || Object.values(days).some((d) => d.measures.some((m) => m[k])))
      .map((k) => ({ value: k, label: metrics[k] }))}/>
      <div class="nu-range">${[14, 30, 90].map(
        (n) =>
          html`<button aria-pressed=${count === n} onClick=${() => {
            range(n);
            pick(null);
          }}>${n}d</button>`,
      )}</div>
    </div>
    <div class="nu-line nu-space"><strong class="nu-big">${fmt(current.weight, 1)}<small>${unit(metric)}</small></strong>
      ${slope != null && html`<span class="nu-person">${delta(slope * 7, unit(metric))} / semana</span>`}</div>
    <small>${dateLabel(current.day)} · ${fmt(current.minutes || 0)} min de deporte ${energy && current.meals.length ? " · " + fmt(current.kcal) + " kcal ingeridas" : ""}</small>
    ${
      latest
        ? html`<svg class="nu-plot" viewBox="0 0 600 258" role="img" aria-label="Observaciones, tendencia y registros diarios"
      onPointerDown=${(e) => {
        const box = e.currentTarget.getBoundingClientRect();
        const i = Math.round(((((e.clientX - box.left) * 600) / box.width - 48) * (count - 1 + look)) / 520);
        if (items[i]) pick(items[i].day);
      }}>
      <defs><linearGradient id="nu-fill" x1="0" x2="0" y1="0" y2="1">
        <stop offset="0%" stop-color="#35e5be" stop-opacity=".36"/><stop offset="100%" stop-color="#35e5be" stop-opacity="0"/>
      </linearGradient></defs>
      ${[lo, (lo + hi) / 2, hi].map((v) => html`<path d=${"M44 " + y(v) + "H580"} stroke="#ffffff22"/><text x="0" y=${y(v) + 5}>${fmt(v, 1)}</text>`)}
      ${target && target >= lo && target <= hi && html`<path d=${"M44 " + y(target) + "H580"} stroke="#baf786" stroke-dasharray="4 5"/>`}
      <polygon points=${coords[0][0] + ",180 " + line + " " + coords.at(-1)[0] + ",180"} fill="url(#nu-fill)"/>
      <polyline points=${line} fill="none" stroke="#52e3be" stroke-width="4" stroke-linejoin="round"/>
      ${points.map((p) => html`<circle cx=${x(p.time - start)} cy=${y(p.weight)} r=${p.day === current.day ? 6 : 3} fill="#fff" opacity=${p.day === current.day ? 1 : 0.6}/>`)}
      ${
        forecast &&
        html`<path d=${"M" + coords.at(-1).join(",") + "L" + x(latest.time - start + 7) + " " + y(estimate + slope * 7)}
         stroke="#baf786" stroke-width="3" stroke-dasharray="6 6" fill="none"/>`
      }
      ${items.map(
        (d, i) => html`
        ${energy && d.kcal > 0 && html`<rect x=${x(i) - bar} y=${224 - (d.kcal / maxFood) * 33} width=${bar} height=${(d.kcal / maxFood) * 33} rx="2" fill="#ffb571" opacity=${d.closed ? 1 : 0.45}/>`}
        <rect x=${x(i)} y=${224 - ((d.minutes || 0) / maxSport) * 33} width=${bar} height=${((d.minutes || 0) / maxSport) * 33} rx="2" fill="#88baff"/>`,
      )}
      <path d=${"M" + x(dayIndex(current.day) - start) + " 16V228"} stroke="#ffffff66" stroke-dasharray="3 4"/>
      <text x="28" y="249">${dateLabel(items[0].day)}</text><text x="550" text-anchor="end" y="249">${dateLabel(day)}</text>
    </svg>
    <div class="nu-legend"><span>Media suavizada</span>${energy && html`<span>Comidas</span>`}<span>Deporte</span></div>
    <small>${forecast ? "Proyección a 7 días · " + fmt(estimate + slope * 7, 1) + " kg si sigue la tendencia. " : ""}Toca un día para consultar sus datos. Barras a escala propia.</small>`
        : html`<p>Sin mediciones en este periodo. Registra una para empezar la curva.</p>`
    }
  </div>`;
}

function Shape({ entries, day, show }) {
  const rows = entries.filter((r) => r.day <= day && r.kind === "measure").sort((a, b) => a.day.localeCompare(b.day));
  const photo = rows.filter((r) => r.scene).at(-1);
  const keys = Object.keys(metrics).filter(
    (k) => k !== "weight" && rows.some((r) => r[k]) && (!k.endsWith("Width") || !rows.some((r) => r[k.slice(0, -5)])),
  );
  return html`<div class="nu-card nu-shape"><div class="nu-line nu-space"><h3>Mi evolución</h3>
    <button class="nu-btn" onClick=${() => show("body", "Escáner corporal")}>${ico("camera")} Medir</button></div>
    <div class="nu-figure">
      <svg viewBox="0 0 102 208" aria-hidden="true">
        <path d="M43 29Q24 33 21 41L7 96Q1 107 9 110L18 99 30 63 35 82 30 104 33 143 37 189 31 200Q38 205 46 201L51 115 56 201Q64 205 71 200L65 189 69 143 72 104 67 82 72 63 84 99 93 110Q101 107 95 96L81 41Q78 33 59 29L58 23Q68 3 51 3Q34 3 44 23Z" fill="currentColor" opacity=".17" stroke="currentColor"/>
        ${[
          [31, 71, 49],
          [35, 67, 72],
          [33, 69, 85],
          [30, 72, 100],
          [17, 28, 58],
          [32, 50, 124],
        ].map(
          ([l, r, y]) =>
            html`<path d=${"M" + l + " " + y + "H" + r} stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/>`,
        )}
      </svg>
      <div>${
        keys.length
          ? keys.map((k) => {
              const values = rows.filter((r) => r[k]),
                last = values.at(-1),
                prev = values
                  .slice(0, -1)
                  .filter((r) => comparable(last, r))
                  .at(-1);
              return html`<div><span>${metrics[k]}</span><b>${fmt(last[k], 1)}${unit(k)}</b>
          <small>${prev ? delta(last[k] - prev[k]) : "—"}</small></div>`;
            })
          : html`<p>Registra tus perímetros con cinta o analiza una foto frontal y otra de perfil.</p>`
      }</div>
    </div>
    ${
      photo &&
      html`<details><summary>Evaluación del físico · ${dateLabel(photo.day)}</summary>
      <${Physique} row=${photo} previous=${rows.filter((r) => r !== photo && comparable(photo, r)).at(-1)}/></details>`
    }
    <small>Últimos valores y cambio desde la medición comparable anterior. Las fotos se procesan solo en este dispositivo.</small>
  </div>`;
}

function Week({ days, day, cfg, visit, stats }) {
  const values = history(days, day, 7);
  const max = Math.max(1, ...values.map((d) => d.minutes || 0));
  const pending = cfg.minutes ? Math.max(0, cfg.minutes - stats.week.minutes) : null;
  return html`<div class="nu-stack">
    <div class="nu-week">
      ${values.map(
        (
          d,
        ) => html`<button onClick=${() => visit(d.day)} aria-label=${dateLabel(d.day) + " · " + (d.minutes ? fmt(d.minutes) + " minutos" : "Sin sesión registrada")}>
        <b>${d.minutes ? fmt(d.minutes) : "—"}</b>
        <span><i style=${{ height: ((d.minutes || 0) * 100) / max + "%" }}/></span>
        <small>${new Date(d.day + "T12:00").toLocaleDateString("es-ES", { weekday: "short" }).slice(0, 2)}</small>
      </button>`,
      )}
    </div>
    ${pending != null && html`<small>${pending > 0 ? fmt(pending) + " min para alcanzar la meta semanal." : "Meta semanal cumplida."} Los días sin sesión pueden ser descanso.</small>`}
  </div>`;
}

export function Activity(props) {
  const { energy, entries, stats: s, show, data } = props;
  const d = s.today;
  return html`<div class="nu-grid">
    <${Graph} ...${props}/>
    <div class="nu-card nu-training">
      <div class="nu-line nu-space"><h3>Últimos 7 días</h3>${ico("pulse")}</div>
      <div class="nu-big">${fmt(s.week.minutes)} <small>${props.cfg.minutes ? "/ " + props.cfg.minutes + " min" : "min"}</small></div>
      ${props.cfg.minutes && html`<progress aria-label="Minutos de la semana" max=${props.cfg.minutes} value=${s.week.minutes}/>`}
      <${Week} ...${props}/>
      <small>${s.week.sessions} sesiones · ${s.week.days} días activos · ${delta(s.week.minutes - s.before.minutes, " min")} frente a los 7 anteriores</small>
      ${
        energy &&
        html`<button class="nu-item" onClick=${() => show("apple", "Salud de Apple")}><span class="nu-badge">${ico("phone")}</span>
        <span><strong>Salud de Apple</strong><small>${data.companion?.phone ? (data.companion.available ? "Home Assistant · " + Object.keys(data.companion.readings).length + " lecturas" : "Home Assistant · Sin conexión") : data.companion?.phones?.length ? "Home Assistant · En pausa" : "Conectar con Home Assistant"}</small></span>${ico("chevron")}</button>
        <small>${fmt(d.motion)} kcal activas · ${fmt(d.resting)} en reposo${d.steps != null ? " · " + fmt(d.steps) + " pasos" : ""} el día seleccionado</small>`
      }
      <div class="nu-line"><button class="nu-btn primary" onClick=${() => show("workout", "Entrenamiento")}>${ico("plus")} Deporte</button>
       <button class="nu-btn" onClick=${() => show("measure", "Peso y medidas")}>${ico("plus")} Peso</button></div>
    </div>
    ${props.children}
    <div class="nu-card nu-log"><h3>Registro del día</h3>
      ${!d.workouts.length && !d.measures.length && html`<p>Sin entrenamientos ni medidas.</p>`}
      ${[...d.workouts, ...d.measures].map(
        (r) => html`<button class="nu-item" onClick=${() => show(r.kind, r.name || "Peso y medidas", r)}>
       <span class="nu-badge">${ico(r.name ? "walk" : "user")}</span>
       <span><strong>${r.name || [r.weight ? fmt(r.weight, 1) + " kg" : "Medidas", r.scene ? "Espejo " + r.scene : ""].join(" ")}</strong>
       <small>${r.source || (r.scene ? "Foto" : "Manual")} · ${
         r.name
           ? fmt(r.minutes) + " min"
           : Object.keys(metrics)
               .filter((k) => r[k] && k !== "weight")
               .map((k) => metrics[k])
               .join(", ") || "Peso"
       }</small></span>
       ${energy && r.kcal != null && html`<b>${fmt(r.kcal)} kcal</b>`}${ico("chevron")}</button>`,
      )}
      ${
        energy &&
        html`<details><summary>Balance y tendencias · 42 días</summary>
      <p>Gasto total estimado · ${fmt(s.observed)} kcal/día. Reposo típico de Apple · ${fmt(s.resting)} kcal/día.</p>
      ${s.remainder != null && html`<p>Al descontar las kcal activas de Apple quedan unas ${fmt(s.remainder)} kcal diarias. Incluyen digestión y actividad no registrada. El metabolismo basal no se puede aislar con estos datos.</p>`}
      ${s.correlations.map((p, i) => html`<p>${i ? "Ingesta menos actividad y cambio de peso semanal" : "Minutos de deporte e ingesta diaria"} · ${p ? "ρ " + fmt(p.r, 2) + " (" + p.n + " pares)" : "faltan datos"}</p>`)}
      <small>Correlaciones de Spearman con al menos diez pares y variación. Las ventanas semanales se solapan. Una asociación no demuestra la causa.</small></details>`
      }
    </div>
    <${Shape} ...${props}/>
    <${Forecast} ...${props}/>
  </div>`;
}
