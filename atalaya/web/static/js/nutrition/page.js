import { Scale, OccasionEditor } from "./weight-tools.js";
import { EventEditor } from "./events.js";
import { html, useState, useEffect, useRef } from "../../vendor/preact-htm.js";
import { Portal, Sheet } from "../sheet.js";
import { store, toast } from "../store.js";
import { ico, dateLabel, requestNutrition } from "./common.js";
import { daysOf, shift, model } from "./model.js";
import { Yesterday, Brief, CurrentPeriods } from "./brief.js";
import { Diary, WorkoutGap } from "./diary.js";
import { Fast } from "./fasting.js";
import { Meal } from "./meal.js";
import { Activity, Log } from "./activity.js";
import { Body } from "./body.js";
import { Measures } from "./measures.js";
import { Settings } from "./settings.js";
import { Apple } from "./apple.js";

const applePath = "#/casa/tools/nutrition/salud";
const addPath = "#/casa/tools/nutrition/anadir"; // Live's «Añadir comida»: the search, keyboard up
const profiles = ["person.geraitor", "person.gerard"];
export const canSeeNutrition = () =>
  !store.guest &&
  (store.mode === "demo" ? ["localhost", "127.0.0.1"].includes(location.hostname) : profiles.includes(store.viewer.person));
export const nutritionPerson = () =>
  store.mode === "demo" ? profiles[Number(store.viewer.person === "person.leo")] : store.viewer.person;
