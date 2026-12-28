import assert from "node:assert/strict";
import { test } from "node:test";
import { ago, headline, matches, movement, newest, ranking, totals } from "../../atalaya/web/static/js/shelf-model.js";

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
