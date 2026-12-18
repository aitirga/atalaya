import test from "node:test";
import assert from "node:assert/strict";
import {
  association,
  daysOf,
  history,
  model,
  nutrients,
  shift,
  trend,
} from "../../atalaya/web/static/js/nutrition/model.js";
import { ellipse, measure, plane, scan, sceneOf } from "../../atalaya/web/static/js/nutrition/geometry.js";
import { sectionModel } from "../../atalaya/web/static/js/nutrition/sections.js";
import { evaluation, overview, periodStats } from "../../atalaya/web/static/js/nutrition/score.js";

const end = "2026-03-30";
const cfg = { base: 2300, adult: true, adaptive: true, target: 70, pace: 0.25, minutes: 120 };
const makeDays = () =>
  Object.fromEntries(
    history({}, end, 44).map((d, i) => [
      d.day,
      { ...d, closed: true, kcal: 2000, weight: 78 - 0.04 * i, active: 420, minutes: 0 },
    ]),
  );
const close = (a, b, tol = 0.001) => assert.ok(Math.abs(a - b) < tol, String(a) + " ≠ " + String(b));

test("calendar days, integral energy and missing macros", () => {
  assert.equal(shift(end, -1), "2026-03-29");
  assert.equal(shift("2024-03-01", -1), "2024-02-29");
  const parts = [{ grams: 50, kcal: 234 }];
  assert.deepEqual(nutrients(parts), { kcal: 117, protein: null, carbs: null, fat: null });
  const rows = [
    { kind: "meal", day: end, parts },
    { kind: "workout", day: end, kcal: 300, minutes: 42 },
    { kind: "energy", day: end, active: 500 },
    { kind: "energy", day: end, resting: 1500 },
  ];
  assert.equal(daysOf(rows, true)[end].motion, 500);
  assert.equal(daysOf(rows.slice(0, 2), true)[end].motion, 300);
  assert.equal(daysOf(rows, false)[end].motion, undefined);
  assert.equal(daysOf(rows, false)[end].kcal, undefined);
});

test("energy calibrates on complete historic days and ignores today, double counting and distant targets", () => {
  const days = makeDays();
  days[end].active = 1000;
  days[end].kcal = 100;
  const s = model(days, end, cfg, true);
  close(s.observed, 2308);
  assert.equal(s.credit, 290);
  assert.equal(s.goal, 2319);
  assert.equal(model(days, end, { ...cfg, target: 80 }, true).deficit, 0);
  assert.equal(model(days, end, cfg, false).goal, undefined);
  for (let i = 1; i <= 9; i++) days[shift(end, -i)].closed = false;
  assert.equal(model(days, end, cfg, true).observed, null);
  assert.equal(model({}, end, cfg, true).deficit, 0);
});

test("weekly loss supports 1 kg and reports the adjustment after energy limits", () => {
  const days = { [end]: { ...makeDays()[end], weight: 80 } };
  const plan = (base, pace = 1) => model(days, end, { ...cfg, base, pace }, true);
  assert.equal(plan(6500).goal, 5400);
  assert.equal(plan(6500).appliedPace, 1);
  assert.equal(plan(6500, 0.75).deficit, 825);
  assert.equal(plan(6500, 0).deficit, 0);
  assert.equal(plan(2300).deficit, 414);
  assert.equal(plan(2300).paceLimited, true);
  assert.equal(plan(1300).goal, 1200);
  close(plan(1300).appliedPace, 100 / 1100);
  const historyDays = makeDays();
  Object.values(historyDays).forEach((d, i) => (d.weight = 80 - i / 7));
  close(model(historyDays, end, { ...cfg, pace: 1 }, true).observed, 3100);
});

test("regression shrugs off a single extreme point and refuses sparse data", () => {
  const days = makeDays();
  days[shift(end, -10)].weight = 244;
  close(trend(Object.values(days)).slope, -0.04);
  assert.equal(trend(Object.values(days).slice(0, 3)).slope, null);
  assert.equal(association([[0, 1]]), null);
  const pairs = Array.from({ length: 12 }, (_, i) => [i % 4, 9 - (i % 4)]);
  close(association(pairs).r, -1);
  assert.equal(association(pairs.map((p) => [0, p[1]])), null);
});

test("day-after status respects weekly rest days, missing entries, incomplete meals and end of overnight fast", () => {
  const yesterday = shift(end, -1);
  const entries = [
    { kind: "workout", day: shift(end, -7), minutes: 125 },
    { kind: "fast", day: shift(end, -2), endDay: yesterday, start: 1, end: 14 * 3600000 + 1 },
    { kind: "meal", day: yesterday, parts: [{ grams: 100, kcal: 100 }] },
  ];
  const days = daysOf(entries, true);
  const items = overview({ entries, energy: true }, days, { ...cfg, fastHours: 14 }, yesterday);
  assert.deepEqual(
    items.map((i) => i.status),
    ["Por cerrar", "Cumplido", "Cumplido", "Sin datos"],
  );
  assert.equal(periodStats(days, yesterday, 7).kcal, null);
  assert.equal(overview({ entries, energy: false }, days, cfg, yesterday)[0].label, "Comidas");
});

