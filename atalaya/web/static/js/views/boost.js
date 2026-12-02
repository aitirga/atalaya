// A push: a room's climate at full power for an hour, then back to the schedule (boost.py does the work).
// The room's panel shows a big button; while the push runs it glows with the time left and can be stopped.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { addStrings, clock, t } from "../i18n.js";
import { request, store, toast } from "../store.js";

addStrings("es", {
  "boost.heat": "Push de calor",
  "boost.cool": "Push de frío",
  "boost.hint": "1 h al máximo y vuelve al programa",
  "boost.until": "{n} min · hasta las {time}",
  "boost.stop": "Parar",
  "boost.starting": "Arrancando…",
});
addStrings("en", {
  "boost.heat": "Heat push",
  "boost.cool": "Cool push",
  "boost.hint": "1 h at full power, then back to the schedule",
  "boost.until": "{n} min · until {time}",
  "boost.stop": "Stop",
  "boost.starting": "Starting…",
});

const WINTER_MONTHS = new Set([10, 11, 0, 1, 2]); // November to March, as the controller counts them
const SUMMER_MONTHS = new Set([5, 6, 7, 8]); // June to September

const numberOf = (id) => {
  const value = Number(store.states[id]?.s);
  return Number.isFinite(value) ? value : null;
};

/** Heat or cool, as the server will decide it (boost.py `season`): the label of the button. */
export function boostMode(climates, now = new Date()) {
  const mode = store.states["input_select.clima_modo"]?.s;
  if (mode === "Invierno") return "heat";
  if (mode === "Verano") return "cool";
  if (WINTER_MONTHS.has(now.getMonth())) return "heat";
  if (SUMMER_MONTHS.has(now.getMonth())) return "cool";
  const readings = climates.map((item) => item.state.a.current_temperature).filter((value) => typeof value === "number");
  if (!readings.length) return "heat";
  const winter = numberOf("input_number.clima_confort_invierno") ?? 21;
  const summer = numberOf("input_number.clima_confort_verano") ?? 25;
  return readings.reduce((a, b) => a + b, 0) / readings.length < (winter + summer) / 2 ? "heat" : "cool";
}

/** The push running on any of these units: { mode, until } or null. */
export function boostOf(climates) {
  const found = climates.map((item) => store.boosts[item.id]).filter(Boolean);
  if (!found.length) return null;
  return { mode: found[0].mode, until: Math.max(...found.map((item) => item.until)) };
}

// Where each ember or snowflake starts, how big it is and how it moves: fixed, so a tile looks the same on every render.
const PARTICLES = [
  [6, 3, 3.4, 0.0, 10], [14, 2, 4.1, 1.6, -8], [22, 4, 3.0, 0.7, 14], [31, 2, 4.6, 2.4, -12],
  [39, 3, 3.6, 1.1, 8], [47, 2, 4.3, 0.3, -6], [55, 4, 3.2, 2.0, 12], [63, 2, 4.8, 0.9, -14],
  [71, 3, 3.5, 2.8, 6], [79, 2, 4.0, 1.4, -10], [87, 4, 3.3, 0.5, 12], [94, 2, 4.4, 2.2, -8],
  [18, 3, 5.0, 3.2, 4], [68, 3, 5.2, 3.6, -4],
];
const FLAKES = [
  [12, 14, 7.5, 0.0], [38, 11, 9.0, 2.6], [64, 16, 8.0, 1.2], [88, 12, 9.5, 3.8],
];

/** The room's climate at full power, drawn: embers rising from a warm glow, or snow falling over frost. */
export function BoostFx({ mode }) {
  const cool = mode === "cool";
  return html`<div class=${`boost-fx ${cool ? "cool" : "heat"}`} aria-hidden="true">
    ${PARTICLES.map(
      ([x, size, duration, delay, drift]) =>
        html`<i style=${`--x:${x}%;--s:${size + 1}px;--d:${duration * (cool ? 1.9 : 1)}s;--delay:-${delay * (cool ? 1.9 : 1)}s;--dx:${drift}px`}></i>`,
    )}
    ${cool &&
    FLAKES.map(
      ([x, size, duration, delay]) =>
        html`<b style=${`--x:${x}%;--s:${size}px;--d:${duration}s;--delay:-${delay}s`}><${Icon} name="snowflake" /></b>`,
    )}
  </div>`;
}

function useMinute() {
  const [, setTick] = useState(0);
  useEffect(() => {
    const timer = setInterval(() => setTick((value) => value + 1), 20 * 1000);
    return () => clearInterval(timer);
  }, []);
}

export function BoostButton({ areas, climates }) {
  useMinute();
  const [busy, setBusy] = useState(false);
  const usable = climates.filter((item) => !["unavailable", "unknown"].includes(item.state.s));
  if (!areas.length || !usable.length) return null;
  const running = boostOf(climates);
  const mode = running?.mode || boostMode(usable);
  const send = (action) => {
    setBusy(true);
    request("boost", { rooms: areas, action })
      .catch((error) => toast(error.message))
      .finally(() => setBusy(false));
  };
  if (running) {
    const left = Math.max(1, Math.ceil((running.until - Date.now() / 1000) / 60));
    return html`<div class=${`boost on ${running.mode}`} role="status">
      <${BoostFx} mode=${running.mode} />
      <span class="boost-icon"><${Icon} name=${running.mode === "cool" ? "snowflake" : "flame"} /></span>
      <div class="boost-text">
        <b>${t(`boost.${running.mode}`)}</b>
        <small>${t("boost.until", { n: left, time: clock(running.until) })}</small>
      </div>
      <button type="button" class="btn small" disabled=${busy} onClick=${() => send("stop")}>
        <${Icon} name="stop" /><span>${t("boost.stop")}</span>
      </button>
    </div>`;
  }
  return html`<button type="button" class=${`boost ${mode}`} disabled=${busy} onClick=${() => send("start")}>
    <span class="boost-icon"><${Icon} name=${mode === "cool" ? "snowflake" : "flame"} /></span>
    <span class="boost-text">
      <b>${busy ? t("boost.starting") : t(`boost.${mode}`)}</b>
      <small>${t("boost.hint")}</small>
    </span>
    <${Icon} name="bolt" />
  </button>`;
}