export function Nutrition() {
  const person = nutritionPerson();
  return html`<${Journal} key=${person} person=${person}/>`;
}
function Journal({ person }) {
  const [data, setData] = useState(null),
    [selected, select] = useState(null),
    [tab, setTab] = useState(0);
  const [occasionYear, chooseYear] = useState(null);
  const [sheet, open] = useState(null),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false);
  // A null selection follows the server's local day across midnight, including
  // responses from the Apple panel and saves, not just the periodic reload.
  const day = selected ?? data?.today;
  const setDay = (value) => select(value === data?.today ? null : value);
  const editor = useRef(null);
  const lock = useRef(false),
    serial = useRef(0);
  async function api(action, params = {}, signal) {
    try {
      return await requestNutrition(person, action, params, signal);
    } catch (e) {
      if ([401, 403, 409].includes(e.status)) {
        setData(null);
        open(null);
      }
      throw e;
    }
  }
  async function load() {
    const id = ++serial.current;
    try {
      const payload = await api("load");
      if (serial.current === id) {
        setData(payload);
        if (location.hash === applePath) {
          history.replaceState(null, "", "#/casa/tools/nutrition");
          select(null);
          setTab(1);
          if (payload.energy) open({ kind: "apple", title: "Salud de Apple", row: {} });
        } else if (location.hash === addPath) {
          history.replaceState(null, "", "#/casa/tools/nutrition");
          select(null);
          setTab(0);
          open({ kind: "meal", title: "Añadir comida", row: { mode: "search" } });
        } else if (location.hash === "#/casa/tools/nutrition/ayer") {
          const yesterday = shift(payload.today, -1);
          history.replaceState(null, "", "#/casa/tools/nutrition");
          select(yesterday);
          open({ kind: "brief", title: "Resumen personal", row: { end: yesterday } });
        }
        setError("");
      }
    } catch (e) {
      if (serial.current === id) setError(e.message);
    }
  }
  useEffect(() => {
    if (!data) load();
    const refresh = () => {
      if (!document.hidden && !sheet && !lock.current) load();
    };
    const followLink = () => {
      if (!lock.current && (location.hash === applePath || location.hash === addPath)) load();
    };
    addEventListener("hashchange", followLink);
    const t = setInterval(refresh, 30000);
    addEventListener("online", refresh);
    addEventListener("pageshow", refresh);
    document.addEventListener("visibilitychange", refresh);
    return () => {
      removeEventListener("hashchange", followLink);
      clearInterval(t);
      removeEventListener("online", refresh);
      removeEventListener("pageshow", refresh);
      document.removeEventListener("visibilitychange", refresh);
    };
  }, [sheet, data?.today]);
  async function task(action, after) {
    if (lock.current) return;
    lock.current = true;
    setBusy(true);
    setError("");
    ++serial.current;
    try {
      const response = await action();
      after(response);
    } catch (e) {
      setError(e.message);
      document.querySelector(".nu-panel .panel-body")?.scrollTo(0, 0);
    } finally {
      lock.current = false;
      setBusy(false);
    }
  }
  // `undo` is the deleted record: the toast offers to save it again, instead of asking first.
  const save = (row, undo) =>
    task(
      () => api("save", { row }),
      (d) => {
        if (row.kind === "occasion") chooseYear(Number(row.from.slice(0, 4)));
        setData(d);
        open(null);
        const { id: _, ...again } = undo || {};
        toast(
          row.kind === "delete" ? "Registro eliminado" : "Guardado",
          undo && { label: "Deshacer", run: () => save(again) },
        );
      },
    );
  if (!data || !day)
    return html`<div class="card nu">${error || "Abriendo tu diario…"}
    ${error && html`<button onClick=${load}>Reintentar</button>`}</div>`;
  const { entries, energy, today } = data;
  const cfg = entries.find((x) => x.kind === "config") || {};
  const days = daysOf(entries, energy),
    stats = model(days, day, cfg, energy, data.body);
  const show = (kind, title, row = {}) => {
    setError("");
    open({ kind, title, row });
  };
  const visit = (target) => {
    setDay(target);
    open(null);
    requestAnimationFrame(() => document.querySelector(".nu-calendar")?.scrollIntoView({ block: "center" }));
  };
  const hiddenWeight = entries.some(r => r.kind === "weightPrivacy" && r.hidden);
  const common = { occasionYear, chooseYear, hiddenWeight, data, refresh: load, editor, entries, energy, cfg, stats, days, day, show, api, save, busy, task, setData, visit };
  const dialog = {
    brief: Brief,
    settings: Settings,
    event: EventEditor,
    scale: Scale,
    occasion: OccasionEditor,
    meal: Meal,
    workout: Log,
    measure: Log,
    fast: Fast,
    body: Body,
    apple: Apple,
    measures: Measures,
  }[sheet?.kind];
  const move = (n) => setDay(shift(day, n));
  const alert = error && html`<div class="nu-error" role="alert">${error}</div>`;
  return html`<section class="nu" aria-busy=${busy}>
    <div class="nu-head">
      <div class="nu-line"><span class="nu-logo">${ico("pulse")}</span><h2>Nutrition</h2>
      <span class="nu-person">${data.name}${data.demo ? " · Demo" : ""}</span></div>
      <div class="nu-switch" role="group" aria-label="Sección">
        ${["Comidas y ayuno", "Deporte y peso"].map(
          (t, i) => html`<button aria-pressed=${tab === i}
          onClick=${() => { setTab(i); if (!lock.current) load(); }}>${ico(i ? "walk" : "pot")}${t}</button>`,
        )}
      </div>
      <button class="nu-icon" aria-label="Ajustes de Nutrition" onClick=${() => show("settings", "Mis objetivos", cfg)}>${ico("settings")}</button>
    </div>
    <div class="nu-calendar">
      <button class="nu-icon" aria-label="Día anterior" onClick=${() => move(-1)}>${ico("back")}</button>
      <label>${ico("calendar")}${day === today ? "Hoy · " : ""}${dateLabel(day)}
        <input aria-label="Fecha del diario" type="date" value=${day} max=${today} min="2000-01-01"
          onChange=${(e) => {
            if (e.target.value && e.target.validity.valid) setDay(e.target.value);
          }}/></label>
      <button class="nu-icon" aria-label="Día siguiente" disabled=${day >= today} onClick=${() => move(1)}>${ico("chevron")}</button>
      <button class="nu-link" onClick=${() => show("brief", "Resumen personal", { end: day })}>${ico("list")} Resumen</button>
      ${day !== today && html`<button class="nu-link" onClick=${() => setDay(today)}>Volver a hoy</button>`}
    </div>
    ${!sheet && alert}
    ${energy && html`<${WorkoutGap} ...${common}/>`}
    <${tab === 0 ? Diary : Activity} ...${common} evolution=${() => setTab(1)}>
      <div class="nu-stack nu-summaries">
        <${Yesterday} ...${common} onOpen=${(end) => show("brief", "Resumen personal", { end })}/>
        <${CurrentPeriods} ...${common} onOpen=${(mode) => show("brief", "Resumen personal", { end: today, mode })}/>
      </div>
    </>
    ${
      dialog &&
      html`<${Portal}><${Sheet} expanded label=${sheet.title} title=${sheet.title} subtitle=${["brief", "fast"].includes(sheet.kind) ? data.name + " · Nutrition" : data.name + " · " + dateLabel(day)}
        className="nu-panel" beforeClose=${() => !lock.current && (editor.current?.() ?? true)} onClose=${() => {
          open(null);
          setError("");
          load();
        }}>
       <div class="nu nu-editor">${alert}<${dialog} key=${sheet.kind + (sheet.row.copy ? "-copy" : "")} ...${common} row=${sheet.row} kind=${sheet.kind}/>
       ${busy && html`<p role="status">Procesando…</p>`}</div>
    </${Sheet}></${Portal}>`
    }
  </section>`;
}
