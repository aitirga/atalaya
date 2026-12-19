import { html } from "../../vendor/preact-htm.js";

// Each segment is [left, right, height] in the figure's coordinates. A limb
// gets its own pair of endpoints, so a width never crosses the space between legs.
const SEGMENTS = {
  shoulder: [[10, 54, 25]],
  chest: [[17, 47, 33]],
  waist: [[20, 44, 44]],
  belly: [[19, 45, 51]],
  hip: [[17, 47, 59]],
  arm: [[7, 16, 36], [48, 57, 36]],
  thigh: [[17, 29, 70], [35, 47, 70]],
};

export function partOf(key) {
  if (key === "shoulderSpan") return { part: "shoulder", kind: "span" };
  if (key === "definition" || key === "volume") return { part: key, kind: key };
  const width = key?.endsWith("Width");
  const part = width ? key.slice(0, -5) : key;
  return Object.hasOwn(SEGMENTS, part) ? { part, kind: width ? "width" : "contour" } : null;
}

// Mirror the two halves at the centre of the neck. The arm is slightly
// abducted to leave the waist visible even in the smallest chart controls.
const SIDE = "M32 13H28Q29 18 25 19L16 22Q11 23 10 29L8 40Q5 45 5 53L3 61Q3 64 7 63L10 56L14 44L17 32Q21 42 19 50Q15 60 17 70L19 82H29L32 64Z";

function Figure() {
  return html`<g class="nu-figure">
    ${[null, "translate(64 0) scale(-1 1)"].map(
      (transform) => html`<g transform=${transform}>
        <path d=${SIDE}/>
        <path class="nu-shade" d="M17 29L12 42L7 56L10 43L12 31Q13 27 17 26ZM17 32Q21 42 19 50Q15 60 17 70L19 82H22Q18 64 24 54Q25 50 22 38Z"/>
        <path class="nu-light" d="M16 24L26 21L31 25L22 24L14 28ZM20 33Q26 36 31 34L31 37Q23 38 20 33Z"/>
      </g>`,
    )}
    <path d="M26 8Q25 1 32 1T38 8L37 13Q32 21 27 13Z"/>
    <path class="nu-shade" d="M26 8Q28 15 37 13Q32 22 27 13Z"/>
  </g>`;
}

function Mark({ part, kind }) {
  if (kind === "span") return html`<path d="M16 24H48" stroke-width="3"/>
    <circle cx="16" cy="24" r="4"/><circle cx="48" cy="24" r="4"/>`;
  if (kind === "definition") return html`<g stroke="none">
    ${[37, 43, 49].map((y) => html`<rect x="24" y=${y} width="7" height="5" rx="2"/><rect x="33" y=${y} width="7" height="5" rx="2"/>`)}
  </g>`;
  if (kind === "volume") return html`<g stroke-width="2">
    <path d="M18 32Q23 44 18 58Q32 64 46 58Q41 44 46 32Z" fill-opacity=".4"/>
    <ellipse cx="32" cy="32" rx="14" ry="3.5"/>
    <path d="M20 41Q32 47 44 41M20 49Q32 55 44 49" fill="none"/>
  </g>`;
  return SEGMENTS[part].map(([a, b, y]) => {
    const w = b - a;
    return html`<g transform=${`translate(${a} ${y})`}>
      ${kind === "width"
        ? html`<path d=${`M0 -4V4M0 0H${w}M${w} -4V4`} fill="none" stroke-width="3"/>`
        : html`<path d=${`M-1 -5Q${w / 2} -1 ${w + 1} -5v8Q${w / 2} 7 -1 3Z`} stroke="none"/>
          <path d=${"M" + (w / 2) + " -2v3" + (w >= 20 ? "m-6 -4v2m12 -2v2" : "")} stroke="white" opacity=".8" stroke-width="1.5"/>`}
    </g>`;
  });
}

export function BodyIcon({ k, color = null, className = "nu-body" }) {
  const part = partOf(k);
  return html`<svg class=${className} viewBox="0 0 64 84" aria-hidden="true" style=${color ? { "--part": color } : null}>
    <${Figure}/>
    ${part && html`<g class="nu-mark" stroke-linecap="round" stroke-linejoin="round"><${Mark} ...${part}/></g>`}
  </svg>`;
}

const THEMES = {
  goal: () => html`<circle cx="11" cy="13" r="9"/><circle cx="11" cy="13" r="5" fill="currentColor" fill-opacity=".15"/>
    <path d="M11 13 21 3M17 7V3l3-2v3h3l-2 3Z" fill="currentColor"/>`,
  evolution: () => html`<path d="M3 19V5M3 19H22"/><path d="m6 14 4-5 4 3 6-7v11H6Z" fill="currentColor" opacity=".16" stroke="none"/>
    <path d="m6 14 4-5 4 3 6-7m-5 0h5v5"/>`,
  zones: () => html`<path d="M6 3q2 4 1 7M18 3q-2 4-1 7M6 16l-1 5m13-5 1 5"/>
    <path d="M3 9q9 3 18 0v6q-9 3-18 0Z" fill="currentColor" fill-opacity=".16"/>
    <path d="M8 11v2m4-2v3m4-3v2"/>`,
  shape: () => html`<path d="M3.5 6Q8 13 5 19q7 5 14 0-3-6 1.5-13Z" fill="currentColor" fill-opacity=".14"/>
    <ellipse cx="12" cy="6" rx="8.5" ry="3"/><path d="M5.5 12q6.5 4 13 0M12 9v12"/>`,
  history: () => html`<path d="M3 11a9 9 0 1 1 2 7M3 6v5h5"/>
    <path d="M12 7v5l4 2" stroke-width="2"/>`,
};

export const ThemeIcon = ({ name }) => html`<span class="nu-theme-icon">
  <svg viewBox="0 0 24 24" aria-hidden="true">${THEMES[name]?.()}</svg>
</span>`;
