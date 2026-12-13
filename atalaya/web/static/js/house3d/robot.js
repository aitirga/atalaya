// The vacuum's rooms have their own names and coordinate system. Match a single
// room before using its bounds, so an old camera frame cannot cross a wall.
const fold = (name) => String(name || "").normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase().replaceAll("_", " ").trim();
const aliases = [
  ["living room", "sala de estar", "salon"], ["dining room", "comedor"],
  ["master bedroom", "bedroom", "dormitorio"], ["study", "estudio", "despacho"],
  ["kitchen", "cocina"], ["bathroom", "bano"], ["balcony", "balcon"],
  ["entrada", "recibidor", "entrance"], ["hallway", "corridor", "pasillo"],
];

function findRoom(rooms, name) {
  const key = fold(name);
  if (!key) return null;
  const exact = rooms.filter((room) => fold(room.name) === key);
  if (exact.length === 1) return exact[0];
  const names = aliases.find((group) => group.includes(key)) || [key];
  const matches = rooms.filter((room) => names.includes(fold(room.name)) || names.includes(fold(room.area)));
  return matches.length === 1 ? matches[0] : null;
}

function relativePosition(map, segment) {
  const bounds = map?.rooms?.[segment];
  const point = map?.vacuum_position;
  if (!bounds || !point || ![point.x, point.y, bounds.x0, bounds.x1, bounds.y0, bounds.y1].every(Number.isFinite)) return null;
  const u = (point.x - bounds.x0) / (bounds.x1 - bounds.x0);
  const v = (point.y - bounds.y0) / (bounds.y1 - bounds.y0);
  if (!(u >= 0 && u <= 1 && v >= 0 && v <= 1)) return null;
  return { 0: [u, 1 - v], 90: [v, u], 180: [1 - u, v], 270: [1 - v, 1 - u] }[map.rotation];
}

// Snap to walkable floor instead of putting the robot inside furniture.
function onFloor(plan, room, [u, v]) {
  const x = room.x + u * (room.w - 1);
  const z = room.z + v * (room.d - 1);
  if (plan.grid[Math.round(z)]?.[Math.round(x)] === ".") return { x, z };
  let best = null;
  let distance = Infinity;
  for (let j = room.z; j < room.z + room.d; j++) {
    for (let i = room.x; i < room.x + room.w; i++) {
      if (plan.grid[j]?.[i] !== ".") continue;
      const d = (x - i) ** 2 + (z - j) ** 2;
      if (d < distance) {
        best = { x: i, z: j };
        distance = d;
      }
    }
  }
  return best;
}

export function robotPosition(plan, spec, robot, states) {
  const state = states[spec.entity];
  if (!state || ["unavailable", "unknown"].includes(state.s)) return null;
  const a = state.a || {};
  if (state.s === "docked" || a.docked === true) return { x: spec.x, z: spec.z, docked: true };
  if (a.located === false) return null;
  const rooms = a.rooms?.[a.selected_map];
  const segment = Array.isArray(rooms) && rooms.find((item) => String(item.id) === String(a.current_segment));
  const room = findRoom(plan.rooms, segment?.name) || findRoom(plan.rooms, states[robot.roles.room]?.s);
  if (!room) return null;
  const camera = states[robot.roles.map];
  const map = !["unavailable", "unknown"].includes(camera?.s) && camera?.a;
  const coords = segment && (!map?.saved_map_id || !a.selected_map_id || map.saved_map_id === a.selected_map_id)
    ? relativePosition(map, segment.id) : null;
  const position = onFloor(plan, room, coords || [0.5, 0.5]);
  return position && { ...position, room: room.name };
}
