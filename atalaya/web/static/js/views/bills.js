// The bills of electricity, gas and water (bills.py): their PDFs or photos, several at once, or the picture
// copied last (clipboard.js), which the AI reads and sorts. The ones whose figures agree are kept; the rest wait here for the owner. Also by hand.
// Then the bills to come, what each says against what Atalaya counted (bill-insights.js), month by month
// and what a kWh has cost. The latest bill of each kind sets the prices Atalaya uses.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { canAskClipboard, copiedFiles, pastedFiles, pastesInField } from "../clipboard.js";
import { Icon } from "../icons.js";
import { num, t } from "../i18n.js";
import { toast, useStore } from "../store.js";
import { Sheet } from "../sheet.js";
import { SectionHead } from "../ui.js";
import { AutoSources, Insights, KIND_ICON, NextBills, period } from "./bill-insights.js";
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

// -- the month by month, and the forecast of this one ------------------------------------------

const KINDS = ["power", "gas", "water"];
const costOf = (month) => KINDS.reduce((sum, kind) => sum + (month[kind]?.cost || 0), 0);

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
      water: m.water?.cost ?? null,
      partial: KINDS.some((kind) => !(m[kind]?.whole ?? true)),
    }));
  const covered = months.find((m) => m.month === thisMonth);
  if (forecast && KINDS.some((kind) => forecast[kind] != null) && (!covered || covered.partial)) {
    const kept = months.filter((m) => m.month !== thisMonth);
    kept.push({ month: thisMonth, power: forecast.power, gas: forecast.gas, water: forecast.water, forecast: true });
    return kept.slice(-count);
  }
  return months.slice(-count);
}

/** The same month a year before, from the bills, for the forecast to be compared with. */
function yearBefore(data) {
  const now = new Date();
  const key = `${now.getFullYear() - 1}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const month = (data?.months || []).find((m) => m.month === key);
  return month ? costOf(month) : null;
}

function lastTwelve(data) {
  const now = new Date();
  const thisMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}`;
  const months = (data?.months || []).filter((m) => m.month < thisMonth).slice(-12);
  if (!months.length) return null;
  return { total: months.reduce((sum, month) => sum + costOf(month), 0), count: months.length };
}

// -- the panel ------------------------------------------------------------------------------------

const SHOWN = 6;

const problemsText = (review) =>
  [t("bill.review_intro"), ...review.problems.map((code) => t(`bill.problem.${code}`)), review.draft.note].filter(Boolean).join(" ");

/** The files picked, read one after another: how each went is said in the list, and the page follows. */
function useImport(onDone) {
  const [files, setFiles] = useState([]); // [{ name, status, note }]
  const running = files.some((file) => file.status === "waiting" || file.status === "reading");
  const start = async (picked) => {
    if (!picked.length || running) return;
    const list = picked.map((file) => ({ name: file.name, status: "waiting" }));
    setFiles(list);
    const mark = (i, values) => {
      list[i] = { ...list[i], ...values };
      setFiles([...list]);
    };
    for (const [i, file] of picked.entries()) {
      mark(i, { status: "reading" });
      try {
        const answer = await send("api/bills/import", "POST", file.type === "application/pdf" ? file : await shrink(file));
        const found = answer.result.bill || answer.result.review?.draft;
        mark(i, { status: answer.result.status, note: answer.result.note, kind: found?.kind, start: found?.start, end: found?.end });
      } catch (error) {
        mark(i, { status: "failed", note: error.message });
      }
    }
    await loadBills();
    onDone();
  };
  return { files, running, start, clear: () => setFiles([]) };
}

