// The controls shared by every view.

import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { degrees, num, stateLabel, t } from "./i18n.js";
import { COLOR_PRESETS, brightnessPct, coverTraits, isDown, isOn, kelvinToRgb, lightColor, lightTraits, shortName } from "./model.js";
import { call } from "./store.js";

/** Show the new position at once, and settle when Home Assistant confirms it. */
function useOptimistic(on, onChange) {
  const [pending, setPending] = useState(null);
  useEffect(() => {
    if (pending === null) return undefined;
    if (pending === on) {
      setPending(null);
      return undefined;
    }
    const timer = setTimeout(() => setPending(null), 3000);
    return () => clearTimeout(timer);
  }, [pending, on]);

  const shown = pending ?? on;
  const flip = (event) => {
    event.stopPropagation();
    setPending(!shown);
    onChange(!shown);
  };
  return [shown, pending !== null, flip];
}

export function Toggle({ on, onChange, label, lit, disabled }) {
  const [shown, pending, flip] = useOptimistic(on, onChange);
  return html`<button
    type="button"
    role="switch"
    aria-checked=${String(!!shown)}
    aria-label=${label}
    title=${label}
    class=${`toggle${lit ? " lit" : ""}${pending ? " pending" : ""}`}
    disabled=${disabled}
    onClick=${flip}
  ></button>`;
}

/** The round button that turns a light, or a room's lights, on and off. */
export function PowerButton({ on, onChange, label, disabled }) {
  const [shown, pending, flip] = useOptimistic(on, onChange);
  return html`<button
    type="button"
    aria-pressed=${String(!!shown)}
    aria-label=${label}
    title=${label}
    class=${`power${pending ? " pending" : ""}`}
    disabled=${disabled}
    onClick=${flip}
  >
    <${Icon} name="power" />
  </button>`;
}

/**
 * A fat slider: the whole bar is the handle and the fill is the value.
 * It sends values while dragging, and keeps showing the dragged value until Home Assistant catches up.
 */
export function Bar({ value, min = 0, max = 100, step = 1, onCommit, name, label, idle, color, className = "", disabled }) {
  const [local, setLocal] = useState(null);
  const lastSent = useRef(0);
  const release = useRef(null);
  useEffect(() => () => clearTimeout(release.current), []);

  const shown = local ?? value ?? min;
  const fill = max > min ? Math.min(100, Math.max(0, ((shown - min) / (max - min)) * 100)) : 0;
  const text = local == null && idle != null ? idle : `${num(shown)} %`;
  const onInput = (event) => {
    const next = Number(event.target.value);
    clearTimeout(release.current);
    setLocal(next);
    if (Date.now() - lastSent.current > 350) {
      lastSent.current = Date.now();
      onCommit(next);
    }
  };
  const onChange = (event) => {
    const next = Number(event.target.value);
    lastSent.current = Date.now();
    onCommit(next);
    release.current = setTimeout(() => setLocal(null), 1800);
  };
  const face = html`<span>${name}</span><span>${text}</span>`;
  return html`<div class=${`bar ${className}`} style=${`--fill:${fill}%;${color ? `--c:${color};` : ""}`}>
    <div class="fill"></div>
    <div class="label">${face}</div>
    <div class="label over" aria-hidden="true">${face}</div>
    <input type="range" min=${min} max=${max} step=${step} value=${shown} aria-label=${label} disabled=${disabled} onInput=${onInput} onChange=${onChange} />
  </div>`;
}

/** The same shape as a Bar, for things that have no level to drag. */
function StaticBar({ name, text, on, color, className = "" }) {
  const face = html`<span>${name}</span><span>${text}</span>`;
  return html`<div class=${`bar static ${className}`} style=${`--fill:${on ? 100 : 0}%;${color ? `--c:${color};` : ""}`}>
    <div class="fill"></div>
    <div class="label">${face}</div>
    <div class="label over" aria-hidden="true">${face}</div>
  </div>`;
}

const WHITES = [2700, 4000, 6000];

