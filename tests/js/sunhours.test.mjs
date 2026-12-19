import test from "node:test";
import assert from "node:assert/strict";
import { sunIn, sunRooms, sunSpans, spanSeconds, sunWay } from "../../atalaya/web/static/js/house3d/sunhours.js";

// A room of 3×2 cells with a window on its south wall (the bottom of the grid), the top of the plan north.
const plan = {
  bearing: 0,
  grid: ["#####", "#...#", "#...#", "##W##"],
  rooms: [{ name: "Salón", area: "salon", x: 1, z: 1, w: 3, d: 2 }],
};

test("a window belongs to the room behind it, facing out of the plan", () => {
  assert.deepEqual(sunRooms(plan), [{ area: "salon", name: "Salón", outs: [[0, 1]] }]);
});

test("the sun comes in only from in front of the window, never down or grazing it", () => {
  const outs = [[0, 1]];
  assert.equal(sunIn(outs, 180, 30), true); // south, high
  assert.equal(sunIn(outs, 0, 30), false); // north: behind the wall
  assert.equal(sunIn(outs, 180, -2), false); // set
  assert.equal(sunIn(outs, 90, 20), false); // east: only grazes a south window
  assert.equal(sunIn(outs, 0, 30, 180), true); // the plan's top pointing south turns it round
  assert.equal(sunWay(180, -1), null);
});

test("a south window in Madrid gets the midday sun in December, and the plan's sun_ahead moves it", () => {
  const place = { latitude: 40.4, longitude: -3.7 };
  const start = Date.UTC(2026, 11, 19, 0, 0) / 1000 - 3600; // local midnight (UTC+1)
  const end = start + 86400;
  const found = sunSpans(plan, place, start, end);
  assert.equal(found.rooms.length, 1);
  const inside = found.rooms[0].spans;
  const daylight = spanSeconds(found.day);
  assert.ok(daylight > 9 * 3600 && daylight < 9.7 * 3600, `daylight ${daylight / 3600} h`);
  assert.ok(spanSeconds(inside) > 7 * 3600 && spanSeconds(inside) <= daylight); // a winter sun rises south of east
  const noon = start + 13.75 * 3600; // solar noon in Madrid in December, about 13:45
  assert.ok(inside.some(([from, to]) => from <= noon && noon < to));
  const later = sunSpans({ ...plan, sun_ahead: 60 }, place, start, end).rooms[0].spans;
  assert.ok(Math.abs(later[0][0] - (inside[0][0] - 3600)) <= 600, "an hour ahead lets the sun in an hour earlier");
});

test("no place or no window, no strip", () => {
  assert.equal(sunSpans(plan, null, 0, 86400), null);
  assert.deepEqual(sunSpans({ ...plan, grid: ["#####", "#...#", "#...#", "#####"] }, { latitude: 40, longitude: 0 }, 0, 86400).rooms, []);
});
