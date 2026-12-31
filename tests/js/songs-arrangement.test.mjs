import assert from "node:assert/strict";
import test from "node:test";

import {
  MAX_BARS, MAX_PARTS, PART_BARS, TRACKS, barCount, brief, changeMeter, cleanName, copyPart, duration,
  fromSheet, localChoices, mixPlan, newPart, parseBar, practiceFor, proposal, pulses, resizeBars, samePlan, sheetCues, splitPart, validPlan,
} from "../../atalaya/web/static/js/songs-arrangement.js";
import { findBar, followEdits, linkSheet } from "../../atalaya/web/static/js/songs-cues.js";
import { audible, bassNote, exportBand, mixBar, playBand, renderStems, voice } from "../../atalaya/web/static/js/songs-band.js";
import { MAX_BASES, makeBase, readBases } from "../../atalaya/web/static/js/songs-bases.js";
import { grooveOf } from "../../atalaya/web/static/js/songs-pulse.js";
import { PATTERNS, RATE, renderBar, retirePlayback, swungStep } from "../../atalaya/web/static/js/songs-rhythm.js";
import {
  BASSES, FAMILIES, METERS, STYLES, applyBase, arrangePart, chordCells, drumRows, intensityOf, kitOf, maxSwing, phraseRows, strongCells, styleOf, styleRows, stylesFor, voiceOf,
} from "../../atalaya/web/static/js/songs-styles.js";
import { notesOf } from "../../atalaya/web/static/songbook/model.js";

const song = {
  title: "Not sent", capo: 2,
  sections: [
    { kind: "intro", name: "Entrada", lines: [{ text: "una", chords: [{ name: "C" }, { name: "?" }] }] },
    { kind: "chorus", lines: [{ text: "dos", chords: [{ name: "Dm" }] }] },
    { kind: "verse", lines: [{ text: "tres", chords: [] }] },
    { kind: "chorus", lines: [] },
  ],
};
const rhythm = { bpm: 115, pattern: PATTERNS[0] };
const band = (pattern = PATTERNS[0]) => ({
  meter: pattern.meter, bpm: 121,
  parts: [{ ...newPart(pattern), bars: [["C"], ["Dm", "F/A"], []], on: Array(5).fill(true) }],
});

test("rehearsal unfolds the actual sheet, applies the capo, leaves unread and unscored spaces", () => {
  const { plan, unread, overflow } = fromSheet(song, rhythm);
  assert.equal(unread, 1);
  assert.equal(overflow, false);
  assert.equal(plan.parts[0].name, "Entrada");
  assert.deepEqual(plan.parts.map((p) => p.bars), [[["D"], []], [["Em"]], [[], [], [], []], [["Em"]]]);
  assert.equal(plan.parts[3].name, "Estribillo 2");
  assert.equal(plan.parts[0].rows[0], rhythm.pattern.rows[0]);
  assert.equal(barCount(plan), 8);
  assert.equal(duration(plan), 8 * 4 * 60 / 115);
  assert.equal(song.sections[0].lines[0].chords[0].name, "C");
  assert.equal(fromSheet({ sections: [] }, rhythm).plan.parts.length, 1);
});

