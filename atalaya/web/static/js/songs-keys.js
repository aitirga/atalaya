// The keys of a piano over MIDI, heard as the microphone hears it: how much there is of each of the twelve notes
// (songs-ear.js gives the same), and when something is struck. No page here, and nothing is kept.

const mod = (note) => ((note % 12) + 12) % 12;
const LEFT = 55; // under it, the left hand

export class Keys {
  constructor() { this.clear(); }

  clear() {
    this.notes = new Map(); // sounding, or just let go: note -> { on, off, loud }
    this.pedal = false;
    this.struck = null; // the last attack: { time, strength, low }
  }

  /** A message, and when. Returns the attack it begins, or null: fingers that land together are one. */
  play([status, note, velocity], time) {
    const command = status & 0xf0;
    if (status === 0xff || (command === 0xb0 && (note === 120 || note === 123))) { this.clear(); return null; }
    if (command === 0xb0 && note === 64) {
      this.pedal = velocity >= 64;
      if (!this.pedal) for (const one of this.notes.values()) if (!one.held) one.off = Math.min(one.off, time);
      return null;
    }
    if (command === 0x80 || (command === 0x90 && !velocity)) {
      const one = this.notes.get(note);
      if (one?.held) { one.held = false; one.off = this.pedal ? Infinity : time; }
      return null;
    }
    if (command !== 0x90) return null;
    this.notes.set(note, { on: time, off: Infinity, held: true, loud: 0.35 + 0.65 * velocity / 127 });
    const strength = velocity / 127, low = note < LEFT;
    if (this.struck && time - this.struck.time < 0.055) {
      this.struck.strength = Math.max(this.struck.strength, strength);
      this.struck.low ||= low;
      return null;
    }
    this.struck = { time, strength, low };
    return this.struck;
  }

  get held() { return [...this.notes.values()].filter((one) => one.held).length; }

  /** What sounds now. A key held rings a while; one only on the pedal, less; one let go is remembered a moment, so
   * that a bass and the chord after it are heard together. */
  look(time) {
    const notes = new Float32Array(12), bass = new Float32Array(12);
    const sounding = [];
    for (const [note, one] of this.notes) {
      const age = time - one.on, gone = Math.max(0, time - one.off);
      const loud = one.loud * Math.exp(-age / (one.held ? 4 : 1.6) - gone / 0.45);
      if (loud < 0.02) { if (!one.held) this.notes.delete(note); continue; }
      sounding.push([note, loud]);
    }
    sounding.sort((a, b) => a[0] - b[0]);
    let all = 0;
    sounding.forEach(([note, loud], i) => {
      all += loud;
      notes[mod(note)] += loud * (note > 71 ? 0.55 : 1); // what is sung with the right hand says less
      if (note < LEFT) bass[mod(note)] += loud * (i ? 0.6 : 1);
    });
    const { time: hit, low } = this.struck || {}; // since the last look
    const struck = !(hit > (this.looked ?? -1)) ? "idle" : low ? "low" : "hit";
    this.looked = time;
    const kinds = notes.reduce((count, one) => count + (one > 0.05), 0);
    return { notes, bass, pitched: sounding.length > 0, loud: sounding.length ? 0.1 : 0, delay: 0, thin: kinds < 2, all, struck };
  }
}
