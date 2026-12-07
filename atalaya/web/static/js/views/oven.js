// The oven, run through the house's own Home Assistant scripts (script.horno_*, see oven.py): start it with
// a program, a temperature, how long it cooks and when it starts; while it cooks, more time, another
// temperature, pause, stop or off; and its kitchen timer. A house without those scripts keeps the plain
// controls of every appliance (appliances.js).

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { post } from "../assistant.js";
import { Icon } from "../icons.js";
import { clock, num, t } from "../i18n.js";
import { store, toast } from "../store.js";
import { Toggle } from "../ui.js";
import "../strings-oven.js";

// The scripts' program names, and Home Connect's for each.
const PROGRAMS = {
  "aire caliente": "cooking_oven_program_heating_mode_hot_air",
  convencional: "cooking_oven_program_heating_mode_top_bottom_heating",
  "grill con aire": "cooking_oven_program_heating_mode_hot_air_grilling",
  pizza: "cooking_oven_program_heating_mode_pizza_setting",
  grill: "cooking_oven_program_heating_mode_grill_large_area",
  precalentar: "cooking_oven_program_heating_mode_pre_heating",
  "convencional eco": "cooking_oven_program_heating_mode_top_bottom_heating_eco",
  "grill pequeño": "cooking_oven_program_heating_mode_grill_small_area",
  "cocción lenta": "cooking_oven_program_heating_mode_slow_cook",
  descongelar: "cooking_oven_program_heating_mode_defrost",
  "calor inferior": "cooking_oven_program_heating_mode_bottom_heating",
  "mantener caliente": "cooking_oven_program_heating_mode_keep_warm",
  "precalentar vajilla": "cooking_oven_program_heating_mode_preheat_ovenware",
};
const MAIN = 6; // the programs shown before «Más»
const ACTIVE = new Set(["run", "pause", "delayedstart", "actionrequired"]);
const TEMP = { min: 30, max: 275, step: 5 };
const LENGTHS = [0, 15, 30, 45, 60, 90, 120];
const STARTS = [0, 15, 30, 60, 120];
const MORE = [5, 10, 15];
const TIMERS = [5, 10, 15, 30];
const TEMP_WAIT_MS = 900; // a run of taps on −/+ sends one temperature

const value = (entityId) => {
  const state = entityId && store.states[entityId];
  return !state || ["unknown", "unavailable", ""].includes(state.s) ? null : state.s;
};
const number = (entityId) => {
  const raw = value(entityId);
  return raw == null || Number.isNaN(Number(raw)) ? null : Number(raw);
};

/** Whether this house has its oven scripts: then the oven's sheet shows these controls. */
export const ovenScripted = () => !!store.states["script.horno_encender"];

const programName = (id) => Object.keys(PROGRAMS).find((name) => PROGRAMS[name] === id) || null;
export const programText = (name) => (name ? t(`oven.program.${name}`) : "");

/** What the oven is doing, from its entities (the same reading as oven.py's describe). */
export function ovenNow(appliance, at = Date.now()) {
  const roles = appliance.roles;
  const power = value(roles.power);
  const state = (value(roles.status) || (power === "off" ? "inactive" : "")).split(".").pop().toLowerCase();
  const active = ACTIVE.has(state);
  const finish = value(roles.finish);
  const finishAt = active && finish && /^\d{4}-/.test(finish) ? Date.parse(finish) : null;
  const alarm = number(roles.alarm);
  const alarmSince = Date.parse(store.states[roles.alarm]?.lc || "");
  const timerLeft = alarm ? Math.max(0, alarm - (Number.isNaN(alarmSince) ? 0 : (at - alarmSince) / 1000)) : 0;
  const door = value(roles.door_state) || { on: "open", off: "closed" }[value(roles.door)] || null;
  return {
    state,
    power,
    active,
    running: state === "run",
    paused: state === "pause",
    delayed: state === "delayedstart",
    program: active ? programName(value(roles.active_program)) : null,
    setpoint: active ? number(roles.setpoint) : null,
    temperature: number(roles.temperature),
    finishAt,
    remaining: finishAt != null ? Math.max(0, Math.round((finishAt - at) / 60000)) : null,
    duration: finishAt != null && number(roles.duration) ? Math.round(number(roles.duration) / 60) : null,
    timerLeft,
    door,
    remote: value(roles.remote_start),
  };
}

