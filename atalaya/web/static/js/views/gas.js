// The gas the boiler burns (gas.py): readings of the meter, typed or from a photo the assistant reads,
// spread over the days by how hard the heating worked, and priced. Plus tado's own estimate, when it gives one.

import { html, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { addStrings, ago, num, t } from "../i18n.js";
import { effectiveLang, toast } from "../store.js";
import { Sheet } from "../sheet.js";
import { Kpi, SectionHead } from "../ui.js";
import { DayBars, MonthRun } from "./energy-charts.js";

const PACE_DAYS = 7;
const PHOTO_SIDE = 3072; // px: the register is a small part of the photo, and the model reads it at this size

addStrings("es", {
  "gas.title": "Gas",
  "gas.add": "Añadir lectura",
  "gas.today": "Hoy",
  "gas.month": "Este mes",
  "gas.last_month": "Mes pasado",
  "gas.sub_today": "{kwh} kWh · previsto {money}",
  "gas.sub_month": "{m3} m³ · previsto {money}",
  "gas.sub_last": "{m3} m³ · {kwh} kWh",
  "gas.estimated": "{text} · estimado",
  "gas.empty": "Añade dos lecturas del contador de gas, a mano o con una foto, y Atalaya calculará cuánto gas gasta la calefacción cada día y lo que cuesta.",
  "gas.one": "Con una lectura más se sabrá lo que gasta. La última: {m3} m³, {when}.",
  "gas.readings": "Lecturas",
  "gas.reading_row": "{m3} m³",
  "gas.photo_tag": "foto",
  "gas.bill_tag": "de la factura",
  "gas.remove": "Quitar lectura",
  "gas.tado": "tado° estima este mes {what}",
  "gas.tado_last": "y el pasado {what}",
  "gas.note": "Entre dos lecturas, el gas se reparte por días según cuánto calentó la calefacción; después de la última, al mismo ritmo ({rate} kWh por hora a plena potencia). 1 m³ = {factor} kWh, a {price} €/kWh{fixed}",
  "gas.note_fixed": " más {fixed} € al día de término fijo",
  "gas.settings": "Precio y conversión",
  "gas.factor": "kWh por m³ (en tu factura)",
  "gas.price": "€ por kWh",
  "gas.fixed": "€ al día de término fijo",
  "gas.save": "Guardar",
  "gas.saved": "Guardado",
  "gas.sheet": "Lectura del contador",
  "gas.sheet_sub": "Escribe lo que marca o hazle una foto",
  "gas.photo": "Hacer una foto",
  "gas.reading": "Lo que marca (m³)",
  "gas.when": "Cuándo",
  "gas.reading_photo": "Leyendo la foto…",
  "gas.read_ok": "La IA ha leído {m3} m³: compruébalo antes de guardar.",
  "gas.read_unsure": "La IA ha leído {m3} m³, pero no está segura: {note}",
  "gas.read_none": "No se ha podido leer: {note}",
  "gas.keep": "Guardar lectura",
  "gas.error": "Gas: {error}",
  "gas.chart_days": "Gas día a día",
  "gas.chart_days_hint": "{avg} al día",
  "gas.chart_month_hint": "previsto {money}",
  "gas.chart_month": "El mes, sumando",
  "gas.heat_hours": "{h} h de caldera a tope",
  "gas.price_bill": "de tu última factura, con impuestos",
  "gas.price_tado": "la tarifa de tado°",
  "gas.price_manual": "puesto a mano",
  "gas.price_default": "un precio orientativo: añade una factura de gas para usar el tuyo",
});
addStrings("en", {
  "gas.title": "Gas",
  "gas.add": "Add a reading",
  "gas.today": "Today",
  "gas.month": "This month",
  "gas.last_month": "Last month",
  "gas.sub_today": "{kwh} kWh · {money} expected",
  "gas.sub_month": "{m3} m³ · {money} expected",
  "gas.sub_last": "{m3} m³ · {kwh} kWh",
  "gas.estimated": "{text} · estimated",
  "gas.empty": "Add two readings of the gas meter, typed or from a photo, and Atalaya will work out how much gas the heating burns each day and what it costs.",
  "gas.one": "One more reading and it will be known. The last: {m3} m³, {when}.",
  "gas.readings": "Readings",
  "gas.reading_row": "{m3} m³",
  "gas.photo_tag": "photo",
  "gas.bill_tag": "from the bill",
  "gas.remove": "Remove reading",
  "gas.tado": "tado° expects {what} this month",
  "gas.tado_last": "and {what} last month",
  "gas.note": "Between two readings the gas is shared out by how hard the heating worked each day; after the last one, at the same rate ({rate} kWh per hour at full power). 1 m³ = {factor} kWh, at {price} €/kWh{fixed}",
  "gas.note_fixed": " plus {fixed} € a day of standing charge",
  "gas.settings": "Price and conversion",
  "gas.factor": "kWh per m³ (on your bill)",
  "gas.price": "€ per kWh",
  "gas.fixed": "€ a day of standing charge",
  "gas.save": "Save",
  "gas.saved": "Saved",
  "gas.sheet": "Meter reading",
  "gas.sheet_sub": "Type what it shows or take a photo",
  "gas.photo": "Take a photo",
  "gas.reading": "What it shows (m³)",
  "gas.when": "When",
  "gas.reading_photo": "Reading the photo…",
  "gas.read_ok": "The AI read {m3} m³: check it before saving.",
  "gas.read_unsure": "The AI read {m3} m³ but is not sure: {note}",
  "gas.read_none": "It could not be read: {note}",
  "gas.keep": "Save reading",
  "gas.error": "Gas: {error}",
  "gas.chart_days": "Gas day by day",
  "gas.chart_days_hint": "{avg} a day",
  "gas.chart_month_hint": "{money} expected",
  "gas.chart_month": "The month, adding up",
  "gas.heat_hours": "{h} h of boiler at full power",
  "gas.price_bill": "from your latest bill, taxes included",
  "gas.price_tado": "tado°'s tariff",
  "gas.price_manual": "set by hand",
  "gas.price_default": "a rough price: add a gas bill to use yours",
});

const sum = (values) => values.reduce((total, value) => total + value, 0);
/** Running totals: 1, 2, 3 becomes 1, 3, 6. */
export const running = (values) => values.reduce((out, value) => [...out, (out[out.length - 1] || 0) + value], []);
const monthOf = (iso) => iso.slice(0, 7);
const m3Text = (value) => num(value, value < 100 ? 1 : 0);

/** Today, the month and last month of the gas, in kWh and money, with where today and the month are heading. */
export function gasFigures(report, nowMs) {
  const gas = report.gas;
  if (!gas) return null;
  const { days } = report;
  const n = days.length;
  const kwh = gas.kwh || days.map(() => 0);
  const known = gas.rate != null || gas.measured?.some(Boolean);
  const now = new Date(nowMs);
  const midnight = new Date(now);
  midnight.setHours(24, 0, 0, 0);
  const hoursLeft = (midnight - now) / 3_600_000;
  const full = kwh.slice(Math.max(0, n - 1 - PACE_DAYS), n - 1);
  const pace = full.length ? sum(full) / full.length : kwh[n - 1];
  const today = kwh[n - 1];
  const todayForecast = today + (pace / 24) * hoursLeft;
  const thisMonth = monthOf(days[n - 1]);
  const monthIdx = days.map((day, i) => (monthOf(day) === thisMonth ? i : -1)).filter((i) => i >= 0);
  const lastIdx = days.map((day, i) => (monthOf(day) !== thisMonth ? i : -1)).filter((i) => i >= 0);
  const month = sum(monthIdx.map((i) => kwh[i]));
  const daysInMonth = new Date(now.getFullYear(), now.getMonth() + 1, 0).getDate();
  const monthForecast = month - today + todayForecast + pace * (daysInMonth - now.getDate());
  const lastMonth = lastIdx.length ? sum(lastIdx.map((i) => kwh[i])) : null;
  const price = gas.price_per_kwh;
  const fixed = gas.fixed_per_day || 0;
  return {
    known,
    gas,
    price,
    today,
    todayCost: today * price + fixed * (1 - hoursLeft / 24),
    todayForecastCost: todayForecast * price + fixed,
    month,
    monthCost: month * price + fixed * (monthIdx.length - hoursLeft / 24),
    monthForecastCost: monthForecast * price + fixed * daysInMonth,
    lastMonth,
    // A month is measured when readings come before and after all its days so far.
    monthMeasured: monthIdx.slice(0, -1).every((i) => gas.measured?.[i]),
    lastMeasured: lastIdx.length > 0 && lastIdx.every((i) => gas.measured?.[i]),
    lastMonthCost: lastMonth != null ? lastMonth * price + fixed * lastIdx.length : null,
    m3: (value) => value / gas.factor,
    // For the charts: the days, and the money of each with its share of the fixed charge.
    days,
    kwh,
    pace,
    todayForecast,
    daysInMonth,
    run: running(monthIdx.map((i) => (i === n - 1 ? today * price + fixed * (1 - hoursLeft / 24) : kwh[i] * price + fixed))),
    lastRun: running(lastIdx.map((i) => kwh[i] * price + fixed)),
  };
}

export async function shrink(file) {
  // A phone's photo is several MB and may be HEIC: a JPEG of 3072 px keeps every digit and uploads in a moment.
  try {
    const bitmap = await createImageBitmap(file);
    const scale = Math.min(1, PHOTO_SIDE / Math.max(bitmap.width, bitmap.height));
    const canvas = document.createElement("canvas");
    canvas.width = Math.round(bitmap.width * scale);
    canvas.height = Math.round(bitmap.height * scale);
    const context = canvas.getContext("2d");
    context.fillStyle = "#fff"; // a JPEG has no transparency: a copied picture's would come out black
    context.fillRect(0, 0, canvas.width, canvas.height);
    context.drawImage(bitmap, 0, 0, canvas.width, canvas.height);
    return await new Promise((resolve) => canvas.toBlob((blob) => resolve(blob || file), "image/jpeg", 0.92));
  } catch {
    return file; // a format the browser cannot draw (HEIC on a desk): send it as it is
  }
}

const localInput = (date) => {
  const shifted = new Date(date.getTime() - date.getTimezoneOffset() * 60000);
  return shifted.toISOString().slice(0, 16);
};

async function send(path, method, body) {
  const response = await fetch(path, {
    method,
    headers: body instanceof Blob ? { "Content-Type": body.type || "image/jpeg" } : { "Content-Type": "application/json" },
    body: body instanceof Blob ? body : body != null ? JSON.stringify(body) : undefined,
  });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok || answer.ok === false) throw new Error(answer.error || response.statusText);
  return answer;
}

