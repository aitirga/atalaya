// A tab in two (or more) panels, switched from a pill of liquid glass at the top of the page.
//
// Each panel is a wide segment with its icon, its name and one live figure, so the switch says what is
// on the other side before you go there. The indicator slides and stretches, and can be dragged from one
// panel to the other (vendor/cristal-liquido). The panel is part of the address, #/gasto/compartidos, so
// a link or the back button lands on it; the first panel is the tab's own address, #/gasto.

import { html, useEffect, useRef, useState } from "../vendor/preact-htm.js";
import { Icon } from "./icons.js";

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
 */
export function PanelSwitch({ route, panels, current, label }) {
  const nav = useRef(null);
  const tabs = useRef(null);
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
  return html`<nav class=${`lg lg-tabbar panel-switch${panels.length >= 4 ? " many" : ""}`} aria-label=${label} ref=${nav} style=${`--panels:${panels.length}`}>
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
  </nav>`;
}

/** What a panel shows, sliding in from the side it was chosen on. */
export function PanelBody({ id, step, children }) {
  return html`<div class=${`panel-body${step > 0 ? " from-right" : step < 0 ? " from-left" : ""}`} key=${id}>${children}</div>`;
}
