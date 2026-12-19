// The robot vacuum: what it is doing and where, its map, the rooms to send it to, how it cleans
// and what needs changing. The server says which entity plays which role (see vacuums.py).

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { clock, num, t } from "../i18n.js";
import { call, effectiveLang, store } from "../store.js";
import { useStripMenu } from "./quick-actions.js";

const MAP_REFRESH_BUSY_MS = 4000;
const MAP_REFRESH_IDLE_MS = 60_000;
const LOW_LEFT = 15; // % of life left at which a brush or filter is worth changing

const value = (entityId) => {
  const state = entityId && store.states[entityId];
  return !state || state.s === "unknown" || state.s === "unavailable" ? null : state.s;
};
const number = (entityId) => (value(entityId) == null || Number.isNaN(Number(value(entityId))) ? null : Number(value(entityId)));
const attributes = (entityId) => (entityId && store.states[entityId]?.a) || {};
const translated = (prefix, raw) => {
  if (raw == null) return null;
  const key = `${prefix}.${raw}`;
  const text = t(key);
  if (text !== key) return text;
  const plain = String(raw).replace(/_/g, " ");
  return plain.charAt(0).toUpperCase() + plain.slice(1);
};

// Dreame room types: 1 living room, 2 bedroom, 3 study, 4 kitchen, 5 dining, 6 bathroom, 7 balcony,
// 8 corridor, 9 utility, 10 closet, 12 office, 13 gym, 14 games, 15 second bedroom.
const ROOM_ICON = { 1: "sofa", 2: "bed", 3: "book", 4: "pot", 5: "pot", 6: "bath", 7: "plant", 8: "steps", 9: "box", 10: "hanger", 11: "monitor", 12: "monitor", 13: "bolt", 14: "gamepad", 15: "bed" };
const ROOM_BY_NAME = [
  [/sal[oó]n|living|estar/i, "sofa"],
  [/dormitorio|habitaci|bed|cuarto/i, "bed"],
  [/cocina|kitchen|comedor|dining/i, "pot"],
  [/ba[ñn]o|aseo|bath|toilet|wc/i, "bath"],
  [/pasillo|hall|corridor|entrada|recibidor/i, "steps"],
  [/estudio|despacho|office|study/i, "book"],
  [/terraza|balc|jard/i, "plant"],
];
export const roomIcon = (room) => ROOM_ICON[room.type] || ROOM_BY_NAME.find(([pattern]) => pattern.test(room.name || ""))?.[1] || "home";

/** What the robot is doing, from its entities' states. */
export function robotNow(robot) {
  const vacuum = store.states[robot.entity];
  const a = vacuum?.a || {};
  const raw = vacuum?.s ?? "unavailable";
  const detail = value(robot.roles.state) || a.status || null;
  const error = value(robot.roles.error);
  const failed = raw === "error" || (error != null && !/^(no_?error|none|ok|0)$/i.test(error));
  const phase =
    raw === "unavailable" || raw === "unknown" ? "off" : failed ? "error" : ["cleaning", "paused", "returning", "docked"].includes(raw) ? raw : "idle";
  const battery = number(robot.roles.battery) ?? (a.battery_level != null ? Number(a.battery_level) : a.battery != null ? Number(a.battery) : null);
  const maps = a.rooms && typeof a.rooms === "object" ? a.rooms : {};
  const rooms = (maps[a.selected_map] || Object.values(maps)[0] || []).filter((room) => room && room.id != null);
  const room = value(robot.roles.room);
  return {
    phase,
    detail,
    error: failed ? error || raw : null,
    battery,
    charging: phase === "docked" && (/charg/.test(detail || "") ? detail !== "charging_completed" : battery != null && battery < 100),
    progress: number(robot.roles.progress),
    area: number(robot.roles.area),
    minutes: number(robot.roles.time),
    room: phase === "cleaning" || phase === "paused" ? room : null,
    rooms,
    current: a.current_segment || null,
    queued: new Set(a.active_segments || []),
    done: new Set(a.completed_segments || []),
    busy: phase === "cleaning" || phase === "paused" || phase === "returning",
  };
}

