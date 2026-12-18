import { tracker } from "../../atalaya/web/static/js/nutrition/tracking.js";
import { mealGuide } from "../../atalaya/web/static/js/nutrition/live-analysis.js";
import test from "node:test";
import assert from "node:assert/strict";
import { fitRim, photoRequest } from "../../atalaya/web/static/js/nutrition/plate.js";

function raster(fn) {
  const width = 320,
    height = 260;
  const data = new Uint8ClampedArray(width * height * 4);
  for (let y = 0; y < height; y++)
    for (let x = 0; x < width; x++) {
      const pos = (y * width + x) * 4;
      data.fill(fn(x, y), pos, pos + 3);
      data[pos + 3] = 255;
    }
  return { data, width, height };
}
function scene({ cx = 147, cy = 137, a = 108, b = 102, theta = 0.1 } = {}) {
  return raster((x, y) => {
    const u = ((x - cx) * Math.cos(theta) + (y - cy) * Math.sin(theta)) / a;
    const v = ((y - cy) * Math.cos(theta) - (x - cx) * Math.sin(theta)) / b;
    const d = u * u + v * v;
    if (d > 1) return 98 + 10 * Math.sin(x / 6);
    if (d < 0.33) return 124 + 42 * Math.sin(y / 3);
    return 222 + 6 * Math.cos(y / 5);
  });
}

test("a cluttered plate supplies optical scale from a circle or a rotated ellipse", () => {
  for (const [a, b, t] of [
    [108, 102, 0.1],
    [130, 58, 0.12],
    [111, 42, -0.22],
    [106, 106, 0],
  ]) {
    const r = fitRim(scene({ a, b, theta: t }));
    assert.ok(r && r.support > 90);
    for (const [key, value] of [
      ["x", 147],
      ["y", 137],
      ["rx", a],
      ["ry", b],
    ])
      assert.ok(Math.abs(r[key] - value) < 2, key);
  }
});
test("reject uniform fields, stripes, rectangular placemats and heavily clipped rims", () => {
  assert.equal(fitRim(raster(() => 255)), null);
  assert.equal(fitRim(raster((x) => (x % 40 < 10 ? 80 : 170))), null);
  assert.equal(fitRim(raster((x, y) => (x > 49 && x < 273 && y > 35 && y < 231 ? 231 : 80))), null);
  assert.equal(fitRim(scene({ cx: 60 })), null);
});
test("send only numeric rim hints beside the re-encoded images", () => {
  const data = photoRequest(
    [
      { src: "data:image/jpeg;base64,abc", rim: fitRim(scene()) },
      { src: "data:image/jpeg;base64,xyz", rim: null },
    ],
    "   un plato  ",
    26,
  );
  assert.deepEqual(data.photos, ["abc", "xyz"]);
  assert.equal(data.text, "un plato");
  assert.ok(data.rims[0].ratio > 90);
  assert.equal(data.rims[1], null);
  assert.equal(data.diameter, 26);
});

test("live plate framing checks the requested angle and ignores unrelated detections", () => {
  const top = mealGuide(scene(), [], false);
  assert.ok(top.ready && top.shapes.rim && top.shapes.box);
  const tilted = scene({ a: 130, b: 58 });
  assert.ok(!mealGuide(tilted, [], false).ready);
  assert.ok(mealGuide(tilted, [], true).ready);
  assert.ok(!mealGuide(scene(), [], true).ready);
  const blank = raster(() => 128);
  const detection = (categoryName, originX = 80) => ({
    categories: [{ categoryName, score: 0.9 }],
    boundingBox: { originX, originY: 70, width: 160, height: 120 },
  });
  assert.ok(!mealGuide(blank, [detection("person")], false).ready);
  assert.ok(mealGuide(blank, [detection("pizza")], false).ready);
  assert.ok(!mealGuide(blank, [detection("pizza", 0)], false).ready);
});

test("tracking damps jitter, tolerates one missed frame and clears a lost target", () => {
  const track = tracker();
  const frame = { w: 320, h: 260, ready: true, hint: "", shapes: { box: [100, 80, 40, 50] } };
  for (const ms of [0, 100, 200, 300, 400]) assert.ok(!track.sample(frame, ms).stable);
  assert.ok(track.sample(frame, 500).stable);
  track.draw(500, () => {});
  frame.shapes.box[0] += 2;
  assert.ok(track.sample(frame, 600).stable);
  track.draw(616, (_, [x]) => assert.ok(x > 100 && x < 102));
  const lost = { ...frame, ready: false, shapes: {}, hint: "Centra" };
  assert.ok(track.sample(lost, 700).stable);
  assert.ok(!track.sample({ ...lost, hint: "Acerca" }, 800).stable);
  assert.equal(
    track.draw(930, (_, coords, alpha) => assert.ok(alpha > 0 && alpha < 1)),
    1,
  );
  assert.equal(
    track.draw(1030, () => assert.fail()),
    0,
  );
  assert.ok(!track.sample(frame, 1100).stable);
});