/** The picture copied last, as a bill: pasted on the page, or asked for by the button this returns the click of. */
function usePaste(active, imports) {
  const latest = useRef(null);
  latest.current = (files) => (imports.running ? toast(t("bill.reading")) : imports.start(files));
  useEffect(() => {
    if (!active) return undefined;
    const onPaste = (event) => {
      // Over a sheet, or in a field, the paste is not for the page.
      if (event.defaultPrevented || pastesInField(event) || document.querySelector('[aria-modal="true"]')) return;
      const files = pastedFiles(event, t("bill.pasted"));
      if (!files.length) return;
      event.preventDefault();
      latest.current(files);
    };
    document.addEventListener("paste", onPaste);
    return () => document.removeEventListener("paste", onPaste);
  }, [active]);
  return async () => {
    if (!canAskClipboard()) return toast(t("bill.paste_keys"));
    let files;
    try {
      files = await copiedFiles(t("bill.pasted"));
    } catch {
      return toast(t("bill.paste_denied"));
    }
    return files.length ? latest.current(files) : toast(t("bill.paste_none"));
  };
}

function Imported({ files, running, onClear }) {
  if (!files.length) return null;
  return html`<div class="card rows bill-imported" aria-live="polite">
    ${files.map(
      (file, i) => html`<div class="row" key=${i}>
        <span class=${`row-icon ${file.kind ? cls(file.kind) : ""}`}><${Icon} name=${KIND_ICON[file.kind] || "receipt"} /></span>
        <span class="row-text">
          <b>${file.start && file.end ? `${t(`ec.${file.kind}`)}, ${period(file)}` : file.name}</b>
          <small class=${file.status === "failed" ? "bad" : ""}>${t(`bill.import.${file.status}`)}${file.note ? `: ${file.note}` : ""}</small>
        </span>
      </div>`,
    )}
    ${!running && html`<button type="button" class="row bills-more" onClick=${onClear}>${t("bill.import_close")}</button>`}
  </div>`;
}

/**
 * Facturas. `forecast`: this month's money by kind; `house`: what the model says (energy_model.py);
 * `onChange`: a bill came or changed, so what the house spends has to be asked for again.
 */
