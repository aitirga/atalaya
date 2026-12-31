// The piano's own keys, for every page of the songbook that follows it. Nothing to connect: where the browser has
// leave already, or once it is asked for, any keyboard that is plugged in or paired is heard, also one that comes
// later. Nothing is sent to it, kept or recorded.

import { namesOf } from "./songs-chords.js";
import { supportsMidi } from "./songs-midi.js";

const hearers = new Set(); // (message, seconds)
const watchers = new Set(); // (connected)
const ports = new Map();
let access = null, asking = null, connected = false;

const real = (port) => port.state === "connected" && !/^MIDIWeb\b|through/i.test(port.name || ""); // not the ones no fingers play

function scan() {
  const now = new Set([...access.inputs.values()].filter(real));
  for (const [port, hear] of ports) if (!now.has(port)) { port.removeEventListener("midimessage", hear); ports.delete(port); }
  for (const port of now) {
    if (ports.has(port)) continue;
    const hear = ({ data, timeStamp }) => {
      if (!document.hidden && data?.length) for (const one of hearers) one(data, (timeStamp || performance.now()) / 1000);
    };
    ports.set(port, hear);
    port.addEventListener("midimessage", hear);
    port.open?.().catch(() => {});
  }
  if (connected === ports.size > 0) return;
  connected = ports.size > 0;
  for (const one of watchers) one(connected);
}

/** Whether a piano is connected. Without `ask`, only if the browser has leave already: nobody is asked for nothing. */
export async function findPiano(ask = false) {
  if (!supportsMidi()) return false;
  if (!access && !asking) {
    if (!ask && !window.midiweb) {
      const leave = await navigator.permissions?.query({ name: "midi" }).catch(() => null);
      if (leave?.state !== "granted") return false;
    }
    asking ??= navigator.requestMIDIAccess({ sysex: false }).then((result) => {
      access = result;
      access.addEventListener("statechange", scan);
      addEventListener("focus", scan);
    }).catch(() => {}).finally(() => { asking = null; });
  }
  await asking;
  if (access) scan();
  return connected;
}

export const pianoHere = () => connected;

export function hearPiano(hear) {
  hearers.add(hear);
  return () => hearers.delete(hear);
}

/** Told when a piano comes or goes. */
export function watchPiano(tell) {
  watchers.add(tell);
  return () => watchers.delete(tell);
}

const FINGERS = 0.18; // seconds: how long the keys have to stay as they are, to be the chord
const BASS = 0.7; // or how long before it the left hand may have struck its bass, and let it go

/** The chords played, one by one, to write them: `tell(name, others)` once the fingers are all down, or as soon as they
 * are lifted; `name` is null if those keys are no chord, and `others` are more names it may have. What the pedal keeps
 * is of the chord too, and so is a bass struck just before it. One or two keys are a melody and say nothing. `song()`
 * gives the chords it goes with. */
export function hearChords(tell, song = () => []) {
  const held = new Set(), kept = new Map(); // kept: let go, but of this chord: note -> when it was struck
  let keys = [], timer = 0, pedal = false;
  const struck = new Map();
  const done = () => {
    clearTimeout(timer);
    if (keys.length > 2) {
      const [first, ...others] = namesOf(keys, song());
      tell(first?.name ?? null, others.filter((one) => one.cost < first.cost + 1.2).slice(0, 3).map((one) => one.name));
      kept.clear();
    }
    keys = [];
  };
  const leave = hearPiano(([status, note, velocity], time) => {
    const command = status & 0xf0;
    if (command === 0xb0 && note === 64) {
      pedal = velocity >= 64;
      if (!pedal) kept.clear();
    } else if (command === 0x90 && velocity) {
      for (const [one, at] of kept) if (!pedal && time - at > BASS) kept.delete(one);
      held.add(note);
      struck.set(note, time);
      keys = [...new Set([...held, ...kept.keys()])].sort((a, b) => a - b);
      clearTimeout(timer);
      timer = setTimeout(done, FINGERS * 1000);
    } else if (command === 0x80 || command === 0x90) {
      if (!held.delete(note)) return;
      if (keys.length > 2) done();
      else { kept.set(note, struck.get(note)); clearTimeout(timer); keys = []; }
    }
  });
  return () => { clearTimeout(timer); leave(); };
}
