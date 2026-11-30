// The house at a glance: the sky outside, a few scenes, and one tile per room.

import { html, useEffect, useState } from "../../vendor/preact-htm.js";
import { Icon, conditionIcon } from "../icons.js";
import { ago, degrees, greeting, longDate, num, t, timeOfDay, weekday } from "../i18n.js";
import { glowOf, isDown, isOn } from "../model.js";
import { call } from "../store.js";
import { ClimateControl, CoverControl, LightControl, PowerButton, RunButton, SectionHead, SwitchControl, Toggle, climateTone } from "../ui.js";

const LOW_BATTERY = 20;
const NOTICES_SHOWN = 3;
const SCENES_SHOWN = 8;
const FORECAST_DAYS = 5;
const TWILIGHT_DEGREES = 6;
const OVERCAST = new Set(["cloudy", "rainy", "pouring", "fog", "snowy", "snowy-rainy", "hail", "lightning", "lightning-rainy", "exceptional"]);
const CLIMATE_ICON = { heat: "flame", cool: "snowflake", auto: "auto" };
// Scenes that automations create on the fly, to put things back later, carry their slug as a name.
const isInternal = (item) => /^[a-z0-9]+(_[a-z0-9]+)+$/.test(item.name);

/** What is worth a look: devices you operate that stopped answering, and batteries about to run out. */
export function attention(home) {
  return [
    ...home.offline.map((item) => ({ icon: "alert", text: t("attention.unavailable", { name: item.name }) })),
    ...home.batteries
      .filter((battery) => battery.level < LOW_BATTERY)
      .map((battery) => ({ icon: "battery", text: t("attention.battery", { name: battery.name, pct: num(battery.level) }) })),
  ];
}

function useNow(everyMs = 20000) {
  const [now, setNow] = useState(() => new Date());
  useEffect(() => {
    const timer = setInterval(() => setNow(new Date()), everyMs);
    return () => clearInterval(timer);
  }, [everyMs]);
  return now;
}

/** day, cloud, twilight or night: from where the sun is, or from the clock when Home Assistant has no sun. */
export function skyOf(home, now) {
  const sun = home.sun;
  let phase;
  if (sun && !isDown(sun)) {
    const elevation = sun.a.elevation;
    phase = elevation != null && Math.abs(elevation) < TWILIGHT_DEGREES ? "twilight" : sun.s === "above_horizon" ? "day" : "night";
  } else {
    const hour = now.getHours();
    phase = hour >= 8 && hour < 19 ? "day" : hour >= 21 || hour < 6 ? "night" : "twilight";
  }
  return phase === "day" && home.weather && OVERCAST.has(home.weather.s) ? "cloud" : phase;
}

const initials = (name) =>
  name
    .split(/\s+/)
    .slice(0, 2)
    .map((word) => word[0] || "")
    .join("")
    .toUpperCase();

/** Where Home Assistant detects somebody: at home, away, or in one of its zones. */
function Presence({ person, mine }) {
  const where = person.state.s;
  const kind = where === "home" ? "home" : where === "not_home" ? "away" : isDown(person.state) ? "unknown" : "zone";
  const text = t(`who.${mine ? "me" : "other"}.${kind}`, { name: person.name, zone: where });
  const since = kind === "unknown" ? null : ago(person.state.lc);
  return html`<span class=${`pill who ${kind}`} title=${since ? `${text} · ${since}` : text}>
    <span class="avatar">${initials(person.name)}</span>${text}
  </span>`;
}

