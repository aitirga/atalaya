// The charts of Gasto: the month adding up day by day with where it is heading, the bills month by
// month, what a kWh has cost bill after bill, and the gas day by day.
//
// No library: bars are boxes, lines are SVG stretched to the box with strokes that do not stretch
// (vector-effect), and the words are HTML over them. Touching or hovering a bar or a day says its
// figures in the line above the chart; without one, it says the latest.

import { html, useState } from "../../vendor/preact-htm.js";
import { num, t } from "../i18n.js";
import { effectiveLang } from "../store.js";

const monthName = (key, style = "short") => new Date(`${key}-15T12:00:00`).toLocaleDateString(effectiveLang(), { month: style });
const monthYear = (key) => new Date(`${key}-15T12:00:00`).toLocaleDateString(effectiveLang(), { month: "long", year: "numeric" });
const dayName = (iso) => new Date(`${iso}T12:00:00`).toLocaleDateString(effectiveLang(), { weekday: "short", day: "numeric", month: "short" });

/** A line through points [x 0..1, y 0..1] (y up), as an SVG path in a 100×100 box. */
const path = (points) => points.map(([x, y], i) => `${i ? "L" : "M"}${(x * 100).toFixed(2)},${((1 - y) * 100).toFixed(2)}`).join(" ");

/** A round top for a scale: 0–137 becomes 0–150, with its three steps. */
function scale(top) {
  if (!(top > 0)) return { max: 1, ticks: [] };
  const raw = top / 3;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 2.5, 5, 10].map((m) => m * power).find((s) => s >= raw);
  return { max: step * 3, ticks: [step, step * 2, step * 3] };
}

function Grid({ ticks, max, format }) {
  return html`<div class="ec-grid" aria-hidden="true">
    ${ticks.map((tick) => html`<span style=${`bottom:${(tick / max) * 100}%`}><em>${format(tick)}</em></span>`)}
  </div>`;
}

/**
 * The month adding up: what has gone (solid), where it is heading (dashed, to the forecast) and last
 * month at the same days (grey). `actual` and `last` are running totals by day of the month.
 */
/** The class of a kind: "power" is taken by the power buttons (app.css). */
export const cls = (kind) => (kind === "power" ? "luz" : kind);

export function MonthRun({ actual, last, forecast, daysInMonth, money, label, tone = "power" }) {
  const [hover, setHover] = useState(null);
  const today = actual.length;
  const top = scale(Math.max(forecast || 0, ...actual, ...(last || []), 0.01));
  const at = (i, value) => [(i + 1) / daysInMonth, value / top.max];
  const done = actual.map((value, i) => at(i, value));
  const ahead = forecast != null && today < daysInMonth ? [at(today - 1, actual[today - 1] || 0), at(daysInMonth - 1, forecast)] : null;
  const before = (last || []).slice(0, daysInMonth).map((value, i) => at(i, value));
  const shown = hover ?? today - 1;
  const readout =
    shown < today
      ? t("ec.run_day", { day: shown + 1, money: money(actual[shown]), last: last?.[shown] != null ? money(last[shown]) : "–" })
      : t("ec.run_end", { money: money(forecast) });
  const pick = (event) => {
    const box = event.currentTarget.getBoundingClientRect();
    const x = ((event.touches?.[0]?.clientX ?? event.clientX) - box.left) / box.width;
    setHover(Math.max(0, Math.min(daysInMonth - 1, Math.round(x * daysInMonth - 0.5))));
  };
  return html`<div class=${`ec ec-run ${cls(tone)}`}>
    <div class="ec-readout">${readout}</div>
    <div class="ec-plot" role="img" aria-label=${label} onPointerMove=${pick} onPointerDown=${pick} onPointerLeave=${() => setHover(null)}>
      <${Grid} ticks=${top.ticks} max=${top.max} format=${(v) => money(v)} />
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        ${before.length > 1 && html`<path class="ec-last" d=${path(before)} />`}
        ${done.length > 0 && html`<path class="ec-fill" d=${`${path(done)} L${done[done.length - 1][0] * 100},100 L${(1 / daysInMonth) * 100},100 Z`} />`}
        ${done.length > 1 && html`<path class="ec-line" d=${path(done)} />`}
        ${ahead && html`<path class="ec-ahead" d=${path(ahead)} />`}
        ${hover != null && html`<path class="ec-cursor" d=${`M${((hover + 1) / daysInMonth) * 100},0 L${((hover + 1) / daysInMonth) * 100},100`} />`}
      </svg>
      ${done.length > 0 && html`<i class="ec-dot" style=${`left:${done[done.length - 1][0] * 100}%;bottom:${done[done.length - 1][1] * 100}%`}></i>`}
      ${ahead && html`<i class="ec-dot ahead" style=${`left:100%;bottom:${ahead[1][1] * 100}%`}></i>`}
    </div>
    <div class="ec-axis"><span>1</span><span>${Math.round(daysInMonth / 2)}</span><span>${daysInMonth}</span></div>
    <div class="ec-legend">
      <span><i class="line"></i>${t("ec.this_month")}</span>
      ${ahead && html`<span><i class="dash"></i>${t("ec.forecast")}</span>`}
      ${before.length > 1 && html`<span><i class="last"></i>${t("ec.last_month")}</span>`}
    </div>
  </div>`;
}

