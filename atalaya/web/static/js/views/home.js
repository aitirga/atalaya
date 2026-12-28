// Life: the house at a glance. The sky outside, a few scenes, what is going on right now (the robot,
// the TV, a new episode, the list), and one tile per room. The deep stuff lives in Casa (casa.js).

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { LifeSummary } from "../nutrition/brief.js";
import { canSeeNutrition,nutritionPerson } from "../nutrition/page.js";
import { Icon, conditionIcon } from "../icons.js";
import { ago, degrees, greeting, longDate, num, t, timeOfDay } from "../i18n.js";
import { effectiveLang } from "../store.js";
import { glowOf, isDown, isOn, shortName } from "../model.js";
import { call, store } from "../store.js";
import { ApplianceChip, ApplianceRow, TvStrip } from "./appliances.js";
import { ClimateControl, CoverControl, LightControl, PowerButton, RunButton, SectionHead, SwitchControl, Toggle, climateTone } from "../ui.js";
import { Sheet } from "../sheet.js";
import { NotificationStack } from "./notifications.js";
import { geo, optedIn, outside, shareLocation } from "../location.js";
import { NowGlances } from "./life.js";
import { Intercom, speakerAreas } from "./announce.js";
import { BoostButton, BoostFx, boostOf } from "./boost.js";
import { PresenceBlock, radarsIn } from "./radar.js";

const LOW_BATTERY = 20;
const NOTICES_SHOWN = 3;
const SCENES_SHOWN = 4;
const EVENING = 18; // from this hour on, the forecast that matters is tomorrow's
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

const PRESENCE_ICON = { home: "home", away: "walk", zone: "pin", unknown: "user" };

const kindOf = (person) => {
  if (person.reading?.where) return person.reading.where;
  const where = person.state.s;
  return where === "home" ? "home" : where === "not_home" ? "away" : isDown(person.state) ? "unknown" : "zone";
};
const minutesAgo = (minutes) => ago(new Date(Date.now() - minutes * 60000).toISOString());

/** Where the viewer is: their Wi-Fi first, then the freshest location (their phone's app, or this page), then Home Assistant's word. */
function Presence({ person }) {
  const reading = person.reading;
  const kind = kindOf(person);
  let text = t(`who.me.${kind}`, { zone: reading?.zone || person.state.s });
  // The server rounds the distance to what the fix is worth: tenths only when it is close and accurate.
  if (kind === "away" && reading?.km != null) text += ` · ${t("who.km", { km: num(reading.km, Number.isInteger(reading.km) ? 0 : 1) })}`;
  // On the way home: in how many minutes, by how fast the distance has been shrinking.
  if (kind !== "home" && reading?.eta_minutes != null) text += ` · ${t("who.eta.me", { n: reading.eta_minutes })}`;
  // How it is known, in the tooltip: "On the home Wi-Fi", "From the phone's location · 6 minutes ago".
  const how = reading
    ? [
        t(`who.via.${reading.via}`),
        !reading.via.startsWith("wifi") && reading.fix_minutes != null ? t("who.fix", { age: minutesAgo(reading.fix_minutes) }) : null,
        reading.trend ? t(`who.trend.${reading.trend}`) : null,
      ]
    : [];
  // Out of the house, this phone can say where it is: the first time, with a tap on one's own pill.
  const offer = outside() && !optedIn() ? (geo.state === "granted" ? "prompt" : geo.state) : null;
  const hint = offer === "prompt" ? t("who.share") : offer === "insecure" ? t("who.share.https") : null;
  const since = kind === "unknown" ? null : ago(person.state.lc);
  const title = [text, ...how, since, hint].filter(Boolean).join(" · ");
  const icon = kind === "home" && reading?.via.startsWith("wifi") ? "wifi" : PRESENCE_ICON[kind];
  const body = html`<span class="avatar"><${Icon} name=${icon} /></span><span class="ellipsis">${text}</span>`;
  if (offer === "prompt") {
    return html`<button type="button" class=${`pill who ${kind} share`} title=${title} aria-label=${title} onClick=${shareLocation}>
      ${body}<${Icon} name="pin" />
    </button>`;
  }
  return html`<span class=${`pill who ${kind}`} title=${title}>${body}</span>`;
}