function Hero({ home }) {
  const now = useNow();
  const weather = home.weather;
  const days = (home.forecast?.daily || []).slice(0, FORECAST_DAYS);
  const lights = home.lightsOn.length;
  return html`<header class=${`hero sky-${skyOf(home, now)}`}>
    <div class="hero-top">
      <div>
        <div class="hero-date">${longDate(now)} · ${timeOfDay(now)}</div>
        <h1>${greeting(now)}</h1>
      </div>
      ${weather &&
      !isDown(weather) &&
      html`<div class="hero-weather">
        <${Icon} name=${conditionIcon(weather.s)} />
        <div>
          <div class="temp">${degrees(weather.a.temperature, 0)}</div>
          <div class="cond">${t(`weather.${weather.s}`)}</div>
        </div>
      </div>`}
    </div>
    <div class="hero-bottom">
      <div class="glance">
        ${home.lights.length > 0 &&
        html`<span class="pill">
          <${Icon} name="bulb" />${lights === 0 ? t("tile.lights.off") : lights === 1 ? t("tile.lights.one") : t("tile.lights.many", { n: lights })}
        </span>`}
        ${home.indoorAverage != null && html`<span class="pill"><${Icon} name="home" />${t("glance.indoor", { temp: degrees(home.indoorAverage) })}</span>`}
        ${home.climatesActive.length > 0 &&
        html`<span class="pill"><${Icon} name="thermo" />${t("glance.climate", { n: home.climatesActive.length })}</span>`}
        ${home.me && html`<${Presence} person=${home.me} mine />`}
        ${home.others.map((person) => html`<${Presence} key=${person.id} person=${person} />`)}
      </div>
      ${days.length > 0 &&
      html`<div class="forecast">
        ${days.map(
          (day) => html`<div class="day" title=${t(`weather.${day.condition}`)}>
            <span class="dname">${weekday(day.datetime)}</span>
            <${Icon} name=${conditionIcon(day.condition)} />
            <span><span class="hi">${degrees(day.high, 0)}</span><span class="lo">${degrees(day.low, 0)}</span></span>
          </div>`,
        )}
      </div>`}
    </div>
  </header>`;
}

function setLights(lights, on) {
  return call("light", on ? "turn_on" : "turn_off", lights.map((light) => light.id));
}

const lightsText = (count) => (count === 0 ? t("tile.lights.off") : count === 1 ? t("tile.lights.one") : t("tile.lights.many", { n: count }));

function RoomTile({ room, onOpen }) {
  const name = room.name || t("room.other");
  const usable = room.lights.filter((light) => !isDown(light.state));
  const lit = room.lights.filter((light) => isOn(light.state));
  const glow = glowOf(lit);
  const positions = room.covers.map((cover) => cover.state.a.current_position).filter((value) => value != null);
  const silent = [...room.lights, ...room.climates, ...room.covers].filter((item) => item.state.s === "unavailable").length;
  return html`<article class=${`tile${glow ? " lit" : ""}`} style=${glow ? `--glow:${glow.join(" ")}` : ""}>
    <button type="button" class="tile-hit" aria-label=${t("room.details", { name })} onClick=${onOpen}></button>
    <div class="tile-head">
      <div>
        <h3>${name}</h3>
        ${room.lights.length > 0 && html`<p>${lightsText(lit.length)}</p>`}
      </div>
      ${room.lights.length > 0 &&
      html`<${PowerButton}
        on=${lit.length > 0}
        label=${`${name}: ${t("room.lights")}`}
        disabled=${usable.length === 0}
        onChange=${(next) => setLights(usable, next)}
      />`}
    </div>
    <div class="tile-foot">
      <div class="tile-temp">
        ${room.temperature != null && html`<span class="big">${degrees(room.temperature)}</span>`}
        ${room.humidity != null && html`<small><${Icon} name="drop" />${num(room.humidity)} %</small>`}
      </div>
      <div class="tile-chips">
        ${room.climates.map((climate) => {
          const tone = climateTone(climate.state);
          if (tone === "off" || tone === "down") return null;
          return html`<span class=${`tag ${tone === "auto" ? "accent" : tone}`}>
            <${Icon} name=${CLIMATE_ICON[tone]} />${degrees(climate.state.a.temperature, 1)}
          </span>`;
        })}
        ${positions.length > 0 &&
        html`<span class="tag"><${Icon} name="blinds" />${num(positions.reduce((a, b) => a + b, 0) / positions.length)} %</span>`}
        ${silent > 0 && html`<span class="tag warn" title=${t("tile.silent", { n: silent })}><${Icon} name="alert" />${silent}</span>`}
      </div>
    </div>
  </article>`;
}

