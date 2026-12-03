// Holding Casa in the navigation opens shortcuts to what is reached for most: the intercom, the
// living-room TV and the living-room blind. It is one gesture: hold, the menu grows out of the tab, slide the finger onto a
// shortcut and lift it to open that sheet over Casa (the blind's on a sheet of its own). Lifting
// without having moved leaves the menu open to be tapped; a right click opens it like that too.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { Icon } from "../icons.js";
import { addStrings, t } from "../i18n.js";
import { store } from "../store.js";
import { Sheet } from "../sheet.js";
import { CoverControl } from "../ui.js";

export const INTERCOM = "intercom"; // the shortcut that opens the intercom, not an appliance

addStrings("es", {
  "quick.title": "Accesos rápidos",
  "quick.intercom": "Interfono",
  "quick.intercom_place": "Altavoces de casa",
  "quick.tv": "TV",
  "quick.blind": "Persiana",
});
addStrings("en", {
  "quick.title": "Shortcuts",
  "quick.intercom": "Intercom",
  "quick.intercom_place": "The house's speakers",
  "quick.tv": "TV",
  "quick.blind": "Blind",
});

const HOLD_MS = 380;
const SLOP_PX = 10;
const REACH_PX = 14; // how far outside the menu a finger still counts as on it
const WIDTH = 240;
const LIVING = /sala|sal[oó]n|estar|living/i;

const roomOf = (home, appliance) => home.rooms.find((room) => room.appliances.some((item) => item.id === appliance.id));

/** The shortcuts this house has: the intercom (when there are speakers), and the living-room TV and blind (else the first of each). */
export function quickActions(home, appliances) {
  if (!home) return [];
  const tvs = appliances.filter((item) => item.kind === "tv");
  const tv = tvs.find((item) => LIVING.test(roomOf(home, item)?.name || "")) || tvs[0];
  const covers = home.rooms.flatMap((room) => room.covers.map((cover) => ({ cover, room })));
  const blind = covers.find(({ room }) => LIVING.test(room.name || "")) || covers[0];
  const speakers = store.announce.rooms.length > 0;
  return [
    speakers && { id: INTERCOM, label: t("quick.intercom"), icon: "speaker", place: t("quick.intercom_place") },
    tv && { id: tv.id, label: t("quick.tv"), icon: "tv", place: roomOf(home, tv)?.name },
    blind && { id: blind.cover.id, label: t("quick.blind"), icon: "blinds", place: blind.room.name },
  ].filter(Boolean);
}

/** The shortcut under a point, with some reach around the menu so a thumb need not be exact. */
function shortcutAt(x, y) {
  const menu = document.querySelector(".quick-menu");
  if (!menu) return null;
  const box = menu.getBoundingClientRect();
  if (x < box.left - REACH_PX || x > box.right + REACH_PX) return null;
  const items = [...menu.querySelectorAll(".quick-item")];
  const hit = items.find((item, i) => {
    const r = item.getBoundingClientRect();
    const top = i === 0 ? r.top - REACH_PX : r.top;
    const bottom = i === items.length - 1 ? r.bottom + REACH_PX : r.bottom;
    return y >= top && y < bottom;
  });
  return hit?.dataset.id ?? null;
}

/**
 * The hold on Casa and what follows it, as one gesture. `handlers` are `onOpen({ bar, tab, held })`
 * (the rectangles of the bar and of the tab; `held` says a finger is still down), `onHover(id)`,
 * `onRelease()` (the finger left without choosing: the menu stays to be tapped), `onPick(id)` and
 * `onClose()`; `isOpen()` tells whether the menu is showing.
 *
 * The glass bar captures the pointer on press and would drag its indicator and go to a tab on
 * release. So this listens on the window, before the bar: it keeps the small movements of a hold
 * from it, and once the menu is open the rest of the gesture is the menu's alone.
 */
