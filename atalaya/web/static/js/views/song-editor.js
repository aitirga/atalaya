// One stand for editing and rehearsal. The player can seek on words, hold one
// to rewrite it, or move its chord without leaving the sheet or stopping the band.

import { createContext, html, useCallback, useContext, useEffect, useLayoutEffect, useMemo, useRef, useState } from "../../vendor/preact-htm.js";
import {
  KINDS, KINDS_OF_CHORD, MAX_NAME, ROOTS, TENSIONS, bassesOf, bisHere, carryOver, chordLabel, chordsOf, chordsOfKey, closed, copyChords, countDoubts,
  doubtsOf, dropChord, dropSection, echo, echoesOf, editChord, hasChords, keyOf, labelOf, moveChord, opened, pressKind, pressedKinds, putChord, reachOf, readChord, readChords,
  reflow, replaceChord, setBis, shiftSong, showChord, splitChord, splitQuality, splitSection, stretchBis, swapChord, syllables, textOf, toggleTension, twinsOf, unfolded, wholeSection, withLine,
} from "../../songbook/model.js";
import { Line } from "../../songbook/sheet.js";
import { useLongPress } from "../blocks.js";
import { playChord, preparePiano } from "../chord-sound.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { saverOf } from "../songs-saver.js";
import { splitTips, stands } from "../song-tips.js";
import { readPref, toast, writePref } from "../store.js";
import { FloatingMenu } from "./quick-actions.js";
import { SongAudio } from "./song-audio.js";
import { ChordSearch, Credit, Tips } from "./song-chords.js";
import { Rehearsal } from "./song-rehearsal.js";
import { Rhythm } from "./song-rhythm.js";
import { Tone } from "./song-tone.js";
import { songsApi } from "./songs.js";

export const NAMES = [{ value: "english", label: "C D E" }, { value: "latin", label: "Do Re Mi" }];
const TOGETHER_MS = 1200; // letters typed in a row are undone at once
const STEPS = 200; // how far back one can undo
const MAX_CHORDS = 40; // per line in songs/music.py
const tooMany = () => toast("Caben 40 acordes por línea. Pon los siguientes en otra línea.");
const editable = ({ title, author, key = "", trans = "", capo, sections, doubts, source = null }) => ({ title, author, key, trans, capo, sections, doubts, source });