function headline(robot, now) {
  if (now.phase === "docked") return t(now.charging ? "robot.charging" : "robot.phase.docked");
  return t(`robot.phase.${now.phase}`);
}

// ---- the last clean ------------------------------------------------------------------

const lastRuns = new Map(); // robot -> { last: { start, end, minutes } | null, days }

/** When the robot last cleaned, from its history; asked again each time it comes back. */
function useLastRun(entity, busy) {
  const [answer, setAnswer] = useState(lastRuns.get(entity));
  useEffect(() => {
    if (busy) return undefined;
    let alive = true;
    fetch(`api/vacuum/last/${entity}`)
      .then((response) => (response.ok ? response.json() : Promise.reject(new Error(String(response.status)))))
      .then(
        (data) => {
          lastRuns.set(entity, data);
          if (alive) setAnswer(data);
        },
        () => {},
      );
    return () => {
      alive = false;
    };
  }, [entity, busy]);
  return answer;
}

/** "hoy, de 10:30 a 11:18", "ayer, de…", "el martes, de 9:30 a 10:15", "el 12 de noviembre". */
export function whenText(start, end, today = new Date()) {
  const at = new Date(start * 1000);
  const midnight = (date) => new Date(date.getFullYear(), date.getMonth(), date.getDate()).getTime();
  const days = Math.round((midnight(today) - midnight(at)) / 86_400_000);
  const span = { from: clock(start), to: clock(end) };
  if (days <= 0) return t("robot.when.today", span);
  if (days === 1) return t("robot.when.yesterday", span);
  if (days < 7) return t("robot.when.weekday", { day: at.toLocaleDateString(effectiveLang(), { weekday: "long" }), ...span });
  return t("robot.when.date", { date: at.toLocaleDateString(effectiveLang(), { day: "numeric", month: "long" }) });
}

function lastClean(now, history) {
  if (now.busy) return null;
  if (history?.last) {
    const when = t("robot.last_when", { when: whenText(history.last.start, history.last.end) });
    // The robot's own sensors give the minutes as a stat; without them, the history does.
    return now.minutes == null ? `${when} · ${num(history.last.minutes)} min` : when;
  }
  if (history && history.last === null) return t("robot.no_recent", { n: history.days });
  return now.area != null && now.minutes != null && now.area > 0 ? t("robot.last", { area: num(now.area), min: num(now.minutes) }) : null;
}

/** "Sale a las 10:30": while today's clean is still to come and the keeper will see to it. */
function keeperDue(robot, now, history) {
  const due = store.robotKeeper[robot.id]?.due;
  if (now.busy || !due || due * 1000 <= Date.now()) return null;
  // Already cleaned today (its own timetable, or somebody): the keeper will find nothing to do.
  const last = history?.last;
  if (last && last.minutes >= 10 && new Date(last.end * 1000).toDateString() === new Date().toDateString()) return null;
  return t("robot.keeper_due", { time: clock(due) });
}

function subline(robot, now, history) {
  const parts = [];
  if (now.room) parts.push(t("robot.cleaning_in", { room: now.room }));
  if (now.phase === "error") parts.push(translated("robot.error", now.error));
  else if (now.detail && !["charging", "charging_completed", "idle", "paused", "returning"].includes(now.detail)) parts.push(translated("robot.state", now.detail));
  if (now.busy && now.queued.size > 1) parts.push(t("robot.rooms_of", { done: now.done.size, n: now.queued.size }));
  parts.push(lastClean(now, history));
  parts.push(keeperDue(robot, now, history));
  return parts.filter(Boolean).join(" · ");
}

export const robotSummary = (robot, now = robotNow(robot)) => [headline(robot, now), now.battery != null ? `${num(now.battery)} %` : null].filter(Boolean).join(" · ");

// ---- the robot itself, seen from above ------------------------------------------------

