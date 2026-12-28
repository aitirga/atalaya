import { eventPatterns } from "../../atalaya/web/static/js/nutrition/events.js";
import { posture } from "../../atalaya/web/static/js/nutrition/live-analysis.js";
import test from "node:test";
import assert from "node:assert/strict";
import {
  MAX_WEEKLY_LOSS,
  association,
  daysOf,
  history,
  activityWeek,
  calorieBalance,
  mealMargin,
  model,
  nutrients,
  shift,
  trend,
  workoutCut,
} from "../../atalaya/web/static/js/nutrition/model.js";
import {
  ellipse,
  measure,
  plane,
  scan,
  sceneOf,
  torsoEstimate,
} from "../../atalaya/web/static/js/nutrition/geometry.js";
import { findFrame, moveFrame } from "../../atalaya/web/static/js/nutrition/mirror.js";
import { sectionModel } from "../../atalaya/web/static/js/nutrition/sections.js";
import { evaluation, overview, periodStats } from "../../atalaya/web/static/js/nutrition/score.js";

const end = "2026-03-30";
const cfg = { height: 175, base: 2300, adult: true, adaptive: true, target: 70, pace: 0.25, minutes: 120 };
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
  assert.equal(s.credit, 0);
  assert.equal(s.goal, 1840);
  assert.equal(model(days, end, { ...cfg, target: 80 }, true).deficit, 0);
  assert.equal(model(days, end, cfg, false).goal, undefined);
  for (let i = 1; i <= 9; i++) days[shift(end, -i)].closed = false;
  assert.equal(model(days, end, cfg, true).observed, null);
  assert.equal(model({}, end, cfg, true).deficit, 0);
});

