// An invented pianist, for measuring how the sheet follows (songbook_follow.mjs). From a song's chords, the keys of a
// rehearsal or of a party: its own bars, voicings, melody, pedal and mistakes; stops, and parts taken again. The same
// seed plays the same. What is true at each moment comes with it.
import { notesOf, opened, shiftChord, syllables, unfolded } from "../atalaya/web/static/songbook/model.js";

export const random = (seed) => () => {
  seed = (seed + 0x6d2b79f5) | 0;
  let t = Math.imul(seed ^ (seed >>> 15), 1 | seed);
  t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
  return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
};

/** The parts with their chords in beats, as somebody sings them: the sheet does not say, and equal parts are equal. */
export function barsOf(song, beats, r) {
  const known = new Map(), written = opened(song).sections.map((one) => ({ lines: one.lines.filter((line) => line.text || line.chords.length) }));
  return unfolded(song).sections.map((section, s) => {
    const lines = section.lines.filter((line) => line.text || line.chords.length);
    const names = JSON.stringify([section.kind, lines.map((line) => line.chords.map((one) => one.name))]);
    if (!known.has(names)) known.set(names, lines.map((line) => {
      const long = syllables(line.text).length;
      const over = [...line.chords].sort((a, b) => a.at - b.at).filter((one) => notesOf(one.name).length);
      if (!over.length) return { hold: beats * (long > 9 ? 2 : 1), chords: [] };
      let bars = long ? (long <= 9 ? 2 : 4) : Math.max(1, Math.ceil(over.length / 2));
      while (over.length > bars * 2) bars *= 2;
      if (r() < 0.12) bars += 1;
      const total = bars * beats, half = Math.max(1, beats / 2 | 0);
      const starts = over.map((one, i) => {
        const place = long ? syllables(line.text).filter((beat) => beat.after <= one.at).length / long : i / over.length;
        return Math.min(total - half, Math.round(place * total / half) * half);
      });
      starts.forEach((at, i) => { if (i && at <= starts[i - 1]) starts[i] = starts[i - 1] + (half > 1 ? half : 1); });
      const end = Math.max(total, starts.at(-1) + half);
      return { hold: starts[0], chords: over.map((one, i) => ({ name: one.name, beats: (starts[i + 1] ?? end) - starts[i] })) };
    }));
    const { lines: own } = written[s];
    return { s, lines: known.get(names), copies: own.length === lines.length ? own.map((line) => line.again || 0) : [] };
  }).filter((part) => part.lines.some((line) => line.chords.length));
}

/** What is played, and in what order: `party` is through, perhaps with a part again or left out; `rehearse` stops and
 * goes back; `bis`, through, taking again the last lines or the whole part though the sheet does not say so, and not
 * always when it does. */
function route(parts, how, r) {
  if (how === "bis") return parts.flatMap(({ lines, copies }, part) => {
    const out = [];
    let from = 0;
    const add = (one) => out.push({ part, pause: 0, ...one });
    for (let l = 1; l <= lines.length; l++) {
      let copy = 0;
      while (copies[l + copy]) copy++; // written: the lines from `l` are those before, again
      if (copy && r() < 0.3) { add({ from, to: l }); from = l += copy; l--; continue; }
      const end = l === lines.length;
      if (copy || copies[l - 1] || (l % 2 && !end) || r() > (end ? 0.45 : 0.15)) continue;
      add({ from, to: l });
      const kind = r();
      add({ from: kind < 0.7 ? Math.max(0, l - 2) : kind < 0.85 || !end ? l - 1 : 0, to: l });
      from = l;
    }
    if (from < lines.length) add({ from, to: Infinity });
    return out;
  });
  const whole = parts.map((_, i) => ({ part: i, from: 0, to: Infinity, pause: 0 }));
  if (how === "through") return whole;
  if (how === "party") {
    const at = 1 + Math.floor(r() * Math.max(1, parts.length - 1));
    if (r() < 0.5) whole.splice(at, 0, { ...whole[at - 1] });
    else if (parts.length > 2) whole.splice(at, 1);
    return whole;
  }
  const out = [];
  let part = r() < 0.5 ? 0 : Math.floor(r() * parts.length);
  while (out.length < 7) {
    const lines = parts[part].lines.length;
    const again = r();
    if (again < 0.35 && lines > 1) { // stopped halfway, and from the start of the part
      out.push({ part, from: 0, to: 1 + Math.floor(r() * (lines - 1)), pause: 1.5 + 3 * r() });
      out.push({ part, from: 0, to: Infinity, pause: r() < 0.5 ? 0 : 2 * r() });
    } else out.push({ part, from: 0, to: Infinity, pause: again > 0.8 ? 2 + 2 * r() : 0 });
    part = r() < 0.72 && part + 1 < parts.length ? part + 1 : r() < 0.5 ? part : Math.floor(r() * parts.length);
  }
  return out;
}

