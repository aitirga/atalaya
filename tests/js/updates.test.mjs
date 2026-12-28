import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";
import { runInNewContext } from "node:vm";

const source = readFileSync(new URL("../../atalaya/web/static/js/updates.js", import.meta.url), "utf8");

function page(workers) {
  const events = {};
  const navigator = { onLine: true, serviceWorker: workers };
  const state = { checks: 0, reloads: 0, editing: false, latest: "original" };
  const addEventListener = (name, fn) => { events[name] = fn; };
  const document = { hidden: false, addEventListener, querySelector: () => ({content: "original"}) };
  if (workers) workers.addEventListener = addEventListener;
  const context = {
    addEventListener, document, navigator, AbortSignal,
    location: { reload: () => { state.reloads++; } },
    fetch: async (path, options) => {
      state.checks++;
      assert.equal(path, "./");
      assert.equal(options.method, "HEAD");
      assert.equal(options.cache, "no-store");
      return {ok: true, headers: new Map([["X-App-Build", state.latest]])};
    },
    setTimeout: fn => { state.timer = fn; return 1; },
    clearTimeout: () => { state.timer = null; },
  };
  const watch = runInNewContext(source.replace("export function", "function") + "\nwatchUpdates", context);
  watch(() => state.editing);
  return {state, events, document, navigator};
}

const tick = () => new Promise(resolve => setImmediate(resolve));

test("an HTTP panel checks on open, resume and reconnect and waits while editing a view", async () => {
  const {state, events, document, navigator} = page();
  await tick();
  assert.equal(state.checks, 1);
  assert.equal(state.reloads, 0);
  document.hidden = true;
  await events.visibilitychange();
  assert.equal(state.checks, 1);
  document.hidden = false;
  await events.visibilitychange();
  events.pageshow({persisted: true});
  await tick();
  assert.equal(state.checks, 3);
  state.latest = "v2";
  state.editing = true;
  await events.online();
  assert.equal(state.checks, 4);
  assert.equal(state.reloads, 0);
  state.timer();
  assert.equal(state.reloads, 0);
  navigator.onLine = false;
  state.editing = false;
  state.timer();
  assert.equal(state.reloads, 0);
  navigator.onLine = true;
  await events.online();
  await events.visibilitychange();
  assert.equal(state.reloads, 1);
});

test("installing the first worker keeps the page, a new controller waits for the sheet to close", async () => {
  let checks = 0;
  const workers = {
    controller: null,
    register: async () => ({update: async () => { checks++; }}),
  };
  const {state, events} = page(workers);
  await tick();
  assert.equal(checks, 1);
  workers.controller = {id: 1};
  events.controllerchange();
  assert.equal(state.reloads, 0);
  state.editing = true;
  workers.controller = {id: 2};
  events.controllerchange();
  state.timer();
  assert.equal(state.reloads, 0);
  state.editing = false;
  state.timer();
  events.controllerchange();
  assert.equal(state.reloads, 1);
  assert.equal(state.checks, 0);
});

test("a worker that cannot update keeps the staged offline release", async () => {
  const workers = {
    controller: {id: 1},
    register: async () => ({update: async () => {throw Error("no connection");}}),
  };
  const {state, events} = page(workers);
  await tick();
  state.latest = "v2";
  await events.online();
  assert.equal(state.checks, 0);
  assert.equal(state.reloads, 0);
});
