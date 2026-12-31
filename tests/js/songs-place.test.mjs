import assert from "node:assert/strict";
import { test } from "node:test";
import { Conductor } from "../../atalaya/web/static/js/songs-conductor.js";
import { HOP } from "../../atalaya/web/static/js/songs-ear.js";
import { Keys } from "../../atalaya/web/static/js/songs-keys.js";
import { sheetCues } from "../../atalaya/web/static/js/songs-arrangement.js";
import { Place } from "../../atalaya/web/static/js/songs-place.js";
import { notesOf, unfolded } from "../../atalaya/web/static/songbook/model.js";

const line = (text, ...chords) => ({ text, chords: chords.map(([at, name]) => ({ at, name })) });
const verse = { kind: "verse", lines: [line("bat bi hiru lau", [0, "C"], [8, "Am"]), line("bost sei zazpi", [0, "F"], [5, "G"])] };
const chorus = { kind: "chorus", lines: [line("leloa kantari gaude", [0, "Dm"], [6, "Bb"]), line("gau osoan zehar", [0, "Gm"], [4, "A7"])] };
const song = { id: "a", sections: [verse, chorus, { ...verse, lines: verse.lines.map((one) => ({ ...one })) }] };

/** Chords played one after another, `beat` seconds each; what the sheet shows at the end of each. */
function playing(place, keys, names, from = 0, beat = 1.6) {
  let time = from;
  return names.map((name) => {
    const notes = notesOf(name);
    for (const note of notes) keys.play([0x90, note, 80], time);
    for (let left = beat; left > 0; left -= HOP) place.hear(keys.look(time += HOP));
    for (const note of notes) keys.play([0x80, note, 0], time);
    return place.at.section;
  });
}

test("the part shown is the one played, also after going back to it", () => {
  const place = new Place(song), keys = new Keys();
  const shown = playing(place, keys, ["C", "Am", "F", "G", "Dm", "Bb", "Gm", "A7"]);
  assert.equal(shown[3], 0);
  assert.equal(shown[7], 1);
  const again = playing(place, keys, ["Dm", "Bb", "Gm", "A7"], 20);
  assert.equal(again[3], 1);
});

test("a chord that is not in the song does not send the sheet to another part", () => {
  const place = new Place(song), keys = new Keys();
  assert.deepEqual(playing(place, keys, ["C", "Am", "E", "G"]), [0, 0, 0, 0]);
});

test("in another tone, it is the same song", () => {
  const place = new Place(song), keys = new Keys();
  const shown = playing(place, keys, ["D", "Bm", "G", "A", "Em", "C", "Am", "B7"]);
  assert.equal(shown[7], 1);
  assert.equal(place.at.tone, 2);
});

const four = (last) => ({ id: "b", sections: [
  { kind: "verse", lines: [line("bat bi hiru lau", [0, "C"], [8, "Am"]), line("bost sei zazpi", [0, "F"], [5, "G"]), line("zortzi bederatzi", [0, "Dm"], [7, "E"]), line(`hamar hamaika${last}`, [0, "Bb"], [6, "D"])] },
  { kind: "chorus", lines: [line("leloa kantari gaude", [0, "Gm"], [6, "A7"]), line("gau osoan zehar", [0, "Eb"], [4, "B7"])] },
] });
const linesOf = (place, keys, names, from) => { let time = from; return names.map((name) => { playing(place, keys, [name], time); time += 1.6; return `${place.at.section}.${place.at.line}`; }); };

test("the last lines taken again, though the sheet does not say so: it goes up with them, and then on", () => {
  const place = new Place(four("")), keys = new Keys();
  linesOf(place, keys, ["C", "Am", "F", "G", "Dm", "E", "Bb", "D"], 0);
  assert.deepEqual(linesOf(place, keys, ["Dm", "E", "Bb", "D"], 12.8).slice(1), ["0.2", "0.3", "0.3"]);
  assert.deepEqual(linesOf(place, keys, ["Gm", "A7", "Eb", "B7"], 19.2).slice(1), ["1.0", "1.1", "1.1"]);
});

test("a «(bis)» of the sheet is waited for in its own lines, and may be left out", () => {
  const place = new Place(four(" (bis)")), keys = new Keys(), first = ["C", "Am", "F", "G", "Dm", "E", "Bb", "D"];
  assert.equal(place.score.lines.length, 8);
  linesOf(place, keys, first, 0);
  assert.deepEqual(linesOf(place, keys, ["Dm", "E", "Bb", "D"], 12.8), ["0.4", "0.4", "0.5", "0.5"]);
  const other = new Place(four(" (bis)")), more = new Keys();
  linesOf(other, more, first, 0);
  assert.deepEqual(linesOf(other, more, ["Gm", "A7", "Eb"], 12.8).slice(1), ["1.0", "1.1"]);
});

test("nobody plays: it stays where it is", () => {
  const place = new Place(song), keys = new Keys();
  playing(place, keys, ["C", "Am", "F", "G", "Dm", "Bb"]);
  for (let i = 0; i < 300; i++) place.hear(keys.look(12 + i * HOP));
  assert.equal(place.at.section, 1);
});

