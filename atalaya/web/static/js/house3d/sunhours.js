// When the sun gets into the house, room by room: the plan's openings (openings.js) and the sun's path
// (sun.js), with the 3D model's own rule for a beam (scene.js): the sun up, and in front of an opening
// rather than grazing it. Plain numbers, no three.js, so the climate chart can draw it.

import { sunOpenings } from "./openings.js";
import { solarPosition } from "./sun.js";

const GRAZING = 0.12; // the model draws no beam through an opening the sun only grazes

/** The way to the sun over the plan, flat (x right, z down the grid), or null with the sun down. */
export function sunWay(azimuth, elevation, bearing = 0) {
  if (elevation == null || elevation <= 0 || azimuth == null) return null;
  const turn = ((azimuth - bearing) * Math.PI) / 180; // clockwise from the top of the plan
  return { x: Math.sin(turn), z: -Math.cos(turn) };
}

/** The rooms the sun can reach, each with the ways out of its openings: [{ area, name, outs }]. */
export function sunRooms(plan) {
  const grid = plan?.grid || [];
  const rooms = plan?.rooms || [];
  const sides = plan?.sun_sides?.length ? new Set(plan.sun_sides) : null;
  const found = new Map();
  for (const { x, z, out } of sunOpenings(grid, rooms, sides)) {
    const [inX, inZ] = [x - out[0], z - out[1]];
    const room = rooms.find((item) => inX >= item.x && inX < item.x + item.w && inZ >= item.z && inZ < item.z + item.d);
    if (!room) continue;
    const key = room.area || room.name;
    const entry = found.get(key) || { area: room.area || null, name: room.name, outs: [] };
    if (!entry.outs.some(([dx, dz]) => dx === out[0] && dz === out[1])) entry.outs.push(out);
    found.set(key, entry);
  }
  return [...found.values()];
}

/** Whether the sun, at this azimuth and elevation, comes in through one of these ways out. */
export function sunIn(outs, azimuth, elevation, bearing = 0) {
  const way = sunWay(azimuth, elevation, bearing);
  return !!way && outs.some(([dx, dz]) => dx * way.x + dz * way.z > GRAZING);
}

/**
 * From `start` to `end` (seconds), the spans of daylight and, per room, of sun inside: { day, rooms },
 * each span [from, to] in seconds. The plan's `sun_ahead` runs the sun as many minutes ahead as the model.
 */
export function sunSpans(plan, place, start, end) {
  if (!plan || !Number.isFinite(place?.latitude) || !Number.isFinite(place?.longitude) || !(end > start)) return null;
  const rooms = sunRooms(plan);
  const ahead = Number.isFinite(plan.sun_ahead) ? plan.sun_ahead * 60 : 0;
  const bearing = plan.bearing || 0;
  // Five minutes a step, fewer for a long window: never more than about four thousand suns.
  const step = Math.max(300, Math.ceil((end - start) / 4000 / 300) * 300);
  const day = [];
  const inside = rooms.map(() => []);
  const extend = (spans, from, to) => {
    const last = spans[spans.length - 1];
    if (last && last[1] >= from) last[1] = to;
    else spans.push([from, to]);
  };
  for (let at = start; at < end; at += step) {
    const { azimuth, elevation } = solarPosition(new Date((at + step / 2 + ahead) * 1000), place.latitude, place.longitude);
    if (elevation <= 0) continue;
    const to = Math.min(end, at + step);
    extend(day, at, to);
    rooms.forEach((room, index) => {
      if (sunIn(room.outs, azimuth, elevation, bearing)) extend(inside[index], at, to);
    });
  }
  return {
    day,
    rooms: rooms.map((room, index) => ({ ...room, spans: inside[index] })).filter((room) => room.spans.length),
  };
}

/** Seconds covered by these spans. */
export const spanSeconds = (spans) => spans.reduce((sum, [from, to]) => sum + (to - from), 0);
