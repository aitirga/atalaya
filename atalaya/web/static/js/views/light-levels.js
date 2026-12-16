// Settings: the automatic lights' warmth and intensity, and the evening light (evening-light.js). Home Assistant helpers
// (light_levels.py) that the house's automations and Atalaya's own lamps read alike.

import { html } from "../../vendor/preact-htm.js";
import { addStrings, num, t } from "../i18n.js";
import { isDown, kelvinToRgb } from "../model.js";
import { call, store } from "../store.js";
import { Bar, SectionHead } from "../ui.js";
import { EveningLight } from "./evening-light.js";

const WARMTH = "input_number.luces_calidez";
const INTENSITY = "input_number.luces_intensidad";
const DEFAULT_INTENSITY = 85;
// The whites of the hour and the living room's brightness by day and in the small hours, before the settings.
const WHITES = { day: 2700, evening: 2400, night: 2200 };
const ROOM = { day: 75, late: 35 };

addStrings("es", {
  "lights.auto": "Luces automáticas",
  "lights.auto.about": "Cómo se ven las luces en modo automático: la luz que sigue a las personas, la entrada, la mesa y el modo cine.",
  "lights.warmth": "Calidez",
  "lights.warmth.label": "Calidez de las luces automáticas",
  "lights.warmth.hint": "De día {day} K · tarde {evening} K · noche {night} K",
  "lights.intensity": "Intensidad",
  "lights.intensity.label": "Intensidad de las luces automáticas",
  "lights.intensity.hint": "El brillo del salón de día; de madrugada, {late} %",
});
addStrings("en", {
  "lights.auto": "Automatic lights",
  "lights.auto.about": "How the lights look in automatic mode: the light that follows people, the hallway, the table and cinema mode.",
  "lights.warmth": "Warmth",
  "lights.warmth.label": "Warmth of the automatic lights",
  "lights.warmth.hint": "Day {day} K · evening {evening} K · night {night} K",
  "lights.intensity": "Intensity",
  "lights.intensity.label": "Intensity of the automatic lights",
  "lights.intensity.hint": "The living room's brightness by day; in the small hours, {late} %",
});

const numberOf = (state) => (state && !isDown(state) && state.s !== "" && Number.isFinite(Number(state.s)) ? Number(state.s) : null);
const scaled = (percent, factor) => Math.min(100, Math.max(1, Math.round(percent * factor)));

export function LightLevels() {
  const warmthState = store.states[WARMTH];
  const intensityState = store.states[INTENSITY];
  if (!warmthState && !intensityState) return null;
  const shift = numberOf(warmthState) ?? 0;
  const percent = numberOf(intensityState) ?? DEFAULT_INTENSITY;
  const attr = (state, key, fallback) => Number(state?.a?.[key] ?? fallback);
  // The bar fills as the lights get warmer: its value is the shift turned around.
  const coldest = attr(warmthState, "max", 1000);
  const warmest = attr(warmthState, "min", -500);
  const whites = (moved) => ({
    day: num(WHITES.day + moved),
    evening: num(WHITES.evening + moved),
    night: num(WHITES.night + moved),
  });
  return html`<section>
    <${SectionHead} title=${t("lights.auto")} />
    <div class="card light-levels">
      <p class="muted">${t("lights.auto.about")}</p>
      ${warmthState &&
      html`<div class="light-level">
        <${Bar}
          className="light"
          value=${-shift}
          min=${-coldest}
          max=${-warmest}
          step=${attr(warmthState, "step", 50)}
          name=${t("lights.warmth")}
          label=${t("lights.warmth.label")}
          color=${`rgb(${kelvinToRgb(WHITES.day + shift).join(" ")})`}
          format=${(value) => `${num(WHITES.day - value)} K`}
          disabled=${isDown(warmthState)}
          onCommit=${(value) => call("input_number", "set_value", WARMTH, { value: -value })}
        />
        <small>${t("lights.warmth.hint", whites(shift))}</small>
      </div>`}
      ${intensityState &&
      html`<div class="light-level">
        <${Bar}
          className="light"
          value=${percent}
          min=${attr(intensityState, "min", 20)}
          max=${attr(intensityState, "max", 100)}
          step=${attr(intensityState, "step", 5)}
          name=${t("lights.intensity")}
          label=${t("lights.intensity.label")}
          disabled=${isDown(intensityState)}
          onCommit=${(value) => call("input_number", "set_value", INTENSITY, { value })}
        />
        <small>${t("lights.intensity.hint", { late: scaled(ROOM.late, percent / ROOM.day) })}</small>
      </div>`}
    </div>
    <${EveningLight} />
  </section>`;
}
