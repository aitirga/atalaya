// A song to read: its sections, the chords standing over their letters. Drawn the same in the app and on the
// page of the songbook's QR.

import { html } from "../vendor/preact-htm.js";
import { chordLabel, layLine, nameOf, sungAgain, unfolded, wholeSection } from "./model.js";

const FACES = { text: '500 100px Lora, Georgia, serif', chord: '800 100px ui-rounded, "SF Pro Rounded", system-ui, sans-serif' };
const CHORD_SIZE = 0.82; // of the words' size, as in sheet.css
const widths = new Map();
let pen = null;

/** The width of some words in em, as the browser draws them. */
export function measure(text, face) {
  if (!text) return 0;
  const key = face + text;
  if (!widths.has(key)) {
    pen ??= document.createElement("canvas").getContext("2d");
    pen.font = FACES[face];
    widths.set(key, (pen.measureText(text).width / 100) * (face === "chord" ? CHORD_SIZE : 1));
  }
  return widths.get(key);
}
// The serif comes a moment after the page: what was measured before it no longer holds.
document.fonts?.addEventListener?.("loadingdone", () => widths.clear());

/** How far the last chord of a word goes past its end, in em: at the edge of a phone it would be cut. */
function overhang({ parts }, line, how) {
  let after = 0;
  for (const piece of [...parts].reverse()) {
    after += measure(piece.text, "text");
    if (piece.chord !== null) return Math.max(0, measure(chordLabel(line.chords[piece.chord], how), "chord") - after);
    after += piece.push;
  }
  return 0;
}

/** `Chord` draws a chord ({ chord, index, label }); the editor gives its own, which can be dragged. */
export function Line({ line, notation, steps = 0, mine = false, chords = true, Chord = null, again = "", currentChord = null, ...rest }) {
  const how = { notation, steps, mine };
  const units = layLine(line, { ...how, chords, measure });
  const part = (piece, i) => html`<span class="sb-part" key=${i} style=${piece.push ? `padding-left:${piece.push.toFixed(3)}em` : null} data-dash=${piece.dash ? piece.push.toFixed(2) : null}>
    ${piece.chord !== null &&
    (Chord
      ? html`<${Chord} chord=${line.chords[piece.chord]} index=${piece.chord} label=${chordLabel(line.chords[piece.chord], how)} push=${piece.push} />`
      : html`<b class="sb-chord" data-chord=${piece.chord} aria-current=${currentChord === piece.chord ? "true" : null} style=${piece.push ? `left:${(piece.push / CHORD_SIZE).toFixed(3)}em` : null}>${chordLabel(line.chords[piece.chord], how)}</b>`)}
    ${piece.dash && html`<i class="sb-dash" style=${`width:${piece.push.toFixed(3)}em`} aria-hidden="true">-</i>`}<span data-from=${piece.from}>${piece.text || "\u200b"}</span></span>`;
  return html`<p class="sb-line" ...${rest}>${units.flatMap((unit, i) => {
    if (unit.parts.every((piece) => piece.chord === null)) return [html`<span key=${i} data-from=${unit.parts[0].from}>${unit.parts[0].text}</span>`];
    // The word takes the room of what hangs over its end, so that it goes to the next row if it does not fit; what
    // comes after it stays where it was.
    const over = overhang(unit, line, how).toFixed(3);
    const word = html`<span class="sb-word" key=${i} style=${over > 0 ? `padding-right:${over}em` : null}>${unit.parts.map(part)}</span>`;
    return over > 0 && i < units.length - 1 ? [word, html`<i class="sb-back" key=${`${i} back`} style=${`margin-left:-${over}em`}></i>`] : [word];
  })}${!line.text && !line.chords.length && !again ? "\u200b" : ""}${again && html`<span class="sb-bis">${again}</span>`}</p>`;
}

/** `now` is the section being sung, which stands out; with `onSection` each one can be chosen. `mine` shows the
 * player's own version: the other chords they can play and those that are only theirs. With chords, what is sung
 * again is written out each time, to be read straight down; the words alone only name it, unless they are `whole`. */
export function SongSheet({ song: kept, notation, steps = 0, chords = true, whole = chords, mine = false, now = null, currentLine = null, currentChord = null, onSection = null }) {
  const song = whole ? unfolded(kept) : kept;
  // A chorus only named is sung with the words of the one written before: that one stands out too.
  const words = now === null ? null : wholeSection(song, now);
  const verses = song.sections.filter((section) => section.kind === "verse" && section.lines.some((line) => line.text));
  const place = (i) => ({
    "data-section": i,
    ...(onSection && { role: "button", tabindex: 0, "aria-pressed": String(i === now), onClick: (event) => {
      const chord = event.target.closest(".sb-chord")?.dataset.chord;
      onSection(i, Number(event.target.closest(".sb-line")?.dataset.row ?? 0), chord == null ? null : Number(chord));
    }, onKeyDown: (event) => event.key === "Enter" && onSection(i) }),
  });
  const mark = (i) => (i === now || (words && song.sections[i] === words) ? " now" : "");
  return html`<div class=${`sb-sheet${now === null ? "" : " led"}`}>
    ${song.sections.map((section, i) => {
      const lines = section.lines.filter((line) => line.text || (chords && line.chords.some((chord) => mine || !chord.mine)));
      if (!lines.length && (section.lines.length || section.kind !== "chorus")) return null;
      const number = verses.length > 1 ? verses.indexOf(section) + 1 : 0;
      if (!lines.length) return html`<p key=${i} class=${`sb-again${mark(i)}`} ...${place(i)}><span><i aria-hidden="true"></i>${nameOf(section)}</span></p>`;
      return html`<section key=${i} class=${`sb-section ${section.kind}${mark(i)}`} ...${place(i)}>
        ${section.kind !== "verse" || section.name ? html`<h3>${nameOf(section)}</h3>` : number > 0 && html`<span class="sb-number">${number}.</span>`}
        ${lines.map((line, j) => {
          const [sung, again] = sungAgain(line);
          const current = i === now && j === currentLine;
          return html`<${Line} key=${j} data-row=${j} aria-current=${current ? "step" : null} currentChord=${current ? currentChord : null} line=${sung} again=${again} notation=${notation} steps=${steps} mine=${mine} chords=${chords} />`;
        })}
      </section>`;
    })}
  </div>`;
}
