// Where in the song whoever plays is: which part, first of all, and then the line and the chord. From what sounds,
// heard by the microphone (songs-ear.js) or read from the keys (songs-keys.js), one look after another.
//
// Every chord of the sheet, in every tone and at several paces, is held at once, each as likely as what has been heard
// makes it. How long a chord lasts is not written on a sheet: it is guessed from its words, may be quite another, and
// is learnt while playing, as are the notes that whoever plays puts in each chord: what is learnt in a verse is known
// in the next one. Nothing is kept for another day: it was tried, and the sheet did not follow any better for it.

import { notesOf, splitChord } from "../songbook/model.js";
import { colours } from "./songs-chords.js";
import { HOP, scoreOf } from "./songs-ear.js";

const mod = (note) => ((note % 12) + 12) % 12;
const PACES = [0.45, 0.67, 1, 1.5, 2.2]; // times what is expected
const STAGES = 3; // a chord goes by in three steps: it may last half as long as expected, or twice
const UNIT = 0.6; // seconds a syllable lasts, more or less
const OVERTONES = [[0, 1], [7, 0.3], [4, 0.12]]; // of a note: its octaves, its twelfth, and the third over them

// Found with invented performances of the house's songs (tools/songbook_follow.mjs) and one real recording: there,
// the easier it is to go back, the more it mistakes a verse for the one before.
export const KNOBS = {
  trust: 1.1, // how much one look counts
  bass: 0.35, // of it, the left hand
  free: 0.12, // what is not in the song: this much more like it than any place of it
  skip: 0.03, // a chord left out
  line: 0.02, // from the end of a line, to the start of it again
  bis: 0.06, // or up to the one before: the last two lines again, as the sheet may not say
  half: 0.02, // from the end of a part, to its last four
  over: 0.1, // from where a written «bis» begins, past it
  again: 0.03, // from the end of a part, the same again
  other: 0.01, // or any other
  leap: 0.00003, // from anywhere, to the start of a line
  rest: 0.06, // from a chord to something that is not written
  back: 0.12, // and back
  past: 0.5, // of it, having been in place of the next chord: a wrong one
  stale: 100, // looks at the same sound before another says little: a long chord is not many proofs
  fresh: 0.55, // how alike two looks are, to be the same sound
  near: 0.35, // a part that is neither this one nor the next, to be shown: this much less likely
  margin: 1.4, // how much likelier than the part shown another has to be
  ahead: 1, // the same for the next one, when this one is at its end: better a little soon than late
  eager: 4, // on the last chord of a part, how much more likely the next one is taken to be
  stay: 0.42, // after stopping: on from there
  start: 0.33, // or from the start of the part
  settled: 0.1, // seconds, before showing it
  early: 0.8, // the same, when the part shown is not at its end: a wrong chord is not another part
  learn: 1, // how much is learnt from what is heard
  prior: 0.4, // how many times heard is worth what the words say of how long a chord lasts
  third: 1, // how much the third of a chord says, over its other notes
  colour: 0, // the tensions that may be played on it
  turned: 0, // and another bass
  calm: 0.006, // how fast the usual pace changes with the one heard
};

// With the keys themselves it is known which notes are played, and when. By the microphone the overtones of a chord are
// already so many tensions, and expecting more of them only confuses it: with the real recording, 46 % instead of 64.
const KEYED = {
  third: 1.8, colour: 0.2, turned: 0.3,
  idle: 0.5, // how likely a chord is to change while nothing is struck
  hit: 1.5, // when something is
  low: 3, // and when the left hand is
};

/** Around zero and of length one, so that the product of two says how alike they are, from -1 to 1. */
function centred(values) {
  const mean = values.reduce((sum, one) => sum + one, 0) / values.length;
  const out = Float32Array.from(values, (one) => one - mean);
  const size = Math.hypot(...out);
  return size > 1e-9 ? out.map((one) => one / size) : out;
}

