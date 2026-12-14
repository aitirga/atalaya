// The games followed as the tabs of «Esports» and the list they are chosen from (esports-games.js).
// Run with `node --test tests/js`.

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { test } from "node:test";

// Loaded from its text, so Node needs no package.json to know it is a module.
const source = readFileSync(new URL("../../atalaya/web/static/js/esports-games.js", import.meta.url), "utf8");
const { arranged, fold, glanceOf, monogram, moved, platforms, toggled, wantsFilter } = await import(
  `data:text/javascript;base64,${Buffer.from(source).toString("base64")}`
);

const lol = { key: "lol", name: "League of Legends", youtube: ["@lolesports"], twitch: ["lec"], on_twitch: true };
const chess = { key: "chess", name: "Ajedrez", youtube: ["@chess"], twitch: ["chess"], on_twitch: true };
const sc2 = { key: "sc2", name: "StarCraft II", youtube: [], twitch: ["esl_sc2"], on_twitch: true, schedule: true };
const verses = { key: "custom-1", name: "Bertsolaritza", youtube: ["@bertsoa"], twitch: [], on_twitch: false, custom: true };
const all = [lol, chess, sc2, verses];

test("a game comes in at the last tab and goes out of its own", () => {
  assert.deepEqual(toggled(["lol", "chess"], "sc2", true, 12), { keys: ["lol", "chess", "sc2"] });
  assert.deepEqual(toggled(["lol", "chess", "sc2"], "chess", false, 12), { keys: ["lol", "sc2"] });
  assert.deepEqual(toggled(["lol"], "lol", true, 12), { keys: ["lol"] }); // already in: nothing changes
});

test("the house's limits say no before anything is sent", () => {
  assert.deepEqual(toggled(["lol", "chess"], "sc2", true, 2), { error: "too_many" });
  assert.deepEqual(toggled(["lol"], "lol", false, 12), { error: "last_game" });
  assert.deepEqual(toggled(["lol"], "chess", false, 12), { keys: ["lol"] }); // not followed: nothing to drop
});

test("a tab moves one place at a time and never out of the row", () => {
  assert.deepEqual(moved(["lol", "chess", "sc2"], "sc2", -1), ["lol", "sc2", "chess"]);
  assert.deepEqual(moved(["lol", "chess", "sc2"], "lol", 1), ["chess", "lol", "sc2"]);
  const keys = ["lol", "chess"];
  assert.equal(moved(keys, "lol", -1), keys); // already first: the same list, so nothing is saved
  assert.equal(moved(keys, "chess", 1), keys);
  assert.equal(moved(keys, "tetris", 1), keys);
});

test("the list has the followed in the tabs' order, then the rest by name, and filters both", () => {
  const { followed, rest } = arranged(all, ["sc2", "lol"]);
  assert.deepEqual(followed.map((g) => g.key), ["sc2", "lol"]);
  assert.deepEqual(rest.map((g) => g.key), ["chess", "custom-1"]);
  const named = (game) => (game.key === "chess" ? "Chess" : game.name);
  assert.deepEqual(arranged(all, ["lol"], "chess", named).rest.map((g) => g.key), ["chess"]);
  assert.deepEqual(arranged(all, ["lol"], "ajedrez", named).rest.map((g) => g.key), ["chess"]); // its kept name too
  assert.deepEqual(arranged(all, ["lol"], "BÉRTSO").rest.map((g) => g.key), ["custom-1"]);
  assert.deepEqual(arranged(all, ["lol"], "league legends").followed.map((g) => g.key), ["lol"]);
  assert.deepEqual(arranged(all, ["lol"], "custom").rest, []); // a found game's key is not its name
  assert.deepEqual(arranged(all, ["gone", "lol"]).followed.map((g) => g.key), ["lol"]);
  assert.equal(fold("  Ñandú "), "nandu");
  assert.equal(wantsFilter(all), false);
  assert.equal(wantsFilter([...all, ...all]), true);
});

test("each game has a short mark", () => {
  assert.equal(monogram("lol", "League of Legends"), "LoL");
  assert.equal(monogram("custom-1", "Street Fighter 6"), "SF6");
  assert.equal(monogram("custom-2", "Age of Empires II"), "AOE");
  assert.equal(monogram("custom-3", "bertsolaritza"), "Be");
  assert.equal(monogram("custom-4", ""), "?");
});

test("a game without Twitch is watched on YouTube alone", () => {
  assert.deepEqual(platforms(verses), ["YouTube"]);
  assert.deepEqual(platforms(lol), ["YouTube", "Twitch"]);
  assert.deepEqual(platforms(sc2), ["Twitch", "PandaScore"]);
  assert.deepEqual(platforms({ key: "x", name: "X", twitch: ["x"] }), ["Twitch"]); // from before on_twitch
});

test("what a game has today is read from its briefing, or from the server for one not followed", () => {
  const now = new Date(2026, 11, 14, 17, 0).getTime();
  const at = (hours) => Math.round((now + hours * 3600_000) / 1000);
  const brief = {
    matches: [
      { start: at(0.2), until: at(3) }, // starts in 12 minutes: its broadcast is open
      { start: at(2), until: at(4) },
      { start: at(-5), until: at(-3) }, // over
      { start: at(30), until: at(32) }, // tomorrow
    ],
  };
  assert.deepEqual(glanceOf(lol, brief, [], now), { live: true, today: 2 });
  assert.deepEqual(glanceOf(lol, { matches: brief.matches.slice(1) }, [], now), { live: false, today: 1 });
  assert.deepEqual(glanceOf(lol, { matches: [] }, [{ live: true, featured: true }], now), { live: true, today: 0 });
  assert.deepEqual(glanceOf(lol, { matches: [] }, [{ live: true, featured: false }], now), { live: false, today: 0 });
  assert.deepEqual(glanceOf({ ...verses, live: true, today: 3 }, null, undefined, now), { live: true, today: 3 });
  assert.deepEqual(glanceOf(verses, null, undefined, now), { live: false, today: 0 });
});