/** The song being edited, with undo and a save that follows every change (songs-saver.js). */
function useSong(kept) {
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
  return { song, local: live.local, status, why, update, undo: () => step("past", "future"), redo: () => step("future", "past"), canUndo: live.past.length > 0, canRedo: live.future.length > 0 };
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

/** Carry a chord with the finger. The bubble above it says over which letter it would fall. */
function carry(event, { chip, sheet, song, label, onDrop, onTap }) {
  const from = { ...lineOf(chip.closest(".sb-line")), index: Number(chip.dataset.index) };
  const box = chip.getBoundingClientRect();
  const x0 = event.clientX;
  const y0 = event.clientY;
  const threshold = event.pointerType === "touch" ? 9 : 5;
  const chipX = box.left + scrollX + parseFloat(getComputedStyle(chip).paddingLeft);
  const chipY = box.top + box.height / 2 + scrollY;
  const scroll0 = scrollY;
  const pane = sheet.closest(".sv-paper");
  let pane0, left0;
  let finished = false;
  let lines = null;
  let bubble = null;
  let mark = null;
  let target = null;
  let edge = 0;
  let frame = 0;
  let now = event;
  chip.setPointerCapture(event.pointerId);

  // Measure individual letters only as their lines scroll into the paper.
  // Store every measurement in the coordinates at the start of the drag.
  const measure = (element, dx, dy) => {
    const { s, l } = lineOf(element);
    const { text, chords } = song.sections[s].lines[l];
    const taken = new Set(chords.filter((_, i) => s !== from.s || l !== from.l || i !== from.index).map((one) => one.at));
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
    lines = [...sheet.querySelectorAll(".sb-line")].map((element) => {
      const { top, bottom } = element.getBoundingClientRect();
      return { element, top: top + scrollY, bottom: bottom + scrollY };
    });
    bubble = document.createElement("div");
    bubble.className = "se-bubble";
    bubble.append(Object.assign(document.createElement("b"), { textContent: label }), document.createElement("span"));
    mark = document.createElement("div");
    mark.className = "se-mark";
    document.body.append(bubble, mark);
    chip.classList.add("carried");
    document.documentElement.classList.add("se-carrying");
    const roll = () => {
      if (edge) {
        (pane || window).scrollBy(0, edge);
        place();
      }
      frame = requestAnimationFrame(roll);
    };
    roll();
  };
  const place = () => {
    const horizontal = (pane?.scrollLeft ?? 0) - left0;
    const x = chipX + now.clientX - x0 + horizontal;
    const shift = (pane?.scrollTop ?? 0) - pane0;
    const y = chipY + now.clientY - y0 + scrollY - scroll0 + shift;
    let best = Infinity;
    const previous = target;
    target = null;
    const bounds = pane?.getBoundingClientRect();
    if (bounds && (now.clientX < bounds.left || now.clientX > bounds.right || now.clientY < bounds.top || now.clientY > bounds.bottom)) {
      edge = 0;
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
          target = { s, l, spot };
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
    const bounds = pane?.getBoundingClientRect();
    edge = next.clientY < (bounds?.top || 0) + 60 ? -8 : next.clientY > (bounds?.bottom || innerHeight) - 60 ? 8 : 0;
    place();
  };
  const end = (last) => {
    if (finished || (last.pointerId != null && last.pointerId !== event.pointerId)) return;
    finished = true;
    chip.removeEventListener("pointermove", move);
    chip.removeEventListener("pointerup", end);
    chip.removeEventListener("pointercancel", end);
    chip.removeEventListener("lostpointercapture", end);
    removeEventListener("keydown", cancel);
    removeEventListener("blur", end);
    removeEventListener("resize", end);
    removeEventListener("pagehide", end);
    if (chip.hasPointerCapture(event.pointerId)) chip.releasePointerCapture(event.pointerId);
    if (!lines) return last.type === "pointerup" && Math.hypot(last.clientX - x0, last.clientY - y0) < threshold && onTap(from);
    cancelAnimationFrame(frame);
    // Safari can coalesce the last move into pointerup. Never accept a stale
    // target when the finger has already left the sheet.
    if (last.type === "pointerup") { now = last; place(); }
    bubble.remove();
    mark.remove();
    chip.classList.remove("carried");
    document.documentElement.classList.remove("se-carrying");
    if (last.type === "pointerup" && target) onDrop(from, { s: target.s, l: target.l, at: target.spot.at });
  };
  const cancel = (key) => { if (key.key === "Escape") end(key); };
  addEventListener("keydown", cancel);
  addEventListener("blur", end);
  addEventListener("resize", end);
  addEventListener("pagehide", end);
  chip.addEventListener("lostpointercapture", end);
  chip.addEventListener("pointermove", move);
  chip.addEventListener("pointerup", end);
  chip.addEventListener("pointercancel", end);
  return () => end({ type: "cancel" });
}

// ---- «Acordes» --------------------------------------------------------------------------------------

const Here = createContext(null); // { s, l, selected }: the line being drawn and the chord chosen in it

function Chip({ chord, index, label, push }) {
  const { selected, twins } = useContext(Here);
  return html`<button type="button" class=${`sb-chord se-chip${chord.doubt ? " doubt" : ""}${selected === index ? " on" : twins?.includes(index) ? " twin" : ""}`} data-index=${index}
    style=${push ? `left:${(push / 0.82).toFixed(3)}em` : null} aria-pressed=${String(selected === index)}
    aria-label=${chord.doubt ? `${label}, dudoso` : label}>${label}</button>`;
}

function ChordSheet({ song, notation, selection, twins, onSelect, change, update, keep, stretch, hear,
  sources, details, lyrics, editLine, adding, seek }) {
  const sheet = useRef(null);
  const cancel = useRef(null);
  const ignore = useRef(false);
  useEffect(() => () => cancel.current?.(), [song]);
  const tap = (where) => {
    const chord = song.sections[where.s].lines[where.l].chords[where.index];
    const same = selection?.s === where.s && selection.l === where.l && selection.index === where.index;
    onSelect(same ? null : where);
    if (!same) hear(chord.name);
  };
  const onPointerDown = (event) => {
    if (!event.isPrimary || event.button > 0) return;
    const chip = nearbyChord(event);
    ignore.current = !!chip;
    if (!chip) return onPart(hold.onPointerDown)(event);
    finger.current = null;
    cancel.current?.();
    cancel.current = carry(event, {
      chip, sheet: sheet.current, song, label: chip.textContent,
      onTap: tap,
      onDrop: (from, to) => {
        if ((from.s !== to.s || from.l !== to.l) && song.sections[to.s].lines[to.l].chords.length >= MAX_CHORDS) return tooMany();
        const [next, index] = moveChord(song, from, to);
        if (next !== song) change(next, to.s);
        onSelect({ s: to.s, l: to.l, index });
      },
    });
  };
  const onClick = (event) => {
    if (ignore.current && event.detail !== 0) return;
    const element = event.target.closest(".sb-line");
    if (!element) return;
    const { s, l } = lineOf(element);
    const chip = event.target.closest(".se-chip");
    if (chip) return tap({ s, l, index: Number(chip.dataset.index) });
    const text = song.sections[s].lines[l].text;
    if (!adding && text) {
      if (event.detail === 2) return writeLine(element, event.clientX, event.clientY);
      if (selection || lyrics) return onSelect(null);
      return seek(Number(element.closest("[data-section]").dataset.section), Number(element.dataset.row));
    }
    const at = letterAt(element, event.clientX + scrollX, event.clientY + scrollY, text);
    const index = text && at < text.length ? song.sections[s].lines[l].chords.findIndex((chord) => chord.at === at) : -1;
    if (index >= 0) return tap({ s, l, index });
    onSelect({ s, l, at });
  };
  const writeLine = (element, x, y, holding = false) => {
    const { s, l } = lineOf(element);
    const lines = song.sections[s].lines;
    const base = l - (lines[l].again || 0);
    const at = x == null ? 0 : letterAt(element, x + scrollX, y + scrollY, lines[l].text);
    editLine({ s, l: bisHere(lines, base).l, at, expanded: base, holding });
  };
  const verses = song.sections.filter((section) => section.kind === "verse");
  const titleOf = (section) => section.name || (section.kind === "verse" && verses.length > 1 ? `${verses.indexOf(section) + 1}. ahapaldia` : labelOf(section.kind));
  const bare = (section) => section.lines.some((line) => line.text) && !hasChords(section);
  const empty = () => ({ text: "", chords: [] });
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
  const putBis = (s, l, on) => keep((now) => setBis(now, s, l, on));
  const last = song.sections.length;
  const kindAt = (s) => (s === 0 ? "intro" : s === last ? "end" : "bridge");
  const adder = (s, beside) => beside?.kind !== kindAt(s) && html`<button type="button" class="se-add" aria-label=${`Añadir acordes sin letra: ${labelOf(kindAt(s))}`} title="Acordes sin letra" onClick=${() => addBlock(s)}><${Icon} name="plus" /><span>${labelOf(kindAt(s))}</span></button>`;
  // A part held (or a right click on it) shows what can be put beside it.
  const [held, setHeld] = useState(null); // { s, l, x, y, down }: `l` is null on its name, `down` while the finger that opened it is there
  const finger = useRef(null);
  const hold = useLongPress(() => {
    const press = finger.current;
    if (!press) return;
    if (press.element && !details && !press.menu) writeLine(press.element, press.x, press.y, true);
    else setHeld(press);
  });
  const onPart = (handler) => (event) => {
    const part = !event.target.closest("button, .se-naming") && event.target.closest(".sb-section");
    const line = event.target.closest(".sb-line");
    finger.current = part ? { s: line ? Number(line.dataset.s) : Number(part.dataset.part), element: line, menu: event.type === "contextmenu", l: line ? Number(line.dataset.l) : null, x: event.clientX, y: event.clientY, down: event.type === "pointerdown" } : null;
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
  const beside = held && song.sections[held.s] && [
    ...(bis ? [bis.bis === null
      ? { id: "bis", label: "Poner bis", icon: "repeat", place: "Se canta dos veces", run: () => putBis(held.s, bis.l, true) }
      : { id: "bis", label: "Quitar el bis", icon: "repeat", place: "Se canta una vez", run: () => putBis(held.s, bis.bis, false) }] : []),
    { id: "name", label: "Nombre y tipo", icon: "pen", place: titleOf(song.sections[held.s]), run: () => { onSelect(null); setNaming(held.s); } },
    { id: "before", label: "Acordes antes", icon: "up", place: labelOf(kindAt(held.s)), run: () => addBlock(held.s) },
    { id: "after", label: "Acordes después", icon: "down", place: labelOf(kindAt(held.s + 1)), run: () => addBlock(held.s + 1) },
    ...(song.sections[held.s].lines.length ? [{ id: "again", label: "Repetir esta parte", icon: "copy", place: "Otra igual debajo", run: () => {
      onSelect(null);
      setNaming(null);
      update({ ...song, sections: song.sections.flatMap((section, i) => (i === held.s ? [section, { ...section }] : [section])) });
      toast("Parte repetida debajo. Puedes deshacerlo arriba.");
    } }] : []),
    { id: "drop", label: "Quitar esta parte", icon: "trash", place: titleOf(song.sections[held.s]), run: () => dropBlock(held.s) },
  ];
  return html`<div class="sb-sheet se-sheet" ref=${sheet} ...${hold} onPointerDown=${onPointerDown} onContextMenu=${onPart(hold.onContextMenu)} onClickCapture=${(event) => finger.current && hold.onClickCapture(event)} onClick=${onClick}>
    ${beside && html`<${FloatingMenu} actions=${beside} anchor=${{ bar: { left: held.x - 120, top: held.y - 14, bottom: held.y + 14 }, tab: { left: held.x, width: 0 } }} held=${held.down} label="Añadir aquí" onClose=${() => setHeld(null)}
      onPick=${(id) => { setHeld(null); beside.find((one) => one.id === id).run(); }} />`}
    ${details && adder(0, song.sections[0])}
    ${song.sections.map((section, s) => {
      const source = sources[s];
      const shown = song.sections[source];
      let row = -1;
      const played = ["intro", "bridge", "end"].includes(section.kind) && section.lines.every((line) => !line.text);
      const model = bare(section) ? song.sections.find((other, i) => i !== s && other.kind === section.kind && hasChords(other)) : null;
      // From the first verse with chords, to all those without them at once.
      const others = section.kind === "verse" && section === verses.find(hasChords) ? verses.filter(bare) : [];
      const unlike = others.length || section !== song.sections.find((one) => one.kind === section.kind && hasChords(one)) ? [] : song.sections.filter((one) => one !== section && one.kind === section.kind && differ(section, one));
      const name = titleOf(section);
      return html`<section key=${s} class=${`sb-section ${section.kind}`} data-part=${s} data-section=${s}>
        ${naming === s && html`<${Naming} section=${section} usual=${titleOf({ ...section, name: "" })} onDone=${() => setNaming(null)}
          onChange=${(what, stroke) => keep((now) => ({ ...now, sections: now.sections.map((one, i) => (i === s ? { ...one, ...what } : one)) }), stroke)} />`}
        <div class="se-section-head"><h3>${name}</h3>
          ${details && played && html`<span class="se-block-tools">
            <button type="button" class="se-link" onClick=${() => addLine(s)}><${Icon} name="plus" />Línea</button>
            <button type="button" class="se-link" aria-label=${`Quitar ${name}`} title="Quitar" onClick=${() => dropBlock(s)}><${Icon} name="trash" /></button></span>`}
          ${details && model && html`<button type="button" class="se-link" onClick=${(event) => { event.stopPropagation(); update(copyInto(song, s, model)); }}>
            <${Icon} name="copy" />Copiar acordes de ${section.kind === "verse" ? `la estrofa ${verses.indexOf(model) + 1}` : "arriba"}</button>`}
          ${details && others.length > 1 && html`<button type="button" class="se-link" onClick=${(event) => { event.stopPropagation(); update({ ...song, sections: song.sections.map((other) => (others.includes(other) ? copyChords(section, other) : other)) }); }}>
            <${Icon} name="copy" />Copiar a las ${others.length} estrofas sin acordes</button>`}
          ${details && unlike.length > 0 && html`<button type="button" class="se-link" onClick=${(event) => { event.stopPropagation(); update({ ...song, sections: song.sections.map((other) => (unlike.includes(other) ? copyChords(section, other) : other)) }); toast(`Acordes puestos en ${unlike.length === 1 ? "la otra" : `las otras ${unlike.length}`}. Puedes deshacerlo arriba.`); }}>
            <${Icon} name="copy" />Igualar ${groupName(section.kind, unlike.length)}</button>`}
        </div>
        ${shown.lines.length
          ? shown.lines.map((line, l) => {
              if (line.text || line.chords.length) row++;
              else if (!details && !adding && !selection) return null;
              const mine = selection && selection.s === source && selection.l === l;
              const bis = details && line.again && shown.lines[l - 1].bis;
              return html`${bis && html`<${Bis} key=${`bis ${l}`} bis=${bis} onStretch=${(count) => stretch(source, bis.l, count)} onDrop=${() => putBis(source, bis.l, false)} />`}<${Here.Provider} key=${l} value=${{ s: source, l, selected: mine ? selection.index : null, twins: twins.filter((one) => one.s === s && one.l === l).map((one) => one.index) }}>
                <${Line} line=${line} notation=${notation} mine Chord=${Chip} data-s=${source} data-l=${l} data-row=${row}
                  data-editing=${lyrics?.s === source && lyrics.expanded === l ? "" : null}
                  tabIndex=${0} onKeyDown=${(event) => {
                    if (event.target !== event.currentTarget) return;
                    if (event.key === "Enter") { event.preventDefault(); writeLine(event.currentTarget); }
                    if (event.key === " ") { event.preventDefault(); seek(s, Number(event.currentTarget.dataset.row)); }
                  }} data-again=${line.again ? "" : null} />
              <//>`;
            })
          : html`<p class="se-again">Se vuelve a cantar</p>`}
      </section>`;
    })}
    ${details && adder(last, song.sections[last - 1])}
    ${selection && selection.index === undefined && html`<${Caret} sheet=${sheet} selection=${selection} />`}
  </div>`;
}

/** Over what a «(bis)» sings again: how many lines it takes. */
const Bis = ({ bis: { count, most }, onStretch, onDrop }) => html`<div class="se-bis" role="group" aria-label="Lo que se repite">
  <b>Bis</b>${most > 1 && html`<button type="button" class="round" aria-label="Repetir una línea menos" disabled=${count === 1} onClick=${() => onStretch(count - 1)}>−</button>`}
  <output>${count === 1 ? "1 línea" : `${count} líneas`}</output>${most > 1 && html`<button type="button" class="round" aria-label="Repetir una línea más" disabled=${count === most} onClick=${() => onStretch(count + 1)}>+</button>`}
  <button type="button" class="round" aria-label="Quitar el bis" title="Quitar el bis" onClick=${onDrop}><${Icon} name="trash" /></button>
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

/** Marks the letter where a chord would go. */
function Caret({ sheet, selection }) {
  const mark = useRef(null);
  useLayoutEffect(() => {
    const line = sheet.current?.querySelector(`[data-s="${selection.s}"][data-l="${selection.l}"]`);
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
const KIND_NAMES = { "": "Mayor", m7b5: "ø", "7alt": "alt" };
/** "Las 4 estrofas", or which ones when they are not all. */
const spreadName = (song, s, reach) => {
  const { kind } = song.sections[s];
  const all = song.sections.map((section, i) => [section, i]).filter(([section]) => section.kind === kind && section.lines.length).map(([, i]) => i);
  const many = kind === "verse" ? "estrofas" : kind === "chorus" ? "estribillos" : "partes iguales";
  if (reach.length + 1 === all.length) return all.length === 2 ? `${kind === "verse" ? "Las" : "En"} 2 ${many}` : `${kind === "verse" ? "Las" : kind === "chorus" ? "Los" : "Las"} ${all.length} ${many}`;
  return `${kind === "verse" ? "Ahapaldiak" : "Partes"} ${[s, ...reach].map((i) => all.indexOf(i) + 1).sort((a, b) => a - b).join(", ")}`;
};
const PANES = [["kind", "Tipo"], ["more", "Tensiones"], ["bass", "Bajo"], ["mine", "Mi versión"]];

function Tray({ song, photos, notation, selection, change, update, alone, setAlone, onSelect, onUndo, hear }) {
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
  useEffect(() => {
    const element = document.querySelector(`.se-sheet [data-s="${selection.s}"][data-l="${selection.l}"]`);
    if (!element || !tray.current) return;
    const pane = element.closest(".sv-paper");
    const box = element.getBoundingClientRect();
    const area = pane?.getBoundingClientRect();
    const bottom = getComputedStyle(tray.current).position === "fixed" ? innerHeight - tray.current.offsetHeight : innerHeight;
    const over = box.bottom - (Math.min(area?.bottom ?? innerHeight, bottom) - 16);
    const under = box.top - (area?.top || 0) - 12;
    if (over > 0 || under < 0) (pane || window).scrollBy({ top: over > 0 ? over : under, behavior: "smooth" });
  }, [key]);
  const { s, l, index } = selection;
  /** Settle a doubtful chord and go on to the next one. */
  const settle = (changes) => {
    const next = editChord(song, s, l, index, changes);
    change(next);
    const left = doubtsOf(next);
    onSelect(left.find((one) => one.s > s || (one.s === s && (one.l > l || (one.l === l && one.index > index)))) || left[0] || null);
  };
  const set = (name) => {
    if (!chord && line.chords.length >= MAX_CHORDS) return tooMany();
    hear(name);
    if (side === "or") return change(editChord(song, s, l, index, { or: name === chord.name ? undefined : name }));
    if (chord?.doubt) return settle({ name });
    if (chord) return change(editChord(song, s, l, index, { name }));
    const [next, there] = putChord(song, s, l, at, name);
    start.current.putting = true;
    change(next);
    onSelect({ s, l, index: there });
  };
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
  useEffect(() => {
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
      <span class="se-where">${chord?.or || side === "or"
          ? html`<span class="se-sides" role="radiogroup" aria-label="Qué acorde se cambia">
              <button type="button" role="radio" aria-checked=${String(side === "name")} onClick=${() => setSide("name")}>${showChord(chord.name, notation)}</button><i>o</i>
              <button type="button" role="radio" aria-checked=${String(side === "or")} onClick=${() => setSide("or")}>${chord.or ? showChord(chord.or, notation) : "…"}</button></span>`
          : html`<b>${chord ? chordLabel(chord, { notation, mine: true }) : "Acorde nuevo"}</b>`}${line.text && html`<small>${before}<mark>${letter}</mark>${after}</small>`}</span>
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
          ${KINDS_OF_CHORD.map((kind) => html`<button type="button" key=${kind || "major"} disabled=${!parts} aria-pressed=${String(!!parts && pressedKinds(parts.quality).includes(kind))} onClick=${() => build({ quality: pressKind(parts.quality, kind) })}>${KIND_NAMES[kind] ?? showChord(`C${kind}`).slice(1)}</button>`)}</div>`
      : pane === "more" ? html`<div class="se-keys grid" role="group" aria-label="Tensiones">
          ${TENSIONS.map((one) => html`<button type="button" key=${one} disabled=${!parts} aria-pressed=${String(!!made && made.tensions.includes(one))} onClick=${() => build({ quality: toggleTension(parts.quality, one) })}>${one.replace("b", "♭").replace("#", "♯")}</button>`)}
          <button type="button" disabled=${!parts} aria-pressed=${String(!!made?.added)} onClick=${() => build({ quality: made?.added ? made.base : made?.base === "m" ? "m(add9)" : "add9" })}>add9</button></div>`
      : pane === "bass" ? html`<div class="se-keys grid seven" role="group" aria-label="Bajo">
          <button type="button" disabled=${!parts?.bass} onClick=${() => build({ bass: "" })}aria-label="Sin bajo"><${Icon} name="x" /></button>
          ${bassesOf(parts?.root || "C").map((note) => html`<button type="button" key=${note} disabled=${!parts} aria-pressed=${String(parts?.bass === note)} onClick=${() => build({ bass: note })}>${showChord(note, notation)}</button>`)}</div>`
      : html`<div class="se-keys" role="group" aria-label="Mi versión">
          ${!chord?.mine && (chord?.or
            ? html`<button type="button" onClick=${() => { setSide("name"); change(editChord(song, s, l, index, { or: undefined })); }}><${Icon} name="x" />Quitar la otra opción</button>`
            : html`<button type="button" disabled=${!chord} aria-pressed=${String(side === "or")} onClick=${() => setSide(side === "or" ? "name" : "or")}><${Icon} name="plus" />Otra opción aquí</button>`)}
          <button type="button" disabled=${!chord} aria-pressed=${String(!!chord?.mine)} onClick=${() => { setSide("name"); change(editChord(song, s, l, index, { mine: chord.mine ? undefined : true })); }}>Solo en mi versión</button>
        </div>`}
  </div>`;
}

// ---- «Letra» ----------------------------------------------------------------------------------------

function LyricTray({ song, location, update, done, select, editAll }) {
  const { s, l, at, expanded } = location;
  const input = useRef(null);
  const line = song.sections[s]?.lines[l];
  const original = useRef(line);
  const cancel = () => {
    if (line && original.current !== line) update((now) => withLine(now, s, l, () => original.current), `line ${s} ${l}`);
    done();
  };
  useLayoutEffect(() => {
    const field = input.current;
    if (!field) { done(); return; }
    let start = at, end = at;
    while (start && /\S/.test(field.value[start - 1])) start--;
    while (end < field.value.length && /\S/.test(field.value[end])) end++;
    // The release is a user gesture on iPad. It can open the system keyboard
    // even when the timer that recognised the hold could only focus the field.
    const focus = () => {
      field.focus({ preventScroll: true });
      field.setSelectionRange(start, end);
    };
    focus();
    if (!location.holding) return;
    addEventListener("pointerup", focus, { once: true, capture: true });
    return () => removeEventListener("pointerup", focus, true);
  }, []);
  if (!line) return null;
  return html`<aside class="se-tray sa-lyric" aria-label="Corregir letra">
    <div class="sa-detail-bar"><strong>Editar línea</strong><button class="btn small" type="button" onClick=${done}>Listo</button></div>
    <textarea rows="3" maxlength="200" ref=${input} value=${line.text} aria-label="Letra de la línea" enterkeyhint="done"
      onInput=${(event) => {
        const text = event.target.value.replace(/[\r\n]+/g, " ");
        update((now) => withLine(now, s, l, (one) => reflow([one], text)[0]), `line ${s} ${l}`);
      }} onKeyDown=${(event) => {
        if (event.isComposing) return;
        if (event.key === "Escape") cancel();
        if (event.key === "Enter") { event.preventDefault(); done(); }
      }}></textarea>
    <p class="sg-note">Los acordes se mueven con el texto.</p>
    <div class="sg-row">
      <button type="button" class="btn small" onClick=${() => {
        const at = input.current.selectionStart;
        const index = line.chords.findIndex((one) => one.at === at);
        const openedLine = opened(song).sections[s].lines.findIndex((one, i, lines) => !one.again && bisHere(lines, i).l === l);
        select({ s, l: openedLine < 0 ? expanded : openedLine, ...(index >= 0 ? { index } : { at }) });
      }}><${Icon} name="plus" />Acorde aquí</button>
      <button type="button" class="btn small" onClick=${editAll}>Editar sección</button>
      <button type="button" class="btn small quiet" onClick=${cancel}>Cancelar</button>
    </div>
  </aside>`;
}

// Older engines need an explicit height on edits and after rotation.
const fitsContent = globalThis.CSS?.supports?.("field-sizing", "content");
function fitWords(area) {
  area.style.height = "0";
  const height = area.scrollHeight;
  area.style.height = height ? `${height + 2}px` : "";
}

function Words({ value, onInput, onBlur, label }) {
  const area = useRef(null);
  useLayoutEffect(() => { if (!fitsContent) fitWords(area.current); }, [value]);
  useEffect(() => {
    if (fitsContent || !globalThis.ResizeObserver) return;
    const node = area.current;
    let width, frame;
    const observer = new ResizeObserver(([entry]) => {
      if (width === entry.contentRect.width) return;
      width = entry.contentRect.width;
      cancelAnimationFrame(frame);
      frame = requestAnimationFrame(() => fitWords(node));
    });
    observer.observe(node);
    return () => { observer.disconnect(); cancelAnimationFrame(frame); };
  }, []);
  return html`<textarea ref=${area} rows="2" value=${value} aria-label=${label} spellcheck="false" onInput=${(event) => onInput(event.target.value)} onBlur=${onBlur}></textarea>`;
}

function WordsView({ song, notation, update }) {
  const setSection = (s, change, stroke) => update((now) => ({ ...now, sections: now.sections.map((section, i) => (i === s ? change(section) : section)) }), stroke);
  const move = (s, by) => update((now) => {
    const sections = [...now.sections];
    sections.splice(s + by, 0, ...sections.splice(s, 1));
    return { ...now, sections };
  });
  /** Put `sections` where `count` of them were. */
  const swap = (s, count, make) => update((now) => {
    const sections = [...now.sections];
    sections.splice(s, count, ...make(sections));
    return { ...now, sections };
  });
  const split = (s) => splitSection(song.sections[s]).length > 1 && swap(s, 1, (all) => splitSection(all[s]));
  const add = (kind) => update((now) => ({ ...now, sections: [...now.sections, { kind, lines: [{ text: "", chords: [] }] }] }));
  const field = (name, label, placeholder = "") => html`<label>${label}<input value=${song[name] || ""} placeholder=${placeholder} maxlength="120" onInput=${(event) => update((now) => ({ ...now, [name]: event.target.value }), name)} /></label>`;
  return html`<div class="se-words">
    <div class="card se-fields">
      ${field("title", "Título")}${field("author", "Autor u origen", "Tradicional")}${field("trans", "Trans del piano", "Trans +2")}
    </div>
    ${song.sections.map((section, s) => html`<div class="card se-block" data-part=${s} key=${s}>
      <${Pills} label="Tipo de sección" value=${section.kind} onChange=${(kind) => setSection(s, (now) => ({ ...now, kind }))} options=${KINDS.map(({ value, label }) => ({ value, label }))} />
      <${NameField} section=${section} usual=${`Nombre (${labelOf(section.kind)})`} onChange=${(name) => setSection(s, (now) => ({ ...now, name }), `name ${s}`)} />
      <${Words} label=${labelOf(section.kind)} value=${textOf(section)} onInput=${(text) => setSection(s, (now) => ({ ...now, lines: reflow(now.lines.length ? now.lines : [{ text: "", chords: [] }], text) }), `words ${s}`)} onBlur=${() => split(s)} />
      ${section.lines.map((line, l) => !line.text && line.chords.length > 0 && html`<p class="sg-note" key=${l}>La línea ${l + 1} solo tiene acordes: ${line.chords.map((chord) => chordLabel(chord, { notation, mine: true })).join(" · ")}</p>`)}
      ${section.kind === "chorus" && !textOf(section) && html`<p class="sg-note">Vacío, se imprime «Leloa» para volver a cantarlo.</p>`}
      <div class="se-block-foot">
        <button type="button" class="round" aria-label="Subir sección" disabled=${s === 0} onClick=${() => move(s, -1)}><${Icon} name="up" /></button>
        <button type="button" class="round" aria-label="Bajar sección" disabled=${s === song.sections.length - 1} onClick=${() => move(s, 1)}><${Icon} name="down" /></button>
        <button type="button" class="round" aria-label="Duplicar sección" title="Duplicar" onClick=${() => swap(s, 1, (all) => [all[s], all[s]])}><${Icon} name="copy" /></button>
        ${s > 0 && section.lines.length > 0 && html`<button type="button" class="btn small quiet" onClick=${() => swap(s - 1, 2, (all) => [{ ...all[s - 1], lines: [...all[s - 1].lines, ...all[s].lines] }])}>Unir a la de arriba</button>`}
        <span class="grow"></span>
        <button type="button" class="round" aria-label="Eliminar sección" title="Eliminar" onClick=${() => update((now) => ({ ...now, sections: now.sections.filter((_, i) => i !== s) }))}><${Icon} name="trash" /></button>
      </div>
    </div>`)}
    ${song.sections.length > 0 && html`<p class="sg-note">Una línea vacía separa dos estrofas.</p>`}
    <div class="sg-row sg-center">
      <button type="button" class="btn" onClick=${() => add("verse")}><${Icon} name="plus" />Ahapaldia</button>
      <button type="button" class="btn" onClick=${() => add("chorus")}><${Icon} name="plus" />Leloa</button>
      <button type="button" class="btn" onClick=${() => add("bridge")}><${Icon} name="plus" />Zubia</button>
    </div>
  </div>`;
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

const SAVED = { saved: "Guardado", saving: "Guardando…", error: "Sin conexión, se guardará al volver" };

export function SongEditor({ kept, ai, playing, references, notation, onNotation, onRead, onRemove, home }) {
  const { song, local, status, why, update, undo, redo, canUndo, canRedo } = useSong(kept);
  const [details, setDetails] = useState(false);
  const [lyrics, setLyrics] = useState(null);
  const [adding, setAdding] = useState(false);
  const [selection, setSelection] = useState(null); // { s, l, index } a chord, or { s, l, at } a letter
  const [photo, setPhoto] = useState(() => kept.photos.length > 0 && matchMedia("(min-width: 1080px)").matches);
  const [asking, setAsking] = useState(null); // "remove" | "read": what needs a second tap
  const select = useCallback((next) => {
    setDetails(false);
    setAdding(false);
    setLyrics(null);
    setSelection(next);
  }, []);
  const editLine = (where) => { select(null); setLyrics(where); };
  const settings = () => { select(null); setDetails(!details); setAsking(null); };
  const [apart, setApart] = useState(null); // the section changed by itself, its like left alone
  /** A change in the chords of section `s`, done too in the ones that have the same. */
  // Its chords are edited with each «(bis)» written out, and kept without: `selection` counts those lines too.
  // Show the same inferred chords and chorus repeats as the live stand. A
  // reference edits its source. Untouched suggestions never enter a save.
  const { full, originals, sourcesAt } = useMemo(() => {
    const base = opened(song), visible = unfolded(song);
    const originals = new Map();
    const sourcesAt = song.sections.map((_, s) => song.sections.indexOf(wholeSection(song, s)));
    const sections = base.sections.map((section, s) => {
      const shown = visible.sections[s];
      if (sourcesAt[s] !== s || hasChords(section) || !hasChords(shown)) return section;
      const filled = { ...section, lines: section.lines.map((line, l) => ({ ...line, chords: shown.lines[l].chords })) };
      originals.set(filled, section);
      return filled;
    });
    return { full: { ...base, sections }, originals, sourcesAt };
  }, [song]);
  const updateFull = (next, stroke) => {
    if (next.sections.length !== song.sections.length) setApart(null); // it was told by its place
    update(closed({ ...next, sections: next.sections.map((part) => originals.get(part) || part) }), stroke);
  };
  const change = (next, s = selection.s, stroke = null) => updateFull(apart === s ? next : carryOver(full, echo(full, next, s), s), stroke);
  const twins = selection?.index === undefined || !selection || apart === selection.s ? []
    : [[selection.l, selection.index], ...echoesOf(full, selection.s, selection.l, selection.index).map((one) => [one.l, one.index])].flatMap(([l, index], i) => [...(i ? [{ s: selection.s, l, index }] : []), ...twinsOf(full, selection.s, l, index)]);
  const stretch = (s, l, count) => { setSelection(null); update(stretchBis(song, s, l, count)); };
  /** A change in the song as it is kept: what was chosen or left apart was told by its place. */
  const keep = (make, stroke) => { setSelection(null); setApart(null); update(make, stroke); };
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
  useEffect(() => {
    const onKey = (event) => {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "z" || event.target.closest?.("input, .sf-paste")) return;
      if (event.target.closest?.(".sa-controls, .sa-floating, .se-head") || document.querySelector('[role="dialog"]')) return;
      event.preventDefault();
      back(event.shiftKey ? redo : undo);
    };
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  });
  const doubtful = countDoubts(song);
  const settle = () => update((now) => ({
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
  const sources = html`
      ${sung && html`<button type="button" class="btn small se-look" aria-label="Buscar acordes" onClick=${() => show("search")}><${Icon} name="search" /><span>Buscar<i> acordes</i></span></button>`}
      ${kept.photos.length > 0 && html`<button type="button" class="btn small se-see" aria-label=${photo ? "Ocultar la foto" : "Ver la foto"} aria-pressed=${String(photo)} onClick=${() => setPhoto(!photo)}><${Icon} name="gallery" /><span>${photo ? "Ocultar foto" : "Ver foto"}</span></button>`}`;
  const panel = details && html`<aside class="sa-details sa-page" aria-label="Herramientas de la canción">
    <div class="sa-detail-bar"><strong>Editar canción</strong>
      <button type="button" class="btn small" aria-label="Cerrar herramientas" onClick=${settings}>Listo</button>
    </div>
    <div class="se-tools">
      <${Tone} song=${song} notation=${notation} onShift=${(steps) => update((now) => shiftSong(now, steps))} onKey=${(key) => update((now) => ({ ...now, key }))} />
      ${song.trans && html`<span class="se-trans" title="Transporte del piano">${song.trans}</span>`}
      <${Rhythm} key=${kept.id} id=${kept.id} />
      <button type="button" class="btn small se-sound" aria-pressed=${String(sound)} title="Oír cada acorde al tocarlo" onClick=${switchSound}><${Icon} name=${sound ? "volume" : "mute"} />Sonido</button>
      <${Pills} label="Nombre de los acordes" value=${notation} onChange=${onNotation} options=${NAMES} />
    </div>
    ${(sung || kept.photos.length > 0) && html`<div class="se-bar">${sources}</div>`}
    ${sung && html`<${SongAudio} id=${kept.id} audio=${kept.audio || null} title=${song.title} />`}
    ${song.capo > 0 && song.sections.some(hasChords) && html`<div class="card se-doubts" role="note">
      <${Icon} name="note" />
      <div class="grow">
        <b>Los acordes no están en su tono real</b>
        <p>La hoja dice «cejilla ${song.capo}»: la canción suena ${song.capo === 1 ? "un semitono" : `${song.capo} semitonos`} más arriba de lo escrito.</p>
      </div>
      <span class="sg-row">
        <button type="button" class="btn small primary" onClick=${() => { setSelection(null); update((now) => ({ ...shiftSong(now, now.capo), capo: 0 })); }}>Pasar a su tono real</button>
        <button type="button" class="btn small" onClick=${() => update((now) => ({ ...now, capo: 0 }))}>Dejarlos así</button>
      </span>
    </div>`}
    ${(song.doubts.length > 0 || doubtful > 0) && html`<div class="card se-doubts" role="note">
      <${Icon} name="eye" />
      <div class="grow">
        <b>Compruébalo con la hoja</b>
        ${doubtful > 0 && html`<p>${doubtful === 1 ? "Hay un acorde dudoso, en ámbar." : `Hay ${doubtful} acordes dudosos, en ámbar.`}</p>`}
        ${song.doubts.map((doubt) => html`<p key=${doubt}>${doubt}</p>`)}
      </div>
      <span class="sg-row">
        ${doubtful > 0 && html`<button type="button" class="btn small primary" onClick=${review}>${doubtful === 1 ? "Revisar" : "Revisar una a una"}</button>`}
        <button type="button" class="btn small" onClick=${settle}>Está todo bien</button>
      </span>
    </div>`}
    ${tips[0].length > 0 && html`<div class="card se-doubts" role="note">
      <${Icon} name="sparkles" />
      <div class="grow">
        <b>${tips[0].length === 1 ? "1 propuesta para tus acordes" : `${tips[0].length} propuestas para tus acordes`}</b>
        <p>${told.source ? `Comparados con ${[told.source, told.artist].filter(Boolean).join(", ")}: coinciden en un ${Math.round(told.same * 100)} %.` : "Hay partes sin acordes que se cantan como otras que sí los tienen."} Nada cambia sin tu sí.</p>
      </div>
      <span class="sg-row"><button type="button" class="btn small primary" onClick=${() => show("tips")}>${tips[0].length === 1 ? "Verla" : "Ver una a una"}</button></span>
    </div>`}
    ${sung && !song.sections.some(hasChords) && html`<div class="card se-doubts" role="note">
      <${Icon} name="note" />
      <div class="grow"><b>${playing ? "Buscando acordes…" : references ? (references === 1 ? "1 fuente para revisar" : `${references} fuentes para revisar`) : "Sin acordes"}</b>
        <p>${references ? "Comprueba la versión antes de usarla." : "Solo se añaden acordes si hay una hoja que coincide con tu letra."}</p></div>
      <span class="sg-row"><button type="button" class="btn small primary" onClick=${() => show("search")}>${references ? "Ver fuentes" : "Buscar fuentes"}</button></span>
    </div>`}
    <div class="se-body">
      ${photo && html`<${Photo} photos=${kept.photos} line=${selection && full.sections[selection.s]?.lines[selection.l]} onClose=${() => setPhoto(false)} />`}
      <div class="se-main">
        ${song.source && song.sections.some(hasChords) && html`<${Credit} source=${song.source} />`}
        <${WordsView} song=${song} notation=${notation} update=${update} />
        <div class="sg-row sg-center se-end">
          ${!tips[0].length && tips[1].length > 0 && html`<button type="button" class="btn small quiet" onClick=${() => show("tips")}><${Icon} name="sparkles" />Comparar con ${told.source}</button>`}
          ${ai && kept.photos.length > 0 && html`<button type="button" class="btn small quiet" onClick=${confirmed("read", onRead)}><${Icon} name="refresh" />${asking === "read" ? "Se perderán los cambios. ¿Leer otra vez?" : "Leer la foto otra vez"}</button>`}
          <button type="button" class="btn small quiet" onClick=${confirmed("remove", onRemove)}><${Icon} name="trash" />${asking === "remove" ? "¿Eliminar del todo?" : "Eliminar canción"}</button>
        </div>
      </div>
    </div>
  </aside>`;
  const overlays = html`
    ${sheet === "search" && html`<${ChordSearch} id=${kept.id} song=${song} notation=${notation} ai=${ai} onTake=${(found) => update((now) => ({ ...now, ...found, capo: 0 }))} onClose=${() => setSheet(null)} />`}
    ${sheet === "tips" && told && html`<${Tips} id=${kept.id} song=${song} told=${told} notation=${notation} update=${update} onRefused=${setTold} onClose=${() => setSheet(null)} />`}`;
  const tray = lyrics ? html`<${LyricTray} key=${`${lyrics.s}.${lyrics.l}.${lyrics.at}`} song=${song} location=${lyrics} update=${update}
    done=${() => select(null)} select=${select} editAll=${settings} />` : selection && html`<${Tray} song=${full} photos=${kept.photos} notation=${notation} selection=${selection} change=${change} update=${updateFull} alone=${apart === selection.s} setAlone=${(alone) => setApart(alone ? selection.s : null)} onSelect=${select} onUndo=${canUndo ? () => back(undo) : null} hear=${hear} />`;
  const tools = html`<div class="sa-song-tools">
    <button class="btn small" type="button" aria-label="Editar canción" aria-expanded=${String(details)} onClick=${settings}>
      <${Icon} name="pen" />Editar${(doubtful || song.doubts.length || tips[0].length) > 0 && html`<i class="sa-attention"></i>`}
    </button>
    <button class="btn small" type="button" aria-pressed=${String(adding)} aria-label="Añadir acorde" onClick=${() => { select(null); setAdding(!adding); }}><${Icon} name="plus" />Acorde</button>
    ${historyButtons}
  </div>`;
  const paper = (seek) => full.sections.length
    ? html`<${ChordSheet} song=${full} notation=${notation} selection=${selection} twins=${twins} onSelect=${select} change=${change}
        update=${updateFull} keep=${keep} stretch=${stretch} hear=${hear} sources=${sourcesAt} details=${details}
        lyrics=${lyrics} editLine=${editLine} adding=${adding} seek=${seek} />`
    : html`<button class="btn" type="button" onClick=${settings}>Escribir letra</button>`;
  const workspace = { paper, tools, panel, tray, local, adding, details, songStatus, status, editing: !!(selection || lyrics),
    close: () => select(null) };
  return html`<${Rehearsal} id=${kept.id} song=${song} notation=${notation} home=${home} workspace=${workspace} />${overlays}`;
}
