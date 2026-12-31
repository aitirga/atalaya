// The words of a song written where they are read: a line, or a whole part in «Editar», with their size and their rows,
// and the chords going along over their letters.

import { html, useEffect, useLayoutEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { chordLabel, cleanText, syllables } from "../../songbook/model.js";
import { Icon } from "../icons.js";
import { hearChords } from "../songs-piano.js";

// ---- keeping in sight what is edited --------------------------------------------------------------------

const GAP = 10; // px between what is edited and what covers the sheet
const LEAST = 130; // px of the sheet that stay in sight on a phone

/** Where the system keyboard starts, or the foot of the window. */
const footOf = () => (window.visualViewport ? visualViewport.offsetTop + visualViewport.height : innerHeight);

/**
 * Keep `box`, something of the sheet, over `foot`, where the tray or the keyboard starts. The paper goes up just as it
 * is, without scrolling or changing size, and `putBack` lowers it. It only scrolls for what was out of the paper.
 */
export function uncover(element, box, foot = footOf()) {
  const pane = element.closest(".sv-paper");
  if (!pane) return;
  const stand = pane.parentElement;
  const short = LEAST - foot + stand.getBoundingClientRect().top;
  if (short > 0) {
    const from = scrollY;
    scrollBy({ top: short, behavior: "instant" });
    pane.dataset.paged = Number(pane.dataset.paged || 0) + scrollY - from;
    box = { top: box.top + from - scrollY, bottom: box.bottom + from - scrollY };
  }
  const area = stand.getBoundingClientRect();
  const was = Number(pane.dataset.lift || 0);
  // Its place once the paper has stopped moving.
  const moving = pane.getBoundingClientRect().top - (area.top - was);
  let [top, bottom, lift] = [box.top - moving, box.bottom - moving, was];
  if (top < area.top) {
    const down = Math.min(lift, area.top + GAP - top);
    lift -= down;
    top += down;
    bottom += down;
  }
  // Going up with the paper would not show what its own foot cuts.
  const cut = bottom - (area.bottom - was - (pane.matches(".fit") ? parseFloat(getComputedStyle(pane).paddingBottom) : 0));
  if ((top + bottom) / 2 < area.top || cut > 0) {
    const from = pane.scrollTop;
    pane.scrollTop += cut > 0 ? Math.min(cut + GAP, top - area.top) : top - area.top - GAP;
    top += from - pane.scrollTop;
    bottom += from - pane.scrollTop;
  }
  lift += Math.max(0, Math.min(bottom + GAP - Math.min(area.bottom, foot), top - area.top - 4));
  pane.dataset.lift = lift;
  pane.style.setProperty("--lift", `${lift}px`);
}

/** The sheet back in its place. */
export function putBack() {
  const pane = document.querySelector(".sa-score .sv-paper");
  if (!pane) return;
  pane.style.removeProperty("--lift");
  delete pane.dataset.lift;
  if (pane.dataset.paged) scrollBy({ top: -pane.dataset.paged, behavior: "instant" });
  delete pane.dataset.paged;
}

/** What is before the eyes now: `node`, or what is being edited, or the first line in sight. */
export function sight(node = null) {
  const pane = document.querySelector(".sa-score .sv-paper");
  if (!pane) return null;
  const { top } = pane.parentElement.getBoundingClientRect();
  const seen = node || pane.querySelector(".se-write") || pane.querySelector(".se-chip.on")?.closest(".sb-line")
    || [...pane.querySelectorAll(".sb-line")].find((line) => line.getBoundingClientRect().top >= top);
  return seen && { pane, seen, top: seen.getBoundingClientRect().top };
}

/** It stays there, though chords and lines come or go over it in the parts that change with it. */
export function steady(before) {
  if (!before?.seen.isConnected || !before.pane.contains(before.seen)) return;
  const off = before.seen.getBoundingClientRect().top - before.top;
  if (Math.abs(off) > 0.5) before.pane.scrollTop += off;
}

// ---- the text as the browser has it ---------------------------------------------------------------------
// A paragraph for each line, with nothing but its letters.

const lettersOf = (node) => node.textContent.replaceAll("\u00a0", " ");
const written = (page) => [...page.childNodes].map(lettersOf).join("\n");

/** How many letters there are before a place told as the browser does. */
function lettersBefore(page, node, offset) {
  const lines = [...page.childNodes];
  const l = node === page ? Math.min(offset, lines.length - 1) : lines.findIndex((line) => line.contains(node));
  if (l < 0) return 0;
  const before = lines.slice(0, l).reduce((sum, line) => sum + lettersOf(line).length + 1, 0);
  if (node === page) return before + (offset > l ? lettersOf(lines[l]).length : 0);
  const range = document.createRange();
  range.selectNodeContents(lines[l]);
  range.setEnd(node, offset);
  return before + range.toString().length;
}

function pointAt(page, at) {
  for (const line of page.children) {
    if (at <= line.textContent.length) return line.firstChild?.nodeType === Node.TEXT_NODE ? [line.firstChild, at] : [line, 0];
    at -= line.textContent.length + 1;
  }
  const last = page.lastElementChild;
  return last.firstChild?.nodeType === Node.TEXT_NODE ? [last.firstChild, last.textContent.length] : [last, 0];
}

function choose(page, from, to = from) {
  getSelection().setBaseAndExtent(...pointAt(page, from), ...pointAt(page, to));
}

/** Where the caret is in the text, and the end of what is chosen: [from, to], or null out of it. */
function chosen(page) {
  const selection = getSelection();
  if (!selection.rangeCount || !page.contains(selection.anchorNode)) return null;
  const { startContainer, startOffset, endContainer, endOffset } = selection.getRangeAt(0);
  return [lettersBefore(page, startContainer, startOffset), lettersBefore(page, endContainer, endOffset)];
}

/** The letter `at` of a paragraph on the screen; past the last one, the edge after it. */
function letterBox(line, at) {
  const text = line.firstChild;
  if (text?.nodeType !== Node.TEXT_NODE || !text.length) {
    const box = line.getBoundingClientRect();
    const { paddingLeft, textIndent } = getComputedStyle(line);
    const left = box.left + parseFloat(paddingLeft) + parseFloat(textIndent);
    const middle = (box.top + box.bottom) / 2;
    return { left, right: left, top: middle, bottom: middle };
  }
  const range = document.createRange();
  const past = at >= text.length;
  range.setStart(text, past ? text.length - 1 : at);
  range.setEnd(text, past ? text.length : at + 1);
  const { left, right, top, bottom } = range.getBoundingClientRect();
  return { left: past ? right : left, right, top, bottom };
}

/** The letter a chord goes over for a caret there: where the syllable beside it starts, and never between two words. */
function letterUnder(text, at) {
  if (at >= text.length) return text.length;
  if (/\s/.test(text[at]) && /\S/.test(text[at + 1] || "")) return at + 1;
  const starts = new Set(syllables(text).map((one) => one.start));
  return [at, at - 1, at + 1].find((one) => starts.has(one)) ?? at;
}

/** Each chord played on the piano, for what is on the screen now: tell(name, others). `song` has the chords it goes with. */
export function usePlayed(tell, song = []) {
  const now = useRef({});
  now.current = { tell, song };
  useLayoutEffect(() => hearChords((...told) => now.current.tell(...told), () => now.current.song), []);
}

const alikeAtEnd = (one, other) => {
  let count = 0;
  while (count < Math.min(one.length, other.length) && one.at(-1 - count) === other.at(-1 - count)) count++;
  return count;
};

/**
 * `lines` are the ones being written, with the chords they show. `at` counts the letters from the first of them.
 * `top` is where the line touched was on the screen, to be written right there.
 * Enter makes another line of them. `onWrite(text)` tells what they say now, `onLeave(by, x)` that the caret goes out of them up (-1) or down (1).
 * With a `piano`, `onPlay(line, letter, name)` tells the chord played there, or null, and `said` answers in its bar.
 */
export function Writer({ lines, known = [], at, top = null, whole, notation, hint, piano, said, onWrite, onDone, onCancel, onChord, onPlay, onBis, onLeave, onStep, children }) {
  const box = useRef(null);
  const page = useRef(null);
  const bar = useRef(null);
  const composing = useRef(false);
  const live = useRef({});
  const [caret, setCaret] = useState([0, 0]); // the line where it is, and its letter
  const text = lines.map((line) => line.text).join("\n");
  const row = Math.min(caret[0], lines.length - 1);
  const under = letterUnder(lines[row]?.text || "", caret[1]);
  live.current = { onWrite, onDone, onStep, whole, text };

  const put = (words, from, to) => {
    const rows = words.split("\n");
    const { current } = page;
    if ([...current.childNodes].some((node) => node.nodeName !== "P")) current.replaceChildren();
    while (current.children.length > rows.length) current.lastChild.remove();
    rows.forEach((one, i) => {
      const line = current.children[i] || current.appendChild(Object.assign(document.createElement("p"), { className: "sb-line" }));
      if (lettersOf(line) !== one || line.childNodes.length !== 1 || (one ? line.firstChild.nodeType !== Node.TEXT_NODE : line.firstChild.nodeName !== "BR")) line.replaceChildren(one || document.createElement("br"));
    });
    if (from != null) choose(current, from, to);
  };
  /** What the browser would break, done here: `words` instead of the letters between two places. */
  const splice = (from, to, words) => {
    const now = written(page.current);
    const next = cleanText(now.slice(0, from) + words + now.slice(to));
    put(next, next.length - (now.length - to));
    live.current.onWrite(next);
    show();
  };
  const paste = (from, to, words) => splice(from, to, cleanText(words).replace(live.current.whole ? "" : /^\s*\n|\n\s*$/g, ""));

  /** Each chord over its letter, and one that would touch the one before it a little further on. */
  const arrange = () => {
    const rows = [...page.current.children];
    rows.forEach((line, l) => line.toggleAttribute("data-chords", !!lines[l]?.chords.length));
    page.current.toggleAttribute("data-empty", !text);
    const from = box.current.getBoundingClientRect();
    const { lineHeight, fontSize } = getComputedStyle(box.current);
    const over = Math.round(1.35 * parseFloat(fontSize)); // the room of the chords, as in songs.css
    let last = null;
    for (const chip of box.current.querySelectorAll(".se-over > *")) {
      const line = rows[chip.dataset.line];
      if (!line) continue;
      const letter = letterBox(line, Number(chip.dataset.at));
      const top = (letter.top + letter.bottom - parseFloat(lineHeight)) / 2 - over - from.top;
      if (chip.matches("i")) { // where the next chord goes
        chip.style.cssText = `left:${letter.left - from.left}px;top:${letter.bottom - from.top}px;width:${Math.max(8, letter.right - letter.left)}px`;
        continue;
      }
      const left = Math.max(letter.left - from.left, last?.top === top ? last.right + 6 : -Infinity);
      chip.style.cssText = `left:${left}px;top:${top}px`;
      last = { top, right: left + chip.offsetWidth };
    }
    const pane = box.current.closest(".sv-paper");
    if (whole || !pane) return;
    const area = pane.getBoundingClientRect();
    bar.current.style.setProperty("--room", `${area.width - 16}px`);
    // At the foot of a column its buttons go over it: below they would fall into the next one.
    bar.current.toggleAttribute("data-over", pane.matches(".fit") && from.bottom + bar.current.offsetHeight + 8 > area.bottom - 12);
    bar.current.style.left = `${Math.min(0, area.right - 8 - from.left - bar.current.offsetWidth)}px`;
  };

  const show = () => {
    const place = chosen(page.current);
    if (!place) return;
    if (!whole) {
      const [line, tools] = [box.current.getBoundingClientRect(), bar.current.getBoundingClientRect()];
      return uncover(box.current, { top: line.top, bottom: Math.max(line.bottom, tools.bottom) });
    }
    const [node] = pointAt(page.current, place[1]);
    const line = (node.nodeType === Node.TEXT_NODE ? node.parentElement : node).getBoundingClientRect();
    uncover(box.current, { top: line.top - line.height / 2, bottom: line.bottom });
  };

  useLayoutEffect(() => {
    put(text);
    arrange();
    page.current.focus({ preventScroll: true });
    choose(page.current, Math.min(at, text.length));
    const pane = box.current.closest(".sv-paper");
    if (pane && top !== null) {
      const line = page.current.children[text.slice(0, at).split("\n").length - 1];
      pane.scrollTop += line.getBoundingClientRect().top - parseFloat(getComputedStyle(line).top || 0) - top;
    }
    show();
    visualViewport?.addEventListener("resize", show);
    return () => {
      visualViewport?.removeEventListener("resize", show);
      putBack();
    };
  }, []);

  // The song says otherwise: a line cut because it was too long, something undone.
  useLayoutEffect(() => {
    if (composing.current) return;
    const { current } = page;
    const now = written(current);
    const odd = current.childNodes.length !== lines.length || [...current.childNodes].some((line) => line.nodeName !== "P" || [...line.childNodes].some((node) => node.nodeType !== Node.TEXT_NODE && node.nodeName !== "BR"));
    if (now !== text || odd) put(text, now === text ? chosen(current)?.[0] : text.length - alikeAtEnd(now, text));
    else for (const line of current.children) if (line.childNodes.length > 1) line.normalize();
    arrange();
  });

  useEffect(() => {
    let frame = 0;
    const watch = new ResizeObserver(() => { cancelAnimationFrame(frame); frame = requestAnimationFrame(arrange); });
    watch.observe(page.current);
    const look = () => {
      const place = page.current && chosen(page.current);
      if (!place) return;
      const before = written(page.current).slice(0, place[0]).split("\n");
      const next = [before.length - 1, before.at(-1).length];
      setCaret((last) => (last.join() === next.join() ? last : next));
    };
    look();
    document.addEventListener("selectionchange", look);
    // Preact has no name for this one.
    const before = (event) => {
      const { inputType: type } = event;
      const { onDone, onStep, whole } = live.current;
      if (type === "historyUndo" || type === "historyRedo") {
        event.preventDefault();
        return onStep(type === "historyRedo");
      }
      if (type.startsWith("format")) return event.preventDefault();
      const place = chosen(page.current);
      if (type === "insertParagraph" || type === "insertLineBreak") {
        event.preventDefault();
        if (!place) return;
        // Another line, there and then. Of a line on its own, Enter in an empty one ends the writing.
        const row = written(page.current).slice(0, place[0]).split("\n").length - 1;
        if (whole || lettersOf(page.current.children[row]).trim()) splice(...place, "\n");
        else onDone();
        return;
      }
      if (event.isComposing || !place) return;
      const now = written(page.current);
      let [from, to] = place;
      if (from === to && type.startsWith("delete")) {
        if (type.endsWith("Backward") && now[from - 1] === "\n") from--;
        else if (type.endsWith("Forward") && now[from] === "\n") to++;
      }
      const words = event.data ?? event.dataTransfer?.getData("text/plain") ?? "";
      if (!now.slice(from, to).includes("\n") && !words.includes("\n")) return; // inside a line the browser knows better
      event.preventDefault();
      paste(from, to, type.startsWith("delete") ? "" : words);
    };
    page.current.addEventListener("beforeinput", before);
    return () => {
      cancelAnimationFrame(frame);
      watch.disconnect();
      document.removeEventListener("selectionchange", look);
    };
  }, []);

  const onKeyDown = (event) => {
    if (event.isComposing) return;
    if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "z") return; // the editor's own undo
    event.stopPropagation(); // nothing here is a shortcut of the page
    if (event.key === "Escape") {
      event.preventDefault();
      return onCancel();
    }
    const by = { ArrowUp: -1, ArrowLeft: -1, ArrowDown: 1, ArrowRight: 1 }[event.key];
    const place = by && chosen(page.current);
    if (!place || place[0] !== place[1] || event.shiftKey || event.altKey || event.metaKey || event.ctrlKey) return;
    let x = by < 0 ? Infinity : -Infinity;
    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      const l = written(page.current).slice(0, place[0]).split("\n").length - 1;
      const [line, edge] = [page.current.children[l], by < 0 ? 0 : page.current.children.length - 1];
      if (l !== edge) return;
      const caret = letterBox(line, chosen(page.current)[0] - lettersBefore(page.current, line, 0));
      const last = letterBox(line, by < 0 ? 0 : lettersOf(line).length);
      if (Math.abs(caret.top - last.top) > 4) return; // it still has another row
      x = caret.left;
    } else if (place[0] !== (by < 0 ? 0 : text.length)) return;
    if (onLeave(by, x)) event.preventDefault();
  };
  usePlayed((name) => onPlay(row, under, name), known);
  /** An iPad leaves the caret at an end of the word touched: here it goes where the finger was. */
  const onTouch = (event) => {
    if (event.pointerType !== "touch" || event.detail > 1 || !getSelection().isCollapsed) return;
    const spot = document.caretRangeFromPoint?.(event.clientX, event.clientY);
    if (spot && page.current.contains(spot.startContainer)) choose(page.current, lettersBefore(page.current, spot.startContainer, spot.startOffset));
  };
  const born = useRef(performance.now()).current;
  // Its buttons do not take the caret, nor the press that comes with the tap that opened it, which would choose the line.
  const keep = (event) => (!page.current.contains(event.target) || event.timeStamp - born < 400) && event.preventDefault();
  return html`<div class=${`se-write${whole ? " whole" : ""}`} ref=${box} onMouseDown=${keep}>
    <div class="se-ink" ref=${page} contenteditable="plaintext-only" role="textbox" aria-multiline="true" aria-label=${whole ? "Letra de la parte" : "Letra de la línea"}
      autocapitalize="sentences" autocorrect="on" spellcheck=${false} enterkeyhint="enter" data-hint=${hint} onClick=${onTouch}
      onInput=${() => { live.current.onWrite(written(page.current)); if (!composing.current) show(); }} onKeyDown=${onKeyDown}
      onPaste=${(event) => {
        const place = chosen(page.current);
        event.preventDefault();
        if (place) paste(...place, event.clipboardData.getData("text/plain"));
      }}
      onCompositionStart=${() => { composing.current = true; }}
      onCompositionEnd=${() => { composing.current = false; live.current.onWrite(written(page.current)); }}
      onBlur=${(event) => {
        // Not when only the window loses it, nor when this one is being taken away.
        if (document.activeElement !== page.current && !box.current?.contains(event.relatedTarget)) live.current.onDone();
      }}></div>
    <div class="se-over" aria-hidden="true">${lines.flatMap((line, l) => line.chords.map((chord, i) => html`<b class=${`sb-chord se-chip${piano && l === row && chord.at === under ? " on" : ""}`} key=${`${l}.${i}`} data-line=${l} data-at=${chord.at} onClick=${whole ? null : () => onChord(l, chord.at)}>${chordLabel(chord, { notation, mine: true })}</b>`))}
      ${piano && html`<i key="next" data-line=${row} data-at=${under}></i>`}</div>
    <div class="se-write-bar" ref=${bar}>
      <button type="button" class="primary" onClick=${onDone}>Listo</button>
      ${!whole && html`<button type="button" onClick=${onCancel}>Cancelar</button>`}
      <button type="button" aria-label="Acorde aquí" onClick=${() => onChord(row, under)}><${Icon} name="plus" />Acorde</button>
      ${onBis && html`<button type="button" aria-pressed=${String(onBis.on(row))} onClick=${() => onBis.put(row)}>Bis</button>`}
      ${children}
      ${said && html`<small role="status">${said}</small>`}
    </div>
  </div>`;
}
