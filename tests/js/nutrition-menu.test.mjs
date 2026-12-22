import test from "node:test";
import assert from "node:assert/strict";
import { habits, menu, proteinGoal } from "../../atalaya/web/static/js/nutrition/menu.js";
import { daysOf, model, shift } from "../../atalaya/web/static/js/nutrition/model.js";

const today = "2026-03-30";
const food = (name, grams, kcal, protein) => ({ name, grams, kcal, protein, carbs: 10, fat: 5, source: "Test" });
const dish = (name, kcal, protein, slots) => ({ name, slots, parts: [food(name, 100, kcal / 1, protein)] });
const cfg = { kind: "config", id: "config", base: 2000, height: 178, adult: true, adaptive: true };
const ideas = [
  dish("Tostadas", 400, 20, ["Desayuno"]),
  dish("Lentejas", 650, 35, ["Comida"]),
  dish("Fruta", 200, 5, ["Merienda"]),
  dish("Bacalao", 550, 45, ["Cena"]),
  dish("Sopa", 520, 8, ["Cena"]),
];
const meal = (day, slot, name, kcal, protein = 20) => ({ kind: "meal", id: day + slot, day, slot, name, parts: [food(name, 100, kcal, protein)] });
const weights = [0, 1].map((i) => ({ kind: "measure", id: "w" + i, day: shift(today, -i), weight: 78 }));

function plan(rows, hour, extra = {}) {
  const entries = [cfg, ...weights, ...rows];
  const days = daysOf(entries, true);
  const stats = { ...model(days, today, { ...cfg, adaptive: false }, true), ...extra.stats };
  return menu({ entries, ideas, days, stats, cfg, today, hour, swaps: extra.swaps });
}

test("a morning without records gets the whole day, close to the goal", () => {
  const p = plan([], 8);
  assert.deepEqual(p.meals.map((m) => m.slot), ["Desayuno", "Comida", "Merienda", "Cena"]);
  assert.ok(Math.abs(p.day.kcal - 2000) < 100, String(p.day.kcal));
  assert.equal(p.meals[3].name, "Bacalao"); // The protein decides between two dinners of the same kcal.
  assert.equal(p.goal, 100);
});

test("what is eaten leaves less for the rest, and a workout more", () => {
  const rows = [meal(today, "Desayuno", "Bollo", 500), meal(today, "Comida", "Menú", 800)];
  const p = plan(rows, 17);
  assert.deepEqual(p.meals.map((m) => m.slot), ["Merienda", "Cena"]);
  assert.equal(p.left, 700);
  assert.ok(p.kcal <= 760);
  const active = plan([...rows, { kind: "workout", id: "r", day: today, name: "Carrera", minutes: 30, kcal: 300 }], 17);
  assert.equal(active.left, 1000);
  assert.ok(active.kcal > p.kcal);
});

test("a meal whose hour has gone keeps its share instead of growing the dinner", () => {
  const p = plan([meal(today, "Desayuno", "Bollo", 400)], 21);
  assert.deepEqual(p.meals.map((m) => m.slot), ["Cena"]);
  assert.deepEqual(p.missing.map((m) => m.slot), ["Comida", "Merienda"]);
  assert.ok(p.kcal < 800);
});

test("over the goal nobody is told to skip dinner", () => {
  const p = plan([meal(today, "Comida", "Banquete", 1000, 30), meal(today, "Desayuno", "Churros", 900)], 20);
  assert.equal(p.meals[0].slot, "Cena");
  assert.ok(p.meals[0].kcal >= 300);
  assert.ok(p.free < -100);
});

test("one's own dishes go first, but not the one from yesterday", () => {
  const past = Array.from({ length: 12 }, (_, i) => shift(today, -i - 1)).flatMap((day, i) => [
    { kind: "closed", id: "c" + day, day },
    meal(day, "Comida", "Cocido", 800),
    meal(day, "Cena", i % 2 ? "Merluza" : "Revuelto", 700, 35),
  ]);
  const p = plan(past, 12);
  // Nobody has breakfast or a snack here, so none is proposed.
  assert.deepEqual(p.meals.map((m) => m.slot), ["Comida", "Cena"]);
  assert.equal(p.meals[1].name, "Merluza");
  const usual = habits(daysOf(past, true), today);
  assert.deepEqual(usual.map((m) => m.share), [0, 1, 0, 1]);
  assert.equal(usual[1].usual, 800);
});

test("another proposal changes that meal only, and comes round again", () => {
  const first = plan([], 17);
  const other = plan([], 17, { swaps: { Cena: 1 } });
  assert.notEqual(other.meals[1].name, first.meals[1].name);
  assert.equal(other.meals[0].name, first.meals[0].name);
  assert.equal(plan([], 17, { swaps: { Cena: 2 } }).meals[1].name, first.meals[1].name);
});

test("nothing to propose without a goal, with the day closed or after dinner", () => {
  assert.equal(plan([], 12, { stats: { goal: undefined, startingGoal: undefined } }), null);
  assert.equal(plan([{ kind: "closed", id: "c", day: today }], 12), null);
  assert.equal(plan([meal(today, "Cena", "Sopa", 500)], 21), null);
});

test("the protein follows training, and the kilos stop at a BMI of 25", () => {
  const stats = { fit: { estimate: 110 }, week: { minutes: 0 }, desiredPace: 0 };
  assert.equal(proteinGoal(stats, cfg), 105);
  assert.equal(proteinGoal({ ...stats, week: { minutes: 120 } }, cfg), 125);
  assert.equal(proteinGoal(stats, { ...cfg, adult: false }), null);
});
