// The editor of a song. «Acordes»: the song as it is printed, where a chord is dragged to its letter, a tap on a
// chord changes it and a tap on a letter puts one there, from a tray with the song's own chords at hand.
// «Letra»: the words of each section as plain text, whose chords stay over their letters while it is edited
// (songbook/model.js, reflow). Each line is shown as it is on the sheet, cut out of its photo, beside what was
// read, and the chords the reader was not sure of are settled one after another. It saves by itself.

import { createContext, html, useCallback, useContext, useEffect, useLayoutEffect, useRef, useState } from "../../vendor/preact-htm.js";
import {
  KINDS, QUALITIES, ROOTS, chordsOf, copyChords, countDoubts, doubtsOf, dropChord, editChord, hasChords, labelOf, moveChord,
  putChord, readChord, reflow, shiftSong, showChord, splitChord, splitSection, textOf,
} from "../../songbook/model.js";
import { Line } from "../../songbook/sheet.js";
import { Icon } from "../icons.js";
import { Pills } from "../pills.js";
import { saverOf } from "../songs-saver.js";
import { toast } from "../store.js";

const TOGETHER_MS = 1200; // letters typed in a row are undone at once
const STEPS = 200; // how far back one can undo
const editable = ({ title, author, capo, sections, doubts }) => ({ title, author, capo, sections, doubts });

/** The song being edited, with undo and a save that follows every change (songs-saver.js). */
function useSong(kept) {
  const saver = saverOf(kept);
  const [song, setSong] = useState(() => saver.song || editable(kept));
  const [status, setStatus] = useState(saver.status);
  const live = useRef({ song, rev: kept.rev, past: [], future: [], stroke: null }).current;
  /** The song came changed from elsewhere: there is nothing here to go back to. */
  const start = (from) => {
    live.past = [];
    live.future = [];
    live.song = editable(from);
    live.rev = from.rev;
    setSong(live.song);
  };
  const put = (next) => {
    live.song = next;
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
        start(fresh);
        toast("La canción cambió en otro dispositivo. Aquí tienes la última versión.");
      }
      live.rev = Math.max(live.rev, saver.rev);
      setStatus(saver.status);
    };
    return () => {
      saver.listen = null;
      saver.flush();
    };
  }, []);
  // The photo was read again, or another device changed it while nothing was being edited here.
  useEffect(() => {
    if (kept.rev > live.rev && !saver.song) start(kept);
  }, [kept.rev]);
  return { song, status, update, undo: () => step("past", "future"), redo: () => step("future", "past"), canUndo: live.past.length > 0, canRedo: live.future.length > 0 };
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
function carry(event, { sheet, song, label, onDrop, onTap }) {
  const chip = event.target.closest(".se-chip");
  const from = { ...lineOf(chip.closest(".sb-line")), index: Number(chip.dataset.index) };
  const box = chip.getBoundingClientRect();
  const x0 = event.clientX;
  const y0 = event.clientY;
  const chipX = box.left + scrollX;
  const chipY = box.top + box.height / 2 + scrollY;
  const scroll0 = scrollY;
  let lines = null;
  let bubble = null;
  let mark = null;
  let target = null;
  let edge = 0;
  let frame = 0;
  let now = event;
  chip.setPointerCapture(event.pointerId);

  const begin = () => {
    lines = [...sheet.querySelectorAll(".sb-line")].map((element) => {
      const { s, l } = lineOf(element);
      return { s, l, spots: onLetters(spotsOf(element), song.sections[s].lines[l].text) };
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
        scrollBy(0, edge);
        place();
      }
      frame = requestAnimationFrame(roll);
    };
    roll();
  };
  const place = () => {
    const x = chipX + now.clientX - x0;
    const y = chipY + now.clientY - y0 + scrollY - scroll0;
    let best = Infinity;
    for (const { s, l, spots } of lines) {
      for (const spot of spots) {
        const lane = (spot.bottom - spot.top) * 0.55; // a chord sits this far above its letter's top
        const far = Math.abs(y - (spot.top - lane)) * 2.4 + Math.abs(x - spot.x);
        if (far < best) {
          best = far;
          target = { s, l, spot };
        }
      }
    }
    const { spot } = target;
    mark.style.cssText = `transform:translate(${spot.x - 1}px,${spot.top}px);height:${spot.bottom - spot.top}px`;
    const text = song.sections[target.s].lines[target.l].text;
    const [before, letter, after] = around(text, spot.at);
    bubble.lastChild.replaceChildren(before, Object.assign(document.createElement("mark"), { textContent: letter }), after);
    const half = bubble.offsetWidth / 2;
    const left = Math.min(innerWidth - half - 8, Math.max(half + 8, now.clientX));
    bubble.style.transform = `translate(${left - half}px,${Math.max(8, now.clientY - bubble.offsetHeight - (now.pointerType === "mouse" ? 22 : 46))}px)`;
  };
  const move = (next) => {
    now = next;
    if (!lines) {
      if (Math.hypot(next.clientX - x0, next.clientY - y0) < 5) return;
      begin();
    }
    edge = next.clientY < 80 ? -8 : next.clientY > innerHeight - 90 ? 8 : 0;
    place();
  };
  const end = (last) => {
    chip.removeEventListener("pointermove", move);
    chip.removeEventListener("pointerup", end);
    chip.removeEventListener("pointercancel", end);
    if (!lines) return last.type === "pointerup" && onTap(from);
    cancelAnimationFrame(frame);
    bubble.remove();
    mark.remove();
    chip.classList.remove("carried");
    document.documentElement.classList.remove("se-carrying");
    if (last.type === "pointerup" && target) onDrop(from, { s: target.s, l: target.l, at: target.spot.at });
  };
  chip.addEventListener("pointermove", move);
  chip.addEventListener("pointerup", end);
  chip.addEventListener("pointercancel", end);
}

