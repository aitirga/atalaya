// Turns the flat list of Home Assistant entities into rooms and summaries.

export const domainOf = (entityId) => entityId.slice(0, entityId.indexOf("."));
export const isDown = (state) => !state || state.s === "unavailable" || state.s === "unknown";
export const isOn = (state) => !!state && state.s === "on";

const OUTDOOR = /out(door|side)|exterior/i;
const COLOR_MODES = ["hs", "rgb", "xy", "rgbw", "rgbww"];
// Things you operate. When one of these stops answering it is worth a warning; a phone sensor is not.
const OPERATED = new Set(["light", "climate", "cover", "fan", "switch", "lock", "vacuum", "water_heater", "humidifier"]);

export function nameOf(store, entityId) {
  return store.states[entityId]?.a?.friendly_name || store.entities[entityId]?.name || entityId;
}

/** "Salón Persiana" reads as "Persiana" inside the Salón card. */
export function shortName(name, roomName) {
  if (roomName && name.toLowerCase().startsWith(`${roomName.toLowerCase()} `)) {
    const rest = name.slice(roomName.length + 1).trim();
    if (rest) return rest[0].toUpperCase() + rest.slice(1);
  }
  return name;
}

const numeric = (value) => {
  const number = Number.parseFloat(value);
  return Number.isFinite(number) ? number : null;
};

function emptyRoom(id, name, floor) {
  return { id, name, floor, lights: [], climates: [], covers: [], switches: [], sensors: [] };
}

export function buildHome(store) {
  const rooms = new Map(store.areas.map((area) => [area.id, emptyRoom(area.id, area.name, area.floor)]));
  const other = emptyRoom(null, null, null);
  const people = [];
  const automations = [];
  const runnables = [];
  const updates = [];
  const batteries = [];
  const down = [];
  const domains = {};

  for (const [id, state] of Object.entries(store.states)) {
    const domain = domainOf(id);
    domains[domain] = (domains[domain] || 0) + 1;
    const entry = store.entities[id];
    if (entry?.hidden) continue;
    const item = { id, state, name: nameOf(store, id), category: entry?.category || null };
    const room = rooms.get(entry?.area) || other;
    const deviceClass = state.a.device_class;

    if (state.s === "unavailable" && !item.category) down.push(item);

    switch (domain) {
      case "light":
        room.lights.push(item);
        break;
      case "climate":
        room.climates.push(item);
        break;
      case "cover":
        room.covers.push(item);
        break;
      case "switch":
      case "input_boolean":
      case "fan":
        if (!item.category) room.switches.push(item);
        break;
      case "sensor":
        if (deviceClass === "battery") {
          const level = numeric(state.s);
          if (level != null) batteries.push({ ...item, level });
        } else if (!item.category && (deviceClass === "temperature" || deviceClass === "humidity")) {
          room.sensors.push(item);
        }
        break;
      case "person":
        people.push(item);
        break;
      case "automation":
        automations.push(item);
        break;
      case "script":
      case "scene":
        runnables.push(item);
        break;
      case "update":
        if (state.s === "on") updates.push(item);
        break;
      default:
        break;
    }
  }

  const byName = (a, b) => a.name.localeCompare(b.name);
  const list = [...rooms.values(), other]
    .filter((room) => room.lights.length || room.climates.length || room.covers.length || room.sensors.length || (room.id && room.switches.length))
    .map((room) => {
      for (const key of ["lights", "climates", "covers", "switches", "sensors"]) room[key].sort(byName);
      return { ...room, ...readings(room) };
    });

  const lights = list.flatMap((room) => room.lights);
  const climates = list.flatMap((room) => room.climates);
  const covers = list.flatMap((room) => room.covers);
  const indoor = list.map((room) => room.temperature).filter((value) => value != null);
  const positions = covers.map((cover) => cover.state.a.current_position).filter((value) => value != null);
  const weatherState = store.weather ? store.states[store.weather.entity_id] : null;

  return {
    rooms: list,
    lights,
    lightsOn: lights.filter((light) => isOn(light.state)),
    climates,
    climatesActive: climates.filter((climate) => !isDown(climate.state) && climate.state.s !== "off"),
    covers,
    coverAverage: positions.length ? positions.reduce((a, b) => a + b, 0) / positions.length : null,
    indoorAverage: indoor.length ? indoor.reduce((a, b) => a + b, 0) / indoor.length : null,
    indoorCount: indoor.length,
    people: people.sort(byName),
    // The server only sends the people this visitor may see: themselves, and the rest if the house is theirs.
    me: people.find((person) => person.id === store.viewer.person) || null,
    others: store.viewer.everyone ? people.filter((person) => person.id !== store.viewer.person) : [],
    automations: automations.sort(byName),
    runnables: runnables.sort(byName),
    updates: updates.sort(byName),
    batteries: batteries.sort((a, b) => a.level - b.level),
    down: down.sort(byName),
    offline: down.filter((item) => OPERATED.has(domainOf(item.id))),
    domains,
    weather: weatherState,
    sun: store.states["sun.sun"] || null,
    forecast: store.weather,
  };
}

