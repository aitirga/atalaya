// Turns the flat list of Home Assistant entities into rooms and summaries.

export const domainOf = (entityId) => entityId.slice(0, entityId.indexOf("."));
export const isDown = (state) => !state || state.s === "unavailable" || state.s === "unknown";
export const isOn = (state) => !!state && state.s === "on";

// An oven's cavity or a fridge's inside is not the room's temperature: appliances never count as one.
const APPLIANCES = new Set(["home_connect", "lg_thinq", "webostv", "cookidoo", "miele", "smartthings"]);
// The robot vacuum's own sensors and settings belong on its page, not in the rooms or the warnings.
const ROBOTS = new Set(["dreame_vacuum"]);
// Helpers that work a reading out of another (a 7-day mean, a filter): the room's temperature is the reading itself.
const DERIVED = new Set(["statistics", "min_max", "filter", "derivative", "trend", "integration", "utility_meter"]);
const OUTDOOR = /out(door|side)|exterior/i;
// A helper that averages several sensors lists their ids: it stands for the whole room, unlike other derived sensors.
const isAverage = (state) => Array.isArray(state.a.entity_id) && state.a.entity_id.length > 1;
const COLOR_MODES = ["hs", "rgb", "xy", "rgbw", "rgbww"];
// Things you operate. When one of these stops answering it is worth a warning; a phone sensor is not.
const OPERATED = new Set(["light", "climate", "cover", "fan", "switch", "lock", "vacuum", "water_heater", "humidifier"]);

export function nameOf(store, entityId) {
  return store.states[entityId]?.a?.friendly_name || store.entities[entityId]?.name || entityId;
}

const fold = (text) => text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();

/** "Salón Persiana" and "Persiana Salón" both read as "Persiana" inside the Salón card. */
export function shortName(name, roomName) {
  if (!roomName || !name) return name;
  const plain = fold(name);
  const room = fold(roomName);
  let rest = null;
  if (plain.startsWith(`${room} `)) rest = name.slice(roomName.length + 1);
  else if (plain.endsWith(` ${room}`)) rest = name.slice(0, name.length - roomName.length - 1);
  else {
    const inside = plain.indexOf(` ${room} `); // "Luz salón techo"
    if (inside > 0) rest = `${name.slice(0, inside)} ${name.slice(inside + room.length + 2)}`;
  }
  rest = rest?.replace(/^[\s·:–-]+|[\s·:–-]+$/g, "").replace(/\s+(del?|de la|of the|of)$/i, "").trim();
  return rest ? rest[0].toUpperCase() + rest.slice(1) : name;
}

const numeric = (value) => {
  const number = Number.parseFloat(value);
  return Number.isFinite(number) ? number : null;
};

function emptyRoom(id, name, floor) {
  return { id, name, floor, lights: [], climates: [], covers: [], switches: [], sensors: [] };
}

// An area drawn only in Atalaya can separate a table from the living room without
// moving devices in Home Assistant. Require a placed presence sensor to opt in. A `sensor` placed
// in it (a thermometer) brings its whole device along: its temperature and its humidity.
export function planZones(store) {
  const plan = store.floorplan?.plan;
  const byEntity = new Map();
  const names = new Map();
  for (const room of plan?.rooms || []) {
    if (!room.area || store.areas.some((area) => area.id === room.area)) continue;
    const inside = ({ x, z }) => x >= room.x - 0.5 && x < room.x + room.w - 0.5 && z >= room.z - 0.5 && z < room.z + room.d - 0.5;
    const sensors = plan.things.filter((item) => item.kind === "presence" && inside(item));
    if (!sensors.length) continue;
    names.set(room.area, room.name);
    for (const item of [...sensors, ...plan.lights.filter(inside)]) byEntity.set(item.entity, room.area);
    for (const item of plan.things.filter((thing) => thing.kind === "sensor" && inside(thing))) {
      byEntity.set(item.entity, room.area);
      const device = store.entities?.[item.entity]?.device;
      if (!device) continue;
      for (const [id, entry] of Object.entries(store.entities)) if (entry?.device === device) byEntity.set(id, room.area);
    }
  }
  return { names, byEntity };
}