/** How many are home: the people found at home and the visitors' phones on the Wi-Fi (owners only). */
function Household({ home }) {
  const household = home.household;
  if (!household) return null;
  const names = [
    ...(home.me && kindOf(home.me) === "home" ? [t("house.you")] : []),
    ...home.others.filter((person) => kindOf(person) === "home").map((person) => person.name),
  ];
  const list = names.length ? new Intl.ListFormat(effectiveLang(), { type: "conjunction" }).format(names) : "";
  const visitors = household.visitors;
  const title = visitors
    ? t(visitors === 1 ? "house.visitor.one" : "house.visitor.many", { names: list || t("house.nobody_known"), n: visitors })
    : list || t("house.nobody");
  const residents = household.people ? t("house.count", { n: household.people }) : "";
  const phones = visitors ? t(visitors === 1 ? "house.extra.one" : "house.extra.many", { n: visitors }) : "";
  return html`<span class="pill" title=${title}>
    <${Icon} name="users" />${[residents, phones].filter(Boolean).join(" · ") || t("house.nobody")}
  </span>`;
}

/** The day whose forecast is worth a line: today until the evening, then tomorrow. */
function dayAhead(daily, now) {
  const tomorrow = now.getHours() >= EVENING;
  const wanted = new Date(now.getFullYear(), now.getMonth(), now.getDate() + (tomorrow ? 1 : 0)).toDateString();
  const day = daily.find((item) => new Date(item.datetime).toDateString() === wanted);
  return day ? { day, tomorrow } : null;
}

// Scenes are named by people, so their moment is read from their names: «Buenas noches» at night,
// «Cena» or «Cine» in the evening, «Buenos días» in the morning. Those of the moment go first.
const MOMENTS = [
  { from: 5, to: 12, words: /ma[nñ]ana|despert|buenos d[ií]as|desayun|morning|wake|breakfast/i },
  { from: 12, to: 16, words: /comida|comer|siesta|lunch|nap/i },
  { from: 18, to: 24, words: /cena|cine|peli|tele|relax|sof[aá]|lectura|dinner|movie|tv|reading/i },
  { from: 21, to: 29, words: /noche|dormir|night|sleep|bed/i },
];

/** How much a scene belongs to this moment: 1 when its name says it does, 0 otherwise. */
function momentOf(item, now) {
  const hour = now.getHours() < 5 ? now.getHours() + 24 : now.getHours();
  return MOMENTS.some((moment) => hour >= moment.from && hour < moment.to && moment.words.test(item.name)) ? 1 : 0;
}

/** The few scenes worth a button now: those of the moment first, then the rest as Home Assistant lists them. */
export function scenesNow(runnables, now) {
  return runnables
    .filter((item) => !isInternal(item))
    .map((item, index) => ({ item, index, score: momentOf(item, now) }))
    .sort((a, b) => b.score - a.score || a.index - b.index)
    .slice(0, SCENES_SHOWN)
    .map(({ item }) => item);
}

/** A room is busy when its zone detects presence, a light is on, its climate runs or it is being boosted. */
const busyRoom = (room) =>
  room.occupied || room.lights.some((light) => isOn(light.state)) || room.climates.some((climate) => !["off", "down"].includes(climateTone(climate.state))) || !!boostOf(room.climates);

/** How long a room that has just gone quiet keeps its tile (fading at the end), so the page does not jump under the finger. */
export const QUIET_GRACE_MS = 1600;

/**
 * The rooms that were busy a moment ago and are not now, kept for QUIET_GRACE_MS: {id: when it went quiet}.
 * The Life view keeps their tiles where they were and only then moves them to the chips.
 */
