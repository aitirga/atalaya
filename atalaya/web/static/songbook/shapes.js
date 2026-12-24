// How each chord is held on a guitar: the open shapes everybody learns first, and for the rest the barre chord
// that sits lowest on the neck. Strings from the sixth (the thickest) to the first; null is a string left out.

import { html } from "../vendor/preact-htm.js";
import { splitChord } from "./model.js";

const OPEN = {
  C: "x32010", Cmaj7: "x32000", C7: "x32310", Cadd9: "x32030", "C/G": "332010", "C/E": "032010",
  D: "xx0232", Dm: "xx0231", D7: "xx0212", Dm7: "xx0211", Dmaj7: "xx0222", Dsus4: "xx0233", Dsus2: "xx0230", D6: "xx0202", "D/F#": "200232", "D/A": "x00232",
  E: "022100", Em: "022000", E7: "020100", Em7: "022030", Emaj7: "021100", Esus4: "022200", E6: "022120", Eadd9: "022102", "Em/G": "322000",
  Fmaj7: "xx3210", "F/C": "x33211",
  G: "320003", G7: "320001", Gmaj7: "320002", G6: "320000", Gsus4: "330013", "G/B": "x20003", "G/D": "xx0003",
  A: "x02220", Am: "x02210", A7: "x02020", Am7: "x02010", Amaj7: "x02120", Asus4: "x02230", Asus2: "x02200", A6: "x02222", "Am/G": "302210", "Am/E": "002210", "A/E": "002220",
  B7: "x21202",
};
// The same shape moved up the neck behind a finger laid across: those of an open E, of an A and of a C.
const MOVED = {
  "": ["022100", "x02220"], m: ["022000", "x02210"], 7: ["020100", "x02020"], m7: ["020000", "x02010"], maj7: ["0x110x", "x02120"],
  sus4: ["022200", "x02230"], sus2: [null, "x02200"], add9: ["022102", null, "x32030"], 6: ["022120", "x02222"], dim: ["0120xx", "x0121x"], aug: ["032110", "x03221"],
};
const SEMITONES = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 };
const semitone = (note) => SEMITONES[note[0]] + (note[1] === "#" ? 1 : note[1] === "b" ? -1 : 0);
const frets = (shape, up = 0) => [...shape].map((fret) => (fret === "x" ? null : Number(fret) + up));

/** { frets, barre, bass } of a chord, or null when it has no known shape. `bass`: the note of a «/» the shape leaves out. */
export function shapeOf(name) {
  if (OPEN[name]) return { frets: frets(OPEN[name]), barre: 0, bass: "" };
  const { root, quality, bass } = splitChord(name) || {};
  const plain = `${root}${quality}`;
  if (OPEN[plain]) return { frets: frets(OPEN[plain]), barre: 0, bass: bass || "" };
  const shapes = root && MOVED[quality];
  if (!shapes) return null;
  const [up, shape] = shapes.map((one, i) => [(semitone(root) - [4, 9, 0][i] + 24) % 12 || 12, one]).filter(([, one]) => one).sort((a, b) => a[0] - b[0])[0];
  return { frets: frets(shape, up), barre: up, bass: bass || "" };
}

const X = (string) => 8 + string * 8;
const ROWS = 4;

export function Shape({ name, label }) {
  const shape = shapeOf(name);
  if (!shape) return null;
  const played = shape.frets.filter((fret) => fret);
  const first = Math.max(...played) <= ROWS ? 1 : Math.min(...played);
  const y = (fret) => 16 + (fret - first) * 11 + 5.5;
  const across = shape.frets.map((fret, string) => (fret === shape.barre && fret ? string : -1)).filter((string) => string >= 0);
  return html`<figure class="shape">
    <figcaption>${label}</figcaption>
    <svg viewBox="0 0 60 64" role="img" aria-label=${`${label}: ${shape.frets.map((fret) => fret ?? "x").join(" ")}`}>
      ${Array.from({ length: ROWS + 1 }, (_, i) => html`<path key=${`f${i}`} class=${i === 0 && first === 1 ? "nut" : "fret"} d=${`M8 ${16 + i * 11}h40`} />`)}
      ${shape.frets.map((_, string) => html`<path key=${`s${string}`} class="fret" d=${`M${X(string)} 16v44`} />`)}
      ${across.length > 1 && html`<path class="barre" d=${`M${X(across[0])} ${y(shape.barre)}H${X(across.at(-1))}`} />`}
      ${shape.frets.map((fret, string) =>
        fret === null ? html`<path key=${string} class="out" d=${`M${X(string) - 2} 8l4 4m0-4l-4 4`} />`
        : fret === 0 ? html`<circle key=${string} class="open" cx=${X(string)} cy="10" r="2.1" />`
        : html`<circle key=${string} class="dot" cx=${X(string)} cy=${y(fret)} r="3.4" />`)}
      ${first > 1 && html`<text x="51" y=${y(first) + 2.6}>${first}</text>`}
    </svg>
  </figure>`;
}
