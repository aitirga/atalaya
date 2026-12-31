// The chord some keys are, with its tensions and its bass, as a pianist would write it. Every root and kind is weighed
// by what it leaves unsaid: whether it is major or minor and what its bass is count most, then its seventh, and the
// plainest name stays, better one the song has already. A note that fits nowhere does not spoil it: it is left out of
// the name. No page here.

import { joinQuality, notesOf, shiftChord, splitChord, splitQuality } from "../songbook/model.js";

const mod = (note) => ((note % 12) + 12) % 12;

// What each kind has over its root: what makes it, the fifth, which may be left out if it is the usual one, and the
// tensions that are played on it. `odd` is how rare it is.
const KINDS = [
  { base: "", made: [4], fifth: 7, odd: 0, on: ["9"] },
  { base: "m", made: [3], fifth: 7, odd: 0, on: ["9"] },
  { base: "7", made: [4, 10], fifth: 7, odd: 0.1, on: ["b9", "9", "#9", "#11", "b13", "13", "b5", "#5"] },
  { base: "maj7", made: [4, 11], fifth: 7, odd: 0.1, on: ["9", "#11", "13", "#5"] },
  { base: "m7", made: [3, 10], fifth: 7, odd: 0.1, on: ["9", "11", "13"] },
  { base: "6", made: [4, 9], fifth: 7, odd: 0.3, on: ["9", "#11"] },
  { base: "m6", made: [3, 9], fifth: 7, odd: 0.3, on: ["9"] },
  { base: "m7b5", made: [3, 6, 10], odd: 0.25, on: ["9", "11", "b13"] },
  { base: "dim7", made: [3, 6, 9], odd: 0.2, on: [] },
  { base: "dim", made: [3, 6], odd: 0.3, on: [] },
  { base: "aug", made: [4, 8], odd: 0.4, on: [] },
  { base: "m(maj7)", made: [3, 11], fifth: 7, odd: 0.4, on: ["9", "11", "13"] },
  { base: "sus4", made: [5], fifth: 7, odd: 0.35, on: [], whole: true },
  { base: "sus2", made: [2], fifth: 7, odd: 0.45, on: [], whole: true },
  { base: "7sus4", made: [5, 10], fifth: 7, odd: 0.35, on: ["b9", "9", "13"] },
];
const OVER = { b9: 1, 9: 2, "#9": 3, 11: 5, "#11": 6, b5: 6, "#5": 8, b13: 8, 13: 9 };
const COST = { b9: 0.4, 9: 0.3, "#9": 0.5, 11: 0.4, "#11": 0.45, b5: 0.4, "#5": 0.4, b13: 0.5, 13: 0.35 };
const BARE = { triad: 0.5, plain: 0.15, rich: 0.05, sus: 0.65 }; // without its fifth
const LOW = { 3: 0.4, 4: 0.4, 7: 0.45, 6: 0.45, 8: 0.45 }; // over its third or its fifth
const SEVENTH = 0.45; // Am/G: the seventh is only in the bass
const FOREIGN = { triad: 1.2, more: 1.6 }; // C/D: over a bass that is not its own
const STRANGE = 0.9; // a note that no name of this kind has
const UNSAID = 0.75; // neither major nor minor: C, G and Bb
const MOST = 3; // tensions in a name

