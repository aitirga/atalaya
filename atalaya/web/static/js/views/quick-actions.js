// A long press on Casa in the navigation opens shortcuts to what is reached for most: the
// living-room TV and the oven. Each one opens its sheet over Casa, as tapping it in its room would.
// A right click does the same on a desk.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { addStrings, t } from "../i18n.js";

addStrings("es", {
  "quick.title": "Accesos rápidos",
  "quick.tv": "TV",
  "quick.oven": "Horno",
});
addStrings("en", {
  "quick.title": "Shortcuts",
  "quick.tv": "TV",
  "quick.oven": "Oven",
});

const HOLD_MS = 450;
const SLOP_PX = 10;
const LIVING = /sala|sal[oó]n|estar|living/i;

const roomOf = (home, appliance) => home.rooms.find((room) => room.appliances.some((item) => item.id === appliance.id));

/** The shortcuts this house has: the living-room TV (else the first TV) and the first oven. */
export function quickActions(home, appliances) {
  if (!home) return [];
  const tvs = appliances.filter((item) => item.kind === "tv");
  const tv = tvs.find((item) => LIVING.test(roomOf(home, item)?.name || "")) || tvs[0];
  const oven = appliances.find((item) => item.kind === "oven");
  return [
    tv && { id: tv.id, label: t("quick.tv"), icon: "tv", place: roomOf(home, tv)?.name },
    oven && { id: oven.id, label: t("quick.oven"), icon: "oven", place: roomOf(home, oven)?.name },
  ].filter(Boolean);
}

/**
 * Watches the navigation for a long press (or a right click) on the Casa tab. The glass bar
 * captures the pointer on press, so the listeners sit on the bar itself, not on the tab.
 */
export function useHomeLongPress(navRef, enabled, onOpen) {
  const latest = useRef({ enabled, onOpen });
  latest.current = { enabled, onOpen };
  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return undefined;
    let press = null;
    const isHome = (target) => target instanceof Element && target.closest(".lg-tab")?.getAttribute("href") === "#/";
    const open = () => {
      if (!latest.current.enabled) return false;
      navigator.vibrate?.(12);
      latest.current.onOpen(nav.getBoundingClientRect());
      return true;
    };
    const cancel = () => {
      if (press) clearTimeout(press.timer);
      press = null;
    };
    const onDown = (event) => {
      cancel();
      if (event.button !== 0 || !event.isPrimary || !isHome(event.target)) return;
      press = { id: event.pointerId, x: event.clientX, y: event.clientY, timer: setTimeout(() => (open(), (press = null)), HOLD_MS) };
    };
    const onMove = (event) => {
      if (press && event.pointerId === press.id && Math.hypot(event.clientX - press.x, event.clientY - press.y) > SLOP_PX) cancel();
    };
    const onContext = (event) => {
      if (isHome(event.target) && open()) event.preventDefault();
      cancel();
    };
    nav.addEventListener("pointerdown", onDown);
    nav.addEventListener("pointermove", onMove);
    nav.addEventListener("pointerup", cancel);
    nav.addEventListener("pointercancel", cancel);
    nav.addEventListener("contextmenu", onContext);
    return () => {
      cancel();
      nav.removeEventListener("pointerdown", onDown);
      nav.removeEventListener("pointermove", onMove);
      nav.removeEventListener("pointerup", cancel);
      nav.removeEventListener("pointercancel", cancel);
      nav.removeEventListener("contextmenu", onContext);
    };
  }, []);
}

/** The menu floats next to the bar: above it on a phone, below it on a desk. */
export function QuickMenu({ actions, anchor, onPick, onClose }) {
  const menu = useRef(null);
  // The finger that opened the menu is still down: its release must not pick nor close.
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    const onKey = (event) => event.key === "Escape" && onClose();
    addEventListener("keydown", onKey);
    const arm = () => setArmed(true);
    addEventListener("pointerup", arm, { once: true });
    addEventListener("pointercancel", arm, { once: true });
    const fallback = setTimeout(arm, 1200);
    menu.current?.querySelector("button")?.focus({ preventScroll: true });
    return () => {
      removeEventListener("keydown", onKey);
      removeEventListener("pointerup", arm);
      removeEventListener("pointercancel", arm);
      clearTimeout(fallback);
    };
  }, []);
  const below = anchor.top < innerHeight / 2;
  const place = below ? { top: `${anchor.bottom + 10}px` } : { bottom: `${innerHeight - anchor.top + 10}px` };
  const left = Math.max(12, Math.min(anchor.left, innerWidth - 252));
  return html`<div class="quick-backdrop" onClick=${() => armed && onClose()}></div>
    <div ref=${menu} class=${`quick-menu lg ${below ? "below" : "above"}`} role="menu" aria-label=${t("quick.title")} style=${{ ...place, left: `${left}px` }}>
      ${actions.map(
        (action) => html`<button type="button" role="menuitem" class="quick-item" key=${action.id} onClick=${() => armed && onPick(action.id)}>
          <span class=${`quick-icon ${action.icon}`}><${Icon} name=${action.icon} /></span>
          <span class="quick-text"><strong>${action.label}</strong>${action.place && html`<small>${action.place}</small>`}</span>
          <${Icon} name="chevron" class="icon quick-go" />
        </button>`,
      )}
    </div>`;
}
