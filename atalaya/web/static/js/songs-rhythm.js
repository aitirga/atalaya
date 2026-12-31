// A small, local drum machine for the stand. Preview and export share the same PCM.
// One cell per eighth note. In 6/8 a tap is a dotted quarter (two pulses per bar), in 5/8 an eighth.
import { wav } from "./recorder.js";
import { MAX_BPM, MIN_BPM } from "./songs-pulse.js";
import { monitor } from "./songs-volume.js";
import { METERS, STYLES } from "./songs-styles.js";

export const PATTERNS = STYLES.map(({ id, name, meter, rows, swing, kit }) => ({ id, name, meter, rows, swing, kit }));
export const DRUMS = ["Bombo", "Caja", "Charles"];
export const RATE = 24000;
export const division = ({ meter }) => METERS[meter].group;
export const beats = ({ meter }) => METERS[meter].pulses;
// The second eighth moves towards the end of the pulse. Beat markers,
// chord boundaries, count-in and the length of the bar stay on the clock.
// In 5/8 the pairs begin on the second and the fourth eighth.
export const swungStep = (step, swing = 50, meter = "4/4") =>
  (meter === "5/8" ? step === 2 || step === 4 : step % 2 === 1) ? step + (swing - 50) / 50 : step;

export function editHit(pattern, row, step) {
  const rows = [...pattern.rows];
  const cells = [...rows[row]];
  cells[step] = String((Number(cells[step]) + 1) % 3);
  rows[row] = cells.join("");
  return { ...pattern, rows };
}

// Short percussive envelopes. Deterministic noise keeps the downloaded loop identical to the preview.
// The low ones stay under 95 Hz and the metal over 2 kHz: neither is a note for the ear that follows the chords.
const HITS = {
  drums: [
    [0.36, ({ t, noise }) => 0.62 * Math.sin(2 * Math.PI * (59 * t + 2.8 * (1 - Math.exp(-42 * t)))) * Math.exp(-16 * t) + 0.12 * noise * Math.exp(-180 * t)],
    [0.24, ({ t, noise, wave }) => 0.28 * wave(184) * Math.exp(-39 * t) + 0.41 * noise * Math.exp(-23 * t)],
    [0.11, ({ t, high }) => 0.31 * high * Math.exp(-51 * t)],
  ],
  // A danbolin, a hand on the skin that also shakes the jingles, and the jingles alone.
  pandero: [
    [0.34, ({ t, noise }) => 0.6 * Math.sin(2 * Math.PI * (76 * t + 1.5 * (1 - Math.exp(-55 * t)))) * Math.exp(-15 * t) + 0.16 * noise * Math.exp(-120 * t)],
    [0.2, ({ t, noise, high, wave }) => 0.2 * wave(163) * Math.exp(-46 * t) + 0.34 * noise * Math.exp(-62 * t) + jingle(t, high, wave, 24)],
    [0.16, ({ t, high, wave }) => 0.8 * jingle(t, high, wave, 30)],
  ],
  // A felt drum, a brush, and small bells that go on ringing in three close knocks.
  bells: [
    [0.42, ({ t }) => 0.5 * Math.sin(2 * Math.PI * (56 * t + 1.1 * (1 - Math.exp(-30 * t)))) * Math.exp(-11 * t)],
    [0.26, ({ t, high }) => 0.3 * high * Math.exp(-17 * t) * Math.min(1, t * 90)],
    [0.34, ({ t, high, wave }) => [0, 0.021, 0.047].reduce((sum, at, i) => t < at ? sum : sum +
      [0.085, 0.06, 0.045][i] * Math.exp(-13 * (t - at)) * (wave(3270) + 0.8 * wave(4410) + 0.7 * wave(5830) + 0.5 * wave(7690)), 0) + 0.05 * high * Math.exp(-60 * t)],
  ],
};
const jingle = (t, high, wave, fade) => Math.exp(-fade * t) *
  (0.17 * high + 0.05 * (wave(5210) + wave(6740) + 0.8 * wave(8130) + 0.6 * wave(9870)));

function strike(seconds, sound) {
  let seed = 127, last = 0;
  return Float32Array.from({ length: Math.round(seconds * RATE) }, (_, i) => {
    const t = i / RATE;
    const noise = (seed = seed * 16807 % 2147483647) / 1073741824 - 1;
    const high = (noise - last) * 0.5;
    last = noise;
    return Math.min(1, t * 850, (seconds - t) * 250) * sound({ t, noise, high, wave: (hz) => Math.sin(2 * Math.PI * hz * t) });
  });
}

