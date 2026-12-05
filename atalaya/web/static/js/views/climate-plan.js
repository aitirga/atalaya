// What the house's climate automation is doing: its mode, what it aims at now, and a bar of the coming hours.
// A tap on it opens the schedule to change (climate-plan-sheet.js).
//
// It reads the helpers the "Clima · controlador" automation works with (mode, set points, wake-up
// and bed times, the manual pause, holidays). A house without them shows nothing.

import { html, useState } from "../../vendor/preact-htm.js";
import { useHeating } from "../charts.js";
import { Icon } from "../icons.js";
import { addStrings, ago, degrees, t } from "../i18n.js";
import { isDown, isOn } from "../model.js";
import { store } from "../store.js";
import { SectionHead, useFold } from "../ui.js";
import { PlanSheet } from "./climate-plan-sheet.js";

export const HELPERS = {
  automation: "automation.clima_controlador",
  mode: "input_select.clima_modo",
  comfort: "input_number.clima_confort_invierno",
  night: "input_number.clima_noche_invierno",
  away: "input_number.clima_ausente_invierno",
  summer: "input_number.clima_confort_verano",
  wakeWeekday: "input_datetime.clima_despertar_laborable",
  wakeWeekend: "input_datetime.clima_despertar_fin_de_semana",
  bedtime: "input_datetime.clima_hora_de_dormir",
  pauseUntil: "input_datetime.clima_pausa_hasta",
  nightMode: "input_boolean.clima_modo_noche",
  holidays: "input_boolean.casa_modo_vacaciones",
  boiler: "climate.calefaccion",
  house: "sensor.temperatura_sala_de_estar", // the living room's reading the controller works with
  eta: "sensor.clima_hora_prevista_de_confort", // when the boiler should reach its set point
};
// Who is home, as the controller reads it: Atalaya's reading (export.py), somebody on the way within the
// lead, and Home Assistant's people only when Atalaya does not say.
const PRESENCE = {
  home: "binary_sensor.atalaya_alguien_en_casa",
  arrival: "sensor.atalaya_llegada",
  lead: "input_number.clima_antelacion_llegada",
};
export const EARLY = 30; // the night ends half an hour before waking up, so the house is warm by then
const SUMMER_MARGIN = 1; // the living room's air cools once it is this far above the set point
const WINTER_MONTHS = new Set([10, 11, 0, 1, 2]); // November to March
const SUMMER_MONTHS = new Set([5, 6, 7, 8]); // June to September
const DAY = 24 * 60;
const WINDOW_BEFORE = 3; // hours of the past on the bar
const TICK = 6 * 60;

