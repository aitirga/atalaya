// Same stand, type size and whole-song fitting in rehearsal and live.
import { html, useLayoutEffect, useState } from "../../vendor/preact-htm.js";
import { Fit } from "../../songbook/fit.js";

const SIZES = [16, 18, 20, 22, 25, 28, 32, 37];

/** The size of the words on this device: null is as large as the whole song fits. */
export function useSize() {
  const key = "atalaya.songs.size";
  const [size, setSize] = useState(() => {
    try {
      const kept = Number(localStorage.getItem(key));
      return SIZES.includes(kept) ? kept : null;
    } catch {
      return null;
    }
  });
  return [size, (next) => {
    setSize(next);
    try {
      localStorage.setItem(key, next ?? "");
    } catch {
      // a private window keeps nothing
    }
  }];
}

export function StandSize({ size, setSize }) {
  const larger = SIZES.find((one) => one > (size ?? 21));
  const smaller = SIZES.findLast((one) => one < (size ?? 21));
  return html`<div class="sv-size" role="group" aria-label="Tamaño de la letra">
    <button type="button" aria-label="Letra más pequeña" disabled=${size !== null && !smaller} onClick=${() => setSize(smaller)}><small>A</small></button>
    <button type="button" aria-pressed=${String(size === null)} title="La canción entera, tan grande como quepa" onClick=${() => setSize(null)}>Entera</button>
    <button type="button" aria-label="Letra más grande" disabled=${size !== null && !larger} onClick=${() => setSize(larger)}><big>A</big></button>
  </div>`;
}

/** `edited` and `hold`: as in Fit. */
export function StandPaper({ size, box, what, edited = null, hold = false, children }) {
  // In columns only when no more is to be seen: going down one to come up again for the next is not for who is playing.
  useLayoutEffect(() => {
    const paper = box.current?.firstElementChild;
    if (size === null || !paper) return undefined;
    const look = () => {
      const place = paper.scrollTop;
      paper.classList.add("whole");
      paper.classList.toggle("whole", paper.scrollHeight <= paper.clientHeight + 1);
      paper.scrollTop = place;
    };
    look();
    let { clientWidth: width, clientHeight: height } = paper;
    const watch = new ResizeObserver(() => {
      if (paper.clientWidth === width && paper.clientHeight === height) return;
      ({ clientWidth: width, clientHeight: height } = paper);
      look();
    });
    watch.observe(paper);
    return () => watch.disconnect();
  }, [size, what]);
  useLayoutEffect(() => {
    const paper = box.current?.firstElementChild;
    if (size === null || hold || !paper) return;
    if (paper.scrollHeight > paper.clientHeight + 1) paper.classList.remove("whole");
  }, [size, edited, hold]);
  return html`<div class="sv-stand" ref=${box}>${size === null
    ? html`<${Fit} key="fit" className="sv-paper fit" columns=${3} most=${0.045} least=${15} what=${what} edited=${edited} hold=${hold}>${children}<//>`
    : html`<div key="free" class="sv-paper free" style=${{ "--size": `${size}px` }}>${children}</div>`}</div>`;
}
