// The bills of electricity and gas (bills.py): add them from their PDF or a photo (the AI reads the
// figures, the owner checks them) or by hand, see them month by month and what a kWh has cost, and
// what this month's bills will come to. The latest bill of each kind sets the prices Atalaya uses.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { Icon } from "../icons.js";
import { num, t } from "../i18n.js";
import { effectiveLang, toast, useStore } from "../store.js";
import { Sheet } from "../sheet.js";
import { SectionHead } from "../ui.js";
import { MonthBars, PriceSteps, cls } from "./energy-charts.js";
import { shrink } from "./gas.js";

const state = { data: null, error: null, loading: false };
const listeners = new Set();
const changed = () => listeners.forEach((listener) => listener({}));

export async function loadBills() {
  if (state.loading) return;
  state.loading = true;
  try {
    state.data = await getJson("api/bills");
    state.error = null;
  } catch (error) {
    state.error = error.message;
  } finally {
    state.loading = false;
    changed();
  }
}

export function useBills() {
  const [, render] = useState(null);
  useEffect(() => {
    listeners.add(render);
    if (!state.data && !state.loading) loadBills();
    return () => listeners.delete(render);
  }, []);
  return state;
}

async function send(path, method, body) {
  const response = await fetch(new URL(path, document.baseURI), {
    method,
    headers: body instanceof Blob ? { "Content-Type": body.type || "application/octet-stream" } : { "Content-Type": "application/json" },
    body: body instanceof Blob ? body : body != null ? JSON.stringify(body) : undefined,
  });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok || answer.ok === false) {
    if (response.status === 403) throw new Error(t("bill.owner_only"));
    throw new Error(answer.error || response.statusText);
  }
  return answer;
}

const KIND_ICON = { power: "bolt", gas: "flame" };
const day = (iso, options) => new Date(`${iso}T12:00:00`).toLocaleDateString(effectiveLang(), options);
export function period(bill) {
  const sameYear = bill.start.slice(0, 4) === bill.end.slice(0, 4);
  return `${day(bill.start, sameYear ? { day: "numeric", month: "short" } : { day: "numeric", month: "short", year: "numeric" })} – ${day(bill.end, { day: "numeric", month: "short", year: "numeric" })}`;
}

// -- the month by month, and the forecast of this one ------------------------------------------

/** The bills' months (the last `count`), with this month's forecast when the bills do not cover it yet. */
export function monthSeries(data, forecast, count = 12) {
  const now = new Date();
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const months = (data?.months || [])
    .filter((m) => m.month <= thisMonth)
    .map((m) => ({
      month: m.month,
      power: m.power?.cost ?? null,
      gas: m.gas?.cost ?? null,
      partial: !(m.power?.whole ?? true) || !(m.gas?.whole ?? true),
    }));
  const covered = months.find((m) => m.month === thisMonth);
  if (forecast && (forecast.power != null || forecast.gas != null) && (!covered || covered.partial)) {
    const kept = months.filter((m) => m.month !== thisMonth);
    kept.push({ month: thisMonth, power: forecast.power, gas: forecast.gas, forecast: true });
    return kept.slice(-count);
  }
  return months.slice(-count);
}

