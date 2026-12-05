// What the house spends: the power it draws now, today and this month so far and where they are heading,
// the last month, the days before, who uses the most, and how long the heating ran.
//
// The server reports each device's kWh per day (spending.py); the sums are done here, and kept going
// live between two reports with the power sensors, which change as the devices do.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { Icon } from "../icons.js";
import { num, t } from "../i18n.js";
import { effectiveLang, store, useStore } from "../store.js";
import { PanelBody, PanelSwitch, usePanel } from "../panels.js";
import { Kpi, SectionHead } from "../ui.js";
import { GasSection, gasFigures } from "./gas.js";
import { SplitPanel, splitHint } from "./split.js";

const REPORT_MS = 60_000;
const TICK_MS = 5_000;
const BAR_DAYS = 30;
const PACE_DAYS = 7;

let cached = null; // { at, report }

function useReport() {
  const { link } = useStore();
  const [state, setState] = useState(() => ({ report: cached?.report || null, error: null }));
  const [version, setVersion] = useState(0);
  useEffect(() => {
    if (link !== "open") return undefined;
    let alive = true;
    const load = () =>
      getJson("api/spending").then(
        (report) => {
          cached = { at: Date.now(), report };
          if (alive) setState({ report, error: null });
        },
        (error) => alive && setState((current) => ({ ...current, error: String(error.message || error) })),
      );
    if (version || !cached || Date.now() - cached.at > REPORT_MS - 5000) load();
    const timer = setInterval(load, REPORT_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [link, version]);
  return { ...state, reload: () => setVersion((value) => value + 1) };
}

function useTick(ms) {
  const [, setNow] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), ms);
    return () => clearInterval(timer);
  }, [ms]);
}

/** A power sensor's reading in W, or null. */
function watts(entityId) {
  const state = entityId && store.states[entityId];
  const value = state ? Number(state.s) : NaN;
  if (!Number.isFinite(value)) return null;
  return state.a?.unit_of_measurement === "kW" ? value * 1000 : value;
}

const sum = (values) => values.reduce((total, value) => total + value, 0);
const kwh = (value) => (value == null ? "–" : value < 10 ? num(value, 1) : num(value));
const power = (w) => (w == null ? "–" : w < 1000 ? `${num(w)} W` : `${num(w / 1000, w < 10_000 ? 2 : 1)} kW`);
const hoursText = (h) => (h < 1 ? `${num(h * 60)} min` : `${num(h, h < 10 ? 1 : 0)} h`);
const change = (now, before) => (before > 0.05 ? Math.round(((now - before) / before) * 100) : null);
const dayOf = (iso) => Number(iso.slice(8, 10));
const monthOf = (iso) => iso.slice(0, 7);

