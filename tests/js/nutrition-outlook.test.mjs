import test from "node:test";
import assert from "node:assert/strict";
import { at, levels, project, reach, steady } from "../../atalaya/web/static/js/nutrition/outlook.js";
import { daysOf, model, shift } from "../../atalaya/web/static/js/nutrition/model.js";
import { overview } from "../../atalaya/web/static/js/nutrition/score.js";

const end = "2026-03-30";
const body = {
  now: { level: 80, margin: 0.4 },
  days: { "2026-03-29": [80.1, 0.5], [end]: [80, 0.4] },
  energy: { total: 2400 },
  upkeep: { [end]: [2400, 120, 1700, 2500], "2026-03-29": [2900, 120, 1700, 2300] },
  ahead: Array.from({ length: 52 }, (_, i) => ({ days: 7 * (i + 1), mid: 80, steady: 80 - 0.1 * (i + 1), margin: 1 + i / 10, per: i + 1, error: 0.5 })),
};
const cfg = { height: 178, adult: true, adaptive: true, autoBase: true, target: 75, pace: 0.5 };
const entries = [
  { kind: "config", ...cfg },
  { kind: "measure", day: end, weight: 80 },
  { kind: "measure", day: shift(end, -1), weight: 80 },
];

test("eating the maintenance keeps the weight, and less takes it down", () => {
  assert.ok(project(body, 2400).every((p) => p.kg === 80));
  const less = project(body, 1900);
  assert.equal(at(less, 70).kg, 75);
  assert.equal(at(less, 73.5).kg, 74.75);
  assert.equal(project(body)[1].margin, 1);
  assert.deepEqual(project(null), []);
  assert.deepEqual(steady(undefined), []);
});

test("the target date carries its margin and does not exist beyond the year", () => {
  const goal = reach(project(body, 1900), 75);
  assert.ok(Math.abs(goal.days - 70) < 1e-9);
  assert.ok(goal.early < goal.days && goal.days < goal.late);
  assert.equal(reach(steady(body), 60).days, null);
  assert.equal(reach(steady(body), 80.1), null);
  const up = reach(project(body, 2900), 85);
  assert.ok(up.down === false && up.early < up.days && Math.abs(up.days - 70) < 1e-9);
  assert.equal(reach(project(body, 2900), 75).days, null);
});

test("only days with a level are drawn", () => {
  assert.deepEqual(levels(body, end, 10).map((p) => p.i), [8, 9]);
  assert.deepEqual(levels(null, end, 10), []);
});

test("the goal follows the server's maintenance day by day, inside its bounds", () => {
  const days = daysOf(entries, true);
  const s = model(days, end, cfg, true, body);
  assert.equal(s.total, 2400);
  assert.equal(s.basal, 1700);
  assert.equal(s.learned, -100);
  assert.equal(s.floor, 0.8 * 2500);
  assert.equal(s.startingGoal, 2000);
  // Far from the equations it stops, and a manual maintenance is left alone.
  assert.equal(model(days, shift(end, -1), cfg, true, body).total, 2800);
  assert.equal(model(days, end, { ...cfg, autoBase: false, base: 2300 }, true, body).total, 2300);
  assert.equal(model(days, end, cfg, true).goal, undefined);
  assert.equal(model(days, end, cfg, false, body).goal, undefined);
  const energy = overview({ entries, energy: true, body }, days, cfg, end)[0];
  assert.match(energy.goal, /2000/);
});
