import assert from "node:assert/strict";
import test from "node:test";

import { Ear, Follower, scoreOf } from "../../atalaya/web/static/js/songs-ear.js";
import { Pulse, gridTempo, tapTempo } from "../../atalaya/web/static/js/songs-pulse.js";
import { PATTERNS, RATE, beats, editHit, exportRhythm, playRhythm, renderBar, strikes } from "../../atalaya/web/static/js/songs-rhythm.js";

test("tap tempo ignores bounce, a missed beat and the previous phrase", () => {
  const taps = [];
  for (const t of [0, 0.015, 0.6, 1.2, 2.4]) tapTempo(taps, t);
  assert.equal(tapTempo(taps, 3), 100);
  assert.equal(tapTempo(taps, 6), null);
  assert.equal(tapTempo(taps, 6.4), null);
  assert.equal(tapTempo(taps, 6.8), 150);
});

test("jitter, an omitted attack and a stray knock don't displace a grid", () => {
  const hits = [0, 0.51, 0.992, 1.48, 1.75, 2.5, 3.01, 3.5, 4].map((time) => ({ time, strength: 1 }));
  assert.ok(Math.abs(gridTempo(hits) - 120) <= 1);
  assert.equal(gridTempo(hits.slice(0, 4)), null);
});

test("pulse from actual sample chunks, including softer subdivisions and a sustained note", () => {
  for (const [rate, bpm] of [[16000, 45], [24000, 72], [44100, 113], [48000, 165], [48000, 200]]) {
    const pulse = new Pulse(rate);
    const interval = 60 / bpm;
    const samples = Float32Array.from({ length: Math.round(rate * interval * 9) }, (_, i) => {
      const t = i / rate;
      return 0.02 * Math.sin(2 * Math.PI * 131 * t)
        + 0.09 * Math.sin(2 * Math.PI * 261 * t) * Math.exp(-7 * (t % interval))
        + 0.03 * Math.sin(2 * Math.PI * 400 * t) * Math.exp(-30 * (t % (interval / 2)));
    });
    for (let i = 0; i < samples.length; i += 2048) pulse.hear(samples.subarray(i, i + 2048));
    assert.ok(Math.abs(pulse.bpm - bpm) <= 2, `${rate} Hz, ${bpm} → ${pulse.bpm}`);
    assert.equal(pulse.hear(new Float32Array(2 * rate)), null);
    assert.ok(pulse.hits.length === 0);
  }
});

test("white noise, silence and percussion alone cannot move the lyrics", () => {
  const score = scoreOf({ sections: [{ kind: "verse", lines: ["Am", "G", "F", "Em", "C", "Dm"].map((name) => ({ text: "", chords: [{ name, at: 0 }] })) }] });
  const follower = new Follower(score);
  const position = follower.at.units;
  const pulse = new Pulse(RATE);
  const ear = new Ear(RATE, (look) => follower.hear(look));
  let seed = 41;
  const noise = Float32Array.from({ length: RATE * 3 }, () => 0.03 * ((seed = seed * 16807 % 2147483647) / 1073741824 - 1));
  assert.equal(pulse.hear(noise), null);
  ear.hear(noise);
  ear.hear(new Float32Array(RATE));
  for (const pattern of PATTERNS) ear.hear(renderBar(pattern, 120));
  assert.equal(follower.at.units, position);
});

test("each meter exports the same exact, non-clipping PCM bar as the loop, without a count-in", async () => {
  assert.equal(PATTERNS[0].meter, "4/4"); // what a new song starts with
  assert.equal(new Set(PATTERNS.map((pattern) => pattern.name)).size, PATTERNS.length);
  for (const pattern of PATTERNS) {
    assert.equal(beats(pattern), { "2/4": 2, "3/4": 3, "4/4": 4, "6/8": 2, "5/8": 5 }[pattern.meter]);
    const bar = renderBar(pattern, 117);
    assert.equal(bar.length, Math.round(RATE * beats(pattern) * 60 / 117));
    assert.ok(bar.some((value) => value > 0.2));
    assert.ok(bar.every((value) => Math.abs(value) < 1));
    const blob = exportRhythm(pattern, 117, 8);
    assert.equal(blob.type, "audio/wav");
    const bytes = Buffer.from(await blob.arrayBuffer());
    assert.equal(bytes.toString("ascii", 0, 4), "RIFF");
    assert.equal(bytes.toString("ascii", 8, 12), "WAVE");
    assert.equal(bytes.readUInt16LE(22), 1);
    assert.equal(bytes.readUInt32LE(24), RATE);
    assert.equal(bytes.readUInt16LE(34), 16);
    assert.equal(bytes.readUInt32LE(40), bar.length * 2 * 8);
    const pcm = bytes.subarray(44);
    assert.deepEqual(pcm.subarray(0, bar.length * 2), pcm.subarray(-bar.length * 2));
    for (let i = 0; i < bar.length; i++) assert.ok(Math.abs(pcm.readInt16LE(i * 2) / 32768 - bar[i]) < 2 / 32768);
  }
  assert.throws(() => exportRhythm(PATTERNS[0], 0, 8), RangeError);
  assert.throws(() => exportRhythm(PATTERNS[0], 100, Infinity), RangeError);
});

test("a drum kit, a pandero and bells sound different, end in silence and never clip", () => {
  const all = ["drums", "pandero", "bells"].map(strikes);
  assert.equal(strikes("drums"), strikes());
  assert.equal(strikes("unknown")[0].length, strikes()[0].length);
  for (const sounds of all) {
    assert.equal(sounds.length, 3);
    for (const sound of sounds) {
      assert.ok(sound instanceof Float32Array && sound.length < RATE / 2);
      const peak = sound.reduce((max, value) => Math.max(max, Math.abs(value)), 0);
      assert.ok(peak > 0.1 && peak < 0.95, `${peak}`);
      assert.ok(Math.abs(sound.at(-1)) < 0.01);
    }
  }
  const bar = (kit) => renderBar({ meter: "2/4", rows: ["2010", "0101", "1111"], kit }, 110);
  assert.notDeepEqual(bar("drums"), bar("pandero"));
  assert.notDeepEqual(bar("pandero"), bar("bells"));
  assert.deepEqual(bar("drums"), bar(undefined));
});

test("edits cycle through three intensities and leave the preset alone", () => {
  const original = PATTERNS[0];
  let edited = original;
  for (const hit of ["1", "2", "0"]) {
    edited = editHit(edited, 1, 0);
    assert.equal(edited.rows[1][0], hit);
    assert.equal(original.rows[1][0], "0");
  }
  assert.deepEqual(edited, original);
});

test("audio clock starts the loop after one count-in, stop releases the context once", (t) => {
  const scheduled = [];
  let closed = 0;
  globalThis.AudioContext = class {
    currentTime = 1;
    resume() { return Promise.resolve(); }
    close() { closed++; return Promise.resolve(); }
    createGain() { return { gain: {}, connect() {} }; }
    createWaveShaper() { return { connect() {} }; }
    createBuffer() { return { copyToChannel() {} }; }
    createBufferSource() { return { connect() {}, start(at) { scheduled.push([this.loop, at]); } }; }
  };
  t.after(() => { delete globalThis.AudioContext; });
  const player = playRhythm({ pattern: PATTERNS.find((one) => one.meter === "3/4"), bpm: 120, volume: 0.4, countIn: true }, assert.fail);
  assert.deepEqual(scheduled, [[false, 1.05], [true, 2.55]]);
  player.close();
  player.close();
  assert.equal(closed, 1);
});
