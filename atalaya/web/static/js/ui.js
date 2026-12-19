// The controls shared by every view.

import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { Pills } from "./pills.js";
import { degrees, num, stateLabel, t } from "./i18n.js";
import { COLOR_PRESETS, brightnessPct, coverTraits, isDown, isOn, kelvinToRgb, lightColor, lightTraits, shortName } from "./model.js";
import { call, readPref, writePref } from "./store.js";

/** A fan speed as Home Assistant names it (auto, low, medium, high…), in words, not raw and lower-case. */
const fanLabel = (mode) => {
  const key = `climate.fan.${String(mode).toLowerCase()}`;
  const text = t(key);
  return text === key ? String(mode).replace(/^./, (c) => c.toUpperCase()) : text;
};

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

const SEND_EVERY_MS = 120;
const clamp = (value, low, high) => Math.min(high, Math.max(low, value));

/**
 * A level you set by hand and Home Assistant confirms later. Shows the hand's value
 * at once and lets go only when the real value reaches it (or after `hold` ms, if it
 * never does): echoes on the way, or the old value coming back first, do not move it.
 * It is sent when the finger lifts; `live` also sends it at most every SEND_EVERY_MS
 * while it moves, which makes the bar fight the state echoes coming back.
 */
export function useLevel(value, onCommit, { tolerance = 1, hold = 10_000, live = false } = {}) {
  const [local, setLocal] = useState(null);
  const moving = useRef(false);
  const lastSent = useRef(0);
  const trailing = useRef(null);
  const release = useRef(null);
  useEffect(
    () => () => {
      clearTimeout(trailing.current);
      clearTimeout(release.current);
    },
    [],
  );
  useEffect(() => {
    if (local != null && !moving.current && value != null && Math.abs(value - local) <= tolerance) {
      clearTimeout(release.current);
      setLocal(null);
    }
  }, [value, local]);

  const send = (next) => {
    clearTimeout(trailing.current);
    lastSent.current = Date.now();
    onCommit(next);
  };
  const set = (next, final = false) => {
    setLocal(next);
    clearTimeout(release.current);
    if (final) {
      moving.current = false;
      send(next);
      release.current = setTimeout(() => setLocal(null), hold);
      return;
    }
    moving.current = true;
    if (!live) return;
    const wait = SEND_EVERY_MS - (Date.now() - lastSent.current);
    if (wait <= 0) send(next);
    else {
      clearTimeout(trailing.current);
      trailing.current = setTimeout(() => send(next), wait);
    }
  };
  const forget = () => {
    moving.current = false;
    clearTimeout(trailing.current);
    clearTimeout(release.current);
    setLocal(null);
  };
  return { shown: local ?? value, local, set, forget, moving };
}

/**
 * Pointer handling for a bar you drag along one axis. Dragging moves the value by how far
 * the finger travels (so it never jumps under the finger); a tap sets it where you tapped.
 */