function Swatches({ item, traits }) {
  const { id } = item;
  const whites = traits.temperature
    ? [...new Set(WHITES.map((kelvin) => Math.min(traits.maxKelvin, Math.max(traits.minKelvin, kelvin))))]
    : [];
  return html`<div class="swatches" role="group" aria-label=${`${item.name}: ${t("light.color")}`}>
    ${whites.map(
      (kelvin) => html`<button
        type="button"
        style=${`background:rgb(${kelvinToRgb(kelvin).join(" ")})`}
        aria-label=${`${t("light.white")} ${num(kelvin)} K`}
        title=${`${num(kelvin)} K`}
        onClick=${() => call("light", "turn_on", id, { color_temp_kelvin: kelvin })}
      ></button>`,
    )}
    ${whites.length > 0 && traits.color && html`<i></i>`}
    ${traits.color &&
    COLOR_PRESETS.map(
      (rgb) => html`<button
        type="button"
        style=${`background:rgb(${rgb.join(" ")})`}
        aria-label=${`${t("light.color")} ${rgb.join(", ")}`}
        onClick=${() => call("light", "turn_on", id, { rgb_color: rgb })}
      ></button>`,
    )}
  </div>`;
}

export function LightControl({ item, roomName }) {
  const { id, state } = item;
  const down = isDown(state);
  const on = isOn(state);
  const traits = lightTraits(state);
  const name = shortName(item.name, roomName);
  const color = lightColor(state);
  const idle = down ? stateLabel(state.s) : on ? null : stateLabel("off");
  return html`<div class="device">
    <div class="device-row">
      ${traits.dimmable && !down
        ? html`<${Bar}
            className="light"
            value=${on ? (brightnessPct(state) ?? 100) : 0}
            min=${1}
            max=${100}
            name=${name}
            idle=${idle}
            color=${color}
            label=${`${item.name}: ${t("light.brightness")}`}
            onCommit=${(value) => call("light", "turn_on", id, { brightness_pct: value })}
          />`
        : html`<${StaticBar} className=${`light${down ? " off-line" : ""}`} name=${name} text=${idle ?? stateLabel("on")} on=${on} color=${color} />`}
      <${PowerButton} on=${on} label=${item.name} disabled=${down} onChange=${(next) => call("light", next ? "turn_on" : "turn_off", id)} />
    </div>
    ${on && (traits.temperature || traits.color) && html`<${Swatches} item=${item} traits=${traits} />`}
  </div>`;
}

const MODE_ICON = { off: "power", heat: "flame", cool: "snowflake", auto: "auto", heat_cool: "auto", dry: "drop", fan_only: "wind" };
const MODE_TONE = { heat: "heat", cool: "cool", auto: "auto", heat_cool: "auto", dry: "auto", fan_only: "auto" };

/** What a climate device is doing, as the class that tints its card. */
export const climateTone = (state) => (isDown(state) ? "down" : MODE_TONE[state.s] || "off");

/** One climate device: what it is doing, the target with big buttons, and its modes. */
export function Thermostat({ item, title, subtitle, children }) {
  const { id, state } = item;
  const attributes = state.a;
  const down = isDown(state);
  const target = attributes.temperature;
  const step = attributes.target_temp_step || 0.5;
  const locked = down || target == null;
  const move = (delta) => {
    const low = attributes.min_temp ?? 7;
    const high = attributes.max_temp ?? 35;
    const next = Math.min(high, Math.max(low, Math.round((target + delta) / step) * step));
    call("climate", "set_temperature", id, { temperature: next });
  };
  const modes = attributes.hvac_modes || [];
  const fans = attributes.fan_modes || [];
  return html`<article class=${`thermo ${climateTone(state)}`}>
    <header class="thermo-head">
      <div>
        <h3>${title}</h3>
        ${subtitle && html`<p>${subtitle}</p>`}
      </div>
      <span class="thermo-state">
        ${!down && html`<${Icon} name=${MODE_ICON[state.s] || "thermo"} />`}${down ? stateLabel(state.s) : t(`hvac.${state.s}`)}
      </span>
    </header>
    <div class="thermo-dial">
      <button type="button" class="round" disabled=${locked} aria-label=${t("climate.lower")} title=${t("climate.lower")} onClick=${() => move(-step)}>
        <${Icon} name="minus" />
      </button>
      <div class="thermo-target">
        <span class="big">${degrees(target, step < 1 ? 1 : 0)}</span>
        <small>${t("climate.target")}</small>
      </div>
      <button type="button" class="round" disabled=${locked} aria-label=${t("climate.raise")} title=${t("climate.raise")} onClick=${() => move(step)}>
        <${Icon} name="plus" />
      </button>
    </div>
    ${modes.length > 0 &&
    html`<div class="modes" role="group" aria-label=${item.name}>
      ${modes.map(
        (mode) => html`<button
          type="button"
          aria-pressed=${String(state.s === mode)}
          disabled=${down}
          onClick=${() => call("climate", "set_hvac_mode", id, { hvac_mode: mode })}
        >
          <${Icon} name=${MODE_ICON[mode] || "thermo"} />${t(`hvac.${mode}`)}
        </button>`,
      )}
    </div>`}
    ${fans.length > 0 &&
    html`<div class="thermo-extra">
      <select
        class="select"
        aria-label=${t("climate.fan")}
        value=${attributes.fan_mode}
        disabled=${down}
        onChange=${(event) => call("climate", "set_fan_mode", id, { fan_mode: event.target.value })}
      >
        ${fans.map((mode) => html`<option value=${mode}>${t("climate.fan")}: ${mode}</option>`)}
      </select>
    </div>`}
    ${children}
  </article>`;
}

