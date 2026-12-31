// What is being played, found in the song: the microphone's sound becomes how much there is of each of the twelve
// notes (`Ear`), and that is followed along the chords of the sheet (`Follower`). No page here, and no sound is kept:
// songs-listen.js joins it to the microphone and to the scroll.
//
// Chords are not named one by one, which fails with voices over them. Every place of the song, pace and tone is held
// at once, each as likely as what has been heard so far makes it (a Bayesian filter, as score followers use). So the
// tone may be any, since what tells places apart is how one chord follows another, and a wrong chord loses nothing.

import { isExtra, notesOf, opened, syllables, unfolded } from "../songbook/model.js";

const mod = (note) => ((note % 12) + 12) % 12;

// ---- the ear --------------------------------------------------------------------------------------------

export const HOP = 0.1; // seconds between two looks
const SIZE = 4096; // samples looked at, at about 12 kHz: a third of a second, enough to part the notes of a left hand
const LOW = 50;
const HIGH = 2000;
const BASS = 230; // Hz: under it, the left hand

/** Samples in at `rate`; out, every HOP: { notes, bass, loud }, both of 12. */
export class Ear {
  constructor(rate, onFrame) {
    this.step = Math.max(1, Math.round(rate / 12000));
    this.rate = rate / this.step;
    this.onFrame = onFrame;
    // A low pass before keeping one sample of each `step`, or what is above would be heard as other notes.
    const half = this.step * 8;
    this.taps = Float32Array.from({ length: 2 * half + 1 }, (_, i) => {
      const x = ((i - half) / this.step) * 0.8;
      return (x ? Math.sin(Math.PI * x) / (Math.PI * x) : 1) * (0.5 + 0.5 * Math.cos((Math.PI * (i - half)) / (half + 1)));
    });
    const sum = this.taps.reduce((all, one) => all + one, 0);
    this.taps.forEach((one, i) => { this.taps[i] = one / sum; });
    this.past = new Float32Array(this.taps.length);
    this.at = 0;
    this.count = 0;
    this.ring = new Float32Array(SIZE);
    this.head = 0;
    this.due = Math.round(this.rate * HOP);
    this.window = Float32Array.from({ length: SIZE }, (_, i) => 0.5 - 0.5 * Math.cos((2 * Math.PI * i) / SIZE));
    this.re = new Float32Array(SIZE);
    this.im = new Float32Array(SIZE);
    this.power = new Float32Array(SIZE / 2);
    this.tuning = [1, 0]; // how far from 440 the piano is, as an angle
  }

  hear(samples) {
    const { past, taps, step } = this;
    for (const sample of samples) {
      past[this.at] = sample;
      this.at = (this.at + 1) % past.length;
      if (++this.count < step) continue;
      this.count = 0;
      let sum = 0;
      for (let i = 0, j = this.at; i < taps.length; i++) {
        sum += taps[i] * past[j];
        if (++j === past.length) j = 0;
      }
      this.ring[this.head] = sum;
      this.head = (this.head + 1) % SIZE;
      if (--this.due) continue;
      this.due = Math.round(this.rate * HOP);
      this.onFrame(this.look());
    }
  }

