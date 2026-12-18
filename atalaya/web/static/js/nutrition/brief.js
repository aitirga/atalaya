import { html, useState, useEffect } from "../../vendor/preact-htm.js";
import { fmt, delta, dateLabel, ico } from "./common.js";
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
        location.hash = "#/casa/tools/nutrition";
      }}/>`
          : html`<small>Abriendo resumen…</small>`))
    }
  </section>`;
}

const format = (x) => fmt(x, 2);
export function Forecast({ data, days, day }) {
  const [mode, pick] = useState("live");
  const source = data.forecasts?.[mode] || [];
  const result = evaluation(source, days, day, 30);
  const { mae, base, values, bias, change } = result;
  const next = source.find((p) => p.day === shift(day, 1));
  const latest = values.at(-1);
  const limits = values.flatMap((p) => [p.predicted, p.actual]);
  const low = Math.min(...limits),
    high = Math.max(...limits);
  const cx = (i) => 8 + (484 * i) / Math.max(values.length - 1, 1);
  const cy = (v) => 96 - (82 * (v - low)) / Math.max(high - low, 0.1);
  return html`<div class="nu-card nu-forecast">
    <div class="nu-line nu-space"><h3>Predicción de peso</h3>
      <div class="nu-switch"><button aria-pressed=${mode === "live"} onClick=${() => pick("live")}>Emitidas</button>
       <button aria-pressed=${mode === "replay"} onClick=${() => pick("replay")}>Simulación</button></div></div>
    ${mode === "replay" && html`<small>Reconstrucción con los registros actuales en orden temporal. Puede incluir correcciones posteriores.</small>`}
    ${
      next
        ? html`<div class="nu-line nu-space"><strong class="nu-big">${format(next.predicted)}<small> kg</small></strong>
      <span>${dateLabel(next.day)}<br/><small>${next.band != null ? "P80 del error · " + format(next.band) + " kg" : "Sin banda aún"}</small></span></div>
      <small>${
        next.trained < 7
          ? "Aprendiendo · se mantiene el último peso hasta 7 pares de días consecutivos."
          : "Ajustado con " + next.trained + " pares de días. La estimación se fija a medianoche."
      }</small>`
        : html`<p>Sin previsión para el día siguiente. Registra el peso del día para calcularla.</p>`
    }
    ${
      values.length
        ? html`<div class="nu-data"><div><small>Error medio absoluto</small><b>${format(mae)} kg</b></div>
       <div><small>Repetir último peso</small><b>${format(base)} kg</b></div>
       <div><small>Sesgo</small><b>${format(bias)} kg</b></div></div>
      <small>${values.length} contrastes en 30 días. ${
        change != null
          ? "El error " +
            (change < 0 ? "bajó" : "subió") +
            " " +
            format(Math.abs(change)) +
            " kg entre las dos mitades de la muestra."
          : ""
      }</small>
      ${
        values.length > 1 &&
        html`<svg viewBox="0 0 500 112" aria-label="Peso registrado y previsto por observación">
        ${["actual", "predicted"].map(
          (k, j) => html`<polyline points=${values.map((p, i) => cx(i) + "," + cy(p[k])).join(" ")}
          fill="none" stroke=${j ? "#9871ef" : "#18a380"} stroke-width="3.5" stroke-dasharray=${j ? "6 4" : null} stroke-linejoin="round"/>`,
        )}</svg>`
      }
      <small>${dateLabel(latest.day)} · Real ${format(latest.actual)} kg (verde) · Previsión ${format(latest.predicted)} kg (violeta)</small>
      <details><summary>Errores por día</summary>
      ${[...values].reverse().map(
        (
          v,
        ) => html`<details><summary>${dateLabel(v.day)} · ${format(v.predicted)} frente a ${format(v.actual)} kg · ${format(v.error)} kg</summary>
        <${Factors} row=${v}/></details>`,
      )}</details>`
        : html`<small>${mode === "live" ? "Las predicciones emitidas se comparan al llegar cada pesaje. Prueba Simulación para evaluar tu historial." : "Se necesitan pesajes en días consecutivos."}</small>`
    }
    ${next && html`<details><summary>Qué influyó en la previsión</summary><${Factors} row=${next}/></details>`}
  </div>`;
}

function Factors({ row }) {
  return html`<small>Desde ${format(row.baseline)} kg${row.issued ? " · Emitida " + new Date(row.issued).toLocaleString("es-ES") : ""}</small>
    ${Object.entries(row.factors).map(([k, v]) => html`<div class="nu-line nu-space"><span>${k}</span><b>${delta(Math.round(v * 1000), " g")}</b></div>`)}
    <small>Contribuciones estadísticas, sin atribución causal. El margen resume el percentil 80 de los últimos errores simulados. Las variaciones de agua también mueven la báscula.</small>`;
}

export function Brief({ days, data, entries, cfg, row, energy }) {
  const [n, set] = useState(1);
  const end = row.end;
  const a = periodStats(days, end, n),
    prev = periodStats(days, shift(end, -n), n);
  const fasts = entries.filter((x) => x.kind === "fast" && x.endDay <= end && x.endDay > shift(end, -n));
  const complete = fasts.filter((r) => cfg.fastHours && r.end - r.start >= cfg.fastHours * 3600000);
  const { mae, values } = evaluation(data.forecasts.live, days, end, n);
  const status = overview(data, days, cfg, end);
  return html`<div class="nu-switch">${[1, 7, 30].map((k, i) => html`<button aria-pressed=${k === n} onClick=${() => set(k)}>${["Diario", "Semanal", "Mensual"][i]}</button>`)}</div>
    <h3>${n > 1 ? dateLabel(shift(end, 1 - n)) + " – " : ""}${dateLabel(end)}</h3>
    ${
      n === 1 &&
      status.map(
        (i) => html`<div class=${"nu-line nu-space nu-status " + i.tone}>
      <span>${i.label} · ${i.value}<br/><small>${i.goal}</small></span><em>${i.status}</em></div>`,
      )
    }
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
      <p>${values.length ? "Error absoluto medio de " + format(mae) + " kg en " + values.length + " predicciones emitidas." : "Sin predicciones emitidas que se puedan contrastar."}</p>
    </div>
    <small>El resumen termina en la fecha indicada. Se compara con los ${n} días anteriores. Los minutos se evalúan en 7 días móviles para respetar los descansos. Las metas se calculan con los ajustes actuales.</small>`;
}
