import test from "node:test";
import assert from "node:assert/strict";
import { clock, inTheWay, macGame, macOf, macVideo, moonlights, playTarget, videoMac, whyNotMac } from "../../atalaya/web/static/js/mac-play.js";

const mac = { id: "m1", name: "MacBook Pro", online: true };
const house = (more = {}) => ({ mac: { macs: [mac], session: null, starting: null, ...more } });
const pc = (state = {}) => ({ id: "p1", online: true, games: [{ appid: 620, name: "Portal 2" }], state });

test("each device keeps where it plays, a Mac plays on itself, and one that is off never", () => {
  assert.equal(playTarget(house(), null), "tv");
  assert.equal(playTarget(house(), null, true), "mac");
  assert.equal(playTarget(house(), "tv", true), "tv");
  assert.equal(playTarget(house(), "mac"), "mac");
  const off = house({ macs: [{ ...mac, online: false }] });
  assert.equal(whyNotMac(off), "offline");
  assert.equal(playTarget(off, "mac"), "tv");
  assert.equal(whyNotMac(house({ macs: [] })), "none");
  assert.equal(whyNotMac(null), "none");
  assert.equal(playTarget(null, "mac", true), "tv");
  assert.equal(macOf(house({ macs: [{ id: "old", online: false }, mac] })).id, "m1");
});

test("the card follows the game: getting ready, played, waiting, and gone", () => {
  assert.equal(macGame(house(), pc()), null);
  assert.equal(macGame(null, pc()), null);
  const kept = { id: "s", pc: "p1", mac: "m1", appid: 1, picture: "home" };
  const starting = macGame(house({ starting: { pc: "p1", appid: 1, name: "Hades", step: "waking" } }), { id: "p1", online: false });
  assert.deepEqual([starting.phase, starting.step, starting.name], ["starting", "waking", "Hades"]);
  assert.equal(macGame(house({ starting: { pc: "other", appid: 1, name: "Hades", step: "waking" } }), pc()), null);
  const session = { id: "s", appid: 1, name: "Hades", phase: "playing", left: null };
  const playing = macGame(house({ session: kept }), pc({ mac: { session } }));
  assert.deepEqual([playing.phase, playing.size, playing.mac], ["playing", "1440p 120 fps", "MacBook Pro"]);
  const away = macGame(house({ session: kept }), pc({ mac: { session: { ...session, phase: "away", left: 103 } } }));
  assert.deepEqual([away.phase, away.left], ["away", 103]);
  assert.equal(macGame(house({ session: kept }), pc({ mac: { session: null } })), null);
});

test("a Mac says its Moonlights, and which opens first only when there are two", () => {
  const enhanced = { version: "2026.1214.1", building: null, problem: null };
  const both = moonlights({ moonlight: { version: "6.2.0", enhanced }, client: "moonlight" });
  assert.deepEqual([both.names, both.client], [["Enhanced 2026.1214.1", "Moonlight 6.2.0"], "moonlight"]);
  assert.equal(moonlights({ moonlight: { version: "6.2.0", enhanced } }).client, "enhanced");
  const one = moonlights({ moonlight: { version: "6.2.0", enhanced: { version: null, problem: "v3" } }, client: "enhanced" });
  assert.deepEqual([one.names, one.client, one.problem], [["Moonlight 6.2.0"], null, null]);
  assert.equal(moonlights({ moonlight: { enhanced: { ...enhanced, problem: "v3" } } }).problem, "v3");
  assert.deepEqual(moonlights(null).names, []);
  const instead = macGame(house({ session: { id: "s", pc: "p1", mac: "m1", instead: "moonlight" } }), pc({ mac: { session: { id: "s", phase: "playing" } } }));
  assert.equal(instead.instead, "moonlight");
});

test("another game is said before it is closed, and the time left reads as a clock", () => {
  assert.equal(inTheWay(pc({ steam: { game: 620 } }), 1).name, "Portal 2");
  assert.equal(inTheWay(pc({ steam: { game: 1 } }), 1), null);
  assert.equal(inTheWay(pc({ steam: { game: 620 }, mac: { session: { appid: 620 } } }), 1), null);
  assert.equal(inTheWay({ ...pc({ steam: { game: 620 } }), online: false }, 1), null);
  assert.deepEqual([clock(103), clock(60), clock(5), clock(-3)], ["1:43", "1:00", "0:05", "0:00"]);
});

test("the card says how the frames are made, and why there are none", () => {
  const card = (more) => macGame(house(), pc({ mac: { session: { id: "s", appid: 1, name: "Undertale", phase: "playing", ...more } } }));
  assert.deepEqual([card({}).frames, card({}).lost], ["native", null]);
  assert.deepEqual([card({ frames: "smooth", lsfg: "active" }).frames, card({ frames: "smooth", lsfg: "active" }).lost], ["smooth", null]);
  assert.equal(card({ frames: "retro", lsfg: "failed" }).lost, "failed");
  assert.equal(card({ frames: "native", lsfg: "failed" }).lost, null);
});

test("a video goes to a Mac that is there and has Chrome, and what it shows is read from it", () => {
  const ready = { ...mac, chrome: "143.0" };
  assert.equal(videoMac(house({ macs: [ready] })).why, null);
  assert.equal(videoMac(house()).why, "chrome");
  assert.equal(videoMac(house({ macs: [{ ...ready, online: false }] })).why, "offline");
  assert.deepEqual(videoMac(null), { mac: null, why: "none" });
  const video = { url: "https://youtu.be/x" };
  assert.equal(macVideo(house({ macs: [{ ...ready, state: { video } }] })).page, video);
  assert.equal(macVideo(house({ macs: [{ ...ready, online: false, state: { video } }] })), null);
  assert.equal(macVideo(house({ macs: [ready] })), null);
});

test("a game whose Moonlight has not connected yet can be opened again, not one still getting ready", () => {
  const session = { id: "s", appid: 1, name: "Hades", phase: "starting", left: null };
  assert.equal(macGame(house(), pc({ mac: { session } })).opened, true);
  assert.equal(macGame(house(), pc({ mac: { session: { ...session, phase: "playing" } } })).opened, false);
  assert.ok(!macGame(house({ starting: { pc: "p1", appid: 1, name: "Hades", step: "opening" } }), pc()).opened);
});