  look() {
    const { re, im, power, ring, window } = this;
    let energy = 0;
    for (let i = 0; i < SIZE; i++) {
      const sample = ring[(this.head + i) % SIZE];
      energy += sample * sample;
      re[i] = sample * window[i];
      im[i] = 0;
    }
    transform(re, im);
    for (let i = 0; i < power.length; i++) power[i] = Math.hypot(re[i], im[i]);
    const notes = new Float32Array(12);
    const bass = new Float32Array(12);
    const wide = this.rate / SIZE;
    const off = Math.atan2(this.tuning[1], this.tuning[0]) / (2 * Math.PI);
    const turn = [0, 0];
    const last = Math.min(power.length - 3, Math.floor(HIGH / wide));
    // Estimate the noise floor in the same band. A clap or a fan can be louder than
    // the keys, but its energy is spread over many bins instead of a few narrow peaks.
    const first = Math.ceil(LOW / wide);
    let band = 0, tallest = 0;
    for (let i = first; i <= last; i++) {
      band += power[i] ** 2;
      tallest = Math.max(tallest, power[i]);
    }
    const floor = Math.max(tallest * 0.025, Math.sqrt(band / (last - first + 1)) * 0.75);
    let tonal = 0;
    for (let i = first; i <= last; i++) {
      const [a, b, c] = [power[i - 1], power[i], power[i + 1]];
      if (b < floor || b < a || b <= c) continue; // only the tops: the rest is noise, and breath
      const peak = i + (0.5 * (a - c)) / (a - 2 * b + c);
      if (peak * wide > 95 && power[i - 2] + power[i + 2] < b * 0.65) tonal += b * b;
      const pitch = 69 + 12 * Math.log2((peak * wide) / 440);
      const strong = Math.sqrt(b); // the ear's own measure: a loud voice does not cover the piano
      turn[0] += strong * Math.cos(2 * Math.PI * pitch);
      turn[1] += strong * Math.sin(2 * Math.PI * pitch);
      const near = Math.round(pitch - off);
      const inTune = Math.exp(-(((pitch - off - near) / 0.28) ** 2));
      const hertz = peak * wide;
      notes[mod(near)] += strong * inTune * Math.exp(-0.5 * (Math.log2(hertz / 400) / 1.1) ** 2);
      if (hertz < BASS) bass[mod(near)] += strong * inTune;
    }
    const pitched = tonal > 0.13 * band;
    if (pitched) this.tuning = this.tuning.map((one, i) => one * 0.99 + turn[i] * 0.01);
    return { notes, bass, pitched, delay: SIZE / (2 * this.rate), loud: Math.sqrt(energy / SIZE) };
  }
}

/** The Fourier transform of `re` and `im`, in place. */
function transform(re, im) {
  const size = re.length;
  for (let i = 1, j = 0; i < size; i++) {
    let bit = size >> 1;
    for (; j & bit; bit >>= 1) j ^= bit;
    j ^= bit;
    if (i < j) [re[i], re[j], im[i], im[j]] = [re[j], re[i], im[j], im[i]];
  }
  for (let span = 2; span <= size; span <<= 1) {
    const half = span >> 1;
    const [stepRe, stepIm] = [Math.cos((-2 * Math.PI) / span), Math.sin((-2 * Math.PI) / span)];
    for (let from = 0; from < size; from += span) {
      let [wRe, wIm] = [1, 0];
      for (let i = from; i < from + half; i++) {
        const [xRe, xIm] = [re[i + half] * wRe - im[i + half] * wIm, re[i + half] * wIm + im[i + half] * wRe];
        re[i + half] = re[i] - xRe;
        im[i + half] = im[i] - xIm;
        re[i] += xRe;
        im[i] += xIm;
        [wRe, wIm] = [wRe * stepRe - wIm * stepIm, wRe * stepIm + wIm * stepRe];
      }
    }
  }
}

// ---- the song -------------------------------------------------------------------------------------------

/**
 * The song as time: { lines, chords, starts, units }. A unit is about a syllable. Each line is { section, line, from,
 * to }, with the numbers it has in SongSheet; each chord, { name, from, to }, lasts until the next one. `starts` are
 * where the parts begin. Null if there are too few chords to follow.
 */