/**
 * Month by month, electricity, gas and water stacked. A month the bills do not cover whole is pale; the month
 * under way, when given, is its forecast in dashes.
 */
export function MonthBars({ months, money, label }) {
  const [picked, setPicked] = useState(null);
  if (!months.length) return null;
  const total = (m) => (m.power || 0) + (m.gas || 0) + (m.water || 0);
  const has = (kind) => months.some((m) => m[kind]);
  const top = scale(Math.max(...months.map(total), 0.01));
  const shown = months[picked ?? months.length - 1];
  const parts = [shown.power != null && t("ec.power_money", { money: money(shown.power) }), shown.gas != null && t("ec.gas_money", { money: money(shown.gas) }), shown.water != null && t("ec.water_money", { money: money(shown.water) })].filter(Boolean);
  return html`<div class="ec ec-months">
    <div class="ec-readout">
      <b>${monthYear(shown.month)}${shown.forecast ? ` · ${t("ec.forecast_short")}` : ""}</b>
      <span>${money(total(shown))}${parts.length ? ` · ${parts.join(" · ")}` : ""}</span>
    </div>
    <div class="ec-plot bars" role="img" aria-label=${label}>
      <${Grid} ticks=${top.ticks} max=${top.max} format=${(v) => money(v)} />
      ${months.map(
        (m, i) => html`<button
          type="button"
          key=${m.month}
          class=${`ec-bar${m.forecast ? " forecast" : ""}${m.partial ? " partial" : ""}${i === (picked ?? months.length - 1) ? " on" : ""}`}
          aria-label=${`${monthYear(m.month)}: ${money(total(m))}`}
          onClick=${() => setPicked(i)}
          onPointerEnter=${(event) => event.pointerType === "mouse" && setPicked(i)}
        >
          <span class="stack" style=${`height:${(total(m) / top.max) * 100}%`}>
            ${m.water ? html`<i class="water" style=${`flex:${m.water}`}></i>` : null}
            ${m.gas ? html`<i class="gas" style=${`flex:${m.gas}`}></i>` : null}
            ${m.power ? html`<i class="luz" style=${`flex:${m.power}`}></i>` : null}
          </span>
          <small>${monthName(m.month, "narrow")}</small>
        </button>`,
      )}
    </div>
    <div class="ec-legend">
      ${has("power") && html`<span><i class="luz"></i>${t("ec.power")}</span>`}
      ${has("gas") && html`<span><i class="gas"></i>${t("ec.gas")}</span>`}
      ${has("water") && html`<span><i class="water"></i>${t("ec.water")}</span>`}
      ${months.some((m) => m.forecast) && html`<span><i class="dash"></i>${t("ec.forecast")}</span>`}
    </div>
  </div>`;
}

/**
 * What a kWh has cost, bill after bill, taxes included: a step for each bill of each kind.
 * series: [{ kind, points: [{ start, end, price }] }].
 */