function useDrag({ shown, min, max, step, set, disabled, vertical = false, invert = false }) {
  const start = useRef(null);
  const snap = (value) => clamp(Math.round(value / step) * step, min, max);
  const fraction = (event, rect) =>
    vertical ? (event.clientY - rect.top) / rect.height : (event.clientX - rect.left) / rect.width;
  const toValue = (part) => min + (invert ? 1 - part : part) * (max - min);

  const onPointerDown = (event) => {
    if (disabled || event.button > 0) return;
    const rect = event.currentTarget.getBoundingClientRect();
    start.current = { x: event.clientX, y: event.clientY, value: shown ?? min, rect, moved: false, last: shown };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  };
  const onPointerMove = (event) => {
    const drag = start.current;
    if (!drag) return;
    const along = vertical ? event.clientY - drag.y : event.clientX - drag.x;
    const across = vertical ? event.clientX - drag.x : event.clientY - drag.y;
    if (!drag.moved && Math.abs(across) >= 6 && Math.abs(across) > Math.abs(along)) {
      start.current = null; // a swipe the other way: scrolling, or moving the sheet
      return;
    }
    if (!drag.moved && Math.abs(along) < 4) return;
    drag.moved = true;
    const size = vertical ? drag.rect.height : drag.rect.width;
    const delta = (along / size) * (max - min) * (invert ? -1 : 1);
    drag.last = snap(drag.value + delta);
    set(drag.last);
  };
  const finish = (event, cancelled) => {
    const drag = start.current;
    start.current = null;
    if (!drag) return;
    if (drag.moved) set(drag.last, true);
    else if (!cancelled) set(snap(toValue(clamp(fraction(event, drag.rect), 0, 1))), true);
  };
  const onKeyDown = (event) => {
    if (disabled) return;
    const big = Math.max(step, (max - min) / 10);
    const keys = { ArrowRight: step * 5, ArrowUp: step * 5, ArrowLeft: -step * 5, ArrowDown: -step * 5, PageUp: big, PageDown: -big };
    if (event.key in keys) set(snap((shown ?? min) + keys[event.key]), true);
    else if (event.key === "Home") set(min, true);
    else if (event.key === "End") set(max, true);
    else return;
    event.preventDefault();
  };
  return {
    onPointerDown,
    onPointerMove,
    onPointerUp: (event) => finish(event, false),
    onPointerCancel: (event) => finish(event, true),
    onKeyDown,
  };
}