function RobotDial({ now }) {
  const showing = now.busy && now.progress != null ? "progress" : "battery";
  const reading = showing === "progress" ? now.progress : now.battery;
  const level = Math.max(0, Math.min(100, reading ?? 0));
  const radius = 92;
  const length = 2 * Math.PI * radius;
  return html`<div class=${`robot-dial ${now.phase}${now.charging ? " charging" : ""}`}>
    <svg viewBox="0 0 220 220" aria-hidden="true">
      <circle class="dial-track" cx="110" cy="110" r=${radius} />
      <circle class="dial-arc" cx="110" cy="110" r=${radius} stroke-dasharray=${`${(level / 100) * length} ${length}`} transform="rotate(-90 110 110)" />
      <g class="waves"><circle cx="110" cy="110" r="58" /><circle cx="110" cy="110" r="58" /></g>
      <g class="bot">
        <circle class="bot-body" cx="110" cy="110" r="56" />
        <path class="bot-bumper" d="M68 84a56 56 0 0 1 84 0" />
        <circle class="bot-lidar" cx="110" cy="96" r="15" />
        <circle class="bot-lidar-eye" cx="110" cy="96" r="5" />
        <rect class="bot-button" x="100" y="128" width="20" height="5" rx="2.5" />
      </g>
      <g class="brush left"><path d="M66 70l-12-6M66 70l-4 13M66 70l13-3" /></g>
      <g class="brush right"><path d="M154 70l12-6M154 70l4 13M154 70l-13-3" /></g>
    </svg>
    <div class="dial-figure">
      <b>${reading != null ? html`${num(level)}<small>%</small>` : "–"}</b>
      <span>${t(showing === "progress" ? "robot.progress" : "robot.battery")}</span>
    </div>
  </div>`;
}

function HeroActions({ robot, now }) {
  const entity = robot.entity;
  const go = (service) => call("vacuum", service, entity);
  const big = (icon, label, service, primary = false) =>
    html`<button type="button" class=${`robot-btn${primary ? " primary" : ""}`} onClick=${() => go(service)}><${Icon} name=${icon} /><span>${label}</span></button>`;
  if (now.phase === "off") return null;
  return html`<div class="robot-actions">
    ${now.phase === "cleaning" && big("pause", t("robot.pause"), "pause", true)}
    ${now.phase === "paused" && big("play", t("robot.resume"), "start", true)}
    ${now.phase === "returning" && big("pause", t("robot.pause"), "pause", true)}
    ${(now.phase === "docked" || now.phase === "idle") && big("play", t("robot.clean_all"), "start", true)}
    ${(now.busy || now.phase === "error" || now.phase === "idle") && now.phase !== "returning" && big("dock", t("robot.home"), "return_to_base")}
    ${big("pin", t("robot.locate"), "locate")}
  </div>`;
}

function Hero({ robot, now }) {
  const history = useLastRun(robot.entity, now.busy);
  const sub = subline(robot, now, history);
  // A run that cleaned nothing (building the map, washing the mops) is not worth showing.
  const run = now.busy || (now.area != null && now.area > 0);
  return html`<section class=${`robot-hero ${now.phase}`}>
    <div class="robot-copy">
      <div class="robot-kicker"><${Icon} name="robot" /><span>${robot.name}</span></div>
      <h1>${headline(robot, now)}</h1>
      ${sub && html`<p class="robot-sub">${sub}</p>`}
      <div class="robot-stats">
        ${now.battery != null &&
        html`<span class="robot-stat"><${Icon} name=${now.charging ? "bolt" : "battery"} /><b>${num(now.battery)} %</b><small>${t("robot.battery")}</small></span>`}
        ${run && now.area != null && html`<span class="robot-stat"><${Icon} name="area" /><b>${num(now.area)} m²</b><small>${t(now.busy ? "robot.cleaned" : "robot.last_area")}</small></span>`}
        ${run && now.minutes != null && html`<span class="robot-stat"><${Icon} name="clock" /><b>${num(now.minutes)} min</b><small>${t(now.busy ? "robot.running" : "robot.last_time")}</small></span>`}
      </div>
      <${HeroActions} robot=${robot} now=${now} />
    </div>
    <${RobotDial} now=${now} />
  </section>`;
}

// ---- the map ---------------------------------------------------------------------------

