// The oven, the hob, the dishwasher, the washer, the TV and the Thermomix: what they are doing,
// a few big controls, and roughly what they cost. The server says which entity plays which role.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { Icon } from "../icons.js";
import { clock, num, t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { call, effectiveLang, store } from "../store.js";
import { SectionHead, useFold } from "../ui.js";
import { OvenControls, ovenScripted } from "./oven.js";
import { TvControls, TvStrip, tvSummary } from "./tv.js";

export { TvStrip };

const ENERGY_REFRESH_MS = 5 * 60_000;
const HC_RUNNING = new Set(["run"]);
const LG_IDLE = new Set(["power_off", "initial", "end", "sleep", "standby", "pause", "reservation", "reserved", "error", "off", "unknown", "unavailable", ""]);
const TV_ON = new Set(["on", "playing", "paused", "idle", "buffering"]);
const OFF = new Set(["off", "inactive", "power_off", "offline", "sleep", "standby"]);
// An LG washer's phases, in the order a wash goes through them; drying only on a washer-dryer.
const WASH_STEP = { detecting: "wash", running: "wash", steam_softening: "wash", refreshing: "wash", rinsing: "rinse", rinse_hold: "rinse", spinning: "spin", drying: "dry", cool_down: "dry", end: "done" };

const value = (entityId) => {
  const state = entityId && store.states[entityId];
  return !state || state.s === "unknown" || state.s === "unavailable" ? null : state.s;
};
const attributes = (entityId) => (entityId && store.states[entityId]?.a) || {};
const normalize = (raw) => (raw ? String(raw).split(".").pop().toLowerCase() : "");

/** "dishcare_dishwasher_program_eco_50" reads "Eco 50". */
export function programLabel(program) {
  if (!program) return null;
  let text = String(program);
  for (const marker of ["_program_", "_programme_"]) {
    if (text.includes(marker)) {
      text = text.split(marker).slice(1).join(marker);
      break;
    }
  }
  for (const prefix of ["heating_mode_", "auto_", "pre_"]) {
    if (text.startsWith(prefix) && text.length > prefix.length) {
      text = text.slice(prefix.length);
      break;
    }
  }
  text = text.replace(/_/g, " ").trim();
  const known = t(`program.${text}`);
  return known !== `program.${text}` ? known : text.charAt(0).toUpperCase() + text.slice(1);
}

/** When a time written as ISO is, in epoch ms; null when the text is not one (a number of minutes). */
function instant(text) {
  if (!/^\d{4}-\d{2}-\d{2}T/.test(String(text))) return null;
  const at = Date.parse(text);
  return Number.isNaN(at) ? null : at;
}

/**
 * When it finishes, in epoch ms: from its finish time, or from its time left, which LG ThinQ gives as
 * the finish time too (a timestamp, not minutes).
 */
function finishOf(roles) {
  const finish = instant(value(roles.finish));
  if (finish != null) return finish;
  const left = value(roles.remaining);
  if (left == null) return null;
  const at = instant(left);
  if (at != null) return at;
  const per = { h: 60, s: 1 / 60 }[attributes(roles.remaining).unit_of_measurement] ?? 1; // minutes by default
  const minutes = Number(left) * per;
  return Number.isFinite(minutes) ? Date.now() + minutes * 60000 : null;
}

/** What one appliance is doing, from its entities' states. */
export function applianceNow(appliance) {
  const roles = appliance.roles;
  const power = value(roles.power);
  const source = roles.status || roles.media;
  const unreachable = !!source && store.states[source]?.s === "unavailable";
  // An LG washer leaves the cloud when it is switched off: for it that is simply off.
  const gone = unreachable ? (appliance.platform === "lg_thinq" ? "power_off" : "offline") : "";
  const state = normalize(value(roles.status) || value(roles.media)) || gone || (power === "off" ? "off" : power === "on" ? "on" : "");
  const running = appliance.kind === "tv" ? TV_ON.has(state) : appliance.platform === "lg_thinq" ? !LG_IDLE.has(state) : HC_RUNNING.has(state);
  const finishAt = finishOf(roles);
  const remaining = finishAt != null ? Math.max(0, Math.round((finishAt - Date.now()) / 60000)) : null;
  const program = value(roles.active_program) || value(roles.program);
  const programs = attributes(roles.program).options || attributes(roles.active_program).options || [];
  let progress = value(roles.progress) != null ? Number(value(roles.progress)) : null;
  const total = Number(value(roles.total));
  if (progress == null && running && remaining != null && total > 0) progress = Math.max(0, Math.min(100, ((total - remaining) / total) * 100));
  return {
    state,
    running,
    paused: state === "pause",
    off: !state || OFF.has(state),
    program,
    programs,
    remaining,
    finishAt: running ? finishAt : null,
    step: appliance.kind === "washer" ? WASH_STEP[state] || null : null,
    progress: Number.isFinite(progress) ? progress : null,
    door: value(roles.door),
    remoteStart: value(roles.remote_start),
    temperature: value(roles.temperature) != null ? Number(value(roles.temperature)) : null,
    setpoint: value(roles.setpoint) != null ? Number(value(roles.setpoint)) : null,
  };
}

function stateText(appliance, now) {
  const key = `appliance.state.${now.state || "unknown"}`;
  const text = t(key);
  if (text !== key) return text;
  return t(`appliance.state.${now.running ? "run" : now.off ? "off" : "unknown"}`);
}

function duration(minutes) {
  if (minutes == null || !Number.isFinite(minutes)) return null;
  if (minutes < 60) return t("appliance.minutes", { n: minutes });
  const hours = Math.floor(minutes / 60);
  return t("appliance.hours", { h: hours, m: String(minutes % 60).padStart(2, "0") });
}

/** What an appliance is doing, in a line: its state, its program, the time left. */
export function applianceSummary(appliance, now = applianceNow(appliance)) {
  if (appliance.kind === "tv") return tvSummary(appliance);
  if (appliance.kind === "thermomix") {
    const items = Number(value(appliance.roles.shopping) || 0);
    return t(items === 1 ? "thermomix.one" : "thermomix.items", { n: items });
  }
  const parts = [stateText(appliance, now)];
  if ((now.running || now.paused) && now.program) parts.push(programLabel(now.program));
  if (now.running && now.remaining != null) parts.push(t("appliance.left", { time: duration(now.remaining) }));
  else if (!now.running && !now.off && now.program && appliance.kind !== "hob") parts.push(programLabel(now.program));
  return parts.filter(Boolean).join(" · ");
}

/** A room's appliance at a glance: its icon, its name and what it is doing; opens its sheet. */
export function ApplianceChip({ appliance, onOpen }) {
  const now = applianceNow(appliance);
  return html`<button
    type="button"
    class=${`app-chip ${appliance.kind}${now.running ? " running" : ""}`}
    title=${`${appliance.name}: ${applianceSummary(appliance, now)}`}
    onClick=${(event) => {
      event.stopPropagation();
      onOpen(appliance.id);
    }}
  >
    <${Icon} name=${appliance.kind} /><span class="ellipsis"><b>${appliance.name}</b> ${applianceSummary(appliance, now)}</span>
  </button>`;
}

/** A row for the room sheet. */
export function ApplianceRow({ appliance, onOpen }) {
  const now = applianceNow(appliance);
  return html`<button type="button" class=${`row app-row ${appliance.kind}${now.running ? " running" : ""}`} onClick=${() => onOpen(appliance.id)}>
    <span class="row-icon"><${Icon} name=${appliance.kind} /></span>
    <span class="row-text"><b>${appliance.name}</b><small>${applianceSummary(appliance, now)}</small></span>
    <${Icon} name="chevron" />
  </button>`;
}

// ---- energy ----------------------------------------------------------------------

let energyCache = { at: 0, data: null, loading: null };

function useEnergy() {
  const [data, setData] = useState(energyCache.data);
  useEffect(() => {
    let alive = true;
    const load = () => {
      if (Date.now() - energyCache.at < ENERGY_REFRESH_MS && energyCache.data) return setData(energyCache.data);
      energyCache.loading ||= getJson("api/appliances/energy?days=7")
        .then((payload) => {
          energyCache = { at: Date.now(), data: Object.fromEntries(payload.energy.map((item) => [item.appliance, item])), loading: null };
        })
        .catch(() => {
          energyCache.loading = null;
        });
      energyCache.loading?.then(() => alive && setData(energyCache.data));
      return undefined;
    };
    load();
    const timer = setInterval(load, ENERGY_REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);
  return data || {};
}

const kwh = (value) => (value == null ? "–" : value < 10 ? num(value, 1) : num(value));
const money = (value) => (value == null ? "–" : `${num(value, 2)} €`);

function EnergyBlock({ report }) {
  if (!report || report.error) return null;
  const max = Math.max(...report.days.map((day) => day.kwh), 0.01);
  return html`<div class="energy">
    <div class="energy-figures">
      <div><span class="big">${kwh(report.today_kwh)}</span><small>${t("energy.today")}</small></div>
      <div><span class="big">${kwh(report.total_kwh)}</span><small>${t("energy.week", { n: report.days.length })}</small></div>
      ${report.month_kwh != null
        ? html`<div><span class="big">${money(report.month_cost)}</span><small>${t("energy.this_month", { kwh: kwh(report.month_kwh) })}</small></div>`
        : html`<div><span class="big">${money(report.month_cost_projection)}</span><small>${t("energy.month", { kwh: kwh(report.month_kwh_projection) })}</small></div>`}
    </div>
    <div class="energy-bars" role="img" aria-label=${t("energy.chart")}>
      ${report.days.map(
        (day) => html`<div class="bar-day" title=${`${day.date}: ${kwh(day.kwh)} kWh · ${money(day.cost)}`}>
          <i style=${{ height: `${Math.max(3, (day.kwh / max) * 100)}%` }}></i>
          <span>${new Date(`${day.date}T12:00`).toLocaleDateString(effectiveLang(), { weekday: "narrow" })}</span>
        </div>`,
      )}
    </div>
    <p class="energy-note">
      ${report.method === "measured" ? t("energy.measured") : t("energy.estimated", { kw: num(report.average_kw, 2), price: num(report.price_per_kwh, 2) })}
    </p>
  </div>`;
}

// ---- the section on Home ------------------------------------------------------------

/** A small square in the grid: the icon, the name, how it is; a thin bar while it runs. */
function ApplianceCell({ appliance, energy, onOpen }) {
  const now = applianceNow(appliance);
  const today = energy?.today_kwh;
  return html`<button type="button" class=${`app-cell ${appliance.kind}${now.running ? " running" : ""}`} onClick=${onOpen}>
    <span class="app-cell-top">
      <span class="appliance-icon"><${Icon} name=${appliance.kind} /></span>
      ${today != null && today >= 0.05 && html`<span class="app-cell-kwh">${kwh(today)} kWh</span>`}
    </span>
    <b>${appliance.name}</b>
    <small>${applianceSummary(appliance, now)}</small>
    ${now.running && now.progress != null && html`<span class="progress" style=${{ "--p": `${Math.min(100, now.progress)}%` }}><i></i></span>`}
  </button>`;
}

/** Appliances by the room they are in (rooms joined by room_groups count as one), then those in none. */
export function appliancesByRoom(rooms) {
  const groups = rooms
    .map((room) => ({ key: room.id || "other", name: room.name || t("room.other"), items: room.appliances || [] }))
    .filter((group) => group.items.length);
  const placed = new Set(groups.flatMap((group) => group.items.map((item) => item.id)));
  const loose = store.appliances.filter((item) => !placed.has(item.id));
  return loose.length ? [...groups, { key: "none", name: t("appliances.no_room"), items: loose }] : groups;
}

export function AppliancesSection({ rooms = [], onOpen }) {
  const energy = useEnergy();
  const fold = useFold("home.appliances");
  if (!store.appliances.length) return null;
  const running = store.appliances.filter((appliance) => applianceNow(appliance).running).length;
  const groups = appliancesByRoom(rooms);
  return html`<section>
    <${SectionHead} title=${t("appliances.title")} count=${running ? t("appliances.running", { n: running }) : null} fold=${fold} />
    ${fold[0] &&
    html`<div class="appliance-groups">
      ${groups.map(
        (group) => html`<div class="appliance-group" key=${group.key}>
          <div class="appliance-room"><${Icon} name="home" /><span>${group.name}</span><span class="count">${group.items.length}</span></div>
          <div class="appliances">
            ${group.items.map(
              (appliance) => html`<${ApplianceCell} key=${appliance.id} appliance=${appliance} energy=${energy[appliance.id]} onOpen=${() => onOpen(appliance.id)} />`,
            )}
          </div>
        </div>`,
      )}
    </div>`}
  </section>`;
}

// ---- the sheet ------------------------------------------------------------------------

function ProgramControls({ appliance, now }) {
  const [chosen, setChosen] = useState(now.program);
  const roles = appliance.roles;
  const blocked = now.remoteStart === "off" ? t("appliance.remote_off") : now.door === "on" ? t("appliance.door_open") : null;
  const start = () => {
    if (roles.operation) return call("select", "select_option", roles.operation, { option: "start" });
    if (roles.active_program && chosen) return call("select", "select_option", roles.active_program, { option: chosen });
    if (roles.start) return call("button", "press", roles.start);
    return null;
  };
  const busy = now.running || now.paused;
  return html`
    ${now.programs.length > 0 &&
    !busy &&
    html`<div class="group-title"><span>${t("appliance.programs")}</span></div>
      <div class="chips">
        ${now.programs.map(
          (program) => html`<button type="button" class="chip" aria-pressed=${String(program === chosen)} onClick=${() => setChosen(program)}>${programLabel(program)}</button>`,
        )}
      </div>`}
    ${roles.operation && !busy && html`<p class="hint">${t("appliance.lg_course")}</p>`}
    <div class="appliance-actions">
      ${!busy &&
      (roles.operation || roles.active_program || roles.start) &&
      html`<button type="button" class="btn primary" disabled=${!!blocked || (roles.active_program && !chosen && !roles.operation)} onClick=${start}>
        <${Icon} name="play" />${t("appliance.start")}
      </button>`}
      ${now.running && roles.pause && html`<button type="button" class="btn" onClick=${() => call("button", "press", roles.pause)}><${Icon} name="pause" />${t("appliance.pause")}</button>`}
      ${now.paused && roles.resume && html`<button type="button" class="btn" onClick=${() => call("button", "press", roles.resume)}><${Icon} name="play" />${t("appliance.resume")}</button>`}
      ${busy &&
      (roles.stop || roles.operation) &&
      html`<button
        type="button"
        class="btn"
        onClick=${() => (roles.stop ? call("button", "press", roles.stop) : call("select", "select_option", roles.operation, { option: "stop" }))}
      >
        <${Icon} name="stop" />${t("appliance.stop")}
      </button>`}
    </div>
    ${blocked && !busy && html`<p class="hint warn"><${Icon} name="alert" />${blocked}</p>`}
  `;
}

function OvenTemperature({ appliance, now }) {
  const entity = appliance.roles.setpoint;
  if (!entity || now.setpoint == null) return null;
  const { min = 30, max = 275, step = 5 } = attributes(entity);
  const set = (next) => call("number", "set_value", entity, { value: Math.min(max, Math.max(min, next)) });
  return html`<div class="oven-temp">
    <button type="button" class="round" aria-label="−" onClick=${() => set(now.setpoint - step)}><${Icon} name="minus" /></button>
    <div><span class="big">${num(now.setpoint)}°</span><small>${now.temperature != null ? t("oven.now", { temp: num(now.temperature) }) : t("oven.target")}</small></div>
    <button type="button" class="round" aria-label="+" onClick=${() => set(now.setpoint + step)}><${Icon} name="plus" /></button>
  </div>`;
}

function ThermomixControls({ appliance }) {
  const [item, setItem] = useState("");
  const list = appliance.roles.extra_items;
  if (!list) return null;
  const add = (event) => {
    event.preventDefault();
    if (!item.trim()) return;
    call("todo", "add_item", list, { item: item.trim() });
    setItem("");
  };
  return html`<p class="hint">${t("thermomix.note")}</p>
    <form class="ai-input inline" onSubmit=${add}>
      <input type="text" placeholder=${t("thermomix.add")} value=${item} onInput=${(event) => setItem(event.target.value)} />
      <button type="submit" class="send" disabled=${!item.trim()} aria-label=${t("thermomix.add")}><${Icon} name="plus" /></button>
    </form>`;
}

/** The wash's phases as a row of steps, the one under way lit: Lavado · Aclarado · Centrifugado. */
function WashSteps({ step }) {
  const steps = step === "dry" ? ["wash", "rinse", "spin", "dry"] : ["wash", "rinse", "spin"];
  const at = step === "done" ? steps.length : steps.indexOf(step);
  if (at < 0) return null;
  return html`<ol class="wash-steps" aria-label=${t("appliance.steps")}>
    ${steps.map(
      (item, i) => html`<li key=${item} class=${i < at ? "done" : i === at ? "now" : ""} aria-current=${i === at ? "step" : null}>
        <i></i><span>${t(`appliance.step.${item}`)}</span>
      </li>`,
    )}
  </ol>`;
}

/** While it runs: the time left, big, when it finishes, how far along it is and, for a washer, its phase. */
function RunningHero({ appliance, now }) {
  const timeLeft = duration(now.remaining);
  if (!timeLeft && now.progress == null && !now.step) return null;
  const ends = now.finishAt != null && now.remaining > 0 ? t("appliance.ends", { time: clock(now.finishAt / 1000) }) : null;
  return html`<div class="appliance-hero">
    <div class="appliance-hero-top">
      <div>
        <span class="big">${timeLeft || stateText(appliance, now)}</span>
        <small>${[timeLeft && t("appliance.remaining"), ends].filter(Boolean).join(" · ")}</small>
      </div>
      ${timeLeft && html`<span class="tag accent appliance-phase">${stateText(appliance, now)}</span>`}
    </div>
    ${now.progress != null && html`<div class="progress large" role="progressbar" aria-valuenow=${Math.round(now.progress)} aria-valuemin="0" aria-valuemax="100" style=${{ "--p": `${Math.min(100, now.progress)}%` }}><i></i></div>`}
    ${now.step && html`<${WashSteps} step=${now.step} />`}
  </div>`;
}

export function AppliancePanel({ applianceId, onClose }) {
  const energy = useEnergy();
  const appliance = store.appliances.find((item) => item.id === applianceId);
  if (!appliance) return null;
  const now = applianceNow(appliance);
  const roles = appliance.roles;
  // The house's oven scripts (oven.py) give the oven its own controls: they replace the plain ones.
  const scripted = appliance.kind === "oven" && ovenScripted();
  return html`<${Sheet}
    label=${appliance.name}
    className=${`appliance-sheet ${appliance.kind}${now.running ? " running" : ""}`}
    onClose=${onClose}
    title=${appliance.name}
    subtitle=${applianceSummary(appliance, now)}
  >
    ${now.running && html`<${RunningHero} appliance=${appliance} now=${now} />`}
    ${now.off && appliance.kind === "washer" && html`<div class="appliance-hero off"><${Icon} name="power" /><span>${stateText(appliance, now)}</span></div>`}
    ${scripted && html`<${OvenControls} appliance=${appliance} />`}
    ${appliance.kind === "oven" && !scripted && html`<${OvenTemperature} appliance=${appliance} now=${now} />`}
    ${appliance.kind === "tv" && html`<${TvControls} appliance=${appliance} energy=${energyOf(appliance, energy)} />`}
    ${appliance.kind === "thermomix" && html`<${ThermomixControls} appliance=${appliance} />`}
    ${appliance.kind === "hob" && html`<p class="hint">${t("hob.readonly")}</p>`}
    ${!["tv", "thermomix", "hob"].includes(appliance.kind) && !scripted && html`<${ProgramControls} key=${now.program} appliance=${appliance} now=${now} />`}
    ${roles.power &&
    appliance.kind !== "hob" &&
    !scripted &&
    !now.running &&
    html`<button type="button" class="btn quiet power-row" onClick=${() => call("switch", value(roles.power) === "on" ? "turn_off" : "turn_on", roles.power)}>
      <${Icon} name="power" />${t(value(roles.power) === "on" ? "appliance.power_off" : "appliance.power_on")}
    </button>`}
    ${!["thermomix", "tv"].includes(appliance.kind) && energyOf(appliance, energy)}
  </${Sheet}>`;
}

/** An appliance's consumption on its own, for a page that shows it outside the sheet (Casa's TV). */
export function ApplianceEnergy({ appliance }) {
  return energyOf(appliance, useEnergy());
}

/** An appliance's consumption in its sheet: the TV shows it only under «Mando», the rest at the end. */
function energyOf(appliance, energy) {
  return html`<div class="group-title"><span>${t("energy.title")}</span></div>
    ${energy[appliance.id] ? html`<${EnergyBlock} report=${energy[appliance.id]} />` : html`<p class="hint">${t("energy.loading")}</p>`}`;
}