export function play(song, { how = "through", seed = 1, tone = null, wrong = 0.03, pedal = null, melody = null, player = null, rich = 0 } = {}) {
  // `rich`: how many of the chords are played with more than is written, as in jazz: sevenths, tensions, altered ones,
  // without the root in the right hand, and over another bass; some chords have one of passing before the next.
  // `player`: somebody's own way with the song, the same whatever else changes from one time to another
  const own = player === null ? null : random(player);
  let r = own || random(seed);
  const gauss = () => Math.sqrt(-2 * Math.log(r() + 1e-12)) * Math.cos(2 * Math.PI * r());
  const pick = (list) => list[Math.floor(r() * list.length)];
  const meter = pick([4, 4, 3, 2]);
  const parts = barsOf(song, meter, r);
  const shift = tone ?? (r() < 0.65 ? 0 : Math.floor(r() * 12) - 6);
  const bpm = 72 + 64 * r(), style = pick(["block", "arpeggio", "oompah", "ballad"]);
  pedal ??= r() < 0.6;
  melody ??= r() < 0.5;
  if (own) r = random(seed);
  const names = [...new Set(parts.flatMap((part) => part.lines.flatMap((line) => line.chords.map((one) => one.name))))];
  const keys = [], truth = [], beats = [];
  let t = 0.6, drift = 0, last = null;
  const strike = (note, at, long, velocity) => {
    const on = Math.max(0, at + 0.008 * gauss());
    keys.push([on, 0x90, note + shift, Math.max(20, Math.min(120, Math.round(velocity + 9 * gauss())))]);
    keys.push([on + Math.max(0.06, long), 0x80, note + shift, 0]);
  };
  const beat = () => { drift = 0.94 * drift + 0.022 * gauss(); return 60 / bpm * Math.exp(drift); };
  const hand = (name) => {
    if (r() < rich) return jazz(name);
    const [low, ...high] = notesOf(name);
    let notes = [...new Set(high.map((n) => n % 12))].map((pc) => 60 + pc + (pc < 7 && r() < 0.5 ? 12 : 0) - (pc > 8 ? 12 : 0));
    if (notes.length > 3 && r() < 0.4) notes = notes.filter((_, i) => i !== 2);
    if (r() < 0.15) notes.push(62 + (low % 12)); // a ninth of his own
    return [[low, ...(r() < 0.5 ? [low + 12] : [])], notes.sort((a, b) => a - b)];
  };
  const jazz = (name) => {
    const [low, ...high] = notesOf(name), root = low % 12, own = new Set(high.map((n) => (n - low + 120) % 12));
    const third = own.has(4) ? 4 : own.has(3) ? 3 : own.has(5) ? 5 : 7, dominant = own.has(4) && own.has(10);
    const more = own.has(6) && own.has(3) ? [10, 2, 5] : third === 3 ? pick([[10], [10, 2], [10, 2, 5], [9], [10, 9]]) : dominant ? pick([[2], [9], [2, 9], [1], [1, 8], [3], [6, 2], [1, 9], [3, 8]]) : pick([[11], [11, 2], [9], [9, 2], [2], [11, 6], [10, 9]]);
    const steps = new Set([third, ...(dominant || own.has(10) ? [10] : own.has(11) ? [11] : []), ...more]);
    if (r() < 0.5) steps.add([...own].find((step) => step > 5 && step < 9) ?? 7);
    if (r() < 0.35) steps.add(0);
    let at = 52 + Math.floor(5 * r());
    const notes = [...steps].map((step) => (root + step) % 12).sort(() => r() - 0.5).slice(0, 5).map((pc) => at + ((pc - at) % 12 + 12) % 12).sort((a, b) => a - b);
    const way = r();
    const under = way < 0.7 ? low : way < 0.85 ? low + third : way < 0.95 ? low + 7 - (low > 41 ? 12 : 0) : low + 6; // or the tritone's
    return [[under], [...new Set(notes)]];
  };
  const chord = (name, count, where) => {
    const sounding = r() < wrong ? pick(names) : name;
    const [low, high] = hand(sounding);
    if (pedal) keys.push([t + 0.09, 0xb0, 64, 0], [t + 0.14, 0xb0, 64, 127]);
    for (let b = 0; b < count; b++) {
      const long = beat(), first = b % meter === 0;
      beats.push({ t, first: b === 0 });
      if (style === "block") { if (first) low.forEach((n) => strike(n, t, long * Math.min(meter, count - b), 78)); high.forEach((n) => strike(n, t, long * 0.9, 60)); }
      else if (style === "oompah") {
        if (b % 2 === 0) strike(low[0] + (b % 4 === 2 && r() < 0.6 ? 7 : 0), t, long * 0.8, 80);
        else high.forEach((n) => strike(n, t, long * 0.4, 62));
        if (count === 1) high.forEach((n) => strike(n, t + long / 2, long * 0.4, 60));
      } else if (style === "arpeggio") {
        if (first) strike(low[0], t, long * Math.min(meter, count - b), 78);
        for (let h = 0; h < 2; h++) strike(high[(2 * b + h) % high.length], t + h * long / 2, long, 60);
      } else if (first) [...low, ...high].forEach((n, i) => strike(n, t + 0.02 * i, long * Math.min(meter, count - b), 70));
      if (melody && r() < 0.8) {
        const pcs = notesOf(sounding).map((n) => n % 12);
        const scale = r() < 0.65 ? pcs : [0, 2, 4, 5, 7, 9, 11].map((n) => (n + notesOf(names[0])[0]) % 12);
        const n = 72 + pick(scale);
        strike(n, t + (r() < 0.3 ? long / 2 : 0), long * 0.8, 74);
      }
      truth.push({ t, ...where });
      t += long;
    }
  };
  /** What a pianist puts between two chords: the dominant of the next, its tritone's, a diminished one, or both near ones. */
  const between = (next) => {
    const at = notesOf(next)[0] % 12, name = (steps, quality) => shiftChord("C", (at + steps) % 12) + quality;
    return pick([name(7, "7"), name(1, "7"), name(11, "dim7"), name(2, "m7"), name(5, "maj7")]);
  };
  for (const { part, from, to, pause } of route(parts, how, r)) {
    const { s, lines } = parts[part];
    if (r() < 0.35) { // an upbeat of single notes before the first chord
      const count = 1 + Math.floor(2 * r());
      for (let i = 0; i < count; i++) { strike(67 + Math.floor(6 * r()), t, 0.3, 66); truth.push({ t, s, l: 0, sung: true, up: true }); t += beat(); }
    }
    lines.slice(from, to).forEach((line, l) => {
      if (line.hold && last) chord(last, line.hold, { s, l: from + l });
      line.chords.forEach((one, i) => {
        const next = line.chords[i + 1], passing = next && one.beats > 1 && r() < 0.35 * rich;
        chord(one.name, one.beats - (passing ? 1 : 0), { s, l: from + l });
        if (passing) chord(between(next.name), 1, { s, l: from + l });
        last = one.name;
      });
      if (r() < 0.06) t += 0.5 + r(); // a breath
    });
    if (pause) { if (pedal) keys.push([t, 0xb0, 64, 0]); truth.push({ t, s, l: null, quiet: true }); t += pause; }
  }
  keys.sort((a, b) => a[0] - b[0]);
  return { keys, truth, beats, parts, total: t, bpm, meter, shift, style, pedal, melody };
}
