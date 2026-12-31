// The same five stems are used for Web Audio playback and for the downloaded rehearsal.
// No external samples or recordings. Harmony comes only from the chord symbols in this edition.
import { notesOf, splitChord } from "../songbook/model.js";
import { pcm16, wavFile } from "./recorder.js";
import { barCount, practiceFor, pulses } from "./songs-arrangement.js";
import { RATE, renderBar, retirePlayback, swungStep } from "./songs-rhythm.js";
import { drumRows } from "./songs-styles.js";
import { monitor } from "./songs-volume.js";

const SIZE = 4096;
function wave(harmonics) {
  const scale = harmonics.reduce((n, value) => n + value, 0);
  return Float32Array.from({ length: SIZE }, (_, index) => {
    const angle = 2 * Math.PI * index / SIZE;
    return harmonics.reduce((sum, h, k) => sum + h * Math.sin((k + 1) * angle), 0) / scale;
  });
}
const round = wave([1, 0.34, 0.12, 0.05]);
const pluck = wave([1, 0.58, 0.39, 0.14, 0.23, 0.08, 0.12, 0.03]);
const bow = wave([1, 0.52, 0.23, 0.2, 0.09, 0.06, 0.07]);
const soft = wave([1, 0.19, 0.06]);

// Slow, slightly detuned pairs for the sustained sounds. A pluck loses high harmonics first.
function voice(into, note, start, end, track, level) {
  const length = end - start;
  if (length < 2) return;
  const step = SIZE * 440 * 2 ** ((note - 69) / 12) / RATE;
  const table = [null, round, pluck, bow, soft][track];
  const attack = Math.min(length * 0.32, RATE * [0, 0.007, 0.003, 0.095, 0.18][track]);
  const release = Math.min(length * 0.35, RATE * [0, 0.03, 0.04, 0.1, 0.14][track]);
  const decay = Math.exp(-(track === 1 ? 2 : 3.8) / RATE);
  const mellow = Math.exp(-13 / RATE);
  const offset = track === 3 ? 0.0031 : 0.0019;
  let amplitude = level, brightness = 1;
  for (let i = 0; i < length; i++) {
    const phase = i * step;
    const mask = SIZE - 1;
    const raw = table[phase & mask];
    let sample;
    if (track <= 2) {
      sample = raw * brightness + round[phase & mask] * (1 - brightness);
      amplitude *= decay;
      brightness *= mellow;
    } else {
      sample = (raw + table[(phase * (1 + offset)) & mask] + table[(phase * (1 - offset)) & mask]) / 3;
    }
    const edge = Math.min(1, i / attack, (length - 1 - i) / release);
    into[start + i] += sample * amplitude * edge * (2 - edge);
  }
}

// Start every change on the written bass, including inversions. For a moving
// line choose only tones of that chord, in the register closest to the target.
export function bassNote(mode, bass, hand, index, count, next, root = bass) {
  if (!index || !mode || mode === "root") return bass;
  if (mode === "octave") return bass + (index % 2 ? 12 : 0);
  const link = mode === "connect" && index === count - 1 && next != null;
  if (!link && index % 2 === 0) return bass;
  const target = link ? next : root + 7;
  const tones = hand.map((note) => note + 12 * Math.round((target - note) / 12))
    .map((note) => note > 56 ? note - 12 : note < 31 ? note + 12 : note)
    .filter((note) => (note - bass) % 12 !== 0);
  if (!link && tones.includes(target)) return target;
  return tones.sort((a, b) => Math.abs(a - target) - Math.abs(b - target))[0] ?? bass;
}

