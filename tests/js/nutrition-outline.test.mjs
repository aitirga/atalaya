import test from "node:test";
import assert from "node:assert/strict";
import { POINTS, foodOutline } from "../../atalaya/web/static/js/nutrition/food-outline.js";
import { fitRim } from "../../atalaya/web/static/js/nutrition/plate.js";
import { mealGuide } from "../../atalaya/web/static/js/nutrition/live-analysis.js";

const W = 320,
  H = 260;
function raster(fn) {
  const data = new Uint8ClampedArray(W * H * 4);
  for (let y = 0; y < H; y++)
    for (let x = 0; x < W; x++) {
      const p = (y * W + x) * 4,
        [r, g, b] = fn(x, y);
      data[p] = r;
      data[p + 1] = g;
      data[p + 2] = b;
      data[p + 3] = 255;
    }
  return { data, width: W, height: H };
}
const plate = { cx: 160, cy: 130, a: 110, b: 106 };
const onPlate = (x, y) => ((x - plate.cx) / plate.a) ** 2 + ((y - plate.cy) / plate.b) ** 2 <= 1;
// A table with grain, a white plate, and on it a pile of rice and a piece of salmon.
const food = (x, y) => Math.hypot(x - 130, y - 125) < 34 || (x > 165 && x < 215 && y > 105 && y < 160);
const meal = raster((x, y) => {
  if (!onPlate(x, y)) return [118 + 9 * Math.sin(x / 5), 84, 52];
  if (food(x, y)) return x > 160 ? [236, 120, 74] : [188, 176, 150 + 10 * Math.sin(x + y)];
  return [229, 230, 226];
});
const rim = { x: plate.cx, y: plate.cy, rx: plate.a, ry: plate.b, angle: 0 };
const pointsOf = (hull) => Array.from({ length: hull.length / 2 }, (_, i) => [hull[2 * i], hull[2 * i + 1]]);

test("on a plate the outline wraps the food, not the plate", () => {
  const found = foodOutline(meal, { rim });
  assert.ok(found);
  assert.equal(found.hull.length, 2 * POINTS);
  const [x, y, w, h] = found.box;
  // The food spans x 96–215, y 91–160.
  assert.ok(Math.abs(x - 96) < 8 && Math.abs(x + w - 215) < 8, `x ${x}–${x + w}`);
  assert.ok(Math.abs(y - 91) < 8 && Math.abs(y + h - 160) < 8, `y ${y}–${y + h}`);
  // Every point of the envelope lies near the food and well inside the rim.
  for (const [px, py] of pointsOf(found.hull)) {
    assert.ok(onPlate(px, py), `${px},${py} off the plate`);
    assert.ok(px > 84 && px < 228 && py > 80 && py < 172, `${px},${py} far from the food`);
  }
  assert.ok(found.cover > 15 && found.cover < 40, `cover ${found.cover}`);
  assert.ok(found.pieces >= 1);
});

test("an empty plate or a patterned one gives no outline", () => {
  const empty = raster((x, y) => (onPlate(x, y) ? [229, 230, 226] : [118, 84, 52]));
  assert.equal(foodOutline(empty, { rim }), null);
  const printed = raster((x, y) => (onPlate(x, y) ? ((x >> 3) + (y >> 3)) % 2 ? [240, 240, 240] : [40, 60, 160] : [118, 84, 52]));
  assert.equal(foodOutline(printed, { rim }), null);
});

test("without a plate the detector's box is outlined against the table around it", () => {
  const apple = raster((x, y) => (Math.hypot(x - 170, y - 120) < 40 ? [196, 34, 40] : [96 + 6 * Math.sin(y / 4), 120, 140]));
  const found = foodOutline(apple, { box: [120, 70, 100, 100] });
  assert.ok(found);
  for (const [px, py] of pointsOf(found.hull)) {
    const d = Math.hypot(px - 170, py - 120);
    assert.ok(d > 30 && d < 50, `radius ${d.toFixed(1)}`);
  }
});

test("the meal guide sends the envelope with what it sees", () => {
  const found = fitRim(meal);
  assert.ok(found);
  const guide = mealGuide(meal, [], false);
  assert.ok(guide.shapes.hull && guide.shapes.rim);
  assert.equal(guide.info.name, "Plato");
  assert.ok(guide.info.cover > 10);
});

test("the live outline keeps eight smaller sides beside a large main course and drops crumbs", () => {
  const pieces = [[112,80],[139,80],[99,110],[129,110],[99,140],[129,140],[112,170],[139,170]];
  const frame = raster((x,y) => {
    const main = Math.hypot(x-194,y-130) < 38;
    const side = pieces.some(([u,v]) => Math.hypot(x-u,y-v) < 9);
    const crumb = Math.hypot(x-162,y-60) < 3;
    return main || side || crumb ? [202,125,72] : [228,230,226];
  });
  const result = foodOutline(frame, { rim });
  assert.equal(result.pieces, 9);
  assert.ok(result.box[0] < 95 && result.box[1] > 65);
});