/** What a chord sounds like: its notes, its third more than any, since it says if it is major or minor, and a little of
 * those a pianist adds to it (songs-chords.js); and in the left hand its bass, or else its root, its third or its fifth. */
function shapeOf(name, { third, colour, turned }) {
  const heard = notesOf(name), notes = new Float32Array(12), bass = new Float32Array(12);
  const root = mod(notesOf(splitChord(name).root)[0]);
  for (const note of new Set(heard.map(mod))) for (const [over, part] of OVERTONES) notes[mod(note + over)] += part * ([3, 4].includes(mod(note - root)) ? third : 1);
  for (const note of colours(name)) notes[note] += colour;
  for (const [over, part] of OVERTONES) bass[mod(heard[0] + over)] += part;
  for (const note of new Set(heard.map(mod))) if ([0, 3, 4, 6, 7, 8].includes(mod(note - root))) bass[note] += turned;
  return { notes: centred(notes), bass: centred(bass) };
}

/** Of each chord of `now`, which one of `before` it is, or -1: the most of them that follow one another in both. */
function pairs(before, now) {
  const [n, m] = [before.length, now.length], most = Array.from({ length: n + 1 }, () => new Uint16Array(m + 1));
  for (let i = n - 1; i >= 0; i--) for (let j = m - 1; j >= 0; j--) most[i][j] = before[i].name === now[j].name ? most[i + 1][j + 1] + 1 : Math.max(most[i + 1][j], most[i][j + 1]);
  const out = new Array(m).fill(-1);
  for (let i = 0, j = 0; i < n && j < m;) {
    if (before[i].name === now[j].name) out[j++] = i++;
    else if (most[i + 1][j] >= most[i][j + 1]) i++;
    else j++;
  }
  return out;
}

export class Place {
  constructor(song, { knobs = {}, seconds = null, score = scoreOf(song), keyed = false } = {}) {
    this.keyed = keyed;
    this.knobs = { ...KNOBS, ...(keyed && KEYED), ...knobs };
    this.score = score;
    const { chords, lines } = score;
    this.count = chords.length;
    this.names = [...new Set(chords.map((one) => one.name))];
    this.nameAt = Uint8Array.from(chords, (one) => this.names.indexOf(one.name));
    this.written = this.names.map((name) => shapeOf(name, this.knobs));
    this.shapes = this.names.map((name) => ({ notes: new Float32Array(12), bass: new Float32Array(12), seen: 0, name }));
    this.lineAt = Uint16Array.from(chords, (one) => one.line);
    this.sectionAt = Uint16Array.from(chords, (one) => lines[one.line].section);
    this.opens = []; // the first chord of each part
    this.partAt = new Uint16Array(this.count);
    chords.forEach((_, i) => {
      if (!i || this.sectionAt[i] !== this.sectionAt[i - 1]) this.opens.push(i);
      this.partAt[i] = this.opens.length - 1;
    });
    this.lineOpens = chords.map((_, i) => i).filter((i) => !i || this.lineAt[i] !== this.lineAt[i - 1]);
    this.lineOpen = Uint16Array.from(chords, (_, i) => this.lineOpens.findLast((from) => from <= i));
    // Where a «bis» goes up to, from the last chord of each line; and past one that is written, from where it begins.
    const above = (i, rows) => { const line = this.lineAt[i] - rows; return line >= 0 && lines[line].section === this.sectionAt[i] ? chords.findIndex((one) => one.line === line) : -1; };
    this.up = chords.map((_, i) => above(i, 1));
    this.far = chords.map((_, i) => above(i, 3));
    this.past = chords.map((_, i) => (lines[this.lineAt[i]].copy ? chords.findIndex((one) => one.line === this.lineAt[i] + lines[this.lineAt[i]].copy) : -1));
    // Chords in the same place of parts that are alike last the same.
    const like = this.opens.map((from, p) => chords.slice(from, this.opens[p + 1] ?? this.count).map((one) => one.name).join(" "));
    this.twinAt = chords.map((_, i) => `${like[this.partAt[i]].length}.${like.indexOf(like[this.partAt[i]])}.${i - this.opens[this.partAt[i]]}`);
    this.lasts = new Map(); // of each of those: { mean (in units), seen }
    this.long = Float32Array.from(chords, (one) => Math.max(1.5, one.to - one.from));
    this.unit = this.slow = seconds ? Math.max(0.2, Math.min(2, seconds / this.long.reduce((sum, one) => sum + one, 0))) : UNIT;
    this.size = this.count * STAGES;
    this.held = Array.from({ length: 12 * PACES.length }, () => new Float32Array(this.size));
    this.spare = PACES.map(() => new Float32Array(this.size));
    this.free = Array.from({ length: 12 }, () => new Float32Array(this.count)); // something not written, after each chord
    this.tones = new Float32Array(12).fill(0.03);
    this.tones[0] = 0.67; // the tone of the sheet, most likely
    this.likes = this.names.map(() => new Float32Array(12));
    this.share = this.names.map((_, n) => this.nameAt.reduce((sum, one) => sum + (one === n), 0) / this.count);
    this.sum = new Float32Array(this.count);
    this.loudest = this.quiet = this.turned = 0;
    this.pulse = 1;
    this.part = 0;
    this.entered = null;
    this.stand(0, 0.35);
  }

