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
import { Kpi, SectionHead } from "../ui.js";
import { PanelBody, PanelSwitch, usePanel } from "../panels.js";
import { BillsPanel, useBills } from "./bills.js";
import { MonthRun } from "./energy-charts.js";
import { GasSection, gasFigures, running } from "./gas.js";
import { EstimatesEditor } from "./spending-estimates.js";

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

/**
 * The lights and the small devices (consumers with a group) as one row each, with their members inside:
 * the sum of `keys`, the members largest first by the first key.
 */
function grouped(items, keys) {
  const rows = [];
  const groups = {};
  for (const item of items) {
    if (!item.group) {
      rows.push(item);
      continue;
    }
    let row = groups[item.group];
    if (!row) {
      row = { id: `group:${item.group}`, name: t(`spend.group.${item.group}`), method: item.method, group: item.group, members: [] };
      for (const key of keys) row[key] = 0;
      groups[item.group] = row;
      rows.push(row);
    }
    row.members.push(item);
    for (const key of keys) row[key] = item[key] == null && row[key] == null ? null : (row[key] || 0) + (item[key] || 0);
  }
  for (const row of Object.values(groups)) row.members.sort((a, b) => b[keys[0]] - a[keys[0]]);
  return rows;
}

/** Everything the page shows, from a report and the power drawn right now. */
export function spendingFigures(report, nowMs, wattsOf) {
  const { days, consumers, price_per_kwh: price } = report;
  const n = days.length;
  const now = new Date(nowMs);
  const sinceReport = Math.max(0, (nowMs / 1000 - report.generated_at) / 3600);

  // Now: what the meters read, and the running appliances at their usual power.
  const drawing = consumers
    .map((item) => ({ ...item, w: item.power_entity ? wattsOf(item.power_entity) : item.running_kw ? item.running_kw * 1000 : null }))
    .filter((item) => item.w != null && item.w > 0);
  const liveW = sum(drawing.map((item) => item.w));
  const drawingRows = grouped(drawing, ["w"])
    .filter((item) => item.w >= 1)
    .sort((a, b) => b.w - a.w);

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

  const used = (item) => item.month > 0.005 || (item.last || 0) > 0.005;
  const who = grouped(
    consumers
      .map((item) => {
        const month = sum(monthIdx.map((i) => item.kwh[i] || 0));
        const row = { ...item, month, last: lastIdx.length ? sum(lastIdx.map((i) => item.kwh[i] || 0)) : null };
        // A plug block (spending.py): measured, its devices inside as estimates, and «Otros» the rest.
        if (item.parts)
          row.members = item.parts
            .map((part) => ({
              ...part,
              name: part.name || t("spend.part.others"),
              month: sum(monthIdx.map((i) => part.kwh[i] || 0)),
              last: lastIdx.length ? sum(lastIdx.map((i) => part.kwh[i] || 0)) : null,
            }))
            .sort((a, b) => b.month - a.month || (b.running_w || 0) - (a.running_w || 0));
        return row;
      })
      .filter(used),
    ["month", "last"],
  ).sort((a, b) => b.month - a.month || (b.last || 0) - (a.last || 0));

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
    drawing: drawingRows,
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
    // For the whole house (houseFigures) and the charts.
    days,
    totals,
    monthIdx,
    lastIdx,
    daysInMonth,
    dayOfMonth,
    doneToday,
  };
}

/**
 * The whole house, from the latest electricity bill: what it used a day that Atalaya does not measure
 * (the fridge, the lights, the router...) is the bill's kWh a day less what was measured over the bill's
 * days, and is taken to go on the same; what is measured comes on top, day by day. Priced as the bill:
 * the kWh with its taxes, and the fixed charge of each day.
 */
