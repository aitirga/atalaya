import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { Sheet } from "../sheet.js";
import { store, toast } from "../store.js";

export const canSeeExpenses = () => !store.guest && (store.mode === "demo"
  ? ["localhost", "127.0.0.1"].includes(location.hostname) : store.viewer.everyone);

const api = "api/expenses";
const money = (n) => n.toLocaleString("es-ES", { style: "currency", currency: "EUR" });
const total = (sheet) => sheet.total ?? sheet.items.reduce((v, i) => v + i.amount * i.rate, 0);
const today = () => new Date().toLocaleDateString("sv-SE");
const month = () => new Date().toLocaleDateString("es-ES", { month: "long", year: "numeric" }).replace(/^./, c => c.toUpperCase());
const meta = (...items) => items.filter(Boolean).join(" · ");
const day = (date) => date?.split("-").reverse().slice(0, 2).join("/");
const blankProject = { number: "", project: "", director: "" };
const fresh = (data) => ({ title: month(), date: today(), name: data.name, manager: data.manager, direction: "",
  payment: "EFECTIU", ...blankProject, items: [] });
const icon = (name) => html`<${Icon} name=${name}/>`;
const captions = { EFECTIU: "Dinero propio", VISA: "VISA de empresa" };
const categories = { Hotel: "bed", Comidas: "pot", Transporte: "pin", Material: "box", Combustible: "drop" };

async function request(path = "", method = "GET", data) {
  const file = data instanceof Blob;
  const response = await fetch(api + path, { method, body: file ? data : JSON.stringify(data),
    headers: file || !data ? {} : { "Content-Type": "application/json" }, cache: "no-store" });
  if (!response.ok) throw new Error(response.status === 413 ? "El archivo supera los 12 MB" : (await response.text()).slice(0, 150));
  return response.json();
}

// WebKit can decode the camera's HEIC photos before sending them to the server.
export async function photo(file) {
  if (!/hei[cf]/i.test(file.type + file.name)) return file;
  const img = await createImageBitmap(file);
  const canvas = document.createElement("canvas");
  const scale = Math.min(1, 2100 / Math.max(img.width, img.height));
  canvas.width = img.width * scale;
  canvas.height = img.height * scale;
  canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
  img.close();
  return new Promise(resolve => canvas.toBlob(resolve, "image/jpeg", .91));
}

function Capture({ add, manual, ai, busy }) {
  const [text, setText] = useState("");
  const [drag, setDrag] = useState(false);
  const files = useRef(), camera = useRef();
  const pick = e => { add([...e.target.files]); e.target.value = ""; };
  return html`<div class=${"ex-capture card" + (drag ? " dragging" : "")}
    onDragOver=${e => { e.preventDefault(); setDrag(true); }} onDragLeave=${e => { if (!e.currentTarget.contains(e.relatedTarget)) setDrag(false); }}
    onDrop=${e => { e.preventDefault(); setDrag(false); const files = [...e.dataTransfer.files];
      const description = e.dataTransfer.getData("text/plain").trim();
      if (files.length) add(files);
      else if (description) setText(description.slice(0, 120)); }}>
    <input hidden ref=${camera} type="file" accept="image/*" capture="environment" onChange=${pick}/>
    <input hidden ref=${files} type="file" multiple accept="image/*,application/pdf" onChange=${pick}/>
    <div class="ex-row"><h3>Añadir gasto</h3><small>${icon("sparkles")}${ai ? "Lectura con IA" : "Lectura local"}</small></div>
    <div class="ex-uploads">
      <button class="ex-photo" disabled=${busy} onClick=${() => camera.current.click()}>${icon("camera")} Hacer foto</button>
      <button class="ex-drop" disabled=${busy} onClick=${() => files.current.click()}>
        ${icon("layers")}<span>${busy ? "Subiendo…" : drag ? "Suelta aquí" : "Adjuntar o arrastrar"}<small>Fotos y PDF · 12 MB</small></span>
      </button>
    </div>
    <form class="ex-compose" onSubmit=${async e => { e.preventDefault(); if (text.trim() && await add([text])) setText(""); }}>
      <input aria-label="Describe el gasto" value=${text} maxLength="120" onInput=${e => setText(e.target.value)}
        placeholder="Taxi al aeropuerto ayer, 32,50 €"/>
      <button aria-label="Añadir descripción" disabled=${!text.trim() || busy}>${icon("send")}</button>
    </form>
    <div class="ex-row"><small>${ai ? "OpenAI leerá el archivo o texto." : "Comprueba los datos leídos."}</small>
      <button class="ex-link" disabled=${busy} onClick=${manual}>${icon("pen")} A mano</button></div>
  </div>`;
}