// ---- «Acordes» --------------------------------------------------------------------------------------

const Here = createContext(null); // { s, l, selected }: the line being drawn and the chord chosen in it

function Chip({ chord, index, label, push }) {
  const { selected } = useContext(Here);
  return html`<button type="button" class=${`sb-chord se-chip${chord.doubt ? " doubt" : ""}${selected === index ? " on" : ""}`} data-index=${index}
    style=${push ? `left:${(push / 0.82).toFixed(3)}em` : null} aria-pressed=${String(selected === index)}
    aria-label=${chord.doubt ? `${label}, dudoso` : label}>${label}</button>`;
}

function ChordSheet({ song, notation, selection, onSelect, update }) {
  const sheet = useRef(null);
  const onPointerDown = (event) => {
    if (event.button > 0 || !event.target.closest(".se-chip")) return;
    const chip = event.target.closest(".se-chip");
    const { s, l } = lineOf(chip.closest(".sb-line"));
    const chord = song.sections[s].lines[l].chords[Number(chip.dataset.index)];
    carry(event, {
      sheet: sheet.current,
      song,
      label: showChord(chord.name, notation),
      onTap: onSelect,
      onDrop: (from, to) => {
        const [next, index] = moveChord(song, from, to);
        update(next);
        onSelect({ s: to.s, l: to.l, index });
      },
    });
  };
  const onClick = (event) => {
    if (event.target.closest(".se-chip")) {
      // A key press on a chord arrives as a click with no pointer before it.
      if (event.detail === 0) onSelect({ ...lineOf(event.target.closest(".sb-line")), index: Number(event.target.closest(".se-chip").dataset.index) });
      return;
    }
    const element = event.target.closest(".sb-line");
    if (!element) return;
    const x = event.clientX + scrollX;
    const y = event.clientY + scrollY;
    const { s, l } = lineOf(element);
    const line = song.sections[s].lines[l];
    const spots = onLetters(spotsOf(element), line.text);
    const far = (spot) => Math.max(0, spot.x - x, x - spot.right) + Math.max(0, spot.top - 26 - y, y - spot.bottom) * 3;
    // As far from two, the later one: past the last word is not its last letter.
    const { at } = spots.reduce((best, spot) => (far(spot) <= best.far ? { at: spot.at, far: far(spot) } : best), { at: 0, far: Infinity });
    const index = line.text && at < line.text.length ? line.chords.findIndex((chord) => chord.at === at) : -1;
    onSelect(index >= 0 ? { s, l, index } : { s, l, at });
  };
  const verses = song.sections.filter((section) => section.kind === "verse");
  const bare = (section) => section.lines.some((line) => line.text) && !hasChords(section);
  return html`<div class="sb-sheet se-sheet" ref=${sheet} onPointerDown=${onPointerDown} onClick=${onClick}>
    ${song.sections.map((section, s) => {
      const model = bare(section) ? song.sections.find((other, i) => i !== s && other.kind === section.kind && hasChords(other)) : null;
      // From the first verse with chords, to all those without them at once.
      const others = section.kind === "verse" && section === verses.find(hasChords) ? verses.filter(bare) : [];
      const name = section.kind === "verse" ? (verses.length > 1 ? `Estrofa ${verses.indexOf(section) + 1}` : "Estrofa") : labelOf(section.kind);
      return html`<section key=${s} class=${`sb-section ${section.kind}`}>
        <div class="se-section-head"><h3>${name}</h3>
          ${model && html`<button type="button" class="se-link" onClick=${(event) => { event.stopPropagation(); update(copyInto(song, s, model)); }}>
            <${Icon} name="copy" />Copiar acordes de ${section.kind === "verse" ? `la estrofa ${verses.indexOf(model) + 1}` : "arriba"}</button>`}
          ${others.length > 1 && html`<button type="button" class="se-link" onClick=${(event) => { event.stopPropagation(); update({ ...song, sections: song.sections.map((other) => (others.includes(other) ? copyChords(section, other) : other)) }); }}>
            <${Icon} name="copy" />Copiar a las ${others.length} estrofas sin acordes</button>`}
        </div>
        ${section.lines.length
          ? section.lines.map((line, l) => {
              const mine = selection && selection.s === s && selection.l === l;
              return html`<${Here.Provider} key=${l} value=${{ s, l, selected: mine ? selection.index : null }}>
                <${Line} line=${line} notation=${notation} Chord=${Chip} data-s=${s} data-l=${l} />
              <//>`;
            })
          : html`<p class="se-again">Se vuelve a cantar</p>`}
      </section>`;
    })}
    ${selection && selection.index === undefined && html`<${Caret} sheet=${sheet} selection=${selection} />`}
  </div>`;
}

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
function Tray({ song, photos, notation, selection, update, onSelect, onUndo }) {
  const [typed, setTyped] = useState(null);
  const tray = useRef(null);
  const field = useRef(null);
  const line = song.sections[selection.s]?.lines[selection.l];
  const chord = selection.index === undefined ? null : line?.chords[selection.index];
  const at = chord ? chord.at : selection.at;
  const parts = chord ? splitChord(chord.name) : null;
  const root = parts?.root[0];
  const sign = parts?.root[1] || "";
  const key = `${selection.s}.${selection.l}.${selection.index ?? `at${selection.at}`}`;
  useEffect(() => setTyped(null), [key]);
  useLayoutEffect(() => field.current?.select(), [typed === null]);
  // The line being edited stays above the tray.
  useEffect(() => {
    const element = document.querySelector(`.se-sheet [data-s="${selection.s}"][data-l="${selection.l}"]`);
    if (!element || !tray.current) return;
    const over = element.getBoundingClientRect().bottom - (innerHeight - tray.current.offsetHeight - 24);
    if (over > 0) scrollBy({ top: over, behavior: "smooth" });
  }, [key]);
  const { s, l, index } = selection;
  /** Settle a doubtful chord and go on to the next one. */
  const settle = (changes) => {
    const next = editChord(song, s, l, index, changes);
    update(next);
    const left = doubtsOf(next);
    onSelect(left.find((one) => one.s > s || (one.s === s && (one.l > l || (one.l === l && one.index > index)))) || left[0] || null);
  };
  const set = (name) => {
    if (chord?.doubt) return settle({ name });
    if (chord) return update(editChord(song, s, l, index, { name }));
    const [next, there] = putChord(song, s, l, at, name);
    update(next);
    onSelect({ s, l, index: there });
  };
  const step = (by) => {
    if (!line) return;
    const next = Math.min(line.text.length, Math.max(0, at + by));
    if (next === at) return;
    if (!chord) return onSelect({ s, l, at: next });
    // Over a letter that already has one, it goes past it.
    let to = next;
    while (to > 0 && to < line.text.length && line.chords.some((other, i) => i !== index && other.at === to)) to += by;
    if (line.chords.some((other, i) => i !== index && other.at === to && to < line.text.length)) return;
    const [moved, there] = moveChord(song, { s, l, index }, { s, l, at: to });
    update(moved, `move ${s}.${l}`);
    onSelect({ s, l, index: there });
  };
  const drop = () => {
    update(dropChord(song, s, l, index));
    onSelect(null);
  };
  useEffect(() => {
    const onKey = (event) => {
      if (event.target.closest?.("input, textarea") || event.metaKey || event.ctrlKey) return;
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
  const [before, letter, after] = around(line.text, at);
  const write = () => {
    const name = readChord(typed) || (typed || "").trim().slice(0, 16);
    if (name) set(name);
    setTyped(null);
  };
  return html`<div class="se-tray" ref=${tray} role="toolbar" aria-label="Acorde">
    <div class="se-tray-head">
      <span class="se-where"><b>${chord ? showChord(chord.name, notation) : "Acorde nuevo"}</b>${line.text && html`<small>${before}<mark>${letter}</mark>${after}</small>`}</span>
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
      <button type="button" class="se-none" onClick=${() => { const next = dropChord(song, s, l, index); update(next); onSelect(doubtsOf(next)[0] || null); }}>Ninguno</button>
    </div>`}
    ${known.length > 0 && html`<div class="se-keys known" role="group" aria-label="Acordes de la canción">
      ${known.map((name) => html`<button type="button" key=${name} aria-pressed=${String(chord?.name === name)} onClick=${() => set(name)}>${showChord(name, notation)}</button>`)}
    </div>`}
    <div class="se-keys roots" role="group" aria-label="Nota">
      ${ROOTS.map((note) => html`<button type="button" key=${note} aria-pressed=${String(root === note)} onClick=${() => set(note + (parts?.quality || ""))}>${showChord(note, notation)}</button>`)}
    </div>
    <div class="se-keys" role="group" aria-label="Tipo">
      ${["#", "b"].map((mark) => html`<button type="button" key=${mark} class="sign" disabled=${!parts} aria-pressed=${String(!!parts && sign === mark)} onClick=${() => set(root + (sign === mark ? "" : mark) + parts.quality)}>${mark === "#" ? "♯" : "♭"}</button>`)}
      ${QUALITIES.map((quality) => html`<button type="button" key=${quality || "major"} disabled=${!parts} aria-pressed=${String(!!parts && parts.quality === quality)} onClick=${() => set(parts.root + quality)}>${quality || "Mayor"}</button>`)}
      ${typed === null
        ? html`<button type="button" onClick=${() => setTyped(chord ? showChord(chord.name, notation) : "")}><${Icon} name="keyboard" />Otro</button>`
        : html`<input ref=${field} value=${typed} maxlength="16" placeholder="Re7/Fa#" aria-label="Escribe el acorde" autocapitalize="off" autocorrect="off" spellcheck="false"
            onInput=${(event) => setTyped(event.target.value)} onBlur=${write} onKeyDown=${(event) => event.key === "Enter" && event.target.blur()} />`}
    </div>
  </div>`;
}

// ---- «Letra» ----------------------------------------------------------------------------------------

/** A text box as tall as its text. */
function Words({ value, onInput, onBlur, label }) {
  const area = useRef(null);
  useLayoutEffect(() => {
    area.current.style.height = "0";
    area.current.style.height = `${area.current.scrollHeight + 2}px`;
  }, [value]);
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
  const field = (name, label, placeholder = "") => html`<label>${label}<input value=${song[name]} placeholder=${placeholder} maxlength="120" onInput=${(event) => update((now) => ({ ...now, [name]: event.target.value }), name)} /></label>`;
  return html`<div class="se-words">
    <div class="card se-fields">
      ${field("title", "Título")}${field("author", "Autor u origen", "Tradicional")}
    </div>
    ${song.sections.map((section, s) => html`<div class="card se-block" key=${s}>
      <${Pills} label="Tipo de sección" value=${section.kind} onChange=${(kind) => setSection(s, (now) => ({ ...now, kind }))} options=${KINDS.map(({ value, label }) => ({ value, label }))} />
      <${Words} label=${labelOf(section.kind)} value=${textOf(section)} onInput=${(text) => setSection(s, (now) => ({ ...now, lines: reflow(now.lines.length ? now.lines : [{ text: "", chords: [] }], text) }), `words ${s}`)} onBlur=${() => split(s)} />
      ${section.lines.map((line, l) => !line.text && line.chords.length > 0 && html`<p class="sg-note" key=${l}>La línea ${l + 1} solo tiene acordes: ${line.chords.map((chord) => showChord(chord.name, notation)).join(" · ")}</p>`)}
      ${section.kind === "chorus" && !textOf(section) && html`<p class="sg-note">Vacío, se imprime «Estribillo» para volver a cantarlo.</p>`}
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
      <button type="button" class="btn" onClick=${() => add("verse")}><${Icon} name="plus" />Estrofa</button>
      <button type="button" class="btn" onClick=${() => add("chorus")}><${Icon} name="plus" />Estribillo</button>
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

const SAVED = { saved: "Guardado", saving: "Guardando…", error: "Sin conexión, se guardará al volver" };

export function SongEditor({ kept, ai, notation, onNotation, onRead, onRemove, home }) {
  const { song, status, update, undo, redo, canUndo, canRedo } = useSong(kept);
  const [mode, setMode] = useState("chords");
  const [selection, setSelection] = useState(null); // { s, l, index } a chord, or { s, l, at } a letter
  const [photo, setPhoto] = useState(() => kept.photos.length > 0 && matchMedia("(min-width: 1080px)").matches);
  const [asking, setAsking] = useState(null); // "remove" | "read": what needs a second tap
  const select = useCallback((next) => setSelection(next), []);
  const back = (change) => {
    setSelection(null);
    change();
  };
  useEffect(() => {
    const onKey = (event) => {
      if (!(event.metaKey || event.ctrlKey) || event.key.toLowerCase() !== "z" || event.target.closest?.("input")) return;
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
    sections: now.sections.map((section) => ({ ...section, lines: section.lines.map((line) => ({ ...line, chords: line.chords.map(({ at, name }) => ({ at, name })) })) })),
  }));
  const review = () => {
    setMode("chords");
    setSelection(doubtsOf(song)[0]);
  };
  const confirmed = (what, run) => () => (asking === what ? (setAsking(null), run()) : setAsking(what));
  return html`<div class=${`song-editor${photo ? " with-photo" : ""}${selection && mode === "chords" ? " choosing" : ""}`}>
    <header class="se-head">
      <a class="round" href=${home} aria-label="Volver a las canciones"><${Icon} name="back" /></a>
      <div class="grow"><h2>${song.title || "Sin título"}</h2><small class=${status} role="status">${SAVED[status]}</small></div>
      <button type="button" class="round" aria-label="Deshacer" title="Deshacer" disabled=${!canUndo} onClick=${() => back(undo)}><${Icon} name="undo" /></button>
      <button type="button" class="round" aria-label="Rehacer" title="Rehacer" disabled=${!canRedo} onClick=${() => back(redo)}><${Icon} name="redo" /></button>
    </header>
    <div class="se-bar">
      <${Pills} label="Qué se edita" value=${mode} onChange=${(next) => { setSelection(null); setMode(next); }} options=${[{ value: "chords", label: "Acordes", icon: "note" }, { value: "words", label: "Letra", icon: "pen" }]} />
      ${kept.photos.length > 0 && html`<button type="button" class="btn small" aria-pressed=${String(photo)} onClick=${() => setPhoto(!photo)}><${Icon} name="gallery" />${photo ? "Ocultar foto" : "Ver foto"}</button>`}
    </div>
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
    <div class="se-body">
      ${photo && html`<${Photo} photos=${kept.photos} line=${selection && song.sections[selection.s]?.lines[selection.l]} onClose=${() => setPhoto(false)} />`}
      <div class="se-main">
        ${mode === "words"
          ? html`<${WordsView} song=${song} notation=${notation} update=${update} />`
          : html`<div class="card se-paper">
              <div class="se-tools">
                <span class="se-tone"><button type="button" class="round" aria-label="Medio tono menos" onClick=${() => update(shiftSong(song, -1))}><${Icon} name="minus" /></button>
                  <span>Tono</span>
                  <button type="button" class="round" aria-label="Medio tono más" onClick=${() => update(shiftSong(song, 1))}><${Icon} name="plus" /></button></span>
                <${Pills} label="Nombre de los acordes" value=${notation} onChange=${onNotation} options=${[{ value: "latin", label: "Do Re Mi" }, { value: "english", label: "C D E" }]} />
              </div>
              <p class="sg-note">Arrastra un acorde para moverlo. Toca una letra para añadir uno.</p>
              ${song.sections.length
                ? html`<${ChordSheet} song=${song} notation=${notation} selection=${selection} onSelect=${select} update=${update} />`
                : html`<p class="empty">Escribe primero la letra.</p>`}
            </div>`}
        <div class="sg-row sg-center se-end">
          ${ai && kept.photos.length > 0 && html`<button type="button" class="btn small quiet" onClick=${confirmed("read", onRead)}><${Icon} name="refresh" />${asking === "read" ? "Se perderán los cambios. ¿Leer otra vez?" : "Leer la foto otra vez"}</button>`}
          <button type="button" class="btn small quiet" onClick=${confirmed("remove", onRemove)}><${Icon} name="trash" />${asking === "remove" ? "¿Eliminar del todo?" : "Eliminar canción"}</button>
        </div>
      </div>
    </div>
    ${selection && mode === "chords" && html`<${Tray} song=${song} photos=${kept.photos} notation=${notation} selection=${selection} update=${update} onSelect=${select} onUndo=${canUndo ? () => back(undo) : null} />`}
  </div>`;
}
