// The house as a live model: the floor plan in 3D, its lamps, air conditioners, TV and blinds as
// they are right now, lit by the real sun or the night. A room opens like its card on Casa.
//
// three.js only loads when this page is opened (house3d/scene.js), so the rest of the app stays light.

import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { num, t } from "../i18n.js";
import { robotPosition } from "../house3d/robot.js";
import { daylight, solarPosition } from "../house3d/sun.js";
import { heatGradient } from "../house3d/heat.js";
import { isOn } from "../model.js";
import { isDark, store } from "../store.js";
import { Portal, Sheet } from "../sheet.js";
import { ClimateControl, LightControl } from "../ui.js";

const OCCUPANCY = new Set(["occupancy", "presence", "motion"]);

/** Which of the page's rooms an area belongs to (a joined room holds several areas). */
function roomOfArea(home, area) {
  return home.rooms.find((room) => room.id === area || room.parts?.some((part) => part.id === area)) || null;
}

function temperatureOf(room, area) {
  const part = room?.parts?.find((candidate) => candidate.id === area);
  return part ? part.temperature : room?.temperature;
}

/** What each room's label says, and which areas have someone in them. */
export function houseReadings(plan, home, states, entities) {
  const lit = new Set();
  const cooling = new Set();
  const occupied = new Set();
  for (const [id, state] of Object.entries(states)) {
    const area = home.zones.byEntity.get(id) || entities[id]?.area;
    if (!area) continue;
    if (id.startsWith("light.") && isOn(state)) lit.add(area);
    else if (id.startsWith("climate.") && state.s !== "off" && state.s !== "unavailable") cooling.add(area);
    else if (id.startsWith("binary_sensor.") && state.s === "on" && OCCUPANCY.has(state.a.device_class)) occupied.add(area);
  }
  const areas = [...new Set((plan.rooms || []).map((room) => room.area).filter(Boolean))];
  const labels = areas.map((area) => {
    const room = roomOfArea(home, area);
    const planRoom = plan.rooms.find((candidate) => candidate.area === area);
    const temperature = temperatureOf(room, area);
    const name = room?.parts?.find((part) => part.id === area)?.name || (room && !room.parts ? room.name : null) || planRoom?.name || area;
    return {
      area,
      title: name,
      detail: temperature != null ? `${num(temperature, 1)}°` : "",
      degrees: Number.isFinite(temperature) ? temperature : null,
      lit: lit.has(area),
      presence: occupied.has(area) ? t("radar.title") : "",
      busy: cooling.has(area),
    };
  });
  return { labels, occupied };
}

/** A device of the plan as the rooms hold it (name, state, room), to show its control. */
function deviceItem(home, { kind, entity }) {
  for (const room of home.rooms) {
    const item = (kind === "climate" ? room.climates : room.lights).find((candidate) => candidate.id === entity);
    if (item) return { item, room };
  }
  return null;
}

/** The hour a minute of the day reads as. */
const clock = (minutes) => `${String(Math.floor(minutes / 60) % 24).padStart(2, "0")}:${String(Math.round(minutes) % 60).padStart(2, "0")}`;
const minutesOf = (date) => date.getHours() * 60 + date.getMinutes();

/** Replay today's sun: a slider from sunrise to sunset that moves the light through the house. */
function SunReplay({ day, minutes, onChange, onClose }) {
  const from = minutesOf(day.rise) - 30;
  const to = minutesOf(day.set) + 30;
  const now = minutesOf(new Date());
  const position = solarPosition(atMinute(minutes + day.ahead), day.latitude, day.longitude);
  return html`<div class="house3d-sun" role="group" aria-label=${t("house.sun")}>
    <span class="house3d-sun-time"><b>${clock(minutes)}</b><small>${position.elevation > 0 ? t("house.sun_height", { deg: num(Math.round(position.elevation)) }) : t("house.sun_down")}</small></span>
    <input type="range" min=${from} max=${to} step="5" value=${minutes} aria-label=${t("house.sun")}
      onInput=${(event) => onChange(Number(event.currentTarget.value))} style=${`--now:${((now - from) / (to - from)) * 100}%`} />
    <span class="house3d-sun-ends"><span>${clock(minutesOf(day.rise))}</span><span>${clock(minutesOf(day.set))}</span></span>
    <button type="button" class="iconbtn" aria-label=${t("house.sun_live")} title=${t("house.sun_live")} onClick=${onClose}><${Icon} name="x" /></button>
  </div>`;
}

function atMinute(minutes) {
  const date = new Date();
  date.setHours(0, minutes, 0, 0); // minutes of the clock, as minutesOf reads them: right on a clock-change day too
  return date;
}

