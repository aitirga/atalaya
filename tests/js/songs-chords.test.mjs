import assert from "node:assert/strict";
import { test } from "node:test";

import { chordOf, namesOf } from "../../atalaya/web/static/js/songs-chords.js";
import { readChord } from "../../atalaya/web/static/songbook/model.js";

const NOTES = { C: 0, "C#": 1, D: 2, Eb: 3, E: 4, F: 5, "F#": 6, G: 7, Ab: 8, A: 9, Bb: 10, B: 11 };
/** Keys from the lowest up, each over the one before. */
const keys = (names) => names.split(" ").reduce((out, name) => {
  let key = 36 + NOTES[name];
  while (key <= (out.at(-1) ?? 0)) key += 12;
  return [...out, key];
}, []);

test("what is played is called as a pianist would: tensions, altered, over another bass and with notes left out", () => {
  for (const [played, name] of Object.entries({
    "C E G": "C", "E G C": "C/E", "G C E": "C/G", "C Bb E A": "C13", "C E Bb D G": "C9", "C B E D": "Cmaj9", "C E G B F#": "Cmaj7#11", "C E G A D": "C6/9",
    "C E Bb C#": "C7b9", "G F B Bb": "G7#9", "G F B Eb": "G7#5", "G F B Ab Eb": "G7(b9,b13)", "G F B Ab E": "G13b9", "C E Bb Eb F# Ab": "C7alt", "A G C# F": "A7#5",
    "C Eb G Bb D": "Cm9", "C Eb G Bb F": "Cm11", "C Eb G B": "Cm(maj7)", "D F A B": "Dm6", "B D F A": "Bm7b5", "B D F Ab": "Bdim7",
    "G A C E": "Am/G", "B C E G": "C/B", "F# A D": "D/F#", "F# A C D": "D7/F#", "Bb C E G": "C/Bb",
    "G F A C": "F/G", "G D F A C": "G9sus4", "G C D F": "G7sus4", "C D G": "Csus2", "C E G D": "Cadd9", "C G Bb": "C7",
  })) {
    assert.equal(chordOf(keys(played)), name, played);
    assert.equal(readChord(name), name, "and it can be written");
  }
});

test("a note that fits nowhere does not spoil it: major or minor and the bass say what it is", () => {
  assert.equal(chordOf(keys("C E G C# B")), "Cmaj7");
  assert.match(chordOf(keys("A C E F# B")), /^Am6/);
  assert.match(chordOf(keys("D F A C# E")), /^Dm\(maj7\)/);
});

test("two notes, and a hand laid on the keys, are no chord", () => {
  for (const played of ["C G", "C G C", "C C# D", "C C# D Eb E"]) assert.equal(chordOf(keys(played)), null, played);
});

test("between two names for the same keys, the one the song has; the other is at hand", () => {
  assert.equal(chordOf(keys("C E G A")), "C6");
  assert.equal(chordOf(keys("C E G A"), ["Am7/C", "G"]), "Am7/C");
  assert.ok(namesOf(keys("C E G A")).slice(0, 4).some((one) => one.name === "Am7/C"));
});