export function scoreOf(song) {
  const rows = [];
  const written = opened(song).sections; // the lines a «bis» sings again are known by `again` there
  unfolded(song).sections.forEach((section, s) => {
    if (isExtra(section)) return; // it may not come
    const shown = (line) => line.text || line.chords.length;
    const lines = section.lines.filter(shown), own = written[s].lines.filter(shown);
    lines.forEach((line, l) => {
      let copy = 0; // how many of them begin here
      if (own.length === lines.length && own[l].again && !own[l - 1]?.again) while (own[l + copy]?.again) copy++;
      rows.push({ line, s, l, long: syllables(line.text).length, copy });
    });
  });
  const sung = rows.filter((row) => row.long).map((row) => row.long).sort((a, b) => a - b);
  const usual = sung[sung.length >> 1] || 8;
  let units = 0;
  const lines = [];
  const chords = [];
  const starts = [];
  for (const { line, s, l, long, copy } of rows) {
    if (!l) starts.push(units);
    const beats = syllables(line.text);
    // Lines of a song last about the same, however many words they have; one of chords alone, what its chords do.
    const lasts = long ? (long + usual) / 2 + 1 : Math.max(4, line.chords.length * (usual / 2));
    const over = [...line.chords].sort((a, b) => a.at - b.at);
    const places = over.map((chord, i, all) => {
      if (!long) return i / all.length;
      const before = beats.filter((one) => one.after <= chord.at).length;
      return before / (long + all.filter((one) => one.at >= line.text.trimEnd().length).length);
    });
    places.forEach((place, i) => {
      if (i && place <= places[i - 1]) places[i] = Math.min(places[i - 1] + 1 / lasts, (places[i - 1] + 1) / 2);
      chords.push({ name: over[i].or || over[i].name, from: units + places[i] * lasts, line: lines.length });
    });
    lines.push({ section: s, line: l, from: units, to: units + lasts, ...(copy && { copy }) });
    units += lasts;
  }
  const known = chords.filter((chord) => notesOf(chord.name).length);
  if (new Set(known.map((chord) => chord.name)).size < 2 || known.length < 6) return null;
  known.forEach((chord, i) => { chord.to = known[i + 1]?.from ?? units; });
  return { lines, chords: known, starts, units };
}

const OVERTONES = [[0, 1], [7, 0.3], [4, 0.12]]; // of a note: its octaves, its twelfth, and the third over them

function shapeOf(name) {
  const heard = notesOf(name);
  const notes = new Float32Array(12);
  const bass = new Float32Array(12);
  for (const note of new Set(heard.map(mod))) for (const [over, part] of OVERTONES) notes[mod(note + over)] += part;
  for (const [over, part] of OVERTONES) bass[mod(heard[0] + over)] += part;
  return { notes: centred(notes), bass: centred(bass) };
}

/** Around zero and of length one, so that the product of two says how alike they are, from -1 to 1. */
function centred(values) {
  const mean = values.reduce((sum, one) => sum + one, 0) / values.length;
  const out = values.map((one) => one - mean);
  const size = Math.hypot(...out);
  return size > 1e-9 ? out.map((one) => one / size) : out;
}

// ---- following ------------------------------------------------------------------------------------------

const CELL = 0.5; // units
const UNIT = 0.6; // seconds a unit lasts, more or less: from one song to another it may be twice that, or half
const PACES = [0.4, 0.5, 0.63, 0.8, 1, 1.25, 1.57, 1.97, 2.47, 3.1]; // times the pace expected
// Found with simulated performances of the house's songs, voices and noise over them, and one real recording.
export const KNOBS = {
  trust: 1, // how much one look counts: little, since a sheet is never played as it is written
  bass: 0.3, // of it, the left hand
  shift: 0.02, // to a pace a little slower, or faster
  early: 0.02, // to the next chord a little before its time: one of the sheet left out, or hurried
  near: 3, // units before it
  wait: 0.012, // to what plays between two parts: a prelude, an interlude, somebody talking
  back: 0.1, // and back
  other: 0.1, // that is as like the song as any place of it, and this much more
  seam: 0.0003, // from the end of a part to the beginning of any: a verse again, or one left out
  leap: 0.00008, // from anywhere to a new part or a skipped chord
  clear: 2, // times another place has to be likelier than the one shown
  think: 1.5, // seconds, before going there
  ahead: 0.6, // seconds of strong, continuous evidence for skipping forward
  turn: 0.55, // how likely another part has to be
  settled: 0.5, // seconds, before saying so
};

const PRIOR = (() => {
  const all = PACES.map((times) => Math.exp(-0.5 * (Math.log(times) / 0.5) ** 2));
  const sum = all.reduce((a, b) => a + b, 0);
  return all.map((one) => one / sum);
})();

