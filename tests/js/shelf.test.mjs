import assert from "node:assert/strict";
import { test } from "node:test";
import { ago, drawn, headline, lately, matches, movement, newest, ranking, together, totals, worths } from "../../atalaya/web/static/js/shelf-model.js";

const game = (worth, change, more = {}) => ({ title: "Ico", platform: "PlayStation 2", edition: "", status: "ok", next: 9, keep: false, sold: null,
  worth, change, score: worth || 0, history: [{ basis: "sold", n: 5, value: worth }], ...more });

test("the total leaves out what was sold, and the movement what has nothing to compare with", () => {
  const found = totals([game(60, 0.2), game(40, null), game(null, null), game(99, 0, { sold: { price: 90 } }), game(null, null, { status: "review" })]);
  assert.deepEqual([found.own, found.priced, found.sum, Math.round(found.moved)], [3, 2, 100, 10]);
  assert.equal(headline(found.moved, (n) => Math.round(n) + " €"), "+10 € en los últimos meses");
  assert.match(headline(totals([game(40, null)]).moved), /desde ahora/);
});

test("a row says how its price moves", () => {
  const says = (...of) => movement(game(...of)).text;
  assert.deepEqual([says(50, 0.18), says(50, -0.1), says(50, 0.01), says(50, null)], ["Sube 18 %", "Baja 10 %", "Estable", "Seguido desde ahora"]);
  assert.equal(says(50, 0, { keep: true }), "No lo vendes");
  assert.equal(says(null, null, { next: 0 }), "Buscando precio…");
  assert.equal(says(null, null), "Sin precio todavía");
  assert.equal(says(50, 0, { history: [{ basis: "sold", n: 1 }] }), "Pocos precios");
});

test("the best to sell go first, and a search forgives accents", () => {
  assert.deepEqual(ranking([game(10, 0), game(null, 0), game(30, 0)]).map((one) => one.worth), [30, 10]);
  assert.ok(matches(game(1, 0, { title: "Pokémon Edición Oro" }), "pokemon playstation"));
  assert.ok(!matches(game(1, 0), "zelda"));
});

test("only readings of the same kind make a line", () => {
  assert.equal(newest([{ basis: "asking" }, { basis: "sold" }, { basis: "sold" }]).length, 2);
  assert.deepEqual([ago(100, 200), ago(0, 90000), ago(0, 260000)], ["hoy", "ayer", "hace 3 días"]);
});

const DAY = 86400;
const at = (day, value) => ({ at: day * DAY, value, basis: "sold", n: 5 });

test("one odd reading does not move a game's line", () => {
  assert.deepEqual(worths([at(1, 50), at(2, 90), at(3, 52)]).map((point) => point.value), [50, 50, 52]);
  assert.deepEqual(worths([]), []);
  assert.deepEqual(lately([at(1, 50), at(2, 90), at(100, 52)], 101 * DAY).map((point) => point.value), [52]);
});

test("a game that arrives later does not look like a rise", () => {
  const old = game(60, 0, { history: [at(0, 40), at(50, 60), at(60, 60)] }), late = game(100, 0, { history: [at(80, 100)] });
  const line = together([old, late, game(30, 0, { sold: { price: 30 }, history: [at(0, 30)] })], 0, 100 * DAY, 10);
  assert.deepEqual([line.length, line[0].value, line.at(-1).value], [11, 140, 160]);
  assert.equal(together([old], 90 * DAY, 100 * DAY, 10)[0].at, 90 * DAY);
  assert.deepEqual([together([], 0, DAY), together([late], 0, 80.5 * DAY)], [[], []]);
});

test("a quiet price is drawn nearly flat", () => {
  const places = drawn([at(0, 100), at(1, 101)], 100, 34);
  assert.ok(places[0][1] - places[1][1] < 4 && places[1][0] === 100);
  assert.ok(drawn([at(0, 0), at(1, 0)], 100, 34).flat().every(Number.isFinite));
});
