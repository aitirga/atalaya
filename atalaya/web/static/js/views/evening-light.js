// Settings: the living room's evening base light. With somebody at home and dark outside, in the
// evening hours, the chosen lights stay on softly even when the radar sees nobody (somebody sitting
// still at the table is not left in the dark). The automation «Salón · luz que sigue a las personas»
// reads these Home Assistant helpers; without them the card is not shown.

import { html } from "../../vendor/preact-htm.js";
import { addStrings, num, t } from "../i18n.js";
import { Icon } from "../icons.js";
import { isDown, kelvinToRgb } from "../model.js";
import { call, store } from "../store.js";
import { Bar, Toggle } from "../ui.js";

const ON = "input_boolean.luces_basal";
const LEVEL = "input_number.luces_basal_brillo";
const FROM = "input_number.luces_basal_desde";
const UNTIL = "input_number.luces_basal_hasta";
const WARMTH = "input_number.luces_calidez";
export const LAMPS = [
  { key: "cocina", icon: "pot" },
  { key: "sofa", icon: "sofa" },
  { key: "luna", icon: "moon" },
  { key: "mesa", icon: "bulb" },
];
const EVENING_WHITE = 2400; // the white of the evening hours, before the warmth setting
const DEFAULTS = { level: 18, from: 14, until: 23 };

addStrings("es", {
  "evening.title": "Luz de la tarde",
  "evening.about": "Con alguien en casa y ya de noche, estas luces se quedan encendidas suaves aunque el radar no vea a nadie.",
  "evening.switch": "Luz de la tarde",
  "evening.lamps": "Luces que se quedan encendidas",
  "evening.lamp.cocina": "Cocina",
  "evening.lamp.sofa": "Sofá",
  "evening.lamp.luna": "Luna",
  "evening.lamp.mesa": "Mesa",
  "evening.lamp.out": "Fuera",
  "evening.level": "Brillo",
  "evening.level.label": "Brillo de la luz de la tarde",
  "evening.from": "Desde",
  "evening.until": "Hasta",
  "evening.earlier": "Una hora antes",
  "evening.later": "Una hora después",
  "evening.hour": "{hour} h",
  "evening.midnight": "00 h",
  "evening.now": "Ahora en su hora: se encienden en cuanto oscurece.",
  "evening.waits": "Cada día de {from} a {until}, en cuanto oscurece. En modo noche, no.",
  "evening.off": "Apagada: solo se encienden las luces donde el radar ve a alguien.",
  "evening.none": "Elige al menos una luz.",
  "evening.people": "Con gente en el salón manda su luz de siempre, que es más alta.",
});
addStrings("en", {
  "evening.title": "Evening light",
  "evening.about": "With somebody at home and dark outside, these lights stay on softly even when the radar sees nobody.",
  "evening.switch": "Evening light",
  "evening.lamps": "Lights that stay on",
  "evening.lamp.cocina": "Kitchen",
  "evening.lamp.sofa": "Sofa",
  "evening.lamp.luna": "Moon",
  "evening.lamp.mesa": "Table",
  "evening.lamp.out": "Out",
  "evening.level": "Brightness",
  "evening.level.label": "Brightness of the evening light",
  "evening.from": "From",
  "evening.until": "Until",
  "evening.earlier": "An hour earlier",
  "evening.later": "An hour later",
  "evening.hour": "{hour}:00",
  "evening.midnight": "midnight",
  "evening.now": "In its hours now: they come on as soon as it gets dark.",
  "evening.waits": "Every day from {from} to {until}, as soon as it gets dark. Not in night mode.",
  "evening.off": "Off: lights only come on where the radar sees somebody.",
  "evening.none": "Pick at least one light.",
  "evening.people": "With people in the living room, its usual light rules, which is brighter.",
});

const usable = (state) => state && !isDown(state);
const numberOf = (state, fallback) => (usable(state) && Number.isFinite(Number(state.s)) ? Number(state.s) : fallback);
const attr = (state, key, fallback) => Number(state?.a?.[key] ?? fallback);
const lampId = (key) => `${ON}_${key}`;
export const hourText = (hour) => (hour % 24 === 0 ? t("evening.midnight") : t("evening.hour", { hour: String(hour).padStart(2, "0") }));

/** How bright a lamp looks in the preview: a soft glow that grows with the level (0-1). */
export const glowOf = (level, max) => Math.min(1, 0.28 + (0.72 * Math.max(0, level)) / Math.max(1, max));

/** Whether the hour is inside [from, until), the hours of the evening light. */
export const inHours = (hour, from, until) => from <= hour && hour < until;

