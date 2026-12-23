// What the bills teach (energy_model.py): the ones to come, how each one compares with what Atalaya
// counted on its days, and where new ones come from on their own (bill_sources.py).

import { html, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { ago, num, t } from "../i18n.js";
import { effectiveLang, toast } from "../store.js";
import { SectionHead } from "../ui.js";
import { cls } from "./energy-charts.js";

export const KIND_ICON = { power: "bolt", gas: "flame", water: "drop" };
const SHOWN = 4;

const day = (iso, options) => new Date(`${iso}T12:00:00`).toLocaleDateString(effectiveLang(), options);
export function period({ start, end }) {
  const sameYear = start.slice(0, 4) === end.slice(0, 4);
  const short = { day: "numeric", month: "short" };
  return `${day(start, sameYear ? short : { ...short, year: "numeric" })} – ${day(end, { ...short, year: "numeric" })}`;
}

const amount = (value, unit) => `${num(value, value < 100 && unit === "m³" ? 1 : 0)} ${unit}`;

/** The bills whose days are going by: what each will come to, and between what figures 8 times in 10. */
export function NextBills({ next, money }) {
  if (!next?.length) return null;
  return html`<section>
    <${SectionHead} title=${t("bill.next")} count=${t("bill.next_hint")} />
    <div class="bill-next">
      ${next.map(
        (item) => html`<div class=${`card bill-next-card ${cls(item.kind)}`} key=${item.kind}>
          <span class="bill-next-kind"><${Icon} name=${KIND_ICON[item.kind]} />${t(`ec.${item.kind}`)}</span>
          <b>${money(item.cost)}</b>
          <span>${t("bill.next_range", { low: money(item.low), high: money(item.high) })}</span>
          <small>${period(item)} · ${amount(item.used, item.unit)}</small>
        </div>`,
      )}
    </div>
  </section>`;
}

/** A bill's kWh in what the meters measured, what is worked out, and what only the bill knows. */
export function billParts(bill) {
  const counted = bill.measured + bill.basal + bill.estimated;
  // When more was counted than billed, the bar is what was counted: the parts keep their proportions.
  const whole = Math.max(bill.actual, counted, 0.001);
  const share = (value) => Math.max(0, value) / whole;
  return {
    measured: share(bill.measured),
    estimated: share(bill.basal + bill.estimated),
    rest: share(bill.actual - counted),
    restKwh: Math.max(0, bill.actual - counted),
  };
}

function Compared({ bill, dates }) {
  const parts = billParts(bill);
  const said = [
    t("bill.cmp_measured", { kwh: num(bill.measured) }),
    t("bill.cmp_estimated", { kwh: num(bill.basal + bill.estimated) }),
    t("bill.cmp_rest", { kwh: num(parts.restKwh) }),
  ].join(" · ");
  return html`<div class="bill-cmp">
    <div class="bill-cmp-head"><b>${dates ? period(dates) : ""}</b><span>${num(bill.actual)} kWh</span></div>
    <div class="bill-cmp-bar" role="img" aria-label=${said}>
      ${["measured", "estimated", "rest"].map((name) => parts[name] > 0 && html`<i class=${name} style=${`flex:${parts[name].toFixed(4)}`}></i>`)}
    </div>
    <small>${said}</small>
    ${bill.known_days < bill.days && html`<small class="muted">${t(bill.known_days ? "bill.cmp_some" : "bill.cmp_none", { n: bill.known_days, days: bill.days })}</small>`}
  </div>`;
}

/** What the model has learnt, in words. */
function learnt(house) {
  const lines = [];
  const { power, gas, water } = house;
  if (power) lines.push(t("bill.learnt_power", { base: num(power.rest_day, 1), day: num(power.day, 1) }));
  // The appliances' estimate, when the bills are sure that it is off.
  const estimate = power?.coefs.estimated;
  if (estimate && Math.abs(estimate.value - 1) > 2 * estimate.sd) lines.push(t("bill.learnt_estimated", { pct: num(estimate.value * 100) }));
  if (power?.night_w) lines.push(t("bill.learnt_night", { w: num(power.night_w) }));
  if (gas) lines.push(t("bill.learnt_gas", { base: num(gas.coefs.base.value, 1), rate: num(gas.coefs.heating.value, 1) }));
  if (water) lines.push(t("bill.learnt_water", { litres: num(water.coefs.base.value * 1000) }));
  return lines;
}

/** How the model does on bills it was fitted without, next to the plain guess. */
const errors = (house) =>
  ["power", "gas", "water"]
    .filter((kind) => house[kind]?.error)
    .map((kind) => {
      const { model, naive, n } = house[kind].error;
      return t("bill.model_error", { kind: t(`ec.${kind}`), model: num(model, model < 10 ? 1 : 0), naive: num(naive, naive < 10 ? 1 : 0), n });
    });

export function Insights({ house, bills }) {
  if (!house || !(house.power || house.gas || house.water)) return null;
  const compared = (house.power?.bills || []).slice(0, SHOWN);
  const tested = errors(house);
  return html`<section>
    <${SectionHead} title=${t("bill.insights")} count=${house.power?.basis === "curve" ? t("bill.basis_curve") : t("bill.basis_bills")} />
    <div class="card bill-insights">
      ${compared.map((item) => html`<${Compared} key=${item.bill} bill=${item} dates=${bills.find((b) => b.id === item.bill)} />`)}
      ${compared.length > 0 &&
      html`<div class="bill-cmp-legend">
        ${["measured", "estimated", "rest"].map((name) => html`<span><i class=${name}></i>${t(`bill.legend_${name}`)}</span>`)}
      </div>`}
      <ul class="bill-learnt">
        ${learnt(house).map((line) => html`<li>${line}</li>`)}
        ${tested.length ? tested.map((line) => html`<li class="muted">${line}</li>`) : html`<li class="muted">${t("bill.model_untested")}</li>`}
      </ul>
    </div>
  </section>`;
}

// -- where they come from ----------------------------------------------------------------------------

const PROBLEMS = new Set(["refused", "quota", "folder", "no supply"]);

function sourceText(kind, source) {
  if (!source?.enabled) return t(`bill.src_${kind}_off`);
  if (source.error) return PROBLEMS.has(source.error) ? t(`bill.src_error.${source.error}`) : t("bill.src_error", { error: source.error });
  if (!source.checked) return t("bill.src_soon");
  const when = ago(new Date(source.checked * 1000).toISOString());
  if (kind === "mail") return t("bill.src_mail_on", { when, n: source.found });
  return source.until ? t("bill.src_datadis_on", { when, n: source.days, until: day(source.until, { day: "numeric", month: "short" }) }) : t("bill.src_datadis_none", { when });
}

export function AutoSources({ sources, onCheck }) {
  const [busy, setBusy] = useState(false);
  if (!sources?.mail) return null;
  const any = sources.mail.enabled || sources.datadis?.enabled;
  const check = async () => {
    setBusy(true);
    try {
      await onCheck();
      toast(t("bill.src_checking"));
    } catch (error) {
      toast(t("bill.error", { error: error.message }));
    } finally {
      setBusy(false);
    }
  };
  return html`<section>
    <${SectionHead} title=${t("bill.sources")}>
      ${any && html`<button type="button" class="btn small" disabled=${busy || sources.checking} onClick=${check}><${Icon} name="refresh" /><span>${t("bill.src_check")}</span></button>`}
    <//>
    <div class="card rows">
      ${[
        ["mail", "receipt"],
        ["datadis", "bolt"],
      ].map(
        ([kind, icon]) => html`<div class="row" key=${kind}>
          <span class=${`row-icon${sources[kind]?.enabled ? " luz" : ""}`}><${Icon} name=${icon} /></span>
          <span class="row-text">
            <b>${t(`bill.src_${kind}`)}</b>
            <small class=${sources[kind]?.error ? "bad" : ""}>${sourceText(kind, sources[kind])}</small>
          </span>
        </div>`,
      )}
    </div>
  </section>`;
}
