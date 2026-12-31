// What opens over the sheet without moving it: at its right with room for it, at its foot on a phone. The bar and
// the rest of the words stay in use, so it is not a dialog. Only one is open at a time.
import { html, useEffect, useRef } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";

/** Escape closes the innermost thing first, and the focus goes back to what opened it. */
export function useEscape(open, close) {
  const latest = useRef(close);
  latest.current = close;
  useEffect(() => {
    if (!open) return undefined;
    const key = (event) => {
      if (event.key !== "Escape" || event.defaultPrevented || document.querySelector('[role="dialog"], .quick-menu.floating')) return;
      if (event.target.matches?.('textarea, input:not([type="range"], [type="checkbox"], [type="radio"])')) return; // it takes back what is half written
      event.preventDefault();
      event.stopImmediatePropagation();
      latest.current();
    };
    addEventListener("keydown", key, true);
    return () => removeEventListener("keydown", key, true);
  }, [open]);
}

/** `hidden` keeps what is inside alive: an export that is running, a field half written. */
export function Drawer({ class: name = "", title, subtitle, close, actions, hidden = false, children }) {
  useEscape(!hidden, close);
  return html`<aside class=${`sa-drawer ${name}`} aria-label=${title} hidden=${hidden}>
    <div class="sa-drawer-head"><div><h3>${title}</h3>${subtitle && html`<small>${subtitle}</small>`}</div>
      ${!hidden && actions}
      <button type="button" class="round" aria-label=${`Cerrar ${title}`} onClick=${close}><${Icon} name="x" /></button></div>
    ${children}
  </aside>`;
}

/** Something small under a button of the bar. A touch anywhere else closes it. */
export function Pop({ label, trigger, close, children }) {
  const box = useRef(null);
  const shut = () => { close(); trigger.current?.focus({ preventScroll: true }); };
  useEscape(true, shut);
  useEffect(() => {
    const away = (event) => {
      if (!box.current?.contains(event.target) && !trigger.current?.contains(event.target)) close();
    };
    addEventListener("pointerdown", away, true);
    return () => removeEventListener("pointerdown", away, true);
  }, []);
  return html`<div class="sa-pop" ref=${box} role="group" aria-label=${label}>${children}</div>`;
}