/** Everything the page shows, from a report and the power drawn right now. */
export function spendingFigures(report, nowMs, wattsOf) {
  const { days, consumers, price_per_kwh: price } = report;
  const n = days.length;
  const now = new Date(nowMs);
  const sinceReport = Math.max(0, (nowMs / 1000 - report.generated_at) / 3600);

  // Now: what the meters read, and the running appliances at their usual power.
  const drawing = consumers
    .map((item) => ({ ...item, w: item.power_entity ? wattsOf(item.power_entity) : item.running_kw ? item.running_kw * 1000 : null }))
    .filter((item) => item.w != null && item.w >= 1)
    .sort((a, b) => b.w - a.w);
  const liveW = sum(drawing.map((item) => item.w));

  const totals = days.map((_, i) => sum(consumers.map((item) => item.kwh[i] || 0)));
  // Today goes on at the power drawn now since the report was made.
  totals[n - 1] += (liveW / 1000) * sinceReport;
  const today = totals[n - 1];

  const full = totals.slice(Math.max(0, n - 1 - PACE_DAYS), n - 1);
  const pace = full.length ? sum(full) / full.length : today;
  const midnight = new Date(now);
  midnight.setHours(24, 0, 0, 0);
  const hoursLeft = (midnight - now) / 3_600_000;
  const todayForecast = today + (pace / 24) * hoursLeft;

  const thisMonth = monthOf(days[n - 1]);
  const monthIdx = days.map((day, i) => (monthOf(day) === thisMonth ? i : -1)).filter((i) => i >= 0);
  const lastIdx = days.map((day, i) => (monthOf(day) !== thisMonth ? i : -1)).filter((i) => i >= 0);
  const month = sum(monthIdx.map((i) => totals[i]));
  const daysInMonth = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
  const dayOfMonth = now.getDate();
  const monthForecast = month - today + todayForecast + pace * (daysInMonth - dayOfMonth);
  const lastMonth = lastIdx.length ? sum(lastIdx.map((i) => totals[i])) : null;
  // Last month up to the same point: its first days, and the part of the next one that today has had.
  const doneToday = 1 - hoursLeft / 24;
  const lastSoFar = lastIdx.length
    ? sum(lastIdx.filter((i) => dayOf(days[i]) < dayOfMonth).map((i) => totals[i])) +
      doneToday * (totals[lastIdx.find((i) => dayOf(days[i]) === dayOfMonth)] || 0)
    : null;

  const week = n >= PACE_DAYS + 1 ? sum(totals.slice(n - 1 - PACE_DAYS, n - 1)) : null;
  const weekBefore = n >= 2 * PACE_DAYS + 1 ? sum(totals.slice(n - 1 - 2 * PACE_DAYS, n - 1 - PACE_DAYS)) : null;
  let peak = null;
  for (let i = 0; i < n - 1; i += 1) if (!peak || totals[i] > peak.kwh) peak = { day: days[i], kwh: totals[i] };

  const who = consumers
    .map((item) => {
      const used = sum(monthIdx.map((i) => item.kwh[i] || 0));
      return { ...item, month: used, last: lastIdx.length ? sum(lastIdx.map((i) => item.kwh[i] || 0)) : null };
    })
    .filter((item) => item.month > 0.005 || (item.last || 0) > 0.005)
    .sort((a, b) => b.month - a.month || (b.last || 0) - (a.last || 0));

  const heating = (report.heating || []).map((heater) => ({
    ...heater,
    today: heater.hours_on[n - 1] || 0,
    todayFull: heater.hours_full[n - 1] || 0,
    week: sum(heater.hours_on.slice(Math.max(0, n - PACE_DAYS), n)),
    month: sum(monthIdx.map((i) => heater.hours_on[i] || 0)),
    monthFull: sum(monthIdx.map((i) => heater.hours_full[i] || 0)),
    lastMonth: lastIdx.length ? sum(lastIdx.map((i) => heater.hours_on[i] || 0)) : null,
  }));

  return {
    price,
    liveW,
    drawing,
    perHour: (liveW / 1000) * price,
    today,
    todayForecast,
    month,
    monthForecast,
    lastMonth,
    lastSoFar,
    pace,
    week,
    weekBefore,
    peak,
    who,
    heating,
    bars: days.slice(-BAR_DAYS).map((day, j) => ({ day, kwh: totals[n - Math.min(n, BAR_DAYS) + j] })),
    todayForecastBar: todayForecast,
  };
}

function Now({ figures, money }) {
  return html`<section class="spend-now">
    <div class="spend-now-main">
      <span class="spend-now-label"><${Icon} name="bolt" />${t("spend.now")}</span>
      <span class="spend-now-value">${power(figures.liveW)}</span>
      <span class="spend-now-sub">${t("spend.per_hour", { money: money(figures.perHour), day: money(figures.perHour * 24) })}</span>
    </div>
    <div class="spend-now-who">
      ${figures.drawing.length
        ? figures.drawing.map(
            (item) => html`<div class="spend-draw">
              <span class="spend-draw-name">${item.name}</span>
              <span class="spend-draw-bar"><i style=${`width:${Math.max(4, (item.w / figures.liveW) * 100).toFixed(1)}%`}></i></span>
              <b>${item.power_entity ? "" : "≈ "}${power(item.w)}</b>
            </div>`,
          )
        : html`<span class="spend-quiet">${t("spend.quiet")}</span>`}
    </div>
  </section>`;
}

