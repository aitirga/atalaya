import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = readFileSync(new URL("../../atalaya/web/static/js/content-results.js", import.meta.url), "utf8");
const { mayspoil, mediaResults, scheduleIdeas, withRecent } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

test("the last search comes first, once, and only a few are kept", () => {
  assert.deepEqual(withRecent(["Ibai", "LEC"], " lec "), ["lec", "Ibai"]);
  assert.deepEqual(withRecent(["a", "b", "c", "d", "e"], "f"), ["f", "a", "b", "c", "d"]);
  assert.deepEqual(withRecent({ not: "a list" }, "LEC"), ["LEC"]);
  assert.deepEqual(withRecent(["LEC", 3, null], ""), ["LEC"]);
});

test("ideas are the tournaments of these days and the next match of somebody followed", () => {
  const now = 1_000_000_000_000;
  const match = (a, b, hours, followed = true) => ({ a, b, followed, start: now / 1000 + hours * 3600, until: now / 1000 + (hours + 2) * 3600 });
  const briefs = {
    lol: { events: [{ name: "LEC", status: "soon", days: 24, tier: "major" }], matches: [match("T1", "Gen.G", 5), match("KC", "BDS", 1, false), match("G2", "FNC", -9)] },
    chess: { events: [{ name: "Speed Chess", status: "live", days: 40, tier: "major" }, { name: "Mundial de rápidas", status: "soon", days: 4, tier: "top" }] },
  };
  assert.deepEqual(scheduleIdeas(briefs, now), ["Mundial de rápidas", "Speed Chess", "T1 vs Gen.G"]);
  assert.deepEqual(scheduleIdeas(undefined, now), []);
});

test("any esports title is covered, and any the AI says gives a result away", () => {
  assert.equal(mayspoil({}, true), true);
  assert.equal(mayspoil({ game: "lol" }), true);
  assert.equal(mayspoil({ spoiler: true }), true);
  assert.equal(mayspoil({ spoiler: false }), false);
});

test("results keep the order they came in, live ones first, once each", () => {
  const item = (url, live = false) => ({ url, live });
  assert.deepEqual(mediaResults([item("b"), item("a")], [item("c", true), item("b")]).map((one) => one.url), ["c", "b", "a"]);
});
