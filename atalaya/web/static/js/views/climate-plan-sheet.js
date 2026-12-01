// The climate schedule, editable: a day you drag (wake-up and bedtime), the set points, the mode and the pause.
//
// Everything writes to the helpers "Clima · controlador" reads, so Home Assistant stays the one that decides.
// Each change shows at once and is sent when the hand stops; the controller reacts to it on its own.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { addStrings, t } from "../i18n.js";
import { isDown, isOn } from "../model.js";
import { call, store } from "../store.js";
import { Sheet } from "../sheet.js";
import { Toggle } from "../ui.js";
import { EARLY, HELPERS, clockOf, deg, isWeekend, minutesOf } from "./climate-plan.js";

const DAY = 24 * 60;
const QUARTER = 15; // times move in quarters of an hour
const WAIT = 650; // ms after the last tap before a value is sent
const PAUSES = [1, 2, 4]; // hours offered for a pause
const MODES = [
  ["Auto", "auto"],
  ["Invierno", "flame"],
  ["Verano", "snowflake"],
  ["Manual", "power"],
];

addStrings("es", {
  "edit.open": "Ajustar",
  "edit.open_label": "Ajustar el programa del clima",
  "edit.saved": "Los cambios se guardan al momento en Home Assistant.",
  "edit.schedule": "Horario",
  "edit.weekdays": "Entre semana",
  "edit.weekend": "Fin de semana",
  "edit.wake": "Despertar",
  "edit.bed": "Dormir",
  "edit.bed_hint": "empieza la noche",
  "edit.ribbon": "El día: arrastra el sol para la hora de despertar y la luna para la de dormir",
  "edit.ribbon_winter": "La casa empieza a calentarse a las {from}, media hora antes de despertar, y baja a la temperatura de noche a las {bed}.",
  "edit.ribbon_other": "De {from} a {bed} es de día; el resto, de noche.",
  "edit.earlier": "{what}: 15 minutos antes",
  "edit.later": "{what}: 15 minutos después",
  "edit.temps": "Temperaturas",
  "edit.winter": "Invierno · calefacción",
  "edit.summer": "Verano · aire del salón",
  "edit.comfort": "De día",
  "edit.comfort_hint": "con la casa despierta",
  "edit.night": "De noche",
  "edit.night_hint": "mientras dormís",
  "edit.away": "Sin nadie en casa",
  "edit.away_hint": "todos fuera",
  "edit.summer_set": "Confort",
  "edit.summer_hint": "el aire enfría desde {t}",
  "edit.mode": "Modo",
  "edit.mode.Auto": "Invierno de noviembre a marzo, verano de junio a septiembre; entre medias sigue a la caldera.",
  "edit.mode.Invierno": "Calefacción según el horario, sea el mes que sea.",
  "edit.mode.Verano": "El aire del salón enfría de día, solo con alguien en casa.",
  "edit.mode.Manual": "El sistema no toca nada: mandáis vosotros.",
  "edit.more": "Más opciones",
  "edit.pause": "Pausa",
  "edit.pause_off": "Deja todo como esté; un cambio a mano pausa 2 h",
  "edit.pause_on": "hasta las {time}, luego sigue sola",
  "edit.pause_for": "{n} h",
  "edit.pause_for_label": "Pausar {n} horas",
  "edit.resume": "Reanudar",
  "edit.holidays": "Vacaciones",
  "edit.holidays_hint": "todo apagado mientras no estáis",
  "edit.auto": "Control automático",
  "edit.auto_on": "Home Assistant sigue este programa",
  "edit.auto_off": "Apagado: nadie toca la calefacción ni el aire",
});
addStrings("en", {
  "edit.open": "Adjust",
  "edit.open_label": "Adjust the climate schedule",
  "edit.saved": "Changes are saved in Home Assistant straight away.",
  "edit.schedule": "Times",
  "edit.weekdays": "Weekdays",
  "edit.weekend": "Weekend",
  "edit.wake": "Wake up",
  "edit.bed": "Bedtime",
  "edit.bed_hint": "the night begins",
  "edit.ribbon": "The day: drag the sun for wake-up time and the moon for bedtime",
  "edit.ribbon_winter": "The house starts warming up at {from}, half an hour before waking up, and drops to the night temperature at {bed}.",
  "edit.ribbon_other": "Day runs from {from} to {bed}; the rest is night.",
  "edit.earlier": "{what}: 15 minutes earlier",
  "edit.later": "{what}: 15 minutes later",
  "edit.temps": "Temperatures",
  "edit.winter": "Winter · heating",
  "edit.summer": "Summer · living room air",
  "edit.comfort": "By day",
  "edit.comfort_hint": "while you are up",
  "edit.night": "At night",
  "edit.night_hint": "while you sleep",
  "edit.away": "Nobody home",
  "edit.away_hint": "when everyone is out",
  "edit.summer_set": "Comfort",
  "edit.summer_hint": "the air cools from {t}",
  "edit.mode": "Mode",
  "edit.mode.Auto": "Winter from November to March, summer from June to September; in between it follows the boiler.",
  "edit.mode.Invierno": "Heating on the schedule, whatever the month.",
  "edit.mode.Verano": "The living room's air cools by day, only with someone home.",
  "edit.mode.Manual": "The system leaves everything alone: you are in charge.",
  "edit.more": "More options",
  "edit.pause": "Pause",
  "edit.pause_off": "Leaves everything as it is; a change by hand pauses 2 h",
  "edit.pause_on": "until {time}, then it carries on",
  "edit.pause_for": "{n} h",
  "edit.pause_for_label": "Pause for {n} hours",
  "edit.resume": "Resume",
  "edit.holidays": "Holidays",
  "edit.holidays_hint": "everything off while you are away",
  "edit.auto": "Automatic control",
  "edit.auto_on": "Home Assistant follows this schedule",
  "edit.auto_off": "Off: nothing touches heating or air",
});

