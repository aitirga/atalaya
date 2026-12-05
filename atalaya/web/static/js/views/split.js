// Gastos compartidos: who paid what for whom in the house, who owes whom, and the energy bills to share.
//
// The data is Settle Up's (split.py): amounts and weights are strings, dates are milliseconds, a custom
// split is weights equal to the amounts. It goes out as Settle Up's JSON or as a spreadsheet, and comes
// back in from either export. The energy panel's months (spending.js, gas.js) are offered here as bills
// to share, once each.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { Icon } from "../icons.js";
import { addStrings, num, t } from "../i18n.js";
import { effectiveLang, refresh, store, toast } from "../store.js";
import { Sheet } from "../sheet.js";
import { SectionHead } from "../ui.js";
import { useEnergyBills } from "./spending.js";

// The same as the server's AUTO_CATEGORIES (split.py), which the AI chooses from.
const CATEGORIES = ["🛒", "🍽️", "🏠", "💡", "🔥", "💧", "📶", "📺", "🧽", "🛠️", "🚗", "✈️", "🎉", "🎁", "💊", "👕", "🐾", "📦"];
const SYMBOLS = { EUR: "€", USD: "$", GBP: "£", CHF: "CHF", CZK: "Kč" };
const MONTHS_SHOWN = 3;
// What the import takes. iOS Files greys out whatever `accept` does not name, so a CSV is named by its
// extension and by every type it may arrive as (Numbers and Excel save it as one or another).
const IMPORT_TYPES = ".json,.csv,.txt,application/json,text/csv,text/comma-separated-values,application/csv,text/plain";

