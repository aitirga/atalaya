// A panel that floats over the page: a side panel on a desk, a sheet you drag on a phone.
//
// The sheet's position is set on the element directly, outside Preact: style is passed as an
// object so a re-render (a light changing colour) only touches its own properties.

import { html, render, useCallback, useEffect, useLayoutEffect, useRef } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { t } from "./i18n.js";
import { onKeyboard } from "./keyboard.js";

const PHONE = "(max-width: 760px)";
const HALF = 0.62; // a tall sheet opens to this share of the screen, and expands when pulled up
const EASE = "transform 0.34s cubic-bezier(0.2, 0.85, 0.25, 1)";
const START = 6; // px a finger travels before the gesture is decided
const OPEN = []; // the sheets open, the newest last: Escape closes only the one on top

/**
 * Its children drawn at the end of the page, out of whatever holds the button that opened them: a sheet whose
 * blur would keep a fixed box inside it, or a card that is a layer of its own (.tv-player), under which the
 * bars that come after it on the page would be drawn over a sheet opened from it.
 */
export function Portal({ children }) {
  const host = useRef(null);
  useLayoutEffect(() => {
    const box = document.createElement("div");
    document.body.append(box);
    host.current = box;
    return () => {
      render(null, box);
      box.remove();
    };
  }, []);
  useLayoutEffect(() => {
    if (host.current) render(children, host.current);
  });
  return null;
}

/**
 * On a phone the sheet follows the finger:
 * - from the grabber or the header it always moves;
 * - from the content, pulling down moves it once the content is scrolled to the top,
 *   and pulling up expands it while it is half open; otherwise the content scrolls.
 * On release it settles on the nearest of open, half open and closed, carried by the flick.
 */