function HourStepper({ name, value, low, high, onSet, disabled }) {
  return html`<div class="evening-hour">
    <span class="muted">${name}</span>
    <div class="pe-stepper">
      <button
        type="button"
        class="round"
        aria-label=${`${name}: ${t("evening.earlier")}`}
        title=${t("evening.earlier")}
        disabled=${disabled || value <= low}
        onClick=${() => onSet(value - 1)}
      >
        <${Icon} name="minus" />
      </button>
      <span class="pe-value">${hourText(value)}</span>
      <button
        type="button"
        class="round"
        aria-label=${`${name}: ${t("evening.later")}`}
        title=${t("evening.later")}
        disabled=${disabled || value >= high}
        onClick=${() => onSet(value + 1)}
      >
        <${Icon} name="plus" />
      </button>
    </div>
  </div>`;
}

export function EveningLight({ now = new Date() }) {
  const states = store.states;
  const switchState = states[ON];
  const levelState = states[LEVEL];
  if (!switchState || !levelState) return null;
  const fromState = states[FROM];
  const untilState = states[UNTIL];
  const on = switchState.s === "on";
  const level = numberOf(levelState, DEFAULTS.level);
  const from = numberOf(fromState, DEFAULTS.from);
  const until = numberOf(untilState, DEFAULTS.until);
  const lamps = LAMPS.filter(({ key }) => states[lampId(key)]).map((lamp) => ({ ...lamp, in: states[lampId(lamp.key)].s !== "off" }));
  const chosen = lamps.filter((lamp) => lamp.in).length;
  const maxLevel = attr(levelState, "max", 40);
  const warm = kelvinToRgb(EVENING_WHITE + numberOf(states[WARMTH], 0)).join(" ");
  const glow = glowOf(level, maxLevel);
  const status = !on
    ? t("evening.off")
    : chosen === 0
      ? t("evening.none")
      : inHours(now.getHours(), from, until)
        ? t("evening.now")
        : t("evening.waits", { from: hourText(from), until: hourText(until) });
  return html`<div class=${`card evening-light${on ? " on" : ""}`} style=${`--warm:${warm};--glow:${glow}`}>
    <div class="evening-head">
      <span class="evening-icon" aria-hidden="true"><${Icon} name="moon" /></span>
      <div>
        <strong>${t("evening.title")}</strong>
        <p class="muted">${t("evening.about")}</p>
      </div>
      <${Toggle}
        on=${on}
        lit=${on}
        label=${t("evening.switch")}
        disabled=${isDown(switchState)}
        onChange=${(value) => call("input_boolean", value ? "turn_on" : "turn_off", ON)}
      />
    </div>
    <div class="evening-lamps" role="group" aria-label=${t("evening.lamps")}>
      ${lamps.map(
        (lamp) => html`<button
          type="button"
          class=${`evening-lamp${lamp.in ? " in" : ""}`}
          aria-pressed=${String(lamp.in)}
          disabled=${!on || isDown(states[lampId(lamp.key)])}
          onClick=${() => call("input_boolean", lamp.in ? "turn_off" : "turn_on", lampId(lamp.key))}
        >
          <span class="evening-bulb"><${Icon} name=${lamp.icon} /></span>
          <span>${t(`evening.lamp.${lamp.key}`)}</span>
          <small>${lamp.in ? `${num(level)} %` : t("evening.lamp.out")}</small>
        </button>`,
      )}
    </div>
    <${Bar}
      className="light"
      value=${level}
      min=${attr(levelState, "min", 3)}
      max=${maxLevel}
      step=${attr(levelState, "step", 1)}
      name=${t("evening.level")}
      label=${t("evening.level.label")}
      color=${`rgb(${warm})`}
      disabled=${!on || isDown(levelState)}
      onCommit=${(value) => call("input_number", "set_value", LEVEL, { value })}
    />
    ${fromState &&
    untilState &&
    html`<div class="evening-hours">
      <${HourStepper}
        name=${t("evening.from")}
        value=${from}
        low=${attr(fromState, "min", 10)}
        high=${Math.min(attr(fromState, "max", 22), until - 1)}
        disabled=${!on || isDown(fromState)}
        onSet=${(value) => call("input_number", "set_value", FROM, { value })}
      />
      <${HourStepper}
        name=${t("evening.until")}
        value=${until}
        low=${Math.max(attr(untilState, "min", 16), from + 1)}
        high=${attr(untilState, "max", 24)}
        disabled=${!on || isDown(untilState)}
        onSet=${(value) => call("input_number", "set_value", UNTIL, { value })}
      />
    </div>`}
    <small class="evening-status">${status} ${on && chosen > 0 ? t("evening.people") : ""}</small>
  </div>`;
}
