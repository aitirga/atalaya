// Reproducible microphone test without a microphone, household data or a live server.
// A diagnostic sequence of isolated chords. Resample the same piano notes as chord-sound.js.
import { execFileSync } from "node:child_process";
import { Ear, Follower, HOP, scoreOf } from "../atalaya/web/static/js/songs-ear.js";
import { Place } from "../atalaya/web/static/js/songs-place.js";
import { Pulse } from "../atalaya/web/static/js/songs-pulse.js";
import { PATTERNS, RATE, renderBar } from "../atalaya/web/static/js/songs-rhythm.js";
import { notesOf } from "../atalaya/web/static/songbook/model.js";

const rate = 16000;
const bank = Array.from({ length: 16 }, (_, i) => {
  const name = ["C", "Ds", "Fs", "A"][i % 4] + (2 + Math.floor(i / 4));
  const path = `atalaya/web/static/sounds/piano/${name}.mp3`;
  const raw = execFileSync("ffmpeg", ["-v", "error", "-i", path, "-ac", "1", "-ar", String(rate), "-f", "f32le", "-"], { maxBuffer: 4000000 });
  return new Float32Array(raw.buffer, raw.byteOffset, raw.byteLength / 4);
});

const score = scoreOf({
  sections: ["C Am G F", "Dm Bb F G", "Am E D G", "F Dm G7 C", "Bb Cm Eb D", "Em G A7 D"].map((names) => ({
    kind: "verse", lines: names.split(" ").map((name) => ({ text: "", chords: [{ at: 0, name }] })),
  })),
});

function sample(chord, tone, beat) {
  const strikes = notesOf(chord).map((note) => {
    const n = note + tone;
    const i = Math.max(0, Math.min(15, Math.round((n - 36) / 3)));
    return [bank[i], 2 ** ((n - 36 - 3 * i) / 12)];
  });
  return Float32Array.from({ length: Math.round(beat * rate) }, (_, k) =>
    strikes.reduce((sum, [x, v]) => sum + x[Math.floor(k * v)], 0) * 0.35);
}

// First of eight consecutive frames within a line. Each follower hears
// the same frames, including the introduction before a skipped passage.
function timeToLock() {
  let consecutive = 0, seconds = null;
  return (error, elapsed) => {
    consecutive = error < 4 ? consecutive + 1 : 0;
    if (consecutive === 8 && seconds === null) seconds = +(elapsed / rate - 7 * HOP).toFixed(2);
    return seconds;
  };
}

function measure(bpm, tone, noise, from, backing = false, before = 0) {
  const beat = 60 / bpm;
  const samplesPerBeat = Math.round(beat * rate);
  const pulse = new Pulse(rate);
  const drums = backing && renderBar(PATTERNS[0], bpm);
  const follower = process.env.BEFORE ? new Follower(score) : new Place(null, { score });
  const control = before ? new Follower(score, { knobs: { ahead: Infinity } }) : null;
  const lock = timeToLock(), normal = timeToLock();
  let seed = 5, inputs = 0, frames = 0, near = 0, line = 0, absolute = 0, normalSec = null, lockSec = null;
  const ear = new Ear(rate, (look) => {
    const at = follower.hear(look);
    const usual = control?.hear(look);
    // For a skip, follow the introduction but only measure after the jump.
    const elapsed = ++inputs * HOP * rate - 1 - before * 4 * samplesPerBeat;
    if (elapsed < 0) return;
    frames++;
    const units = from * 4 + elapsed / samplesPerBeat;
    const error = Math.abs(at.units - units);
    near += error < 4;
    lockSec = lock(error, elapsed);
    if (usual) normalSec = normal(Math.abs(usual.units - units), elapsed);
    line += Math.floor(units / 4) === Math.floor(at.units / 4);
    absolute += error;
  });
  for (const chord of [...score.chords.slice(0, before), ...score.chords.slice(from)]) {
    const raw = sample(chord.name, tone, beat);
    for (let i = 0; i < 4; i++) {
      const samples = raw.map((v, k) => {
        const drum = drums ? drums[Math.floor((k + i * raw.length) * RATE / rate) % drums.length] : 0;
        return v + drum * 0.2 + noise * ((seed = seed * 16807 % 2147483647) / 2147483647 * 2 - 1);
      });
      if (!backing) pulse.hear(samples);
      ear.hear(samples);
    }
  }
  return {
    bpm, tone, noise, before, from, heard: backing ? "fixed" : pulse.bpm, normalSec, lockSec,
    nearPct: Math.round(100 * near / frames), linePct: Math.round(100 * line / frames), meanError: +(absolute / frames).toFixed(2),
  };
}

const trials = [
  [100, 0, 0, 0], [80, 2, 0.028, 0], [130, -2, 0.045, 0],
  [95, 0, 0.02, 8], [110, 3, 0.025, 13], [71, 0, 0.03, 4],
  [100, 0, 0.01, 0, true], [110, 3, 0.025, 13, true],
  [88, 1, 0.018, 10, false, 5], [119, -3, 0.023, 14, false, 5],
  [103, 2, 0.015, 16, true, 6], [145, 0, 0.01, 8, true, 5],
];
const only = process.argv[2]?.split(",").map(Number);
console.table(trials.filter((_, i) => !only || only.includes(i)).map((trial) => measure(...trial)));
