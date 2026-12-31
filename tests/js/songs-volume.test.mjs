import assert from "node:assert/strict";
import test from "node:test";
import { MAX_VOLUME, monitor, validVolume } from "../../atalaya/web/static/js/songs-volume.js";

test("monitor preserves quiet signals, bounds peaks and ramps the user's volume", () => {
  const ramp = [];
  const graph = [];
  const gain = { setTargetAtTime: (...args) => ramp.push(args) };
  const shaper = { connect: (to) => graph.push(to) };
  const context = {
    currentTime: 42, destination: {},
    createGain: () => ({ gain, connect: (to) => graph.push(to) }),
    createWaveShaper: () => shaper,
  };
  const output = monitor(context, 1);
  assert.deepEqual(graph, [shaper, context.destination]);
  const half = (shaper.curve.length - 1) / 2;
  const sample = (input) => shaper.curve[Math.round(half + half * gain.value * input)];
  assert.equal(sample(0), 0);
  assert.ok(Math.abs(sample(0.1) - 0.1) < 0.001);
  output.volume(MAX_VOLUME);
  output.volume(0);
  assert.deepEqual(ramp, [[1, 42, 0.015], [0, 42, 0.015]]);
  gain.value = ramp[0][0];
  assert.ok(Math.abs(sample(0.1) - 0.6) < 0.001);
  assert.ok(sample(1) < 1 && sample(1) > 0.97);
  assert.equal(sample(-1), -sample(1));
  assert.ok(shaper.curve.every((y, i, a) => !i || y >= a[i - 1]));
  gain.value = ramp[1][0];
  assert.equal(sample(1), 0);
});

test("only finite levels from muted to 600% are valid listening preferences", () => {
  for (const level of [0, 0.05, 0.99, 1, 1.25, 6]) assert.ok(validVolume(level));
  for (const level of [-1, 6.1, null, "4", Infinity, NaN]) assert.ok(!validVolume(level));
});
