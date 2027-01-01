import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { fmt, delta, dateLabel, ico, primeKeyboard } from "./common.js";
import { useStripMenu } from "../views/quick-actions.js";
import { Factors, ForecastFit } from "./fit.js";
import { daysOf, shift, history } from "./model.js";
import { evaluation, upcoming, overview, periodStats, calendarRange, calendarStats, comparePeriods } from "./score.js";

export function Yesterday({ data, days, cfg, onOpen }) {
  const day = shift(data.today, -1);
  const items = overview(data, days, cfg, day);
  const met = items.filter((i) => i.tone === "met").length;
  return html`<button class="nu-summary" onClick=${() => onOpen(day)}>
    <span class="nu-summary-head"><span><strong>Ayer</strong><small>${dateLabel(day)} · ${met} de ${items.length} cumplidos</small></span>
      <span class="nu-summary-open">Ver resumen ${ico("chevron")}</span></span>
    ${items.map(
      (i) => html`<span class=${"nu-status " + i.tone}>
      <small>${i.label}</small><b>${i.value}</b><em>${ico(i.tone === "met" ? "check" : i.tone === "near" ? "alert" : "info")}${i.status}</em>
      <small class="nu-status-goal">${i.goal}</small></span>`,
    )}
  </button>`;
}

export function LifeSummary({ person }) {
  const [data, set] = useState(null),
    [error, warn] = useState(""),
    [open, toggle] = useState(false);
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    const hide = () => {
      controller.abort();
      set(null);
      toggle(false);
      warn("");
    };
    const timer = setTimeout(hide, 60000);
    document.addEventListener("visibilitychange", hide);
    fetch("api/nutrition", {
      method: "POST",
      cache: "no-store",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ action: "summary", person }),
      signal: controller.signal,
    })
      .then(async (r) => {
        if (!r.ok) throw new Error();
        const d = await r.json();
        if (!controller.signal.aborted) set(d);
      })
      .catch(() => {
        if (!controller.signal.aborted) warn("No se pudo abrir tu resumen.");
      });
    return () => {
      clearTimeout(timer);
      controller.abort();
      document.removeEventListener("visibilitychange", hide);
    };
  }, [open, person]);
  const addMeal = () => {
    primeKeyboard(); // inside the tap: the keyboard comes up with the search field
    location.hash = "#/casa/tools/nutrition/anadir";
  };
  // Holding Nutrition: the diary's ways in, straight from Live.
  const [hold, floating] = useStripMenu([
    { id: "add", label: "Añadir comida", icon: "plus", kind: "pulse", place: "Buscar, escanear o describir", run: addMeal },
    { id: "photo", label: "Foto de comida", icon: "camera", kind: "pulse", run: () => (location.hash = "#/foto-comida") },
    { id: "today", label: "Diario de hoy", icon: "calendar", run: () => (location.hash = "#/casa/tools/nutrition") },
    { id: "yesterday", label: "Resumen de ayer", icon: "eye", run: () => (location.hash = "#/casa/tools/nutrition/ayer") },
  ]);
  return html`<section class="nu nu-life">
    <div class="nu-life-head">
    <a class="nu-btn nu-life-open" href="#/casa/tools/nutrition" aria-haspopup="menu" title="Nutrition · mantén pulsado para más" ...${hold}>${ico("pulse")} Nutrition</a>
    ${floating}
    <button class="nu-reveal" aria-label="Resumen de ayer" aria-expanded=${open} onClick=${() => {
      set(null);
      warn("");
      toggle(!open);
    }}>
      ${ico(open ? "eyeoff" : "eye")}<small>${open ? "Ocultar" : "Ayer"}</small></button>
    <button class="nu-btn primary nu-life-add" onClick=${addMeal}>${ico("plus")} Comida</button>
    <a class="nu-btn nu-life-photo" href="#/foto-comida" aria-label="Foto de comida" title="Foto de comida">${ico("camera")}</a>
    </div>
    ${
      open &&
      (error ||
        (data
          ? html`<${Yesterday} data=${data} days=${daysOf(data.entries, data.energy)}
      cfg=${data.entries.find((r) => r.kind === "config") || {}} onOpen=${() => {
        location.hash = "#/casa/tools/nutrition/ayer";
      }}/>`
          : html`<small>Abriendo resumen…</small>`))
    }
  </section>`;
}

