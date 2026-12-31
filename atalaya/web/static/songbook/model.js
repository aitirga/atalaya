// Songs in the browser: chords read, named and moved, a line cut where its chords stand, and what the editor
// does to a song. No page here: the app's editor (js/views/song-editor.js) and the page of the songbook's QR
// (book.js) use the same. The server's side is songs/music.py, and both tests share their examples.
//
// A line is { text, chords: [{ at, name, doubt?, alt?, or?, mine? }], box? }: each chord stands over the letter
// `at`; one the reader was not sure of may bring what else it could say (`alt`). Whoever plays has a version of
// their own, with another chord for the same place (`or`) and chords that are only in it (`mine`). A line that ends
// in «(bis)» may have in `rep` the chords of each line sung again, when they are not the ones of the first time. Names are kept in
// English notation (Am7, C/G, Cmaj7) and shown as C D E or as Do Re Mi. `box` is where the line is on its photo: [photo, left, top, right, bottom], the last
// four in thousandths of its size.

// As they are printed: the book is in Basque.
export const KINDS = [
  { value: "verse", label: "Ahapaldia", icon: "list" },
  { value: "chorus", label: "Leloa", icon: "repeat" },
  { value: "bridge", label: "Zubia", icon: "wave" },
  { value: "intro", label: "Sarrera", icon: "play" },
  { value: "end", label: "Amaiera", icon: "stop" },
];
export const labelOf = (kind) => KINDS.find((item) => item.value === kind)?.label || "Ahapaldia";
export const MAX_NAME = 30;
/** What a part is called: the name it was given, or what it is. */
export const nameOf = (section) => section.name || labelOf(section.kind);

const AGAIN = /\s*(?:\(\s*(?:(bis)|[x×]\s*(\d)|(\d)\s*(?:[x×]|aldiz|veces))\s*\)|(?<=\s)(bis))([.,;:!?]*)\s*$/i;
/** A line without the «(bis)» at its end, and what is shown in its place: "bis", "×3" or nothing. */
export function sungAgain(line) {
  const match = AGAIN.exec(line.text);
  if (!match) return [line, ""];
  const text = line.text.slice(0, match.index) + match[5];
  const times = match[2] || match[3];
  return [{ ...line, text, chords: line.chords.map((chord) => ({ ...chord, at: Math.min(chord.at, text.length) })) }, times ? `×${times}` : "bis"];
}

export const ROOTS = ["C", "D", "E", "F", "G", "A", "B"];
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

