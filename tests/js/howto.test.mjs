import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

const read = (path) => readFileSync(new URL(`../../atalaya/web/static/js/${path}`, import.meta.url), "utf8");

test("every topic has its title and all its steps in both languages, and no step too many", () => {
  const topics = [...read("views/howto.js").match(/TOPICS = \{([^}]*)\}/)[1].matchAll(/(\w+): (\d+)/g)];
  const expected = ["how.title", ...topics.flatMap(([, name, steps]) => [`how.${name}`, ...Array.from({ length: Number(steps) }, (_, i) => `how.${name}.${i + 1}`)])];
  const [, es, en] = read("strings-howto.js").split("addStrings(").filter((part, i) => i === 0 || part.startsWith('"'));
  for (const language of [es, en]) assert.deepEqual([...language.matchAll(/^ {2}"([^"]+)":/gm)].map((one) => one[1]), expected);
});
