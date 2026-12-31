// A chord heard on a grand piano: recorded notes a minor third apart (static/sounds/piano), each moved to the ones
// beside it. If they cannot be had, it is made here with a few sines for each note.

import { notesOf } from "../songbook/model.js";
import { monitor } from "./songs-volume.js";

const LETTERS = ["C", "Ds", "Fs", "A"];
const RECORDED = [2, 3, 4, 5].flatMap((octave) => LETTERS.map((letter, i) => [12 * (octave + 1) + 3 * i, `${letter}${octave}`])); // MIDI, file
const BASS = 48; // under it, the left hand
const ROLL = 0.009; // seconds between a note and the next, as a hand plays them
const LASTS = 3.4;

let context = null;
let out = null;
let level = 1;
let speaker = null;
export function setPianoLevel(volume) {
  level = volume;
  speaker?.volume(volume);
}
let sounding = null; // what the last chord comes out of
let recorded = null; // MIDI -> its sound, on its way or here
let turn = 0;

/** Bring the piano, so that the first chord does not wait. It makes no sound and needs no tap. */
export function preparePiano() {
  const Offline = window.OfflineAudioContext || window.webkitOfflineAudioContext;
  recorded ||= Promise.all(RECORDED.map(async ([note, name]) => {
    const response = await fetch(new URL(`../sounds/piano/${name}.mp3`, import.meta.url));
    if (!response.ok) throw new Error(`No piano: ${response.status}`);
    const data = await response.arrayBuffer();
    return [note, await new Offline(2, 1, 44100).decodeAudioData(data)];
  })).catch(() => {
    recorded = null; // tried again with the next chord
    return null;
  });
  return recorded;
}

function open() {
  if (!context) {
    const Context = window.AudioContext || window.webkitAudioContext;
    if (!Context) return false;
    // On an iPhone with the ring switch off, only what is told to be playback is heard.
    if (navigator.audioSession) navigator.audioSession.type = "playback";
    context = new Context();
    const limit = context.createDynamicsCompressor(); // so that many notes at once do not break
    limit.threshold.value = -10;
    limit.ratio.value = 6;
    out = context.createGain();
    out.gain.value = 1.5;
    speaker = monitor(context, level);
    out.connect(limit).connect(speaker.input);
  }
  if (context.state !== "running") context.resume().catch(() => {}); // after a call, or another app's sound
  return true;
}

/** One recorded note into `chord`, the nearest one played faster or slower. */
function strike(chord, piano, note, loud, start) {
  const [from, sound] = piano.reduce((best, one) => (Math.abs(one[0] - note) < Math.abs(best[0] - note) ? one : best));
  const source = context.createBufferSource();
  const gain = context.createGain();
  source.buffer = sound;
  source.playbackRate.value = 2 ** ((note - from) / 12);
  gain.gain.value = loud;
  source.connect(gain).connect(chord);
  source.start(start);
  source.stop(start + LASTS + 1);
  return source;
}

const PARTIALS = [[1, 1, 2.6], [2, 0.5, 1.8], [3, 0.28, 1.2], [4, 0.14, 0.8], [5, 0.08, 0.5]]; // times the note, how loud, seconds it lasts

function hum(chord, note, loud, start) {
  let first = null;
  for (const [times, part, lasts] of PARTIALS) {
    const wave = context.createOscillator();
    const gain = context.createGain();
    wave.frequency.value = 440 * 2 ** ((note - 69) / 12) * times;
    gain.gain.setValueAtTime(0, start);
    gain.gain.linearRampToValueAtTime(0.12 * loud * part, start + 0.006);
    gain.gain.exponentialRampToValueAtTime(0.0001, start + lasts);
    wave.connect(gain).connect(chord);
    wave.start(start);
    wave.stop(start + lasts + 0.05);
    first ||= wave;
  }
  return first;
}

/** Play a chord by its name; the one that was sounding stops. It has to come from a tap, or the browser is silent. */
export async function playChord(name) {
  const notes = notesOf(name);
  if (!notes.length || !open()) return;
  const mine = ++turn;
  const piano = await preparePiano();
  if (mine !== turn) return; // another one was touched while the piano came
  const now = context.currentTime + 0.005;
  sounding?.gain.setTargetAtTime(0, now, 0.07); // as the damper falls
  const chord = context.createGain();
  sounding = chord;
  chord.connect(out);
  chord.gain.value = 1;
  const top = notes.length - 1;
  const played = notes.map((note, i) => {
    const loud = note < BASS ? 0.85 : i === top ? 0.8 : 0.62; // the bass and the voice on top stand out
    return piano ? strike(chord, piano, note, loud, now + i * ROLL) : hum(chord, note, loud, now + i * ROLL);
  });
  played[0].onended = () => chord.disconnect();
}
