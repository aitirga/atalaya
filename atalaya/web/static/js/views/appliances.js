// The oven, the hob, the dishwasher, the washer, the TV and the Thermomix: what they are doing,
// a few big controls, and roughly what they cost. The server says which entity plays which role.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { getJson } from "../assistant.js";
import { Icon } from "../icons.js";
import { num, t } from "../i18n.js";
import { Sheet } from "../sheet.js";
import { call, effectiveLang, store } from "../store.js";
import { Bar, SectionHead, useFold } from "../ui.js";

const ENERGY_REFRESH_MS = 5 * 60_000;
const HC_RUNNING = new Set(["run"]);
const LG_IDLE = new Set(["power_off", "initial", "end", "sleep", "standby", "pause", "reservation", "error", "off", "unknown", "unavailable", ""]);
const TV_ON = new Set(["on", "playing", "paused", "idle", "buffering"]);

const value = (entityId) => {
  const state = entityId && store.states[entityId];
  return !state || state.s === "unknown" || state.s === "unavailable" ? null : state.s;
};
const attributes = (entityId) => (entityId && store.states[entityId]?.a) || {};
const normalize = (raw) => (raw ? String(raw).split(".").pop().toLowerCase() : "");

/** "dishcare_dishwasher_program_eco_50" reads "Eco 50". */
export function programLabel(program) {
  if (!program) return null;
  let text = String(program);
  for (const marker of ["_program_", "_programme_"]) {
    if (text.includes(marker)) {
      text = text.split(marker).slice(1).join(marker);
      break;
    }
  }
  for (const prefix of ["heating_mode_", "auto_", "pre_"]) {
    if (text.startsWith(prefix) && text.length > prefix.length) {
      text = text.slice(prefix.length);
      break;
    }
  }
  text = text.replace(/_/g, " ").trim();
  const known = t(`program.${text}`);
  return known !== `program.${text}` ? known : text.charAt(0).toUpperCase() + text.slice(1);
}

/** What one appliance is doing, from its entities' states. */
export function applianceNow(appliance) {
  const roles = appliance.roles;
  const power = value(roles.power);
  const source = roles.status || roles.media;
  const unreachable = !!source && store.states[source]?.s === "unavailable";
  const state =
    normalize(value(roles.status) || value(roles.media)) || (power === "off" ? "off" : power === "on" ? "on" : unreachable ? "offline" : "");
  const running = appliance.kind === "tv" ? TV_ON.has(state) : appliance.platform === "lg_thinq" ? !LG_IDLE.has(state) : HC_RUNNING.has(state);
  let remaining = null;
  const finish = value(roles.finish);
  if (finish) {
    const end = Date.parse(finish);
    if (!Number.isNaN(end)) remaining = Math.max(0, Math.round((end - Date.now()) / 60000));
  }
  if (remaining == null && value(roles.remaining) != null) {
    const unit = attributes(roles.remaining).unit_of_measurement || "min";
    remaining = Math.round(Number(value(roles.remaining)) * (unit === "h" ? 60 : unit === "s" ? 1 / 60 : 1));
  }
  const program = value(roles.active_program) || value(roles.program);
  const programs = attributes(roles.program).options || attributes(roles.active_program).options || [];
  return {
    state,
    running,
    paused: state === "pause",
    off: !state || ["off", "inactive", "power_off", "offline"].includes(state),
    program,
    programs,
    remaining,
    progress: value(roles.progress) != null ? Number(value(roles.progress)) : null,
    door: value(roles.door),
    remoteStart: value(roles.remote_start),
    temperature: value(roles.temperature) != null ? Number(value(roles.temperature)) : null,
    setpoint: value(roles.setpoint) != null ? Number(value(roles.setpoint)) : null,
  };
}

function stateText(appliance, now) {
  const key = `appliance.state.${now.state || "unknown"}`;
  const text = t(key);
  if (text !== key) return text;
  return t(`appliance.state.${now.running ? "run" : now.off ? "off" : "unknown"}`);
}

