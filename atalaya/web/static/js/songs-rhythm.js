// A small, local drum machine for the stand. Preview and export share the same PCM.
// One cell per eighth note. In 6/8 a tap is a dotted quarter (two pulses per bar).
import { wav } from "./recorder.js";
import { MAX_BPM, MIN_BPM } from "./songs-pulse.js";

export const PATTERNS = [
  { name: "Pop", meter: "4/4", rows: ["20000100", "00100010", "21112111"] },
  { name: "Balada", meter: "4/4", rows: ["20001000", "00002000", "10110101"] },
  { name: "Vals", meter: "3/4", rows: ["200000", "001010", "201010"] },
  { name: "Balanceo", meter: "6/8", rows: ["200001", "000200", "211211"] },
];
export const DRUMS = ["Bombo", "Caja", "Charles"];
export const RATE = 24000;
export const division = (pattern) => pattern.meter === "6/8" ? 3 : 2;
export const beats = (pattern) => pattern.rows[0].length / division(pattern);

export function editHit(pattern, row, step) {
  const rows = [...pattern.rows];
  const cells = [...rows[row]];
  cells[step] = String((Number(cells[step]) + 1) % 3);
  rows[row] = cells.join("");
  return { ...pattern, rows };
}

// Short percussive envelopes. Deterministic noise keeps the downloaded loop identical to the preview.
function strike(drum, seconds) {
  let seed = 127, last = 0;
  return Float32Array.from({ length: Math.round(seconds * RATE) }, (_, i) => {
    const t = i / RATE;
    const noise = (seed = seed * 16807 % 2147483647) / 1073741824 - 1;
    const high = (noise - last) * 0.5;
    last = noise;
    const env = Math.min(1, t * 850, (seconds - t) * 250);
    const wave = (hz) => Math.sin(2 * Math.PI * hz * t);
    if (drum === 0) {
      const phase = 2 * Math.PI * (59 * t + 2.8 * (1 - Math.exp(-42 * t)));
      return env * (0.62 * Math.sin(phase) * Math.exp(-16 * t) + 0.12 * noise * Math.exp(-180 * t));
    }
    if (drum === 1) return env * (0.28 * wave(184) * Math.exp(-39 * t) + 0.41 * noise * Math.exp(-23 * t));
    return env * 0.31 * high * Math.exp(-51 * t);
  });
}

const kit = [strike(0, 0.36), strike(1, 0.24), strike(2, 0.11)];
export function renderBar(pattern, bpm, countIn = false) {
  if (!Number.isFinite(bpm) || bpm < MIN_BPM || bpm > MAX_BPM) throw new RangeError("Tempo");
  const samples = new Float32Array(Math.round(RATE * beats(pattern) * 60 / bpm));
  for (const [drum, row] of pattern.rows.entries()) {
    for (let step = 0; step < row.length; step++) {
      const count = drum === 2 && step % division(pattern) === 0 ? (step ? 1 : 2) : 0;
      const hit = countIn ? count : Number(row[step]);
      if (!hit) continue;
      const start = Math.round(samples.length * step / row.length);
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
  const master = context.createGain();
  master.gain.value = volume;
  master.connect(context.destination);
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
      volume: (level) => master.gain.setTargetAtTime(level, context.currentTime, 0.015),
      step: () => Math.floor((context.currentTime - first) * RATE / bar.length * pattern.rows[0].length) % pattern.rows[0].length,
    };
  } catch (error) {
    close();
    throw error;
  }
}