export function lingering(left, before, busyIds, now) {
  const busy = new Set(busyIds);
  for (const id of before) if (!busy.has(id) && !left.has(id)) left.set(id, now);
  for (const id of [...left.keys()]) if (busy.has(id) || now - left.get(id) >= QUIET_GRACE_MS) left.delete(id);
  return left;
}

function useLingering(busyIds) {
  const left = useRef(new Map());
  const before = useRef(busyIds);
  const [, setTick] = useState(0);
  const now = Date.now();
  lingering(left.current, before.current, busyIds, now);
  before.current = busyIds;
  const wait = Math.min(...[...left.current.values()].map((since) => since + QUIET_GRACE_MS - now));
  useEffect(() => {
    if (!Number.isFinite(wait)) return undefined;
    const timer = setTimeout(() => setTick((n) => n + 1), Math.max(0, wait) + 20);
    return () => clearTimeout(timer);
  });
  return left.current;
}

/** A quiet room, small: its name and temperature, a tap opens it. */
function RoomChip({ room, onOpen }) {
  const name = room.name || t("room.other");
  return html`<button type="button" class="room-chip" aria-label=${t("room.details", { name })} onClick=${onOpen}>
    <span class="ellipsis">${name}</span>
    ${room.temperature != null && html`<small>${degrees(room.temperature)}</small>`}
  </button>`;
}

function Hero({ home, temporaryLinks }) {
  const now = useNow();
  const weather = home.weather && !isDown(home.weather) ? home.weather : null;
  const ahead = dayAhead(home.forecast?.daily || [], now);
  return html`<header class=${`hero sky-${skyOf(home, now)}`}>
    <div class="hero-hello">
      <div class="hero-date">${longDate(now)} · ${timeOfDay(now)}</div>
      <h1>${greeting(now)}</h1>
      ${temporaryLinks}
    </div>
    <div class="hero-temps">
      ${home.indoorAverage != null &&
      html`<a class="temp-block" href="#/casa" aria-label=${t("hero.indoor.open")}>
        <span class="temp-label"><${Icon} name="home" />${t("hero.indoor")}</span>
        <span class="temp-big">${degrees(home.indoorAverage)}</span>
        <span class="temp-sub">
          ${home.indoorHumidity != null
            ? html`<span title=${t("temps.humidity")}><${Icon} name="drop" />${t("hero.humidity", { n: num(home.indoorHumidity) })}</span>`
            : t("hero.rooms", { n: home.indoorCount })}
        </span>
      </a>`}
      ${weather &&
      html`<div class="temp-block">
        <span class="temp-label"><${Icon} name=${conditionIcon(weather.s)} />${t("hero.outdoor")}</span>
        <span class="temp-big">${degrees(weather.a.temperature)}</span>
        <span class="temp-sub">${t(`weather.${weather.s}`)}</span>
        ${ahead &&
        html`<span class="temp-ahead" title=${t(`weather.${ahead.day.condition}`)}>
          <${Icon} name=${conditionIcon(ahead.day.condition)} />${t(ahead.tomorrow ? "life.tomorrow" : "life.today")}
          <b>${degrees(ahead.day.high, 0)}</b><span>${degrees(ahead.day.low, 0)}</span>
        </span>`}
      </div>`}
    </div>
    <div class="glance">
      ${home.me && html`<${Presence} person=${home.me} />`}
      <${Household} home=${home} />
    </div>
  </header>`;
}

function setLights(lights, on) {
  return call("light", on ? "turn_on" : "turn_off", lights.map((light) => light.id));
}

const lightsText = (count) => (count === 0 ? t("tile.lights.off") : count === 1 ? t("tile.lights.one") : t("tile.lights.many", { n: count }));