export function Sheet({ expanded = false, label, onClose, beforeClose, className = "", glow = null, title, subtitle, actions, children }) {
  const panel = useRef(null);
  const body = useRef(null);
  const position = useRef(0);
  const closing = useRef(false);

  const place = (y, animate) => {
    const element = panel.current;
    if (!element) return;
    element.style.transition = animate ? EASE : "none";
    element.style.transform = `translateY(${y}px)`;
    element.dataset.expanded = String(y <= 1);
    position.current = y;
  };
  const stops = () => {
    const height = panel.current.offsetHeight;
    const half = height - Math.round(innerHeight * HALF);
    return { height, half: half > 80 ? half : 0 };
  };

  const close = useCallback(async () => {
    if (closing.current) return;
    closing.current = true;
    if (beforeClose && !(await beforeClose())) {
      closing.current = false;
      if (panel.current) {
        place(0, true);
        panel.current.querySelector('[role="alert"]')?.scrollIntoView({ block: "nearest" });
      }
      return;
    }
    if (!matchMedia(PHONE).matches || !panel.current) {
      onClose();
      return;
    }
    place(panel.current.offsetHeight + 24, true);
    panel.current.previousElementSibling?.classList.add("leaving");
    setTimeout(onClose, 260);
  }, [onClose, beforeClose]);

  const closeNow = useRef(close);
  closeNow.current = close;
  useEffect(() => {
    const mine = {}; // kept in its place from opening to closing, whatever re-renders
    OPEN.push(mine);
    const onKey = (event) => event.key === "Escape" && OPEN.at(-1) === mine && closeNow.current();
    addEventListener("keydown", onKey);
    return () => {
      OPEN.splice(OPEN.indexOf(mine), 1);
      removeEventListener("keydown", onKey);
    };
  }, []);

  // Editors with controls at the bottom may opt in to starting fully expanded.
  useLayoutEffect(() => {
    // A linked championship can be opened from a sandboxed view. Move focus
    // to the new sheet so keyboard navigation and Escape work outside the frame.
    if (document.activeElement?.matches("iframe.made-frame")) {
      panel.current?.querySelector("button")?.focus({ preventScroll: true });
    }
    if (!matchMedia(PHONE).matches) return;
    const element = panel.current;
    place(element.offsetHeight, false);
    element.getBoundingClientRect(); // commit the start position before animating
    place(expanded ? 0 : stops().half, true);
  }, []);

  // Android's keyboard shrinks the window, and the sheet sits on top of it (keyboard.js): typing in one
  // half open opens it fully, so the form has the room left, with the field in sight.
  useEffect(
    () =>
      onKeyboard((up) => {
        const field = document.activeElement;
        if (!up || closing.current || !matchMedia(PHONE).matches || !panel.current?.contains(field)) return;
        if (position.current > 1) place(0, true);
        setTimeout(() => field.isConnected && field.scrollIntoView({ block: "nearest" }), 380);
      }),
    [],
  );

  useEffect(() => {
    const element = panel.current;
    const scroller = body.current;
    let drag = null;

    const onStart = (event) => {
      if (!matchMedia(PHONE).matches || event.touches.length !== 1 || closing.current) return;
      if (event.target.closest?.(".window, .ribbon, .radar-map.editing, .nu-grip")) return; // a blind, the climate day and a radar being painted are dragged themselves
      const y = event.touches[0].clientY;
      const x = event.touches[0].clientX;
      drag = { x, y, from: position.current, mode: null, head: !scroller.contains(event.target), lastY: y, lastT: performance.now(), speed: 0 };
    };
    const onMove = (event) => {
      if (!drag) return;
      const touch = event.touches[0];
      const dy = touch.clientY - drag.y;
      if (!drag.mode) {
        const dx = touch.clientX - drag.x;
        if (Math.abs(dy) < START && Math.abs(dx) < START) return;
        const vertical = Math.abs(dy) > Math.abs(dx);
        const atTop = scroller.scrollTop <= 0;
        const sheet = vertical && (drag.head || (dy > 0 && atTop) || (dy < 0 && position.current > 1));
        drag.mode = sheet ? "sheet" : "other";
        if (sheet) {
          drag.y = touch.clientY;
          drag.from = position.current;
        }
      }
      if (drag.mode !== "sheet") return;
      event.preventDefault();
      const now = performance.now();
      drag.speed = 0.7 * ((touch.clientY - drag.lastY) / Math.max(1, now - drag.lastT)) + 0.3 * drag.speed;
      drag.lastY = touch.clientY;
      drag.lastT = now;
      let next = drag.from + (touch.clientY - drag.y);
      if (next < 0) next /= 4; // a little give past fully open
      place(next, false);
    };
    const onEnd = () => {
      const ended = drag;
      drag = null;
      if (!ended || ended.mode !== "sheet") return;
      const { height, half } = stops();
      const aim = position.current + ended.speed * 220;
      const targets = half ? [0, half, height] : [0, height];
      const target = targets.reduce((best, stop) => (Math.abs(stop - aim) < Math.abs(best - aim) ? stop : best));
      if (target === height) close();
      else place(target, true);
    };

    element.addEventListener("touchstart", onStart, { passive: true });
    element.addEventListener("touchmove", onMove, { passive: false });
    element.addEventListener("touchend", onEnd);
    element.addEventListener("touchcancel", onEnd);
    return () => {
      element.removeEventListener("touchstart", onStart);
      element.removeEventListener("touchmove", onMove);
      element.removeEventListener("touchend", onEnd);
      element.removeEventListener("touchcancel", onEnd);
    };
  }, [close]);

  return html`<div class="scrim" onClick=${close}></div>
    <aside class=${`panel ${className}`} style=${glow ? { "--glow": glow.join(" ") } : {}} ref=${panel} role="dialog" aria-modal="true" aria-label=${label}>
      <div class="grabber" aria-hidden="true"></div>
      <header class="panel-head">
        <div class="grow">
          <h2>${title}</h2>
          ${subtitle && html`<p>${subtitle}</p>`}
        </div>
        ${actions}
        <button type="button" class="round" aria-label=${t("close")} title=${t("close")} onClick=${close}><${Icon} name="x" /></button>
      </header>
      <div class="panel-body" ref=${body}>${children}</div>
    </aside>`;
}