addStrings("es", {
  "plan.title": "Programa del clima",
  "plan.off": "Desactivada",
  "plan.checked": "revisado {when}",
  "plan.season.winter": "Invierno",
  "plan.season.summer": "Verano",
  "plan.season.between": "Entretiempo",
  "plan.season.manual": "Manual",
  "plan.season.holidays": "Vacaciones",
  "plan.mode": "Modo {mode}",
  "plan.now": "Ahora",
  "plan.day": "Día",
  "plan.night": "Noche",
  "plan.away": "Nadie en casa",
  "plan.live": "Ahora puesto: {what}, hasta las {time} o hasta que llegue alguien",
  "plan.live_night": "Ahora puesto: {what}, hasta las {time}",
  "plan.past_row_now": "{from}–ahora",
  "plan.cool_from": "frío desde {t}",
  "plan.no_heat": "sin calefacción",
  "plan.idle": "apagado",
  "plan.manual": "El sistema no toca nada",
  "plan.holidays": "Todo apagado",
  "plan.paused": "En pausa por un cambio a mano",
  "plan.paused_until": "pausa hasta las {time}",
  "plan.boiler": "caldera a {target} · casa a {now}",
  "plan.eta": "a {target} hacia las {time}",
  "plan.next": "A las {time}: {what}",
  "plan.tomorrow": "mañana a las {time}: {what}",
  "plan.bar": "Las próximas horas, desde hace {n} h",
  "plan.facts.away": "Sin nadie en casa baja a {t}",
  "plan.facts.turbo": "Si el salón se queda 1,5° por debajo, el aire ayuda en calor",
  "plan.facts.summer": "En verano, el aire del salón enfría solo con gente en casa y de día",
  "plan.changed": "Cambiado a mano",
  "plan.boiler_off": "Calefacción apagada",
  "plan.past": "Hoy, fuera del programa",
  "plan.past_row": "{from}–{to}",
});
addStrings("en", {
  "plan.title": "Climate schedule",
  "plan.off": "Off",
  "plan.checked": "checked {when}",
  "plan.season.winter": "Winter",
  "plan.season.summer": "Summer",
  "plan.season.between": "Mid-season",
  "plan.season.manual": "Manual",
  "plan.season.holidays": "Holidays",
  "plan.mode": "{mode} mode",
  "plan.now": "Now",
  "plan.day": "Day",
  "plan.night": "Night",
  "plan.away": "Nobody home",
  "plan.live": "Set now: {what}, until {time} or until somebody comes",
  "plan.live_night": "Set now: {what}, until {time}",
  "plan.past_row_now": "{from}–now",
  "plan.cool_from": "cooling from {t}",
  "plan.no_heat": "no heating",
  "plan.idle": "off",
  "plan.manual": "The system leaves everything alone",
  "plan.holidays": "Everything off",
  "plan.paused": "Paused after a change by hand",
  "plan.paused_until": "paused until {time}",
  "plan.boiler": "boiler at {target} · house at {now}",
  "plan.eta": "{target} by about {time}",
  "plan.next": "At {time}: {what}",
  "plan.tomorrow": "tomorrow at {time}: {what}",
  "plan.bar": "The coming hours, from {n} h ago",
  "plan.facts.away": "With nobody home it drops to {t}",
  "plan.facts.turbo": "When the living room falls 1.5° short, its air conditioner helps heat",
  "plan.facts.summer": "In summer the living room's air cools only by day, with someone home",
  "plan.changed": "Changed by hand",
  "plan.boiler_off": "Heating off",
  "plan.past": "Today, off the schedule",
  "plan.past_row": "{from}–{to}",
});

export const minutesOf = (text) => {
  const match = /^(\d{1,2}):(\d{2})/.exec(text || "");
  return match ? Number(match[1]) * 60 + Number(match[2]) : null;
};
export const clockOf = (minutes) => {
  const m = ((Math.round(minutes) % DAY) + DAY) % DAY;
  return `${String(Math.floor(m / 60)).padStart(2, "0")}:${String(m % 60).padStart(2, "0")}`;
};
const numberOf = (state) => (state && !isDown(state) && state.s !== "" ? Number(state.s) : null);
/** Whole degrees as "21°", halves as "17,5°". */
export const deg = (value) => degrees(value, value != null && Number.isInteger(Number(value)) ? 0 : 1);
export const isWeekend = (date) => date.getDay() === 0 || date.getDay() === 6;

/** The living room's reading the controller uses (an average of its sensors), else the thermostat's own. */
function houseNow(states, boiler) {
  const value = numberOf(states[HELPERS.house]);
  return Number.isFinite(value) ? value : boiler.a.current_temperature;
}

/** "19:40" when the boiler should reach its set point at the pace it has learnt, if that is still to come. */
function etaOf(states, now) {
  const state = states[HELPERS.eta];
  const when = state && !isDown(state) ? new Date(state.s) : null;
  if (!when || Number.isNaN(when.getTime()) || when <= now) return null;
  return clockOf(when.getHours() * 60 + when.getMinutes());
}

function seasonOf(mode, boiler, now) {
  if (mode === "Manual") return "manual";
  if (mode === "Invierno") return "winter";
  if (mode === "Verano") return "summer";
  if (WINTER_MONTHS.has(now.getMonth())) return "winter";
  if (SUMMER_MONTHS.has(now.getMonth())) return "summer";
  return boiler && boiler.s === "heat" ? "winter" : "between"; // April, May and October follow the house
}