export function buildHome(store) {
  const rooms = new Map(store.areas.map((area) => [area.id, emptyRoom(area.id, area.name, area.floor)]));
  const zones = planZones(store);
  for (const [id, name] of zones.names) rooms.set(id, emptyRoom(id, name, null));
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
    const item = { id, state, name: nameOf(store, id), category: entry?.category || null, device: entry?.device || null };
    const zone = zones.byEntity.get(id);
    const room = rooms.get(zone || entry?.area) || other;
    if (zone && domain === "binary_sensor" && isOn(state)) room.occupied = true;
    const deviceClass = state.a.device_class;

    // An appliance that is switched off drops off the network: its own section says so, not a warning.
    const robotPart = ROBOTS.has(entry?.platform) && domain !== "vacuum";
    if (state.s === "unavailable" && !item.category && !APPLIANCES.has(entry?.platform) && !robotPart) down.push(item);

    switch (domain) {
      case "light":
        // A light group (one made for Alexa, say) is its lights again: it would count twice, in a room of its own.
        if (!Array.isArray(state.a.entity_id)) room.lights.push(item);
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
        if (!item.category && !robotPart) room.switches.push(item);
        break;
      case "sensor":
        if (deviceClass === "battery" && !robotPart) {
          const level = numeric(state.s);
          if (level != null) batteries.push({ ...item, level });
        } else if (
          !item.category &&
          !APPLIANCES.has(entry?.platform) &&
          (!DERIVED.has(entry?.platform) || isAverage(state)) &&
          (deviceClass === "temperature" || deviceClass === "humidity")
        ) {
          room.sensors.push(item);
        }
        break;
      case "person":
        // Where Atalaya reads them to be (Wi-Fi first, then a fresh location), beside Home Assistant's word.
        people.push({ ...item, reading: store.presence?.people?.[id] || null });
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
  const separate = [...rooms.values(), other]
    .filter((room) => room.lights.length || room.climates.length || room.covers.length || room.sensors.length || (room.id && room.switches.length))
    .map((room) => {
      for (const key of ["lights", "climates", "covers", "switches", "sensors"]) room[key].sort(byName);
      return { ...room, ...readings(room, zones) };
    });
  // Each room carries the appliances in it; a joined room carries those of all its areas.
  const list = grouped(separate, store.roomGroups || [], zones).map((room) => {
    const areas = room.parts ? room.parts.map((part) => part.id) : [room.id];
    return { ...room, appliances: (store.appliances || []).filter((appliance) => appliance.area && areas.includes(appliance.area)) };
  });

  const lights = list.flatMap((room) => room.lights);
  const climates = list.flatMap((room) => room.climates);
  const covers = list.flatMap((room) => room.covers);
  const indoor = list.map((room) => room.temperature).filter((value) => value != null);
  const damp = list.map((room) => room.humidity).filter((value) => value != null);
  const positions = covers.map((cover) => cover.state.a.current_position).filter((value) => value != null);
  const weatherState = store.weather ? store.states[store.weather.entity_id] : null;

  return {
    rooms: list,
    zones,
    lights,
    lightsOn: lights.filter((light) => isOn(light.state)),
    climates,
    climatesActive: climates.filter((climate) => !isDown(climate.state) && climate.state.s !== "off"),
    covers,
    coverAverage: positions.length ? positions.reduce((a, b) => a + b, 0) / positions.length : null,
    indoorAverage: indoor.length ? indoor.reduce((a, b) => a + b, 0) / indoor.length : null,
    indoorCount: indoor.length,
    indoorHumidity: damp.length ? damp.reduce((a, b) => a + b, 0) / damp.length : null,
    people: people.sort(byName),
    // The server only sends the people this visitor may see: themselves, and the rest if the house is theirs.
    me: people.find((person) => person.id === store.viewer.person) || null,
    others: store.viewer.everyone ? people.filter((person) => person.id !== store.viewer.person) : [],
    household: store.presence?.household || null, // only for whoever sees everybody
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

const KINDS = ["lights", "climates", "covers", "switches", "sensors"];

/**
 * Areas that are one space ("Living room + Kitchen", from the app's room_groups option) become one
 * wide room, in the place of its first area. Each device remembers its own area, for its short name.
 */
function grouped(rooms, groups, zones) {
  const taken = new Set();
  const merged = new Map();
  for (const names of groups) {
    const parts = names
      .map((name) => rooms.find((room) => room.id && !taken.has(room) && (room.id === name || fold(room.name) === fold(name))))
      .filter(Boolean);
    if (parts.length < 2) continue;
    parts.forEach((room) => taken.add(room));
    const room = {
      id: parts.map((part) => part.id).join("+"),
      name: parts.map((part) => part.name).join(" · "),
      floor: parts[0].floor,
      wide: true,
      parts: parts.map((part) => ({ id: part.id, name: part.name, temperature: part.temperature })),
    };
    for (const kind of KINDS) {
      room[kind] = parts.flatMap((part) => part[kind].map((item) => ({ ...item, areaName: part.name })));
    }
    merged.set(parts[0], { ...room, ...readings(room, zones) });
  }
  return rooms.flatMap((room) => (merged.has(room) ? [merged.get(room)] : taken.has(room) ? [] : [room]));
}

/** A climate device that only heats, like a wall thermostat, measures the room better than an air conditioner. */
const isThermostat = (climate) => {
  const modes = climate.state.a.hvac_modes || [];
  return !modes.includes("cool") && !(climate.state.a.fan_modes || []).length;
};

/**
 * The room's temperature and humidity, and what to chart them from.
 * Preference: an average of several of the room's sensors (a Home Assistant helper that combines
 * them lists their ids), then a heating thermostat, then a sensor of its own, then an air
 * conditioner's reading (they sit high on the wall and read warm). The chart follows the same choice, through the
 * device's own sensor when it has one, since sensors keep the longest history. An average that takes in
 * a sensor the plan has placed in another room (a thermometer by the dining table) no longer stands for this one.
 */
function readings(room, zones = null) {
  const here = (id) => !zones?.byEntity.has(id) || room.sensors.some((sensor) => sensor.id === id);
  const sensors = (deviceClass) =>
    room.sensors.filter(
      (sensor) =>
        sensor.state.a.device_class === deviceClass &&
        numeric(sensor.state.s) != null &&
        !OUTDOOR.test(`${sensor.id} ${sensor.name}`) &&
        (!isAverage(sensor.state) || sensor.state.a.entity_id.every(here)),
    );
  const temperatures = sensors("temperature");
  const humidities = sensors("humidity");
  const measuring = room.climates.filter((item) => !isDown(item.state) && item.state.a.current_temperature != null);
  const conditioners = new Set(measuring.filter((item) => !isThermostat(item) && item.device).map((item) => item.device));
  const sensorOf = (climate) => (climate.device ? temperatures.find((sensor) => sensor.device === climate.device) : null);

  const combined = (list) => list.find((sensor) => isAverage(sensor.state));
  const average = combined(temperatures);
  const thermostat = measuring.find(isThermostat);
  const ownSensor = temperatures.find((sensor) => !sensor.device || !conditioners.has(sensor.device));
  const conditioner = measuring.find((item) => !isThermostat(item));
  let temperature = null;
  let temperatureSource = null;
  if (average) {
    temperature = numeric(average.state.s);
    temperatureSource = average.id;
  } else if (thermostat) {
    temperature = thermostat.state.a.current_temperature;
    temperatureSource = sensorOf(thermostat)?.id || thermostat.id;
  } else if (ownSensor) {
    temperature = numeric(ownSensor.state.s);
    temperatureSource = ownSensor.id;
  } else if (conditioner) {
    temperature = conditioner.state.a.current_temperature;
    temperatureSource = sensorOf(conditioner)?.id || conditioner.id;
  } else if (temperatures.length) {
    temperature = numeric(temperatures[0].state.s);
    temperatureSource = temperatures[0].id;
  }

  // What an average is made of, for a chart that can show each sensor beside it.
  const partsOf = (sensor, list) =>
    (sensor?.state.a.entity_id || [])
      .map((id) => list.find((item) => item.id === id))
      .filter(Boolean)
      .map((item) => ({ id: item.id, name: item.device || item.name, value: numeric(item.state.s), device: item.device }));
  const averageHumidity = combined(humidities);

  const humiditySensor =
    averageHumidity ||
    humidities.find((sensor) => !sensor.device || !conditioners.has(sensor.device)) || humidities[0] || null;
  const climateHumidity = measuring.find((item) => item.state.a.current_humidity != null);
  return {
    temperature,
    temperatureSource,
    humidity: humiditySensor ? numeric(humiditySensor.state.s) : (climateHumidity?.state.a.current_humidity ?? null),
    humiditySource: humiditySensor?.id || null,
    temperatureParts: average ? partsOf(average, temperatures) : [],
    humidityParts: averageHumidity ? partsOf(averageHumidity, humidities) : [],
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