/** Send one action to the oven (oven.py checks it, the house's script does it). */
function useOven(appliance) {
  const [busy, setBusy] = useState(null);
  const run = async (action, body = {}) => {
    setBusy(action);
    try {
      await post(`api/oven/${encodeURIComponent(appliance.id)}`, { action, ...body });
    } catch (error) {
      toast(error.message);
    } finally {
      setBusy(null);
    }
  };
  return [busy, run];
}

const minutesText = (minutes) => {
  if (!minutes) return t("oven.length.none");
  if (minutes < 60) return t("oven.min", { n: minutes });
  return minutes % 60 ? t("oven.hm", { h: Math.floor(minutes / 60), m: minutes % 60 }) : t("oven.h", { n: minutes / 60 });
};
const countdown = (seconds) => {
  const s = Math.ceil(seconds);
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
};

/** The temperature, big, with − and +. */
function Temperature({ value: degrees, now, onChange, label }) {
  const set = (next) => onChange(Math.min(TEMP.max, Math.max(TEMP.min, next)));
  return html`<div class="oven-temp">
    <button type="button" class="round" aria-label=${t("oven.colder")} disabled=${degrees <= TEMP.min} onClick=${() => set(degrees - TEMP.step)}>
      <${Icon} name="minus" />
    </button>
    <div>
      <span class="big">${num(degrees)}°</span>
      <small>${now != null ? t("oven.now", { temp: num(now) }) : label}</small>
    </div>
    <button type="button" class="round" aria-label=${t("oven.hotter")} disabled=${degrees >= TEMP.max} onClick=${() => set(degrees + TEMP.step)}>
      <${Icon} name="plus" />
    </button>
  </div>`;
}

/** A button that asks for a second tap before it does something that cannot be undone from here. */
function Sure({ icon, label, sure, busy, onConfirm }) {
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (!armed) return undefined;
    const timer = setTimeout(() => setArmed(false), 3500);
    return () => clearTimeout(timer);
  }, [armed]);
  return html`<button
    type="button"
    class=${`btn${armed ? " danger arming" : ""}`}
    disabled=${busy}
    onClick=${() => (armed ? (setArmed(false), onConfirm()) : setArmed(true))}
  >
    <${Icon} name=${icon} />${armed ? sure : label}
  </button>`;
}

function Chips({ label, items, chosen, text, onPick, disabled }) {
  return html`<div class="oven-row">
    <div class="group-title"><span>${label}</span></div>
    <div class="chips">
      ${items.map(
        (item) => html`<button type="button" key=${String(item)} class="chip" aria-pressed=${chosen === undefined ? null : String(item === chosen)} disabled=${disabled} onClick=${() => onPick(item)}>
          ${text(item)}
        </button>`,
      )}
    </div>
  </div>`;
}

