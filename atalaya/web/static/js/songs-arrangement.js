// A rehearsal is separate from the printed sheet. The sheet supplies chords, never bar lengths.
// One row per voice, one character per eighth, just like the small drum machine in the stand.
import { readChord, readChords, shiftChord, unfolded } from "../songbook/model.js";
import { PATTERNS, division } from "./songs-rhythm.js";
import { MIN_BPM, MAX_BPM } from "./songs-pulse.js";

export const MAX_PARTS = 48, MAX_BARS = 512, PART_BARS = 64;
export const KINDS = { intro: "Intro", verse: "Estrofa", chorus: "Estribillo", bridge: "Puente", end: "Final" };
export const TRACKS = [
  { key: "drums", label: "Batería", rows: [0, 1, 2] },
  { key: "bass", label: "Bajo", rows: [3] },
  { key: "guitar", label: "Guitarra", rows: [4] },
  { key: "strings", label: "Cuerdas", rows: [5] },
  { key: "pad", label: "Fondo", rows: [6] },
];
export const barCount = (plan) => plan.parts.reduce((sum, part) => sum + part.bars.length, 0);
export const patternFor = (meter) => PATTERNS.find((one) => one.meter === meter);
export const pulses = (meter) => patternFor(meter).rows[0].length / division({ meter });
export const duration = (plan) => barCount(plan) * pulses(plan.meter) * 60 / plan.bpm;

// Local practice settings never enter the saved arrangement or the WAV.
// Both endpoints are inclusive indices into the original part.
export function practiceFor(part, bpm, { first, last, initial, step } = {}) {
  const end = part.bars.length - 1;
  first = Number.isInteger(first) ? Math.min(end, Math.max(0, first)) : 0;
  last = Number.isInteger(last) ? Math.max(first, Math.min(last, end)) : end;
  if (bpm === MIN_BPM || ![2, 4, 6, 8].includes(step)) step = 0;
  const start = Number.isInteger(initial) ? initial : Math.round(bpm * 0.8);
  initial = step ? Math.max(MIN_BPM, Math.min(bpm - 1, start)) : bpm;
  return { first, last, initial, step, partial: first !== 0 || last !== end };
}

const id = () => Math.random().toString(36).slice(2, 12);
export const cleanName = (name) => name.normalize("NFC").replace(/[\u0000-\u001f\u007f\u200b-\u200f\u2028-\u202e\ud800-\uffff]/g, " ").trim().replace(/\s+/g, " ").slice(0, 48).trimEnd();

// Local storage can contain an old or interrupted draft. Never feed an invalid
// tempo or an unbounded arrangement to the audio engine on an offline start.
export function validPlan(plan) {
  const size = patternFor(plan?.meter)?.rows[0].length;
  if (!size || !Number.isInteger(plan.bpm) || plan.bpm < MIN_BPM || plan.bpm > MAX_BPM ||
      !Array.isArray(plan.parts) || !plan.parts.length || plan.parts.length > MAX_PARTS) return false;
  const ids = new Set();
  let total = 0;
  return plan.parts.every((part) => {
    if (!part || typeof part.id !== "string" || !/^[a-z0-9-]{1,40}$/.test(part.id) || ids.has(part.id) ||
        typeof part.name !== "string" || !part.name || part.name !== cleanName(part.name) ||
        !Object.hasOwn(KINDS, part.kind) || !["strum", "pick"].includes(part.guitar) ||
        !Array.isArray(part.bars) || !part.bars.length || part.bars.length > PART_BARS) return false;
    ids.add(part.id);
    total += part.bars.length;
    return total <= MAX_BARS && part.bars.every((bar) => Array.isArray(bar) && bar.length <= 4 &&
      bar.every((name) => typeof name === "string" && readChord(name) === name)) &&
      Array.isArray(part.rows) && part.rows.length === 7 &&
      part.rows.every((row) => typeof row === "string" && row.length === size && /^[012]+$/.test(row)) &&
      Array.isArray(part.levels) && part.levels.length === TRACKS.length &&
      part.levels.every((level) => Number.isInteger(level) && level >= 0 && level <= 100) &&
      Array.isArray(part.on) && part.on.length === TRACKS.length && part.on.every((on) => typeof on === "boolean");
  });
}