const format = (x) => fmt(x, 2);
export function Forecast({ data, days, day }) {
  const [mode, pick] = useState("live");
  const [count, setCount] = useState(30);
  const source = data.forecasts?.[mode] || [];
  const result = evaluation(source, days, day, count);
  const next = upcoming(source, days, day, data.today);
  const waiting = next?.day === day; // issued yesterday for today, with no weigh-in yet
  return html`<div class="nu-card nu-forecast">
    <div class="nu-line nu-space"><h3>Predicción de peso</h3>
      <div class="nu-switch"><button aria-pressed=${mode === "live"} onClick=${() => pick("live")}>Emitidas</button>
       <button aria-pressed=${mode === "replay"} onClick=${() => pick("replay")}>Simulación</button></div></div>
    ${mode === "replay" && html`<small>Reconstrucción con los registros actuales en orden temporal. Puede incluir correcciones posteriores.</small>`}
    ${
      next
        ? html`<div class="nu-line nu-space"><strong class="nu-big nu-ahead">${format(next.predicted)}<small> kg</small></strong>
      <span>${dateLabel(next.day)}<br/><small>${next.band != null ? "Margen · ±" + format(next.band) + " kg" : "Sin banda aún"}</small></span></div>
      <small>${
        next.trained < 7
          ? "Empezando a conocerte: de momento mandan los valores habituales de otras personas."
          : "Ajustado con " +
            next.trained +
            " pares de días." +
            (mode === "live" && !waiting ? " La estimación se fija a medianoche." : "")
      }</small>
      ${next.since && next.since !== shift(next.day, -1) && html`<small>Sin báscula desde el ${dateLabel(next.since)}, así que el margen es mayor.</small>`}
      ${waiting && html`<small>Es la previsión para hoy. Registra tu peso de hoy para afinar la de mañana.</small>`}`
        : html`<p>Sin previsión para el día siguiente. Hace falta un pesaje en las dos últimas semanas.</p>`
    }
    ${next && html`<details><summary>Qué influyó en la previsión</summary><${Factors} row=${next}/></details>`}
    <${ForecastFit} key=${mode + day} result=${result} count=${count} setCount=${setCount}/>
    ${!result.values.length && html`<small>${mode === "live" ? "Las predicciones emitidas se comparan al llegar cada pesaje. Prueba Simulación para evaluar tu historial." : "Se necesitan al menos dos pesajes."}</small>`}
  </div>`;
}

function DateBreakdown({ days, data, cfg, end, n, visit }) {
  const [picked, select] = useState(end);
  const items = Array.from({ length: n }, (_, i) => {
    const day = shift(end, 1 - n + i);
    return { day, items: overview(data, days, cfg, day) };
  });
  const active = items.find((row) => row.day === picked) || items.at(-1);
  const before = (new Date(items[0].day + "T12:00").getDay() + 6) % 7;
  return html`<div class="nu-stack">
    ${
      n > 1 &&
      html`<div class="nu-days">
      ${["L", "M", "X", "J", "V", "S", "D"].map((day) => html`<small>${day}</small>`)}
      ${items.map(
        ({ day, items }, i) => html`<button aria-pressed=${day === active.day}
        aria-label=${dateLabel(day) + " · " + items.map((x) => x.label + " " + x.status).join(", ")}
        style=${i === 0 ? { gridColumn: before + 1 } : null} onClick=${() => select(day)}>
        ${Number(day.slice(-2))}
        <span>${items.map((x) => html`<i class=${x.tone}></i>`)}</span>
      </button>`,
      )}
    </div>
    <small>${active.items.map((x) => x.label).join(" · ")}. Verde si cumples la meta, naranja si conviene revisarla, azul en curso y gris sin datos o meta.</small>`
    }
    <div class="nu-line nu-space"><strong>${dateLabel(active.day)}</strong>
      <button class="nu-link" onClick=${() => visit(active.day)}>Abrir este día ${ico("chevron")}</button></div>
    ${active.items.map(
      (i) => html`<div class=${"nu-line nu-space nu-status " + i.tone}>
        <span>${i.label} · ${i.value}<br/><small>${i.goal}</small></span><em>${i.status}</em></div>`,
    )}
  </div>`;
}

