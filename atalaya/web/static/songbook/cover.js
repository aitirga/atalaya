// The picture of a song: the one drawn for it (songs/art.py) or, until it has one, a stave that waves over a colour
// with a few notes on it, its own for each song and always the same. In the app, on the phones and on the TV.

import { html, useState } from "../vendor/preact-htm.js";

// Two colours of the ground, the lines, and the notes: the book's greens and reds, and others that go with them.
const INKS = [
  ["#1c6b4c", "#0c3b33", "#a9e2c6", "#ffe3a3"],
  ["#a72b3a", "#541530", "#ffc2b8", "#ffe3a3"],
  ["#2b5a92", "#152a55", "#b4d5f7", "#ffd9a0"],
  ["#6a4796", "#2e1f56", "#d9c4f5", "#ffd2c2"],
  ["#c07a2c", "#7a3420", "#ffe1b0", "#fff4dc"],
  ["#1f7480", "#0f3547", "#abe3e6", "#ffd9a0"],
];
const [WIDTH, HEIGHT, GAP] = [240, 90, 9];
const drawn = new Map();

function draw(id) {
  let seed = 2166136261;
  for (const letter of id) seed = Math.imul(seed ^ letter.charCodeAt(0), 16777619) >>> 0;
  const next = () => { // the same numbers each time for the same song
    seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0;
    return seed / 2 ** 32;
  };
  for (let i = 0; i < 4; i++) next();
  const ink = INKS[Math.floor(next() * INKS.length)];
  const [high, turns, from, slope] = [7 + next() * 7, 0.7 + next() * 0.7, next() * 6.3, (next() - 0.5) * 16];
  const y = (x) => HEIGHT / 2 + high * Math.sin(from + (x / WIDTH) * turns * 6.3) + slope * (x / WIDTH - 0.5);
  const wave = (off) => Array.from({ length: 31 }, (_, i) => `${i ? "L" : "M"}${i * 8} ${(y(i * 8) + off).toFixed(1)}`).join("");
  const count = 4 + Math.floor(next() * 2);
  const notes = Array.from({ length: count }, (_, i) => {
    const x = 26 + (i + 0.15 + next() * 0.6) * (188 / count);
    const step = Math.floor(next() * 7) - 3; // from the middle line, up or down
    return { x, y: y(x) + (step * GAP) / 2, up: step >= 0 };
  });
  return { ink, lines: [-2, -1, 0, 1, 2].map((line) => wave(line * GAP)).join(""), notes };
}

/** `large` for the TV. The address is relative: in Home Assistant the app is not at the root of its host. */
export function SongCover({ id, art = null, large = false }) {
  const [lost, setLost] = useState(null); // one that did not arrive
  if (art && lost !== art) {
    return html`<img class="song-cover" src=${`cancionero/art/${art}${large ? "" : "-s"}.webp`} alt="" width="3" height="2" loading="lazy" decoding="async" draggable=${false} onError=${() => setLost(art)} />`;
  }
  if (!drawn.has(id)) drawn.set(id, draw(id));
  const { ink: [light, deep, line, note], lines, notes } = drawn.get(id);
  return html`<svg class="song-cover" viewBox=${`0 0 ${WIDTH} ${HEIGHT}`} preserveAspectRatio="xMidYMid slice" aria-hidden="true" style=${{ background: `linear-gradient(120deg, ${light}, ${deep})` }}>
    <path d=${lines} fill="none" stroke=${line} stroke-opacity="0.42" stroke-width="1.1" />
    <g fill=${note} stroke=${note}>${notes.map(({ x, y, up }) => html`<g key=${x} transform=${`translate(${x.toFixed(1)} ${y.toFixed(1)})`}>
      <ellipse rx="5.6" ry="4.1" transform="rotate(-20)" stroke="none" /><path d=${up ? "M5 -1.5V-25" : "M-5 1.5V25"} stroke-width="1.7" stroke-linecap="round" /></g>`)}</g>
  </svg>`;
}
