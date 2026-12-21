import test from "node:test";
import assert from "node:assert/strict";
import { parseTorso } from "../../atalaya/web/static/js/nutrition/torso.js";
import { plateZoom, regionGeometry } from "../../atalaya/web/static/js/nutrition/plate-view.js";
import { findFrame, mirrorHints, plausibleFrame } from "../../atalaya/web/static/js/nutrition/mirror.js";
import { matchMesh, fitDepth, measureTurn, reference } from "../../atalaya/web/static/js/nutrition/turn.js";
import { ellipse } from "../../atalaya/web/static/js/nutrition/geometry.js";
import { detail, mealSweep, replaceView } from "../../atalaya/web/static/js/nutrition/sweep.js";
import { bits, refineMask } from "../../atalaya/web/static/js/nutrition/precision.js";

function pose(angle) {
  const w = 800,
    h = 800,
    rad = (angle * Math.PI) / 180,
    c = Math.cos(rad),
    s = Math.sin(rad);
  const rx = 4 * Math.hypot(36 * c, 24 * s),
    pixels = new Float32Array(w * h);
  const points = Array.from({ length: 33 }, () => ({ visibility: 0 }));
  for (let y = 100; y < 660; y++) pixels.fill(1, y * w + Math.round(400 - rx), y * w + Math.round(400 + rx));
  const world = [];
  for (const [i, x, y] of [
    [11, -19, 160],
    [12, 19, 160],
    [23, -14, 560],
    [24, 14, 560],
  ]) {
    points[i] = { x: (400 + 8 * x * c) / w, y: y / h, z: (8 * x * s) / w, visibility: 1 };
    world[i] = { x: (x * c) / 100, y: y / 800, z: (x * s) / 100 };
  }
  return { w, h, points, world, pixels };
}

test("turn recovers the oblique waist and retains the actual photo segments", () => {
  const frames = [0, 5, 28, 40, 52, 60, 65, 70].map((a, index) => ({ index, pose: pose(a) }));
  const r = measureTurn(frames, 50);
  assert.ok(Math.abs(r.dimensions.waist - ellipse(36, 24)) < 1);
  assert.ok(r.views >= 4 && r.repeated && r.dimensions.volume);
  assert.ok(r.scans[1].lines.waist.cm > 25);
  assert.ok(r.depths.every((v) => Math.abs(v - 24) < 0.7));
  assert.deepEqual(r.used, [0, 7]);
  // Recover the second front candidate even when all other frames but one failed.
  assert.deepEqual(measureTurn([frames[1], frames[7]], 50).used, [1, 7]);
  const partial = measureTurn(frames.slice(0, 4), 50);
  assert.equal(partial.dimensions.waist, undefined);
  assert.ok(partial.dimensions.waistWidth);
});

test("do not treat twists or duplicate views as depth", () => {
  const side = pose(75),
    front = pose(0);
  for (const i of [23, 24]) {
    side.points[i] = front.points[i];
    side.world[i] = front.world[i];
  }
  for (const second of [side, front]) {
    const fit = measureTurn(
      [
        { index: 0, pose: front },
        { index: 1, pose: second },
      ],
      50,
    );
    assert.equal(fit.scans.length, 1);
    assert.equal(fit.dimensions.volume, undefined);
  }
  assert.equal(fitDepth(36, [{ angle: 0.4, cm: 24 }]), null);
  const samples = [24, 24.5, 35].map((cm) => ({ angle: Math.PI / 2, cm }));
  assert.ok(Math.abs(fitDepth(36, samples).cm - 24.25) < 0.1);
  assert.equal(reference([front, side], null, 66), 50);
  assert.equal(reference([front, side], 55, 66), 55);
});

test("SAM mask bit order and agreement gate", () => {
  const raw = Buffer.alloc(8192);
  raw.fill(255, 0, 4096);
  const encoded = raw.toString("base64");
  assert.equal(bits(encoded)(0.8, 0.1), 1);
  assert.equal(bits(encoded)(0.1, 0.8), 0);
  const input = { w: 2, h: 2, pixels: [0.7, 0.7, 0.3, 0.3] };
  assert.ok(refineMask(input, encoded));
  assert.ok(input.pixels[0] > 0.8);
  assert.equal(refineMask(input, Buffer.alloc(8192, 255).toString("base64")), false);
});

test("meal sweep picks distinct most overhead and lateral views", () => {
  const pictures = [44, 61, 97, 52, 88].map((ry, i) => ({ rim: { rx: 100, ry }, src: "data:," + i }));
  const [top, side] = mealSweep(pictures, (p) => p);
  assert.equal(top, pictures[2]);
  assert.equal(side, pictures[0]);
  assert.deepEqual(top.extra, ["1", "3", "4"]);
});