/** While it cooks: its temperature, more time, pause or carry on, stop and off. */
function Cooking({ now, busy, run }) {
  const [wanted, setWanted] = useState(null);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  const shown = wanted ?? now.setpoint ?? 180;
  const change = (next) => {
    setWanted(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(async () => {
      await run("temperature", { temperature: next });
      setWanted(null);
    }, TEMP_WAIT_MS);
  };
  const changeable = !now.delayed;
  return html`
    ${now.program && html`<p class="oven-program"><${Icon} name="oven" />${programText(now.program)}${now.duration ? ` · ${minutesText(now.duration)}` : ""}</p>`}
    ${now.delayed && now.finishAt && html`<p class="hint"><${Icon} name="clock" />${t("oven.delayed", { time: clock(now.finishAt / 1000) })}</p>`}
    ${changeable && html`<${Temperature} value=${shown} now=${now.temperature} onChange=${change} label=${t("oven.target")} />`}
    ${changeable &&
    html`<${Chips}
      label=${now.duration ? t("oven.more") : t("oven.until")}
      items=${now.duration ? MORE : [10, 20, 30, 60]}
      text=${(minutes) => (now.duration ? t("oven.plus", { n: minutes }) : minutesText(minutes))}
      disabled=${!!busy}
      onPick=${(minutes) => run("more_time", { minutes })}
    />`}
    <div class="appliance-actions">
      ${now.running && html`<button type="button" class="btn" disabled=${!!busy} onClick=${() => run("pause")}><${Icon} name="pause" />${t("oven.pause")}</button>`}
      ${now.paused && html`<button type="button" class="btn primary" disabled=${!!busy} onClick=${() => run("resume")}><${Icon} name="play" />${t("oven.resume")}</button>`}
      <${Sure} icon="stop" label=${t("oven.stop")} sure=${t("oven.stop.sure")} busy=${!!busy} onConfirm=${() => run("stop")} />
      <${Sure} icon="power" label=${t("oven.off")} sure=${t("oven.off.sure")} busy=${!!busy} onConfirm=${() => run("power_off")} />
    </div>
  `;
}

/** Off or idle: what to cook, how hot, how long and when, then start. */
function Start({ now, busy, run }) {
  const [program, setProgram] = useState("aire caliente");
  const [temperature, setTemperature] = useState(180);
  const [minutes, setMinutes] = useState(0);
  const [startIn, setStartIn] = useState(0);
  const [fast, setFast] = useState(false);
  const [more, setMore] = useState(false);
  const names = Object.keys(PROGRAMS);
  const shown = more ? names : names.slice(0, MAIN).concat(names.indexOf(program) >= MAIN ? [program] : []);
  const blocked = now.remote === "off" ? t("oven.remote_off") : now.door === "open" ? t("oven.door_open") : null;
  const summary = [programText(program), `${num(temperature)}°`, minutes ? minutesText(minutes) : null, startIn ? t("oven.in", { time: minutesText(startIn) }) : null];
  return html`
    <div class="oven-row">
      <div class="group-title"><span>${t("oven.program")}</span></div>
      <div class="chips">
        ${shown.map(
          (name) => html`<button type="button" key=${name} class="chip" aria-pressed=${String(name === program)} onClick=${() => setProgram(name)}>${programText(name)}</button>`,
        )}
        <button type="button" class="chip quiet" aria-expanded=${String(more)} onClick=${() => setMore(!more)}>${more ? t("oven.fewer") : t("oven.more_programs")}</button>
      </div>
    </div>
    <${Temperature} value=${temperature} onChange=${setTemperature} label=${t("oven.target")} />
    <${Chips} label=${t("oven.length")} items=${LENGTHS} chosen=${minutes} text=${minutesText} onPick=${setMinutes} />
    <${Chips} label=${t("oven.start_at")} items=${STARTS} chosen=${startIn} text=${(m) => (m ? t("oven.in", { time: minutesText(m) }) : t("oven.now_start"))} onPick=${setStartIn} />
    <div class="switch-row">
      <span class="grow">${t("oven.fast")}<br /><small>${t("oven.fast.hint")}</small></span>
      <${Toggle} on=${fast} onChange=${setFast} label=${t("oven.fast")} />
    </div>
    <button
      type="button"
      class="btn primary oven-go"
      disabled=${!!blocked || !!busy}
      onClick=${() => run("start", { program, temperature, minutes, start_in: startIn, fast_preheat: fast })}
    >
      <${Icon} name="play" />${busy === "start" ? t("oven.starting") : t("oven.go", { what: summary.filter(Boolean).join(" · ") })}
    </button>
    ${blocked && html`<p class="hint warn"><${Icon} name="alert" />${blocked}</p>`}
    ${now.power === "on" && html`<button type="button" class="btn quiet power-row" disabled=${!!busy} onClick=${() => run("power_off")}><${Icon} name="power" />${t("oven.off")}</button>`}
  `;
}

/** The oven's kitchen timer: it rings, it stops nothing. */
function KitchenTimer({ now, busy, run }) {
  const [, tick] = useState(0);
  useEffect(() => {
    if (!now.timerLeft) return undefined;
    const timer = setInterval(() => tick((n) => n + 1), 1000);
    return () => clearInterval(timer);
  }, [now.timerLeft > 0]);
  return html`<div class="oven-timer">
    <div class="group-title"><span>${t("oven.timer")}</span></div>
    ${now.timerLeft > 0
      ? html`<div class="oven-timer-on">
          <span class="big">${countdown(now.timerLeft)}</span>
          <button type="button" class="btn quiet" disabled=${!!busy} onClick=${() => run("timer", { minutes: 0 })}><${Icon} name="x" />${t("oven.timer.clear")}</button>
        </div>`
      : html`<div class="chips">
          ${TIMERS.map(
            (minutes) => html`<button type="button" key=${minutes} class="chip" disabled=${!!busy} onClick=${() => run("timer", { minutes })}>${minutesText(minutes)}</button>`,
          )}
        </div>`}
  </div>`;
}

export function OvenControls({ appliance }) {
  const [busy, run] = useOven(appliance);
  const now = ovenNow(appliance);
  return html`<div class="oven-controls">
    ${now.active ? html`<${Cooking} now=${now} busy=${busy} run=${run} />` : html`<${Start} now=${now} busy=${busy} run=${run} />`}
    <${KitchenTimer} now=${now} busy=${busy} run=${run} />
  </div>`;
}
