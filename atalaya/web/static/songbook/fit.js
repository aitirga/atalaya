// A song as large as it fits, in one, two or three columns; a line that breaks in two counts against. For the big
// screen (tv.js) and for the iPad of whoever leads (js/views/songs-stage.js).

import { html, useEffect, useLayoutEffect, useRef, useState } from "../vendor/preact-htm.js";

/** `most` is the largest type, as a share of the screen's height. What does not fit even with the `least` one is
 * marked "over", for its style to say what then. */
export function Fit({ columns = 3, most = 0.11, least = 12, what, className = "tv-fit", children }) {
  const box = useRef(null);
  const [font, setFont] = useState(0); // measured again once the serif is here
  useEffect(() => { document.fonts.ready.then(() => setFont((n) => n + 1)); }, []);
  useLayoutEffect(() => {
    const el = box.current;
    const fit = () => {
      const [wide, tall] = [el.clientWidth, el.clientHeight];
      if (!wide || !tall) return;
      const holds = (size) => {
        el.style.setProperty("--size", `${size}px`);
        return el.scrollWidth <= wide + 1 && el.scrollHeight <= tall + 1;
      };
      el.classList.remove("over");
      let best = { score: 0, size: least + 2, count: 1 };
      for (let count = 1; count <= columns; count += 1) {
        el.style.columnCount = count;
        let [low, high] = [least, Math.round(innerHeight * most)];
        while (high - low > 1) {
          const middle = Math.floor((low + high) / 2);
          if (holds(middle)) low = middle;
          else high = middle;
        }
        for (const size of [low, Math.round(low * 0.88), Math.round(low * 0.76)]) { // a little smaller may keep its lines whole
          if (size < least || !holds(size)) continue;
          const broken = [...el.querySelectorAll(":not(.tv-after) > .sb-sheet .sb-line")].some((line) => line.offsetHeight > size * (line.querySelector(".sb-chord") ? 3.2 : 2.1));
          const score = size * (broken ? 0.7 : 1);
          if (score > best.score) best = { score, size, count };
        }
      }
      el.style.columnCount = best.count;
      el.style.setProperty("--size", `${best.size}px`);
      el.classList.toggle("over", !best.score);
    };
    fit();
    const watch = new ResizeObserver(fit);
    watch.observe(el);
    return () => watch.disconnect();
  }, [what, font]);
  return html`<div class=${className} ref=${box}>${children}</div>`;
}