/** Follows a score. `hear(frame)` for each look; then `at` says where it is played. */
export class Follower {
  constructor(score, { seconds = score.units * UNIT, knobs = {} } = {}) {
    this.score = score;
    this.knobs = { ...KNOBS, ...knobs };
    this.cells = Math.ceil(score.units / CELL);
    this.pace = score.units / seconds; // units a second
    const names = [...new Set(score.chords.map((chord) => chord.name))];
    this.shapes = names.map(shapeOf);
    this.chordAt = new Uint16Array(this.cells);
    const begin = score.chords.map((chord) => Math.min(this.cells - 1, Math.max(0, Math.ceil(chord.from / CELL - 0.5))));
    this.entries = [...new Set(begin)];
    this.nextAt = new Uint16Array(this.cells); // where the next chord begins; at the last one, where it is
    let c = 0;
    for (let i = 0; i < this.cells; i++) {
      while (c < score.chords.length - 1 && score.chords[c + 1].from <= (i + 0.5) * CELL) c++;
      this.chordAt[i] = names.indexOf(score.chords[c].name);
      this.nextAt[i] = c < begin.length - 1 && begin[c + 1] - i <= this.knobs.near / CELL ? Math.max(i, begin[c + 1]) : i;
    }
    this.part = 0;
    this.share = names.map((_, n) => this.chordAt.reduce((sum, one) => sum + (one === n), 0) / this.cells); // of the song, each chord
    this.starts = score.starts.map((from) => Math.min(this.cells - 1, Math.round(from / CELL)));
    this.size = this.cells * PACES.length;
    this.held = Array.from({ length: 12 }, () => new Float32Array(this.size)); // [tone][pace, cell]
    this.waiting = Array.from({ length: 12 }, () => new Float32Array(this.starts.length));
    this.tones = new Float32Array(12).fill(1 / 12); // semitones over the sheet
    this.spare = new Float32Array(this.size);
    this.likes = this.shapes.map(() => new Float32Array(12));
    this.sum = new Float32Array(this.cells);
    this.loudest = 0;
    this.quiet = 0;
    this.place = 0;
    this.at = null;
    // A cold start may be in the middle of a verse. Reserve some initial probability
    // for every chord boundary, in every key. An explicit tap stays local.
    this.stand(0, 0.22);
  }

  /** Whoever plays says where they are, by moving the song: from there on, in any tone that is still likely. */
  stand(units, elsewhere = 0) {
    const near = units / CELL;
    const wide = 5 / CELL;
    const pace = PRIOR;
    const start = this.starts.findIndex((from) => Math.abs(from - near) < wide / 2);
    const cell = Float32Array.from({ length: this.cells }, (_, i) => Math.exp(-0.5 * ((i - near) / (wide / 2)) ** 2));
    const all = pace.reduce((sum, one) => sum + one, 0) * cell.reduce((sum, one) => sum + one, 0);
    const tones = this.tones.map((one) => one * 0.7 + 0.3 / 12); // it may be the tone that was wrong
    for (let t = 0; t < 12; t++) {
      pace.forEach((one, v) => cell.forEach((two, i) => { this.held[t][v * this.cells + i] = (tones[t] * one * two * (start < 0 ? 1 : 0.5)) / all; }));
      if (elsewhere) {
        const held = this.held[t];
        for (let i = 0; i < held.length; i++) held[i] *= 1 - elsewhere;
        pace.forEach((one, v) => {
          const mass = tones[t] * one * elsewhere / this.entries.length;
          for (const i of this.entries) held[v * this.cells + i] += mass;
        });
      }
      this.waiting[t].fill(0);
      if (start >= 0) this.waiting[t][start] = tones[t] * 0.5 * (1 - elsewhere);
    }
    this.tones.set(tones);
    this.ahead = this.doubt = this.turned = 0;
    this.place = units;
    this.part = Math.max(0, this.starts.findLastIndex((from) => from <= near + 1));
    this.settle();
  }

