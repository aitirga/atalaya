import test from "node:test";
import assert from "node:assert/strict";
import { evaluateZones, zonesSummary, zoneValue } from "../../atalaya/web/static/js/nutrition/zones.js";

const before = { day: "2026-12-01", shoulderWidth: 46, chestWidth: 33, armWidth: 10.2, bellyWidth: 30.5, waistWidth: 29 };
const now = { day: "2026-12-18", shoulderWidth: 47, chestWidth: 33.2, armWidth: 10.9, bellyWidth: 29.4, waistWidth: 28.8, belly: 88 };

test("shoulders, chest, biceps and abdomen are each read against the last comparable session", () => {
  const zones = Object.fromEntries(evaluateZones(now, before, [before]).map((z) => [z.key, z]));
  assert.equal(zones.shoulder.status, "Mejora");
  assert.equal(zones.shoulder.change, 1);
  assert.equal(zones.shoulder.proportion, "1,63 × la cintura");
  assert.equal(zones.chest.status, "Estable"); // +0,2 cm: posture and breathing move that much
  assert.equal(zones.arm.status, "Mejora");
  assert.equal(zones.arm.proportion, "23 % del ancho de hombros");
  // The abdomen has its contour now but only a width before: the width is what compares.
  assert.equal(zoneValue(now, "belly").field, "belly");
  assert.equal(zones.belly.cm, 88);
  assert.equal(zones.belly.change, null);
  assert.equal(zones.belly.status, "Referencia");
  assert.deepEqual(zones.shoulder.trend, [46, 47]);
});

test("the abdomen improves when it narrows, and missing zones say so", () => {
  const row = { bellyWidth: 29.4, waistWidth: 28.8, chestWidth: 32 };
  const zones = evaluateZones(row, { bellyWidth: 30.5, chestWidth: 33 });
  const [shoulder, chest, arm, belly] = zones;
  assert.equal(shoulder.status, "No visible");
  assert.equal(arm.cm, null);
  assert.equal(belly.status, "Mejora");
  assert.equal(belly.proportion, "+0,6 cm sobre la cintura");
  assert.equal(chest.status, "Retrocede");
  assert.equal(zonesSummary(zones), "Mejora el abdomen · retrocede el pecho.");
  assert.equal(zonesSummary(evaluateZones(row)), "Primera referencia de las zonas visibles.");
  const all = evaluateZones(now, before);
  assert.equal(zonesSummary(all), "Mejoran los hombros y los bíceps · se mantiene el pecho.");
});