test("forecast errors include only real pairs in the selected window", () => {
  const days = { [end]: { weight: 75 } };
  const score = evaluation(
    [
      { day: end, predicted: 75.2, baseline: 74.5 },
      { day: shift(end, 1), predicted: 75 },
    ],
    days,
    end,
  );
  close(score.mae, 0.2);
  close(score.base, 0.5);
  close(score.bias, 0.2);
  assert.equal(score.values.length, 1);
});

test("mirror homography, perspective and uncertain scene", () => {
  const project = plane(
    [
      [10, 10],
      [110, 10],
      [90, 190],
      [30, 190],
    ],
    60,
    180,
  );
  close(project([60, 10])[0], 30);
  close(project([90, 190])[1], 180);
  assert.throws(() => plane([[10, 10]], 60, 180));
  const fp = Array(48).fill(100);
  assert.equal(sceneOf(fp, [{ fingerprint: fp, scene: 2 }]), 2);
  assert.equal(
    sceneOf(fp, [
      { fingerprint: fp, scene: 2 },
      { fingerprint: fp, scene: 1 },
    ]),
    null,
  );
});

test("a single photo is width-only, paired ellipses and slice integration have known units", () => {
  close(ellipse(30, 30), 30 * Math.PI);
  const view = { lines: { waist: { cm: 30 } }, length: 40, slices: Array(25).fill(30) };
  assert.deepEqual(measure(view), { waistWidth: 30 });
  const result = measure(view, view);
  close(result.volume, (Math.PI * 225 * 40) / 1000, 0.06);
  assert.equal(measure(view, { ...view, slices: [null] }).volume, undefined);
  assert.throws(() => measure(view, { ...view, length: 12 }));
});

test("synthetic segmentation excludes detached arms and rejects clipped images", () => {
  const w = 256,
    h = 512,
    pixels = new Float32Array(w * h),
    points = Array.from({ length: 33 }, () => ({ x: 0.5, y: 0.15, visibility: 0.99 }));
  for (const [index, y] of [
    [11, 0.25],
    [13, 0.4],
    [23, 0.52],
    [25, 0.68],
    [27, 0.85],
  ]) {
    points[index] = { x: 0.32, y, visibility: 1 };
    points[index + 1] = { x: 0.68, y, visibility: 1 };
  }
  for (let y = 36; y <= 476; y++) {
    pixels.fill(1, y * w + 88, y * w + 168);
    if (y >= 150 && y < 260) pixels.fill(1, y * w + 25, y * w + 55);
  }
  const input = { w, h, pixels, points };
  const front = scan(input, 176);
  close(front.lines.waist.cm, 32, 0.6);
  assert.throws(() => scan(input, 176, true));
  pixels.fill(1, 0, w);
  assert.throws(() => scan(input, 176));
});

test("body assessment compares like-for-like scans only", async () => {
  const { comparable, describeShape } = await import("../../atalaya/web/static/js/nutrition/physique.js");
  const row = {
    scene: 1,
    paired: true,
    rectified: true,
    stature: 175,
    chestWidth: 39,
    waistWidth: 30,
    hipWidth: 34,
    bellyWidth: 33,
  };
  assert.ok(comparable(row, { ...row, waistWidth: 31 }));
  for (const field of ["paired", "rectified", "stature", "scene"]) assert.ok(!comparable(row, { ...row, [field]: null }));
  assert.match(describeShape(row, { ...row, day: end, waistWidth: 32 }).join(" "), /cintura.*-2 cm/);
});

test("viewing the section model from each side recovers the measured diameters", () => {
  const shape = { paired: true, sections: Array(25).fill(34), depths: Array(25).fill(23), length: 38 };
  const front = sectionModel(shape, 0),
    side = sectionModel(shape, 90);
  assert.equal(front.levels.length, 25);
  close(front.levels[3].right[0] - front.levels[3].left[0], 34);
  close(side.levels[3].right[0] - side.levels[3].left[0], 23);
  assert.equal(sectionModel({ ...shape, depths: null }, 35), null);
  assert.equal(sectionModel({ ...shape, sections: Array(25).fill(null) }, 35), null);
  assert.equal(sectionModel({ ...shape, paired: false }, 35), null);
});

test("prediction coverage keeps unweighed days separate and excludes pairs without a band", () => {
  const dates = [-3, -2, -1, 0].map((n) => shift(end, n));
  const days = { [dates[0]]: { weight: 74 }, [dates[2]]: { weight: 74.2 }, [end]: { weight: 74.3 } };
  const score = evaluation(
    dates.map((day, i) => ({ day, baseline: 74.6, predicted: 74.1, band: i ? 0.15 : null })),
    days,
    end,
    7,
  );
  assert.equal(score.hits, 1);
  assert.equal(score.bands, 2);
  assert.equal(score.missing, 1);
  assert.equal(score.values[0].hit, null);
  assert.equal(score.values[1].hit, true);
  assert.equal(score.values[2].hit, false);
  close(score.gain, score.base - score.mae);
});

test("Companion exercise fills gaps without adding minutes to workouts", () => {
  const rows = [{ day: end, kind: "energy", exercise: 40, steps: 7000 }];
  const days = daysOf(rows, true);
  assert.equal(days[end].steps, 7000);
  assert.equal(model(days, end, cfg, true).week.days, 1);
  assert.equal(periodStats(days, end, 7).minutes, 40);
  rows.push({ day: end, kind: "workout", minutes: 25 });
  assert.equal(daysOf(rows, true)[end].minutes, 25);
});
