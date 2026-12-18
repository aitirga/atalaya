// Settings: the automatic lights' warmth and intensity, and the evening light (evening-light.js). Home Assistant helpers
// (light_levels.py) that the house's automations and Atalaya's own lamps read alike.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { addStrings, num, t } from "../i18n.js";
import { isDown, kelvinToRgb } from "../model.js";
import { call, store } from "../store.js";
import { Bar, SectionHead, Toggle } from "../ui.js";
import { EveningLight, LAMPS } from "./evening-light.js";

const WARMTH = "input_number.luces_calidez";
const INTENSITY = "input_number.luces_intensidad";
const DUSK = "input_boolean.luces_atardecer";
const PROGRESS = "input_text.luces_atardecer_nivel";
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
  "lights.intensity.hint": "Brillo general de día. De madrugada baja al {late} %.",
  "lights.presence": "Salón · brillo por presencia",
  "lights.presence.link": "Ajustar luces del salón",
  "lights.presence.about": "Elige el brillo máximo de cada luz al detectar a alguien. La intensidad general, el modo noche y el modo cine pueden dejarla más tenue.",
  "lights.presence.label": "Brillo máximo de {lamp} por presencia",
  "lights.presence.less": "Bajar {lamp} un punto",
  "lights.presence.more": "Subir {lamp} un punto",
  "lights.presence.manual": "Si cambias una luz a mano, se respeta tu ajuste hasta que vuelva al modo automático.",
  "lights.presence.offline": "Sin conexión",
  "lights.dusk": "Encendido progresivo",
  "lights.dusk.about": "Al caer la luz natural, las luces suben poco a poco hasta el brillo que les toca. La cocina empieza antes.",
  "lights.dusk.dia": "En espera hasta que baje la luz de la tarde.",
  "lights.dusk.noche": "Ya es de noche. Se aplican los niveles habituales.",
  "lights.dusk.fallback": "Sin datos recientes. Se aplican los niveles habituales.",
  "lights.dusk.progress": "Porcentaje del brillo automático",
  "lights.dusk.salon": "Salón",
  "lights.dusk.cocina": "Cocina",
});
addStrings("en", {
  "lights.auto": "Automatic lights",
  "lights.auto.about": "How the lights look in automatic mode: the light that follows people, the hallway, the table and cinema mode.",
  "lights.warmth": "Warmth",
  "lights.warmth.label": "Warmth of the automatic lights",
  "lights.warmth.hint": "Day {day} K · evening {evening} K · night {night} K",
  "lights.intensity": "Intensity",
  "lights.intensity.label": "Intensity of the automatic lights",
  "lights.intensity.hint": "Daytime brightness. In the small hours it drops to {late}%.",
  "lights.presence": "Living room · presence lighting",
  "lights.presence.link": "Adjust living room lights",
  "lights.presence.about": "Choose each light’s maximum brightness when someone is detected. Overall brightness, night mode and cinema mode can dim it further.",
  "lights.presence.label": "Maximum brightness of {lamp} on presence",
  "lights.presence.less": "Dim {lamp} by one point",
  "lights.presence.more": "Brighten {lamp} by one point",
  "lights.presence.manual": "Manual changes take priority until the light returns to automatic mode.",
  "lights.presence.offline": "Offline",
  "lights.dusk": "Gradual lighting",
  "lights.dusk.about": "As daylight fades, the lights gradually reach their automatic brightness. The kitchen starts earlier.",
  "lights.dusk.dia": "Waiting for the afternoon light to fade.",
  "lights.dusk.noche": "It’s dark outside. The usual levels apply.",
  "lights.dusk.fallback": "No recent data. The usual levels apply.",
  "lights.dusk.progress": "Percentage of automatic brightness",
  "lights.dusk.salon": "Living room",
  "lights.dusk.cocina": "Kitchen",
});

const numberOf = (state) => (state && !isDown(state) && state.s !== "" && Number.isFinite(Number(state.s)) ? Number(state.s) : null);
const scaled = (percent, factor) => Math.min(100, Math.max(1, Math.round(percent * factor)));
const limitId = (key) => `input_number.luces_presencia_${key}`;
const LIGHTS_PATH = "#/system/luces";
const scrollToLights = () => document.getElementById("presence-lights")?.scrollIntoView({ block: "center" });

export function LightSettingsLink() {
  if (!LAMPS.some(({ key }) => store.states[limitId(key)])) return null;
  return html`<a class="btn small presence-link" href=${LIGHTS_PATH}
    onClick=${() => { if (location.hash === LIGHTS_PATH) scrollToLights(); }}>
    <${Icon} name="bulb" />${t("lights.presence.link")}
  </a>`;
}

