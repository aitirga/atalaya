import assert from "node:assert/strict";
import { test } from "node:test";
import { readFileSync } from "node:fs";

// The browser modules are plain JS without a package.json.
const load = (file) => {
  const source = readFileSync(new URL(`../../atalaya/web/static/js/${file}.js`, import.meta.url));
  return import(`data:text/javascript;base64,${source.toString("base64")}`);
};
const { buildHome } = await load("model");
const { robotPosition } = await load("house3d/robot");
const { daylight, solarPosition } = await load("house3d/sun");
const { heatGradient, heatHex } = await load("house3d/heat");
const { sunOpenings } = await load("house3d/openings");

const plan = {
  grid: ["...#...", "...#...", "...#..."],
  rooms: [
    { name: "Salón", area: "living", x: 0, z: 0, w: 3, d: 3 },
    { name: "Comedor", area: "dining", x: 4, z: 0, w: 3, d: 3 },
  ],
  lights: [{ entity: "light.sofa", x: 1, z: 1 }, { entity: "light.table", x: 5, z: 1 }],
  things: [{ kind: "presence", entity: "binary_sensor.table", x: 5, z: 1 }],
};

test("a dining zone gets only its own light and occupancy, without changing Home Assistant", () => {
  const states = {
    "light.sofa": { s: "off", a: {} }, "light.table": { s: "on", a: {} },
    "binary_sensor.table": { s: "on", a: { device_class: "occupancy" } },
  };
  const store = {
    viewer: {}, areas: [{ id: "living", name: "Salón" }], floorplan: { plan }, states,
    entities: Object.fromEntries(Object.keys(states).map((id) => [id, { area: "living" }])),
  };
  const home = buildHome(store);
  assert.deepEqual(home.rooms.map((room) => room.lights.map((item) => item.id)), [["light.sofa"], ["light.table"]]);
  assert.equal(home.rooms[1].occupied, true);
  assert.equal(home.zones.byEntity.get("binary_sensor.table"), "dining");
  assert.equal(home.lightsOn.length, 1);
  states["binary_sensor.table"].s = "off";
  assert.ok(!buildHome(store).rooms[1].occupied);
  store.floorplan = null;
  assert.equal(buildHome(store).rooms[0].lights.length, 2);
  assert.equal(store.entities["light.table"].area, "living");
});

test("a thermometer placed in a dining zone gives it its own temperature, and the room's average steps aside", () => {
  const states = {
    "light.table": { s: "off", a: {} },
    "binary_sensor.table": { s: "off", a: { device_class: "occupancy" } },
    "sensor.thermo_t": { s: "19.4", a: { device_class: "temperature" } },
    "sensor.thermo_h": { s: "48", a: { device_class: "humidity" } },
    "sensor.mean": { s: "20.4", a: { device_class: "temperature", entity_id: ["sensor.thermo_t", "sensor.tado_t"] } },
    "sensor.tado_t": { s: "21.3", a: { device_class: "temperature" } },
  };
  const entities = Object.fromEntries(Object.keys(states).map((id) => [id, { area: "living" }]));
  entities["sensor.thermo_t"].device = entities["sensor.thermo_h"].device = "thermo";
  const placed = { ...plan, things: [...plan.things, { entity: "sensor.thermo_t", kind: "sensor", x: 5, z: 2 }] };
  const store = { viewer: {}, areas: [{ id: "living", name: "Salón" }], floorplan: { plan: placed }, states, entities };
  const [living, dining] = buildHome(store).rooms;
  assert.deepEqual([dining.temperature, dining.humidity], [19.4, 48]);
  assert.equal(living.temperature, 21.3);
  store.floorplan = { plan };
  assert.equal(buildHome(store).rooms[0].temperature, 20.4);
});

const spec = { entity: "vacuum.robot", x: 6, z: 2 };
const robot = { roles: { map: "camera.map", room: "sensor.room" } };
function locate(s, a, map, room) {
  return robotPosition(plan, spec, robot, {
    [spec.entity]: { s, a }, "camera.map": { s: "ok", a: map }, "sensor.room": { s: room },
  });
}
const vacuum = { selected_map: "Home", rooms: { Home: [{ id: 3, name: "Dining Room" }] }, current_segment: 3 };
const map = {
  rotation: 270, rooms: { 3: { x0: -100, x1: 100, y0: 0, y1: 200 } },
  vacuum_position: { x: 100, y: 50 },
};