addStrings("es", {
  "split.panel": "Gastos",
  "split.loading": "Cargando los gastos compartidos…",
  "split.error": "Gastos compartidos: {error}",
  "split.hint_owed": "Te deben {money}",
  "split.hint_owe": "Debes {money}",
  "split.hint_open": "{n} pagos pendientes",
  "split.hint_one": "1 pago pendiente",
  "split.hint_even": "Todo saldado",
  "split.hint_new": "Repartir gastos",
  "split.month_spent": "Gastado este mes",
  "split.month_sub": "{n} gastos · {last} el mes pasado",
  "split.month_sub_one": "1 gasto · {last} el mes pasado",
  "split.balances": "Saldos",
  "split.kicker": "Cuentas entre vosotros",
  "split.owes": "{from} le debe a {to}",
  "split.owes_you": "{who} te debe",
  "split.you_owe": "Le debes a {who}",
  "split.even_title": "Estáis en paz",
  "split.even_pill": "En paz",
  "split.more_debts": "y {n} pagos más, abajo",
  "split.more_debt": "y 1 pago más, abajo",
  "split.settle_amount": "Saldar {money}",
  "split.stat_month": "Este mes",
  "split.stat_total": "En total",
  "split.stat_total_sub": "{n} gastos desde {since}",
  "split.stat_avg": "Al mes",
  "split.stat_avg_sub": "de media en {n} meses",
  "split.ai_picking": "La IA está eligiendo el icono",
  "split.ai_picked": "Icono elegido por la IA",
  "split.ai_hint": "Si no eliges ninguna, la IA la pone sola al guardar.",
  "split.even": "en paz",
  "split.add": "Añadir gasto",
  "split.settle": "Para saldar",
  "split.settle_hint": "los menos pagos posibles",
  "split.settle_none": "Nadie debe nada a nadie.",
  "split.pays": "paga a",
  "split.settle_btn": "Saldar",
  "split.energy": "De la energía",
  "split.energy_hint": "lo que mide Atalaya: ajústalo a la factura",
  "split.energy_power": "Luz de {month}",
  "split.energy_gas": "Gas de {month}",
  "split.energy_measured": "≈ {money} medido",
  "split.energy_done": "Repartido",
  "split.energy_share": "Repartir",
  "split.movements": "Movimientos",
  "split.movements_none": "Aún no hay gastos. Añade el primero, o importa un grupo de Settle Up.",
  "split.paid_by": "Pagó {who}",
  "split.for_all": "para todos",
  "split.for_some": "para {who}",
  "split.transfer": "{from} pagó a {to}",
  "split.older": "Ver meses anteriores ({n})",
  "split.you": "tú",
  "split.effect_plus": "te deben {money}",
  "split.effect_minus": "debes {money}",
  "split.members": "Quién comparte",
  "split.members_empty": "¿Quién comparte gastos en casa? Añade a cada persona; los nombres de Home Assistant están a un toque.",
  "split.member_add": "Añadir",
  "split.member_name": "Nombre",
  "split.member_inactive": "fuera de los gastos nuevos",
  "split.member_remove": "Quitar",
  "split.member_on": "Incluir en los gastos nuevos",
  "split.member_off": "Dejar fuera de los gastos nuevos",
  "split.data": "Datos y Settle Up",
  "split.export_json": "Exportar para Settle Up",
  "split.export_csv": "Exportar hoja de cálculo",
  "split.import": "Importar (Settle Up o CSV)",
  "split.data_note":
    "La exportación sigue el formato de datos de Settle Up (miembros, movimientos y deudas con sus mismos campos), y se vuelve a importar aquí sin duplicar nada. La hoja de cálculo tiene una fila por movimiento y una columna por persona que suma su saldo. Se importa un JSON de Settle Up o cualquier CSV con columnas de importe, quién pagó y para quién (y, si las tiene, fecha, concepto, categoría, moneda y reparto); importar el mismo archivo dos veces no duplica nada.",
  "split.imported": "Importados {n} movimientos ({fresh} nuevos)",
  "split.sheet_new": "Nuevo gasto",
  "split.sheet_edit": "Gasto",
  "split.sheet_transfer": "Pago entre personas",
  "split.kind_expense": "Gasto",
  "split.kind_transfer": "Pago",
  "split.amount": "Importe",
  "split.purpose": "Concepto",
  "split.purpose_ph": "Compra, alquiler, luz…",
  "split.category": "Categoría",
  "split.who_paid": "Pagó",
  "split.from": "De",
  "split.to": "A",
  "split.for_whom": "Para quién",
  "split.equal": "A partes iguales",
  "split.amounts": "Por importes",
  "split.each": "{money} cada uno",
  "split.left": "Faltan {money}",
  "split.over": "Sobran {money}",
  "split.date": "Fecha",
  "split.save": "Guardar",
  "split.delete": "Borrar",
  "split.delete_sure": "¿Borrar? Toca otra vez",
  "split.saved": "Guardado",
  "split.complex": "Este movimiento tiene un reparto de Settle Up que aquí no se edita: puedes cambiar el concepto, la categoría y la fecha.",
});
addStrings("en", {
  "split.panel": "Expenses",
  "split.loading": "Loading the shared expenses…",
  "split.error": "Shared expenses: {error}",
  "split.hint_owed": "You are owed {money}",
  "split.hint_owe": "You owe {money}",
  "split.hint_open": "{n} payments to settle",
  "split.hint_one": "1 payment to settle",
  "split.hint_even": "All settled",
  "split.hint_new": "Split expenses",
  "split.month_spent": "Spent this month",
  "split.month_sub": "{n} expenses · {last} last month",
  "split.month_sub_one": "1 expense · {last} last month",
  "split.balances": "Balances",
  "split.kicker": "Between you",
  "split.owes": "{from} owes {to}",
  "split.owes_you": "{who} owes you",
  "split.you_owe": "You owe {who}",
  "split.even_title": "You are all square",
  "split.even_pill": "Square",
  "split.more_debts": "and {n} more payments, below",
  "split.more_debt": "and 1 more payment, below",
  "split.settle_amount": "Settle {money}",
  "split.stat_month": "This month",
  "split.stat_total": "In total",
  "split.stat_total_sub": "{n} expenses since {since}",
  "split.stat_avg": "A month",
  "split.stat_avg_sub": "on average over {n} months",
  "split.ai_picking": "The AI is choosing the icon",
  "split.ai_picked": "Icon chosen by the AI",
  "split.ai_hint": "If you choose none, the AI picks one after saving.",
  "split.even": "settled",
  "split.add": "Add expense",
  "split.settle": "To settle",
  "split.settle_hint": "the fewest payments",
  "split.settle_none": "Nobody owes anybody anything.",
  "split.pays": "pays",
  "split.settle_btn": "Settle",
  "split.energy": "From the energy",
  "split.energy_hint": "what Atalaya measures: match it to the bill",
  "split.energy_power": "Electricity, {month}",
  "split.energy_gas": "Gas, {month}",
  "split.energy_measured": "≈ {money} measured",
  "split.energy_done": "Shared",
  "split.energy_share": "Share",
  "split.movements": "Activity",
  "split.movements_none": "No expenses yet. Add the first, or import a Settle Up group.",
  "split.paid_by": "{who} paid",
  "split.for_all": "for everyone",
  "split.for_some": "for {who}",
  "split.transfer": "{from} paid {to}",
  "split.older": "Earlier months ({n})",
  "split.you": "you",
  "split.effect_plus": "you are owed {money}",
  "split.effect_minus": "you owe {money}",
  "split.members": "Who shares",
  "split.members_empty": "Who shares expenses at home? Add each person; Home Assistant's names are one tap away.",
  "split.member_add": "Add",
  "split.member_name": "Name",
  "split.member_inactive": "left out of new expenses",
  "split.member_remove": "Remove",
  "split.member_on": "Include in new expenses",
  "split.member_off": "Leave out of new expenses",
  "split.data": "Data and Settle Up",
  "split.export_json": "Export for Settle Up",
  "split.export_csv": "Export spreadsheet",
  "split.import": "Import (Settle Up or CSV)",
  "split.data_note":
    "The export follows Settle Up's data format (members, transactions and debts with its own fields), and imports back here without duplicating anything. The spreadsheet has a row per transaction and a column per person that adds up to their balance. You can import a Settle Up JSON or any CSV with columns for the amount, who paid and for whom (and, if it has them, date, description, category, currency and split); importing the same file twice adds nothing.",
  "split.imported": "Imported {n} transactions ({fresh} new)",
  "split.sheet_new": "New expense",
  "split.sheet_edit": "Expense",
  "split.sheet_transfer": "Payment between people",
  "split.kind_expense": "Expense",
  "split.kind_transfer": "Payment",
  "split.amount": "Amount",
  "split.purpose": "What for",
  "split.purpose_ph": "Groceries, rent, electricity…",
  "split.category": "Category",
  "split.who_paid": "Paid by",
  "split.from": "From",
  "split.to": "To",
  "split.for_whom": "For whom",
  "split.equal": "Equally",
  "split.amounts": "By amounts",
  "split.each": "{money} each",
  "split.left": "{money} left",
  "split.over": "{money} too much",
  "split.date": "Date",
  "split.save": "Save",
  "split.delete": "Delete",
  "split.delete_sure": "Delete? Tap again",
  "split.saved": "Saved",
  "split.complex": "This transaction has a Settle Up split that cannot be edited here: you can change what it was for, its category and date.",
});

