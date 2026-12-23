// Songs in the browser: chords read, named and moved, a line cut where its chords stand, and what the editor
// does to a song. No page here: the app's editor (js/views/song-editor.js) and the page of the songbook's QR
// (book.js) use the same. The server's side is songs/music.py, and both tests share their examples.
//
// A line is { text, chords: [{ at, name, doubt? }] }: each chord stands over the letter `at`. Names are kept in
// English notation (Am7, C/G) and shown as Do Re Mi or as C D E.

export const KINDS = [
  { value: "verse", label: "Estrofa", icon: "list" },
  { value: "chorus", label: "Estribillo", icon: "repeat" },
  { value: "bridge", label: "Puente", icon: "wave" },
  { value: "intro", label: "Intro", icon: "play" },
  { value: "end", label: "Final", icon: "stop" },
];
export const labelOf = (kind) => KINDS.find((item) => item.value === kind)?.label || "Estrofa";

export const ROOTS = ["C", "D", "E", "F", "G", "A", "B"];
export const QUALITIES = ["", "m", "7", "m7", "maj7", "sus4", "sus2", "add9", "6", "dim", "aug"];
const LATIN = { C: "Do", D: "Re", E: "Mi", F: "Fa", G: "Sol", A: "La", B: "Si" };
const FROM_LATIN = { do: "C", re: "D", ré: "D", mi: "E", fa: "F", sol: "G", la: "A", si: "B" };
const STEPS = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
const CANONICAL = /^([A-G])([#b]?)([^/]*(?:\/\d+)?)(?:\/([A-G])([#b]?))?$/;
const QUALITY = /^m?(?:maj|dim|aug|sus|add|[#b]?\d{1,2}|[()/,])*$/;

/** { root: "F#", quality: "m7", bass: "C#" }, or null when it is not a chord we know. */
export function splitChord(name) {
  const match = CANONICAL.exec(name || "");
  return match && QUALITY.test(match[3]) ? { root: match[1] + match[2], quality: match[3], bass: match[4] ? match[4] + match[5] : "" } : null;
}

function readRoot(text) {
  const match = /^(sol|do|re|ré|mi|fa|la|si)(b(?!\d)|#)?/i.exec(text) || /^([a-g])(b(?!\d)|#)?/i.exec(text);
  if (!match) return null;
  const root = match[1].toLowerCase();
  return { name: (FROM_LATIN[root] || root.toUpperCase()) + (match[2] || "").toLowerCase(), rest: text.slice(match[0].length), latin: root in FROM_LATIN };
}

function readQuality(rest, shouted) {
  let text = rest.replace(/\s+/g, "").replace("Δ", "maj7").replace(/[°º]/, "dim").replace("ø", "m7b5").replace("+", "aug").replace(/^7M$/, "maj7");
  if (/^M(?!aj|AJ)/.test(text)) text = (shouted ? "m" : "maj") + text.slice(1);
  text = text.toLowerCase().replace(/^(menor|minor|min|mi(?!n)|-)/, "m").replace(/^(mayor|major)/, "").replaceAll("-", "b");
  if (text === "maj") text = "";
  return QUALITY.test(text) ? text : null;
}

/** A chord as somebody types it ("LAm", "Sol7", "Re-", "F#m/C#") in English notation, or null. */
export function readChord(written) {
  const text = String(written || "").trim().replaceAll("♯", "#").replaceAll("♭", "b")
    .replace(/^(sol|do|re|mi|fa|la|si|[a-g])\s*(sostenido|bemol)/i, (_, root, sign) => root + (sign.toLowerCase() === "sostenido" ? "#" : "b"));
  if (!text || text.length > 16) return null;
  const slash = text.lastIndexOf("/");
  const low = slash > 0 ? readRoot(text.slice(slash + 1)) : null;
  const bass = low && !low.rest.trim() ? low.name : "";
  const head = bass ? text.slice(0, slash) : text;
  const tries = [readRoot(head)];
  if (tries[0]?.latin && head[0].toUpperCase() in STEPS) {
    const sign = "#b".includes(head[1] || " ") ? head[1] : "";
    tries.push({ name: head[0].toUpperCase() + sign, rest: head.slice(1 + sign.length), latin: false });
  }
  for (const found of tries) {
    if (!found) continue;
    const quality = readQuality(found.rest, found.latin && head === head.toUpperCase() && head.length > 2);
    if (quality !== null) return found.name + quality + (bass ? `/${bass}` : "");
  }
  return null;
}

export function shiftChord(name, steps) {
  const match = CANONICAL.exec(name);
  if (!match || steps % 12 === 0) return name;
  const moved = (letter, sign) => NAMES[(((STEPS[letter] + ({ "#": 1, b: -1 }[sign] || 0) + steps) % 12) + 12) % 12];
  return moved(match[1], match[2]) + match[3] + (match[4] ? `/${moved(match[4], match[5])}` : "");
}

/** The chord as it is read: "Am7" is "Lam7" for who reads Do Re Mi. */
export function showChord(name, notation = "latin", steps = 0) {
  const shifted = shiftChord(name, steps);
  const match = CANONICAL.exec(shifted);
  if (!match || notation !== "latin") return shifted;
  return LATIN[match[1]] + match[2] + match[3] + (match[4] ? `/${LATIN[match[4]]}${match[5]}` : "");
}

// ---- a line on the page -----------------------------------------------------------------------------

/**
 * The line as words and gaps, cut where a chord stands:
 * [{ blank, parts: [{ text, from, chord: index | null, push, dash }] }]. `push` (in em) opens room before a
 * chord that would touch the one before it, and `dash` says that the room is inside a word. `measure(text, face)`
 * gives a width in em ("text" or "chord").
 */
export function layLine(line, { notation = "latin", steps = 0, chords = true, measure }) {
  const { text } = line;
  const at = new Map();
  if (chords) {
    line.chords.forEach((chord, index) => {
      const where = Math.min(chord.at, text.length);
      at.set(where, [...(at.get(where) || []), index]);
    });
  }
  const units = [];
  let x = 0;
  let end = 0;
  const place = (parts, from, words, indexes) => {
    (indexes.length ? indexes : [null]).forEach((chord, i, all) => {
      const last = i === all.length - 1;
      let push = 0;
      if (chord !== null) {
        push = Math.max(0, end - x);
        end = x + push + measure(showChord(line.chords[chord].name, notation, steps), "chord") + 0.35;
      }
      const piece = last ? words : "";
      parts.push({ text: piece, from, chord, push, dash: push > 0.42 && parts.length > 0 && !!piece.trim() });
      x += push + measure(piece, "text");
    });
  };
  for (const match of text.matchAll(/\S+|\s+/g)) {
    const start = match.index;
    const stop = start + match[0].length;
    const cuts = [start, ...[...at.keys()].filter((i) => i > start && i < stop).sort((a, b) => a - b), stop];
    const parts = [];
    for (let i = 0; i < cuts.length - 1; i++) {
      place(parts, cuts[i], text.slice(cuts[i], cuts[i + 1]), at.get(cuts[i]) || []);
      at.delete(cuts[i]);
    }
    units.push({ blank: !match[0].trim(), parts });
  }
  for (const [from, indexes] of at) {
    for (const index of indexes) {
      const parts = [];
      place(parts, from, "", [index]);
      units.push({ blank: false, parts });
    }
  }
  return units;
}

// ---- what the editor does to a song ------------------------------------------------------------------

const sorted = (chords) => chords.map((chord, i) => [chord, i]).sort((a, b) => a[0].at - b[0].at || a[1] - b[1]).map(([chord]) => chord);

/** The song with one of its lines changed by `change(line)`. */
export const withLine = (song, s, l, change) => ({
  ...song,
  sections: song.sections.map((section, i) => (i !== s ? section : { ...section, lines: section.lines.map((line, j) => (j !== l ? line : change(line))) })),
});

/** A chord put over a letter; one already there gives way to it. Returns [song, its index]. */
export function putChord(song, s, l, at, name) {
  let index = -1;
  const next = withLine(song, s, l, (line) => {
    const chord = { at: Math.min(at, line.text.length), name };
    const rest = line.text ? line.chords.filter((other) => other.at !== chord.at || chord.at === line.text.length) : line.chords;
    const chords = sorted([...rest, chord]);
    index = chords.indexOf(chord);
    return { ...line, chords };
  });
  return [next, index];
}

export const editChord = (song, s, l, index, changes) =>
  withLine(song, s, l, (line) => ({
    ...line,
    chords: line.chords.map((chord, i) => {
      if (i !== index) return chord;
      const { doubt, ...sure } = { ...chord, ...changes };
      return sure; // whoever touches a doubtful chord has looked at it
    }),
  }));

export const dropChord = (song, s, l, index) => withLine(song, s, l, (line) => ({ ...line, chords: line.chords.filter((_, i) => i !== index) }));

/** A chord carried to a letter of the same line or of another. Returns [song, its index there]. */
export function moveChord(song, from, to) {
  const chord = song.sections[from.s].lines[from.l].chords[from.index];
  const same = from.s === to.s && from.l === to.l;
  if (same && chord.at === to.at) return [song, from.index];
  return putChord(dropChord(song, from.s, from.l, from.index), to.s, to.l, to.at, chord.name);
}

export const shiftSong = (song, steps) => ({
  ...song,
  sections: song.sections.map((section) => ({
    ...section,
    lines: section.lines.map((line) => ({ ...line, chords: line.chords.map((chord) => ({ ...chord, name: shiftChord(chord.name, steps) })) })),
  })),
});

export const textOf = (section) => section.lines.map((line) => line.text).join("\n");

/**
 * The section's lines after its words became `text`, typed, pasted or corrected: every chord stays over its
 * letter. What changed is what lies between the start and the end both texts share, so the chords before it
 * stay, those after it move along, and those inside stay as near as they can, or go with a line deleted whole.
 */
export function reflow(lines, text) {
  const before = lines.map((line) => line.text).join("\n");
  const after = text.replaceAll("\r", "");
  let head = 0;
  while (head < before.length && head < after.length && before[head] === after[head]) head++;
  let tail = 0;
  while (tail < before.length - head && tail < after.length - head && before.at(-1 - tail) === after.at(-1 - tail)) tail++;
  const gone = before.slice(head, before.length - tail);
  const added = after.length - tail - head;
  const chords = [];
  let base = 0;
  for (const line of lines) {
    for (const chord of line.chords) {
      const place = base + Math.min(chord.at, line.text.length);
      if (place < head) chords.push([place, chord]);
      else if (place >= before.length - tail) chords.push([place + after.length - before.length, chord]);
      else if (added > 0 || !gone.includes("\n")) chords.push([Math.min(place, head + added), chord]);
    }
    base += line.text.length + 1;
  }
  base = 0;
  return after.split("\n").map((words) => {
    const mine = chords.filter(([place]) => place >= base && place <= base + words.length).map(([place, chord]) => ({ ...chord, at: place - base }));
    base += words.length + 1;
    return { text: words, chords: sorted(mine) };
  });
}

const VOWELS = /[aeiouáéíóúàèìòùäëïöüâêîôûy]+/gi;
const beats = (text) => [...text.matchAll(VOWELS)].map((match) => match.index);

/** Where a chord over `at` of one line goes in another: over the same syllable, counted by its vowels. */
export function sameBeat(from, at, to) {
  if (at >= from.length) return to.length;
  if (from === to) return at;
  const source = beats(from);
  const target = beats(to);
  if (!source.length || !target.length) return Math.min(at, to.length);
  let beat = source.findIndex((place) => place >= at);
  // Over the last consonants of a word: they belong to the vowel before them, not to the next word.
  const word = from.slice(at).search(/\s/);
  const end = word < 0 ? from.length : at + word;
  if (beat > 0 && source[beat] > end) beat -= 1;
  if (beat < 0) return to.length;
  // Counted from the nearer end: verses differ most in the middle.
  if (beat > source.length / 2) beat = target.length - (source.length - beat);
  const vowel = target[Math.min(Math.max(beat, 0), target.length - 1)];
  let start = vowel;
  if (!source.includes(at)) while (start > 0 && /[^\s]/.test(to[start - 1]) && !/[aeiouáéíóúàèòüï]/i.test(to[start - 1])) start--;
  return start;
}

/** The chords of one section over the words of another with the same tune, line by line. */
export const copyChords = (from, to) => ({
  ...to,
  lines: to.lines.map((line, i) => {
    const model = from.lines[i];
    if (!model) return line;
    const chords = model.chords.map(({ at, name }) => ({ at: sameBeat(model.text, at, line.text), name }));
    return { ...line, chords: chords.filter((chord, j) => chord.at === line.text.length || chords.findIndex((other) => other.at === chord.at) === j) };
  }),
});

export const hasChords = (section) => section.lines.some((line) => line.chords.length > 0);
export const countDoubts = (song) => song.sections.reduce((sum, section) => sum + section.lines.reduce((n, line) => n + line.chords.filter((chord) => chord.doubt).length, 0), 0);

/** The song's chords, the most used first. */
export function chordsOf(song) {
  const seen = new Map();
  for (const section of song.sections) for (const line of section.lines) for (const { name } of line.chords) seen.set(name, (seen.get(name) || 0) + 1);
  return [...seen].sort((a, b) => b[1] - a[1]).map(([name]) => name);
}

/** The first words of a song, for its card. */
export const firstWords = (song) => song.sections.flatMap((section) => section.lines).find((line) => line.text)?.text || "";