const wrap = (minutes) => ((Math.round(minutes) % DAY) + DAY) % DAY;
const numberOf = (state) => (state && !isDown(state) && state.s !== "" && Number.isFinite(Number(state.s)) ? Number(state.s) : null);
const pad = (n) => String(n).padStart(2, "0");
/** A moment as input_datetime takes it: local time, "2026-12-01 18:30:00". */
const stamp = (date) =>
  `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}:00`;
const at = (minutes) => `${((minutes / DAY) * 100).toFixed(3)}%`;

/** The stretches of the day between two times, split at midnight when they cross it. */
function arcs(from, to) {
  const a = wrap(from);
  const b = wrap(to);
  if (a === b) return [];
  return a < b ? [[a, b]] : [[a, DAY], [0, b]].filter(([x, y]) => y > x);
}

/**
 * Values the hand has set and Home Assistant has not been told yet, by entity: shown at once,
 * sent WAIT ms after the last change (or straight away, or once a drag ends), and sent anyway
 * if the sheet closes first.
 */
function useDrafts() {
  const [drafts, setDrafts] = useState({});
  const waiting = useRef({});
  const send = (id) => {
    const item = waiting.current[id];
    if (!item) return;
    clearTimeout(item.timer);
    delete waiting.current[id];
    item.commit(item.value);
    setDrafts((current) => {
      const next = { ...current };
      delete next[id];
      return next;
    });
  };
  useEffect(
    () => () => {
      for (const item of Object.values(waiting.current)) {
        clearTimeout(item.timer);
        item.commit(item.value);
      }
    },
    [],
  );
  /** wait: ms before sending; 0 sends now; null holds it (a drag still going). */
  const set = (id, value, commit, wait = WAIT) => {
    clearTimeout(waiting.current[id]?.timer);
    waiting.current[id] = { value, commit, timer: null };
    setDrafts((current) => ({ ...current, [id]: value }));
    if (wait === 0) send(id);
    else if (wait != null) waiting.current[id].timer = setTimeout(() => send(id), wait);
  };
  return { drafts, set, send };
}

