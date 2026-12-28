import assert from "node:assert/strict";
import { test } from "node:test";
import { dearer, fooled, victim } from "../../atalaya/web/static/js/views/inocente.js";

test("the prank is of one day and stops once tapped", () => {
  const kept = new Map();
  globalThis.localStorage = { getItem: (key) => kept.get(key) ?? null, setItem: (key, value) => kept.set(key, value) };
  const day = (...of) => new Date(...of);
  assert.deepEqual([day(2026, 11, 28, 9), day(2026, 11, 29), day(2027, 11, 28)].map((now) => fooled(now)), [false, true, true]);
  kept.set("atalaya-inocente-2026", "1");
  assert.equal(fooled(day(2026, 11, 28, 9)), true);
  delete globalThis.localStorage;
});

test("it is about his own Pokémon Negro, while he has it", () => {
  const game = (title, more = {}) => ({ title, status: "ok", sold: null, ...more });
  assert.equal(victim([game("Pokémon Edición Oro"), game("Pokémon Edición Negra")]).title, "Pokémon Edición Negra");
  assert.equal(victim([game("Black"), game("Pokémon Edición Negra", { sold: { price: 60 } })]), undefined);
});

test("only the page is fooled: the shelf keeps its price", () => {
  const games = [{ title: "Pokémon Edición Negra", worth: 67 }, { title: "Ico", worth: 60 }];
  assert.deepEqual(dearer(games, games[0]).map((game) => game.worth), [4600, 60]);
  assert.equal(games[0].worth, 67);
});
