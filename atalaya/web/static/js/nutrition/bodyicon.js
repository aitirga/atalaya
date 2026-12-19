import { html } from "../../vendor/preact-htm.js";

// A front view of a body from the head to mid-thigh, drawn once from half-outlines mirrored about the
// middle and smoothed (Catmull-Rom), and the part each measure reads coloured inside it: the shape is
// clipped, so a band of colour takes exactly the body's outline at that height.
// viewBox 0 0 48 64; the middle line is x = 24.

const MID = 24;
// Right half of the trunk and legs, top (neck) to bottom (inner thigh), as [distance from the middle, y].
const TRUNK = [
  [2.9, 11.6],
  [3.3, 13.6],
  [8.6, 15.2],
  [12.2, 17.2],
  [13.4, 20.4],
  [12.4, 23.6],
  [11.6, 26.4],
  [11.1, 30.4],
  [9.8, 35.2],
  [9.6, 38.6],
  [10.6, 43.2],
  [10.9, 47.2],
  [10.3, 53],
  [9.4, 59],
  [8.9, 64],
  [2.4, 64],
  [1.6, 57],
  [0.9, 51.4],
];
// Right arm, around: from the top of the shoulder down the outside and back up the inside.
const ARM = [
  [12.6, 17.4],
  [14.6, 19.8],
  [15.4, 25],
  [15.6, 30.6],
  [16.4, 36.4],
  [17, 42.4],
  [17.2, 47.4],
  [15.6, 48.2],
  [14.7, 42.6],
  [14, 36.6],
  [13.4, 31.2],
  [12.7, 26.6],
  [12.4, 23],
];

/** A closed smooth path through `points` (Catmull-Rom as cubic Béziers). */
function smooth(points) {
  const p = (i) => points[(i + points.length) % points.length];
  let d = `M${p(0)[0].toFixed(2)} ${p(0)[1].toFixed(2)}`;
  for (let i = 0; i < points.length; i++) {
    const [a, b, c, e] = [p(i - 1), p(i), p(i + 1), p(i + 2)];
    const c1 = [b[0] + (c[0] - a[0]) / 6, b[1] + (c[1] - a[1]) / 6];
    const c2 = [c[0] - (e[0] - b[0]) / 6, c[1] - (e[1] - b[1]) / 6];
    d += `C${c1.map((n) => n.toFixed(2)).join(" ")} ${c2.map((n) => n.toFixed(2)).join(" ")} ${c[0].toFixed(2)} ${c[1].toFixed(2)}`;
  }
  return d + "Z";
}
const right = (half) => half.map(([x, y]) => [MID + x, y]);
const left = (half) => half.map(([x, y]) => [MID - x, y]);
const TRUNK_PATH = smooth([...right(TRUNK), ...left(TRUNK).reverse()]);
const ARMS_PATH = smooth(right(ARM)) + smooth(left(ARM).reverse());
const HEAD = { cx: MID, cy: 6.4, rx: 4.3, ry: 5.2 };

// Heights of each part (y from, y to) and what it is clipped to.
const PARTS = {
  shoulder: { y: [15, 21.5], to: "all" },
  chest: { y: [21.5, 28.5], to: "trunk" },
  waist: { y: [33, 37.5], to: "trunk" },
  belly: { y: [37.5, 42.5], to: "trunk" },
  hip: { y: [43, 48.5], to: "trunk" },
  arm: { y: [24, 33], to: "arms" },
  thigh: { y: [51, 57.5], to: "trunk" },
  volume: { y: [21.5, 48.5], to: "trunk" },
};

/** Which part a measure key colours, and how it was measured. */
export function partOf(key) {
  if (key === "shoulderSpan") return { part: "shoulder", kind: "span" };
  if (key === "definition") return { part: "definition", kind: "definition" };
  if (key === "volume") return { part: "volume", kind: "volume" };
  const width = key?.endsWith("Width");
  const part = width ? key.slice(0, -5) : key;
  return PARTS[part] ? { part, kind: width ? "width" : "contour" } : null;
}

let serial = 0;
/**
 * The body with the part `k` measures coloured. A contour fills the band; a front width fills it lighter
 * and draws the line across that was measured; the span between the shoulders marks the two joints;
 * definition draws the abdomen's blocks; volume fills the trunk from the chest to the hips.
 */