// Divide a bar evenly among its written chords. A held sound follows a chord change even
// between two grid cells. A rest anywhere before the first attack remains silent.
function harmonicTrack(track, part, bar, length, following) {
  const chords = part.bars[bar];
  const stem = new Float32Array(length);
  const row = part.rows[track + 2];
  const attacks = [];
  for (let i = 0; i < row.length; i++) if (+row[i]) attacks.push(i);
  if (!attacks.length) return stem;
  chords.forEach((name, index) => {
    const [bass, ...hand] = notesOf(name);
    if (!hand.length) return;
    const from = index * row.length / chords.length;
    const to = (index + 1) * row.length / chords.length;
    const starts = attacks.filter((step) => step >= from && step < to);
    if (attacks[0] < from && starts[0] !== from) starts.unshift(from);
    const frame = (step) => Math.round((step === from || step === to ? step : Math.min(to, swungStep(step, part.swing))) / row.length * length);
    const pick = track === 2 && part.guitar === "pick";
    const next = chords[index + 1] ?? following;
    const target = track === 1 && part.bass === "connect" && next ? notesOf(next)[0] : null;
    const root = track === 1 && name.includes("/") ? notesOf(splitChord(name).root)[0] : bass;
    const notes = track === 1 ? [bass] : track === 2 ? [bass + 12, ...hand.filter((n) => n > bass + 12)] : hand.slice(-4);
    starts.forEach((step, k) => {
      const first = frame(step), until = frame(pick ? to : (starts[k + 1] ?? to));
      const strength = row[step] === "2" ? 1 : 0.7;
      const strum = track === 2 && !pick;
      const order = track === 1 ? [bassNote(part.bass, bass, hand, k, starts.length, target, root)] :
        pick ? [notes[k % notes.length]] : strum && k % 2 ? [...notes].reverse() : notes;
      const peak = [0, 0.32, pick ? 0.26 : 0.21, 0.21, 0.17][track] * strength / Math.sqrt(order.length);
      order.forEach((note, i) => {
        const delay = strum ? Math.min(RATE * 0.013, (until - first) / (order.length * 2)) : 0;
        const start = first + Math.round(i * delay);
        const end = pick ? Math.min(until, start + Math.round(RATE * 0.8)) : until;
        voice(stem, note, start, end, track, peak);
      });
    });
  });
  return stem;
}

const drums = (meter, part, bar) => ({ meter, rows: drumRows(part, bar, meter), swing: part.swing });
// Resolve the real next chord, including a partial loop or a section boundary.
// A bar of silence must break the link, even when the next part has a chord.
function followingBass(plan, part, bar, span) {
  if (part.bass !== "connect") return null;
  if (bar === span?.last) return part.bars[span.first][0] ?? null;
  if (bar + 1 < part.bars.length) return part.bars[bar + 1][0] ?? null;
  const section = plan.parts.indexOf(part);
  return section < 0 ? null : plan.parts[section + 1]?.bars[0][0] ?? null;
}
const barKey = (part, bar, meter, following) => [part.bars[bar], following,
  part.fills && drumRows(part, bar, meter)];
export function renderStems(plan, part, bar, following = followingBass(plan, part, bar)) {
  const kit = renderBar(drums(plan.meter, part, bar), plan.bpm);
  return [kit, ...[1, 2, 3, 4].map((track) => harmonicTrack(track, part, bar, kit.length, following))];
}

// Leave room for simultaneous accents at full channel levels, in both playback and WAV.
const HEADROOM = 0.68;
const BUFFER_BYTES = 10 * 1024 * 1024;
const gainOf = (part, i) => part.on[i] ? HEADROOM * part.levels[i] / 100 : 0;
export function mixBar(stems, part) {
  const out = new Float32Array(stems[0].length);
  stems.forEach((stem, track) => {
    const gain = gainOf(part, track);
    if (gain) for (let i = 0; i < out.length; i++) out[i] += gain * stem[i];
  });
  return out;
}

export const audible = (part) => part.on.some((enabled, i) => enabled && part.levels[i] > 0 &&
  (i === 0 ? part.rows.slice(0, 3).some((row) => /[12]/.test(row)) : /[12]/.test(part.rows[i + 2]) && part.bars.some((bar) => bar.length)));