function MapCard({ robot, now }) {
  const camera = robot.roles.map;
  const [stamp, setStamp] = useState(Date.now());
  const [broken, setBroken] = useState(false);
  useEffect(() => {
    if (!camera) return undefined;
    const timer = setInterval(() => setStamp(Date.now()), now.busy ? MAP_REFRESH_BUSY_MS : MAP_REFRESH_IDLE_MS);
    return () => clearInterval(timer);
  }, [camera, now.busy]);
  if (!camera) return null;
  // The picture keeps loading while hidden, so a map that failed once (Home Assistant restarting) comes back.
  return html`<section class="card robot-card robot-map" style=${broken ? "display: none" : ""}>
    <div class="robot-card-head">
      <h2>${t("robot.map")}</h2>
      ${now.busy && html`<span class="live"><i></i>${t("robot.live")}</span>`}
    </div>
    <div class="map-frame">
      <img src=${`api/vacuum/map/${camera}?t=${Math.floor(stamp / 1000)}`} alt=${t("robot.map_of", { name: robot.name })} onLoad=${() => setBroken(false)} onError=${() => setBroken(true)} />
    </div>
  </section>`;
}

// ---- rooms -----------------------------------------------------------------------------

function RoomsCard({ robot, now }) {
  const [chosen, setChosen] = useState([]);
  const [repeats, setRepeats] = useState(1);
  if (!robot.rooms_service || now.rooms.length === 0) return null;
  const [domain, service] = robot.rooms_service.split(".");
  const toggle = (id) => setChosen(chosen.includes(id) ? chosen.filter((item) => item !== id) : [...chosen, id]);
  const clean = () => {
    // The robot cleans them in the order they were picked.
    call(domain, service, robot.entity, { segments: chosen, repeats });
    setChosen([]);
  };
  const badge = (room) => {
    if (now.busy && room.id === now.current) return html`<span class="room-badge now"><i></i>${t("robot.room.now")}</span>`;
    if (now.busy && now.done.has(room.id)) return html`<span class="room-badge done"><${Icon} name="check" />${t("robot.room.done")}</span>`;
    if (now.busy && now.queued.has(room.id)) return html`<span class="room-badge queued">${t("robot.room.queued")}</span>`;
    return null;
  };
  return html`<section class="card robot-card robot-rooms">
    <div class="robot-card-head">
      <h2>${t("robot.rooms")}</h2>
      <span class="muted">${chosen.length ? t("robot.chosen", { n: chosen.length }) : t("robot.pick")}</span>
    </div>
    <div class="room-grid">
      ${now.rooms.map((room, index) => {
        const order = chosen.indexOf(room.id);
        return html`<button
          type="button"
          key=${room.id}
          class=${`room-pick${room.id === now.current && now.busy ? " current" : ""}${now.busy && now.done.has(room.id) ? " cleaned" : ""}`}
          style=${{ "--hue": (index * 57 + 205) % 360 }}
          aria-pressed=${String(order >= 0)}
          onClick=${() => toggle(room.id)}
        >
          <span class="room-icon"><${Icon} name=${roomIcon(room)} /></span>
          <span class="room-name">${room.name}</span>
          ${order >= 0 ? html`<span class="room-order">${order + 1}</span>` : badge(room)}
        </button>`;
      })}
    </div>
    <div class="room-foot">
      <div class="seg" role="group" aria-label=${t("robot.repeats")}>
        ${[1, 2, 3].map((n) => html`<button type="button" aria-pressed=${String(repeats === n)} onClick=${() => setRepeats(n)}>${n}×</button>`)}
      </div>
      <span class="grow"></span>
      ${chosen.length > 0 && html`<button type="button" class="btn small" onClick=${() => setChosen([])}>${t("robot.clear")}</button>`}
      <button type="button" class="btn primary" disabled=${chosen.length === 0 || now.phase === "off"} onClick=${clean}>
        <${Icon} name="play" /><span>${chosen.length ? t(chosen.length === 1 ? "robot.clean_one" : "robot.clean_n", { n: chosen.length }) : t("robot.clean_rooms")}</span>
      </button>
    </div>
  </section>`;
}

// ---- how it cleans ---------------------------------------------------------------------

function Choice({ label, icon, entity, options, current, onPick, prefix }) {
  if (!options?.length) return null;
  return html`<div class="robot-choice">
    <div class="choice-label"><${Icon} name=${icon} /><span>${label}</span></div>
    <div class="seg" role="group" aria-label=${label}>
      ${options.map(
        (option) => html`<button type="button" key=${option} aria-pressed=${String(option === current)} onClick=${() => onPick(option)}>${translated(prefix, option)}</button>`,
      )}
    </div>
  </div>`;
}

