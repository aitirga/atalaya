import test from "node:test";
import assert from "node:assert/strict";
import { bestView } from "../../atalaya/web/static/js/nutrition/best-view.js";

const full = { cutchest: [1], cutwaist: [2], cutbelly: [3], cuthip: [4] };
const partial = { cutwaist: [2], cutbelly: [3] };
const sample = (time, shapes = full) => ({ time, ready: true, alignment: 1, shapes });

test("auto keeps the exact pose and sharpest well-covered frame out of the scratch buffer", () => {
  const view = bestView();
  const best = {}, pose = sample(200);
  assert.equal(view.consider({}, sample(0), true, 4), undefined);
  assert.equal(view.consider(best, pose, true, 8), undefined);
  assert.notEqual(view.buffer, best);
  view.consider(view.buffer, sample(500, partial), true, 100);
  assert.notEqual(view.buffer, best);
  assert.equal(view.consider(view.buffer, { ...sample(800), ready: false }, true, 100), undefined);
  const chosen = view.consider(view.buffer, sample(900), true, 1);
  assert.equal(chosen.frame, best);
  assert.equal(chosen.data, pose);
  assert.equal(view.consider({}, sample(1200), true, 9), undefined);
});

test("auto waits through motion, forgets an old pose and allows persistent partial views", () => {
  const view = bestView();
  for (const t of [0, 250, 500]) view.consider({}, sample(t), true, 20);
  assert.equal(view.consider({}, sample(800), false, 40), undefined);
  for (const t of [1500, 1900, 2300, 2700, 3100]) {
    assert.equal(view.consider({}, sample(t, partial), true, 2), undefined);
  }
  assert.equal(view.consider({}, sample(3500, partial), true, 5).data.time, 3500);
});

test("the other profile ignores the same direction and retains distinct oblique samples", () => {
  const view = bestView(-1);
  const offer = (t, yaw, detail = 5) => view.consider(t, { ...sample(t), side: true, yaw }, true, detail);
  for (const t of [0, 300, 600, 900, 1200]) assert.equal(offer(t, 1.4), undefined);
  offer(1300, -0.75);
  offer(1500, -0.8, 3);
  offer(1600, -0.98);
  for (const t of [1800, 2100, 2400]) assert.equal(offer(t, -1.32), undefined);
  const winner = offer(2700, -1.4, 8);
  assert.deepEqual(winner.extra, [1300, 1600]);
  assert.equal(winner.sign, -1);
  assert.equal(winner.frame, 2700);
});
