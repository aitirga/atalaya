import test from "node:test";
import assert from "node:assert/strict";
import { CRITERIA, criterionScore, evaluate, gap, idealRow } from "../../atalaya/web/static/js/nutrition/canon.js";
import { relief } from "../../atalaya/web/static/js/nutrition/definition.js";

const scan = (day, extra = {}) => ({
  kind: "measure",
  day,
  scene: 1,
  shoulderSpan: 39,
  waistWidth: 30,
  chestWidth: 33,
  bellyWidth: 31,
  armWidth: 10.9,
  definition: 3,
  definitionV: 2,
  sections: Array.from({ length: 25 }, (_, i) => 33 - i * 0.2),
  ...extra,
});

test("the start sits at the chosen level, the goal at 10, and slipping back goes below", () => {
  assert.equal(criterionScore(1.3, 1.3, 1.6, 4.5, true), 4.5);
  assert.equal(criterionScore(1.6, 1.3, 1.6, 4.5, true), 10);
  assert.equal(criterionScore(1.7, 1.3, 1.6, 4.5, true), 10);
  assert.ok(Math.abs(criterionScore(1.45, 1.3, 1.6, 4.5, true) - 7.25) < 0.06);
  assert.ok(criterionScore(1.2, 1.3, 1.6, 4.5, true) < 4.5);
  assert.equal(criterionScore(1, 1, -0.5, 4.5, false), 4.5);
  assert.equal(criterionScore(-1, 1, -0.5, 4.5, false), 10);
  assert.equal(criterionScore(null, 1, 2, 4.5, true), null);
  // Already past the goal when it was set: any slip still costs.
  assert.ok(criterionScore(1.55, 1.7, 1.6, 4.5, true, 0.12) < 10);
});

test("with nothing saved the latest scan is the start, and progress is measured from a saved start", () => {
  const first = scan("2026-12-01");
  const now = evaluate(first, undefined, [first], first);
  assert.equal(now.score, 4.5);
  assert.ok(now.items.every((i) => i.score === 4.5 || i.score === 10));
  const better = scan("2026-12-20", { waistWidth: 28.5, bellyWidth: 28.8, definition: 5 });
  const physique = { level: 4.5, since: "2026-12-01", base: {} };
  const later = evaluate(better, physique, [first, better], better);
  assert.ok(later.score > 4.5 && later.score < 10);
  assert.equal(later.items.find((i) => i.key === "vtaper").base, 39 / 30);
  // An older definition reading (another scale) does not count.
  assert.equal(evaluate(scan("2026-12-02", { definitionV: undefined }), physique, [first], first).items.at(-1).value, null);
});

test("each gap is said in centimetres, and the ideal keeps the hips and narrows the waist", () => {
  const row = scan("2026-12-01");
  const items = Object.fromEntries(evaluate(row, undefined, [row], row).items.map((i) => [i.key, i]));
  assert.match(gap(items.vtaper, row), /^Cintura −4 cm/);
  assert.match(gap(items.chest, row), /^Pecho \+6 cm/);
  const ideal = idealRow(row, undefined);
  assert.equal(ideal.sections[24], row.sections[24]);
  // The waist narrows to the V and the chest widens to 1.3 × that waist; the chest never shrinks.
  assert.ok(ideal.sections[8] < row.sections[8] && ideal.sections[0] > row.sections[0]);
  assert.equal(idealRow({ ...row, chestWidth: 40 }, undefined).sections[0], row.sections[0]);
  assert.equal(CRITERIA.length, 5);
});

test("the new definition discounts grain, cancels gradients and is demanding", () => {
  const sample = (value, w = 64, h = 96) => {
    const data = new Uint8ClampedArray(w * h * 4);
    for (let i = 0; i < w * h; i++) data.fill(value(i % w, Math.floor(i / w)), i * 4, i * 4 + 3);
    return relief({ data, width: w, height: h });
  };
  let seed = 7;
  const random = () => ((seed = (seed * 16807) % 2147483647) / 2147483647 - 0.5) * 2;
  assert.equal(sample((x, y) => 75 + x + y / 2), 0);
  const grooves = sample((x, y) => 130 + 14 * Math.sin(y / 3.5) + 10 * Math.sin(x / 3));
  const grain = sample(() => 130 + 12 * random());
  assert.ok(grooves > 4 && grooves < 9.5, String(grooves));
  assert.ok(grain < 2, String(grain));
  assert.ok(sample((x, y) => 130 + 4 * Math.sin(y / 3.5)) < grooves / 2);
});