export function RoomTile({ room, onOpen, onOpenAppliance, compact = false, leaving = false }) {
  if (room.wide && !compact) return html`<${WideTile} room=${room} onOpen=${onOpen} onOpenAppliance=${onOpenAppliance} />`;
  const name = room.name || t("room.other");
  const usable = room.lights.filter((light) => !isDown(light.state));
  const lit = room.lights.filter((light) => isOn(light.state));
  const glow = glowOf(lit);
  const positions = room.covers.map((cover) => cover.state.a.current_position).filter((value) => value != null);
  const silent = [...room.lights, ...room.climates, ...room.covers].filter((item) => item.state.s === "unavailable").length;
  const boost = boostOf(room.climates);
  return html`<article
    class=${`tile${glow ? " lit" : ""}${boost ? ` boosted ${boost.mode}` : ""}${leaving ? " leaving" : ""}`}
    style=${glow ? `--glow:${glow.join(" ")}` : ""}
  >
    ${boost && html`<${BoostFx} mode=${boost.mode} />`}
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
        ${room.occupied && html`<span class="tag accent"><${Icon} name="user" />${t("radar.title")}</span>`}
        ${room.climates.map((climate) => {
          const tone = climateTone(climate.state);
          if (tone === "off" || tone === "down") return null;
          const boosted = Boolean(store.boosts[climate.id]);
          return html`<span class=${`tag ${tone === "auto" ? "accent" : tone}${boosted ? " boosted" : ""}`} title=${boosted ? t(`boost.${store.boosts[climate.id].mode}`) : undefined}>
            <${Icon} name=${CLIMATE_ICON[tone]} />${degrees(climate.state.a.temperature, 1)}${boosted && html`<${Icon} name="bolt" />`}
          </span>`;
        })}
        ${positions.length > 0 &&
        html`<span class="tag"><${Icon} name="blinds" />${num(positions.reduce((a, b) => a + b, 0) / positions.length)} %</span>`}
        ${silent > 0 && html`<span class="tag warn" title=${t("tile.silent", { n: silent })}><${Icon} name="alert" />${silent}</span>`}
      </div>
    </div>
    ${!compact &&
    room.appliances.length > 0 &&
    html`<div class="tile-apps">
      ${room.appliances.map((appliance) => html`<${ApplianceChip} key=${appliance.id} appliance=${appliance} onOpen=${onOpenAppliance} />`)}
    </div>`}
  </article>`;
}

