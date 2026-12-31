// The song follows whoever plays: the device on the piano listens, finds where in the song they are (songs-ear.js)
// and keeps that in sight, and tells which part is being sung so that it stands out for the others. What is heard is
// looked at here and forgotten: it is neither kept nor sent.

import { useEffect, useMemo, useRef, useState } from "../vendor/preact-htm.js";
import { canRecord, openMicrophone } from "./recorder.js";
import { Pulse, grooveOf } from "./songs-pulse.js";
import { Ear, Follower, HOP, scoreOf } from "./songs-ear.js";

// As it is: what cleans a voice takes the piano for noise.
const MIC = { audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false, channelCount: 1 } };
const EYE = 0.35; // of the way down the screen, where what is being sung is kept
const GLIDE = 1.5; // seconds: how softly the song goes there
const REST = 1200; // ms: after a finger has moved the song, it is followed from where it was left
const SURE = 0.4;
const LOST = 4; // seconds without knowing where, before saying so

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
 * told the part being sung, or null when it is not known. */
export function useListening({ song, frame, sheet, inset = [0, 0], say }) {
  const mic = useSongMic();
  const { state } = mic;
  const [lost, setLost] = useState(false);
  const [line, setLine] = useState(null);
  const [section, setSection] = useState(null);
  const score = useMemo(() => (song ? scoreOf(song) : null), [song?.id, song?.rev]);
  const now = useRef({ told: null });
  Object.assign(now.current, { frame, sheet, inset, say });
  const follower = useRef(null);

  const tell = (next) => {
    if (next === now.current.told) return;
    now.current.told = next;
    setSection(next);
    now.current.say(next);
  };
  const stop = () => {
    mic.stop();
    setLine(null);
    tell(null);
  };

  // One song after another with nothing to touch: each is followed from when it is opened.
  useEffect(() => {
    mic.resetPulse();
    setLine(null);
    setLost(false);
    if (state !== "on" || !score) {
      if (!score && state !== "off") mic.stop();
      tell(null);
      return undefined;
    }
    const seconds = song.audio?.seconds;
    const valid = seconds >= 2.5 * score.lines.length && seconds <= 9 * score.lines.length;
    const following = new Follower(score, valid ? { seconds } : {});
    follower.current = following;
    let [doubt, played] = [0, false];
    now.current.told = null;
    setSection(null);
    mic.audio.current = new Ear(mic.rate, (look) => {
      const at = following.hear(look);
      if (following.quiet) return;
      doubt = at.sure < SURE ? doubt + HOP : 0;
      played ||= !at.waiting && at.sure > 0.5;
      setLost(doubt > LOST);
      const part = played && doubt <= LOST ? lineAt(score, score.starts[at.part]).section : null;
      tell(part);
      const here = lineAt(score, at.units);
      setLine(part === here.section && !at.waiting && at.sure >= SURE ? here.line : null);
    });
    return () => { mic.audio.current = null; follower.current = null; };
  }, [state, score]);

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
      if (place < 5) return follower.current?.stand(0);
      const middle = eye();
      const rows = score.lines.map((line) => [line, drawn(line)]).filter(([, row]) => row?.height);
      rows.sort((a, b) => Math.abs(a[1].top - middle) - Math.abs(b[1].top - middle));
      if (rows.length) follower.current?.stand(rows[0][0].from);
    };
    const step = (time) => {
      frameId = requestAnimationFrame(step);
      const passed = Math.min(time - last, 200) / 1000; // after a pause of the browser's, no jump
      last = time;
      if (touching || time < rest) return;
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
    can: !!score, state, lost, problem: mic.problem, section, line, bpm: mic.bpm, backing: mic.backing,
    toggle: () => (state === "off" ? mic.start() : stop()),
    stop: () => { if (state !== "off") stop(); },
    /** Whoever plays touched a part: it is that one. */
    stand: (part, row) => {
      const from = score.lines.find((one) => one.section === part && one.line === row)?.from ?? beginning(score, part);
      if (from === null) return;
      follower.current?.stand(from);
      setLine(row ?? 0);
      tell(part);
    },
  };
}
