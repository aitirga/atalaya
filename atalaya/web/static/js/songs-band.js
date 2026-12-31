// The same five stems are used for Web Audio playback and for the downloaded rehearsal.
// No external samples or recordings. Harmony comes only from the chord symbols in this edition.
import { notesOf, splitChord } from "../songbook/model.js";
import { pcm16, wavFile } from "./recorder.js";
import { barCount, practiceFor, pulses } from "./songs-arrangement.js";
import { RATE, renderBar, retirePlayback, swungStep } from "./songs-rhythm.js";
import { METERS, chordCells, drumRows, kitOf, phraseRows, voiceOf } from "./songs-styles.js";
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

const reed = wave([1, 0.72, 0.8, 0.5, 0.46, 0.28, 0.24, 0.14, 0.1, 0.06]);

// Seconds of attack and release, how fast a string fades (0 while it is held) and how far apart
// its slightly detuned pairs are. The two reeds of a trikitixa beat against each other.
const VOICES = {
  bass: { table: round, attack: 0.007, release: 0.03, fade: 2 },
  guitar: { table: pluck, attack: 0.003, release: 0.04, fade: 3.8 },
  strings: { table: bow, attack: 0.095, release: 0.1, detune: 0.0031 },
  pad: { table: soft, attack: 0.18, release: 0.14, detune: 0.0019 },
  reed: { table: reed, attack: 0.014, release: 0.035, detune: 0.0042 },
};

