// Songs in the browser: chords read, named and moved, a line cut where its chords stand, and what the editor
// does to a song. No page here: the app's editor (js/views/song-editor.js) and the page of the songbook's QR
// (book.js) use the same. The server's side is songs/music.py, and both tests share their examples.
//
// A line is { text, chords: [{ at, name, doubt?, alt?, or?, mine? }], box? }: each chord stands over the letter
// `at`; one the reader was not sure of may bring what else it could say (`alt`). Whoever plays has a version of
// their own, with another chord for the same place (`or`) and chords that are only in it (`mine`). Names are kept in
// English notation (Am7, C/G, Cmaj7) and shown as C D E or as Do Re Mi. `box` is where the line is on its photo: [photo, left, top, right, bottom], the last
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
export const QUALITIES = ["", "m", "7", "maj7", "m7", "m7b5", "dim", "dim7", "aug", "sus4", "7sus4", "sus2", "6", "m6", "add9", "m(maj7)", "7alt"];
export const TENSIONS = ["b9", "9", "#9", "11", "#11", "b13", "13", "b5", "#5"];
const LONGEST_NAME = 24; // as songs/music.py
const LATIN = { C: "Do", D: "Re", E: "Mi", F: "Fa", G: "Sol", A: "La", B: "Si" };
const FROM_LATIN = { do: "C", re: "D", ré: "D", mi: "E", fa: "F", sol: "G", la: "A", si: "B" };
const STEPS = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const NAMES = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
// The root, what follows it, and after a slash the bass, or the chord under it (C/Daug).
const CANONICAL = /^([A-G])([#b]?)([^/]*(?:\/\d+)?)(?:\/([A-G])([#b]?)([^/]*))?$/;
const ORDER = "CDEFGAB";
const mod = (steps) => ((steps % 12) + 12) % 12;
const ROOT = "sol|do|re|ré|mi|fa|la|si|[a-g]";
const QUALITY = /^m?(?:maj|dim|aug|sus|add|alt|[#b]?\d{1,2}|[()/,])*$/;

/** The parts of a chord; null for what only starts like one ("Fin"). */
const known = (name) => {
  const match = CANONICAL.exec(name || "");
  return match && QUALITY.test(match[3]) && QUALITY.test(match[6] || "") ? match : null;
};

/** { root: "F#", quality: "m7", bass: "C#" }, or null when it is not a chord we know. */
export function splitChord(name) {
  const match = known(name);
  return match ? { root: match[1] + match[2], quality: match[3], bass: match[4] ? match[4] + match[5] + match[6] : "" } : null;
}

function readRoot(text) {
  const match = /^(sol|do|re|ré|mi|fa|la|si)/i.exec(text) || /^[a-g]/i.exec(text);
  if (!match) return null;
  const root = match[0].toLowerCase();
  const name = FROM_LATIN[root] || root.toUpperCase();
  const rest = text.slice(root.length);
  // Bb9 is the ninth of B flat, but nobody writes C flat nor F flat: Cb9 is C with its ninth lowered.
  const signed = /^[#b]/i.test(rest) && !("CF".includes(name) && /^b(5|9|13)/.test(rest));
  return { name: name + (signed ? rest[0].toLowerCase() : ""), rest: signed ? rest.slice(1) : rest, latin: root in FROM_LATIN };
}

function readQuality(rest, shouted) {
  if (/^\s+M$/.test(rest)) return ""; // "DO M" says it is major; "LAM", all together, is A minor
  let text = rest.replace(/(?<=\d)\s+(?=\d)/g, ",").replace(/\s+/g, "") // "Sol7 9"
    .replace(/[∆△]/g, "Δ").replace(/(?:Δ|7M)(?=9|11|13)/g, "maj").replace(/Δ7?|7M(?![aA])/g, "maj7").replace(/ø7?/g, "m7b5")
    .replace(/^\+5$/, "aug").replace(/(?<=[\d(,/])\+(?=\d)/g, "#") // C7+9
    .replace(/[°º]/g, "dim").replaceAll("+", "aug").replaceAll("ª", "")
    .replace(/^(mayor|major)(?=7)/i, "maj").replace(/^(mayor|major)/i, "").replace(/^(menor|minor|min)/i, "m");
  if (/^M(?!aj|AJ)/.test(text)) text = (shouted ? "m" : "maj") + text.slice(1);
  text = text.toLowerCase().replace(/^(mi|-)/, "m").replace(/aum(entado)?/g, "aug").replace(/dis(m(inuido)?)?/g, "dim").replaceAll("-", "b");
  text = text.replace(/\/(?=[#b])/g, ","); // C7(b9/b13): that slash is not a bass
  if (text === "maj") text = "";
  if (/^[#b]\d/.test(text)) text = `(${text.replace(/[()]/g, "")})`; // Cb5 would be the fifth of C flat
  return QUALITY.test(text) ? text : null;
}

/** A chord as somebody types it ("LAm", "Sol7", "Re-", "F#m/C#") in English notation, or null. */
export function readChord(written) {
  const text = String(written || "").replace(/[–−—]/g, "-").replaceAll("♯", "#").replaceAll("♭", "b")
    .replace(/[\s*.,;:]+$/, "").trim().replace(/^\(([^()]*)\)$/, "$1").trim()
    .replace(new RegExp(`^(${ROOT})\\s*(sostenido|bemol)`, "i"), (_, root, sign) => root + (sign.toLowerCase() === "sostenido" ? "#" : "b"))
    .replace(new RegExp(`(^|/)\\s*(${ROOT})\\s+(#|b(?!5|9|13))`, "gi"), "$1$2$3"); // "Si b", "Re/Fa #"
  if (!text || text.length > LONGEST_NAME) return null;
  const slash = text.lastIndexOf("/");
  const closed = text.slice(0, slash).split("(").length === text.slice(0, slash).split(")").length;
  const low = slash > 0 && closed ? readRoot(text.slice(slash + 1)) : null;
  const under = low && readQuality(low.rest, false); // C6/9 has none: its slash is part of the chord
  const bass = low && under !== null ? low.name + under : "";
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

/**
 * The chord `steps` semitones up or down. `letters` says how many letters that is in the song's key (tones below),
 * so that each note keeps the name it has there: F in C is Bb in F, never A#.
 */
export function shiftChord(name, steps, letters = null) {
  const match = known(name);
  if (!match || steps % 12 === 0) return name;
  const moved = (letter, sign) => {
    const to = mod(STEPS[letter] + ({ "#": 1, b: -1 }[sign] || 0) + steps);
    if (letters === null) return NAMES[to];
    const named = ORDER[(((ORDER.indexOf(letter) + letters) % 7) + 7) % 7];
    const off = mod(to - STEPS[named] + 6) - 6;
    const spelled = named + ({ 1: "#", "-1": "b", 0: "" }[off] ?? "x");
    return /x|E#|B#|Cb|Fb/.test(spelled) ? NAMES[to] : spelled;
  };
  const root = moved(match[1], match[2]);
  if (!match[4]) return root + match[3];
  // The bass is named from its chord: the third under an E is G#, wherever the song came from.
  const bass = letters === null ? moved(match[4], match[5]) : bassesOf(root)[mod(pitch(match[4] + match[5]) + steps)];
  return `${root}${match[3]}/${bass}${match[6]}`;
}

const delta = (quality) => quality.replace(/\(maj7\)|maj7/g, "Δ").replace(/maj(?=\d)/g, "Δ"); // Δ, mΔ, Δ9

/** The chord as it is read: "Cmaj7" is "CΔ", or "DoΔ" for who reads Do Re Mi. */
export function showChord(name, notation = "english", steps = 0, letters = null) {
  const shifted = shiftChord(name, steps, letters);
  const match = known(shifted);
  if (!match) return shifted;
  const said = (letter) => (notation === "latin" ? LATIN[letter] : letter);
  return said(match[1]) + match[2] + delta(match[3]) + (match[4] ? `/${said(match[4])}${match[5]}${delta(match[6])}` : "");
}

/** What is written over the letter; in the player's own version, with the other chord that can go there. */
export function chordLabel(chord, { notation, steps = 0, letters = null, mine = false } = {}) {
  const name = showChord(chord.name, notation, steps, letters);
  if (mine && chord.mine) return `(${name})`;
  return mine && chord.or ? `${name} (${showChord(chord.or, notation, steps, letters)})` : name;
}

// ---- what a chord is made of --------------------------------------------------------------------------

const BASES = ["m(maj7)", "7sus4", "m7b5", "maj7", "dim7", "7alt", "add9", "sus4", "sus2", "dim", "aug", "alt", "sus", "maj", "m7", "m6", "m", "7", "6", ""];
const ninth = { "": "7", m: "m7", maj: "maj7" }; // C9 is C7 with a ninth

/** { base: "7", tensions: ["b9", "#11"] }, or null when it is made in some other way. */
export function splitQuality(quality) {
  const whole = quality === "alt" ? "7alt" : quality === "6/9" ? "69" : quality === "mmaj7" ? "m(maj7)" : quality;
  if (/^add9/.test(whole)) return { base: "", tensions: ["9"], added: true };
  const base = BASES.find((one) => whole.startsWith(one));
  const rest = whole.slice(base.length).replace(/[(),/]/g, "");
  const tensions = rest.match(/[#b]?(?:11|13|5|9)/g) || [];
  if (tensions.join("") !== rest) return null;
  const natural = tensions.some((one) => !/[#b]/.test(one));
  return { base: natural && base in ninth ? ninth[base] : base, tensions };
}

/** The quality of a base with its tensions: 7 and 9 are "9", 7 with b9 and #11 is "7(b9,#11)". */
export function joinQuality(base, tensions) {
  const kept = TENSIONS.filter((one) => tensions.includes(one));
  if (!kept.length) return base;
  if (base === "6" && kept.length === 1 && kept[0] === "9") return "6/9";
  const [natural, ...others] = kept.filter((one) => !/[#b]/.test(one)).reverse(); // the highest says it has a seventh
  const short = { 7: "", m7: "m", maj7: "maj" }[base];
  const rest = kept.filter((one) => one !== natural || short === undefined);
  const start = natural && short !== undefined ? short + natural : base;
  if (!rest.length) return start;
  return rest.length === 1 && !others.length && /[#b]/.test(rest[0]) && start ? start + rest[0] : `${start}(${rest.join(",")})`;
}

/** What a chord becomes when one tension is put or taken. On a plain chord it makes a seventh, as C9 or C7b9. */
export function toggleTension(quality, tension) {
  const made = splitQuality(quality);
  if (!made) return quality + tension;
  if (made.added) return tension === "9" ? "" : joinQuality("7", ["9", tension]);
  const { base, tensions } = made;
  if (tensions.includes(tension)) return joinQuality(base, tensions.filter((one) => one !== tension));
  if (base === "" && tension === "#5") return "aug";
  if (base === "m" && tension === "b5") return "dim";
  if (base === "m7" && tension === "b5" && !tensions.length) return "m7b5";
  const under = { "": "7", m: "m7", "7alt": "7", sus4: "7sus4" }[base] ?? base;
  return joinQuality(tension === "b5" && base === "" ? "" : under, [...tensions, tension]);
}

// ---- the song's key -------------------------------------------------------------------------------------

export const KEYS = ["C", "Db", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B"];
const MINOR_KEYS = ["C", "C#", "D", "Eb", "E", "F", "F#", "G", "G#", "A", "Bb", "B"];
const MAJOR = [["", 0], ["m", 2], ["m", 4], ["", 5], ["", 7], ["m", 9], ["dim", 11]];
const MINOR = [["m", 0], ["dim", 2], ["", 3], ["m", 5], ["m", 7], ["", 7], ["", 8], ["", 10]];
const pitch = (name) => mod(STEPS[name[0]] + ({ "#": 1, b: -1 }[name[1]] || 0));
const kindOf = (quality) => (/^(dim|m7b5)/.test(quality) ? "dim" : /^m(?!aj)/.test(quality) ? "m" : "");

/** The key a song is in: the one somebody chose, or the one its chords fit best. Null without chords. */
export function keyOf(song) {
  if (song.key) return song.key;
  const chords = song.sections.flatMap((section) => section.lines.flatMap((line) => line.chords.filter((chord) => !chord.mine).map((chord) => splitChord(chord.name)))).filter(Boolean)
    .map(({ root, quality }) => ({ at: pitch(root), kind: kindOf(quality), seventh: /^(7|9|13)/.test(quality) }));
  if (!chords.length) return null;
  let best = { score: -1 };
  for (const minor of [false, true]) {
    for (let tonic = 0; tonic < 12; tonic++) {
      const scale = minor ? MINOR : MAJOR;
      const home = minor ? "m" : "";
      const fits = chords.reduce((sum, { at, kind, seventh }) => {
        const degree = mod(at - tonic);
        return sum + (scale.some(([one, step]) => one === kind && step === degree) ? 1 : 0) + (seventh && degree === 7 ? 0.5 : 0) + (degree === 0 && kind === home ? 0.3 : 0);
      }, 0) / chords.length;
      const end = (chord, worth) => (chord.at === tonic && chord.kind === home ? worth : 0);
      const score = fits + end(chords.at(-1), 0.35) + end(chords[0], 0.2);
      if (score > best.score + 1e-9) best = { score, tonic, minor };
    }
  }
  return best.minor ? `${MINOR_KEYS[best.tonic]}m` : KEYS[best.tonic];
}

/** The key `steps` semitones away, with the name it is usually written with. */
export const shiftKey = (key, steps) => {
  if (!key || mod(steps) === 0) return key;
  const to = mod(pitch(key) + steps);
  return key.endsWith("m") ? `${MINOR_KEYS[to]}m` : KEYS[to];
};

/** How many letters the song moves with those semitones, for shiftChord; null when its key is not known. */
export function lettersFor(song, steps) {
  const key = keyOf(song);
  return key ? ORDER.indexOf(shiftKey(key, steps)[0]) - ORDER.indexOf(key[0]) : null;
}

const LETTERS = [0, 1, 1, 2, 2, 3, 4, 4, 5, 5, 6, 6]; // that each interval over a root moves: E to G# is a third
/** The twelve notes from C, named as the basses of a chord: G# under an E, Ab under an F minor. */
export const bassesOf = (root) => Array.from({ length: 12 }, (_, at) => shiftChord(root, mod(at - pitch(root)), LETTERS[mod(at - pitch(root))]));

/** The shortest way from one key to another, in semitones: from C to A it is three down. */
export const wayTo = (from, to) => mod(pitch(to) - pitch(from) + 5) - 5;

// ---- a line on the page -----------------------------------------------------------------------------

/**
 * The line as words and gaps, cut where a chord stands:
 * [{ blank, parts: [{ text, from, chord: index | null, push, dash }] }]. `push` (in em) opens room before a
 * chord that would touch the one before it, and `dash` says that the room is inside a word. `measure(text, face)`
 * gives a width in em ("text" or "chord"). `mine` is the player's own version.
 */
export function layLine(line, { chords = true, measure, ...how }) {
  const { text } = line;
  const at = new Map();
  if (chords) {
    line.chords.forEach((chord, index) => {
      if (chord.mine && !how.mine) return;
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
        end = x + push + measure(chordLabel(line.chords[chord], how), "chord") + 0.35;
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
export function putChord(song, s, l, at, name, more = {}) {
  let index = -1;
  const next = withLine(song, s, l, (line) => {
    const chord = { ...more, at: Math.min(at, line.text.length), name };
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
  const { doubt, alt, ...sure } = chord;
  return putChord(dropChord(song, from.s, from.l, from.index), to.s, to.l, to.at, chord.name, sure);
}

/** In a line without words the chords have no letters: one goes before or after its neighbour. */
export function swapChord(song, s, l, index, by) {
  const to = index + by;
  if (!song.sections[s].lines[l].chords[to]) return [song, index];
  return [withLine(song, s, l, (line) => {
    const chords = [...line.chords];
    [chords[index], chords[to]] = [chords[to], chords[index]];
    return { ...line, chords };
  }), to];
}

/** The song in another key, with its chords written as they are in it. */
export const shiftSong = (song, steps, letters = lettersFor(song, steps)) => ({
  ...song,
  ...(song.key && { key: shiftKey(song.key, steps) }),
  sections: song.sections.map((section) => ({
    ...section,
    lines: section.lines.map((line) => ({ ...line, chords: line.chords.map((chord) => ({ ...chord, ...Object.fromEntries(["name", "alt", "or"].filter((one) => chord[one]).map((one) => [one, shiftChord(chord[one], steps, letters)])) })) })),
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
    for (const { at, doubt, alt, ...kept } of model.chords) {
      let place = sameBeat(model.text, at, line.text);
      while (place < line.text.length && chords.some((other) => other.at === place)) place++; // two in a shorter word
      chords.push({ ...kept, at: place });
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

/** The words of a section as they are sung: a chorus only named again is the one written out before it. */
export function wholeSection(song, index) {
  const section = song.sections[index];
  if (!section || section.lines.length || section.kind !== "chorus") return section;
  return song.sections.slice(0, index).findLast((one) => one.kind === "chorus" && one.lines.length) || section;
}

/** The first words of a song, for its card. */
export const firstWords = (song) => song.sections.flatMap((section) => section.lines).find((line) => line.text)?.text || "";
