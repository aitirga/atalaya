import test from "node:test";
import assert from "node:assert/strict";
import { amount, bump, chosen, descriptive, portionOf, slotOf, units } from "../../atalaya/web/static/js/nutrition/portions.js";

const kind = (name, extra = {}) => portionOf({ name, grams: 100, ...extra }).kind;

test("each food gets the control people count it with", () => {
  assert.equal(kind("Huevo cocido"), "count");
  assert.equal(kind("Aceite de oliva"), "spoon");
  assert.equal(kind("Zumo de limón"), "spoon");
  assert.equal(kind("Leche entera"), "drink");
  assert.equal(kind("Zumo de naranja"), "drink");
  assert.equal(kind("Naranja"), "count");
  assert.equal(kind("Aguacate"), "count");
  assert.equal(kind("Chocolate negro"), "count");
  assert.equal(kind("Arroz blanco cocido", { grams: 150 }), "plate");
  assert.equal(kind("Arroz blanco crudo"), "weight");
  assert.equal(kind("Yakisoba de pollo"), "plate");
  assert.equal(kind("Pechuga de pollo asada"), "piece");
  assert.equal(kind("Almendras"), "handful");
  assert.equal(kind("Nuts, almonds, salted"), "handful");
  assert.equal(kind("Fresas"), "bowl");
  assert.equal(kind("Copos de avena"), "bowl");
  assert.equal(kind("Pineapple, raw"), "count");
  assert.equal(kind("Coca-Cola Zero"), "drink");
  assert.equal(kind("Remolacha"), "weight");
  // A barcode product with a serving on its label is counted in servings.
  const bar = portionOf({ name: "Barrita de cereales", serving: 25 });
  assert.deepEqual([bar.kind, bar.unit.grams, bar.unit.one], ["count", 25, "ración"]);
  assert.equal(portionOf({ name: "Yogur de fresa", serving: 120 }).unit.grams, 120);
  assert.equal(portionOf({ name: "Galletas María", serving: 30 }).unit.one, "ración");
  assert.deepEqual(portionOf({ name: "Cerveza" }).glasses.map((g) => g.key), ["cana", "lata", "botella"]);
});

test("units, steps and labels", () => {
  const egg = portionOf({ name: "Huevo" }).unit;
  assert.equal(units(100, egg), 2);
  assert.equal(amount(2, egg), "2 huevos");
  assert.equal(amount(1, egg), "1 huevo");
  assert.equal(bump(100, egg, 1), 150);
  assert.equal(bump(50, egg, -1), 50, "never below one");
  const avocado = portionOf({ name: "Aguacate" }).unit;
  assert.equal(amount(units(70, avocado), avocado), "½ aguacate");
  assert.equal(bump(70, avocado, 1), 140, "halves for big things");
  assert.equal(chosen(150, [{ grams: 100 }, { grams: 150 }]), 1);
  assert.equal(chosen(170, [{ grams: 100 }, { grams: 150 }]), -1);
});

test("descriptions go to the AI and name the meal", () => {
  assert.ok(descriptive("una cena con 50 piezas de sushi y un poco de yakisoba"));
  assert.ok(descriptive("2 tostadas con aceite"));
  assert.ok(!descriptive("arroz"));
  assert.ok(!descriptive("pechuga de pollo"));
  assert.ok(!descriptive("8410076472960"));
  assert.equal(slotOf("una cena con 50 piezas de sushi"), "Cena");
  assert.equal(slotOf("Desayuno: café y tostada"), "Desayuno");
  assert.equal(slotOf("de merienda un yogur"), "Merienda");
  assert.equal(slotOf("arroz con pollo"), null);
});
