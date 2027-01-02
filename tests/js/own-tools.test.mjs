import test from "node:test";
import assert from "node:assert/strict";
import { ownAndShared, safeUrl, shortUrl, viewsOf } from "../../atalaya/web/static/js/own-tools.js";

test("one's own come apart from what the others share", () => {
  const items = [{ id: "a", person: "me" }, { id: "b", person: "you", shared: true }, { id: "c", person: "you" }, { id: "d", person: "me", shared: true }];
  const { mine, shared } = ownAndShared(items, "me");
  assert.deepEqual([mine.map((x) => x.id), shared.map((x) => x.id)], [["a", "d"], ["b"]]);
});

test("the views are this person's, the pinned first and a few", () => {
  const made = [1, 2, 3, 4, 5].map((at) => ({ id: `p${at}`, person: "me", at, pinned: at === 1 })).concat({ id: "x", person: null, at: 9 });
  assert.deepEqual(viewsOf(made, "me").map((x) => x.id), ["p1", "p5", "p4", "p3"]);
  assert.deepEqual(viewsOf(made, null), []);
});

test("only pages of the web are opened", () => {
  assert.equal(safeUrl("https://example.org/a"), "https://example.org/a");
  for (const bad of ["javascript:alert(1)", "data:text/html,x", "https://a:b@example.org", "nada", null]) assert.equal(safeUrl(bad), null);
  assert.equal(shortUrl("https://www.example.org/a/?k=1"), "example.org/a");
});