// -- the data -------------------------------------------------------------------------------------

async function send(path, method, body, raw = false) {
  const response = await fetch(path, {
    method,
    headers: { "Content-Type": "application/json" },
    body: body == null ? undefined : raw ? body : JSON.stringify(body),
  });
  const answer = await response.json().catch(() => ({}));
  if (!response.ok || answer.ok === false) throw new Error(answer.error || response.statusText);
  store.split = answer; // the server answers with the whole group; the WebSocket brings it to the other pages
  refresh();
  return answer;
}

/** The group, loaded once and kept live over the WebSocket (store.js). */
export function useSplit() {
  const [error, setError] = useState(null);
  useEffect(() => {
    if (store.split) return;
    getJson("api/split").then(
      (answer) => {
        store.split = answer;
        refresh();
      },
      (failure) => setError(String(failure.message || failure)),
    );
  }, []);
  return { split: store.split, error };
}

const amountOf = (tx) => tx.items.reduce((sum, item) => sum + Number(item.amount), 0);
const inGroup = (tx, currency) => (tx.currencyCode === currency ? 1 : 1 / Number(tx.exchangeRates?.[currency] || 1));

export function moneyIn(currency) {
  const symbol = SYMBOLS[currency] || currency;
  return (value) => (value == null ? "–" : `${num(value, Math.abs(value) >= 1000 ? 0 : 2)} ${symbol}`);
}

/** The member this device's person is, by name (Home Assistant's person and the member share it). */
export function meIn(split) {
  const person = store.viewer?.person && store.states[store.viewer.person];
  const name = (person?.a?.friendly_name || "").trim().toLowerCase();
  return name ? split.members.find((member) => member.name.trim().toLowerCase() === name) || null : null;
}

/** The line under the panel's name in the switch. */
export function splitHint(split) {
  if (!split) return "";
  if (!split.members.length) return t("split.hint_new");
  const money = moneyIn(split.currency);
  const me = meIn(split);
  const mine = me ? Number(me.balance) : 0;
  if (me && mine >= 0.01) return t("split.hint_owed", { money: money(mine) });
  if (me && mine <= -0.01) return t("split.hint_owe", { money: money(-mine) });
  const n = split.debts.length;
  return n === 0 ? t("split.hint_even") : n === 1 ? t("split.hint_one") : t("split.hint_open", { n });
}

const monthKey = (ms) => {
  const date = new Date(ms);
  return `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}`;
};
const monthName = (key, withYear = false) =>
  new Date(`${key}-15T12:00:00`).toLocaleDateString(effectiveLang(), withYear ? { month: "long", year: "numeric" } : { month: "long" });
const initials = (name) =>
  name
    .split(/\s+/)
    .filter(Boolean)
    .slice(0, 2)
    .map((part) => part[0].toUpperCase())
    .join("");
const offset = () => {
  const minutes = -new Date().getTimezoneOffset();
  const abs = Math.abs(minutes);
  return `${minutes < 0 ? "-" : "+"}${String(Math.floor(abs / 60)).padStart(2, "0")}:${String(abs % 60).padStart(2, "0")}`;
};
const parseAmount = (text) => Number(String(text).replace(/\s/g, "").replace(/\.(?=\d{3}(\D|$))/g, "").replace(",", "."));
const plain = (value) => String(Math.round(value * 100) / 100);
const localDay = (ms) => {
  const date = new Date(ms);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 10);
};

function Avatar({ member, small, big }) {
  const hue = [...member.id].reduce((sum, c) => (sum * 31 + c.charCodeAt(0)) % 3600, 7) % 360;
  return html`<span class=${`split-avatar${small ? " small" : ""}${big ? " big" : ""}`} style=${`--hue:${hue}`} title=${member.name}>${initials(member.name)}</span>`;
}

// -- the panel ------------------------------------------------------------------------------------

/** All the expenses, this month's and last month's, in the group's currency. */
function totals(split) {
  const now = Date.now();
  const thisMonth = monthKey(now);
  const last = new Date(now);
  last.setDate(1);
  last.setMonth(last.getMonth() - 1);
  const lastMonth = monthKey(last.getTime());
  const out = { month: 0, monthCount: 0, last: 0, total: 0, count: 0, first: null };
  for (const tx of split.transactions) {
    if (tx.type !== "expense") continue;
    const value = amountOf(tx) * inGroup(tx, split.currency);
    const key = monthKey(tx.dateTime);
    out.total += value;
    out.count += 1;
    if (out.first == null || tx.dateTime < out.first) out.first = tx.dateTime;
    if (key === thisMonth) {
      out.month += value;
      out.monthCount += 1;
    } else if (key === lastMonth) out.last += value;
  }
  const start = out.first != null ? new Date(out.first) : new Date(now);
  const today = new Date(now);
  out.months = Math.max(1, (today.getFullYear() - start.getFullYear()) * 12 + today.getMonth() - start.getMonth() + 1);
  return out;
}

/**
 * The hero says one thing big: who owes whom, and how much. The two people face each other and the
 * money flows along the line between them, towards whoever is owed. What was spent comes after, small.
 */
