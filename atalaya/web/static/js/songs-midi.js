// Only the keys of the selected input. No output, recording or MIDI file.
import { chordOf } from "./songs-chords.js";
import { gridTempo, grooveOf } from "./songs-pulse.js";

export const supportsMidi = () => globalThis.isSecureContext && typeof navigator.requestMIDIAccess === "function";

export class MidiTake {
  constructor() {
    this.held = new Set();
    this.hits = [];
    this.chords = [];
    this.clearKeys();
  }

  clearKeys() {
    this.held.clear();
    this.keys = [];
    this.releasing = this.overlap = this.unknown = false;
  }

  // Keep the last complete take for review when hiding, changing or losing
  // the input. A partial chord must never join notes from another device.
  pause() {
    this.clearKeys();
    this.restart = true;
  }

  play([status, note, velocity], seconds, mode, limit) {
    const command = status & 0xf0;
    if (status === 0xff || (command === 0xb0 && (note === 120 || note === 123))) {
      this.pause();
      return true;
    }
    if ((command !== 0x80 && command !== 0x90) || !(note >= 0 && note <= 127 && velocity >= 0 && velocity <= 127)) return false;
    const down = command === 0x90 && velocity > 0;
    if (mode === "pulse") {
      if (!down || !Number.isFinite(seconds)) return false;
      const last = this.hits.at(-1);
      const gap = seconds - last?.time;
      if (this.restart || !last || gap > 1.65 || gap < 0) {
        this.hits.length = 0;
        this.start = seconds;
        this.restart = false;
      } else if (gap < 0.08) {
        // Fingers landing together count as one attack, timed by the first.
        last.strength = Math.max(last.strength, velocity);
        return true;
      }
      this.hits.push({ time: seconds, strength: velocity });
      while (seconds - this.hits[0].time > 8) this.hits.shift();
      return true;
    }

    const key = (status & 15) * 128 + note;
    if (down) {
      if (this.chords.length >= limit || this.held.has(key)) return false;
      this.unknown = false;
      if (this.releasing) this.overlap = true;
      this.held.add(key);
      if (!this.overlap) this.keys.push(note);
    } else {
      if (!this.held.delete(key)) return false;
      this.releasing = true;
      if (!this.held.size) {
        const name = !this.overlap && chordOf(this.keys);
        this.clearKeys();
        if (name) this.chords.push(name);
        else this.unknown = true;
      }
    }
    return true;
  }

  view(meter) {
    const bpm = gridTempo(this.hits);
    return {
      chords: this.chords.slice(), held: this.held.size, unknown: this.unknown,
      current: !this.overlap && chordOf(this.keys), pressed: [...this.held].map((key) => (key % 128) % 12),
      attacks: this.hits.length, bpm, groove: grooveOf(this.hits, bpm, meter, this.start),
    };
  }
}