const periodName = (a, mode) =>
  mode === "month"
    ? new Date(a.start + "T12:00").toLocaleDateString("es-ES", { month: "long", year: "numeric" })
    : dateLabel(a.start) + " – " + dateLabel(a.last) + " · " + a.last.slice(0, 4);

function difference(a, b, field, unit) {
  if (a[field] == null || b[field] == null) return "Sin comparación";
  const v = a[field] - b[field];
  const rounded = Number(v.toFixed(unit === "kg" ? 2 : unit.startsWith("kcal") || unit.startsWith("min") ? 0 : 1));
  return rounded ? (rounded > 0 ? "+" : "") + fmt(rounded, 2) + " " + unit : "Sin cambios";
}

export function CurrentPeriods({ hiddenWeight, days, data, cfg, onOpen }) {
  return html`<div class="nu-current">
    ${["week", "month"].map((mode) => {
      const { current: a, baseline, sample } = comparePeriods(days, data, data.today, mode);
      const target = cfg.minutes && Math.round((cfg.minutes * a.size) / 7);
      const change = difference(sample, baseline, "meanWeight", "kg");
      return html`<button onClick=${() => onOpen(mode)}>
        <span class="nu-line nu-space"><strong>${mode === "week" ? "Esta semana" : "Este mes"}</strong>${ico("chevron")}</span>
        <span>${a.minutes ? fmt(a.minutes) : "—"}${target ? " / " + target : ""} min de deporte</span>
        ${target && html`<span class="nu-track"><i style=${{ width: Math.min(100, (100 * a.minutes) / target) + "%" }}></i></span>`}
        <small>Comidas · ${a.logged}/${a.n} días</small>${!hiddenWeight && html`<small>${a.meanWeight == null ? "Sin pesajes" : "Peso medio · " + change}</small>`}
      </button>`;
    })}
  </div>`;
}

