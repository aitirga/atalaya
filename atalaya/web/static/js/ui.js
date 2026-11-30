// The controls shared by every view.

import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { degrees, num, stateLabel, t } from "./i18n.js";
import { COLOR_PRESETS, brightnessPct, coverTraits, isDown, isOn, lightColor, lightTraits, shortName } from "./model.js";
import { call } from "./store.js";

/** A switch that shows the new position at once and settles when Home Assistant confirms. */
export function Toggle({ on, onChange, label, lit, disabled }) {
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
  return html`<button
    type="button"
    role="switch"
    aria-checked=${String(!!shown)}
    aria-label=${label}
    title=${label}
    class=${`toggle${lit ? " lit" : ""}${pending !== null ? " pending" : ""}`}
    disabled=${disabled}
    onClick=${flip}
  ></button>`;
}

/** A range input that sends values while dragging, without the value snapping back. */
export function Slider({ value, min = 0, max = 100, step = 1, onCommit, label, disabled, className = "", track }) {
  const [local, setLocal] = useState(null);
  const lastSent = useRef(0);
  const release = useRef(null);
  useEffect(() => () => clearTimeout(release.current), []);

  const shown = local ?? value ?? min;
  const fill = max > min ? ((shown - min) / (max - min)) * 100 : 0;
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
  return html`<input
    type="range"
    class=${className}
    min=${min}
    max=${max}
    step=${step}
    value=${shown}
    aria-label=${label}
    disabled=${disabled}
    style=${`--fill:${fill}%;${track ? `--track:${track};` : ""}`}
    onInput=${onInput}
    onChange=${onChange}
  />`;
}

export function LightControl({ item, roomName }) {
  const { id, state } = item;
  const down = isDown(state);
  const on = isOn(state);
  const traits = lightTraits(state);
  const pct = brightnessPct(state);
  const color = lightColor(state);
  return html`<div class="ctl">
    <div class="ctl-top">
      <span class="swatch" style=${color ? `background:${color}` : ""}></span>
      <span class="name">${shortName(item.name, roomName)}</span>
      <span class="value">${down ? stateLabel(state.s) : ""}</span>
      <${Toggle} lit on=${on} label=${item.name} disabled=${down} onChange=${(next) => call("light", next ? "turn_on" : "turn_off", id)} />
    </div>
    ${traits.dimmable &&
    !down &&
    html`<div class="ctl-line">
      <${Icon} name="sun" />
      <${Slider}
        value=${on ? pct : 0}
        min=${1}
        max=${100}
        label=${`${item.name}: ${t("light.brightness")}`}
        track="var(--lit)"
        onCommit=${(value) => call("light", "turn_on", id, { brightness_pct: value })}
      />
      <span class="num">${on && pct != null ? `${pct} %` : "–"}</span>
    </div>`}
    ${on &&
    traits.temperature &&
    html`<div class="ctl-line">
      <${Icon} name="thermo" />
      <${Slider}
        className="kelvin"
        value=${state.a.color_temp_kelvin || Math.round((traits.minKelvin + traits.maxKelvin) / 2)}
        min=${traits.minKelvin}
        max=${Math.min(traits.maxKelvin, 7000)}
        step=${50}
        label=${`${item.name}: ${t("light.temperature")}`}
        onCommit=${(value) => call("light", "turn_on", id, { color_temp_kelvin: value })}
      />
      <span class="num">${state.a.color_temp_kelvin ? `${num(state.a.color_temp_kelvin)} K` : "–"}</span>
    </div>`}
    ${on &&
    traits.color &&
    html`<div class="colors" role="group" aria-label=${t("light.color")}>
      ${COLOR_PRESETS.map(
        (rgb) => html`<button
          type="button"
          style=${`background:rgb(${rgb.join(" ")})`}
          aria-label=${`${t("light.color")} ${rgb.join(",")}`}
          onClick=${() => call("light", "turn_on", id, { rgb_color: rgb })}
        ></button>`,
      )}
    </div>`}
  </div>`;
}

export function hvacTag(state) {
  if (isDown(state)) return html`<span class="tag bad">${stateLabel(state.s)}</span>`;
  const tone = { heat: "heat", cool: "cool" }[state.s] || "";
  return html`<span class=${`tag ${tone}`}>${t(`hvac.${state.s}`)}</span>`;
}