/** The room's temperature and humidity, and the sensor to chart. */
function readings(room) {
  const sensors = (deviceClass) =>
    room.sensors.filter((sensor) => sensor.state.a.device_class === deviceClass && numeric(sensor.state.s) != null);
  const indoorFirst = (items) => items.find((item) => !OUTDOOR.test(`${item.id} ${item.name}`)) || null;
  const climate = room.climates.find((item) => item.state.a.current_temperature != null);
  const temperatureSensor = indoorFirst(sensors("temperature"));
  const humiditySensor = indoorFirst(sensors("humidity"));
  return {
    temperature: climate?.state.a.current_temperature ?? numeric(temperatureSensor?.state.s),
    humidity: climate?.state.a.current_humidity ?? numeric(humiditySensor?.state.s),
    temperatureSensor: temperatureSensor?.id || null,
  };
}

// ---- lights ---------------------------------------------------------------

export function lightTraits(state) {
  const modes = state.a.supported_color_modes || [];
  return {
    dimmable: modes.some((mode) => mode !== "onoff"),
    temperature: modes.includes("color_temp"),
    color: modes.some((mode) => COLOR_MODES.includes(mode)),
    minKelvin: state.a.min_color_temp_kelvin || 2000,
    maxKelvin: state.a.max_color_temp_kelvin || 6500,
  };
}

export const brightnessPct = (state) =>
  state.a.brightness == null ? null : Math.max(1, Math.round((state.a.brightness / 255) * 100));

const mix = (from, to, amount) => from.map((channel, i) => Math.round(channel + (to[i] - channel) * amount));

export function kelvinToRgb(kelvin) {
  const warm = [255, 178, 107];
  const neutral = [255, 241, 220];
  const cool = [219, 233, 255];
  if (kelvin <= 4000) return mix(warm, neutral, Math.max(0, (kelvin - 2000) / 2000));
  return mix(neutral, cool, Math.min(1, (kelvin - 4000) / 3000));
}

/** [r, g, b] for the light as it is now, or null when it is off. */
export function lightRgb(state) {
  if (!isOn(state)) return null;
  const { rgb_color: rgb, color_temp_kelvin: kelvin, color_mode: mode } = state.a;
  if (rgb && mode !== "color_temp") return rgb;
  if (kelvin) return kelvinToRgb(kelvin);
  return [245, 196, 81];
}

/** A CSS colour for the light as it is now, or null when it is off. */
export function lightColor(state) {
  const rgb = lightRgb(state);
  return rgb ? `rgb(${rgb.join(" ")})` : null;
}

/**
 * The colour a room glows with: its lit lights, the brighter ones counting more.
 * White light is pulled towards amber or sky blue, since a white glow on a white card says nothing.
 */
export function glowOf(lights) {
  let weight = 0;
  const sum = [0, 0, 0];
  for (const { state } of lights) {
    const rgb = lightRgb(state);
    if (!rgb) continue;
    const spread = Math.max(...rgb) - Math.min(...rgb);
    const tint = spread > 90 ? rgb : mix(rgb, rgb[2] > rgb[0] ? [120, 180, 255] : [255, 176, 64], 0.6);
    const share = (state.a.brightness ?? 255) / 255 + 0.25;
    tint.forEach((channel, i) => (sum[i] += channel * share));
    weight += share;
  }
  return weight ? sum.map((channel) => Math.round(channel / weight)) : null;
}

export const COLOR_PRESETS = [
  [255, 64, 48],
  [255, 140, 40],
  [255, 214, 64],
  [80, 200, 110],
  [70, 200, 220],
  [70, 120, 255],
  [150, 100, 255],
  [255, 100, 170],
];

// ---- covers ---------------------------------------------------------------

export function coverTraits(state) {
  const features = state.a.supported_features || 0;
  return { open: !!(features & 1), close: !!(features & 2), position: !!(features & 4), stop: !!(features & 8) };
}
