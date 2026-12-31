import assert from "node:assert/strict";
import { test } from "node:test";
import { newPart, patternFor, validPlan } from "../../atalaya/web/static/js/songs-arrangement.js";
import { STYLES } from "../../atalaya/web/static/js/songs-styles.js";
import {
  energyOf, groupOf, rhythmName, songStyle, startsBefore, withEnergy, withGroup, withPickup, withStyle,
} from "../../atalaya/web/static/js/songs-groove.js";

const styled = (id) => STYLES.find((one) => one.id === id);
const plan = (kinds = ["intro", "verse", "chorus"]) => ({ meter: "4/4", bpm: styled("pop").bpm,
  parts: kinds.map((kind) => ({ ...newPart(patternFor("4/4"), kind), bars: [["C"], ["G7"]] })) });

test("every style fits the whole song and keeps its chords, levels and players", () => {
  for (const style of STYLES) {
    const before = withGroup(plan(), "duo");
    const next = withStyle(before, style);
    assert.ok(validPlan(next), style.id);
    assert.equal(songStyle(next), style);
    assert.equal(rhythmName(next), style.name);
    assert.equal(groupOf(next), "duo");
    assert.equal(energyOf(next), 1);
    next.parts.forEach((part, i) => {
      assert.deepEqual(part.bars, before.parts[i].bars);
      assert.deepEqual(part.levels, before.parts[i].levels);
    });
  }
});

test("a chosen tempo stays within the meter, and another meter brings its own", () => {
  const usual = plan();
  assert.equal(withStyle(usual, styled("ballad")).bpm, styled("ballad").bpm);
  const slow = { ...usual, bpm: 81 };
  assert.equal(withStyle(slow, styled("ballad")).bpm, 81);
  assert.equal(withStyle(slow, styled("zortziko")).bpm, styled("zortziko").bpm);
});

test("players and strength change alone, and hits edited by hand say so", () => {
  const start = plan();
  for (const group of ["drums", "duo", "band"]) assert.equal(groupOf(withGroup(start, group)), group);
  const band = withStyle(withGroup(start, "band"), styled("carol"));
  for (const energy of [0, 1, 2]) {
    const next = withEnergy(band, energy);
    assert.equal(energyOf(next), energy);
    assert.deepEqual(next.parts.map((part) => part.on), band.parts.map((part) => part.on));
  }
  const edited = { ...band, parts: band.parts.map((part, i) => i ? part : { ...part, rows: ["2222", ...part.rows.slice(1)] }) };
  assert.equal(energyOf(edited), null);
  assert.equal(rhythmName(edited), "Villancico");
});

test("a retired style is their own rhythm, untouched until another is chosen", () => {
  const old = { ...plan(), bpm: 97 };
  old.parts = old.parts.map((part) => ({ ...part, style: "bossa" }));
  assert.ok(validPlan(old));
  assert.equal(rhythmName(old), "Propio");
  assert.equal(energyOf(old), null);
  assert.deepEqual(withEnergy(old, 2).parts, old.parts);
  assert.equal(withStyle(old, styled("pop")).bpm, 97);
  const mixed = plan();
  mixed.parts[1] = { ...mixed.parts[1], style: "ballad" };
  assert.equal(rhythmName(mixed), "Varios");
});

test("the upbeat is kept inside the bar and goes when it does not fit", () => {
  const one = withPickup(plan(), 7);
  assert.equal(one.pickup, 7);
  assert.equal(withPickup(one, 9).pickup, 7);
  assert.ok(!("pickup" in withPickup(one, 0)));
  assert.ok(!("pickup" in withStyle(one, styled("zortziko"))));
  assert.equal(withStyle(withPickup(plan(), 2), styled("zortziko")).pickup, 2);
  const song = (at) => ({ sections: [{ kind: "verse", lines: [{ text: "Hator hator mutil", chords: [{ name: "C", at }] }] }] });
  assert.equal(startsBefore(song(0)), false);
  assert.equal(startsBefore(song(6)), true);
  assert.equal(startsBefore({ sections: [] }), false);
});
