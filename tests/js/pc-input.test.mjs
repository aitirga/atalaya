import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = readFileSync(new URL("../../atalaya/web/static/js/pc-input.js", import.meta.url), "utf8");
const { showsPc, pcInputNotice } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);

test("the HDMI port survives a rename, while another port or a TV off never counts", () => {
  const pc = { input: "PC", input_app: "com.webos.app.hdmi1" };
  assert.ok(showsPc(pc, { s: "on", a: { source: "HDMI 1", app_id: pc.input_app } }));
  assert.ok(showsPc(pc, { s: "on", a: { source: "PC" } }));
  assert.equal(showsPc(pc, { s: "on", a: { source: "PC", app_id: "com.webos.app.hdmi2" } }), false);
  assert.equal(showsPc(pc, { s: "off", a: { app_id: pc.input_app } }), false);
});

test("input failures take priority over a successful wake or launch", () => {
  assert.equal(pcInputNotice({ woke: true, late: true, tv_on: false }), "pc.tv_off");
  assert.equal(pcInputNotice({ woke: true, tv_on: true, shown: false, input: "PC" }), "pc.input_failed");
  assert.equal(pcInputNotice({ ok: true, opened: {}, error: "timeout" }), "pc.input_failed");
  assert.equal(pcInputNotice({ tv_on: true, shown: false, input: null }), "pc.no_input");
  assert.equal(pcInputNotice({ wake_failed: true, shown: true }), "pc.wake_failed");
  assert.equal(pcInputNotice({ superseded: true, woke: true }), null);
  assert.equal(pcInputNotice({ shown: true, tv_on: true, input: "PC" }), null);
});
