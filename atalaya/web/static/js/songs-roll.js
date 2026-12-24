// The song goes down by itself while whoever leads plays it, with both hands on the piano (views/songs-live.js). Its
// pace is the song's: from its first line to its last in the time it lasts. What is being sung is then at the top of
// the screen when it begins and at its foot when it ends, always in sight.

import { useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { unfolded } from "../songbook/model.js";

const LINE = 4.5; // seconds a line is sung in, more or less
const PACES = [0.5, 0.6, 0.7, 0.8, 0.9, 1, 1.15, 1.3, 1.5, 1.75, 2, 2.4];
const REST = 1200; // ms: after a finger has moved the song, it goes on from there
const KEY = "atalaya.songs.pace";

/** How long the song lasts, in seconds: its recording, if there is one and it can be of these words. */
export function lasts(song) {
  const lines = unfolded(song).sections.reduce((all, section) => all + section.lines.filter((line) => line.text || line.chords.length).length, 0);
  const told = song.audio?.seconds || 0;
  return told >= lines * 2.5 && told <= lines * 9 ? told : Math.max(45, lines * LINE);
}

const paces = () => {
  try {
    return JSON.parse(localStorage.getItem(KEY)) || {};
  } catch {
    return {};
  }
};
const keepPace = (id, pace) => {
  const rest = Object.entries(paces()).filter(([one]) => one !== id).slice(-199);
  try {
    localStorage.setItem(KEY, JSON.stringify({ ...Object.fromEntries(rest), [id]: pace }));
  } catch {
    // a private window keeps nothing
  }
};

/** `frame()` is what moves (the page, or a box in it), `sheet()` the song in it, and `inset` what bars cover of it above
 * and below. */
export function useRoll({ song, frame, sheet, inset = [0, 0] }) {
  const [on, setOn] = useState(false);
  const [can, setCan] = useState(false); // there is something to go down to
  const [pace, setPace] = useState(1);
  const now = useRef({});
  Object.assign(now.current, { song, pace, frame, sheet, inset });
  useEffect(() => {
    setOn(false);
    setPace(song ? paces()[song.id] || 1 : 1);
  }, [song?.id]);
  const measure = () => {
    const [el, paper] = [now.current.frame(), now.current.sheet()];
    if (!el || !paper) return null;
    const page = el === document.scrollingElement;
    const box = page ? { top: 0, bottom: innerHeight } : el.getBoundingClientRect();
    const [top, bottom] = [box.top + now.current.inset[0], box.bottom - now.current.inset[1]];
    const rect = paper.getBoundingClientRect();
    const most = el.scrollHeight - el.clientHeight;
    const start = Math.max(0, Math.min(most, el.scrollTop + rect.top - top));
    return { el, page, start, end: Math.max(start, Math.min(most, el.scrollTop + rect.bottom - bottom)) };
  };
  useEffect(() => {
    const look = () => { const at = measure(); setCan(!!at && at.end - at.start > 30); };
    look();
    const watch = new ResizeObserver(look);
    for (const one of [now.current.frame(), now.current.sheet()]) if (one) watch.observe(one);
    return () => watch.disconnect();
  }, [song?.id, now.current.frame(), now.current.sheet()]);

  useEffect(() => {
    if (!on) return undefined;
    let at = measure();
    if (!at) return void setOn(false);
    const target = at.page ? window : at.el;
    let place = Math.max(at.el.scrollTop, at.start);
    let [last, rest, measured, frameId, touching] = [performance.now(), 0, performance.now(), 0, false];
    const held = () => { rest = performance.now() + REST; };
    const down = () => { touching = true; held(); };
    const up = () => { touching = false; held(); };
    const moved = () => { if (Math.abs(at.el.scrollTop - place) > 3) rest = Math.max(rest, performance.now() + REST); };
    const step = (time) => {
      frameId = requestAnimationFrame(step);
      const passed = Math.min(time - last, 200) / 1000; // after a pause of the browser's, no jump
      last = time;
      if (time - measured > 1000) { // it was turned, or a chord put right
        at = measure() || at;
        measured = time;
      }
      if (touching || time < rest) return void (place = at.el.scrollTop);
      place += ((at.end - at.start) / lasts(now.current.song)) * now.current.pace * passed;
      at.el.scrollTop = place;
      if (place >= at.end) setOn(false);
    };
    frameId = requestAnimationFrame(step);
    const quiet = { passive: true };
    const listeners = [["scroll", moved], ["wheel", held], ["touchstart", down], ["touchend", up], ["touchcancel", up]];
    for (const [name, run] of listeners) target.addEventListener(name, run, quiet);
    return () => {
      cancelAnimationFrame(frameId);
      for (const [name, run] of listeners) target.removeEventListener(name, run, quiet);
    };
  }, [on, song?.id, now.current.frame()]);

  const shift = (by) => {
    const next = PACES[Math.min(PACES.length - 1, Math.max(0, PACES.indexOf(pace) + by))] || 1;
    setPace(next);
    keepPace(song.id, next);
  };
  return { on: on && can, can, pace, toggle: () => setOn(!on), slower: pace > PACES[0] && (() => shift(-1)), faster: pace < PACES.at(-1) && (() => shift(1)) };
}