  get at() { return this.told; }

  /** Whoever plays says where they are: from that chord on, unless it is somewhere else (`elsewhere`). */
  stand(chord, elsewhere = 0.06) {
    const tones = this.tones.map((one) => one * 0.8 + 0.2 / 12);
    this.put(chord, tones, 1 - elsewhere, true);
    const each = elsewhere / (this.opens.length + this.lineOpens.length);
    for (const i of [...this.opens, ...this.lineOpens]) this.put(i, tones, each);
    this.part = this.partAt[chord];
    this.turned = 0;
    this.entered = null;
    this.settle(true);
  }

  /** The same, told by where in the words it is. */
  standAt(units, elsewhere) {
    const chord = this.score.chords.findLastIndex((one) => one.from <= units + 1e-6);
    this.stand(Math.max(0, chord), elsewhere);
  }

  /** Go on from `before`, which followed this song before it was changed: where it is, in what tone, how each chord is
   * played and how long it lasts. */
  goOn(before) {
    const same = pairs(before.score.chords, this.score.chords); // of each chord of now, which one it was, or -1
    for (const key of ["unit", "slow", "loudest", "quiet", "stopped"]) this[key] = before[key];
    this.tones.set(before.tones);
    this.names.forEach((name, n) => {
      const old = before.shapes[before.names.indexOf(name)];
      if (old && before.keyed === this.keyed) this.shapes[n] = { ...old, notes: old.notes.slice(), bass: old.bass.slice() };
    });
    same.forEach((was, i) => {
      const last = was < 0 ? null : before.lasts.get(before.twinAt[was]);
      if (!last || this.lasts.has(this.twinAt[i])) return;
      this.lasts.set(this.twinAt[i], { ...last });
      this.twinAt.forEach((twin, j) => { if (twin === this.twinAt[i]) this.long[j] = Math.max(1, Math.exp(last.mean)); });
    });
    let kept = 0;
    this.held.forEach((held, r) => {
      const old = before.held[r];
      same.forEach((was, i) => { for (let k = 0; k < STAGES; k++) kept += held[i * STAGES + k] = was < 0 ? 0 : old[was * STAGES + k]; });
    });
    this.free.forEach((free, t) => same.forEach((was, i) => { kept += free[i] = was < 0 ? 0 : before.free[t][was]; }));
    // What it was on has gone, or is called something else: what is in its place.
    const here = same.findLastIndex((was) => was >= 0 && was <= before.chord);
    const chord = Math.max(0, same[here] === before.chord ? here : Math.min(this.count - 1, here + 1));
    if (kept < 0.5) this.stand(chord, 0.2);
    else {
      this.part = this.partAt[chord];
      this.settle(true);
    }
  }