/** Several chords written in a row, "C G A-7 | F"; none if one of them cannot be read. */
export function readChords(written) {
  if (readChord(written)) return [readChord(written)]; // "Si b"
  const found = String(written || "").split(/[\s|]+/).filter((one) => /[^–-]/.test(one)).map(readChord);
  return found.every(Boolean) ? found : [];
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

const BASES = ["m(maj7)", "maj7sus4", "maj7sus2", "7sus4", "7sus2", "6sus4", "6sus2", "m7b5", "maj7", "dim7", "7alt", "add9", "sus4", "sus2", "dim", "aug", "alt", "sus", "maj", "m7", "m6", "m", "7", "6", ""];
const ninth = { "": "7", m: "m7", maj: "maj7" }; // C9 is C7 with a ninth

/** { base: "7", tensions: ["b9", "#11"] }, or null when it is made in some other way. */
export function splitQuality(quality) {
  const whole = quality === "alt" ? "7alt" : quality === "6/9" ? "69" : quality === "mmaj7" ? "m(maj7)" : quality;
  const plain = /^(m?)\(?add9\)?$/.exec(whole);
  if (plain) return { base: plain[1], tensions: ["9"], added: true };
  const fifth = /^(maj7|7)?aug(7?)$/.exec(whole);
  if (fifth && (fifth[1] || fifth[2])) return { base: fifth[1] || "7", tensions: ["#5"] };
  const sus = /^(9|11|13)(sus[24])$/.exec(whole);
  if (sus) return { base: `7${sus[2]}`, tensions: [sus[1]] };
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
  const [only] = kept.length === 1 ? kept : [];
  if (only === "9" && base in { "": 1, 6: 1, m: 1 }) return { "": "add9", 6: "6/9", m: "m(add9)" }[base];
  if (only && !/[#b]/.test(only) && /^7sus/.test(base)) return only + base.slice(1);
  const [natural, ...others] = kept.filter((one) => !/[#b]/.test(one)).reverse(); // the highest says it has a seventh
  const short = { 7: "", m7: "m", maj7: "maj" }[base];
  const rest = kept.filter((one) => one !== natural || short === undefined);
  const start = natural && short !== undefined ? short + natural : base;
  if (!rest.length) return start;
  return rest.length === 1 && !others.length && /[#b]/.test(rest[0]) && start ? start + rest[0] : `${start}(${rest.join(",")})`;
}

// Semitones over the root.
const HEARD = {
  "": [0, 4, 7], maj: [0, 4, 7], m: [0, 3, 7], dim: [0, 3, 6], aug: [0, 4, 8], sus: [0, 5, 7], sus4: [0, 5, 7], sus2: [0, 2, 7],
  6: [0, 4, 7, 9], m6: [0, 3, 7, 9], "6sus4": [0, 5, 7, 9], "6sus2": [0, 2, 7, 9], 7: [0, 4, 7, 10], m7: [0, 3, 7, 10], maj7: [0, 4, 7, 11],
  "m(maj7)": [0, 3, 7, 11], "7sus4": [0, 5, 7, 10], "7sus2": [0, 2, 7, 10], "maj7sus4": [0, 5, 7, 11], "maj7sus2": [0, 2, 7, 11],
  m7b5: [0, 3, 6, 10], dim7: [0, 3, 6, 9], "7alt": [0, 4, 10, 13, 20], alt: [0, 4, 10, 13, 20], add9: [0, 4, 7, 14],
};
const OVER = { b9: 13, 9: 14, "#9": 15, 11: 17, "#11": 18, b13: 20, 13: 21 };

const LOWEST = 36; // the bass goes from this C to the B over it
const MIDDLE = 64; // around where the right hand plays

/** The notes of a chord, over its root: those of its body, and the tensions that go on top. */
function stepsOf(quality) {
  if (quality === "5") return [[0, 7], []]; // no third
  const made = splitQuality(quality) || { base: /^m(?!aj)/.test(quality) ? "m" : "", tensions: [] };
  const fifths = made.tensions.filter((one) => /5$/.test(one)).map((one) => ({ b5: 6, 5: 7, "#5": 8 })[one]);
  const steps = HEARD[made.base].filter((step) => !(fifths.length && step === 7));
  const over = [...steps.filter((step) => step > 11), ...made.tensions.map((one) => OVER[one]).filter(Boolean)];
  // As it is played: the eleventh takes the place of the third under it, and the thirteenth that of the fifth.
  const left = steps.filter((step) => step < 12 && !(step === 4 && over.includes(17)) && !(step === 7 && over.some((one) => one > 17)));
  return [[...left, ...fifths].sort((a, b) => a - b), over];
}

/** The notes a chord is heard with, as MIDI numbers from the lowest, as two hands play it: its bass, with the octave
 * where it does not rub, and the chord in the inversion that stays around the middle, so that one chord follows
 * another without leaps. */
export function notesOf(name) {
  const parts = splitChord(name);
  if (!parts) return [];
  const pitch = (note) => mod(STEPS[note[0]] + ({ "#": 1, b: -1 }[note[1]] || 0));
  const under = parts.bass ? splitChord(parts.bass) : null;
  const root = pitch(parts.root);
  const low = LOWEST + pitch((under || parts).root);
  const above = (note, over) => over + 1 + mod(note - over - 1); // the first one past `over`
  const [body, tensions] = stepsOf(parts.quality);
  const inner = under?.quality ? stepsOf(under.quality)[0].map((step) => low + 12 + step) : []; // C/Daug: a whole chord under it
  const floor = Math.max(54, ...inner);
  const kept = tensions.length && !under ? body.filter((step) => step) : body; // the bass has the root
  let best = null;
  for (let turn = 0; turn < kept.length; turn++) {
    const hand = [];
    for (const step of [...kept.slice(turn), ...kept.slice(0, turn), ...tensions]) hand.push(above(root + step, hand.at(-1) ?? floor));
    const far = Math.abs(hand.reduce((sum, note) => sum + note, 0) / hand.length - MIDDLE - tensions.length) + (hand[1] - hand[0] === 1 ? 4 : 0);
    if (!best || far < best.far) best = { far, hand };
  }
  const octave = inner.length || best.hand[0] < low + 12 || best.hand.some((note) => Math.abs(note - low - 12) < 3) ? [] : [low + 12];
  return [low, ...octave, ...inner, ...best.hand];
}

/** What a chord becomes when one tension is put or taken. On a plain chord it makes a seventh, as C9 or C7b9. */
export function toggleTension(quality, tension) {
  const made = splitQuality(quality);
  if (!made) return quality + tension;
  if (made.added) return tension === "9" ? made.base : joinQuality(`${made.base}7`, ["9", tension]);
  const { base, tensions } = made;
  if (tensions.includes(tension)) return joinQuality(base, tensions.filter((one) => one !== tension));
  if (base === "" && tension === "#5") return "aug";
  if (base === "m" && tension === "b5") return "dim";
  if (base === "m7" && tension === "b5" && !tensions.length) return "m7b5";
  const under = { "": "7", m: "m7", "7alt": "7", sus4: "7sus4" }[base] ?? base;
  return joinQuality(tension === "b5" && base === "" ? "" : under, [...tensions, tension]);
}

/** The buttons of a chord's kind: a third, a seventh or a ninth, each put over what the chord already has. */
export const KINDS_OF_CHORD = ["", "m", "7", "maj7", "6", "9", "sus4", "sus2", "dim", "m7b5", "aug", "7alt"];
const SEVENTHS = ["6", "7", "maj7"];

/** { third: "m", seventh: "7", tensions: [], added } of "m7"; null when it is made in some other way. */
export function kindOfChord(quality) {
  const made = splitQuality(quality);
  if (!made) return null;
  const { base, added = false } = made;
  let { tensions } = made;
  if (base === "7alt" || base === "m7b5") return { third: base, seventh: "7", tensions, added };
  if (base === "dim" || base === "dim7") return { third: "dim", seventh: base === "dim7" ? "7" : "", tensions, added };
  if (base === "aug" || (tensions.includes("#5") && ["7", "maj7", "6"].includes(base))) {
    tensions = tensions.filter((one) => one !== "#5");
    return { third: "aug", seventh: base === "aug" ? "" : base, tensions, added };
  }
  const sus = /^(maj7|7|6|)(sus[24]?)$/.exec(base);
  if (sus) return { third: sus[2] === "sus2" ? "sus2" : "sus4", seventh: sus[1], tensions, added };
  if (/^m(?!aj)/.test(base)) return { third: "m", seventh: base === "m(maj7)" ? "maj7" : base.slice(1), tensions, added };
  return { third: "", seventh: base === "maj" ? "" : base, tensions, added };
}

const baseOf = ({ third, seventh }) => {
  if (third === "7alt" || third === "m7b5") return third;
  if (third === "dim") return seventh ? "dim7" : "dim";
  if (third === "m") return seventh === "maj7" ? "m(maj7)" : `m${seventh}`;
  return third === "aug" ? seventh : seventh + third;
};

/** Which of the buttons a chord has on. */
export function pressedKinds(quality) {
  const kind = kindOfChord(quality);
  if (!quality || !kind) return quality ? [] : [""];
  const whole = kind.third === "7alt" || kind.third === "m7b5"; // they bring their seventh
  return [kind.third, whole ? "" : kind.seventh, kind.tensions.includes("9") && !kind.added ? "9" : ""].filter(Boolean);
}

/** What a chord becomes with one of those buttons: m and then 7 is m7, 7 and then sus4 is 7sus4, m7 without m is 7. */
export function pressKind(quality, button) {
  if (button === "" || !quality) return button;
  if (button === "9") return kindOfChord(quality)?.added ? joinQuality(splitQuality(quality).base === "m" ? "m7" : "7", ["9"]) : toggleTension(quality, "9");
  const kind = kindOfChord(quality);
  if (!kind) return button;
  const on = SEVENTHS.includes(button) ? "seventh" : "third";
  if (on === "seventh" && kind.third === "m7b5") return quality; // it is its seventh already
  if (on === "seventh" && kind.third === "7alt") return button;
  const next = { ...kind, [on]: kind[on] === button ? "" : button };
  if (kind.third === "m7b5" && next.third === "") next.seventh = "";
  if (button === "7alt" || button === "m7b5") return button === kind.third ? "" : button;
  if (button === "dim") next.tensions = kind.tensions.filter((one) => one !== "b5");
  if (button === "dim" && kind.third === "m7b5") next.seventh = "";
  const tensions = next.third === "aug" && next.seventh ? [...next.tensions, "#5"] : next.tensions;
  return next.third === "aug" && !next.seventh ? joinQuality("aug", next.tensions) : joinQuality(baseOf(next), tensions);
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

/** The chords that belong to a key, with their sevenths if the song uses them: what one looks for first. */
export function chordsOfKey(key, sevenths) {
  if (!key) return [];
  const minor = key.endsWith("m");
  const root = minor ? key.slice(0, -1) : key;
  const steps = minor
    ? [["m", "m7", 0, 0], ["dim", "m7b5", 2, 1], ["", "maj7", 3, 2], ["m", "m7", 5, 3], ["7", "7", 7, 4], ["", "maj7", 8, 5], ["", "7", 10, 6]]
    : [["", "maj7", 0, 0], ["m", "m7", 2, 1], ["m", "m7", 4, 2], ["", "maj7", 5, 3], ["7", "7", 7, 4], ["m", "m7", 9, 5], ["dim", "m7b5", 11, 6]];
  return steps.map(([plain, seventh, step, letters]) => shiftChord(root, step, letters) + (sevenths ? seventh : plain));
}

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
        end = x + push + measure(chordLabel(line.chords[chord], how), "chord") + (text ? 0.35 : 1); // with no words under them, chords are read apart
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

const shiftAll = (chords, steps, letters) => chords.map((chord) => ({ ...chord, ...Object.fromEntries(["name", "alt", "or"].filter((one) => chord[one]).map((one) => [one, shiftChord(chord[one], steps, letters)])) }));

/** The song in another key, with its chords written as they are in it. */
export const shiftSong = (song, steps, letters = lettersFor(song, steps)) => ({
  ...song,
  ...(song.key && { key: shiftKey(song.key, steps) }),
  sections: song.sections.map((section) => ({
    ...section,
    lines: section.lines.map((line) => ({ ...line, chords: shiftAll(line.chords, steps, letters), ...(line.rep && { rep: line.rep.map((chords) => shiftAll(chords, steps, letters)) }) })),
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
    return { text: words, chords: sorted(mine), ...(was?.box && { box: was.box }), ...(was?.rep && { rep: was.rep }) };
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
export function syllables(text) {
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

const lengthOf = (line) => syllables(line.text).length;
const away = (pairs) => pairs.reduce((sum, [a, b]) => sum + Math.abs(a - b), 0) / pairs.length;

/**
 * Which lines of two sections go together: [[lines of one], [lines of the other]]. As many in both, one with one.
 * With more in one, the tune may be sung again, or each line be written in two; otherwise those whose number of
 * syllables is most alike go together, in their order, and what is left over goes with none.
 */
export function pairLines(from, to) {
  const a = from.map(lengthOf);
  const b = to.map(lengthOf);
  if (a.length === b.length) return a.map((_, i) => [[i], [i]]);
  const [few, many] = a.length < b.length ? [a, b] : [b, a];
  const flip = (pairs) => (few === a ? pairs : pairs.map(([x, y]) => [y, x]));
  if (few.length > 1 && many.length % few.length === 0) {
    const times = many.length / few.length;
    if (away(many.map((count, i) => [count, few[i % few.length]])) <= 2) {
      return few === a ? many.map((_, i) => [[i % few.length], [i]]) : few.map((_, i) => [[i], [i]]);
    }
    if (times === 2 && away(few.map((count, i) => [count, many[2 * i] + many[2 * i + 1]])) <= 3) return flip(few.map((_, i) => [[i], [2 * i, 2 * i + 1]]));
  }
  const GAP = 3;
  const cost = Array.from({ length: a.length + 1 }, (_, i) => Array.from({ length: b.length + 1 }, (_, j) => (i && j ? 0 : (i + j) * GAP)));
  for (let i = 1; i <= a.length; i++) {
    for (let j = 1; j <= b.length; j++) cost[i][j] = Math.min(cost[i - 1][j - 1] + Math.abs(a[i - 1] - b[j - 1]), cost[i - 1][j] + GAP, cost[i][j - 1] + GAP);
  }
  const pairs = [];
  for (let i = a.length, j = b.length; i && j; ) {
    if (cost[i][j] === cost[i - 1][j - 1] + Math.abs(a[i - 1] - b[j - 1])) pairs.unshift([[--i], [--j]]);
    else if (cost[i][j] === cost[i - 1][j] + GAP) i--;
    else j--;
  }
  return pairs;
}

/** Where the chords of one section go in another, line by line: [{ at, chord }], or null for a line with no pair. */
function project(from, to) {
  const placed = to.lines.map(() => null);
  for (const [mine, theirs] of pairLines(from.lines, to.lines)) {
    const join = (lines) => lines.map((line) => line.text).join(" ");
    const source = join(mine.map((i) => from.lines[i]));
    const target = join(theirs.map((i) => to.lines[i]));
    const chords = [];
    let base = 0;
    for (const i of mine) {
      for (const chord of from.lines[i].chords) {
        let place = sameBeat(source, base + Math.min(chord.at, from.lines[i].text.length), target);
        if (chords.length) place = Math.min(target.length, Math.max(place, chords.at(-1).place + 1)); // two in a shorter word, in their order
        chords.push({ place, chord });
      }
      base += from.lines[i].text.length + 1;
    }
    base = 0;
    theirs.forEach((i, n) => {
      const { length } = to.lines[i].text;
      const last = n === theirs.length - 1;
      placed[i] = chords.filter(({ place }) => place >= base && (last || place <= base + length)).map(({ place, chord }) => ({ at: Math.min(place - base, length), chord }))
        .sort((one, other) => one.at - other.at);
      base += length + 1;
    });
  }
  return placed;
}

const settled = ({ doubt, alt, ...sure }) => sure;

/** The chords of one section over the words of another with the same tune. A line with no pair keeps its own. */
export function copyChords(from, to) {
  const placed = project(from, to);
  return { ...to, lines: to.lines.map((line, i) => (placed[i] ? { ...line, chords: placed[i].map(({ at, chord }) => ({ ...settled(chord), at })) } : line)) };
}

// ---- verses with the same tune change together ----------------------------------------------------------

const said = (chords) => chords.map((chord) => chord.name).join(" ");
const alike = (placed, line) => said(placed.map(({ chord }) => chord)) === said(line.chords);

/** Whether a section has the chords of another: both none yet, or at least half of its lines the same. */
function follows(from, to) {
  if (!hasChords(from)) return !hasChords(to) && ["verse", "chorus"].includes(from.kind);
  if (!hasChords(to)) return false;
  const lines = project(from, to).map((placed, i) => [placed || [], to.lines[i]]).filter(([placed, line]) => placed.length || line.chords.length);
  return lines.filter(([placed, line]) => alike(placed, line)).length * 2 >= lines.length;
}

/** The other sections of its kind that a change in this line reaches, those that have the same chords there. */
export function reachOf(song, s, l) {
  const from = song.sections[s];
  if (!from?.lines.length) return [];
  return song.sections.flatMap((to, i) => {
    if (i === s || to.kind !== from.kind || !to.lines.length || !follows(from, to)) return [];
    const placed = project(from, to);
    const there = pairLines(from.lines, to.lines).filter(([mine]) => mine.includes(l)).flatMap(([, theirs]) => theirs);
    return there.some((j) => alike(placed[j], to.lines[j])) ? [i] : [];
  });
}

/** Where a chord is in the sections it reaches: [{ s, l, index }]. */
export function twinsOf(song, s, l, index) {
  const chord = song.sections[s]?.lines[l]?.chords[index];
  if (!chord) return [];
  return reachOf(song, s, l).flatMap((i) => project(song.sections[s], song.sections[i]).flatMap((placed, j) => {
    const there = placed && alike(placed, song.sections[i].lines[j]) ? placed.findIndex((one) => one.chord === chord) : -1;
    return there < 0 ? [] : [{ s: i, l: j, index: there }];
  }));
}

/**
 * `after` with what changed in the chords of section `s` since `before` done too in the sections with the same
 * chords. Only the lines that had the same change, and there only what changed: the rest stay where they were.
 */
export function carryOver(before, after, s) {
  const from = before.sections[s];
  const now = after.sections[s];
  if (from === now || before.sections.some((section, i) => i !== s && section !== after.sections[i])) return after;
  return { ...after, sections: after.sections.map((to, i) => {
    if (i === s || to.kind !== from.kind || !to.lines.length || !follows(from, to)) return to;
    const was = project(from, to);
    const is = project(now, to);
    return { ...to, lines: to.lines.map((line, j) => {
      if (!was[j] || !alike(was[j], line)) return line;
      const gone = was[j].filter((one) => !is[j].some((other) => other.chord === one.chord));
      const come = is[j].filter((one) => !was[j].some((other) => other.chord === one.chord));
      const order = is[j].map((one) => was[j].findIndex((other) => other.chord === one.chord));
      if (!gone.length && !come.length && order.every((at, n) => at === n)) return line;
      const made = is[j].map((one, n) => {
        if (order[n] >= 0) return { ...line.chords[order[n]] };
        const old = gone.length === come.length ? gone[come.indexOf(one)] : null;
        if (!old) return { ...settled(one.chord), at: one.at, fresh: true };
        const own = line.chords[was[j].indexOf(old)];
        const same = ["name", "or", "mine"].every((what) => old.chord[what] === one.chord[what]);
        return { ...(same ? own : settled(one.chord)), at: old.at === one.at ? own.at : one.at, fresh: old.at !== one.at };
      });
      made.forEach((chord, n) => { // between its neighbours, whatever the syllables say
        const least = n ? made[n - 1].at + (made[n - 1].at < line.text.length ? 1 : 0) : 0;
        const next = made.slice(n + 1).find((other) => !other.fresh)?.at;
        if (chord.fresh && next !== undefined && next < line.text.length) chord.at = Math.min(chord.at, next - 1);
        chord.at = Math.min(line.text.length, Math.max(chord.at, least));
      });
      return { ...line, chords: made.map(({ fresh, ...chord }) => chord) };
    }) };
  }) };
}

/** A chord changed for another wherever it is. */
export const replaceChord = (song, from, to) => ({ ...song, sections: song.sections.map((section) => ({ ...section, lines: section.lines.map((line) => (line.chords.some((chord) => chord.name === from) ? { ...line, chords: line.chords.map((chord) => (chord.name === from ? { ...settled(chord), name: to } : chord)) } : line)) })) });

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

// ---- what is sung again, in full ------------------------------------------------------------------------
// As songs/music.py does for the PDF: the same examples test both.

const bare = (text) => text.normalize("NFD").toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
const wordsOf = (section) => bare(section.lines.map((line) => line.text).join(""));
const SHORT = /(?:\.{3}|…)[\s)\]]*$/; // «Araban bagare...», «Jin bedi gure artila (...)»

/** The section written out before this one that it only names («Leloa») or begins («Araban bagare...»), or null. */
function namedBy(sections, index) {
  const section = sections[index];
  const before = sections.slice(0, index);
  if (!section.lines.length) return section.kind === "chorus" ? before.findLast((one) => one.kind === "chorus" && one.lines.length && !namedBy(sections, sections.indexOf(one))) || null : null;
  const start = wordsOf(section);
  if (section.lines.length > 1 || !start || !SHORT.test(section.lines[0].text)) return null;
  return before.findLast((one) => one.lines.length > 1 && wordsOf(one).startsWith(start)) || null;
}

/** The words of a section as they are sung: one only named again is the one written out before it. */
export const wholeSection = (song, index) => (song.sections[index] && namedBy(song.sections, index)) || song.sections[index];

// A «(bis)»: the sheet does not say how many lines it takes. A long one is sung again alone; a short one is half of
// what is sung, and comes with the one before it. Whoever plays may say otherwise.
const LONG = 10; // syllables

const sameChords = (one, other) => one.length === other.length && one.every((chord, i) => ["at", "name", "or", "mine"].every((what) => chord[what] === other[i][what]));

/** What a line with a «(bis)» sings again: { times, count, usual, most }, `count` being its lines; null without one. */
function bisOf(lines, l) {
  const [plain, again] = sungAgain(lines[l]);
  const times = again === "bis" ? 2 : Number(again.slice(1));
  if (!plain.text || times < 2) return null;
  let most = 1;
  while (most <= l && !sungAgain(lines[l - most])[1]) most++;
  const usual = most === 1 || !lines[l - 1].text || syllables(plain.text).length >= LONG ? 1 : 2;
  const kept = (lines[l].rep?.length || 0) / (times - 1);
  return { times, usual, most, count: kept && Number.isInteger(kept) && kept <= most ? kept : usual };
}

/** The lines of a section with every «(bis)» written out. The line that had it keeps in `bis` what to put back, and
 * each one sung again says in `again` how many lines above its first time is. */
function openLines(lines) {
  return lines.flatMap((line, l) => {
    const bis = bisOf(lines, l);
    if (!bis) return [line];
    const { rep, ...plain } = sungAgain(line)[0];
    const kept = rep?.length === bis.count * (bis.times - 1) ? rep : null;
    const more = Array.from({ length: bis.count * (bis.times - 1) }, (_, i) => {
      const { text, chords, box } = sungAgain(lines[l - bis.count + 1 + (i % bis.count)])[0];
      return { text, chords: (kept?.[i] || chords).map((chord) => ({ ...settled(chord), at: Math.min(chord.at, text.length) })), ...(box && { box }), again: bis.count * (Math.floor(i / bis.count) + 1) };
    });
    return [{ ...plain, bis: { ...bis, l, text: line.text } }, ...more];
  });
}

/** The song as its chords are edited: with what each «(bis)» sings again in lines of its own. */
export const opened = (song) => ({ ...song, sections: song.sections.map((section) => (section.lines.some((_, l) => bisOf(section.lines, l)) ? { ...section, lines: openLines(section.lines) } : section)) });

/** Back from `opened`: a «(bis)» keeps the chords of the second time only if they are others, or other lines. */
export const closed = (song) => ({ ...song, sections: song.sections.map((section) => {
  if (!section.lines.some((line) => line.bis)) return section;
  return { ...section, lines: section.lines.flatMap(({ bis, again, ...line }, i) => {
    if (again) return [];
    if (!bis) return [line];
    const more = section.lines.slice(i + 1, i + 1 + bis.count * (bis.times - 1));
    const same = more.every((one, j) => sameChords(one.chords, section.lines[i + 1 + j - one.again].chords));
    return [{ ...line, text: bis.text, ...((bis.count !== bis.usual || !same) && { rep: more.map((one) => one.chords) }) }];
  }) };
}) });

/** The «(bis)» of line `l` takes `count` lines, there and in the parts like it. The song is as it is kept. */
export function stretchBis(song, s, l, count) {
  const from = song.sections[s];
  const was = bisOf(from.lines, l);
  return { ...song, sections: song.sections.map((section) => {
    const bis = section.kind === from.kind && section.lines.length === from.lines.length ? bisOf(section.lines, l) : null;
    if (!bis || bis.count !== was.count || bis.times !== was.times || count > bis.most) return section;
    return { ...section, lines: stretched(section.lines, l, bis, count) };
  }) };
}

/** The «(bis)» of line `l` sung `times` times in all. */
export function timesBis(song, s, l, times) {
  return { ...song, sections: song.sections.map((section, i) => {
    const bis = i === s && times > 1 && times < 10 ? bisOf(section.lines, l) : null;
    if (!bis || bis.times === times) return section;
    return { ...section, lines: section.lines.map((line, j) => {
      if (j !== l) return line;
      const { rep, ...plain } = sungAgain(line)[0];
      const more = rep?.length === bis.count * (bis.times - 1) && Array.from({ length: bis.count * (times - 1) }, (_, k) => rep[k] || rep[k % bis.count]);
      return { ...plain, text: `${plain.text} ${times === 2 ? "(bis)" : `(x${times})`}`, ...(more && { rep: more }) };
    }) };
  }) };
}

/** A change in what line `l` sings again (`change(song, s, l)`), done too in the parts with the same words. */
export const bisEverywhere = (song, s, l, change) =>
  sameParts(song, s).reduce((made, twin) => (twin.to[l] === null ? made : change(made, twin.s, twin.to[l])), change(song, s, l));

function stretched(lines, l, bis, count) {
  const old = lines[l].rep || [];
  const rep = Array.from({ length: count * (bis.times - 1) }, (_, i) => {
    const back = count - (i % count); // lines from the end of what is sung again
    const kept = back <= bis.count && old[Math.floor(i / count) * bis.count + bis.count - back];
    return kept || sungAgain(lines[l + 1 - back])[0].chords.map(settled);
  });
  return lines.map((line, i) => (i === l ? { ...line, rep } : line));
}

/** For line `i` of an opened section, the one it is as kept, and the line of the «(bis)» that sings it again or null. */
export function bisHere(lines, i) {
  const as = (at) => lines.slice(0, at).filter((line) => !line.again).length;
  if (lines[i].again) {
    const l = as(lines.slice(0, i).findLastIndex((line) => line.bis));
    return { l, bis: l };
  }
  const next = lines.findIndex((line, j) => j >= i && line.bis);
  return { l: as(i), bis: next >= 0 && next - i < lines[next].bis.count ? as(next) : null };
}

/** The «(bis)» of line `l` put or taken away; the others of its section go on taking the lines they took. */
export function setBis(song, s, l, on) {
  const before = song.sections[s].lines;
  let lines = before.map((line, i) => {
    if (i !== l) return line;
    const { rep, ...plain } = sungAgain(line)[0];
    return on ? { ...plain, text: `${plain.text} (bis)` } : plain;
  });
  before.forEach((_, i) => {
    const [was, now] = i === l ? [] : [bisOf(before, i), bisOf(lines, i)];
    if (was && now && was.count !== now.count && was.count <= now.most) lines = stretched(lines, i, was, was.count);
  });
  return { ...song, sections: song.sections.map((section, i) => (i === s ? { ...section, lines } : section)) };
}

/** The song without a part. If a later one only named it («Leloa»), that one is written out in its place. */
export function dropSection(song, s) {
  const heir = song.sections.findIndex((_, i) => i > s && namedBy(song.sections, i) === song.sections[s]);
  return { ...song, sections: song.sections.map((section, i) => (i === heir ? { ...section, lines: song.sections[s].lines } : section)).filter((_, i) => i !== s) };
}

/** `after` with what changed in the first time of a «(bis)» done in the others too, while they had the same chords. */
export function echo(before, after, s) {
  const [from, now] = [before.sections[s].lines, after.sections[s].lines];
  if (from.length !== now.length || !now.some((line) => line.again)) return after;
  const lines = now.map((line, i) => {
    const first = i - line.again;
    if (!line.again || !sameChords(from[i].chords, line.chords) || !sameChords(from[i].chords, from[first].chords) || sameChords(from[first].chords, now[first].chords)) return line;
    return { ...line, chords: now[first].chords.map(settled) };
  });
  return { ...after, sections: after.sections.map((section, i) => (i === s ? { ...section, lines } : section)) };
}

/** The same chord of a first time in the others: [{ s, l, index }]. */
export const echoesOf = (song, s, l, index) => (song.sections[s]?.lines || []).flatMap((line, i, lines) => (line.again && i - line.again === l && sameChords(line.chords, lines[l].chords) ? [{ s, l: i, index }] : []));

const wordsIn = (text) => [...text.matchAll(/\S+/g)].map((match) => [match.index, match[0]]);

/** The chords of a line over another with the same words, or all but one of them; null if they are others. */
function sameWords(from, to) {
  const [a, b] = [wordsIn(from.text), wordsIn(to.text)];
  if (a.length !== b.length || a.filter(([, word], i) => bare(word) !== bare(b[i][1])).length > (a.length > 1 ? 1 : 0)) return null;
  return from.chords.map((chord) => {
    const i = a.findLastIndex(([start]) => start <= chord.at);
    if (chord.at >= from.text.length || i < 0) return { ...settled(chord), at: i < 0 ? 0 : to.text.length };
    const [start, word] = b[i];
    return { ...settled(chord), at: Math.min(start + Math.min(chord.at - a[i][0], word.length), to.text.length) };
  });
}

/** The song as whoever plays reads it, from top to bottom: every part or line that comes again is written out where
 * it is sung, with its chords. The sections keep their places. */
export function unfolded(song) {
  const sections = song.sections.map((section, i) => {
    const { lines } = namedBy(song.sections, i) || section;
    return { ...section, lines: openLines(lines).map(({ bis, again, ...line }) => line) };
  });
  return { ...song, sections: lend(sections) };
}

// ---- the chords a sheet leaves out ----------------------------------------------------------------------
// Most sheets have them over the first verse only: the rest is sung to the same tune. A part with none takes those of
// one with the same words, wherever it is, or else of the one whose tune fits its syllables best. `lent` says from
// which: they are shown and followed, and are nobody's until somebody touches them.

const FITS = 4; // syllables a line, more or less, between two verses with the same tune
const CLOSE = 2; // and between a chorus and a verse, which seldom share it

/** How far the tune of one part is from the words of another, in syllables a line. */
function misfit(from, to) {
  const pairs = pairLines(from.lines, to.lines);
  const long = (lines, which) => which.reduce((sum, i) => sum + lengthOf(lines[i]), 0);
  const met = pairs.reduce((sum, [mine, theirs]) => sum + Math.abs(long(from.lines, mine) - long(to.lines, theirs)), 0);
  const left = (lines, side) => lines.reduce((sum, line, i) => sum + (pairs.some((pair) => pair[side].includes(i)) ? 0 : lengthOf(line)), 0);
  return (met + left(from.lines, 0) / 2 + left(to.lines, 1)) / Math.max(1, to.lines.filter((line) => line.text).length);
}

function lend(sections) {
  const own = sections.map((section) => section.lines.some((line) => line.text) && hasChords(section));
  const sung = (from, to) => {
    if (from.lines.length !== to.lines.length) return null;
    const placed = from.lines.map((line, j) => sameWords(line, to.lines[j]));
    return placed.includes(null) ? null : placed;
  };
  // The nearest before it first, and then those after it.
  const others = (i) => sections.map((_, k) => k).filter((k) => own[k] && k !== i).sort((a, b) => (a > i) - (b > i) || Math.abs(a - i) - Math.abs(b - i));
  return sections.map((section, i) => {
    if (!section.lines.some((line) => line.text)) return section;
    for (const k of others(i)) {
      const placed = sung(sections[k], section);
      if (!placed) continue;
      if (!own[i]) return { ...section, lent: k, lines: section.lines.map((line, j) => ({ ...line, chords: placed[j] })) };
      // With some of its own, only the lines left empty, if what it has agrees.
      const gaps = section.lines.map((line, j) => !line.chords.length && placed[j].length > 0);
      if (!gaps.includes(true) || section.lines.some((line, j) => line.chords.length && placed[j].length && said(line.chords) !== said(placed[j]))) continue;
      return { ...section, lentLines: gaps, lines: section.lines.map((line, j) => (gaps[j] ? { ...line, chords: placed[j] } : line)) };
    }
    if (own[i] || !["verse", "chorus", "bridge"].includes(section.kind)) return section;
    const kin = others(i).filter((k) => sections[k].kind === section.kind);
    const [from, limit] = kin.length ? [kin, FITS] : [others(i).filter((k) => ["verse", "chorus"].includes(sections[k].kind)), CLOSE];
    const fits = from.map((k) => [k, misfit(sections[k], section)]).filter(([, far]) => far <= limit);
    if (!fits.length) return section;
    const [k] = fits.reduce((best, one) => (one[1] < best[1] ? one : best));
    return { ...copyChords(sections[k], section), lent: k };
  });
}

/** The first words of a song, for its card. */
export const firstWords = (song) => song.sections.flatMap((section) => section.lines).find((line) => line.text)?.text || "";

// ---- parts with the same words ---------------------------------------------------------------------------

/**
 * The other parts that say the same as part `s`, whatever their accents, capitals and commas: [{ s, to }], with the
 * place in them of each of its lines, or null. A chorus may share only some lines, each in the same place; any other
 * part only counts when it is the same from beginning to end.
 */
export function sameParts(song, s) {
  const from = song.sections[s];
  const mine = from?.lines.map((line) => bare(line.text)) || [];
  if (!mine.some(Boolean)) return [];
  return song.sections.flatMap((part, i) => {
    if (i === s || part.kind !== from.kind) return [];
    const to = mine.map((words, l) => (part.lines[l] && bare(part.lines[l].text) === words ? l : null));
    const whole = part.lines.length === mine.length && !to.includes(null);
    return whole || (from.kind === "chorus" && to.some((there, l) => there !== null && mine[l])) ? [{ s: i, to }] : [];
  });
}

/**
 * What was written in a part, from the lines `before` to the lines `after`, done in its `twins` too: [{ s, to, lines }],
 * as `sameParts` tells them and with the lines they have. Only what changed is written there, each chord of theirs
 * staying over its letter; a line that was not the same is left alone.
 */
export function writeSame(before, after, twins) {
  const [was, now] = [before, after].map((lines) => lines.map((line) => line.text));
  let head = 0;
  while (head < was.length && head < now.length && was[head] === now[head]) head++;
  let tail = 0;
  while (tail < was.length - head && tail < now.length - head && was.at(-1 - tail) === now.at(-1 - tail)) tail++;
  const end = was.length - tail;
  const words = now.slice(head, now.length - tail);
  if (head === end && !words.length) return twins;
  return twins.map(({ to, lines, ...twin }) => {
    const there = to.slice(head, end);
    const start = head < end ? there[0] : head < was.length ? to[head] : lines.length;
    const together = start !== null && there.every((at, i) => at === start + i);
    // Lines written between two: both have to be there, one after the other.
    const between = head < end || (head === 0 ? start === 0 : to[head - 1] === start - 1);
    if (together && between) {
      const more = words.length - (end - head);
      const made = !words.length ? [] : head < end ? reflow(lines.slice(start, start + end - head), words.join("\n")) : words.map((text) => ({ text, chords: [] }));
      return { ...twin, to: [...to.slice(0, head), ...words.map((_, i) => start + i), ...to.slice(end).map((at) => at === null ? null : at + more)], lines: [...lines.slice(0, start), ...made, ...lines.slice(start + end - head)] };
    }
    if (words.length !== end - head) return { ...twin, to: [...to.slice(0, head), ...words.map(() => null), ...to.slice(end)], lines };
    const changed = new Map(there.flatMap((at, i) => (at === null || was[head + i] === words[i] ? [] : [[at, words[i]]])));
    return { ...twin, to, lines: lines.map((line, i) => (changed.has(i) ? reflow([line], changed.get(i))[0] : line)) };
  });
}

/**
 * Part `s` when its writing ends, as the parts it has become: an empty line separates two verses, and the ones at its
 * ends are nothing. A chorus left empty is the one before it sung again. Null if it stays as it is.
 */
export function tidyPart(song, s) {
  const section = song.sections[s];
  const parts = splitSection(section);
  if (parts.length > 1) return parts;
  const full = (line) => line.text.trim() || line.chords.length;
  const first = section.lines.findIndex(full);
  if (first < 0) {
    const sung = section.kind === "chorus" && section.lines.length > 0 && song.sections.slice(0, s).some((one) => one.kind === "chorus" && wordsOf(one));
    return sung ? [{ ...section, lines: [] }] : null;
  }
  const lines = section.lines.slice(first, section.lines.findLastIndex(full) + 1);
  return lines.length < section.lines.length ? [{ ...section, lines }] : null;
}

// ---- chords played on a piano ----------------------------------------------------------------------------

const RAISED = [0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6]; // letters over the tonic of a diminished chord, which leads up: C#dim in C

/** A chord told by its keys, which know no names, written as this song would: as it has it already, or as its key does. */
export function spelledIn(song, name) {
  const parts = splitChord(name);
  if (!parts) return name;
  const at = pitch(parts.root);
  const key = keyOf(song);
  const tonic = key?.replace(/m$/, "") || "C";
  const step = mod(at - pitch(tonic));
  const letters = parts.quality.startsWith("dim") || parts.quality === "m7b5" ? RAISED[step] : step === 6 ? 3 : LETTERS[step];
  const root = [...chordsOf(song), ...chordsOfKey(key)].map((one) => splitChord(one)?.root).find((one) => one && pitch(one) === at) || shiftChord(tonic, step, letters);
  return root + parts.quality + (parts.bass ? `/${bassesOf(root)[pitch(parts.bass)]}` : "");
}
