import test from "node:test";
import assert from "node:assert/strict";
import { moveBorder, setShare } from "../../atalaya/web/static/js/nutrition/plate-composition.js";
import { applyShares, gramsOf, linkParts } from "../../atalaya/web/static/js/nutrition/plate-grams.js";
import { previewOf } from "../../atalaya/web/static/js/nutrition/plate-view.js";

const full = Buffer.alloc(8192, 255).toString("base64");
const round = (list) => list.map((x) => Math.round(x * 1000) / 1000);
const total = (list) => Math.round(list.reduce((a, x) => a + x, 0) * 1e9) / 1e9;

test("setting one share makes the others give way in proportion and always adds up", () => {
  assert.deepEqual(round(setShare([0.5, 0.3, 0.2], 0, 0.75)), [0.75, 0.15, 0.1]);
  // What was already set by hand stays while the rest has room.
  assert.deepEqual(round(setShare([0.5, 0.3, 0.2], 1, 0.4, [0])), [0.5, 0.4, 0.1]);
  // Without room, the held ones move too.
  assert.deepEqual(round(setShare([0.5, 0.3, 0.2], 1, 0.6, [0])), [0.286, 0.6, 0.114]);
  for (const value of [0, 0.01, 0.4, 0.985, 1, 3]) {
    for (const held of [[], [0], [0, 2]]) {
      const next = setShare([0.6, 0.35, 0.03, 0.02], 1, value, held);
      assert.equal(total(next), 1);
      assert.ok(next.every((x) => x >= 0.01 - 1e-9), value + " " + next);
    }
  }
  // A food that is not visible stays out of it, and a single food has nobody to trade with.
  assert.equal(setShare([0.5, 0.5, 0], 0, 0.7)[2], 0);
  assert.deepEqual(setShare([1], 0, 0.3), [1]);
});

test("dragging a border only trades between its two neighbours", () => {
  assert.deepEqual(round(moveBorder([0.5, 0.3, 0.2], 0, 1, 0.1)), [0.6, 0.2, 0.2]);
  assert.deepEqual(round(moveBorder([0.5, 0.3, 0.2], 1, 2, 5)), [0.5, 0.49, 0.01]);
  assert.deepEqual(round(moveBorder([0.5, 0.3, 0.2], 1, 2, -5)), [0.5, 0.01, 0.49]);
});

const result = {
  masks: [full, null, full],
  zones: [{ share: 0.5 }, { share: 0.3, estimated: true, point: [0.2, 0.4] }, { share: 0.2 }, null],
  draft: { parts: [{ name: "Arroz", grams: 200, low: 150, high: 250 }, { name: "Pollo", grams: 90, low: 80, high: 100 },
    { name: "Pan", grams: 40, low: 40, high: 40 }, { name: "Aceite", grams: 5 }] },
};

test("a food without an outline is still in the bars, with its point as the place for its name", () => {
  const { regions, pc } = previewOf({ ...result, pc: "Aitor-PC está ocupado." }, null);
  assert.deepEqual(regions.map((r) => [r.item, r.name, r.share, !!r.estimated]),
    [[0, "Arroz", 0.5, false], [1, "Pollo", 0.3, true], [2, "Pan", 0.2, false]]);
  assert.deepEqual(regions[1].center, [0.2, 0.4]);
  assert.equal(pc, "Aitor-PC está ocupado.");
  // Without any mask from the PC the bars still work.
  assert.equal(previewOf({ ...result, masks: [] }, null).regions.length, 1);
});

test("grams follow the bars, come back when undone, and respect weighed and hand-typed amounts", () => {
  const preview = previewOf(result, null);
  const { regions } = preview;
  const parts = linkParts(result.draft.parts, preview, "a");
  const moved = applyShares(parts, "a", regions, [0.25, 0.55, 0.2]);
  assert.deepEqual(moved.map((p) => p.grams), [100, 165, 40, 5]);
  assert.equal(moved[0].low, undefined);
  assert.deepEqual(gramsOf(moved, "a").slice(0, 2), [100, 165]);
  // Down to the least and back, without losing grams to rounding.
  const tiny = applyShares(moved, "a", regions, [0.01, 0.79, 0.2]);
  assert.deepEqual(applyShares(tiny, "a", regions, [0.5, 0.3, 0.2]).map((p) => p.grams), [200, 90, 40, 5]);
  const typed = moved.map((p, i) => (i ? p : { ...p, grams: 120 }));
  assert.equal(applyShares(typed, "a", regions, [0.5, 0.3, 0.2])[0].grams, 240);
  assert.deepEqual(applyShares(parts, "b", regions, [0.1, 0.7, 0.2]), parts);
});