function PeriodView({ hiddenWeight, days, data, cfg, mode, a, baseline, sample, move }) {
  const [picked, choose] = useState("meanWeight");
  const weekly = mode === "week";
  const metrics = [
    ["meanWeight", "Peso medio", "kg", 2, a.weighed + (a.weighed === 1 ? " pesaje" : " pesajes")],
    data.energy
      ? ["kcal", "Ingesta diaria", "kcal", 0, a.closed + " días cerrados"]
      : ["mealsPerDay", "Comidas al día", "comidas", 1, a.logged + " días con comidas"],
    ["pace", "Ritmo deportivo", "min/sem", 0, a.workouts + (a.workouts === 1 ? " sesión" : " sesiones")],
    ["hours", "Ayuno medio", "h", 1, a.fasts.length + (a.fasts.length === 1 ? " ayuno" : " ayunos")],
  ];
  if (hiddenWeight) metrics.shift();
  const field = hiddenWeight && picked === "meanWeight" ? metrics[0][0] : picked;
  const selected = metrics.find((m) => m[0] === field);
  const rows = Array.from({ length: 6 }, (_, i) =>
    calendarStats(days, data.entries, calendarRange(a.start, mode, data.today, i - 5)),
  );
  const values = rows.map((r) => r[field]).filter((v) => v != null);
  const lo = field === "meanWeight" && values.length ? Math.max(0, Math.min(...values) - 0.25) : 0;
  const span = Math.max(0.01, Math.max(...values) - lo);
  const goal = cfg.minutes && Math.round((cfg.minutes * a.size) / 7);
  const partial = a.current;
  const change =
    sample.meanWeight != null && baseline.meanWeight != null && cfg.target
      ? Math.abs(sample.meanWeight - cfg.target) - Math.abs(baseline.meanWeight - cfg.target)
      : null;
  const eligible = history(days, a.end, a.n).filter((d) => (data.energy ? d.closed && d.kcal > 0 : d.meals.length));
  const evaluated = eligible.map((d) => overview(data, days, cfg, d.day)[0]).filter((item) => item.status !== "Sin meta");
  const inRange = evaluated.filter((item) => item.tone === "met").length;
  return html`<div class="nu-stack nu-period">
    <div class="nu-line nu-space">
      <button class="nu-icon" aria-label="Periodo anterior" disabled=${a.start <= "2000-01-01"} onClick=${() => move(shift(a.start, -1))}>${ico("back")}</button>
      <div aria-live="polite"><h3>${periodName(a, mode)}</h3>
      ${
        a.current
          ? html`<small>En curso · día ${a.n} de ${a.size}</small>`
          : html`<button class="nu-link" onClick=${() => move(data.today)}>Volver a ${weekly ? "esta semana" : "este mes"}</button>`
      }</div>
      <button class="nu-icon" aria-label="Periodo siguiente" disabled=${a.current} onClick=${() => move(calendarRange(a.next, mode, data.today).current ? data.today : a.next)}>${ico("chevron")}</button>
    </div>
    <div class="nu-trend-grid">
    ${metrics.map(
      ([k, label, unit, digits, count]) => html`<button aria-pressed=${field === k} onClick=${() => choose(k)}>
      <small>${label}</small><strong>${a[k] == null ? "—" : fmt(a[k], digits) + " " + unit}</strong>
      <span>${difference(sample, baseline, k, unit)}</span><small>${count}</small>
    </button>`,
    )}
    </div>
    <small>${partial ? "Cambios en los primeros " + sample.n + " días de ambos periodos" : "Cambios frente al periodo anterior"} · ${dateLabel(baseline.start)} – ${dateLabel(baseline.end)}.</small>
    <div class="nu-stack nu-inset">
      <strong>${selected[1]} · ${selected[2]}</strong>
      <div class="nu-bars">${rows.map(
        (r) => html`<button disabled=${r.last < "2000-01-01"} aria-pressed=${r.start === a.start}
        aria-label=${periodName(r, mode) + " · " + (r[field] == null ? "Sin datos" : fmt(r[field], selected[3]) + " " + selected[2])}
        onClick=${() => move(r.current ? data.today : r.start)}>
        <b>${fmt(r[field], selected[3])}</b>
        <span>${r[field] != null && html`<i style=${{ height: Math.max(3, (100 * (r[field] - lo)) / span) + "%" }}></i>`}</span>
        <small>${weekly ? r.start.slice(8) + "/" + r.start.slice(5, 7) : new Date(r.start + "T12:00").toLocaleString("es-ES", { month: "short" }).slice(0, 3)}</small>
      </button>`,
      )}</div>
      <small>${weekly ? "Semanas desde el lunes" : "Meses naturales"}. Toca una barra para abrir el resumen. ${partial ? "La última es parcial." : ""} ${field === "meanWeight" && values.length ? "Escala desde " + fmt(lo, 2) + " kg." : ""}</small>
    </div>
    <div class="nu-stack nu-inset">
      <strong>${a.current ? "Cómo vas" : "Balance del periodo"}</strong>
      ${
        goal &&
        a.minutes > 0 &&
        html`<div><div class="nu-line nu-space"><b>${fmt(a.minutes)} / ${goal} min</b><span>${fmt((100 * a.minutes) / goal)} %</span></div>
        <span class="nu-track"><i style=${{ width: Math.min(100, (100 * a.minutes) / goal) + "%" }}></i></span>
        <small>${a.minutes >= goal ? "Objetivo alcanzado" : partial ? (a.minutes >= (goal * a.n) / a.size ? "Al ritmo previsto" : "Por debajo del ritmo previsto") + " · quedan " + fmt(goal - a.minutes) + " min" : "Objetivo sin alcanzar"}${weekly ? "" : " · meta proporcional a los días del mes"}</small></div>`
      }
      ${!a.minutes && html`<p>Sin sesiones registradas. Puede haber descansos o entrenamientos pendientes de sincronización.</p>`}
      ${evaluated.length > 0 && html`<p>${data.energy ? "Ingesta en rango" : "Meta de comidas cumplida"} en ${inRange} de ${evaluated.length} días evaluables.</p>`}
      ${!hiddenWeight && change != null && html`<p>Peso medio · ${Math.abs(change) < 0.01 ? "A la misma distancia del objetivo" : fmt(Math.abs(change), 2) + " kg " + (change < 0 ? "más cerca" : "más lejos") + " del objetivo"}.</p>`}
      <small>Hay comidas en ${a.logged} de ${a.n} días. Los huecos en peso, ayuno o alimentación quedan fuera de las medias. El ritmo de actividad usa los minutos registrados por cada siete días.</small>
    </div>
  </div>`;
}