export function PriceSteps({ series, label }) {
  const all = series.flatMap((s) => s.points);
  if (all.length < 1) return null;
  const from = Math.min(...all.map((p) => Date.parse(p.start)));
  const to = Math.max(...all.map((p) => Date.parse(p.end) + 86_400_000));
  const top = scale(Math.max(...all.map((p) => p.price)) * 1.08);
  const x = (iso, end = false) => (Date.parse(iso) + (end ? 86_400_000 : 0) - from) / Math.max(1, to - from);
  const latest = series.map((s) => ({ kind: s.kind, point: s.points[s.points.length - 1], first: s.points[0] })).filter((s) => s.point);
  const euros = (v) => `${num(v, 3)} €`;
  return html`<div class="ec ec-prices">
    <div class="ec-readout">
      ${latest.map(
        ({ kind, point, first }) => html`<span class=${`ec-price ${cls(kind)}`}>
          <i></i>${t(`ec.${kind}`)} <b>${euros(point.price)}</b>/kWh
          ${first !== point && first.price > 0 && html`<small>${signedPct((point.price / first.price - 1) * 100)}</small>`}
        </span>`,
      )}
    </div>
    <div class="ec-plot" role="img" aria-label=${label}>
      <${Grid} ticks=${top.ticks} max=${top.max} format=${(v) => num(v, 2)} />
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        ${series.map((s) => {
          const steps = s.points.flatMap((p) => [
            [x(p.start), p.price / top.max],
            [x(p.end, true), p.price / top.max],
          ]);
          return steps.length ? html`<path class=${`ec-step ${cls(s.kind)}`} d=${path(steps)} />` : null;
        })}
      </svg>
    </div>
    <div class="ec-axis"><span>${monthYear(new Date(from).toISOString().slice(0, 7))}</span><span>${monthYear(new Date(to - 86_400_000).toISOString().slice(0, 7))}</span></div>
  </div>`;
}

const signedPct = (value) => `${value > 0 ? "+" : value < 0 ? "−" : "±"}${num(Math.abs(value))} %`;

/**
 * Day by day: a bar each, solid when it is measured and pale when it is estimated, today's with where it
 * is heading. days: [{ day, value, measured }]. `line` (optional, same length) is drawn over them.
 */
export function DayBars({ days, forecast, format, line, lineLabel, label, tone = "gas" }) {
  const [picked, setPicked] = useState(null);
  if (!days.length) return null;
  const top = scale(Math.max(...days.map((d) => d.value), forecast || 0, 0.01));
  const lineTop = line ? Math.max(...line, 0.01) : 1;
  const last = days.length - 1;
  const shown = picked ?? last;
  const day = days[shown];
  return html`<div class=${`ec ec-days tone-${tone}`}>
    <div class="ec-readout">
      <b>${shown === last ? t("ec.today") : dayName(day.day)}</b>
      <span>${format(day.value)}${shown === last && forecast != null ? ` · ${t("ec.heading", { value: format(forecast) })}` : ""}${line ? ` · ${lineLabel(line[shown])}` : ""}${day.measured ? "" : ` · ${t("ec.estimated")}`}</span>
    </div>
    <div class="ec-plot bars" role="img" aria-label=${label}>
      <${Grid} ticks=${top.ticks} max=${top.max} format=${format} />
      ${days.map(
        (d, i) => html`<button
          type="button"
          key=${d.day}
          class=${`ec-bar${d.measured ? "" : " partial"}${i === shown ? " on" : ""}`}
          aria-label=${`${dayName(d.day)}: ${format(d.value)}`}
          onClick=${() => setPicked(i)}
          onPointerEnter=${(event) => event.pointerType === "mouse" && setPicked(i)}
        >
          ${i === last && forecast != null && html`<span class="ahead" style=${`height:${(forecast / top.max) * 100}%`}></span>`}
          <span class="stack" style=${`height:${(d.value / top.max) * 100}%`}><i class=${cls(tone)}></i></span>
          ${(i === last || new Date(`${d.day}T12:00:00`).getDate() === 1 || i === 0) && html`<small>${i === last ? t("ec.today_short") : new Date(`${d.day}T12:00:00`).getDate()}</small>`}
        </button>`,
      )}
      ${line &&
      html`<svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true" class="ec-overlay">
        <path class="ec-heat" d=${path(line.map((v, i) => [(i + 0.5) / days.length, (v / lineTop) * 0.92]))} />
      </svg>`}
    </div>
    <div class="ec-legend">
      <span><i class=${cls(tone)}></i>${t("ec.measured")}</span>
      <span><i class=${`${cls(tone)} pale`}></i>${t("ec.estimated")}</span>
      ${line && html`<span><i class="heat-line"></i>${t("ec.heating_hours")}</span>`}
    </div>
  </div>`;
}
