// Songs in the browser: chords read, named and moved, a line cut where its chords stand, and what the editor
// does to a song. No page here: the app's editor (js/views/song-editor.js) and the page of the songbook's QR
// (book.js) use the same. The server's side is songs/music.py, and both tests share their examples.
//
// A line is { text, chords: [{ at, name, doubt?, alt? }], box? }: each chord stands over the letter `at`; one the
// reader was not sure of may bring what else it could say. Names are kept in English notation (Am7, C/G) and shown
// as Do Re Mi or as C D E. `box` is where the line is on its photo: [photo, left, top, right, bottom], the last
// four in thousandths of its size.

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
const ROOT = "sol|do|re|ré|mi|fa|la|si|[a-g]";
const QUALITY = /^m?(?:maj|dim|aug|sus|add|[#b]?\d{1,2}|[()/,])*$/;

/** The parts of a chord; null for what only starts like one ("Fin"). */
const known = (name) => {
  const match = CANONICAL.exec(name || "");
  return match && QUALITY.test(match[3]) ? match : null;
};

/** { root: "F#", quality: "m7", bass: "C#" }, or null when it is not a chord we know. */
export function splitChord(name) {
  const match = known(name);
  return match ? { root: match[1] + match[2], quality: match[3], bass: match[4] ? match[4] + match[5] : "" } : null;
}

function readRoot(text) {
  const match = /^(sol|do|re|ré|mi|fa|la|si)(b(?!\d)|#)?/i.exec(text) || /^([a-g])(b(?!\d)|#)?/i.exec(text);
  if (!match) return null;
  const root = match[1].toLowerCase();
  return { name: (FROM_LATIN[root] || root.toUpperCase()) + (match[2] || "").toLowerCase(), rest: text.slice(match[0].length), latin: root in FROM_LATIN };
}

function readQuality(rest, shouted) {
  if (/^\s+M$/.test(rest)) return ""; // "DO M" says it is major; "LAM", all together, is A minor
  let text = rest.replace(/\s+/g, "").replaceAll("Δ", "maj7").replace(/[°º]/g, "dim").replaceAll("ø", "m7b5").replaceAll("+", "aug").replaceAll("ª", "").replace(/^7M$/, "maj7")
    .replace(/^(mayor|major)(?=7)/i, "maj").replace(/^(mayor|major)/i, "").replace(/^(menor|minor|min)/i, "m");
  if (/^M(?!aj|AJ)/.test(text)) text = (shouted ? "m" : "maj") + text.slice(1);
  text = text.toLowerCase().replace(/^(mi|-)/, "m").replace(/aum(entado)?/g, "aug").replace(/dis(m(inuido)?)?/g, "dim").replaceAll("-", "b");
  if (text === "maj") text = "";
  return QUALITY.test(text) ? text : null;
}

/** A chord as somebody types it ("LAm", "Sol7", "Re-", "F#m/C#") in English notation, or null. */
export function readChord(written) {
  const text = String(written || "").replace(/[–−—]/g, "-").replaceAll("♯", "#").replaceAll("♭", "b")
    .replace(/[\s*.,;:]+$/, "").trim().replace(/^\(([^()]*)\)$/, "$1").trim()
    .replace(new RegExp(`^(${ROOT})\\s*(sostenido|bemol)`, "i"), (_, root, sign) => root + (sign.toLowerCase() === "sostenido" ? "#" : "b"))
    .replace(new RegExp(`(^|/)\\s*(${ROOT})\\s+(#|b(?!\\d))`, "gi"), "$1$2$3"); // "Si b", "Re/Fa #"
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
  const match = known(name);
  if (!match || steps % 12 === 0) return name;
  const moved = (letter, sign) => NAMES[(((STEPS[letter] + ({ "#": 1, b: -1 }[sign] || 0) + steps) % 12) + 12) % 12];
  return moved(match[1], match[2]) + match[3] + (match[4] ? `/${moved(match[4], match[5])}` : "");
}

/** The chord as it is read: "Am7" is "Lam7" for who reads Do Re Mi. */
export function showChord(name, notation = "latin", steps = 0) {
  const shifted = shiftChord(name, steps);
  const match = known(shifted);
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
      const { doubt, alt, ...sure } = { ...chord, ...changes };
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
    lines: section.lines.map((line) => ({ ...line, chords: line.chords.map((chord) => ({ ...chord, name: shiftChord(chord.name, steps), ...(chord.alt && { alt: shiftChord(chord.alt, steps) }) })) })),
  })),
});

