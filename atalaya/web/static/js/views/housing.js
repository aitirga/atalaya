// Private statement. Never feed an import response to store.split or the household totals.
import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Sheet } from "../sheet.js";
import { Icon } from "../icons.js";
import { effectiveLang, store } from "../store.js";
import { t } from "../i18n.js";

async function request(method, file, revision, replace = false) {
  const response = await fetch("api/split/housing" + (replace ? "?replace=yes" : ""), {
    method, body: file, cache: "no-store",
    headers: {
      ...(revision && { "If-Match": `"${revision}"` }),
      ...(method === "PATCH" && { "Content-Type": "application/json" }),
    },
  });
  const result = await response.json().catch(() => null);
  if (!response.ok || !result?.revision) throw new Error(result?.error || response.statusText);
  return result;
}

export function Housing() {
  const allowed = !store.guest && (store.mode === "demo"
    ? ["127.0.0.1", "localhost"].includes(location.hostname) : store.viewer.everyone);
  return allowed && html`<${Statement} />`;
}

function Statement() {
  const picker = useRef(null);
  const card = useRef(null);
  const [saved, setSaved] = useState(null);
  const [editor, setEditor] = useState(null);
  const [preview, setPreview] = useState(null);
  const [busy, setBusy] = useState(false);
  const [readError, setReadError] = useState("");
  const [error, setError] = useState("");
  const en = effectiveLang() === "en";
  const locale = en ? "en-GB" : "es-ES";
  const euro = new Intl.NumberFormat(locale, { style: "currency", currency: "EUR", useGrouping: "always", minimumFractionDigits: 0 });
  const money = cents => euro.format(cents / 100);
  const date = value => new Date(value).toLocaleDateString(locale, { dateStyle: "medium" });
  useEffect(() => {
    const reveal = () => {
      if (location.hash !== "#/compra/gastos/hipoteca") return;
      card.current.open = true;
      requestAnimationFrame(() => card.current?.scrollIntoView({ block: "center" }));
    };
    if (saved) reveal();
    window.addEventListener("hashchange", reveal);
    return () => window.removeEventListener("hashchange", reveal);
  }, [!!saved]);

  useEffect(() => {
    if (busy || preview || editor) return;
    let active = true;
    const refresh = () => {
      if (document.hidden) return;
      request("GET").then(result => {
        if (!active) return;
        setReadError("");
        setSaved(result);
      }).catch(e => { if (active) setReadError(e.message); });
    };
    if (!saved) refresh();
    window.addEventListener("online", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      active = false;
      window.removeEventListener("online", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [busy, preview, editor]);

  async function load(file, confirm = false) {
    if (!file || busy) return;
    setError("");
    setBusy(true);
    try {
      if (confirm) {
        const edited = saved.statement?.edited;
        if (edited && !window.confirm(en ? "Replace all edits and payments recorded here with the CSV?" :
          "¿Sustituir todos los gastos, cambios y pagos registrados aquí por los del CSV?")) return;
        setSaved(await request("PUT", file, preview.revision, edited));
        setReadError("");
        setPreview(null);
      } else {
        const result = await request("POST", file);
        if (result.revision !== saved.revision) throw new Error(en ? "Reopen Expenses to refresh." : "Vuelve a abrir Gastos para actualizar el saldo.");
        setPreview({ ...result, file });
      }
    } catch (e) {
      setError(e.message);
    } finally {
      setBusy(false);
    }
  }

  const data = (preview || saved)?.statement;
  const [from, to] = data ? [...data.members].sort((a, b) => a.balance - b.balance) : [];
  const balance = !data ? "" : to.balance ? t("split.owes", { from: from.name, to: to.name }) : t("split.even_pill");
  const transfers = !!from?.transfers;
  const previewLabel = en ? "Preview" : "Vista previa";
  return html`<details ref=${card} class="card housing" aria-busy=${String(busy || !!preview)}>
    <summary>
      <span class="row-icon"><${Icon} name="home" /></span>
      <span><b>${en ? "Mortgage" : "Hipoteca"} · Settle Up</b>
        <small>${balance || (en ? "Separate statement" : "Cuenta independiente")}</small>
      </span>
      ${data && html`<span class="housing-amount">
        <strong>${money(to.balance)}</strong>
        <small>${preview ? previewLabel : date(data.rows[0].date)}</small>
      </span>`}
      <${Icon} name="down" />
    </summary>
    <div class="housing-body">
      ${preview && html`<b>${previewLabel} · ${preview.file.name}</b>`}
      ${data && html`
        <small>${en ? "Last entry" : "Último apunte"} · ${date(data.rows[0].date)}</small>
        <table>
          <thead><tr><th></th>${data.members.map(m => html`<th>${m.name}</th>`)}</tr></thead>
          <tbody>
            <tr><th>${en ? "Paid" : "Pagó"}</th>${data.members.map(m => html`<td>${money(m.paid)}</td>`)}</tr>
            <tr><th>${en ? "Share" : "Su parte"}</th>${data.members.map(m => html`<td>${money(m.share)}</td>`)}</tr>
            ${transfers && html`<tr><th>${en ? "Net sent" : "Envío neto"}</th>${data.members.map(m => html`<td>${money(m.transfers)}</td>`)}</tr>`}
            <tr><th>${en ? "Balance" : "Saldo"}</th>${data.members.map(m => html`<td>${money(m.balance)}</td>`)}</tr>
          </tbody>
        </table>
        ${!preview && html`<div class="housing-actions">
          <button type="button" class="btn small primary" onClick=${() => setEditor({type: "expense", payer: data.members[0].name})}>
            <${Icon} name="plus" />${t("split.add")}
          </button>
          <button type="button" class="btn small" onClick=${() => setEditor({type: "transfer", payer: from.name})}>
            <${Icon} name="check" />${en ? "Record payment" : "Registrar pago"}
          </button>
        </div>`}
        <details class="housing-ledger">
          <summary>${t("split.movements")} · ${data.rows.length}<${Icon} name="down" /></summary>
          ${data.rows.map((row, index) => html`<div>
            <span><b>${row.purpose || (row.type === "transfer" ? t("split.kind_transfer") : en ? "No description" : "Sin concepto")}</b>
              <small>${date(row.date)} · ${t("split.paid_by", { who: row.payer })}</small>
            </span>
            <b>${money(row.amount)}</b>
            ${!preview && html`<button type="button" class="btn small" aria-label=${(en ? "Edit " : "Editar ") + (row.purpose || date(row.date))}
              onClick=${() => setEditor({index, type: row.type})}><${Icon} name="pen" /></button>`}
            <small>${Object.entries(row.shares).map(([name, part]) => name + " " + money(part)).join(" · ")}</small>
          </div>`)}
        </details>
      `}
      <small>${en ? "Purchase and home expenses from Settle Up. Excluded from daily expenses." : "Compra y gastos de la vivienda según Settle Up. Quedan fuera del saldo diario."}</small>
      ${(error || readError) && html`<small role="alert">${error || readError}</small>`}
      <div class="housing-actions">
        ${preview ? html`
          <button type="button" class="btn small" disabled=${busy} onClick=${() => load(preview.file, true)}>
            ${saved.statement ? (en ? "Replace statement" : "Sustituir cuenta") : t("split.save")}
          </button>
          <button type="button" class="btn small" disabled=${busy} onClick=${() => { setPreview(null); setError(""); }}>${en ? "Cancel" : "Cancelar"}</button>
        ` : saved && html`
          <button type="button" class="btn small" disabled=${busy} onClick=${() => picker.current.click()}>
            <${Icon} name="input" />${en ? "Review new CSV" : "Revisar nuevo CSV"}
          </button>
          <input ref=${picker} type="file" hidden accept=".csv,text/csv,text/plain,application/csv" onChange=${e => {
            load(e.currentTarget.files[0]);
            e.currentTarget.value = "";
          }} />
        `}
      </div>
    </div>
  </details>
  ${editor && html`<${HousingEditor} saved=${saved} editor=${editor} money=${money} en=${en}
    onClose=${() => setEditor(null)} onSaved=${result => { setSaved(result); setEditor(null); setReadError(""); setError(""); }} />`}`;
}

function cents(text) {
  if (!/^\d{1,8}([.,]\d{0,2})?$/.test(text)) return NaN;
  return Math.round(Number(text.replace(",", ".")) * 100);
}

function HousingEditor({ saved, editor, money, en, onClose, onSaved }) {
  const { members, rows } = saved.statement;
  const [a, b] = members;
  const row = rows[editor.index];
  const initialShare = row?.shares[a.name] ?? 0;
  const text = n => (n / 100).toFixed(2).replace(".", en ? "." : ",");
  const [payer, setPayer] = useState(row?.payer ?? editor.payer);
  const [purpose, setPurpose] = useState(row?.purpose || "");
  const [total, setTotal] = useState(row ? text(row.amount) : "");
  const [day, setDay] = useState(row?.date.slice(0, 10) || new Date().toLocaleDateString("sv-SE"));
  const [custom, setCustom] = useState(!!row && initialShare * 2 !== row.amount);
  const [part, setPart] = useState(row ? text(initialShare) : "");
  const [busy, setBusy] = useState(false);
  const [sure, setSure] = useState(false);
  const [error, setError] = useState("");
  const transfer = editor.type === "transfer";
  const amount = cents(total);
  const firstShare = custom ? cents(part) : Math.ceil(amount / 2);
  const valid = day && amount > 0 && (transfer || (firstShare >= 0 && firstShare <= amount));
  const other = payer === a.name ? b.name : a.name;
  const title = en ? "Mortgage" : "Hipoteca";
  const subtitle = transfer ? (en ? "Record payment" : "Registrar pago") : t(row ? "split.sheet_edit" : "split.sheet_new");

  async function save(remove) {
    if (busy || (!remove && !valid)) return;
    if (remove && !sure) return setSure(true);
    setBusy(true);
    setError("");
    try {
      const body = { index: editor.index, type: editor.type, payer, purpose, day, amount, firstShare, delete: remove };
      onSaved(await request("PATCH", JSON.stringify(body), saved.revision));
    } catch (e) {
      setError(e.message);
      setBusy(false);
    }
  }

  const submit = html`<button class="btn small primary split-submit" type="submit" form="housing-form" disabled=${busy || !valid}>
    <${Icon} name="check" />${t("split.save")}
  </button>`;
  return html`<${Sheet} expanded label=${subtitle} title=${title} subtitle=${subtitle} actions=${submit}
      className="split-sheet" onClose=${onClose} beforeClose=${() => !busy}>
    <form class="split-form" id="housing-form" onSubmit=${e => { e.preventDefault(); save(false); }}>
      <label class="split-amount">
        <span>${t("split.amount")}</span>
        <span class="split-amount-input">
          <input type="text" inputmode="decimal" autocomplete="off" placeholder="0,00" value=${total} onInput=${e => setTotal(e.currentTarget.value)} />
          <em>€</em>
        </span>
      </label>
      <label class="gas-field">
        <span>${t("split.purpose")}</span>
        <input type="text" maxlength="200" value=${purpose} onInput=${e => setPurpose(e.currentTarget.value)} />
      </label>
      <div class="split-field">
        <span>${t(transfer ? "split.from" : "split.who_paid")}</span>
        <div class="seg split-kind">
          ${members.map(m => html`<button type="button" aria-pressed=${String(m.name === payer)}
            onClick=${() => setPayer(m.name)}>${m.name}</button>`)}
        </div>
      </div>
      ${transfer ? html`<b>${payer} → ${other} ${amount > 0 ? money(amount) : ""}</b>` : html`
        <div class="split-field">
          <span>${en ? "Split" : "Reparto"}</span>
          <div class="seg split-kind">
            <button type="button" aria-pressed=${String(!custom)} onClick=${() => setCustom(false)}>${t("split.equal")}</button>
            <button type="button" aria-pressed=${String(custom)} onClick=${() => {
              if (!custom && amount > 0) setPart(text(firstShare));
              setCustom(true);
            }}>${t("split.amounts")}</button>
          </div>
          ${custom && html`<label class="gas-field"><span>${a.name} (€)</span>
            <input type="text" inputmode="decimal" value=${part} onInput=${e => setPart(e.currentTarget.value)} />
          </label>`}
          ${valid ? html`<span>${a.name} ${money(firstShare)} · ${b.name} ${money(amount - firstShare)}</span>`
            : custom && html`<small>${en ? "Enter a share between zero and the total." : "Indica una parte entre cero y el importe total."}</small>`}
        </div>
      `}
      <label class="gas-field"><span>${t("split.date")}</span>
        <input type="date" value=${day} onInput=${e => setDay(e.currentTarget.value)} />
      </label>
      ${error && html`<p role="alert">${error}</p>`}
      ${row && rows.length > 1 && html`<div class="split-form-actions">
        <button type="button" class="btn danger" disabled=${busy} onClick=${() => save(true)}>
          <${Icon} name="trash" />${t(sure ? "split.delete_sure" : "split.delete")}
        </button>
      </div>`}
    </form>
  <//>`;
}