function Days({ figures, money }) {
  const bars = figures.bars;
  const max = Math.max(...bars.map((bar) => bar.kwh), figures.todayForecastBar, 0.01);
  const last = bars.length - 1;
  return html`<section>
    <${SectionHead} title=${t("spend.days")} count=${t("spend.days_avg", { money: money(figures.pace * figures.price), kwh: kwh(figures.pace) })} />
    <div class="card spend-days">
      <div class="spend-bars" role="img" aria-label=${t("spend.days")}>
        ${bars.map((bar, i) => {
          const date = new Date(`${bar.day}T12:00:00`);
          const weekend = date.getDay() === 0 || date.getDay() === 6;
          const label = `${date.toLocaleDateString(effectiveLang(), { weekday: "short", day: "numeric", month: "short" })}: ${kwh(bar.kwh)} kWh · ${money(bar.kwh * figures.price)}`;
          return html`<div class=${`spend-bar${i === last ? " today" : ""}${weekend ? " weekend" : ""}`} title=${label}>
            ${i === last && html`<i class="ahead" style=${`height:${((figures.todayForecastBar / max) * 100).toFixed(1)}%`}></i>`}
            <i style=${`height:${((bar.kwh / max) * 100).toFixed(1)}%`}></i>
            ${(i === last || ((dayOf(bar.day) === 1 || i === 0) && i < last - 2)) && html`<small>${i === last ? t("spend.today_short") : dayOf(bar.day)}</small>`}
          </div>`;
        })}
      </div>
      <div class="spend-days-foot">
        ${figures.peak &&
        html`<span>${t("spend.peak", { day: new Date(`${figures.peak.day}T12:00:00`).toLocaleDateString(effectiveLang(), { weekday: "long", day: "numeric" }), money: money(figures.peak.kwh * figures.price) })}</span>`}
        ${figures.week != null &&
        html`<span>${t("spend.week", { money: money(figures.week * figures.price) })}${figures.weekBefore != null &&
          change(figures.week, figures.weekBefore) != null &&
          html` <b class=${change(figures.week, figures.weekBefore) > 0 ? "up" : "down"}>${t("spend.vs_week", { pct: signed(change(figures.week, figures.weekBefore)) })}</b>`}</span>`}
      </div>
    </div>
  </section>`;
}

const signed = (value) => `${value > 0 ? "+" : value < 0 ? "−" : "±"}${Math.abs(value)}`;

function Who({ figures, money }) {
  if (!figures.who.length) return null;
  const top = Math.max(...figures.who.map((item) => Math.max(item.month, item.last || 0)), 0.01);
  return html`<section>
    <${SectionHead} title=${t("spend.who")} count=${t("spend.who_hint")} />
    <div class="card spend-who">
      ${figures.who.map(
        (item) => html`<div class="spend-row">
          <div class="spend-row-name">
            <span>${item.name}</span>
            <small class=${`method ${item.method}`}>${t(`spend.method.${item.method}`)}</small>
          </div>
          <div class="spend-row-bar">
            <i style=${`width:${((item.month / top) * 100).toFixed(1)}%`}></i>
            ${item.last != null && html`<em style=${`left:${((item.last / top) * 100).toFixed(1)}%`} title=${t("spend.last_month_mark")}></em>`}
          </div>
          <div class="spend-row-value"><b>${money(item.month * figures.price)}</b><small>${kwh(item.month)} kWh</small></div>
        </div>`,
      )}
    </div>
  </section>`;
}

