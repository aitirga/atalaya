// A chord heard as on a piano, made here with no recording: each note is a few sines, the higher ones dying first.

import { notesOf } from "../songbook/model.js";

const PARTIALS = [[1, 1, 2.6], [2, 0.5, 1.8], [3, 0.28, 1.2], [4, 0.14, 0.8], [5, 0.08, 0.5]]; // times the note, how loud, seconds it lasts
const LEVEL = 0.16;
const ROLL = 0.012; // seconds between a note and the next, as a hand plays them

let context = null;
let out = null;
let sounding = null; // what the last chord comes out of

function open() {
  if (!context) {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return false;
    // On an iPhone with the ring switch off, only what is told to be playback is heard.
    if (navigator.audioSession) navigator.audioSession.type = "playback";
    context = new Context();
    out = context.createDynamicsCompressor();
    out.connect(context.destination);
  }
  if (context.state !== "running") context.resume().catch(() => {}); // after a call, or another app's sound
  return true;
}

/** Play a chord by its name; the one that was sounding stops. It has to come from a tap, or the browser is silent. */
export function playChord(name) {
  const notes = notesOf(name);
  if (!notes.length || !open()) return;
  const now = context.currentTime + 0.01;
  if (sounding) sounding.gain.setTargetAtTime(0, now, 0.03);
  const chord = context.createGain();
  sounding = chord;
  chord.connect(out);
  let last = null;
  notes.forEach((note, i) => {
    const start = now + i * ROLL;
    for (const [times, loud, lasts] of PARTIALS) {
      const wave = context.createOscillator();
      const gain = context.createGain();
      wave.frequency.value = 440 * 2 ** ((note - 69) / 12) * times;
      gain.gain.setValueAtTime(0, start);
      gain.gain.linearRampToValueAtTime(LEVEL * loud, start + 0.006);
      gain.gain.exponentialRampToValueAtTime(0.0001, start + lasts);
      wave.connect(gain).connect(chord);
      wave.start(start);
      wave.stop(start + lasts + 0.05);
      if (times === 1) last = wave;
    }
  });
  last.onended = () => chord.disconnect();
}