/** The same month a year before, from the bills, for the forecast to be compared with. */
function yearBefore(data) {
  const now = new Date();
  const key = `${now.getFullYear() - 1}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const month = (data?.months || []).find((m) => m.month === key);
  if (!month) return null;
  return (month.power?.cost || 0) + (month.gas?.cost || 0);
}

function lastTwelve(data) {
  const now = new Date();
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const months = (data?.months || []).filter((m) => m.month < thisMonth).slice(-12);
  if (!months.length) return null;
  const power = months.reduce((s, m) => s + (m.power?.cost || 0), 0);
  const gas = months.reduce((s, m) => s + (m.gas?.cost || 0), 0);
  return { power, gas, total: power + gas, count: months.length };
}

// -- the panel ------------------------------------------------------------------------------------

/** Facturas: this month's forecast, the months, the prices and the bills. `forecast`: {power, gas} in money. */
const SHOWN = 6;

export function BillsPanel({ forecast, money }) {
  const { data, error } = useBills();
  const store = useStore();
  const [all, setAll] = useState(false);
  const [sheet, setSheet] = useState(null); // {} to add, { bill } to change
  const canRead = !!store.assistant?.enabled;
  if (!data) return html`<div class="card empty">${error ? t("bill.error", { error }) : t("spend.loading")}</div>`;
  const bills = data.bills || [];
  const months = monthSeries(data, forecast);
  const before = yearBefore(data);
  const year = lastTwelve(data);
  const total = forecast ? (forecast.power || 0) + (forecast.gas || 0) : null;
  const series = ["power", "gas"].map((kind) => ({
    kind,
    points: bills
      .filter((b) => b.kind === kind && b.price)
      .map((b) => ({ start: b.start, end: b.end, price: b.price }))
      .reverse(),
  }));
  const terms = data.terms || {};
  return html`
    <section class="bills-hero">
      <div class="bills-hero-main">
        <span class="bills-hero-label"><${Icon} name="receipt" />${t("bill.forecast_title")}</span>
        <span class="bills-hero-value">${total != null ? money(total) : "–"}</span>
        <span class="bills-hero-sub">
          ${forecast?.power != null && html`<span><${Icon} name="bolt" />${money(forecast.power)}</span>`}
          ${forecast?.gas != null && html`<span><${Icon} name="flame" />${money(forecast.gas)}</span>`}
          ${before != null && total != null && html`<span class="muted">${t("bill.year_before", { money: money(before) })}</span>`}
        </span>
      </div>
      <button type="button" class="btn bills-add" onClick=${() => setSheet({})}><${Icon} name="plus" /><span>${t("bill.add")}</span></button>
    </section>

    ${bills.length === 0
      ? html`<div class="card bills-empty">
          <span class="bills-empty-icon"><${Icon} name="receipt" /></span>
          <b>${t("bill.empty_title")}</b>
          <p>${t("bill.empty")}</p>
          <button type="button" class="btn primary" onClick=${() => setSheet({})}><${Icon} name="plus" /><span>${t("bill.add_first")}</span></button>
        </div>`
      : html`
          <section>
            <${SectionHead} title=${t("bill.months")} count=${year ? t("bill.year_total", { money: money(year.total), avg: money(year.total / year.count) }) : null} />
            <div class="card ec-card"><${MonthBars} months=${months} money=${money} label=${t("bill.months")} /></div>
          </section>
          ${series.some((s) => s.points.length) &&
          html`<section>
            <${SectionHead} title=${t("bill.prices")} count=${t("bill.prices_hint")} />
            <div class="card ec-card"><${PriceSteps} series=${series} label=${t("bill.prices")} /></div>
          </section>`}
          <section>
            <${SectionHead} title=${t("bill.list")} count=${bills.length} />
            <div class="card rows bills-list">
              ${(all ? bills : bills.slice(0, SHOWN)).map(
                (bill) => html`<button type="button" class="row bill-row" key=${bill.id} onClick=${() => setSheet({ bill })}>
                  <span class=${`row-icon ${cls(bill.kind)}`}><${Icon} name=${KIND_ICON[bill.kind]} /></span>
                  <span class="row-text">
                    <b>${period(bill)}</b>
                    <small>${[
                      bill.supplier,
                      bill.kind === "gas" && bill.m3 != null ? `${num(bill.m3, 0)} m³` : `${num(bill.kwh, 0)} kWh`,
                      bill.price != null ? t("bill.per_kwh", { price: num(bill.price, 3) }) : null,
                    ]
                      .filter(Boolean)
                      .join(" · ")}</small>
                  </span>
                  <span class="row-end bill-total"><b>${money(bill.total)}</b><small>${t("bill.per_day", { money: money(bill.cost_per_day) })}</small></span>
                </button>`,
              )}
              ${bills.length > SHOWN &&
              html`<button type="button" class="row bills-more" onClick=${() => setAll(!all)}>
                ${all ? t("bill.fewer") : t("bill.all", { n: bills.length })}
              </button>`}
            </div>
            <p class="spend-note">
              ${[
                terms.power && t("bill.uses_power", { price: num(terms.power.price, 3), fixed: num(terms.power.fixed_per_day, 2) }),
                terms.gas && t("bill.uses_gas", { price: num(terms.gas.price, 3), fixed: num(terms.gas.fixed_per_day, 2) }),
              ]
                .filter(Boolean)
                .join(" ")}
            </p>
          </section>
        `}
    ${sheet && html`<${BillSheet} bill=${sheet.bill} canRead=${canRead} onClose=${() => setSheet(null)} />`}
  `;
}

// -- adding or changing one ------------------------------------------------------------------------

const FIELDS = {
  power: ["total", "kwh", "energy_cost", "fixed_cost", "taxes", "other_cost", "power_kw"],
  gas: ["total", "m3", "kwh", "factor", "energy_cost", "fixed_cost", "taxes", "other_cost", "reading_start", "reading_end"],
};
const MAIN = new Set(["total", "kwh", "m3"]);
const blank = () => ({ kind: "power", start: "", end: "", supplier: "", source: "manual" });
const text = (value) => (value == null || value === "" ? "" : String(value).replace(".", ","));
const parse = (value) => {
  const clean = String(value ?? "").trim().replace(/\s/g, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", ".");
  return clean === "" ? null : Number(clean);
};

/** What a draft would teach: price per kWh with taxes, fixed per day, kWh per day (as bills.py derives it). */
function preview(draft) {
  const n = (key) => parse(draft[key]);
  if (!draft.start || !draft.end) return null;
  const days = Math.round((Date.parse(draft.end) - Date.parse(draft.start)) / 86_400_000) + 1;
  let kwh = n("kwh");
  if (draft.kind === "gas" && !kwh && n("m3")) kwh = n("m3") * (n("factor") || 11.7);
  const total = n("total");
  if (!(days > 0) || !kwh || total == null) return null;
  const energy = n("energy_cost");
  const parts = [energy, n("fixed_cost"), n("other_cost")].filter((v) => v != null).reduce((s, v) => s + v, 0);
  const tax = energy != null && parts > 0 && total / parts >= 0.95 && total / parts <= 1.6 ? total / parts : 1;
  const price = energy != null ? (energy / kwh) * tax : total / kwh;
  const fixed = energy != null ? Math.max(0, (total - price * kwh) / days) : 0;
  return { days, price, fixed, perDay: kwh / days };
}

function BillSheet({ bill, canRead, onClose }) {
  const [draft, setDraft] = useState(() => (bill ? Object.fromEntries(Object.entries(bill).map(([k, v]) => [k, typeof v === "number" ? text(v) : v])) : blank()));
  const [reading, setReading] = useState(false);
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);
  const [more, setMore] = useState(!!bill);
  const set = (key, value) => setDraft((current) => ({ ...current, [key]: value }));

  const onFile = async (event) => {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    setReading(true);
    setMessage({ tone: "ai", text: t("bill.reading") });
    try {
      const body = file.type === "application/pdf" ? file : await shrink(file);
      const { draft: read } = await send("api/bills/read", "POST", body);
      if (!read.kind) {
        setMessage({ tone: "warn", text: t("bill.read_none", { note: read.note || "" }) });
        return;
      }
      setDraft((current) => ({
        ...current,
        ...Object.fromEntries(Object.entries(read).filter(([key, value]) => value != null && value !== "" && !["sure", "note"].includes(key)).map(([k, v]) => [k, typeof v === "number" ? text(v) : v])),
      }));
      setMore(true);
      setMessage({ tone: read.sure ? "ai" : "warn", text: read.sure ? t("bill.read_ok") : t("bill.read_unsure", { note: read.note }) });
    } catch (error) {
      setMessage({ tone: "warn", text: t("bill.error", { error: error.message }) });
    } finally {
      setReading(false);
    }
  };

  const save = async (event) => {
    event.preventDefault();
    const body = { kind: draft.kind, start: draft.start, end: draft.end, supplier: draft.supplier, source: draft.source };
    for (const key of new Set([...FIELDS.power, ...FIELDS.gas])) body[key] = FIELDS[draft.kind].includes(key) ? parse(draft[key]) : null;
    setBusy(true);
    try {
      await send(bill ? `api/bills/${encodeURIComponent(bill.id)}` : "api/bills", bill ? "PUT" : "POST", body);
      toast(t(bill ? "bill.changed" : "bill.added"));
      await loadBills();
      onClose();
    } catch (error) {
      setMessage({ tone: "warn", text: t("bill.error", { error: error.message }) });
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    setBusy(true);
    try {
      await send(`api/bills/${encodeURIComponent(bill.id)}`, "DELETE");
      toast(t("bill.removed"));
      await loadBills();
      onClose();
    } catch (error) {
      setMessage({ tone: "warn", text: t("bill.error", { error: error.message }) });
      setBusy(false);
    }
  };

  const field = (key) => html`<label class=${`gas-field${MAIN.has(key) ? " main" : ""}`} key=${key}>
    <span>${t(`bill.f.${key}`)}</span>
    <input type="text" inputmode="decimal" autocomplete="off" value=${draft[key] ?? ""} placeholder=${t(`bill.p.${key}`)} onInput=${(event) => set(key, event.currentTarget.value)} />
  </label>`;
  const shown = FIELDS[draft.kind];
  const told = preview(draft);
  return html`<${Sheet}
    label=${t(bill ? "bill.sheet_edit" : "bill.sheet")}
    title=${t(bill ? "bill.sheet_edit" : "bill.sheet")}
    subtitle=${bill ? period(bill) : t("bill.sheet_sub")}
    onClose=${onClose}
    className="bill-sheet"
  >
    <form class="gas-form bill-form" onSubmit=${save}>
      ${canRead &&
      html`<label class=${`btn bill-read${reading ? " busy" : ""}`}>
        <${Icon} name="sparkles" /><span>${reading ? t("bill.reading") : t("bill.read")}</span>
        <input type="file" accept="application/pdf,image/*" hidden onChange=${onFile} disabled=${reading} />
      </label>`}
      ${message && html`<p class=${`bill-message ${message.tone}`}>${message.text}</p>`}
      <div class="seg bill-kind" role="group" aria-label=${t("bill.kind")}>
        ${["power", "gas"].map(
          (kind) => html`<button type="button" key=${kind} aria-pressed=${String(draft.kind === kind)} onClick=${() => set("kind", kind)}>
            <${Icon} name=${KIND_ICON[kind]} />${t(`ec.${kind}`)}
          </button>`,
        )}
      </div>
      <div class="bill-grid">
        <label class="gas-field"><span>${t("bill.f.start")}</span><input type="date" value=${draft.start} onInput=${(event) => set("start", event.currentTarget.value)} /></label>
        <label class="gas-field"><span>${t("bill.f.end")}</span><input type="date" value=${draft.end} onInput=${(event) => set("end", event.currentTarget.value)} /></label>
        ${shown.filter((key) => MAIN.has(key)).map(field)}
      </div>
      <button type="button" class="btn small bill-more" aria-expanded=${String(more)} onClick=${() => setMore(!more)}>
        <${Icon} name=${more ? "up" : "down"} /><span>${t("bill.more")}</span>
      </button>
      ${more &&
      html`<div class="bill-grid">
        ${shown.filter((key) => !MAIN.has(key)).map(field)}
        <label class="gas-field wide"><span>${t("bill.f.supplier")}</span><input type="text" value=${draft.supplier || ""} onInput=${(event) => set("supplier", event.currentTarget.value)} /></label>
      </div>`}
      ${told &&
      html`<p class="bill-preview">
        ${t("bill.preview", { price: num(told.price, 3), fixed: num(told.fixed, 2), per_day: num(told.perDay, 1), days: told.days })}
      </p>`}
      <div class="bill-actions">
        ${bill && html`<button type="button" class="btn small quiet" disabled=${busy} onClick=${remove}><${Icon} name="trash" /><span>${t("bill.remove")}</span></button>`}
        <span class="grow"></span>
        <button type="submit" class="btn primary" disabled=${busy || reading || !draft.start || !draft.end || !draft.total}>${t(bill ? "bill.save" : "bill.keep")}</button>
      </div>
    </form>
  <//>`;
}