export function Brief({ hiddenWeight, days, data, entries, cfg, row, energy, visit }) {
  const [mode, set] = useState(row.mode || "day");
  const [anchor, move] = useState(row.end);
  const daily = mode === "day";
  const pair = daily ? null : comparePeriods(days, data, anchor, mode);
  const a = pair?.current || { ...periodStats(days, anchor, 1), end: anchor, n: 1 };
  const { end, n } = a;
  const sample = pair?.sample || a;
  const prev = pair?.baseline || periodStats(days, shift(end, -1), 1);
  const fasts = a.fasts || entries.filter((x) => x.kind === "fast" && x.endDay === end);
  const complete = fasts.filter((r) => cfg.fastHours && r.end - r.start >= cfg.fastHours * 3600000);
  const { mae, values, gain, hits, bands } = evaluation(data.forecasts.live, days, end, n);
  const detail = html`<${DateBreakdown} key=${mode + end} n=${n} days=${days} data=${data} cfg=${cfg} end=${end} visit=${visit}/>`;
  return html`<div class="nu-switch">${["day", "week", "month"].map((k, i) => html`<button aria-pressed=${k === mode} onClick=${() => set(k)}>${["Diario", "Semanal", "Mensual"][i]}</button>`)}</div>
    ${
      daily
        ? detail
        : html`<${PeriodView} hiddenWeight=${hiddenWeight} days=${days} data=${data} cfg=${cfg} mode=${mode} a=${a} baseline=${prev} sample=${sample} move=${move}/>
      <details key=${mode + end}><summary>Ver detalle por días</summary>${detail}</details>`
    }
    <div class="nu-inset nu-stack">
      <strong>${a.meals} comidas · ${a.logged} de ${n} días con registros</strong>
      ${
        energy &&
        html`<p>${a.closed ? "Media de " + fmt(a.kcal) + " kcal en " + a.closed + " diarios cerrados." : "Sin diarios completos."}
        ${sample.closed && prev.closed ? " Cambio medio de " + delta(Math.round(sample.kcal - prev.kcal), " kcal") + " respecto al periodo anterior." : ""}</p>`
      }
      <p>${fasts.length ? "Ayunos finalizados · " + fasts.length + (cfg.fastHours ? ". Objetivo alcanzado en " + complete.length + "." : "") : "Sin ayunos finalizados."}</p>
    </div>
    <div class="nu-inset nu-stack"><strong>${a.workouts} sesiones · ${fmt(a.minutes)} min</strong>
      <p>${sample.minutes && prev.minutes ? delta(sample.minutes - prev.minutes, " min") + " registrados frente al periodo anterior." : "Sin actividad comparable en ambos periodos."}
      </p>
      ${!hiddenWeight && html`<p>${a.weight ? "Último peso · " + fmt(a.weight, 2) + " kg. " : "Sin pesajes. "}
      ${a.change != null ? "Cambio entre pesajes · " + delta(a.change, " kg") + "." : ""}</p>
      ${a.slope != null && html`<p>Tendencia · ${delta(a.slope * 7, " kg/semana")}</p>`}
      <p>${
        values.length === 1
          ? "Peso previsto " + format(values[0].predicted) + " kg · error " + fmt(mae * 1000) + " g."
          : values.length
            ? "Error absoluto medio de " + fmt(mae * 1000) + " g en " + values.length + " predicciones emitidas."
            : "Sin predicciones emitidas que se puedan contrastar."
      }</p>
      ${
        values.length > 1 &&
        html`<small>${Math.abs(gain) < 0.0005 ? "Mismo error medio" : fmt(Math.abs(gain) * 1000) + " g " + (gain > 0 ? "menos" : "más") + " de error medio"} que al repetir el último pesaje.
        ${bands ? " Dentro del margen en " + hits + " de " + bands + " comparaciones." : ""}</small>`
      }`}
    </div>
    <small>Los indicadores diarios de deporte usan los últimos siete días. Se aplican los objetivos actuales.</small>`;
}
