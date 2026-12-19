// Holding Casa opens TV, Robot, Tools and a contextual shortcut. Compra offers its panels.
// Each shortcut keeps the detail its panel shows
// (a figure, the robot's state, what is on the TV) and its badge. It is one gesture:
// hold, the menu grows out of the tab, slide the finger onto a shortcut and lift it. Lifting without
// having moved leaves the menu open to be tapped; a right click opens it like that too.
// Any button can hold a menu the same way (useHoldMenu, FloatingMenu): the TV's volume, its sound outputs.

import { html, useEffect, useRef, useState } from "../../vendor/preact-htm.js";
import { appliancePrefix } from "../casa-shortcuts.js";
import { Icon } from "../icons.js";
import { addStrings, t } from "../i18n.js";
import { Portal } from "../sheet.js";

export const GO = "go:"; // a shortcut that is a place in the app: "go:compra/gastos" opens #/compra/gastos

addStrings("es", { "quick.title": "Accesos rápidos", "quick.actions": "Acciones" });
addStrings("en", { "quick.title": "Shortcuts", "quick.actions": "Actions" });

const HOLD_MS = 380;
const SLOP_PX = 10;
const REACH_PX = 14; // how far outside the menu a finger still counts as on it
const WIDTH = 240;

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

/** Casa's shortcuts: its panels as its switch shows them (casa.js casaPanels), the badge included, and the pages under Tools. */
export function casaActions(panels) {
  // `kind` colours the icon; "thermo" is the thermostat card's class already, so Clima's is "clima".
  return panels.map((panel) => ({
    id: panel.id.startsWith(appliancePrefix) ? panel.id : `${GO}casa${panel.id ? `/${panel.id}` : ""}`,
    label: panel.title,
    icon: panel.icon,
    kind: panel.icon === "thermo" ? "clima" : panel.icon,
    place: panel.hint,
    badge: panel.badge,
  }));
}

/** Compra's shortcuts: its list and its expenses, with what each panel's switch says of them. */
export function compraActions(hints) {
  return [
    { id: `${GO}compra`, label: t("shop.panel"), icon: "cart", place: hints.list },
    { id: `${GO}compra/gastos`, label: t("split.panel"), icon: "users", place: hints.split },
  ];
}

/**
 * The hold on a tab and what follows it, as one gesture. `held` is the routes whose tab holds a menu
 * ("casa", "compra"). `handlers` are `onOpen({ route, bar, tab, held })` (the tab's route, the
 * rectangles of the bar and of the tab; `held` says a finger is still down), `onHover(id)`,
 * `onRelease()` (the finger left without choosing: the menu stays to be tapped), `onPick(id)` and
 * `onClose()`; `isOpen()` tells whether the menu is showing.
 *
 * The glass bar captures the pointer on press and would drag its indicator and go to a tab on
 * release. So this listens on the window, before the bar: it keeps the small movements of a hold
 * from it, and once the menu is open the rest of the gesture is the menu's alone.
 */