/** What it takes to call `steps`, over a root, one kind: { quality, cost }, or null. */
function wayOf(kind, steps) {
  const { base, made, fifth, on, odd, whole } = kind;
  const missing = made.filter((step) => !steps.has(step));
  const hasFifth = fifth !== undefined && steps.has(fifth);
  const third = made[0];
  if (!steps.has(0) || (whole && !hasFifth)) return null;
  if (missing.length && !(missing.length === 1 && missing[0] === third && (third === 3 || third === 4) && made.length > 1 && hasFifth && ![3, 4].some((step) => steps.has(step)))) return null;
  const left = [...steps].filter((step) => step && step !== fifth && !made.includes(step));
  const tensions = [];
  let cost = odd + missing.length * UNSAID;
  for (const step of left) {
    // The same key is a fifth that changes if there is no other, or a tension over the usual one.
    const names = on.filter((one) => OVER[one] === step && !(/5$/.test(one) && hasFifth));
    const name = left.length === 1 ? names.find((one) => /5$/.test(one)) || names[0] : names.find((one) => !/5$/.test(one)) || names[0];
    if (name) tensions.push(name);
    cost += name ? COST[name] : STRANGE;
  }
  if (left.length - tensions.length > steps.size / 3) return null;
  const altered = tensions.filter((one) => /[#b]/.test(one));
  if (fifth !== undefined && !hasFifth && !tensions.some((one) => /5$/.test(one))) cost += base.includes("sus") ? BARE.sus : made.length < 2 ? BARE.triad : tensions.length ? BARE.rich : BARE.plain;
  if (base === "7" && !hasFifth && altered.length > 2 && altered.length === tensions.length) return { quality: "7alt", cost: odd + 0.8 };
  // The highest natural one says that the ones under it may be there.
  const top = ["13", "11", "9"].find((one) => tensions.includes(one));
  let said = /^(m|maj)?7/.test(base) && base !== "m7b5" ? tensions.filter((one) => /[#b]/.test(one) || one === top) : tensions;
  if (said.length > MOST) { cost += said.length - MOST; said = said.slice(0, MOST); }
  return { quality: joinQuality(base, said), cost };
}

const kindOf = (quality) => (/^(dim|m7b5)/.test(quality) ? "dim" : /^m(?!aj)/.test(quality) ? "m" : "");
const rootAnd = (name) => { const parts = splitChord(name); return parts && parts.root + kindOf(parts.quality); };

/** The names the keys held (MIDI numbers) may have, the likeliest first: [{ name, cost }]. `song` has the chords it
 * goes with: between two for the same notes, C6 or Am7/C, the one the song has. */
export function namesOf(keys, song = []) {
  const played = [...new Set(keys.map(mod))];
  if (keys.length < 3 || played.length < 3) return [];
  if (played.some((one) => [1, 2, 3].every((step) => played.includes(mod(one + step))))) return []; // a hand laid on the keys
  const sorted = [...keys].sort((a, b) => a - b);
  const bass = mod(sorted[0]), upper = new Set(sorted.slice(1).map(mod));
  const own = new Set(song), like = new Set(song.map(rootAnd));
  const found = new Map();
  const offer = (root, way, more) => {
    if (!way) return;
    const note = shiftChord("C", root), name = note + way.quality + (root === bass ? "" : `/${shiftChord("C", bass)}`);
    const known = own.has(name) ? 0.35 : own.has(note + way.quality) ? 0.25 : like.has(note + kindOf(way.quality)) ? 0.15 : 0;
    const cost = way.cost + more - known;
    if (cost < (found.get(name) ?? Infinity)) found.set(name, cost);
  };
  for (const root of played) {
    const steps = new Set(played.map((one) => mod(one - root))), under = mod(bass - root);
    const over = new Set([...upper].map((one) => mod(one - root)));
    for (const kind of KINDS) {
      // Its bass is one of its notes; or it is apart, and the chord is what is over it.
      if (!under || kind.made.includes(under) || under === kind.fifth) offer(root, wayOf(kind, steps), under ? LOW[under] ?? 0.5 : 0);
      if (!under || upper.has(bass) || over.size < 3) continue;
      const way = wayOf(kind, over);
      const triad = kind.made.length < 2 || kind.base === "dim" || kind.base === "aug";
      const seventh = triad && (under === 10 || (under === 11 && !kindOf(kind.base)));
      offer(root, way, seventh ? SEVENTH : triad && !splitQuality(way?.quality ?? "")?.tensions.length ? FOREIGN.triad : FOREIGN.more);
    }
  }
  return [...found].map(([name, cost]) => ({ name, cost })).sort((a, b) => a.cost - b.cost);
}

/** The chord of the keys held, or null if nothing says one: three keys side by side, or two notes. */
export const chordOf = (keys, song = []) => namesOf(keys, song)[0]?.name ?? null;

/** The notes a chord may be played with, over C, besides its own: what a pianist adds without changing it. */
export function colours(name) {
  const parts = splitChord(name);
  if (!parts) return [];
  const root = mod(notesOf(parts.root)[0]), own = new Set(notesOf(parts.root + parts.quality).map((note) => mod(note - root)));
  const kind = kindOf(parts.quality);
  const dominant = own.has(10) && own.has(4);
  const added = kind === "dim" ? [9, 10] : kind === "m" ? [10, 2, 5, 9] : dominant ? [2, 9, 1, 3, 8, 6] : [2, 9, 11, 6, 10];
  return added.filter((step) => !own.has(step)).map((step) => mod(root + step));
}