/** The day as a ribbon from midnight to midnight, with the sun (wake-up) and the moon (bedtime) to drag. */
function Ribbon({ wake, bed, day, night, onMove, onDone }) {
  const track = useRef(null);
  const dragging = useRef(null);
  const [active, setActive] = useState(null);
  const minuteAt = (event) => {
    const box = track.current.getBoundingClientRect();
    const fraction = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
    return wrap(Math.round((fraction * DAY) / QUARTER) * QUARTER);
  };
  const down = (event) => {
    if (event.button > 0) return;
    const handle = event.target.closest?.("[data-handle]")?.dataset.handle;
    const minute = minuteAt(event);
    // A tap on the ribbon brings the nearer of the two there.
    const which = handle || (Math.abs(minute - wake) <= Math.abs(minute - bed) ? "wake" : "bed");
    dragging.current = which;
    setActive(which);
    track.current.setPointerCapture?.(event.pointerId);
    onMove(which, minute, null);
    event.preventDefault();
  };
  const move = (event) => dragging.current && onMove(dragging.current, minuteAt(event), null);
  const up = () => {
    if (!dragging.current) return;
    onDone(dragging.current);
    dragging.current = null;
    setActive(null);
  };
  const key = (which, value) => (event) => {
    const delta = { ArrowLeft: -QUARTER, ArrowDown: -QUARTER, ArrowRight: QUARTER, ArrowUp: QUARTER, PageDown: -60, PageUp: 60 }[event.key];
    if (!delta) return;
    event.preventDefault();
    onMove(which, wrap(value + delta), WAIT);
  };

  const dayStart = wrap(wake - EARLY);
  const longest = (pieces) => pieces.reduce((best, piece) => (piece[1] - piece[0] > best[1] - best[0] ? piece : best), [0, 0]);
  const dayArcs = arcs(dayStart, bed);
  const nightArcs = arcs(bed, dayStart);
  const dayLabel = longest(dayArcs);
  const nightLabel = longest(nightArcs);
  const edge = (minutes) => (minutes < 70 ? " start" : minutes > DAY - 70 ? " end" : "");
  const handle = (which, value, icon) => html`<div
    class=${`ribbon-handle ${which}${active === which ? " active" : ""}`}
    style=${`left:${at(value)}`}
    data-handle=${which}
    role="slider"
    tabindex="0"
    aria-label=${t(which === "wake" ? "edit.wake" : "edit.bed")}
    aria-valuemin="0"
    aria-valuemax=${DAY - QUARTER}
    aria-valuenow=${value}
    aria-valuetext=${clockOf(value)}
    onKeyDown=${key(which, value)}
  >
    <span class=${`ribbon-bubble${edge(value)}`}><${Icon} name=${icon} />${clockOf(value)}</span>
    <i></i>
  </div>`;

  return html`<div class=${`ribbon${active ? " dragging" : ""}`} aria-label=${t("edit.ribbon")}>
    <div class="ribbon-track" ref=${track} onPointerDown=${down} onPointerMove=${move} onPointerUp=${up} onPointerCancel=${up}>
      <div class="ribbon-fill">
      ${nightArcs.map(([from, to]) => html`<div class=${`ribbon-seg ${night.tone}`} style=${`left:${at(from)};width:${at(to - from)}`}></div>`)}
      ${dayArcs.map(([from, to]) => html`<div class=${`ribbon-seg ${day.tone}`} style=${`left:${at(from)};width:${at(to - from)}`}></div>`)}
      ${arcs(dayStart, wake).map(([from, to]) => html`<div class=${`ribbon-warm ${day.tone}`} style=${`left:${at(from)};width:${at(to - from)}`}></div>`)}
      ${dayLabel[1] - dayLabel[0] >= 150 &&
      html`<span class="ribbon-label" style=${`left:${at((dayLabel[0] + dayLabel[1]) / 2)}`}><${Icon} name="sun" />${day.value}</span>`}
      ${nightLabel[1] - nightLabel[0] >= 150 &&
      html`<span class="ribbon-label" style=${`left:${at((nightLabel[0] + nightLabel[1]) / 2)}`}><${Icon} name="moon" />${night.value}</span>`}
      </div>
      ${handle("wake", wake, "sun")} ${handle("bed", bed, "moon")}
    </div>
    <div class="ribbon-axis" aria-hidden="true">
      ${[0, 6, 12, 18, 24].map((hour) => html`<span class=${hour === 0 ? "start" : hour === 24 ? "end" : ""} style=${`left:${at(hour * 60)}`}>${pad(hour % 24)}</span>`)}
    </div>
  </div>`;
}

