// The house as a live model: the floor plan in 3D, its lamps, air conditioners, TV and blinds as
// they are right now, lit by the real sun or the night. A room opens like its card on Casa.
//
// three.js only loads when this page is opened (house3d/scene.js), so the rest of the app stays light.

import { html, useEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { num, t } from "../i18n.js";
import { robotPosition } from "../house3d/robot.js";
import { isOn } from "../model.js";
import { isDark, store } from "../store.js";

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
      lit: lit.has(area),
      presence: occupied.has(area) ? t("radar.title") : "",
      busy: cooling.has(area),
    };
  });
  return { labels, occupied };
}

function useHouse(canvasRef, overlayRef, plan, onPickRoom) {
  const [house, setHouse] = useState(null);
  const [problem, setProblem] = useState(null);
  const pick = useRef(onPickRoom);
  pick.current = onPickRoom;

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
  const [house, problem] = useHouse(canvasRef, overlayRef, plan, (area) => {
    const room = roomOfArea(home, area);
    if (room) onOpenRoom(room.id || "other");
  });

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

  useEffect(() => house?.update({ states: store.states, labels, occupied, robots }));
  useEffect(() => house?.setSky({ azimuth: sun?.azimuth, elevation: sun?.elevation }), [house, sun?.azimuth, sun?.elevation]);
  useEffect(() => house?.setTheme(dark), [house, dark]);

  if (!plan) {
    return html`<div class="card empty house-empty">
      <span class="house-empty-icon"><${Icon} name="cube" /></span>
      <b>${t("house.none")}</b>
      <span>${t("house.none_hint")}</span>
      <a class="btn small" href="#/system">${t("house.edit")}</a>
    </div>`;
  }

  const elevation = sun?.elevation;
  const sky = elevation == null ? "day" : elevation > 6 ? "day" : elevation > -6 ? "twilight" : "night";
  const lightsOn = home.lightsOn.length;
  return html`<section class=${`house3d sky-${sky}${compact ? " compact" : ""}`}>
    <canvas ref=${canvasRef} class="house3d-canvas" aria-label=${t("house.title")}></canvas>
    <div ref=${overlayRef} class="house3d-labels"></div>
    ${house && [...robots].map(([entity, { position, name, where }]) => html`
      <a key=${entity} data-robot=${entity} class="h3-robot" href="#/casa/aparatos/robot"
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
        html`<a class="house3d-location" href="#/casa/aparatos/robot"><${Icon} name="robot" />${name} · ${where}</a>`
      )}
    </div>
    <button type="button" class="iconbtn house3d-reset" title=${t("house.reset")} aria-label=${t("house.reset")} onClick=${() => house?.resetView()}>
      <${Icon} name="refresh" />
    </button>
    ${!house && !problem && html`<div class="house3d-loading"><span class="logo"><${Icon} name="cube" /></span></div>`}
    ${problem && html`<div class="house3d-loading"><span>${t("house.no_webgl")}</span></div>`}
  </section>`;
}