function Hero({ split, money, onAdd, onSettle }) {
  const byId = Object.fromEntries(split.members.map((member) => [member.id, member]));
  const me = meIn(split);
  const debts = [...split.debts].sort((a, b) => Number(b.amount) - Number(a.amount));
  const debt = debts[0];
  const sum = totals(split);
  const people = split.members.filter((member) => member.active);
  const from = debt ? byId[debt.from] || { id: debt.from, name: "?" } : people[0];
  const to = debt ? byId[debt.to] || { id: debt.to, name: "?" } : people[1];
  const title = !debt
    ? t("split.even_title")
    : me?.id === debt.to
      ? t("split.owes_you", { who: from.name })
      : me?.id === debt.from
        ? t("split.you_owe", { who: to.name })
        : t("split.owes", { from: from.name, to: to.name });
  const since = sum.first != null ? new Date(sum.first).toLocaleDateString(effectiveLang(), { month: "short", year: "numeric" }) : "";
  const person = (member, side) =>
    member &&
    html`<div class=${`owe-person ${side}`}>
      <${Avatar} member=${member} big />
      <b>${member.name}${me?.id === member.id && html`<small> · ${t("split.you")}</small>`}</b>
      <small>${Math.abs(Number(member.balance)) < 0.01 ? t("split.even") : `${Number(member.balance) > 0 ? "+" : "−"}${money(Math.abs(Number(member.balance)))}`}</small>
    </div>`;
  return html`<section class=${`split-hero${debt ? "" : " even"}`}>
    <div class="owe-top">
      <span class="owe-kicker"><${Icon} name="users" />${t("split.kicker")}</span>
      ${debts.length > 1 && html`<span class="owe-more">${t(debts.length === 2 ? "split.more_debt" : "split.more_debts", { n: debts.length - 1 })}</span>`}
    </div>
    <h2 class="owe-title">${title}</h2>
    ${debt && html`<span class="owe-amount-top" key=${debt.amount}>${money(Number(debt.amount))}</span>`}
    ${from &&
    to &&
    html`<div class="owe-flow">
      ${person(from, "from")}
      <div class="owe-track" aria-hidden="true">
        <i class="owe-line"></i>
        <span class="owe-amount" key=${debt ? debt.amount : "even"}>${debt ? money(Number(debt.amount)) : html`<${Icon} name="check" />${t("split.even_pill")}`}</span>
        ${debt && html`<i class="owe-arrow"><${Icon} name="chevron" /></i>`}
      </div>
      ${person(to, "to")}
    </div>`}
    <div class="owe-actions">
      ${debt &&
      html`<button type="button" class="owe-btn primary" onClick=${() => onSettle(debt)}>
        <${Icon} name="check" /><span>${t("split.settle_amount", { money: money(Number(debt.amount)) })}</span>
      </button>`}
      <button type="button" class="owe-btn" onClick=${onAdd}><${Icon} name="plus" /><span>${t("split.add")}</span></button>
    </div>
    <div class="owe-stats">
      <div>
        <small>${t("split.stat_month")}</small>
        <b>${money(sum.month)}</b>
        <span>${t(sum.monthCount === 1 ? "split.month_sub_one" : "split.month_sub", { n: sum.monthCount, last: money(sum.last) })}</span>
      </div>
      <div>
        <small>${t("split.stat_total")}</small>
        <b>${money(sum.total)}</b>
        <span>${since ? t("split.stat_total_sub", { n: num(sum.count), since }) : "–"}</span>
      </div>
      <div>
        <small>${t("split.stat_avg")}</small>
        <b>${money(sum.total / sum.months)}</b>
        <span>${t("split.stat_avg_sub", { n: num(sum.months) })}</span>
      </div>
    </div>
  </section>`;
}

function Debts({ split, money, onSettle }) {
  const byId = Object.fromEntries(split.members.map((member) => [member.id, member]));
  return html`<section>
    <${SectionHead} title=${t("split.settle")} count=${split.debts.length ? t("split.settle_hint") : null} />
    ${split.debts.length
      ? html`<div class="split-debts">
          ${split.debts.map((debt) => {
            const from = byId[debt.from] || { id: debt.from, name: "?" };
            const to = byId[debt.to] || { id: debt.to, name: "?" };
            return html`<div class="card split-debt" key=${`${debt.from}>${debt.to}`}>
              <div class="split-debt-who">
                <${Avatar} member=${from} />
                <span class="split-debt-arrow"><${Icon} name="chevron" /></span>
                <${Avatar} member=${to} />
              </div>
              <div class="split-debt-text">
                <span><b>${from.name}</b> ${t("split.pays")} <b>${to.name}</b></span>
                <strong>${money(Number(debt.amount))}</strong>
              </div>
              <button type="button" class="btn small" onClick=${() => onSettle(debt)}><${Icon} name="check" /><span>${t("split.settle_btn")}</span></button>
            </div>`;
          })}
        </div>`
      : html`<div class="card split-even"><${Icon} name="check" /><span>${t("split.settle_none")}</span></div>`}
  </section>`;
}

/** Last month's electricity and gas, as Atalaya measured them, to share once each. */
export function energyBills(energy) {
  if (!energy) return [];
  const last = new Date();
  last.setDate(1);
  last.setMonth(last.getMonth() - 1);
  const month = monthKey(last.getTime());
  const bills = [];
  if (energy.power != null && energy.power > 0.5) bills.push({ kind: "electricity", month, amount: energy.power, category: "💡" });
  if (energy.gas != null && energy.gas > 0.5) bills.push({ kind: "gas", month, amount: energy.gas, category: "🔥" });
  return bills;
}