function duration(minutes) {
  if (minutes == null) return null;
  if (minutes < 60) return t("appliance.minutes", { n: minutes });
  const hours = Math.floor(minutes / 60);
  return t("appliance.hours", { h: hours, m: String(minutes % 60).padStart(2, "0") });
}

function summary(appliance, now) {
  if (appliance.kind === "tv") {
    const media = attributes(appliance.roles.media);
    return now.running ? media.media_title || media.source || t("appliance.state.on") : t("appliance.state.off");
  }
  if (appliance.kind === "thermomix") {
    const items = Number(value(appliance.roles.shopping) || 0);
    return t(items === 1 ? "thermomix.one" : "thermomix.items", { n: items });
  }
  const parts = [stateText(appliance, now)];
  if ((now.running || now.paused) && now.program) parts.push(programLabel(now.program));
  if (now.running && now.remaining != null) parts.push(t("appliance.left", { time: duration(now.remaining) }));
  else if (!now.running && !now.off && now.program && appliance.kind !== "hob") parts.push(programLabel(now.program));
  return parts.filter(Boolean).join(" · ");
}

// ---- the TV's inputs ------------------------------------------------------------------

// What is plugged into the TV (or its tuner), as webOS names it; everything else is an app.
const DEVICE_SOURCE = /hdmi|apple tv$|^apple tv\b(?!\+)|ps\d|playstation|xbox|nintendo|switch|shield|\bpc\b|game console|chromecast|fire ?tv|blu-?ray|av\d?\b|live tv|tdt|antena|tuner|soundbar/i;

/** { devices, apps }: the inputs worth a button, and the rest. */
export function tvSources(list = []) {
  const devices = list.filter((source) => DEVICE_SOURCE.test(source));
  return { devices, apps: list.filter((source) => !devices.includes(source)) };
}

/** "PS5 Game Console" reads "PS5". */
export const sourceLabel = (source) => source.replace(/\s*game console$/i, "").replace(/^live tv$/i, t("tv.live"));

const SOURCE_ICON = (source) => (/apple tv|shield|chromecast|fire/i.test(source) ? "tv" : /ps\d|playstation|xbox|nintendo|switch|game/i.test(source) ? "gamepad" : /pc\b/i.test(source) ? "monitor" : /live tv|tdt|antena|tuner/i.test(source) ? "antenna" : "input");

function SourceChips({ entity, media, compact = false }) {
  const [apps, setApps] = useState(false);
  const { devices, apps: rest } = tvSources(media.source_list);
  const pick = (source) => call("media_player", "select_source", entity, { source });
  const chip = (source) => html`<button
    type="button"
    class=${`chip${compact ? " small" : ""}`}
    aria-pressed=${String(source === media.source)}
    onClick=${(event) => {
      event.stopPropagation();
      pick(source);
    }}
  >
    <${Icon} name=${SOURCE_ICON(source)} />${sourceLabel(source)}
  </button>`;
  return html`<div class="chips">
      ${devices.map(chip)}
      ${!compact &&
      rest.length > 0 &&
      html`<button type="button" class="chip quiet" aria-expanded=${String(apps)} onClick=${() => setApps(!apps)}>
        <${Icon} name="grid" />${t("tv.apps", { n: rest.length })}
      </button>`}
    </div>
    ${!compact && apps && html`<div class="chips apps">${rest.map(chip)}</div>`}`;
}

// MediaPlayerEntityFeature bits.
const VOLUME_MUTE = 8;
const VOLUME_SET = 4;
const VOLUME_STEP = 1024;

/**
 * The TV's volume, 0 to 100 %: drag or tap the bar, and the mute button beside it. The
 * bar stays where it was left while the TV gets there (by steps on a soundbar, see volume.py).
 */