/** Add a note (MIDI number) to `into`, between two samples. `sound`: bass, guitar, reed, strings or pad. */
export function voice(into, note, start, end, sound, level) {
  const length = end - start;
  if (length < 2) return;
  const { table, fade = 0, detune = 0, ...edges } = VOICES[sound];
  const step = SIZE * 440 * 2 ** ((note - 69) / 12) / RATE;
  const attack = Math.min(length * 0.32, RATE * edges.attack);
  const release = Math.min(length * 0.35, RATE * edges.release);
  const decay = Math.exp(-fade / RATE);
  const mellow = Math.exp(-13 / RATE);
  let amplitude = level, brightness = 1;
  for (let i = 0; i < length; i++) {
    const phase = i * step;
    const mask = SIZE - 1;
    const raw = table[phase & mask];
    let sample;
    if (fade) { // a string loses its high harmonics first
      sample = raw * brightness + round[phase & mask] * (1 - brightness);
      amplitude *= decay;
      brightness *= mellow;
    } else {
      sample = (raw + table[(phase * (1 + detune)) & mask] + table[(phase * (1 - detune)) & mask]) / 3;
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

// Divide a bar among its written chords (evenly, but for a 5/8). A held sound follows a chord change even
// between two grid cells. A rest anywhere before the first attack remains silent.
function harmonicTrack(track, part, bar, length, following, meter) {
  const chords = part.bars[bar];
  const stem = new Float32Array(length);
  const row = part.rows[track + 2];
  const attacks = [];
  for (let i = 0; i < row.length; i++) if (+row[i]) attacks.push(i);
  if (!attacks.length) return stem;
  const sound = [null, "bass", voiceOf(part), "strings", "pad"][track];
  const bounds = [...chordCells(meter, chords.length), row.length];
  chords.forEach((name, index) => {
    const [bass, ...hand] = notesOf(name);
    if (!hand.length) return;
    const from = bounds[index], to = bounds[index + 1];
    const starts = attacks.filter((step) => step >= from && step < to);
    if (attacks[0] < from && starts[0] !== from) starts.unshift(from);
    const frame = (step) => Math.round((step === from || step === to ? step : Math.min(to, swungStep(step, part.swing, meter))) / row.length * length);
    const pick = track === 2 && part.guitar === "pick";
    const next = chords[index + 1] ?? following;
    const target = track === 1 && part.bass === "connect" && next ? notesOf(next)[0] : null;
    const root = track === 1 && name.includes("/") ? notesOf(splitChord(name).root)[0] : bass;
    const notes = track === 1 ? [bass] : track === 2 ? [bass + 12, ...hand.filter((n) => n > bass + 12)] : hand.slice(-4);
    starts.forEach((step, k) => {
      const first = frame(step), until = frame(pick ? to : (starts[k + 1] ?? to));
      const strength = row[step] === "2" ? 1 : 0.7;
      const strum = sound === "guitar" && !pick;
      const order = track === 1 ? [bassNote(part.bass, bass, hand, k, starts.length, target, root)] :
        pick ? [notes[k % notes.length]] : strum && k % 2 ? [...notes].reverse() : notes;
      const peak = [0, 0.32, sound === "reed" ? 0.3 : pick ? 0.26 : 0.21, 0.21, 0.17][track] * strength / Math.sqrt(order.length);
      order.forEach((note, i) => {
        const delay = strum ? Math.min(RATE * 0.013, (until - first) / (order.length * 2)) : 0;
        const start = first + Math.round(i * delay);
        const end = Math.min(until, start + Math.round(RATE * (pick ? 0.8 : sound === "reed" ? 0.42 : Infinity)));
        voice(stem, note, start, end, sound, peak);
      });
    });
  });
  return stem;
}

const drums = (meter, part, bar) => ({ meter, rows: drumRows(part, bar, meter), swing: part.swing, kit: kitOf(part) });
// Resolve the real next chord, including a partial loop or a section boundary.
// A bar of silence must break the link, even when the next part has a chord.
function followingBass(plan, part, bar, span) {
  if (part.bass !== "connect") return null;
  if (bar === span?.last) return part.bars[span.first][0] ?? null;
  if (bar + 1 < part.bars.length) return part.bars[bar + 1][0] ?? null;
  const section = plan.parts.indexOf(part);
  return section < 0 ? null : plan.parts[section + 1]?.bars[0][0] ?? null;
}
const barKey = (part, bar, meter, following) => [part.bars[bar], following, phraseRows(part, bar, meter)];
export function renderStems(plan, part, bar, following = followingBass(plan, part, bar)) {
  const rows = phraseRows(part, bar, plan.meter);
  const playing = { ...part, rows };
  const kit = renderBar({ meter: plan.meter, rows: rows.slice(0, 3), swing: part.swing, kit: kitOf(part) }, plan.bpm);
  return [kit, ...[1, 2, 3, 4].map((track) => harmonicTrack(track, playing, bar, kit.length, following, plan.meter))];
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
// on bar boundaries. Structural edits still stop the transport first.
export function playBand({ read, startId, startBar = 0, loop, practice, repeat = false, countIn, volume, sink = "", lead = null, position, done, failed }) {
  const initial = read();
  const firstSection = initial.parts.findIndex((part) => part.id === startId);
  if (firstSection < 0) throw new RangeError("Parte de ensayo");
  const span = loop ? practiceFor(initial.parts[firstSection], initial.bpm, practice) : null;
  if (!Number.isInteger(startBar) || startBar < 0 || startBar >= initial.parts[firstSection].bars.length) throw new RangeError("Compás de ensayo");
  const first = { section: firstSection, bar: span?.first ?? startBar, number: 0 };
  const session = globalThis.navigator?.audioSession;
  const previous = session?.type;
  const context = new AudioContext();
  const { input: master, volume: setVolume } = monitor(context, volume);
  let closed = false, timer, start, nextAt, lastBeat, countBpm, leap = null, upbeat = 0;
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
    const following = followingBass(plan, part, index, span ?? (repeat ? { first: 0, last: part.bars.length - 1 } : null));
    const key = JSON.stringify([plan.meter, plan.bpm, kitOf(part), voiceOf(part), part.guitar, part.bass, part.swing, barKey(part, index, plan.meter, following)]);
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
    return { node, gain: gain.gain };
  };
  // Work from the last scheduled bar, not a cursor already advanced past
  // the end. The leader can still ask to repeat during the last measure.
  const after = (now) => {
    const { section, bar, number } = now;
    const plan = read();
    if (leap && now.leap !== leap && plan.parts[leap.section]?.bars[leap.bar]) return { ...leap, number: number + 1, leap };
    const last = span?.last ?? plan.parts[section].bars.length - 1;
    if (bar < last) return { section, bar: bar + 1, number: number + 1 };
    if (span || repeat) return { section, bar: span?.first ?? 0, number: number + 1 };
    return section + 1 < plan.parts.length ? { section: section + 1, bar: 0, number: number + 1 } : null;
  };
  const cancel = (entry) => {
    for (const { node } of entry.voices) node.stop();
    pending.pop();
    nextAt = entry.at;
  };
  /** When a moment of the audio clock is heard, by the clock of the page's events. */
  const heardAt = (time) => {
    const { contextTime, performanceTime } = context.getOutputTimestamp?.() || {};
    return performanceTime > 0 ? performanceTime / 1000 + time - contextTime : performance.now() / 1000 + time - context.currentTime + (context.outputLatency || 0);
  };
  const queue = ({ section, bar, number, leap: from }, replace = null) => {
    const plan = read();
    const part = plan.parts[section];
    const lap = span ? Math.floor(number / (span.last - span.first + 1)) + 1 : 1;
    const before = pending.at(replace ? -2 : -1);
    const led = !span?.step && before && lead?.({ at: heardAt(before.at), seconds: before.seconds, beats: pulses(before.plan.meter), bpm: before.bpm }, plan.bpm);
    const bpm = span?.step ? Math.min(plan.bpm, span.initial + (lap - 1) * span.step) : led || plan.bpm;
    const { buffers, seconds } = sounds(bpm === plan.bpm ? plan : { ...plan, bpm }, part, bar);
    if (replace) {
      // Synthesis can take longer than expected on an older tablet. Never
      // cancel a bar which is sounding or about to start.
      if (replace.at - context.currentTime < 0.045) return;
      cancel(replace);
    }
    // A heavily throttled tab may have missed a bar. Resume in order instead of stacking old bars.
    nextAt = Math.max(nextAt, context.currentTime + 0.005);
    const voices = buffers.map((audio, i) => source(audio, gainOf(part, i), nextAt));
    // Keep what is really playing, even if the user picks a different
    // tempo, meter or take while this bar is in progress.
    pending.push({ at: nextAt, seconds, section, bar, number, leap: from, lap, bpm, voices, chords: part.bars[bar], plan });
    nextAt += seconds;
  };
  const tick = () => {
    if (closed) return;
    try {
      if (pending.length && nextAt - context.currentTime < 0.28) {
        const next = after(pending.at(-1));
        if (next) queue(next);
      }
      const time = context.currentTime;
      while (pending.length && pending[0].at + pending[0].seconds <= time) pending.shift();
      if (!pending.length) { close(); done(); return; }
      const now = pending[0];
      if (leap && now.leap === leap) leap = null; // it is there
      const count = start < now.at && now.number === 0 && time < now.at;
      const elapsed = Math.max(0, time - (count ? start : now.at));
      const meter = now.plan.meter;
      const beats = pulses(meter);
      const beat = Math.min(beats - 1, Math.floor(elapsed / (count ? now.at - start : now.seconds) * beats));
      // Three chords in four beats and four in 6/8 both change between beat markers.
      const cell = elapsed / now.seconds * METERS[meter].cells;
      const chord = count ? 0 : Math.max(0, chordCells(meter, now.chords.length).findLastIndex((at) => cell >= at));
      const early = count && upbeat > 0 && time >= now.at - upbeat; // the piano is to begin, before the band
      const key = `${now.number}/${count}/${early}/${beat}/${chord}/${pending.length}`;
      if (key === lastBeat) return;
      lastBeat = key;
      position({ section: now.section, bar: now.bar, number: now.number, lap: now.lap,
        bpm: count ? countBpm : now.bpm, meter, count, upbeat: early, beat, chord, chords: now.chords, queued: pending[1]?.chords }, now.plan);
    } catch { fail("audio"); }
  };
  // A change during the look-ahead window can still land on the downbeat.
  // Leave the active bar and the count-in click untouched.
  const refresh = () => {
    if (closed || !pending.length) return;
    try {
      const prepared = pending.at(-1);
      if (prepared.at - context.currentTime >= 0.08 && (pending.length > 1 || prepared.number === 0)) {
        const target = pending.length > 1 ? after(pending.at(-2)) : first;
        if (target) queue(target, prepared);
        else cancel(prepared);
      }
      lastBeat = null;
      tick();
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
      countBpm = span?.step ? span.initial : plan.bpm;
      const count = countIn && renderBar(drums(plan.meter, plan.parts[firstSection], first.bar), countBpm, true);
      start = context.currentTime + 0.06;
      nextAt = start;
      // A song that begins before the beat: the piano enters alone and the band comes in with it on the first bar.
      const { pulses: beats, cells } = METERS[plan.meter];
      if (plan.pickup && !span && !firstSection && !first.bar) upbeat = plan.pickup * 60 * beats / (cells * countBpm);
      if (count) source(buffer(count), 0.85, start);
      nextAt += count ? count.length / RATE : upbeat;
      queue(first);
      timer = setInterval(tick, 35);
      tick();
    } catch { fail("audio"); }
  };
  if (devices) devices.addEventListener?.("devicechange", checkOutput);
  begin();
  return {
    close,
    volume: setVolume,
    refresh,
    repeat(on) {
      if (closed || span || repeat === on) return repeat;
      const section = pending[0]?.section;
      repeat = on;
      refresh();
      // Avoid accidentally trapping the *next* section if the touch was late.
      if (on && pending.some((entry) => entry.section !== section)) repeat = false;
      return repeat;
    },
    /** Go on from another place at the next bar: whoever plays is there. False in a loop, which goes nowhere. */
    jump(section, bar) {
      if (closed || span || !read().parts[section]?.bars[bar]) return false;
      leap = { section, bar };
      refresh();
      return true;
    },
    mix() {
      for (const queued of pending) {
        const part = read().parts[queued.section];
        queued.voices.forEach(({ gain }, i) => gain.setTargetAtTime(gainOf(part, i), context.currentTime, 0.015));
      }
    },
  };
}