function ModesCard({ robot }) {
  const pick = (entity) => (option) => call("select", "select_option", entity, { option });
  const roles = robot.roles;
  const vacuum = attributes(robot.entity);
  const suction = roles.suction
    ? { options: attributes(roles.suction).options, current: value(roles.suction), onPick: pick(roles.suction) }
    : { options: vacuum.fan_speed_list, current: vacuum.fan_speed, onPick: (fan_speed) => call("vacuum", "set_fan_speed", robot.entity, { fan_speed }) };
  const choices = [
    roles.mode && html`<${Choice} label=${t("robot.mode")} icon="sparkles" options=${attributes(roles.mode).options} current=${value(roles.mode)} onPick=${pick(roles.mode)} prefix="robot.mode" />`,
    html`<${Choice} label=${t("robot.suction")} icon="wind" prefix="robot.suction" ...${suction} />`,
    roles.mop && html`<${Choice} label=${t("robot.mop")} icon="drop" options=${attributes(roles.mop).options} current=${value(roles.mop)} onPick=${pick(roles.mop)} prefix="robot.mop" />`,
  ].filter(Boolean);
  if (!roles.mode && !roles.mop && !suction.options?.length) return null;
  return html`<section class="card robot-card robot-modes">
    <div class="robot-card-head"><h2>${t("robot.how")}</h2></div>
    ${choices}
  </section>`;
}

// ---- care ------------------------------------------------------------------------------

const partName = (entityId) => {
  const key = entityId.replace(/^sensor\.[a-z0-9_]*?_(main_brush|side_brush|filter|mop_pad|sensor_dirty|tank_filter|silver_ion|detergent|squeegee|deodorizer|wheel_dirty|scale_inhibitor|dirty_water_channel_dirty)_left$/, "$1");
  const text = t(`robot.part.${key}`);
  return text !== `robot.part.${key}` ? text : attributes(entityId).friendly_name || key;
};

const stationName = (entityId) => {
  const key = entityId.match(/_(clean_water_tank|dirty_water_tank|dust_bag|detergent)_status$/)?.[1];
  const text = key && t(`robot.station_part.${key}`);
  return text && text !== `robot.station_part.${key}` ? text : attributes(entityId).friendly_name || entityId;
};

function CareCard({ robot }) {
  const parts = robot.consumables.map((entityId) => ({ entityId, left: number(entityId) })).filter((part) => part.left != null);
  const station = robot.station.map((entityId) => ({ entityId, state: value(entityId) })).filter((item) => item.state != null);
  const totalArea = number(robot.roles.total_area);
  const count = number(robot.roles.count);
  if (!parts.length && !station.length) return null;
  const due = parts.filter((part) => part.left <= LOW_LEFT).length;
  return html`<section class="card robot-card robot-care">
    <div class="robot-card-head">
      <h2>${t("robot.care")}</h2>
      ${due > 0 ? html`<span class="tag warn">${t(due === 1 ? "robot.due_one" : "robot.due_n", { n: due })}</span>` : html`<span class="tag ok">${t("robot.all_good")}</span>`}
    </div>
    <div class="parts">
      ${parts.map(
        (part) => html`<div key=${part.entityId} class=${`part${part.left <= LOW_LEFT ? " low" : part.left <= 40 ? " mid" : ""}`}>
          <span class="part-name">${partName(part.entityId)}</span>
          <span class="part-bar" style=${{ "--p": `${Math.max(2, Math.min(100, part.left))}%` }}><i></i></span>
          <span class="part-left">${num(part.left)} %</span>
        </div>`,
      )}
    </div>
    ${station.length > 0 &&
    html`<div class="station">
      ${station.map((item) => {
        const fine = /^(installed|normal|ok|no_warning|enabled|idle|0)$/i.test(item.state);
        return html`<span key=${item.entityId} class=${`tag ${fine ? "" : "warn"}`}>${stationName(item.entityId)}: ${translated("robot.station", item.state)}</span>`;
      })}
    </div>`}
    ${totalArea != null && html`<p class="robot-total">${t(count != null ? "robot.total_count" : "robot.total", { area: num(totalArea), n: num(count) })}</p>`}
  </section>`;
}

