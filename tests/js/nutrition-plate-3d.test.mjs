import test from "node:test";
import assert from "node:assert/strict";
import { previewOf } from "../../atalaya/web/static/js/nutrition/plate-view.js";
import { buildPlate, plateFrame, projection } from "../../atalaya/web/static/js/nutrition/plate-3d.js";

const rim = { x: 54, y: 48, width: 64, ratio: 85, angle: -31 };
const aspect = 4 / 3;
const pieces = [-0.25, -0.11].flatMap((x) => [-0.21, -0.07, 0.07, 0.21].map((y) => [x, y]));
const close = (x, y, tol = 1e-8) => assert.ok(Math.abs(x - y) < tol, x + " vs " + y);

// Rasterize model inputs directly in the tilted photograph's coordinates.
function mask(fn) {
  const raw = Buffer.alloc(8192);
  const a = (rim.angle * Math.PI) / 180,
    c = Math.cos(a),
    s = Math.sin(a);
  for (let i = 0; i < 65536; i++) {
    const x = (((i % 256) + 0.5) / 256 - 0.54) / 0.64;
    const y = ((Math.floor(i / 256) + 0.5) / 256 - 0.48) / 0.64 / aspect;
    const u = x * c + y * s,
      v = (y * c - x * s) / 0.85;
    if (fn(u * c - v * s, u * s + v * c)) raw[i >> 3] |= 128 >> (i % 8);
  }
  return raw.toString("base64");
}

function sample() {
  const masks = [
    mask((x, y) => pieces.some(([u, v]) => Math.hypot(x - u, y - v) < 0.05)),
    mask((x, y) => Math.hypot(x - 0.22, y) < 0.17),
  ];
  return previewOf(
    {
      masks,
      aspect,
      rim,
      draft: { parts: [{ name: "Patata" }, { name: "Salmón" }] },
      zones: [
        { pieces: 8, area: 0.08, volume: 50 },
        { area: 0.1156, volume: 70, disputed: true },
      ],
      relief: Buffer.alloc(144 * 144, 30).toString("base64"),
    },
    null,
    26,
  );
}

test("eight disconnected pieces share one footprint, preserving empty gaps, the other food and the rim", () => {
  const preview = sample();
  const plate = buildPlate(preview);
  assert.equal(preview.regions[0].pieces, 8);
  assert.equal(plate.mismatch, false);
  close(plate.areas[0], 0.08, 0.0015);
  close(plate.areas[1], 0.1156, 0.0015);
  const top = projection(plate, 0, 0);
  for (const [x, y] of pieces) {
    const point = plate.frame.toPhoto(x, y);
    assert.ok(preview.regions[0].at(...point));
    const [u, v] = top.project(...point);
    close(u, 0.5 + (x * 640) / 736);
    close(v, 0.5 + (y * 640) / 736);
  }
  assert.equal(preview.regions[0].at(...plate.frame.toPhoto(-0.18, 0)), 0);
  assert.deepEqual(plate.measured, [true, false]);
  const incline = projection(plate, 90, 60);
  const [u, v] = incline.project(...plate.frame.toPhoto(-0.25, 0.07));
  close(u, 0.5 + (0.07 * 640) / 736);
  close(v, 0.5 + ((0.25 * 0.5 - 0.06 * Math.sin(Math.PI / 3)) * 640) / 736);
});

test("inconsistent coverage is flagged, missing rim or invalid depth never implies measured heights", () => {
  const preview = sample();
  preview.regions[0].area = 0.3;
  assert.equal(buildPlate(preview).mismatch, true);
  preview.grid = "!".repeat(27648);
  assert.deepEqual(buildPlate(preview).measured, [false, false]);
  const noRim = buildPlate({ ...sample(), rim: null });
  assert.equal(noRim.frame.calibrated, false);
  assert.deepEqual(noRim.measured, [false, false]);
  const frame = plateFrame(preview.regions, aspect, null);
  const [x, y] = frame.toPlate(0.5, 0.5);
  const [u, v] = frame.toPlate(0.56, 0.56);
  close((u - x) / (v - y), aspect);
});
