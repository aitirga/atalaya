import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const load = (name) => {
  const code = readFileSync(new URL("../../atalaya/web/static/js/" + name + ".js", import.meta.url), "utf8");
  return import(`data:text/javascript;base64,${Buffer.from(code).toString("base64")}`);
};

test("a saved answer cannot pass CSS, attributes or actions to a card", async () => {
  const { cardAttributes } = await load("card-design");
  const design = { palette: "lagoon", layout: "gallery", motif: "dots" };
  assert.deepEqual(cardAttributes(design, false), {});
  assert.deepEqual(cardAttributes({ ...design, motif: "url(bad)" }, true), {});
  assert.deepEqual(cardAttributes({ ...design, onclick: "bad" }, true),
    { "data-palette": "lagoon", "data-layout": "gallery", "data-motif": "dots" });
});

test("cost estimates count cached input only once and exclude voice and unknown prices", async () => {
  const { costEstimate } = await load("ai-cost");
  const row = { calls: 1, input: 1000000, cached: 500000, output: 100000, web: 3 };
  const costs = costEstimate([{ ...row, who: "esports · gpt-6.1-terra" },
    { ...row, who: "voice · gpt-realtime-2.1" }, { ...row, who: "chat · unknown" }]);
  assert.equal(costs.excluded, 2);
  assert.equal(costs.calls, 1);
  assert.equal(costs.tokens, 1.025);
  assert.equal(costs.web, 0.03);
});