  hear({ notes, bass, loud, pitched = true, delay = 0 }) {
    if (!pitched) {
      this.quiet += HOP;
      this.ahead = 0;
      return this.at;
    }
    this.loudest = Math.max(loud, this.loudest * 0.9985);
    const silent = loud < Math.max(0.0004, this.loudest * 0.03);
    this.quiet = silent ? this.quiet + HOP : 0;
    if (this.quiet > 0.7) return this.at; // nobody plays: the song waits
    this.move();
    if (!silent) this.weigh(centred(notes), centred(bass));
    this.settle();
    // FFT evidence is centred half a window in the past. Project only the displayed
    // position, never feed the projection back into the filter.
    if (!this.at.waiting) this.at.units = Math.min(this.score.units, this.place + delay * this.at.pace);
    return this.at;
  }

  /** What may have happened since the last look. */
  move() {
    const { cells, starts, spare, knobs } = this;
    const ending = Math.round(3 / CELL);
    for (let t = 0; t < 12; t++) {
      if (this.tones[t] < 1e-6) continue;
      const held = this.held[t];
      const waiting = this.waiting[t];
      spare.fill(0);
      let total = 0;
      for (let v = 0; v < PACES.length; v++) {
        const go = Math.min(0.95, (this.pace * PACES[v] * HOP) / CELL);
        const slower = v ? knobs.shift : 0;
        const faster = v < PACES.length - 1 ? knobs.shift : 0;
        const base = v * cells;
        for (let i = 0; i < cells; i++) {
          const mass = held[base + i];
          if (mass < 1e-12) continue;
          total += mass;
          const early = mass * knobs.early;
          const on = i < cells - 1 ? (mass - early) * go : 0;
          const stay = mass - early - on;
          spare[base + this.nextAt[i]] += early;
          const same = 1 - slower - faster;
          spare[base + i] += stay * same;
          if (on) spare[base + i + 1] += on * same;
          if (slower) {
            spare[base - cells + i] += stay * slower;
            if (on) spare[base - cells + i + 1] += on * slower;
          }
          if (faster) {
            spare[base + cells + i] += stay * faster;
            if (on) spare[base + cells + i + 1] += on * faster;
          }
        }
      }
      // A missed line can restart on any chord, not necessarily a section boundary.
      // Keep seam jumps targeted at the starts of sections.
      let leap = total * knobs.leap * 0.5;
      for (let i = 0; i < spare.length; i++) spare[i] *= 1 - knobs.leap;
      for (let v = 0; v < PACES.length; v++) {
        const mass = leap * PRIOR[v] / this.entries.length;
        for (const i of this.entries) spare[v * cells + i] += mass;
      }
      for (const to of [...starts.slice(1), cells]) {
        for (let v = 0; v < PACES.length; v++) {
          for (let i = Math.max(0, to - ending); i < to; i++) {
            leap += spare[v * cells + i] * knobs.seam;
            spare[v * cells + i] *= 1 - knobs.seam;
          }
        }
      }
      starts.forEach((from, s) => {
        // At the seam of two parts something may be played that is not written; the song goes on after it.
        for (let v = 0; v < PACES.length; v++) {
          for (let i = Math.max(0, from - ending); i < from; i++) {
            const out = spare[v * cells + i] * knobs.wait;
            spare[v * cells + i] -= out;
            waiting[s] += out;
          }
        }
        const back = waiting[s] * knobs.back * HOP * 2;
        waiting[s] -= back;
        for (let v = 0; v < PACES.length; v++) spare[v * cells + from] += (back + leap / starts.length) * PRIOR[v];
      });
      held.set(spare);
    }
  }

