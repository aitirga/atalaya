// A song as large as it fits, in one, two or three columns; a line that breaks in two counts against. For the big
// screen (tv.js) and for the iPad of whoever leads (js/views/songs-stage.js).

import { html, useEffect, useLayoutEffect, useRef, useState } from "../vendor/preact-htm.js";

const WIDEST = 0.08; // the type, as a share of the width
const NARROWEST = 11; // a column among others, in times the size of its type: some twenty letters

/** `most` is the largest type, as a share of the screen's height. What does not fit even with the `least` one is
 * marked "over", for its style to say what then. It is measured again with each `what`. A change in `edited` keeps the
 * size while the song still fits, and nothing is measured with `hold`: what is under somebody's hand stays there. */
export function Fit({ columns = 3, most: tallest = 0.11, least = 12, what, edited = null, hold = false, className = "tv-fit", children }) {
  const box = useRef(null);
  const again = useRef(null);
  const held = useRef(hold);
  held.current = hold;
  const [font, setFont] = useState(0); // measured again once the serif is here
  useEffect(() => { document.fonts.ready.then(() => setFont((n) => n + 1)); }, []);
  useLayoutEffect(() => {
    const el = box.current;
    const fit = () => {
      const [wide, tall] = [el.clientWidth, el.clientHeight];
      if (!wide || !tall) return;
      const place = el.scrollTop; // trying other sizes would take it to the top
      const holds = (size) => {
        el.style.setProperty("--size", `${size}px`);
        return el.scrollWidth <= wide + 1 && el.scrollHeight <= tall + 1;
      };
      el.classList.remove("over");
      let best = { score: 0, size: least + 2, count: 1 };
      // The share of the lines that break in two at the size it has now.
      const broken = (size) => {
        const lines = [...el.querySelectorAll(".sb-sheet .sb-line")];
        return lines.filter((line) => line.offsetHeight > size * (line.querySelector(".sb-chord") ? 3.2 : 2.1)).length / (lines.length || 1);
      };
      const largest = (low, high, good) => {
        while (high - low > 1) {
          const middle = Math.floor((low + high) / 2);
          if (good(middle)) low = middle;
          else high = middle;
        }
        return low;
      };
      for (let count = 1; count <= columns; count += 1) {
        // Not so large for a narrow place that its words are cut, nor columns where hardly any fits.
        const high = Math.round(Math.min(innerHeight * tallest, wide * WIDEST, count > 1 ? wide / count / NARROWEST : Infinity));
        if (count > 1 && high <= least) break;
        el.style.columnCount = count;
        const most = largest(least, high, holds);
        if (!holds(most)) continue;
        // As large as it goes, or somewhat smaller for its lines to be whole: one broken among many matters little.
        const whole = broken(most) ? largest(least, most, (size) => holds(size) && !broken(size)) : most;
        for (const size of new Set([most, Math.round((2 * most + whole) / 3), Math.round((most + 2 * whole) / 3), whole])) {
          if (!holds(size)) continue;
          const score = size * (1 - Math.min(0.35, broken(size) * 3));
          if (score > best.score) best = { score, size, count };
        }
      }
      el.style.columnCount = best.count;
      el.style.setProperty("--size", `${best.size}px`);
      el.classList.toggle("over", !best.score);
      el.scrollTop = place;
    };
    again.current = fit;
    fit();
    let width = el.clientWidth;
    const watch = new ResizeObserver(() => {
      if (held.current && el.clientWidth === width) return; // a keyboard, or a note below that takes two rows
      width = el.clientWidth;
      fit();
    });
    watch.observe(el);
    return () => watch.disconnect();
  }, [what, font]);
  useLayoutEffect(() => {
    const el = box.current;
    if (hold || el.classList.contains("over")) return;
    if (el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1) again.current();
  }, [edited, hold]);
  return html`<div class=${className} ref=${box}>${children}</div>`;
}
