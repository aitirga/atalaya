// One stand for editing and rehearsal. The player can seek on words, hold one to give it a chord or
// rewrite it, or move its chord, without leaving the sheet or stopping the band.

import { createContext, html, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import {
  KINDS, KINDS_OF_CHORD, MAX_NAME, NOTES, ROOTS, SPECIAL, TENSIONS, bisEverywhere, bisHere, carryOver, chordLabel, chordsOf, chordsOfKey, closed, copyChords,
  countDoubts, doubtsOf, dropChord, dropSection, echo, echoesOf, editChord, hasChords, isExtra, keyOf, labelOf, moveChord, opened, pressKind, pressedKinds, putChord,
  reachOf, readChord, readChords, reflow, replaceChord, sameParts, setBis, shiftSong, showChord, splitChord, splitQuality, stretchBis, sungAgain, swapChord, syllables,
  textOf, tidyPart, timesBis, toggleTension, twinsOf, unfolded, wholeSection, withLine, writeSame,
} from "../../songbook/model.js";
import { Line } from "../../songbook/sheet.js";
import { useLongPress } from "../blocks.js";
import { playChord, preparePiano } from "../chord-sound.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { supportsMidi } from "../songs-midi.js";
import { findPiano, pianoHere, watchPiano } from "../songs-piano.js";
import { saverOf } from "../songs-saver.js";
import { splitTips, stands } from "../song-tips.js";
import { readPref, toast, writePref } from "../store.js";
import { FloatingMenu } from "./quick-actions.js";
import { SongAudio } from "./song-audio.js";
import { ChordSearch, Credit, Tips } from "./song-chords.js";
import { SongPicture } from "./song-picture.js";
import { Rehearsal } from "./song-rehearsal.js";
import { Tone } from "./song-tone.js";
import { Writer, putBack, sight, steady, uncover, usePlayed } from "./song-writer.js";
import { Walk, besides, songsApi } from "./songs.js";

export const NAMES = [{ value: "english", label: "C D E" }, { value: "latin", label: "Do Re Mi" }];
const MODES = [{ value: "chords", label: "Acordes", icon: "note" }, { value: "words", label: "Letra", icon: "pen" }];
const TOGETHER_MS = 1200; // letters typed in a row are undone at once
const STEPS = 200; // how far back one can undo
const MAX_CHORDS = 40; // per line in songs/music.py
const tooMany = () => toast("Caben 40 acordes por línea. Pon los siguientes en otra línea.");
const editable = ({ title, author, key = "", trans = "", capo, sections, doubts, source = null }) => ({ title, author, key, trans, capo, sections, doubts, source });

/** The song being edited, with undo and a save that follows every change (songs-saver.js). `before` is called when it
 * is about to be another. */
function useSong(kept, before) {
  const saver = saverOf(kept);
  const [song, setSong] = useState(() => saver.song || editable(kept));
  const [status, setStatus] = useState(saver.status);
  const [why, setWhy] = useState(saver.refused); // it was not kept, and not for lack of connection
  const live = useRef({ song, rev: kept.rev, past: [], future: [], stroke: null }).current;
  /** The song came changed from elsewhere: there is nothing here to go back to but `mine`, what was written here
      and could not stay. */
  const start = (from, mine = null) => {
    live.past = mine ? [editable(mine)] : [];
    live.future = [];
    live.song = editable(from);
    live.local = false;
    live.rev = from.rev;
    setSong(live.song);
  };
  const put = (next) => {
    before();
    live.song = next;
    live.local = true;
    setSong(next);
    saver.put(next);
  };
  /** Change the song; `stroke` names what is being typed, so that its letters are undone together. */
  const update = (change, stroke = null) => {
    const next = typeof change === "function" ? change(live.song) : change;
    if (next === live.song) return;
    const joined = stroke && live.stroke?.name === stroke && Date.now() - live.stroke.at < TOGETHER_MS;
    if (!joined) live.past = [...live.past.slice(-STEPS), live.song];
    live.stroke = stroke && { name: stroke, at: Date.now() };
    live.future = [];
    put(next);
  };
  const step = (from, to) => {
    if (!live[from].length) return;
    live[to] = [...live[to], live.song];
    const next = live[from].at(-1);
    live[from] = live[from].slice(0, -1);
    live.stroke = null;
    put(next);
  };
  /** What was written since `from`, one letter after another, is a single step back. */
  const fold = (from) => {
    const at = live.past.indexOf(from);
    if (at >= 0) live.past = live.past.slice(0, at + 1);
    live.stroke = null;
  };
  /** As if nothing had been written since `from`. */
  const revert = (from) => {
    const at = live.past.indexOf(from);
    if (at < 0) return;
    live.past = live.past.slice(0, at);
    live.future = [];
    live.stroke = null;
    put(from);
  };
  useEffect(() => {
    saver.listen = (fresh = null) => {
      if (fresh) {
        start(fresh, saver.take());
        toast("La canción cambió en otro dispositivo. Aquí tienes la última versión; con Deshacer vuelves a la tuya.");
      }
      live.rev = Math.max(live.rev, saver.rev);
      setStatus(saver.status);
      setWhy(saver.refused);
    };
    const mine = saver.take();
    if (mine) {
      start(kept, mine);
      toast("La canción cambió en otro dispositivo y lo que escribiste aquí no se guardó. Con Deshacer lo recuperas.");
    }
    return () => {
      saver.listen = null;
      saver.flush();
    };
  }, []);
  // The photo was read again, or another device changed it while nothing was being edited here.
  useEffect(() => {
    if (kept.rev > live.rev && !saver.song) start(kept);
  }, [kept.rev]);
  return { song, now: () => live.song, local: live.local, status, why, update, fold, revert, undo: () => step("past", "future"), redo: () => step("future", "past"), canUndo: live.past.length > 0, canRedo: live.future.length > 0 };
}

// ---- finding letters on the screen -----------------------------------------------------------------

/** Every letter of a drawn line with where it is on the page: [{ at, x, right, top, bottom }], and one past the last. */
function spotsOf(element) {
  const spots = [];
  const range = document.createRange();
  let last = null;
  for (const span of element.querySelectorAll("[data-from]")) {
    const node = span.firstChild;
    if (!node) continue;
    const from = Number(span.dataset.from);
    const empty = node.data === "\u200b";
    for (let i = 0; i < (empty ? 1 : node.length); i++) {
      range.setStart(node, i);
      range.setEnd(node, i + 1);
      const box = range.getBoundingClientRect();
      if (!box.height) continue;
      if (!empty) spots.push({ at: from + i, x: box.left + scrollX, right: box.right + scrollX, top: box.top + scrollY, bottom: box.bottom + scrollY });
      last = { at: empty ? from : from + i + 1, x: box.right + scrollX, right: box.right + scrollX, top: box.top + scrollY, bottom: box.bottom + scrollY };
    }
  }
  if (!last) {
    const box = element.getBoundingClientRect();
    last = { at: 0, x: box.left + scrollX, right: box.right + scrollX, top: box.top + scrollY, bottom: box.bottom + scrollY };
  }
  return [...spots, last];
}

/** Without the spaces between two words: a finger there means the letter that follows. */
const onLetters = (spots, text) => spots.filter(({ at }) => !(text[at] === " " && at > 0 && text[at - 1] !== " " && /\S/.test(text[at + 1] || " ")));

const lineOf = (element) => ({ s: Number(element.dataset.s), l: Number(element.dataset.l) });

function letterAt(element, x, y, text) {
  const spots = onLetters(spotsOf(element), text);
  const far = (spot) => Math.max(0, spot.x - x, x - spot.right) + Math.max(0, spot.top - 20 - y, y - spot.bottom) * 3;
  return spots.reduce((best, spot) => far(spot) <= far(best) ? spot : best).at;
}

/** Where the caret goes in a line touched there: before that letter, or after it past its middle. */
function caretAt(element, x, y, text) {
  if (Math.abs(x) === Infinity) return x > 0 ? text.length : 0;
  const far = (spot) => Math.max(0, spot.x - x, x - spot.right) + Math.max(0, spot.top - 20 - y, y - spot.bottom) * 3;
  const spot = spotsOf(element).reduce((best, one) => (far(one) < far(best) ? one : best));
  return Math.min(text.length, spot.at + (x > (spot.x + spot.right) / 2 ? 1 : 0));
}

// Enlarged touch targets overlap on a dense line. Resolve the closest printed
// chord before capturing the pointer, independent of paint order.
function nearbyChord(event) {
  const direct = event.target.closest(".se-chip");
  const line = event.target.closest(".sb-line");
  if (!line || (!direct && event.pointerType !== "touch")) return direct;
  let best = direct, distance = Infinity;
  for (const chip of line.querySelectorAll(".se-chip")) {
    const box = chip.getBoundingClientRect();
    const dx = Math.max(box.left - event.clientX, event.clientX - box.right, 0);
    const dy = Math.max(box.top - event.clientY, event.clientY - box.bottom, 0);
    if (dx > 10 || dy > (event.clientY < box.top ? 10 : 4)) continue;
    const gap = Math.hypot(dx, dy) + Math.abs(event.clientX - box.left - box.width / 2) * 0.02;
    if (gap < distance) { best = chip; distance = gap; }
  }
  return best;
}

/** The word around a letter, cut in three so the letter can stand out. */
function around(text, at) {
  if (at >= text.length) return [`${text.split(/\s/).at(-1)} `, "▏", ""];
  let start = at;
  let end = at + 1;
  while (start > 0 && /\S/.test(text[start - 1]) && /\S/.test(text[at])) start--;
  while (end < text.length && /\S/.test(text[end])) end++;
  return [text.slice(start, at), text[at] === " " ? "␣" : text[at], text.slice(at + 1, end)];
}

const EDGE = 40; // px from the edge of the sheet where a finger scrolls it
const EDGE_MS = 300; // and how long it waits there

/** Carry a chord with the finger, or with `aim` look for the letter of a new one. The bubble says over which letter it
 * would fall. Nothing else moves: the sheet only scrolls, slowly, for a finger taken to its edge and kept there. */
function carry(event, { chip = null, sheet, song, label, aim = false, onDrop, onTap }) {
  const from = chip && { ...lineOf(chip.closest(".sb-line")), index: Number(chip.dataset.index) };
  const grip = chip || sheet;
  const box = chip?.getBoundingClientRect();
  const x0 = event.clientX;
  const y0 = event.clientY;
  const threshold = event.pointerType === "touch" ? 9 : 5;
  const chipX = scrollX + (box ? box.left + parseFloat(getComputedStyle(chip).paddingLeft) : x0);
  const chipY = scrollY + (box ? box.top + box.height / 2 : y0);
  const scroll0 = scrollY;
  const pane = sheet.closest(".sv-paper");
  let pane0, left0;
  let finished = false;
  let lines = null;
  let bubble = null;
  let mark = null;
  let target = null;
  let edgeSince = 0;
  let frame = 0;
  let now = event;
  grip.setPointerCapture(event.pointerId);

  // Measure individual letters only as their lines scroll into the paper.
  // Store every measurement in the coordinates at the start of the drag.
  const measure = (element, dx, dy) => {
    const { s, l } = lineOf(element);
    const { text, chords } = song.sections[s].lines[l];
    const taken = new Set(aim ? [] : chords.filter((_, i) => s !== from.s || l !== from.l || i !== from.index).map((one) => one.at));
    const beats = new Set(syllables(text).map((one) => one.start));
    const spots = onLetters(spotsOf(element), text).filter(({ at }) => at === text.length || !taken.has(at));
    for (const spot of spots) {
      spot.x += dx;
      spot.top += dy;
      spot.bottom += dy;
    }
    return { s, l, spots, beats, text };
  };
  const begin = () => {
    pane0 = pane?.scrollTop ?? 0;
    left0 = pane?.scrollLeft ?? 0;
    lines = [...sheet.querySelectorAll(".sb-line[data-s]")].map((element) => {
      const { top, bottom } = element.getBoundingClientRect();
      return { element, top: top + scrollY, bottom: bottom + scrollY };
    });
    bubble = document.createElement("div");
    bubble.className = "se-bubble";
    bubble.append(Object.assign(document.createElement("b"), { textContent: label }), document.createElement("span"));
    mark = document.createElement("div");
    mark.className = "se-mark";
    document.body.append(bubble, mark);
    chip?.classList.add("carried");
    document.documentElement.classList.add("se-carrying");
    const roll = () => {
      const by = edge();
      if (by) {
        const before = pane.scrollTop;
        pane.scrollTop += by;
        if (pane.scrollTop !== before) place();
      }
      frame = requestAnimationFrame(roll);
    };
    roll();
  };
  /** How much this frame scrolls: nothing but for a finger that went to the edge on purpose. */
  const edge = () => {
    if (!pane || getComputedStyle(pane).overflowY === "hidden") return 0;
    const area = pane.parentElement.getBoundingClientRect();
    const [up, down] = [Math.max(0, area.top) + EDGE - now.clientY, now.clientY - Math.min(innerHeight, area.bottom) + EDGE];
    const into = up > 0 && y0 - now.clientY > 24 ? -up : down > 0 && now.clientY - y0 > 24 ? down : 0;
    if (!into) edgeSince = 0;
    else edgeSince ||= performance.now();
    if (!into || performance.now() - edgeSince < EDGE_MS) return 0;
    return Math.sign(into) * (1 + 3 * Math.min(1, Math.abs(into) / EDGE));
  };
  const place = () => {
    const horizontal = (pane?.scrollLeft ?? 0) - left0;
    const x = chipX + now.clientX - x0 + horizontal;
    const shift = (pane?.scrollTop ?? 0) - pane0;
    const y = chipY + now.clientY - y0 + scrollY - scroll0 + shift;
    let best = Infinity;
    const previous = target;
    target = null;
    const bounds = pane?.parentElement.getBoundingClientRect();
    if (bounds && (now.clientX < bounds.left || now.clientX > bounds.right || now.clientY < bounds.top || now.clientY > bounds.bottom)) {
      mark.hidden = bubble.hidden = true;
      return;
    }
    const top = Math.max(0, bounds?.top ?? 0) + scrollY + shift;
    const bottom = Math.min(innerHeight, bounds?.bottom ?? innerHeight) + scrollY + shift;
    // Test the nearest line first. Even a syllable snap (-5) and hysteresis
    // (-2) can't pull a remote line past a close hit under the finger.
    const distance = (line) => Math.max(0, line.top - y, y - line.bottom);
    const visible = lines.filter((line) => line.bottom >= top && line.top <= bottom);
    visible.sort((a, b) => distance(a) - distance(b));
    for (const line of visible) {
      const lane = (line.bottom - line.top) * 0.55;
      if (Math.max(line.top - lane - y, y - line.bottom) * 3 - 7 > best) continue;
      const { s, l, spots, beats, text } = line.points ??= measure(line.element, horizontal, shift);
      for (const spot of spots) {
        if (spot.bottom < top || spot.top > bottom) continue;
        const lane = (spot.bottom - spot.top) * 0.55;
        const dy = Math.max(0, spot.top - lane - y, y - spot.bottom + 3);
        const dx = Math.abs(x - spot.x);
        // A little magnetic pull towards a word or syllable, and a small
        // hysteresis so a shaky finger can still place it on an exact letter.
        const pull = spot.at === 0 || /\s/.test(text[spot.at - 1]) ? 5 : beats.has(spot.at) ? 2 : 0;
        const far = dy * 3 + dx - (dx < 12 ? pull : 0) - (previous?.spot === spot ? 2 : 0);
        if (far < best) {
          best = far;
          target = { s, l, spot, element: line.element };
        }
      }
    }
    mark.hidden = bubble.hidden = !target;
    if (!target) return;
    const { spot } = target;
    mark.style.cssText = `transform:translate(${spot.x - horizontal - 1}px,${spot.top - shift}px);height:${spot.bottom - spot.top}px`;
    if (previous?.spot !== spot) {
      const text = song.sections[target.s].lines[target.l].text;
      const [before, letter, after] = around(text, spot.at);
      bubble.lastChild.replaceChildren(before, Object.assign(document.createElement("mark"), { textContent: letter }), after);
    }
    const half = bubble.offsetWidth / 2;
    const left = Math.min(innerWidth - half - 8, Math.max(half + 8, now.clientX));
    bubble.style.transform = `translate(${left - half}px,${Math.max(8, now.clientY - bubble.offsetHeight - (now.pointerType === "mouse" ? 22 : 46))}px)`;
  };
  const move = (next) => {
    if (next.pointerId !== event.pointerId) return;
    now = next;
    if (!lines) {
      if (Math.hypot(next.clientX - x0, next.clientY - y0) < threshold) return;
      begin();
    }
    place();
  };
  const end = (last) => {
    if (finished || (last.pointerId != null && last.pointerId !== event.pointerId)) return;
    finished = true;
    grip.removeEventListener("pointermove", move);
    grip.removeEventListener("pointerup", end);
    grip.removeEventListener("pointercancel", end);
    grip.removeEventListener("lostpointercapture", end);
    removeEventListener("keydown", cancel);
    removeEventListener("blur", end);
    removeEventListener("resize", end);
    removeEventListener("pagehide", end);
    if (grip.hasPointerCapture(event.pointerId)) grip.releasePointerCapture(event.pointerId);
    if (!lines) return last.type === "pointerup" && Math.hypot(last.clientX - x0, last.clientY - y0) < threshold && onTap(from, chip);
    cancelAnimationFrame(frame);
    // Safari can coalesce the last move into pointerup. Never accept a stale
    // target when the finger has already left the sheet.
    if (last.type === "pointerup") { now = last; place(); }
    bubble.remove();
    mark.remove();
    chip?.classList.remove("carried");
    document.documentElement.classList.remove("se-carrying");
    if (last.type === "pointerup" && target) onDrop(from, { s: target.s, l: target.l, at: target.spot.at }, target.element);
  };
  const cancel = (key) => { if (key.key === "Escape") end(key); };
  addEventListener("keydown", cancel);
  addEventListener("blur", end);
  addEventListener("resize", end);
  addEventListener("pagehide", end);
  grip.addEventListener("lostpointercapture", end);
  grip.addEventListener("pointermove", move);
  grip.addEventListener("pointerup", end);
  grip.addEventListener("pointercancel", end);
  if (aim) { begin(); place(); }
  return () => end({ type: "cancel" });
}

// ---- «Acordes» --------------------------------------------------------------------------------------

const OWN = ".se-write, .se-naming, input, select, textarea"; // what takes its own taps
const empty = () => ({ text: "", chords: [] });
const blank = (section) => !!section && isExtra(section) && !textOf(section).trim() && !hasChords(section);
/** A part of chords alone, with nothing to sing. */
const played = (section) => ["intro", "bridge", "end"].includes(section.kind) && hasChords(section) && section.lines.every((line) => !line.text);

const Here = createContext(null); // { s, l, selected }: the line being drawn and the chord chosen in it

function Chip({ chord, index, label, push }) {
  const { selected, twins } = useContext(Here);
  return html`<button type="button" class=${`sb-chord se-chip${chord.doubt ? " doubt" : ""}${selected === index ? " on" : twins?.includes(index) ? " twin" : ""}`} data-index=${index}
    style=${push ? `left:${(push / 0.82).toFixed(3)}em` : null} aria-pressed=${String(selected === index)}
    aria-label=${chord.doubt ? `${label}, dudoso` : label}>${label}</button>`;
}

const TAPS_MS = 420; // between two taps that go together
const TAPS_PX = 28;

/** The sheet, which reads as the live stand does. `write` and `leave` start writing in a line and end it, and `pen` is
 * what is being written. In «Editar» (`details`) it is one thing at a time: a tap says where a chord goes, or with
 * `words` it writes, and then each part has its tools in its heading, told by `parts`. */
function ChordSheet({ song, notation, selection, twins, onSelect, change, update, keep, stretch, hear,
  sources, keys, details, words, pen, write, leave, look, parts, seek }) {
  const sheet = useRef(null);
  const cancel = useRef(null);
  const ignore = useRef(false);
  const taps = useRef({ count: 0, at: 0, x: 0, y: 0 });
  const grip = useRef(false); // a finger carries a chord or looks for its letter
  useEffect(() => () => cancel.current?.(), [song]);
  // The page would go along with the finger, and take the chord away from it.
  useEffect(() => {
    const still = (event) => { if (grip.current && event.cancelable) event.preventDefault(); };
    const { current } = sheet;
    current.addEventListener("touchmove", still, { passive: false });
    return () => current.removeEventListener("touchmove", still);
  }, []);
  const placeOf = (element) => Number(element.closest("[data-section]").dataset.section);
  const tap = (where, element) => {
    const chord = song.sections[where.s].lines[where.l].chords[where.index];
    const same = selection?.s === where.s && selection.l === where.l && selection.index === where.index;
    onSelect(same ? null : { ...where, place: placeOf(element) });
    if (!same) hear(chord.name);
  };
  const onPointerDown = (event) => {
    if (event.target.closest(OWN)) return;
    if (!event.isPrimary || event.button > 0) return;
    const chip = words ? null : nearbyChord(event);
    ignore.current = grip.current = !!chip;
    if (!chip) {
      const { count, at, x, y } = taps.current;
      const near = event.timeStamp - at < TAPS_MS && Math.hypot(event.clientX - x, event.clientY - y) < TAPS_PX;
      taps.current = { count: near ? count + 1 : 1, at: event.timeStamp, x: event.clientX, y: event.clientY };
      return onPart(hold.onPointerDown)(event);
    }
    taps.current.count = 0;
    finger.current = null;
    cancel.current?.();
    cancel.current = carry(event, {
      chip, sheet: sheet.current, song, label: chip.textContent,
      onTap: tap,
      onDrop: (from, to, element) => {
        if ((from.s !== to.s || from.l !== to.l) && song.sections[to.s].lines[to.l].chords.length >= MAX_CHORDS) return tooMany();
        const [next, index] = moveChord(song, from, to);
        if (next !== song) { look(element); change(next, to.s); }
        // Moved and nothing else: the tray only follows it if it was already there.
        if (selection) onSelect({ s: to.s, l: to.l, index, place: placeOf(element) });
      },
    });
  };
  /** A finger held on the words: it looks for its letter, and letting go says what to put there. */
  const aim = ({ event }) => {
    cancel.current?.();
    grip.current = true;
    cancel.current = carry(event, {
      aim: true, sheet: sheet.current, song, label: "Acorde o letra",
      onDrop: (_, to, element) => onSelect(spotAt(to, element)),
    });
  };
  /** A letter of the words, or the chord that is over it. */
  const spotAt = ({ s, l, at }, element) => {
    const { text, chords } = song.sections[s].lines[l];
    const index = text && at < text.length ? chords.findIndex((chord) => chord.at === at) : -1;
    return { s, l, place: placeOf(element), ...(index >= 0 ? { index } : { at }) };
  };
  // The third tap in a row writes there. It is known when the finger lifts: only then may an iPad open its keyboard.
  const onPointerUp = (event) => {
    hold.onPointerUp(event);
    grip.current = false;
    const { count, x, y } = taps.current;
    const line = event.target.closest(".sb-line[data-s]");
    if (count !== 3 || !line || details || pen || Math.hypot(event.clientX - x, event.clientY - y) > TAPS_PX) return;
    ignore.current = true; // the click that comes with it is not another tap
    writeLine(line, event.clientX, event.clientY);
  };
  const onClick = (event) => {
    if (event.target.closest(`${OWN}, .se-bis, .sb-bis`) || (ignore.current && event.detail !== 0)) return;
    if (again && !details) return setAgain(null);
    // Safari takes a tap between two parts to the nearest line: where the finger was is what counts.
    const element = event.detail !== 0 && finger.current?.gap ? null : event.target.closest(".sb-line[data-s]");
    if (!element) { // beside the words: it ends what was being done
      if (event.target.closest("button")) return undefined;
      if (pen) return leave();
      if (selection) return details && onSelect(null);
      const { x, y } = finger.current?.gap ? finger.current : { x: event.clientX, y: event.clientY };
      return details && setHeld({ gap: true, s: gapAt(x, y), x, y, down: false });
    }
    const { s, l } = lineOf(element);
    const chip = event.target.closest(".se-chip");
    if (chip && !words) return tap({ s, l, index: Number(chip.dataset.index) }, chip);
    const { text } = song.sections[s].lines[l];
    if (words ? text || !played(song.sections[s]) : details && element.dataset.hint) return writeLine(element, event.clientX, event.clientY);
    if (pen) return leave(); // a tap elsewhere ends it, and does not start another
    if (text && !details) {
      if (event.detail !== 0 && taps.current.count > 1) return; // three taps are not three starts
      if (selection) return onSelect(null);
      return seek(placeOf(element), Number(element.dataset.row));
    }
    const spot = spotAt({ s, l, at: text ? letterAt(element, event.clientX + scrollX, event.clientY + scrollY, text) : 0 }, element);
    const same = selection && ["s", "l", "at", "index"].every((name) => selection[name] === spot[name]);
    onSelect(same ? null : spot);
  };
  const writeLine = (element, x, y) => {
    const { s, l } = lineOf(element);
    const lines = song.sections[s].lines;
    const base = l - (lines[l].again || 0);
    write({ s, place: placeOf(element), l: bisHere(lines, base).l, at: x == null ? null : caretAt(element, x + scrollX, y + scrollY, lines[l].text), top: element.getBoundingClientRect().top });
  };
  /** The caret goes out of what is being written, up or down: to the line beside it. */
  const onLeave = (by, x) => {
    const lines = [...sheet.current.querySelectorAll(".sb-line[data-s]:not([data-again]), .se-write")];
    const next = lines[lines.findIndex((one) => one.matches(".se-write")) + by];
    if (!next) return false;
    const { top, bottom } = next.getBoundingClientRect();
    writeLine(next, x, by < 0 ? bottom - 8 : top + 8);
    return true;
  };
  const verses = song.sections.filter((section) => section.kind === "verse");
  const usualOf = (section) => (section.kind === "verse" && verses.length > 1 ? `${verses.indexOf(section) + 1}. ahapaldia` : labelOf(section.kind));
  const titleOf = (section) => section.name || usualOf(section);
  const bare = (section) => section.lines.some((line) => line.text) && !hasChords(section);
  /** Chords that are played and not sung, before section `s`: the first of all is the intro, the last the ending. */
  const addBlock = (s) => {
    setNaming(null);
    const sections = [...song.sections];
    sections.splice(s, 0, { kind: s === 0 ? "intro" : s === song.sections.length ? "end" : "bridge", lines: [empty()] });
    update({ ...song, sections });
    onSelect({ s, l: 0, at: 0 });
  };
  const addLine = (s) => {
    update({ ...song, sections: song.sections.map((section, i) => (i === s ? { ...section, lines: [...section.lines, empty()] } : section)) });
    onSelect({ s, l: song.sections[s].lines.length, at: 0 });
  };
  const dropBlock = (s) => {
    setNaming(null);
    keep((now) => dropSection(now, s));
    toast("Parte quitada. Puedes deshacerlo arriba.");
  };
  const [naming, setNaming] = useState(null); // the part whose name is being written
  const [again, setAgain] = useState(null); // the «bis» that was tapped: { s, l }, as it is kept
  const everyBis = (s, l, change) => keep((now) => bisEverywhere(now, s, l, change));
  const putBis = (s, l, on) => {
    if (!on) setAgain(null);
    everyBis(s, l, (now, part, line) => setBis(now, part, line, on));
    if (!on) toast("Bis quitado. Puedes deshacerlo arriba.");
  };
  const onAgain = (s, bis) => {
    onSelect(null);
    setAgain(again?.s === s && again.l === bis.l ? null : { s, l: bis.l });
  };
  const chording = details && !words;
  const last = song.sections.length;
  const kindAt = (s) => (s === 0 ? "intro" : s === last ? "end" : "bridge");
  const adder = (s, beside) => beside?.kind !== kindAt(s) && html`<button type="button" class="se-add" aria-label=${`Añadir acordes sin letra: ${labelOf(kindAt(s))}`} title="Acordes sin letra" onClick=${() => addBlock(s)}><${Icon} name="plus" /><span>${labelOf(kindAt(s))}</span></button>`;
  // A part held (or a right click on it) shows what can be put beside it.
  const [held, setHeld] = useState(null); // { s, l, x, y, down }: `l` is null on its name, `down` while the finger that opened it is there
  const finger = useRef(null);
  const hold = useLongPress(() => {
    const press = finger.current;
    if (!press) return;
    taps.current.count = 0;
    if (press.element && !press.menu) return aim(press);
    if (press.gap && pen) return; // it ends with the tap
    const part = parts.at(press.s);
    leave();
    setHeld({ ...press, s: part() });
  });
  /** Where a part put in a place with nothing written goes: before or after the nearest one. */
  const gapAt = (x, y) => {
    const far = ({ left, right, top, bottom }) => Math.hypot(Math.max(left - x, 0, x - right), Math.max(top - y, 0, y - bottom));
    const [near] = [...sheet.current.querySelectorAll(".sb-section")].map((part) => [part, part.getBoundingClientRect()]).sort((a, b) => far(a[1]) - far(b[1]));
    return near ? Number(near[0].dataset.part) + (y > (near[1].top + near[1].bottom) / 2 ? 1 : 0) : 0;
  };
  const onPart = (handler) => (event) => {
    const own = event.target.closest(`button, ${OWN}`);
    const part = !own && event.target.closest(".sb-section");
    if (!own && !part && !(event.type === "contextmenu" && event.pointerType === "touch")) { // between two parts
      const { clientX: x, clientY: y } = event;
      finger.current = { event, gap: true, s: gapAt(x, y), x, y, down: event.type === "pointerdown" };
      return handler(event);
    }
    const line = event.target.closest(".sb-line[data-s]");
    if (part && event.type === "contextmenu" && event.pointerType === "touch") return handler(event); // it comes with a hold
    finger.current = part ? { event, s: line ? Number(line.dataset.s) : Number(part.dataset.part), element: line, menu: event.type === "contextmenu", l: line ? Number(line.dataset.l) : null, x: event.clientX, y: event.clientY, down: event.type === "pointerdown" } : null;
    if (part) handler(event);
  };
  useEffect(() => {
    if (!held?.down) return undefined;
    // Its release may click what is now under the finger: the menu waits for it (QuickMenu's `held`).
    const release = () => setHeld((menu) => menu && { ...menu, down: false });
    addEventListener("pointerup", release, true);
    addEventListener("pointercancel", release, true);
    return () => {
      removeEventListener("pointerup", release, true);
      removeEventListener("pointercancel", release, true);
    };
  }, [held?.down]);
  const line = held?.l != null && song.sections[held.s]?.lines[held.l];
  const bis = line && line.text && bisHere(song.sections[held.s].lines, held.l);
  const gap = held?.gap && [
    { id: "phrase", label: "Frase", icon: "chat", place: "Aparte, en otro color", run: () => parts.add("extra", { s: held.s }) },
    { id: "special", label: "Especial", icon: "sparkles", place: "Aparte: «Berezia»", run: () => parts.add("extra", { s: held.s, name: SPECIAL }) },
    ...["verse", "chorus"].map((kind) => ({ id: kind, label: kind === "verse" ? "Estrofa" : "Estribillo", icon: kind === "verse" ? "list" : "repeat", place: labelOf(kind), run: () => parts.add(kind, { s: held.s }) })),
    { id: "played", label: "Acordes sin letra", icon: "piano", place: labelOf(kindAt(held.s)), run: () => addBlock(held.s) },
  ];
  const beside = gap || held && song.sections[held.s] && [
    ...(bis ? [bis.bis === null
      ? { id: "bis", label: "Poner bis", icon: "repeat", place: "Se canta dos veces", run: () => putBis(held.s, bis.l, true) }
      : { id: "bis", label: "Quitar el bis", icon: "repeat", place: "Se canta una vez", run: () => putBis(held.s, bis.bis, false) }] : []),
    { id: "name", label: "Nombre y tipo", icon: "pen", place: titleOf(song.sections[held.s]), run: () => { onSelect(null); if (words) sheet.current.querySelector(`[data-part="${held.s}"] .se-part-name input`).focus(); else setNaming(held.s); } },
    { id: "before", label: "Acordes antes", icon: "up", place: labelOf(kindAt(held.s)), run: () => addBlock(held.s) },
    { id: "after", label: "Acordes después", icon: "down", place: labelOf(kindAt(held.s + 1)), run: () => addBlock(held.s + 1) },
    ...(song.sections[held.s].lines.length ? [{ id: "again", label: "Repetir esta parte", icon: "copy", place: "Otra igual debajo", run: () => {
      onSelect(null);
      setNaming(null);
      update({ ...song, sections: song.sections.flatMap((section, i) => (i === held.s ? [section, { ...section }] : [section])) });
      toast("Parte repetida debajo. Puedes deshacerlo arriba.");
    } }] : []),
    { id: "extra", label: "Frase o especial", icon: "sparkles", place: "Debajo de esta parte", run: () => setHeld({ ...held, gap: true, s: held.s + 1 }) },
    { id: "drop", label: "Quitar esta parte", icon: "trash", place: titleOf(song.sections[held.s]), run: () => dropBlock(held.s) },
  ];
  return html`<div class="sb-sheet se-sheet" ref=${sheet} ...${hold} onPointerDown=${onPointerDown} onPointerUp=${onPointerUp} onContextMenu=${onPart(hold.onContextMenu)} onClick=${onClick}
    onClickCapture=${(event) => {
      if (finger.current) hold.onClickCapture(event);
      // Its parts are not the ones they were when an empty line has cut one: that tap would fall on another.
      if (pen && event.target.closest("button") && !event.target.closest(OWN) && leave() && !event.target.closest(".se-part-tools, .se-new")) event.stopPropagation();
    }}
    onMouseDown=${(event) => pen && !event.target.closest(OWN) && event.preventDefault()}>
    ${beside && html`<${FloatingMenu} actions=${beside} anchor=${{ bar: { left: held.x - 120, top: held.y - 14, bottom: held.y + 14 }, tab: { left: held.x, width: 0 } }} held=${held.down} label="Añadir aquí" onClose=${() => setHeld(null)}
      onPick=${(id) => { setHeld(null); beside.find((one) => one.id === id).run(); }} />`}
    ${details && !words && adder(0, song.sections[0])}
    ${song.sections.map((section, s) => {
      const source = sources[s];
      const shown = song.sections[source];
      let row = -1;
      const model = bare(section) ? song.sections.find((other, i) => i !== s && other.kind === section.kind && hasChords(other)) : null;
      // From the first verse with chords, to all those without them at once.
      const others = section.kind === "verse" && section === verses.find(hasChords) ? verses.filter(bare) : [];
      const unlike = others.length || section !== song.sections.find((one) => one.kind === section.kind && hasChords(one)) ? [] : song.sections.filter((one) => one !== section && one.kind === section.kind && differ(section, one));
      const name = titleOf(section);
      return html`<section key=${keys[s]} class=${`sb-section ${section.kind}`} data-part=${s} data-section=${s}>
        ${naming === s && html`<${Naming} section=${section} usual=${usualOf(section)} onDone=${() => setNaming(null)}
          onChange=${(what, stroke) => keep((now) => ({ ...now, sections: now.sections.map((one, i) => (i === s ? { ...one, ...what } : one)) }), stroke)} />`}
        <div class="se-section-head">${words ? parts.heading(s, usualOf(section)) : html`<h3>${name}</h3>`}
          ${chording && played(section) && html`<button type="button" class="se-link" onClick=${() => addLine(s)}><${Icon} name="plus" />Línea de acordes</button>`}
          ${chording && model && html`<button type="button" class="se-link" onClick=${(event) => { event.stopPropagation(); update(copyInto(song, s, model)); }}>
            <${Icon} name="copy" />Copiar acordes de ${section.kind === "verse" ? `la estrofa ${verses.indexOf(model) + 1}` : "arriba"}</button>`}
          ${chording && others.length > 1 && html`<button type="button" class="se-link" onClick=${(event) => { event.stopPropagation(); update({ ...song, sections: song.sections.map((other) => (others.includes(other) ? copyChords(section, other) : other)) }); }}>
            <${Icon} name="copy" />Copiar a las ${others.length} estrofas sin acordes</button>`}
          ${chording && unlike.length > 0 && html`<button type="button" class="se-link" onClick=${(event) => { event.stopPropagation(); update({ ...song, sections: song.sections.map((other) => (unlike.includes(other) ? copyChords(section, other) : other)) }); toast(`Acordes puestos en ${unlike.length === 1 ? "la otra" : `las otras ${unlike.length}`}. Puedes deshacerlo arriba.`); }}>
            <${Icon} name="copy" />Igualar ${groupName(section.kind, unlike.length)}</button>`}
        </div>
        ${pen?.place === s && pen.whole
          ? html`<${Writer} key=${`pen ${pen.turn}`} ...${pen.writer} onLeave=${onLeave} />`
          : shown.lines.length
          ? shown.lines.map((line, l) => {
              if (line.text || line.chords.length) row++;
              const own = pen?.place === s && !line.again ? bisHere(shown.lines, l).l - pen.from : -1;
              if (own === 0) return html`<${Writer} key=${`pen ${pen.turn}`} ...${pen.writer} onLeave=${onLeave} />`;
              if (own > 0 && own < pen.count) return null;
              if (!line.text && !line.chords.length && !details && !selection) return null;
              const mine = selection && selection.s === source && selection.l === l;
              const bis = line.again && shown.lines[l - 1].bis;
              const end = shown.lines.findIndex((one, i) => i >= l && one.bis); // the line whose «bis» may take this one
              const chosen = (one) => again?.s === source && again.l === one?.l;
              const taken = line.again ? chosen(shown.lines.slice(0, l).findLast((one) => one.bis).bis) : end >= 0 && end - l < shown.lines[end].bis.count && chosen(shown.lines[end].bis);
              return html`${bis && (details || chosen(bis)) && html`<${Bis} key=${`bis ${l}`} bis=${bis} onTimes=${(times) => everyBis(source, bis.l, (now, part, at) => timesBis(now, part, at, times))}
                onStretch=${(count) => stretch(source, bis.l, count)} onDrop=${() => putBis(source, bis.l, false)} />`}<${Here.Provider} key=${l} value=${{ s: source, l, selected: mine ? selection.index : null, twins: twins.filter((one) => one.s === s && one.l === l).map((one) => one.index) }}>
                <${Line} line=${line} notation=${notation} mine Chord=${Chip} data-s=${source} data-l=${l} data-row=${row}
                  data-hint=${details && !line.chords.length && !textOf(shown).trim() ? parts.hint(s) : null}
                  tabIndex=${0} onKeyDown=${(event) => {
                    if (event.target !== event.currentTarget) return;
                    if (event.key === "Enter") { event.preventDefault(); if (chording) onSelect({ s: source, l, at: 0, place: s }); else writeLine(event.currentTarget); }
                    if (event.key === " ") { event.preventDefault(); seek(s, Number(event.currentTarget.dataset.row)); }
                  }} data-again=${line.again ? "" : null} data-taken=${taken ? "" : null}
                  again=${line.bis && html`<button type="button" aria-expanded=${String(details || chosen(line.bis))} aria-label="Cambiar o quitar el bis" onClick=${() => onAgain(source, line.bis)}>${line.bis.times === 2 ? "bis" : `×${line.bis.times}`}</button>`} />
              <//>`;
            })
          : html`<p class="se-again">Se vuelve a cantar</p>`}
      </section>`;
    })}
    ${details && html`<div class="se-adders">${words ? parts.adders : html`${last > 0 && adder(last, song.sections[last - 1])}${parts.extras}`}</div>`}
    ${selection && selection.index === undefined && html`<${Caret} sheet=${sheet} selection=${selection} />`}
  </div>`;
}

/** Over what a «(bis)» sings again: how many lines it takes, and how many times it is sung. */
const Bis = ({ bis: { count, most, times }, onStretch, onTimes, onDrop }) => html`<div class="se-bis" role="group" aria-label="Lo que se repite">
  <b>Bis</b>${most > 1 && html`<button type="button" class="round" aria-label="Repetir una línea menos" disabled=${count === 1} onClick=${() => onStretch(count - 1)}>−</button>`}
  <output>${count === 1 ? "1 línea" : `${count} líneas`}</output>${most > 1 && html`<button type="button" class="round" aria-label="Repetir una línea más" disabled=${count === most} onClick=${() => onStretch(count + 1)}>+</button>`}
  <button type="button" class="se-bis-times" aria-label=${`Se canta ${times} veces. Cambiar`} title="Cuántas veces se canta" onClick=${() => onTimes(times > 3 ? 2 : times + 1)}>×${times}</button>
  <button type="button" class="se-bis-drop" onClick=${onDrop}><${Icon} name="trash" />Quitar bis</button>
</div>`;

const NameField = ({ section, usual, onChange, ...rest }) => html`<input value=${section.name || ""} placeholder=${usual} maxlength=${MAX_NAME} aria-label="Nombre de la parte" ...${rest} onInput=${(event) => onChange(event.target.value)} />`;

/** The name a part is given, or none to be called by what it is. One that is only sung again is always a chorus. */
function Naming({ section, usual, onChange, onDone }) {
  const box = useRef(null);
  useEffect(() => box.current.querySelector("input").focus(), []);
  return html`<div class="se-naming" ref=${box}>
    <div class="sg-row"><${NameField} section=${section} usual=${usual} enterkeyhint="done" onChange=${(name) => onChange({ name }, "name")} onKeyDown=${(event) => ["Enter", "Escape"].includes(event.key) && onDone()} />
      <button type="button" class="btn small primary" onClick=${onDone}>Listo</button></div>
    ${section.lines.length > 0 && html`<${Pills} label="Tipo de parte" value=${section.kind} onChange=${(kind) => onChange({ kind })} options=${KINDS.map(({ value, label }) => ({ value, label }))} />`}
  </div>`;
}

/** Another one that has chords, and not the ones it would have from this. */
const differ = (section, other) => hasChords(other) && copyChords(section, other).lines.some((line, i) => line.chords.map((chord) => chord.name).join() !== other.lines[i].chords.map((chord) => chord.name).join());
const groupName = (kind, count) => (kind === "verse" ? (count === 1 ? "la otra estrofa" : `las otras ${count} estrofas`) : count === 1 ? "la otra parte igual" : `las otras ${count} partes iguales`);

const copyInto = (song, s, model) => ({ ...song, sections: song.sections.map((section, i) => (i === s ? copyChords(model, section) : section)) });

/** The line chosen, in the part where it was touched: a chorus sung again shows it more than once. */
const lineAt = (sheet, { s, l, place = s }) => sheet?.querySelector(`[data-section="${place}"] .sb-line[data-s="${s}"][data-l="${l}"]`) || sheet?.querySelector(`.sb-line[data-s="${s}"][data-l="${l}"]`);

/** Marks the letter where a chord would go. */
function Caret({ sheet, selection }) {
  const mark = useRef(null);
  useLayoutEffect(() => {
    const line = lineAt(sheet.current, selection);
    if (!line || !mark.current) return;
    const spots = spotsOf(line);
    const spot = spots[Math.max(0, spots.findIndex((one) => one.at === selection.at))];
    const base = sheet.current.getBoundingClientRect();
    const width = Math.max(8, spot.right - spot.x);
    mark.current.style.cssText = `left:${spot.x - base.left - scrollX}px;top:${spot.top - base.top - scrollY}px;width:${width}px;height:${spot.bottom - spot.top}px`;
  });
  return html`<i class="se-caret" ref=${mark} aria-hidden="true"></i>`;
}

/** The line as it is on the sheet, cut out of its photo, to compare with what was read. */
function Strip({ photo, box: [, left, top, right, bottom] }) {
  const [size, setSize] = useState(null);
  const tall = bottom - top;
  const from = { x: Math.max(0, left - 15), y: Math.max(0, top - tall * 0.3) };
  const to = { x: Math.min(1000, right + 25), y: Math.min(1000, bottom + tall * 0.15) };
  const wide = to.x - from.x;
  return html`<div class="se-strip" style=${size ? `aspect-ratio:${(wide * size.w) / ((to.y - from.y) * size.h)}` : null}>
    <img src=${`api/songs/photos/${photo}`} alt="La línea en la hoja" draggable="false" onLoad=${({ target }) => setSize({ w: target.naturalWidth, h: target.naturalHeight })}
      style=${`width:${1e5 / wide}%;transform:translate(${-from.x / 10}%,${-from.y / 10}%)`} />
  </div>`;
}

/** What can be done with the chord chosen, or put over the letter chosen: always one or two taps. */
const KIND_NAMES = { "": "Mayor", dim: "°", m7b5: "ø", "7alt": "alt" };
const KIND_SAID = { dim: "Disminuido", m7b5: "Semidisminuido" };
/** "Las 4 estrofas", or which ones when they are not all. */
const spreadName = (song, s, reach) => { // `reach` are the others
  const { kind } = song.sections[s];
  const all = song.sections.map((section, i) => [section, i]).filter(([section]) => section.kind === kind && section.lines.length).map(([, i]) => i);
  const many = kind === "verse" ? "estrofas" : kind === "chorus" ? "estribillos" : "partes iguales";
  if (reach.length + 1 === all.length) return `${kind === "chorus" ? "Los" : "Las"} ${all.length} ${many}`;
  return `${kind === "verse" ? "Ahapaldiak" : "Partes"} ${[s, ...reach].map((i) => all.indexOf(i) + 1).sort((a, b) => a - b).join(", ")}`;
};
const PANES = [["kind", "Tipo"], ["more", "Tensiones"], ["bass", "Bajo"], ["mine", "Mi versión"]];

function Tray({ song, photos, notation, selection, change, update, alone, setAlone, onSelect, onUndo, onWrite, onBis, hear, said, onPlayed, details }) {
  const [typed, setTyped] = useState(null);
  const tray = useRef(null);
  const field = useRef(null);
  const line = song.sections[selection.s]?.lines[selection.l];
  const chord = selection.index === undefined ? null : line?.chords[selection.index];
  const at = chord ? chord.at : selection.at;
  const [pane, setPane] = useState("kind");
  const [side, setSide] = useState("name"); // which of its two chords is being changed: "name" | "or"
  const shown = chord?.[side];
  const parts = shown ? splitChord(shown) : null;
  const made = parts && splitQuality(parts.quality);
  const root = parts?.root[0];
  const sign = parts?.root[1] || "";
  const key = `${selection.s}.${selection.l}.${selection.index ?? `at${selection.at}`}`;
  useEffect(() => { setTyped(null); setSide("name"); }, [key]);
  // What it was when it was chosen, to offer the same change wherever the song has that chord.
  const start = useRef({});
  if (start.current.key !== key) start.current = { key, name: start.current.putting ? null : chord?.name };
  useLayoutEffect(() => { if (typed?.length > 1) field.current?.select(); else field.current?.focus(); }, [typed === null]);
  // The line being edited stays above the tray.
  useLayoutEffect(() => {
    const element = lineAt(document.querySelector(".se-sheet"), selection);
    if (element && tray.current) uncover(element, element.getBoundingClientRect(), innerHeight - tray.current.offsetHeight);
  }, [key, song]);
  useLayoutEffect(() => putBack, []);
  const { s, l, index } = selection;
  /** Settle a doubtful chord and go on to the next one. */
  const settle = (changes) => {
    const next = editChord(song, s, l, index, changes);
    change(next);
    const left = doubtsOf(next);
    onSelect(left.find((one) => one.s > s || (one.s === s && (one.l > l || (one.l === l && one.index > index)))) || left[0] || null);
  };
  const set = (name, played = false) => {
    if (!chord && line.chords.length >= MAX_CHORDS) return tooMany();
    if (!played) hear(name);
    if (side === "or") return change(editChord(song, s, l, index, { or: name === chord.name ? undefined : name }));
    if (chord?.doubt) return settle({ name });
    if (chord) return change(editChord(song, s, l, index, { name }));
    const [next, there] = putChord(song, s, l, at, name);
    start.current.putting = true;
    change(next);
    onSelect({ s, l, index: there });
  };
  const [ways, setWays] = useState([]); // what the keys just played may be called
  usePlayed((name, others) => {
    if (!line || !onPlayed(name)) return;
    setWays([name, ...others]);
    set(name, true);
  }, chordsOf(song));
  const build = ({ root = parts.root, quality = parts.quality, bass = parts.bass }) => set(root + quality + (bass ? `/${bass}` : ""));
  const step = (by) => {
    if (!line) return;
    if (!line.text) { // no letters to go along: before or after its neighbour
      if (!chord) return;
      const [swapped, there] = swapChord(song, s, l, index, by);
      if (there !== index) change(swapped, s, `move ${s}.${l}`);
      return onSelect({ s, l, index: there });
    }
    const next = Math.min(line.text.length, Math.max(0, at + by));
    if (next === at) return;
    if (!chord) return onSelect({ s, l, at: next });
    // Over a letter that already has one, it goes past it.
    let to = next;
    while (to > 0 && to < line.text.length && line.chords.some((other, i) => i !== index && other.at === to)) to += by;
    if (line.chords.some((other, i) => i !== index && other.at === to && to < line.text.length)) return;
    const [moved, there] = moveChord(song, { s, l, index }, { s, l, at: to });
    change(moved, s, `move ${s}.${l}`);
    onSelect({ s, l, index: there });
  };
  const drop = () => {
    change(dropChord(song, s, l, index));
    onSelect(null);
  };
  useLayoutEffect(() => {
    const onKey = (event) => {
      if (event.target.closest?.("input, textarea, select, [role=dialog]") || event.metaKey || event.ctrlKey) return;
      if (/^[a-g]$/i.test(event.key) && !event.altKey) { // on a computer it is simply written
        event.preventDefault();
        return setTyped(event.key.toUpperCase());
      }
      const act = { ArrowLeft: () => step(-1), ArrowRight: () => step(1), Escape: () => onSelect(null), ...(chord ? { Delete: drop, Backspace: drop } : {}) }[event.key];
      if (!act) return;
      event.preventDefault();
      act();
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  });
  if (!line) return null;
  const known = chordsOf(song).slice(0, 12);
  const used = known.map((name) => name.split("/")[0]);
  const besides = ways.includes(shown) ? ways.filter((name) => name !== shown) : [];
  const more = chordsOfKey(keyOf(song), known.some((name) => /7/.test(name))).filter((name) => !used.includes(name));
  const reach = reachOf(song, s, l);
  const old = start.current.name;
  const others = side === "name" && chord && old && old !== chord.name ? song.sections.flatMap((section) => section.lines.flatMap((one) => one.chords)).filter((one) => one.name === old).length : 0;
  const [before, letter, after] = around(line.text, at);
  const write = () => {
    const many = line.text ? [] : readChords(typed);
    if (many.length > 1) { // "C G Am F": one after another
      if (line.chords.length + many.length - (chord ? 1 : 0) > MAX_CHORDS) return tooMany();
      const chords = many.map((name) => ({ at: 0, name }));
      const place = chord ? index : line.chords.length;
      change(withLine(song, s, l, (now) => ({ ...now, chords: [...now.chords.slice(0, place), ...chords, ...now.chords.slice(chord ? place + 1 : place)] })));
      onSelect({ s, l, index: place + many.length - 1 });
      return setTyped(null);
    }
    const name = readChord(typed) || (typed || "").trim().slice(0, 24);
    if (name) set(name);
    setTyped(null);
  };
  return html`<div class="se-tray" ref=${tray} role="toolbar" aria-label="Acorde">
    <div class="se-tray-head">
      ${line.text && html`${!details && html`<span class="se-what" role="radiogroup" aria-label="Qué se cambia">
        <button type="button" role="radio" aria-checked="true">Acorde</button>
        <button type="button" role="radio" aria-checked="false" onClick=${() => onWrite(at)}>Letra</button></span>`}
        <button type="button" class="se-tray-bis" aria-pressed=${String(!!line.again || bisHere(song.sections[s].lines, l).bis !== null)} title="Se canta otra vez" onClick=${onBis}>Bis</button>`}
      <span class="se-where">${chord?.or || side === "or"
          ? html`<span class="se-sides" role="radiogroup" aria-label="Qué acorde se cambia">
              <button type="button" role="radio" aria-checked=${String(side === "name")} onClick=${() => setSide("name")}>${showChord(chord.name, notation)}</button><i>o</i>
              <button type="button" role="radio" aria-checked=${String(side === "or")} onClick=${() => setSide("or")}>${chord.or ? showChord(chord.or, notation) : "…"}</button></span>`
          : html`<b>${chord ? chordLabel(chord, { notation, mine: true }) : "Nuevo"}</b>`}${said ? html`<small role="status">${said}</small>` : line.text && html`<small>${before}<mark>${letter}</mark>${after}</small>`}</span>
      ${!line.text && chord && html`<button type="button" class="round" aria-label="Añadir otro acorde detrás" title="Otro acorde" onClick=${() => onSelect({ s, l, at: 0 })}><${Icon} name="plus" /></button>`}
      ${onUndo && !chord?.doubt && html`<button type="button" class="round" aria-label="Deshacer lo último" title="Deshacer" onClick=${onUndo}><${Icon} name="undo" /></button>`}
      <button type="button" class="round" aria-label="Una letra a la izquierda" onClick=${() => step(-1)}><${Icon} name="left" /></button>
      <button type="button" class="round" aria-label="Una letra a la derecha" onClick=${() => step(1)}><${Icon} name="chevron" /></button>
      ${chord && html`<button type="button" class="round" aria-label="Quitar acorde" title="Quitar" onClick=${drop}><${Icon} name="trash" /></button>`}
      <button type="button" class="round" aria-label="Cerrar" onClick=${() => onSelect(null)}><${Icon} name="x" /></button>
    </div>
    ${line.box && photos[line.box[0]] && html`<${Strip} photo=${photos[line.box[0]]} box=${line.box} />`}
    ${chord?.doubt && html`<div class="se-ask" role="group" aria-label="Acorde dudoso">
      <span>${chord.alt ? "¿Cuál pone?" : "¿Pone esto?"}</span>
      <button type="button" class="se-sure" onClick=${() => settle({})}>${!chord.alt && html`<${Icon} name="check" />`}${showChord(chord.name, notation)}</button>
      ${chord.alt && html`<button type="button" class="se-sure" onClick=${() => settle({ name: chord.alt })}>${showChord(chord.alt, notation)}</button>`}
      <button type="button" class="se-none" onClick=${() => { const next = dropChord(song, s, l, index); change(next); onSelect(doubtsOf(next)[0] || null); }}>Ninguno</button>
    </div>`}
    ${(reach.length > 0 || others > 0) && html`<div class="se-spread">
      ${reach.length > 0 && html`<div role="radiogroup" aria-label="Dónde se cambia">
        <button type="button" role="radio" aria-checked=${String(!alone)} onClick=${() => setAlone(false)}>${spreadName(song, s, reach)}</button>
        <button type="button" role="radio" aria-checked=${String(alone)} onClick=${() => setAlone(true)}>Solo aquí</button></div>`}
      ${others > 0 && html`<button type="button" onClick=${() => { update(replaceChord(song, old, chord.name)); start.current.name = chord.name; }}>${others === 1 ? "El otro" : `Los otros ${others}`} ${showChord(old, notation)} → ${showChord(chord.name, notation)}</button>`}
    </div>`}
    ${besides.length > 0 && html`<div class="se-keys ways" role="group" aria-label="También puede ser"><small>O bien</small>
      ${besides.map((name) => html`<button type="button" key=${name} onClick=${() => set(name)}>${showChord(name, notation)}</button>`)}</div>`}
    ${known.length + more.length > 0 && html`<div class="se-keys known" role="group" aria-label="Acordes de la canción">
      ${known.map((name) => html`<button type="button" key=${name} aria-pressed=${String(shown === name)} onClick=${() => set(name)}>${showChord(name, notation)}</button>`)}
      ${more.map((name) => html`<button type="button" class="of-key" key=${`key ${name}`} title="Del tono de la canción" onClick=${() => set(name)}>${showChord(name, notation)}</button>`)}
    </div>`}
    <div class="se-keys roots" role="group" aria-label="Nota">
      ${ROOTS.map((note) => html`<button type="button" key=${note} aria-pressed=${String(root === note)} onClick=${() => set(note + (parts?.quality || ""))}>${showChord(note, notation)}</button>`)}
      ${["#", "b"].map((mark) => html`<button type="button" key=${mark} class="sign" disabled=${!parts} aria-label=${mark === "#" ? "Sostenido" : "Bemol"} aria-pressed=${String(!!parts && sign === mark)} onClick=${() => set(root + (sign === mark ? "" : mark) + parts.quality)}>${mark === "#" ? "♯" : "♭"}</button>`)}
    </div>
    <div class="se-panes">
      <div role="tablist" aria-label="Qué se le pone">${PANES.map(([value, label]) => html`<button type="button" role="tab" key=${value} aria-selected=${String(pane === value)} onClick=${() => { setTyped(null); setPane(value); }}>${label}</button>`)}</div>
      <button type="button" aria-label="Escribir el acorde" title="Escribir el acorde" aria-pressed=${String(typed !== null)} onClick=${() => setTyped(typed === null ? (shown ? showChord(shown, notation) : "") : null)}><${Icon} name="keyboard" /></button>
    </div>
    ${typed !== null
      ? html`<div class="se-keys"><input ref=${field} value=${typed} maxlength=${line.text ? 24 : 160} placeholder=${line.text ? (notation === "latin" ? "Do7b9/Mi" : "C7b9/E") : notation === "latin" ? "Do Sol La- Fa" : "C G Am F"} aria-label=${line.text ? "Escribe el acorde" : "Escribe uno o varios acordes"} autocapitalize="off" autocorrect="off" spellcheck="false"
          onInput=${(event) => setTyped(event.target.value)} onBlur=${write} onKeyDown=${(event) => event.key === "Enter" && event.target.blur()} /></div>`
      : pane === "kind" ? html`<div class="se-keys grid" role="group" aria-label="Tipo">
          ${KINDS_OF_CHORD.map((kind) => html`<button type="button" key=${kind || "major"} aria-label=${KIND_SAID[kind]} title=${KIND_SAID[kind]} disabled=${!parts} aria-pressed=${String(!!parts && pressedKinds(parts.quality).includes(kind))} onClick=${() => build({ quality: pressKind(parts.quality, kind) })}>${KIND_NAMES[kind] ?? showChord(`C${kind}`).slice(1)}</button>`)}</div>`
      : pane === "more" ? html`<div class="se-keys grid" role="group" aria-label="Tensiones">
          ${TENSIONS.map((one) => html`<button type="button" key=${one} disabled=${!parts} aria-pressed=${String(!!made && made.tensions.includes(one))} onClick=${() => build({ quality: toggleTension(parts.quality, one) })}>${one.replace("b", "♭").replace("#", "♯")}</button>`)}
          <button type="button" disabled=${!parts} aria-pressed=${String(!!made?.added)} onClick=${() => build({ quality: made?.added ? made.base : made?.base === "m" ? "m(add9)" : "add9" })}>add9</button></div>`
      : pane === "bass" ? html`<div class="se-keys grid seven" role="group" aria-label="Bajo">
          <button type="button" disabled=${!parts?.bass} onClick=${() => build({ bass: "" })}aria-label="Sin bajo"><${Icon} name="x" /></button>
          ${NOTES.map((note) => html`<button type="button" key=${note} disabled=${!parts} aria-pressed=${String(parts?.bass === note)} onClick=${() => build({ bass: note })}>${showChord(note, notation)}</button>`)}</div>`
      : html`<div class="se-keys" role="group" aria-label="Mi versión">
          ${!chord?.mine && (chord?.or
            ? html`<button type="button" onClick=${() => { setSide("name"); change(editChord(song, s, l, index, { or: undefined })); }}><${Icon} name="x" />Quitar la otra opción</button>`
            : html`<button type="button" disabled=${!chord} aria-pressed=${String(side === "or")} onClick=${() => setSide(side === "or" ? "name" : "or")}><${Icon} name="plus" />Otra opción aquí</button>`)}
          <button type="button" disabled=${!chord} aria-pressed=${String(!!chord?.mine)} onClick=${() => { setSide("name"); change(editChord(song, s, l, index, { mine: chord.mine ? undefined : true })); }}>Solo en mi versión</button>
        </div>`}
  </div>`;
}

// ---- «Editar» ---------------------------------------------------------------------------------------

/** The title and whose it is, at the top of the sheet. */
function Titles({ song, update }) {
  const field = (name, label, placeholder) => html`<input class=${`se-of-${name}`} value=${song[name] || ""} placeholder=${placeholder} aria-label=${label} maxlength="120" enterkeyhint="done"
    onInput=${(event) => update((now) => ({ ...now, [name]: event.target.value }), name)} onKeyDown=${(event) => event.key === "Enter" && event.target.blur()} />`;
  return html`<div class="se-titles">${field("title", "Título", "Título")}${field("author", "Autor u origen", "Autor u origen")}${field("trans", "Trans del piano", "Trans del piano")}</div>`;
}

/** What a part is called and what can be done with it, in its own heading. */
function Heading({ section, first, last, usual, onChange, onMove, onRepeat, onJoin, onDrop }) {
  const tool = (icon, label, run, disabled = false) => html`<button type="button" class="round" aria-label=${label} title=${label} disabled=${disabled} onClick=${run}><${Icon} name=${icon} /></button>`;
  return html`<div class="se-part-head">
    <span class="se-part-name"><${NameField} section=${section} usual=${usual} size=${Math.max(8, (section.name || usual).length + 1)} enterkeyhint="done" onChange=${(name) => onChange({ name }, "name")} onKeyDown=${(event) => event.key === "Enter" && event.target.blur()} />
      ${section.lines.length > 0 && html`<label class="se-kind" title="Tipo de parte"><select aria-label="Tipo de parte" value=${section.kind} onChange=${(event) => onChange({ kind: event.target.value })}>
        ${KINDS.map(({ value, label }) => html`<option key=${value} value=${value}>${label}</option>`)}</select><${Icon} name="down" /></label>`}</span>
    <span class="se-part-tools">
      ${tool("up", "Subir sección", () => onMove(-1), first)}${tool("down", "Bajar sección", () => onMove(1), last)}${tool("copy", "Duplicar sección", onRepeat)}
      ${!first && section.lines.length > 0 && tool("bracket", "Unir a la de arriba", onJoin)}${tool("trash", "Eliminar sección", onDrop)}</span>
  </div>`;
}

/** A name for each part that stays with it when others come and go, so that what is under the finger is still its own. */
function useKeys(sections) {
  const kept = useRef({ sections: [], names: new WeakMap(), next: 0 }).current;
  if (kept.sections !== sections) {
    const taken = new Set();
    sections.forEach((section, i) => {
      const same = sections.length === kept.sections.length && !sections.includes(kept.sections[i]);
      let name = kept.names.get(section) ?? (same ? kept.names.get(kept.sections[i]) : undefined);
      if (name === undefined || taken.has(name)) name = kept.next++;
      taken.add(name);
      kept.names.set(section, name);
    });
    kept.sections = sections;
  }
  const seen = new Set();
  return sections.map((section, i) => { // the same one twice still needs two
    const name = kept.names.get(section);
    if (seen.has(name)) return `${name}.${i}`;
    seen.add(name);
    return name;
  });
}

// ---- the editor ---------------------------------------------------------------------------------------

function Photo({ photos, line, onClose }) {
  const [near, setNear] = useState(false);
  const body = useRef(null);
  const box = line?.box;
  // The line chosen comes to the middle of the photo.
  useEffect(() => {
    const picture = box && body.current.children[box[0]];
    if (!picture) return;
    const top = picture.offsetTop + (picture.offsetHeight * (box[2] + box[4])) / 2000 - body.current.clientHeight / 2;
    body.current.scrollTo({ top, left: near ? (picture.offsetWidth * box[1]) / 1000 - 20 : 0, behavior: "smooth" });
  }, [box?.join(), near]);
  return html`<aside class="se-photo" aria-label="Foto original">
    <div class=${`se-photo-body${near ? " near" : ""}`} ref=${body}>
      ${photos.map((photo, i) => html`<div key=${photo} class="se-page"><img src=${`api/songs/photos/${photo}`} alt="Hoja original" onClick=${() => setNear(!near)} />
        ${box?.[0] === i && html`<i style=${`left:${box[1] / 10}%;top:${box[2] / 10}%;width:${(box[3] - box[1]) / 10}%;height:${(box[4] - box[2]) / 10}%`} aria-hidden="true"></i>`}</div>`)}
    </div>
    <span class="se-photo-tools">
      <button type="button" class="round" aria-label=${near ? "Alejar" : "Acercar"} onClick=${() => setNear(!near)}><${Icon} name=${near ? "shrink" : "expand"} /></button>
      <button type="button" class="round" aria-label="Ocultar la foto" onClick=${onClose}><${Icon} name="x" /></button>
    </span>
  </aside>`;
}

const LOOK_MS = 20_000; // the server looks for a song's chords a while after its words change

/** The parts of a song in their order, or null with one still blank, which the server does not keep. */
const partsOf = (song) => (song.sections.some((section) => section.kind !== "chorus" && !textOf(section).trim() && !hasChords(section)) ? null : song.sections.map((section) => section.kind).join());

/** What the chords others have written say of this song's own: asked again each time it is saved. A tip tells its part
 * by its place, so with a part added or taken out there are none until the next answer. */
function useTips(id, rev, status, parts) {
  const [told, setTold] = useState(null);
  const about = useRef(null); // the parts the last answer was for
  useEffect(() => {
    if (status !== "saved") return undefined;
    let timer = null;
    let gone = false;
    const ask = (tries) => songsApi(`/${id}/tips`, "POST", {}).then((answer) => {
      if (gone) return;
      about.current = parts;
      setTold(answer.told);
      if (!answer.looked && tries > 0) timer = setTimeout(() => ask(tries - 1), LOOK_MS);
    }, () => {}); // with no words yet there is nothing to say
    ask(6);
    return () => {
      gone = true;
      clearTimeout(timer);
    };
  }, [rev, status]);
  return [parts && about.current === parts ? told : null, setTold];
}

/** The song with each «(bis)» written out and the chords the live stand infers, and `close` to go back to how it is
 * kept: an inferred chord that nobody touched never enters a save. A chorus sung again is edited where it is. */
function filledIn(song) {
  const base = opened(song), visible = unfolded(song);
  const originals = new Map();
  const sourcesAt = song.sections.map((_, s) => song.sections.indexOf(wholeSection(song, s)));
  const sections = base.sections.map((section, s) => {
    const { lent, lentLines, lines } = visible.sections[s];
    if (sourcesAt[s] !== s || (lent === undefined && !lentLines)) return section;
    const filled = { ...section, lines: section.lines.map((line, l) => (lentLines && !lentLines[l] ? line : { ...line, chords: lines[l].chords })) };
    originals.set(filled, section);
    return filled;
  });
  return { full: { ...base, sections }, sourcesAt, close: (next) => closed({ ...next, sections: next.sections.map((part) => originals.get(part) || part) }) };
}

let going = null; // «Editar» goes on in the next song, in "chords" or "words": what was being edited in the one before
const SAVED = { saved: "Guardado", saving: "Guardando…", error: "Sin conexión, se guardará al volver" };

export function SongEditor({ kept, ai, playing, references, notation, onNotation, onRead, onRemove, home, pictures = null, act = null }) {
  const { song, now, local, status, why, update, fold, revert, undo, redo, canUndo, canRedo } = useSong(kept, () => look());
  const seen = useRef(null); // where what is before the eyes was, until the sheet is drawn again
  const look = (line) => { seen.current ??= sight(line); };
  useLayoutEffect(() => {
    steady(seen.current);
    seen.current = null;
  }, [song]);
  const [details, setDetails] = useState(going !== null);
  const [mode, setMode] = useState(going || "chords"); // in «Editar», one thing at a time: "chords" | "words"
  const words = details && mode === "words";
  const [selection, setSelection] = useState(null); // { s, l, index } a chord, or { s, l, at } a letter; `place` is the part where it was touched
  const [photo, setPhoto] = useState(false);
  const [asking, setAsking] = useState(null); // "remove" | "read": what needs a second tap
  // What is being written: the part `s`, the song it was (`base`) and how each song since then has it (`states`).
  const [pen, setPen] = useState(null);
  const writing = useRef(null); // the same, known at once
  const turn = useRef(0);
  const hold = (next) => { writing.current = next; setPen(next); };
  const state = pen?.states.get(song);
  useEffect(() => { if (pen && !state && writing.current === pen) hold(null); }, [pen, state]); // it changed elsewhere
  /** Where a part is once others have come or gone. */
  const partAt = (s) => {
    const part = now().sections[s];
    return () => { const i = now().sections.indexOf(part); return i < 0 ? s : i; };
  };
  /** The lines opened with Enter and left empty, before or after the ones written, go: they are not the space
   * between two verses. */
  const trim = () => {
    const open = writing.current;
    const { from, count } = open.states.get(now()) || {};
    if (open.whole || !(count > 1)) return;
    const { lines } = now().sections[open.s];
    const bare = (l) => !lines[l].text.trim() && !lines[l].chords.length;
    let [first, end] = [from, from + count];
    while (end - first > 1 && bare(end - 1)) end--;
    while (end - first > 1 && bare(first)) first++;
    if (end - first < count) rewrite([...lines.slice(0, from), ...lines.slice(first, end), ...lines.slice(from + count)], { count: end - first });
  };
  /** End what is being written, all of it one step back. True if an empty line made two parts of one. */
  const leave = (which = null) => {
    const open = writing.current;
    if (!open || (which !== null && which !== open.turn)) return false;
    trim();
    hold(null);
    const last = now();
    if (blank(last.sections[open.s])) { // something apart that was not written after all
      update(dropSection(last, open.s));
      setApart(null);
      return true;
    }
    const { alone, count, twins, base } = open.states.get(last) || {};
    if (!twins || last === open.base) return false;
    let next = last;
    for (const s of [open.s, ...(alone ? [] : twins.filter((twin) => !twin.tune).map((twin) => twin.s))].sort((a, b) => b - a)) {
      const part = next.sections[s];
      const full = part.lines.filter((line) => line.text.trim() || line.chords.length);
      // A line left without words is a line taken out; in «Editar» it is the space between two verses.
      const made = open.whole || count > 1 ? tidyPart(next, s) : full.length && full.length < part.lines.length ? [{ ...part, lines: full }] : null;
      if (made) next = { ...next, sections: next.sections.flatMap((one, i) => (i === s ? made : [one])) };
    }
    if (next !== last) update(next);
    fold(base);
    const cut = next.sections.length !== last.sections.length;
    if (cut) setApart(null); // it was told by its place
    return cut;
  };
  const select = (next) => {
    const [s, place] = next && writing.current ? [partAt(next.s), partAt(next.place ?? next.s)] : [];
    leave();
    if (s) next = { ...next, s: s(), place: place() };
    if (next) setMode("chords");
    setSelection(next && { ...next, place: next.place ?? (selection?.s === next.s ? selection.place : next.s) });
  };
  /** Write in line `l` of a part, or in «Editar» in all of it, with the caret before the letter `at` of that line. */
  const write = ({ s, place = s, l, at = null, top = null, whole = details }) => {
    const open = writing.current;
    if (open && !whole && !open.whole && open.s === s && open.states.has(now())) { // another line of the same edit
      open.states.set(now(), { ...open.states.get(now()), from: l, count: 1 });
      return hold({ ...open, place, at: at ?? Infinity, turn: ++turn.current });
    }
    const [part, shown] = [partAt(s), partAt(place)];
    leave();
    setSelection(null);
    if (whole) setMode("words");
    const base = now();
    const { lines } = base.sections[part()];
    const before = whole ? lines.slice(0, l).reduce((sum, line) => sum + line.text.length + 1, 0) : 0;
    const twins = sameParts(base, part()).map((twin) => ({ ...twin, lines: base.sections[twin.s].lines }));
    hold({ s: part(), place: shown(), whole, base, at: before + (at ?? lines[l]?.text.length ?? 0), top, turn: ++turn.current, stroke: `words ${turn.current}`,
      states: new WeakMap([[base, { from: whole ? 0 : l, count: 1, alone: false, twins, base }]]) });
  };
  /** The part being written with other lines, and with them the ones that say the same. */
  const rewrite = (lines, more = {}) => {
    const open = writing.current;
    const last = now();
    const kept = open?.states.get(last);
    if (!kept) return;
    const twins = writeSame(last.sections[open.s].lines, lines, kept.twins);
    const next = { ...last, sections: last.sections.map((one, i) => {
      if (i === open.s) return { ...one, lines };
      const twin = !kept.alone && twins.find((twin) => twin.s === i);
      return twin && twin.lines !== one.lines ? { ...one, lines: twin.lines } : one;
    }) };
    open.states.set(next, { ...kept, ...more, twins });
    update(next, open.stroke);
  };
  const type = (text) => {
    const open = writing.current;
    const kept = open?.states.get(now());
    if (!kept) return;
    const { lines } = now().sections[open.s];
    const [from, count] = open.whole ? [0, lines.length] : [kept.from, kept.count];
    const own = lines.slice(from, from + count);
    if (own.map((line) => line.text).join("\n") === text) return;
    const made = reflow(own, text);
    rewrite([...lines.slice(0, from), ...made, ...lines.slice(from + count)], open.whole ? {} : { count: made.length });
  };
  /** Only in this part, the others as they were; or in all the ones that say the same. */
  const writeAlone = (alone) => {
    const open = writing.current;
    const last = now();
    const kept = open.states.get(last);
    const next = { ...last, sections: last.sections.map((one, i) => {
      const twin = kept.twins.find((twin) => twin.s === i);
      return !twin ? one : alone ? open.base.sections[i] : twin.lines === one.lines ? one : { ...one, lines: twin.lines };
    }) };
    open.states.set(next, { ...kept, alone });
    update(next);
  };
  /** A chord played on the piano over a letter of what is being written, which keeps the caret. It is a step of its own,
   * and goes too to the parts with the same chords, as from the tray; `tune` tells those that have other words. */
  const playThere = (row, letter, name) => {
    const open = writing.current;
    const last = now();
    const kept = open?.states.get(last);
    if (!kept) return;
    const { s } = open;
    const joined = { ...last, sections: last.sections.map((one, i) => {
      const twin = kept.twins.find((twin) => twin.s === i);
      return twin && twin.lines !== one.lines ? { ...one, lines: twin.lines } : one;
    }) };
    const { full, close } = filledIn(joined);
    const l = full.sections[s].lines.findIndex((line, i, all) => !line.again && bisHere(all, i).l === (open.whole ? 0 : kept.from) + row);
    const { text, chords } = full.sections[s].lines[l];
    const at = Math.min(letter, text.length);
    // Past the last letter they add up, but the one just played there gives way to the next.
    const index = at < text.length ? chords.findIndex((chord) => chord.at === at) : kept.after === l && chords.at(-1)?.at === at ? chords.length - 1 : -1;
    if (index < 0 && chords.length >= MAX_CHORDS) return tooMany();
    const put = index < 0 ? putChord(full, s, l, at, name)[0] : editChord(full, s, l, index, { name });
    const all = close(carryOver(full, echo(full, put, s), s));
    const same = (i) => JSON.stringify(all.sections[i].lines) === JSON.stringify(joined.sections[i].lines);
    const twins = [...kept.twins.map((twin) => ({ ...twin, lines: all.sections[twin.s].lines })), ...all.sections.flatMap(({ lines }, i) =>
      i === s || same(i) || kept.twins.some((twin) => twin.s === i) ? [] : [{ s: i, to: last.sections[s].lines.map(() => null), lines, tune: true }])];
    const next = { ...last, sections: last.sections.map((one, i) => (i === s || (!kept.alone && !same(i)) ? all.sections[i] : one)) };
    open.states.set(next, { ...kept, twins, base: next, after: at === text.length ? l : null });
    fold(kept.base);
    update(next);
  };
  const forget = () => {
    const open = writing.current;
    if (!open || open.whole) return leave();
    hold(null);
    revert(open.base);
    if (blank(open.base.sections[open.s])) update(dropSection(open.base, open.s));
  };
  const settings = () => {
    select(null);
    setAsking(null);
    setMode(song.sections.some((section) => textOf(section).trim() || hasChords(section)) ? "chords" : "words");
    setDetails(!details);
  };
  useEffect(() => { going = null; }, []);
  const beside = besides(kept.id);
  const walk = beside && { ...beside, go: (by) => {
    if (!(by < 0 ? beside.before : beside.after)) return;
    leave();
    going = details ? mode : null;
    beside.go(by);
  } };
  /** From the chords to the words of the place that was chosen, if any. */
  const turnTo = (next) => {
    setAsking(null);
    if (next === "words" && selection && full.sections[selection.s]?.lines[selection.l]?.text) return writeHere(selection.at ?? full.sections[selection.s].lines[selection.l].chords[selection.index].at);
    select(null);
    return setMode(next);
  };
  const writeHere = (at) => {
    const { lines } = full.sections[selection.s];
    write({ s: selection.s, place: selection.place, l: bisHere(lines, selection.l - (lines[selection.l].again || 0)).l, at, top: lineAt(document.querySelector(".se-sheet"), selection)?.getBoundingClientRect().top });
  };
  // The same line stays before the eyes, though the sheet is drawn in another way.
  const eyes = useRef(null);
  const drawn = `${details} ${words}`;
  const was = useRef(drawn);
  if (was.current !== drawn) {
    was.current = drawn;
    const { seen, top } = sight() || {};
    eyes.current = seen?.dataset.s ? { ...lineOf(seen), place: Number(seen.closest("[data-section]").dataset.section), top } : null;
  }
  useLayoutEffect(() => {
    const line = eyes.current && !writing.current && lineAt(document.querySelector(".se-sheet"), eyes.current);
    const pane = line && details && line.closest(".sv-paper");
    // From the first one, its tools are before the eyes; any other, below the bar that stays over the sheet.
    if (pane && !(eyes.current.place === 0 && eyes.current.l === 0)) {
      const under = pane.querySelector(".se-mode").offsetHeight + pane.getBoundingClientRect().top;
      const head = line.previousElementSibling?.matches(".se-section-head") ? line.previousElementSibling : line;
      pane.scrollTop += head.getBoundingClientRect().top - Math.max(under + 8, eyes.current.top - (line.offsetTop - head.offsetTop));
    }
    eyes.current = null;
  }, [drawn]);
  const [apart, setApart] = useState(null); // the section changed by itself, its like left alone
  /** A change in the chords of section `s`, done too in the ones that have the same. */
  // `selection` counts the lines of `full`.
  const { full, close, sourcesAt } = useMemo(() => filledIn(song), [song]);
  const updateFull = (next, stroke) => {
    if (next.sections.length !== song.sections.length) setApart(null); // it was told by its place
    update(close(next), stroke);
  };
  const change = (next, s = selection.s, stroke = null) => updateFull(apart === s ? next : carryOver(full, echo(full, next, s), s), stroke);
  const twins = selection?.index === undefined || !selection || apart === selection.s ? []
    : [[selection.l, selection.index], ...echoesOf(full, selection.s, selection.l, selection.index).map((one) => [one.l, one.index])].flatMap(([l, index], i) => [...(i ? [{ s: selection.s, l, index }] : []), ...twinsOf(full, selection.s, l, index)]);
  const stretch = (s, l, count) => { setSelection(null); update(stretchBis(song, s, l, count)); };
  /** A change in the song as it is kept: what was chosen or left apart was told by its place. */
  const keep = (make, stroke) => { setSelection(null); setApart(null); update(make, stroke); };
  const keys = useKeys(song.sections);
  const [piano, setPiano] = useState(pianoHere);
  useEffect(() => {
    findPiano().then(setPiano);
    return watchPiano(setPiano);
  }, []);
  const [odd, setOdd] = useState(false); // what was played is no chord known here
  useEffect(() => {
    const timer = odd && setTimeout(() => setOdd(false), 2500);
    return () => clearTimeout(timer);
  }, [odd]);
  const onPlayed = (name) => { setOdd(name === null ? {} : false); return name !== null; };
  const said = odd ? "No reconozco ese acorde" : null;
  const connect = async () => { if (!await findPiano(true)) toast("No veo ningún piano. Conéctalo y vuelve a probar."); };
  const [sound, setSound] = useState(() => readPref("songs.sound") === "on");
  useEffect(() => { if (sound) preparePiano(); }, [sound]);
  const hear = (name) => { if (sound) playChord(name); };
  const switchSound = () => {
    setSound(!sound);
    writePref("songs.sound", sound ? null : "on");
    if (!sound) playChord(chordsOf(song)[0] || "C"); // so it is known at once whether it is heard
  };
  const back = (step) => {
    select(null);
    step();
  };
  useLayoutEffect(() => { // with what is on the screen, or an Escape in a hurry would go past the tray
    const onKey = (event) => {
      const free = !selection && !writing.current && !event.defaultPrevented && !event.altKey && !event.metaKey && !event.ctrlKey && !event.shiftKey
        && !event.target.closest?.("input, select, textarea, [role=radiogroup], .se-tray") && !document.querySelector('[role="dialog"], [role="menu"], .sa-desk[data-wide], .sa-now[data-playing]');
      if (free && details && event.key === "Escape") return settings();
      const by = { ArrowLeft: -1, ArrowRight: 1 }[event.key];
      if (free && by && walk) return walk.go(by);
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "z" || event.target.closest?.("input, .sf-paste")) return;
      if (event.target.closest?.(".sa-controls, .sa-floating, .se-head") || document.querySelector('[role="dialog"]')) return;
      event.preventDefault();
      if (writing.current) (event.shiftKey ? redo : undo)(); // letter by letter; once it ends it goes back whole
      else back(event.shiftKey ? redo : undo);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  });
  const doubtful = countDoubts(song);
  const settleDoubts = () => update((now) => ({
    ...now,
    doubts: [],
    sections: now.sections.map((section) => ({ ...section, lines: section.lines.map((line) => ({ ...line, chords: line.chords.map(({ doubt, alt, ...sure }) => sure) })) })),
  }));
  const review = () => {
    select(doubtsOf(full)[0]);
  };
  const [told, setTold] = useTips(kept.id, kept.rev, status, partsOf(song));
  const [sheet, setSheet] = useState(null); // "search" | "tips"
  const sung = song.sections.some((section) => textOf(section).trim());
  const tips = told ? splitTips(told.tips.filter((tip) => stands(song, tip))) : [[], []];
  const show = (next) => { setSelection(null); setSheet(next); };
  const confirmed = (what, run) => () => (asking === what ? (setAsking(null), run()) : setAsking(what));
  const songStatus = html`<small class=${status} role="status">${status === "refused" ? `Sin guardar: ${why}` : SAVED[status]}</small>`;
  const historyButtons = html`
      <button type="button" class="round" aria-label="Deshacer" title="Deshacer" disabled=${!canUndo} onClick=${() => back(undo)}><${Icon} name="undo" /></button>
      <button type="button" class="round" aria-label="Rehacer" title="Rehacer" disabled=${!canRedo} onClick=${() => back(redo)}><${Icon} name="redo" /></button>`;
  // What the song has besides its words, in the same column over the sheet.
  const kit = () => html`<div class="se-kit" role="group" aria-label="Herramientas de la canción">
      ${!words && html`<${Tone} song=${song} notation=${notation} onShift=${(steps) => update((now) => shiftSong(now, steps))} onKey=${(key) => update((now) => ({ ...now, key }))} />
      <button type="button" class="btn small se-sound" aria-label="Sonido" aria-pressed=${String(sound)} title="Oír cada acorde al tocarlo" onClick=${switchSound}><${Icon} name=${sound ? "volume" : "mute"} /><span>Sonido</span></button>
      ${!piano && supportsMidi() && html`<button type="button" class="btn small quiet" aria-label="Conectar piano" onClick=${connect}><${Icon} name="piano" /><span>Conectar piano</span></button>`}
      <${Pills} label="Nombre de los acordes" value=${notation} onChange=${onNotation} options=${NAMES} />
      ${sung && html`<button type="button" class="btn small" aria-label="Buscar acordes" onClick=${() => show("search")}><${Icon} name="search" /><span>Buscar acordes</span></button>`}
      ${!tips[0].length && tips[1].length > 0 && html`<button type="button" class="btn small" onClick=${() => show("tips")}><${Icon} name="sparkles" />Comparar con ${told.source}</button>`}`}
      ${kept.photos.length > 0 && html`<button type="button" class="btn small" aria-label=${photo ? "Ocultar la foto" : "Ver la foto"} aria-pressed=${String(photo)} onClick=${() => setPhoto(!photo)}><${Icon} name="gallery" /><span>${photo ? "Ocultar foto" : "Ver foto"}</span></button>`}
      ${ai && kept.photos.length > 0 && html`<button type="button" class="btn small quiet" aria-label=${asking === "read" ? null : "Leer la foto otra vez"} onClick=${confirmed("read", onRead)}><${Icon} name="refresh" />${asking === "read" ? "Se perderán los cambios. ¿Leer otra vez?" : html`<span>Leer la foto otra vez</span>`}</button>`}
      ${sung && html`<${SongAudio} id=${kept.id} audio=${kept.audio || null} title=${song.title} />`}
      ${sung && pictures && html`<${SongPicture} song=${kept} about=${pictures} act=${act} />`}
      <button type="button" class="btn small quiet" aria-label=${asking === "remove" ? null : "Eliminar canción"} onClick=${confirmed("remove", onRemove)}><${Icon} name="trash" />${asking === "remove" ? "¿Eliminar del todo?" : html`<span>Eliminar canción</span>`}</button>
    </div>
    ${!words && piano && html`<p class="se-piano"><${Icon} name="piano" />Toca un sitio y toca el acorde en el piano</p>`}
    ${!words && song.capo > 0 && song.sections.some(hasChords) && note("note", "Los acordes no están en su tono real", `La hoja dice «cejilla ${song.capo}»: la canción suena ${song.capo === 1 ? "un semitono" : `${song.capo} semitonos`} más arriba de lo escrito.`, html`
      <button type="button" class="btn small primary" onClick=${() => { setSelection(null); update((now) => ({ ...shiftSong(now, now.capo), capo: 0 })); }}>Pasar a su tono real</button>
      <button type="button" class="btn small" onClick=${() => update((now) => ({ ...now, capo: 0 }))}>Dejarlos así</button>`)}
    ${(song.doubts.length > 0 || doubtful > 0) && note("eye", "Compruébalo con la hoja", [doubtful === 1 ? "Hay un acorde dudoso, en ámbar." : doubtful > 0 && `Hay ${doubtful} acordes dudosos, en ámbar.`, ...song.doubts].filter(Boolean).join(" "), html`
      ${doubtful > 0 && html`<button type="button" class="btn small primary" onClick=${review}>${doubtful === 1 ? "Revisar" : "Revisar una a una"}</button>`}
      <button type="button" class="btn small" onClick=${settleDoubts}>Está todo bien</button>`)}
    ${!words && tips[0].length > 0 && note("sparkles", tips[0].length === 1 ? "1 propuesta para tus acordes" : `${tips[0].length} propuestas para tus acordes`, `${told.source ? `Comparados con ${[told.source, told.artist].filter(Boolean).join(", ")}: coinciden en un ${Math.round(told.same * 100)} %.` : "Hay partes sin acordes que se cantan como otras que sí los tienen."} Nada cambia sin tu sí.`, html`
      <button type="button" class="btn small primary" onClick=${() => show("tips")}>${tips[0].length === 1 ? "Verla" : "Ver una a una"}</button>`)}
    ${!words && sung && !song.sections.some(hasChords) && note("note", playing ? "Buscando acordes…" : references ? (references === 1 ? "1 fuente para revisar" : `${references} fuentes para revisar`) : "Sin acordes", references ? "Comprueba la versión antes de usarla." : "Solo se añaden acordes si hay una hoja que coincide con tu letra.", html`
      <button type="button" class="btn small primary" onClick=${() => show("search")}>${references ? "Ver fuentes" : "Buscar fuentes"}</button>`)}`;
  const note = (icon, title, text, buttons) => html`<div class="se-doubts" role="note"><${Icon} name=${icon} /><p class="grow"><b>${title}</b> ${text}</p><span class="sg-row">${buttons}</span></div>`;
  /** Something done to a part, once what was being written has ended. */
  const onPart = (s, make) => () => {
    const part = partAt(s);
    leave();
    keep((now) => make(now, part()));
  };
  const swap = (now, s, count, ...made) => ({ ...now, sections: [...now.sections.slice(0, s), ...made, ...now.sections.slice(s + count)] });
  const add = (kind, { s = null, name } = {}) => {
    leave();
    const at = s ?? now().sections.length;
    const part = { kind, ...(name && { name }), lines: [empty()] };
    update((now) => ({ ...now, sections: [...now.sections.slice(0, at), part, ...now.sections.slice(at)] }));
    write({ s: at, l: 0 });
  };
  const hint = (s) => (song.sections[s]?.kind === "chorus" && song.sections.slice(0, s).some((one) => one.kind === "chorus" && textOf(one).trim()) ? "Escribe, o déjalo vacío para repetir el leloa" : "Escribe aquí la letra");
  const parts = {
    at: partAt, hint,
    heading: (s, usual) => html`<${Heading} section=${song.sections[s]} usual=${usual} first=${s === 0} last=${s === song.sections.length - 1}
      onChange=${(what, stroke) => update((now) => ({ ...now, sections: now.sections.map((one, i) => (i === s ? { ...one, ...what } : one)) }), stroke && `${stroke} ${keys[s]}`)}
      onMove=${(by) => onPart(s, (now, s) => (by < 0 ? swap(now, s - 1, 2, now.sections[s], now.sections[s - 1]) : swap(now, s, 2, now.sections[s + 1], now.sections[s])))()}
      onRepeat=${onPart(s, (now, s) => swap(now, s, 1, now.sections[s], { ...now.sections[s] }))}
      onJoin=${onPart(s, (now, s) => swap(now, s - 1, 2, { ...now.sections[s - 1], lines: [...now.sections[s - 1].lines, ...now.sections[s].lines] }))}
      onDrop=${() => { onPart(s, dropSection)(); toast("Parte quitada. Puedes deshacerlo arriba."); }} />`,
    add,
    get adders() { return html`${["verse", "chorus", "bridge"].map((kind) => html`<button type="button" class="se-add se-new" key=${kind} onClick=${() => add(kind)}><${Icon} name="plus" />${labelOf(kind)}</button>`)}${this.extras}`; },
    extras: [undefined, SPECIAL].map((name) => html`<button type="button" class="se-add se-new extra" key=${name || "extra"} title="Aparte: en otro color, y no hace falta cantarla" onClick=${() => add("extra", { name })}><${Icon} name="plus" />${name || labelOf("extra")}</button>`),
  };
  /** What the writer needs, for the song as it is now. */
  const penNow = () => {
    const { s, place, whole, at, top, turn } = pen;
    const { lines } = song.sections[s];
    const [from, count] = whole ? [0, lines.length] : [state.from, state.count];
    const shown = full.sections[s].lines.filter((line) => !line.again); // with the chords of others it borrows
    const twins = state.twins.filter((twin) => whole || twin.tune || twin.to[from] != null);
    const chordAt = (row, col) => {
      const line = now().sections[s].lines[from + row];
      const { text } = sungAgain(line)[0];
      const letter = Math.min(col, text.length);
      const index = text && letter < text.length ? shown[from + row].chords.findIndex((chord) => chord.at === letter) : -1;
      leave();
      const { sections } = opened(now());
      const part = now().sections.findIndex((one) => one.lines.includes(line));
      const l = part < 0 ? -1 : sections[part].lines.findIndex((one, i, all) => !one.again && now().sections[part].lines[bisHere(all, i).l] === line);
      if (l >= 0) select({ s: part, place: part === s ? place : part, l, ...(index >= 0 ? { index } : { at: letter }) });
    };
    return { place, whole, from, count, turn, writer: {
      whole, known: chordsOf(full), at, top, notation, piano, said, hint: hint(s), onWrite: type, onPlay: (row, letter, name) => onPlayed(name) && playThere(row, letter, name), onDone: () => leave(turn), onCancel: forget, onChord: chordAt, onStep: (again) => (again ? redo() : undo()),
      lines: lines.slice(from, from + count).map((line, i) => ({ text: line.text, chords: shown[from + i]?.chords || line.chords })),
      onBis: whole && { on: (row) => !!lines[row] && !!sungAgain(lines[row])[1], put: (row) => lines[row]?.text && rewrite(setBis(now(), s, row, !sungAgain(lines[row])[1]).sections[s].lines) },
      children: twins.length > 0 && html`<span class="se-same" role="radiogroup" aria-label="Dónde se escribe">
        <button type="button" role="radio" aria-checked=${String(!state.alone)} onClick=${() => state.alone && writeAlone(false)}>${spreadName(song, s, twins.map((twin) => twin.s))}</button>
        <button type="button" role="radio" aria-checked=${String(state.alone)} onClick=${() => !state.alone && writeAlone(true)}>Solo aquí</button></span>`,
    } };
  };
  const overlays = html`
    ${sheet === "search" && html`<${ChordSearch} id=${kept.id} song=${song} notation=${notation} ai=${ai} onTake=${(found) => update((now) => ({ ...now, ...found, capo: 0 }))} onClose=${() => setSheet(null)} />`}
    ${sheet === "tips" && told && html`<${Tips} id=${kept.id} song=${song} told=${told} notation=${notation} update=${update} onRefused=${setTold} onClose=${() => setSheet(null)} />`}`;
  const tray = selection && html`<${Tray} song=${full} photos=${kept.photos} notation=${notation} selection=${selection} change=${change} update=${updateFull} alone=${apart === selection.s} setAlone=${(alone) => setApart(alone ? selection.s : null)} onSelect=${select} onUndo=${canUndo ? () => back(undo) : null} hear=${hear} said=${said} onPlayed=${onPlayed}
    details=${details} onWrite=${writeHere}
    onBis=${() => {
      const { l, bis } = bisHere(full.sections[selection.s].lines, selection.l);
      setSelection(null);
      update((now) => bisEverywhere(now, selection.s, bis ?? l, (made, part, at) => setBis(made, part, at, bis === null)));
      toast(bis === null ? "Bis puesto. Toca la marca «bis» para cambiarlo." : "Bis quitado. Puedes deshacerlo arriba.");
    }} />`;
  const tools = html`<div class="sa-song-tools">
    <button class="btn small" type="button" aria-label=${details ? "Listo, dejar de editar" : "Editar canción"} aria-pressed=${String(details)} onClick=${settings}>
      <${Icon} name=${details ? "check" : "pen"} />${details ? "Listo" : "Editar"}${!details && (doubtful || song.doubts.length || tips[0].length) > 0 && html`<i class="sa-attention"></i>`}
    </button>
    ${historyButtons}
  </div>`;
  const chosenLine = selection ? full.sections[selection.s]?.lines[selection.l] : null;
  const above = details && photo && html`<${Photo} photos=${kept.photos} line=${chosenLine} onClose=${() => setPhoto(false)} />`;
  const paper = (seek) => {
    const sheet = html`<${ChordSheet} song=${full} notation=${notation} selection=${selection} twins=${twins} onSelect=${select} change=${change}
      update=${updateFull} keep=${keep} stretch=${stretch} hear=${hear} sources=${sourcesAt} keys=${keys} details=${details} words=${words}
      pen=${state ? penNow() : null} write=${write} leave=${leave} look=${look} parts=${parts} seek=${seek} />`;
    if (details) return html`<div class="se-edit" onClick=${(event) => event.target === event.currentTarget && select(null)}>
      <div class="se-mode"><${Walk} to=${walk}><${Pills} label="Qué se edita" value=${words ? "words" : "chords"} onChange=${turnTo} options=${MODES} /><//></div>
      ${kit()}${words && html`<${Titles} song=${song} update=${update} />`}${!words && song.source && song.sections.some(hasChords) && html`<${Credit} source=${song.source} />`}${sheet}</div>`;
    return full.sections.length ? sheet : html`<button class="btn" type="button" onClick=${() => { settings(); add("verse"); }}>Escribir letra</button>`;
  };
  const workspace = { paper, tools, above, tray, local, details, words, walk, songStatus, status, editing: !!(details || selection || state),
    close: () => { select(null); setDetails(false); } };
  return html`<${Rehearsal} id=${kept.id} song=${song} notation=${notation} home=${home} workspace=${workspace} />${overlays}`;
}
