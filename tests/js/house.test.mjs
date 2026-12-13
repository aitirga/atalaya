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
