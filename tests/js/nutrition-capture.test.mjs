import test from "node:test";
import assert from "node:assert/strict";
import { writer, validMeal } from "../../atalaya/web/static/js/nutrition/autosave.js";
import { relief } from "../../atalaya/web/static/js/nutrition/definition.js";
import { scan, measure } from "../../atalaya/web/static/js/nutrition/geometry.js";
import { mainPerson, posture } from "../../atalaya/web/static/js/nutrition/live-analysis.js";
import { tracker } from "../../atalaya/web/static/js/nutrition/tracking.js";
import { evaluateZones } from "../../atalaya/web/static/js/nutrition/zones.js";

function torso(side) {
  const w = 400, h = 400;
  const pixels = new Float32Array(w * h);
  const points = Array.from({ length: 33 }, () => ({ visibility: 0 }));
  const joint = (i, x, y, visibility = 1) => { points[i] = { x: x / w, y: y / h, z: 0, visibility }; };
  const fill = (l, r, top, bottom, value = 1) => {
    for (let y = top; y < bottom; y++) pixels.fill(value, y * w + l, y * w + r);
  };
  joint(11, side ? 196 : 125, 80);
  joint(12, side ? 204 : 275, 80);
  joint(23, side ? 197 : 165, 280);
  joint(24, side ? 203 : 235, 280);
  fill(side ? 160 : 110, side ? 240 : 290, 50, 330);
  return { w, h, points, pixels, joint, fill };
}

test("front measures joint spacing independently of phone arm and never combines shoulders with depth", () => {
  const front = torso(false), side = scan(torso(true), 50, true);
  front.fill(270, 358, 64, 112);
  front.joint(14, 340, 95);
  front.joint(16, 265, 20);
  const result = measure(scan(front, 50), side);
  assert.equal(result.shoulderSpan, 37.5);
  assert.equal(result.shoulder, undefined);
  assert.equal(result.shoulderWidth, undefined);
  assert.equal(side.lines.shoulder, undefined);
  assert.equal(evaluateZones(result, { shoulderWidth: 47, shoulder: 110 })[0].change, null);
  front.joint(12, 275, 57);
  assert.equal(scan(front, 50).lines.shoulder, null);
  front.joint(12, 275, 80);
  front.points[12].z = 0.3;
  assert.equal(scan(front, 50).lines.shoulder, null);
});

test("profile ignores an unreliable far joint, preserves central arm cuts and rejects a rotated hip", () => {
  const side = torso(true);
  side.joint(12, 303, 35, 0.2);
  side.joint(13, 200, 202);
  side.joint(15, 200, 295);
  const cuts = scan(side, 50, true);
  assert.ok(cuts.lines.waist && cuts.lines.belly);
  assert.equal(posture(side, true).readyLabel, "Perfil completo");
  side.joint(24, 268, 280);
  assert.equal(!!posture(side, true).ready, false);
  assert.match(posture(side, true).hint, /cadera/);
});

test("a partial profile turns green on stable waist and abdomen, without inventing chest or volume", () => {
  const side = torso(true);
  side.fill(0, 400, 145, 170, 0);
  const result = measure(scan(torso(false), 50), scan(side, 50, true));
  assert.ok(result.waist && result.belly);
  assert.equal(result.chest, undefined);
  assert.equal(result.volume, undefined);
  const track = tracker(true);
  let state;
  for (let t = 100; t <= 900; t += 100) {
    side.joint(12, 204, 80, t % 200 ? 0.4 : 1);
    state = track.sample({ ...posture(side, true), w: 400, h: 400 }, t);
  }
  assert.ok(state.stable);
  assert.match(state.label, /Cintura/);
  side.fill(0, 400, 190, 210, 0);
  assert.match(posture(side, true).readyLabel, /parcial/);
  assert.ok(posture(side, true).ready);
  side.fill(0, 400, 225, 250, 0);
  assert.equal(posture(side, true).ready, false);
});