// A PUT may have succeeded even if its answer never arrived. Python serializes
// the same fields in a different order from a new part built in the browser.
const FIELDS = ["meter", "bpm", "parts", "id", "kind", "name", "bars", "rows", "guitar", "levels", "on"];
export const samePlan = (a, b) => a === b || !!a && !!b && JSON.stringify(a, FIELDS) === JSON.stringify(b, FIELDS);

export function newPart(pattern, kind = "verse", name = KINDS[kind]) {
  const size = pattern.rows[0].length;
  const long = "1".padEnd(size, "0");
  const base = { "4/4": ["20001000", "20110101"], "3/4": ["200000", "201010"], "6/8": ["200100", "201101"] };
  return {
    id: id(), name, kind, bars: [[], [], [], []],
    rows: [...pattern.rows, ...base[pattern.meter], long, long],
    levels: [72, 65, 66, 52, 48],
    on: [true, false, false, false, false],
    guitar: "strum",
  };
}

// Match the printed, unfolded stand, including repeated choruses and blank lines.
// Only the arrangement goes into a draft or a PUT. Locations stay on this screen.
export function sheetCues(song) {
  const counts = {};
  let unread = 0, count = 0, overflow = false;
  const parts = [];
  for (const [sectionIndex, section] of unfolded(song).sections.entries()) {
    const kind = Object.hasOwn(KINDS, section.kind) ? section.kind : "verse";
    counts[kind] = (counts[kind] || 0) + 1;
    const name = cleanName(section.name || "") || `${KINDS[kind]} ${counts[kind]}`;
    const points = [];
    const lines = section.lines.filter((line) => line.text || line.chords.length);
    const bars = lines.flatMap((line, row) => line.chords.map((item, index) => {
      points.push({ row, index });
      const chord = readChord(item.name);
      // Unknown chords take up a bar too, so the following bars still line up.
      if (!chord) { unread++; return []; }
      return [shiftChord(chord, song.capo || 0)];
    }));
    if (!bars.length) {
      bars.push([], [], [], []);
      for (let i = 0; i < bars.length; i++) points.push({ row: Math.floor(i * lines.length / bars.length), index: null });
    }
    for (let i = 0; i < bars.length; i += PART_BARS) {
      const group = bars.slice(i, i + PART_BARS);
      if (parts.length === MAX_PARTS || count + group.length > MAX_BARS) { overflow = true; break; }
      count += group.length;
      parts.push({ kind, name: i ? cleanName(`${name} · ${1 + i / PART_BARS}`) : name, bars: group,
        section: sectionIndex, points: points.slice(i, i + PART_BARS) });
    }
    if (overflow) break;
  }
  return { parts, unread, overflow };
}

export function fromSheet(song, { pattern, bpm }) {
  const { parts: cues, unread, overflow } = sheetCues(song);
  const parts = cues.map(({ kind, name, bars }) => ({ ...newPart(pattern, kind, name), bars }));
  if (!parts.length) parts.push(newPart(pattern));
  return { plan: { bpm, meter: pattern.meter, parts }, unread, overflow };
}

export function parseBar(text) {
  if (!text.trim() || /^[-–—]$/.test(text.trim())) return [];
  // In a bar the space normally separates chords. The single-chord parser can
  // otherwise read "C B7" as C flat seventh or "C Mi" as C minor. Keep "Si b".
  const words = text.trim().split(/[\s|]+/);
  if (words.length > 1 && !words[1].startsWith("b")) {
    const separate = words.map(readChord);
    if (separate.every(Boolean)) return separate.length <= 4 ? separate : null;
  }
  const chords = readChords(text);
  return chords.length && chords.length <= 4 ? chords : null;
}

export const resizeBars = (bars, count) => Array.from({ length: count }, (_, i) => bars[i % bars.length]);
export const copyPart = (part, suffix = "var.") => ({ ...part, id: id(), name: cleanName(`${part.name.slice(0, 40)} · ${suffix}`) });
export function splitPart(part, at) {
  if (!Number.isInteger(at) || at < 1 || at >= part.bars.length) throw new RangeError("División de la parte");
  return [{ ...part, bars: part.bars.slice(0, at) }, { ...copyPart(part, "2"), bars: part.bars.slice(at) }];
}