/** The automation's plan around now, or null when this house does not have it. */
export function climatePlan(states, now = new Date(), everyone = false) {
  const get = (key) => states[HELPERS[key]];
  const bed = minutesOf(get("bedtime")?.s);
  const wakeAt = (date) => minutesOf(get(isWeekend(date) ? "wakeWeekend" : "wakeWeekday")?.s ?? get("wakeWeekday")?.s);
  if (bed == null || wakeAt(now) == null) return null;

  const automation = get("automation");
  const boiler = get("boiler");
  const holidays = isOn(get("holidays"));
  const season = holidays ? "holidays" : seasonOf(get("mode")?.s, boiler, now);
  const set = { day: numberOf(get("comfort")), night: numberOf(get("night")), away: numberOf(get("away")), summer: numberOf(get("summer")) };

  const what = (part) => {
    if (season === "winter") return { tone: part === "day" ? "heat" : "night", label: t(`plan.${part}`), value: deg(set[part]) };
    if (season === "summer")
      return part === "day"
        ? { tone: "cool", label: t("plan.day"), value: t("plan.cool_from", { t: deg(set.summer != null ? set.summer + SUMMER_MARGIN : null) }) }
        : { tone: "rest", label: t("plan.night"), value: t("plan.idle") };
    return { tone: "rest", label: t(`plan.${part}`), value: t("plan.no_heat") };
  };

  // The bar shows the next hours with a little of the past: from WINDOW_BEFORE hours ago, one day long.
  // Minutes count from today's midnight, so yesterday is negative and tomorrow goes past DAY.
  const minute = now.getHours() * 60 + now.getMinutes();
  const start = Math.floor(minute / 60) * 60 - WINDOW_BEFORE * 60;
  const finish = start + DAY;
  const fixed = season === "manual" || season === "holidays";

  // The night ends EARLY minutes before waking up (weekdays and weekends apart) and starts at bedtime.
  const turns = [-1, 0, 1, 2]
    .flatMap((offset) => {
      const date = new Date(now.getFullYear(), now.getMonth(), now.getDate() + offset);
      return [
        { at: offset * DAY + wakeAt(date) - EARLY, part: "day" },
        { at: offset * DAY + bed, part: "night" },
      ];
    })
    .sort((a, b) => a.at - b.at);

  let segments;
  if (fixed) {
    segments = [{ from: 0, to: DAY, tone: "rest", label: t(`plan.season.${season}`), value: t(season === "manual" ? "plan.manual" : "plan.holidays") }];
  } else {
    segments = [];
    let from = start;
    let part = [...turns].reverse().find((turn) => turn.at <= start)?.part ?? "night";
    for (const turn of turns.filter((item) => item.at > start && item.at < finish)) {
      segments.push({ from: from - start, to: turn.at - start, ...what(part) });
      from = turn.at;
      part = turn.part;
    }
    segments.push({ from: from - start, to: DAY, ...what(part) });
  }
  const ticks = [];
  for (let m = Math.ceil(start / TICK) * TICK; m <= finish; m += TICK) ticks.push({ at: m - start, label: clockOf(m).slice(0, 2) });

  const pauseEnd = Date.parse(get("pauseUntil")?.s?.replace(" ", "T") ?? "");
  const pauseLeft = (pauseEnd - now.getTime()) / 60000;
  const pause =
    !fixed && pauseLeft > 0
      ? { from: minute - start, to: Math.min(DAY, minute - start + pauseLeft), until: clockOf(minute + pauseLeft) }
      : null;

  // Somebody home? As the controller decides it, for a device that may see everyone. Another one reads it
  // off the boiler: at the away set point (and not the night's), the house is empty.
  const nightNow = isOn(get("nightMode"));
  let nobodyHome = false;
  if (everyone) {
    const atalaya = states[PRESENCE.home];
    const arriving = numberOf(states[PRESENCE.arrival]);
    const coming = arriving != null && arriving <= (numberOf(states[PRESENCE.lead]) ?? 30);
    if (atalaya && !isDown(atalaya)) nobodyHome = atalaya.s !== "on" && !coming;
    else {
      const people = Object.entries(states).filter(([id]) => id.startsWith("person."));
      nobodyHome = people.length > 0 && people.every(([, state]) => state.s !== "home") && !coming;
    }
  } else if (boiler && !isDown(boiler) && boiler.s !== "off") {
    nobodyHome = near(boiler.a.temperature, set.away) && !near(set.away, set.comfort);
  }

  let current;
  if (fixed) current = segments[0];
  else if (season === "winter" && nobodyHome && !nightNow) current = { tone: "night", label: t("plan.away"), value: deg(set.away) };
  else if (season === "winter") current = what(nightNow ? "night" : "day");
  else current = segments.find((segment) => minute - start >= segment.from && minute - start < segment.to) || segments[0];

  // What is set now, on the bar from now on, when it is not what the schedule says: until the schedule's
  // next turn (or until somebody comes home, when it is because nobody is).
  const scheduled = segments.find((segment) => minute - start >= segment.from && minute - start < segment.to);
  const live =
    !fixed && !pause && scheduled && current.value !== scheduled.value
      ? { from: minute - start, to: scheduled.to, kind: current.label === t("plan.away") ? "away" : "changed", label: current.label, value: current.value, until: clockOf(start + scheduled.to) }
      : null;

  const later = fixed ? null : turns.find((turn) => turn.at > minute);
  const next = later ? { tomorrow: later.at >= DAY, at: clockOf(later.at), ...what(later.part) } : null;

  return {
    set,
    allTurns: fixed ? [] : turns,
    midnight: new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime() / 1000,
    name: automation?.a.friendly_name || null,
    enabled: automation ? isOn(automation) : true,
    checked: automation?.a.last_triggered || null,
    mode: get("mode")?.s || null,
    season,
    segments,
    start,
    ticks,
    turns: fixed ? [] : turns.filter((turn) => turn.at > start && turn.at < finish).map((turn) => ({ at: turn.at - start, label: clockOf(turn.at) })),
    now: minute - start,
    pause,
    current,
    live,
    next,
    boiler: boiler && !isDown(boiler) ? { target: boiler.a.temperature, now: houseNow(states, boiler), on: boiler.s !== "off", eta: etaOf(states, now) } : null,
    facts:
      season === "winter"
        ? [set.away != null && t("plan.facts.away", { t: deg(set.away) }), t("plan.facts.turbo")].filter(Boolean)
        : season === "summer"
          ? [t("plan.facts.summer")]
          : [],
  };
}