export const textOf = (section) => section.lines.map((line) => line.text).join("\n");

const LONGEST = 200; // letters of a line, as the server keeps them (songs/music.py)

/** Text as the server will keep it, so that both count the same letters: a line too long goes on in the next. */
export const cleanText = (text) => text.normalize("NFC").replace(/\r\n?/g, "\n").replaceAll("\t", "    ")
  .replace(/[\u0000-\u0009\u000b-\u001f\u007f\u200b-\u200f\u2028-\u202e\ufeff\ud800-\uffff]/g, "")
  .split("\n").flatMap((line) => {
    const pieces = [];
    while (line.length > LONGEST) {
      const cut = line.lastIndexOf(" ", LONGEST);
      pieces.push(line.slice(0, cut > 0 ? cut : LONGEST));
      line = line.slice(cut > 0 ? cut + 1 : LONGEST);
    }
    return [...pieces, line];
  }).join("\n");

const count = (text, letter) => text.split(letter).length - 1;

/**
 * The section's lines after its words became `text`, typed, pasted or corrected: every chord stays over its
 * letter. What changed is what lies between the start and the end both texts share, so the chords before it
 * stay, those after it move along, and those inside stay as near as they can, or go with a line deleted whole.
 */
export function reflow(lines, text) {
  const before = lines.map((line) => line.text).join("\n");
  const after = cleanText(text);
  let head = 0;
  while (head < before.length && head < after.length && before[head] === after[head]) head++;
  let tail = 0;
  while (tail < before.length - head && tail < after.length - head && before.at(-1 - tail) === after.at(-1 - tail)) tail++;
  // "Noche" → "Una noche": what was written goes before a word that only lost its capital.
  let alike = tail;
  while (alike < before.length - head && alike < after.length - head && before.at(-1 - alike).toLowerCase() === after.at(-1 - alike).toLowerCase()) alike++;
  if (alike === before.length - head) tail = alike;
  const rest = before.length - tail;
  const gone = before.slice(head, rest);
  const added = after.length - tail - head;
  // A word written again where it was deleted: its chord waited there for it.
  const rewritten = !gone && /\S/.test(after[head] || "") && !/\S/.test(before[head - 1] || "") && !/\S/.test(before[head] || "");
  const chords = [];
  let base = 0;
  for (const line of lines) {
    const deleted = !added && !!line.text && gone.includes("\n") && base >= head && base + line.text.length <= rest;
    for (const chord of line.chords) {
      const place = base + Math.min(chord.at, line.text.length);
      if (place < head || (place === head && rewritten)) chords.push([place, chord]);
      else if (place >= rest) chords.push([place + after.length - before.length, chord]);
      else if (added > 0 || !gone.includes("\n") || !line.text || (place === head && !deleted)) chords.push([Math.min(place, head + added), chord]);
    }
    base += line.text.length + 1;
  }
  // Which line of before each one is, for what else a line knows: where it is on the photo.
  const texts = after.split("\n");
  const first = count(after.slice(0, head), "\n");
  const last = texts.length - 1 - count(after.slice(after.length - tail), "\n");
  const pushed = first !== last && (head === 0 || before[head - 1] === "\n"); // whole lines written before this one
  base = 0;
  return texts.map((words, i) => {
    const mine = chords.filter(([place]) => place >= base && place <= base + words.length).map(([place, chord]) => ({ ...chord, at: place - base }));
    base += words.length + 1;
    const was = i < first || (i === first && !pushed) ? lines[i] : i >= last ? lines[i - texts.length + lines.length] : null;
    return { text: words, chords: sorted(mine), ...(was?.box && { box: was.box }) };
  });
}

/** A section cut in several where its text has an empty line, as anybody writes verses. */
export function splitSection(section) {
  const parts = [[]];
  for (const line of section.lines) {
    if (line.text.trim() || line.chords.length) parts.at(-1).push(line);
    else if (parts.at(-1).length) parts.push([]);
  }
  const full = parts.filter((lines) => lines.length);
  return full.length > 1 ? full.map((lines) => ({ ...section, lines })) : [section];
}

