// From one thing to the one beside it with a finger, over something that scrolls down: the sheet of a song. What comes
// is told while the finger goes, and letting go before it is far enough leaves everything as it was.

import { useEffect, useRef } from "../vendor/preact-htm.js";
import { swiped } from "./songs-queue.js";

const START = 16; // px before it is taken for a swipe
const OWN = "input, select, textarea, [contenteditable], [role=slider], [role=radiogroup], .se-kit, .choice, .choice-pill";
const page = document.documentElement;

/** `to` is { before, after, go(by) }, or null when there is nowhere to go. The element of `box` needs `touch-action: pan-y`. */
export function useSwipeAcross(box, to) {
  const now = useRef(to);
  now.current = to;
  useEffect(() => {
    const { current: element } = box;
    if (!element) return undefined;
    let drag = null;
    let tag = null;
    const drop = () => {
      tag?.remove();
      element.firstElementChild?.style.removeProperty("translate");
      drag = tag = null;
    };
    const down = (event) => {
      if (drag) return drop(); // a second finger
      if (!now.current || !event.isPrimary || event.pointerType === "mouse" || event.target.closest(OWN)) return;
      drag = { id: event.pointerId, x: event.clientX, y: event.clientY, last: event.clientX, at: event.timeStamp, speed: 0, on: false };
    };
    const move = (event) => {
      if (event.pointerId !== drag?.id) return;
      const dx = event.clientX - drag.x;
      if (!drag.on) {
        const dy = Math.abs(event.clientY - drag.y);
        if (page.classList.contains("se-carrying") || (dy > START / 2 && dy > Math.abs(dx) * 0.7)) return drop(); // a chord, or the sheet itself
        if (Math.abs(dx) < START) return;
        drag.on = true;
        tag = document.body.appendChild(Object.assign(document.createElement("p"), { className: "sw-tag" }));
      }
      const passed = event.timeStamp - drag.at;
      if (passed > 0) drag.speed = 0.6 * ((event.clientX - drag.last) / passed) + 0.4 * drag.speed;
      drag.last = event.clientX;
      drag.at = event.timeStamp;
      const song = dx < 0 ? now.current?.after : now.current?.before;
      const { top, height } = element.getBoundingClientRect();
      tag.textContent = song ? song.title : dx < 0 ? "Es la última" : "Es la primera";
      tag.dataset.side = dx < 0 ? "after" : "before";
      tag.toggleAttribute("data-sure", !!song && !!swiped(dx, 0, element.offsetWidth));
      tag.style.top = `${top + height / 2}px`;
      element.firstElementChild.style.translate = `${dx * (song ? 0.55 : 0.12)}px`;
    };
    const up = (event) => {
      if (event.pointerId !== drag?.id) return;
      const { on, x, at, speed } = drag;
      const dx = event.clientX - x;
      const way = on && event.type === "pointerup" && swiped(dx, event.timeStamp - at > 90 ? 0 : speed, element.offsetWidth);
      drop();
      if (way && (dx < 0 ? now.current?.after : now.current?.before)) now.current.go(dx < 0 ? 1 : -1);
    };
    element.addEventListener("pointerdown", down);
    element.addEventListener("pointermove", move);
    for (const end of ["pointerup", "pointercancel"]) element.addEventListener(end, up);
    return () => {
      drop();
      element.removeEventListener("pointerdown", down);
      element.removeEventListener("pointermove", move);
      for (const end of ["pointerup", "pointercancel"]) element.removeEventListener(end, up);
    };
  }, []);
}