function EnergyBills({ split, energy, money, onShare }) {
  const bills = energyBills(energy);
  if (!bills.length || !split.members.length) return null;
  const shared = (bill) => split.transactions.find((tx) => tx.origin?.kind === bill.kind && tx.origin?.month === bill.month);
  return html`<section>
    <${SectionHead} title=${t("split.energy")} count=${t("split.energy_hint")} />
    <div class="card rows split-energy">
      ${bills.map((bill) => {
        const done = shared(bill);
        const title = t(bill.kind === "gas" ? "split.energy_gas" : "split.energy_power", { month: monthName(bill.month) });
        return html`<div class=${`row${done ? " dim" : ""}`} key=${bill.kind}>
          <span class=${`row-icon split-cat ${bill.kind}`}>${bill.category}</span>
          <span class="row-text">
            <b>${title}</b>
            <small>${done ? `${t("split.energy_done")} · ${money(amountOf(done))}` : t("split.energy_measured", { money: money(bill.amount) })}</small>
          </span>
          <span class="row-end">
            ${done
              ? html`<span class="tag ok"><${Icon} name="check" />${t("split.energy_done")}</span>`
              : html`<button type="button" class="btn small primary" onClick=${() => onShare({ ...bill, purpose: title })}>${t("split.energy_share")}</button>`}
          </span>
        </div>`;
      })}
    </div>
  </section>`;
}

function Movements({ split, money, onOpen }) {
  const [all, setAll] = useState(false);
  const byId = Object.fromEntries(split.members.map((member) => [member.id, member]));
  const name = (id) => byId[id]?.name || "?";
  const me = meIn(split);
  const activeIds = split.members.filter((member) => member.active).map((member) => member.id);
  const months = [];
  for (const tx of split.transactions) {
    const key = monthKey(tx.dateTime);
    if (months[months.length - 1]?.key !== key) months.push({ key, items: [] });
    months[months.length - 1].items.push(tx);
  }
  const shown = all ? months : months.slice(0, MONTHS_SHOWN);
  const hidden = months.slice(shown.length).reduce((sum, month) => sum + month.items.length, 0);
  return html`<section>
    <${SectionHead} title=${t("split.movements")} count=${split.transactions.length || null} />
    ${!split.transactions.length && html`<div class="card empty">${t("split.movements_none")}</div>`}
    ${shown.map((month) => {
      const total = month.items.filter((tx) => tx.type === "expense").reduce((sum, tx) => sum + amountOf(tx) * inGroup(tx, split.currency), 0);
      return html`<div class="card rows split-month" key=${month.key}>
        <div class="rows-title split-month-head"><span>${monthName(month.key, true)}</span><span>${money(total)}</span></div>
        ${month.items.map((tx) => {
          const total = amountOf(tx);
          const payers = tx.whoPaid.map((p) => name(p.memberId)).join(", ");
          const forIds = [...new Set(tx.items.flatMap((item) => item.forWhom.filter((p) => Number(p.weight) > 0).map((p) => p.memberId)))];
          const everyone = activeIds.length > 1 && activeIds.every((id) => forIds.includes(id)) && forIds.length === activeIds.length;
          const line =
            tx.type === "transfer"
              ? t("split.transfer", { from: payers, to: forIds.map(name).join(", ") })
              : `${t("split.paid_by", { who: payers })} · ${everyone ? t("split.for_all") : t("split.for_some", { who: forIds.map(name).join(", ") })}`;
          const when = new Date(tx.dateTime).toLocaleDateString(effectiveLang(), { day: "numeric", month: "short" });
          return html`<button type="button" class=${`row split-tx${tx.type === "transfer" ? " transfer" : ""}`} key=${tx.id} onClick=${() => onOpen(tx)}>
            <${CategoryIcon} tx=${tx} ai=${split.ai} />
            <span class="row-text">
              <b>${tx.type === "transfer" ? line : tx.purpose || t("split.kind_expense")}</b>
              <small>${tx.type === "transfer" ? when : `${when} · ${line}`}</small>
            </span>
            <span class="split-tx-end">
              <b>${money(total * inGroup(tx, split.currency))}</b>
              ${me && tx.type !== "transfer" && html`<${MyEffect} tx=${tx} me=${me} money=${money} currency=${split.currency} />`}
            </span>
          </button>`;
        })}
      </div>`;
    })}
    ${hidden > 0 && html`<button type="button" class="btn small split-older" onClick=${() => setAll(true)}>${t("split.older", { n: hidden })}</button>`}
  </section>`;
}

/** "🍲 Food" (Settle Up's category with its name) as "🍲". */
const emojiOf = (category) => (category || "").split(" ")[0];

/** A movement's icon: its category, the AI's (marked with a spark, and popping in when it arrives), or the
 *  AI still choosing it. */
function CategoryIcon({ tx, ai }) {
  if (tx.type === "transfer") return html`<span class="row-icon split-cat"><${Icon} name="repeat" /></span>`;
  if (!tx.category && ai) {
    return html`<span class="row-icon split-cat picking" title=${t("split.ai_picking")} aria-label=${t("split.ai_picking")}><${Icon} name="sparkles" /></span>`;
  }
  const auto = !!tx.categoryAuto;
  return html`<span class=${`row-icon split-cat${auto ? " auto" : ""}`} key=${tx.category} title=${auto ? t("split.ai_picked") : null}>
    ${emojiOf(tx.category) || "🧾"}${auto && html`<i class="split-ai"><${Icon} name="sparkles" /></i>`}
  </span>`;
}