function ReadingSheet({ onClose, onSaved }) {
  const [value, setValue] = useState("");
  const [when, setWhen] = useState(() => localInput(new Date()));
  const [source, setSource] = useState("manual");
  const [reading, setReading] = useState(false);
  const [message, setMessage] = useState(null);
  const [busy, setBusy] = useState(false);

  const onPhoto = async (event) => {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    setReading(true);
    setMessage(t("gas.reading_photo"));
    try {
      const answer = await send("api/gas/photo", "POST", await shrink(file));
      if (answer.m3 == null) {
        setMessage(t("gas.read_none", { note: answer.note || "" }));
      } else {
        setValue(String(answer.m3).replace(".", ","));
        setSource("photo");
        setMessage(answer.sure ? t("gas.read_ok", { m3: num(answer.m3, 3) }) : t("gas.read_unsure", { m3: num(answer.m3, 3), note: answer.note }));
      }
    } catch (error) {
      setMessage(t("gas.error", { error: error.message }));
    } finally {
      setReading(false);
    }
  };

  const save = async (event) => {
    event.preventDefault();
    const m3 = Number(value.replace(/\s/g, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", "."));
    if (!Number.isFinite(m3)) return setMessage(t("gas.error", { error: t("gas.reading") }));
    setBusy(true);
    try {
      await send("api/gas/reading", "POST", { m3, at: new Date(when).getTime() / 1000, source });
      onSaved();
      onClose();
    } catch (error) {
      setMessage(t("gas.error", { error: error.message }));
    } finally {
      setBusy(false);
    }
  };

  return html`<${Sheet} label=${t("gas.sheet")} title=${t("gas.sheet")} subtitle=${t("gas.sheet_sub")} onClose=${onClose} className="gas-sheet">
    <form class="gas-form" onSubmit=${save}>
      <label class="btn gas-photo">
        <${Icon} name="camera" /><span>${t("gas.photo")}</span>
        <input type="file" accept="image/*" capture="environment" hidden onChange=${onPhoto} disabled=${reading} />
      </label>
      <label class="gas-field">
        <span>${t("gas.reading")}</span>
        <input
          type="text"
          inputmode="decimal"
          autocomplete="off"
          placeholder="1234,567"
          value=${value}
          onInput=${(event) => {
            setValue(event.currentTarget.value);
            setSource("manual");
          }}
        />
      </label>
      <label class="gas-field">
        <span>${t("gas.when")}</span>
        <input type="datetime-local" value=${when} max=${localInput(new Date())} onInput=${(event) => setWhen(event.currentTarget.value)} />
      </label>
      ${message && html`<p class="gas-message">${message}</p>`}
      <button type="submit" class="btn primary" disabled=${busy || reading || !value.trim()}>${t("gas.keep")}</button>
    </form>
  <//>`;
}

function Settings({ gas, onSaved }) {
  const [values, setValues] = useState({ factor: gas.factor, price_per_kwh: gas.price_per_kwh, fixed_per_day: gas.fixed_per_day });
  const field = (key, label) => html`<label class="gas-field">
    <span>${t(label)}</span>
    <input
      type="text"
      inputmode="decimal"
      autocomplete="off"
      value=${String(values[key] ?? "").replace(".", ",")}
      onInput=${(event) => setValues({ ...values, [key]: event.currentTarget.value })}
    />
  </label>`;
  const save = async (event) => {
    event.preventDefault();
    try {
      await send("api/gas", "PUT", Object.fromEntries(Object.entries(values).map(([k, v]) => [k, Number(String(v).replace(",", "."))])));
      toast(t("gas.saved"));
      onSaved();
    } catch (error) {
      toast(t("gas.error", { error: error.message }));
    }
  };
  return html`<details class="gas-settings">
    <summary>${t("gas.settings")}</summary>
    <form class="gas-form inline" onSubmit=${save}>
      ${field("factor", "gas.factor")} ${field("price_per_kwh", "gas.price")} ${field("fixed_per_day", "gas.fixed")}
      <button type="submit" class="btn small">${t("gas.save")}</button>
    </form>
  </details>`;
}

function tadoLine(energy, money) {
  const what = (item) =>
    [item?.consumption != null ? `${num(item.consumption, item.consumption < 100 ? 1 : 0)} ${item.unit === "m3" ? "m³" : item.unit}` : null, item?.cost != null ? money(item.cost) : null]
      .filter(Boolean)
      .join(" · ");
  if (!energy?.month && !energy?.last_month) return null;
  const parts = [energy.month && t("gas.tado", { what: what(energy.month) }), energy.last_month && t("gas.tado_last", { what: what(energy.last_month) })];
  return parts.filter(Boolean).join(" ");
}

const BAR_DAYS = 30;

/** The gas day by day (with the heating's hours over it), and the month adding up to its forecast. */
function GasCharts({ report, figures, money }) {
  const n = figures.days.length;
  const from = Math.max(0, n - BAR_DAYS);
  const heat = figures.days.map((_, i) => sum((report.heating || []).map((heater) => heater.hours_full?.[i] || 0)));
  const days = figures.days.slice(from).map((day, i) => ({ day, value: figures.kwh[from + i], measured: !!figures.gas.measured?.[from + i] }));
  const kwhText = (value) => `${num(value, value < 10 ? 1 : 0)} kWh · ${money(value * figures.price)}`;
  return html`<div class="ec-pair">
    <section>
      <${SectionHead} title=${t("gas.chart_days")} count=${t("gas.chart_days_hint", { avg: kwhText(figures.pace) })} />
      <div class="card ec-card">
      <${DayBars}
        days=${days}
        forecast=${figures.todayForecast}
        format=${(value) => `${num(value, value < 10 ? 1 : 0)} kWh`}
        line=${heat.some((v) => v > 0) ? heat.slice(from) : null}
        lineLabel=${(hours) => t("gas.heat_hours", { h: num(hours, 1) })}
        label=${t("gas.chart_days")}
        tone="gas"
      />
      </div>
    </section>
    <section>
      <${SectionHead} title=${t("gas.chart_month")} count=${t("gas.chart_month_hint", { money: money(figures.monthForecastCost) })} />
      <div class="card ec-card">
      <${MonthRun}
        actual=${figures.run}
        last=${figures.lastRun}
        forecast=${figures.monthForecastCost}
        daysInMonth=${figures.daysInMonth}
        money=${money}
        label=${t("gas.chart_month")}
        tone="gas"
      />
      </div>
    </section>
  </div>`;
}

const mark = (text, measured) => (measured ? text : t("gas.estimated", { text }));

export function GasSection({ report, money, onChange }) {
  const [adding, setAdding] = useState(false);
  const figures = gasFigures(report, Date.now());
  if (!figures) return null;
  const { gas } = figures;
  const last = gas.readings[gas.readings.length - 1];
  const remove = async (id) => {
    try {
      await send(`api/gas/reading/${encodeURIComponent(id)}`, "DELETE");
      onChange();
    } catch (error) {
      toast(t("gas.error", { error: error.message }));
    }
  };
  const tado = tadoLine(report.tado_energy, money);
  return html`<section>
    <${SectionHead} title=${t("gas.title")}>
      <button type="button" class="btn small" onClick=${() => setAdding(true)}><${Icon} name="plus" /><span>${t("gas.add")}</span></button>
    <//>
    ${figures.known
      ? html`<div class="kpis spend-kpis">
          <${Kpi} label=${t("gas.today")} value=${money(figures.todayCost)} sub=${t("gas.sub_today", { kwh: num(figures.today, 1), money: money(figures.todayForecastCost) })} />
          <${Kpi} label=${t("gas.month")} value=${money(figures.monthCost)} sub=${mark(t("gas.sub_month", { m3: m3Text(figures.m3(figures.month)), money: money(figures.monthForecastCost) }), figures.monthMeasured)} />
          ${figures.lastMonth != null &&
          figures.lastMonth > 0 &&
          html`<${Kpi}
            label=${t("gas.last_month")}
            value=${money(figures.lastMonthCost)}
            sub=${mark(t("gas.sub_last", { m3: m3Text(figures.m3(figures.lastMonth)), kwh: num(figures.lastMonth) }), figures.lastMeasured)}
          />`}
        </div>`
      : html`<div class="card empty gas-empty">${last ? t("gas.one", { m3: num(last.m3, 3), when: ago(new Date(last.at * 1000).toISOString()) }) : t("gas.empty")}</div>`}
    ${figures.known && html`<${GasCharts} report=${report} figures=${figures} money=${money} />`}
    ${tado && html`<p class="spend-note">${tado}</p>`}
    ${gas.readings.length > 0 &&
    html`<div class="card rows gas-readings">
      ${[...gas.readings]
        .reverse()
        .slice(0, 5)
        .map(
          (item) => html`<div class="row" key=${item.id}>
            <span class="row-icon"><${Icon} name=${{ photo: "camera", bill: "receipt" }[item.source] || "pen"} /></span>
            <span class="row-text">
              <b>${t("gas.reading_row", { m3: num(item.m3, 3) })}</b>
              <small>${new Date(item.at * 1000).toLocaleString(effectiveLang(), { weekday: "short", day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" })}${item.source === "photo" ? ` · ${t("gas.photo_tag")}` : item.source === "bill" ? ` · ${t("gas.bill_tag")}` : ""}</small>
            </span>
            <button type="button" class="round" aria-label=${t("gas.remove")} title=${t("gas.remove")} onClick=${() => remove(item.id)}><${Icon} name="x" /></button>
          </div>`,
        )}
    </div>`}
    ${figures.known &&
    html`<p class="spend-note">
      ${t("gas.note", {
        rate: gas.rate != null ? num(gas.rate, 1) : "–",
        factor: num(gas.factor, 2),
        price: num(gas.price_per_kwh, 3),
        fixed: gas.fixed_per_day ? t("gas.note_fixed", { fixed: num(gas.fixed_per_day, 2) }) : "",
      })}
      ${" "}(${t(`gas.price_${gas.price_source || "default"}`)}).
    </p>`}
    <${Settings} gas=${gas} onSaved=${onChange} />
    ${adding && html`<${ReadingSheet} onClose=${() => setAdding(false)} onSaved=${onChange} />`}
  </section>`;
}