function TvVolume({ entity, media }) {
  const features = media.supported_features ?? VOLUME_SET | VOLUME_MUTE;
  if (media.volume_level == null || !(features & (VOLUME_SET | VOLUME_STEP))) return null;
  const muted = !!media.is_volume_muted;
  const mute = t(muted ? "tv.unmute" : "tv.mute");
  return html`<div class="tv-volume-group">
    ${features & VOLUME_MUTE
      ? html`<button
          type="button"
          class=${`round tv-mute${muted ? " on" : ""}`}
          aria-pressed=${String(muted)}
          aria-label=${mute}
          title=${mute}
          onClick=${() => call("media_player", "volume_mute", entity, { is_volume_muted: !muted })}
        >
          <${Icon} name=${muted ? "mute" : "volume"} />
        </button>`
      : null}
    <${Bar}
      className=${`tv-volume${muted ? " muted" : ""}`}
      value=${Math.round(media.volume_level * 100)}
      min=${0}
      max=${100}
      name=${t("tv.volume")}
      label=${t("tv.volume")}
      idle=${muted ? t("tv.muted") : null}
      onCommit=${(level) => call("media_player", "volume_set", entity, { volume_level: level / 100 })}
    />
  </div>`;
}

/** The TV on a room's block: on/off, what is on, the inputs and the volume, without opening anything. */
export function TvStrip({ appliance, onOpen }) {
  const now = applianceNow(appliance);
  const entity = appliance.roles.media;
  const media = attributes(entity);
  const stop = (event) => event.stopPropagation();
  return html`<div class=${`tv-strip${now.running ? " on" : ""}`} onClick=${stop}>
    <button type="button" class="tv-name" onClick=${() => onOpen(appliance.id)}>
      <span class="appliance-icon"><${Icon} name="tv" /></span>
      <span class="tv-text"><b>${appliance.name}</b><small>${now.running ? (media.source ? sourceLabel(media.source) : summary(appliance, now)) : t("appliance.state.off")}</small></span>
    </button>
    ${now.running && media.source_list?.length > 0 && html`<div class="tv-sources"><${SourceChips} entity=${entity} media=${media} compact /></div>`}
    ${now.running && html`<${TvVolume} entity=${entity} media=${media} />`}
    <button
      type="button"
      class="power"
      aria-pressed=${String(now.running)}
      aria-label=${t(now.running ? "tv.off" : "tv.on")}
      title=${t(now.running ? "tv.off" : "tv.on")}
      onClick=${() => call("media_player", now.running ? "turn_off" : "turn_on", entity)}
    >
      <${Icon} name="power" />
    </button>
  </div>`;
}

/** A room's appliance at a glance: its icon, its name and what it is doing; opens its sheet. */
export function ApplianceChip({ appliance, onOpen }) {
  const now = applianceNow(appliance);
  return html`<button
    type="button"
    class=${`app-chip ${appliance.kind}${now.running ? " running" : ""}`}
    title=${`${appliance.name}: ${summary(appliance, now)}`}
    onClick=${(event) => {
      event.stopPropagation();
      onOpen(appliance.id);
    }}
  >
    <${Icon} name=${appliance.kind} /><span class="ellipsis"><b>${appliance.name}</b> ${summary(appliance, now)}</span>
  </button>`;
}

/** A row for the room sheet. */
export function ApplianceRow({ appliance, onOpen }) {
  const now = applianceNow(appliance);
  return html`<button type="button" class=${`row app-row ${appliance.kind}${now.running ? " running" : ""}`} onClick=${() => onOpen(appliance.id)}>
    <span class="row-icon"><${Icon} name=${appliance.kind} /></span>
    <span class="row-text"><b>${appliance.name}</b><small>${summary(appliance, now)}</small></span>
    <${Icon} name="chevron" />
  </button>`;
}

// ---- energy ----------------------------------------------------------------------

let energyCache = { at: 0, data: null, loading: null };