/** A fat slider: the whole bar is the handle and the fill is the value. */
export function Bar({ value, min = 0, max = 100, step = 1, onCommit, name, label, idle, color, className = "", disabled, unit = " %", format }) {
  const level = useLevel(value, onCommit, { tolerance: step });
  const handlers = useDrag({ shown: level.shown, min, max, step, set: level.set, disabled });
  const shown = level.shown ?? min;
  const fill = max > min ? clamp(((shown - min) / (max - min)) * 100, 0, 100) : 0;
  const text = level.local == null && idle != null ? idle : format ? format(shown) : `${num(shown)}${unit}`;
  const face = html`<span>${name}</span><span>${text}</span>`;
  return html`<div
    class=${`bar ${className}${level.moving.current ? " drag" : ""}${disabled ? " disabled" : ""}`}
    style=${`--fill:${fill}%;${color ? `--c:${color};` : ""}`}
    role="slider"
    tabindex=${disabled ? -1 : 0}
    aria-label=${label}
    aria-valuemin=${min}
    aria-valuemax=${max}
    aria-valuenow=${shown}
    aria-valuetext=${text}
    aria-disabled=${disabled ? "true" : null}
    ...${handlers}
  >
    <div class="fill"></div>
    <div class="label">${face}</div>
    <div class="label over" aria-hidden="true">${face}</div>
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

/**
 * One light: a bar for its brightness (tap or drag), a power button, and its whites and colours.
 * Compact, as on a wide room block, the colours stay behind a button showing the light's colour.
 */
export function LightControl({ item, roomName, compact = false }) {
  const { id, state } = item;
  const down = isDown(state);
  const on = isOn(state);
  const traits = lightTraits(state);
  const [colors, setColors] = useState(false);
  const name = shortName(item.name, item.areaName || roomName);
  const color = lightColor(state);
  // Compact, an off light says nothing: its empty bar and grey button already do, and the name gets the room.
  const idle = down ? stateLabel(state.s) : on ? null : compact ? "" : stateLabel("off");
  const tints = on && (traits.temperature || traits.color);
  return html`<div class=${`device${compact ? " compact" : ""}`}>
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
      ${compact && !tints && html`<span class="tint-slot" aria-hidden="true"></span>`}
      ${compact &&
      tints &&
      html`<button
        type="button"
        class="tint"
        style=${`--c:${color}`}
        aria-expanded=${String(colors)}
        aria-label=${`${item.name}: ${t("light.color")}`}
        title=${t("light.color")}
        onClick=${() => setColors(!colors)}
      ></button>`}
      <${PowerButton} on=${on} label=${item.name} disabled=${down} onChange=${(next) => call("light", next ? "turn_on" : "turn_off", id)} />
    </div>
    ${tints && (!compact || colors) && html`<${Swatches} item=${item} traits=${traits} />`}
  </div>`;
}

const MODE_ICON = { off: "power", heat: "flame", cool: "snowflake", auto: "auto", heat_cool: "auto", dry: "drop", fan_only: "wind" };
const MODE_TONE = { heat: "heat", cool: "cool", auto: "auto", heat_cool: "auto", dry: "auto", fan_only: "auto" };

/** What a climate device is doing, as the class that tints its card. */
export const climateTone = (state) => (isDown(state) ? "down" : MODE_TONE[state.s] || "off");

/**
 * One climate device: what it is doing, the target with big buttons, and its modes.
 * Given `fold` (from useFold), the name folds it into one row that still sets the target.
 */
export function Thermostat({ item, title, subtitle, fold, children }) {
  const { id, state } = item;
  const attributes = state.a;
  const down = isDown(state);
  const step = attributes.target_temp_step || 0.5;
  const [pending, setPending] = useState(null);
  const timer = useRef(null);
  useEffect(() => () => clearTimeout(timer.current), []);
  useEffect(() => {
    if (pending != null && attributes.temperature === pending) setPending(null);
  }, [attributes.temperature]);
  const target = pending ?? attributes.temperature;
  const locked = down || target == null;
  // Taps add up on screen at once; Home Assistant gets the final target when they stop.
  const move = (delta) => {
    const low = attributes.min_temp ?? 7;
    const high = attributes.max_temp ?? 35;
    const next = Math.min(high, Math.max(low, Math.round((target + delta) / step) * step));
    setPending(next);
    clearTimeout(timer.current);
    timer.current = setTimeout(() => {
      call("climate", "set_temperature", id, { temperature: next });
      timer.current = setTimeout(() => setPending(null), 6000);
    }, 450);
  };
  // Turning off takes a second tap: a brush while scrolling must not leave the house cold.
  const [arming, setArming] = useState(false);
  const armTimer = useRef(null);
  useEffect(() => () => clearTimeout(armTimer.current), []);
  useEffect(() => setArming(false), [state.s]);
  const pick = (mode) => {
    clearTimeout(armTimer.current);
    if (mode === "off" && state.s !== "off" && !arming) {
      setArming(true);
      armTimer.current = setTimeout(() => setArming(false), 3500);
      return;
    }
    setArming(false);
    call("climate", "set_hvac_mode", id, { hvac_mode: mode });
  };
  const modes = attributes.hvac_modes || [];
  const fans = attributes.fan_modes || [];
  const [open, flip] = fold || [true, null];
  const digits = step < 1 ? 1 : 0;
  const stateText = down ? stateLabel(state.s) : t(`hvac.${state.s}`);
  const name = html`<h3>${title}</h3>
    ${subtitle && html`<p>${subtitle}</p>`}`;
  if (!open)
    return html`<article class=${`thermo folded ${climateTone(state)}`}>
      <header class="thermo-head">
        <button type="button" class="thermo-fold" aria-expanded="false" title=${t("climate.unfold")} onClick=${flip}>${name}</button>
        <div class="thermo-mini">
          <button type="button" class="round" disabled=${locked} aria-label=${`${title}: ${t("climate.lower")}`} onClick=${() => move(-step)}>
            <${Icon} name="minus" />
          </button>
          <span class=${`thermo-mini-target${pending != null ? " pending" : ""}`} title=${t("climate.target")}>${degrees(target, digits)}</span>
          <button type="button" class="round" disabled=${locked} aria-label=${`${title}: ${t("climate.raise")}`} onClick=${() => move(step)}>
            <${Icon} name="plus" />
          </button>
        </div>
        <span class="thermo-state" title=${stateText} aria-label=${stateText}>
          <${Icon} name=${down ? "alert" : MODE_ICON[state.s] || "thermo"} />
        </span>
      </header>
    </article>`;
  return html`<article class=${`thermo ${climateTone(state)}`}>
    <header class="thermo-head">
      ${flip
        ? html`<button type="button" class="thermo-fold" aria-expanded="true" title=${t("climate.fold")} onClick=${flip}>${name}</button>`
        : html`<div>${name}</div>`}
      <span class="thermo-state">
        ${!down && html`<${Icon} name=${MODE_ICON[state.s] || "thermo"} />`}${stateText}
      </span>
    </header>
    <div class="thermo-dial">
      <button type="button" class="round" disabled=${locked} aria-label=${t("climate.lower")} title=${t("climate.lower")} onClick=${() => move(-step)}>
        <${Icon} name="minus" />
      </button>
      <div class=${`thermo-target${pending != null ? " pending" : ""}`}>
        <span class="big">${degrees(target, digits)}</span>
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
          class=${mode === "off" && arming ? "arming" : undefined}
          aria-pressed=${String(state.s === mode)}
          disabled=${down}
          onClick=${() => pick(mode)}
        >
          <${Icon} name=${MODE_ICON[mode] || "thermo"} />${mode === "off" && arming ? t("hvac.off_confirm") : t(`hvac.${mode}`)}
        </button>`,
      )}
    </div>`}
    ${fans.length > 0 &&
    html`<div class="thermo-extra">
      <span class="thermo-extra-label"><${Icon} name="wind" />${t("climate.fan")}</span>
      <${Pills}
        label=${t("climate.fan")}
        value=${attributes.fan_mode}
        disabled=${down}
        onChange=${(mode) => call("climate", "set_fan_mode", id, { fan_mode: mode })}
        options=${fans.map((mode) => ({ value: mode, label: fanLabel(mode) }))}
      />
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
  return html`<${Thermostat} item=${item} title=${shortName(item.name, item.areaName || roomName)} subtitle=${climateReading(item.state)} />`;
}

const MOVING = new Set(["opening", "closing"]);

/**
 * A blind drawn as a window: the shade comes down as it closes. Drag it up or down
 * (or tap where it should stop); while it travels a line marks where it is going.
 * Only current_position is trusted: some blinds report "running" long after they stop.
 */
export function CoverControl({ item, roomName }) {
  const { id, state } = item;
  const traits = coverTraits(state);
  const down = isDown(state);
  const name = shortName(item.name, item.areaName || roomName);
  const position = state.a.current_position ?? (state.s === "open" ? 100 : state.s === "closed" ? 0 : null);
  const [goal, setGoal] = useState(null);
  const [hand, setHand] = useState(null);
  const settle = useRef(null);
  useEffect(() => () => clearTimeout(settle.current), []);
  useEffect(() => {
    if (goal == null) return undefined;
    if (position != null && Math.abs(position - goal) <= 2) {
      setGoal(null);
      return undefined;
    }
    // A blind that stops short (an obstacle, a stop pressed elsewhere) ends the wait too;
    // one that has not started yet gets a few seconds to report that it is moving.
    clearTimeout(settle.current);
    settle.current = setTimeout(() => setGoal(null), MOVING.has(state.s) ? 30000 : 8000);
    return undefined;
  }, [position, state.s, goal]);

  const send = (service, data, target) => {
    setGoal(target);
    call("cover", service, id, data);
  };
  const set = (value, final) => {
    if (!final) return setHand(value);
    setHand(null);
    return send("set_cover_position", { position: value }, value);
  };
  const usable = traits.position && !down && position != null;
  // Where it was sent to, until it gets there; a dashed line marks where it is on the way.
  const shown = hand ?? goal ?? position ?? 0;
  const handlers = useDrag({ shown, min: 0, max: 100, step: 1, set, disabled: !usable, vertical: true, invert: true });
  const moving = MOVING.has(state.s);
  const status = down
    ? stateLabel(state.s)
    : hand != null || (goal != null && !moving)
      ? `${num(hand ?? goal)} %`
      : moving
        ? `${stateLabel(state.s)}${goal != null ? ` · ${num(goal)} %` : ""}`
        : position == null
          ? stateLabel(state.s)
          : position >= 99
            ? t("cover.fully_open")
            : position <= 1
              ? t("cover.fully_closed")
              : t("cover.open_at", { pct: num(position) });
  const button = (service, icon, label, enabled, target) =>
    enabled &&
    html`<button
      type="button"
      class="blind-btn"
      disabled=${down}
      aria-label=${`${item.name}: ${label}`}
      onClick=${() => (service === "stop_cover" ? (setGoal(null), call("cover", service, id)) : send(service, {}, target))}
    >
      <${Icon} name=${icon} /><span>${label}</span>
    </button>`;

  return html`<div class=${`blind${moving ? " moving" : ""}${down ? " off-line" : ""}`}>
    <div
      class=${`window${usable ? "" : " fixed"}${hand != null ? " drag" : ""}`}
      style=${`--shut:${100 - shown}%`}
      role="slider"
      tabindex=${usable ? 0 : -1}
      aria-label=${`${item.name}: ${t("cover.position")}`}
      aria-valuemin="0"
      aria-valuemax="100"
      aria-valuenow=${shown}
      aria-valuetext=${status}
      ...${handlers}
    >
      <div class="shade"></div>
      ${goal != null && hand == null && position != null && Math.abs(position - goal) > 2 && html`<div class="goal" style=${`--to:${100 - position}%`}></div>`}
    </div>
    <div class="blind-side">
      <div class="blind-name">${name}</div>
      <div class="blind-state">${status}</div>
      <div class="blind-buttons">
        ${button("open_cover", "up", t("cover.open"), traits.open, 100)} ${button("stop_cover", "stop", t("cover.stop"), traits.stop, null)}
        ${button("close_cover", "down", t("cover.close"), traits.close, 0)}
      </div>
    </div>
  </div>`;
}

export function SwitchControl({ item, roomName }) {
  const { id, state } = item;
  const domain = id.slice(0, id.indexOf("."));
  const down = isDown(state);
  return html`<div class="switch-row">
    <span class="grow">${shortName(item.name, item.areaName || roomName)} ${down && html`<small>· ${stateLabel(state.s)}</small>`}</span>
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

/** Whether a block is open, remembered on this device; a choice never made follows `open`. */
export function useFold(key, open = true) {
  const saved = readPref(`fold.${key}`);
  const [chosen, setChosen] = useState(saved == null ? null : saved === "1");
  const shown = chosen ?? open;
  const flip = (event) => {
    event?.stopPropagation();
    setChosen(!shown);
    writePref(`fold.${key}`, shown ? "0" : "1");
  };
  return [shown, flip];
}

/** A section's title. Given `fold` (from useFold), the title folds the section and its tools hide with it. */
export function SectionHead({ title, count, fold, children }) {
  const counter = count != null && html`<span class="count">${count}</span>`;
  if (!fold)
    return html`<div class="section-head">
      <h2>${title}</h2>
      ${counter}
      <span class="grow"></span>
      ${children}
    </div>`;
  const [open, flip] = fold;
  return html`<div class=${`section-head${open ? "" : " folded"}`}>
    <h2>
      <button type="button" class="section-fold" aria-expanded=${String(open)} onClick=${flip}>
        <span>${title}</span>${counter}<${Icon} name=${open ? "up" : "down"} />
      </button>
    </h2>
    <span class="grow"></span>
    ${open && children}
  </div>`;
}

export function Kpi({ label, value, unit, sub }) {
  return html`<div class="kpi">
    <div class="label">${label}</div>
    <div class="value">${value}${unit && html` <small>${unit}</small>`}</div>
    <div class="sub">${sub || " "}</div>
  </div>`;
}