function Editor({ data, sheet, item, close, save, remove }) {
  const [draft, set] = useState(item || sheet);
  const [custom, change] = useState(false);
  const [working, wait] = useState(false);
  const [error, fail] = useState("");
  const patch = props => set(d => ({ ...d, ...props }));
  const field = (key, label, type = "text", required = true) => html`<label>${label}
    <input type=${type} required=${required} maxLength=${key === "currency" ? 3 : 120}
      min=${type === "number" ? "0.0000000001" : null} step=${key === "amount" ? "0.01" : "any"}
      value=${draft[key] || ""} onInput=${e => patch(key === "currency" ? { currency: e.target.value.toUpperCase(), rate: "" } : { [key]: e.target.value })}/></label>`;
  const select = (key, label, options, className = "") => html`<div class=${"ex-choice " + className}><span>${label}</span><${Pills} wrap label=${label} value=${draft[key]}
    onChange=${v => patch({ [key]: v })} options=${Object.entries(options).map(([value, title]) => ({ value, label: title }))}/></div>`;
  const title = item ? (item.id ? "Revisar gasto" : "Nuevo gasto") : sheet.id ? "Datos de la hoja" : "Nueva hoja";
  const run = async action => {
    wait(true);
    try { await action(); close(); } catch (e) { fail(e.message); wait(false); }
  };
  return html`<${Sheet} title=${title} label=${title} onClose=${close} className="ex-panel">
    <form class="ex-form" onSubmit=${e => { e.preventDefault(); run(() => save(draft)); }}>
      ${item ? html`
        ${item.warning && html`<p>${item.warning}</p>`}
        ${field("concept", "Concepto")}
        <div>${field("amount", "Importe", "number")}${field("currency", "Moneda")}</div>
        ${draft.currency.toUpperCase() !== "EUR" && field("rate", "Cambio · euros por unidad", "number")}
        ${field("date", "Fecha", "date")}${select("category", "Categoría", Object.fromEntries(data.categories.map(k => [k, k])))}
      ` : html`
        ${field("title", "Nombre de la hoja")}
        ${select("payment", "Pago", captions, "ex-pay")}
        <div>${field("name", "Nombre y apellidos")}${field("date", "Fecha de firma", "date")}</div>
        <div>${field("manager", "Responsable directo")}${field("direction", "Dirección (opcional)", "text", false)}</div>
      `}
      <div class="ex-choice"><span>Imputar a</span><${Pills} wrap label="Imputar a" value=${custom ? "+" : draft.number || ""}
        onChange=${key => { change(key === "+"); patch(data.choices.find(p => p.number === key) || blankProject); }}
        options=${[{ value: "", label: item ? sheet.project || "Proyecto de la hoja" : "Elegir más tarde" },
          ...data.choices.map(p => ({ value: p.number, label: p.project, hint: p.number })),
          { value: "+", label: "Nuevo proyecto", icon: "plus" }]}/></div>
      ${(custom || draft.number) && html`<div>${field("number", "N.º de proyecto")}${field("project", "Acrónimo")}</div>
        ${field("director", "Director de proyecto")}`}
      ${error && html`<p role="alert">${error}</p>`}
      <button class="ex-primary" disabled=${working}>${icon("check")} Guardar ${item ? "gasto" : "hoja"}</button>
      ${item?.pages.map((_, i) => html`<img alt="Justificante" src=${api + "/" + sheet.id + "/items/" + item.id + "/" + i}/>`)}
      ${draft.id && html`<button type="button" class="ex-delete" disabled=${working}
        onClick=${() => { if (confirm(item ? "¿Eliminar el gasto y su justificante?" : "¿Eliminar la hoja y todos sus gastos?")) run(remove); }}>
        ${icon("trash")} Eliminar ${item ? "gasto" : "hoja"}</button>`}
    </form>
  <//>`;
}

