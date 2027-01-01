import test from "node:test";
import assert from "node:assert/strict";
import { daysOf, shift } from "../../atalaya/web/static/js/nutrition/model.js";
import { direction, easter, effect, occasions, weightTrend } from "../../atalaya/web/static/js/nutrition/occasions.js";
import { overview } from "../../atalaya/web/static/js/nutrition/score.js";

test("Christmas crosses the year and Holy Week follows Easter", () => {
  assert.equal(easter(2026), "2026-04-05");
  assert.equal(easter(2027), "2027-03-28");
  const trip = { kind: "occasion", from: "2026-08-01", to: "2026-08-15", name: "Viaje" };
  const rows = occasions(2026, [trip]);
  assert.equal(rows[0].to, "2027-01-06");
  assert.equal(rows.at(-1).from, "2026-03-29");
  assert.ok(rows.includes(trip));
  assert.ok(!occasions(2027, [trip]).includes(trip));
});

const measure = (day, weight) => ({ day, weight, kind: "measure" });
test("effects exclude the interval and outliers and require three distinct days either side", () => {
  const xmas = occasions(2026, [])[0];
  const days = daysOf([
    ...[70, 80, 70].map((w, i) => measure(shift(xmas.from, -i - 1), w)),
    measure(xmas.from, 80), measure(xmas.to, 80),
    measure("2027-01-07", 90),
    ...[71, 71, 69].map((w, i) => measure(shift(xmas.to, i + 1), w)),
    measure("2027-01-14", 74),
  ]);
  assert.equal(effect(days, "2027-01-08", xmas).change, null);
  assert.deepEqual(effect(days, "2027-01-13", xmas), {
    before: 3, after: 3, change: 1, ongoing: false, partial: false, pending: null,
  });
  assert.equal(direction(0.01), "Estable");
  assert.equal(direction(-0.2), "A la baja");
});

test("hidden summary omits weight, qualitative trend needs recent readings", () => {
  const entries = Array.from({ length: 10 }, (_, i) => measure(shift("2026-01-01", i), 75 + i / 10));
  const days = daysOf(entries);
  const items = () => overview({ entries }, days, { target: 72 }, "2026-01-10");
  assert.equal(items().at(-1).label, "Peso");
  entries.push({ kind: "weightPrivacy", hidden: true });
  assert.ok(!JSON.stringify(items()).includes("kg"));
  assert.equal(weightTrend(days, "2026-01-10", 14), "Al alza");
  assert.equal(weightTrend(days, "2026-02-01", 90), "Faltan pesajes");
});

test("an ongoing holiday compares only its elapsed days with the prior week", () => {
  const xmas = occasions(2026, [])[0];
  const days = daysOf(Array.from({ length: 14 }, (_, i) =>
    measure(shift(xmas.from, i - 7), i < 7 ? 74 : i < 10 ? 75 : 73)));
  const partial = effect(days, "2026-12-26", xmas);
  assert.equal(partial.after, 3);
  assert.equal(partial.change, 1);
  assert.ok(partial.partial && partial.ongoing);
});