export function useHomeLongPress(navRef, enabled, handlers) {
  const latest = useRef({ enabled, handlers });
  latest.current = { enabled, handlers };
  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return undefined;
    let press = null; // down on Casa, waiting to become a hold
    let gesture = null; // the menu is open and the finger that opened it is still down
    const homeTab = (target) => {
      const tab = target instanceof Element ? target.closest(".lg-tab") : null;
      return tab?.getAttribute("href") === "#/" ? tab : null;
    };
    const call = (name, ...args) => latest.current.handlers[name]?.(...args);
    const cancelPress = () => {
      if (!press) return;
      clearTimeout(press.timer);
      press.tab.classList.remove("is-holding");
      press = null;
    };
    // The bar never saw this press end: tell it the press was cancelled, so its indicator goes
    // back to the open tab and the click that may follow is ignored.
    const releaseBar = (pointerId) => nav.dispatchEvent(new PointerEvent("pointercancel", { pointerId, bubbles: true, isPrimary: true }));
    const open = (tab, held) => {
      navigator.vibrate?.(12);
      call("onOpen", { bar: nav.getBoundingClientRect(), tab: tab.getBoundingClientRect(), held });
    };
    const onDown = (event) => {
      cancelPress();
      const tab = homeTab(event.target);
      if (gesture || event.button !== 0 || !event.isPrimary || !tab || !latest.current.enabled || call("isOpen")) return;
      tab.classList.add("is-holding");
      const id = event.pointerId;
      press = { id, x: event.clientX, y: event.clientY, tab };
      press.timer = setTimeout(() => {
        gesture = { id, x: press.x, y: press.y, hover: null, left: false };
        cancelPress();
        open(tab, true);
      }, HOLD_MS);
    };
    const onMove = (event) => {
      if (press && event.pointerId === press.id) {
        if (Math.hypot(event.clientX - press.x, event.clientY - press.y) > SLOP_PX) cancelPress();
        else event.stopImmediatePropagation(); // a trembling finger must not start dragging the bar
        return;
      }
      if (!gesture || event.pointerId !== gesture.id) return;
      event.stopImmediatePropagation();
      event.preventDefault();
      if (Math.hypot(event.clientX - gesture.x, event.clientY - gesture.y) > SLOP_PX) gesture.left = true;
      const hover = shortcutAt(event.clientX, event.clientY);
      if (hover === gesture.hover) return;
      gesture.hover = hover;
      if (hover) navigator.vibrate?.(6);
      call("onHover", hover);
    };
    const onUp = (event) => {
      if (press && event.pointerId === press.id) cancelPress();
      if (!gesture || event.pointerId !== gesture.id) return;
      event.stopImmediatePropagation();
      const { id, left } = gesture;
      const picked = event.type === "pointerup" ? shortcutAt(event.clientX, event.clientY) : null;
      gesture = null;
      releaseBar(id);
      if (picked) call("onPick", picked);
      else if (left && event.type === "pointerup") call("onClose"); // slid away and let go: never mind
      else call("onRelease");
    };
    const onContext = (event) => {
      const tab = homeTab(event.target);
      if (!tab) return;
      cancelPress();
      // A long press on Android also asks for the browser's menu: ours is already open.
      if (gesture || call("isOpen")) event.preventDefault();
      else if (latest.current.enabled) {
        event.preventDefault();
        open(tab, false);
      }
    };
    const capture = { capture: true };
    nav.addEventListener("pointerdown", onDown);
    nav.addEventListener("contextmenu", onContext);
    addEventListener("pointermove", onMove, capture);
    addEventListener("pointerup", onUp, capture);
    addEventListener("pointercancel", onUp, capture);
    return () => {
      cancelPress();
      nav.removeEventListener("pointerdown", onDown);
      nav.removeEventListener("contextmenu", onContext);
      removeEventListener("pointermove", onMove, capture);
      removeEventListener("pointerup", onUp, capture);
      removeEventListener("pointercancel", onUp, capture);
    };
  }, []);
}

/**
 * The menu grows out of the Casa tab: above the bar on a phone, below it on a desk. While the
 * finger that opened it is down (`held`) it only shows where the finger is (`active`); after that
 * its shortcuts are plain buttons.
 */
export function QuickMenu({ actions, anchor, active, held, onPick, onClose }) {
  const menu = useRef(null);
  // The release of the finger that opened the menu may be followed by a click: it must not count.
  const [armed, setArmed] = useState(false);
  useEffect(() => {
    if (held) return undefined;
    const timer = setTimeout(() => setArmed(true), 250);
    return () => clearTimeout(timer);
  }, [held]);
  useEffect(() => {
    const onKey = (event) => event.key === "Escape" && onClose();
    addEventListener("keydown", onKey);
    return () => removeEventListener("keydown", onKey);
  }, []);
  useEffect(() => {
    if (!held) menu.current?.querySelector("button")?.focus({ preventScroll: true });
  }, [held]);
  const { bar, tab } = anchor;
  const below = bar.top < innerHeight / 2;
  const place = below ? { top: `${bar.bottom + 10}px` } : { bottom: `${innerHeight - bar.top + 10}px` };
  const left = Math.max(12, Math.min(bar.left, innerWidth - WIDTH - 12));
  const origin = Math.max(24, Math.min(tab.left + tab.width / 2 - left, WIDTH - 24));
  return html`<div class="quick-backdrop" onClick=${() => armed && onClose()}></div>
    <div
      ref=${menu}
      class=${`quick-menu lg ${below ? "below" : "above"}${held ? " held" : ""}`}
      role="menu"
      aria-label=${t("quick.title")}
      style=${{ ...place, left: `${left}px`, "--quick-origin": `${origin}px` }}
    >
      ${actions.map(
        (action, i) => html`<button
          type="button"
          role="menuitem"
          class=${`quick-item${active === action.id ? " is-active" : ""}`}
          key=${action.id}
          data-id=${action.id}
          style=${{ "--i": below ? i : actions.length - 1 - i }}
          onClick=${() => armed && onPick(action.id)}
        >
          <span class=${`quick-icon ${action.icon}`}><${Icon} name=${action.icon} /></span>
          <span class="quick-text"><strong>${action.label}</strong>${action.place && html`<small>${action.place}</small>`}</span>
          <${Icon} name="chevron" class="icon quick-go" />
        </button>`,
      )}
    </div>`;
}

/** A blind on a sheet of its own, from its shortcut: the same control as in its room. */
export function CoverSheet({ home, coverId, onClose }) {
  const room = home?.rooms.find((candidate) => candidate.covers.some((cover) => cover.id === coverId));
  const cover = room?.covers.find((item) => item.id === coverId);
  useEffect(() => {
    if (home && !cover) onClose(); // gone from Home Assistant
  }, [!!cover]);
  if (!cover) return null;
  return html`<${Sheet} label=${cover.name} title=${t("quick.blind")} subtitle=${room.name} onClose=${onClose}>
    <${CoverControl} item=${cover} roomName=${room.name} />
  <//>`;
}
