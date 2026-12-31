import { METERS } from "./songs-styles.js";

// The beat is independent of the words per second. Keep just a few seconds of attacks, timed
// by samples so that a late worklet message (e.g. while scrolling) cannot change the tempo.
export const MIN_BPM = 45;
export const MAX_BPM = 200;

export function tapTempo(taps, seconds) {
  const gap = seconds - taps.at(-1);
  if (gap < 0.22) return null;
  if (gap > 1.6) taps.length = 0;
  taps.push(seconds);
  if (taps.length > 9) taps.shift();
  if (taps.length < 3) return null;
  const gaps = taps.slice(1).map((at, i) => at - taps[i]).sort((a, b) => a - b);
  const median = gaps[gaps.length >> 1];
  const near = gaps.filter((x) => Math.abs(x - median) < median * 0.22);
  if (near.length < 2) return null;
  const bpm = Math.round(60 * near.length / near.reduce((sum, one) => sum + one, 0));
  return bpm >= MIN_BPM && bpm <= MAX_BPM ? bpm : null;
}

// Score a grid by both the share of attacks it explains and the share of beats actually played.
// A loud attack counts more, so a light offbeat doesn't double the tempo.
export function gridTempo(hits) {
  if (hits.length < 5) return null;
  const byStrength = [...hits].sort((a, b) => b.strength - a.strength);
  const accented = hits.filter((hit) => hit.strength >= byStrength[Math.floor(hits.length / 3)].strength * 0.52);
  if (accented.length >= hits.length * 0.45) hits = accented;
  if (hits.length < 5) return null;
  const span = hits.at(-1).time - hits[0].time;
  if (span < 1.2) return null;
  const weight = hits.reduce((sum, hit) => sum + hit.strength, 0);
  let best = 0, tempo = null;
  const anchors = byStrength.slice(0, 4);
  for (let bpm = MIN_BPM; bpm <= MAX_BPM; bpm++) {
    const period = 60 / bpm;
    const tolerance = Math.min(0.085, period * 0.17);
    for (const anchor of anchors) {
      let support = 0, matches = 0;
      for (const { time, strength } of hits) {
        const gap = time - anchor.time;
        const error = Math.abs(gap - Math.round(gap / period) * period) / tolerance;
        if (error >= 1) continue;
        matches++;
        support += strength * (1 - 0.5 * error * error);
      }
      const coverage = matches / (1 + Math.round(span / period));
      const fit = support / weight * Math.min(1, coverage);
      if (matches >= 5 && coverage >= 0.56 && fit > best) {
        best = fit;
        tempo = bpm;
      }
    }
  }
  return best >= 0.57 ? tempo : null;
}

export class Pulse {
  constructor(rate) {
    this.rate = rate;
    this.width = Math.round(rate / 100);
    this.frames = this.count = this.power = this.high = this.previous = 0;
    this.level = this.bright = this.peak = 0;
    this.hits = [];
    this.bpm = null;
  }

  hear(samples) {
    for (const value of samples) {
      this.power += value * value;
      this.high += (value - this.previous) ** 2;
      this.previous = value;
      if (++this.count < this.width) continue;
      const time = ++this.frames * this.width / this.rate;
      const low = Math.sqrt(this.power / this.width);
      const high = Math.sqrt(this.high / this.width);
      this.count = this.power = this.high = 0;
      // A sharp new attack can ride over a sustained chord. Let the following 60 ms
      // strengthen this hit, but keep the time of its leading edge.
      const rise = Math.max(low - 1.45 * this.level, high - 1.6 * this.bright);
      this.level += 0.14 * (low - this.level);
      this.bright += 0.14 * (high - this.bright);
      this.peak = Math.max(this.peak * 0.993, rise);
      const last = this.hits.at(-1);
      if (last && time - last.time > 1.65) {
        this.hits.length = 0;
        this.bpm = null;
      }
      if (this.pending && last && time - last.time >= 0.06) {
        this.pending = false;
        this.bpm = gridTempo(this.hits);
      }
      if (rise < Math.max(0.0007, this.peak * 0.09)) continue;
      if (this.hits.length && time - last.time < 0.105) {
        if (time - last.time < 0.06) last.strength = Math.max(last.strength, rise);
        continue;
      }
      this.hits.push({ time, strength: rise });
      while (time - this.hits[0].time > 8) this.hits.shift();
      this.pending = true;
    }
    return this.bpm;
  }
}


// Fold just the timing and relative strength of recent onsets into a bar. The player
// supplies the downbeat (first tap) and the meter. Reject partial/noisy measurements.
export function grooveOf(hits, bpm, meter, downbeat = hits[0]?.time) {
  if (!bpm || hits.length < 5) return null;
  const { group: division, cells: size } = METERS[meter];
  const step = 60 / bpm / division;
  if (hits.at(-1).time - hits[0].time < (size - division - 0.25) * step) return null;
  const peaks = Array(size).fill(0);
  for (const { time, strength } of hits) {
    const position = (time - downbeat) / step;
    // The short note of a zortziko comes half an eighth late: it still belongs to its cell.
    const cell = Math.floor(position), late = meter === "5/8" && [2, 4].includes(cell % size) && position - cell < 0.75;
    const at = late ? cell : Math.round(position);
    if (late || Math.abs(position - at) <= 0.32) peaks[at % size] = Math.max(peaks[at % size], strength);
  }
  const peak = Math.max(...peaks);
  if (!peak || peaks.filter((level) => level >= peak * 0.14).length < 2) return null;
  return peaks.map((value) => value < peak * 0.14 ? 0 : value >= peak * 0.82 ? 2 : 1).join("");
}