  put(chord, tones, mass, clear = false) {
    for (let t = 0; t < 12; t++) {
      PACES.forEach((_, v) => {
        const held = this.held[t * PACES.length + v];
        if (clear) held.fill(0);
        held[chord * STAGES] += tones[t] * mass * [0.08, 0.22, 0.4, 0.22, 0.08][v];
      });
      if (clear) this.free[t].fill(0);
    }
    if (clear) this.tones.set(tones);
  }

  hear(look) {
    const { notes, bass, loud, pitched = true, delay = 0, thin = false, struck = null } = look;
    this.loudest = Math.max(loud, this.loudest * 0.9985);
    const silent = !pitched || loud < Math.max(0.0004, this.loudest * 0.03);
    this.quiet = silent ? this.quiet + HOP : 0;
    if (silent) {
      if (this.quiet > 1.2 && !this.stopped) { this.stopped = true; this.entered = null; }
      if (this.quiet > 0.6) return this.told; // nobody plays: the song waits
    } else if (this.stopped) {
      this.stopped = false;
      this.resume();
    }
    const news = silent ? 0 : this.news(notes, bass);
    this.pulse = this.keyed && struck ? this.knobs[struck] : 1;
    this.move();
    if (!silent) this.weigh(centred(notes), centred(bass), (thin ? 0.25 : 1) * news);
    this.settle();
    if (!silent && !thin) this.study(notes, bass, delay);
    return this.told;
  }

  /** Playing again after a stop: on from there, or, as one does when practising, from the start of something. */
  resume() {
    const { knobs, count } = this;
    const { stay, start } = knobs;
    const part = this.partAt[this.chord];
    const mass = this.sum;
    for (let t = 0; t < 12; t++) {
      const tone = this.tones[t];
      if (tone < 1e-6) continue;
      for (let v = 0; v < PACES.length; v++) {
        const held = this.held[t * PACES.length + v];
        for (let i = 0; i < held.length; i++) held[i] *= stay;
      }
      for (let i = 0; i < count; i++) this.free[t][i] *= stay;
    }
    const tones = this.tones.map((one) => one * 0.95 + 0.05 / 12); // or in another tone
    const rest = 1 - stay - start;
    this.opens.forEach((i, p) => this.put(i, tones, start * mass.subarray(i, this.opens[p + 1] ?? count).reduce((sum, one) => sum + one, 0)));
    this.put(this.lineOpen[this.chord], tones, rest * 0.25);
    if (part + 1 < this.opens.length) this.put(this.opens[part + 1], tones, rest * 0.25);
    for (const i of this.opens) this.put(i, tones, rest * 0.35 / this.opens.length);
    for (const i of this.lineOpens) this.put(i, tones, rest * 0.15 / this.lineOpens.length);
  }

