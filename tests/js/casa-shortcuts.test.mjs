import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = readFileSync(new URL("../../atalaya/web/static/js/casa-shortcuts.js", import.meta.url), "utf8");
const { casaShortcuts, recentCasaPage } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const pinned = ["tv", "tools/robot", "tools"];
const pages = ["", "tv", "tools", "tools/spotify", "tools/robot", "tools/podcasts"].map(id => ({ id }));
const ids = (options, last) => casaShortcuts(options, last).map(page => page.id);

test("Casa offers three stable destinations and only one additional action", () => {
  assert.deepEqual(ids(pages, null), [...pinned, ""]);
  assert.deepEqual(ids(pages, "tools/spotify"), [...pinned, "tools/spotify"]);
  assert.deepEqual(ids(pages, "tools/robot"), [...pinned, ""]);
  assert.deepEqual(ids(pages, "tools/gastos"), [...pinned, ""]); // no longer authorised
  assert.deepEqual(ids(pages.filter(p => p.id !== "tv"), ""), ["tools/robot", "tools", ""]);
});

test("context takes precedence, with the most recent destination breaking ties", () => {
  const running = [...pages, { id: "appliance:washer", priority: 2 }, { id: "appliance:oven", priority: 2 }];
  assert.deepEqual(ids(running, "appliance:oven"), [...pinned, "appliance:oven"]);
  assert.deepEqual(ids(running, "tools/spotify"), [...pinned, "appliance:washer"]);
  const playing = running.map(p => p.id === "tools/podcasts" ? { ...p, priority: 3 } : p);
  assert.deepEqual(ids(playing, "appliance:oven"), [...pinned, "tools/podcasts"]);
  assert.deepEqual(ids([...playing, { id: "appliance:dryer", priority: 4 }]), [...pinned, "appliance:dryer"]);
});

test("the three pinned shortcuts never overwrite the fallback", () => {
  for (const hash of ["#/casa/tv", "#/casa/tools", "#/casa/tools/robot", "#/compra"]) assert.equal(recentCasaPage(hash), null);
  assert.equal(recentCasaPage("#/casa"), "");
  assert.equal(recentCasaPage("#/casa/tools/interfono"), "tools/interfono");
});

test("private expense sheets stay in Tools even if previously pinned as the last shortcut", () => {
  const withReports = [...pages, { id: "tools/gastos" }];
  assert.deepEqual(ids(withReports, "tools/gastos"), [...pinned, ""]);
  assert.equal(recentCasaPage("#/compra/trabajo"), null);
  assert.equal(recentCasaPage("#/casa/tools/gastos"), null);
});

test("Nutrition stays pinned for eligible profiles regardless of activity or last visit", () => {
  const available = [...pages, { id: "tools/nutrition" }, { id: "appliance:oven", priority: 4 }];
  assert.deepEqual(ids(available, "tools/spotify"), [...pinned, "tools/nutrition"]);
  assert.deepEqual(ids(available.filter(p => p.id !== "tv"), null),
    ["tools/robot", "tools", "tools/nutrition", "appliance:oven"]);
  assert.equal(recentCasaPage("#/casa/tools/nutrition"), null);
  assert.deepEqual(ids(pages, "tools/nutrition"), [...pinned, ""]);
});