  /** Each place is as likely as its chord sounds like this. */
  weigh(notes, bass) {
    const { cells, likes, shapes, knobs } = this;
    const usual = new Float32Array(12); // how like this the song is, wherever it is
    shapes.forEach((shape, c) => {
      for (let t = 0; t < 12; t++) {
        let [a, b] = [0, 0];
        for (let n = 0; n < 12; n++) {
          const heard = mod(n + t);
          a += shape.notes[n] * notes[heard];
          b += shape.bass[n] * bass[heard];
        }
        const like = a * (1 - knobs.bass) + b * knobs.bass;
        likes[c][t] = Math.exp(knobs.trust * like);
        usual[t] += likes[c][t] * this.share[c];
      }
    });
    let total = 0;
    for (let t = 0; t < 12; t++) {
      const held = this.held[t];
      let sum = 0;
      if (this.tones[t] >= 1e-6) {
        for (let i = 0; i < cells; i++) {
          const like = likes[this.chordAt[i]][t];
          for (let at = i; at < held.length; at += cells) sum += held[at] *= like;
        }
        const other = usual[t] * Math.exp(knobs.trust * knobs.other);
        for (let s = 0; s < this.starts.length; s++) sum += this.waiting[t][s] *= other;
      }
      this.tones[t] = sum;
      total += sum;
    }
    for (let t = 0; t < 12; t++) {
      const given = this.tones[t] < 1e-6; // up: only a finger brings that tone back
      this.tones[t] = Math.max(this.tones[t] / total, 1e-7);
      if (given) continue;
      const held = this.held[t];
      for (let i = 0; i < held.length; i++) held[i] /= total;
      for (let s = 0; s < this.starts.length; s++) this.waiting[t][s] /= total;
    }
  }

  /** Where it is, out of all that may be. */
  settle() {
    const { cells, sum } = this;
    sum.fill(0);
    let [pace, all, waits] = [0, 0, 0];
    for (let t = 0; t < 12; t++) {
      if (this.tones[t] < 1e-6) continue;
      const held = this.held[t];
      for (let v = 0; v < PACES.length; v++) {
        let part = 0;
        for (let i = 0; i < cells; i++) { sum[i] += held[v * cells + i]; part += held[v * cells + i]; }
        pace += part * Math.log(PACES[v]);
        all += part;
      }
      this.starts.forEach((from, s) => { sum[from] += this.waiting[t][s]; waits += this.waiting[t][s]; });
    }
    // The heaviest stretch of about two lines, and its middle; the one it was in, unless another is clearly heavier.
    const wide = Math.round(8 / CELL);
    const weigh = (middle) => {
      let [mass, at] = [0, 0];
      for (let i = Math.max(0, middle - wide); i <= Math.min(cells - 1, middle + wide); i++) { mass += sum[i]; at += sum[i] * (i + 0.5); }
      return [mass, mass ? at / mass : middle];
    };
    let best = [0, 0];
    for (let middle = 0; middle < cells; middle += wide >> 1) {
      const found = weigh(middle);
      if (found[0] > best[0]) best = found;
    }
    best = weigh(Math.round(best[1]));
    const here = weigh(Math.round(this.place / CELL));
    // Another place has to be clearly better, and for a while: what is shown does not come and go.
    const away = Math.abs(best[1] - here[1]) > wide / 2 && best[0] > here[0] * this.knobs.clear && best[0] > 0.5;
    this.doubt = away ? (this.doubt || 0) + HOP : 0;
    // Let a clear entry further down the sheet catch up sooner. A single
    // mistaken chord, an interlude or a possible repeat still needs time.
    const clear = away && !this.quiet && best[1] > here[1] && best[0] > 0.95 && here[0] < 0.03 && waits < 0.1;
    this.ahead = clear ? HOP + (Math.abs(best[1] - this.lastAim) <= wide / 2 ? this.ahead : 0) : 0;
    this.lastAim = best[1];
    const [sure, at] = this.doubt > this.knobs.think || this.ahead >= this.knobs.ahead ? best : here;
    if (sure > 0.1) this.place = at * CELL;
    // The part being sung, which is all the others are shown: it changes when the next one is likely, not at a flicker.
    const parts = this.starts.map((from, s) => sum.subarray(from, this.starts[s + 1] ?? cells).reduce((all, one) => all + one, 0));
    const likely = parts.indexOf(Math.max(...parts));
    if (likely !== this.candidate) this.turned = 0;
    this.candidate = likely;
    this.turned = likely !== this.part && parts[likely] > this.knobs.turn ? (this.turned || 0) + HOP : 0;
    if (this.turned > this.knobs.settled) this.part = likely;
    const tone = this.tones.indexOf(Math.max(...this.tones));
    this.at = { units: this.place, sure, part: this.part, partSure: parts[this.part], waiting: waits > 0.5, tone, toneSure: this.tones[tone], pace: this.pace * Math.exp(all ? pace / all : 0) };
  }
}