  /** What may have happened since the last look. */
  move() {
    const { count, size, knobs, spare, opens, lineOpens } = this;
    for (let t = 0; t < 12; t++) {
      if (this.tones[t] < 1e-6) continue;
      const free = this.free[t];
      let total = 0;
      for (const one of spare) one.fill(0);
      const enter = (i, v, mass) => { spare[v][i * STAGES] += mass; };
      const spread = (i, mass) => { enter(i, 1, mass * 0.25); enter(i, 2, mass * 0.5); enter(i, 3, mass * 0.25); };
      for (let v = 0; v < PACES.length; v++) {
        const held = this.held[t * PACES.length + v], into = spare[v];
        for (let i = 0; i < count; i++) {
          const go = Math.min(0.9, STAGES * HOP * this.pulse / (this.long[i] * this.unit * PACES[v]));
          for (let k = 0; k < STAGES; k++) {
            const mass = held[i * STAGES + k];
            if (mass < 1e-13) continue;
            total += mass;
            const on = mass * go;
            into[i * STAGES + k] += mass - on;
            if (k < STAGES - 1) { into[i * STAGES + k + 1] += on; continue; }
            // The chord is over. At the same pace or one beside it, to the next; or to where one goes at an end.
            const rest = on * knobs.rest;
            free[i] += rest;
            let left = on - rest;
            const last = i + 1 === count || this.partAt[i + 1] !== this.partAt[i];
            const next = (to, share) => {
              const mass = left * share;
              const slower = v ? 0.15 : 0, faster = v < PACES.length - 1 ? 0.15 : 0;
              enter(to, v, mass * (1 - slower - faster));
              if (slower) enter(to, v - 1, mass * slower);
              if (faster) enter(to, v + 1, mass * faster);
            };
            if (last) {
              const from = opens[this.partAt[i]];
              const up = this.up[i] > from ? knobs.bis : 0, far = this.far[i] > from ? knobs.half : 0;
              const usual = 1 - knobs.again - knobs.other - up - far;
              if (up) next(this.up[i], up);
              if (far) next(this.far[i], far);
              if (i + 1 < count) next(i + 1, usual); else into[i * STAGES + k] += left * usual;
              next(from, knobs.again);
              for (const to of opens) next(to, knobs.other / opens.length);
            } else {
              const ends = this.lineAt[i + 1] !== this.lineAt[i];
              const again = ends ? knobs.line : 0, skip = i + 2 < count ? knobs.skip : 0;
              const up = ends && this.up[i] >= 0 ? knobs.bis : 0, over = ends && this.past[i + 1] > 0 ? knobs.over : 0;
              next(i + 1, 1 - again - skip - up - over);
              if (up) next(this.up[i], up);
              if (over) next(this.past[i + 1], over);
              if (skip) next(i + 2, skip);
              if (again) next(this.lineOpen[i], again);
            }
          }
        }
      }
      for (let i = 0; i < count; i++) {
        if (free[i] < 1e-13) continue;
        total += free[i];
        const back = free[i] * knobs.back * HOP * 5;
        free[i] -= back;
        const past = i + 2 < count ? knobs.past : 0;
        if (past) spread(i + 2, back * past);
        spread(Math.min(count - 1, i + 1), back * (1 - past) * 0.75);
        spread(i, back * (1 - past) * 0.25);
      }
      const leap = total * knobs.leap;
      for (let v = 0; v < PACES.length; v++) {
        const held = this.held[t * PACES.length + v];
        for (let i = 0; i < size; i++) held[i] = spare[v][i] * (1 - knobs.leap);
      }
      for (const i of lineOpens) {
        const mass = leap / lineOpens.length;
        for (let v = 1; v < 4; v++) this.held[t * PACES.length + v][i * STAGES] += mass / 3;
      }
    }
  }

  /** How much another look at what sounds says: less and less, while it is the same. */
  news(notes, bass) {
    const now = centred(Float32Array.from(notes, (one, i) => one + 0.5 * bass[i]));
    const { same } = this;
    let alike = 0;
    if (same) { const size = Math.hypot(...same.sum) || 1; for (let i = 0; i < 12; i++) alike += now[i] * same.sum[i] / size; }
    if (!same || alike < this.knobs.fresh) { this.same = { sum: now, looks: 1 }; return 1; }
    for (let i = 0; i < 12; i++) same.sum[i] = same.sum[i] * 0.9 + now[i];
    return 1 / (1 + same.looks++ / this.knobs.stale);
  }

