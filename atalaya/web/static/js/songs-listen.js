// The song follows whoever plays: the device on the piano reads its keys, or listens, finds which part of the song
// they are in (songs-place.js) and keeps that in sight, and tells it so that it stands out for the others. What is
// heard is looked at here and forgotten: it is neither kept nor sent.

import { useEffect, useMemo, useRef, useState } from "../vendor/preact-htm.js";
import { canRecord, openMicrophone } from "./recorder.js";
import { Pulse, gridTempo, grooveOf } from "./songs-pulse.js";
import { Ear, HOP, scoreOf } from "./songs-ear.js";
import { Keys } from "./songs-keys.js";
import { findPiano, hearPiano, pianoHere, watchPiano } from "./songs-piano.js";
import { Place } from "./songs-place.js";
import { lasts } from "./songs-roll.js";
import { readPref, writePref } from "./store.js";

// As it is: what cleans a voice takes the piano for noise.
const MIC = { audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 } };
const EYE = 0.35; // of the way down the screen, where what is being sung is kept
const GLIDE = 1.5; // seconds: how softly the song goes there
const REST = 1200; // ms: after a finger has moved the song, it is followed from where it was left
const SURE = 0.35;
const LOST = 6; // seconds without knowing where, before saying so
const FOLLOW = "songs.follow"; // "off" when whoever plays does not want to be followed by the keys

export const MIC_PROBLEMS = {
  https: "Para escuchar, abre Atalaya por HTTPS.",
  denied: "Atalaya no tiene permiso para usar el micrófono.",
  failed: "No se pudo abrir el micrófono.",
};

/** The line sung at `units`, and how much of it has gone: { section, line, within }. */
export function lineAt(score, units) {
  const { section, line, from, to } = score.lines.find((one) => units < one.to) || score.lines.at(-1);
  return { section, line, within: Math.min(1, Math.max(0, (units - from) / (to - from))) };
}

/** Where a part begins, or null if nothing of it is played. */
export const beginning = (score, section) => score.lines.find((one) => one.section === section)?.from ?? null;

/** Share the input and beat estimate with the drum controls when following a song.
 * A request may finish after Stop, a new request or unmount. Only its owner may use it. */
export function useSongMic() {
  const [state, setState] = useState("off");
  const [problem, setProblem] = useState("");
  const [bpm, setBpm] = useState(null);
  const input = useRef(null);
  const audio = useRef(null);
  const playing = useRef(false);

  const close = () => {
    input.current?.mic?.close();
    input.current = null;
  };
  const stop = () => {
    close();
    setBpm(null);
    setState("off");
  };
  const start = async () => {
    if (input.current) return;
    if (!canRecord()) return setProblem("https");
    const request = {};
    input.current = request;
    setProblem("");
    setState("opening");
    const fail = (error) => {
      if (request !== input.current) return;
      stop();
      setProblem(error?.name === "NotAllowedError" ? "denied" : "failed");
    };
    try {
      const opened = await openMicrophone(MIC, ({ samples }) => {
        if (input.current !== request || !request.mic) return;
        if (!playing.current) {
          request.pulse ??= new Pulse(request.mic.rate);
          setBpm(request.pulse.hear(samples));
        }
        audio.current?.hear(samples);
      }, fail);
      if (request !== input.current) return opened.close();
      request.mic = opened;
      setState("on");
    } catch (error) {
      fail(error);
    }
  };
  useEffect(() => {
    addEventListener("pagehide", stop);
    return () => { removeEventListener("pagehide", stop); close(); };
  }, []);
  const resetPulse = () => {
    if (input.current) input.current.pulse = null;
    setBpm(null);
  };
  return {
    state, problem, bpm, audio, start, stop, resetPulse,
    rate: input.current?.mic?.rate,
    groove: (meter) => grooveOf(input.current?.pulse?.hits || [], bpm, meter),
    backing: (on) => { playing.current = on; resetPulse(); },
  };
}

