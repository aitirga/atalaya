import assert from "node:assert/strict";
import { test } from "node:test";

const { Ear, Follower, HOP, scoreOf } = await import("../../atalaya/web/static/js/songs-ear.js");
const { beginning, lineAt } = await import("../../atalaya/web/static/js/songs-listen.js");
const { notesOf } = await import("../../atalaya/web/static/songbook/model.js");

const line = (text, ...chords) => ({ text, chords: chords.map(([at, name]) => ({ at, name })) });
const verse = { kind: "verse", lines: [line("Bat bi hiru lau bost sei", [0, "C"], [12, "G7"]), line("zazpi zortzi bederatzi", [0, "Am"], [13, "F"])] };
const chorus = { kind: "chorus", lines: [line("Hamar hamaika hamabi", [0, "Dm"], [12, "G7"]), line("hamahiru hamalau", [0, "Em"], [9, "A7"])] };
const song = { sections: [verse, chorus, { ...verse }, { kind: "chorus", lines: [] }] };

/** What the ear would say of a chord, played `tone` semitones away. */
const look = (name, tone = 0) => {
  const [notes, bass] = [new Float32Array(12), new Float32Array(12)];
  for (const note of notesOf(name)) notes[(note + tone + 12) % 12] += 1;
  bass[(notesOf(name)[0] + tone + 12) % 12] = 1;
  return { notes, bass, loud: 0.1 };
};

/** Play from a place to another in `seconds`; `seen` is told where it is said to be and where it is. */
function play(follower, score, { from = 0, to = score.units, seconds, tone = 0, seen = () => {} }) {
  for (let time = 0; time < seconds; time += HOP) {
    const units = from + ((to - from) * time) / seconds;
    const chord = score.chords.findLast((one) => one.from <= units) || score.chords[0];
    seen(follower.hear(look(chord.name, tone)), units);
  }
}

test("a song becomes time: its lines, what is only named written out, and each chord until the next", () => {
  const score = scoreOf(song);
  assert.deepEqual(score.lines.map((one) => [one.section, one.line]), [[0, 0], [0, 1], [1, 0], [1, 1], [2, 0], [2, 1], [3, 0], [3, 1]]);
  assert.equal(score.starts.length, 4);
  score.chords.forEach((chord, i) => assert.ok(chord.to > chord.from && chord.to === (score.chords[i + 1]?.from ?? score.units)));
  assert.equal(beginning(score, 1), score.starts[1]);
  assert.equal(beginning(score, 9), null);
  assert.deepEqual(lineAt(score, score.starts[1]), { section: 1, line: 0, within: 0 });
  assert.deepEqual(lineAt(score, score.units + 5), { section: 3, line: 1, within: 1 });
});

test("a song with nothing to tell its places apart is not followed", () => {
  assert.equal(scoreOf({ sections: [{ kind: "verse", lines: [line("Bat bi hiru")] }] }), null);
  assert.equal(scoreOf({ sections: [{ kind: "verse", lines: Array.from({ length: 8 }, () => line("Bat bi", [0, "C"])) }] }), null);
});

test("it is followed in any tone, and faster or slower than expected", () => {
  const score = scoreOf(song);
  for (const [tone, seconds] of [[0, 60], [3, 42], [-4, 90]]) {
    let [near, all] = [0, 0];
    const follower = new Follower(score, { seconds: 60 });
    play(follower, score, { seconds, tone, seen: (at, units) => { all += 1; near += Math.abs(at.units - units) < 8; } });
    assert.ok(near / all > 0.9, `${tone} semitones, ${seconds} s: ${near} of ${all}`);
    assert.equal(follower.at.tone, (tone + 12) % 12);
    assert.equal(follower.at.part, 3);
  }
});

test("while nobody plays, it waits", () => {
  const score = scoreOf(song);
  const follower = new Follower(score, { seconds: 60 });
  play(follower, score, { to: score.starts[1] + 6, seconds: 18 });
  const { units, part } = follower.at;
  for (let i = 0; i < 300; i++) follower.hear({ notes: new Float32Array(12), bass: new Float32Array(12), loud: 0 });
  assert.equal(part, 1);
  assert.ok(Math.abs(follower.at.units - units) < 3);
});

test("whoever plays says where they are, and it goes on from there", () => {
  const score = scoreOf(song);
  const follower = new Follower(score, { seconds: 60 });
  play(follower, score, { to: score.starts[1], seconds: 14 });
  follower.stand(score.starts[2]);
  assert.equal(follower.at.part, 2);
  play(follower, score, { from: score.starts[2], to: score.starts[3] - 4, seconds: 12 });
  assert.equal(follower.at.part, 2);
});

test("the ear tells the notes of a chord, at the rate of any microphone", () => {
  for (const rate of [48000, 44100, 24000, 16000]) {
    let last = null;
    const ear = new Ear(rate, (heard) => { last = heard; });
    const notes = [48, 64, 67, 72]; // C, E, G and C
    ear.hear(Float32Array.from({ length: rate }, (_, i) => notes.reduce((sum, note) => sum + 0.1 * Math.sin((2 * Math.PI * 440 * 2 ** ((note - 69) / 12) * i) / rate), 0)));
    const loudest = [...last.notes.keys()].sort((a, b) => last.notes[b] - last.notes[a]).slice(0, 3).sort((a, b) => a - b);
    assert.deepEqual(loudest, [0, 4, 7], `${rate} Hz`);
    assert.equal(last.bass.indexOf(Math.max(...last.bass)), 0);
  }
});

const exercise = scoreOf({
  sections: ["C Am G F", "Dm Bb F G", "Am E D G", "F Dm G7 C", "Bb Cm Eb D", "Em G A7 D"].map((names) => ({
    kind: "verse", lines: names.split(" ").map((name) => line("", [0, name])),
  })),
});

test("acquire a transposed entry mid-verse and recover after skipping straight to another line", () => {
  const score = exercise;
  const follower = new Follower(score);
  play(follower, score, { from: 52, to: 68, seconds: 9.6, tone: 3 });
  assert.ok(Math.abs(follower.at.units - 68) < 4);
  assert.equal(follower.at.tone, 3);
  const other = new Follower(score);
  play(other, score, { to: 24, seconds: 14.4 });
  play(other, score, { from: 56, to: 66, seconds: 6 });
  assert.ok(Math.abs(other.at.units - 66) < 4);
  assert.equal(other.at.part, 4);
  other.stand(8);
  assert.equal(other.at.part, 0);
  assert.ok(Math.abs(other.at.units - 8) < 1);
});

test("a sustained forward entry catches up sooner without moving a repeat or a short interruption", () => {
  const fast = new Follower(exercise);
  const normal = new Follower(exercise, { knobs: { ahead: Infinity } });
  let first = null, previous = null;
  for (let frame = 0; frame < 80; frame++) {
    const units = 36 + frame / 6;
    const input = look(exercise.chords[Math.floor(units / 4)].name, 3);
    if (Math.abs(fast.hear(input).units - units) < 4) first ??= frame;
    if (Math.abs(normal.hear(input).units - units) < 4) previous ??= frame;
  }
  assert.ok(first > 0 && first < previous);
  // Both are now following the same exercise. Moving back to the beginning
  // must still use the usual confirmation delay, even after a silent gap.
  fast.stand(60);
  normal.stand(60);
  for (let frame = 0; frame < 84; frame++) {
    const input = look(exercise.chords[Math.floor(frame / 24)].name, 3);
    if (frame > 20 && frame < 26) input.pitched = false;
    assert.equal(fast.hear(input).units, normal.hear(input).units);
  }
});