test("weekly loss supports a 1.25 kg target and reports the adjustment after energy limits", () => {
  const days = { [end]: { ...makeDays()[end], weight: 80 } };
  const plan = (base, pace = 1) => model(days, end, { ...cfg, base, pace }, true);
  assert.equal(MAX_WEEKLY_LOSS, 1.25);
  assert.equal(plan(6500, 1.25).paceLimited, true);
  close(plan(6500, 1.25).appliedPace, 1170 / 1100);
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

test("weekly target stays visible when today's deficit is capped or paused", () => {
  const days = { [end]: { ...makeDays()[end], weight: 80 } };
  const plan = (opts = {}, rows = days) => model(rows, end, { ...cfg, pace: 1.25, ...opts }, true);
  assert.equal(plan().desiredPace, 1.25);
  assert.equal(plan().paceReason, "percent");
  assert.equal(plan().goal, 1886);
  close(plan().appliedPace, 414 / 1100);
  assert.equal(plan({ base: 1300 }).paceReason, "floor");
  assert.equal(plan({ target: 80 }).paceReason, "target");
  assert.equal(plan({ height: null }).paceReason, "profile");
  const summary = { ...cfg, pace: 1.25 };
  delete summary.height;
  assert.equal(model(days, end, summary, true).goal, plan().goal);
  assert.equal(plan({}, {}).paceReason, "weight");
  assert.equal(plan({}, {}).appliedPace, 0);
  assert.equal(plan({ pace: 0.25 }).paceReason, null);
  assert.equal(plan({ pace: 0 }).paceLimited, false);
});

test("guided adjustment applies the nearest feasible weekly target without adding usual activity twice", () => {
  const days = { [end]: { ...makeDays()[end], weight: 85 } };
  const guided = { ...cfg, base: 3600, pace: 1.25, guided: true, intakeFloor: 2200, deficitLimit: 1400 };
  const plan = (opts = {}, rows = days) => model(rows, end, { ...guided, ...opts }, true);
  const review = { pace: 1.25, target: 70, relaxedOn: end };
  assert.equal(plan({ review }).goal, 2500);
  assert.equal(plan({ review }).appliedPace, 1);
  assert.equal(plan({ review, pace: 0.5 }).desiredPace, 0.5);
  assert.equal(plan({ review, target: 75 }).desiredPace, 1.25);
  assert.equal(plan({ review: { ...review, relaxedOn: shift(end, 1) } }).desiredPace, 1.25);
  assert.equal(plan().goal, 2225);
  assert.equal(plan().appliedPace, 1.25);
  assert.equal(plan().paceLimited, false);
  assert.equal(plan({ intakeFloor: 2500 }).appliedPace, 1);
  assert.equal(plan({ intakeFloor: 2500 }).paceReason, "floor");
  assert.equal(plan({ deficitLimit: 550 }).appliedPace, 0.5);
  assert.equal(plan({ deficitLimit: 550 }).paceReason, "limit");
  assert.equal(plan({ target: 84.75 }).appliedPace, 0.25);
  assert.equal(plan({ target: 84.75 }).paceReason, "remaining");
  assert.equal(plan({ target: 85 }).deficit, 0);
  assert.equal(plan({ intakeFloor: null }).deficit, 0);
  assert.equal(plan({}, {}).deficit, 0);
  assert.equal(plan({ guided: false }).deficit, 648);
  const active = makeDays();
  active[end].active = 1000;
  active[end].workouts = [{ kcal: 400 }];
  const adjusted = plan({}, active);
  assert.equal(adjusted.credit, 400);
  assert.equal(adjusted.startingGoal, guided.intakeFloor);
  assert.equal(adjusted.goal, 2600);
  assert.equal(adjusted.deficit, adjusted.baseline - guided.intakeFloor);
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

test("torso cuts ignore missing feet, head and detached arms but require visible hips", () => {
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
  const front = scan(input, 55);
  close(front.lines.waist.cm, 32, 0.6);
  const corners = [
    [0, 0],
    [w, 0],
    [w, h],
    [0, h],
  ];
  const corrected = scan(input, 55, false, { width: 50, height: 100, corners });
  close(corrected.lines.waist.cm, front.lines.waist.cm);
  assert.throws(() => scan(input, 55, false, { width: 100, height: 100, corners }), /proporciones/);
  assert.throws(() => scan(input, 55, true));
  for (const i of [0, 25, 26, 27, 28]) points[i].visibility = 0;
  pixels.fill(1, 0, w);
  pixels.fill(1, w * (h - 1));
  assert.deepEqual(scan(input, 55).lines, front.lines);
  assert.ok(!("thigh" in front.lines));
  assert.match(posture(input, false).hint, /pecho/);
  assert.ok(!posture(input, true).ready);
  points[23].visibility = points[24].visibility = 0;
  assert.throws(() => scan(input, 55), /cadera/);
  assert.match(posture(input, false).hint, /cadera/);
});

test("mirror selfies exclude the raised arm on either side and preserve unobstructed sections", () => {
  for (const reflected of [true, false]) {
    const w = 400,
      h = 400;
    const points = Array.from({ length: 33 }, () => ({ visibility: 0 }));
    const pixels = new Float32Array(w * h);
    const x = (n) => (reflected ? w - n : n);
    const joint = (i, u, v) => (points[i] = { x: x(u) / w, y: v / h, visibility: 1 });
    const fill = (l, r, t, b) => {
      for (let y = t; y < b; y++) pixels.fill(1, y * w + Math.min(x(l), x(r)), y * w + Math.max(x(l), x(r)));
    };
    joint(11, 100, 75);
    joint(12, 300, 75);
    joint(23, 165, 275);
    joint(24, 235, 275);
    joint(13, 100, 185);
    joint(15, 100, 300);
    joint(14, 300, 185);
    joint(16, 200, 75);
    fill(140, 260, 55, 320);
    fill(80, 120, 75, 300);
    fill(287, 313, 75, 200);
    const pose = { w, h, pixels, points };
    const front = scan(pose, 50);
    assert.ok(posture(pose, false).ready);
    assert.ok(front.held);
    assert.deepEqual(front.blocked, []);
    close(front.lines.arm.cm, 10, 0.5);
    assert.ok(reflected ? front.lines.arm.a[0] > 200 : front.lines.arm.a[0] < 200);
    // Hand centred on the shirt, both outer edges still clear.
    joint(16, 200, 160);
    assert.ok(scan(pose, 50).lines.chest);
    // The bent elbow merges into the waist outline. Do not extrapolate it.
    joint(14, 265, 195);
    joint(16, 267, 95);
    fill(255, 285, 175, 210);
    const partial = scan(pose, 50);
    assert.ok(partial.blocked.includes("waist"));
    assert.equal(partial.lines.waist, null);
    assert.ok(partial.lines.belly && partial.lines.hip);
    const values = measure(partial, front);
    assert.ok(values.belly && values.hip && values.armWidth);
    assert.equal(values.waistWidth, undefined);
    assert.equal(values.volume, undefined);
    assert.equal(values.arm, undefined);
    // If the resting arm is hidden, never substitute the phone arm.
    points[13].visibility = 0;
    assert.equal(scan(pose, 50).lines.arm, null);
  }
});

test("camera scale uses 3D shoulder to hip distance", () => {
  const world = Array.from({ length: 33 }, (_, i) => ({ x: 0, y: i < 23 ? -0.4 : 0, z: i < 23 ? 0.3 : 0 }));
  assert.equal(torsoEstimate({ world }), 50);
  world[11].y = 3;
  assert.throws(() => torsoEstimate({ world }));
});

test("mirror fit needs four supported edges and handles slanted sides", () => {
  const w = 160,
    h = 220,
    gray = new Float32Array(w * h);
  assert.equal(findFrame(gray, w, h), null);
  for (let y = 15; y < 201; y++) gray.fill(190, y * w + Math.round(10 + y * 0.05), y * w + 145);
  const corners = findFrame(gray, w, h);
  assert.ok(corners);
  [
    [11, 15],
    [145, 15],
    [145, 201],
    [20, 201],
  ].forEach(([x, y], i) => {
    close(corners[i][0], x, 2);
    close(corners[i][1], y, 2);
  });
  gray.fill(190, 0, w * 20);
  assert.equal(findFrame(gray, w, h), null);
});

test("mirror handles move one corner or one whole edge and cannot invert the frame", () => {
  const pts = [
    [5, 5],
    [95, 5],
    [95, 95],
    [5, 95],
  ];
  assert.deepEqual(moveFrame(pts, 0, 10, 5, 100, 100)[0], [15, 10]);
  assert.deepEqual(moveFrame(pts, 4, 10, 5, 100, 100), [
    [5, 10],
    [95, 10],
    [95, 95],
    [5, 95],
  ]);
  assert.deepEqual(moveFrame(pts, 7, -10, 5, 100, 100), [
    [0, 5],
    [95, 5],
    [95, 95],
    [0, 95],
  ]);
  assert.deepEqual(moveFrame(pts, 0, 99, 99, 100, 100), pts);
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
  const torso = { ...row, torsoCm: 50, manualScale: false };
  assert.ok(!comparable(row, torso));
  assert.ok(!comparable(torso, { ...torso, manualScale: true }));
  assert.ok(!comparable(torso, { ...torso, torsoCm: 48 }));
  for (const field of ["paired", "rectified", "stature", "scene"])
    assert.ok(!comparable(row, { ...row, [field]: null }));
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

test("Companion exercise and workout minutes use the larger total, never their sum", () => {
  const rows = [{ day: end, kind: "energy", exercise: 40, steps: 7000 }];
  const days = daysOf(rows, true);
  assert.equal(days[end].steps, 7000);
  assert.equal(model(days, end, cfg, true).week.days, 1);
  assert.equal(periodStats(days, end, 7).minutes, 40);
  rows.push({ day: end, kind: "workout", minutes: 25 });
  assert.equal(daysOf(rows, true)[end].minutes, 40);
});

test("maintenance starts without a manual value and recalibrates from completed days", () => {
  const { base, ...plan } = { ...cfg, autoBase: true };
  const days = makeDays();
  const stats = () => model(days, end, plan, true);
  close(stats().total, 2308);
  for (let n = 0; n <= 7; n++) days[shift(end, -n)].resting = 1680;
  days[end].resting = 4500;
  days[shift(end, -1)].resting = 4000;
  assert.equal(stats().watchDays, 7);
  assert.equal(stats().appleBase, 2100);
  close(stats().total, 2204);
  for (const d of Object.values(days)) d.closed = false;
  assert.equal(stats().total, 2100);
  days[shift(end, -1)].resting = 100;
  assert.equal(stats().goal, undefined);
  assert.equal(stats().deficit, undefined);
  assert.equal(model(days, end, { ...plan, base: 2700 }, true).goal, undefined);
  assert.equal(model(days, end, cfg, true).base, base);
  assert.equal(model(days, end, plan, false).goal, undefined);
});

test("marked days compare consecutive weights only and do not invent calories", () => {
  const rows = history({}, end, 12).flatMap(({day}, i) => [
    {kind:"measure", day, weight: 80 + Math.floor((i+2)/4)},
    ...(i%4 === 1 ? [{kind:"event", day, tags:["party","late"]}] : []),
  ]);
  const days = daysOf(rows, true);
  const groups = eventPatterns(days, end);
  assert.equal(groups.length, 2);
  assert.equal(groups[0].pairs, 3);
  assert.equal(groups[0].controls, 8);
  assert.equal(groups[0].difference, 1);
  assert.equal(days[shift(end, -2)].kcal, 0);
  delete days[shift(end,-1)].weight;
  assert.equal(eventPatterns(days, end)[0].difference, null);
  assert.equal(eventPatterns(days, shift(end,-2))[0].pairs, 2);
});

test("only today's workouts change the margin, independent of Apple totals and exercise minutes", () => {
  const rows = history({}, end, 10).slice(0, -1).map(({ day }) => ({ day, kind: "energy", active: 400 }));
  rows.push({ day: shift(end, -1), kind: "workout", kcal: 800, minutes: 60 });
  rows.push({ day: end, kind: "meal", parts: [{ grams: 200, kcal: 800 }] });
  for (const plan of [{ base: 1900 }, { ...cfg, pace: 0 }]) {
    for (const active of [null, 0, 200, 1300]) {
      const entries = [...rows, { day: end, kind: "energy", active, exercise: 85, steps: 8000 }];
      const balance = () => calorieBalance(model(daysOf(entries, true), end, plan, true));
      assert.equal(balance().remaining, 300);
      entries.push({ day: end, kind: "workout", minutes: 30 });
      assert.equal(balance().credit, 0);
      entries.push({ day: end, kind: "workout", source: "Apple", kcal: 310.4, minutes: 35 },
        { day: end, kind: "workout", kcal: 189.6, minutes: 20 });
      assert.deepEqual(balance(), { base: 1900, net: 1100, limit: 2400, eaten: 1600, credit: 500, remaining: 800 });
    }
  }
});

test("meal preview uses workout calories with and without a history of Apple readings", () => {
  const days = makeDays();
  const s = model(days, end, cfg, true);
  assert.equal(s.goal, 1840);
  assert.equal(mealMargin(s, 100, 100), -160);
  assert.equal(mealMargin(s, 100, 400), 140);
  for (const d of Object.values(days)) {
    delete d.active;
    d.motion = 200;
    d.workouts = [{ kcal: 200 }];
  }
  days[end].motion = 600;
  days[end].workouts = [{ kcal: 600 }];
  const trained = model(days, end, { ...cfg, pace: 0 }, true);
  assert.equal(trained.reference, 200);
  assert.equal(trained.goal, 2704);
  const manual = model(days, end, { base: 2200 }, true);
  assert.equal(mealMargin(manual, 300, 100), 600);
});

test("editable resting estimate works on day one and learns once per completed day", () => {
  const plan = { ...cfg, pace: 0, autoBase: true, basal: 1800 };
  const estimate = (rows) => model(daysOf(rows, true), end, plan, true);
  assert.equal(estimate([]).goal, 1800);
  assert.equal(mealMargin(estimate([]), 1000, 100), 900);
  const rows = [{ day: end, kind: "workout", minutes: 45, kcal: 200 }];
  assert.equal(estimate(rows).goal, 2000);
  rows.push({ day: end, kind: "energy", resting: 2300, active: 300, exercise: 20 });
  assert.equal(estimate(rows).goal, 2000);
  assert.equal(estimate(rows).week.minutes, 45);
  for (let i = 1; i <= 8; i++) rows.push({
    day: shift(end, -i), kind: "energy", active: 400, resting: 2000, restingHour: i === 1 ? 17 : 23,
  });
  const result = estimate(rows);
  assert.equal(result.restDays, 7);
  assert.equal(result.basal, 1900);
  assert.equal(result.total, 2300);
  assert.equal(result.goal, 2100);
  assert.equal(plan.basal, 1800);
  assert.equal(estimate(rows).basal, result.basal);
  assert.equal(model(daysOf(rows, true), end, { ...plan, autoBase: false }, true).basal, undefined);
});

test("fixed goal, diary ring and recap credit the workout once and ignore the daily active total", () => {
  const entries = [
    { day: end, kind: "energy", active: 500 },
    { day: end, kind: "workout", minutes: 45, kcal: 400 },
    { day: end, kind: "meal", parts: [{ grams: 300, kcal: 900 }] },
    { day: end, kind: "closed" },
  ];
  const days = daysOf(entries, true);
  const plan = { base: 2200 };
  const stats = model(days, end, plan, true);
  assert.deepEqual(calorieBalance(stats), { base: 2200, net: 2300, limit: 2600, eaten: 2700, credit: 400, remaining: -100 });
  assert.deepEqual(calorieBalance(stats, 100, 300), { base: 2200, net: 2100, limit: 2900, eaten: 2800, credit: 700, remaining: 100 });
  assert.equal(calorieBalance(stats).remaining, -100);
  const [item] = overview({ entries, energy: true }, days, plan, end);
  assert.equal(item.goal, "Meta 2600 ±10 %");
  assert.equal(item.status, "En rango");
});

test("an Apple Watch workout detected by Atalaya counts until a session with kcal replaces it", () => {
  const entries = [
    { day: end, kind: "energy", active: 500, exercise: 46 },
    { day: end, kind: "energy", workoutKcal: 260, workoutMinutes: 46 },
    { day: end, kind: "meal", parts: [{ grams: 300, kcal: 600 }] },
  ];
  const plan = { base: 2000 };
  let stats = model(daysOf(entries, true), end, plan, true);
  assert.equal(stats.estimated, true);
  assert.equal(calorieBalance(stats).credit, 260);
  entries.push({ day: end, kind: "workout", name: "Entreno", minutes: 46 });
  assert.equal(calorieBalance(model(daysOf(entries, true), end, plan, true)).credit, 260);
  entries.at(-1).kcal = 200;
  stats = model(daysOf(entries, true), end, plan, true);
  assert.equal(stats.estimated, false);
  assert.equal(calorieBalance(stats).credit, 200);
  assert.equal(model(daysOf(entries, false), end, plan, false).credit, undefined);
});

test("a workout the iPhone sent only in part is marked until its kcal are written by hand", () => {
  const entries = [
    { day: end, kind: "energy", active: 273, exercise: 27 },
    { day: end, kind: "energy", workoutKcal: 172, workoutMinutes: 26, workoutCut: "22:27" },
  ];
  assert.equal(workoutCut(daysOf(entries, true)[end]), "22:27");
  entries.push({ day: end, kind: "workout", name: "Entreno", minutes: 80 });
  assert.equal(workoutCut(daysOf(entries, true)[end]), "22:27");
  assert.equal(daysOf(entries, true)[end].motion, 273);
  entries.at(-1).kcal = 472;
  const day = daysOf(entries, true)[end];
  assert.equal(workoutCut(day), null);
  assert.equal(day.motion, 573);
  assert.equal(workoutCut(undefined), null);
});

test("the full workout counts at the intake floor, on day one and before setting a goal", () => {
  const days = makeDays();
  days[end].workouts = [{ kcal: 100 }];
  const stats = model(days, end, cfg, true);
  assert.equal(calorieBalance(stats).credit, 100);
  const preview = calorieBalance(stats, 0, 300);
  assert.equal(preview.credit, 400);
  assert.equal(preview.remaining, 240);
  assert.equal(calorieBalance(stats).remaining, -60);
  const first = model({ [end]: days[end] }, end, cfg, true);
  assert.equal(calorieBalance(first).credit, 100);
  assert.equal(calorieBalance(first, 0, 300).limit, first.goal + 300);
  const pending = model({ [end]: days[end] }, end, {}, true);
  assert.deepEqual(calorieBalance(pending), { base: undefined, net: 1900, limit: null, eaten: 2000, credit: 100, remaining: null });
});

test("workouts reduce net intake while the ring target stays fixed throughout the preview", () => {
  const entries = history({}, end, 10).map(({ day }) => ({ day, kind: "energy", active: 400 }));
  entries.push({ day: end, kind: "workout", kcal: 600, minutes: 60 });
  entries.push({ day: end, kind: "meal", parts: [{ grams: 200, kcal: 800 }] });
  const stats = model(daysOf(entries, true), end, { ...cfg, pace: 0 }, true);
  assert.deepEqual(calorieBalance(stats), { base: 1900, net: 1000, limit: 2500, eaten: 1600, credit: 600, remaining: 900 });
  const preview = calorieBalance(stats, 0, 1200);
  assert.equal(preview.base, 1900);
  assert.equal(preview.net, -200);
  assert.equal(preview.remaining, 2100);
  assert.equal(calorieBalance(stats).net, 1000);
});

test("rolling activity follows home midnight, keeps missing exercise distinct from zero and refreshes each metric", () => {
  const rows = [
    { day: shift(end, -7), kind: "energy", exercise: 50 },
    { day: shift(end, -6), kind: "energy", exercise: 15, active: 300, steps: 1200 },
    { day: shift(end, -1), kind: "energy", exercise: 0 },
    { day: end, kind: "energy", active: 200, steps: 4000 },
  ];
  const stats = () => activityWeek(daysOf(rows, true), end);
  assert.equal(stats().values.at(-1).exercise, undefined);
  assert.equal(stats().values.at(-2).exercise, 0);
  assert.equal(stats().before.minutes, 50);
  assert.equal(stats().week.minutes, 15);
  rows.push({ day: end, kind: "workout", minutes: 25, kcal: 120 }, { day: end, kind: "energy", exercise: 30 });
  assert.deepEqual(stats().week, { minutes: 45, sessions: 1, days: 2, motion: 500, steps: 5200 });
  const tomorrow = activityWeek(daysOf(rows, true), shift(end, 1));
  assert.equal(tomorrow.week.minutes, 30);
  assert.equal(tomorrow.week.steps, 4000);
  assert.equal(tomorrow.values.at(-1).day, shift(end, 1));
});