export function TargetStepper({ item }) {
  const { id, state } = item;
  const target = state.a.temperature;
  const step = state.a.target_temp_step || 0.5;
  const disabled = isDown(state) || target == null;
  const move = (delta) => {
    const low = state.a.min_temp ?? 7;
    const high = state.a.max_temp ?? 35;
    const next = Math.min(high, Math.max(low, Math.round((target + delta) / step) * step));
    call("climate", "set_temperature", id, { temperature: next });
  };
  const stop = (event) => event.stopPropagation();
  return html`<span class="stepper" onClick=${stop}>
    <button type="button" class="iconbtn" disabled=${disabled} aria-label=${t("climate.lower")} title=${t("climate.lower")} onClick=${() => move(-step)}>
      <${Icon} name="minus" />
    </button>
    <span class="target" title=${t("climate.target")}>${degrees(target, step < 1 ? 1 : 0)}</span>
    <button type="button" class="iconbtn" disabled=${disabled} aria-label=${t("climate.raise")} title=${t("climate.raise")} onClick=${() => move(step)}>
      <${Icon} name="plus" />
    </button>
  </span>`;
}

export function HvacModes({ item }) {
  const { id, state } = item;
  const modes = state.a.hvac_modes || [];
  return html`<span class="seg" role="group" aria-label=${item.name}>
    ${modes.map(
      (mode) => html`<button
        type="button"
        aria-pressed=${String(state.s === mode)}
        disabled=${isDown(state)}
        onClick=${() => call("climate", "set_hvac_mode", id, { hvac_mode: mode })}
      >
        ${t(`hvac.${mode}`)}
      </button>`,
    )}
  </span>`;
}

export function FanMode({ item }) {
  const { id, state } = item;
  const modes = state.a.fan_modes || [];
  if (!modes.length) return null;
  return html`<select
    class="select"
    aria-label=${t("climate.fan")}
    title=${t("climate.fan")}
    value=${state.a.fan_mode}
    disabled=${isDown(state)}
    onChange=${(event) => call("climate", "set_fan_mode", id, { fan_mode: event.target.value })}
  >
    ${modes.map((mode) => html`<option value=${mode}>${t("climate.fan")}: ${mode}</option>`)}
  </select>`;
}

export function ClimateControl({ item, roomName }) {
  const { state } = item;
  return html`<div class="ctl">
    <div class="ctl-top">
      <span class="name">${shortName(item.name, roomName)}</span>
      <span class="value">${degrees(state.a.current_temperature)} ${t("climate.now")}</span>
      <${TargetStepper} item=${item} />
    </div>
    <div class="climate-controls"><${HvacModes} item=${item} /><${FanMode} item=${item} /></div>
  </div>`;
}

export function CoverButtons({ item }) {
  const { id, state } = item;
  const traits = coverTraits(state);
  const down = isDown(state);
  const button = (service, icon, label, enabled) =>
    enabled &&
    html`<button
      type="button"
      class="iconbtn"
      disabled=${down}
      aria-label=${`${item.name}: ${label}`}
      title=${label}
      onClick=${(event) => {
        event.stopPropagation();
        call("cover", service, id);
      }}
    >
      <${Icon} name=${icon} />
    </button>`;
  return html`<span class="stepper">
    ${button("open_cover", "up", t("cover.open"), traits.open)}
    ${button("stop_cover", "stop", t("cover.stop"), traits.stop)}
    ${button("close_cover", "down", t("cover.close"), traits.close)}
  </span>`;
}

export function coverValue(state) {
  if (isDown(state)) return stateLabel(state.s);
  const position = state.a.current_position;
  return position == null ? stateLabel(state.s) : `${num(position)} %`;
}

export function CoverControl({ item, roomName }) {
  const { id, state } = item;
  const traits = coverTraits(state);
  const down = isDown(state);
  return html`<div class="ctl">
    <div class="ctl-top">
      <span class="name">${shortName(item.name, roomName)}</span>
      <span class="value">${coverValue(state)}</span>
      <${CoverButtons} item=${item} />
    </div>
    ${traits.position &&
    !down &&
    html`<div class="ctl-line">
      <${Icon} name="blinds" />
      <${Slider}
        value=${state.a.current_position ?? 0}
        label=${`${item.name}: ${t("cover.position")}`}
        onCommit=${(value) => call("cover", "set_cover_position", id, { position: value })}
      />
      <span class="num">${coverValue(state)}</span>
    </div>`}
  </div>`;
}

export function SwitchControl({ item, roomName }) {
  const { id, state } = item;
  const domain = id.slice(0, id.indexOf("."));
  return html`<div class="ctl">
    <div class="ctl-top">
      <span class="name">${shortName(item.name, roomName)}</span>
      <span class="value">${isDown(state) ? stateLabel(state.s) : ""}</span>
      <${Toggle}
        on=${isOn(state)}
        label=${item.name}
        disabled=${isDown(state)}
        onChange=${(next) => call(domain, next ? "turn_on" : "turn_off", id)}
      />
    </div>
  </div>`;
}

/** A button for something that runs once: it confirms with a tick. */
export function RunButton({ label, icon = "play", small, onRun, disabled }) {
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
  return html`<button type="button" class=${`btn${small ? " small" : ""}${done ? " done" : ""}`} disabled=${disabled} onClick=${run}>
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
