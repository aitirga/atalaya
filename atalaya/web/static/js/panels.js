// A tab in two (or more) panels, switched from a pill of liquid glass at the top of the page.
//
// Each panel is a wide segment with its icon, its name and one live figure, so the switch says what is
// on the other side before you go there. The indicator slides and stretches, and can be dragged from one
// panel to the other (vendor/cristal-liquido). The panel is part of the address, #/gasto/compartidos, so
// a link or the back button lands on it; the first panel is the tab's own address, #/gasto.

import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";
import { GO, QuickMenu, useTabLongPress } from "./views/quick-actions.js";

/** The panel the address asks for, or the first. */
export function panelOf(panels) {
  const [, sub = ""] = location.hash.replace(/^#\/?/, "").split("/");
  return panels.some((panel) => panel.id === sub) ? sub : panels[0].id;
}

/** The panel on show, and which way the last switch went (1 to the right, -1 to the left, 0 at first). */
export function usePanel(panels) {
  const [state, setState] = useState(() => ({ id: panelOf(panels), step: 0 }));
  const ids = panels.map((panel) => panel.id).join("|");
  useEffect(() => {
    const onHash = () =>
      setState((current) => {
        const id = panelOf(panels);
        if (id === current.id) return current;
        const order = panels.map((panel) => panel.id);
        return { id, step: Math.sign(order.indexOf(id) - order.indexOf(current.id)) };
      });
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, [ids]);
  return state;
}

/**
 * panels: [{ id, title, icon, hint, tone, badge }]; id "" is the tab's own address. `hint` is the live
 * figure under the name; `tone` colours the icon when the panel is on (heat, ok, accent…). `badge`
 * ({ text, tone, label }) sits on the icon's corner: a count, or a dot when it has no text.
 * Four panels or more stack each icon over its name on a phone, so they still fit side by side.
 *
 * `holds` ({ [panel id]: shortcuts }) gives a panel a menu on a long press, as the navigation's tabs
 * have (quick-actions.js): Casa's Tools goes straight to the robot and the intercom.
 */
export function PanelSwitch({ route, panels, current, label, holds = null }) {
  const nav = useRef(null);
  const tabs = useRef(null);
  const [quick, setQuick] = useState(null);
  const quickOpen = useRef(false);
  quickOpen.current = quick !== null;
  const routeOf = (id) => `${route}${id ? `/${id}` : ""}`;
  const held = Object.keys(holds || {}).filter((id) => holds[id]?.length > 0);
  const pick = (id) => {
    setQuick(null);
    if (id.startsWith(GO)) location.hash = `#/${id.slice(GO.length)}`;
  };
  useTabLongPress(nav, held.map(routeOf), {
    isOpen: () => quickOpen.current,
    onOpen: ({ route: at, bar, tab, held: down }) => setQuick({ id: held.find((id) => routeOf(id) === at), anchor: { bar, tab }, held: down, active: null }),
    onHover: (id) => setQuick((menu) => menu && { ...menu, active: id }),
    onRelease: () => setQuick((menu) => menu && { ...menu, held: false, active: null }),
    onPick: pick,
    onClose: () => setQuick(null),
  });
  useEffect(() => {
    const glass = window.LiquidGlass;
    if (!glass || !nav.current) return undefined;
    const lens = glass.refract(nav.current);
    // The address owns the state: a tap or a drag that ends on a panel is a hash change.
    tabs.current = glass.tabs(nav.current, {
      aria: false,
      onChange: (_, link) => {
        const target = link.getAttribute("href");
        if (location.hash !== target) location.replace(target); // switching panels is not a step back
      },
    });
    return () => {
      lens.destroy();
      tabs.current?.destroy();
      tabs.current = null;
    };
  }, []);
  useEffect(() => tabs.current?.refresh(), [current, panels.length]);
  return html`<nav class=${`lg lg-tabbar panel-switch${panels.length >= 4 ? " many" : panels.length === 3 ? " three" : ""}`} aria-label=${label} ref=${nav} style=${`--panels:${panels.length}`}>
    <span class="lg-indicator" aria-hidden="true"></span>
    ${panels.map(
      (panel) => html`<a
        class=${`lg-tab panel-tab${panel.tone ? ` tone-${panel.tone}` : ""}`}
        href=${`#/${route}${panel.id ? `/${panel.id}` : ""}`}
        aria-current=${panel.id === current ? "page" : null}
        key=${panel.id}
      >
        <span class="panel-tab-icon">
          <${Icon} name=${panel.icon} />
          ${panel.badge &&
          html`<span class=${`panel-badge${panel.badge.tone ? ` ${panel.badge.tone}` : ""}`} role="status" aria-label=${panel.badge.label}>${panel.badge.text || ""}</span>`}
        </span>
        <span class="panel-tab-text">
          <b>${panel.title}</b>
          <small>${panel.hint || " "}</small>
        </span>
      </a>`,
    )}
  </nav>
  ${quick &&
  holds?.[quick.id]?.length > 0 &&
  html`<${QuickMenu} actions=${holds[quick.id]} anchor=${quick.anchor} active=${quick.active} held=${quick.held} onPick=${pick} onClose=${() => setQuick(null)} />`}`;
}

/** What a panel shows, sliding in from the side it was chosen on. */
export function PanelBody({ id, step, children }) {
  return html`<div class=${`panel-body${step > 0 ? " from-right" : step < 0 ? " from-left" : ""}`} key=${id}>${children}</div>`;
}

// ---- a panel's own sub-blocks ---------------------------------------------------------------------
//
// A panel can gather several things in a hub of tiles (Casa › Tools: the robot, the intercom, the
// oven…). A tile that is a page of its own is the third part of the address, #/casa/tools/robot, so
// a link or the back button lands on it; one that is a sheet just opens it over the hub.

/** The sub-block the address asks for (#/casa/tools/robot → "robot"), or "" for the hub. */
const subOf = () => location.hash.replace(/^#\/?/, "").split("/")[2] || "";

let fromHub = false; // the sub-block was opened from its hub, so going back is a step back

/** The sub-block on show, following the address. */
export function useSubpanel() {
  const [sub, setSub] = useState(subOf);
  useEffect(() => {
    const onHash = () => setSub(subOf());
    addEventListener("hashchange", onHash);
    return () => removeEventListener("hashchange", onHash);
  }, []);
  return sub;
}

/** Open a sub-block of the hub at `base` ("casa/tools"). */
export function openSubpanel(base, id) {
  fromHub = true;
  location.hash = `#/${base}/${id}`;
}

/** Back to the hub: a step back when the hub opened it, else the hub's address in its place. */
export function SubpanelBack({ base, label }) {
  const back = (event) => {
    event.preventDefault();
    if (fromHub) {
      fromHub = false;
      history.back();
    } else location.replace(`#/${base}`);
  };
  return html`<a class="sub-back" href=${`#/${base}`} onClick=${back}><${Icon} name="back" /><span>${label}</span></a>`;
}

/**
 * The hub: a grid of big tiles, each with its icon, its name and how it is. tiles: [{ id, title, icon,
 * hint, place, kind, glow, badge, onOpen }]. `kind` colours the icon; `glow` (an "r g b" string) lights
 * the tile while the thing is busy; `off` greys its icon; `badge` ({ text, tone, label }) sits on the
 * icon's corner; `emoji` takes the icon's place; `place` is a quiet caption (the room).
 */
export function PanelHub({ tiles, label }) {
  return html`<div class="hub" role="list" aria-label=${label}>
    ${tiles.map(
      (tile) => html`<button
        type="button"
        role="listitem"
        key=${tile.id}
        class=${`hub-tile${tile.kind ? ` ${tile.kind}` : ""}${tile.glow ? " lit" : ""}${tile.off ? " off" : ""}`}
        style=${tile.glow ? `--glow:${tile.glow}` : ""}
        onClick=${tile.onOpen}
      >
        <span class="hub-tile-top">
          <span class="hub-tile-icon">
            ${tile.emoji ? html`<span class="hub-tile-emoji" aria-hidden="true">${tile.emoji}</span>` : html`<${Icon} name=${tile.icon} />`}
            ${tile.badge &&
            html`<span class=${`panel-badge${tile.badge.tone ? ` ${tile.badge.tone}` : ""}`} role="status" aria-label=${tile.badge.label}>${tile.badge.text || ""}</span>`}
          </span>
          ${tile.place && html`<small class="hub-tile-place">${tile.place}</small>`}
        </span>
        <span class="hub-tile-text">
          <b>${tile.title}</b>
          <small>${tile.hint || " "}</small>
        </span>
        ${tile.progress != null && html`<span class="hub-tile-bar" style=${{ "--p": `${Math.min(100, tile.progress)}%` }}><i></i></span>`}
      </button>`,
    )}
  </div>`;
}