// Limit memory use and yield between batches so Stop, cancellation and progress stay responsive.
export async function exportBand(plan, progress = () => {}, signal) {
  const chunks = [], total = barCount(plan);
  let last = performance.now();
  for (const part of plan.parts) {
    const cache = new Map();
    for (let i = 0; i < part.bars.length; i++) {
      signal?.throwIfAborted();
      const following = followingBass(plan, part, i);
      const key = JSON.stringify(barKey(part, i, plan.meter, following));
      if (!cache.has(key)) cache.set(key, pcm16(mixBar(renderStems(plan, part, i, following), part)));
      chunks.push(cache.get(key));
      if (performance.now() - last > 32) {
        progress(chunks.length, total);
        await new Promise((resolve) => setTimeout(resolve, 0));
        last = performance.now();
      }
    }
  }
  signal?.throwIfAborted();
  progress(total, total);
  return wavFile(chunks, RATE);
}

// A bar uses the Web Audio clock. The timer only fills the next buffer in advance and displays
// the current beat. Volume/mute change even within the current bar. Other pattern edits enter
// at the next unscheduled bar. Structural edits and tempo changes stop the transport first.
export function playBand({ read, startId, startBar = 0, loop, practice, countIn, volume, sink = "", position, done, failed }) {
  const initial = read();
  let section = initial.parts.findIndex((part) => part.id === startId);
  if (section < 0) throw new RangeError("Parte de ensayo");
  const span = loop ? practiceFor(initial.parts[section], initial.bpm, practice) : null;
  if (!Number.isInteger(startBar) || startBar < 0 || startBar >= initial.parts[section].bars.length) throw new RangeError("Compás de ensayo");
  let bar = span?.first ?? startBar, number = 0;
  const session = globalThis.navigator?.audioSession;
  const previous = session?.type;
  const context = new AudioContext();
  const { input: master, volume: setVolume } = monitor(context, volume);
  let closed = false, timer, start, nextAt, lastBeat;
  // The A/B sheet has its own transport. Watch the route for that player as well, even
  // when the main controls underneath the sheet are not playing anything.
  const devices = sink && globalThis.navigator?.mediaDevices;
  let scan = 0;
  const checkOutput = async () => {
    const request = ++scan;
    try {
      const current = await devices.enumerateDevices();
      if (request === scan && !current.some((item) => item.kind === "audiooutput" && item.deviceId === sink)) fail("sink");
    } catch { if (request === scan) fail("sink"); }
  };
  const pending = [];
  // AudioBuffers are immutable here. Reuse them within this playback only,
  // never their one-shot source nodes or their live volume controls.
  const cache = new Map();
  let bytes = 0;
  const buffer = (samples) => {
    const audio = context.createBuffer(1, samples.length, RATE);
    audio.copyToChannel(samples, 0);
    return audio;
  };
  const sounds = (plan, part, index) => {
    const following = followingBass(plan, part, index, span);
    const key = JSON.stringify([plan.meter, plan.bpm, part.rows, part.guitar, part.bass, part.swing, barKey(part, index, plan.meter, following)]);
    let entry = cache.get(key);
    if (entry) cache.delete(key);
    else {
      const stems = renderStems(plan, part, index, following);
      const size = stems.reduce((sum, stem) => sum + stem.byteLength, 0);
      while (cache.size && bytes + size > BUFFER_BYTES) {
        const oldest = cache.keys().next().value;
        bytes -= cache.get(oldest).size;
        cache.delete(oldest);
      }
      entry = { buffers: stems.map(buffer), seconds: stems[0].length / RATE, size };
      bytes += size;
    }
    cache.set(key, entry);
    return entry;
  };
  const close = () => {
    if (closed) return;
    closed = true;
    clearInterval(timer);
    cache.clear();
    if (devices) devices.removeEventListener?.("devicechange", checkOutput);
    retirePlayback(context, master);
    if (previous === "auto" && session.type === "playback") session.type = previous;
  };
  const fail = (reason) => { if (!closed) { close(); failed(reason); } };
  const source = (audio, level, when) => {
    const node = context.createBufferSource(), gain = context.createGain();
    node.buffer = audio;
    gain.gain.value = level;
    node.connect(gain);
    gain.connect(master);
    node.onended = () => { node.disconnect(); gain.disconnect(); };
    node.start(when);
    return gain.gain;
  };
  const queue = () => {
    const plan = read();
    const part = plan.parts[section];
    // The next loop can be queued before the previous one finishes. Keep
    // the tempo with the sounding bar rather than advancing the UI early.
    const lap = span ? Math.floor(number / (span.last - span.first + 1)) + 1 : 1;
    const bpm = span ? Math.min(plan.bpm, span.initial + (lap - 1) * span.step) : plan.bpm;
    const { buffers, seconds } = sounds(bpm === plan.bpm ? plan : { ...plan, bpm }, part, bar);
    // A heavily throttled tab may have missed a bar. Resume in order instead of stacking old bars.
    nextAt = Math.max(nextAt, context.currentTime + 0.005);
    const gains = buffers.map((audio, i) => source(audio, gainOf(part, i), nextAt));
    // Keep the harmony we actually scheduled, even if a bar is edited while sounding.
    pending.push({ at: nextAt, seconds, section, bar, number, lap, bpm, gains, chords: part.bars[bar] });
    nextAt += seconds;
    number++;
    if (++bar === (span ? span.last + 1 : part.bars.length)) {
      bar = span?.first ?? 0;
      if (!span) section++;
    }
  };
  const tick = () => {
    if (closed) return;
    try {
      if (section < read().parts.length && nextAt - context.currentTime < 0.28) queue();
      const time = context.currentTime;
      while (pending.length && pending[0].at + pending[0].seconds <= time) pending.shift();
      if (!pending.length && section === read().parts.length) { close(); done(); return; }
      const now = pending[0];
      if (!now) return;
      const count = !!countIn && now.number === 0 && time < now.at;
      const elapsed = Math.max(0, time - (count ? start : now.at));
      const beats = pulses(read().meter);
      const beat = Math.min(beats - 1, Math.floor(elapsed / now.seconds * beats));
      // Three chords in four beats and four in 6/8 both change between beat markers.
      const chord = count ? 0 : Math.floor(elapsed / now.seconds * now.chords.length);
      const key = `${now.number}/${count}/${beat}/${chord}/${pending.length}`;
      if (key === lastBeat) return;
      lastBeat = key;
      position({ section: now.section, bar: now.bar, number: now.number, lap: now.lap, bpm: now.bpm, count, beat,
        chord, chords: now.chords, queued: pending[1]?.chords });
    } catch { fail("audio"); }
  };
  const begin = async () => {
    try {
      if (previous === "auto") session.type = "playback";
      const awake = context.resume();
      if (sink) {
        try {
          await Promise.all([awake, context.setSinkId(sink)]);
        } catch { fail("sink"); return; }
      } else await awake;
      if (closed) return;
      const plan = read();
      const count = countIn && renderBar(drums(plan.meter, plan.parts[section], bar), span?.initial ?? plan.bpm, true);
      start = context.currentTime + 0.06;
      nextAt = start;
      if (count) {
        source(buffer(count), 0.85, start);
        nextAt += count.length / RATE;
      }
      queue();
      timer = setInterval(tick, 35);
      tick();
    } catch { fail("audio"); }
  };
  if (devices) devices.addEventListener?.("devicechange", checkOutput);
  begin();
  return {
    close,
    volume: setVolume,
    mix() {
      for (const queued of pending) {
        const part = read().parts[queued.section];
        queued.gains.forEach((gain, i) => gain.setTargetAtTime(gainOf(part, i), context.currentTime, 0.015));
      }
    },
  };
}