function useEnergy() {
  const [data, setData] = useState(energyCache.data);
  useEffect(() => {
    let alive = true;
    const load = () => {
      if (Date.now() - energyCache.at < ENERGY_REFRESH_MS && energyCache.data) return setData(energyCache.data);
      energyCache.loading ||= getJson("api/appliances/energy?days=7")
        .then((payload) => {
          energyCache = { at: Date.now(), data: Object.fromEntries(payload.energy.map((item) => [item.appliance, item])), loading: null };
        })
        .catch(() => {
          energyCache.loading = null;
        });
      energyCache.loading?.then(() => alive && setData(energyCache.data));
      return undefined;
    };
    load();
    const timer = setInterval(load, ENERGY_REFRESH_MS);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, []);
  return data || {};
}

const kwh = (value) => (value == null ? "–" : value < 10 ? num(value, 1) : num(value));
const money = (value) => (value == null ? "–" : `${num(value, 2)} €`);

function EnergyBlock({ report }) {
  if (!report || report.error) return null;
  const max = Math.max(...report.days.map((day) => day.kwh), 0.01);
  return html`<div class="energy">
    <div class="energy-figures">
      <div><span class="big">${kwh(report.today_kwh)}</span><small>${t("energy.today")}</small></div>
      <div><span class="big">${kwh(report.total_kwh)}</span><small>${t("energy.week", { n: report.days.length })}</small></div>
      ${report.month_kwh != null
        ? html`<div><span class="big">${money(report.month_cost)}</span><small>${t("energy.this_month", { kwh: kwh(report.month_kwh) })}</small></div>`
        : html`<div><span class="big">${money(report.month_cost_projection)}</span><small>${t("energy.month", { kwh: kwh(report.month_kwh_projection) })}</small></div>`}
    </div>
    <div class="energy-bars" role="img" aria-label=${t("energy.chart")}>
      ${report.days.map(
        (day) => html`<div class="bar-day" title=${`${day.date}: ${kwh(day.kwh)} kWh · ${money(day.cost)}`}>
          <i style=${{ height: `${Math.max(3, (day.kwh / max) * 100)}%` }}></i>
          <span>${new Date(`${day.date}T12:00`).toLocaleDateString(effectiveLang(), { weekday: "narrow" })}</span>
        </div>`,
      )}
    </div>
    <p class="energy-note">
      ${report.method === "measured" ? t("energy.measured") : t("energy.estimated", { kw: num(report.average_kw, 2), price: num(report.price_per_kwh, 2) })}
    </p>
  </div>`;
}

// ---- the section on Home ------------------------------------------------------------

function ApplianceTile({ appliance, energy, onOpen }) {
  const now = applianceNow(appliance);
  const today = energy?.today_kwh;
  return html`<article class=${`tile appliance-tile ${appliance.kind}${now.running ? " running" : ""}`}>
    <button type="button" class="tile-hit" aria-label=${appliance.name} onClick=${onOpen}></button>
    <div class="tile-head">
      <div>
        <h3>${appliance.name}</h3>
        <p>${summary(appliance, now)}</p>
      </div>
      <span class="appliance-icon"><${Icon} name=${appliance.kind} /></span>
    </div>
    <div class="tile-foot">
      ${now.running && now.progress != null
        ? html`<div class="progress" style=${{ "--p": `${Math.min(100, now.progress)}%` }}><i></i></div>`
        : html`<span class="grow"></span>`}
      ${today != null && today >= 0.05 && html`<span class="tag">≈ ${kwh(today)} kWh</span>`}
    </div>
  </article>`;
}

/** Appliances by the room they are in (rooms joined by room_groups count as one), then those in none. */
export function appliancesByRoom(rooms) {
  const groups = rooms
    .map((room) => ({ key: room.id || "other", name: room.name || t("room.other"), items: room.appliances || [] }))
    .filter((group) => group.items.length);
  const placed = new Set(groups.flatMap((group) => group.items.map((item) => item.id)));
  const loose = store.appliances.filter((item) => !placed.has(item.id));
  return loose.length ? [...groups, { key: "none", name: t("appliances.no_room"), items: loose }] : groups;
}

export function AppliancesSection({ rooms = [], onOpen }) {
  const energy = useEnergy();
  const fold = useFold("home.appliances");
  if (!store.appliances.length) return null;
  const running = store.appliances.filter((appliance) => applianceNow(appliance).running).length;
  const groups = appliancesByRoom(rooms);
  return html`<section>
    <${SectionHead} title=${t("appliances.title")} count=${running ? t("appliances.running", { n: running }) : null} fold=${fold} />
    ${fold[0] &&
    html`<div class="appliance-groups">
      ${groups.map(
        (group) => html`<div class="appliance-group" key=${group.key}>
          <div class="appliance-room"><${Icon} name="home" /><span>${group.name}</span><span class="count">${group.items.length}</span></div>
          <div class="rooms appliances">
            ${group.items.map(
              (appliance) => html`<${ApplianceTile} key=${appliance.id} appliance=${appliance} energy=${energy[appliance.id]} onOpen=${() => onOpen(appliance.id)} />`,
            )}
          </div>
        </div>`,
      )}
    </div>`}
  </section>`;
}

// ---- the sheet ------------------------------------------------------------------------

function ProgramControls({ appliance, now }) {
  const [chosen, setChosen] = useState(now.program);
  const roles = appliance.roles;
  const blocked = now.remoteStart === "off" ? t("appliance.remote_off") : now.door === "on" ? t("appliance.door_open") : null;
  const start = () => {
    if (roles.operation) return call("select", "select_option", roles.operation, { option: "start" });
    if (roles.active_program && chosen) return call("select", "select_option", roles.active_program, { option: chosen });
    if (roles.start) return call("button", "press", roles.start);
    return null;
  };
  const busy = now.running || now.paused;
  return html`
    ${now.programs.length > 0 &&
    !busy &&
    html`<div class="group-title"><span>${t("appliance.programs")}</span></div>
      <div class="chips">
        ${now.programs.map(
          (program) => html`<button type="button" class="chip" aria-pressed=${String(program === chosen)} onClick=${() => setChosen(program)}>${programLabel(program)}</button>`,
        )}
      </div>`}
    ${roles.operation && !busy && html`<p class="hint">${t("appliance.lg_course")}</p>`}
    <div class="appliance-actions">
      ${!busy &&
      (roles.operation || roles.active_program || roles.start) &&
      html`<button type="button" class="btn primary" disabled=${!!blocked || (roles.active_program && !chosen && !roles.operation)} onClick=${start}>
        <${Icon} name="play" />${t("appliance.start")}
      </button>`}
      ${now.running && roles.pause && html`<button type="button" class="btn" onClick=${() => call("button", "press", roles.pause)}><${Icon} name="pause" />${t("appliance.pause")}</button>`}
      ${now.paused && roles.resume && html`<button type="button" class="btn" onClick=${() => call("button", "press", roles.resume)}><${Icon} name="play" />${t("appliance.resume")}</button>`}
      ${busy &&
      (roles.stop || roles.operation) &&
      html`<button
        type="button"
        class="btn"
        onClick=${() => (roles.stop ? call("button", "press", roles.stop) : call("select", "select_option", roles.operation, { option: "stop" }))}
      >
        <${Icon} name="stop" />${t("appliance.stop")}
      </button>`}
    </div>
    ${blocked && !busy && html`<p class="hint warn"><${Icon} name="alert" />${blocked}</p>`}
  `;
}

function OvenTemperature({ appliance, now }) {
  const entity = appliance.roles.setpoint;
  if (!entity || now.setpoint == null) return null;
  const { min = 30, max = 275, step = 5 } = attributes(entity);
  const set = (next) => call("number", "set_value", entity, { value: Math.min(max, Math.max(min, next)) });
  return html`<div class="oven-temp">
    <button type="button" class="round" aria-label="−" onClick=${() => set(now.setpoint - step)}><${Icon} name="minus" /></button>
    <div><span class="big">${num(now.setpoint)}°</span><small>${now.temperature != null ? t("oven.now", { temp: num(now.temperature) }) : t("oven.target")}</small></div>
    <button type="button" class="round" aria-label="+" onClick=${() => set(now.setpoint + step)}><${Icon} name="plus" /></button>
  </div>`;
}

function TvControls({ appliance, now }) {
  const entity = appliance.roles.media;
  const media = attributes(entity);
  return html`<div class="appliance-actions">
      <button type="button" class=${`btn${now.running ? "" : " primary"}`} onClick=${() => call("media_player", now.running ? "turn_off" : "turn_on", entity)}>
        <${Icon} name="power" />${t(now.running ? "tv.off" : "tv.on")}
      </button>
      ${now.running &&
      html`<button type="button" class="btn" aria-label=${t("tv.play_pause")} onClick=${() => call("media_player", "media_play_pause", entity)}><${Icon} name="play" /></button>`}
    </div>
    ${now.running && html`<div class="tv-sheet-volume"><${TvVolume} entity=${entity} media=${media} /></div>`}
    ${now.running &&
    media.source_list?.length > 0 &&
    html`<div class="group-title"><span>${t("tv.source")}</span></div>
      <${SourceChips} entity=${entity} media=${media} />`}`;
}

function ThermomixControls({ appliance }) {
  const [item, setItem] = useState("");
  const list = appliance.roles.shopping;
  if (!list) return null;
  const add = (event) => {
    event.preventDefault();
    if (!item.trim()) return;
    call("todo", "add_item", list, { item: item.trim() });
    setItem("");
  };
  return html`<p class="hint">${t("thermomix.note")}</p>
    <form class="ai-input inline" onSubmit=${add}>
      <input type="text" placeholder=${t("thermomix.add")} value=${item} onInput=${(event) => setItem(event.target.value)} />
      <button type="submit" class="send" disabled=${!item.trim()} aria-label=${t("thermomix.add")}><${Icon} name="plus" /></button>
    </form>`;
}

export function AppliancePanel({ applianceId, onClose }) {
  const energy = useEnergy();
  const appliance = store.appliances.find((item) => item.id === applianceId);
  if (!appliance) return null;
  const now = applianceNow(appliance);
  const roles = appliance.roles;
  const timeLeft = now.running && now.remaining != null ? duration(now.remaining) : null;
  return html`<${Sheet}
    label=${appliance.name}
    className=${`appliance-sheet ${appliance.kind}${now.running ? " running" : ""}`}
    onClose=${onClose}
    title=${appliance.name}
    subtitle=${summary(appliance, now)}
  >
    ${(timeLeft || now.progress != null) &&
    now.running &&
    html`<div class="appliance-hero">
      ${timeLeft && html`<div><span class="big">${timeLeft}</span><small>${t("appliance.remaining")}</small></div>`}
      ${now.progress != null && html`<div class="progress large" style=${{ "--p": `${Math.min(100, now.progress)}%` }}><i></i></div>`}
    </div>`}
    ${appliance.kind === "oven" && html`<${OvenTemperature} appliance=${appliance} now=${now} />`}
    ${appliance.kind === "tv" && html`<${TvControls} appliance=${appliance} now=${now} />`}
    ${appliance.kind === "thermomix" && html`<${ThermomixControls} appliance=${appliance} />`}
    ${appliance.kind === "hob" && html`<p class="hint">${t("hob.readonly")}</p>`}
    ${!["tv", "thermomix", "hob"].includes(appliance.kind) && html`<${ProgramControls} key=${now.program} appliance=${appliance} now=${now} />`}
    ${roles.power &&
    appliance.kind !== "hob" &&
    !now.running &&
    html`<button type="button" class="btn quiet power-row" onClick=${() => call("switch", value(roles.power) === "on" ? "turn_off" : "turn_on", roles.power)}>
      <${Icon} name="power" />${t(value(roles.power) === "on" ? "appliance.power_off" : "appliance.power_on")}
    </button>`}
    ${appliance.kind !== "thermomix" &&
    html`<div class="group-title"><span>${t("energy.title")}</span></div>
      ${energy[appliance.id] ? html`<${EnergyBlock} report=${energy[appliance.id]} />` : html`<p class="hint">${t("energy.loading")}</p>`}`}
  </${Sheet}>`;
}