function PresenceLight({ lamp }) {
  const id = limitId(lamp.key);
  const state = store.states[id];
  const level = numberOf(state);
  const name = t(`evening.lamp.${lamp.key}`);
  const min = Number(state.a?.min ?? 1);
  const max = Number(state.a?.max ?? 100);
  const step = Number(state.a?.step ?? 1);
  const set = (value) => call("input_number", "set_value", id, { value: Math.max(min, Math.min(max, value)) });
  const adjust = (up) => html`<button type="button" class="round"
    aria-label=${t(up ? "lights.presence.more" : "lights.presence.less", { lamp: name })}
    disabled=${level == null || (up ? level >= max : level <= min)}
    onClick=${() => set(level + (up ? step : -step))}>
    <${Icon} name=${up ? "plus" : "minus"} />
  </button>`;
  return html`<div class="presence-limit">
    ${adjust(false)}
    <${Bar} className="light" value=${level ?? min} min=${min} max=${max} step=${step}
      name=${html`<span><${Icon} name=${lamp.icon} />${name}</span>`}
      label=${t("lights.presence.label", { lamp: name })} disabled=${level == null}
      idle=${level == null ? t("lights.presence.offline") : null} onCommit=${set} />
    ${adjust(true)}
  </div>`;
}

function DuskLight() {
  const state = store.states[DUSK];
  const on = state?.s === "on";
  const [now, setNow] = useState(Date.now);
  useEffect(() => {
    if (!on) return;
    const timer = setInterval(() => setNow(Date.now()), 15000);
    return () => clearInterval(timer);
  }, [on]);
  if (!state) return null;
  let level;
  try { level = JSON.parse(store.states[PROGRESS]?.s || "null"); } catch { /* Helper is unavailable. */ }
  const rooms = ["salon", "cocina"];
  const valid = level?.fase === "tarde" && Number.isFinite(level.t) && Math.abs(now / 1000 - level.t) < 240 &&
    rooms.every((key) => Number.isInteger(level[key]) && level[key] >= 0 && level[key] <= 100);
  const phase = ["dia", "noche"].includes(level?.fase) ? level.fase : "fallback";
  return html`<div class="dusk-light">
    <div class="dusk-head">
      <strong>${t("lights.dusk")}</strong>
      <${Toggle} on=${on} lit=${on} label=${t("lights.dusk")} disabled=${isDown(state)}
        onChange=${(value) => call("input_boolean", value ? "turn_on" : "turn_off", DUSK)} />
    </div>
    <small>${t("lights.dusk.about")}</small>
    ${isDown(state) ? html`<small>${t("lights.presence.offline")}</small>` : on && (valid
      ? html`<small>${t("lights.dusk.progress")}</small>
          <div class="dusk-levels">${rooms.map((key) => html`<div key=${key}>
            <span>${t("lights.dusk." + key)}<b>${level[key]} %</b></span>
            <i aria-hidden="true" style=${{ "--progress": level[key] + "%" }}></i>
          </div>`)}</div>`
      : html`<small>${t("lights.dusk." + phase)}</small>`)}
  </div>`;
}

function PresenceLights({ lamps }) {
  useEffect(() => {
    let frame;
    const visit = () => {
      cancelAnimationFrame(frame);
      if (location.hash === LIGHTS_PATH) frame = requestAnimationFrame(scrollToLights);
    };
    visit();
    addEventListener("hashchange", visit);
    return () => {
      cancelAnimationFrame(frame);
      removeEventListener("hashchange", visit);
    };
  }, []);
  return html`<div class="card presence-lights" id="presence-lights" role="group" aria-label=${t("lights.presence")}>
    <div class="evening-head">
      <span class="evening-icon" aria-hidden="true"><${Icon} name="sun" /></span>
      <div>
        <strong>${t("lights.presence")}</strong>
        <p class="muted">${t("lights.presence.about")}</p>
      </div>
    </div>
    ${lamps.map((lamp) => html`<${PresenceLight} key=${lamp.key} lamp=${lamp} />`)}
    <small>${t("lights.presence.manual")}</small>
    <${DuskLight} />
  </div>`;
}

export function LightLevels() {
  const warmthState = store.states[WARMTH];
  const intensityState = store.states[INTENSITY];
  const lamps = LAMPS.filter(({ key }) => store.states[limitId(key)]);
  if (!warmthState && !intensityState && !lamps.length) return null;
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
    ${(warmthState || intensityState) && html`<div class="card light-levels">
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
    </div>`}
    ${lamps.length > 0 && html`<${PresenceLights} lamps=${lamps} />`}
    <${EveningLight} />
  </section>`;
}