/** What a transaction did to this device's person: + they are owed, − they owe. Rounded like the server. */
function MyEffect({ tx, me, money, currency }) {
  const rate = inGroup(tx, currency);
  const share = (amount, parties) => {
    const total = parties.reduce((sum, p) => sum + Number(p.weight), 0);
    const mine = parties.find((p) => p.memberId === me.id);
    return mine && total > 0 ? (amount * Number(mine.weight)) / total : 0;
  };
  const value = share(amountOf(tx) * rate, tx.whoPaid) - tx.items.reduce((sum, item) => sum + share(Number(item.amount) * rate, item.forWhom), 0);
  if (Math.abs(value) < 0.005) return null;
  return html`<small class=${value > 0 ? "plus" : "minus"}>${t(value > 0 ? "split.effect_plus" : "split.effect_minus", { money: money(Math.abs(value)) })}</small>`;
}

function Members({ split }) {
  const [name, setName] = useState("");
  const taken = new Set(split.members.map((member) => member.name.trim().toLowerCase()));
  const people = Object.entries(store.states)
    .filter(([id]) => id.startsWith("person."))
    .map(([, state]) => (state.a?.friendly_name || "").trim())
    .filter((person) => person && !taken.has(person.toLowerCase()));
  const add = async (who) => {
    try {
      await send("api/split/members", "POST", { name: who });
      setName("");
    } catch (error) {
      toast(t("split.error", { error: error.message }));
    }
  };
  const change = (member, values) =>
    send(`api/split/members/${encodeURIComponent(member.id)}`, "PUT", values).catch((error) => toast(t("split.error", { error: error.message })));
  const remove = (member) =>
    send(`api/split/members/${encodeURIComponent(member.id)}`, "DELETE").catch((error) => toast(t("split.error", { error: error.message })));
  return html`<section>
    <${SectionHead} title=${t("split.members")} count=${split.members.length || null} />
    <div class="card split-members">
      ${!split.members.length && html`<p class="split-members-empty">${t("split.members_empty")}</p>`}
      ${split.members.length > 0 &&
      html`<div class="split-chips">
        ${split.members.map(
          (member) => html`<span class=${`split-chip${member.active ? "" : " off"}`} key=${member.id} title=${member.active ? "" : t("split.member_inactive")}>
            <${Avatar} member=${member} small />
            <span>${member.name}</span>
            <button
              type="button"
              class="split-chip-x"
              aria-label=${t(member.active ? "split.member_off" : "split.member_on")}
              title=${t(member.active ? "split.member_off" : "split.member_on")}
              onClick=${() => change(member, { active: !member.active })}
            >
              <${Icon} name=${member.active ? "minus" : "plus"} />
            </button>
            ${!member.active &&
            Math.abs(Number(member.balance)) < 0.01 &&
            html`<button type="button" class="split-chip-x" aria-label=${t("split.member_remove")} title=${t("split.member_remove")} onClick=${() => remove(member)}>
              <${Icon} name="x" />
            </button>`}
          </span>`,
        )}
      </div>`}
      <form
        class="split-member-add"
        onSubmit=${(event) => {
          event.preventDefault();
          if (name.trim()) add(name.trim());
        }}
      >
        <input type="text" placeholder=${t("split.member_name")} value=${name} maxlength="60" onInput=${(event) => setName(event.currentTarget.value)} />
        <button type="submit" class="btn small" disabled=${!name.trim()}><${Icon} name="plus" /><span>${t("split.member_add")}</span></button>
      </form>
      ${people.length > 0 &&
      html`<div class="split-chips suggest">
        ${people.map((person) => html`<button type="button" class="split-chip add" key=${person} onClick=${() => add(person)}><${Icon} name="plus" /><span>${person}</span></button>`)}
      </div>`}
    </div>
  </section>`;
}

function DataTools() {
  const onImport = async (event) => {
    const file = event.currentTarget.files?.[0];
    event.currentTarget.value = "";
    if (!file) return;
    try {
      const answer = await send(`api/split/import?tz=${-new Date().getTimezoneOffset()}`, "POST", await file.text(), true);
      toast(t("split.imported", { n: answer.result.transactions, fresh: answer.result.new }));
    } catch (error) {
      toast(t("split.error", { error: error.message }));
    }
  };
  return html`<details class="split-data">
    <summary><${Icon} name="share" /><span>${t("split.data")}</span></summary>
    <div class="split-data-actions">
      <a class="btn small" href="api/split/export.json" download><${Icon} name="share" /><span>${t("split.export_json")}</span></a>
      <a class="btn small" href="api/split/export.csv" download><${Icon} name="grid" /><span>${t("split.export_csv")}</span></a>
      <label class="btn small">
        <${Icon} name="input" /><span>${t("split.import")}</span>
        <input type="file" accept=${IMPORT_TYPES} hidden onChange=${onImport} />
      </label>
    </div>
    <p class="spend-note">${t("split.data_note")}</p>
  </details>`;
}

// -- adding and changing --------------------------------------------------------------------------

const simple = (tx) => !tx || (tx.whoPaid.length === 1 && tx.items.length === 1);