/** The line under a thermostat's name: what the room reads now. */
export function climateReading(state, fallback = {}) {
  if (isDown(state)) return null;
  const temperature = state.a.current_temperature ?? fallback.temperature;
  const humidity = state.a.current_humidity ?? fallback.humidity;
  return [temperature != null && `${degrees(temperature)} ${t("climate.now")}`, humidity != null && `${num(humidity)} %`].filter(Boolean).join(" · ");
}

export function ClimateControl({ item, roomName }) {
  return html`<${Thermostat} item=${item} title=${shortName(item.name, roomName)} subtitle=${climateReading(item.state)} />`;
}

export function CoverControl({ item, roomName }) {
  const { id, state } = item;
  const traits = coverTraits(state);
  const down = isDown(state);
  const name = shortName(item.name, roomName);
  const button = (service, icon, label, enabled) =>
    enabled &&
    html`<button type="button" class="round" disabled=${down} aria-label=${`${item.name}: ${label}`} title=${label} onClick=${() => call("cover", service, id)}>
      <${Icon} name=${icon} />
    </button>`;
  return html`<div class="device">
    <div class="device-row">
      ${traits.position && !down && state.a.current_position != null
        ? html`<${Bar}
            value=${state.a.current_position}
            name=${name}
            label=${`${item.name}: ${t("cover.position")}`}
            onCommit=${(value) => call("cover", "set_cover_position", id, { position: value })}
          />`
        : html`<${StaticBar} className=${down ? "off-line" : ""} name=${name} text=${stateLabel(state.s)} on=${state.s === "open"} />`}
      <span class="buttons">
        ${button("open_cover", "up", t("cover.open"), traits.open)} ${button("stop_cover", "stop", t("cover.stop"), traits.stop)}
        ${button("close_cover", "down", t("cover.close"), traits.close)}
      </span>
    </div>
  </div>`;
}

export function SwitchControl({ item, roomName }) {
  const { id, state } = item;
  const domain = id.slice(0, id.indexOf("."));
  const down = isDown(state);
  return html`<div class="switch-row">
    <span class="grow">${shortName(item.name, roomName)} ${down && html`<small>· ${stateLabel(state.s)}</small>`}</span>
    <${Toggle} on=${isOn(state)} label=${item.name} disabled=${down} onChange=${(next) => call(domain, next ? "turn_on" : "turn_off", id)} />
  </div>`;
}

/** A button for something that runs once: it confirms with a tick. */
export function RunButton({ label, icon = "play", small, quiet, onRun, disabled }) {
  const [done, setDone] = useState(false);
  useEffect(() => {
    if (!done) return undefined;
    const timer = setTimeout(() => setDone(false), 1600);
    return () => clearTimeout(timer);
  }, [done]);
  const run = async () => {
    await onRun();
    setDone(true);
  };
  return html`<button
    type="button"
    class=${`btn${small ? " small" : ""}${quiet ? " quiet" : ""}${done ? " done" : ""}`}
    disabled=${disabled}
    onClick=${run}
  >
    <${Icon} name=${done ? "check" : icon} /><span>${label}</span>
  </button>`;
}

export function SectionHead({ title, count, children }) {
  return html`<div class="section-head">
    <h2>${title}</h2>
    ${count != null && html`<span class="count">${count}</span>`}
    <span class="grow"></span>
    ${children}
  </div>`;
}

export function Kpi({ label, value, unit, sub }) {
  return html`<div class="kpi">
    <div class="label">${label}</div>
    <div class="value">${value}${unit && html` <small>${unit}</small>`}</div>
    <div class="sub">${sub || " "}</div>
  </div>`;
}
