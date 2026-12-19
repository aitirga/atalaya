import test from "node:test";
import assert from "node:assert/strict";
import { parseDecimal } from "../../atalaya/web/static/js/nutrition/common.js";
import { defaults, indexed, series } from "../../atalaya/web/static/js/nutrition/evolution.js";

test("a typed number reads with a comma or a point, whatever the keyboard gives", () => {
  for (const [text, n] of [
    ["1.25", 1.25],
    ["1,25", 1.25],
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

test("every zone uses matching icons and chart strokes, including the three shoulder measurements", async () => {
  const { labels } = await import("../../atalaya/web/static/js/nutrition/geometry.js");
  const { colorOf, dashOf } = await import("../../atalaya/web/static/js/nutrition/evolution.js");
  const colors = new Set();
  for (const [zone, name] of Object.entries(labels)) {
    const width = zone + "Width";
    assert.equal(series(zone).label, name);
    assert.equal(series(width).zone, zone);
    assert.equal(colorOf(width), colorOf(zone));
    assert.equal(dashOf(zone), undefined);
    assert.ok(dashOf(width));
    colors.add(colorOf(zone));
  }
  assert.equal(colors.size, Object.keys(labels).length);
  assert.equal(colorOf("shoulderSpan"), colorOf("shoulder"));
  assert.equal(new Set(["shoulderSpan", "shoulder", "shoulderWidth"].map(dashOf)).size, 3);
  assert.equal(series("volumeWidth"), null);
});

test("the scan attaches only the views that contributed to its result", async () => {
  const { scanPhotos } = await import("../../atalaya/web/static/js/nutrition/album.js");
  const views = [{ key: "front", image: "one" }, { key: "side", image: "two" }];
  const front = { w: 800, h: 1200, lines: { arm: null, waist: { a: [200, 600], b: [600, 600], cm: 32 } } };
  const side = { w: 400, h: 600, lines: { waist: { a: [150, 300], b: [250, 300], cm: 20 } } };
  assert.deepEqual(scanPhotos(views, []), {});
  assert.deepEqual(scanPhotos([{ image: "local" }], [front]), {});
  assert.deepEqual(scanPhotos(views, [front]), {
    photos: ["front"], images: ["one"], photoLines: [{ waist: [.25, .5, .75, .5, 32] }],
  });
  const pair = scanPhotos(views, [front, side]);
  assert.deepEqual(pair.images, ["one", "two"]);
  assert.deepEqual(pair.photos, ["front", "side"]);
  assert.deepEqual(pair.photoLines[1].waist, [.375, .5, .625, .5, 20]);
});

test("a missing photo never pulls another session or puts the front measurements on the profile", async () => {
  const { linkedPhotos } = await import("../../atalaya/web/static/js/nutrition/album.js");
  const profile = { key: "p", side: "perfil" };
  const list = [profile, { key: "other", side: "frente" }, { key: "f", side: "perfil" }];
  assert.deepEqual(linkedPhotos({}, list), []);
  assert.deepEqual(linkedPhotos({ photos: ["missing"] }, list), []);
  assert.deepEqual(linkedPhotos({ photos: ["f", "p"] }, list), [profile]);
});