test("MHR70 shoulder and hip projection must match the measured person", () => {
  const p = pose(60);
  const xy = [11, 12, 23, 24].map((i) => [p.points[i].x, p.points[i].y]);
  const yaw = [1.01, 1.05];
  assert.deepEqual(matchMesh(p, { xy, yaw }), yaw);
  assert.equal(matchMesh(p, { xy, yaw: [Infinity, 0] }), null);
  xy[2][0] += 0.3;
  assert.equal(matchMesh(p, { xy, yaw }), null);
  assert.equal(matchMesh(p, null), null);
});

test("paused turn does not promote a single oblique view to a corroborated depth", () => {
  const turn = (angles) =>
    measureTurn(
      angles.map((a, index) => ({ index, pose: pose(a) })),
      50,
    );
  assert.equal(turn([0, 60, 60, 61]).dimensions.waist, undefined);
  const r = turn([0, 75, 75, 75]);
  assert.equal(r.views, 2);
  assert.ok(r.single.includes("waist"));
  assert.equal(r.repeated, false);
});

test("ingredient label is inside a concave mask", () => {
  const raw = Buffer.alloc(8192);
  assert.equal(regionGeometry(raw.toString("base64")), null);
  for (let y = 20; y < 230; y++) raw.fill(255, 32 * y + 3, 32 * y + (y < 188 ? 8 : 28));
  const region = regionGeometry(raw.toString("base64"));
  assert.equal(region.at(0.5, 0.5), 0);
  assert.equal(region.at(...region.center), 1);
});

test("reject truncated, out of frame or invalid triangle data", () => {
  const pack = (...values) => Buffer.from(new Int16Array(values).buffer).toString("base64");
  const mesh = { xyz: pack(-120, 0, 20, 20, 300, 30, 30, 200, 30), tri: pack(0, 1, 2) };
  assert.equal(parseTorso(mesh).xyz[0], -120);
  const split = {
    xyz: pack(-120, 350, 0, 20, 410, 0, 120, 350, 30, 380, 300, 0, 450, 460, 0, 510, 300, 30),
    tri: pack(0, 1, 2, 3, 4, 5),
  };
  assert.deepEqual([...parseTorso(split).contours[0]], [0]);
  assert.equal(parseTorso({ ...mesh, tri: pack(0, 1, 3) }), null);
  assert.equal(parseTorso({ ...mesh, xyz: pack(0, -100, 1, 2, 4, 0, 1, 3, 7) }), null);
  assert.equal(parseTorso({ ...mesh, tri: "bad" }), null);
});

test("burst sharpness favours an edge over a flat frame", () => {
  const data = Buffer.alloc(4 * 12 * 12, 140),
    image = { data, width: 12, height: 12 };
  assert.equal(detail(image), 0);
  data.fill(50, 0, 12 * 6 * 4);
  assert.ok(detail(image) > 0);
});

test("partial mirror is a hint only and known aspect ratio gates rectification", () => {
  const w = 112,
    h = 168,
    gray = new Float32Array(w * h).fill(100);
  for (let y = 10; y < 156; y++) gray.fill(135, y * w + Math.round(10 + 0.06 * y), y * w + 103);
  const corners = findFrame(gray, w, h);
  assert.ok(plausibleFrame(corners, 60, 100));
  assert.ok(!plausibleFrame(corners, 100, 60));
  assert.ok(!plausibleFrame(corners.slice(1), 60, 100));
  gray.fill(135, 0, w * 20);
  assert.equal(findFrame(gray, w, h), null);
  const data = Uint8Array.from({ length: gray.length * 4 }, (_, i) => gray[i >> 2]);
  const hints = mirrorHints({ width: w, height: h }, [], {
    getContext: () => ({ drawImage() {}, getImageData: () => ({ data }) }),
  });
  assert.ok(hints.mirror0 && hints.mirror1 && !hints.mirror2);
  const pixels = new Float32Array(w * h);
  for (let y = 60; y < 130; y++) pixels.fill(1, y * w + 8, y * w + 65);
  const filtered = mirrorHints(
    { width: w, height: h },
    [],
    { getContext: () => ({ drawImage() {}, getImageData: () => ({ data }) }) },
    { w, h, pixels },
  );
  assert.ok(!filtered.mirror0 && filtered.mirror1);
});