test("the private stand follows capo, hidden blank lines, repeats and rests without storing any lyrics", () => {
  const copy = structuredClone(song);
  copy.sections[0].lines.unshift({ text: "", chords: [] });
  copy.sections[2].lines.push({ text: "otra", chords: [] });
  const cues = sheetCues(copy);
  const { plan } = fromSheet(copy, rhythm);
  const links = linkSheet(plan, cues);
  assert.deepEqual(links.map((link) => link.cue.section), [0, 1, 2, 3]);
  assert.deepEqual(links[0].points.map((at) => [at.row, at.index]), [[0, 0], [0, null]]);
  assert.deepEqual(links[2].points.map((at) => at.row), [0, 0, 1, 1]);
  assert.deepEqual(findBar(links, 0, 3), { section: 3, bar: 0 });
  assert.deepEqual(findBar(links, 0, 2, 1), { section: 2, bar: 2 });
  assert.equal(findBar(links, 2, 8), null);
  assert.doesNotMatch(JSON.stringify({ plan, cues }), /otra|Not sent/);
  assert.doesNotMatch(JSON.stringify(plan), /section|row"|points/);
});

test("the stand can seek into a split or a long section, and prefers the selected take", () => {
  const chords = Array.from({ length: 68 }, (_, i) => ({ name: i % 2 ? "C" : "C/E", at: 0 }));
  const exercise = { sections: [{ kind: "verse", lines: [{ text: "prueba", chords }] }] };
  const { plan } = fromSheet(exercise, rhythm);
  const cues = sheetCues(exercise);
  const [first, end] = plan.parts;
  assert.deepEqual(findBar(linkSheet(plan, cues), 0, 0, 0, 65), { section: 1, bar: 1 });
  const moved = { ...plan, parts: [end, first, copyPart(first)] };
  const links = linkSheet(moved, cues);
  assert.deepEqual(findBar(links, 2, 0, 0, 10), { section: 2, bar: 10 });
  assert.deepEqual(findBar(links, 1, 0, 0, 66), { section: 0, bar: 2 });
  const short = { sections: [{ kind: "intro", lines: [{ text: "parte", chords: chords.slice(0, 4) }] }] };
  const initial = fromSheet(short, rhythm).plan;
  const halves = { ...initial, parts: splitPart(initial.parts[0], 2) };
  const paired = linkSheet(halves, sheetCues(short));
  assert.deepEqual(findBar(paired, 0, 0, 0, 3), { section: 1, bar: 1 });
  const grouped = { ...initial.parts[0], bars: [["C/E", "C"], ["C/E", "C"]] };
  assert.deepEqual(linkSheet({ parts: [grouped] }, sheetCues(short))[0].points.map((at) => at.index), [0, 1, 2, 3]);
});

test("only matching bars track sheet edits, preserving mixer, personal changes and undo history", () => {
  const { plan } = fromSheet(song, rhythm);
  plan.parts[1].bars = [["C/G"]];
  const snapshot = structuredClone(plan);
  const before = sheetCues(song), after = sheetCues({ ...song, capo: 0 });
  assert.equal(followEdits(plan, before, before), plan);
  const next = followEdits(plan, before, after);
  assert.deepEqual(next.parts[0].bars, [["C"], []]);
  assert.equal(next.parts[1], plan.parts[1]);
  assert.equal(next.parts[3].rows, plan.parts[3].rows);
  assert.deepEqual(next.parts[3].bars, [["Dm"]]);
  assert.deepEqual(plan, snapshot);
  assert.equal(linkSheet(next, after)[1].points[0].index, null);
  assert.equal(followEdits(plan, before, { ...after, parts: after.parts.slice(1) }), plan);
  const changed = { ...plan, parts: [...plan.parts].reverse() };
  assert.equal(followEdits(changed, before, after), changed);
});

test("offline rehearsal validates saved data and recognizes a confirmed save in server field order", () => {
  const plan = band(), part = plan.parts[0];
  const reordered = { parts: [{ bars: part.bars, ...part }], meter: plan.meter, bpm: plan.bpm };
  assert.ok(validPlan(plan));
  assert.ok(samePlan(plan, reordered));
  assert.ok(!samePlan(plan, { ...reordered, bpm: 122 }));
  assert.ok(!samePlan(plan, { ...reordered, parts: [{ ...part, levels: Array(5).fill(3) }] }));
  for (const bad of [null, {}, { ...plan, bpm: 0 }, { ...plan, parts: [part, part] }, { ...plan, meter: "3/4" }]) {
    assert.equal(validPlan(bad), false);
  }
  for (const bad of [{ rows: [] }, { bars: [[null]] }, { bars: Array(65).fill([]) }, { on: "false" },
    { levels: [-1, 0, 0, 0, 0] }, { guitar: null }, { bars: [["not a chord"]] }, { name: null }]) {
    assert.equal(validPlan({ ...plan, parts: [{ ...part, ...bad }] }), false);
  }
});

test("long imports announce overflow and never produce an unsaveable part", () => {
  const long = { kind: "verse", lines: [{ text: "x", chords: Array(72).fill({ name: "C" }) }] };
  const { plan, overflow } = fromSheet({ sections: Array(13).fill(long) }, rhythm);
  assert.ok(overflow);
  assert.equal(plan.parts[0].bars.length, PART_BARS);
  assert.equal(plan.parts[1].bars.length, 8);
  assert.ok(barCount(plan) <= MAX_BARS);
  assert.ok(plan.parts.length <= MAX_PARTS);
});

test("chord fields share the editor parser, accept silence and only four chords per bar", () => {
  assert.deepEqual(parseBar("Rem Sol7 C/E"), ["Dm", "G7", "C/E"]);
  assert.deepEqual(parseBar("C B7"), ["C", "B7"]);
  assert.deepEqual(parseBar("C Mi"), ["C", "E"]);
  assert.deepEqual(parseBar("Si b"), ["Bb"]);
  assert.deepEqual(parseBar("Sib"), ["Bb"]);
  assert.deepEqual(parseBar("—"), []);
  assert.deepEqual(parseBar(" "), []);
  assert.equal(parseBar("C *?"), null);
  assert.equal(parseBar("C C D D E"), null);
  assert.equal(cleanName("  Dos   \n compases "), "Dos compases");
});

test("reordering, resizing, splitting, variations and meter edits preserve the original", () => {
  const plan = band(), part = plan.parts[0];
  const before = structuredClone(plan);
  const extended = resizeBars(part.bars, 5);
  assert.deepEqual(extended.slice(3), part.bars.slice(0, 2));
  assert.deepEqual(resizeBars(extended, 3), part.bars);
  const pair = splitPart(part, 1);
  assert.deepEqual(pair.flatMap((p) => p.bars), part.bars);
  assert.notEqual(pair[0].id, pair[1].id);
  assert.notEqual(part.id, copyPart(part).id);
  assert.throws(() => splitPart(part, 3), RangeError);
  const waltz = changeMeter(plan, "3/4");
  assert.ok(waltz.parts[0].rows.every((row, i) => row.length === 6 && row[0] === part.rows[i][0]));
  assert.equal(pulses(waltz.meter), 3);
  assert.equal(pulses(changeMeter(plan, "6/8").meter), 2);
  for (const [meter, { cells }] of Object.entries(METERS)) {
    const changed = changeMeter(plan, meter);
    assert.ok(validPlan(changed), meter);
    assert.ok(changed.parts[0].rows.every((row) => row.length === cells));
  }
  assert.deepEqual(before, plan);
});

test("local generation always contrasts its two proposals and alters only selected tracks", () => {
  for (const style of PATTERNS) for (const energy of [0, 1, 2]) for (const track of TRACKS) {
    const plan = band(style), part = plan.parts[0];
    const [a, b] = localChoices(plan, part, [track.key], energy, () => 0.1);
    const first = proposal(part, a, [track.key]), second = proposal(part, b, [track.key]);
    assert.notDeepEqual(first.rows, second.rows);
    for (const made of [first, second]) {
      assert.deepEqual(made.bars, part.bars);
      assert.ok(made.rows.every((row) => row.length === style.rows[0].length && /^[012]+$/.test(row)));
      made.rows.forEach((row, i) => {
        if (!track.rows.includes(i)) assert.equal(row, part.rows[i]);
      });
      if (track.key !== "guitar") assert.equal(made.guitar, part.guitar);
    }
  }
});

test("each preset is playable at every intensity without touching the song, gains or unselected channels", () => {
  assert.equal(new Set(STYLES.map((style) => style.id)).size, STYLES.length);
  assert.ok(Object.keys(METERS).every((meter) => stylesFor(meter).length > 1));
  for (const { value } of FAMILIES) assert.ok(STYLES.filter((style) => style.family === value).length > 4);
  assert.ok(STYLES.every((style) => FAMILIES.some(({ value }) => value === style.family)));
  const original = band().parts[0];
  original.on[0] = false;
  original.levels[3] = 0;
  const before = structuredClone(original);
  for (const style of STYLES) {
    for (const energy of [0, 1, 2]) {
      const part = arrangePart(original, style, { energy, group: "keep" });
      const plan = { meter: style.meter, bpm: style.bpm, parts: [part] };
      assert.equal(styleOf(part, plan.meter), style);
      assert.equal(intensityOf(part, style), energy);
      assert.ok(validPlan(plan), style.id);
      assert.deepEqual([kitOf(part), voiceOf(part)], [style.kit, style.voice]);
      assert.ok(part.rows.every((row) => /[12]/.test(row)));
      assert.deepEqual(part.bars, before.bars);
      assert.deepEqual(part.levels, before.levels);
      assert.deepEqual(part.on, before.on);
      assert.equal(part.id, before.id);
      const tracks = ["drums", "bass"];
      const next = localChoices(plan, part, tracks, energy, () => 0.99, style.id);
      const previous = next.map((one) => proposal(part, one, tracks));
      assert.notEqual(previous[0].bass, previous[1].bass);
      const again = localChoices(plan, part, tracks, energy, () => 0.99, style.id, previous);
      assert.notDeepEqual(next, again);
      for (const made of previous) {
        assert.deepEqual(made.rows.slice(4), part.rows.slice(4));
        assert.deepEqual(made.on.slice(2), part.on.slice(2));
        assert.equal(made.levels[3], 0);
      }
    }
    const make = (kind) => arrangePart({ ...original, kind }, style, { adapt: true, group: "band" });
    assert.deepEqual(make("intro").rows, styleRows(style, 0));
    assert.deepEqual(make("chorus").rows, styleRows(style, 2));
    assert.deepEqual(make("bridge").on, [true, true, true, false, true]);
    assert.deepEqual(make("verse").on, [true, true, true, true, false]);
    assert.deepEqual(arrangePart(original, style, { group: "drums" }).on, [true, false, false, false, false]);
  }
  assert.deepEqual(original, before);
});

test("new fields are optional, are part of the arrangement history and survive only compatible meter changes", () => {
  const original = band(), part = original.parts[0];
  const changed = (patch) => ({ ...original, parts: [{ ...part, ...patch }] });
  for (const patch of [{ style: "ballad" }, { bass: "octave" }, { swing: 65 }, { fills: false }, { vary: true }]) {
    assert.ok(!samePlan(original, changed(patch)));
    assert.ok(validPlan(changed(patch)));
  }
  for (const patch of [{ style: {} }, { bass: "wrong" }, { swing: 70 }, { swing: 51.4 }, { fills: 1 }, { vary: 1 }]) {
    assert.ok(!validPlan(changed(patch)));
  }
  const compound = changeMeter(changed({ style: "ballad", bass: "connect", swing: 66 }), "6/8");
  assert.ok(validPlan(compound));
  assert.equal(compound.parts[0].style, undefined);
  assert.equal(compound.parts[0].bass, "connect");
  assert.equal(compound.parts[0].swing, undefined);
  compound.parts[0].swing = 55;
  assert.ok(!validPlan(compound));
});

test("a zortziko weighs 1 + 2 + 2 and only the second of each pair waits", () => {
  assert.deepEqual(strongCells("5/8"), [0, 1, 3]);
  assert.deepEqual(["2/4", "3/4", "4/4", "6/8"].map(strongCells), [[0, 2], [0, 2, 4], [0, 2, 4, 6], [0, 3]]);
  assert.deepEqual(["2/4", "6/8", "5/8"].map(maxSwing), [67, 50, 75]);
  assert.deepEqual([0, 1, 2, 3, 4].map((step) => swungStep(step, 75, "5/8")), [0, 1, 2.5, 3, 4.5]);
  assert.deepEqual([1, 2, 3].map((count) => chordCells("5/8", count)), [[0], [0, 3], [0, 1, 3]]);
  assert.deepEqual(chordCells("4/4", 3), [0, 8 / 3, 16 / 3]);
  const style = STYLES.find((one) => one.id === "zortziko");
  const plan = { meter: "5/8", bpm: 150, parts: [arrangePart({ ...band().parts[0], bars: [["C", "G7"]] }, style)] };
  const part = plan.parts[0];
  assert.equal(part.swing, 75);
  assert.ok(validPlan(plan));
  assert.ok(!validPlan({ ...plan, parts: [{ ...part, swing: 76 }] }));
  assert.equal(changeMeter(plan, "2/4").parts[0].swing, undefined);
  // Two seconds. The second chord comes in on the fourth eighth, not in the middle of a pair.
  const strings = (chords) => renderStems(plan, { ...part, bars: [chords] }, 0)[3];
  const [pair, one] = [strings(["C", "G7"]), strings(["C"])];
  const differs = pair.findIndex((value, i) => Math.abs(value - one[i]) > 0.001);
  assert.equal(pair.length, RATE * 2);
  assert.ok(differs > 0.98 * RATE && differs < 1.25 * RATE, `${differs / RATE}`);
  const hits = [0, 1, 2.5, 3, 4.5, 5, 6, 7.5].map((step) => ({ time: step * 0.4, strength: step % 5 ? 0.5 : 1 }));
  assert.equal(grooveOf(hits, 150, "5/8"), "21111");
});

test("an anacrusis is part of the plan, within its first bar", () => {
  const plan = band();
  for (const pickup of [0, 1, 7]) assert.ok(validPlan({ ...plan, pickup }));
  for (const pickup of [-1, 8, 1.5, "1", null]) assert.ok(!validPlan({ ...plan, pickup }), `${pickup}`);
  assert.ok(!samePlan({ ...plan, pickup: 1 }, plan));
  assert.equal(changeMeter({ ...plan, pickup: 3 }, "2/4").pickup, 3);
  assert.ok(!("pickup" in changeMeter({ ...plan, pickup: 4 }, "2/4")));
  assert.ok(!("pickup" in changeMeter(plan, "2/4")));
});

test("an arrangement of before, with a rhythm that is gone, opens and sounds with the usual kit", () => {
  const plan = band();
  const old = { ...plan, parts: [{ ...plan.parts[0], style: "bossa", swing: 60 }] };
  const part = old.parts[0];
  assert.ok(validPlan(old));
  assert.equal(styleOf(part, old.meter), undefined);
  assert.deepEqual([kitOf(part), voiceOf(part)], ["drums", "guitar"]);
  assert.deepEqual(renderStems(old, part, 0), renderStems(old, { ...part, style: undefined }, 0));
  assert.deepEqual(old.parts[0].rows, plan.parts[0].rows);
});

test("a trikitixa holds its notes, does not strum and is loud enough beside the guitar", () => {
  const sound = (name) => { const out = new Float32Array(RATE); voice(out, 60, 0, RATE, name, 0.2); return out; };
  const power = (samples, from, to) => Math.sqrt(samples.slice(from, to).reduce((sum, value) => sum + value ** 2, 0) / (to - from));
  const [guitar, held] = [sound("guitar"), sound("reed")];
  assert.ok(power(held, RATE * 0.6, RATE * 0.9) > 0.8 * power(held, RATE * 0.1, RATE * 0.4));
  assert.ok(power(guitar, RATE * 0.6, RATE * 0.9) < 0.4 * power(guitar, 0, RATE * 0.3));
  const plan = band(PATTERNS.find((one) => one.id === "arin-arin"));
  const other = { ...plan, parts: [{ ...plan.parts[0], style: "carol" }] };
  const [kit, bass, hand] = renderStems(plan, plan.parts[0], 0), stems = renderStems(other, other.parts[0], 0);
  assert.deepEqual([kit, bass], stems.slice(0, 2)); // both have the pandero
  assert.notDeepEqual(hand, stems[2]);
});

test("swing delays only offbeats and generated fills respect the meter, muted voices and the count-in", () => {
  assert.equal(swungStep(1, 65), 1.3);
  assert.equal(swungStep(2, 65), 2);
  for (const style of STYLES) {
    const part = arrangePart({ ...band().parts[0], bars: Array(8).fill([]) }, style);
    for (const i of [0, 1, 2, 4, 5, 6]) assert.deepEqual(drumRows(part, i, style.meter), style.rows);
    assert.notDeepEqual(drumRows(part, 3, style.meter), drumRows(part, 7, style.meter));
    assert.deepEqual(drumRows({ ...part, fills: false }, 7, style.meter), style.rows);
    const muted = part.rows.map((row) => "0".repeat(row.length));
    assert.deepEqual(drumRows({ ...part, rows: muted }, 7, style.meter), muted.slice(0, 3));
    const straight = { ...style, swing: 50 };
    assert.deepEqual(renderBar(style, 120, true), renderBar(straight, 120, true));
    if (style.swing > 50) assert.notDeepEqual(renderBar(style, 120), renderBar(straight, 120));
  }
});

test("the desk and live mixer share channel scope, meter limits and a song-wide tempo", () => {
  const plan = band(), part = plan.parts[0];
  plan.parts.push({ ...copyPart(part), kind: "chorus", on: [false, true, true, false, false], levels: [33, 54, 72, 0, 0] });
  const frozen = structuredClone(plan);
  const local = mixPlan(plan, 0, { style: "ballad" });
  assert.equal(local.parts[1], plan.parts[1]);
  assert.equal(local.parts[0].style, "ballad");
  assert.equal(mixPlan(plan, 0, { style: "waltz" }), plan);
  const whole = mixPlan(local, 0, { style: "march" }, true);
  assert.ok(whole.parts.every((one) => one.style === "march"));
  assert.notDeepEqual(whole.parts[0].rows, whole.parts[1].rows);
  assert.deepEqual(whole.parts[1].levels, plan.parts[1].levels);
  const levels = [...part.levels];
  levels[1] = 18;
  const changed = mixPlan(whole, 0, { levels }, true);
  assert.deepEqual(changed.parts[1].levels, [33, 18, 72, 0, 0]);
  assert.deepEqual(changed.parts[1].on, plan.parts[1].on);
  for (const bpm of [44, 58.2, 201]) assert.equal(mixPlan(plan, 0, { bpm }), plan);
  assert.equal(mixPlan(plan, 0, { bpm: 107 }).bpm, 107);
  assert.deepEqual(plan, frozen);
});

test("alternating phrases leave the written grid, strong hits, silent voices and long layers alone", () => {
  for (const style of STYLES) {
    const part = arrangePart({ ...band().parts[0], bars: Array(8).fill(["C"]) }, style, { vary: true, fills: false });
    const grid = [...part.rows];
    for (let bar = 0; bar < 8; bar++) {
      const rows = phraseRows(part, bar, style.meter);
      if (bar % 2 === 0) assert.deepEqual(rows, grid);
      else assert.notDeepEqual(rows, grid, style.name);
      assert.deepEqual(rows.slice(5), grid.slice(5));
      for (const [i, row] of grid.entries()) {
        assert.equal(row.search(/[12]/), rows[i].search(/[12]/));
        for (const [j, value] of [...row].entries()) if (value === "2") assert.equal(rows[i][j], "2");
      }
      assert.deepEqual(rows, phraseRows(part, bar % 4, style.meter));
      assert.deepEqual(phraseRows({ ...part, vary: false }, bar, style.meter), grid);
    }
    assert.deepEqual(part.rows, grid);
    const muted = grid.map((row) => "0".repeat(row.length));
    assert.deepEqual(phraseRows({ ...part, rows: muted, fills: true }, 7, style.meter), muted);
  }
});

test("personal bases are bounded, clean and portable without the source chart or private identifiers", () => {
  const plan = band(), part = plan.parts[0];
  part.name = "Private verse";
  part.vary = true;
  const saved = makeBase("  Mi    base   ", plan, part);
  assert.equal(saved.name, "Mi base");
  assert.doesNotMatch(JSON.stringify(saved), /Private verse|bars|g7|id"|Dm/i);
  const unsafe = { ...saved, malware: "x", pattern: { ...part, levels: [...part.levels] } };
  const broken = { ...saved, pattern: { ...part, levels: [0] } };
  assert.deepEqual(readBases(JSON.stringify([broken, unsafe, saved, { ...saved, name: "mi base" }])), [saved]);
  assert.equal(readBases(JSON.stringify(Array.from({ length: 60 }, (_, i) => ({ ...saved, name: `Test ${i}` })))).length, MAX_BASES);
  for (const raw of ["", "xxx", null, "{}", "[]", '[{"name":0}]', "0".repeat(90000)]) assert.deepEqual(readBases(raw), []);
  part.levels[3] = 100;
  part.rows[0] = "00000000";
  const target = arrangePart(newPart(PATTERNS[0]), STYLES[0], { group: "drums" });
  const next = applyBase(target, saved);
  assert.equal(next.id, target.id);
  assert.equal(next.bars, target.bars);
  assert.equal(next.name, target.name);
  assert.equal(next.style, saved.pattern.style); // the kit and the voice go with it
  assert.equal(next.on, saved.pattern.on);
  assert.equal(next.levels, target.levels);
  const kept = applyBase(target, saved, { useLevels: true, keepTracks: true });
  assert.equal(kept.on, target.on);
  assert.equal(kept.levels, saved.pattern.levels);
  assert.notEqual(kept.levels[3], 100);
  assert.notEqual(kept.rows[0], "00000000");
  assert.ok(validPlan({ ...plan, parts: [next, { ...kept, id: "two" }] }));
});

test("the bass respects written inversions and connects a repeated bar to its actual destination", async () => {
  const [bass, ...hand] = notesOf("C/E");
  const root = notesOf("C")[0];
  for (const { value } of BASSES) assert.equal(bassNote(value, bass, hand, 0, 2, root, root), bass);
  assert.equal(bassNote("root", bass, hand, 1, 2, root, root), bass);
  assert.equal(bassNote("octave", bass, hand, 1, 2, root, root), bass + 12);
  assert.equal(bassNote("fifth", bass, hand, 1, 2, root, root), root + 7);
  assert.equal(bassNote("connect", bass, hand, 1, 2, root, root), root);
  const plan = band();
  const part = arrangePart(plan.parts[0], STYLES.find((style) => style.id === "pop"), { bass: "connect" });
  part.bars = [["C"], ["C/E"], ["C"], ["C/G"], ["C"]];
  const next = { ...copyPart(part), bars: [["C/E"]] };
  plan.parts = [part, next];
  const stem = (i) => renderStems(plan, part, i)[1];
  assert.notDeepEqual(stem(0), stem(2));
  assert.deepEqual(stem(0), stem(4));
  const data = Buffer.from(await (await exportBand(plan)).arrayBuffer());
  let at = 44;
  for (const section of plan.parts) for (let i = 0; i < section.bars.length; i++) {
    const expected = mixBar(renderStems(plan, section, i), section);
    for (const sample of expected) {
      assert.ok(Math.abs(data.readInt16LE(at) / 32768 - sample) < 2 / 32768);
      at += 2;
    }
  }
  assert.equal(at, data.length);
});

test("a partial loop leads back to the first selected bar, not to the following excluded one", async (t) => {
  const plan = band(), part = plan.parts[0];
  plan.bpm = 120;
  part.bass = "connect";
  part.bars = [[], ["C/E"], ["C"], ["C/G"]];
  const audio = fakeAudio(t);
  const player = playBand({ read: () => plan, startId: part.id, loop: true, volume: 1, practice: { first: 1, last: 2 },
    position: () => {}, done: assert.fail, failed: assert.fail });
  await new Promise(setImmediate);
  const played = [];
  audio.inspect = (buffer) => played.push(buffer.samples);
  audio.currentTime = 2;
  audio.tick();
  assert.deepEqual(played[1], renderStems(plan, part, 2, "C/E")[1]);
  assert.notDeepEqual(played[1], renderStems(plan, part, 2)[1]);
  player.close();
});

test("the assistant receives no lyrics, private names, chords, identifiers or samples", () => {
  const { plan } = fromSheet(song, rhythm);
  const request = brief(plan, plan.parts[0], ["drums"], "Suave");
  assert.deepEqual(Object.keys(request).sort(), ["bars", "bpm", "kind", "meter", "rows", "style", "tracks"]);
  assert.equal(request.bars, 2);
  assert.ok(!JSON.stringify(request).includes("Entrada"));
});

test("microphone accents are folded onto the marked meter without recording audio", () => {
  const hits = [0, 0.5, 0.75, 1, 1.5, 2.01, 2.5].map((time, i) => ({ time, strength: i % 5 === 0 ? 1 : 0.5 }));
  assert.equal(grooveOf(hits, 120, "4/4"), "20111010");
  assert.equal(grooveOf(hits, 120, "3/4").length, 6);
  assert.equal(grooveOf(hits, 120, "6/8").length, 6);
  assert.equal(grooveOf(hits.slice(0, 3), 120, "4/4"), null);
  assert.equal(grooveOf(hits, null, "4/4"), null);
});

test("the instruments are distinct, follow the harmony, and leave an empty measure to drums", () => {
  const plan = band(), part = plan.parts[0];
  const [kit, bass, guitar, strings, pad] = renderStems(plan, part, 0);
  for (const stem of [kit, bass, guitar, strings, pad]) {
    assert.ok(stem.some((value) => value > 0.04));
    assert.ok(stem.every((value) => Number.isFinite(value) && Math.abs(value) < 1));
  }
  assert.notDeepEqual(strings, pad);
  assert.notDeepEqual(guitar, renderStems(plan, { ...part, guitar: "pick" }, 0)[2]);
  const changed = renderStems(plan, part, 1);
  for (let n = 1; n <= 4; n++) assert.notDeepEqual(changed[n], [kit, bass, guitar, strings, pad][n]);
  const empty = renderStems(plan, part, 2);
  assert.deepEqual(empty[0], kit);
  assert.ok(empty.slice(1).every((stem) => !stem.some(Boolean)));
  const muted = { ...part, on: Array(5).fill(false) };
  assert.equal(audible(muted), false);
  assert.ok(!mixBar(changed, muted).some(Boolean));
  assert.equal(audible({ ...part, on: [false, true, true, false, false], bars: [[]] }), false);
  assert.equal(audible({ ...part, levels: Array(5).fill(0) }), false);
});

test("all meters export exactly the monitored mix in order, even with repeated bars and a different mute", async () => {
  for (const pattern of PATTERNS) {
    const plan = band(pattern);
    const part = plan.parts[0];
    plan.parts.push({ ...copyPart(part), bars: [["C"], ["C"]], on: [false, true, true, true, true] });
    let count;
    const blob = await exportBand(plan, (at) => { count = at; });
    const data = Buffer.from(await blob.arrayBuffer());
    const samples = Math.round(RATE * pulses(plan.meter) * 60 / plan.bpm);
    assert.equal(count, 5);
    assert.equal(data.readUInt32LE(40), 2 * count * samples);
    assert.equal(data.readUInt32LE(24), RATE);
    assert.equal(data.toString("ascii", 8, 12), "WAVE");
    let offset = 44;
    for (const section of plan.parts) for (let bar = 0; bar < section.bars.length; bar++) {
      const expected = mixBar(renderStems(plan, section, bar), section);
      for (const sample of expected) {
        assert.ok(Math.abs(data.readInt16LE(offset) / 32768 - sample) < 2 / 32768);
        offset += 2;
      }
    }
    assert.equal(offset, data.length);
  }
  await assert.rejects(exportBand(band(), () => {}, AbortSignal.abort()), { name: "AbortError" });
});

function fakeAudio(t, route = async () => {}) {
  const audio = { currentTime: 0, closed: 0, scheduled: [], stopped: [], levels: [], allocations: 0 };
  globalThis.AudioContext = class {
    get currentTime() { return audio.currentTime; }
    resume() { return Promise.resolve(); }
    setSinkId(id) { return route(id); }
    close() { audio.closed++; return Promise.resolve(); }
    createGain() { return { gain: { setTargetAtTime: (level) => audio.levels.push(level) }, connect() {} }; }
    createWaveShaper() { return { connect() {} }; }
    createBuffer() { audio.allocations++; return { copyToChannel(data) { this.samples = data; } }; }
    createBufferSource() {
      return {
        connect() {},
        start(at) { this.at = at; audio.scheduled.push(at); audio.inspect?.(this.buffer); },
        stop() { audio.stopped.push(this.at); },
      };
    }
  };
  t.mock.method(globalThis, "setInterval", (tick) => { audio.tick = tick; return 0; });
  t.after(() => { delete globalThis.AudioContext; });
  return audio;
}

test("practice is bounded by the selected part and the tempo of the arrangement", () => {
  const part = { bars: [[], [], []] };
  assert.deepEqual(practiceFor(part, 100), { first: 0, last: 2, initial: 100, step: 0, partial: false });
  assert.deepEqual(practiceFor(part, 100, { first: 1, step: 4 }), { first: 1, last: 2, initial: 80, step: 4, partial: true });
  assert.deepEqual(practiceFor(part, 48, { first: 4, last: 0, step: 8 }), { first: 2, last: 2, initial: 45, step: 8, partial: true });
  assert.deepEqual(practiceFor(part, 45, { initial: 60, step: 2 }), { first: 0, last: 2, initial: 45, step: 0, partial: false });
  part.bars.length = 1;
  assert.deepEqual(practiceFor(part, 64, { first: 1, last: 2, initial: 96, step: 6 }), { first: 0, last: 0, initial: 63, step: 6, partial: false });
});

test("a stand tap starts on that bar and continues into the next part from its beginning", async (t) => {
  const plan = band();
  const first = plan.parts[0];
  plan.parts.push(copyPart(first));
  const audio = fakeAudio(t);
  let at;
  const args = { read: () => plan, startId: first.id, volume: 1, position: (p) => { at = p; }, done: assert.fail, failed: assert.fail };
  for (const startBar of [-1, 3, 0.5]) assert.throws(() => playBand({ ...args, startBar }), RangeError);
  const player = playBand({ ...args, startBar: 2 });
  await new Promise(setImmediate);
  assert.deepEqual([at.section, at.bar, at.number], [0, 2, 0]);
  audio.currentTime = 240 / plan.bpm;
  audio.tick();
  audio.currentTime += 0.12;
  audio.tick();
  assert.deepEqual([at.section, at.bar, at.number], [1, 0, 1]);
  player.close();
});

test("a practice loop counts in at its starting tempo, wraps only the selected bars and caps each speed increase", async (t) => {
  const plan = band(PATTERNS.find((one) => one.meter === "6/8"));
  const part = plan.parts[0];
  part.bars = [["C"], ["C/E"], ["C/G"], ["G"]];
  plan.bpm = 126;
  const saved = structuredClone(plan);
  const audio = fakeAudio(t);
  let cursor;
  const player = playBand({ read: () => plan, startId: part.id, countIn: true, volume: 1, loop: true,
    practice: { first: 1, last: 2, initial: 120, step: 4 },
    position: (p) => { cursor = p; }, done: assert.fail, failed: assert.fail });
  await new Promise(setImmediate);
  assert.deepEqual([cursor.count, cursor.bpm, cursor.bar, cursor.chords], [true, 120, 1, ["C/E"]]);
  assert.deepEqual(audio.scheduled, [0.06, ...Array(5).fill(1.06)]);
  let start = 1.06;
  for (const [lap, bpm] of [[1, 120], [2, 124], [3, 126], [4, 126]]) {
    for (const bar of [1, 2]) {
      audio.currentTime = start + 0.02;
      audio.tick();
      assert.deepEqual([cursor.count, cursor.lap, cursor.bpm, cursor.bar], [false, lap, bpm, bar]);
      start += Math.round(RATE * 120 / bpm) / RATE;
      audio.currentTime = start - 0.14;
      audio.tick();
      assert.deepEqual([cursor.lap, cursor.bpm, cursor.bar, cursor.queued], [lap, bpm, bar, part.bars[3 - bar]]);
      assert.ok(Math.abs(audio.scheduled.at(-1) - start) < 1e-8);
    }
  }
  player.close();
  assert.deepEqual(plan, saved);
});

test("a song that begins before the beat lets the piano in first, with or without a count", async (t) => {
  const plan = { ...band(PATTERNS.find((one) => one.meter === "3/4")), bpm: 120, pickup: 2 };
  const audio = fakeAudio(t);
  for (const countIn of [false, true]) {
    audio.scheduled.length = 0;
    const from = audio.currentTime;
    let cursor;
    const player = playBand({ read: () => plan, startId: plan.parts[0].id, countIn, volume: 1, position: (p) => { cursor = p; }, done: assert.fail, failed: assert.fail });
    await new Promise(setImmediate);
    const bar = Math.max(...audio.scheduled); // two eighths at 120 are half a second, and a bar of three beats one and a half
    assert.ok(Math.abs(bar - from - 0.06 - (countIn ? 1.5 : 0.5)) < 1e-6, `${bar}`);
    audio.currentTime = from + 0.1;
    audio.tick();
    assert.deepEqual([cursor.count, cursor.upbeat], [true, !countIn]);
    audio.currentTime = bar - 0.3;
    audio.tick();
    assert.equal(cursor.upbeat, true);
    audio.currentTime = bar + 0.05;
    audio.tick();
    assert.equal(cursor.count, false);
    player.close();
  }
});

test("transport schedules by audio time, changes gain live, advances once and stops at the last bar", async (t) => {
  const plan = band();
  plan.bpm = 120;
  const part = plan.parts[0];
  part.bars = [["C"]];
  plan.parts.push(copyPart(part));
  const audio = fakeAudio(t);
  const positions = [];
  let ended = 0;
  const player = playBand({ read: () => plan, startId: part.id, countIn: true, volume: 0.5, practice: { initial: 80, step: 4 },
    position: (p) => positions.push(p), done: () => ended++, failed: assert.fail });
  await new Promise(setImmediate);
  assert.deepEqual(audio.scheduled, [0.06, ...Array(5).fill(2.06)]);
  assert.ok(positions.at(-1).count);
  audio.currentTime = 2.6;
  audio.tick();
  assert.equal(positions.at(-1).beat, 1);
  part.on[0] = false;
  player.mix();
  assert.equal(audio.levels[0], 0);
  audio.currentTime = 3.9;
  audio.tick();
  assert.equal(audio.scheduled.length, 11);
  assert.ok(Math.abs(audio.scheduled.at(-1) - 4.06) < 1e-8);
  audio.currentTime = 4.1;
  audio.tick();
  assert.equal(positions.at(-1).section, 1);
  audio.currentTime = 6.1;
  audio.tick();
  player.close();
  assert.equal(ended, 1);
  assert.equal(audio.closed, 1);
});

test("A/B and tempo edits replace only future audio on the same downbeat, even when changing meter", async (t) => {
  const original = { ...band(), bpm: 120 };
  const waltz = { ...band(PATTERNS.find((one) => one.meter === "3/4")), bpm: 150 };
  const six = { ...band(PATTERNS.find((one) => one.meter === "6/8")), bpm: 120 };
  const audio = fakeAudio(t);
  let plan = original, at, heard;
  const player = playBand({ read: () => plan, startId: plan.parts[0].id, loop: true, volume: 0.6,
    position: (p, source) => { at = p; heard = source; }, failed: assert.fail, done: assert.fail });
  await new Promise(setImmediate);
  const tick = (time) => { audio.currentTime = time; audio.tick(); };
  tick(0.7);
  plan = waltz;
  player.refresh();
  tick(1.86);
  assert.equal(heard, original);
  assert.deepEqual([at.bar, at.beat, at.bpm, at.meter, at.queued], [0, 3, 120, "4/4", waltz.parts[0].bars[1]]);
  plan = six;
  player.refresh();
  assert.deepEqual(audio.stopped, Array(5).fill(2.06));
  assert.deepEqual(audio.scheduled, [...Array(5).fill(0.06), ...Array(10).fill(2.06)]);
  assert.equal(at.queued, six.parts[0].bars[1]);
  // Too close to the downbeat to risk synthesizing and replacing the bar.
  tick(2.04);
  plan = waltz;
  player.refresh();
  tick(2.09);
  assert.equal(heard, six);
  assert.deepEqual([at.number, at.bar, at.beat, at.bpm, at.meter], [1, 1, 0, 120, "6/8"]);
  tick(2.9);
  tick(3.08);
  assert.equal(heard, waltz);
  assert.deepEqual([at.bar, at.bpm, at.meter], [2, 150, "3/4"]);
  tick(4.12);
  tick(4.28);
  assert.deepEqual([at.lap, at.bar, at.bpm], [2, 0, 150]);
  assert.ok(Math.abs(audio.scheduled.at(-1) - 4.26) < 1e-8);
  player.close();
  player.refresh();
  tick(9);
  assert.equal(audio.closed, 1);
  assert.equal(audio.stopped.length, 5);
  assert.equal(audio.scheduled.length, 25);
});

test("the leader can hold or release a section on its final bar, even at the end of the song", async (t) => {
  const plan = { ...band(), bpm: 120 };
  const part = plan.parts[0];
  part.bars = [["C"]];
  plan.parts.push({ ...copyPart(part), bars: [["C/E"]] });
  const audio = fakeAudio(t);
  let at, ends = 0;
  const player = playBand({ read: () => plan, startId: part.id, volume: 1,
    position: (p) => { at = p; }, failed: assert.fail, done: () => ends++ });
  await new Promise(setImmediate);
  const tick = (time) => { audio.currentTime = time; audio.tick(); };
  tick(1.9);
  assert.deepEqual(at.queued, ["C/E"]);
  player.repeat(true);
  assert.deepEqual(at.queued, ["C"]);
  tick(2.1);
  assert.equal(at.section, 0);
  tick(3.9);
  player.repeat(false);
  assert.deepEqual(at.queued, ["C/E"]);
  tick(4.1);
  assert.equal(at.section, 1);
  tick(5.9);
  assert.equal(at.queued, undefined);
  player.repeat(true);
  assert.deepEqual(at.queued, ["C/E"]);
  tick(6.1);
  assert.equal(at.number, 3);
  tick(7.9);
  player.repeat(false);
  assert.equal(at.queued, undefined);
  tick(8.1);
  assert.equal(ends, 1);
  assert.equal(audio.closed, 1);
  assert.equal(audio.stopped.length, 15);
});

test("the stand follows the sounding chord between beats, including after a live edit", async (t) => {
  const plan = band(PATTERNS.find((one) => one.meter === "6/8"));
  plan.bpm = 120; // two big beats in a one-second bar
  const part = plan.parts[0];
  const played = ["C", "Dm", "F", "G"];
  part.bars = [played, ["Am"]];
  const audio = fakeAudio(t);
  let cursor;
  const player = playBand({ read: () => plan, startId: part.id, countIn: false, loop: true, volume: 0.4,
    position: (p) => { cursor = p; }, done: assert.fail, failed: assert.fail });
  await new Promise(setImmediate);
  assert.equal(cursor.count, false);
  assert.equal(cursor.chord, 0);
  part.bars[0] = ["A"];
  for (const [elapsed, beat, chord] of [[0.1, 0, 0], [0.26, 0, 1], [0.51, 1, 2], [0.76, 1, 3]]) {
    audio.currentTime = 0.06 + elapsed;
    audio.tick();
    assert.deepEqual([cursor.beat, cursor.chord, cursor.chords], [beat, chord, played]);
  }
  assert.deepEqual(cursor.queued, ["Am"]);
  part.bars[1] = [];
  audio.currentTime = 1.07;
  audio.tick();
  assert.deepEqual(cursor.chords, ["Am"]);
  audio.currentTime = 1.9;
  audio.tick();
  assert.deepEqual(cursor.queued, ["A"]);
  player.close();
});

test("alternating accents on identical chords survive both caches and export to the same PCM", async (t) => {
  const plan = { ...band(), bpm: 120 };
  const part = arrangePart(plan.parts[0], STYLES[0], { vary: true, fills: false, group: "band" });
  part.bars = Array(8).fill(["C"]);
  plan.parts = [part];
  const reference = part.bars.slice(0, 4).map((_, i) => renderStems(plan, part, i));
  assert.notDeepEqual(reference[0][1], reference[1][1]);
  assert.notDeepEqual(reference[0][2], reference[3][2]);
  const audio = fakeAudio(t);
  let tracks = 0;
  audio.inspect = (buffer) => {
    const expected = reference[Math.floor(tracks / 5) % 4][tracks % 5];
    assert.deepEqual(buffer.samples, expected);
    tracks++;
  };
  const player = playBand({ read: () => plan, startId: part.id, volume: 1, loop: true,
    position: () => {}, failed: assert.fail, done: assert.fail });
  await new Promise(setImmediate);
  for (let i = 1; i < 8; i++) {
    audio.currentTime = 2 * i - 0.1;
    audio.tick();
    audio.currentTime += 0.2;
    audio.tick();
  }
  player.close();
  assert.equal(tracks, 40);
  assert.equal(audio.allocations, 15);
  const data = Buffer.from(await (await exportBand(plan)).arrayBuffer());
  let offset = 44;
  for (let i = 0; i < 8; i++) {
    for (const sample of mixBar(reference[i % 4], part)) {
      assert.ok(Math.abs(data.readInt16LE(offset) / 32768 - sample) < 2 / 32768);
      offset += 2;
    }
  }
  assert.equal(data.length, offset);
});

test("ten rounds of the workshop allocate only three distinct bars and play the exact five stems", async (t) => {
  const plan = band();
  const part = plan.parts[0];
  plan.bpm = 96;
  part.bars = [["C"], ["C/E"], ["C/G"], ["C"]];
  const reference = part.bars.map((_, bar) => renderStems(plan, part, bar));
  const audio = fakeAudio(t);
  const buffers = new Set();
  let track = 0, bytes = 0;
  audio.inspect = (buffer) => {
    const stem = reference[Math.floor(track / 5) % 4][track % 5];
    assert.deepEqual(buffer.samples, stem);
    buffers.add(buffer);
    bytes += stem.byteLength;
    track++;
  };
  const player = playBand({ read: () => plan, startId: part.id, loop: true, volume: 1,
    position: () => {}, done: assert.fail, failed: assert.fail });
  await new Promise(setImmediate);
  for (let i = 1; i < 40; i++) {
    audio.currentTime = i * 2.5;
    audio.tick();
  }
  player.close();
  assert.equal(track, 200);
  assert.equal(bytes, 48_000_000);
  assert.equal(audio.allocations, 15);
  assert.equal([...buffers].reduce((sum, buffer) => sum + buffer.samples.byteLength, 0), 3_600_000);
});

test("a loop reuses its audio after volume and mute edits, but honours changes to the notes and instruments", async (t) => {
  const plan = band();
  plan.bpm = 120;
  const part = plan.parts[0];
  part.bars = [["C"]];
  const audio = fakeAudio(t);
  const player = playBand({ read: () => plan, startId: part.id, loop: true, volume: 1,
    position: () => {}, done: assert.fail, failed: assert.fail });
  await new Promise(setImmediate);
  const next = (allocations) => {
    const played = [];
    audio.inspect = (buffer) => played.push(buffer.samples);
    audio.currentTime += 2;
    audio.tick();
    assert.equal(audio.allocations, allocations);
    assert.deepEqual(played, renderStems(plan, part, 0));
  };
  assert.equal(audio.allocations, 5);
  part.levels[1] = 15;
  part.on[0] = false;
  player.mix();
  next(5);
  part.guitar = "pick";
  next(10);
  part.rows[4] = "20202202";
  next(15);
  part.bars[0] = ["C/E"];
  next(20);
  part.bars[0] = ["C"];
  next(20);
  part.bass = "octave";
  next(25);
  part.swing = 61;
  next(30);
  assert.equal(audio.scheduled.length, 40); // New one-shot nodes each time.
  player.close();
});

test("the playback cache evicts the least recently used bars when the sample budget is full", async (t) => {
  const plan = band();
  plan.bpm = 45; // 2,560,000 bytes per 4/4 bar. Four fit in 10 MiB.
  const part = plan.parts[0];
  part.bars = ["A", "B", "C", "D", "A", "E", "B", "A"].map((name) => [name]);
  const audio = fakeAudio(t);
  const player = playBand({ read: () => plan, startId: part.id, volume: 1,
    position: () => {}, done: assert.fail, failed: assert.fail });
  await new Promise(setImmediate);
  const expected = [5, 10, 15, 20, 20, 25, 30, 30];
  for (let i = 1; i < expected.length; i++) {
    audio.currentTime = i * 240 / 45;
    audio.tick();
    assert.equal(audio.allocations, expected[i]);
  }
  player.close();
});

test("a missing selected speaker cannot play through the default output", async (t) => {
  const plan = band();
  const audio = fakeAudio(t, async (id) => { assert.equal(id, "go-piano"); throw Error("offline"); });
  let message;
  playBand({ read: () => plan, startId: plan.parts[0].id, volume: 0.6, sink: "go-piano", failed: (reason) => { message = reason; } });
  await new Promise(setImmediate);
  assert.equal(message, "sink");
  assert.deepEqual(audio.scheduled, []);
  assert.equal(audio.closed, 1);
});

test("Stop cancels even a pending speaker selection", async (t) => {
  const plan = band();
  let resolve;
  const audio = fakeAudio(t, () => new Promise((ok) => { resolve = ok; }));
  const player = playBand({ read: () => plan, startId: plan.parts[0].id, volume: 0.6, loop: true, sink: "go-piano", failed: assert.fail });
  player.close();
  resolve();
  await new Promise(setImmediate);
  assert.equal(audio.closed, 1);
  assert.deepEqual(audio.scheduled, []);
});


test("all five instruments can be accented at maximum channel volume without clipping", () => {
  for (const pattern of PATTERNS) {
    const plan = band(pattern);
    const part = { ...plan.parts[0], levels: Array(5).fill(100), rows: Array(7).fill("2".repeat(pattern.rows[0].length)) };
    for (const bpm of [45, 80, 130, 200]) {
      const mix = mixBar(renderStems({ ...plan, bpm }, part, 1), part);
      assert.ok(mix.every((value) => Math.abs(value) < 1));
    }
  }
});


test("WebKit resuming an already closed A/B context cannot revive its output", () => {
  const context = new EventTarget();
  let audible = true, closes = 0;
  context.close = async () => { context.state = "closed"; closes++; };
  retirePlayback(context, { disconnect() { audible = false; } });
  assert.equal(closes, 1);
  assert.equal(audible, false);
  context.dispatchEvent(new Event("statechange"));
  assert.equal(closes, 1);
  context.state = "running";
  context.dispatchEvent(new Event("statechange"));
  assert.equal(context.state, "closed");
  assert.equal(closes, 2);
});