function useHouse(canvasRef, overlayRef, plan, onPickRoom, onPickDevice, onZoom) {
  const [house, setHouse] = useState(null);
  const [problem, setProblem] = useState(null);
  const pick = useRef(onPickRoom);
  pick.current = onPickRoom;
  const device = useRef(onPickDevice);
  device.current = onPickDevice;
  const zoom = useRef(onZoom);
  zoom.current = onZoom;

  useEffect(() => {
    if (!plan || !canvasRef.current) return undefined;
    let alive = true;
    let made = null;
    setProblem(null);
    import("../house3d/scene.js")
      .then(({ createHouse }) => {
        if (!alive) return;
        made = createHouse(canvasRef.current, overlayRef.current, plan, {
          dark: isDark(),
          onPickRoom: (area) => pick.current(area),
          onPickDevice: (picked) => device.current(picked),
          onZoom: (close) => zoom.current(close),
        });
        setHouse(made);
      })
      .catch((error) => {
        console.error("house3d", error);
        if (alive) setProblem(String(error?.message || error));
      });
    return () => {
      alive = false;
      made?.dispose();
      setHouse(null);
    };
  }, [plan]);
  return [house, problem];
}

export function HouseView({ home, onOpenRoom, compact = false }) {
  // A new snapshot brings an equal plan as a new object: only a real change rebuilds the model.
  const planText = store.floorplan?.plan ? JSON.stringify(store.floorplan.plan) : "";
  const plan = useMemo(() => (planText ? JSON.parse(planText) : null), [planText]);
  const canvasRef = useRef(null);
  const overlayRef = useRef(null);
  const [picked, setPicked] = useState(null);
  const [zoomed, setZoomed] = useState(false);
  const [hinted, setHinted] = useState(false);
  const [heatMap, setHeatMap] = useState(false);
  const [sunAt, setSunAt] = useState(null); // minutes into today while replaying the sun
  const [house, problem] = useHouse(
    canvasRef,
    overlayRef,
    plan,
    (area) => {
      const room = roomOfArea(home, area);
      if (room) onOpenRoom(room.id || "other");
    },
    // A party guest works lights only (guests.py): an air conditioner is not theirs to open.
    (device) => {
      if (!(store.guest && device.kind === "climate")) setPicked(device);
    },
    (close) => {
      setZoomed(close);
      if (close) setHinted((seen) => seen || true); // said once: zooming in again does not bring it back
    },
  );
  // The hint says once, for a few seconds, that close in the devices answer a tap.
  useEffect(() => {
    if (!hinted || !zoomed) return undefined;
    const timer = setTimeout(() => setHinted("seen"), 4200);
    return () => clearTimeout(timer);
  }, [hinted === true && zoomed]);

  // The states change in place, so this is read again on every render (a handful of rooms).
  const { labels, occupied } = plan ? houseReadings(plan, home, store.states, store.entities) : { labels: [], occupied: new Set() };
  const robots = new Map();
  for (const spec of plan?.things || []) {
    if (spec.kind !== "robot") continue;
    const robot = store.vacuums.find((item) => item.entity === spec.entity);
    if (!robot) continue;
    const position = robotPosition(plan, spec, robot, store.states);
    const where = !position ? t("house.unlocated") : position.docked ? t("robot.phase.docked") : t("house.near", { room: position.room });
    robots.set(spec.entity, { position, name: robot.name, where });
  }
  const sun = store.states["sun.sun"]?.a;
  const dark = isDark();
  const place = store.home?.sun_at; // the town, rounded: enough for the sun's path
  // The plan can run the model's sun ahead of the real one (or behind): the light shown at an hour is the
  // sun's of that many minutes later, live and replayed alike, for a house the light reaches at other hours.
  const ahead = Number.isFinite(plan?.sun_ahead) ? plan.sun_ahead : 0;
  const day = useMemo(() => {
    if (!Number.isFinite(place?.latitude) || !Number.isFinite(place?.longitude)) return null;
    const times = daylight(new Date(), place.latitude, place.longitude);
    if (!times) return null;
    // The hours the model's sun rises and sets at: the real ones, less what the plan runs it ahead.
    const [rise, set] = [times.rise, times.set].map((at) => new Date(at.getTime() - ahead * 60000));
    return { rise, set, latitude: place.latitude, longitude: place.longitude, ahead };
  }, [place?.latitude, place?.longitude, ahead, new Date().toDateString()]);
  const replay = sunAt != null && day ? solarPosition(atMinute(sunAt + ahead), day.latitude, day.longitude) : null;
  const heat = heatMap ? new Map(labels.filter((item) => item.degrees != null).map((item) => [item.area, item.degrees])) : null;
  const names = new Map(home.rooms.flatMap((room) => room.climates.map((item) => [item.id, item.name])));

  useEffect(() => house?.update({ states: store.states, labels, occupied, robots, heat, names }));
  // Without Home Assistant's sun (or with the demo's, which has no azimuth), the almanac's from the town:
  // half a sun would light the house as night under a day sky.
  const live =
    sun?.azimuth != null && sun?.elevation != null && !(ahead && day)
      ? { azimuth: sun.azimuth, elevation: sun.elevation }
      : day
        ? solarPosition(new Date((Math.floor(Date.now() / 60000) + ahead) * 60000), day.latitude, day.longitude) // by the minute
        : { azimuth: undefined, elevation: sun?.elevation };
  const sky = replay || live;
  useEffect(() => house?.setSky(sky), [house, sky.azimuth, sky.elevation]);
  useEffect(() => house?.setTheme(dark), [house, dark]);

  if (!plan) {
    return html`<div class="card empty house-empty">
      <span class="house-empty-icon"><${Icon} name="cube" /></span>
      <b>${t("house.none")}</b>
      <span>${t("house.none_hint")}</span>
      <a class="btn small" href="#/system">${t("house.edit")}</a>
    </div>`;
  }

  const elevation = sky.elevation;
  const tone = elevation == null ? "day" : elevation > 6 ? "day" : elevation > -6 ? "twilight" : "night";
  const lightsOn = home.lightsOn.length;
  const chosen = picked && deviceItem(home, picked);
  const temperatures = labels.map((item) => item.degrees).filter((value) => value != null);
  // Replaying the sun or reading the temperatures, the house is shown alone: no names over it.
  const bare = heatMap || sunAt != null;
  return html`<section class=${`house3d sky-${tone}${compact ? " compact" : ""}${zoomed ? " zoomed" : ""}${bare ? " bare" : ""}`}>
    <canvas ref=${canvasRef} class="house3d-canvas" aria-label=${t("house.title")}></canvas>
    <div ref=${overlayRef} class="house3d-labels"></div>
    ${house && [...robots].map(([entity, { position, name, where }]) => html`
      <a key=${entity} data-robot=${entity} class="h3-robot" href=${store.guest ? null : "#/casa/tools/robot"}
        aria-label=${`${name} · ${where}`} title=${`${name} · ${where}`}>
        <${Icon} name="robot" />
        ${!position && html`<span>${where}</span>`}
      </a>
    `)}
    <div class="house3d-head">
      <span class="house3d-title">${plan.name || store.home.name || t("house.title")}</span>
      <span class="house3d-sub">
        ${lightsOn ? t("house.lights_on", { n: lightsOn }) : t("house.lights_off")}${home.climatesActive.length ? ` · ${t("house.climate_on", { n: home.climatesActive.length })}` : ""}
      </span>
      ${[...robots.values()].filter(({ position }) => position?.room).map(({ name, where }) =>
        html`<a class="house3d-location" href=${store.guest ? null : "#/casa/tools/robot"}><${Icon} name="robot" />${name} · ${where}</a>`
      )}
    </div>
    <button type="button" class="iconbtn house3d-reset" title=${t("house.reset")} aria-label=${t("house.reset")} onClick=${() => house?.resetView()}>
      <${Icon} name="refresh" />
    </button>
    ${house && hinted === true && zoomed && !bare && html`<div class="house3d-hint" role="status"><${Icon} name="sparkles" />${t("house.tap_devices")}</div>`}
    ${house && html`<div class="house3d-tools">
      ${sunAt != null && day
        ? html`<${SunReplay} day=${day} minutes=${sunAt} onChange=${setSunAt} onClose=${() => setSunAt(null)} />`
        : html`
          ${day && html`<button type="button" class="house3d-tool" onClick=${() => setSunAt(Math.min(minutesOf(day.set) + 30, Math.max(minutesOf(day.rise) - 30, minutesOf(new Date()))))}
            title=${t("house.sun_hint")}><${Icon} name="sun" /><span>${t("house.sun")}</span></button>`}
          ${(heatMap || temperatures.length > 1) && html`<button type="button" class=${`house3d-tool${heatMap ? " on" : ""}`} aria-pressed=${String(heatMap)}
            onClick=${() => setHeatMap(!heatMap)} title=${t("house.heat_hint")}><${Icon} name="thermo" /><span>${t("house.heat")}</span></button>`}
          ${heatMap && temperatures.length > 0 && html`<span class="house3d-heat-scale" aria-hidden="true"><span>${num(Math.floor(Math.min(...temperatures)))}°</span><i style=${`background:${heatGradient(Math.min(...temperatures), Math.max(...temperatures))}`}></i><span>${num(Math.ceil(Math.max(...temperatures)))}°</span></span>`}
        `}
    </div>`}
    ${chosen &&
    html`<${Portal}><${Sheet} label=${chosen.item.name} title=${chosen.item.name} subtitle=${chosen.room.name} onClose=${() => setPicked(null)}>
      ${picked.kind === "climate"
        ? html`<${ClimateControl} item=${chosen.item} roomName=${chosen.room.name} />`
        : html`<${LightControl} item=${chosen.item} roomName=${chosen.room.name} />`}
    <//><//>`}
    ${!house && !problem && html`<div class="house3d-loading"><span class="logo"><${Icon} name="cube" /></span></div>`}
    ${problem && html`<div class="house3d-loading"><span>${t("house.no_webgl")}</span></div>`}
  </section>`;
}