test("a retake keeps the other view and drops outdated intermediate shots", () => {
  const photos = [{ src: "overhead", extra: ["mid"] }, { src: "side" }];
  assert.deepEqual(replaceView(photos, 0, { src: "top2" }), [{ src: "top2" }, { src: "side" }]);
  assert.deepEqual(replaceView(photos, 1, { src: "side2" }), [{ src: "overhead" }, { src: "side2" }]);
  assert.deepEqual(photos[0].extra, ["mid"]);
});

test("home calibration is not reused at another house", async () => {
  const { profile, samePlace, handDiameter } = await import("../../atalaya/web/static/js/nutrition/places.js");
  const cfg = { plate: 25, mirror1W: 55, alegia: { plate: 29, mirror2W: 45 } };
  assert.equal(profile(cfg, "home").plate, 25);
  assert.equal(profile(cfg, "alegia").plate, 29);
  assert.equal(profile(cfg, "alegia").mirror1W, undefined);
  assert.deepEqual(profile(cfg, "away"), {});
  assert.equal(samePlace({ scene: 1 }, "home"), true);
  assert.equal(samePlace({ scene: 1 }, "alegia"), false);
  const rim = { w: 300, h: 200, rx: 90, ry: 81, angle: 0, support: 90 };
  assert.equal(
    handDiameter(
      rim,
      [
        { x: 0, y: 0.5 },
        { x: 0.4, y: 0.5 },
      ],
      18,
    ),
    27,
  );
  assert.equal(
    handDiameter(
      rim,
      [
        { x: 0.05, y: 0.2 },
        { x: 0.05, y: 0.74 },
      ],
      18,
    ),
    27,
  );
  assert.equal(
    handDiameter(
      { ...rim, ry: 40 },
      [
        { x: 0, y: 0 },
        { x: 0.4, y: 0 },
      ],
      18,
    ),
    null,
  );
  assert.equal(
    handDiameter(
      rim,
      [
        { x: 0, y: 0 },
        { x: 0.02, y: 0.02 },
      ],
      18,
    ),
    null,
  );
});
test("progress accepts model phases and individual views only", async () => {
  const { stageLabel } = await import("../../atalaya/web/static/js/nutrition/precision.js");
  assert.match(stageLabel("mesh-3-8"), /SAM 3D Body · Vista 3 de 8/);
  assert.match(stageLabel("giant"), /DA3 Giant/);
  assert.equal(stageLabel("done"), null);
  assert.equal(stageLabel("constructor"), null);
});

test("plate zoom anchors the pinch and clamps panning to the image", () => {
  const start = { scale: 1, x: 0, y: 0 };
  const zoom = plateZoom(start, 2, [-0.25, 0.125]);
  assert.deepEqual(zoom, { scale: 2, x: 0.25, y: -0.125 });
  assert.deepEqual(plateZoom(zoom, 2, [0, 0], [1, -1]), { scale: 2, x: 0.5, y: -0.5 });
  assert.deepEqual(plateZoom(zoom, 0.5), start);
  assert.equal(plateZoom(start, 10).scale, 4);
});

test("keep the second front if the rest of the sweep failed, never promote a lone side", () => {
  const first = { index: 0, pose: pose(70) };
  const second = { index: 1, pose: pose(0) };
  const fit = measureTurn([first, second], 50, 8);
  assert.equal(fit.used[0], 1);
  assert.ok(fit.dimensions.waistWidth);
  assert.throws(() => measureTurn([second], 50, 2), /frente/);
  assert.throws(() => measureTurn([{ index: 1, pose: pose(32) }], 50, 8), /frente/);
  assert.deepEqual(measureTurn([second], 50, 8).used, [1]);
});

test("opposite profiles at equal angles are independent, same-side duplicates are not", () => {
  const frames = [0, 48, -56, 80, -80].map((a, index) => ({ index, pose: pose(a) }));
  const r = measureTurn(frames, 50, 5, true);
  assert.deepEqual(r.used, [0, 3, 4]);
  assert.equal(r.views, 5);
  assert.ok(r.repeated && r.dimensions.waist && r.dimensions.volume);
  frames[4].pose = pose(80);
  assert.deepEqual(measureTurn(frames, 50, 5, true).used, [0, 3]);
});

test("one mirror edge is a roll reference only, conflicting edges are ignored", async () => {
  const { mirrorTilt } = await import("../../atalaya/web/static/js/nutrition/mirror.js");
  assert.equal(mirrorTilt({}), null);
  const edge = { mirror0: [10, 0, 30, 200] };
  assert.ok(Math.abs(mirrorTilt(edge) + Math.atan(0.1)) < 1e-6);
  assert.equal(mirrorTilt({ ...edge, mirror2: [0, 0, 200, 30] }), null);
});
