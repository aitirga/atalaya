import test from "node:test";
import assert from "node:assert/strict";
import { calendarRange, comparePeriods, upcoming } from "../../atalaya/web/static/js/nutrition/score.js";
import { daysOf } from "../../atalaya/web/static/js/nutrition/model.js";

test("weeks start Monday and cross years and daylight saving", () => {
  const w = calendarRange("2025-01-01", "week", "2025-01-08");
  assert.equal(w.start, "2024-12-30");
  assert.equal(w.last, "2025-01-05");
  assert.equal(w.n, 7);
  assert.equal(calendarRange("2026-03-29", "week", "2026-04-04", -1).start, "2026-03-16");
});

test("calendar months vary in length and only compare elapsed days in an open month", () => {
  for (const [today, n] of [
    ["2024-03-30", 29],
    ["2025-03-30", 28],
    ["2026-01-02", 2],
  ]) {
    const { current, baseline, sample } = comparePeriods({}, { entries: [], today }, today, "month");
    assert.equal(baseline.n, n);
    assert.equal(sample.n, n);
    assert.equal(current.end, today);
    assert.equal(current.meanWeight, null);
    assert.equal(current.pace, null);
  }
  const done = comparePeriods({}, { entries: [], today: "2025-04-10" }, "2025-03-12", "month");
  assert.equal(done.current.n, 31);
  assert.equal(done.baseline.n, 28);
  assert.equal(done.current.end, "2025-03-31");
});

test("compare like weekdays, exclude missing weights, open food logs and later workouts", () => {
  const today = "2026-12-16";
  const entries = [
    { kind: "meal", day: "2026-12-14", parts: [{ grams: 100, kcal: 320 }] },
    { kind: "closed", day: "2026-12-14" },
    { kind: "meal", day: today, parts: [{ grams: 100, kcal: 999 }] },
    { kind: "workout", day: "2026-12-08", minutes: 60 },
    { kind: "workout", day: "2026-12-10", minutes: 90 },
    { kind: "measure", day: today, weight: 75 },
    { kind: "measure", day: "2026-12-14", weight: 74 },
    { kind: "fast", day: "2026-12-13", endDay: "2026-12-14", start: 100, end: 3600100 },
  ];
  const { current, baseline } = comparePeriods(daysOf(entries, true), { entries, today }, today, "week");
  assert.equal(current.meanWeight, 74.5);
  assert.equal(current.hours, 1);
  assert.equal(current.kcal, 320);
  assert.equal(baseline.minutes, 60);
  assert.equal(baseline.n, 3);
  assert.equal(comparePeriods(daysOf(entries, false), { entries, today }, today, "week").current.kcal, null);
});

test("after midnight the forecast for today stays until the weigh-in", () => {
  const today = { day: "2026-12-24", predicted: 78.8 };
  const tomorrow = { day: "2026-12-25", predicted: 78.7 };
  const weighed = { "2026-12-24": { weight: 78.6 } };
  assert.equal(upcoming([today], {}, "2026-12-24", "2026-12-24"), today);
  assert.equal(upcoming([today, tomorrow], weighed, "2026-12-24", "2026-12-24"), tomorrow);
  // Tomorrow has a forecast too without the scale, but the one for today goes first until it speaks.
  assert.equal(upcoming([today, tomorrow], {}, "2026-12-24", "2026-12-24"), today);
  assert.equal(upcoming([tomorrow], {}, "2026-12-24", "2026-12-24"), tomorrow);
  // Once weighed, today's is in the comparison: it is not offered as what is to come.
  assert.equal(upcoming([today], weighed, "2026-12-24", "2026-12-24"), undefined);
  assert.equal(upcoming([today], {}, "2026-12-23", "2026-12-24"), today);
  // A past day without a weigh-in keeps saying there is none.
  assert.equal(upcoming([today], {}, "2026-12-24", "2026-12-26"), undefined);
});