export function useTabLongPress(navRef, held, handlers) {
  const latest = useRef({ held, handlers });
  latest.current = { held, handlers };
  useEffect(() => {
    const nav = navRef.current;
    if (!nav) return undefined;
    let press = null; // down on a tab that holds a menu, waiting to become a hold
    let gesture = null; // the menu is open and the finger that opened it is still down
    const routeOf = (tab) => (tab.getAttribute("href") || "").replace(/^#\/?/, "");
    const holdingTab = (target) => {
      const tab = target instanceof Element ? target.closest(".lg-tab") : null;
      return tab && latest.current.held.includes(routeOf(tab)) ? tab : null;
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
      call("onOpen", { route: routeOf(tab), bar: nav.getBoundingClientRect(), tab: tab.getBoundingClientRect(), held });
    };
    const onDown = (event) => {
      cancelPress();
      const tab = holdingTab(event.target);
      if (gesture || event.button !== 0 || !event.isPrimary || !tab || call("isOpen")) return;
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
      const tab = holdingTab(event.target);
      if (!tab) return;
      cancelPress();
      event.preventDefault(); // a long press on Android also asks for the browser's menu
      if (!gesture && !call("isOpen")) open(tab, false);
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
 * Holding a button opens a menu out of it, with the tabs' gesture: slide onto an item and lift to choose
 * it, or lift without moving and tap one; a right click opens it too. A short press stays the button's
 * own click. `onPick(id)` gets the item chosen. Returns [menu, handlers, close, show]: `menu` is what
 * FloatingMenu takes ({ anchor, held, active }) while it is open, else null; `handlers` go on the button;
 * `show(button)` opens it as a tap would leave it.
 * The button wants `touch-action: none`, or a finger sliding off it scrolls the page instead.
 */
export function useHoldMenu(onPick, enabled = true) {
  const [menu, setMenu] = useState(null);
  const gesture = useRef({}); // the press: { id, x, y, timer, open, left, hover, swallow, stop }
  const pick = useRef(onPick);
  pick.current = onPick;
  useEffect(() => () => gesture.current.stop?.(), []);
  const close = () => setMenu(null);
  const open = (button, held) => {
    navigator.vibrate?.(12);
    const box = button.getBoundingClientRect();
    setMenu({ anchor: { bar: box, tab: box }, held, active: null });
  };
  const show = (button) => open(button, false);
  if (!enabled) return [null, {}, close, show];
  const onPointerDown = (event) => {
    gesture.current.stop?.();
    gesture.current = {}; // a new press: what the last one did is forgotten (a right click comes this way too)
    if (event.button !== 0 || !event.isPrimary || menu) return;
    const button = event.currentTarget;
    const press = { id: event.pointerId, x: event.clientX, y: event.clientY, open: false, left: false, hover: null, swallow: false };
    const onMove = (move) => {
      if (move.pointerId !== press.id) return;
      const far = Math.hypot(move.clientX - press.x, move.clientY - press.y) > SLOP_PX;
      if (!press.open) {
        if (far) press.stop();
        return;
      }
      move.preventDefault();
      if (far) press.left = true;
      const hover = shortcutAt(move.clientX, move.clientY);
      if (hover === press.hover) return;
      press.hover = hover;
      if (hover) navigator.vibrate?.(6);
      setMenu((shown) => shown && { ...shown, active: hover });
    };
    const onUp = (up) => {
      if (up.pointerId !== press.id) return;
      press.stop();
      if (!press.open) return;
      const picked = up.type === "pointerup" ? shortcutAt(up.clientX, up.clientY) : null;
      if (picked) {
        setMenu(null);
        pick.current(picked);
      } else if (press.left && up.type === "pointerup") setMenu(null); // slid away and let go: never mind
      else setMenu((shown) => shown && { ...shown, held: false, active: null });
    };
    const capture = { capture: true };
    press.stop = () => {
      clearTimeout(press.timer);
      removeEventListener("pointermove", onMove, capture);
      removeEventListener("pointerup", onUp, capture);
      removeEventListener("pointercancel", onUp, capture);
    };
    press.timer = setTimeout(() => {
      press.open = press.swallow = true; // the click that may follow the hold is not the button's
      open(button, true);
    }, HOLD_MS);
    addEventListener("pointermove", onMove, capture);
    addEventListener("pointerup", onUp, capture);
    addEventListener("pointercancel", onUp, capture);
    gesture.current = press;
  };
  const handlers = {
    onPointerDown,
    onContextMenu: (event) => {
      event.preventDefault(); // a long press on Android also asks for the browser's menu
      if (gesture.current.open || menu) return;
      gesture.current.stop?.();
      open(event.currentTarget, false);
    },
    onClickCapture: (event) => {
      if (!gesture.current.swallow) return;
      gesture.current.swallow = false;
      event.preventDefault();
      event.stopPropagation();
    },
  };
  return [menu, handlers, close, show];
}

/** A QuickMenu out of a button anywhere (useHoldMenu), over the sheet the button may be in. */
export function FloatingMenu(props) {
  return html`<${Portal}><${QuickMenu} ...${props} className="floating" /><//>`;
}

/**
 * The menu grows out of the tab held: above the bar on a phone, below it on a desk. While the
 * finger that opened it is down (`held`) it only shows where the finger is (`active`); after that
 * its shortcuts are plain buttons. An action with `checked` (true or false) makes it a choice: the
 * one chosen wears a tick instead of the arrow.
 */
export function QuickMenu({ actions, anchor, active, held, onPick, onClose, label = t("quick.title"), className = "", width = WIDTH }) {
  const menu = useRef(null);
  // The release of the finger that opened the menu may be followed by a click: it must not count.
  const [armed, setArmed] = useState(!held);
  useEffect(() => {
    if (held) return undefined;
    const timer = setTimeout(() => setArmed(true), 250);
    return () => clearTimeout(timer);
  }, [held]);
  useEffect(() => {
    // Escape shuts the menu and nothing else (not the sheet the menu came out of).
    const onKey = (event) => {
      if (event.key !== "Escape") return;
      event.stopPropagation();
      onClose();
    };
    addEventListener("keydown", onKey, true);
    return () => removeEventListener("keydown", onKey, true);
  }, []);
  useEffect(() => {
    if (!held) (menu.current?.querySelector('[aria-checked="true"]') || menu.current?.querySelector("button"))?.focus({ preventScroll: true });
  }, [held]);
  const { bar, tab } = anchor;
  const below = bar.top < innerHeight / 2;
  const place = below ? { top: `${bar.bottom + 10}px` } : { bottom: `${innerHeight - bar.top + 10}px` };
  const left = Math.max(12, Math.min(Math.max(bar.left, tab.left + tab.width / 2 - width / 2), innerWidth - width - 12));
  const origin = Math.max(24, Math.min(tab.left + tab.width / 2 - left, width - 24));
  return html`<div class=${`quick-backdrop ${className}`} onClick=${() => armed && onClose()}></div>
    <div
      ref=${menu}
      class=${`quick-menu lg ${below ? "below" : "above"}${held ? " held" : ""} ${className}`}
      role="menu"
      aria-label=${label}
      style=${{ ...place, "--quick-room": `${(below ? innerHeight - bar.bottom : bar.top) - 24}px`, left: `${left}px`, width: `${width}px`, "--quick-origin": `${origin}px` }}
    >
      ${actions.map(
        (action, i) => html`<button
          type="button"
          role=${action.checked == null ? "menuitem" : "menuitemradio"}
          aria-checked=${action.checked == null ? null : String(action.checked)}
          class=${`quick-item${active === action.id ? " is-active" : ""}`}
          key=${action.id}
          data-id=${action.id}
          style=${{ "--i": below ? i : actions.length - 1 - i }}
          onPointerDown=${() => { if (!held) setArmed(true); }}
          onClick=${(event) => !held && (armed || event.detail === 0) && onPick(action.id)}
        >
          <span class=${`quick-icon ${action.kind || action.icon}`}>
            <${Icon} name=${action.icon} />
            ${action.badge &&
            html`<span class=${`panel-badge${action.badge.tone ? ` ${action.badge.tone}` : ""}`} aria-label=${action.badge.label}>${action.badge.text || ""}</span>`}
          </span>
          <span class="quick-text"><strong>${action.label}</strong>${action.place && html`<small>${action.place}</small>`}</span>
          ${action.checked == null
            ? html`<${Icon} name="chevron" class="icon quick-go" />`
            : html`<${Icon} name="check" class=${`icon quick-tick${action.checked ? "" : " off"}`} />`}
        </button>`,
      )}
    </div>`;
}

/**
 * Holding a strip (or a right click) opens what can be done with it right there: `menu` is a list of
 * { id, label, icon, place, run }. A tap stays the strip's own: it opens its place in Casa.
 */
export function useStripMenu(menu) {
  const actions = (menu || []).filter(Boolean);
  const run = (id) => actions.find((action) => action.id === id)?.run();
  const [open, hold, close] = useHoldMenu(run, actions.length > 0);
  const floating =
    open &&
    html`<${FloatingMenu}
      actions=${actions}
      anchor=${open.anchor}
      active=${open.active}
      held=${open.held}
      label=${t("quick.actions")}
      onPick=${(id) => {
        close();
        run(id);
      }}
      onClose=${close}
    />`;
  return [hold, floating, actions.length > 0];
}
