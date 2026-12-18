import test from "node:test";
import assert from "node:assert/strict";
import { watchPresence, watchTarget, deviceLink } from "../../atalaya/web/static/js/watch-target.js";

test("the active viewer chooses the default, not the household or an old preference", () => {
  const snapshot = {
    viewer: { person: "a" },
    presence: { people: { a: { where: "zone" }, b: { where: "home" } } },
    states: { a: { s: "home" }, b: { s: "not_home" } },
  };
  assert.equal(watchTarget(watchPresence(snapshot), null, "tv"), "here");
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
