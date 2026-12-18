import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { setTimeout as sleep } from "node:timers/promises";

const source = readFileSync(new URL("../../atalaya/web/static/js/tv-input.js", import.meta.url), "utf8");
const { remoteText, holdArrow } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

test("Enter sends the most recent text before Select, even with an older write outstanding", async () => {
  const calls = [];
  let release;
  const first = new Promise((resolve) => { release = resolve; });
  const field = remoteText(async (value) => {
    calls.push(value);
    if (value === "F") await first;
  }, () => calls.push("select"), () => {});
  const work = field.change("F", true);
  field.change("Fri");
  field.change("Frieren");
  field.submit("Frieren");
  assert.deepEqual(calls, ["F"]);
  release();
  await work;
  assert.deepEqual(calls, ["F", "Frieren", "select"]);
  field.stop();
});

test("A failed write never selects the old result, retrying Enter resends the text", async () => {
  const calls = [];
  const field = remoteText(async (value) => {
    calls.push(value);
    if (calls.length === 1) throw Error("keyboard not ready");
  }, () => calls.push("select"), (failed) => calls.push(failed));
  field.change("abc");
  await field.submit("abc");
  assert.deepEqual(calls, ["abc", true]);
  await field.submit("abc");
  assert.deepEqual(calls, ["abc", true, "abc", false, "select"]);
  field.stop();
});

test("Clearing text supersedes an edit, closing the remote cancels a pending Select", async () => {
  const calls = [];
  const field = remoteText(async (value) => calls.push(value), () => calls.push("select"), () => {});
  field.change("abc");
  await field.change("", true);
  field.change("xyz");
  const done = field.submit("xyz");
  field.stop();
  await done;
  assert.deepEqual(calls, ["", "xyz"]);
});

test("A held arrow never builds a queue while the previous press is on its way", async () => {
  let sent = 0, release;
  const pending = new Promise((resolve) => { release = resolve; });
  const stop = holdArrow(() => { sent++; return pending; }, 1, 2);
  assert.equal(sent, 1);
  await sleep(20);
  stop();
  release();
  await sleep(10);
  assert.equal(sent, 1);
});