export function BodyIcon({ k, color = null, className = "nu-body" }) {
  const found = partOf(k);
  const id = "nb" + ++serial;
  const band = found && PARTS[found.part];
  const clip = band && (band.to === "trunk" ? `url(#${id}t)` : band.to === "arms" ? `url(#${id}a)` : `url(#${id}b)`);
  const [y0, y1] = band?.y || [0, 0];
  return html`<svg class=${className} viewBox="0 0 48 64" aria-hidden="true" style=${color ? { "--part": color } : null}>
    <defs>
      <clipPath id=${id + "t"}><path d=${TRUNK_PATH}/></clipPath>
      <clipPath id=${id + "a"}><path d=${ARMS_PATH}/></clipPath>
      <clipPath id=${id + "b"}><path d=${TRUNK_PATH}/><path d=${ARMS_PATH}/></clipPath>
    </defs>
    <g class="nu-body-shape">
      <ellipse ...${HEAD}/><path d=${TRUNK_PATH}/><path d=${ARMS_PATH}/>
    </g>
    ${band && html`<rect class=${"nu-body-part " + found.kind} x="0" y=${y0} width="48" height=${y1 - y0} clip-path=${clip}/>`}
    ${found?.kind === "width" && html`<path class="nu-body-line" d=${`M${MID - 15} ${(y0 + y1) / 2}H${MID + 15}`} clip-path=${clip}/>`}
    ${found?.kind === "span" && html`<g class="nu-body-joints"><path d="M13.6 18.6H34.4"/><circle cx="13.6" cy="18.6" r="1.9"/><circle cx="34.4" cy="18.6" r="1.9"/></g>`}
    ${found?.kind === "definition" &&
    html`<g class="nu-body-abs">${[27.5, 31.5, 35.5, 39.5].map(
      (y, i) => html`<rect x="19.6" y=${y} width="4" height=${i < 3 ? 3.3 : 2.6} rx="1"/><rect x="24.4" y=${y} width="4" height=${i < 3 ? 3.3 : 2.6} rx="1"/>`,
    )}</g>`}
  </svg>`;
}

// One small drawing per theme of the measures sheet.
const THEME_ICONS = {
  // A target with the body's V inside.
  goal: () => html`<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="9.2"/><circle cx="12" cy="12" r="5.4"/>
    <path d="M8.6 9.4 12 15.4 15.4 9.4"/></svg>`,
  // A line rising over a grid.
  evolution: () => html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M3.5 20.5h17M3.5 3.5v17"/>
    <path d="M6 16.5 10 12l3 2.6 5.5-6.6"/><path d="M15.6 8h2.9v2.9"/></svg>`,
  // A measuring tape around a waist.
  zones: () => html`<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M7 4.5q5 1.6 10 0M6.4 19.5q5.6-1.6 11.2 0M7 4.5Q4.6 12 6.4 19.5M17 4.5q2.4 7.5.6 15"/>
    <ellipse cx="12" cy="12" rx="6.6" ry="1.9"/><path d="M9 11.2v1.4M12 11.1v1.8M15 11.2v1.4"/></svg>`,
  // The trunk as stacked sections.
  shape: () => html`<svg viewBox="0 0 24 24" aria-hidden="true"><ellipse cx="12" cy="5.5" rx="7" ry="2"/><ellipse cx="12" cy="12" rx="5" ry="1.6"/>
    <ellipse cx="12" cy="18.5" rx="6.2" ry="1.9"/><path d="M5 5.5Q7 12 6 18.5M19 5.5q-2 6.5-1 13"/></svg>`,
  // A photo with a clock: the sessions and their pictures.
  history: () => html`<svg viewBox="0 0 24 24" aria-hidden="true"><rect x="2.8" y="5.5" width="13.5" height="11" rx="2.2"/>
    <circle cx="9.5" cy="11" r="2.8"/><circle cx="17.2" cy="16.6" r="4.4"/><path d="M17.2 14.4v2.3l1.6 1"/></svg>`,
};

export const ThemeIcon = ({ name }) => html`<span class="nu-theme-icon">${THEME_ICONS[name]?.()}</span>`;