export function houseFigures(report, f) {
  const terms = report.power_terms;
  if (!f || !terms?.price || !terms.kwh_per_day) return null;
  const n = f.days.length;
  const overlap = f.days.map((day, i) => (i < n - 1 && day >= terms.since && day <= terms.until ? i : -1)).filter((i) => i >= 0);
  const measuredDay = overlap.length >= 5 ? sum(overlap.map((i) => f.totals[i])) / overlap.length : f.pace;
  const base = Math.max(0, terms.kwh_per_day - measuredDay);
  const price = terms.price;
  const fixed = terms.fixed_per_day || 0;
  const elapsed = f.dayOfMonth - 1 + f.doneToday;
  const cost = (kwhUsed, days) => kwhUsed * price + fixed * days;
  const dayCost = (i) => cost(base + f.totals[i], 1);
  const monthKwh = base * elapsed + f.month;
  const lastKwh = f.lastMonth != null ? base * f.lastIdx.length + f.lastMonth : null;
  return {
    base,
    price,
    fixed,
    measuredShare: terms.kwh_per_day > 0 ? Math.min(1, measuredDay / terms.kwh_per_day) : null,
    billPerDay: terms.kwh_per_day,
    today: cost(base * f.doneToday + f.today, f.doneToday),
    todayForecast: cost(base + f.todayForecast, 1),
    month: cost(monthKwh, elapsed),
    monthKwh,
    monthForecast: cost(base * f.daysInMonth + f.monthForecast, f.daysInMonth),
    lastMonth: lastKwh != null ? cost(lastKwh, f.lastIdx.length) : null,
    lastSoFar: f.lastSoFar != null ? cost(base * elapsed + f.lastSoFar, elapsed) : null,
    run: running(f.monthIdx.map((i) => (i === n - 1 ? cost(base * f.doneToday + f.totals[i], f.doneToday) : dayCost(i)))),
    lastRun: running(f.lastIdx.map(dayCost)),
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

function whoSub(item) {
  const method = t(`spend.method.${item.method}`);
  if (item.kind === "block") return t("spend.block.sub", { n: item.members.length - 1 });
  if (item.members) return t("spend.group.count", { n: item.members.length, method });
  if (item.running_w != null) return t("spend.part.now", { method, w: power(item.running_w) });
  return method;
}

function WhoRow({ item, top, figures, money, open, onToggle, member }) {
  const name = html`<span>${item.name}</span>
    <small class=${`method ${item.kind === "block" ? "measured" : item.method}`}>${whoSub(item)}</small>`;
  return html`<div class=${`spend-row${member ? " member" : ""}${item.members ? " group" : ""}`}>
    ${item.members
      ? html`<button type="button" class="spend-row-name" aria-expanded=${open} onClick=${onToggle}>
          ${name}<${Icon} name="chevron" />
        </button>`
      : html`<div class="spend-row-name">${name}</div>`}
    <div class="spend-row-bar">
      <i style=${`width:${((item.month / top) * 100).toFixed(1)}%`}></i>
      ${item.last != null && html`<em style=${`left:${((item.last / top) * 100).toFixed(1)}%`} title=${t("spend.last_month_mark")}></em>`}
    </div>
    <div class="spend-row-value"><b>${money(item.month * figures.price)}</b><small>${kwh(item.month)} kWh</small></div>
  </div>`;
}

const basalMin = 1.4; // plug_blocks.BASAL_MIN_W: a line below it (~1 kWh a month) is not counted

function Who({ figures, money, onSaved }) {
  const [open, setOpen] = useState({});
  if (!figures.who.length) return null;
  const top = Math.max(...figures.who.map((item) => Math.max(item.month, item.last || 0)), 0.01);
  return html`<section>
    <${SectionHead} title=${t("spend.who")} count=${t("spend.who_hint")} />
    <div class="card spend-who">
      ${figures.who.map(
        (item) => html`<${WhoRow}
            item=${item}
            top=${top}
            figures=${figures}
            money=${money}
            open=${!!open[item.id]}
            onToggle=${() => setOpen({ ...open, [item.id]: !open[item.id] })}
          />
          ${item.members &&
          open[item.id] &&
          item.members.map((member) => html`<${WhoRow} item=${member} top=${top} figures=${figures} money=${money} member />`)}`,
      )}
    </div>
    ${figures.who.some((item) => item.method === "approx") && html`<p class="spend-note">${t("spend.approx_note")}</p>`}
    ${figures.who
      .filter((item) => item.kind === "block")
      .map((item) => html`<p class="spend-note">${t("spend.block_note", { name: item.name, w: power(item.base_w || 0) })}</p>`)}
    ${figures.who.some((item) => item.group === "basal") && html`<p class="spend-note">${t("spend.basal_note", { min: num(basalMin, 1) })}</p>`}
    <${EstimatesEditor} onSaved=${onSaved} />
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

/**
 * Last month's electricity and gas, for the shared expenses to offer as bills (split.js): the bills'
 * own figures when they cover the whole month, else the whole house from the latest bill, else what
 * is measured here.
 */
export function useEnergyBills() {
  const { report } = useReport();
  const { data } = useBills();
  if (!report) return null;
  const f = report.consumers.length ? spendingFigures(report, Date.now(), watts) : null;
  const house = houseFigures(report, f);
  const gas = gasFigures(report, Date.now());
  const now = new Date();
  const last = new Date(now.getFullYear(), now.getMonth() - 1, 15);
  const key = `${last.getFullYear()}-${String(last.getMonth() + 1).padStart(2, "0")}`;
  const billed = (data?.months || []).find((month) => month.month === key);
  const power = billed?.power?.whole ? billed.power.cost : house?.lastMonth ?? (f?.lastMonth != null ? f.lastMonth * f.price : null);
  const gasCost = billed?.gas?.whole ? billed.gas.cost : gas?.known ? gas.lastMonthCost : null;
  if (power == null && gasCost == null) return null;
  return { power, gas: gasCost };
}

const PANELS = [
  { id: "", title: "spend.panel_power", icon: "bolt", tone: "heat" },
  { id: "gas", title: "spend.panel_gas", icon: "flame", tone: "accent" },
  { id: "facturas", title: "spend.panel_bills", icon: "receipt", tone: "ok" },
];

export function SpendingView() {
  const { report, error, reload } = useReport();
  useStore(); // the power sensors re-render this page as they change
  useBills(); // loaded here too, so the switch can say what this month's bills will come to
  useTick(TICK_MS);
  const panel = usePanel(PANELS);
  const currency = report?.currency || "€";
  const money = (value) => (value == null ? "–" : `${num(value, value >= 100 ? 0 : 2)} ${currency}`);
  const f = report?.consumers.length ? spendingFigures(report, Date.now(), watts) : null;
  const house = report ? houseFigures(report, f) : null;
  const gas = report ? gasFigures(report, Date.now()) : null;
  const forecast = {
    power: house ? house.monthForecast : f ? f.monthForecast * f.price : null,
    gas: gas?.known ? gas.monthForecastCost : null,
  };
  const hints = {
    "": house ? t("spend.hint_month", { money: money(house.month) }) : f ? t("spend.hint_month", { money: money(f.month * f.price) }) : "",
    gas: gas?.known ? t("spend.hint_month", { money: money(gas.monthCost) }) : t("spend.hint_gas_none"),
    facturas: forecast.power != null || forecast.gas != null ? t("spend.hint_forecast", { money: money((forecast.power || 0) + (forecast.gas || 0)) }) : "",
  };
  const panels = PANELS.map((item) => ({ ...item, title: t(item.title), hint: hints[item.id] }));
  const body =
    panel.id === "facturas"
      ? html`<${BillsPanel} forecast=${forecast} money=${money} />`
      : !report
        ? html`<div class="card empty">${error ? t("spend.error", { error }) : t("spend.loading")}</div>`
        : panel.id === "gas"
          ? html`<${GasSection} report=${report} money=${money} onChange=${reload} />${f && html`<${Heating} figures=${f} />`}`
          : html`<${PowerPanel} report=${report} f=${f} house=${house} money=${money} onSaved=${reload} />`;
  return html`
    <${PanelSwitch} route="gasto" panels=${panels} current=${panel.id} label=${t("tab.spending")} />
    <${PanelBody} id=${panel.id} step=${panel.step}>${body}<//>
  `;
}

/** How much of the house Atalaya measures, against the bill. */
function Coverage({ house, money }) {
  const share = house.measuredShare;
  return html`<div class="card spend-house">
    <div class="spend-house-text">
      <b>${t("spend.house_title", { kwh: kwh(house.billPerDay) })}</b>
      <small>${t("spend.house_sub", { pct: num((share || 0) * 100), base: kwh(house.base), money: money(house.base * house.price) })}</small>
    </div>
    <div class="spend-house-bar" role="img" aria-label=${t("spend.house_title", { kwh: kwh(house.billPerDay) })}>
      <i class="measured" style=${`width:${((share || 0) * 100).toFixed(1)}%`}></i><i class="rest"></i>
    </div>
    <div class="spend-house-legend"><span><i class="measured"></i>${t("spend.house_measured")}</span><span><i class="rest"></i>${t("spend.house_rest")}</span></div>
  </div>`;
}

function PowerPanel({ report, f, house, money, onSaved }) {
  if (!f) return html`<div class="card empty">${t("spend.none")}</div>`;
  const currency = report.currency || "€";
  const vsLast = house ? (house.lastSoFar != null ? change(house.month, house.lastSoFar) : null) : f.lastSoFar != null ? change(f.month, f.lastSoFar) : null;
  const k = house
    ? {
        today: house.today,
        todaySub: t("spend.forecast", { money: money(house.todayForecast), kwh: kwh(house.base * f.doneToday + f.today) }),
        month: house.month,
        monthSub: t("spend.forecast_bill", { money: money(house.monthForecast) }),
        last: house.lastMonth,
      }
    : {
        today: f.today * f.price,
        todaySub: t("spend.forecast", { money: money(f.todayForecast * f.price), kwh: kwh(f.today) }),
        month: f.month * f.price,
        monthSub: t("spend.forecast_month", { money: money(f.monthForecast * f.price) }),
        last: f.lastMonth != null ? f.lastMonth * f.price : null,
      };
  const run = house ? house.run : running(f.monthIdx.map((i) => f.totals[i] * f.price));
  const lastRun = house ? house.lastRun : running(f.lastIdx.map((i) => f.totals[i] * f.price));
  return html`
    <${Now} figures=${f} money=${money} />
    <div class="kpis spend-kpis">
      <${Kpi} label=${t(house ? "spend.today_house" : "spend.today")} value=${money(k.today)} sub=${k.todaySub} />
      <${Kpi} label=${t(house ? "spend.month_house" : "spend.month")} value=${money(k.month)} sub=${k.monthSub} />
      ${k.last != null &&
      html`<${Kpi}
        label=${t("spend.last_month")}
        value=${money(k.last)}
        sub=${vsLast != null ? t("spend.vs_last", { pct: signed(vsLast) }) : t("spend.kwh", { kwh: kwh(f.lastMonth) })}
      />`}
    </div>
    ${house && house.base >= 0.3 && html`<${Coverage} house=${house} money=${money} />`}
    <div class="ec-pair">
      <section>
        <${SectionHead} title=${t(house ? "spend.chart_month_house" : "spend.chart_month")} count=${t("spend.chart_month_hint", { money: money(house ? house.monthForecast : f.monthForecast * f.price) })} />
        <div class="card ec-card">
          <${MonthRun}
            actual=${run}
            last=${lastRun}
            forecast=${house ? house.monthForecast : f.monthForecast * f.price}
            daysInMonth=${f.daysInMonth}
            money=${money}
            label=${t("spend.chart_month")}
          />
        </div>
      </section>
      <${Days} figures=${f} money=${money} />
    </div>
    <${Who} figures=${f} money=${money} onSaved=${onSaved} />
    <p class="spend-note">
      ${house
        ? t("spend.note_bill", { price: num(house.price, 3), fixed: num(house.fixed, 2), currency })
        : t("spend.note", { price: num(f.price, 3), currency })}
    </p>
  `;
}
