import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

const source = readFileSync(new URL("../../atalaya/web/static/js/tv-volume.js", import.meta.url), "utf8");
const { volumeTargets } = await import(`data:text/javascript;base64,${Buffer.from(source).toString("base64")}`);
const roles = { media: "tv", streamer: "box" };
const names = (now) => volumeTargets(now, roles).map((out) => out.name);

test("only link the visible player, including Windows and videos at zero", () => {
  const pc = { online: true, state: { audio: { windows: 0 }, page: { video: { volume: 0 } } } };
  assert.deepEqual(names({ pc, onPc: true }), ["TV", "Windows", "Chrome"]);
  pc.state.page.player = "mpv";
  assert.deepEqual(names({ pc, onPc: true }), ["TV", "Windows", "mpv"]);
  assert.deepEqual(names({ pc, onBox: true, box: { supported_features: 450487 } }), ["TV", "Apple TV"]);
  assert.deepEqual(names({ pc, onBox: true, box: { supported_features: 1024 } }), ["TV"]);
  assert.deepEqual(names({ pc }), ["TV"]);
  assert.deepEqual(names(null), ["TV"]);
});