/** `frame()` is what moves, `sheet()` the song in it and `inset` what bars cover, as in useRoll. `say(section)` is
 * told the part being sung, or null when it is not known. With a piano connected there is nothing to press: its keys
 * are followed from the first one. Without it, the microphone, when it is asked for. */
export function useListening({ song, frame, sheet, inset = [0, 0], say = () => {}, paused = false }) {
  const mic = useSongMic();
  const [keyed, setKeyed] = useState(false); // following the keys
  const [lost, setLost] = useState(false);
  const [spot, setSpot] = useState({ section: null, line: null, chord: null });
  const [beat, setBeat] = useState(null); // of the keys
  const written = useMemo(() => song && JSON.stringify(song.sections), [song?.sections]); // as it is now, saved or not
  const score = useMemo(() => (song ? scoreOf(song) : null), [song?.id, written]);
  const state = keyed ? "on" : mic.state;
  const source = keyed ? "midi" : mic.state === "off" ? null : "mic";
  const now = useRef({ told: null });
  Object.assign(now.current, { frame, sheet, inset, say, mic, paused });
  const follower = useRef(null);
  const strikes = useRef(new Set()); // who else wants to know when a key is struck: the band

  const show = (next) => setSpot((old) => (["section", "line", "chord"].every((key) => old[key] === next[key]) ? old : next));
  const tell = (section, line = null, chord = null) => {
    show({ section, line, chord });
    if (section === now.current.told) return;
    now.current.told = section;
    now.current.say(section);
  };
  const stop = () => {
    now.current.mic.stop();
    now.current.last = null;
    setKeyed(false);
    tell(null);
  };
  const start = async () => {
    writePref(FOLLOW, null);
    if (await findPiano(true)) return setKeyed(true);
    return mic.start();
  };

  useEffect(() => {
    const come = (here) => {
      if (here && readPref(FOLLOW) !== "off") { now.current.mic.stop(); setKeyed(true); }
      if (!here) setKeyed(false);
    };
    const leave = watchPiano(come);
    findPiano().then(() => come(pianoHere()));
    return leave;
  }, []);

  // One song after another with nothing to touch: each is followed from when it is opened.
  useEffect(() => {
    const before = now.current.last?.id === song?.id && state === "on" ? now.current.last?.place : null;
    if (!before) {
      mic.resetPulse();
      setBeat(null);
      setLost(false);
      now.current.told = null;
      show({ section: null, line: null, chord: null });
    }
    if (state !== "on" || !score) {
      if (!score && mic.state !== "off") mic.stop();
      return undefined;
    }
    const place = new Place(song, { score, seconds: lasts(song), keyed: source === "midi" });
    if (before) place.goOn(before); // the same song, changed while it is played
    now.current.last = { id: song.id, place };
    follower.current = place;
    let [doubt, looks, playing] = [0, before ? 9 : 0, !!before && now.current.told !== null];
    const hear = (look) => {
      if (now.current.paused) return place.at; // the keys are writing chords, not playing the song
      const at = place.hear(look);
      if (place.quiet) return at;
      looks++;
      doubt = at.sure < SURE ? doubt + HOP : 0;
      playing ||= looks > 8 && at.sure > 0.5;
      setLost(doubt > LOST);
      if (!playing) return at;
      const [section, line, chord] = place.at.place;
      tell(at.section, at.lineSure >= SURE ? at.line : null, section === at.section && line === at.line && at.chordSure > 0.5 && !at.waiting ? chord : null);
      return at;
    };
    let end;
    if (source === "midi") {
      const keys = new Keys(), hits = [];
      const leave = hearPiano((data, time) => {
        const hit = keys.play(data, time);
        if (!hit) return;
        for (const one of strikes.current) one(hit);
        if (hits.length && time - hits.at(-1).time > 2.5) hits.length = 0;
        hits.push(hit);
        while (time - hits[0].time > 8) hits.shift();
        setBeat(hits.length > 5 ? gridTempo(hits) : null);
      });
      const timer = setInterval(() => { if (!document.hidden) hear(keys.look(performance.now() / 1000)); }, HOP * 1000);
      const away = () => { if (document.hidden) keys.clear(); };
      document.addEventListener("visibilitychange", away);
      end = () => { leave(); clearInterval(timer); document.removeEventListener("visibilitychange", away); };
    } else {
      mic.audio.current = new Ear(mic.rate, hear);
      end = () => { mic.audio.current = null; };
    }
    return () => { end(); follower.current = null; };
  }, [state, source, score]);

  useEffect(() => {
    const el = now.current.frame();
    if (state !== "on" || !score || !el) return undefined;
    const page = el === document.scrollingElement;
    const target = page ? window : el;
    const eye = () => {
      const box = page ? { top: 0, bottom: innerHeight } : el.getBoundingClientRect();
      const [top, bottom] = [box.top + now.current.inset[0], box.bottom - now.current.inset[1]];
      return top + (bottom - top) * EYE;
    };
    const drawn = (at) => now.current.sheet()?.querySelector(`[data-section="${at.section}"]`)?.querySelectorAll(".sb-line")[at.line]?.getBoundingClientRect();
    let [place, goal] = [el.scrollTop, el.scrollTop];
    let [touching, moved, rest, aimed, last, frameId] = [false, false, 0, 0, performance.now(), 0];
    const aim = () => {
      const at = follower.current?.at;
      if (!at || follower.current.quiet || at.waiting || at.sure < SURE) return;
      const line = lineAt(score, at.units);
      const row = drawn(line);
      if (!row) return;
      const to = Math.max(0, Math.min(el.scrollHeight - el.clientHeight, el.scrollTop + row.top + row.height * line.within - eye()));
      if (to > goal || goal - to > row.height * 3) goal = to; // a little back is only doubt: the page does not tremble
    };
    /** The song was moved by hand: it is being played where it was left. */
    const taken = () => {
      moved = false;
      place = goal = el.scrollTop;
      if (place < 5) return follower.current?.standAt(0);
      const middle = eye();
      const rows = score.lines.map((line) => [line, drawn(line)]).filter(([, row]) => row?.height);
      rows.sort((a, b) => Math.abs(a[1].top - middle) - Math.abs(b[1].top - middle));
      if (rows.length) follower.current?.standAt(rows[0][0].from);
    };
    const step = (time) => {
      frameId = requestAnimationFrame(step);
      const passed = Math.min(time - last, 200) / 1000; // after a pause of the browser's, no jump
      last = time;
      if (touching || time < rest || now.current.paused) return;
      if (moved) return void taken();
      if (time - aimed > 250) {
        aim();
        aimed = time;
      }
      if (Math.abs(goal - place) < 0.5) return;
      place += (goal - place) * (1 - Math.exp(-passed / GLIDE));
      el.scrollTop = place;
    };
    frameId = requestAnimationFrame(step);
    const down = () => { touching = true; };
    const up = () => { touching = false; };
    const hand = () => {
      if (Math.abs(el.scrollTop - place) <= 12) return;
      moved = true;
      rest = performance.now() + REST;
    };
    const listeners = [["scroll", hand], ["touchstart", down], ["touchend", up], ["touchcancel", up]];
    for (const [name, run] of listeners) target.addEventListener(name, run, { passive: true });
    return () => {
      cancelAnimationFrame(frameId);
      for (const [name, run] of listeners) target.removeEventListener(name, run);
    };
  }, [state, score, now.current.frame()]);

  return {
    can: !!score, state, source, lost, problem: keyed ? "" : mic.problem, ...spot, bpm: keyed ? beat : mic.bpm, backing: mic.backing,
    toggle: () => {
      if (state === "off") return start();
      if (keyed) writePref(FOLLOW, "off");
      return stop();
    },
    stop: () => { if (state !== "off") stop(); },
    onStrike: (hear) => { strikes.current.add(hear); return () => strikes.current.delete(hear); },
    /** Whoever plays touched a part: it is that one. */
    stand: (part, row) => {
      const from = score.lines.find((one) => one.section === part && one.line === row)?.from ?? beginning(score, part);
      if (from === null) return;
      follower.current?.standAt(from);
      tell(part, row ?? 0);
    },
  };
}
