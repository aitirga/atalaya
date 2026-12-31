// The piano leads and the band goes with it: how fast the next bar has to be, from when the keys are struck. The band
// plays whole bars, so it is told once a bar: the tempo heard, and a little more or less to land together. No page and
// no sound here; times are in seconds.

import { gridTempo } from "./songs-pulse.js";

const AGREE = 0.2; // of a beat: further from the band's own beat, a key is a flourish or another place
const STEP = 0.07; // how much the tempo may change from one bar to the next
const REACH = 0.3; // and in all, from the tempo of the song: beyond, what is heard is something else

export class Conductor {
  constructor() { this.hits = []; }

  strike({ time, strength }) {
    if (this.hits.length && time - this.hits.at(-1).time > 2.5) this.hits.length = 0; // a stop: from new
    this.hits.push({ time, strength });
    while (time - this.hits[0].time > 8) this.hits.shift();
  }

  /** The tempo heard, told in the beats of the song: hands play twice as fast, or half, or in threes. */
  heard(bpm) {
    const raw = this.hits.length > 5 ? gridTempo(this.hits) : null;
    if (!raw) return null;
    const near = [0.5, 1, 2, 1 / 3, 2 / 3, 1.5, 3].map((times) => raw * times).sort((a, b) => Math.abs(Math.log(a / bpm)) - Math.abs(Math.log(b / bpm)))[0];
    return Math.abs(Math.log(near / bpm)) < 0.12 ? near : null;
  }

  /** The keys against the bar that sounds, in beats: over 0, the band is ahead of the piano. Null if they do not agree. */
  behind({ at, seconds, beats }, parts = 2) {
    const beat = seconds / beats;
    const off = this.hits.filter((hit) => hit.time > at - seconds && hit.time < at + seconds).map((hit) => {
      const place = (hit.time - at) / beat * parts;
      return (place - Math.round(place)) / parts;
    });
    if (off.length < 3) return null;
    off.sort((a, b) => a - b);
    const middle = off[off.length >> 1];
    const spread = off.map((one) => Math.abs(one - middle)).sort((a, b) => a - b)[off.length >> 1];
    return spread < 0.1 && Math.abs(middle) < AGREE ? middle : null;
  }

  /** The tempo of the bar after `bar` ({ at, seconds, beats, bpm }: when it begins, how long it is), if the song goes at `usual`. */
  next(bar, usual) {
    const heard = this.heard(bar.bpm), behind = this.behind(bar);
    if (heard === null && behind === null) return bar.bpm;
    let bpm = heard === null ? bar.bpm : bar.bpm + (heard - bar.bpm) * 0.6;
    if (behind !== null) bpm /= 1 + 0.6 * behind / bar.beats; // half of it is made up in one bar
    bpm = Math.max(bar.bpm * (1 - STEP), Math.min(bar.bpm * (1 + STEP), bpm));
    return Math.round(2 * Math.max(usual * (1 - REACH), Math.min(usual * (1 + REACH), bpm))) / 2;
  }
}
