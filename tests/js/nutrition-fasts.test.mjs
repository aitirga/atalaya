import test from "node:test";
import assert from "node:assert/strict";
import { at, clock, dayOf, duration, finished, habit, problem, propose, since } from "../../atalaya/web/static/js/nutrition/fast-model.js";

const fast = (id, from, to) => ({ id, kind: "fast", start: at(...from), end: to && at(...to) });
const night = fast("a", ["2026-12-23", "20:30"], ["2026-12-24", "11:00"]);
const now = at("2026-12-26", "09:15");

test("a fast counts for the day it ended", () => {
  const nap = fast("b", ["2026-12-24", "13:00"], ["2026-12-24", "19:00"]);
  const days = finished([nap, night, fast("c", ["2026-12-25", "22:00"])]);
  assert.deepEqual(Object.keys(days), ["2026-12-24"]);
  assert.deepEqual(days["2026-12-24"].map((r) => r.id), ["a", "b"]);
  assert.equal(duration(night.end - night.start), "14 h 30 min");
  assert.equal(duration(59.8 * 60000), "1 h 00 min");
});

test("a past day is proposed at the usual hours, and today never goes past now", () => {
  const seen = propose([night], "2026-12-20", now);
  assert.deepEqual([dayOf(seen.start), clock(seen.start), dayOf(seen.end), clock(seen.end)], ["2026-12-19", "20:30", "2026-12-20", "11:00"]);
  assert.equal(propose([night], "2026-12-26", now).end, now);
  // Before the first one ever, something sensible.
  const first = propose([], "2026-12-20", now);
  assert.equal(duration(first.end - first.start), "14 h 00 min");
  // Somebody who fasts by day starts and ends on the same one.
  const noon = fast("n", ["2026-12-22", "08:00"], ["2026-12-22", "20:00"]);
  const same = propose([noon], "2026-12-23", now);
  assert.equal(dayOf(same.start), "2026-12-23");
  // With nights and a clock change, the times stay on the clock.
  const spring = propose([night], "2026-03-29", now);
  assert.equal(clock(spring.start) + clock(spring.end), "20:3011:00");
  // A whole day without eating is not a habit.
  assert.equal(habit([fast("l", ["2026-12-20", "20:00"], ["2026-12-22", "20:00"])], "2026-12-23").start, "21:00");
});

test("somebody who forgot to start did it at the usual hour, unless that is taken", () => {
  assert.equal(since([night], now), at("2026-12-25", "20:30"));
  const today = fast("t", ["2026-12-25", "20:30"], ["2026-12-26", "08:45"]);
  assert.equal(since([night, today], now), today.end);
});

test("hours that cannot be saved say why", () => {
  const draft = { start: at("2026-12-24", "21:00"), end: at("2026-12-25", "10:00") };
  assert.equal(problem([night], draft, now), null);
  assert.match(problem([night], { ...draft, end: draft.start }, now).text, /después/);
  assert.match(problem([night], { ...draft, end: now + 60000 }, now).text, /no ha llegado/);
  assert.match(problem([night], { start: NaN, end: null }, now).text, /dos horas/);
  assert.equal(problem([night], { ...draft, start: at("2026-12-24", "10:00") }, now).other, night);
  assert.equal(problem([night], { id: "a", start: night.start, end: night.end - 60000 }, now), null);
  // One still going on takes everything after it.
  const going = fast("g", ["2026-12-25", "21:00"]);
  assert.equal(problem([going], { start: now - 60000, end: now }, now).other, going);
  assert.equal(problem([going], draft, now), null);
});