test("relief discounts uniform lighting gradients and rejects clipping and one-sided shadows", () => {
  const sample = (value) => {
    const data = new Uint8ClampedArray(48 * 64 * 4);
    for (let i = 0; i < 48 * 64; i++) data.fill(value(i % 48, Math.floor(i / 48)), i * 4, i * 4 + 3);
    return relief({ data, width: 48, height: 64 });
  };
  assert.equal(sample((x, y) => 75 + x + y), 0);
  assert.ok(sample((x, y) => 130 + 9 * Math.sin(y / 3)) > 2);
  assert.equal(sample(() => 250), null);
  assert.equal(sample((x) => x < 24 ? 65 : 190), null);
});

test("autosave drains rapid edits with one id and retries a lost reply using the same key", async () => {
  const sent = [];
  let release;
  const queue = writer(async (payload) => {
    sent.push(payload);
    if (sent.length === 1) throw Error("offline");
    if (sent.length === 2) await new Promise((resolve) => { release = resolve; });
    return { id: "created" };
  }, () => {});
  queue.enqueue({ name: "A" });
  assert.equal(await queue.flush(), false);
  const pending = queue.flush();
  queue.enqueue({ name: "B" });
  queue.enqueue({ name: "C" });
  release();
  assert.equal(await pending, true);
  await queue.flush();
  assert.deepEqual(sent.map((s) => s.row.name), ["A", "A", "C"]);
  assert.equal(new Set(sent.map((s) => s.key)).size, 1);
  assert.equal(sent.at(-1).row.id, "created");
  const row = { name: "Pan", parts: [{ name: "Pan", grams: 50 }] };
  assert.equal(validMeal(row, true), false);
  assert.equal(validMeal(row, false), true);
  row.parts[0].grams = null;
  assert.equal(validMeal(row, false), false);
});

test("a much smaller second figure does not block the scan, two similar people do", () => {
  const person = (top, bottom) => {
    const points = Array.from({ length: 33 }, () => ({ x: 0.5, y: 0.5 }));
    for (const i of [11, 12]) points[i] = { x: 0.5, y: top };
    for (const i of [23, 24]) points[i] = { x: 0.5, y: bottom };
    return points;
  };
  assert.equal(mainPerson([person(0.3, 0.6)]), 0);
  assert.equal(mainPerson([person(0.1, 0.2), person(0.3, 0.7)]), 1);
  assert.equal(mainPerson([person(0.3, 0.6), person(0.32, 0.58)]), -1);
  assert.equal(mainPerson([]), -1);
});

test("body guidance holds through dropouts, updates persistent hints and fades a lost pose", () => {
  const track = tracker(true);
  const shapes = { cutwaist: [20, 100, 100, 100], mirror0: [1, 2, 1, 300], mirror1: [200, 2, 200, 300] };
  const full = { w: 240, h: 400, shapes, ready: true, readyLabel: "Perfil completo" };
  const partial = { ...full, readyLabel: "Perfil parcial", shapes: { cutwaist: shapes.cutwaist } };
  const lost = { ...full, shapes: {}, ready: false, hint: "Encuadra el torso" };
  for (let t = 0; t <= 600; t += 100) track.sample(full, t);
  for (let t = 700; t <= 2000; t += 100) {
    const frame = t % 400 === 0 ? lost : t % 200 ? partial : full;
    assert.deepEqual(track.sample(frame, t), { stable: true, label: "Perfil completo", edges: 2 });
  }
  for (let t = 2100; t <= 2700; t += 100) track.sample(partial, t);
  assert.deepEqual(track.sample(partial, 2800), { stable: true, label: "Perfil parcial", edges: 0 });
  for (let t = 2900; t <= 3100; t += 100) assert.ok(track.sample(lost, t).stable);
  track.draw(3120, (_, v, opacity) => assert.equal(opacity, 1));
  assert.deepEqual(track.sample(lost, 3300), { stable: false, label: lost.hint, edges: 0 });
  assert.equal(track.draw(3350, (_, v, opacity) => assert.ok(opacity > 0 && opacity < 1)), 1);
  assert.equal(track.draw(3600, () => assert.fail()), 0);
});

test("a frontal pose cannot advertise a usable profile outside the sweep", () => {
  const front = torso(false);
  front.fill(110, 125, 50, 330, 0);
  front.fill(275, 290, 50, 330, 0);
  assert.equal(!!posture(front, true).ready, false);
  assert.ok(posture(front, true, true).ready);
});