function draftFrom(tx, split, preset) {
  const active = split.members.filter((member) => member.active);
  const me = meIn(split);
  if (tx) {
    const item = tx.items[0];
    const total = amountOf(tx);
    const weight = item.forWhom.reduce((sum, p) => sum + Number(p.weight), 0) || 1;
    // Settle Up writes a custom split as weights equal to the amounts, but any weights will do: shown as amounts.
    const weights = Object.fromEntries(item.forWhom.filter((p) => Number(p.weight) > 0).map((p) => [p.memberId, (Number(item.amount) * Number(p.weight)) / weight]));
    const equal = item.forWhom.every((p) => Number(p.weight) === Number(item.forWhom[0].weight));
    return {
      type: tx.type,
      amount: num(total, 2),
      purpose: tx.purpose || "",
      category: tx.category || "",
      payer: tx.whoPaid[0].memberId,
      to: item.forWhom[0]?.memberId,
      mode: equal ? "equal" : "amounts",
      chosen: Object.keys(weights),
      amounts: equal ? {} : Object.fromEntries(Object.entries(weights).map(([id, value]) => [id, num(value, 2)])),
      day: localDay(tx.dateTime),
      origin: tx.origin || null,
    };
  }
  const payer = me?.active ? me.id : active[0]?.id;
  return {
    type: preset?.type || "expense",
    amount: preset?.amount != null ? num(preset.amount, 2) : "",
    purpose: preset?.purpose || "",
    category: preset?.category || "",
    payer: preset?.from || payer,
    to: preset?.to || active.find((member) => member.id !== payer)?.id,
    mode: "equal",
    chosen: active.filter((member) => Number(member.defaultWeight) > 0).map((member) => member.id),
    amounts: {},
    day: localDay(Date.now()),
    origin: preset?.kind ? { kind: preset.kind, month: preset.month } : null,
  };
}

