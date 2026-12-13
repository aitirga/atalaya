// The navigation: a pill of liquid glass (static/vendor/cristal-liquido), the app's and a party
// guest's (guest.js). Only icons, and the current tab opens up to show its name. The indicator slides,
// stretches and can be dragged.

import { useEffect, useRef } from "../vendor/preact-htm.js";

export function useGlassNav(route, tabCount) {
  const nav = useRef(null);
  const tabs = useRef(null);
  useEffect(() => {
    const glass = window.LiquidGlass;
    if (!glass || !nav.current) return undefined;
    const lens = glass.refract(nav.current);
    // The router owns the state: a drag ends on a tab, and going there is a hash change.
    tabs.current = glass.tabs(nav.current, {
      aria: false,
      keyboard: false,
      onChange: (_, link) => {
        const target = link.getAttribute("href");
        if (location.hash !== target) location.hash = target;
      },
    });
    return () => {
      lens.destroy();
      tabs.current?.destroy();
      tabs.current = null;
    };
  }, []);
  useEffect(() => tabs.current?.refresh(), [route, tabCount]);
  return nav;
}
