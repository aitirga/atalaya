// The shopping list's queue of changes made without a connection (outbox.js). Run with `node --test tests/js`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { beforeEach, test } from "node:test";

const kept = new Map();
globalThis.localStorage = {
  getItem: (key) => (kept.has(key) ? kept.get(key) : null),
  setItem: (key, value) => kept.set(key, String(value)),
};

// Loaded from its text, so Node needs no package.json to know it is a module.
const source = readFileSync(new URL("../../atalaya/web/static/js/outbox.js", import.meta.url), "utf8");
const load = (mark = "") => import(`data:text/javascript;base64,${Buffer.from(`${source}\n// ${mark}`).toString("base64")}`);
const outbox = await load();
const { alreadyDone, bodies, localId, push, queued, replay, setBase, settle, view } = outbox;

const milk = { id: "a1", name: "Leche", category: "dairy", emoji: "🥛", done: false, done_at: null };
const bread = { id: "b2", name: "Pan", category: "bakery", emoji: "🥖", done: false, done_at: null };
const server = (items, applied = {}) => ({ items, suggestions: [{ key: "huevos", name: "Huevos" }], categories: [], applied });
const names = (list) => list.items.map((item) => item.name);

beforeEach(() => {
  kept.clear();
  outbox.reset();
});

test("a tick made offline shows at once and carries when it was made", () => {
  setBase(server([milk, bread]));
  const op = push({ op: "done", id: "a1", done: true }, 1000);
  const shown = view();
  assert.equal(shown.items[0].done, true);
  assert.equal(shown.items[0].done_at, 1000);
  assert.equal(shown.items[1].done, false);
  assert.deepEqual(bodies(op), [{ op: "done", id: "a1", done: true, op_id: op.id, at: 1000 }]);
});

test("the server's list never loses what is still to be sent", () => {
  setBase(server([milk, bread]));
  push({ op: "remove", id: "b2" });
  push({ op: "update", id: "a1", quantity: "2 L" });
  // Somebody at home adds eggs meanwhile: the push brings them, and the changes here stay on top.
  const shown = setBase(server([milk, bread, { id: "c3", name: "Huevos", done: false }]));
  assert.deepEqual(names(shown), ["Leche", "Huevos"]);
  assert.equal(shown.items[0].quantity, "2 L");
});

test("typed text is a line on the list until the server reads it", () => {
  setBase(server([milk]));
  const op = push({ op: "add", text: "pan y huevos" });
  const shown = view();
  assert.deepEqual(names(shown), ["Leche", "pan y huevos"]);
  assert.equal(shown.items[1].local, true);
  assert.equal(shown.items[1].id, localId(op.id));
});

test("a suggestion taken offline leaves the suggestions", () => {
  setBase(server([milk]));
  push({ op: "add_item", item: { name: "Huevos", category: "dairy", emoji: "🥚" }, source: "suggestion" });
  const shown = view();
  assert.deepEqual(names(shown), ["Leche", "Huevos"]);
  assert.deepEqual(shown.suggestions, []);
});

test("what was added and ticked offline is ticked on every item the server made of it", () => {
  setBase(server([milk]));
  const add = push({ op: "add", text: "pan y huevos" });
  const tick = push({ op: "done", id: localId(add.id), done: true }, 2000);
  assert.equal(view().items[1].done, true, "the line shows ticked while both wait");
  assert.deepEqual(bodies(tick), [], "nothing to tick on the server before the line is sent");
  // The line is sent: the server made two items of it.
  settle(add.id, ["x1", "x2"]);
  assert.deepEqual(
    bodies(tick).map((body) => [body.id, body.op_id]),
    [
      ["x1", `${tick.id}:0`],
      ["x2", `${tick.id}:1`],
    ],
  );
  const shown = setBase(server([milk, { id: "x1", name: "Pan", done: false }, { id: "x2", name: "Huevos", done: false }], { [add.id]: ["x1", "x2"] }));
  assert.deepEqual(shown.items.map((item) => item.done), [false, true, true]);
});

test("a change whose answer was lost is not shown twice nor sent again", () => {
  setBase(server([milk]));
  const add = push({ op: "add", text: "pan" });
  // The request reached the server, its answer did not; the next push says it was done.
  const shown = setBase(server([milk, { id: "x1", name: "Pan", done: false }], { [add.id]: ["x1"] }));
  assert.deepEqual(names(shown), ["Leche", "Pan"]);
  assert.equal(alreadyDone(add.id), true);
  // A tick queued on that line finds the item the server made of it.
  const tick = push({ op: "done", id: localId(add.id), done: true });
  assert.deepEqual(bodies(tick).map((body) => body.id), ["x1"]);
});

test("the queue and the last list survive closing the page", async () => {
  setBase(server([milk, bread]));
  push({ op: "done", id: "b2", done: true }, 3000);
  const again = await load("opened again");
  assert.equal(again.hasBase(), true);
  assert.equal(again.queued().length, 1);
  assert.deepEqual(again.view().items.map((item) => item.done), [false, true]);
});

test("a sent change leaves the queue", () => {
  setBase(server([milk]));
  const op = push({ op: "done", id: "a1", done: true });
  settle(op.id);
  assert.equal(queued().length, 0);
  assert.equal(view().items[0].done, false, "the server's list is the truth again");
});

test("emptying the cart and snoozing work offline too", () => {
  setBase(server([{ ...milk, done: true }, bread]));
  push({ op: "clear_done" });
  push({ op: "snooze", key: "huevos" });
  const shown = view();
  assert.deepEqual(names(shown), ["Pan"]);
  assert.deepEqual(shown.suggestions, []);
});

test("without storage it still works while the page is open", () => {
  const list = replay(null, [{ id: "o1", at: 1, body: { op: "add", text: "pan" } }]);
  assert.deepEqual(names(list), ["pan"]);
});