function TxSheet({ split, tx, preset, onClose }) {
  const [draft, setDraft] = useState(() => draftFrom(tx, split, preset));
  const [busy, setBusy] = useState(false);
  const [sure, setSure] = useState(false);
  const money = moneyIn(split.currency);
  const set = (values) => setDraft((current) => ({ ...current, ...values }));
  const editable = simple(tx);
  const members = split.members.filter((member) => member.active || draft.chosen.includes(member.id) || member.id === draft.payer || member.id === draft.to);
  const total = parseAmount(draft.amount);
  const typed = draft.chosen.reduce((sum, id) => sum + (parseAmount(draft.amounts[id] || "0") || 0), 0);
  const gap = Number.isFinite(total) ? Math.round((total - typed) * 100) / 100 : 0;
  const transfer = draft.type === "transfer";
  const valid =
    Number.isFinite(total) &&
    total !== 0 &&
    (!editable ||
      (transfer
        ? draft.payer && draft.to && draft.payer !== draft.to && total > 0
        : draft.payer && draft.chosen.length > 0 && (draft.mode === "equal" || Math.abs(gap) < 0.005)));

  const save = async (event) => {
    event.preventDefault();
    if (!valid) return;
    const [year, month, day] = draft.day.split("-").map(Number);
    const keepTime = tx ? new Date(tx.dateTime) : new Date();
    const when = new Date(year, month - 1, day, keepTime.getHours(), keepTime.getMinutes()).getTime();
    const forWhom = transfer
      ? [{ memberId: draft.to, weight: "1" }]
      : draft.chosen.map((id) => ({ memberId: id, weight: draft.mode === "equal" ? "1" : plain(parseAmount(draft.amounts[id] || "0") || 0) }));
    const body = {
      ...(tx || { currencyCode: split.currency, exchangeRates: {}, fixedExchangeRate: false, timezone: offset() }),
      type: draft.type,
      purpose: transfer ? "" : draft.purpose.trim(),
      category: transfer ? "" : draft.category,
      dateTime: when,
      ...(editable ? { whoPaid: [{ memberId: draft.payer, weight: "1" }], items: [{ amount: plain(total), forWhom }] } : {}),
      ...(draft.origin ? { origin: draft.origin } : {}),
    };
    delete body.id;
    setBusy(true);
    try {
      await send(tx ? `api/split/transactions/${encodeURIComponent(tx.id)}` : "api/split/transactions", tx ? "PUT" : "POST", body);
      toast(t("split.saved"));
      onClose();
    } catch (error) {
      toast(t("split.error", { error: error.message }));
    } finally {
      setBusy(false);
    }
  };
  const remove = async () => {
    if (!sure) return setSure(true);
    try {
      await send(`api/split/transactions/${encodeURIComponent(tx.id)}`, "DELETE");
      onClose();
    } catch (error) {
      toast(t("split.error", { error: error.message }));
    }
  };

  const pick = (label, value, onPick) => html`<div class="split-field">
    <span>${label}</span>
    <div class="split-pick">
      ${members.map(
        (member) => html`<button type="button" key=${member.id} class="split-pick-one" aria-pressed=${String(member.id === value)} onClick=${() => onPick(member.id)}>
          <${Avatar} member=${member} small /><span>${member.name}</span>
        </button>`,
      )}
    </div>
  </div>`;

  const title = transfer ? t("split.sheet_transfer") : tx ? t("split.sheet_edit") : t("split.sheet_new");
  return html`<${Sheet} label=${title} title=${title} onClose=${onClose} className="split-sheet">
    <form class="split-form" onSubmit=${save}>
      ${editable &&
      html`<div class="seg split-kind" role="group">
        <button type="button" aria-pressed=${String(!transfer)} onClick=${() => set({ type: "expense" })}>${t("split.kind_expense")}</button>
        <button type="button" aria-pressed=${String(transfer)} onClick=${() => set({ type: "transfer" })}>${t("split.kind_transfer")}</button>
      </div>`}
      <label class="split-amount">
        <span>${t("split.amount")}</span>
        <span class="split-amount-input">
          <input
            type="text"
            inputmode="decimal"
            autocomplete="off"
            placeholder="0,00"
            value=${draft.amount}
            disabled=${!editable}
            onInput=${(event) => set({ amount: event.currentTarget.value })}
          />
          <em>${SYMBOLS[split.currency] || split.currency}</em>
        </span>
      </label>
      ${!editable && html`<p class="gas-message">${t("split.complex")}</p>`}
      ${!transfer &&
      html`<label class="gas-field">
          <span>${t("split.purpose")}</span>
          <input type="text" maxlength="200" placeholder=${t("split.purpose_ph")} value=${draft.purpose} onInput=${(event) => set({ purpose: event.currentTarget.value })} />
        </label>
        <div class="split-field">
          <span class="split-field-head">
            ${t("split.category")}
            ${split.ai && !draft.category && html`<small class="split-ai-hint"><${Icon} name="sparkles" />${t("split.ai_hint")}</small>`}
          </span>
          <div class="split-emoji">
            ${CATEGORIES.map(
              (emoji) => html`<button type="button" key=${emoji} aria-pressed=${String(draft.category === emoji)} onClick=${() => set({ category: draft.category === emoji ? "" : emoji })}>
                ${emoji}
              </button>`,
            )}
          </div>
        </div>`}
      ${editable && pick(transfer ? t("split.from") : t("split.who_paid"), draft.payer, (id) => set({ payer: id }))}
      ${editable && transfer && pick(t("split.to"), draft.to, (id) => set({ to: id }))}
      ${editable &&
      !transfer &&
      html`<div class="split-field">
        <span class="split-field-head">
          ${t("split.for_whom")}
          <span class="seg small">
            <button type="button" aria-pressed=${String(draft.mode === "equal")} onClick=${() => set({ mode: "equal" })}>${t("split.equal")}</button>
            <button type="button" aria-pressed=${String(draft.mode === "amounts")} onClick=${() => set({ mode: "amounts" })}>${t("split.amounts")}</button>
          </span>
        </span>
        <div class="split-for">
          ${members.map((member) => {
            const on = draft.chosen.includes(member.id);
            const toggle = () => set({ chosen: on ? draft.chosen.filter((id) => id !== member.id) : [...draft.chosen, member.id] });
            return html`<div class=${`split-for-row${on ? " on" : ""}`} key=${member.id}>
              <button type="button" class="split-for-who" aria-pressed=${String(on)} onClick=${toggle}>
                <span class="split-check"><${Icon} name="check" /></span>
                <${Avatar} member=${member} small />
                <span>${member.name}</span>
              </button>
              ${draft.mode === "equal"
                ? html`<span class="split-for-share">${on && Number.isFinite(total) && draft.chosen.length ? money(total / draft.chosen.length) : ""}</span>`
                : html`<input
                    type="text"
                    inputmode="decimal"
                    placeholder="0,00"
                    disabled=${!on}
                    value=${draft.amounts[member.id] || ""}
                    onInput=${(event) => set({ amounts: { ...draft.amounts, [member.id]: event.currentTarget.value } })}
                  />`}
            </div>`;
          })}
        </div>
        ${draft.mode === "amounts" &&
        Number.isFinite(total) &&
        Math.abs(gap) >= 0.005 &&
        html`<small class="split-gap">${gap > 0 ? t("split.left", { money: money(gap) }) : t("split.over", { money: money(-gap) })}</small>`}
      </div>`}
      <label class="gas-field">
        <span>${t("split.date")}</span>
        <input type="date" value=${draft.day} onInput=${(event) => set({ day: event.currentTarget.value })} />
      </label>
      <div class="split-form-actions">
        ${tx && html`<button type="button" class=${`btn danger${sure ? " arming" : ""}`} onClick=${remove}><${Icon} name="trash" /><span>${sure ? t("split.delete_sure") : t("split.delete")}</span></button>`}
        <span class="grow"></span>
        <button type="submit" class="btn primary" disabled=${busy || !valid}>${t("split.save")}</button>
      </div>
    </form>
  <//>`;
}

/** The panel, in Compra. The energy bills are last month's cost of each, from Gasto's report. */
export function SplitPanel() {
  const { split, error } = useSplit();
  const energy = useEnergyBills();
  const [sheet, setSheet] = useState(null); // { tx } or { preset }
  if (!split) return html`<div class="card empty">${error ? t("split.error", { error }) : t("split.loading")}</div>`;
  const money = moneyIn(split.currency);
  const close = () => setSheet(null);
  const settle = (debt) => setSheet({ preset: { type: "transfer", from: debt.from, to: debt.to, amount: Number(debt.amount) } });
  return html`
    ${split.members.length > 0 && html`<${Hero} split=${split} money=${money} onAdd=${() => setSheet({})} onSettle=${settle} />`}
    ${split.debts.length > 1 && html`<${Debts} split=${split} money=${money} onSettle=${settle} />`}
    <${EnergyBills} split=${split} energy=${energy} money=${money} onShare=${(bill) => setSheet({ preset: bill })} />
    ${split.members.length > 0 && html`<${Movements} split=${split} money=${money} onOpen=${(tx) => setSheet({ tx })} />`}
    <${Members} split=${split} />
    <${DataTools} />
    ${sheet && html`<${TxSheet} split=${split} tx=${sheet.tx} preset=${sheet.preset} onClose=${close} />`}
  `;
}