// ---- what needs somebody ---------------------------------------------------------------

const NOTICE_ICON = { no_water: "drop", low_water: "drop", dirty_tank: "drop", offline: "wifi", stuck: "pause" };

/** The keeper's notices (robot_keeper.py): the same ones Casa's tab and its Robot panel count. */
function Notices({ robot }) {
  const notices = store.robotKeeper[robot.id]?.notices || [];
  if (!notices.length) return null;
  return html`<section class="robot-notices">
    ${notices.map((notice) => {
      const hint = notice.kind === "error" ? translated("robot.error", notice.detail) : t(`robot.notice.${notice.kind}.${notice.dry ? "dry" : "hint"}`);
      return html`<div key=${notice.kind} class=${`robot-notice ${notice.kind}`} role="status">
        <span class="robot-notice-icon"><${Icon} name=${NOTICE_ICON[notice.kind] || "alert"} /></span>
        <span class="robot-notice-text"><b>${t(`robot.notice.${notice.kind}`)}</b><small>${hint}</small></span>
      </div>`;
    })}
  </section>`;
}

// ---- the page (Casa › Robot), and its strip on Life ------------------------------------

export function RobotView() {
  const robots = store.vacuums || [];
  if (!robots.length) return html`<div class="card empty">${t("robot.none")}</div>`;
  return html`${robots.map((robot) => {
    const now = robotNow(robot);
    return html`<div class="robot-page" key=${robot.id}>
      <${Hero} robot=${robot} now=${now} />
      <${Notices} robot=${robot} />
      <div class="robot-grid">
        <div class="robot-col">
          <${RoomsCard} robot=${robot} now=${now} />
          <${MapCard} robot=${robot} now=${now} />
        </div>
        <div class="robot-col">
          <${ModesCard} robot=${robot} />
          <${CareCard} robot=${robot} />
        </div>
      </div>
    </div>`;
  })}`;
}

/**
 * The robot on Life, while it is worth a look: what it is doing (or the first thing it needs from
 * somebody), a progress line while it cleans, one button; opens its panel in Casa.
 */
export function RobotStrip({ robot, now = robotNow(robot) }) {
  const notice = store.robotKeeper[robot.id]?.notices?.[0];
  const [service, icon, label] =
    now.phase === "cleaning" || now.phase === "returning"
      ? ["pause", "pause", t("robot.pause")]
      : now.phase === "paused"
        ? ["start", "play", t("robot.resume")]
        : ["start", "play", t("robot.clean_all")];
  const [hold, floating] = useStripMenu([
    now.phase !== "off" && { id: "go", label, icon, run: () => call("vacuum", service, robot.entity) },
    !["docked", "off", "returning"].includes(now.phase) && { id: "dock", label: t("life.menu.robot_dock"), icon: "dock", run: () => call("vacuum", "return_to_base", robot.entity) },
    { id: "open", label: t("life.menu.robot_open"), icon: "robot", place: robot.name, run: () => (location.hash = "#/casa/tools/robot") },
  ]);
  return html`<div class=${`robot-strip ${now.phase}${notice ? " needs" : ""}`}>
    <a class="robot-strip-main" href="#/casa/tools/robot" aria-haspopup="menu" ...${hold}>
      <span class="robot-strip-icon"><${Icon} name=${notice ? NOTICE_ICON[notice.kind] || "alert" : "robot"} /></span>
      <span class="robot-strip-text"><b>${robot.name}</b><small>${notice ? t(`robot.notice.${notice.kind}`) : robotSummary(robot, now)}</small></span>
      ${now.busy && now.progress != null && html`<span class="robot-strip-bar" style=${{ "--p": `${Math.min(100, now.progress)}%` }}><i></i></span>`}
    </a>
    ${now.phase !== "off" &&
    html`<button type="button" class="power" aria-label=${label} title=${label} aria-pressed=${String(now.phase === "cleaning")} onClick=${() => call("vacuum", service, robot.entity)}>
      <${Icon} name=${icon} />
    </button>`}
    ${floating}
  </div>`;
}