  /** Each place is as likely as its chord sounds like this. */
  weigh(notes, bass, count) {
    const { likes, knobs } = this;
    const usual = new Float32Array(12);
    const trust = knobs.trust * count;
    this.names.forEach((_, n) => {
      const shape = this.shapeNow(n);
      for (let t = 0; t < 12; t++) {
        let [a, b] = [0, 0];
        for (let i = 0; i < 12; i++) {
          const heard = (i + t) % 12;
          a += shape.notes[i] * notes[heard];
          b += shape.bass[i] * bass[heard];
        }
        likes[n][t] = Math.exp(trust * (a * (1 - knobs.bass) + b * knobs.bass));
        usual[t] += likes[n][t] * this.share[n];
      }
    });
    let total = 0;
    for (let t = 0; t < 12; t++) {
      if (this.tones[t] < 1e-6) { this.tones[t] = 0; continue; }
      let sum = 0;
      for (let v = 0; v < PACES.length; v++) {
        const held = this.held[t * PACES.length + v];
        for (let i = 0; i < this.count; i++) {
          const like = likes[this.nameAt[i]][t];
          for (let k = i * STAGES; k < (i + 1) * STAGES; k++) sum += held[k] *= like;
        }
      }
      const other = usual[t] * Math.exp(trust * knobs.free);
      const free = this.free[t];
      for (let i = 0; i < this.count; i++) sum += free[i] *= other;
      this.tones[t] = sum;
      total += sum;
    }
    if (!(total > 0 && Number.isFinite(total))) return void this.stand(this.chord ?? 0, 0.5); // nothing of it can be: from new
    for (let t = 0; t < 12; t++) {
      if (!this.tones[t]) { this.tones[t] = 1e-7; continue; }
      this.tones[t] = Math.max(this.tones[t] / total, 1e-7);
      for (let v = 0; v < PACES.length; v++) { const held = this.held[t * PACES.length + v]; for (let i = 0; i < held.length; i++) held[i] /= total; }
      for (let i = 0; i < this.count; i++) this.free[t][i] /= total;
    }
  }

  /** A chord as it is written and, the more it has been heard, as it is played. */
  shapeNow(n) {
    const { seen, notes, bass } = this.shapes[n], written = this.written[n];
    if (!seen) return written;
    const own = 0.75 * seen / (seen + 60);
    const mix = (a, b) => { const out = a.map((one, i) => one * (1 - own) + b[i] / seen * own); const size = Math.hypot(...out) || 1; return out.map((one) => one / size); };
    return { notes: mix(written.notes, notes), bass: mix(written.bass, bass) };
  }

  /** Where it is, out of all that may be. */
  settle(now = false) {
    const { sum, count, knobs } = this;
    sum.fill(0);
    let [pace, all, away] = [0, 0, 0];
    for (let t = 0; t < 12; t++) {
      if (this.tones[t] < 1e-6) continue;
      for (let v = 0; v < PACES.length; v++) {
        const held = this.held[t * PACES.length + v];
        let mass = 0;
        for (let i = 0; i < held.length; i++) { sum[i / STAGES | 0] += held[i]; mass += held[i]; }
        pace += mass * Math.log(PACES[v]);
        all += mass;
      }
      for (let i = 0; i < count; i++) { sum[i] += this.free[t][i]; away += this.free[t][i]; }
    }
    const parts = this.opens.map((from, p) => sum.subarray(from, this.opens[p + 1] ?? count).reduce((total, one) => total + one, 0));
    // Two verses alike are told apart by what came before: on from here, unless another place is clearly better.
    const worth = parts.map((mass, p) => (p === this.part || p === this.part + 1 ? mass : mass * knobs.near));
    const next = this.part + 1;
    if (next < worth.length && this.chord === this.opens[next] - 1) worth[next] *= knobs.eager; // its last chord
    const likely = worth.indexOf(Math.max(...worth));
    if (likely !== this.candidate) this.turned = 0;
    this.candidate = likely;
    const ending = likely === this.part + 1 && this.chord >= this.lineOpen[(this.opens[likely] ?? count) - 1];
    this.turned = likely !== this.part && worth[likely] > worth[this.part] * (ending ? knobs.ahead : knobs.margin) ? this.turned + HOP : 0;
    if (now || this.turned > (ending ? knobs.settled : knobs.early)) this.part = likely;
    const [from, to] = [this.opens[this.part], this.opens[this.part + 1] ?? count];
    let chord = from;
    for (let i = from; i < to; i++) if (sum[i] > sum[chord]) chord = i;
    // The line with most in it, near which the likeliest chord is looked for: one chord's own flicker does not move it.
    const lines = new Map();
    for (let i = from; i < to; i++) lines.set(this.lineAt[i], (lines.get(this.lineAt[i]) || 0) + sum[i]);
    const best = [...lines].reduce((a, b) => (b[1] > a[1] ? b : a));
    if (this.lineAt[chord] !== best[0]) { chord = -1; for (let i = from; i < to; i++) if (this.lineAt[i] === best[0] && (chord < 0 || sum[i] > sum[chord])) chord = i; }
    this.chord = chord;
    this.pace = Math.exp(all ? pace / all : 0);
    const tone = this.tones.indexOf(Math.max(...this.tones));
    const { from: starts, to: ends } = this.score.chords[chord];
    let [gone, here] = [0, 0];
    for (let t = 0; t < 12; t++) for (let v = 0; v < PACES.length; v++) {
      const held = this.held[t * PACES.length + v];
      for (let k = 0; k < STAGES; k++) { here += held[chord * STAGES + k]; gone += held[chord * STAGES + k] * (k + 0.5) / STAGES; }
    }
    const units = starts + (ends - starts) * (here ? gone / here : 0);
    const under = this.score.lines.findLast((one) => one.from <= units + 1e-6);
    const line = under && under.section === this.sectionAt[chord] ? under : this.score.lines[this.lineAt[chord]];
    this.told = {
      part: this.part, section: line.section, line: line.line, units, place: [this.sectionAt[chord], this.score.lines[this.lineAt[chord]].line, chord - this.lineOpen[chord]], chord, name: this.names[this.nameAt[chord]],
      sure: parts[this.part], lineSure: best[1], chordSure: sum[chord], waiting: away > 0.5, tone, toneSure: this.tones[tone],
    };
  }