/** Areas that are one space, side by side in one block: their lights work right here. */
function WideTile({ room, onOpen, onOpenAppliance }) {
  const tvs = room.appliances.filter((appliance) => appliance.kind === "tv");
  const others = room.appliances.filter((appliance) => appliance.kind !== "tv");
  const usable = room.lights.filter((light) => !isDown(light.state));
  const lit = room.lights.filter((light) => isOn(light.state));
  const glow = glowOf(lit);
  const running = room.climates.filter((climate) => !["off", "down"].includes(climateTone(climate.state)));
  const positions = room.covers.map((cover) => cover.state.a.current_position).filter((value) => value != null);
  const boost = boostOf(room.climates);
  return html`<article class=${`tile wide${glow ? " lit" : ""}${boost ? ` boosted ${boost.mode}` : ""}`} style=${glow ? `--glow:${glow.join(" ")}` : ""}>
    ${boost && html`<${BoostFx} mode=${boost.mode} />`}
    <button type="button" class="tile-hit" aria-label=${t("room.details", { name: room.name })} onClick=${onOpen}></button>
    <div class="wide-info">
      <div class="tile-head">
        <div>
          <h3>${room.parts.map((part, i) => html`${i > 0 && html`<span class="amp"> · </span>`}${part.name}`)}</h3>
          <p>${lightsText(lit.length)}</p>
        </div>
        ${room.lights.length > 0 &&
        html`<${PowerButton}
          on=${lit.length > 0}
          label=${`${room.name}: ${t("room.lights")}`}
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
          ${running.map(
            (climate) => html`<span class=${`tag ${climateTone(climate.state) === "auto" ? "accent" : climateTone(climate.state)}`}>
              <${Icon} name=${CLIMATE_ICON[climateTone(climate.state)]} />${shortName(climate.name, climate.areaName)} · ${degrees(climate.state.a.temperature, 1)}
            </span>`,
          )}
          ${positions.length > 0 && html`<span class="tag"><${Icon} name="blinds" />${num(positions.reduce((a, b) => a + b, 0) / positions.length)} %</span>`}
        </div>
      </div>
    </div>
    ${room.lights.length > 0 &&
    html`<div class="wide-lights">
      ${room.lights.map((light) => html`<${LightControl} key=${light.id} item=${light} compact />`)}
    </div>`}
    ${room.appliances.length > 0 &&
    html`<div class="wide-extra">
      ${tvs.map((tv) => html`<${TvStrip} key=${tv.id} appliance=${tv} onOpen=${onOpenAppliance} />`)}
      ${others.length > 0 &&
      html`<div class="tile-apps">
        ${others.map((appliance) => html`<${ApplianceChip} key=${appliance.id} appliance=${appliance} onOpen=${onOpenAppliance} />`)}
      </div>`}
    </div>`}
  </article>`;
}

/** Everything in one room. Floats over the page instead of pushing it around. */
export function RoomPanel({ room, onClose, onOpenAppliance, onOpenRadar }) {
  // A device's own settings show up as switches, a dozen at a time: they stay folded unless they are all there is.
  const [unfolded, setUnfolded] = useState(room.lights.length + room.climates.length + room.covers.length === 0);
  // A party guest (guest.js) works the lights and the TV only: what else the room has is not theirs to change.
  const guest = !!store.guest;
  const name = room.name || t("room.other");
  const usable = room.lights.filter((light) => !isDown(light.state));
  const lit = room.lights.filter((light) => isOn(light.state));
  const glow = glowOf(lit);
  const areas = room.parts ? room.parts.map((part) => part.id) : room.id ? [room.id] : [];
  const heard = areas.length ? speakerAreas(areas) : [];
  const radars = areas.length ? radarsIn(areas) : [];
  const reading = [room.temperature != null && degrees(room.temperature), room.humidity != null && `${num(room.humidity)} %`].filter(Boolean).join(" · ");
  const group = (title, items, Control, extra) =>
    items.length > 0 &&
    html`<div class="group-title"><span>${title}</span><span class="grow"></span>${extra}</div>
      ${items.map((item) => html`<${Control} key=${item.id} item=${item} roomName=${item.areaName || room.name} />`)}`;

  return html`<${Sheet}
    label=${name}
    title=${name}
    subtitle=${reading}
    onClose=${onClose}
    className=${glow ? "lit" : ""}
    glow=${glow}
  >
    ${radars.length > 0 && !guest && html`<${PresenceBlock} radars=${radars} onOpen=${onOpenRadar} />`}
    ${group(
      lightsText(lit.length),
      room.lights,
      LightControl,
      html`<${Toggle} lit on=${lit.length > 0} label=${`${name}: ${t("room.lights")}`} disabled=${usable.length === 0} onChange=${(next) => setLights(usable, next)} />`,
    )}
    ${room.appliances.length > 0 &&
    html`<div class="group-title"><span>${t("room.appliances")}</span></div>
      ${room.appliances.filter((appliance) => appliance.kind === "tv").map((tv) => html`<${TvStrip} key=${tv.id} appliance=${tv} onOpen=${onOpenAppliance} />`)}
      <div class="rows card-ish">
        ${room.appliances
          .filter((appliance) => appliance.kind !== "tv" && !guest)
          .map((appliance) => html`<${ApplianceRow} key=${appliance.id} appliance=${appliance} onOpen=${onOpenAppliance} />`)}
      </div>`}
    ${room.climates.length > 0 &&
    !guest &&
    html`<div class="group-title"><span>${t("room.climate")}</span></div>
      <${BoostButton} areas=${areas} climates=${room.climates} />
      ${room.climates.map((item) => html`<${ClimateControl} key=${item.id} item=${item} roomName=${item.areaName || room.name} />`)}`}
    ${!guest && group(t("room.covers"), room.covers, CoverControl)}
    ${room.switches.length > 0 &&
    !guest &&
    html`<button type="button" class="group-title fold" aria-expanded=${String(unfolded)} onClick=${() => setUnfolded(!unfolded)}>
        <span>${t("room.switches")}</span><span class="count">${room.switches.length}</span><span class="grow"></span>
        <${Icon} name=${unfolded ? "up" : "down"} />
      </button>
      ${unfolded && room.switches.map((item) => html`<${SwitchControl} key=${item.id} item=${item} roomName=${item.areaName || room.name} />`)}`}
    ${heard.length > 0 &&
    !guest &&
    html`<div class="group-title"><span>${t("announce.room")}</span></div>
      <${Intercom} areas=${heard} />`}
  <//>`;
}

