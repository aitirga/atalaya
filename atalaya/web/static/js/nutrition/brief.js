import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { fmt, delta, dateLabel, ico } from "./common.js";
import { Factors, ForecastFit } from "./fit.js";
import { daysOf, shift } from "./model.js";
import { evaluation, overview, periodStats } from "./score.js";

export function Yesterday({ data, days, cfg, onOpen }) {
  const day = shift(data.today, -1);
  const items = overview(data, days, cfg, day);
  return html`<button class="nu-summary" onClick=${() => onOpen(day)}>
    <span><strong>Ayer de un vistazo</strong><small>${dateLabel(day)} · Ver resumen ${ico("chevron")}</small></span>
    ${items.map(
      (i) => html`<span class=${"nu-status " + i.tone}>
      <small>${i.label} · ${i.goal}</small><b>${i.value}</b><em>${ico(i.tone === "met" ? "check" : i.tone === "near" ? "alert" : "info")}${i.status}</em></span>`,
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
  return html`<section class="nu nu-life">
    <div class="nu-life-head">
    <button class="nu-reveal" aria-expanded=${open} onClick=${() => {
      set(null);
      warn("");
      toggle(!open);
    }}>
      ${ico("pulse")} Nutrition <small>${open ? "Ocultar" : "Ver resumen de ayer"}</small>${ico(open ? "eyeoff" : "eye")}</button>
    <a class="nu-btn primary" href="#/foto-comida" aria-label="Foto de comida">${ico("camera")} Foto</a>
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
  const next = source.find((p) => p.day === shift(day, 1));
  return html`<div class="nu-card nu-forecast">
    <div class="nu-line nu-space"><h3>Predicción de peso</h3>
      <div class="nu-switch"><button aria-pressed=${mode === "live"} onClick=${() => pick("live")}>Emitidas</button>
       <button aria-pressed=${mode === "replay"} onClick=${() => pick("replay")}>Simulación</button></div></div>
    ${mode === "replay" && html`<small>Reconstrucción con los registros actuales en orden temporal. Puede incluir correcciones posteriores.</small>`}
    ${
      next
        ? html`<div class="nu-line nu-space"><strong class="nu-big">${format(next.predicted)}<small> kg</small></strong>
      <span>${dateLabel(next.day)}<br/><small>${next.band != null ? "Margen · ±" + format(next.band) + " kg" : "Sin banda aún"}</small></span></div>
      <small>${
        next.trained < 7
          ? "Aprendiendo · se mantiene el último peso hasta 7 pares de días consecutivos."
          : "Ajustado con " +
            next.trained +
            " pares de días." +
            (mode === "live" ? " La estimación se fija a medianoche." : "")
      }</small>`
        : html`<p>Sin previsión para el día siguiente. Registra el peso del día para calcularla.</p>`
    }
    ${next && html`<details><summary>Qué influyó en la previsión</summary><${Factors} row=${next}/></details>`}
    <${ForecastFit} key=${mode + day} result=${result} count=${count} setCount=${setCount}/>
    ${!result.values.length && html`<small>${mode === "live" ? "Las predicciones emitidas se comparan al llegar cada pesaje. Prueba Simulación para evaluar tu historial." : "Se necesitan pesajes en días consecutivos."}</small>`}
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

export function Brief({ days, data, entries, cfg, row, energy, visit }) {
  const [n, set] = useState(1);
  const end = row.end;
  const a = periodStats(days, end, n),
    prev = periodStats(days, shift(end, -n), n);
  const fasts = entries.filter((x) => x.kind === "fast" && x.endDay <= end && x.endDay > shift(end, -n));
  const complete = fasts.filter((r) => cfg.fastHours && r.end - r.start >= cfg.fastHours * 3600000);
  const { mae, values, gain, hits, bands } = evaluation(data.forecasts.live, days, end, n);
  return html`<div class="nu-switch">${[1, 7, 30].map((k, i) => html`<button aria-pressed=${k === n} onClick=${() => set(k)}>${["Diario", "Semanal", "Mensual"][i]}</button>`)}</div>
    ${n > 1 && html`<h3>${dateLabel(shift(end, 1 - n)) + " – " + dateLabel(end)}</h3>`}
    <${DateBreakdown} key=${n} n=${n} days=${days} data=${data} cfg=${cfg} end=${end} visit=${visit}/>
    <div class="nu-inset nu-stack">
      <strong>${a.meals} comidas · ${a.logged} de ${n} días con registros</strong>
      ${
        energy &&
        html`<p>${a.closed ? "Media de " + fmt(a.kcal) + " kcal en " + a.closed + " diarios cerrados." : "Sin diarios completos."}
        ${a.closed && prev.closed ? " Cambio medio de " + delta(Math.round(a.kcal - prev.kcal), " kcal") + " respecto al periodo anterior." : ""}</p>`
      }
      <p>${fasts.length ? "Ayunos finalizados · " + fasts.length + (cfg.fastHours ? ". Objetivo alcanzado en " + complete.length + "." : "") : "Sin ayunos finalizados."}</p>
    </div>
    <div class="nu-inset nu-stack"><strong>${a.workouts} sesiones · ${fmt(a.minutes)} min</strong>
      <p>${a.minutes || prev.minutes ? delta(a.minutes - prev.minutes, " min") + " registrados frente al periodo anterior." : "Sin actividad registrada."}
      ${n > 1 && cfg.minutes ? " Media semanal de " + fmt((7 * a.minutes) / n) + " min frente a " + cfg.minutes + " de objetivo." : ""}</p>
      <p>${a.weight ? "Último peso · " + fmt(a.weight, 2) + " kg. " : "Sin pesajes. "}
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
      }
    </div>
    <small>El resumen termina en la fecha indicada. Se compara con los ${n} días anteriores. Los minutos se evalúan en 7 días móviles para respetar los descansos. Las metas se calculan con los ajustes actuales.</small>`;
}