const MIN_CHANGE = 10 * 60; // shorter differences are the automation catching up, not a change of plan
const near = (a, b) => a != null && b != null && Math.abs(Number(a) - Number(b)) < 0.05;

/**
 * When the boiler did not do what the schedule said, from its set points [[when, state, set point]]:
 * [{ from, to, kind: "away" | "changed" | "off", value }] in unix seconds, up to now.
 * Only winter has a schedule of set points to hold it to.
 */
export function departures(plan, targets, now = Date.now() / 1000) {
  if (plan.season !== "winter" || !targets?.length) return [];
  const minuteOf = (when) => (when - plan.midnight) / 60;
  const partAt = (when) => [...plan.allTurns].reverse().find((turn) => turn.at <= minuteOf(when))?.part ?? "night";
  // Cut at every change of set point and every turn of the schedule, and compare each piece.
  const cuts = new Set(targets.map(([when]) => when));
  for (const turn of plan.allTurns) cuts.add(plan.midnight + turn.at * 60);
  const edges = [...cuts].filter((when) => when >= targets[0][0] && when < now).sort((a, b) => a - b);
  const out = [];
  edges.forEach((from, i) => {
    const to = i + 1 < edges.length ? edges[i + 1] : now;
    const [, state, target] = [...targets].reverse().find(([when]) => when <= from) || targets[0];
    const expected = plan.set[partAt(from)];
    let kind = null;
    if (state === "off") kind = "off";
    else if (near(target, expected)) kind = null;
    else if (near(target, plan.set.away)) kind = "away";
    else if (target != null) kind = "changed";
    if (!kind) return;
    const last = out[out.length - 1];
    if (last && last.kind === kind && near(last.value, target) && Math.abs(last.to - from) < 1) last.to = to;
    else out.push({ from, to, kind, value: target });
  });
  return out.filter((item) => item.to - item.from >= MIN_CHANGE);
}