function Row({ icon, tone = "", label, hint, children }) {
  return html`<div class=${`pe-row ${tone}`}>
    <span class="pe-icon"><${Icon} name=${icon} /></span>
    <div class="pe-text">
      <b>${label}</b>
      ${hint && html`<small>${hint}</small>`}
    </div>
    <div class="pe-control">${children}</div>
  </div>`;
}

function Stepper({ lower, raise, text, pending, onLower, onRaise, lowerOff, raiseOff, children }) {
  return html`<div class="pe-stepper">
    <button type="button" class="round" disabled=${lowerOff} aria-label=${lower} title=${lower} onClick=${onLower}>
      <${Icon} name="minus" />
    </button>
    <span class=${`pe-value${pending ? " pending" : ""}`}>${children || text}</span>
    <button type="button" class="round" disabled=${raiseOff} aria-label=${raise} title=${raise} onClick=${onRaise}>
      <${Icon} name="plus" />
    </button>
  </div>`;
}

export function PlanSheet({ plan, onClose }) {
  const states = store.states;
  const { drafts, set, send } = useDrafts();
  const [weekend, setWeekend] = useState(() => isWeekend(new Date()));

  const has = (key) => states[HELPERS[key]] && !isDown(states[HELPERS[key]]);
  const numberValue = (key) => drafts[HELPERS[key]] ?? numberOf(states[HELPERS[key]]);
  const timeValue = (key) => drafts[HELPERS[key]] ?? minutesOf(states[HELPERS[key]]?.s);
  const setNumber = (key, value, wait) =>
    set(HELPERS[key], value, (final) => call("input_number", "set_value", HELPERS[key], { value: final }), wait);
  const setTime = (key, minutes, wait) =>
    set(HELPERS[key], minutes, (final) => call("input_datetime", "set_datetime", HELPERS[key], { time: `${clockOf(final)}:00` }), wait);

  const wakeKey = weekend && has("wakeWeekend") ? "wakeWeekend" : "wakeWeekday";
  const wake = timeValue(wakeKey);
  const bed = timeValue("bedtime");
  const season = plan.season;
  const winter = season === "winter";
  const summer = season === "summer";
  const comfort = numberValue("comfort");
  const summerSet = numberValue("summer");
  const day = winter
    ? { tone: "heat", value: deg(comfort) }
    : summer
      ? { tone: "cool", value: t("plan.cool_from", { t: deg(summerSet != null ? summerSet + 1 : null) }) }
      : { tone: "rest", value: t("plan.day") };
  const night = winter ? { tone: "night", value: deg(numberValue("night")) } : { tone: "rest", value: summer ? t("plan.idle") : t("plan.night") };

  const timeRow = (key, icon, tone, label, hint) => {
    const value = timeValue(key);
    if (value == null) return null;
    const pending = drafts[HELPERS[key]] != null;
    return html`<${Row} icon=${icon} tone=${tone} label=${label} hint=${hint}>
      <${Stepper}
        lower=${t("edit.earlier", { what: label })}
        raise=${t("edit.later", { what: label })}
        pending=${pending}
        onLower=${() => setTime(key, wrap(value - QUARTER))} onRaise=${() => setTime(key, wrap(value + QUARTER))}>
        <label class="pe-time">
          <span>${clockOf(value)}</span>
          <input
            type="time"
            step="900"
            value=${clockOf(value)}
            aria-label=${label}
            onChange=${(event) => {
              const minutes = minutesOf(event.target.value);
              if (minutes != null) setTime(key, minutes);
            }}
          />
        </label>
      <//>
    <//>`;
  };

  const numberRow = (key, icon, tone, label, hint) => {
    const value = numberValue(key);
    if (value == null) return null;
    const attributes = states[HELPERS[key]].a;
    const step = Number(attributes.step) || 0.5;
    const low = attributes.min ?? 5;
    const high = attributes.max ?? 30;
    const to = (delta) => setNumber(key, Math.min(high, Math.max(low, Math.round((value + delta) / step) * step)));
    return html`<${Row} icon=${icon} tone=${tone} label=${label} hint=${typeof hint === "function" ? hint(value) : hint}>
      <${Stepper}
        lower=${`${label}: ${t("climate.lower")}`}
        raise=${`${label}: ${t("climate.raise")}`}
        text=${deg(value)}
        pending=${drafts[HELPERS[key]] != null}
        lowerOff=${value <= low}
        raiseOff=${value >= high}
        onLower=${() => to(-step)}
        onRaise=${() => to(step)}
      />
    <//>`;
  };

  const winterRows = [
    numberRow("comfort", "sun", "heat", t("edit.comfort"), t("edit.comfort_hint")),
    numberRow("night", "moon", "night", t("edit.night"), t("edit.night_hint")),
    numberRow("away", "walk", "night", t("edit.away"), t("edit.away_hint")),
  ].filter(Boolean);
  const summerRows = [
    numberRow("summer", "snowflake", "cool", t("edit.summer_set"), (value) => t("edit.summer_hint", { t: deg(value + 1) })),
  ].filter(Boolean);
  const groups = [
    winterRows.length > 0 && html`<div class="pe-sub">${t("edit.winter")}</div><div class="pe-card">${winterRows}</div>`,
    summerRows.length > 0 && html`<div class="pe-sub">${t("edit.summer")}</div><div class="pe-card">${summerRows}</div>`,
  ];
  if (summer) groups.reverse();

  const mode = drafts[HELPERS.mode] ?? states[HELPERS.mode]?.s;
  const options = states[HELPERS.mode]?.a.options || [];
  const pickMode = (option) => set(HELPERS.mode, option, (final) => call("input_select", "select_option", HELPERS.mode, { option: final }), 0);

  const pauseEnd = Date.parse(states[HELPERS.pauseUntil]?.s?.replace(" ", "T") ?? "");
  const paused = pauseEnd > Date.now();
  const pauseFor = (hours) => call("input_datetime", "set_datetime", HELPERS.pauseUntil, { datetime: stamp(new Date(Date.now() + hours * 3600_000)) });
  // Ending it a minute ago leaves no doubt for the controller, which compares with now().
  const resume = () => call("input_datetime", "set_datetime", HELPERS.pauseUntil, { datetime: stamp(new Date(Date.now() - 60_000)) });
  const holidays = states[HELPERS.holidays];
  const automation = states[HELPERS.automation];
  const switchTo = (id, on) => call(id.split(".")[0], on ? "turn_on" : "turn_off", id);

  const fixed = season === "manual" || season === "holidays";
  const subtitle = fixed
    ? `${t(`plan.season.${season}`)} · ${plan.current.value}`
    : `${t(`plan.season.${season}`)} · ${t("plan.now").toLowerCase()} ${plan.current.label.toLowerCase()} · ${plan.current.value}`;

  return html`<${Sheet} label=${t("plan.title")} title=${t("plan.title")} subtitle=${subtitle} onClose=${onClose} className="plan-sheet">
    <div class="group-title"><span>${t("edit.schedule")}</span></div>
    <div class="pe-card pe-day">
      ${has("wakeWeekend") &&
      html`<div class="seg pe-days" role="group" aria-label=${t("edit.schedule")}>
        <button type="button" aria-pressed=${String(!weekend)} onClick=${() => setWeekend(false)}>${t("edit.weekdays")}</button>
        <button type="button" aria-pressed=${String(weekend)} onClick=${() => setWeekend(true)}>${t("edit.weekend")}</button>
      </div>`}
      ${wake != null &&
      bed != null &&
      html`<${Ribbon}
          wake=${wake}
          bed=${bed}
          day=${day}
          night=${night}
          onMove=${(which, minutes, wait) => setTime(which === "wake" ? wakeKey : "bedtime", minutes, wait)}
          onDone=${(which) => send(HELPERS[which === "wake" ? wakeKey : "bedtime"])}
        />
        <p class="pe-note">${t(winter ? "edit.ribbon_winter" : "edit.ribbon_other", { from: clockOf(wake - EARLY), bed: clockOf(bed) })}</p>`}
    </div>
    <div class="pe-card">
      ${timeRow("wakeWeekday", "sun", "heat", t("edit.wake"), has("wakeWeekend") ? t("edit.weekdays").toLowerCase() : null)}
      ${has("wakeWeekend") && timeRow("wakeWeekend", "sun", "heat", t("edit.wake"), t("edit.weekend").toLowerCase())}
      ${timeRow("bedtime", "moon", "night", t("edit.bed"), t("edit.bed_hint"))}
    </div>

    ${(winterRows.length > 0 || summerRows.length > 0) && html`<div class="group-title"><span>${t("edit.temps")}</span></div>${groups}`}

    ${options.length > 0 &&
    html`<div class="group-title"><span>${t("edit.mode")}</span></div>
      <div class="pe-card pe-modes">
        <div class="pe-mode-grid" role="radiogroup" aria-label=${t("edit.mode")}>
          ${MODES.filter(([option]) => options.includes(option)).map(
            ([option, icon]) => html`<button type="button" role="radio" aria-checked=${String(mode === option)} class=${`pe-mode tone-${icon}`} onClick=${() => pickMode(option)}>
              <${Icon} name=${icon} /><span>${option === "Auto" ? "Auto" : t(`plan.season.${{ Invierno: "winter", Verano: "summer", Manual: "manual" }[option]}`)}</span>
            </button>`,
          )}
        </div>
        ${MODES.some(([option]) => option === mode) && html`<p class="pe-note">${t(`edit.mode.${mode}`)}</p>`}
      </div>`}

    <div class="group-title"><span>${t("edit.more")}</span></div>
    <div class="pe-card">
      ${states[HELPERS.pauseUntil] &&
      html`<${Row}
        icon="clock"
        tone=${paused ? "warn" : ""}
        label=${t("edit.pause")}
        hint=${paused ? t("edit.pause_on", { time: clockOf(new Date(pauseEnd).getHours() * 60 + new Date(pauseEnd).getMinutes()) }) : t("edit.pause_off")}
      >
        ${paused
          ? html`<button type="button" class="btn small" onClick=${resume}><${Icon} name="play" /><span>${t("edit.resume")}</span></button>`
          : html`<div class="seg pe-pauses" role="group" aria-label=${t("edit.pause")}>
              ${PAUSES.map(
                (hours) => html`<button type="button" aria-label=${t("edit.pause_for_label", { n: hours })} title=${t("edit.pause_for_label", { n: hours })} onClick=${() => pauseFor(hours)}>
                  ${t("edit.pause_for", { n: hours })}
                </button>`,
              )}
            </div>`}
      <//>`}
      ${holidays &&
      html`<${Row} icon="walk" label=${t("edit.holidays")} hint=${t("edit.holidays_hint")}>
        <${Toggle} on=${isOn(holidays)} label=${t("edit.holidays")} onChange=${(on) => switchTo(HELPERS.holidays, on)} />
      <//>`}
      ${automation &&
      html`<${Row} icon="auto" label=${t("edit.auto")} hint=${isOn(automation) ? t("edit.auto_on") : t("edit.auto_off")}>
        <${Toggle} on=${isOn(automation)} label=${t("edit.auto")} onChange=${(on) => switchTo(HELPERS.automation, on)} />
      <//>`}
    </div>
    <p class="pe-foot">${t("edit.saved")}</p>
  <//>`;
}