/** Everything in one room. Floats over the page instead of pushing it around. */
export function RoomPanel({ room, onClose }) {
  useEffect(() => {
    const onKey = (event) => event.key === "Escape" && onClose();
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, [onClose]);

  // A device's own settings show up as switches, a dozen at a time: they stay folded unless they are all there is.
  const [unfolded, setUnfolded] = useState(room.lights.length + room.climates.length + room.covers.length === 0);
  const name = room.name || t("room.other");
  const usable = room.lights.filter((light) => !isDown(light.state));
  const lit = room.lights.filter((light) => isOn(light.state));
  const glow = glowOf(lit);
  const reading = [room.temperature != null && degrees(room.temperature), room.humidity != null && `${num(room.humidity)} %`].filter(Boolean).join(" · ");
  const group = (title, items, Control, extra) =>
    items.length > 0 &&
    html`<div class="group-title"><span>${title}</span><span class="grow"></span>${extra}</div>
      ${items.map((item) => html`<${Control} key=${item.id} item=${item} roomName=${room.name} />`)}`;

  return html`<div class="scrim" onClick=${onClose}></div>
    <aside class=${`panel${glow ? " lit" : ""}`} style=${glow ? `--glow:${glow.join(" ")}` : ""} role="dialog" aria-modal="true" aria-label=${name}>
      <header class="panel-head">
        <div class="grow">
          <h2>${name}</h2>
          ${reading && html`<p>${reading}</p>`}
        </div>
        <button type="button" class="round" aria-label=${t("close")} title=${t("close")} onClick=${onClose}><${Icon} name="x" /></button>
      </header>
      <div class="panel-body">
        ${group(
          lightsText(lit.length),
          room.lights,
          LightControl,
          html`<${Toggle} lit on=${lit.length > 0} label=${`${name}: ${t("room.lights")}`} disabled=${usable.length === 0} onChange=${(next) => setLights(usable, next)} />`,
        )}
        ${group(t("room.climate"), room.climates, ClimateControl)} ${group(t("room.covers"), room.covers, CoverControl)}
        ${room.switches.length > 0 &&
        html`<button type="button" class="group-title fold" aria-expanded=${String(unfolded)} onClick=${() => setUnfolded(!unfolded)}>
            <span>${t("room.switches")}</span><span class="count">${room.switches.length}</span><span class="grow"></span>
            <${Icon} name=${unfolded ? "up" : "down"} />
          </button>
          ${unfolded && room.switches.map((item) => html`<${SwitchControl} key=${item.id} item=${item} roomName=${room.name} />`)}`}
      </div>
    </aside>`;
}

export function HomeView({ home, onOpenRoom }) {
  const issues = attention(home);
  const scenes = home.runnables.filter((item) => !isInternal(item)).slice(0, SCENES_SHOWN);
  return html`
    <${Hero} home=${home} />
    ${issues.length > 0 &&
    html`<div class="notices" role="status">
      ${issues.slice(0, NOTICES_SHOWN).map((issue) => html`<span class="notice"><${Icon} name=${issue.icon} />${issue.text}</span>`)}
      ${issues.length > NOTICES_SHOWN && html`<a class="notice" href="#/system">${t("attention.more", { n: issues.length - NOTICES_SHOWN })}</a>`}
    </div>`}
    ${(scenes.length > 0 || home.lights.length > 0) &&
    html`<section>
      <div class="scenes">
        ${scenes.map(
          (item) => html`<${RunButton}
            key=${item.id}
            icon=${item.id.startsWith("scene.") ? "sparkles" : "play"}
            label=${item.name}
            onRun=${() => call(item.id.split(".")[0], "turn_on", item.id)}
          />`,
        )}
        ${home.lights.length > 0 &&
        html`<${RunButton} quiet icon="power" label=${t("home.all_off")} disabled=${home.lightsOn.length === 0} onRun=${() => setLights(home.lightsOn, false)} />`}
      </div>
    </section>`}
    <section>
      <${SectionHead} title=${t("home.rooms")} />
      ${home.rooms.length === 0
        ? html`<div class="card empty">${t("home.no_rooms")}</div>`
        : html`<div class="rooms">
            ${home.rooms.map((room) => html`<${RoomTile} key=${room.id || "other"} room=${room} onOpen=${() => onOpenRoom(room.id || "other")} />`)}
          </div>`}
    </section>
  `;
}
