import test from "node:test";
import assert from "node:assert/strict";
import { balanceNote, balanceOf, percent } from "../../atalaya/web/static/js/nutrition/plate-composition.js";
import { placeLabels, previewOf, revealOf, shortName } from "../../atalaya/web/static/js/nutrition/plate-view.js";

const full = Buffer.alloc(8192, 255).toString("base64");

test("shares are shown as whole percents, with tiny ones kept visible", () => {
  assert.equal(percent(0.4208), "42 %");
  assert.equal(percent(0.004), "<1 %");
  assert.equal(percent(0), "0 %");
});

test("the balance groups foods like the reference plate and needs most of the food classified", () => {
  const regions = [
    { share: 0.4, group: "proteina" },
    { share: 0.35, group: "hidratos" },
    { share: 0.15, group: "verdura" },
    { share: 0.1, group: "fruta" },
  ];
  const balance = balanceOf(regions);
  assert.deepEqual(
    balance.map((b) => [b.key, Math.round(b.value * 100)]),
    [
      ["veg", 25],
      ["protein", 40],
      ["carbs", 35],
      ["other", 0],
    ],
  );
  assert.equal(balanceNote(balance), "Más proteína y menos verdura y fruta que el plato de referencia.");
  assert.equal(balanceOf([{ share: 0.8, group: null }, { share: 0.1, group: "verdura" }, { share: 0.1, group: "proteina" }]), null);
  assert.equal(balanceOf([{ share: 1, group: "verdura" }]), null);
  const even = balanceOf([
    { share: 0.5, group: "verdura" },
    { share: 0.25, group: "proteina" },
    { share: 0.25, group: "hidratos" },
  ]);
  assert.equal(balanceNote(even), "Cerca del reparto de referencia.");
});

test("labels keep their point when free and move apart, inside the photo, when they collide", () => {
  const sizes = [
    [120, 28],
    [120, 28],
    [80, 28],
  ];
  const at = placeLabels(
    [
      [200, 100],
      [210, 104],
      [10, 395],
    ],
    sizes,
    400,
    400,
  );
  assert.deepEqual([at[0].x, at[0].y, at[0].moved], [200, 100, false]);
  const apart = (a, b, i, j) =>
    Math.abs(a.x - b.x) >= (sizes[i][0] + sizes[j][0]) / 2 || Math.abs(a.y - b.y) >= (sizes[i][1] + sizes[j][1]) / 2;
  assert.ok(apart(at[0], at[1], 0, 1));
  assert.equal(at[1].moved, true);
  assert.ok(at[2].x - 40 >= 0 && at[2].y + 14 <= 400);
});

test("the largest share appears first and every region ends fully shown", () => {
  const regions = [{ share: 0.1 }, { share: 0.6 }, { share: 0.3 }];
  const early = revealOf(regions, 500);
  assert.ok(early.alphas[1] > early.alphas[2] && early.alphas[2] > early.alphas[0]);
  assert.deepEqual(revealOf(regions, 5000), { intro: 1, alphas: [1, 1, 1] });
});

test("photo labels use the dish's core name", () => {
  assert.equal(shortName("Arroz salteado con verduras y otros ingredientes"), "Arroz salteado");
  assert.equal(shortName("Queso fundido, posiblemente mozzarella"), "Queso fundido");
  assert.equal(shortName("Pechuga de pollo asada"), "Pechuga de pollo asada");
});

test("a preview carries groups, the found plate and its rim, and derives shares from older areas", () => {
  const plate = { kind: "plate", rim: { x: 50, y: 50, width: 80, ratio: 90, angle: 0 }, outline: [[0, 0]] };
  const preview = previewOf(
    {
      masks: [full, full],
      draft: { parts: [{ name: "Arroz" }, { name: "Pollo" }] },
      zones: [{ area: 0.3 }, { area: 0.1 }],
      groups: ["hidratos", "proteina"],
      plate,
    },
    null,
  );
  assert.deepEqual(
    preview.regions.map((r) => [r.group, Math.round(r.share * 100) / 100]),
    [
      ["hidratos", 0.75],
      ["proteina", 0.25],
    ],
  );
  assert.equal(preview.rim, plate.rim);
  assert.equal(preview.plate, plate);
  const camera = { x: 40, y: 50, width: 70, ratio: 88, angle: 3 };
  assert.equal(previewOf({ masks: [full], draft: { parts: [{ name: "A" }] }, rim: camera, plate }, null).rim, camera);
});