function Heating({ figures }) {
  if (!figures.heating.length) return null;
  return html`<section>
    <${SectionHead} title=${t("spend.heating")} />
    ${figures.heating.map(
      (heater) => html`<div class="kpis spend-heat">
        <${Kpi} label=${t("spend.heat_today")} value=${hoursText(heater.today)} sub=${t("spend.heat_full", { h: hoursText(heater.todayFull) })} />
        <${Kpi} label=${t("spend.heat_week")} value=${hoursText(heater.week)} sub=${t("spend.heat_per_day", { h: hoursText(heater.week / PACE_DAYS) })} />
        <${Kpi}
          label=${t("spend.heat_month")}
          value=${hoursText(heater.month)}
          sub=${heater.lastMonth != null ? t("spend.heat_last", { h: hoursText(heater.lastMonth) }) : t("spend.heat_full", { h: hoursText(heater.monthFull) })}
        />
      </div>`,
    )}
    <p class="spend-note">${t({ tado: "spend.heat_note_tado", measured: "spend.heat_note_measured" }[figures.heating[0].method] || "spend.heat_note")}</p>
  </section>`;
}

// Gasto in two panels: what the house spends in energy, and what the people in it share (split.js).
const PANELS = [
  { id: "", title: "spend.panel", icon: "bolt", tone: "heat" },
  { id: "compartidos", title: "split.panel", icon: "users", tone: "ok" },
];

export function SpendingView() {
  const { report, error, reload } = useReport();
  const { split } = useStore(); // the power sensors re-render this page as they change, and the shared expenses
  useTick(TICK_MS);
  const panel = usePanel(PANELS);
  const currency = report?.currency || "€";
  const money = (value) => (value == null ? "–" : `${num(value, value >= 100 ? 0 : 2)} ${currency}`);
  const f = report?.consumers.length ? spendingFigures(report, Date.now(), watts) : null;
  // What the shared expenses can take from here: last month's electricity and gas, as measured.
  const gas = report ? gasFigures(report, Date.now()) : null;
  const energy = f || gas?.known ? { power: f?.lastMonth != null ? f.lastMonth * f.price : null, gas: gas?.known ? gas.lastMonthCost : null } : null;
  const hints = {
    "": f ? t("spend.panel_hint", { power: power(f.liveW), money: money(f.today * f.price) }) : "",
    compartidos: splitHint(split),
  };
  const panels = PANELS.map((item) => ({ ...item, title: t(item.title), hint: hints[item.id] }));
  return html`
    <${PanelSwitch} route="gasto" panels=${panels} current=${panel.id} label=${t("tab.spending")} />
    <${PanelBody} id=${panel.id} step=${panel.step}>
      ${panel.id === "compartidos"
        ? html`<${SplitPanel} energy=${energy} />`
        : html`<${EnergyPanel} report=${report} error=${error} reload=${reload} f=${f} money=${money} />`}
    <//>
  `;
}

function EnergyPanel({ report, error, reload, f, money }) {
  if (!report) {
    return html`<div class="card empty">${error ? t("spend.error", { error }) : t("spend.loading")}</div>`;
  }
  if (!f) return html`<div class="card empty">${t("spend.none")}</div>`;
  const currency = report.currency || "€";
  const vsLast = f.lastSoFar != null ? change(f.month, f.lastSoFar) : null;
  return html`
    <${Now} figures=${f} money=${money} />
    <div class="kpis spend-kpis">
      <${Kpi} label=${t("spend.today")} value=${money(f.today * f.price)} sub=${t("spend.forecast", { money: money(f.todayForecast * f.price), kwh: kwh(f.today) })} />
      <${Kpi}
        label=${t("spend.month")}
        value=${money(f.month * f.price)}
        sub=${t("spend.forecast_month", { money: money(f.monthForecast * f.price) })}
      />
      ${f.lastMonth != null &&
      html`<${Kpi}
        label=${t("spend.last_month")}
        value=${money(f.lastMonth * f.price)}
        sub=${vsLast != null ? t("spend.vs_last", { pct: signed(vsLast) }) : t("spend.kwh", { kwh: kwh(f.lastMonth) })}
      />`}
    </div>
    <${Days} figures=${f} money=${money} />
    <${Who} figures=${f} money=${money} />
    <${GasSection} report=${report} money=${money} onChange=${reload} />
    <${Heating} figures=${f} />
    <p class="spend-note">${t("spend.note", { price: num(f.price, 3), currency })}</p>
  `;
}