function Lines({ sheet, project, edit }) {
  if (!sheet.items.length) return null;
  return html`<div class="card ex-lines">
    <div class="ex-row"><h3>Gastos</h3><small>${sheet.items.length} de 15</small></div>
    ${sheet.items.map((x, i) => html`<${sheet.archive ? "div" : "button"} class="ex-line" key=${x.id || i} disabled=${!sheet.archive && x.pending} onClick=${sheet.archive ? null : () => edit(x)}>
      ${x.pages.length ? html`<img alt="" src=${api + "/" + sheet.id + "/items/" + x.id + "/0"}/>`
        : html`<i>${icon(categories[x.category] || "receipt")}</i>`}
      <span>${x.pending ? "Leyendo…" : x.concept || "Completar gasto"}
        <small>${meta(day(x.date), x.category, x.project && x.project !== project && x.project)}</small></span>
      <b>${x.amount && x.rate ? money(x.amount * x.rate) : "—"}
        ${x.review && !x.pending ? html`<small class="ex-warn">Revisar</small>` : !!x.currency && x.currency !== "EUR" && html`<small>${x.amount} ${x.currency}</small>`}
      </b>
    <//>`)}
  </div>`;
}

export function WorkExpenses() {
  const [data, set] = useState(null);
  const [selected, choose] = useState("");
  const [editor, edit] = useState(null);
  const [busy, wait] = useState(false);
  const [error, fail] = useState("");
  const seq = useRef(0);
  async function load() {
    const n = ++seq.current;
    const value = await request();
    if (seq.current === n) { set(value); fail(""); }
  }
  useEffect(() => { load().catch(e => fail(e.message)); }, []);
  const pending = data?.reports?.some(s => s.items.some(x => x.pending));
  useEffect(() => {
    if (!pending) return;
    const id = setTimeout(() => load().catch(e => fail(e.message)), 1100);
    return () => clearTimeout(id);
  }, [data]);
  if (error) return html`<button class="card empty" onClick=${() => load().catch(e => fail(e.message))}>${error} · Reintentar</button>`;
  if (!data) return html`<div class="card empty">Cargando hojas…</div>`;
  if (!data.configured) return html`<div class="card empty">Falta importar la plantilla privada y el historial de gastos.</div>`;
  const history = [...data.reports, ...data.archive];
  const sheet = history.find(s => s.id === selected) || data.reports[0] || fresh(data);
  const archive = sheet.archive;
  const missing = sheet.items.some(x => x.pending || x.review);
  const needsProject = !archive && !sheet.number && sheet.items.some(x => !x.number);
  const ready = sheet.items.length > 0 && !missing && !needsProject;
  const settings = () => edit({ sheet });
  async function add(inputs) {
    if (!inputs.length || busy) return false;
    wait(true);
    try {
      const key = sheet.id || (await request("", "POST", sheet)).id;
      choose(key);
      for (const input of inputs) {
        const payload = input instanceof File ? await photo(input) : { text: input };
        await request("/" + key + "/items?today=" + today(), "POST", payload);
        await load();
      }
      return true;
    } catch (e) { toast(e.message); await load().catch(e => fail(e.message)); return false; }
    finally { wait(false); }
  }
  const manual = () => edit({ sheet, item: { ...blankProject, date: today(), currency: "EUR", category: "Otros", pages: [] } });
  async function submit(draft) {
    const { sheet: current, item } = editor;
    if (item && !item.id) {
      const key = current.id || (await request("", "POST", current)).id;
      await request("/" + key + "/items", "POST", draft);
      choose(key);
    } else {
      const path = current.id ? "/" + current.id + (item ? "/items/" + item.id : "") : "";
      const result = await request(path, !draft ? "DELETE" : current.id ? "PUT" : "POST", draft);
      choose(item ? current.id : result.id || "");
    }
    await load();
  }
  const project = archive ? sheet.items.find(x => x.project)?.project : sheet.project;
  return html`<section class="expenses">
    <div class="ex-row"><h2>Hojas de gastos</h2><button class="ex-new" disabled=${busy} onClick=${() => edit({ sheet: fresh(data) })}>${icon("plus")} Nueva hoja</button></div>
    ${history.length > 1 && html`<${Pills} className="ex-switch" label="Mis hojas" value=${sheet.id || ""} disabled=${busy}
      onChange=${choose} options=${history.map(s => ({ value: s.id, label: s.title, hint: money(total(s)) }))}/>`}
    <div class="ex-grid"><div class="ex-main">
      <div class="ex-hero card">
        <div class="ex-row"><h3>${sheet.title}</h3>
          ${archive ? html`<small>Original</small>` : html`<button class="ex-link" onClick=${settings}>${icon("pen")} Editar</button>`}</div>
        <strong>${money(total(sheet))}</strong>
        <small>${meta(sheet.name, captions[sheet.payment], sheet.manager)}</small>
        <div class="ex-row ex-foot">
          ${archive ? html`<span class="ex-project">${icon("layers")}${project || "Sin proyecto"}</span>`
            : html`<button class="ex-project" onClick=${settings}>${icon("layers")}${project || "Elegir proyecto"}${icon("chevron")}</button>`}
          ${ready ? html`<a class="ex-primary" href=${api + "/" + sheet.id + "/excel"} download>${icon("download")} Descargar Excel</a>`
            : html`<small>${missing ? "Lectura o revisión pendiente" : needsProject ? "Falta el proyecto" : "0 de 15 gastos"}</small>`}
        </div>
      </div>
      ${!archive && sheet.items.length < 15 && html`<${Capture} key=${sheet.id} add=${add} manual=${manual} ai=${data.ai} busy=${busy}/>`}
      <${Lines} sheet=${sheet} project=${project} edit=${item => edit({ sheet, item })}/>
    </div>
    <div class="card ex-history"><div class="ex-row"><h3>Mis hojas</h3>${icon("clock")}</div>
      ${history.map(s => html`<button key=${s.id} aria-pressed=${s.id === sheet.id} disabled=${busy}
        onClick=${() => { choose(s.id); document.querySelector(".expenses")?.scrollIntoView({ block: "start" }); }}>
        <i>${icon(s.archive ? "receipt" : "pen")}</i>
        <span>${s.title}<small>${s.project || s.items.find(x => x.project)?.project || "Sin proyecto"}</small></span>
        <b>${money(total(s))}</b></button>`)}
    </div></div>
    ${editor && html`<${Editor} data=${data} ...${editor} close=${() => edit(null)} save=${submit} remove=${() => submit(null)}/>`}
  </section>`;
}
