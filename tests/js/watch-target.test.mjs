import test from "node:test";
import assert from "node:assert/strict";
import { watchPresence, watchTarget, deviceLink, labelOn } from "../../atalaya/web/static/js/watch-target.js";

test("the active viewer chooses the default, not the household or an old preference", () => {
  const snapshot = {
    viewer: { person: "a" },
    presence: { people: { a: { where: "zone" }, b: { where: "home" } } },
    states: { a: { s: "home" }, b: { s: "not_home" } },
  };
  assert.equal(watchTarget(watchPresence(snapshot), null, "tv"), "here");
  snapshot.presence.people.a.where = "unknown";
  assert.equal(watchPresence(snapshot), "unknown"); // HA can still say home via a VPN tracker
  snapshot.presence.people.a.where = "away";
  assert.equal(watchTarget(watchPresence(snapshot), "tv"), "tv");
  snapshot.viewer.person = "b";
  assert.equal(watchTarget(watchPresence(snapshot), null, "here"), "tv");
  assert.equal(watchTarget(watchPresence(snapshot), "here"), "here");
  snapshot.presence.people = {};
  assert.equal(watchPresence(snapshot), "away");
  snapshot.states.b.s = "Trabajo";
  assert.equal(watchPresence(snapshot), "away");
  snapshot.states.b.s = "unavailable";
  assert.equal(watchPresence(snapshot), "unknown");
  assert.equal(watchTarget("unknown", null, "here"), "here");
  snapshot.viewer.person = null;
  assert.equal(watchPresence(snapshot), "unknown");
});

test("mobile playback uses known platforms and HTTPS episode links", () => {
  const link = "https://tv.apple.com/es/episode/show/umc.cmc.abc";
  assert.equal(deviceLink("appletv", link), link);
  assert.equal(deviceLink("netflix"), "https://www.netflix.com/");
  assert.equal(deviceLink("unknown", "https://www.disneyplus.com.example/play/123"), null);
  assert.equal(deviceLink(null, "javascript:alert(1)"), null);
  assert.equal(deviceLink("constructor"), null);
});

test("the Mac is only where it plays when it was chosen and is there", () => {
  assert.equal(watchTarget("home", "mac", null, true), "mac");
  assert.equal(watchTarget("home", "mac", null, false), "tv");
  assert.equal(watchTarget("away", "mac", null, false), "here");
  assert.equal(watchTarget("home", null, null, true), "tv");
  assert.deepEqual(["mac", "tv", false].map((screen) => labelOn("esports.watch", screen)), ["esports.watch_mac", "esports.watch_tv", "esports.watch"]);
});
