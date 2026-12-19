import test from "node:test";
import assert from "node:assert/strict";
import { parseDecimal } from "../../atalaya/web/static/js/nutrition/common.js";
import { defaults, indexed, series } from "../../atalaya/web/static/js/nutrition/evolution.js";

test("a typed number reads with a comma or a point, whatever the keyboard gives", () => {
  for (const [text, n] of [
    ["78,5", 78.5],
    ["78.5", 78.5],
    [" 78,5 kg", 78.5],
    ["78", 78],
    ["78,", 78],
    [",5", 0.5],
    ["1.234,5", 1234.5],
    ["1,234.5", 1234.5],
  ])
    assert.equal(parseDecimal(text), n, text);
  for (const text of ["", ",", "abc", "7-8", null, undefined]) assert.equal(parseDecimal(text), null, String(text));
});

test("each measure belongs to its zone, and the default shows the best one per zone", () => {
  assert.deepEqual([series("waist").kind, series("waistWidth").kind, series("shoulderSpan").zone], ["contour", "width", "shoulder"]);
  assert.equal(series("weight"), null);
  const keys = ["shoulderSpan", "shoulderWidth", "chest", "chestWidth", "waistWidth", "volume", "definition"];
  assert.deepEqual(defaults(keys), ["shoulderSpan", "chest", "waistWidth", "volume", "definition"]);
});

test("the evolution indexes each measure to its first value in the range", () => {
  const day = (d, measures) => ({ day: d, measures });
  const period = [
    day("2026-12-01", [{ waist: 80 }]),
    day("2026-12-02", []),
    day("2026-12-03", [{ waist: 81 }, { waist: 79, volume: 30 }]),
  ];
  const [waist, volume] = indexed(period, ["waist", "volume", "chest"]);
  assert.deepEqual(waist.points.map((p) => [p.i, p.value, p.change]), [[0, 80, 0], [2, 79, -1.25]]);
  assert.deepEqual(volume.points.map((p) => p.change), [0]);
  assert.equal(indexed(period, ["chest"]).length, 0);
});

test("measures go from the shoulders down, contour before width, weight left out", async () => {
  const { order } = await import("../../atalaya/web/static/js/nutrition/evolution.js");
  assert.deepEqual(order(["definition", "waistWidth", "weight", "waist", "volume", "shoulderSpan", "thigh"]), [
    "shoulderSpan",
    "waist",
    "waistWidth",
    "thigh",
    "volume",
    "definition",
  ]);
});

test("each measure colours its own part of the body, and how it was measured", async () => {
  const { partOf } = await import("../../atalaya/web/static/js/nutrition/bodyicon.js");
  assert.deepEqual(partOf("waist"), { part: "waist", kind: "contour" });
  assert.deepEqual(partOf("chestWidth"), { part: "chest", kind: "width" });
  assert.deepEqual(partOf("shoulderSpan"), { part: "shoulder", kind: "span" });
  assert.deepEqual(partOf("armWidth"), { part: "arm", kind: "width" });
  assert.deepEqual(partOf("volume"), { part: "volume", kind: "volume" });
  assert.equal(partOf("definition").kind, "definition");
  assert.equal(partOf("weight"), null);
});