const kits = new Map();
/** The three sounds of a kit, each struck once: [low, high, what rings]. */
export function strikes(kit = "drums") {
  if (!kits.has(kit)) kits.set(kit, (HITS[kit] ?? HITS.drums).map((one) => strike(...one)));
  return kits.get(kit);
}

export function renderBar(pattern, bpm, countIn = false) {
  if (!Number.isFinite(bpm) || bpm < MIN_BPM || bpm > MAX_BPM) throw new RangeError("Tempo");
  const samples = new Float32Array(Math.round(RATE * beats(pattern) * 60 / bpm));
  const kit = strikes(countIn ? "drums" : pattern.kit); // a count is always the same clear click
  for (const [drum, row] of pattern.rows.entries()) {
    for (let step = 0; step < row.length; step++) {
      const count = drum === 2 && step % division(pattern) === 0 ? (step ? 1 : 2) : 0;
      const hit = countIn ? count : Number(row[step]);
      if (!hit) continue;
      const start = Math.round(samples.length * (countIn ? step : swungStep(step, pattern.swing, pattern.meter)) / row.length);
      const sound = kit[drum];
      // Carry tails across the seam, even for a short last subdivision.
      for (let i = 0; i < sound.length; i++) samples[(start + i) % samples.length] += sound[i] * (hit === 2 ? 1 : 0.6);
    }
  }
  for (let i = 0; i < samples.length; i++) samples[i] = Math.tanh(samples[i]);
  return samples;
}

export function exportRhythm(pattern, bpm, bars) {
  if (![1, 8, 32, 64].includes(bars)) throw new RangeError("Compases");
  const bar = renderBar(pattern, bpm);
  const samples = new Float32Array(bar.length * bars);
  for (let i = 0; i < bars; i++) samples.set(bar, i * bar.length);
  return wav(samples, 1, RATE);
}

// When switching A/B rapidly, WebKit can deliver a late "running" state even after close()
// has resolved. A retired context must stay silent and release the device, including then.
export function retirePlayback(context, master) {
  master.disconnect?.();
  const close = () => context.close().catch(() => {});
  const changed = () => {
    if (context.state === "running") close();
  };
  context.addEventListener?.("statechange", changed);
  close();
}

// Start on a user gesture. The audio clock runs the loop, even if the UI is busy.
// Returning immediately also lets Stop cancel an outstanding resume on mobile.
export function playRhythm({ pattern, bpm, volume, countIn, sink = "" }, failed) {
  // On iOS keep the stand's play-and-record session if it already has the microphone.
  const session = globalThis.navigator?.audioSession;
  const previous = session?.type;
  const context = new AudioContext();
  const { input: master, volume: setVolume } = monitor(context, volume);
  let closed = false;
  const close = () => {
    if (closed) return;
    closed = true;
    retirePlayback(context, master);
    if (previous === "auto" && session.type === "playback") session.type = previous;
  };
  const play = (samples, start, loop) => {
    const source = context.createBufferSource();
    source.buffer = context.createBuffer(1, samples.length, RATE);
    source.buffer.copyToChannel(samples, 0);
    source.loop = loop;
    source.connect(master);
    source.start(start);
  };
  try {
    if (previous === "auto") session.type = "playback";
    const resume = context.resume();
    const bar = renderBar(pattern, bpm);
    const count = countIn && renderBar(pattern, bpm, true);
    let first = Infinity;
    const queue = () => {
      if (closed) return;
      const start = context.currentTime + 0.05;
      first = start + (count ? count.length / RATE : 0);
      if (count) play(count, start, false);
      play(bar, first, true);
    };
    const stop = () => { if (!closed) { close(); failed(); } };
    if (sink) Promise.all([resume, context.setSinkId(sink)]).then(queue).catch(stop);
    else { queue(); resume.catch(stop); }
    return {
      close,
      volume: setVolume,
      step: () => Math.floor((context.currentTime - first) * RATE / bar.length * pattern.rows[0].length) % pattern.rows[0].length,
    };
  } catch (error) {
    close();
    throw error;
  }
}