test("the base wins over a stale segment and a lost robot never pretends to be docked", () => {
  assert.deepEqual(locate("docked", vacuum, map), { x: 6, z: 2, docked: true });
  assert.equal(locate("unavailable", vacuum, map), null);
  assert.equal(locate("cleaning", { ...vacuum, located: false }, map), null);
  assert.equal(locate("returning", {}, null, "Unknown"), null);
});

test("rotated coordinates follow the robot and fall back to the reported room", () => {
  assert.deepEqual(locate("cleaning", vacuum, map), { x: 5.5, z: 0, room: "Comedor" });
  assert.deepEqual(locate("paused", vacuum, { ...map, vacuum_position: { x: -100, y: 200 } }), { x: 4, z: 2, room: "Comedor" });
  assert.deepEqual(locate("cleaning", vacuum, { ...map, vacuum_position: { x: 300, y: 50 } }), { x: 5, z: 1, room: "Comedor" });
  assert.deepEqual(locate("returning", {}, null, "Living Room"), { x: 1, z: 1, room: "Salón" });
});

test("the sun is where the almanac puts it, and the day has a sunrise and a sunset", () => {
  // Madrid, the June solstice at 12:00 UTC: high in the south; at 20:00 UTC low in the west.
  const noon = solarPosition(new Date("2026-06-21T12:00:00Z"), 40.4, -3.7);
  assert.ok(Math.abs(noon.elevation - 72.5) < 1.2, `elevation ${noon.elevation}`);
  assert.ok(noon.azimuth > 140 && noon.azimuth < 200, `azimuth ${noon.azimuth}`);
  const evening = solarPosition(new Date("2026-06-21T20:00:00Z"), 40.4, -3.7);
  assert.ok(evening.azimuth > 280 && evening.azimuth < 310 && evening.elevation < 8);
  const day = daylight(new Date("2026-12-13T12:00:00"), 41.4, 2.2);
  assert.ok(day.rise < day.set);
  assert.ok((day.set - day.rise) / 3600000 > 8.5 && (day.set - day.rise) / 3600000 < 9.5);
  assert.equal(daylight(new Date("2026-12-21T12:00:00"), 80, 15), null); // the polar night has no sunrise
});

test("the temperature map goes from cold blue to hot red", () => {
  assert.equal(heatHex(10), "#4f8dff");
  assert.equal(heatHex(30), "#ff5f4f");
  assert.equal(heatHex(16), "#4f8dff");
  assert.notEqual(heatHex(20), heatHex(23));
  assert.match(heatGradient(18, 22), /^linear-gradient\(90deg, #[0-9a-f]{6}(, #[0-9a-f]{6}){6}\)$/);
});

test("the sun comes in through the openings that have the sky behind them, a balcony's included", () => {
  // A room with a window to the east, a glass door and a doorway onto a balcony to the south, a window
  // onto a neighbour's wall to the west and a door to an inner room to the north.
  const grid = [
    "#####  ",
    "#...#  ",
    "##+##  ",
    "W...W  ",
    "#...#  ",
    "#G+##  ",
    "#...#  ",
    "#===#  ",
  ];
  const rooms = [
    { name: "Trastero", x: 1, z: 1, w: 3, d: 1, floor: "wood" },
    { name: "Salón", x: 1, z: 3, w: 3, d: 2, floor: "wood" },
    { name: "Balcón", x: 1, z: 6, w: 3, d: 1, floor: "terracotta" },
  ];
  const cells = (found) => found.map(({ x, z, out }) => `${x},${z}>${out}`).sort();
  assert.deepEqual(cells(sunOpenings(grid, rooms)), ["0,3>-1,0", "1,5>0,1", "2,5>0,1", "4,3>1,0"]);
  assert.deepEqual(cells(sunOpenings(grid, rooms, new Set(["east", "south"]))), ["1,5>0,1", "2,5>0,1", "4,3>1,0"]);
  assert.deepEqual(cells(sunOpenings(grid, rooms, new Set(["west"]))), ["0,3>-1,0"]); // the balcony's railing gives south
  const [door, , window] = sunOpenings(grid, rooms, new Set(["east", "south"])).sort((a, b) => a.x - b.x);
  assert.deepEqual([door.sill, window.sill > 0.5, window.head < door.head + 0.2], [0, true, true]);
});