export function BillsPanel({ forecast, house, money, onChange }) {
  const { data, error } = useBills();
  const store = useStore();
  const [all, setAll] = useState(false);
  const [sheet, setSheet] = useState(null); // {} to add, { bill } to change, { review } to settle
  const imports = useImport(onChange);
  const canRead = !!store.assistant?.enabled;
  const askPaste = usePaste(canRead && !sheet, imports);
  if (!data) return html`<div class="card empty">${error ? t("bill.error", { error }) : t("spend.loading")}</div>`;
  const bills = data.bills || [];
  const months = monthSeries(data, forecast);
  const before = yearBefore(data);
  const year = lastTwelve(data);
  const total = forecast ? KINDS.reduce((sum, kind) => sum + (forecast[kind] || 0), 0) : null;
  const reviews = data.reviews || [];
  const pick = (primary) =>
    canRead
      ? html`<label class=${`btn${primary ? " primary" : " bills-add"}${imports.running ? " busy" : ""}`}>
          <${Icon} name="sparkles" /><span>${t(imports.running ? "bill.reading" : "bill.upload")}</span>
          <input
            type="file"
            accept="application/pdf,image/*"
            multiple
            hidden
            disabled=${imports.running}
            onChange=${(event) => {
              const picked = [...event.currentTarget.files];
              event.currentTarget.value = "";
              imports.start(picked);
            }}
          />
        </label>`
      : null;
  // Without https a phone has no way to paste a picture; a keyboard still does, and the button says so.
  const paste =
    canRead && (canAskClipboard() || matchMedia("(hover: hover)").matches)
      ? html`<button type="button" class="btn bills-write" disabled=${imports.running} onClick=${askPaste}><${Icon} name="copy" /><span>${t("bill.paste")}</span></button>`
      : null;
  const write = (label, className) => html`<button type="button" class=${`btn ${className}`} onClick=${() => setSheet({})}><${Icon} name=${canRead ? "pen" : "plus"} /><span>${t(label)}</span></button>`;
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
          ${forecast?.water != null && html`<span><${Icon} name="drop" />${money(forecast.water)}</span>`}
          ${before != null && total != null && html`<span class="muted">${t("bill.year_before", { money: money(before) })}</span>`}
        </span>
      </div>
      <div class="bills-hero-actions">${pick(false)}${paste}${write(canRead ? "bill.write" : "bill.add", canRead ? "bills-write" : "bills-add")}</div>
    </section>

    <${Imported} files=${imports.files} running=${imports.running} onClear=${imports.clear} />
    ${reviews.length > 0 &&
    html`<section>
      <${SectionHead} title=${t("bill.reviews")} count=${reviews.length} />
      <div class="card rows bills-list">
        ${reviews.map(
          (review) => html`<button type="button" class="row bill-row" key=${review.id} onClick=${() => setSheet({ review })}>
            <span class="row-icon warn"><${Icon} name="alert" /></span>
            <span class="row-text">
              <b>${[review.draft.kind && t(`ec.${review.draft.kind}`), review.draft.supplier].filter(Boolean).join(" · ")}</b>
              <small>${review.problems.map((code) => t(`bill.problem.${code}`)).join(" ")}</small>
            </span>
            <span class="row-end bill-total"><b>${review.draft.total != null ? money(review.draft.total) : "–"}</b></span>
          </button>`,
        )}
      </div>
    </section>`}
    <${NextBills} next=${house?.next} money=${money} />

    ${bills.length === 0
      ? html`<div class="card bills-empty">
          <span class="bills-empty-icon"><${Icon} name="receipt" /></span>
          <b>${t("bill.empty_title")}</b>
          <p>${t("bill.empty")}</p>
          ${pick(true) || write("bill.add_first", "primary")}
        </div>`
      : html`
          <${Insights} house=${house} bills=${bills} />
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
                      bill.kind !== "power" && bill.m3 != null ? `${num(bill.m3, 0)} m³` : `${num(bill.kwh, 0)} kWh`,
                      bill.price != null ? t(bill.kind === "water" ? "bill.per_m3" : "bill.per_kwh", { price: num(bill.price, bill.kind === "water" ? 2 : 3) }) : null,
                      bill.source === "mail" && t("bill.by_mail"),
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
                terms.water && t("bill.uses_water", { price: num(terms.water.price, 2), fixed: num(terms.water.fixed_per_day, 2) }),
              ]
                .filter(Boolean)
                .join(" ")}
            </p>
          </section>
        `}
    <${AutoSources} sources=${data.sources} onCheck=${() => send("api/bills/check", "POST", {}).then(loadBills)} />
    ${sheet && html`<${BillSheet} bill=${sheet.bill} review=${sheet.review} onClose=${() => setSheet(null)} onSaved=${onChange} />`}
  `;
}

// -- adding or changing one ------------------------------------------------------------------------

const FIELDS = {
  power: ["total", "kwh", "days", "energy_cost", "fixed_cost", "taxes", "other_cost", "power_kw"],
  gas: ["total", "m3", "kwh", "days", "factor", "energy_cost", "fixed_cost", "taxes", "other_cost", "reading_start", "reading_end"],
  water: ["total", "m3", "days", "energy_cost", "fixed_cost", "taxes", "other_cost", "reading_start", "reading_end"],
};
const MAIN = new Set(["total", "kwh", "m3"]);
const blank = () => ({ kind: "power", start: "", end: "", supplier: "", source: "manual" });
const text = (value) => (value == null || value === "" ? "" : String(value).replace(".", ","));
const parse = (value) => {
  const clean = String(value ?? "").trim().replace(/\s/g, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", ".");
  return clean === "" ? null : Number(clean);
};

/** What a draft would teach: price per kWh or m³ with taxes, fixed per day, use per day (as bills.py derives it). */
function preview(draft) {
  const n = (key) => parse(draft[key]);
  if (!draft.start || !draft.end) return null;
  const both = Math.round((Date.parse(draft.end) - Date.parse(draft.start)) / 86_400_000) + 1;
  const days = n("days") === both - 1 ? both - 1 : both; // printed between two readings, its first date is the bill before's
  let kwh = n(draft.kind === "water" ? "m3" : "kwh");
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

const asText = (values) => Object.fromEntries(Object.entries(values).map(([k, v]) => [k, typeof v === "number" ? text(v) : v]));

/** A bill to write, to change (`bill`), or read by the AI with something that does not agree (`review`). */
function BillSheet({ bill, review, onClose, onSaved }) {
  const [draft, setDraft] = useState(() => (bill ? asText(bill) : review ? { ...blank(), ...asText(review.draft), kind: review.draft.kind || "power" } : blank()));
  const [message, setMessage] = useState(() => (review ? { tone: "warn", text: problemsText(review) } : null));
  const [busy, setBusy] = useState(false);
  const [more, setMore] = useState(!!bill || !!review);
  const set = (key, value) => setDraft((current) => ({ ...current, [key]: value }));
  const file = bill?.file ? bill.id : review?.file ? review.id : null;
  const lines = bill?.lines || review?.draft.lines || [];

  const save = async (event) => {
    event.preventDefault();
    // What was read and is not in the form (the lines, the number, the kWh of each period) goes along.
    const body = { ...(review ? { ...review.draft, review: review.id } : {}), kind: draft.kind, start: draft.start, end: draft.end, supplier: draft.supplier, source: draft.source };
    for (const key of new Set(Object.values(FIELDS).flat())) body[key] = FIELDS[draft.kind].includes(key) ? parse(draft[key]) : null;
    setBusy(true);
    try {
      await send(bill ? `api/bills/${encodeURIComponent(bill.id)}` : "api/bills", bill ? "PUT" : "POST", body);
      toast(t(bill ? "bill.changed" : "bill.added"));
      await loadBills();
      onSaved();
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
      await send(bill ? `api/bills/${encodeURIComponent(bill.id)}` : `api/bills/reviews/${encodeURIComponent(review.id)}`, "DELETE");
      toast(t("bill.removed"));
      await loadBills();
      onSaved();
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
  const title = t(bill ? "bill.sheet_edit" : review ? "bill.sheet_review" : "bill.sheet");
  return html`<${Sheet}
    label=${title}
    title=${title}
    subtitle=${bill ? period(bill) : t(review ? "bill.sheet_review_sub" : "bill.sheet_sub")}
    onClose=${onClose}
    className="bill-sheet"
  >
    <form class="gas-form bill-form" onSubmit=${save}>
      ${file && html`<a class="btn small bill-open" href=${`api/bills/${encodeURIComponent(file)}/file`} target="_blank" rel="noopener"><${Icon} name="receipt" /><span>${t("bill.open_file")}</span></a>`}
      ${message && html`<p class=${`bill-message ${message.tone}`}>${message.text}</p>`}
      <div class="seg bill-kind" role="group" aria-label=${t("bill.kind")}>
        ${KINDS.map(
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
        ${t(draft.kind === "water" ? "bill.preview_water" : "bill.preview", { price: num(told.price, 3), fixed: num(told.fixed, 2), per_day: num(told.perDay, draft.kind === "water" ? 2 : 1), days: told.days })}
      </p>`}
      ${lines.length > 0 &&
      html`<details class="bill-lines">
        <summary>${t("bill.lines", { n: lines.length })}</summary>
        ${lines.map((line) => html`<div><span>${line.label}</span><b>${num(line.amount, 2)} €</b></div>`)}
      </details>`}
      <div class="bill-actions">
        ${(bill || review) && html`<button type="button" class="btn small quiet" disabled=${busy} onClick=${remove}><${Icon} name="trash" /><span>${t("bill.remove")}</span></button>`}
        <span class="grow"></span>
        <button type="submit" class="btn primary" disabled=${busy || !draft.start || !draft.end || !draft.total}>${t(bill ? "bill.save" : "bill.keep")}</button>
      </div>
    </form>
  <//>`;
}
