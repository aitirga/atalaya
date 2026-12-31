// A rehearsal is separate from the printed sheet. The sheet supplies chords, never bar lengths.
// One row per voice, one character per eighth, just like the small drum machine in the stand.
import { isExtra, readChord, readChords, shiftChord, unfolded } from "../songbook/model.js";
import { PATTERNS } from "./songs-rhythm.js";
import { BASSES, METERS, STYLES, applyBase, arrangePart, maxSwing, strongCells, styleRows, stylesFor } from "./songs-styles.js";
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
export const pulses = (meter) => METERS[meter].pulses;
export const duration = (plan) => barCount(plan) * pulses(plan.meter) * 60 / plan.bpm;

// Mixer edits have identical scope at the desk and on stage. Only the desk
// stores the result. A fader should never copy the other channels of a verse.
export function mixPlan(plan, at, edits, all = false) {
  if ("bpm" in edits) {
    const { bpm } = edits;
    return Number.isInteger(bpm) && bpm >= MIN_BPM && bpm <= MAX_BPM && bpm !== plan.bpm ? { ...plan, bpm } : plan;
  }
  if (edits.base) {
    if (edits.base.meter !== plan.meter) return plan;
    return { ...plan, parts: plan.parts.map((one, i) => all || i === at
      ? applyBase(one, edits.base, { keepTracks: true }) : one) };
  }
  if (edits.style) {
    const style = stylesFor(plan.meter).find((one) => one.id === edits.style);
    if (!style) return plan;
    return { ...plan, parts: plan.parts.map((one, i) => all || i === at
      ? arrangePart(one, style, { group: "keep", adapt: all }) : one) };
  }
  const key = edits.on ? "on" : "levels";
  const changed = edits[key].findIndex((value, i) => value !== plan.parts[at][key][i]);
  if (changed < 0) return plan;
  const parts = plan.parts.map((one, i) => {
    if (!all && i !== at || one[key][changed] === edits[key][changed]) return one;
    const values = one[key].slice();
    values[changed] = edits[key][changed];
    return { ...one, [key]: values };
  });
  return { ...plan, parts };
}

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
  const size = Object.hasOwn(METERS, plan?.meter) && METERS[plan.meter].cells;
  if (!size || ("pickup" in plan && !(Number.isInteger(plan.pickup) && plan.pickup >= 0 && plan.pickup < size)) || !Number.isInteger(plan.bpm) || plan.bpm < MIN_BPM || plan.bpm > MAX_BPM ||
      !Array.isArray(plan.parts) || !plan.parts.length || plan.parts.length > MAX_PARTS) return false;
  const ids = new Set();
  let total = 0;
  return plan.parts.every((part) => {
    if (!part || typeof part.id !== "string" || !/^[a-z0-9-]{1,40}$/.test(part.id) || ids.has(part.id) ||
        typeof part.name !== "string" || !part.name || part.name !== cleanName(part.name) ||
        !Object.hasOwn(KINDS, part.kind) || !["strum", "pick"].includes(part.guitar) ||
        ("style" in part && (typeof part.style !== "string" || !/^[a-z0-9-]{1,32}$/.test(part.style))) ||
        ("bass" in part && !BASSES.some(({ value }) => value === part.bass)) ||
        ("fills" in part && typeof part.fills !== "boolean") ||
        ("vary" in part && typeof part.vary !== "boolean") ||
        ("swing" in part && (!Number.isInteger(part.swing) || part.swing < 50 || part.swing > maxSwing(plan.meter))) ||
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
const FIELDS = ["meter", "bpm", "pickup", "parts", "id", "kind", "name", "bars", "rows", "guitar", "levels", "on", "style", "bass", "swing", "fills", "vary"];
export const samePlan = (a, b) => a === b || !!a && !!b && JSON.stringify(a, FIELDS) === JSON.stringify(b, FIELDS);

export function newPart(pattern, kind = "verse", name = KINDS[kind]) {
  const { cells } = METERS[pattern.meter];
  const long = "1".padEnd(cells, "0");
  // The bass and the chords of the same rhythm wait under its drums. One of before starts plain.
  const style = STYLES.find((one) => one.id === pattern.id && one.meter === pattern.meter);
  const strong = strongCells(pattern.meter);
  const plain = Array.from({ length: cells }, (_, i) => +strong.includes(i)).join("");
  return {
    id: id(), name, kind, bars: [[], [], [], []],
    rows: [...pattern.rows, style?.low ?? plain, style?.hand ?? plain, long, long],
    levels: [72, 65, 66, 52, 48],
    on: [true, false, false, false, false],
    guitar: style?.guitar ?? "strum",
    ...(style && { style: style.id, bass: style.bass }),
    ...(pattern.swing > 50 && { swing: pattern.swing }),
  };
}

// Match the printed, unfolded stand, including repeated choruses and blank lines.
// Only the arrangement goes into a draft or a PUT. Locations stay on this screen.
export function sheetCues(song) {
  const counts = {};
  let unread = 0, count = 0, overflow = false;
  const parts = [];
  for (const [sectionIndex, section] of unfolded(song).sections.entries()) {
    if (isExtra(section)) continue;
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
  const { cells: size } = METERS[meter];
  // Preserve custom downbeats and place other hits on the nearest eighth of the new bar.
  const adapt = (row) => {
    const cells = Array(size).fill(0);
    for (let i = 0; i < row.length; i++) {
      const at = Math.min(size - 1, Math.round(i * size / row.length));
      cells[at] = Math.max(cells[at], Number(row[i]));
    }
    return cells.join("");
  };
  if (meter === plan.meter) return plan;
  const { pickup, ...rest } = plan;
  return { ...rest, meter, ...(pickup < size && { pickup }), parts: plan.parts.map(({ style, swing, ...part }) => ({
    ...part, ...(swing && maxSwing(meter) === maxSwing(plan.meter) && { swing }), rows: part.rows.map(adapt),
  })) };
}

export function proposal(part, choice, selected) {
  const next = { ...part, rows: [...part.rows], on: [...part.on], levels: [...part.levels] };
  TRACKS.forEach(({ key, rows }, i) => {
    if (!selected.includes(key)) return;
    next.on[i] = true;
    next.levels[i] ||= 55;
    for (const row of rows) next.rows[row] = choice.rows[row];
    if (key === "guitar") next.guitar = choice.guitar;
    if (key === "bass" && choice.bass) next.bass = choice.bass;
    if (key === "drums" && choice.fills != null) next.fills = choice.fills;
  });
  return next;
}

export function brief(plan, part, tracks, style) {
  return { meter: plan.meter, bpm: plan.bpm, kind: part.kind, bars: part.bars.length, rows: part.rows, tracks, style };
}

// Start from a coherent ensemble. Vary weak subdivisions together, using
// the song's accents as candidates. Never rebuild a track the user locked.
export function localChoices(plan, part, tracks, energy, random = Math.random, styleId = null, previous = []) {
  const options = stylesFor(plan.meter);
  const preferred = options.find((style) => style.id === (styleId ?? part.style));
  const choose = (list) => list[Math.min(list.length - 1, Math.floor(random() * list.length))];
  const base = preferred ?? choose(options);
  const contrast = preferred ?? choose(options.filter((style) => style !== base));
  const { cells: size, group } = METERS[plan.meter];
  const strong = strongCells(plan.meter);
  const weak = [...part.rows[0]].map((_, i) => i).filter((i) => !strong.includes(i));
  const halfway = plan.meter === "5/8" ? 3 : size / 2, late = plan.meter === "5/8" ? 1 : size - group;
  const indices = TRACKS.filter(({ key }) => tracks.includes(key)).flatMap(({ rows }) => rows);
  const create = (style, second) => {
    const rows = [...part.rows];
    const drive = Math.max(0, Math.min(2, energy + (part.kind === "chorus" ? 1 : ["intro", "bridge", "end"].includes(part.kind) ? -1 : 0)));
    const shape = styleRows(style, drive).map((row) => [...row]);
    const nearby = choose(plan.parts);
    const reply = choose(weak);
    for (const i of indices) {
      const row = shape[i];
      if (i < 5) {
        for (const j of weak) {
          const accent = nearby.rows[i][j];
          if (accent !== "0" && random() < [0.08, 0.19, 0.34][drive]) row[j] = "1";
        }
      }
      if (i === 0 && second) row[reply] = "1";
      if (i === 3) {
        row[0] = "2";
        for (const j of weak) if (rows[0][j] !== "0" && random() < [0.35, 0.65, 0.9][drive]) row[j] = "1";
        if (second) row[reply] = "1";
      }
      if (i === 4 && second) {
        const spaces = weak.filter((j) => rows[3][j] === "0");
        row[spaces.length ? choose(spaces) : reply] = "1";
      }
      // Long layers articulate at most once more, with a different entrance
      // for strings and pad so they don't double every attack.
      if (i >= 5 && second) row[i === 5 ? halfway : late] = i === 5 ? "2" : "1";
      rows[i] = row.join("");
    }
    const guitar = second && style.guitar === base.guitar ? (base.guitar === "pick" ? "strum" : "pick") : style.guitar;
    const bass = second && style.bass === base.bass ? (base.bass === "connect" ? "octave" : "connect") : style.bass;
    return { rows, guitar, bass, fills: second && part.bars.length > 1 };
  };
  const a = create(base, false), b = create(contrast, true);
  const same = (left, right) => right && indices.every((i) => left.rows[i] === right.rows[i]);
  // A fixed style and sparse tracks can produce an identical pair. In that
  // case change a single pickup or sustained accent, never a locked row.
  if (indices.length && same(a, previous[0])) {
    const i = indices[0];
    const at = i >= 5 ? 0 : choose(weak);
    const hit = a.rows[i][at] === "1" ? "2" : "1";
    a.rows[i] = a.rows[i].slice(0, at) + hit + a.rows[i].slice(at + 1);
  }
  if (indices.length && same(a, b)) {
    const i = indices[0];
    const at = i >= 5 ? halfway : choose(weak);
    const hit = b.rows[i][at] === "2" ? "1" : "2";
    b.rows[i] = b.rows[i].slice(0, at) + hit + b.rows[i].slice(at + 1);
  }
  return [a, b];
}