export function changeMeter(plan, meter) {
  const size = patternFor(meter).rows[0].length;
  // Preserve custom downbeats and place other hits on the nearest eighth of the new bar.
  const adapt = (row) => {
    const cells = Array(size).fill(0);
    for (let i = 0; i < row.length; i++) {
      const at = Math.min(size - 1, Math.round(i * size / row.length));
      cells[at] = Math.max(cells[at], Number(row[i]));
    }
    return cells.join("");
  };
  return { ...plan, meter, parts: plan.parts.map((part) => ({ ...part, rows: part.rows.map(adapt) })) };
}

export function proposal(part, choice, selected) {
  const next = { ...part, rows: [...part.rows], on: [...part.on], levels: [...part.levels] };
  TRACKS.forEach(({ key, rows }, i) => {
    if (!selected.includes(key)) return;
    next.on[i] = true;
    next.levels[i] ||= 55;
    for (const row of rows) next.rows[row] = choice.rows[row];
    if (key === "guitar") next.guitar = choice.guitar;
  });
  return next;
}

export function brief(plan, part, tracks, style) {
  return { meter: plan.meter, bpm: plan.bpm, kind: part.kind, bars: part.bars.length, rows: part.rows, tracks, style };
}

// The local option learns first-order transitions from the current part, its neighbours and simple
// original exercises, separately for strong and weak eighths. No request or recording is needed.
const examples = {
  "4/4": [
    ["20001000", "20000101", "20011010"], ["00002000", "00100010", "00100121"], ["10101010", "21112111", "21121121"],
    ["20000000", "20001000", "20010110"], ["10001000", "20110101", "21101101"],
    ["10000000", "10001000", "20000100"], ["10000000", "20000000", "10001000"],
  ],
  "3/4": [
    ["200000", "200010", "201001"], ["000010", "001010", "002011"], ["101010", "211010", "211211"],
    ["100000", "200010", "200101"], ["200010", "201010", "211011"],
    ["100000", "100010", "201000"], ["100000", "200000", "100010"],
  ],
  "6/8": [
    ["200100", "200001", "201101"], ["000100", "000200", "001201"], ["100100", "211211", "211121"],
    ["100000", "200100", "201101"], ["100100", "201101", "211210"],
    ["100000", "100100", "200010"], ["100000", "200000", "100100"],
  ],
};

function sampleRow(plan, part, row, energy, random) {
  const group = division(plan);
  const study = examples[plan.meter][row];
  const training = [...study, study[energy], study[energy], part.rows[row], ...new Set(plan.parts.map((p) => p.rows[row]))];
  let out = "";
  for (let i = 0; i < study[0].length; i++) {
    const weights = [0, 0, 0];
    for (const pattern of training) {
      for (let j = 0; j < pattern.length; j++) {
        if ((i === 0) !== (j === 0) || i % group !== j % group) continue;
        const matches = !i || pattern[j - 1] === out[i - 1];
        weights[Number(pattern[j])] += (j === i ? 4 : 1) * (matches ? 3 : 1);
      }
    }
    weights[0] *= [1.8, 1, 0.6][energy];
    weights[2] *= [0.6, 1, 1.4][energy];
    const n = random() * (weights[0] + weights[1] + weights[2]);
    out += n < weights[0] ? "0" : n < weights[0] + weights[1] ? "1" : "2";
  }
  // An empty row is not useful as a proposal. Keep a clear first pulse for the held layers.
  if (!out.replaceAll("0", "")) return study[energy];
  return row >= 3 && out[0] === "0" ? "1" + out.slice(1) : out;
}

export function localChoices(plan, part, tracks, energy, random = Math.random) {
  const indices = TRACKS.filter(({ key }) => tracks.includes(key)).flatMap(({ rows }) => rows);
  const create = (intensity) => {
    const rows = [...part.rows];
    for (const i of indices) rows[i] = sampleRow(plan, part, i, intensity, random);
    return { rows, guitar: intensity === 0 ? "pick" : "strum" };
  };
  const a = create(energy), b = create(energy === 2 ? 1 : energy + 1);
  if (tracks.includes("guitar")) b.guitar = a.guitar === "pick" ? "strum" : "pick";
  if (indices.every((i) => a.rows[i] === b.rows[i])) {
    const i = indices[0];
    const at = Math.floor(b.rows[i].length / 2);
    const accent = b.rows[i][at] === "2" ? "1" : "2";
    b.rows[i] = b.rows[i].slice(0, at) + accent + b.rows[i].slice(at + 1);
  }
  return [a, b];
}
