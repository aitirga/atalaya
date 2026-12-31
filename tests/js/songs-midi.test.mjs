import assert from "node:assert/strict";
import test from "node:test";

import { notesOf, readChord, shiftChord } from "../../atalaya/web/static/songbook/model.js";
import { chordOf } from "../../atalaya/web/static/js/songs-chords.js";
import { MidiTake } from "../../atalaya/web/static/js/songs-midi.js";

test("the keyboard and the arrangement agree on roots, qualities, doublings and inversions", () => {
  for (let n = 0; n < 12; n++) {
    for (const q of ["", "m", "7", "maj7", "m7", "m7b5", "dim", "dim7", "aug", "sus2", "sus4", "6", "m6"]) {
      const chord = shiftChord("C", n) + q;
      assert.equal(chordOf(notesOf(chord).reverse()), chord);
      assert.equal(readChord(chord), chord);
    }
  }
  assert.equal(chordOf([60, 67, 52, 72]), "C/E");
  assert.equal(chordOf([60, 72, 67]), null);
  assert.equal(chordOf([60, 61, 62, 63, 64]), null);
  assert.equal(chordOf([63, 67, 70, 72]), "Eb6"); // also Cm7/Eb
});

test("collect a bar only after a complete release, distinguish channels, ignore pedals, limit the take", () => {
  const take = new MidiTake();
  const play = (...data) => take.play(data, 0, "chords", 1);
  assert.equal(play(0xf8), false);
  assert.equal(play(0x90, 60), false);
  assert.equal(play(0xb0, 64, 127), false);
  for (const n of [60, 64, 67]) play(0x91, n, 91);
  assert.equal(play(0x91, 60, 82), false);
  assert.equal(play(0x82, 60, 0), false);
  assert.equal(take.view("4/4").current, "C");
  play(0x92, 60, 82);
  for (const n of [60, 64, 67]) play(0x81, n, 42);
  assert.deepEqual(take.chords, []);
  play(0x92, 60, 0);
  assert.deepEqual(take.chords, ["C"]);
  for (const n of [60, 64, 67]) assert.equal(play(0x91, n, 91), false);
  assert.equal(take.view("4/4").held, 0);
});

test("a disconnect, reset, all notes off or overlapping chords cannot finish a partial chord", () => {
  const take = new MidiTake();
  const play = (...data) => take.play(data, 0, "chords", 64);
  for (const reset of [() => take.pause(), () => play(0xff), () => play(0xb0, 120, 0), () => play(0xb0, 123, 0)]) {
    for (const n of [60, 64, 67]) play(0x90, n, 100);
    reset();
    for (const n of [60, 64, 67]) play(0x80, n, 0);
    assert.deepEqual(take.chords, []);
  }
  play(0x90, 60, 90);
  play(0x90, 64, 90);
  play(0x80, 60, 0);
  play(0x90, 67, 90);
  play(0x80, 64, 0);
  play(0x80, 67, 0);
  assert.equal(take.view("4/4").unknown, true);
  assert.deepEqual(take.chords, []);
});

test("keep the first downbeat across the rolling pulse window, collapse simultaneous notes, resume afresh", () => {
  const take = new MidiTake();
  const hit = (t, velocity) => take.play([0x90, 48, velocity], t, "pulse");
  for (let i = 0; i < 22; i++) {
    hit(i / 2, 45);
    hit(i / 2 + 0.032, i % 4 ? 60 : 110);
    take.play([0x90, 48, 0], i / 2 + 0.24, "pulse");
  }
  const { attacks, bpm, groove } = take.view("4/4");
  assert.equal(attacks, 17);
  assert.equal(bpm, 120);
  assert.equal(groove, "20101010");
  assert.deepEqual(take.chords, []);
  take.pause();
  assert.equal(take.view("4/4").bpm, 120);
  hit(11, 80);
  assert.equal(take.view("4/4").bpm, null);
  for (let i = 0; i < 7; i++) hit(15 + i * 0.75, i % 2 ? 80 : 120);
  assert.equal(take.view("6/8").groove, "200100");
  assert.equal(take.view("6/8").bpm, 80);
  assert.equal(take.view("6/8").attacks, 7);
});