/**
 * Life: the house as a summary of the moment. The sky and who is home, what needs somebody, what runs
 * now (NowGlances, life.js), the scenes of this time of day, and the rooms in use as tiles (rooms that are
 * one space too, without their lights one by one); the quiet ones wait as small chips. The rest lives in Casa.
 */
export function HomeView({ temporaryLinks, home, notifications, onOpenRoom, onOpenNotifications, onOpenAppliance }) {
  const now = useNow(60000);
  const issues = attention(home);
  const scenes = scenesNow(home.runnables, now);
  const roomId = (room) => room.id || "other";
  // A room that has just gone quiet keeps its tile a moment (useLingering), then waits with the chips.
  const left = useLingering(home.rooms.filter(busyRoom).map(roomId));
  const busy = home.rooms.filter((room) => busyRoom(room) || left.has(roomId(room)));
  const quiet = home.rooms.filter((room) => !busyRoom(room) && !left.has(roomId(room)));
  const lit = home.lightsOn.length;
  return html`
    <${Hero} home=${home} temporaryLinks=${temporaryLinks} />
    <${NotificationStack} items=${notifications} onOpen=${onOpenNotifications} />
    ${issues.length > 0 &&
    html`<div class="notices" role="status">
      ${issues.slice(0, NOTICES_SHOWN).map((issue) => html`<span class="notice"><${Icon} name=${issue.icon} /><span>${issue.text}</span></span>`)}
      ${issues.length > NOTICES_SHOWN && html`<a class="notice" href="#/system">${t("attention.more", { n: issues.length - NOTICES_SHOWN })}</a>`}
    </div>`}
    ${canSeeNutrition()&&html`<${LifeSummary} person=${nutritionPerson()} key=${nutritionPerson()}/>`}
    <${NowGlances} home=${home} now=${now} onOpenAppliance=${onOpenAppliance} />
    ${(scenes.length > 0 || lit > 0 || left.size > 0) &&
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
        ${(lit > 0 || left.size > 0) &&
        html`<${RunButton} quiet icon="power" label=${t("home.all_off")} disabled=${lit === 0} onRun=${() => setLights(home.lightsOn, false)} />`}
      </div>
    </section>`}
    ${home.rooms.length > 0 &&
    html`<section class="life-rooms">
      <${SectionHead} title=${busy.length ? t("life.rooms.busy") : t("home.rooms")} count=${lit > 0 ? lightsText(lit) : null} />
      ${busy.length > 0 &&
      html`<div class="rooms">
        ${busy.map(
          (room) => html`<${RoomTile}
            key=${roomId(room)}
            compact
            leaving=${left.has(roomId(room))}
            room=${room}
            onOpen=${() => onOpenRoom(roomId(room))}
            onOpenAppliance=${onOpenAppliance}
          />`,
        )}
      </div>`}
      ${quiet.length > 0 &&
      html`<div class="room-chips">
        ${quiet.map((room) => html`<${RoomChip} key=${room.id || "other"} room=${room} onOpen=${() => onOpenRoom(room.id || "other")} />`)}
      </div>`}
    </section>`}
  `;
}