// ---- the same tune with other words --------------------------------------------------------------------

const VOWELS = /[aeiouáéíóúàèìòùäëïöüâêîôûy]+/gi;
const TOGETHER = /^([pbcfgtdk][lr]|ch|ll|rr|t[zsx])$/i; // consonants that start a syllable together

/** The syllables of a line, one for each group of vowels: { start, vowel, after }, `after` being past its vowels. */
function syllables(text) {
  return [...text.matchAll(VOWELS)].map((match) => {
    const vowel = match.index;
    let run = vowel;
    while (run > 0 && /[\p{L}'’]/u.test(text[run - 1]) && !/^[aeiouáéíóúàèìòùäëïöüâêîôûy]$/i.test(text[run - 1])) run--;
    const opens = run === 0 || !/\p{L}/u.test(text[run - 1]); // nothing of the word comes before
    const own = opens ? vowel - run : TOGETHER.test(text.slice(vowel - 2, vowel)) && vowel - run >= 2 ? 2 : Math.min(1, vowel - run);
    return { start: vowel - own, vowel, after: vowel + match[0].length };
  });
}

/** Where a chord over `at` of one line goes in another: over the same syllable, and the same part of it. */
export function sameBeat(from, at, to) {
  if (at >= from.length) return to.length;
  if (from === to) return at;
  let place = at;
  while (place < from.length && !/[\p{L}\d]/u.test(from[place])) place++; // over a space or a «¡»: the word that follows
  const source = syllables(from);
  const target = syllables(to);
  if (!source.length || !target.length) return Math.min(at, to.length);
  let beat = source.findLastIndex((one) => one.start <= place);
  if (place >= from.length) return to.length;
  if (beat < 0) beat = 0;
  const mine = source[beat];
  // Counted from the nearer end: verses differ most in the middle.
  const there = target[Math.min(Math.max(beat > source.length / 2 ? target.length - (source.length - beat) : beat, 0), target.length - 1)];
  if (place <= mine.start) return there.start;
  if (place < mine.after) return there.vowel;
  const next = target[target.indexOf(there) + 1]?.start ?? to.length;
  let end = there.after; // over the consonants that close it
  while (end < next && end < to.length && /\p{L}/u.test(to[end])) end++;
  return end > there.after ? Math.min(there.after + place - mine.after, end - 1) : there.vowel;
}

/** The chords of one section over the words of another with the same tune, line by line. */
export const copyChords = (from, to) => ({
  ...to,
  lines: to.lines.map((line, i) => {
    const model = from.lines[i];
    if (!model) return line;
    const chords = [];
    for (const { at, name } of model.chords) {
      let place = sameBeat(model.text, at, line.text);
      while (place < line.text.length && chords.some((other) => other.at === place)) place++; // two in a shorter word
      chords.push({ at: place, name });
    }
    return { ...line, chords: sorted(chords) };
  }),
});

export const hasChords = (section) => section.lines.some((line) => line.chords.length > 0);
/** Every doubtful chord, in the order they are read: [{ s, l, index }]. */
export const doubtsOf = (song) => song.sections.flatMap((section, s) => section.lines.flatMap((line, l) => line.chords.flatMap((chord, index) => (chord.doubt ? [{ s, l, index }] : []))));
export const countDoubts = (song) => song.sections.reduce((sum, section) => sum + section.lines.reduce((n, line) => n + line.chords.filter((chord) => chord.doubt).length, 0), 0);

/** The song's chords, the most used first. */
export function chordsOf(song) {
  const seen = new Map();
  for (const section of song.sections) for (const line of section.lines) for (const { name } of line.chords) seen.set(name, (seen.get(name) || 0) + 1);
  return [...seen].sort((a, b) => b[1] - a[1]).map(([name]) => name);
}

/** The first words of a song, for its card. */
/** The words of a section as they are sung: a chorus only named again is the one written out before it. */
export function wholeSection(song, index) {
  const section = song.sections[index];
  if (!section || section.lines.length || section.kind !== "chorus") return section;
  return song.sections.slice(0, index).findLast((one) => one.kind === "chorus" && one.lines.length) || section;
}

export const firstWords = (song) => song.sections.flatMap((section) => section.lines).find((line) => line.text)?.text || "";