test("how long a chord lasts is learnt in one verse for the next", () => {
  const place = new Place(song), keys = new Keys();
  let time = 0;
  for (let i = 0; i < 2; i++) for (const [name, beat] of [["C", 1.2], ["Am", 1.2], ["F", 6], ["G", 1.2], ["Dm", 1.2], ["Bb", 1.2], ["Gm", 1.2], ["A7", 1.2]]) {
    playing(place, keys, [name], time, beat);
    time += beat;
  }
  assert.ok(place.long[2] > 1.5 * place.long[1], `${place.long}`);
  assert.equal(place.long[2], place.long[10], "and in the verse that is the same");
});

test("fingers together are one attack, and the pedal keeps what was let go", () => {
  const keys = new Keys();
  assert.ok(keys.play([0x90, 48, 90], 1));
  assert.equal(keys.play([0x90, 64, 70], 1.02), null);
  assert.ok(keys.play([0x90, 67, 70], 1.4));
  keys.play([0xb0, 64, 127], 1.5);
  keys.play([0x80, 48, 0], 1.6);
  assert.ok(keys.look(2.4).notes[0] > 0.2);
  keys.play([0xb0, 64, 0], 2.5);
  assert.ok(keys.look(5).notes[0] < 0.05);
});

test("the band goes with the piano: faster when it hurries, and later when it waits", () => {
  const conductor = new Conductor();
  const beats = (bpm, from, count) => { for (let i = 0; i < count; i++) conductor.strike({ time: from + i * 60 / bpm, strength: 0.7 }); };
  beats(108, 0, 14);
  const bar = { at: 60 / 108 * 8, seconds: 2.4, beats: 4, bpm: 100 };
  const next = conductor.next(bar, 100);
  assert.ok(next > 101 && next <= 107, `${next}`);
  const late = new Conductor();
  for (let i = 0; i < 12; i++) late.strike({ time: i * 0.6 + 0.06, strength: 0.7 });
  const slower = late.next({ at: 4.8, seconds: 2.4, beats: 4, bpm: 100 }, 100);
  assert.ok(slower < 100 && slower >= 93, `${slower}`);
  assert.equal(new Conductor().next({ at: 0, seconds: 2.4, beats: 4, bpm: 100 }, 100), 100);
});

test("a part without chords takes those of the same words, or of the same tune", () => {
  const empty = (section, words) => ({ kind: section.kind, lines: section.lines.map((one, i) => line(words?.[i] ?? one.text)) });
  const { sections } = unfolded({ sections: [verse, empty(chorus), empty(verse, ["lau hiru bi bat", "zazpi sei bost"]), chorus] });
  assert.deepEqual(sections[1].lines.map((one) => one.chords.map((chord) => chord.name)), [["Dm", "Bb"], ["Gm", "A7"]]);
  assert.equal(sections[1].lent, 3);
  assert.deepEqual(sections[2].lines.flatMap((one) => one.chords.map((chord) => chord.name)), ["C", "Am", "F", "G"]);
});

test("a chord changed while it is played does not make it start again: it knows where it is, the tone and how it is played", () => {
  const place = new Place(song), keys = new Keys();
  playing(place, keys, ["D", "Bm", "G", "A", "Em", "C"]); // two semitones up
  assert.equal(place.at.section, 1);
  const lines = chorus.lines.map((one) => ({ ...one }));
  lines[0] = line("leloa kantari gaude", [0, "Dm"], [6, "Bb"], [14, "C7"]);
  const edited = new Place({ ...song, sections: [verse, { ...chorus, lines }, song.sections[2]] });
  edited.goOn(place);
  assert.equal(`${edited.at.section}.${edited.at.line}`, "1.0");
  assert.equal(edited.at.tone, 2);
  assert.equal(edited.unit, place.unit);
  const learnt = place.names.filter((_, n) => place.shapes[n].seen);
  assert.ok(learnt.length > 1);
  for (const name of learnt) assert.equal(edited.shapes[edited.names.indexOf(name)].seen, place.shapes[place.names.indexOf(name)].seen, name);
  assert.deepEqual(playing(edited, keys, ["D7", "Am", "B7"], 10), [1, 1, 1]);
});

test("the chord being played gets another name: what is in its place is what is played", () => {
  const place = new Place(song), keys = new Keys();
  playing(place, keys, ["C", "Am", "F", "G", "Dm", "Bb"]);
  const lines = [line("leloa kantari gaude", [0, "Dm"], [6, "Bbmaj7"]), chorus.lines[1]];
  const edited = new Place({ ...song, sections: [verse, { ...chorus, lines }, song.sections[2]] });
  edited.goOn(place);
  assert.equal(edited.at.name, "Bbmaj7");
  assert.equal(edited.at.section, 1);
});

test("something apart is not waited for: the follower goes from the verse to the chorus, and the band has no bars for it", () => {
  const phrase = { kind: "extra", lines: [line("eta orain denok batera", [0, "E"], [9, "B7"])] };
  const place = new Place({ ...song, sections: [verse, phrase, chorus] }), keys = new Keys();
  assert.ok(place.score.lines.every((one) => one.section !== 1));
  assert.deepEqual(playing(place, keys, ["C", "Am", "F", "G", "Dm", "Bb", "Gm", "A7"]).slice(-2), [2, 2]);
  assert.deepEqual(sheetCues({ ...song, sections: [verse, phrase, chorus] }).parts.map((part) => part.section), [0, 2]);
});
