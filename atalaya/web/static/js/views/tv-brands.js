// The Apple TV's apps as the TV block draws them: a square in the brand's colours with a
// short mark (no logos are shipped), and which of them get a tile of their own.

import { deviceLink } from "../watch-target.js";
import { html } from "../../vendor/preact-htm.js";

// The streaming apps that get a tile of their own, in this order; the rest are chips.
const BRANDS = [
  { key: "netflix", match: /^netflix$/i, mark: "N" },
  { key: "disney", match: /^disney\s*\+$/i, mark: "D+" },
  { key: "prime", match: /^prime\s*video$/i, mark: "prime" },
  { key: "appletv", match: /^(tv|apple\s*tv)$/i, mark: "tv" },
  { key: "crunchyroll", match: /^crunchyroll$/i, mark: "CR" },
  { key: "max", match: /^(hbo\s*)?max$/i, mark: "max" },
  { key: "youtube", match: /^youtube$/i, mark: "▶" },
];
const FAVOURITES = 5;
// tvOS's own Search app, where a title is typed to find it in every app.
const SEARCH_APP = /^(search|buscar)$/i;

export const brandOf = (app) => (app ? BRANDS.find((brand) => brand.match.test(app)) : null);
export const localLink = (app, show) => deviceLink(brandOf(app)?.key, show?.device_url);
export const appLabel = (app) => (brandOf(app)?.key === "appletv" ? "Apple TV" : app);
export const hasSearchApp = (list = []) => list.some((app) => SEARCH_APP.test(app.trim()));

/** { tiles, rest }: the favourite apps the Apple TV has, in BRANDS order, and the others. */
export function streamerApps(list = []) {
  const tiles = BRANDS.slice(0, FAVOURITES)
    .map((brand) => list.find((app) => brand.match.test(app)))
    .filter(Boolean);
  return { tiles, rest: list.filter((app) => !tiles.includes(app)) };
}

/** An app's square: its brand colour and mark, or the first letter of its name. */
export function AppMark({ app, size = "" }) {
  const brand = brandOf(app);
  return html`<span class=${`tv-mark ${brand?.key || "plain"} ${size}`} aria-hidden="true">${brand?.mark || (app || "?").charAt(0)}</span>`;
}