  /** What is heard where it is quite sure is learnt: how each chord sounds here, and how long it lasts. */
  study(notes, bass) {
    const { knobs, chord, sum, told } = this;
    if (!knobs.learn) return;
    this.unit *= Math.exp(0.004 * Math.log(this.pace));
    this.unit = Math.max(0.15, Math.min(2.5, this.unit));
    this.slow *= Math.exp(knobs.calm * Math.log(this.unit * this.pace / this.slow));
    const sure = sum[chord] > 0.75 && told.toneSure > 0.9 && !told.waiting;
    if (sure) {
      const shape = this.shapes[this.nameAt[chord]];
      const a = centred(notes), b = centred(bass);
      for (let i = 0; i < 12; i++) { shape.notes[i] += a[(i + told.tone) % 12]; shape.bass[i] += b[(i + told.tone) % 12]; }
      shape.seen++;
      if (shape.seen > 400) { shape.seen /= 2; for (let i = 0; i < 12; i++) { shape.notes[i] /= 2; shape.bass[i] /= 2; } }
    }
    if (!this.entered) { if (sure) this.entered = { chord, looks: 0, whole: false }; return; }
    this.entered.looks++;
    if (!sure || chord === this.entered.chord) return;
    const { chord: before, looks, whole } = this.entered;
    if (whole && chord === before + 1) this.last(before, looks * HOP);
    this.entered = { chord, looks: 0, whole: chord === before + 1 };
  }

  last(chord, seconds) {
    // Against the pace of the last while, not that of this chord: one that lasts longer than expected would only say
    // that all goes slower.
    const key = this.twinAt[chord], units = Math.max(0.5, Math.min(60, seconds / this.slow));
    const { from, to } = this.score.chords[chord];
    const old = this.lasts.get(key) || { mean: Math.log(Math.max(1.5, to - from)), seen: this.knobs.prior };
    const seen = Math.min(6, old.seen + 1);
    const one = { mean: old.mean + (Math.log(units) - old.mean) / seen, seen };
    this.lasts.set(key, one);
    this.twinAt.forEach((twin, i) => { if (twin === key) this.long[i] = Math.max(1, Math.exp(one.mean)); });
  }
}