const DEPARTURE = {
  away: (item) => `${t("plan.away")} · ${deg(item.value)}`,
  changed: (item) => `${t("plan.changed")} · ${deg(item.value)}`,
  off: () => t("plan.boiler_off"),
};

const edge = (minutes) => (minutes < 40 ? " start" : minutes > DAY - 40 ? " end" : "");
const at = (minutes) => `${((minutes / DAY) * 100).toFixed(3)}%`;
const SEASON_ICON = { winter: "flame", summer: "snowflake", between: "auto", manual: "power", holidays: "walk" };

const minutesSince = (plan, when) => (when - plan.midnight) / 60;

export function ClimatePlan() {
  const fold = useFold("climate.plan");
  const [editing, setEditing] = useState(false);
  const plan = climatePlan(store.states, new Date(), store.viewer.everyone);
  // The boiler's set points since midnight (or since the bar starts, before it), to see where it left the schedule.
  const since = plan ? Math.min(plan.midnight, plan.midnight + plan.start * 60) : 0;
  const until = Math.ceil(Date.now() / 600000) * 600;
  const { heaters } = useHeating(since, until, Boolean(plan) && fold[0] && plan.season === "winter");
  if (!plan) return null;
  const boiler = heaters.find((heater) => heater.entity === HELPERS.boiler) || heaters[0];
  const past = departures(plan, boiler?.targets);
  const barStart = plan.midnight + plan.start * 60;
  const onBar = past
    .map((item) => ({ ...item, left: (item.from - barStart) / 60, right: (item.to - barStart) / 60 }))
    .filter((item) => item.right > 0)
    .map((item) => ({ ...item, left: Math.max(0, item.left) }));
  const meta = [plan.mode && plan.mode !== "Auto" ? t("plan.mode", { mode: plan.mode }) : null, plan.checked ? t("plan.checked", { when: ago(plan.checked) }) : null]
    .filter(Boolean)
    .join(" · ");
  return html`<section class="plan-section">
    <${SectionHead} title=${t("plan.title")} fold=${fold} />
    ${fold[0] &&
    html`<div class=${`card plan editable${plan.enabled ? "" : " disabled"}`} onClick=${() => setEditing(true)}>
      <div class="plan-head">
        <span class=${`plan-icon ${plan.season}`}><${Icon} name=${SEASON_ICON[plan.season]} /></span>
        <div class="plan-name">
          <b>${plan.name || t("plan.title")}</b>
          <small>${t(`plan.season.${plan.season}`)}${meta ? ` · ${meta}` : ""}</small>
        </div>
        ${!plan.enabled && html`<span class="tag warn">${t("plan.off")}</span>`}
        <button type="button" class="btn small plan-edit" aria-label=${t("edit.open_label")} aria-haspopup="dialog">
          <${Icon} name="settings" /><span>${t("edit.open")}</span>
        </button>
      </div>

      <div class="plan-now">
        <div>
          <span class="plan-kicker">${t("plan.now")}</span>
          <span class=${`plan-big ${plan.current.tone}`}>${plan.current.label} · ${plan.current.value}</span>
        </div>
        <div class="plan-side">
          ${plan.pause && html`<span class="tag warn"><${Icon} name="clock" />${t("plan.paused_until", { time: plan.pause.until })}</span>`}
          ${plan.boiler?.on &&
          html`<small>${t("plan.boiler", { target: deg(plan.boiler.target), now: degrees(plan.boiler.now, 1) })}</small>`}
          ${plan.boiler?.on &&
          plan.boiler.eta &&
          html`<span class="tag plan-eta"><${Icon} name="clock" />${t("plan.eta", { target: deg(plan.boiler.target), time: plan.boiler.eta })}</span>`}
        </div>
      </div>

      <div class="plan-track" role="img" aria-label=${t("plan.bar", { n: WINDOW_BEFORE })} title=${t("edit.open_label")}>
        <div class="plan-bar">
          ${plan.segments.map(
            (segment) => html`<div class=${`plan-seg ${segment.tone}`} style=${`left:${at(segment.from)};width:${at(segment.to - segment.from)}`} title=${`${clockOf(plan.start + segment.from)}–${clockOf(plan.start + segment.to)} · ${segment.label} · ${segment.value}`}>
              ${segment.to - segment.from >= 150 && html`<span>${segment.value}</span>`}
            </div>`,
          )}
          ${plan.live &&
          html`<div
            class=${`plan-dev live ${plan.live.kind}`}
            style=${`left:${at(plan.live.from)};width:${at(plan.live.to - plan.live.from)}`}
            title=${t(plan.live.kind === "away" ? "plan.live" : "plan.live_night", { what: `${plan.live.label.toLowerCase()}, ${plan.live.value}`, time: plan.live.until })}
          >
            ${plan.live.to - plan.live.from >= 70 && html`<span>${plan.live.value}</span>`}
          </div>`}
          ${plan.pause && html`<div class="plan-pause" style=${`left:${at(plan.pause.from)};width:${at(plan.pause.to - plan.pause.from)}`} title=${t("plan.paused")}></div>`}
          ${onBar.map(
            (item) => html`<div
              class=${`plan-dev ${item.kind}`}
              style=${`left:${at(item.left)};width:${at(item.right - item.left)}`}
              title=${`${clockOf(minutesSince(plan, item.from))}–${clockOf(minutesSince(plan, item.to))} · ${DEPARTURE[item.kind](item)}`}
            >
              ${item.right - item.left >= 70 && item.value != null && item.kind !== "off" && html`<span>${deg(item.value)}</span>`}
            </div>`,
          )}
        </div>
        <div class="plan-now-mark" style=${`left:${at(plan.now)}`}><i></i></div>
        <div class="plan-axis">
          ${plan.ticks.map((tick) => html`<span class=${`tick${edge(tick.at)}`} style=${`left:${at(tick.at)}`}>${tick.label}</span>`)}
          ${plan.turns.map((turn) => html`<span class=${`turn${edge(turn.at)}`} style=${`left:${at(turn.at)}`}>${turn.label}</span>`)}
        </div>
      </div>

      ${past.length > 0 &&
      html`<div class="plan-past">
        <span class="plan-kicker">${t("plan.past")}</span>
        <ul>
          ${past.map(
            (item) => html`<li class=${item.kind}>
              <i></i>
              <b>
                ${t(Date.now() / 1000 - item.to < 15 * 60 ? "plan.past_row_now" : "plan.past_row", {
                  from: clockOf(minutesSince(plan, item.from)),
                  to: clockOf(minutesSince(plan, item.to)),
                })}
              </b>
              <span>${DEPARTURE[item.kind](item)}</span>
            </li>`,
          )}
        </ul>
      </div>`}
      ${plan.next &&
      html`<p class="plan-next">
        <${Icon} name="clock" />
        <span>${t(plan.next.tomorrow ? "plan.tomorrow" : "plan.next", { time: plan.next.at, what: `${plan.next.label.toLowerCase()}, ${plan.next.value}` })}</span>
      </p>`}
      ${plan.facts.length > 0 && html`<ul class="plan-facts">${plan.facts.map((fact) => html`<li>${fact}</li>`)}</ul>`}
    </div>`}
    ${editing && html`<${PlanSheet} plan=${plan} onClose=${() => setEditing(false)} />`}
  </section>`;
}
